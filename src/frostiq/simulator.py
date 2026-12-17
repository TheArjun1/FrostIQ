"""Repeatable, labelled telemetry scenarios. All output is SIMULATED."""
import random

from .validation import iso

SCENARIOS = {
    "normal": "Stable readings near 5 C",
    "spike": "Sudden jump to about 15 C, then recovery",
    "short_excursion": "Brief rise above 8 C that recovers before the persistence window",
    "sustained": "Stays near 11 C",
    "gradual_warming": "Slow steady warming past 8 C",
    "sensor_failure": "Sensor returns no temperature, then recovers",
    "missing_readings": "Several readings are never sent",
    "disconnect": "Device goes silent, then reconnects",
    "humid": "Temperature normal but humidity rises to about 90 %",
}


def step(scenario, index, rng, interval_s=2.0):
    """Return (temperature or None, send?, label) for step `index`."""
    noise = rng.uniform(-0.2, 0.2)
    normal = round(5.0 + noise, 2)
    if scenario == "spike" and 10 <= index < 20:
        return round(15.0 + noise, 2), True, "anomaly"
    if scenario == "short_excursion" and 10 <= index < 13:
        return round(8.8 + noise, 2), True, "anomaly"
    if scenario == "sustained" and index >= 10:
        return round(11.0 + noise, 2), True, "anomaly"
    if scenario == "gradual_warming" and index >= 10:
        rise = min((index - 10) * 1.5 * interval_s / 60, 7.0)
        return round(5.0 + rise + noise / 4, 2), True, "anomaly" if rise > 0 else "normal"
    if scenario == "sensor_failure" and 10 <= index < 18:
        return None, True, "fault"
    if scenario == "missing_readings" and 10 <= index < 19:
        return None, False, "missing"
    if scenario == "disconnect" and 10 <= index < 30:
        return None, False, "offline"
    return normal, True, "normal"


class DeviceSimulator:
    def __init__(self, device_id, scenario="normal", seed=0, interval_s=2.0):
        if scenario not in SCENARIOS:
            raise ValueError(f"unknown scenario {scenario}")
        self.device_id, self.scenario, self.interval_s = device_id, scenario, interval_s
        self.rng = random.Random(seed)
        self.index = 0
        self.battery = 96.0

    def next(self, now):
        """Return the payload for time `now`, or None when nothing is sent."""
        index = self.index
        self.index += 1
        temperature, send, _ = step(self.scenario, index, self.rng, self.interval_s)
        self.battery = max(0.0, self.battery - 0.02)
        humidity = round(45 + self.rng.uniform(-3, 3), 1)
        if self.scenario == "humid" and index >= 10:
            humidity = round(90 + self.rng.uniform(-2, 2), 1)
        if not send:
            return None
        return {"device_id": self.device_id, "sequence_number": index,
                "measurement_timestamp": iso(now), "temperature_c": temperature,
                "humidity_percent": humidity, "battery_percent": round(self.battery, 1),
                "sensor_status": "fault" if temperature is None else "ok",
                "source_type": "simulated"}
