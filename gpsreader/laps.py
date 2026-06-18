from __future__ import annotations

from collections import defaultdict
from typing import Iterable, Optional

from .geo import METERS_PER_SECOND_TO_MPH, haversine_meters, segments_intersect
from .models import ASSUMED_SAMPLE_INTERVAL_SECONDS, GPSPoint


MAX_REASONABLE_IMPLIED_SPEED_MPH = 500


def format_lap_time(seconds: Optional[float]) -> str:
    if seconds is None:
        return "N/A"

    minutes, seconds = divmod(seconds, 60)
    if minutes:
        return f"{int(minutes)}:{seconds:05.2f}"
    return f"{seconds:.2f}s"


def lap_color(lap: int) -> str:
    colors = [
        "#e03131",
        "#f08c00",
        "#1971c2",
        "#2f9e44",
        "#9c36b5",
        "#0ca678",
        "#343a40",
        "#c2255c",
        "#5f3dc4",
    ]
    return colors[lap % len(colors)]


def seconds_between_us(
    start_timestamp_us: Optional[int],
    end_timestamp_us: Optional[int],
) -> Optional[float]:
    if start_timestamp_us is None or end_timestamp_us is None:
        return None
    if end_timestamp_us < start_timestamp_us:
        return None
    return (end_timestamp_us - start_timestamp_us) / 1_000_000


def effective_seconds_between(first: GPSPoint, second: GPSPoint) -> Optional[float]:
    if first.mcu_time_us is not None and second.mcu_time_us is not None:
        return seconds_between_us(first.mcu_time_us, second.mcu_time_us)

    if first.sequence <= second.sequence:
        return (second.sequence - first.sequence) * ASSUMED_SAMPLE_INTERVAL_SECONDS

    return None


def point_average_speed(points: Iterable[GPSPoint]) -> float:
    point_list = list(points)
    if not point_list:
        return 0.0
    return sum(point.speed_mph for point in point_list) / len(point_list)


def time_weighted_average_speed(points: list[GPSPoint]) -> float:
    weighted_speed = 0.0
    elapsed_time = 0.0

    for previous, current in zip(points, points[1:]):
        duration = effective_seconds_between(previous, current)
        if not duration:
            continue

        weighted_speed += ((previous.speed_mph + current.speed_mph) / 2) * duration
        elapsed_time += duration

    if elapsed_time:
        return weighted_speed / elapsed_time
    return point_average_speed(points)


def is_valid_coordinate(point: GPSPoint) -> bool:
    return -90 <= point.lat <= 90 and -180 <= point.lon <= 180


def implied_speed_mph(previous: GPSPoint, current: GPSPoint, elapsed_seconds: float) -> float:
    distance_meters = haversine_meters(previous, current)
    return (distance_meters / elapsed_seconds) * METERS_PER_SECOND_TO_MPH


def is_plausible_next_point(previous: Optional[GPSPoint], current: GPSPoint) -> bool:
    if not is_valid_coordinate(current):
        return False

    if previous is None:
        return True

    elapsed_seconds = effective_seconds_between(previous, current)
    if elapsed_seconds is None:
        return True

    if elapsed_seconds <= 0:
        return haversine_meters(previous, current) == 0

    return implied_speed_mph(previous, current, elapsed_seconds) <= MAX_REASONABLE_IMPLIED_SPEED_MPH


def filter_implausible_points(points: list[GPSPoint]) -> tuple[list[GPSPoint], list[GPSPoint]]:
    filtered_points: list[GPSPoint] = []
    rejected_points: list[GPSPoint] = []

    for point in points:
        previous = filtered_points[-1] if filtered_points else None
        if is_plausible_next_point(previous, point):
            filtered_points.append(point)
        else:
            rejected_points.append(point)

    return filtered_points, rejected_points


def assign_laps(
    gps_data: list[GPSPoint],
    start_finish: tuple[tuple[float, float], tuple[float, float]],
) -> list[int]:
    lap = 0
    crossing_timestamps: list[int] = []

    if not gps_data:
        return crossing_timestamps

    gps_data[0].lap = 0
    for index in range(1, len(gps_data)):
        current_point = (gps_data[index].lat, gps_data[index].lon)
        previous_point = (gps_data[index - 1].lat, gps_data[index - 1].lon)
        if segments_intersect(previous_point, current_point, *start_finish):
            lap += 1
            crossing_timestamps.append(gps_data[index].effective_time_us)
        gps_data[index].lap = lap

    return crossing_timestamps


def lap_duration(
    lap: int,
    points: list[GPSPoint],
    max_lap: int,
    crossing_timestamps: list[int],
) -> Optional[float]:
    if not points:
        return None

    if lap == 0 and crossing_timestamps:
        return seconds_between_us(points[0].effective_time_us, crossing_timestamps[0])

    if 0 < lap < len(crossing_timestamps):
        return seconds_between_us(crossing_timestamps[lap - 1], crossing_timestamps[lap])

    if lap == max_lap and lap > 0 and lap - 1 < len(crossing_timestamps):
        return seconds_between_us(crossing_timestamps[lap - 1], points[-1].effective_time_us)

    return seconds_between_us(points[0].effective_time_us, points[-1].effective_time_us)


def lap_start_timestamp(
    lap: int,
    points: list[GPSPoint],
    crossing_timestamps: list[int],
) -> Optional[int]:
    if lap > 0 and lap - 1 < len(crossing_timestamps):
        return crossing_timestamps[lap - 1]
    if points:
        return points[0].effective_time_us
    return None


def lap_points_for_stats(
    points_by_lap: dict[int, list[GPSPoint]],
    lap: int,
    max_lap: int,
) -> list[GPSPoint]:
    points = list(points_by_lap[lap])
    if lap < max_lap and points_by_lap.get(lap + 1):
        points.append(points_by_lap[lap + 1][0])
    return points


def build_lap_stats(
    gps_data: list[GPSPoint],
    crossing_timestamps: list[int],
) -> list[dict]:
    points_by_lap: dict[int, list[GPSPoint]] = defaultdict(list)
    for point in gps_data:
        points_by_lap[point.lap].append(point)

    if not points_by_lap:
        return []

    max_lap = max(points_by_lap)
    stats = []
    for lap, points in sorted(points_by_lap.items()):
        stat_points = lap_points_for_stats(points_by_lap, lap, max_lap)
        duration = lap_duration(lap, stat_points, max_lap, crossing_timestamps)

        if lap == 0 and max_lap > 0:
            label = "Out lap"
            status = "before first crossing"
        else:
            label = f"Lap {lap}"
            status = "complete"

        if lap == max_lap and max_lap > 0:
            status = "incomplete"

        stats.append(
            {
                "lap": lap,
                "label": label,
                "status": status,
                "duration": duration,
                "avg_speed": time_weighted_average_speed(stat_points),
                "color": lap_color(lap),
                "start_timestamp": lap_start_timestamp(lap, stat_points, crossing_timestamps),
                "points": stat_points,
                "start_sequence": stat_points[0].sequence if stat_points else None,
                "end_sequence": stat_points[-1].sequence if stat_points else None,
            }
        )

    return stats
