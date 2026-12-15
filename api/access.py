"""Optional local Dashboard credentials, covering HTML, assets and all API routes."""

import base64
import os
from secrets import compare_digest

from starlette.responses import JSONResponse


class DashboardAccess:
    def __init__(self, app):
        self.app = app
        self.credentials = {}
        for role in ("owner", "reader"):
            password = os.getenv(f"TRADERBRIDGE_{role.upper()}_PASSWORD")
            if password is None:
                continue
            if len(password.strip()) < 12:
                raise RuntimeError("工作台口令至少需要 12 个字符，不能留空")
            self.credentials[role] = base64.b64encode(f"{role}:{password}".encode())
        if "reader" in self.credentials and os.getenv("TRADERBRIDGE_READER_PASSWORD") == os.getenv(
                "TRADERBRIDGE_OWNER_PASSWORD"):
            raise RuntimeError("工作台两个角色须使用不同口令")

    async def __call__(self, scope, receive, send):
        if (scope["type"] != "http" or not self.credentials or
                (scope["path"] == "/api/v1/health" and scope["method"] == "GET")):
            return await self.app(scope, receive, send)
        headers = [value for key, value in scope["headers"] if key == b"authorization"]
        method, _, token = headers[0].partition(b" ") if len(headers) == 1 else (b"", b"", b"")
        role = next((key for key, value in self.credentials.items()
                     if compare_digest(value, token)), None)
        if method.lower() != b"basic" or role is None:
            response = JSONResponse({"detail": "请登录本机工作台"}, status_code=401, headers={
                "WWW-Authenticate": 'Basic realm="TraderBridge", charset="UTF-8"',
                "Cache-Control": "no-store",
            })
        elif role == "reader" and scope["method"] not in {"GET", "HEAD", "OPTIONS"}:
            response = JSONResponse({"detail": "只读账户不能保存或发送"}, status_code=403)
        else:
            scope.setdefault("state", {})["dashboard_role"] = role
            return await self.app(scope, receive, send)
        await response(scope, receive, send)
