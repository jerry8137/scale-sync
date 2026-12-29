from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone

from scale_sync.body import estimate_body_fat
from scale_sync.config import Config
from scale_sync.google_health import GoogleHealthClient, GoogleHealthError, already_uploaded, load_client_secrets
from scale_sync.models import Reading, ScaleFrame
from scale_sync.protocols import decode_advertisement, looks_like_mac, normalize_mac
from scale_sync.session import SessionTracker
from scale_sync.store import Store

log = logging.getLogger("scale_sync")


class ScaleService:
    def __init__(self, config: Config, demo: bool = False):
        self.config = config
        self.demo = demo
        self.store = Store(config.db_path)
        self.tracker = SessionTracker()
        self.zone = config.zone()
        self.bluetooth = "demo" if demo else "starting"
        self.bluetooth_error: str | None = None
        self.last_frame: ScaleFrame | None = None
        self.last_seen: dict[str, str] = {}
        self.google_error: str | None = None
        self._client: GoogleHealthClient | None = None
        self._sync_lock = asyncio.Lock()

    def now(self) -> datetime:
        moment = datetime.now(timezone.utc)
        if self.zone is not None:
            return moment.astimezone(self.zone)
        return moment.astimezone()

    def google_client(self) -> GoogleHealthClient | None:
        if not self.config.google_enabled:
            return None
        if self._client is not None:
            return self._client
        if not self.config.client_secrets.exists():
            return None
        client_id, client_secret = load_client_secrets(self.config.client_secrets)
        self._client = GoogleHealthClient(client_id, client_secret, self.config.token_path)
        return self._client

    def accept_address(self, address: str) -> bool:
        wanted = self.config.scale_mac
        if not wanted:
            return True
        return normalize_mac(address) == wanted

    def handle_advertisement(self, address: str, name: str | None, service_data: dict[str, bytes]) -> Reading | None:
        frame = decode_advertisement(
            address,
            service_data,
            bindkey=self.config.bindkey,
            scale_mac=self.config.scale_mac,
        )
        if frame is None:
            return None
        if self.config.scale_mac and looks_like_mac(address) and not self.accept_address(address):
            return None
        if self.config.profile_id and frame.profile_id not in (None, self.config.profile_id):
            return None
        self.last_frame = frame
        self.last_seen[address] = name or frame.model
        reading = self.tracker.push(frame, self.now())
        if reading is None:
            return None
        return self._commit(reading)

    def flush(self) -> list[Reading]:
        committed = []
        for reading in self.tracker.tick(self.now()):
            committed.append(self._commit(reading))
        return committed

    def record_demo(self, weight_kg: float, impedance_ohm: float | None = None) -> Reading:
        reading = Reading(
            address="DEMO",
            model="demo",
            weight_kg=round(weight_kg, 2),
            measured_at=self.now(),
            impedance_ohm=impedance_ohm,
        )
        return self._commit(reading)

    def _commit(self, reading: Reading) -> Reading:
        if self.config.profile_ready() and reading.impedance_ohm:
            reading.body_fat_percent = estimate_body_fat(
                weight_kg=reading.weight_kg,
                height_cm=self.config.height_cm,
                age=self.config.age,
                sex=self.config.sex,
                impedance_ohm=reading.impedance_ohm,
            )
        outside = False
        if self.config.min_weight_kg and reading.weight_kg < self.config.min_weight_kg:
            outside = True
        if self.config.max_weight_kg and reading.weight_kg > self.config.max_weight_kg:
            outside = True
        if outside:
            reading.weight_sync = "skipped"
            reading.body_fat_sync = "skipped"
            reading.sync_error = "Outside the configured weight window"
        elif reading.body_fat_percent is not None and self.config.sync_body_fat and self.config.google_enabled:
            reading.body_fat_sync = "pending"
        else:
            reading.body_fat_sync = "skipped"
        if not self.config.google_enabled and reading.weight_sync == "pending":
            reading.weight_sync = "skipped"
        self.store.add(reading)
        log.info("Recorded %.2f kg from %s", reading.weight_kg, reading.model)
        return reading

    async def sync_pending(self) -> None:
        client = self.google_client()
        if client is None or not client.connected():
            return
        async with self._sync_lock:
            for reading in self.store.pending():
                await asyncio.to_thread(self._sync_one, client, reading)

    def _sync_one(self, client: GoogleHealthClient, reading: Reading) -> None:
        try:
            if reading.weight_sync == "pending":
                existing = already_uploaded(client.recent_weights(), reading, self.zone)
                reading.weight_point = existing or client.create_weight(reading, self.zone)
                reading.weight_sync = "synced"
            if reading.body_fat_sync == "pending":
                reading.body_fat_point = client.create_body_fat(reading, self.zone)
                reading.body_fat_sync = "synced"
            reading.sync_error = None
            self.google_error = None
        except GoogleHealthError as exc:
            reading.sync_error = str(exc)
            self.google_error = str(exc)
            if exc.reason == "ACCOUNT_NOT_LINKED":
                self.google_error = "This Google account is not linked to Google Health. Open the Google Health app and sign in, then try again."
            log.warning("Sync failed for reading %s: %s", reading.id, reading.sync_error)
        self.store.update_sync(reading)

    def status(self) -> dict:
        client = None
        try:
            client = self.google_client()
        except GoogleHealthError as exc:
            self.google_error = str(exc)
        readings = self.store.recent(20)
        return {
            "demo": self.demo,
            "bluetooth": self.bluetooth,
            "bluetoothError": self.bluetooth_error,
            "googleEnabled": self.config.google_enabled,
            "googleConfigured": self.config.client_secrets.exists(),
            "googleConnected": bool(client and client.connected()),
            "googleError": self.google_error,
            "profileReady": self.config.profile_ready(),
            "bindkeySet": bool(self.config.bindkey),
            "scaleMac": self.config.scale_mac,
            "live": self.tracker.live(),
            "lastScale": None
            if self.last_frame is None
            else {
                "address": self.last_frame.address,
                "model": self.last_frame.model,
                "weightKg": self.last_frame.weight_kg,
                "stabilized": self.last_frame.stabilized,
            },
            "seen": self.last_seen,
            "readings": [_reading_json(item) for item in readings],
        }


def _reading_json(reading: Reading) -> dict:
    return {
        "id": reading.id,
        "model": reading.model,
        "weightKg": reading.weight_kg,
        "measuredAt": reading.measured_at.isoformat(),
        "impedanceOhm": reading.impedance_ohm,
        "bodyFatPercent": reading.body_fat_percent,
        "heartRateBpm": reading.heart_rate_bpm,
        "weightSync": reading.weight_sync,
        "bodyFatSync": reading.body_fat_sync,
        "syncError": reading.sync_error,
    }
