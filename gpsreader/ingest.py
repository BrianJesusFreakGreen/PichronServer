from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from .db import Database
from .models import GPSPoint
from .parser import parse_line


def file_started_at(path: Path) -> str:
    return datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc).isoformat(
        timespec="microseconds"
    )


def import_log_file(
    db: Database,
    path: Path | str,
    *,
    name: Optional[str] = None,
    source: str = "file",
    started_at: Optional[str] = None,
    track_id: Optional[int] = None,
    finish: bool = True,
) -> dict:
    log_path = Path(path)
    if not log_path.exists():
        raise FileNotFoundError(log_path)

    session_id = db.create_session(
        name=name or log_path.stem,
        source=source,
        started_at=started_at or file_started_at(log_path),
        track_id=track_id,
        status="importing",
    )

    points: list[GPSPoint] = []
    event_count = 0
    malformed_count = 0

    with log_path.open("r", encoding="utf-8", errors="replace") as handle:
        for sequence, line in enumerate(handle):
            parsed = parse_line(line, sequence=sequence)
            if parsed.kind == "gps" and parsed.point:
                points.append(parsed.point)
            elif parsed.kind == "event":
                event_count += 1
                db.add_ingest_event(
                    event_type=parsed.event_type or "unknown",
                    message=parsed.message or "",
                    raw_line=parsed.raw_line,
                    session_id=session_id,
                )
            elif parsed.kind != "blank":
                malformed_count += 1

    inserted = db.insert_points(session_id, points)
    if finish:
        db.finish_session(session_id)
    laps = db.recalculate_laps(session_id)

    return {
        "session_id": session_id,
        "points": inserted,
        "events": event_count,
        "malformed": malformed_count,
        "laps": len(laps),
    }
