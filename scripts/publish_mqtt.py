"""Publish SIMULATED telemetry to AWS IoT Core over MQTT/TLS with a device certificate.

Needs:  pip install "paho-mqtt>=2,<3"
Usage:  python scripts/publish_mqtt.py --endpoint xxx-ats.iot.ap-south-1.amazonaws.com \
            --device-id frostiq-dev-001 --scenario sustained
"""
import argparse
import json
import ssl
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from frostiq.simulator import SCENARIOS, DeviceSimulator  # noqa: E402


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--endpoint", required=True)
    parser.add_argument("--device-id", required=True)
    parser.add_argument("--scenario", choices=SCENARIOS, default="normal")
    parser.add_argument("--interval", type=float, default=5.0)
    parser.add_argument("--count", type=int, default=60)
    args = parser.parse_args()
    try:
        import paho.mqtt.client as mqtt
    except ImportError:
        sys.exit('Install the MQTT library first: pip install "paho-mqtt>=2,<3"')

    certs = ROOT / "certs" / args.device_id
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=args.device_id)
    client.tls_set(ca_certs=str(certs / "ca.pem"), certfile=str(certs / "cert.pem"),
                   keyfile=str(certs / "private.key"), tls_version=ssl.PROTOCOL_TLS_CLIENT)
    client.connect(args.endpoint, 8883, keepalive=30)
    client.loop_start()
    deadline = time.time() + 15
    while not client.is_connected():
        if time.time() > deadline:
            sys.exit("Could not connect. Check endpoint, certificate, policy and thing name.")
        time.sleep(0.2)

    topic = f"frostiq/v1/devices/{args.device_id}/telemetry"
    simulator = DeviceSimulator(args.device_id, args.scenario, interval_s=args.interval)
    for _ in range(args.count):
        payload = simulator.next(time.time())
        if payload:
            info = client.publish(topic, json.dumps(payload), qos=1)
            info.wait_for_publish(timeout=10)
            state = "acknowledged" if info.is_published() else "NOT acknowledged"
            print(f"[SIMULATED] seq={payload['sequence_number']} "
                  f"temp={payload['temperature_c']} {state}")
        else:
            print("[SIMULATED] nothing sent (scenario gap)")
        time.sleep(args.interval)
    client.loop_stop()
    client.disconnect()


if __name__ == "__main__":
    main()
