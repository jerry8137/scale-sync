from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from scale_sync.body import estimate_body_fat
from scale_sync.google_health import already_uploaded, body_fat_body, utc_offset_seconds, weight_body
from scale_sync.models import Reading


def test_body_fat_estimate_is_in_range():
    fat = estimate_body_fat(weight_kg=75, height_cm=175, age=30, sex="male", impedance_ohm=500)
    assert fat is not None
    assert 5 <= fat <= 40


def test_body_fat_requires_a_profile():
    assert estimate_body_fat(weight_kg=75, height_cm=0, age=30, sex="male", impedance_ohm=500) is None


def test_weight_payload_uses_grams_and_taipei_offset():
    reading = Reading(
        address="AA",
        model="mi-body-composition",
        weight_kg=72.4,
        measured_at=datetime(2026, 12, 29, 8, 15, tzinfo=ZoneInfo("Asia/Taipei")),
    )
    body = weight_body(reading, ZoneInfo("Asia/Taipei"))
    assert body["weight"]["weightGrams"] == 72400
    assert body["weight"]["sampleTime"]["physicalTime"] == "2026-12-29T00:15:00Z"
    assert body["weight"]["sampleTime"]["utcOffset"] == "28800s"
    assert body["dataSource"]["device"]["formFactor"] == "SCALE"


def test_body_fat_payload():
    reading = Reading(
        address="AA",
        model="mi-body-composition",
        weight_kg=72.4,
        measured_at=datetime(2026, 12, 29, 0, 15, tzinfo=timezone.utc),
        body_fat_percent=18.2,
    )
    body = body_fat_body(reading, timezone.utc)
    assert body["bodyFat"]["percentage"] == 18.2


def test_duplicate_upload_is_detected():
    reading = Reading(
        address="AA",
        model="mi-scale",
        weight_kg=72.4,
        measured_at=datetime(2026, 12, 29, 0, 15, tzinfo=timezone.utc),
    )
    points = [
        {
            "name": "users/me/dataTypes/weight/dataPoints/1",
            "weight": {"weightGrams": 72400, "sampleTime": {"physicalTime": "2026-12-29T00:15:00Z"}},
        }
    ]
    assert already_uploaded(points, reading, timezone.utc) == "users/me/dataTypes/weight/dataPoints/1"
    assert utc_offset_seconds(reading.measured_at, timezone.utc) == "0s"
