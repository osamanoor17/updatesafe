import functools
import http.client
import io
import json
import struct
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_updatesafe import FakeDevice
from updatesafe import web
from updatesafe.apk import DEBUGGABLE, VERSION_NAME
from updatesafe.runner import run


def make_apk(package, version="1.0", debuggable=True):
    """The smallest binary manifest that has a package, a version and a debug flag."""
    # The first two strings are android: attributes, named only by the resource map.
    strings = ["", "", "package", "manifest", "application", package, version]
    raw = [struct.pack("<H", len(s)) + s.encode("utf-16-le") + b"\0\0" for s in strings]
    offsets = [sum(map(len, raw[:i])) for i in range(len(raw))]
    body = b"".join(raw)
    body += b"\0" * (-len(body) % 4)
    start = 28 + 4 * len(strings)
    pool = struct.pack("<HHI5I", 1, 28, start + len(body), len(strings), 0, 0, start, 0)
    pool += struct.pack(f"<{len(strings)}I", *offsets) + body
    ids = struct.pack("<HHI2I", 0x0180, 8, 16, VERSION_NAME, DEBUGGABLE)

    def tag(name, *attributes):
        data = b"".join(struct.pack("<3IHHI", 0xFFFFFFFF, *a) for a in attributes)
        return struct.pack("<HHI2I2I6H", 0x0102, 16, 36 + len(data), 0, 0xFFFFFFFF,
                           0xFFFFFFFF, name, 20, 20, len(attributes), 0, 0, 0) + data

    chunks = (pool + ids + tag(3, (0, 6, 8, 0x0300, 6), (2, 5, 8, 0x0300, 5))
              + tag(4, (1, 0xFFFFFFFF, 8, 0x1200, 0xFFFFFFFF if debuggable else 0)))
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as apk:
        apk.writestr("AndroidManifest.xml", struct.pack("<HHI", 3, 8, 8 + len(chunks)) + chunks)
    return buffer.getvalue()


class Phone(FakeDevice):
    package = "com.a"

    def __init__(self, emulator=False, rows=3):
        super().__init__(["token", "level"], rows)
        self.emulator = emulator
        self.uninstalls = 0

    def is_emulator(self):
        return self.emulator

    def adb(self, *args):
        return "package:com.a\npackage:com.a.other\n"

    def uninstall(self):
        self.uninstalls += 1


class WebTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.server = web.Server(0, web.Session(folder.name, settle=0))
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True).start()
        self.phone = Phone()
        for name, value in (("Device", lambda *_: self.phone),
                            ("run", functools.partial(run, sleep=lambda _: None))):
            patch = mock.patch.object(web, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def call(self, method, path, body=None, **headers):
        con = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=10)
        self.addCleanup(con.close)
        con.request(method, path, body, {"X-Token": self.server.token, **headers})
        response = con.getresponse()
        data = response.read()
        return response.status, data if path == "/" else json.loads(data)

    def choose(self, old="com.a", new="com.a"):
        for which, package in (("old", old), ("new", new)):
            self.assertEqual(self.call("PUT", "/api/apk/" + which, make_apk(package))[0], 200)

    def start(self, confirmed=True):
        return self.call("POST", "/api/start",
                         json.dumps({"serial": "x", "confirmed": confirmed}))

    def until(self, *wanted):
        for _ in range(500):
            job = self.call("GET", "/api/state")[1]["job"]
            if job["status"] in wanted:
                return job
            time.sleep(0.01)
        self.fail(f"still {job}")

    def test_other_sites_cannot_drive_it(self):
        self.assertEqual(self.call("GET", "/api/state", **{"X-Token": "guess"})[0], 403)
        self.assertEqual(self.call("GET", "/", Host="evil.example")[0], 403)
        status, page = self.call("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn(self.server.token.encode(), page)

    def test_reads_apk_details(self):
        apks = self.call("PUT", "/api/apk/old", make_apk("com.a", "2.5", False))[1]["apks"]
        self.assertEqual((apks["old"]["package"], apks["old"]["version"],
                          apks["old"]["debuggable"]), ("com.a", "2.5", False))

    def test_bad_files_are_refused_and_not_kept(self):
        status, reply = self.call("PUT", "/api/apk/old", b"hello")
        self.assertEqual(status, 409)
        self.assertIn("not a readable APK", reply["error"])
        self.assertEqual(list(self.server.session.folder.iterdir()), [])

    def test_different_apps_are_refused(self):
        self.choose(new="com.b")
        self.assertIn("two different apps", self.start()[1]["error"])

    def test_real_phone_needs_confirmation(self):
        self.choose()
        status, reply = self.start(confirmed=False)
        self.assertEqual((status, reply["confirm"], reply["installed"]), (409, True, True))
        self.assertEqual(self.phone.uninstalls, 0)

    def test_emulator_needs_no_confirmation(self):
        self.phone = Phone(emulator=True)
        self.choose()
        self.assertEqual(self.start(confirmed=False)[0], 200)
        self.until("waiting")
        self.call("POST", "/api/cancel")
        self.until("error")

    def test_full_run_reports_loss(self):
        self.phone = Phone(rows=1)
        self.choose()
        self.start()
        self.assertEqual(self.until("waiting")["step"], "data")
        self.assertEqual(self.start()[0], 409)
        self.assertEqual(self.call("PUT", "/api/apk/old", make_apk("com.a"))[0], 409)
        self.assertEqual(self.call("POST", "/api/continue")[0], 200)
        job = self.until("done", "error")
        self.assertIs(job["passed"], False)
        self.assertIn("rows 3 -> 1", job["findings"][0]["message"])

    def test_devices(self):
        listing = ("* daemon started successfully\nList of devices attached\n"
                   "emulator-5554          device product:x model:Pixel_8 device:y\n"
                   "R58 unauthorized usb:1-1\n\n")
        self.phone = mock.Mock(**{"adb.return_value": listing, "is_emulator.return_value": True})
        self.assertEqual(
            [(d["serial"], d["state"], d["model"], d["emulator"]) for d in web.list_devices()],
            [("emulator-5554", "device", "Pixel 8", True), ("R58", "unauthorized", "R58", False)])


if __name__ == "__main__":
    unittest.main()
