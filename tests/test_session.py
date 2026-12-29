from datetime import datetime, timedelta, timezone

from scale_sync.models import ScaleFrame
from scale_sync.session import SessionTracker


NOW = datetime(2026, 12, 29, 8, 0, tzinfo=timezone.utc)


def frame(**kwargs) -> ScaleFrame:
    base = dict(
        address="AA:BB:CC:DD:EE:FF",
        model="mi-body-composition",
        weight_kg=75.0,
        stabilized=False,
        load_removed=False,
        expects_impedance=True,
    )
    base.update(kwargs)
    return ScaleFrame(**base)


def test_ignores_leftover_stabilized_packet_until_a_new_measurement():
    tracker = SessionTracker()
    assert tracker.push(frame(stabilized=True, impedance_ohm=500), NOW) is None
    assert tracker.push(frame(weight_kg=74.2, stabilized=False), NOW) is None
    reading = tracker.push(frame(stabilized=True, impedance_ohm=510), NOW)
    assert reading is not None
    assert reading.weight_kg == 75.0
    assert reading.impedance_ohm == 510


def test_repeated_broadcast_records_once():
    tracker = SessionTracker()
    tracker.push(frame(stabilized=False, weight_kg=70), NOW)
    first = tracker.push(frame(stabilized=True, impedance_ohm=480), NOW)
    second = tracker.push(frame(stabilized=True, impedance_ohm=480), NOW + timedelta(seconds=1))
    assert first is not None
    assert second is None


def test_waits_for_impedance_then_times_out():
    tracker = SessionTracker()
    tracker.push(frame(stabilized=False), NOW)
    assert tracker.push(frame(stabilized=True), NOW) is None
    assert tracker.tick(NOW + timedelta(seconds=3)) == []
    finished = tracker.tick(NOW + timedelta(seconds=9))
    assert len(finished) == 1
    assert finished[0].impedance_ohm is None


def test_s400_combines_both_impedance_packets():
    tracker = SessionTracker()
    first = ScaleFrame(
        address="A4:C1:38:00:11:22",
        model="xiaomi-s400",
        weight_kg=72.4,
        stabilized=False,
        load_removed=False,
        impedance_ohm=512,
        heart_rate_bpm=68,
        profile_id=1,
        expects_impedance=True,
    )
    second = ScaleFrame(
        address="A4:C1:38:00:11:22",
        model="xiaomi-s400",
        weight_kg=None,
        stabilized=True,
        load_removed=False,
        impedance_high_ohm=480,
        profile_id=1,
        expects_impedance=True,
    )
    assert tracker.push(first, NOW) is None
    reading = tracker.push(second, NOW + timedelta(seconds=1))
    assert reading is not None
    assert reading.weight_kg == 72.4
    assert reading.impedance_ohm == 512
    assert reading.impedance_high_ohm == 480
    assert reading.heart_rate_bpm == 68
