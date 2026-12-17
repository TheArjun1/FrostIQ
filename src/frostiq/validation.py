"""Telemetry payload validation. Pure functions, no I/O."""
import math
import re
from datetime import datetime, timezone

ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
MAX_FUTURE_SKEW_S = 300
# Plausibility range of the sensor itself, not a product limit.
SENSOR_MIN_C, SENSOR_MAX_C = -90.0, 85.0
SOURCE_TYPES = ("simulated", "physical")


class Invalid(ValueError):
    pass


def iso(epoch):
    return datetime.fromtimestamp(epoch, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def parse_time(text):
    if not isinstance(text, str):
        raise Invalid("measurement_timestamp must be an ISO-8601 string")
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        raise Invalid("measurement_timestamp is not valid ISO-8601")
    if parsed.tzinfo is None:
        raise Invalid("measurement_timestamp needs a timezone")
    return parsed.timestamp()


def _number(value, name, low, high):
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise Invalid(f"{name} must be a finite number or null")
    if not low <= value <= high:
        raise Invalid(f"{name} outside {low}..{high}")
    return float(value)


def validate(payload, now):
    """Return a normalised reading or raise Invalid."""
    if not isinstance(payload, dict):
        raise Invalid("payload must be a JSON object")
    device_id = payload.get("device_id")
    if not isinstance(device_id, str) or not ID_PATTERN.match(device_id):
        raise Invalid("device_id missing or malformed")
    seq = payload.get("sequence_number")
    if isinstance(seq, bool) or not isinstance(seq, int) or not 0 <= seq < 10 ** 12:
        raise Invalid("sequence_number must be a non-negative integer")
    measured = parse_time(payload.get("measurement_timestamp"))
    if measured > now + MAX_FUTURE_SKEW_S:
        raise Invalid("measurement_timestamp is in the future")
    if measured < 0:
        raise Invalid("measurement_timestamp is before 1970")
    source = payload.get("source_type")
    if source not in SOURCE_TYPES:
        raise Invalid("source_type must be 'simulated' or 'physical'")

    temperature = _number(payload.get("temperature_c"), "temperature_c", -1000, 1000)
    status = "valid"
    # A missing or implausible temperature is a sensor fault, not an excursion.
    if (payload.get("sensor_status") == "fault" or temperature is None
            or not SENSOR_MIN_C <= temperature <= SENSOR_MAX_C):
        status = "sensor_fault"
        temperature = None
    return {
        "device_id": device_id,
        "sequence_number": seq,
        "measured": measured,
        "measurement_timestamp": iso(measured),
        "temperature_c": temperature,
        "humidity_percent": _number(payload.get("humidity_percent"), "humidity_percent", 0, 100),
        "battery_percent": _number(payload.get("battery_percent"), "battery_percent", 0, 100),
        "source_type": source,
        "validation_status": status,
    }
