import io
import sqlite3
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from updatesafe.cli import main
from updatesafe.compare import compare
from updatesafe.device import DeviceError, extract
from updatesafe.runner import run, seed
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

    def diff(self, old, new):
        with tempfile.TemporaryDirectory() as tmp:
            for root, files in ((Path(tmp, "a"), old), (Path(tmp, "b"), new)):
                root.mkdir()
                for name, value in files.items():
                    path = root / name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    if isinstance(value, bytes):
                        path.write_bytes(value)
                        continue
                    con = sqlite3.connect(path)
                    columns, rows = value
                    con.execute(f"CREATE TABLE t ({columns})")
                    for row in rows:
                        con.execute(f"INSERT INTO t VALUES ({','.join('?' * len(row))})", row)
                    con.commit()
                    con.close()
            before = snapshot(Path(tmp, "a"))
            after = snapshot(Path(tmp, "b"), before)
            return [f.level for f in compare(before, after)]

    def test_names_containing_cache_or_lock_are_user_data(self):
        old = {"databases/geocache.db": b"x", "files/com.x.lockscreen": b"x",
               "files/cache/tmp": b"x", "files/a.lock": b"x"}
        self.assertEqual(self.diff(old, {}), ["FAIL", "FAIL"])

    def test_flutter_debug_assets_are_not_user_data(self):
        old = {"app_flutter/res_timestamp-1-1798729559177": b"",
               "app_flutter/flutter_assets/kernel_blob.bin": b"x"}
        self.assertEqual(self.diff(old, {}), [])
        # Only Flutter's own files are skipped, not data the app keeps beside them.
        old = {"app_flutter/res_timestamp.json": b"x", "app_flutter/save.json": b"x",
               "files/flutter_assets/save.json": b"x", "files/res_timestamp-1": b"x"}
        self.assertEqual(self.diff(old, {}), ["FAIL"] * 4)

    def test_replaced_rows(self):
        old = {"databases/g.db": ("v", [("a",), ("b",)])}
        self.assertEqual(self.diff(old, {"databases/g.db": ("v", [("x",), ("y",)])}), ["FAIL"])
        self.assertEqual(self.diff(old, {"databases/g.db": ("v", [("a",), ("y",)])}), ["WARN"])

    def test_empty_table_warns_that_nothing_was_checked(self):
        empty = {"databases/g.db": ("v", [])}
        self.assertEqual(self.diff(empty, empty), ["WARN"])
        self.assertEqual(self.diff(empty, {"databases/g.db": ("v", [("a",)])}), ["WARN"])
        # Losing the file is still a failure, without a second message about its rows.
        self.assertEqual(self.diff(empty, {}), ["FAIL"])

    def test_added_column_is_not_a_change(self):
        self.assertEqual(self.diff({"databases/g.db": ("v", [("a",), ("b",)])},
                                   {"databases/g.db": ("v, extra", [("a", 1), ("b", 2)])}), [])

    def test_datastore(self):
        # One entry: key "coins", value integer 5.
        name = "files/datastore/s.preferences_pb"
        data = b"\x0a\x0b\x0a\x05coins\x12\x02\x18\x05"
        self.assertEqual(self.diff({name: data}, {name: data}), [])
        self.assertEqual(self.diff({name: data}, {name: b""}), ["FAIL"])
        self.assertEqual(self.diff({name: data}, {name: data[:-1] + b"\x06"}), ["WARN"])
        self.assertIn("FAIL", self.diff({name: data}, {name: b"x"}))

    def test_setup_errors_are_not_data_loss(self):
        def no_input(_):
            raise EOFError
        with self.assertRaises(DeviceError):
            seed(None, wait=no_input)
        with self.assertRaises(DeviceError):
            seed(None, command=["no-such-program-updatesafe"])
        with mock.patch("updatesafe.cli.run", side_effect=ValueError("boom")), \
                mock.patch("updatesafe.cli.Device"), mock.patch("sys.stderr"):
            self.assertEqual(main(["--old", __file__, "--new", __file__, "--package", "p"]), 2)


if __name__ == "__main__":
    unittest.main()
