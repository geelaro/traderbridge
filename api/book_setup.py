"""Local first-use configuration. No broker login, no automatic migration."""
import base64
import hashlib
import os
from pathlib import Path
from secrets import compare_digest, token_bytes

from fastapi import HTTPException, Request

from data.cache import default_db_path


def book_path():
    if os.getenv("TRADERBRIDGE_SANDBOX") == "1":
        return None
    primary = default_db_path()
    override = os.getenv("TRADERBRIDGE_ACCOUNTS_DB")
    path = Path(override) if override else primary.with_name(primary.name + ".pios.db")
    if (not path.is_absolute() or not path.resolve().name.endswith(".pios.db")
            or path.resolve() == primary or path.is_symlink()
            or (primary.exists() and path.exists() and primary.samefile(path))):
        raise RuntimeError("分户账本须使用独立的 .pios.db 绝对路径")
    return path.resolve()


def local_setup(request: Request):
    # Never bootstrap credentials from a forwarded request or a non-loopback client.
    return (request.client is not None and request.client.host in ("127.0.0.1", "::1")
            and request.url.hostname in ("127.0.0.1", "localhost")
            and not any(k == "forwarded" or k.startswith("x-forwarded-") for k in request.headers))


class LocalOwner:
    """One user-selected password per dashboard. Environment credentials take priority."""
    def __init__(self, path: Path):
        self.path = path
        self.file = path.with_name("." + path.name + ".owner")
        self.verifier = None
        self.accepted = None
        self.explicit = any(os.getenv(f"TRADERBRIDGE_{r}_PASSWORD") is not None for r in ("OWNER", "READER"))
        if not self.explicit and (self.file.exists() or self.file.is_symlink()):
            if self.file.is_symlink() or self.file.stat().st_size != 48:
                raise RuntimeError("本机所有者配置异常，请检查权限或使用环境变量设置口令")
            self.verifier = self.file.read_bytes()

    def available(self, request):
        return (not self.explicit and self.verifier is None and not self.path.exists()
                and not self.file.exists() and local_setup(request))

    @staticmethod
    def _derive(token, salt):
        return salt + hashlib.pbkdf2_hmac("sha256", token, salt, 600_000)

    def cached(self, token):
        return self.accepted is not None and compare_digest(self.accepted, hashlib.sha256(token).digest())

    def verify(self, token):
        if self.verifier is None or not token.startswith(base64.b64encode(b"owner:")):
            return False
        if compare_digest(self._derive(token, self.verifier[:16]), self.verifier):
            self.accepted = hashlib.sha256(token).digest()
            return True
        return False

    def configure(self, request, password):
        if not self.available(request) or request.headers.get("origin") != str(request.base_url).rstrip("/"):
            raise HTTPException(403, "仅允许从本机 API 页面首次设置所有者")
        if not 12 <= len(password.strip()) <= 128 or len(password) > 128:
            raise HTTPException(422, "请使用 12 至 128 个字符的密码")
        token = base64.b64encode(f"owner:{password}".encode())
        verifier = self._derive(token, token_bytes(16))
        try:
            with os.fdopen(os.open(self.file, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as stream:
                stream.write(verifier)
                stream.flush()
                os.fsync(stream.fileno())
        except FileExistsError as exc:
            raise HTTPException(409, "已配置所有者，请刷新并登录") from exc
        except OSError as exc:
            raise HTTPException(409, "无法保存所有者配置，请检查账本目录写权限") from exc
        self.verifier = verifier
        self.accepted = hashlib.sha256(token).digest()
