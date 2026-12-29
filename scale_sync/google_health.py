from __future__ import annotations

import base64
import hashlib
import json
import secrets
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from scale_sync.models import Reading

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
API_ROOT = "https://health.googleapis.com/v4"
SCOPES = (
    "https://www.googleapis.com/auth/googlehealth.health_metrics_and_measurements.writeonly",
    "https://www.googleapis.com/auth/googlehealth.health_metrics_and_measurements.readonly",
)


class GoogleHealthError(RuntimeError):
    def __init__(self, message: str, status: int | None = None, reason: str | None = None):
        super().__init__(message)
        self.status = status
        self.reason = reason


def load_client_secrets(path: Path) -> tuple[str, str]:
    raw = json.loads(path.read_text())
    block = raw.get("installed") or raw.get("web") or raw
    client_id = block.get("client_id")
    client_secret = block.get("client_secret")
    if not client_id or not client_secret:
        raise GoogleHealthError(f"{path} is missing client_id or client_secret")
    return client_id, client_secret


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def new_pkce() -> tuple[str, str]:
    verifier = _b64url(secrets.token_bytes(32))
    challenge = _b64url(hashlib.sha256(verifier.encode()).digest())
    return verifier, challenge


def authorization_url(client_id: str, redirect_uri: str, state: str, challenge: str) -> str:
    query = urllib.parse.urlencode(
        {
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": " ".join(SCOPES),
            "access_type": "offline",
            "prompt": "consent",
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
    )
    return f"{AUTH_URL}?{query}"


def _post_form(url: str, fields: dict[str, str]) -> dict:
    body = urllib.parse.urlencode(fields).encode()
    request = urllib.request.Request(url, data=body, method="POST")
    request.add_header("Content-Type", "application/x-www-form-urlencoded")
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.loads(response.read().decode())
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode(errors="replace")
        raise GoogleHealthError(f"Token request failed ({exc.code}): {detail}", status=exc.code) from exc


def exchange_code(
    *,
    client_id: str,
    client_secret: str,
    code: str,
    redirect_uri: str,
    verifier: str,
) -> dict:
    payload = _post_form(
        TOKEN_URL,
        {
            "client_id": client_id,
            "client_secret": client_secret,
            "code": code,
            "code_verifier": verifier,
            "grant_type": "authorization_code",
            "redirect_uri": redirect_uri,
        },
    )
    payload["obtained_at"] = datetime.now(timezone.utc).isoformat()
    return payload


def save_token(path: Path, token: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(token, indent=2))
    path.chmod(0o600)


def load_token(path: Path) -> dict | None:
    if not path.exists():
        return None
    return json.loads(path.read_text())


def refresh_token(client_id: str, client_secret: str, token: dict) -> dict:
    refresh = token.get("refresh_token")
    if not refresh:
        raise GoogleHealthError("No refresh token stored. Connect Google Health again.")
    payload = _post_form(
        TOKEN_URL,
        {
            "client_id": client_id,
            "client_secret": client_secret,
            "refresh_token": refresh,
            "grant_type": "refresh_token",
        },
    )
    token = dict(token)
    token["access_token"] = payload["access_token"]
    token["expires_in"] = payload.get("expires_in", 3600)
    token["obtained_at"] = datetime.now(timezone.utc).isoformat()
    if payload.get("refresh_token"):
        token["refresh_token"] = payload["refresh_token"]
    return token


def token_expired(token: dict, skew_seconds: int = 60) -> bool:
    obtained = token.get("obtained_at")
    expires_in = int(token.get("expires_in") or 0)
    if not obtained or not token.get("access_token"):
        return True
    obtained_at = datetime.fromisoformat(obtained)
    if obtained_at.tzinfo is None:
        obtained_at = obtained_at.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc) >= obtained_at + timedelta(seconds=max(expires_in - skew_seconds, 0))


def utc_offset_seconds(moment: datetime, zone: ZoneInfo | None) -> str:
    local = moment if zone is None else moment.astimezone(zone)
    offset = local.utcoffset() or timedelta(0)
    return f"{int(offset.total_seconds())}s"


