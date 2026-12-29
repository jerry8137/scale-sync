"""Decode Xiaomi scale advertisements.

Classic Mi scales broadcast the measurement in plaintext. S200 and S400
broadcast an encrypted MiBeacon object and need the device bind key.
"""

from __future__ import annotations

from datetime import datetime

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESCCM

from scale_sync.models import ScaleFrame

UUID_BODY = 0x181B
UUID_WEIGHT = 0x181D
UUID_MIBEACON = 0xFE95

MODEL_V1 = "mi-scale"
MODEL_V2 = "mi-body-composition"
MODEL_S200 = "xiaomi-s200"
MODEL_S400 = "xiaomi-s400"

S200_DEVICES = {0x45C9, 0x4DCB}
S400_DEVICES = {0x30D9, 0x3BD5, 0x48CF, 0x4B05}

OBJECT_S200 = 0x4E16
OBJECT_S400 = 0x6E16

LB_TO_KG = 0.45359237
JIN_TO_KG = 0.5


def short_uuid(value: str) -> int | None:
    text = value.lower().strip()
    if text.startswith("0x"):
        text = text[2:]
    if len(text) == 4:
        try:
            return int(text, 16)
        except ValueError:
            return None
    compact = text.replace("-", "")
    if len(compact) == 32 and compact.startswith("0000") and compact.endswith("00001000800000805f9b34fb"):
        return int(compact[4:8], 16)
    return None


def looks_like_mac(value: str) -> bool:
    parts = value.upper().split(":")
    if len(parts) != 6:
        return False
    return all(len(part) == 2 and all(c in "0123456789ABCDEF" for c in part) for part in parts)


def normalize_mac(value: str) -> str:
    return value.strip().upper()


def _scale_time(year: int, month: int, day: int, hour: int, minute: int, second: int) -> datetime | None:
    if year < 2020 or year > 2100:
        return None
    try:
        return datetime(year, month, day, hour, minute, second)
    except ValueError:
        return None


def _weight_kg(raw: int, unit: str) -> float:
    if unit == "lbs":
        return (raw / 100.0) * LB_TO_KG
    if unit == "jin":
        return (raw / 100.0) * JIN_TO_KG
    return raw / 200.0


def decode_v1(address: str, payload: bytes) -> ScaleFrame | None:
    if len(payload) != 10:
        return None
    control = payload[0]
    raw = int.from_bytes(payload[1:3], "little")
    if control & 0x01:
        unit = "lbs"
    elif control & 0x10:
        unit = "jin"
    else:
        unit = "kg"
    year = int.from_bytes(payload[3:5], "little")
    return ScaleFrame(
        address=address,
        model=MODEL_V1,
        weight_kg=_weight_kg(raw, unit),
        stabilized=bool(control & 0x20),
        load_removed=bool(control & 0x80),
        scale_time=_scale_time(year, payload[5], payload[6], payload[7], payload[8], payload[9]),
        raw_hex=payload.hex(),
    )


def decode_v2(address: str, payload: bytes) -> ScaleFrame | None:
    if len(payload) != 13:
        return None
    control_0 = payload[0]
    control_1 = payload[1]
    if control_1 & 0x40:
        unit = "jin"
    elif control_0 & 0x01 or control_0 == 0x03:
        unit = "lbs"
    else:
        unit = "kg"
    year = int.from_bytes(payload[2:4], "little")
    impedance_raw = int.from_bytes(payload[9:11], "little")
    weight_raw = int.from_bytes(payload[11:13], "little")
    has_impedance = bool(control_1 & 0x02)
    impedance = None
    if has_impedance and 100 <= impedance_raw <= 3000:
        impedance = float(impedance_raw)
    return ScaleFrame(
        address=address,
        model=MODEL_V2,
        weight_kg=_weight_kg(weight_raw, unit),
        stabilized=bool(control_1 & 0x20),
        load_removed=bool(control_1 & 0x80),
        impedance_ohm=impedance,
        expects_impedance=True,
        scale_time=_scale_time(year, payload[4], payload[5], payload[6], payload[7], payload[8]),
        raw_hex=payload.hex(),
    )


def _mac_bytes(mac: str) -> bytes:
    return bytes(int(part, 16) for part in mac.split(":"))


