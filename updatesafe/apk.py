"""Read the few facts we need from an APK without the Android SDK."""
import struct
import zipfile

# Attribute names can be stripped from an APK, so match android: ones by resource id.
VERSION_CODE, VERSION_NAME, DEBUGGABLE = 0x0101021B, 0x0101021C, 0x0101000F
NONE = 0xFFFFFFFF


def read_strings(data, start):
    count, _, flags, offset = struct.unpack_from("<4I", data, start + 8)
    header = struct.unpack_from("<H", data, start + 2)[0]
    strings = []
    for index in struct.unpack_from(f"<{count}I", data, start + header):
        pos = start + offset + index
        if flags & 0x100:  # UTF-8: length in characters, then length in bytes
            pos += 2 if data[pos] & 0x80 else 1
            size = data[pos]
            pos += 1
            if size & 0x80:
                size = (size & 0x7F) << 8 | data[pos]
                pos += 1
            strings.append(data[pos:pos + size].decode("utf-8", "replace"))
        else:
            size = struct.unpack_from("<H", data, pos)[0]
            pos += 2
            if size & 0x8000:
                size = (size & 0x7FFF) << 16 | struct.unpack_from("<H", data, pos)[0]
                pos += 2
            strings.append(data[pos:pos + size * 2].decode("utf-16-le", "replace"))
    return strings


def read_manifest(data):
    """Parse Android's binary XML far enough to reach <manifest> and <application>."""
    strings, ids = [], ()
    info = {"package": None, "version": None, "debuggable": False}
    pos = struct.unpack_from("<H", data, 2)[0]
    while pos + 8 <= len(data):
        kind, header, size = struct.unpack_from("<HHI", data, pos)
        if size < 8:
            break
        if kind == 0x0001:
            strings = read_strings(data, pos)
        elif kind == 0x0180:
            ids = struct.unpack_from(f"<{(size - header) // 4}I", data, pos + header)
        elif kind == 0x0102:
            body = pos + header
            tag = strings[struct.unpack_from("<I", data, body + 4)[0]]
            first, width, count = struct.unpack_from("<3H", data, body + 8)
            for i in range(count):
                _, name, raw, _, _, value = struct.unpack_from(
                    "<3IHHI", data, body + first + i * width)
                key = ids[name] if name < len(ids) else strings[name]
                text = strings[raw] if raw != NONE else None
                if tag == "manifest" and key == "package":
                    info["package"] = text
                elif tag == "manifest" and key == VERSION_NAME:
                    info["version"] = text
                elif tag == "manifest" and key == VERSION_CODE:
                    info["version_code"] = value
                elif tag == "application" and key == DEBUGGABLE:
                    info["debuggable"] = bool(value)
            if tag == "application":
                break
        pos += size
    return info


def read_apk(path):
    try:
        with zipfile.ZipFile(path) as apk:
            info = read_manifest(apk.read("AndroidManifest.xml"))
    except (zipfile.BadZipFile, KeyError, struct.error, IndexError) as error:
        raise ValueError("this is not a readable APK file") from error
    if not info["package"]:
        raise ValueError("no package name found in this APK")
    return info
