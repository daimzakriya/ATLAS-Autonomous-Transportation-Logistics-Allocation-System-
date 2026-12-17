"""Tracking: GPS ingestion, validation, latest-position cache, history, and trip detection rules.

Data flow per accepted point:
  1. Redis `vpos:{vehicle}` is updated with a compare-and-set on recorded_at (Lua). A point older than the cached one
     never overwrites it (late/out-of-order delivery) but is still stored in history with is_late=true.
  2. Points are batch-inserted into the monthly-partitioned `vehicle_locations` table.
  3. For trips in progress: progress along the planned route, route deviation (distance AND duration thresholds, points
     with poor accuracy ignored), stationary detection, pickup/delivery geofences. Detections are emitted as events.
Positions are labelled by source: SIMULATED | DEVICE_REPORTED | MANUAL_UPDATE. Simulated data is never presented as
real GPS.
"""
from __future__ import annotations

import json
import logging
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from typing import Any

from sqlalchemy import insert, select, text
from sqlalchemy.orm import Session

from roados.config import get_settings
from roados.db import session_scope
from roados.modules.tracking.models import (
    Geofence,
    GeofenceEvent,
    TrackingDevice,
    TrackingSession,
    VehicleLocation,
)
from roados.platform import metrics
from roados.platform.events import emit
from roados.platform.geo import haversine_m, point, point_to_polyline, polyline_length_m, to_latlon

log = logging.getLogger(__name__)
SOURCES = ("SIMULATED", "DEVICE_REPORTED", "MANUAL_UPDATE")

# KEYS[1]=vpos:{vehicle}; ARGV[1]=epoch_ms; ARGV[2]=json. Returns 1 if stored, 0 if the point is older.
_CAS_LUA = """
local cur = redis.call('HGET', KEYS[1], 'ts')
if cur and tonumber(cur) >= tonumber(ARGV[1]) then return 0 end
redis.call('HSET', KEYS[1], 'ts', ARGV[1], 'data', ARGV[2])
redis.call('EXPIRE', KEYS[1], 604800)
return 1
"""


def _now() -> datetime:
    return datetime.now(UTC)


@dataclass
class GpsPoint:
    vehicle_id: uuid.UUID
    lat: float
    lon: float
    recorded_at: datetime
    source: str
    speed_kph: float | None = None
    heading: float | None = None
    accuracy_m: float | None = None
    trip_id: uuid.UUID | None = None
    org_id: uuid.UUID | None = None
    telemetry: dict[str, Any] | None = None

    def to_json(self) -> dict:
        return {"vehicle_id": str(self.vehicle_id), "lat": self.lat, "lon": self.lon,
                "recorded_at": self.recorded_at.isoformat(), "source": self.source, "speed_kph": self.speed_kph,
                "heading": self.heading, "accuracy_m": self.accuracy_m,
                "trip_id": str(self.trip_id) if self.trip_id else None, "org_id": str(self.org_id) if self.org_id else None,
                "telemetry": self.telemetry}

    @classmethod
    def from_json(cls, d: dict) -> GpsPoint:
        return cls(uuid.UUID(d["vehicle_id"]), float(d["lat"]), float(d["lon"]),
                   datetime.fromisoformat(d["recorded_at"]), d["source"], d.get("speed_kph"), d.get("heading"),
                   d.get("accuracy_m"), uuid.UUID(d["trip_id"]) if d.get("trip_id") else None,
                   uuid.UUID(d["org_id"]) if d.get("org_id") else None, d.get("telemetry"))


# --------------------------------------------------------------------------------------- latest position
def _redis():  # type: ignore[no-untyped-def]
    from roados.platform.redis_client import get_redis

    return get_redis()


@lru_cache
def _cas_script():  # type: ignore[no-untyped-def]
    return _redis().register_script(_CAS_LUA)


