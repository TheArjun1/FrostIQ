"""Send readings to a FrostIQ server over HTTP with a device API key.

Works on any computer (for example a Raspberry Pi gateway). With the built-in simulated sensor
every reading is labelled SIMULATED. Unsent readings are buffered and retried.

  set FROSTIQ_DEVICE_KEY=fq_...           (PowerShell: $env:FROSTIQ_DEVICE_KEY="fq_...")
  python scripts/device_client.py --url http://127.0.0.1:8000 --device-id my-device-001 --scenario sustained
"""
import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from collections import deque
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from frostiq.sensors import SimulatedSensor  # noqa: E402
from frostiq.simulator import SCENARIOS  # noqa: E402


def post(url, key, payload):
    """Return (http_status, body). Raises OSError when the server cannot be reached."""
    request = urllib.request.Request(
        url.rstrip("/") + "/api/readings", data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "X-Device-Key": key})
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read() or b"{}")
    except urllib.error.URLError as error:
        raise OSError(str(error.reason))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", required=True)
    parser.add_argument("--device-id", required=True)
    parser.add_argument("--scenario", choices=SCENARIOS, default="normal")
    parser.add_argument("--interval", type=float, default=5.0)
    parser.add_argument("--count", type=int, default=60)
    args = parser.parse_args()
    key = os.environ.get("FROSTIQ_DEVICE_KEY")
    if not key:
        sys.exit("Set FROSTIQ_DEVICE_KEY first (the key is shown once when you register the device).")
    sensor = SimulatedSensor(args.scenario, interval_s=args.interval)
    buffer, sequence = deque(maxlen=1000), 0
    for _ in range(args.count):
        now = time.time()
        reading = sensor.read(now)
        if reading is not None:
            buffer.append({"device_id": args.device_id, "sequence_number": sequence,
                           "measurement_timestamp": datetime.fromtimestamp(
                               now, timezone.utc).isoformat().replace("+00:00", "Z"),
                           "source_type": sensor.source_type, **reading})
            sequence += 1
        while buffer:
            try:
                status, body = post(args.url, key, buffer[0])
            except OSError as error:
                print(f"server unreachable ({error}); {len(buffer)} reading(s) buffered")
                break
            if status == 401:
                sys.exit("Server rejected the device key.")
            label = "[SIMULATED] " if sensor.source_type == "simulated" else ""
            print(f"{label}seq={buffer[0]['sequence_number']} -> {status} {body.get('status') or body}")
            if status in (200, 422, 400):
                buffer.popleft()  # delivered, or permanently invalid
            else:
                break
        time.sleep(args.interval)


if __name__ == "__main__":
    main()
