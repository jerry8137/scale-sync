from __future__ import annotations

import asyncio
import logging

from scale_sync.protocols import is_scale_advertisement
from scale_sync.service import ScaleService

log = logging.getLogger("scale_sync")


async def scan_once(timeout: float = 8.0) -> list[dict]:
    from bleak import BleakScanner

    found: dict[str, dict] = {}

    def callback(device, advertisement) -> None:
        service_data = {str(key): bytes(value) for key, value in (advertisement.service_data or {}).items()}
        uuids = [str(item) for item in (advertisement.service_uuids or [])]
        if not is_scale_advertisement(advertisement.local_name or device.name, uuids, service_data):
            return
        found[device.address] = {
            "address": device.address,
            "name": advertisement.local_name or device.name,
            "rssi": advertisement.rssi,
            "services": sorted(service_data),
        }

    scanner = BleakScanner(detection_callback=callback)
    await scanner.start()
    try:
        await asyncio.sleep(timeout)
    finally:
        await scanner.stop()
    return sorted(found.values(), key=lambda item: item["address"])


async def listen(service: ScaleService, stop: asyncio.Event) -> None:
    from bleak import BleakScanner

    def callback(device, advertisement) -> None:
        service_data = {str(key): bytes(value) for key, value in (advertisement.service_data or {}).items()}
        uuids = [str(item) for item in (advertisement.service_uuids or [])]
        name = advertisement.local_name or device.name
        if not is_scale_advertisement(name, uuids, service_data):
            return
        reading = service.handle_advertisement(device.address, name, service_data)
        if reading is not None:
            asyncio.get_running_loop().create_task(service.sync_pending())

    while not stop.is_set():
        scanner = BleakScanner(detection_callback=callback)
        try:
            await scanner.start()
            service.bluetooth = "listening"
            service.bluetooth_error = None
            log.info("Listening for Xiaomi scale advertisements")
            while not stop.is_set():
                service.flush()
                try:
                    await asyncio.wait_for(stop.wait(), timeout=1)
                except asyncio.TimeoutError:
                    await service.sync_pending()
        except Exception as exc:  # Bluetooth can drop; keep the status page alive and retry.
            service.bluetooth = "error"
            service.bluetooth_error = str(exc)
            log.warning("Bluetooth scan failed: %s", exc)
            try:
                await asyncio.wait_for(stop.wait(), timeout=5)
            except asyncio.TimeoutError:
                pass
        finally:
            try:
                await scanner.stop()
            except Exception:
                pass
