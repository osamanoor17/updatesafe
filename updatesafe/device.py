"""Thin wrapper around adb."""
import io
import subprocess
import tarfile
from pathlib import Path, PurePosixPath

DATA_DIRS = ("shared_prefs", "databases", "files", "app_flutter", "app_webview")


class DeviceError(RuntimeError):
    pass


class Device:
    def __init__(self, package, serial=None, adb="adb"):
        self.package = package
        self.base = [adb] + (["-s", serial] if serial else [])
        self._mode = None

    def adb(self, *args, check=True, binary=False):
        try:
            proc = subprocess.run(self.base + list(args), capture_output=True, timeout=300)
        except FileNotFoundError:
            raise DeviceError("adb not found. Install Android platform-tools.")
        except subprocess.TimeoutExpired:
            raise DeviceError(f"adb {args[0]} timed out")
        out = proc.stdout if binary else proc.stdout.decode(errors="replace")
        if check and proc.returncode != 0:
            detail = proc.stderr.decode(errors="replace").strip() or str(out)[:300]
            raise DeviceError(f"adb {' '.join(args)} failed: {detail}")
        return out

    def is_emulator(self):
        return self.adb("shell", "getprop", "ro.kernel.qemu").strip() == "1" or \
            self.adb("shell", "getprop", "ro.boot.qemu").strip() == "1"

    def uninstall(self):
        self.adb("uninstall", self.package, check=False)

    def install(self, apk, update=False):
        args = ["install"] + (["-r"] if update else []) + [str(apk)]
        out = self.adb(*args)
        if "Success" not in out:
            raise DeviceError(f"install failed: {out.strip()}")

    def launch(self):
        out = self.adb("shell", "monkey", "-p", self.package,
                       "-c", "android.intent.category.LAUNCHER", "1", check=False)
        if "No activities found" in out:
            raise DeviceError(f"no launcher activity for {self.package}")

    def stop(self):
        self.adb("shell", "am", "force-stop", self.package)

    def home(self):
        self.adb("shell", "input", "keyevent", "KEYCODE_HOME")

    def clear_logs(self):
        self.adb("logcat", "-b", "crash", "-c", check=False)

    def crash_log(self):
        log = self.adb("logcat", "-b", "crash", "-d", check=False)
        return log if self.package in log else ""

    def is_running(self):
        return bool(self.adb("shell", "pidof", self.package, check=False).strip())

    def _data_mode(self):
        """run-as works for debuggable builds, root for emulator images without Play Store."""
        if self._mode:
            return self._mode
        probe = self.adb("shell", "run-as", self.package, "id", check=False)
        if "uid=" in probe:
            self._mode = "run-as"
            return self._mode
        self.adb("root", check=False)
        self.adb("wait-for-device")
        if "uid=0" in self.adb("shell", "id", check=False):
            self._mode = "root"
            return self._mode
        raise DeviceError(
            "cannot read app data: use a debuggable build, or an emulator image "
            "that allows 'adb root' (Google APIs or AOSP, not Google Play)")

    def pull_data(self, dest):
        dest = Path(dest)
        dest.mkdir(parents=True, exist_ok=True)
        root = f"/data/data/{self.package}"
        prefix = ["run-as", self.package] if self._data_mode() == "run-as" else []
        present = self.adb("shell", *prefix, "ls", "-1", root).split()
        dirs = [d for d in DATA_DIRS if d in present]
        if not dirs:
            return dest
        raw = self.adb("exec-out", *prefix, "tar", "-C", root, "-cf", "-", *dirs, binary=True)
        extract(raw, dest)
        return dest


def extract(raw, dest):
    """Extract regular files only, never outside dest (the archive comes from the app)."""
    with tarfile.open(fileobj=io.BytesIO(raw)) as tar:
        for member in tar:
            path = PurePosixPath(member.name)
            if not member.isfile() or path.is_absolute() or ".." in path.parts:
                continue
            target = Path(dest, *path.parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(tar.extractfile(member).read())
