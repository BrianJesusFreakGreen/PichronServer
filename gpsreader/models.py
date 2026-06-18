from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


ASSUMED_SAMPLE_INTERVAL_SECONDS = 0.1


@dataclass(slots=True)
class GPSPoint:
    lat: float
    lon: float
    speed_mph: float
    rpm: float
    mcu_time_us: Optional[int] = None
    raw_line: str = ""
    sequence: int = 0
    sample_time_utc: Optional[str] = None
    lap: int = 0
    id: Optional[int] = None
    valid: bool = True

    @property
    def speed(self) -> float:
        return self.speed_mph

    @property
    def timestamp(self) -> Optional[int]:
        return self.mcu_time_us

    @property
    def effective_time_us(self) -> int:
        if self.mcu_time_us is not None:
            return self.mcu_time_us
        return int(self.sequence * ASSUMED_SAMPLE_INTERVAL_SECONDS * 1_000_000)


@dataclass(slots=True)
class ParsedLine:
    kind: str
    raw_line: str
    point: Optional[GPSPoint] = None
    event_type: Optional[str] = None
    message: Optional[str] = None
