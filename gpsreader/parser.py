from __future__ import annotations

from typing import Optional

from .models import GPSPoint, ParsedLine


def parse_gps_csv_line(line: str, sequence: int = 0) -> Optional[GPSPoint]:
    parts = [part.strip() for part in line.split(",")]
    if len(parts) < 5 or parts[0] != "GPS":
        return None

    try:
        mcu_time_us = None
        if len(parts) > 5 and parts[5]:
            mcu_time_us = int(float(parts[5]))

        return GPSPoint(
            lat=float(parts[1]),
            lon=float(parts[2]),
            speed_mph=float(parts[3]),
            rpm=float(parts[4]),
            mcu_time_us=mcu_time_us,
            raw_line=line,
            sequence=sequence,
        )
    except (IndexError, ValueError):
        return None


def parse_nmea_gngga_line(line: str, sequence: int = 0) -> Optional[GPSPoint]:
    if not line.startswith("$GNGGA"):
        return None

    parts = line.split(",")
    if len(parts) < 6:
        return None

    try:
        raw_lat = parts[2]
        lat_dir = parts[3]
        raw_lon = parts[4]
        lon_dir = parts[5]
        if not raw_lat or not raw_lon:
            return None

        lat_deg = float(raw_lat[:2])
        lat_min = float(raw_lat[2:])
        lon_deg = float(raw_lon[:3])
        lon_min = float(raw_lon[3:])

        lat = lat_deg + (lat_min / 60)
        lon = lon_deg + (lon_min / 60)

        if lat_dir == "S":
            lat = -lat
        if lon_dir == "W":
            lon = -lon

        return GPSPoint(
            lat=lat,
            lon=lon,
            speed_mph=0.0,
            rpm=0.0,
            raw_line=line,
            sequence=sequence,
        )
    except ValueError:
        return None


def parse_line(line: str, sequence: int = 0) -> ParsedLine:
    raw_line = line.rstrip("\n")
    stripped = raw_line.strip()

    if not stripped:
        return ParsedLine(kind="blank", raw_line=raw_line)

    if stripped == "BOOT":
        return ParsedLine(
            kind="event",
            raw_line=raw_line,
            event_type="boot",
            message="BOOT",
        )

    if stripped == "DISPLAY OK":
        return ParsedLine(
            kind="event",
            raw_line=raw_line,
            event_type="display_ok",
            message="DISPLAY OK",
        )

    gps_point = parse_gps_csv_line(stripped, sequence)
    if gps_point is not None:
        return ParsedLine(kind="gps", raw_line=raw_line, point=gps_point)

    nmea_point = parse_nmea_gngga_line(stripped, sequence)
    if nmea_point is not None:
        return ParsedLine(kind="gps", raw_line=raw_line, point=nmea_point)

    return ParsedLine(
        kind="event",
        raw_line=raw_line,
        event_type="unknown",
        message=stripped,
    )
