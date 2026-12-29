from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime


@dataclass(frozen=True)
class ScaleFrame:
    """One decoded advertisement from a scale."""

    address: str
    model: str
    weight_kg: float | None
    stabilized: bool
    load_removed: bool
    impedance_ohm: float | None = None
    impedance_high_ohm: float | None = None
    heart_rate_bpm: int | None = None
    profile_id: int | None = None
    expects_impedance: bool = False
    scale_time: datetime | None = None
    raw_hex: str = ""


@dataclass
class Reading:
    """A finished weigh-in, ready to store and upload."""

    address: str
    model: str
    weight_kg: float
    measured_at: datetime
    impedance_ohm: float | None = None
    impedance_high_ohm: float | None = None
    heart_rate_bpm: int | None = None
    profile_id: int | None = None
    body_fat_percent: float | None = None
    id: int | None = None
    weight_sync: str = "pending"
    body_fat_sync: str = "skipped"
    weight_point: str | None = None
    body_fat_point: str | None = None
    sync_error: str | None = None
    extra: dict = field(default_factory=dict)
