"""Application logic shared by the local server and the AWS Lambda handlers."""
import hashlib
import hmac
import secrets
import time
import uuid

from . import engine, risk
from .store import Conflict
from .validation import ID_PATTERN, Invalid, iso, validate

CHECKLIST = {
    "temperature_excursion": [
        "Confirm the reading against an independent source if one exists",
        "Contact the carrier or site holding the shipment",
        "Check packaging, door status and refrigeration unit",
        "Record exposure duration and peak for quality review",
        "Refer the product-quality decision to authorised QA staff"],
    "sensor_fault": [
        "Inspect sensor wiring and probe", "Replace or recalibrate the device",
        "Record the period without usable readings"],
    "humidity_excursion": [
        "Check packaging seal, desiccant or humidity control",
        "Confirm the reading against an independent humidity source if one exists",
        "Record exposure duration for quality review",
        "Refer any product decision to authorised QA staff"],
    "device_offline": [
        "Check network coverage along the route", "Check device power and battery",
        "Retrieve buffered readings if the device stores them",
        "Record the period without data"],
}


class NotFound(Exception):
    pass


class BadRequest(Exception):
    pass


class Unauthorized(Exception):
    pass


def _retry(action, attempts=8):
    for attempt in range(attempts):
        try:
            return action()
        except Conflict:
            if attempt == attempts - 1:
                raise
            time.sleep(0.01 * (attempt + 1))


