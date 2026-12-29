from __future__ import annotations

import argparse
import asyncio
import logging
from pathlib import Path

from scale_sync.ble import listen, scan_once
from scale_sync.config import load_config
from scale_sync.service import ScaleService
from scale_sync.web import StatusServer


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Sync a Xiaomi scale to Google Health.")
    parser.add_argument("--config", default="config.toml")
    sub = parser.add_subparsers(dest="command")
    run = sub.add_parser("run", help="Listen for the scale and upload weigh-ins")
    run.add_argument("--demo", action="store_true", help="Serve the status page without Bluetooth")
    sub.add_parser("scan", help="List nearby Xiaomi scales")
    args = parser.parse_args(argv)
    command = args.command or "run"

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    config_path = Path(args.config)
    config = load_config(config_path if config_path.exists() or args.config != "config.toml" else None)

    if command == "scan":
        devices = asyncio.run(scan_once())
        if not devices:
            print("No Xiaomi scale advertisements heard.")
            return
        for device in devices:
            print(f"{device['address']}  {device['name'] or '-'}  rssi={device['rssi']}  {', '.join(device['services'])}")
        return

    demo = bool(getattr(args, "demo", False))
    asyncio.run(_run(config, demo))


async def _run(config, demo: bool) -> None:
    service = ScaleService(config, demo=demo)
    server = StatusServer(service)
    server.start()
    print(f"Status page: http://{config.listen_host}:{config.listen_port}")
    stop = asyncio.Event()
    try:
        if demo:
            service.bluetooth = "demo"
            await stop.wait()
        else:
            await listen(service, stop)
    except KeyboardInterrupt:
        stop.set()
    finally:
        server.stop()
        service.store.close()


if __name__ == "__main__":
    main()
