"""Routing: route calculation, alternatives and ETA estimates.

Providers:
* OsrmProvider   - real road network (OpenStreetMap) via an OSRM server (OSRM_URL). OSRM's car profile durations are
                   scaled by TRUCK_DURATION_FACTOR for heavy vehicles.
* CorridorProvider - built-in approximate corridor graph (see pakistan.py), used when OSRM is not configured or fails.

Every result states `provider`, `geometry_quality` and `eta_basis`. ETAs are ROUTING_ESTIMATEs: no live traffic data
is used anywhere in RoadOS.
"""
from __future__ import annotations

import hashlib
import heapq
import json
import logging
from dataclasses import asdict, dataclass, field
from functools import lru_cache

import httpx

from roados.config import get_settings
from roados.modules.routing.pakistan import EDGES, NODES, ROAD_CLASS_SPEED_KPH, city_lookup
from roados.platform.errors import ValidationFailed
from roados.platform.geo import haversine_m, polyline_length_m

log = logging.getLogger(__name__)

TRUCK_DURATION_FACTOR = 1.25
ETA_BASIS = "ROUTING_ESTIMATE"


@dataclass
class Route:
    provider: str
    geometry_quality: str  # ROAD_NETWORK | APPROXIMATE_CORRIDOR
    coordinates: list[tuple[float, float]]  # (lat, lon)
    distance_m: int
    duration_s: int
    summary: str
    eta_basis: str = ETA_BASIS
    via: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        d = asdict(self)
        d["coordinates"] = [[round(a, 6), round(b, 6)] for a, b in self.coordinates]
        return d


# ------------------------------------------------------------------------------------------ corridor provider
@dataclass
class _Edge:
    to: str
    road_class: str
    label: str
    coords: list[tuple[float, float]]
    length_m: float


@lru_cache
def _graph() -> dict[str, list[_Edge]]:
    g: dict[str, list[_Edge]] = {k: [] for k in NODES}
    for a, b, cls, label, waypoints in EDGES:
        coords = [(NODES[a][1], NODES[a][2]), *waypoints, (NODES[b][1], NODES[b][2])]
        length = polyline_length_m(coords)
        g[a].append(_Edge(b, cls, label, coords, length))
        g[b].append(_Edge(a, cls, label, list(reversed(coords)), length))
    return g


def _edge_cost(e: _Edge) -> float:
    return e.length_m / (ROAD_CLASS_SPEED_KPH[e.road_class] / 3.6)


def _nearest_node(lat: float, lon: float) -> tuple[str, float]:
    return min(((code, haversine_m(lat, lon, n[1], n[2])) for code, n in NODES.items()), key=lambda x: x[1])


def _dijkstra(src: str, dst: str, penalties: dict[tuple[str, str], float]) -> list[tuple[str, _Edge]] | None:
    g = _graph()
    dist = {src: 0.0}
    prev: dict[str, tuple[str, _Edge]] = {}
    pq = [(0.0, src)]
    while pq:
        d, u = heapq.heappop(pq)
        if u == dst:
            break
        if d > dist.get(u, float("inf")):
            continue
        for e in g[u]:
            nd = d + _edge_cost(e) * penalties.get((u, e.to), 1.0)
            if nd < dist.get(e.to, float("inf")):
                dist[e.to] = nd
                prev[e.to] = (u, e)
                heapq.heappush(pq, (nd, e.to))
    if dst not in dist:
        return None
    path: list[tuple[str, _Edge]] = []
    node = dst
    while node != src:
        p, e = prev[node]
        path.append((p, e))
        node = p
    return list(reversed(path))


def _connector(lat: float, lon: float, node: str, inbound: bool) -> tuple[list[tuple[float, float]], float]:
    n = (NODES[node][1], NODES[node][2])
    coords = [n, (lat, lon)] if inbound else [(lat, lon), n]
    return coords, haversine_m(lat, lon, *n)


def corridor_routes(o_lat: float, o_lon: float, d_lat: float, d_lon: float, alternatives: int = 2) -> list[Route]:
    src, src_off = _nearest_node(o_lat, o_lon)
    dst, dst_off = _nearest_node(d_lat, d_lon)
    if src_off > 80_000 or dst_off > 80_000:
        raise ValidationFailed("Location is outside the built-in corridor coverage (enable OSRM for full coverage)",
                               code="ROUTE_OUT_OF_COVERAGE")
    results: list[Route] = []
    penalties: dict[tuple[str, str], float] = {}
    seen: set[tuple[str, ...]] = set()
    for _ in range(alternatives + 1 if src != dst else 1):
        path = _dijkstra(src, dst, penalties) if src != dst else []
        if path is None:
            break
        key = tuple(e.to for _, e in path)
        if key in seen:
            break
        seen.add(key)
        coords: list[tuple[float, float]] = []
        duration = 0.0
        labels: list[str] = []
        c, length = _connector(o_lat, o_lon, src, inbound=False)
        coords.extend(c)
        duration += length / (ROAD_CLASS_SPEED_KPH["URBAN"] / 3.6)
        for _, e in path:
            coords.extend(e.coords[1:])
            duration += _edge_cost(e)
            if not labels or labels[-1] != e.label:
                labels.append(e.label)
        c, length = _connector(d_lat, d_lon, dst, inbound=True)
        coords.extend(c[1:])
        duration += length / (ROAD_CLASS_SPEED_KPH["URBAN"] / 3.6)
        coords = [p for i, p in enumerate(coords) if i == 0 or p != coords[i - 1]]
        via = [NODES[src][0]] + [NODES[e.to][0] for _, e in path]
        results.append(Route(
            provider="roados-corridor-graph", geometry_quality="APPROXIMATE_CORRIDOR", coordinates=coords,
            distance_m=int(polyline_length_m(coords)), duration_s=int(duration),
            summary=" / ".join(labels) if labels else "Local", via=via,
            notes=["Approximate corridor geometry (not road-accurate). Enable OSRM for road-network routing.",
                   "Duration uses planning speeds for loaded trucks; no live traffic."],
        ))
        for u, e in path:  # discourage reuse to find a genuinely different alternative
            penalties[(u, e.to)] = penalties.get((u, e.to), 1.0) * 3.0
            penalties[(e.to, u)] = penalties.get((e.to, u), 1.0) * 3.0
    if not results:
        raise ValidationFailed("No route found between these locations", code="ROUTE_NOT_FOUND")
    return results