def decrypt_mibeacon(frame: bytes, mac: str, bindkey_hex: str) -> bytes | None:
    """Return the 12-byte plaintext object, or None if the frame does not authenticate."""
    if len(frame) != 24 or not looks_like_mac(mac):
        return None
    if (frame[0] & 0x48) != 0x48:
        return None
    key = bytes.fromhex(bindkey_hex)
    nonce = _mac_bytes(mac)[::-1] + frame[2:5] + frame[17:20]
    ciphertext = frame[5:17]
    tag = frame[20:24]
    try:
        return AESCCM(key, tag_length=4).decrypt(nonce, ciphertext + tag, b"\x11")
    except (InvalidTag, ValueError):
        return None


def decode_mibeacon(address: str, payload: bytes, mac: str, bindkey_hex: str) -> ScaleFrame | None:
    if not bindkey_hex or not looks_like_mac(mac):
        return None
    plain = decrypt_mibeacon(payload, mac, bindkey_hex)
    if plain is None or len(plain) < 12 or plain[2] != 9:
        return None
    object_id = int.from_bytes(plain[0:2], "little")
    data = plain[3:12]
    profile_id = data[0]
    packed = int.from_bytes(data[1:5], "little")
    device_id = int.from_bytes(payload[2:4], "little")

    if object_id == OBJECT_S200 or device_id in S200_DEVICES:
        weight = packed / 100.0
        if weight <= 0:
            return None
        return ScaleFrame(
            address=address,
            model=MODEL_S200,
            weight_kg=weight,
            stabilized=True,
            load_removed=False,
            profile_id=profile_id,
            raw_hex=payload.hex(),
        )

    if object_id != OBJECT_S400 and device_id not in S400_DEVICES:
        return None

    raw_weight = packed & 0x7FF
    weight_tenths = 0 if raw_weight == 0x7FF else raw_weight
    hr_raw = (packed >> 11) & 0x7F
    impedance_tenths = packed >> 18
    heart_rate = hr_raw + 50 if 0 < hr_raw < 127 else None
    weight_kg = weight_tenths / 10.0 if weight_tenths else None
    impedance = impedance_tenths / 10.0 if impedance_tenths else None

    # The follow-up packet carries only the 250 kHz impedance.
    impedance_high = None
    impedance_low = None
    if weight_kg is None and heart_rate is None and impedance is not None:
        impedance_high = impedance
    else:
        impedance_low = impedance

    if weight_kg is None and impedance_high is None:
        return None

    # A weight packet with impedance is not finished yet: the 250 kHz packet follows.
    # Weight with no impedance means the person wore socks, and that packet is final.
    finished = weight_kg is not None and not impedance_low
    return ScaleFrame(
        address=address,
        model=MODEL_S400,
        weight_kg=weight_kg,
        stabilized=finished or impedance_high is not None,
        load_removed=False,
        impedance_ohm=impedance_low,
        impedance_high_ohm=impedance_high,
        heart_rate_bpm=heart_rate,
        profile_id=profile_id,
        expects_impedance=True,
        raw_hex=payload.hex(),
    )


def decode_advertisement(
    address: str,
    service_data: dict[str, bytes],
    *,
    bindkey: str = "",
    scale_mac: str = "",
) -> ScaleFrame | None:
    mac_for_crypto = scale_mac if looks_like_mac(scale_mac) else (address if looks_like_mac(address) else "")
    for uuid, payload in service_data.items():
        short = short_uuid(uuid)
        if short == UUID_WEIGHT:
            frame = decode_v1(address, bytes(payload))
            if frame:
                return frame
        elif short == UUID_BODY:
            frame = decode_v2(address, bytes(payload))
            if frame:
                return frame
        elif short == UUID_MIBEACON:
            frame = decode_mibeacon(address, bytes(payload), mac_for_crypto, bindkey)
            if frame:
                return frame
    return None


def is_scale_advertisement(name: str | None, service_uuids: list[str], service_data: dict[str, bytes]) -> bool:
    shorts = {short_uuid(item) for item in list(service_uuids) + list(service_data)}
    if shorts & {UUID_BODY, UUID_WEIGHT, UUID_MIBEACON}:
        # MiBeacon is used by many Xiaomi sensors. Treat it as a scale only when
        # the payload is the encrypted 24-byte measurement frame, or the name matches.
        if UUID_MIBEACON in shorts and not (shorts & {UUID_BODY, UUID_WEIGHT}):
            payload = next((bytes(v) for k, v in service_data.items() if short_uuid(k) == UUID_MIBEACON), b"")
            named = (name or "").upper()
            if len(payload) == 24 and (payload[0] & 0x48) == 0x48:
                return True
            return any(token in named for token in ("SCALE", "MIBFS", "MIBCS", "S400", "S200"))
        return True
    named = (name or "").upper()
    return any(token in named for token in ("MI SCALE", "MIBFS", "MIBCS", "MI_SCALE"))
