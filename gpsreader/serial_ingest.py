from __future__ import annotations

import threading
from dataclasses import dataclass
from time import monotonic
from typing import Optional

from .db import Database
from .parser import parse_line


@dataclass(slots=True)
class SerialStatus:
    running: bool = False
    port: Optional[str] = None
    baud_rate: Optional[int] = None
    session_id: Optional[int] = None
    last_line: Optional[str] = None
    last_error: Optional[str] = None
    points_received: int = 0


class SerialIngestService:
    def __init__(self, db: Database, idle_gap_seconds: float = 120):
        self.db = db
        self.idle_gap_seconds = idle_gap_seconds
        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._lock = threading.Lock()
        self._status = SerialStatus()

    def status(self) -> dict:
        with self._lock:
            return {
                "running": self._status.running,
                "port": self._status.port,
                "baud_rate": self._status.baud_rate,
                "session_id": self._status.session_id,
                "last_line": self._status.last_line,
                "last_error": self._status.last_error,
                "points_received": self._status.points_received,
            }

    def start(self, port: str, baud_rate: int = 115200) -> None:
        with self._lock:
            if self._status.running:
                raise RuntimeError("Serial ingest is already running")
            self._stop_event.clear()
            self._status = SerialStatus(
                running=True,
                port=port,
                baud_rate=baud_rate,
            )

        self._thread = threading.Thread(
            target=self._run,
            args=(port, baud_rate),
            daemon=True,
            name="gpsreader-serial-ingest",
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=5)
        with self._lock:
            if self._status.session_id is not None:
                self.db.finish_session(self._status.session_id)
                self.db.recalculate_laps(self._status.session_id)
            self._status.running = False
            self._status.session_id = None

    def _set_error(self, error: str) -> None:
        with self._lock:
            self._status.last_error = error
            self._status.running = False

    def _current_session_id(self) -> Optional[int]:
        with self._lock:
            return self._status.session_id

    def _set_session_id(self, session_id: Optional[int]) -> None:
        with self._lock:
            self._status.session_id = session_id

    def _touch_line(self, raw_line: str, point: bool = False) -> None:
        with self._lock:
            self._status.last_line = raw_line
            if point:
                self._status.points_received += 1

    def _start_session(self) -> int:
        session_id = self.db.create_session(source="serial", status="recording")
        self._set_session_id(session_id)
        return session_id

    def _finish_current_session(self) -> None:
        session_id = self._current_session_id()
        if session_id is None:
            return

        self.db.finish_session(session_id)
        self.db.recalculate_laps(session_id)
        self._set_session_id(None)

    def _run(self, port: str, baud_rate: int) -> None:
        try:
            import serial
        except ImportError:
            self._set_error("pyserial is not installed")
            return

        last_point_seen_at: Optional[float] = None
        pending_recalc = 0

        try:
            with serial.Serial(port, baud_rate, timeout=1) as serial_port:
                sequence = 0
                while not self._stop_event.is_set():
                    raw_bytes = serial_port.readline()
                    if not raw_bytes:
                        continue

                    raw_line = raw_bytes.decode("utf-8", errors="replace").strip()
                    self._touch_line(raw_line)
                    parsed = parse_line(raw_line, sequence=sequence)

                    if parsed.kind == "event" and parsed.event_type == "boot":
                        self._finish_current_session()
                        self.db.add_ingest_event("boot", parsed.message or "", parsed.raw_line)
                        last_point_seen_at = None
                        continue

                    if parsed.kind == "event":
                        self.db.add_ingest_event(
                            parsed.event_type or "unknown",
                            parsed.message or "",
                            parsed.raw_line,
                            self._current_session_id(),
                        )
                        continue

                    if parsed.kind != "gps" or parsed.point is None:
                        continue

                    now = monotonic()
                    session_id = self._current_session_id()
                    if (
                        session_id is None
                        or last_point_seen_at is None
                        or now - last_point_seen_at > self.idle_gap_seconds
                    ):
                        if session_id is not None:
                            self._finish_current_session()
                        session_id = self._start_session()

                    parsed.point.sequence = sequence
                    self.db.insert_points(session_id, [parsed.point])
                    self._touch_line(raw_line, point=True)
                    last_point_seen_at = now
                    sequence += 1
                    pending_recalc += 1

                    if pending_recalc >= 25:
                        self.db.recalculate_laps(session_id)
                        pending_recalc = 0

                self._finish_current_session()
        except Exception as exc:
            self._set_error(str(exc))
        finally:
            with self._lock:
                self._status.running = False