def cache_latest(pt: GpsPoint) -> bool:
    data = json.dumps({"lat": pt.lat, "lon": pt.lon, "recorded_at": pt.recorded_at.isoformat(), "source": pt.source,
                       "speed_kph": pt.speed_kph, "heading": pt.heading, "accuracy_m": pt.accuracy_m,
                       "trip_id": str(pt.trip_id) if pt.trip_id else None})
    try:
        return bool(_cas_script()(keys=[f"vpos:{pt.vehicle_id}"], args=[int(pt.recorded_at.timestamp() * 1000), data]))
    except Exception:  # noqa: BLE001 - Redis is a cache; DB history remains authoritative
        log.warning("redis_cas_failed")
        return True


def latest_position(vehicle_id: uuid.UUID) -> dict | None:
    try:
        raw = _redis().hget(f"vpos:{vehicle_id}", "data")
        if raw:
            d = json.loads(raw)
            d["age_seconds"] = int((_now() - datetime.fromisoformat(d["recorded_at"])).total_seconds())
            return d
        return None
    except Exception:  # noqa: BLE001
        with session_scope() as db:
            row = db.execute(text("""SELECT ST_Y(location::geometry) lat, ST_X(location::geometry) lon, recorded_at,
                                            source, speed_kph, heading, trip_id FROM vehicle_locations
                                     WHERE vehicle_id = :v ORDER BY recorded_at DESC LIMIT 1"""), {"v": vehicle_id}).first()
        if row is None:
            return None
        return {"lat": row.lat, "lon": row.lon, "recorded_at": row.recorded_at.isoformat(), "source": row.source,
                "speed_kph": float(row.speed_kph) if row.speed_kph is not None else None,
                "heading": float(row.heading) if row.heading is not None else None,
                "trip_id": str(row.trip_id) if row.trip_id else None,
                "age_seconds": int((_now() - row.recorded_at).total_seconds())}


# -------------------------------------------------------------------------------------------- validation
def validate(db: Session, points: list[dict], *, org_id: uuid.UUID, allowed_sources: set[str],
             restrict_vehicle: uuid.UUID | None = None) -> tuple[list[GpsPoint], list[dict]]:
    """Validates a batch for one organisation. Returns accepted points and per-index rejections."""
    from roados.modules.dispatch.models import Trip
    from roados.modules.fleet.models import Vehicle

    s = get_settings()
    now = _now()
    vehicle_ids = {p["vehicle_id"] for p in points}
    owned = set(db.execute(select(Vehicle.id).where(Vehicle.id.in_(vehicle_ids), Vehicle.org_id == org_id)).scalars())
    active = dict(db.execute(select(Trip.vehicle_id, Trip.id).where(Trip.vehicle_id.in_(owned),
                                                                     Trip.status.in_(("IN_PROGRESS", "PAUSED")))).all())
    accepted, rejected = [], []
    for i, raw in enumerate(points):
        reason = None
        ts: datetime = raw["recorded_at"]
        if ts.tzinfo is None:
            reason = "recorded_at must include a timezone"
        elif raw["vehicle_id"] not in owned:
            reason = "Unknown vehicle for this organisation"
        elif restrict_vehicle and raw["vehicle_id"] != restrict_vehicle:
            reason = "Drivers can only report their own vehicle"
        elif raw["source"] not in allowed_sources:
            reason = f"Source {raw['source']} is not allowed for this client"
        elif ts > now + timedelta(seconds=s.gps_max_future_skew_seconds):
            reason = "recorded_at is in the future"
        elif ts < now - timedelta(seconds=s.gps_max_age_seconds):
            reason = "recorded_at is too old"
        elif raw.get("speed_kph") is not None and raw["speed_kph"] > s.gps_max_speed_kph:
            reason = "Implausible speed"
        elif raw.get("trip_id") and active.get(raw["vehicle_id"]) != raw["trip_id"]:
            reason = "trip_id does not match the vehicle's active trip"
        if reason:
            rejected.append({"index": i, "reason": reason})
            metrics.GPS_POINTS.labels(raw.get("source", "?"), "rejected").inc()
            continue
        accepted.append(GpsPoint(vehicle_id=raw["vehicle_id"], lat=raw["lat"], lon=raw["lon"], recorded_at=ts,
                                 source=raw["source"], speed_kph=raw.get("speed_kph"), heading=raw.get("heading"),
                                 accuracy_m=raw.get("accuracy_m"), trip_id=active.get(raw["vehicle_id"]),
                                 org_id=org_id, telemetry=raw.get("telemetry")))
    return accepted, rejected


