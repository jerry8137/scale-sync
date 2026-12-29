from cryptography.hazmat.primitives.ciphers.aead import AESCCM

from scale_sync.protocols import (
    decode_advertisement,
    decode_mibeacon,
    decode_v1,
    decode_v2,
    short_uuid,
)


def test_short_uuid_accepts_bleak_form():
    assert short_uuid("0000181b-0000-1000-8000-00805f9b34fb") == 0x181B
    assert short_uuid("181d") == 0x181D


def test_v1_stabilized_kilograms():
    # 0x22: kg, stabilized, still loaded. Raw 15000 / 200 = 75.00 kg.
    payload = bytes.fromhex("22 98 3a e8 07 0c 1d 07 1e 00")
    frame = decode_v1("AA:BB:CC:DD:EE:FF", payload)
    assert frame is not None
    assert frame.weight_kg == 75.0
    assert frame.stabilized
    assert not frame.load_removed
    assert frame.scale_time is not None
    assert frame.scale_time.year == 2024


def test_v1_pounds_and_removed():
    # bit 0 = lbs, bit 5 = stabilized, bit 7 = removed. Raw 16500 / 100 = 165 lb.
    payload = bytes.fromhex("a3 74 40 e8 07 01 02 03 04 05")
    frame = decode_v1("AA:BB:CC:DD:EE:FF", payload)
    assert frame is not None
    assert frame.load_removed
    assert abs(frame.weight_kg - 165 * 0.45359237) < 0.001


def test_v2_impedance_packet():
    # kg header, impedance + stabilized. impedance 500, weight 15000 -> 75 kg.
    payload = bytes.fromhex("02 22 e8 07 0c 1d 07 1e 00 f4 01 98 3a")
    frame = decode_v2("AA:BB:CC:DD:EE:FF", payload)
    assert frame is not None
    assert frame.model == "mi-body-composition"
    assert frame.weight_kg == 75.0
    assert frame.impedance_ohm == 500
    assert frame.stabilized
    assert not frame.load_removed


def test_advertisement_routes_by_uuid():
    payload = bytes.fromhex("02 22 e8 07 0c 1d 07 1e 00 f4 01 98 3a")
    frame = decode_advertisement(
        "AA:BB:CC:DD:EE:FF",
        {"0000181b-0000-1000-8000-00805f9b34fb": payload},
    )
    assert frame is not None
    assert frame.weight_kg == 75.0


def _encrypt_s400(mac: str, bindkey: bytes, packed: int, profile: int = 1, counter: int = 7) -> bytes:
    device = (0x3BD5).to_bytes(2, "little")
    frame_count = bytes([counter])
    payload_counter = bytes([1, 2, 3])
    obj = OBJECT = (0x6E16).to_bytes(2, "little") + bytes([9, profile]) + packed.to_bytes(4, "little") + bytes(4)
    assert len(obj) == 12
    nonce = bytes(int(part, 16) for part in mac.split(":"))[::-1] + device + frame_count + payload_counter
    sealed = AESCCM(bindkey, tag_length=4).encrypt(nonce, obj, b"\x11")
    ciphertext, tag = sealed[:-4], sealed[-4:]
    return bytes([0x48, 0x59]) + device + frame_count + ciphertext + payload_counter + tag


def test_s400_weight_packet_decrypts():
    mac = "A4:C1:38:00:11:22"
    bindkey = bytes.fromhex("00112233445566778899aabbccddeeff")
    # 72.4 kg, heart rate 68, impedance 51.2 ohm at the stored tenths encoding.
    weight = 724
    heart = 68 - 50
    impedance = 512
    packed = weight | (heart << 11) | (impedance << 18)
    frame_bytes = _encrypt_s400(mac, bindkey, packed)
    frame = decode_mibeacon(mac, frame_bytes, mac, bindkey.hex())
    assert frame is not None
    assert frame.model == "xiaomi-s400"
    assert frame.weight_kg == 72.4
    assert frame.heart_rate_bpm == 68
    assert frame.impedance_ohm == 51.2
    assert not frame.stabilized


def test_s400_wrong_key_is_rejected():
    mac = "A4:C1:38:00:11:22"
    bindkey = bytes.fromhex("00112233445566778899aabbccddeeff")
    packed = 700 | (10 << 11) | (5000 << 18)
    frame_bytes = _encrypt_s400(mac, bindkey, packed)
    assert decode_mibeacon(mac, frame_bytes, mac, "ffeeddccbbaa99887766554433221100") is None
