from __future__ import annotations

from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .db import Database
from .ingest import import_log_file
from .models import GPSPoint
from .serial_ingest import SerialIngestService


STATIC_DIR = Path(__file__).with_name("static")

db = Database()
serial_ingest = SerialIngestService(db)
app = FastAPI(title="GPSReader", version="0.1.0")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


class TimingLinePayload(BaseModel):
    lat1: float
    lon1: float
    lat2: float
    lon2: float
    recalculate_existing_sessions: bool = False


class TrackCreatePayload(TimingLinePayload):
    name: str = Field(min_length=1)
    description: str = ""


class SessionCreatePayload(BaseModel):
    name: Optional[str] = None
    source: str = "api"
    started_at: Optional[str] = None
    track_id: Optional[int] = None


class PointPayload(BaseModel):
    lat: float
    lon: float
    speed_mph: float = 0
    rpm: float = 0
    mcu_time_us: Optional[int] = None
    raw_line: str = ""


class PointsIngestPayload(BaseModel):
    points: list[PointPayload]
    finish: bool = False
    recalculate: bool = True


class AssignTrackPayload(BaseModel):
    track_id: Optional[int] = None


class IngestEventPayload(BaseModel):
    session_id: Optional[int] = None
    event_type: str
    message: str = ""
    raw_line: str = ""


class SerialStartPayload(BaseModel):
    port: str
    baud_rate: int = 115200


class ImportLogPayload(BaseModel):
    path: str
    name: Optional[str] = None
    started_at: Optional[str] = None
    track_id: Optional[int] = None
    seed_default_track: bool = False


@app.on_event("startup")
def startup() -> None:
    db.initialize()


@app.get("/", response_class=HTMLResponse)
def index() -> str:
    return (STATIC_DIR / "index.html").read_text(encoding="utf-8")


@app.get("/api/health")
def health() -> dict:
    db.initialize()
    return {"ok": True, "database": str(db.path)}


@app.get("/api/sessions")
def list_sessions() -> list[dict]:
    db.initialize()
    return db.list_sessions()


@app.get("/api/sessions/{session_id}")
def get_session(session_id: int) -> dict:
    db.initialize()
    session = db.get_session_detail(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found")
    return session


@app.post("/api/sessions")
def create_session(payload: SessionCreatePayload) -> dict:
    db.initialize()
    session_id = db.create_session(
        name=payload.name,
        source=payload.source,
        started_at=payload.started_at,
        track_id=payload.track_id,
        status="recording",
    )
    return {"session_id": session_id}


@app.post("/api/sessions/{session_id}/assign-track")
def assign_session_track(session_id: int, payload: AssignTrackPayload) -> dict:
    db.initialize()
    if db.get_session(session_id) is None:
        raise HTTPException(status_code=404, detail="Session not found")
    if payload.track_id is not None and db.get_track(payload.track_id) is None:
        raise HTTPException(status_code=404, detail="Track not found")
    db.assign_session_track(session_id, payload.track_id)
    return {"session_id": session_id, "track_id": payload.track_id}


@app.post("/api/sessions/{session_id}/recalculate")
def recalculate_session(session_id: int) -> dict:
    db.initialize()
    if db.get_session(session_id) is None:
        raise HTTPException(status_code=404, detail="Session not found")
    laps = db.recalculate_laps(session_id)
    return {"session_id": session_id, "laps": len(laps)}


@app.get("/api/tracks")
def list_tracks() -> list[dict]:
    db.initialize()
    return db.list_tracks()


@app.post("/api/tracks")
def create_track(payload: TrackCreatePayload) -> dict:
    db.initialize()
    try:
        track_id = db.create_track(
            name=payload.name,
            description=payload.description,
            lat1=payload.lat1,
            lon1=payload.lon1,
            lat2=payload.lat2,
            lon2=payload.lon2,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"track_id": track_id}


@app.put("/api/tracks/{track_id}/timing-line")
def update_track_timing_line(track_id: int, payload: TimingLinePayload) -> dict:
    db.initialize()
    if db.get_track(track_id) is None:
        raise HTTPException(status_code=404, detail="Track not found")
    db.update_timing_line(
        track_id=track_id,
        lat1=payload.lat1,
        lon1=payload.lon1,
        lat2=payload.lat2,
        lon2=payload.lon2,
    )
    recalculated_sessions = 0
    if payload.recalculate_existing_sessions:
        recalculated_sessions = db.recalculate_track_sessions(track_id)
    return {
        "track_id": track_id,
        "recalculated_sessions": recalculated_sessions,
    }


@app.post("/api/ingest/session")
def ingest_session(payload: SessionCreatePayload) -> dict:
    return create_session(payload)


@app.post("/api/ingest/session/{session_id}/points")
def ingest_points(session_id: int, payload: PointsIngestPayload) -> dict:
    db.initialize()
    if db.get_session(session_id) is None:
        raise HTTPException(status_code=404, detail="Session not found")

    points = [
        GPSPoint(
            lat=point.lat,
            lon=point.lon,
            speed_mph=point.speed_mph,
            rpm=point.rpm,
            mcu_time_us=point.mcu_time_us,
            raw_line=point.raw_line,
        )
        for point in payload.points
    ]
    inserted = db.insert_points(session_id, points)
    if payload.finish:
        db.finish_session(session_id)
    lap_count = 0
    if payload.recalculate:
        lap_count = len(db.recalculate_laps(session_id))
    return {"session_id": session_id, "points": inserted, "laps": lap_count}


@app.post("/api/ingest/event")
def ingest_event(payload: IngestEventPayload) -> dict:
    db.initialize()
    event_id = db.add_ingest_event(
        session_id=payload.session_id,
        event_type=payload.event_type,
        message=payload.message,
        raw_line=payload.raw_line,
    )
    return {"event_id": event_id}


@app.post("/api/import-log")
def import_log(payload: ImportLogPayload) -> dict:
    db.initialize()
    track_id = payload.track_id
    if payload.seed_default_track and track_id is None:
        track_id = db.seed_default_track()

    try:
        return import_log_file(
            db,
            payload.path,
            name=payload.name,
            started_at=payload.started_at,
            track_id=track_id,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"File not found: {exc}") from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/map-data")
def map_data(session_ids: Optional[str] = Query(default=None)) -> dict:
    db.initialize()
    parsed_session_ids = None
    if session_ids:
        parsed_session_ids = [
            int(value)
            for value in session_ids.split(",")
            if value.strip()
        ]
    return db.map_payload(parsed_session_ids)


@app.get("/api/serial/status")
def serial_status() -> dict:
    return serial_ingest.status()


@app.post("/api/serial/start")
def serial_start(payload: SerialStartPayload) -> dict:
    db.initialize()
    try:
        serial_ingest.start(payload.port, payload.baud_rate)
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return serial_ingest.status()


@app.post("/api/serial/stop")
def serial_stop() -> dict:
    serial_ingest.stop()
    return serial_ingest.status()
