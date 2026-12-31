"""A local web page for people who prefer not to use the command line."""
import argparse
import json
import re
import secrets
import tempfile
import threading
import traceback
import webbrowser
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .apk import read_apk
from .device import Device, DeviceError
from .runner import run

PAGE = Path(__file__).with_name("ui.html")
HINTS = {
    "no app data found":
        "The app had not saved anything yet. Test again, and use the app on the device "
        "before you press \"I've created data\".",
    "INSTALL_FAILED_UPDATE_INCOMPATIBLE":
        "The two APKs are signed with different keys, so Android refuses the update.",
    "INSTALL_FAILED_VERSION_DOWNGRADE":
        "The new APK has a lower version code than the old one. Are they swapped?",
    "INSTALL_FAILED_USER_RESTRICTED":
        "The phone blocked the install. Accept the prompt on the phone, or turn on "
        "'Install via USB' in Developer options.",
    "INSTALL_FAILED_NO_MATCHING_ABIS": "This APK was not built for this device's processor.",
    "INSTALL_FAILED_OLDER_SDK": "This app needs a newer Android version than this device has.",
    "INSTALL_FAILED_INSUFFICIENT_STORAGE": "The device does not have enough free space.",
}


class Refused(Exception):
    """The request cannot be done now. The message is shown to the user."""

    def __init__(self, message, **extra):
        super().__init__(message)
        self.extra = extra


def list_devices():
    devices = []
    for line in Device("").adb("devices", "-l").splitlines():
        match = re.match(r"(.+?)\s+(device|offline|unauthorized|authorizing|recovery)\b(.*)", line)
        if not match or line.startswith(("List of devices", "*")):
            continue
        serial, state, facts = match.groups()
        model = re.search(r"\bmodel:(\S+)", facts)
        devices.append({"serial": serial, "state": state,
                        "model": model[1].replace("_", " ") if model else serial,
                        "emulator": state == "device" and Device("", serial).is_emulator()})
    return devices


def explain(error):
    message = str(error)
    for code, hint in HINTS.items():
        if code in message:
            return hint
    return message


class Session:
    """The chosen APKs and the one test that can run at a time."""

    def __init__(self, folder, settle=8):
        self.folder = Path(folder)
        self.settle = settle
        self.lock = threading.Lock()
        self.apks = {}
        self.answer = threading.Event()
        self.cancelled = False
        self.job = {"status": "idle"}

    def busy(self):
        return self.job["status"] in ("running", "waiting")

    def state(self):
        with self.lock:
            return {"apks": self.apks, "job": self.job}

    def add_apk(self, which, name, stream, length):
        with self.lock:
            if self.busy():
                raise Refused("A test is running. Wait for it to finish.")
        path = self.folder / f"{which}-{secrets.token_hex(4)}.apk"
        with path.open("wb") as handle:
            while length > 0:
                chunk = stream.read(min(length, 1 << 20))
                if not chunk:
                    raise Refused("The upload was interrupted. Choose the file again.")
                handle.write(chunk)
                length -= len(chunk)
        try:
            info = read_apk(path)
        except ValueError as error:
            path.unlink()
            raise Refused(f"{name}: {error}")
        with self.lock:
            # The check above is repeated because a test may have started meanwhile.
            if self.busy():
                path.unlink()
                raise Refused("A test is running. Wait for it to finish.")
            previous = self.apks.get(which)
            self.apks = {**self.apks, which: {**info, "name": name, "file": path.name}}
            self.job = {"status": "idle"}
        if previous:
            (self.folder / previous["file"]).unlink()

    def start(self, serial, confirmed):
        if set(self.apks) != {"old", "new"}:
            raise Refused("Choose both APK files first.")
        old, new = self.apks["old"], self.apks["new"]
        if old["package"] != new["package"]:
            raise Refused(f"These are two different apps: {old['package']} and {new['package']}.")
        device = Device(old["package"], serial)
        if not device.is_emulator() and confirmed is not True:
            installed = f"package:{device.package}" in device.adb(
                "shell", "pm", "list", "packages", device.package).split()
            raise Refused("confirm", confirm=True, installed=installed, package=device.package)
        with self.lock:
            if self.busy():
                raise Refused("A test is already running.")
            self.answer.clear()
            self.cancelled = False
            self.job = {"status": "running", "step": "old"}
        threading.Thread(target=self.work, daemon=True, args=(
            device, self.folder / old["file"], self.folder / new["file"])).start()

    def reply(self, cancel):
        with self.lock:
            if self.job["status"] != "waiting":
                raise Refused("The test is not waiting for you.")
            self.cancelled = cancel
            self.job = {**self.job, "status": "running"}
            self.answer.set()

    def update(self, **job):
        with self.lock:
            self.job = job

    def wait(self, _):
        self.update(status="waiting", step="data")
        self.answer.wait()
        if self.cancelled:
            raise DeviceError("You stopped the test. The old version is still on the device.")

    def work(self, device, old, new):
        try:
            findings, checked = run(
                device, old, new, settle=self.settle, wait=self.wait,
                progress=lambda step: self.update(status="running", step=step))
        except DeviceError as error:
            self.update(status="error", message=explain(error))
        except Exception as error:
            traceback.print_exc()
            self.update(status="error", message=f"Unexpected problem: {error}")
        else:
            self.update(status="done", checked=checked,
                        passed=not any(f.level == "FAIL" for f in findings),
                        findings=[asdict(f) for f in findings])


