"""Turn a pulled data directory into comparable values."""
import hashlib
import sqlite3
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

SQLITE_MAGIC = b"SQLite format 3\x00"
# Caches and runtime noise that apps are free to delete on update.
CACHE_DIRS = ("cache", "code_cache", "Cache", "Code Cache", "GPUCache")
SIDECARS = ("-wal", "-shm", "-journal")


def is_noise(rel):
    """Match whole names only: geocache.db and lockscreen.xml are user data."""
    *dirs, name = rel.split("/")
    if any(d in CACHE_DIRS for d in dirs):
        return True
    # WebView has several caches, such as GrShaderCache and CacheStorage.
    if rel.startswith("app_webview/") and any(d.endswith(("Cache", "CacheStorage")) for d in dirs):
        return True
    # Flutter debug builds unpack their assets here again after every install.
    if rel.startswith(("app_flutter/res_timestamp-", "app_flutter/flutter_assets/")):
        return True
    return (name.endswith(".lock") or name == "profileInstalled"
            or name.startswith("profileinstaller_"))


def fields(data):
    """Yield (number, value) for each field of a protobuf message."""
    pos = 0

    def take(count):
        nonlocal pos
        if pos + count > len(data):
            raise ValueError("truncated protobuf")
        chunk = data[pos:pos + count]
        pos += count
        return chunk

    def varint():
        result = shift = 0
        while True:
            byte = take(1)[0]
            result |= (byte & 0x7F) << shift
            if not byte & 0x80:
                return result
            shift += 7

    while pos < len(data):
        tag = varint()
        wire = tag & 7
        if wire == 0:
            yield tag >> 3, varint()
        elif wire == 2:
            yield tag >> 3, take(varint())
        elif wire in (1, 5):
            yield tag >> 3, take(8 if wire == 1 else 4)
        else:
            raise ValueError("unsupported protobuf wire type")


def read_datastore(path):
    """Preferences DataStore: a map of key to value, stored as protobuf."""
    values = {}
    for number, entry in fields(path.read_bytes()):
        if number != 1 or not isinstance(entry, bytes):
            raise ValueError("not a preferences file")
        pair = dict(fields(entry))
        values[pair[1].decode()] = pair[2]
    return values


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


def row_hashes(con, table, columns):
    selected = ", ".join('"' + c.replace('"', '""') + '"' for c in columns) or "NULL"
    return Counter(hashlib.sha256(repr(row).encode()).digest()
                   for row in con.execute(f"SELECT {selected} FROM {table}"))


def read_sqlite(path, wanted=None):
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
            tables[name] = {"columns": columns, "rows": rows,
                            "hashes": row_hashes(con, quoted, [
                                c for c in (wanted or {}).get(name, columns) if c in columns])}
        return tables
    finally:
        con.close()


def snapshot(root, baseline=None):
    root = Path(root)
    result = {}
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root).as_posix()
        if not path.is_file() or path.name.endswith(SIDECARS) or is_noise(rel):
            continue
        entry = {"kind": "file", "size": path.stat().st_size}
        old = (baseline or {}).get(rel, {})
        columns = {n: t["columns"] for n, t in old.get("tables", {}).items()}
        try:
            if path.parts[-2] == "shared_prefs" and path.suffix == ".xml":
                entry = {"kind": "prefs", "values": read_prefs(path)}
            elif path.name.endswith(".preferences_pb"):
                entry = {"kind": "prefs", "values": read_datastore(path)}
            else:
                with path.open("rb") as handle:
                    is_db = handle.read(16) == SQLITE_MAGIC
                if is_db:
                    entry = {"kind": "sqlite", "tables": read_sqlite(path, columns)}
        except (ET.ParseError, sqlite3.Error, ValueError, KeyError) as error:
            # Encrypted or corrupt: still tracked as a plain file.
            entry["unreadable"] = str(error)
        result[rel] = entry
    return result