def publish_raw(points: list[GpsPoint]) -> None:
    from roados.platform.kafka import produce_raw_points

    produce_raw_points([p.to_json() for p in points])


# -------------------------------------------------------------------------------------------- processing
_route_cache: dict[uuid.UUID, tuple[float, list[tuple[float, float]], float]] = {}


def _route(db: Session, trip_id: uuid.UUID) -> tuple[list[tuple[float, float]], float]:
    hit = _route_cache.get(trip_id)
    if hit and time.monotonic() - hit[0] < 30:
        return hit[1], hit[2]
    from roados.modules.dispatch.service import planned_route_coords

    coords = planned_route_coords(db, trip_id)
    length = polyline_length_m(coords) if coords else 0.0
    _route_cache[trip_id] = (time.monotonic(), coords, length)
    return coords, length


def process_points(points: list[GpsPoint]) -> dict[str, int]:
    """Persist and analyse a batch (called inline or by the raw-points Kafka consumer)."""
    started = time.perf_counter()
    stats = {"stored": 0, "late": 0, "detections": 0}
    if not points:
        return stats
    points = sorted(points, key=lambda p: p.recorded_at)
    with session_scope() as db:
        rows = []
        fresh: list[GpsPoint] = []
        for pt in points:
            is_new = cache_latest(pt)
            if not is_new:
                stats["late"] += 1
            else:
                fresh.append(pt)
            rows.append({"recorded_at": pt.recorded_at, "org_id": pt.org_id, "vehicle_id": pt.vehicle_id,
                         "trip_id": pt.trip_id, "location": f"SRID=4326;POINT({pt.lon:.7f} {pt.lat:.7f})",
                         "speed_kph": pt.speed_kph, "heading": pt.heading, "accuracy_m": pt.accuracy_m,
                         "source": pt.source, "is_late": not is_new, "telemetry": pt.telemetry})
            metrics.GPS_POINTS.labels(pt.source, "late" if not is_new else "accepted").inc()
        db.execute(insert(VehicleLocation), rows)
        stats["stored"] = len(rows)
        by_trip: dict[uuid.UUID, list[GpsPoint]] = {}
        for pt in fresh:
            if pt.trip_id:
                by_trip.setdefault(pt.trip_id, []).append(pt)
        late_by_trip: dict[uuid.UUID, int] = {}
        for pt in points:
            if pt.trip_id and pt not in fresh:
                late_by_trip[pt.trip_id] = late_by_trip.get(pt.trip_id, 0) + 1
        for trip_id, pts in by_trip.items():
            stats["detections"] += _analyse_trip(db, trip_id, pts, late_by_trip.get(trip_id, 0))
        for vid in {p.vehicle_id for p in fresh}:
            db.execute(text("UPDATE tracking_devices SET last_seen_at = now() WHERE vehicle_id = :v"), {"v": vid})
    metrics.GPS_INGEST_LATENCY.observe(time.perf_counter() - started)
    if stats["detections"] and get_settings().event_bus == "inline":
        from roados.platform.events import dispatch_pending_inline

        dispatch_pending_inline()
    return stats


