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
                for column in table["columns"]:
                    if column not in other["columns"]:
                        add("FAIL", path, f"column '{name}.{column}' is gone")
                if other["rows"] < table["rows"]:
                    add("FAIL", path, f"table '{name}' rows {table['rows']} -> {other['rows']}")
        elif old["size"] and not new["size"]:
            add("FAIL", path, "file is now empty")
    return findings
