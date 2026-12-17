"""Geographically coherent motion along a route polyline with configurable behaviour profiles."""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

R = 6_371_008.8


def hav(a: tuple[float, float], b: tuple[float, float]) -> float:
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    dp, dl = p2 - p1, math.radians(b[1] - a[1])
    return 2 * R * math.asin(math.sqrt(math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2))


def bearing(a: tuple[float, float], b: tuple[float, float]) -> float:
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    dl = math.radians(b[1] - a[1])
    return (math.degrees(math.atan2(math.sin(dl) * math.cos(p2),
                                    math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl))) + 360) % 360


def offset(p: tuple[float, float], brg: float, meters: float) -> tuple[float, float]:
    d = meters / R
    b = math.radians(brg)
    lat1, lon1 = math.radians(p[0]), math.radians(p[1])
    lat2 = math.asin(math.sin(lat1) * math.cos(d) + math.cos(lat1) * math.sin(d) * math.cos(b))
    lon2 = lon1 + math.atan2(math.sin(b) * math.sin(d) * math.cos(lat1), math.cos(d) - math.sin(lat1) * math.sin(lat2))
    return math.degrees(lat2), math.degrees(lon2)


PROFILES = {
    "NORMAL_HIGHWAY": dict(base=(62, 80), slow=None, stops=0, deviation=False, breakdown_at=None, start_at=0.0),
    "URBAN_CONGESTION": dict(base=(12, 35), slow=None, stops=2, deviation=False, breakdown_at=None, start_at=0.0),
    "TRAFFIC_DELAYS": dict(base=(55, 75), slow=((0.25, 0.45), (4, 12)), stops=0, deviation=False, breakdown_at=None, start_at=0.0),
    "UNEXPECTED_STOPS": dict(base=(55, 75), slow=None, stops=3, deviation=False, breakdown_at=None, start_at=0.0),
    "ROUTE_DEVIATION": dict(base=(55, 75), slow=None, stops=0, deviation=True, breakdown_at=None, start_at=0.0),
    "BREAKDOWN": dict(base=(55, 75), slow=None, stops=0, deviation=False, breakdown_at=0.55, start_at=0.0),
    "DELIVERY_ARRIVAL": dict(base=(35, 55), slow=None, stops=0, deviation=False, breakdown_at=None, start_at=0.92),
}


@dataclass
class Vehicle:
    route: list[tuple[float, float]]
    profile: str = "NORMAL_HIGHWAY"
    seed: int | None = None
    start_fraction: float = 0.0
    cum: list[float] = field(default_factory=list)
    s: float = 0.0  # metres along route
    stop_left_s: float = 0.0
    broken: bool = False
    stops_at: list[float] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.rng = random.Random(self.seed)
        self.cfg = PROFILES[self.profile]
        self.cum = [0.0]
        for i in range(1, len(self.route)):
            self.cum.append(self.cum[-1] + hav(self.route[i - 1], self.route[i]))
        self.total = self.cum[-1]
        self.s = self.total * max(self.cfg["start_at"], self.start_fraction)
        self.stops_at = sorted(self.rng.uniform(0.15, 0.85) for _ in range(self.cfg["stops"]))

    @property
    def progress(self) -> float:
        return 0.0 if self.total == 0 else min(1.0, self.s / self.total)

    @property
    def done(self) -> bool:
        return self.s >= self.total or self.broken

    def _pos_at(self, s: float) -> tuple[tuple[float, float], float]:
        s = max(0.0, min(s, self.total))
        lo, hi = 0, len(self.cum) - 1
        while lo < hi - 1:
            mid = (lo + hi) // 2
            if self.cum[mid] <= s:
                lo = mid
            else:
                hi = mid
        seg = self.cum[hi] - self.cum[lo]
        f = 0 if seg == 0 else (s - self.cum[lo]) / seg
        a, b = self.route[lo], self.route[hi]
        return (a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f), bearing(a, b)

    def step(self, sim_dt: float) -> dict:
        """Advance by sim_dt simulated seconds; returns the reported position and telemetry."""
        cfg = self.cfg
        p = self.progress
        speed = 0.0
        telemetry: dict = {"profile": self.profile}
        if cfg["breakdown_at"] is not None and p >= cfg["breakdown_at"]:
            self.broken = True
            telemetry.update(engine_status="FAULT", dtc="P0087 fuel rail pressure low")
        elif self.stop_left_s > 0:
            self.stop_left_s -= sim_dt
            telemetry["event"] = "STOPPED"
        else:
            if self.stops_at and p >= self.stops_at[0]:
                self.stops_at.pop(0)
                self.stop_left_s = self.rng.uniform(25, 40) * 60  # long unscheduled stop (stationary detection)
            lo, hi = cfg["base"]
            speed = self.rng.uniform(lo, hi)
            if cfg["slow"] and cfg["slow"][0][0] <= p <= cfg["slow"][0][1]:
                speed = self.rng.uniform(*cfg["slow"][1])
                telemetry["event"] = "CONGESTION"
            self.s = min(self.total, self.s + speed / 3.6 * sim_dt)
        pos, brg = self._pos_at(self.s)
        if cfg["deviation"] and 0.35 <= p <= 0.5:
            # leave the planned route sideways (up to ~5 km) and rejoin later
            off = math.sin((p - 0.35) / 0.15 * math.pi) * 5000
            pos = offset(pos, (brg + 90) % 360, off)
            telemetry["event"] = "OFF_ROUTE"
        acc = self.rng.uniform(4, 14)
        jitter = offset(pos, self.rng.uniform(0, 360), self.rng.uniform(0, acc / 2))
        return {"lat": round(jitter[0], 6), "lon": round(jitter[1], 6), "speed_kph": round(speed, 1),
                "heading": round(brg, 1), "accuracy_m": round(acc, 1), "telemetry": telemetry}
