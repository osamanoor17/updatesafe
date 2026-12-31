import argparse
import json
import sys
import traceback
from dataclasses import asdict
from pathlib import Path

from .device import Device, DeviceError
from .runner import run


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["ui"]:
        from .web import main as ui
        return ui(argv[1:])
    parser = argparse.ArgumentParser(
        prog="updatesafe",
        description="Check that user data survives an Android app update.",
        epilog="Run 'updatesafe ui' to use it in your browser instead.")
    parser.add_argument("--old", required=True, type=Path, help="APK users have now")
    parser.add_argument("--new", required=True, type=Path, help="APK you want to ship")
    parser.add_argument("--package", required=True, help="application id")
    seeding = parser.add_mutually_exclusive_group()
    seeding.add_argument("--maestro", type=Path, help="Maestro flow that creates data")
    seeding.add_argument("--seed-cmd", help="shell command that creates data")
    parser.add_argument("--serial", help="adb device serial")
    parser.add_argument("--settle", type=float, default=8, help="seconds to wait after launch")
    parser.add_argument("--report", type=Path, help="write a JSON report")
    parser.add_argument("--allow-real-device", action="store_true",
                        help="allow a physical phone (THE APP AND ITS DATA ARE UNINSTALLED)")
    args = parser.parse_args(argv)

    try:
        for apk in (args.old, args.new):
            if not apk.is_file():
                raise DeviceError(f"file not found: {apk}")
        device = Device(args.package, args.serial)
        if not device.is_emulator() and not args.allow_real_device:
            raise DeviceError("this is not an emulator. The test uninstalls the app; "
                              "pass --allow-real-device if you are sure.")
        findings, checked = run(device, args.old, args.new, args.maestro,
                                args.seed_cmd, args.settle)
    except DeviceError as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2
    except Exception:
        # Exit 1 means data was lost, so an unexpected error must not use it.
        traceback.print_exc()
        return 2

    failed = any(f.level == "FAIL" for f in findings)
    for finding in findings:
        print(f"{finding.level}  {finding.where}: {finding.message}")
    print(f"\n{'FAILED' if failed else 'PASSED'}: {checked} data files checked, "
          f"{len(findings)} findings")
    if args.report:
        args.report.write_text(json.dumps(
            {"passed": not failed, "checked": checked,
             "findings": [asdict(f) for f in findings]}, indent=2))
    return 1 if failed else 0
