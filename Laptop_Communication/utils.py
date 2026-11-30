import json
from pathlib import Path


def read_expected_keys():
    sensors_path = Path(__file__).resolve().parent / "config" / "sensors.json"
    with open(sensors_path) as f:
        data = json.load(f)
    return set(data["sensors"])

def validate_serial_packet(raw, expected_sensor_keys):
    try:
        packet = json.loads(raw)
    except json.JSONDecodeError:
        #print(f"[SERIAL] Malformed JSON dropped: {raw!r}")
        return False

    missing = expected_sensor_keys - packet.keys()
    if missing:
        #print(f"[SERIAL] Packet missing fields {missing}, dropped: {packet}")
        return False
    return True