# ------------------------------------------------------------------------------------------------- OSRM
def osrm_routes(o_lat: float, o_lon: float, d_lat: float, d_lon: float, alternatives: int = 2) -> list[Route]:
    base = get_settings().osrm_url
    url = (f"{base.rstrip('/')}/route/v1/driving/{o_lon:.6f},{o_lat:.6f};{d_lon:.6f},{d_lat:.6f}"  # type: ignore[union-attr]
           f"?alternatives={alternatives if alternatives else 'false'}&overview=full&geometries=geojson&steps=false")
    resp = httpx.get(url, timeout=10.0)
    resp.raise_for_status()
    body = resp.json()
    if body.get("code") != "Ok":
        raise ValidationFailed(f"Routing engine could not route: {body.get('code')}", code="ROUTE_NOT_FOUND")
    out = []
    for r in body["routes"]:
        coords = [(lat, lon) for lon, lat in r["geometry"]["coordinates"]]
        out.append(Route(
            provider="osrm", geometry_quality="ROAD_NETWORK", coordinates=coords, distance_m=int(r["distance"]),
            duration_s=int(r["duration"] * TRUCK_DURATION_FACTOR),
            summary=r.get("legs", [{}])[0].get("summary") or "OSRM route",
            notes=[f"OpenStreetMap road network via OSRM; car-profile duration x{TRUCK_DURATION_FACTOR} for trucks;"
                   " no live traffic."],
        ))
    return out


# ------------------------------------------------------------------------------------------------ facade
def _cache_key(*parts: object) -> str:
    return "route:" + hashlib.sha1(json.dumps(parts).encode()).hexdigest()  # noqa: S324 - cache key only


def calculate_routes(o_lat: float, o_lon: float, d_lat: float, d_lon: float, alternatives: int = 2) -> list[Route]:
    """Primary route first, then up to `alternatives` alternatives. Cached in Redis for 6 hours."""
    from roados.platform.redis_client import get_redis

    key = _cache_key(round(o_lat, 4), round(o_lon, 4), round(d_lat, 4), round(d_lon, 4), alternatives,
                     bool(get_settings().osrm_url))
    try:
        cached = get_redis().get(key)
        if cached:
            return [Route(**{**r, "coordinates": [tuple(c) for c in r["coordinates"]]}) for r in json.loads(cached)]
    except Exception:  # noqa: BLE001 - cache is optional
        pass
    routes: list[Route] | None = None
    if get_settings().osrm_url:
        try:
            routes = osrm_routes(o_lat, o_lon, d_lat, d_lon, alternatives)
        except Exception as e:  # noqa: BLE001
            log.warning("osrm_failed_falling_back", extra={"error": repr(e)})
    if not routes:
        routes = corridor_routes(o_lat, o_lon, d_lat, d_lon, alternatives)
    try:
        get_redis().setex(key, 6 * 3600, json.dumps([r.to_dict() for r in routes]))
    except Exception:  # noqa: BLE001
        pass
    return routes


def primary_route(o_lat: float, o_lon: float, d_lat: float, d_lon: float) -> Route:
    return calculate_routes(o_lat, o_lon, d_lat, d_lon, alternatives=0)[0]


def city_center(city: str) -> tuple[float, float] | None:
    return city_lookup().get(city.strip().lower())


def known_cities() -> list[dict]:
    return sorted(({"code": code, "name": n[0], "lat": n[1], "lon": n[2], "province": n[3]}
                   for code, n in NODES.items()), key=lambda c: c["name"])


def provider_status() -> dict:
    url = get_settings().osrm_url
    status = {"osrm_configured": bool(url), "osrm_reachable": False, "fallback": "roados-corridor-graph",
              "eta_basis": ETA_BASIS, "live_traffic": False}
    if url:
        try:
            r = httpx.get(f"{url.rstrip('/')}/route/v1/driving/67.0,24.86;68.35,25.39?overview=false", timeout=3)
            status["osrm_reachable"] = r.status_code == 200
        except Exception:  # noqa: BLE001
            pass
    return status
