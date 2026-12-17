"""Local development server: dashboard, API, login and simulator lab (stdlib only)."""
import argparse
import base64
import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

from . import api
from .service import Service
from .simulator import SCENARIOS, DeviceSimulator
from .store import SqliteStore

ROOT = Path(__file__).resolve().parents[2]
STATIC = {"/": ("index.html", "text/html"), "/index.html": ("index.html", "text/html"),
          "/app.js": ("app.js", "text/javascript"), "/style.css": ("style.css", "text/css"),
          "/config.js": ("config.js", "text/javascript")}
TOKEN_LIFETIME_S = 8 * 3600
MAX_BODY = 64 * 1024


class Auth:
    """Local-only accounts. The AWS deployment uses Cognito instead."""

    def __init__(self, passwords):
        self.key = secrets.token_bytes(32)
        self.users = {}
        for name, password in passwords.items():
            salt = secrets.token_bytes(16)
            self.users[name] = (salt, self._hash(password, salt))
        self.failures = {}

    @staticmethod
    def _hash(password, salt):
        return hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 100_000)

    def login(self, name, password):
        recent = [t for t in self.failures.get(name, []) if time.time() - t < 60]
        if len(recent) >= 5:
            return None
        user = self.users.get(name)
        if not user or not hmac.compare_digest(user[1], self._hash(password, user[0])):
            if user:
                self.failures[name] = recent + [time.time()]
            return None
        body = base64.urlsafe_b64encode(json.dumps(
            {"name": name, "exp": time.time() + TOKEN_LIFETIME_S}).encode()).decode()
        return f"{body}.{self._sign(body)}"

    def _sign(self, body):
        return hmac.new(self.key, body.encode(), hashlib.sha256).hexdigest()

    def user(self, header):
        try:
            body, signature = header.removeprefix("Bearer ").split(".")
            if not hmac.compare_digest(signature, self._sign(body)):
                return None
            claims = json.loads(base64.urlsafe_b64decode(body))
            if claims["exp"] < time.time():
                return None
            return {"name": claims["name"], "role": claims["name"]}
        except (ValueError, KeyError, AttributeError, TypeError):
            return None


class Lab:
    """Runs simulated devices in background threads."""

    def __init__(self, service):
        self.service = service
        self.running = {}
        self.lock = threading.Lock()

    def start(self, device_id, scenario, interval_s=2.0):
        simulator = DeviceSimulator(device_id, scenario, seed=len(device_id), interval_s=interval_s)
        self.stop(device_id)
        stop = threading.Event()

        def run():
            while not stop.is_set():
                payload = simulator.next(time.time())
                if payload:
                    try:
                        self.service.ingest(payload)
                    except Exception as error:
                        print(f"simulator ingest failed: {type(error).__name__}: {error}")
                stop.wait(interval_s)

        with self.lock:
            self.running[device_id] = (stop, scenario, interval_s)
        threading.Thread(target=run, daemon=True).start()

    def stop(self, device_id):
        with self.lock:
            entry = self.running.pop(device_id, None)
        if entry:
            entry[0].set()

    def status(self):
        with self.lock:
            return {"scenarios": SCENARIOS,
                    "running": {k: {"scenario": v[1], "interval_s": v[2]}
                                for k, v in self.running.items()}}


