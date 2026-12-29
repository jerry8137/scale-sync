from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from scale_sync.models import Reading, ScaleFrame

IMPEDANCE_WAIT = timedelta(seconds=8)
SESSION_GAP = timedelta(seconds=25)


@dataclass
class _Session:
    last_seen: datetime | None = None
    saw_measuring: bool = False
    recorded: bool = False
    pending: ScaleFrame | None = None
    pending_since: datetime | None = None
    live_weight_kg: float | None = None


@dataclass
class SessionTracker:
    """Turn a stream of repeated advertisements into one reading per weigh-in."""

    impedance_wait: timedelta = IMPEDANCE_WAIT
    session_gap: timedelta = SESSION_GAP
    _sessions: dict[str, _Session] = field(default_factory=dict)
    # On startup the scale may still be repeating the previous result.
    _armed: bool = False

    def live(self) -> dict[str, float | None]:
        return {address: session.live_weight_kg for address, session in self._sessions.items()}

    def push(self, frame: ScaleFrame, now: datetime) -> Reading | None:
        session = self._sessions.setdefault(frame.address, _Session())
        if session.last_seen and now - session.last_seen > self.session_gap:
            session.saw_measuring = False
            session.recorded = False
            session.pending = None
            session.pending_since = None
        session.last_seen = now
        if frame.weight_kg:
            session.live_weight_kg = frame.weight_kg

        if frame.model == "xiaomi-s400":
            return self._push_s400(session, frame, now)
        if frame.model == "xiaomi-s200":
            if session.recorded or not frame.weight_kg:
                return None
            session.recorded = True
            return _reading(frame, now)

        if frame.load_removed or not frame.stabilized:
            if not frame.stabilized and frame.weight_kg:
                session.saw_measuring = True
                session.recorded = False
                self._armed = True
            if frame.load_removed:
                session.live_weight_kg = None
            return None

        # Stabilized and still loaded.
        if not self._armed and not session.saw_measuring:
            return None
        if session.recorded:
            return None

        if frame.expects_impedance and frame.impedance_ohm is None:
            if session.pending is None:
                session.pending = frame
                session.pending_since = now
            return None

        session.recorded = True
        session.pending = None
        return _reading(frame, now)

    def tick(self, now: datetime) -> list[Reading]:
        finished: list[Reading] = []
        for session in self._sessions.values():
            if session.pending is None or session.pending_since is None or session.recorded:
                continue
            if now - session.pending_since < self.impedance_wait:
                continue
            frame = session.pending
            session.pending = None
            session.recorded = True
            finished.append(_reading(frame, session.pending_since or now))
        return finished

    def _push_s400(self, session: _Session, frame: ScaleFrame, now: datetime) -> Reading | None:
        if frame.impedance_high_ohm is not None and session.pending is not None and not session.recorded:
            pending = session.pending
            session.pending = None
            session.recorded = True
            merged = ScaleFrame(
                address=pending.address,
                model=pending.model,
                weight_kg=pending.weight_kg,
                stabilized=True,
                load_removed=False,
                impedance_ohm=pending.impedance_ohm,
                impedance_high_ohm=frame.impedance_high_ohm,
                heart_rate_bpm=pending.heart_rate_bpm,
                profile_id=pending.profile_id or frame.profile_id,
                expects_impedance=True,
                raw_hex=pending.raw_hex,
            )
            return _reading(merged, now)

        if frame.weight_kg is None or session.recorded:
            return None

        # Socks: weight with no impedance is the finished measurement.
        if not frame.impedance_ohm:
            session.recorded = True
            session.pending = None
            return _reading(frame, now)

        if session.pending is None:
            session.pending = frame
            session.pending_since = now
        else:
            session.pending = frame
        return None


def _reading(frame: ScaleFrame, now: datetime) -> Reading:
    measured = now
    if frame.scale_time is not None:
        # The scale clock has no timezone. Keep the host instant, which is when
        # the measurement actually finished.
        measured = now
    weight = frame.weight_kg or 0.0
    return Reading(
        address=frame.address,
        model=frame.model,
        weight_kg=round(weight, 2),
        measured_at=measured,
        impedance_ohm=frame.impedance_ohm,
        impedance_high_ohm=frame.impedance_high_ohm,
        heart_rate_bpm=frame.heart_rate_bpm,
        profile_id=frame.profile_id,
    )
