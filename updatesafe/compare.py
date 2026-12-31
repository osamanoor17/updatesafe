"""Compare two snapshots. FAIL means data was lost, WARN means check it."""
from dataclasses import dataclass


@dataclass
class Finding:
    level: str
    where: str
    message: str


def compare(before, after):
    findings = []

    def add(level, where, message):
        findings.append(Finding(level, where, message))

    for path, old in before.items():
        new = after.get(path)
        if new is None:
            # WebView storage is compacted and renamed routinely.
            add("WARN" if path.startswith("app_webview/") else "FAIL", path, "file is gone")
            continue
        if "unreadable" in old or "unreadable" in new:
            add("WARN", path, "could not be read, so its content was not checked")
        if old["kind"] in ("prefs", "sqlite") and new["kind"] != old["kind"]:
            add("FAIL", path, "no longer readable as " + old["kind"])
        elif old["kind"] == "prefs":
            # Values are never printed: they may hold tokens.
            for key, value in old["values"].items():
                if key not in new["values"]:
                    add("FAIL", path, f"key '{key}' is gone")
                elif new["values"][key] != value:
                    add("WARN", path, f"key '{key}' changed")
        elif old["kind"] == "sqlite":
            for name, table in old["tables"].items():
                other = new["tables"].get(name)
                if other is None:
                    add("FAIL", path, f"table '{name}' is gone")
                    continue
                gone = [c for c in table["columns"] if c not in other["columns"]]
                for column in gone:
                    add("FAIL", path, f"column '{name}.{column}' is gone")
                if other["rows"] < table["rows"]:
                    add("FAIL", path, f"table '{name}' rows {table['rows']} -> {other['rows']}")
                elif not gone:
                    lost = sum((table["hashes"] - other["hashes"]).values())
                    if lost:
                        # One changed row is often a counter or "last opened" record.
                        level = "FAIL" if lost == table["rows"] > 1 else "WARN"
                        add(level, path, f"table '{name}': {lost} of {table['rows']} "
                                         "rows changed or replaced")
            # A pass means little if the seed step never filled the tables.
            empty = [f"'{name}'" for name, table in old["tables"].items()
                     if not table["rows"] and name in new["tables"]]
            if empty:
                add("WARN", path, "no rows before the update, so none were checked in: "
                    + ", ".join(empty))
        elif old["size"] and not new["size"]:
            add("FAIL", path, "file is now empty")
    return findings
