"""Geospatial helpers (WGS84). PostGIS stores geography(POINT/LINESTRING, 4326)."""
from __future__ import annotations

import math
from typing import Any

from geoalchemy2.elements import WKBElement, WKTElement
from geoalchemy2.shape import to_shape
from pydantic import BaseModel, Field

EARTH_RADIUS_M = 6_371_008.8


class LatLon(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)


def point(lat: float, lon: float) -> WKTElement:
    return WKTElement(f"POINT({lon:.7f} {lat:.7f})", srid=4326)


def linestring(coords: list[tuple[float, float]]) -> WKTElement:
    """coords are (lat, lon)."""
    return WKTElement("LINESTRING(" + ", ".join(f"{lon:.6f} {lat:.6f}" for lat, lon in coords) + ")", srid=4326)


def to_latlon(value: Any) -> LatLon | None:
    if value is None:
        return None
    if isinstance(value, WKBElement | WKTElement):
        shp = to_shape(value)
        return LatLon(lat=shp.y, lon=shp.x)
    return None


def line_coords(value: Any) -> list[tuple[float, float]]:
    """Returns (lat, lon) pairs of a stored linestring."""
    if value is None:
        return []
    shp = to_shape(value)
    return [(y, x) for x, y in shp.coords]


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_RADIUS_M * math.asin(math.sqrt(a))


def bearing_deg(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dl = math.radians(lon2 - lon1)
    x = math.sin(dl) * math.cos(p2)
    y = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return (math.degrees(math.atan2(x, y)) + 360) % 360


def interpolate(lat1: float, lon1: float, lat2: float, lon2: float, f: float) -> tuple[float, float]:
    return lat1 + (lat2 - lat1) * f, lon1 + (lon2 - lon1) * f


def polyline_length_m(coords: list[tuple[float, float]]) -> float:
    return sum(haversine_m(*coords[i], *coords[i + 1]) for i in range(len(coords) - 1))


def point_to_polyline(lat: float, lon: float, coords: list[tuple[float, float]]) -> tuple[float, float]:
    """Distance (m) from a point to a polyline and the distance along the polyline (m) of the closest point.
    Local equirectangular projection per segment: accurate to well under GPS error at trucking scales."""
    best_d, best_along, along = float("inf"), 0.0, 0.0
    for i in range(len(coords) - 1):
        (a_lat, a_lon), (b_lat, b_lon) = coords[i], coords[i + 1]
        k = math.cos(math.radians((a_lat + b_lat) / 2))
        ax, ay = a_lon * k, a_lat
        bx, by = b_lon * k, b_lat
        px, py = lon * k, lat
        dx, dy = bx - ax, by - ay
        seg2 = dx * dx + dy * dy
        t = 0.0 if seg2 == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / seg2))
        c_lat, c_lon = a_lat + (b_lat - a_lat) * t, a_lon + (b_lon - a_lon) * t
        d = haversine_m(lat, lon, c_lat, c_lon)
        seg_len = haversine_m(a_lat, a_lon, b_lat, b_lon)
        if d < best_d:
            best_d, best_along = d, along + seg_len * t
        along += seg_len
    return best_d, best_along
