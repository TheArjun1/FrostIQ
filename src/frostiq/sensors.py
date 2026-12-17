"""Hardware abstraction layer.

A sensor driver turns whatever hardware (or simulation) it wraps into one common reading.
The device client wraps each reading with the device id, sequence number, timestamp and
`source_type`, so the backend never needs to know which sensor produced it.

To add a sensor (for example a DHT22 or DS18B20 on a Raspberry Pi), subclass SensorDriver,
set `source_type = "physical"` and implement read(). Do that only on hardware you can test.
"""
from abc import ABC, abstractmethod

from .simulator import DeviceSimulator


class SensorDriver(ABC):
    source_type = "physical"

    @abstractmethod
    def read(self, now):
        """Return {"temperature_c", "humidity_percent", "battery_percent", "sensor_status"}
        or None when nothing should be sent this cycle. Never raise for a bad sensor:
        return temperature_c=None and sensor_status="fault" instead."""


class SimulatedSensor(SensorDriver):
    """Software-only sensor. Every reading it produces is labelled "simulated"."""
    source_type = "simulated"

    def __init__(self, scenario="normal", seed=0, interval_s=2.0):
        self._device = DeviceSimulator("simulated", scenario, seed, interval_s)

    def read(self, now):
        payload = self._device.next(now)
        if payload is None:
            return None
        return {key: payload[key] for key in
                ("temperature_c", "humidity_percent", "battery_percent", "sensor_status")}
