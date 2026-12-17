"""Humidity rules, device keys and HTTP ingestion, time filter, sensor abstraction."""
import json
import sys
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_frostiq import DEV, SHP, OPERATOR, Base  # noqa: E402

from frostiq import api, lambdas, server  # noqa: E402
from frostiq.sensors import SimulatedSensor  # noqa: E402
from frostiq.service import BadRequest, Service, Unauthorized  # noqa: E402
from frostiq.store import SqliteStore  # noqa: E402
from frostiq.validation import iso  # noqa: E402


class Humidity(Base):
    def send_humidity(self, values, every=5):
        for value in values:
            self.now += every
            self.service.ingest(self.payload(5.0, humidity_percent=value))

    def test_sustained_high_humidity_opens_incident_and_clears(self):
        self.send_humidity([45] + [92] * 5)
        [incident] = self.incidents("humidity_excursion")
        self.assertEqual(incident["peak_humidity"], 92.0)
        self.assertEqual(self.incidents("temperature_excursion"), [])
        self.send_humidity([45] * 4)
        self.assertFalse(self.incidents("humidity_excursion")[0]["condition_active"])
        self.assertIn("Humidity", " ".join(self.service.summary(incident["incident_id"])["lines"]))

    def test_short_humidity_blip_is_ignored(self):
        self.send_humidity([45, 92, 92, 45, 45])
        self.assertEqual(self.incidents(), [])

    def test_humidity_gap_restarts_timer(self):
        self.send_humidity([92])
        self.send_humidity([92], every=100)  # unknown period in between
        self.assertEqual(self.incidents(), [])

    def test_rule_can_be_disabled_and_validated(self):
        self.service.save_config("demo-2-8", {"min_humidity": None, "max_humidity": None}, "admin")
        self.send_humidity([95] * 6)
        self.assertEqual(self.incidents(), [])
        for body in ({"min_humidity": 50}, {"min_humidity": 70, "max_humidity": 60},
                     {"min_humidity": -5, "max_humidity": 60}):
            with self.assertRaises(BadRequest):
                self.service.save_config("demo-2-8", body, "admin")


class DeviceKeys(Base):
    def test_key_lifecycle(self):
        created = self.service.register_device({"device_id": "new-dev-1"}, "admin")
        key = created["api_key"]
        self.assertTrue(key.startswith("fq_"))
        listing = json.dumps(self.service.store.query("DEVICE"))
        self.assertNotIn(key, listing)
        self.assertNotIn("key_hash", listing)
        self.assertNotIn(key, json.dumps(self.service.store.query("DEVKEY")), "only a hash is stored")
        # unassigned devices are accepted by authentication but rejected by ingestion
        message = {**self.payload(5.0), "device_id": "new-dev-1"}
        self.assertEqual(self.service.device_ingest(key, message)["status"], "rejected")
        new_key = self.service.issue_key("new-dev-1", "admin")
        with self.assertRaises(Unauthorized):
            self.service.device_ingest(key, message)
        self.service.device_ingest(new_key, message)

    def test_key_only_works_for_its_own_device(self):
        key = self.service.issue_key(DEV, "admin")
        self.now += 5
        self.assertEqual(self.service.device_ingest(key, self.payload(5.0))["status"], "accepted")
        other = {**self.payload(5.0), "device_id": "frostiq-dev-002"}
        with self.assertRaises(Unauthorized):
            self.service.device_ingest(key, other)
        for bad_key in ("", None, "fq_wrong"):
            with self.assertRaises(Unauthorized):
                self.service.device_ingest(bad_key, self.payload(5.0))
        with self.assertRaises(Unauthorized):
            self.service.device_ingest(key, {"device_id": "../x"})
        with self.assertRaises(BadRequest):
            self.service.device_ingest(key, [])

    def test_admin_only_routes(self):
        call = lambda user, path, body=None: api.handle(self.service, "POST", path, {}, body or {}, user)
        self.assertEqual(call(OPERATOR, "/api/devices/frostiq-dev-001/rotate-key")[0], 403)
        status, _, body = call({"name": "a", "role": "admin"}, "/api/devices/frostiq-dev-001/rotate-key")
        self.assertEqual(status, 200)
        self.assertIn("api_key", body)
        self.assertEqual(call({"name": "a", "role": "admin"}, "/api/devices/missing/rotate-key")[0], 404)

    def test_lambda_route_needs_no_user_but_needs_key(self):
        real = lambdas.get_service
        lambdas.get_service = lambda: self.service
        try:
            key = self.service.issue_key(DEV, "admin")
            self.now += 5

            def call(device_key):
                return lambdas.http({"requestContext": {"http": {"method": "POST"}},
                                     "rawPath": "/api/readings",
                                     "headers": {"X-Device-Key": device_key},
                                     "body": json.dumps(self.payload(5.0))}, None)["statusCode"]
            self.assertEqual(call("fq_wrong"), 401)
            self.assertEqual(call(key), 200)
        finally:
            lambdas.get_service = real