def make_server(service, auth, host="127.0.0.1", port=8000):
    lab = Lab(service)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, status, content_type, payload):
            data = (payload if isinstance(payload, str) else json.dumps(payload)).encode()
            self.send_response(status)
            self.send_header("Content-Type", f"{content_type}; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def body(self):
            length = int(self.headers.get("Content-Length") or 0)
            if not 0 <= length <= MAX_BODY:
                raise ValueError("body too large")
            return json.loads(self.rfile.read(length) or b"{}")

        def do_GET(self):
            self.route("GET")

        def do_POST(self):
            self.route("POST")

        def route(self, method):
            url = urlsplit(self.path)
            if method == "GET" and url.path in STATIC:
                name, content_type = STATIC[url.path]
                return self.reply(200, content_type, (ROOT / "web" / name).read_text("utf-8"))
            try:
                body = self.body() if method == "POST" else None
            except ValueError:
                return self.reply(400, "application/json", {"error": "invalid JSON body"})
            if method == "POST" and url.path == "/api/login":
                if not isinstance(body, dict):
                    return self.reply(400, "application/json", {"error": "invalid body"})
                token = auth.login(str(body.get("username")), str(body.get("password")))
                if not token:
                    return self.reply(401, "application/json", {"error": "login failed"})
                return self.reply(200, "application/json",
                                  {"token": token, "role": body["username"]})
            if method == "POST" and url.path == "/api/readings":
                return self.reply(*api.device_readings(
                    service, self.headers.get("X-Device-Key", ""), body))
            user = auth.user(self.headers.get("Authorization", ""))
            if url.path.startswith("/api/lab"):
                return self.lab_route(method, url.path, body, user)
            self.reply(*api.handle(service, method, url.path, dict(parse_qsl(url.query)),
                                   body, user))

        def lab_route(self, method, path, body, user):
            def send(status, payload):
                self.reply(status, "application/json", payload)
            if not user:
                return send(401, {"error": "authentication required"})
            if method == "GET" and path == "/api/lab":
                return send(200, lab.status())
            if user["role"] == "viewer":
                return send(403, {"error": "requires operator role"})
            if not isinstance(body, dict):
                return send(400, {"error": "invalid body"})
            device_id = str(body.get("device_id", ""))
            if service.store.get("DEVICE", device_id)[0] is None:
                return send(404, {"error": "unknown device"})
            if path == "/api/lab/start":
                scenario = body.get("scenario")
                interval = body.get("interval_s", 2)
                if scenario not in SCENARIOS or type(interval) not in (int, float) \
                        or not 0.5 <= interval <= 60:
                    return send(400, {"error": "unknown scenario or interval outside 0.5..60"})
                lab.start(device_id, scenario, float(interval))
            elif path == "/api/lab/stop":
                lab.stop(device_id)
            else:
                return send(404, {"error": "not found"})
            service.audit(user["name"], path.rsplit("/", 1)[1] + "_simulation", device_id,
                          {"scenario": body.get("scenario")})
            send(200, lab.status())

    server = ThreadingHTTPServer((host, port), Handler)
    server.daemon_threads = True
    server.lab = lab
    return server


def start_background(service, stop):
    def run():
        while not stop.wait(2):
            try:
                service.tick()
                for item in service.store.query("NOTIF", limit=50, newest_first=True):
                    if item["status"] == "pending":
                        # No email locally: print to the console instead of pretending.
                        service.deliver_notification(
                            item["key"], lambda subject, _: print(f"[local alert] {subject}"))
            except Exception as error:
                print(f"background task failed: {type(error).__name__}: {error}")
    threading.Thread(target=run, daemon=True).start()


def main():
    parser = argparse.ArgumentParser(description="FROSTIQ local server")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--db", default=str(ROOT / "data" / "frostiq.db"))
    parser.add_argument("--no-demo", action="store_true", help="do not start simulators")
    args = parser.parse_args()
    Path(args.db).parent.mkdir(parents=True, exist_ok=True)
    service = Service(SqliteStore(args.db))
    service.seed()
    password = os.environ.get("FROSTIQ_PASSWORD") or secrets.token_urlsafe(9)
    server = make_server(service, Auth({r: password for r in api.ROLES}), port=args.port)
    start_background(service, threading.Event())
    if not args.no_demo:
        for number in range(1, 5):
            server.lab.start(f"frostiq-dev-{number:03d}", "normal")
    print(f"\n  FROSTIQ running at http://127.0.0.1:{args.port}")
    print("  Users: admin, operator, viewer")
    print(f"  Password (all three): {password}")
    print("  All readings from the built-in lab are SIMULATED. Ctrl+C to stop.\n", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("stopped")
