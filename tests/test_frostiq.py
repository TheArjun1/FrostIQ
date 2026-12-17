"""Run:  python -m unittest discover -s tests -v   (no extra packages needed)."""
import json
import sys
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from frostiq import api, lambdas, server  # noqa: E402
from frostiq.service import BadRequest, Service  # noqa: E402
from frostiq.simulator import DeviceSimulator  # noqa: E402
from frostiq.store import Conflict, DynamoStore, SqliteStore  # noqa: E402
from frostiq.validation import iso  # noqa: E402

DEV, SHP = "frostiq-dev-001", "SHP-001"
OPERATOR = {"name": "op", "role": "operator"}


class Base(unittest.TestCase):
    def make_store(self):
        return SqliteStore()

    def setUp(self):
        self.now = 1_800_000_000.0
        self.seq = 0
        self.service = Service(self.make_store(), clock=lambda: self.now)
        self.service.seed()

    def payload(self, temp, **extra):
        self.seq += 1
        return {"device_id": DEV, "sequence_number": self.seq,
                "measurement_timestamp": iso(self.now), "temperature_c": temp,
                "humidity_percent": 45, "battery_percent": 90, "source_type": "simulated",
                **extra}

    def send(self, temps, every=5):
        results = []
        for temp in temps:
            self.now += every
            results.append(self.service.ingest(self.payload(temp)))
        return results

    def incidents(self, kind=None):
        return [i for i in self.service.incidents() if kind in (None, i["type"])]

    def state(self):
        return self.service.shipment(SHP)["state"]