def _analyse_trip(db: Session, trip_id: uuid.UUID, pts: list[GpsPoint], late: int) -> int:
    from roados.modules.dispatch import service as dispatch
    from roados.modules.organizations.service import get_settings_for
    from roados.modules.shipments import service as shipments
    from roados.modules.shipments.state import S

    trip = dispatch.get_trip(db, trip_id, lock=True)
    sess = db.execute(select(TrackingSession).where(TrackingSession.trip_id == trip_id).with_for_update()).scalar_one_or_none()
    if sess is None:
        sess = TrackingSession(org_id=trip.org_id, trip_id=trip.id, vehicle_id=trip.vehicle_id)
        db.add(sess)
        db.flush()
    cfg = get_settings_for(db, trip.org_id)
    s = shipments.get(db, trip.shipment_id)
    coords, route_len = _route(db, trip_id)
    detections = 0
    sess.late_point_count += late
    for pt in pts:
        if sess.last_lat is not None and sess.last_lon is not None:
            step = haversine_m(sess.last_lat, sess.last_lon, pt.lat, pt.lon)
            if step < 50_000:  # ignore teleport jumps in the odometer estimate
                sess.distance_travelled_m += int(step)
        sess.last_lat, sess.last_lon = pt.lat, pt.lon
        sess.point_count += 1
        sess.last_point_at, sess.last_source = pt.recorded_at, pt.source
        sess.signal_lost_alerted = False
        accurate = pt.accuracy_m is None or pt.accuracy_m <= cfg["gps_max_accuracy_m"]
        cargo_moving = S(s.status) in (S.PICKED_UP, S.IN_TRANSIT, S.DELAYED)
        base = {"trip_id": trip.id, "shipment_id": trip.shipment_id, "vehicle_id": trip.vehicle_id,
                "carrier_org_id": trip.org_id, "lat": pt.lat, "lon": pt.lon}
        # progress & deviation along the planned route
        if coords and accurate:
            off, along = point_to_polyline(pt.lat, pt.lon, coords)
            if cargo_moving:
                dispatch.update_progress(db, trip, int(route_len - along), along / route_len * 100 if route_len else 0)
                if off > cfg["route_deviation_m"]:
                    sess.off_route_points += 1
                    sess.off_route_since = sess.off_route_since or pt.recorded_at
                    secs = int((pt.recorded_at - sess.off_route_since).total_seconds() * float(trip.time_scale))
                    if (not sess.deviation_alerted and sess.off_route_points >= 3
                            and secs >= cfg["route_deviation_min_seconds"]):
                        sess.deviation_alerted = True
                        detections += 1
                        metrics.TRACKING_DETECTIONS.labels("ROUTE_DEVIATION").inc()
                        emit(db, "RouteDeviationDetected", {**base, "distance_from_route_m": int(off),
                                                            "off_route_seconds": secs},
                             aggregate_type="trip", aggregate_id=trip.id, tenant_id=trip.org_id)
                else:
                    sess.off_route_points, sess.off_route_since = 0, None
        # stationary while in transit
        if S(s.status) in (S.IN_TRANSIT, S.DELAYED) and accurate:
            anchor = to_latlon(sess.stationary_anchor)
            if anchor is None or haversine_m(anchor.lat, anchor.lon, pt.lat, pt.lon) > cfg["stationary_radius_m"]:
                sess.stationary_anchor, sess.stationary_since, sess.stationary_alerted = point(pt.lat, pt.lon), pt.recorded_at, False
            elif sess.stationary_since:
                minutes = int((pt.recorded_at - sess.stationary_since).total_seconds() * float(trip.time_scale) // 60)
                if minutes >= cfg["stationary_minutes"] and not sess.stationary_alerted:
                    sess.stationary_alerted = True
                    detections += 1
                    metrics.TRACKING_DETECTIONS.labels("STATIONARY").inc()
                    emit(db, "StationaryVehicleDetected", {**base, "stationary_minutes": minutes},
                         aggregate_type="trip", aggregate_id=trip.id, tenant_id=trip.org_id)
        detections += _geofences(db, trip, pt)
    # sampled VehicleLocationUpdated (at most one per trip per 60 s) for downstream consumers
    last = pts[-1]
    if sess.last_location_event_at is None or (last.recorded_at - sess.last_location_event_at).total_seconds() >= 60:
        sess.last_location_event_at = last.recorded_at
        emit(db, "VehicleLocationUpdated", {"vehicle_id": last.vehicle_id, "trip_id": trip.id, "lat": last.lat,
                                            "lon": last.lon, "recorded_at": last.recorded_at, "source": last.source},
             aggregate_type="vehicle", aggregate_id=last.vehicle_id, tenant_id=trip.org_id)
    return detections


def _geofences(db: Session, trip: Any, pt: GpsPoint) -> int:
    fences = db.execute(select(Geofence).where(Geofence.trip_id == trip.id, Geofence.active.is_(True))).scalars().all()
    n = 0
    for g in fences:
        c = to_latlon(g.center)
        inside = haversine_m(c.lat, c.lon, pt.lat, pt.lon) <= g.radius_m  # type: ignore[union-attr]
        last = db.execute(select(GeofenceEvent.event).where(GeofenceEvent.geofence_id == g.id,
                                                            GeofenceEvent.vehicle_id == trip.vehicle_id)
                          .order_by(GeofenceEvent.occurred_at.desc()).limit(1)).scalar_one_or_none()
        if inside and last != "ENTER":
            db.add(GeofenceEvent(geofence_id=g.id, org_id=trip.org_id, vehicle_id=trip.vehicle_id, trip_id=trip.id,
                                 event="ENTER", occurred_at=pt.recorded_at, location=point(pt.lat, pt.lon)))
            emit(db, "GeofenceEntered", {"trip_id": trip.id, "vehicle_id": trip.vehicle_id, "geofence_id": g.id,
                                         "kind": g.kind, "carrier_org_id": trip.org_id},
                 aggregate_type="trip", aggregate_id=trip.id, tenant_id=trip.org_id)
            from roados.modules.shipments import service as shipments

            shipments.add_timeline_entry(db, trip.shipment_id, "TRACKING",
                                         f"Vehicle entered the {g.kind.lower()} area", lat=pt.lat, lon=pt.lon,
                                         data={"source": pt.source})
            n += 1
        elif not inside and last == "ENTER":
            db.add(GeofenceEvent(geofence_id=g.id, org_id=trip.org_id, vehicle_id=trip.vehicle_id, trip_id=trip.id,
                                 event="EXIT", occurred_at=pt.recorded_at, location=point(pt.lat, pt.lon)))
    return n


# ---------------------------------------------------------------------------------------- session helpers
def create_trip_geofences(db: Session, trip: Any, s: Any) -> None:
    db.add_all([
        Geofence(org_id=trip.org_id, trip_id=trip.id, name=f"Pickup {s.pickup_city}", kind="PICKUP",
                 center=s.pickup_location, radius_m=500),
        Geofence(org_id=trip.org_id, trip_id=trip.id, name=f"Delivery {s.delivery_city}", kind="DELIVERY",
                 center=s.delivery_location, radius_m=500),
    ])


def open_session(db: Session, trip: Any) -> None:
    if db.execute(select(TrackingSession.id).where(TrackingSession.trip_id == trip.id)).first() is None:
        db.add(TrackingSession(org_id=trip.org_id, trip_id=trip.id, vehicle_id=trip.vehicle_id))


def close_session(db: Session, trip: Any) -> None:
    db.execute(text("UPDATE tracking_sessions SET status='ENDED', ended_at=now() WHERE trip_id=:t AND status='ACTIVE'"),
               {"t": trip.id})
    db.execute(text("UPDATE geofences SET active=false WHERE trip_id=:t"), {"t": trip.id})
    _route_cache.pop(trip.id, None)


def reset_deviation_state(db: Session, trip_id: uuid.UUID) -> None:
    db.execute(text("UPDATE tracking_sessions SET off_route_points=0, off_route_since=NULL, deviation_alerted=false "
                    "WHERE trip_id=:t"), {"t": trip_id})
    _route_cache.pop(trip_id, None)


def session_distance_km(db: Session, trip_id: uuid.UUID) -> float | None:
    m = db.execute(text("SELECT distance_travelled_m FROM tracking_sessions WHERE trip_id=:t"), {"t": trip_id}).scalar()
    return round(m / 1000, 1) if m else None


def detect_signal_loss() -> int:
    """Worker job: active trips whose last GPS point is older than the org's gps_lost_minutes."""
    from roados.modules.organizations.service import get_settings_for

    n = 0
    with session_scope() as db:
        rows = db.execute(text("""
            SELECT ts.id, ts.trip_id, ts.vehicle_id, ts.org_id, ts.last_point_at, ts.started_at, t.shipment_id
            FROM tracking_sessions ts JOIN trips t ON t.id = ts.trip_id
            WHERE ts.status = 'ACTIVE' AND t.status = 'IN_PROGRESS' AND NOT ts.signal_lost_alerted""")).all()
        for r in rows:
            limit = int(get_settings_for(db, r.org_id)["gps_lost_minutes"])
            ref = r.last_point_at or r.started_at
            silent = int((_now() - ref).total_seconds() // 60)
            if silent >= limit:
                db.execute(text("UPDATE tracking_sessions SET signal_lost_alerted=true WHERE id=:i"), {"i": r.id})
                emit(db, "GpsSignalLost", {"trip_id": r.trip_id, "shipment_id": r.shipment_id, "vehicle_id": r.vehicle_id,
                                           "carrier_org_id": r.org_id,
                                           "last_point_at": r.last_point_at.isoformat() if r.last_point_at else None,
                                           "silent_minutes": silent},
                     aggregate_type="trip", aggregate_id=r.trip_id, tenant_id=r.org_id)
                metrics.TRACKING_DETECTIONS.labels("GPS_LOST").inc()
                n += 1
    return n


def maintain_partitions() -> int:
    with session_scope() as db:
        db.execute(text("SELECT roados_ensure_location_partitions(1, 3)"))
        return int(db.execute(text("SELECT roados_drop_location_partitions_older_than(:d)"),
                              {"d": get_settings().gps_retention_days}).scalar_one())


# ------------------------------------------------------------------------------------------ read models
def latest_positions(vehicle_ids: list[uuid.UUID]) -> dict[uuid.UUID, dict | None]:
    """Latest position for many vehicles in one Redis round trip (falls back per vehicle to the DB if Redis is down)."""
    if not vehicle_ids:
        return {}
    try:
        pipe = _redis().pipeline(transaction=False)
        for v in vehicle_ids:
            pipe.hget(f"vpos:{v}", "data")
        raws = pipe.execute()
    except Exception:  # noqa: BLE001
        return {v: latest_position(v) for v in vehicle_ids}
    now = _now()
    out: dict[uuid.UUID, dict | None] = {}
    for v, raw in zip(vehicle_ids, raws, strict=True):
        if raw:
            d = json.loads(raw)
            d["age_seconds"] = int((now - datetime.fromisoformat(d["recorded_at"])).total_seconds())
            out[v] = d
        else:
            out[v] = None
    return out


def fleet_positions(db: Session, org_id: uuid.UUID | None) -> list[dict]:
    """Control-tower snapshot: one query for vehicles, one for their open trips (+ shipments/drivers), one Redis
    pipeline for positions, regardless of fleet size."""
    from roados.modules.dispatch.models import Trip
    from roados.modules.drivers.models import Driver
    from roados.modules.fleet.models import Vehicle
    from roados.modules.organizations.models import Organization
    from roados.modules.shipments.models import Shipment

    q = select(Vehicle, Organization.name).join(Organization, Organization.id == Vehicle.org_id)
    if org_id:
        q = q.where(Vehicle.org_id == org_id)
    vehicles = db.execute(q.order_by(Vehicle.fleet_code)).all()
    ids = [v.id for v, _ in vehicles]
    rows = db.execute(
        select(Trip, Shipment, Driver)
        .join(Shipment, Shipment.id == Trip.shipment_id)
        .outerjoin(Driver, Driver.id == Trip.driver_id)
        .where(Trip.vehicle_id.in_(ids), Trip.status.in_(("ASSIGNED", "ACCEPTED", "IN_PROGRESS", "PAUSED")))
    ).all() if ids else []
    trips = {t.vehicle_id: (t, s, d) for t, s, d in rows}
    positions = latest_positions(ids)
    out = []
    for v, org_name in vehicles:
        item: dict[str, Any] = {"vehicle_id": v.id, "fleet_code": v.fleet_code, "registration_number": v.registration_number,
                                "category": v.category, "status": v.status, "org_id": v.org_id, "org_name": org_name,
                                "position": positions.get(v.id), "home_location": to_latlon(v.home_location), "trip": None}
        if v.id in trips:
            trip, s, d = trips[v.id]
            item["trip"] = {"id": trip.id, "reference": trip.reference, "status": trip.status, "eta_at": trip.eta_at,
                            "eta_basis": trip.eta_basis, "progress_pct": trip.progress_pct,
                            "delay_minutes": trip.delay_minutes, "driver": d.full_name if d else None,
                            "shipment_reference": s.reference, "shipment_status": s.status,
                            "pickup_city": s.pickup_city, "delivery_city": s.delivery_city,
                            "pickup_location": to_latlon(s.pickup_location),
                            "delivery_location": to_latlon(s.delivery_location)}
        out.append(item)
    return out


def history(db: Session, vehicle_id: uuid.UUID, *, trip_id: uuid.UUID | None, since: datetime | None,
            until: datetime | None, max_points: int = 2000) -> list[dict]:
    where = ["vehicle_id = :v"]
    params: dict[str, Any] = {"v": vehicle_id, "n": max_points}
    if trip_id:
        where.append("trip_id = :t")
        params["t"] = trip_id
    if since:
        where.append("recorded_at >= :s")
        params["s"] = since
    if until:
        where.append("recorded_at <= :u")
        params["u"] = until
    if not (trip_id or since):
        where.append("recorded_at >= now() - interval '24 hours'")
    sql = f"""
        WITH pts AS (SELECT recorded_at, ST_Y(location::geometry) lat, ST_X(location::geometry) lon, speed_kph, source,
                            is_late, row_number() OVER (ORDER BY recorded_at) rn, count(*) OVER () total
                     FROM vehicle_locations WHERE {' AND '.join(where)})
        SELECT * FROM pts WHERE rn % GREATEST(1, ceil(total::numeric / :n)::int) = 0 OR rn = total ORDER BY recorded_at"""  # noqa: S608
    return [{"recorded_at": r.recorded_at, "lat": r.lat, "lon": r.lon,
             "speed_kph": float(r.speed_kph) if r.speed_kph is not None else None, "source": r.source,
             "is_late": r.is_late} for r in db.execute(text(sql), params)]


def simulation_active(db: Session, org_id: uuid.UUID | None) -> dict:
    q = "SELECT count(DISTINCT vehicle_id) FROM vehicle_locations WHERE source='SIMULATED' AND received_at > now() - interval '5 minutes'"
    params: dict[str, Any] = {}
    if org_id:
        q += " AND org_id = :o"
        params["o"] = org_id
    n = int(db.execute(text(q), params).scalar_one())
    runs = int(db.execute(text("SELECT count(*) FROM simulation_runs WHERE status IN ('PENDING','RUNNING')"  # noqa: S608
                               + (" AND org_id = :o" if org_id else "")), params).scalar_one())
    return {"simulation_active": n > 0 or runs > 0, "simulated_vehicles_last_5_min": n, "open_simulation_runs": runs}


def register_device(db: Session, org_id: uuid.UUID, vehicle_id: uuid.UUID, identifier: str, provider: str,
                    simulated: bool) -> TrackingDevice:
    d = db.execute(select(TrackingDevice).where(TrackingDevice.vehicle_id == vehicle_id)).scalar_one_or_none()
    if d is None:
        d = TrackingDevice(org_id=org_id, vehicle_id=vehicle_id, device_identifier=identifier, provider=provider,
                           is_simulated=simulated)
        db.add(d)
    return d

