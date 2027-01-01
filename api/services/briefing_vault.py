"""Per-Windows-user DPAPI storage bound to the dashboard database."""
import ctypes
from ctypes import wintypes
import hashlib
import json
import os
from pathlib import Path
import tempfile


class Blob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.c_void_p)]


def _transform(data, protect):
    buffer = ctypes.create_string_buffer(data)
    source = Blob(len(data), ctypes.addressof(buffer))
    result = Blob()
    api = ctypes.windll.crypt32
    action = api.CryptProtectData if protect else api.CryptUnprotectData
    if not action(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(result)):
        raise OSError("DPAPI unavailable")
    try:
        return ctypes.string_at(result.data, result.size)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(result.data))


def location(target):
    key = hashlib.sha256(str(target).casefold().encode()).hexdigest()
    return Path(os.environ["LOCALAPPDATA"]) / "TraderBridge" / "briefing" / (key + ".dpapi")


def load(target):
    path = location(target)
    if not path.exists():
        return {}
    value = json.loads(_transform(path.read_bytes(), False))
    if value["config"]["database"] != str(target):
        raise ValueError("wrong database")
    return value


def save(target, value):
    path = location(target)
    encrypted = _transform(json.dumps(value).encode(), True)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        name = Path(tmp.name)
        try:
            tmp.write(encrypted)
            tmp.close()
            os.replace(name, path)
        finally:
            tmp.close()
            name.unlink(missing_ok=True)