class Service:
    def __init__(self, store, clock=time.time):
        self.store = store
        self.clock = clock

    # ---- reference data -------------------------------------------------
    def seed(self):
        for key, config in engine.DEFAULT_CONFIGS.items():
            self.store.create("CONFIG", key, {"config_id": key, **config})
        for number, product in enumerate(
                ["Vaccine lot (demo)", "Insulin consignment (demo)",
                 "Biologics sample (demo)", "Reagent kit (demo)"], 1):
            shipment_id, device_id = f"SHP-{number:03d}", f"frostiq-dev-{number:03d}"
            if self.store.get("SHIPMENT", shipment_id)[0] is None:
                self.create_shipment({"shipment_id": shipment_id, "product": product,
                                      "origin": "Origin hub (demo)",
                                      "destination": "Destination hub (demo)",
                                      "config_id": "demo-2-8"}, "system")
                self.create_device({"device_id": device_id}, "system")
                self.assign(device_id, shipment_id, "system")

    def configs(self):
        return self.store.query("CONFIG")

    def config(self, config_id):
        config = self.store.get("CONFIG", config_id)[0]
        if not config:
            raise NotFound("configuration not found")
        return config

    def save_config(self, config_id, body, actor):
        if not ID_PATTERN.match(config_id or ""):
            raise BadRequest("invalid config id")
        base = engine.DEFAULT_CONFIGS["demo-2-8"]
        existing, version = self.store.get("CONFIG", config_id)
        merged = {**base, **(existing or {}), "config_id": config_id}
        for key, value in body.items():
            if key == "name":
                merged[key] = str(value)[:100]
            elif key in ("min_humidity", "max_humidity") and value is None:
                merged[key] = None  # null disables the humidity rule
            elif key in base:
                if isinstance(value, bool) or not isinstance(value, (int, float)) \
                        or not -1000 <= value <= 10 ** 7:
                    raise BadRequest(f"{key} must be a number")
                merged[key] = value
            elif key != "config_id":
                raise BadRequest(f"unknown field {key}")
        low_h, high_h = merged.get("min_humidity"), merged.get("max_humidity")
        if (low_h is None) != (high_h is None):
            raise BadRequest("set both humidity limits or leave both empty")
        if low_h is not None and not 0 <= low_h < high_h <= 100:
            raise BadRequest("humidity limits must satisfy 0 <= min < max <= 100")
        if merged["min_c"] + 2 * merged["hysteresis_c"] >= merged["max_c"]:
            raise BadRequest("min_c, max_c and hysteresis_c leave no recovery band")
        positive = ("max_gap_s", "offline_after_s", "fault_count", "critical_duration_s",
                    "critical_delta_c", "escalate_after_s")
        if any(merged[k] <= 0 for k in positive):
            raise BadRequest(", ".join(positive) + " must be positive")
        if any(merged[k] < 0 for k in ("persist_s", "recover_s", "hysteresis_c")):
            raise BadRequest("windows and hysteresis cannot be negative")
        self.store.put("CONFIG", config_id, merged, version)
        self.audit(actor, "config_saved", config_id, {"before": existing, "after": merged})
        return merged

    def create_shipment(self, body, actor):
        shipment_id = str(body.get("shipment_id", ""))
        if not ID_PATTERN.match(shipment_id):
            raise BadRequest("shipment_id: 1-64 letters, digits, - or _")
        self.config(str(body.get("config_id", "")))
        doc = {"shipment_id": shipment_id, "config_id": body["config_id"], "device_id": None,
               "created_at": iso(self.clock())}
        for key in ("product", "origin", "destination"):
            doc[key] = str(body.get(key, ""))[:120]
        if not self.store.create("SHIPMENT", shipment_id, doc):
            raise BadRequest("shipment already exists")
        self.audit(actor, "shipment_created", shipment_id, doc)
        return doc

    def create_device(self, body, actor):
        device_id = str(body.get("device_id", ""))
        if not ID_PATTERN.match(device_id):
            raise BadRequest("device_id: 1-64 letters, digits, - or _")
        doc = {"device_id": device_id, "shipment_id": None, "created_at": iso(self.clock())}
        if not self.store.create("DEVICE", device_id, doc):
            raise BadRequest("device already exists")
        self.audit(actor, "device_registered", device_id, {})
        return doc

    # ---- device credentials ----------------------------------------------
    @staticmethod
    def _key_hash(key):
        # Keys are 256-bit random values, so a plain SHA-256 is sufficient here.
        return hashlib.sha256(key.encode()).hexdigest()

    def issue_key(self, device_id, actor):
        """Create or replace a device API key. The key is returned once and never stored."""
        if self.store.get("DEVICE", device_id)[0] is None:
            raise NotFound("device not found")
        key = "fq_" + secrets.token_urlsafe(32)
        _, version = self.store.get("DEVKEY", device_id)
        self.store.put("DEVKEY", device_id, {"key_hash": self._key_hash(key)}, version)
        self.audit(actor, "device_key_issued", device_id, {})
        return key

    def register_device(self, body, actor):
        device = self.create_device(body, actor)
        return {**device, "api_key": self.issue_key(device["device_id"], actor)}

    def device_ingest(self, key, payload):
        """Ingest a reading from a device that authenticates with its own key."""
        if not isinstance(payload, dict):
            raise BadRequest("body must be a JSON object")
        device_id = payload.get("device_id")
        if not isinstance(device_id, str) or not ID_PATTERN.match(device_id):
            raise Unauthorized()
        record = self.store.get("DEVKEY", device_id)[0]
        if not record or not key or not hmac.compare_digest(
                record["key_hash"], self._key_hash(key)):
            raise Unauthorized()
        return self.ingest(payload, topic_device_id=device_id)

    def assign(self, device_id, shipment_id, actor):
        device, device_version = self.store.get("DEVICE", device_id)
        shipment, shipment_version = self.store.get("SHIPMENT", shipment_id)
        if not device or not shipment:
            raise NotFound("device or shipment not found")
        if device["shipment_id"] or shipment["device_id"]:
            raise BadRequest("device or shipment is already assigned")
        device["shipment_id"], shipment["device_id"] = shipment_id, device_id
        self.store.put("DEVICE", device_id, device, device_version)
        self.store.put("SHIPMENT", shipment_id, shipment, shipment_version)
        self.audit(actor, "device_assigned", device_id, {"shipment_id": shipment_id})
        return device

    # ---- ingestion -------------------------------------------------------
    def reject(self, payload, reason):
        now = self.clock()
        self.store.create("REJECTED", f"{iso(now)}#{uuid.uuid4().hex[:8]}",
                          {"at": iso(now), "reason": reason, "payload": str(payload)[:500]})
        return {"status": "rejected", "reason": reason}

    def ingest(self, payload, topic_device_id=None, received=None):
        """Idempotently process one message. Storage errors propagate for retry."""
        received = self.clock() if received is None else received
        try:
            reading = validate(payload, received)
        except Invalid as error:
            return self.reject(payload, str(error))
        device_id = reading["device_id"]
        if topic_device_id is not None and topic_device_id != device_id:
            return self.reject(payload, "device_id does not match the MQTT topic")
        device = self.store.get("DEVICE", device_id)[0]
        if not device or not device["shipment_id"]:
            return self.reject(payload, "unknown or unassigned device")
        shipment_id = device["shipment_id"]
        partition = f"TEL#{shipment_id}"
        key = f"{reading['measurement_timestamp']}#{reading['sequence_number']:012d}"
        record = {**reading, "shipment_id": shipment_id,
                  "cloud_received_timestamp": iso(received), "processed": False}
        if not self.store.create(partition, key, record):
            stored = self.store.get(partition, key)[0]
            if stored["processed"]:
                _retry(lambda: self._count_duplicate(shipment_id))
                return {"status": "duplicate"}
            # An earlier attempt failed part-way: finish it now.
        config = self.config(self.store.get("SHIPMENT", shipment_id)[0]["config_id"])

        def attempt():
            state, version = self._state(shipment_id)
            late = state["last_measured"] is not None \
                and reading["measured"] <= state["last_measured"]
            events = engine.apply(state, reading, config, received)
            for event in events:
                self._apply_event(shipment_id, device_id, config, event, reading)
            self.store.put("STATE", shipment_id, state, version)
            return state, late, events

        state, late, events = _retry(attempt)
        current, version = self.store.get(partition, key)
        current.update(processed=True, late=late,
                       anomalies=[] if late else state["anomalies"])
        self.store.put(partition, key, current, version)
        return {"status": "late" if late else "accepted",
                "events": [f"{e['kind']}:{e['type']}" for e in events if e["kind"] != "update"]}

    def _state(self, shipment_id):
        state, version = self.store.get("STATE", shipment_id)
        return (state or engine.new_state()), version

    def _count_duplicate(self, shipment_id):
        state, version = self._state(shipment_id)
        state["counts"]["duplicate"] += 1
        self.store.put("STATE", shipment_id, state, version)

    # ---- incidents -------------------------------------------------------
    def _apply_event(self, shipment_id, device_id, config, event, reading=None):
        # Deterministic id: reprocessing the same data cannot create a second incident.
        prefix = {"temperature_excursion": "TMP", "sensor_fault": "SNS",
                  "device_offline": "OFF", "humidity_excursion": "HUM"}[event["type"]]
        incident_id = f"INC-{shipment_id}-{prefix}-{int(event['started'] * 1000)}"
        now = self.clock()
        if event["kind"] == "open":
            incident = {
                "incident_id": incident_id, "shipment_id": shipment_id, "device_id": device_id,
                "type": event["type"], "severity": event["severity"], "status": "open",
                "condition_active": True, "rule": event["rule"], "config": config,
                "started_at": iso(event["started"]), "created_at": iso(now),
                "created_epoch": now, "cleared_at": None, "escalated": False,
                "peak_c": event.get("peak_c"), "exposure_s": event.get("exposure_s"),
                "peak_humidity": event.get("peak_humidity"),
                "source_type": (reading or {}).get("source_type"), "resolution": None,
                "checklist": [{"item": i, "done": False} for i in CHECKLIST[event["type"]]],
                "timeline": [{"at": iso(now), "actor": "system",
                              "text": f"Opened: {event['rule']}"}]}
            if self.store.create("INCIDENT", incident_id, incident):
                self.audit("system", "incident_opened", incident_id,
                           {"severity": event["severity"]})
            self._notify(incident, "opened")
            return

        def change():
            incident, version = self.store.get("INCIDENT", incident_id)
            if not incident:
                return None
            before = dict(incident)
            escalated = False
            if event["kind"] == "update":
                incident["peak_c"] = event["peak_c"]
                incident["exposure_s"] = event["exposure_s"]
                if event["severity"] != incident["severity"]:
                    incident["severity"] = event["severity"]
                    incident["timeline"] = incident["timeline"] + [
                        {"at": iso(now), "actor": "system",
                         "text": f"Severity raised to {event['severity']}"}]
                    escalated = True
            elif incident["condition_active"]:
                incident["condition_active"] = False
                incident["cleared_at"] = iso(event["at"])
                incident["timeline"] = incident["timeline"] + [
                    {"at": iso(now), "actor": "system", "text": event["note"]}]
            if incident != before:
                self.store.put("INCIDENT", incident_id, incident, version)
            return incident if escalated else None

        raised = _retry(change)
        if raised:
            self._notify(raised, "severity_raised")

    def _notify(self, incident, reason):
        """Record the notification; delivery happens separately so it cannot block."""
        # Built only from stable values so a retry cannot queue a second alert.
        key = f"{incident['started_at']}#{incident['incident_id']}#{reason}"
        self.store.create("NOTIF", key, {
            "key": key, "incident_id": incident["incident_id"], "reason": reason,
            "subject": f"FROSTIQ {incident['severity']}: {incident['shipment_id']} "
                       f"{incident['type']}"[:100],
            "message": (f"Incident {incident['incident_id']} ({reason}).\n"
                        f"Shipment: {incident['shipment_id']}\nRule: {incident['rule']}\n"
                        f"Data source: {incident['source_type'] or 'not applicable'}\n"
                        "Operator review required."),
            "status": "pending", "created_at": iso(self.clock())})

    def deliver_notification(self, key, sender):
        doc, version = self.store.get("NOTIF", key)
        if not doc or doc["status"] == "sent":
            return doc
        try:
            sender(doc["subject"], doc["message"])
            doc["status"] = "sent"
        except Exception as error:
            doc["status"] = "failed"
            doc["error"] = type(error).__name__
        self.store.put("NOTIF", key, doc, version)
        return doc

    def tick(self):
        """Periodic work: detect silent devices and escalate unacknowledged incidents."""
        now = self.clock()
        for shipment in self.store.query("SHIPMENT"):
            shipment_id = shipment["shipment_id"]
            config = self.config(shipment["config_id"])

            def check():
                state, version = self._state(shipment_id)
                event = engine.mark_offline(state, config, now)
                if event:
                    # Save state first: if a message arrives meanwhile we retry cleanly.
                    self.store.put("STATE", shipment_id, state, version)
                    self._apply_event(shipment_id, shipment["device_id"], config, event,
                                      {"source_type": state["source_type"]})

            _retry(check)
        for incident in self.store.query("INCIDENT"):
            if (incident["status"] == "open" and not incident["escalated"]
                    and now - incident["created_epoch"] >= incident["config"]["escalate_after_s"]):
                def escalate(incident_id=incident["incident_id"]):
                    doc, version = self.store.get("INCIDENT", incident_id)
                    if doc["status"] != "open" or doc["escalated"]:
                        return
                    doc["escalated"] = True
                    doc["timeline"].append({"at": iso(now), "actor": "system",
                                            "text": "Escalated: not acknowledged in time"})
                    self.store.put("INCIDENT", incident_id, doc, version)
                    self.audit("system", "incident_escalated", incident_id, {})
                    self._notify(doc, "escalated")
                _retry(escalate)

    def incidents(self):
        return sorted(self.store.query("INCIDENT"), key=lambda i: i["created_at"], reverse=True)

    def incident(self, incident_id):
        doc = self.store.get("INCIDENT", incident_id)[0]
        if not doc:
            raise NotFound("incident not found")
        return doc

    def act(self, incident_id, action, body, actor):
        """Human actions. Only these change status; the system never resolves."""
        def change():
            doc, version = self.store.get("INCIDENT", incident_id)
            if not doc:
                raise NotFound("incident not found")
            if doc["status"] == "resolved":
                raise BadRequest("incident is already resolved")
            note = str(body.get("note", "")).strip()[:1000]
            if action == "acknowledge":
                if doc["status"] != "open":
                    raise BadRequest("incident is already acknowledged")
                doc["status"] = "acknowledged"
                text = "Acknowledged"
            elif action == "note":
                if not note:
                    raise BadRequest("note is required")
                text = f"Note: {note}"
            elif action == "checklist":
                index = body.get("index")
                if type(index) is not int or not 0 <= index < len(doc["checklist"]):
                    raise BadRequest("invalid checklist index")
                doc["checklist"][index]["done"] = bool(body.get("done"))
                state = "done" if body.get("done") else "not done"
                text = f"Checklist '{doc['checklist'][index]['item']}' marked {state}"
            elif action == "resolve":
                if len(note) < 10:
                    raise BadRequest("resolution note of at least 10 characters is required")
                if doc["condition_active"]:
                    raise BadRequest("condition is still active; cannot resolve yet")
                doc["status"], doc["resolution"] = "resolved", note
                text = f"Resolved: {note}"
            else:
                raise NotFound("unknown action")
            doc["timeline"].append({"at": iso(self.clock()), "actor": actor, "text": text})
            self.store.put("INCIDENT", incident_id, doc, version)
            self.audit(actor, f"incident_{action}", incident_id, {"text": text})
            return doc
        return _retry(change)

    def summary(self, incident_id):
        """Deterministic, template-based summary built only from stored records."""
        doc = self.incident(incident_id)
        config = doc["config"]
        readings = self.telemetry(doc["shipment_id"], 500)
        window = [r for r in readings if r["measurement_timestamp"] >= doc["started_at"]
                  and (not doc["cleared_at"] or r["measurement_timestamp"] <= doc["cleared_at"])]
        faults = sum(r["validation_status"] != "valid" for r in window)
        temps = [r["temperature_c"] for r in window if r["temperature_c"] is not None]
        state = self._state(doc["shipment_id"])[0]
        lines = [
            f"{doc['severity'].title()} {doc['type'].replace('_', ' ')} on shipment "
            f"{doc['shipment_id']} (device {doc['device_id']}).",
            f"Triggering rule: {doc['rule']}.",
            f"Started {doc['started_at']}; "
            + (f"condition cleared {doc['cleared_at']}." if doc["cleared_at"]
               else "condition still active."),
        ]
        if doc["type"] == "temperature_excursion":
            lines.append(f"Peak {doc['peak_c']:.2f} C against limits {config['min_c']} to "
                         f"{config['max_c']} C; time outside limits {doc['exposure_s']:.0f} s.")
        if doc["type"] == "humidity_excursion":
            lines.append(f"Peak humidity {doc['peak_humidity']:.1f} % against configured range "
                         f"{config.get('min_humidity')} to {config.get('max_humidity')} %.")
        lines.append(f"Evidence in the latest 500 readings: {len(window)} in this window, "
                     f"{faults} unusable" + (f", range {min(temps):.2f} to {max(temps):.2f} C."
                                            if temps else ", no temperature values."))
        lines.append(f"Shipment totals: {state['counts']['gaps']} monitoring gaps "
                     f"({state['unknown_gap_s']:.0f} s unknown), "
                     f"{state['counts']['late']} late readings.")
        if any(r["source_type"] == "simulated" for r in window) \
                or doc["source_type"] == "simulated":
            lines.append("DATA IS SIMULATED.")
        pending = [c["item"] for c in doc["checklist"] if not c["done"]]
        lines.append("Suggested for operator review: " + ("; ".join(pending) or
                     "checklist complete, review notes and decide on resolution") + ".")
        lines.append("This summary does not determine whether the product is safe to use.")
        return {"generator": "rule-based template (no language model)", "lines": lines}

    # ---- read models -----------------------------------------------------
    def telemetry(self, shipment_id, limit=200, before=None):
        rows = self.store.query(f"TEL#{shipment_id}", limit=limit, newest_first=True,
                                before=before)
        return rows[::-1]

    def shipment(self, shipment_id):
        doc = self.store.get("SHIPMENT", shipment_id)[0]
        if not doc:
            raise NotFound("shipment not found")
        return self._view(doc, self.incidents())

    def _view(self, shipment, incidents):
        state = self._state(shipment["shipment_id"])[0]
        config = self.config(shipment["config_id"])
        now = self.clock()
        if state["last_received"] is None:
            connectivity = "never_connected"
        elif now - state["last_received"] >= config["offline_after_s"]:
            connectivity = "offline"
        else:
            connectivity = "online"
        open_ids = [i["incident_id"] for i in incidents
                    if i["shipment_id"] == shipment["shipment_id"] and i["status"] != "resolved"]
        public = {k: v for k, v in state.items() if k != "history"}
        return {**shipment, "config": config, "state": public, "connectivity": connectivity,
                "open_incidents": open_ids, "risk": risk.score(state, config, now)}

    def shipments(self):
        incidents = self.incidents()
        return [self._view(s, incidents) for s in self.store.query("SHIPMENT")]

    def overview(self):
        shipments, incidents = self.shipments(), self.incidents()
        unresolved = [i for i in incidents if i["status"] != "resolved"]
        return {
            "total_shipments": len(shipments),
            "active_devices": sum(s["connectivity"] == "online" for s in shipments),
            "healthy_shipments": sum(s["connectivity"] == "online" and not s["open_incidents"]
                                     for s in shipments),
            "active_incidents": len(unresolved),
            "critical_alerts": sum(i["severity"] == "critical" for i in unresolved),
            "shipments": shipments}

    def analytics(self):
        shipments, incidents = self.shipments(), self.incidents()
        by_type = {}
        for incident in incidents:
            by_type[incident["type"]] = by_type.get(incident["type"], 0) + 1
        rows = []
        for s in shipments:
            counts = s["state"]["counts"]
            total = counts["accepted"] + counts["sensor_fault"]
            rows.append({
                "shipment_id": s["shipment_id"], "device_id": s["device_id"],
                "exposure_s": s["state"]["exposure_s"],
                "unknown_gap_s": s["state"]["unknown_gap_s"],
                "excursions": s["state"]["excursion_count"], **counts,
                "usable_percent": round(100 * counts["accepted"] / total, 1) if total else None})
        return {"incidents_by_type": by_type, "total_incidents": len(incidents),
                "rows": rows, "value_type": "calculated from received readings"}

    # ---- audit -------------------------------------------------------------
    def audit(self, actor, action, target, details):
        now = iso(self.clock())
        self.store.create("AUDIT", f"{now}#{uuid.uuid4().hex[:8]}",
                          {"at": now, "actor": actor, "action": action, "target": target,
                           "details": details})