class Server(ThreadingHTTPServer):
    daemon_threads = True
    # On Windows, reuse would let two copies share one port.
    allow_reuse_address = False

    def __init__(self, port, session):
        # This page can uninstall apps, so it must stay on this computer.
        super().__init__(("127.0.0.1", port), Handler)
        self.session = session
        self.token = secrets.token_urlsafe(24)
        self.hosts = {f"{name}:{self.server_port}" for name in ("127.0.0.1", "localhost")}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send(self, status, body, kind="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.end_headers()
        self.wfile.write(data)

    def handle_request(self):
        session = self.server.session
        path, _, query = self.path.partition("?")
        # Other websites open in the same browser must not be able to drive this.
        if self.headers.get("Host") not in self.server.hosts:
            return self.send(403, {"error": "wrong host"})
        if (self.command, path) == ("GET", "/"):
            page = PAGE.read_text(encoding="utf-8").replace("__TOKEN__", self.server.token)
            return self.send(200, page.encode(), "text/html")
        if not secrets.compare_digest(self.headers.get("X-Token", ""), self.server.token):
            return self.send(403, {"error": "Reload this page: UpdateSafe was restarted."})
        length = int(self.headers.get("Content-Length") or 0)
        try:
            if (self.command, path) == ("GET", "/api/devices"):
                return self.send(200, list_devices())
            if self.command == "PUT" and path in ("/api/apk/old", "/api/apk/new"):
                name = json.loads(self.headers.get("X-Name", '"app.apk"'))
                session.add_apk(path[-3:], str(name), self.rfile, length)
            elif (self.command, path) == ("POST", "/api/start"):
                body = json.loads(self.rfile.read(length))
                session.start(str(body["serial"]), body.get("confirmed"))
            elif (self.command, path) == ("POST", "/api/continue"):
                session.reply(cancel=False)
            elif (self.command, path) == ("POST", "/api/cancel"):
                session.reply(cancel=True)
            elif (self.command, path) != ("GET", "/api/state"):
                return self.send(404, {"error": "not found"})
            self.send(200, session.state())
        except Refused as error:
            # Unread upload bytes would be taken for the next request.
            self.close_connection = True
            self.send(409, {"error": str(error), **error.extra})
        except DeviceError as error:
            self.send(409, {"error": explain(error)})
        except (ValueError, KeyError, TypeError):
            self.close_connection = True
            self.send(400, {"error": "bad request"})

    do_GET = do_POST = do_PUT = handle_request


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="updatesafe ui", description="Use UpdateSafe in your browser.")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true", help="only print the address")
    parser.add_argument("--settle", type=float, default=8, help="seconds to wait after launch")
    args = parser.parse_args(argv)
    with tempfile.TemporaryDirectory(prefix="updatesafe-") as folder:
        session = Session(folder, args.settle)
        try:
            server = Server(args.port, session)
        except OSError:
            server = Server(0, session)
        url = f"http://127.0.0.1:{server.server_port}/"
        print(f"UpdateSafe is open at {url}\nPress Ctrl+C here to stop it.", flush=True)
        if not args.no_browser:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.server_close()
    return 0