def _sample_time(reading: Reading, zone: ZoneInfo | None) -> dict[str, str]:
    moment = reading.measured_at
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    physical = moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"physicalTime": physical, "utcOffset": utc_offset_seconds(moment, zone)}


def _data_source(reading: Reading) -> dict:
    return {
        "recordingMethod": "ACTIVELY_MEASURED",
        "device": {
            "formFactor": "SCALE",
            "manufacturer": "Xiaomi",
            "displayName": reading.model,
        },
    }


def weight_body(reading: Reading, zone: ZoneInfo | None) -> dict:
    grams = int(round(reading.weight_kg * 1000))
    return {
        "dataSource": _data_source(reading),
        "weight": {
            "weightGrams": grams,
            "sampleTime": _sample_time(reading, zone),
            "notes": "Synced from Xiaomi scale",
        },
    }


def body_fat_body(reading: Reading, zone: ZoneInfo | None) -> dict:
    if reading.body_fat_percent is None:
        raise GoogleHealthError("Reading has no body fat estimate")
    return {
        "dataSource": _data_source(reading),
        "bodyFat": {
            "percentage": reading.body_fat_percent,
            "sampleTime": _sample_time(reading, zone),
        },
    }


class GoogleHealthClient:
    def __init__(self, client_id: str, client_secret: str, token_path: Path):
        self.client_id = client_id
        self.client_secret = client_secret
        self.token_path = token_path

    def connected(self) -> bool:
        token = load_token(self.token_path)
        return bool(token and token.get("refresh_token"))

    def access_token(self) -> str:
        token = load_token(self.token_path)
        if not token:
            raise GoogleHealthError("Google Health is not connected")
        if token_expired(token):
            token = refresh_token(self.client_id, self.client_secret, token)
            save_token(self.token_path, token)
        return token["access_token"]

    def request(self, method: str, path: str, body: dict | None = None) -> dict:
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(API_ROOT + path, data=data, method=method)
        request.add_header("Authorization", f"Bearer {self.access_token()}")
        request.add_header("Accept", "application/json")
        if body is not None:
            request.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                raw = response.read().decode()
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode(errors="replace")
            reason = None
            try:
                parsed = json.loads(detail)
                details = parsed.get("error", {}).get("details") or []
                if details:
                    reason = details[0].get("reason")
                message = parsed.get("error", {}).get("message") or detail
            except json.JSONDecodeError:
                message = detail
            raise GoogleHealthError(message, status=exc.code, reason=reason) from exc

    def identity(self) -> dict:
        return self.request("GET", "/users/me/identity")

    def create_weight(self, reading: Reading, zone: ZoneInfo | None) -> str:
        return self._create("weight", weight_body(reading, zone))

    def create_body_fat(self, reading: Reading, zone: ZoneInfo | None) -> str:
        return self._create("body-fat", body_fat_body(reading, zone))

    def recent_weights(self) -> list[dict]:
        payload = self.request("GET", "/users/me/dataTypes/weight/dataPoints?pageSize=20")
        return list(payload.get("dataPoints") or [])

    def _create(self, data_type: str, body: dict) -> str:
        payload = self.request("POST", f"/users/me/dataTypes/{data_type}/dataPoints", body)
        response = payload.get("response") if isinstance(payload.get("response"), dict) else payload
        name = response.get("name") if isinstance(response, dict) else None
        if not name and payload.get("done") is False:
            raise GoogleHealthError("Google Health accepted the write but has not finished it yet")
        return name or ""


def already_uploaded(points: list[dict], reading: Reading, zone: ZoneInfo | None) -> str | None:
    """Return an existing data point name if this weigh-in is already in Google Health."""
    wanted = _sample_time(reading, zone)["physicalTime"]
    grams = int(round(reading.weight_kg * 1000))
    for point in points:
        weight = point.get("weight") or {}
        sample = (weight.get("sampleTime") or {}).get("physicalTime")
        value = weight.get("weightGrams")
        if sample == wanted and value is not None and int(round(float(value))) == grams:
            return point.get("name")
    return None