class TimeFilterAndSensors(Base):
    def test_time_filter(self):
        self.send([5.0] * 10, every=10)
        rows = self.service.telemetry(SHP)
        start, end = rows[3]["measurement_timestamp"], rows[6]["measurement_timestamp"]
        get = lambda q: api.handle(self.service, "GET", f"/api/shipments/{SHP}/telemetry", q, None, OPERATOR)
        status, _, body = get({"from": start, "to": end})
        self.assertEqual((status, len(body["items"])), (200, 4))
        self.assertEqual(body["items"][0]["measurement_timestamp"], start)
        self.assertEqual(get({"from": "bad"})[0], 400)

    def test_simulated_sensor_is_labelled(self):
        sensor = SimulatedSensor("sensor_failure")
        readings = [sensor.read(0) for _ in range(14)]
        self.assertEqual(sensor.source_type, "simulated")
        self.assertIn("fault", [r["sensor_status"] for r in readings])

    def test_humid_scenario_end_to_end(self):
        sensor = SimulatedSensor("humid", seed=3)
        for step in range(30):
            self.now += 5
            reading = sensor.read(self.now)
            self.service.ingest({"device_id": DEV, "sequence_number": step,
                                 "measurement_timestamp": iso(self.now), "source_type": "simulated",
                                 **reading})
        self.assertEqual(len(self.incidents("humidity_excursion")), 1)


class DeviceHttp(unittest.TestCase):
    def setUp(self):
        self.service = Service(SqliteStore())
        self.service.seed()
        self.key = self.service.issue_key(DEV, "admin")
        auth = server.Auth({r: "test-password-1" for r in api.ROLES})
        self.http = server.make_server(self.service, auth, port=0)
        threading.Thread(target=self.http.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.http.server_port}/api/readings"

    def tearDown(self):
        self.http.shutdown()
        self.http.server_close()

    def post(self, body, key):
        request = urllib.request.Request(self.url, data=json.dumps(body).encode(),
                                         headers={"X-Device-Key": key} if key else {})
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                return response.status, json.loads(response.read())
        except urllib.error.HTTPError as error:
            return error.code, json.loads(error.read())

    def test_post_readings(self):
        import time
        body = {"device_id": DEV, "sequence_number": 1, "measurement_timestamp": iso(time.time()),
                "temperature_c": 5.1, "humidity_percent": 44, "battery_percent": None,
                "source_type": "physical"}
        self.assertEqual(self.post(body, None)[0], 401)
        self.assertEqual(self.post(body, "fq_wrong")[0], 401)
        status, result = self.post(body, self.key)
        self.assertEqual((status, result["status"]), (200, "accepted"))
        self.assertEqual(self.post(body, self.key)[1]["status"], "duplicate")
        status, result = self.post({**body, "sequence_number": 2, "temperature_c": "hot"}, self.key)
        self.assertEqual((status, result["status"]), (422, "rejected"))
        stored = self.service.telemetry(SHP)
        self.assertEqual((len(stored), stored[0]["source_type"]), (1, "physical"))


if __name__ == "__main__":
    unittest.main()
