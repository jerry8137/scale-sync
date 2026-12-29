from datetime import datetime, timezone
from pathlib import Path

from scale_sync.models import Reading
from scale_sync.store import Store


def test_store_round_trip(tmp_path: Path):
    store = Store(tmp_path / "readings.sqlite")
    reading = Reading(
        address="AA",
        model="mi-scale",
        weight_kg=70.5,
        measured_at=datetime(2026, 12, 29, 1, 0, tzinfo=timezone.utc),
        body_fat_sync="skipped",
    )
    store.add(reading)
    assert reading.id == 1
    pending = store.pending()
    assert len(pending) == 1
    pending[0].weight_sync = "synced"
    pending[0].weight_point = "users/me/dataTypes/weight/dataPoints/9"
    store.update_sync(pending[0])
    assert store.pending() == []
    assert store.recent()[0].weight_kg == 70.5
    store.close()
