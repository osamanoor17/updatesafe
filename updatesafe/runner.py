"""The upgrade test itself."""
import subprocess
import tempfile
import time
from pathlib import Path

from .compare import Finding, compare
from .device import DeviceError
from .snapshot import snapshot


def seed(device, maestro=None, command=None, wait=input):
    if maestro:
        cmd = ["maestro", "test", str(maestro)]
    elif command:
        cmd = command
    else:
        try:
            wait("Use the app now to create data (login, play, save), then press Enter... ")
        except EOFError:
            raise DeviceError("no terminal to wait on: pass --maestro or --seed-cmd")
        return
    try:
        result = subprocess.run(cmd, shell=isinstance(cmd, str))
    except OSError as error:
        raise DeviceError(f"could not run the seed step: {error}")
    if result.returncode != 0:
        raise DeviceError("seed step failed, so there is nothing reliable to compare")


def run(device, old_apk, new_apk, maestro=None, command=None, settle=8, sleep=time.sleep,
        wait=input, progress=lambda step: None):
    def settle_and_stop():
        # Going home first lets the app flush pending writes before it is killed.
        device.home()
        sleep(2)
        device.stop()

    with tempfile.TemporaryDirectory() as tmp:
        progress("old")
        device.uninstall()
        device.install(old_apk)
        device.launch()
        sleep(settle)
        progress("data")
        seed(device, maestro, command, wait)
        progress("new")
        settle_and_stop()
        before = snapshot(device.pull_data(Path(tmp, "before")))
        if not before:
            raise DeviceError("no app data found after seeding")

        device.install(new_apk, update=True)
        device.clear_logs()
        device.launch()
        sleep(settle)
        findings = []
        crash = device.crash_log()
        if crash:
            findings.append(Finding("FAIL", "launch", "app crashed after update:\n" + crash[-2000:]))
        elif not device.is_running():
            findings.append(Finding("FAIL", "launch", "app is not running after update"))
        progress("compare")
        settle_and_stop()
        after = snapshot(device.pull_data(Path(tmp, "after")), before)
        return findings + compare(before, after), len(before)