class MandatoryScenarios(Base):
    def test_01_normal_readings(self):
        self.send([5.0] * 10)
        self.assertEqual(self.incidents(), [])
        self.assertEqual(self.state()["exposure_s"], 0)

    def test_02_above_limit_single_reading_waits_for_persistence(self):
        self.send([5.0, 9.0])
        self.assertEqual(self.incidents(), [])
        self.assertEqual(self.service.shipment(SHP)["risk"]["factors"][0]["points"], 20)

    def test_03_sustained_excursion(self):
        self.send([5.0] + [11.0] * 6)
        [incident] = self.incidents("temperature_excursion")
        self.assertEqual((incident["severity"], incident["status"]), ("warning", "open"))
        self.assertEqual(incident["exposure_s"], 25)
        self.assertEqual(incident["peak_c"], 11.0)

    def test_04_short_excursion_recovers(self):
        self.send([5.0, 9.0, 9.0, 5.0, 5.0])
        self.assertEqual(self.incidents(), [])
        self.assertEqual(self.state()["exposure_s"], 10)

    def test_05_gradual_warming(self):
        self.send([5 + 0.2 * n for n in range(30)])
        self.assertEqual(len(self.incidents("temperature_excursion")), 1)

    def test_06_sudden_spike_flagged_and_critical(self):
        self.send([5.0] * 10 + [15.0])
        self.assertIn("sudden_change", [a["type"] for a in self.state()["anomalies"]])
        self.assertEqual(self.incidents(), [], "anomaly alone is not an excursion")
        self.send([15.0] * 3)
        self.assertEqual(self.incidents()[0]["severity"], "critical")

    def test_07_missing_readings_not_counted_as_exposure(self):
        self.send([11.0])
        self.send([11.0], every=100)
        self.assertEqual(self.state()["unknown_gap_s"], 100)
        self.assertEqual(self.state()["exposure_s"], 0)
        self.assertEqual(self.incidents(), [])

    def test_08_device_disconnection_and_return(self):
        self.send([5.0] * 3)
        self.now += 30
        self.service.tick()
        self.service.tick()
        [incident] = self.incidents("device_offline")
        self.assertEqual(self.incidents("temperature_excursion"), [])
        self.send([5.0])
        self.assertFalse(self.service.incident(incident["incident_id"])["condition_active"])
        self.assertEqual(self.service.incident(incident["incident_id"])["status"], "open")

    def test_09_duplicate_messages(self):
        self.send([11.0, 11.0, 11.0])
        self.now += 5
        message = self.payload(11.0)
        self.assertEqual(self.service.ingest(message)["status"], "accepted")
        exposure = self.state()["exposure_s"]
        self.assertEqual(self.service.ingest(message)["status"], "duplicate")
        self.assertEqual(self.state()["exposure_s"], exposure)
        self.assertEqual(self.state()["counts"]["duplicate"], 1)
        self.assertEqual(len(self.incidents()), 1)

    def test_10_out_of_order_messages(self):
        old = self.payload(20.0)
        self.send([5.0, 5.0])
        self.assertEqual(self.service.ingest(old)["status"], "late")
        self.assertEqual(self.state()["temperature_c"], 5.0)
        self.assertEqual(len(self.service.telemetry(SHP)), 3)

    def test_11_invalid_payloads(self):
        bad = [None, [], {}, self.payload("hot"), self.payload(float("nan")),
               self.payload(5, device_id="../etc"), self.payload(5, source_type="guess"),
               self.payload(5, sequence_number=-1), self.payload(5, humidity_percent=200),
               self.payload(5, measurement_timestamp="yesterday"),
               self.payload(5, measurement_timestamp=iso(self.now + 3600)),
               self.payload(5, device_id="unregistered")]
        for message in bad:
            self.assertEqual(self.service.ingest(message)["status"], "rejected", message)
        spoofed = self.service.ingest(self.payload(5), topic_device_id="frostiq-dev-002")
        self.assertEqual(spoofed["status"], "rejected")
        self.assertEqual(self.service.telemetry(SHP), [])

    def test_12_unauthorised_requests(self):
        call = lambda m, p, u, b=None: api.handle(self.service, m, p, {}, b, u)[0]
        viewer = {"name": "v", "role": "viewer"}
        self.assertEqual(call("GET", "/api/overview", None), 401)
        self.assertEqual(call("GET", "/api/audit", viewer), 403)
        self.assertEqual(call("POST", "/api/configs/demo-2-8", OPERATOR, {"max_c": 99}), 403)
        self.assertEqual(call("POST", "/api/incidents/x/acknowledge", viewer, {}), 403)
        self.assertEqual(call("GET", "/api/overview", {"name": "x", "role": "root"}), 403)

    def test_13_database_failure_then_retry(self):
        self.send([11.0, 11.0])
        self.now += 5
        message = self.payload(11.0)
        real_put = self.service.store.put

        def broken(pk, *args):
            if pk == "STATE":
                raise OSError("database unavailable")
            return real_put(pk, *args)

        self.service.store.put = broken
        with self.assertRaises(OSError):
            self.service.ingest(message)
        self.service.store.put = real_put
        self.now += 7  # a real retry happens later
        self.assertEqual(self.service.ingest(message)["status"], "accepted")
        self.assertEqual(len(self.incidents()), 1, "retry must not duplicate incidents")
        self.assertEqual(self.state()["exposure_s"], 10)
        self.assertEqual(len(self.service.store.query("NOTIF")), 1)

    def test_14_notification_failure_keeps_incident(self):
        self.send([11.0] * 4)
        [note] = self.service.store.query("NOTIF")

        def failing(subject, message):
            raise ConnectionError("SNS down")

        self.assertEqual(self.service.deliver_notification(note["key"], failing)["status"],
                         "failed")
        self.assertEqual(len(self.incidents()), 1)
        sent = []
        self.service.deliver_notification(note["key"], lambda s, m: sent.append(s))
        self.service.deliver_notification(note["key"], lambda s, m: sent.append(s))
        self.assertEqual(len(sent), 1)

    def test_15_concurrent_devices(self):
        errors = []

        def run(number):
            try:
                simulator = DeviceSimulator(f"frostiq-dev-{number:03d}", "sustained", seed=number)
                for step in range(30):
                    self.service.ingest(simulator.next(self.now - 150 + step * 5),
                                        received=self.now)
            except Exception as error:
                errors.append(error)

        threads = [threading.Thread(target=run, args=(n,)) for n in range(1, 5)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(errors, [])
        self.assertEqual(len(self.incidents("temperature_excursion")), 4)
        for shipment in self.service.shipments():
            self.assertEqual(shipment["state"]["counts"]["accepted"], 30)


class Behaviour(Base):
    def test_sensor_fault_is_not_an_excursion(self):
        self.send([None, None, None])
        self.assertEqual([i["type"] for i in self.incidents()], ["sensor_fault"])
        self.send([999.0])
        self.send([5.0])
        self.assertFalse(self.incidents()[0]["condition_active"])

    def test_hysteresis_and_recovery(self):
        self.send([11.0] * 4 + [7.8] * 6)
        self.assertTrue(self.incidents()[0]["condition_active"], "7.8 is inside hysteresis")
        self.send([5.0] * 3)
        self.assertFalse(self.incidents()[0]["condition_active"])

    def test_low_temperature_excursion(self):
        self.send([-1.0] * 4)
        self.assertEqual(self.incidents()[0]["peak_c"], -1.0)

    def test_human_workflow(self):
        self.send([11.0] * 4)
        incident_id = self.incidents()[0]["incident_id"]
        with self.assertRaises(BadRequest):
            self.service.act(incident_id, "resolve", {"note": "long enough note"}, "op")
        self.service.act(incident_id, "acknowledge", {}, "op")
        self.service.act(incident_id, "checklist", {"index": 0, "done": True}, "op")
        self.send([5.0] * 4)
        self.assertEqual(self.service.incident(incident_id)["status"], "acknowledged")
        with self.assertRaises(BadRequest):
            self.service.act(incident_id, "resolve", {"note": "ok"}, "op")
        done = self.service.act(incident_id, "resolve", {"note": "Door seal replaced"}, "op")
        self.assertEqual(done["status"], "resolved")
        text = " ".join(self.service.summary(incident_id)["lines"])
        self.assertIn("SIMULATED", text)
        self.assertIn("11.00", text)

    def test_escalation_once(self):
        self.send([11.0] * 4)
        self.now += 61
        self.service.tick()
        self.service.tick()
        reasons = [n["reason"] for n in self.service.store.query("NOTIF")]
        self.assertEqual(reasons.count("escalated"), 1)

    def test_config_validation(self):
        for body in ({"max_c": 2}, {"max_c": "x"}, {"max_gap_s": 0}, {"nope": 1}):
            with self.assertRaises(BadRequest):
                self.service.save_config("demo-2-8", body, "admin")
        self.assertEqual(self.service.save_config("demo-2-8", {"max_c": 9}, "admin")["max_c"], 9)

    def test_csv_and_pagination(self):
        self.send([5.0] * 5)
        status, kind, text = api.handle(self.service, "GET", f"/api/shipments/{SHP}/export",
                                        {}, None, OPERATOR)
        self.assertEqual((status, kind, len(text.strip().splitlines())), (200, "text/csv", 6))
        get = lambda q: api.handle(self.service, "GET", f"/api/shipments/{SHP}/telemetry",
                                   q, None, OPERATOR)
        first = get({"limit": "3"})[2]
        older = get({"limit": "3", "before": first["next_before"]})[2]
        self.assertEqual((len(first["items"]), len(older["items"])), (3, 2))
        self.assertEqual(get({"limit": "0"})[0], 400)


class ConditionFailed(Exception):
    response = {"Error": {"Code": "ConditionalCheckFailedException"}}


class FakeTable:
    """In-memory stand-in for a boto3 Table. It is NOT real DynamoDB."""

    def __init__(self):
        self.items, self.lock = {}, threading.Lock()

    def get_item(self, Key, ConsistentRead):
        item = self.items.get((Key["pk"], Key["sk"]))
        return {"Item": dict(item)} if item else {}

    def put_item(self, Item, ConditionExpression, ExpressionAttributeNames=None,
                 ExpressionAttributeValues=None):
        with self.lock:
            key = (Item["pk"], Item["sk"])
            old = self.items.get(key)
            if ConditionExpression == "attribute_not_exists(pk)":
                ok = old is None
            else:
                ok = old is not None and old["version"] == ExpressionAttributeValues[":v"]
            if not ok:
                raise ConditionFailed()
            self.items[key] = dict(Item)

    def query(self, KeyConditionExpression, ExpressionAttributeValues, ScanIndexForward,
              Limit=None, ExclusiveStartKey=None):
        values = ExpressionAttributeValues
        keys = sorted((k for k in self.items if k[0] == values[":pk"]
                       and (":before" not in values or k[1] < values[":before"])),
                      reverse=not ScanIndexForward)
        if ExclusiveStartKey:
            keys = keys[keys.index((ExclusiveStartKey["pk"], ExclusiveStartKey["sk"])) + 1:]
        size = min(Limit or 7, 7)  # small pages to exercise pagination
        page = {"Items": [self.items[k] for k in keys[:size]]}
        if len(keys) > size:
            page["LastEvaluatedKey"] = {"pk": keys[size - 1][0], "sk": keys[size - 1][1]}
        return page


class OnDynamoAdapter(MandatoryScenarios):
    """Repeat all mandatory scenarios through the DynamoDB adapter (fake table)."""

    def make_store(self):
        return DynamoStore(FakeTable())

    def test_version_conflict(self):
        store = DynamoStore(FakeTable())
        store.create("a", "b", {"n": 1})
        store.put("a", "b", {"n": 2}, 1)
        with self.assertRaises(Conflict):
            store.put("a", "b", {"n": 3}, 1)


class LambdaHandlers(Base):
    def setUp(self):
        super().setUp()
        self.real = lambdas.get_service
        lambdas.get_service = lambda: self.service

    def tearDown(self):
        lambdas.get_service = self.real

    def test_ingest_event_shape(self):
        event = {**self.payload(5.0), "topic_device_id": DEV, "cloud_ms": int(self.now * 1000)}
        self.assertEqual(lambdas.ingest(event, None)["status"], "accepted")

    def test_http_requires_group(self):
        def call(claims):
            context = {"http": {"method": "GET"}}
            if claims:
                context["authorizer"] = {"jwt": {"claims": claims}}
            return lambdas.http({"requestContext": context, "rawPath": "/api/overview"},
                                None)["statusCode"]
        self.assertEqual(call(None), 401)
        self.assertEqual(call({"sub": "1"}), 401)
        self.assertEqual(call({"sub": "1", "cognito:groups": "[viewer]"}), 200)


class RealHttp(unittest.TestCase):
    def setUp(self):
        service = Service(SqliteStore())
        service.seed()
        auth = server.Auth({r: "test-password-1" for r in api.ROLES})
        self.http = server.make_server(service, auth, port=0)
        threading.Thread(target=self.http.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.http.server_port}"

    def tearDown(self):
        for number in range(1, 5):
            self.http.lab.stop(f"frostiq-dev-{number:03d}")
        self.http.shutdown()
        self.http.server_close()

    def call(self, path, body=None, token=None, raw=None):
        data = raw if raw is not None else (json.dumps(body).encode() if body else None)
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        try:
            with urllib.request.urlopen(urllib.request.Request(
                    self.base + path, data=data, headers=headers), timeout=5) as response:
                return response.status, response.read().decode()
        except urllib.error.HTTPError as error:
            return error.code, error.read().decode()

    def login(self, name, password="test-password-1"):
        status, text = self.call("/api/login", {"username": name, "password": password})
        return json.loads(text).get("token") if status == 200 else None

    def test_login_roles_and_static(self):
        self.assertEqual(self.call("/")[0], 200)
        self.assertEqual(self.call("/api/overview")[0], 401)
        self.assertIsNone(self.login("admin", "wrong"))
        token = self.login("viewer")
        self.assertEqual(self.call("/api/overview", token=token)[0], 200)
        self.assertEqual(self.call("/api/overview", token=token[:-2] + "zz")[0], 401)
        self.assertEqual(self.call("/api/lab/start", {"device_id": DEV}, token)[0], 403)
        self.assertEqual(self.call("/../run.py", token=token)[0], 404)
        self.assertEqual(self.call("/api/devices", token=self.login("admin"), raw=b"{bad")[0], 400)

    def test_repeated_failures_lock_out(self):
        for _ in range(5):
            self.login("operator", "wrong")
        self.assertIsNone(self.login("operator"))


if __name__ == "__main__":
    unittest.main()
