import io
import sqlite3
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from updatesafe.compare import compare
from updatesafe.device import extract
from updatesafe.runner import run
from updatesafe.snapshot import snapshot


def make_data(root, keys, rows):
    root = Path(root)
    (root / "shared_prefs").mkdir(parents=True, exist_ok=True)
    (root / "databases").mkdir(exist_ok=True)
    body = "".join(f'<string name="{k}">v</string>' for k in keys)
    (root / "shared_prefs" / "app.xml").write_text(f"<map>{body}</map>")
    con = sqlite3.connect(root / "databases" / "game.db")
    con.execute("CREATE TABLE saves (level INTEGER)")
    con.executemany("INSERT INTO saves VALUES (?)", [(i,) for i in range(rows)])
    con.commit()
    con.close()
    return root


class FakeDevice:
    def __init__(self, after_keys, after_rows, crash=""):
        self.after = (after_keys, after_rows)
        self.crash = crash
        self.pulls = 0

    def pull_data(self, dest):
        self.pulls += 1
        keys, rows = (["token", "level"], 3) if self.pulls == 1 else self.after
        return make_data(dest, keys, rows)

    def crash_log(self):
        return self.crash

    def is_running(self):
        return True

    def install(self, apk, update=False):
        pass

    def uninstall(self):
        pass

    launch = stop = home = clear_logs = uninstall


def upgrade(device):
    return run(device, "old.apk", "new.apk", command="exit 0", settle=0,
               sleep=lambda _: None)[0]


class Tests(unittest.TestCase):
    def test_data_survives(self):
        self.assertEqual(upgrade(FakeDevice(["token", "level"], 3)), [])

    def test_lost_key_and_rows_fail(self):
        messages = [f.message for f in upgrade(FakeDevice(["token"], 1))]
        self.assertIn("key 'level' is gone", messages)
        self.assertIn("table 'saves' rows 3 -> 1", messages)

    def test_crash_fails(self):
        findings = upgrade(FakeDevice(["token", "level"], 3, crash="boom"))
        self.assertEqual(findings[0].level, "FAIL")

    def test_missing_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            before = snapshot(make_data(tmp, ["a"], 1))
            self.assertEqual([f.level for f in compare(before, {})], ["FAIL", "FAIL"])

    def test_extract_blocks_path_traversal(self):
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode="w") as tar:
            for name in ("../evil", "files/ok"):
                info = tarfile.TarInfo(name)
                info.size = 1
                tar.addfile(info, io.BytesIO(b"x"))
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp, "out")
            extract(buffer.getvalue(), dest)
            self.assertTrue((dest / "files" / "ok").is_file())
            self.assertFalse(Path(tmp, "evil").exists())


if __name__ == "__main__":
    unittest.main()
