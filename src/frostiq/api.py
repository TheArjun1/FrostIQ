"""HTTP routing and role checks, independent of the web server in front of it."""
import csv
import io
import re

from .service import BadRequest, NotFound, Unauthorized
from .store import Conflict
from .validation import Invalid, iso, parse_time

ROLES = {"viewer": 0, "operator": 1, "admin": 2}
CSV_FIELDS = ["shipment_id", "device_id", "measurement_timestamp", "cloud_received_timestamp",
              "sequence_number", "temperature_c", "humidity_percent", "battery_percent",
              "source_type", "validation_status", "late"]


def _limit(query, default=200, maximum=1000):
    try:
        value = int(query.get("limit", default))
    except ValueError:
        raise BadRequest("limit must be an integer")
    if not 1 <= value <= maximum:
        raise BadRequest(f"limit must be 1..{maximum}")
    return value


def to_csv(rows):
    out = io.StringIO()
    writer = csv.DictWriter(out, CSV_FIELDS, extrasaction="ignore")
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue()


def _telemetry(s, m, q, b, a):
    s.shipment(m["id"])
    # Optional time filter: from/to are ISO-8601 timestamps (inclusive).
    bounds = []
    for value in (q.get("from"), q.get("to")):
        try:
            bounds.append(iso(parse_time(value)) if value else None)
        except Invalid as problem:
            raise BadRequest(f"from/to: {problem}")
    start, end = bounds  # normalised to the stored timestamp format
    before = q.get("before") or (end + "~" if end else None)  # "~" sorts after any sequence key
    rows = s.telemetry(m["id"], _limit(q), before)
    if start:
        rows = [r for r in rows if r["measurement_timestamp"] >= start]
    cursor = (f"{rows[0]['measurement_timestamp']}#{rows[0]['sequence_number']:012d}"
              if rows else None)
    return {"items": rows, "next_before": cursor}


def _csv(s, m, q, b, a):
    s.shipment(m["id"])
    return ("text/csv", to_csv(s.telemetry(m["id"], _limit(q, 1000, 5000))))


ID = r"(?P<id>[A-Za-z0-9_-]{1,100})"
ROUTES = [
    ("GET", r"/api/overview", "viewer", lambda s, m, q, b, a: s.overview()),
    ("GET", r"/api/shipments", "viewer", lambda s, m, q, b, a: s.shipments()),
    ("POST", r"/api/shipments", "admin", lambda s, m, q, b, a: s.create_shipment(b, a)),
    ("GET", rf"/api/shipments/{ID}", "viewer", lambda s, m, q, b, a: s.shipment(m["id"])),
    ("GET", rf"/api/shipments/{ID}/telemetry", "viewer", _telemetry),
    ("GET", rf"/api/shipments/{ID}/export", "viewer", _csv),
    ("GET", r"/api/devices", "viewer", lambda s, m, q, b, a: s.store.query("DEVICE")),
    ("POST", r"/api/devices", "admin", lambda s, m, q, b, a: s.register_device(b, a)),
    ("POST", rf"/api/devices/{ID}/rotate-key", "admin",
     lambda s, m, q, b, a: {"device_id": m["id"], "api_key": s.issue_key(m["id"], a)}),
    ("POST", rf"/api/devices/{ID}/assign", "admin",
     lambda s, m, q, b, a: s.assign(m["id"], str(b.get("shipment_id", "")), a)),
    ("GET", r"/api/incidents", "viewer", lambda s, m, q, b, a: s.incidents()),
    ("GET", rf"/api/incidents/{ID}", "viewer", lambda s, m, q, b, a: s.incident(m["id"])),
    ("GET", rf"/api/incidents/{ID}/summary", "viewer",
     lambda s, m, q, b, a: s.summary(m["id"])),
    ("POST", rf"/api/incidents/{ID}/(?P<action>acknowledge|note|checklist|resolve)", "operator",
     lambda s, m, q, b, a: s.act(m["id"], m["action"], b, a)),
    ("GET", r"/api/analytics", "viewer", lambda s, m, q, b, a: s.analytics()),
    ("GET", r"/api/audit", "operator", lambda s, m, q, b, a: s.store.query(
        "AUDIT", limit=_limit(q), newest_first=True)),
    ("GET", r"/api/notifications", "viewer", lambda s, m, q, b, a: s.store.query(
        "NOTIF", limit=_limit(q, 50), newest_first=True)),
    ("GET", r"/api/rejected", "operator", lambda s, m, q, b, a: s.store.query(
        "REJECTED", limit=_limit(q, 50), newest_first=True)),
    ("GET", r"/api/configs", "viewer", lambda s, m, q, b, a: s.configs()),
    ("POST", rf"/api/configs/{ID}", "admin",
     lambda s, m, q, b, a: s.save_config(m["id"], b, a)),
]


def device_readings(service, key, body):
    """POST /api/readings. Authenticated by the device key, not by a user login."""
    def reply(status, payload):
        return status, "application/json", payload
    try:
        result = service.device_ingest(key, body)
    except Unauthorized:
        return reply(401, {"error": "invalid device key"})
    except BadRequest as problem:
        return reply(400, {"error": str(problem)})
    except Conflict:
        return reply(409, {"error": "data changed, please retry"})
    except Exception as problem:
        print(f"ERROR POST /api/readings: {type(problem).__name__}: {problem}")
        return reply(500, {"error": "internal error"})
    return reply(422 if result["status"] == "rejected" else 200, result)


def handle(service, method, path, query=None, body=None, user=None):
    """Return (status, content_type, payload). user = {"name", "role"} or None."""
    def error(status, message):
        return status, "application/json", {"error": message}

    if not user:
        return error(401, "authentication required")
    for verb, pattern, role, action in ROUTES:
        match = re.fullmatch(pattern, path)
        if verb != method or not match:
            continue
        if ROLES.get(user.get("role"), -1) < ROLES[role]:
            return error(403, f"requires {role} role")
        if body is not None and not isinstance(body, dict):
            return error(400, "body must be a JSON object")
        try:
            result = action(service, match.groupdict(), query or {}, body or {}, user["name"])
        except BadRequest as problem:
            return error(400, str(problem))
        except NotFound as problem:
            return error(404, str(problem))
        except Conflict:
            return error(409, "data changed, please retry")
        except Exception as problem:  # never leak internals to the client
            print(f"ERROR {method} {path}: {type(problem).__name__}: {problem}")
            return error(500, "internal error")
        if isinstance(result, tuple):
            return 200, result[0], result[1]
        return 200, "application/json", result
    return error(404, "not found")
