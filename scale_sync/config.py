from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


@dataclass
class Config:
    timezone: str
    data_dir: Path
    listen_host: str
    listen_port: int
    scale_mac: str
    bindkey: str
    profile_id: int
    height_cm: float
    age: int
    sex: str
    min_weight_kg: float
    max_weight_kg: float
    google_enabled: bool
    client_secrets: Path
    token_path: Path
    sync_body_fat: bool
    root: Path

    @property
    def db_path(self) -> Path:
        return self.data_dir / "readings.sqlite"

    def zone(self) -> ZoneInfo | None:
        if not self.timezone:
            return None
        try:
            return ZoneInfo(self.timezone)
        except ZoneInfoNotFoundError as exc:
            raise SystemExit(f"Unknown timezone {self.timezone!r}") from exc

    def profile_ready(self) -> bool:
        return self.height_cm > 0 and self.age > 0 and self.sex in {"male", "female"}


def _section(raw: dict, name: str) -> dict:
    value = raw.get(name, {})
    return value if isinstance(value, dict) else {}


def load_config(path: Path | None, root: Path | None = None) -> Config:
    root = (root or Path.cwd()).resolve()
    raw: dict = {}
    if path is not None and path.exists():
        raw = tomllib.loads(path.read_text())
    elif path is not None and path.name != "config.toml":
        raise SystemExit(f"Config file not found: {path}")

    service = _section(raw, "service")
    scale = _section(raw, "scale")
    person = _section(raw, "person")
    google = _section(raw, "google")

    data_dir = Path(service.get("data_dir", "data"))
    if not data_dir.is_absolute():
        data_dir = root / data_dir

    client_secrets = Path(google.get("client_secrets", "client_secret.json"))
    if not client_secrets.is_absolute():
        client_secrets = root / client_secrets

    token_path = Path(google.get("token_path", str(data_dir / "token.json")))
    if not token_path.is_absolute():
        token_path = root / token_path

    sex = str(person.get("sex", "")).strip().lower()
    bindkey = str(scale.get("bindkey", "")).strip().lower().replace(" ", "")
    if bindkey and (len(bindkey) != 32 or any(c not in "0123456789abcdef" for c in bindkey)):
        raise SystemExit("scale.bindkey must be 32 hex characters")

    return Config(
        timezone=str(service.get("timezone", "")).strip(),
        data_dir=data_dir,
        listen_host=str(service.get("listen_host", "127.0.0.1")),
        listen_port=int(service.get("listen_port", 8787)),
        scale_mac=str(scale.get("mac", "")).strip().upper(),
        bindkey=bindkey,
        profile_id=int(scale.get("profile_id", 0) or 0),
        height_cm=float(person.get("height_cm", 0) or 0),
        age=int(person.get("age", 0) or 0),
        sex=sex,
        min_weight_kg=float(person.get("min_weight_kg", 0) or 0),
        max_weight_kg=float(person.get("max_weight_kg", 0) or 0),
        google_enabled=bool(google.get("enabled", True)),
        client_secrets=client_secrets,
        token_path=token_path,
        sync_body_fat=bool(google.get("sync_body_fat", True)),
        root=root,
    )
