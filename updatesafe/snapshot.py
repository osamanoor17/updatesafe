"""Turn a pulled data directory into comparable values."""
import sqlite3
import xml.etree.ElementTree as ET
from pathlib import Path

SQLITE_MAGIC = b"SQLite format 3\x00"
# Caches and runtime noise that apps are free to delete on update.
NOISE = ("cache", "Cache", "profileInstalled", "profileinstaller", "GPUCache", ".lock")
SIDECARS = ("-wal", "-shm", "-journal")


def read_prefs(path):
    values = {}
    for node in ET.parse(path).getroot():
        name = node.get("name")
        if node.tag == "set":
            values[name] = sorted(child.text or "" for child in node)
        elif node.tag == "string":
            values[name] = node.text or ""
        else:
            values[name] = node.get("value")
    return values


def read_sqlite(path):
    con = sqlite3.connect(path)
    con.text_factory = lambda b: b.decode(errors="replace")
    try:
        tables = {}
        names = [r[0] for r in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table' "
            "AND name NOT LIKE 'sqlite_%' AND name != 'android_metadata'")]
        for name in names:
            quoted = '"' + name.replace('"', '""') + '"'
            columns = [r[1] for r in con.execute(f"PRAGMA table_info({quoted})")]
            rows = con.execute(f"SELECT COUNT(*) FROM {quoted}").fetchone()[0]
            tables[name] = {"columns": columns, "rows": rows}
        return tables
    finally:
        con.close()


def snapshot(root):
    root = Path(root)
    result = {}
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root).as_posix()
        if not path.is_file() or path.name.endswith(SIDECARS) or any(n in rel for n in NOISE):
            continue
        entry = {"kind": "file", "size": path.stat().st_size}
        try:
            if path.parts[-2] == "shared_prefs" and path.suffix == ".xml":
                entry = {"kind": "prefs", "values": read_prefs(path)}
            else:
                with path.open("rb") as handle:
                    is_db = handle.read(16) == SQLITE_MAGIC
                if is_db:
                    entry = {"kind": "sqlite", "tables": read_sqlite(path)}
        except (ET.ParseError, sqlite3.Error) as error:
            # Encrypted or corrupt: still tracked as a plain file.
            entry["unreadable"] = str(error)
        result[rel] = entry
    return result
