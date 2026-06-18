from __future__ import annotations

import math
from typing import Protocol, Tuple, Union


EARTH_RADIUS_METERS = 6_371_008.8
METERS_PER_SECOND_TO_MPH = 2.2369362921

Coordinate = Tuple[float, float]


class HasLatLon(Protocol):
    lat: float
    lon: float


LatLonLike = Union[Coordinate, HasLatLon]


def lat_lon(value: LatLonLike) -> Coordinate:
    if hasattr(value, "lat") and hasattr(value, "lon"):
        return float(value.lat), float(value.lon)
    return float(value[0]), float(value[1])


def haversine_meters(first: LatLonLike, second: LatLonLike) -> float:
    first_lat, first_lon = lat_lon(first)
    second_lat, second_lon = lat_lon(second)

    lat1 = math.radians(first_lat)
    lat2 = math.radians(second_lat)
    delta_lat = math.radians(second_lat - first_lat)
    delta_lon = math.radians(second_lon - first_lon)

    a = (
        math.sin(delta_lat / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin(delta_lon / 2) ** 2
    )
    a = min(1, max(0, a))
    return 2 * EARTH_RADIUS_METERS * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def line_midpoint(first: LatLonLike, second: LatLonLike) -> Coordinate:
    lat1, lon1 = lat_lon(first)
    lat2, lon2 = lat_lon(second)
    return (lat1 + lat2) / 2, (lon1 + lon2) / 2


def _local_xy(value: LatLonLike, origin_lat: float, origin_lon: float) -> tuple[float, float]:
    point_lat, point_lon = lat_lon(value)
    meters_per_degree_lat = 111_320
    meters_per_degree_lon = 111_320 * math.cos(math.radians(origin_lat))
    return (
        (point_lon - origin_lon) * meters_per_degree_lon,
        (point_lat - origin_lat) * meters_per_degree_lat,
    )


def distance_point_to_segment_meters(
    point: LatLonLike,
    segment_start: LatLonLike,
    segment_end: LatLonLike,
) -> float:
    start_lat, start_lon = lat_lon(segment_start)
    end_lat, end_lon = lat_lon(segment_end)
    origin_lat = (start_lat + end_lat) / 2
    origin_lon = (start_lon + end_lon) / 2

    px, py = _local_xy(point, origin_lat, origin_lon)
    ax, ay = _local_xy(segment_start, origin_lat, origin_lon)
    bx, by = _local_xy(segment_end, origin_lat, origin_lon)

    dx = bx - ax
    dy = by - ay
    length_squared = dx * dx + dy * dy
    if length_squared == 0:
        return math.hypot(px - ax, py - ay)

    t = ((px - ax) * dx + (py - ay) * dy) / length_squared
    t = max(0, min(1, t))
    projection_x = ax + t * dx
    projection_y = ay + t * dy
    return math.hypot(px - projection_x, py - projection_y)


def _as_xy(point: LatLonLike) -> tuple[float, float]:
    point_lat, point_lon = lat_lon(point)
    return point_lon, point_lat


def _orientation(a: LatLonLike, b: LatLonLike, c: LatLonLike) -> float:
    ax, ay = _as_xy(a)
    bx, by = _as_xy(b)
    cx, cy = _as_xy(c)
    return (by - ay) * (cx - bx) - (bx - ax) * (cy - by)


def _on_segment(a: LatLonLike, b: LatLonLike, c: LatLonLike) -> bool:
    ax, ay = _as_xy(a)
    bx, by = _as_xy(b)
    cx, cy = _as_xy(c)
    return (
        min(ax, cx) <= bx <= max(ax, cx)
        and min(ay, cy) <= by <= max(ay, cy)
    )


def segments_intersect(
    first_start: LatLonLike,
    first_end: LatLonLike,
    second_start: LatLonLike,
    second_end: LatLonLike,
) -> bool:
    o1 = _orientation(first_start, first_end, second_start)
    o2 = _orientation(first_start, first_end, second_end)
    o3 = _orientation(second_start, second_end, first_start)
    o4 = _orientation(second_start, second_end, first_end)

    epsilon = 1e-12
    if abs(o1) <= epsilon and _on_segment(first_start, second_start, first_end):
        return True
    if abs(o2) <= epsilon and _on_segment(first_start, second_end, first_end):
        return True
    if abs(o3) <= epsilon and _on_segment(second_start, first_start, second_end):
        return True
    if abs(o4) <= epsilon and _on_segment(second_start, first_end, second_end):
        return True

    return (o1 > 0) != (o2 > 0) and (o3 > 0) != (o4 > 0)
