from __future__ import annotations

import os
import sqlite3
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable, Optional

from .geo import distance_point_to_segment_meters, line_midpoint
from .laps import assign_laps, build_lap_stats, filter_implausible_points, lap_color
from .models import ASSUMED_SAMPLE_INTERVAL_SECONDS, GPSPoint


DEFAULT_DB_PATH = Path(os.environ.get("GPSREADER_DB", "data/gpsreader.sqlite"))
TRACK_MATCH_RADIUS_METERS = 500


def utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def normalize_iso(value: Optional[str]) -> str:
    if not value:
        return utcnow_iso()

    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).isoformat(timespec="microseconds")


def add_seconds_iso(value: str, seconds: float) -> str:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return (parsed + timedelta(seconds=seconds)).isoformat(timespec="microseconds")


def row_to_dict(row: sqlite3.Row) -> dict:
    return {key: row[key] for key in row.keys()}


class Database:
    def __init__(self, path: Path | str | None = None):
        self.path = Path(path) if path is not None else DEFAULT_DB_PATH

    def connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def initialize(self) -> None:
        with self.connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS tracks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL UNIQUE,
                    description TEXT NOT NULL DEFAULT '',
                    center_lat REAL,
                    center_lon REAL,
                    active INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS timing_lines (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    track_id INTEGER NOT NULL,
                    name TEXT NOT NULL DEFAULT 'Start/finish',
                    kind TEXT NOT NULL DEFAULT 'start_finish',
                    lat1 REAL NOT NULL,
                    lon1 REAL NOT NULL,
                    lat2 REAL NOT NULL,
                    lon2 REAL NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY (track_id) REFERENCES tracks(id) ON DELETE CASCADE,
                    UNIQUE(track_id, kind)
                );

                CREATE TABLE IF NOT EXISTS sessions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    track_id INTEGER,
                    name TEXT,
                    source TEXT NOT NULL DEFAULT 'manual',
                    status TEXT NOT NULL DEFAULT 'complete',
                    started_at TEXT NOT NULL,
                    ended_at TEXT,
                    first_mcu_time_us INTEGER,
                    notes TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY (track_id) REFERENCES tracks(id) ON DELETE SET NULL
                );

                CREATE TABLE IF NOT EXISTS gps_points (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id INTEGER NOT NULL,
                    sequence INTEGER NOT NULL,
                    lat REAL NOT NULL,
                    lon REAL NOT NULL,
                    speed_mph REAL NOT NULL,
                    rpm REAL NOT NULL,
                    mcu_time_us INTEGER,
                    sample_time_utc TEXT,
                    raw_line TEXT NOT NULL DEFAULT '',
                    lap_number INTEGER,
                    valid INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE,
                    UNIQUE(session_id, sequence)
                );

                CREATE TABLE IF NOT EXISTS laps (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id INTEGER NOT NULL,
                    lap_number INTEGER NOT NULL,
                    label TEXT NOT NULL,
                    status TEXT NOT NULL,
                    started_at TEXT,
                    ended_at TEXT,
                    duration_seconds REAL,
                    avg_speed_mph REAL NOT NULL,
                    point_start_sequence INTEGER,
                    point_end_sequence INTEGER,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE,
                    UNIQUE(session_id, lap_number)
                );

                CREATE TABLE IF NOT EXISTS ingest_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id INTEGER,
                    event_type TEXT NOT NULL,
                    message TEXT NOT NULL DEFAULT '',
                    raw_line TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_sessions_started_at ON sessions(started_at);
                CREATE INDEX IF NOT EXISTS idx_points_session_sequence ON gps_points(session_id, sequence);
                CREATE INDEX IF NOT EXISTS idx_laps_session ON laps(session_id);
                """
            )

    def create_track(
        self,
        name: str,
        lat1: float,
        lon1: float,
        lat2: float,
        lon2: float,
        description: str = "",
    ) -> int:
        now = utcnow_iso()
        center_lat, center_lon = line_midpoint((lat1, lon1), (lat2, lon2))
        with self.connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO tracks (name, description, center_lat, center_lon, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (name.strip(), description.strip(), center_lat, center_lon, now, now),
            )
            track_id = int(cursor.lastrowid)
            conn.execute(
                """
                INSERT INTO timing_lines
                    (track_id, name, kind, lat1, lon1, lat2, lon2, created_at, updated_at)
                VALUES (?, 'Start/finish', 'start_finish', ?, ?, ?, ?, ?, ?)
                """,
                (track_id, lat1, lon1, lat2, lon2, now, now),
            )
            return track_id

    def seed_default_track(self) -> int:
        existing = self.get_track_by_name("Default Test Track")
        if existing:
            return int(existing["id"])

        return self.create_track(
            name="Default Test Track",
            lat1=39.51132,
            lon1=-77.12506,
            lat2=39.51122,
            lon2=-77.12504,
            description="Seeded from the original hard-coded start/finish line.",
        )

    def get_track_by_name(self, name: str) -> Optional[dict]:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM tracks WHERE name = ?",
                (name,),
            ).fetchone()
        return row_to_dict(row) if row else None

    def update_timing_line(
        self,
        track_id: int,
        lat1: float,
        lon1: float,
        lat2: float,
        lon2: float,
    ) -> None:
        now = utcnow_iso()
        center_lat, center_lon = line_midpoint((lat1, lon1), (lat2, lon2))
        with self.connect() as conn:
            conn.execute(
                """
                UPDATE tracks
                SET center_lat = ?, center_lon = ?, updated_at = ?
                WHERE id = ?
                """,
                (center_lat, center_lon, now, track_id),
            )
            conn.execute(
                """
                INSERT INTO timing_lines
                    (track_id, name, kind, lat1, lon1, lat2, lon2, created_at, updated_at)
                VALUES (?, 'Start/finish', 'start_finish', ?, ?, ?, ?, ?, ?)
                ON CONFLICT(track_id, kind) DO UPDATE SET
                    lat1 = excluded.lat1,
                    lon1 = excluded.lon1,
                    lat2 = excluded.lat2,
                    lon2 = excluded.lon2,
                    updated_at = excluded.updated_at
                """,
                (track_id, lat1, lon1, lat2, lon2, now, now),
            )

    def _track_from_row(self, row: sqlite3.Row) -> dict:
        track = {
            "id": row["id"],
            "name": row["name"],
            "description": row["description"],
            "center_lat": row["center_lat"],
            "center_lon": row["center_lon"],
            "active": bool(row["active"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "timing_line": None,
        }
        if row["line_id"] is not None:
            track["timing_line"] = {
                "id": row["line_id"],
                "name": row["line_name"],
                "kind": row["line_kind"],
                "lat1": row["lat1"],
                "lon1": row["lon1"],
                "lat2": row["lat2"],
                "lon2": row["lon2"],
            }
        return track

    def list_tracks(self, active_only: bool = False) -> list[dict]:
        where = "WHERE t.active = 1" if active_only else ""
        with self.connect() as conn:
            rows = conn.execute(
                f"""
                SELECT
                    t.*,
                    tl.id AS line_id,
                    tl.name AS line_name,
                    tl.kind AS line_kind,
                    tl.lat1,
                    tl.lon1,
                    tl.lat2,
                    tl.lon2
                FROM tracks t
                LEFT JOIN timing_lines tl
                    ON tl.track_id = t.id AND tl.kind = 'start_finish'
                {where}
                ORDER BY t.name COLLATE NOCASE
                """
            ).fetchall()
        return [self._track_from_row(row) for row in rows]

    def get_track(self, track_id: int) -> Optional[dict]:
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT
                    t.*,
                    tl.id AS line_id,
                    tl.name AS line_name,
                    tl.kind AS line_kind,
                    tl.lat1,
                    tl.lon1,
                    tl.lat2,
                    tl.lon2
                FROM tracks t
                LEFT JOIN timing_lines tl
                    ON tl.track_id = t.id AND tl.kind = 'start_finish'
                WHERE t.id = ?
                """,
                (track_id,),
            ).fetchone()
        return self._track_from_row(row) if row else None

    def get_timing_line(
        self,
        track_id: int,
    ) -> Optional[tuple[tuple[float, float], tuple[float, float]]]:
        track = self.get_track(track_id)
        if not track or not track["timing_line"]:
            return None
        line = track["timing_line"]
        return (line["lat1"], line["lon1"]), (line["lat2"], line["lon2"])

    def create_session(
        self,
        name: Optional[str] = None,
        source: str = "manual",
        started_at: Optional[str] = None,
        track_id: Optional[int] = None,
        status: str = "complete",
        notes: str = "",
    ) -> int:
        now = utcnow_iso()
        normalized_started_at = normalize_iso(started_at)
        with self.connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO sessions
                    (track_id, name, source, status, started_at, notes, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    track_id,
                    name,
                    source,
                    status,
                    normalized_started_at,
                    notes,
                    now,
                    now,
                ),
            )
            return int(cursor.lastrowid)

    def get_session(self, session_id: int) -> Optional[dict]:
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT s.*, t.name AS track_name
                FROM sessions s
                LEFT JOIN tracks t ON t.id = s.track_id
                WHERE s.id = ?
                """,
                (session_id,),
            ).fetchone()
        return row_to_dict(row) if row else None

    def list_sessions(self) -> list[dict]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT
                    s.*,
                    t.name AS track_name,
                    COALESCE(point_counts.point_count, 0) AS point_count,
                    COALESCE(lap_counts.lap_count, 0) AS lap_count
                FROM sessions s
                LEFT JOIN tracks t ON t.id = s.track_id
                LEFT JOIN (
                    SELECT session_id, COUNT(*) AS point_count
                    FROM gps_points
                    GROUP BY session_id
                ) point_counts ON point_counts.session_id = s.id
                LEFT JOIN (
                    SELECT session_id, COUNT(*) AS lap_count
                    FROM laps
                    GROUP BY session_id
                ) lap_counts ON lap_counts.session_id = s.id
                ORDER BY s.started_at DESC, s.id DESC
                """
            ).fetchall()
        return [row_to_dict(row) for row in rows]

    def finish_session(self, session_id: int, ended_at: Optional[str] = None) -> None:
        now = utcnow_iso()
        with self.connect() as conn:
            if ended_at is None:
                row = conn.execute(
                    """
                    SELECT sample_time_utc
                    FROM gps_points
                    WHERE session_id = ? AND sample_time_utc IS NOT NULL
                    ORDER BY sequence DESC
                    LIMIT 1
                    """,
                    (session_id,),
                ).fetchone()
                ended_at = row["sample_time_utc"] if row else now

            conn.execute(
                """
                UPDATE sessions
                SET ended_at = ?, status = 'complete', updated_at = ?
                WHERE id = ?
                """,
                (ended_at, now, session_id),
            )

    def assign_session_track(self, session_id: int, track_id: Optional[int]) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                UPDATE sessions
                SET track_id = ?, updated_at = ?
                WHERE id = ?
                """,
                (track_id, utcnow_iso(), session_id),
            )
        self.recalculate_laps(session_id, allow_auto_assign=False)

    def _next_sequence(self, conn: sqlite3.Connection, session_id: int) -> int:
        row = conn.execute(
            "SELECT COALESCE(MAX(sequence), -1) + 1 AS next_sequence FROM gps_points WHERE session_id = ?",
            (session_id,),
        ).fetchone()
        return int(row["next_sequence"])

    def _session_first_mcu(
        self,
        conn: sqlite3.Connection,
        session_id: int,
        points: Iterable[GPSPoint],
    ) -> Optional[int]:
        session = conn.execute(
            "SELECT first_mcu_time_us FROM sessions WHERE id = ?",
            (session_id,),
        ).fetchone()
        if session is None:
            raise ValueError(f"Session {session_id} does not exist")

        first_mcu = session["first_mcu_time_us"]
        if first_mcu is not None:
            return int(first_mcu)

        for point in points:
            if point.mcu_time_us is not None:
                conn.execute(
                    """
                    UPDATE sessions
                    SET first_mcu_time_us = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (point.mcu_time_us, utcnow_iso(), session_id),
                )
                return point.mcu_time_us

        return None

    def insert_points(self, session_id: int, points: list[GPSPoint]) -> int:
        if not points:
            return 0

        now = utcnow_iso()
        with self.connect() as conn:
            session = conn.execute(
                "SELECT started_at FROM sessions WHERE id = ?",
                (session_id,),
            ).fetchone()
            if session is None:
                raise ValueError(f"Session {session_id} does not exist")

            next_sequence = self._next_sequence(conn, session_id)
            first_mcu = self._session_first_mcu(conn, session_id, points)
            started_at = session["started_at"]
            last_sample_time = None

            for offset, point in enumerate(points):
                sequence = next_sequence + offset
                point.sequence = sequence
                if point.mcu_time_us is not None and first_mcu is not None:
                    seconds_from_start = (point.mcu_time_us - first_mcu) / 1_000_000
                else:
                    seconds_from_start = sequence * ASSUMED_SAMPLE_INTERVAL_SECONDS

                sample_time = add_seconds_iso(started_at, max(0, seconds_from_start))
                last_sample_time = sample_time

                conn.execute(
                    """
                    INSERT INTO gps_points
                        (
                            session_id,
                            sequence,
                            lat,
                            lon,
                            speed_mph,
                            rpm,
                            mcu_time_us,
                            sample_time_utc,
                            raw_line,
                            valid,
                            created_at
                        )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        session_id,
                        sequence,
                        point.lat,
                        point.lon,
                        point.speed_mph,
                        point.rpm,
                        point.mcu_time_us,
                        sample_time,
                        point.raw_line,
                        1 if -90 <= point.lat <= 90 and -180 <= point.lon <= 180 else 0,
                        now,
                    ),
                )

            conn.execute(
                """
                UPDATE sessions
                SET ended_at = COALESCE(?, ended_at), updated_at = ?
                WHERE id = ?
                """,
                (last_sample_time, now, session_id),
            )

        return len(points)

    def add_ingest_event(
        self,
        event_type: str,
        message: str = "",
        raw_line: str = "",
        session_id: Optional[int] = None,
    ) -> int:
        with self.connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO ingest_events
                    (session_id, event_type, message, raw_line, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (session_id, event_type, message, raw_line, utcnow_iso()),
            )
            return int(cursor.lastrowid)

    def read_session_points(self, session_id: int, valid_only: bool = False) -> list[GPSPoint]:
        where_valid = "AND valid = 1" if valid_only else ""
        with self.connect() as conn:
            rows = conn.execute(
                f"""
                SELECT *
                FROM gps_points
                WHERE session_id = ? {where_valid}
                ORDER BY sequence
                """,
                (session_id,),
            ).fetchall()

        return [
            GPSPoint(
                id=row["id"],
                lat=row["lat"],
                lon=row["lon"],
                speed_mph=row["speed_mph"],
                rpm=row["rpm"],
                mcu_time_us=row["mcu_time_us"],
                raw_line=row["raw_line"],
                sequence=row["sequence"],
                sample_time_utc=row["sample_time_utc"],
                lap=row["lap_number"] or 0,
                valid=bool(row["valid"]),
            )
            for row in rows
        ]

    def auto_assign_track(self, session_id: int, radius_meters: float = TRACK_MATCH_RADIUS_METERS) -> Optional[int]:
        points = self.read_session_points(session_id)
        candidate_points = [point for point in points[:50] if point.valid]
        if not candidate_points:
            return None

        best_track_id = None
        best_distance = None
        for track in self.list_tracks(active_only=True):
            line = track["timing_line"]
            if not line:
                continue

            segment_start = (line["lat1"], line["lon1"])
            segment_end = (line["lat2"], line["lon2"])
            distance = min(
                distance_point_to_segment_meters(point, segment_start, segment_end)
                for point in candidate_points
            )
            if best_distance is None or distance < best_distance:
                best_distance = distance
                best_track_id = int(track["id"])

        if best_distance is not None and best_distance <= radius_meters:
            self.assign_session_track_without_recalc(session_id, best_track_id)
            return best_track_id

        return None

    def assign_session_track_without_recalc(self, session_id: int, track_id: Optional[int]) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                UPDATE sessions
                SET track_id = ?, updated_at = ?
                WHERE id = ?
                """,
                (track_id, utcnow_iso(), session_id),
            )

    def recalculate_track_sessions(self, track_id: int) -> int:
        count = 0
        for session in self.list_sessions():
            if session["track_id"] == track_id:
                self.recalculate_laps(int(session["id"]), allow_auto_assign=False)
                count += 1
        return count

    def recalculate_laps(self, session_id: int, allow_auto_assign: bool = True) -> list[dict]:
        session = self.get_session(session_id)
        if session is None:
            raise ValueError(f"Session {session_id} does not exist")

        track_id = session["track_id"]
        if track_id is None and allow_auto_assign:
            track_id = self.auto_assign_track(session_id)

        points = self.read_session_points(session_id)
        accepted_points, rejected_points = filter_implausible_points(points)
        accepted_ids = {point.id for point in accepted_points if point.id is not None}

        with self.connect() as conn:
            conn.execute(
                "UPDATE gps_points SET valid = 0, lap_number = NULL WHERE session_id = ?",
                (session_id,),
            )
            if accepted_ids:
                conn.executemany(
                    "UPDATE gps_points SET valid = 1 WHERE id = ?",
                    [(point_id,) for point_id in accepted_ids],
                )
            conn.execute("DELETE FROM laps WHERE session_id = ?", (session_id,))

        if track_id is None:
            return []

        start_finish = self.get_timing_line(int(track_id))
        if start_finish is None:
            return []

        crossing_timestamps = assign_laps(accepted_points, start_finish)
        lap_stats = build_lap_stats(accepted_points, crossing_timestamps)
        now = utcnow_iso()

        with self.connect() as conn:
            for point in accepted_points:
                conn.execute(
                    "UPDATE gps_points SET lap_number = ? WHERE id = ?",
                    (point.lap, point.id),
                )

            for stat in lap_stats:
                stat_points = stat["points"]
                started_at = stat_points[0].sample_time_utc if stat_points else None
                ended_at = stat_points[-1].sample_time_utc if stat_points else None
                conn.execute(
                    """
                    INSERT INTO laps
                        (
                            session_id,
                            lap_number,
                            label,
                            status,
                            started_at,
                            ended_at,
                            duration_seconds,
                            avg_speed_mph,
                            point_start_sequence,
                            point_end_sequence,
                            created_at
                        )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        session_id,
                        stat["lap"],
                        stat["label"],
                        stat["status"],
                        started_at,
                        ended_at,
                        stat["duration"],
                        stat["avg_speed"],
                        stat["start_sequence"],
                        stat["end_sequence"],
                        now,
                    ),
                )

            conn.execute(
                """
                UPDATE sessions
                SET updated_at = ?
                WHERE id = ?
                """,
                (now, session_id),
            )

        for point in rejected_points:
            point.valid = False
        return lap_stats

    def get_laps(self, session_id: int) -> list[dict]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT *
                FROM laps
                WHERE session_id = ?
                ORDER BY lap_number
                """,
                (session_id,),
            ).fetchall()
        return [row_to_dict(row) for row in rows]

    def get_session_detail(self, session_id: int) -> Optional[dict]:
        session = self.get_session(session_id)
        if session is None:
            return None
        session["points"] = [asdict(point) for point in self.read_session_points(session_id)]
        session["laps"] = self.get_laps(session_id)
        return session

    def map_payload(self, session_ids: Optional[list[int]] = None) -> dict:
        tracks = self.list_tracks()
        sessions = self.list_sessions()
        if session_ids:
            wanted = set(session_ids)
            sessions = [session for session in sessions if session["id"] in wanted]

        payload_sessions = []
        for session in sessions:
            points = self.read_session_points(int(session["id"]), valid_only=True)
            laps = self.get_laps(int(session["id"]))
            payload_sessions.append(
                {
                    **session,
                    "laps": [
                        {
                            **lap,
                            "color": lap_color(int(lap["lap_number"])),
                        }
                        for lap in laps
                    ],
                    "points": [
                        {
                            "id": point.id,
                            "sequence": point.sequence,
                            "lat": point.lat,
                            "lon": point.lon,
                            "speed_mph": point.speed_mph,
                            "rpm": point.rpm,
                            "mcu_time_us": point.mcu_time_us,
                            "sample_time_utc": point.sample_time_utc,
                            "lap_number": point.lap,
                        }
                        for point in points
                    ],
                }
            )

        return {"tracks": tracks, "sessions": payload_sessions}
