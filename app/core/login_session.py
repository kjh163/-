"""只在当前 Windows 用户下保护会话，独立的摘要用于撤销与账号变更检查。"""
import ctypes
import hashlib
import hmac
import json
import os
from pathlib import Path
import secrets
import time

LIFETIME = 7 * 24 * 3600


class _Blob(ctypes.Structure):
    _fields_ = [("size", ctypes.c_uint32), ("data", ctypes.c_void_p)]


def _dpapi(data, *, protect):
    if os.name != "nt":
        raise OSError("DPAPI unavailable")
    try:
        api = ctypes.WinDLL("crypt32", use_last_error=True)
        crypt = api.CryptProtectData if protect else api.CryptUnprotectData
    except AttributeError as exc:
        raise OSError("DPAPI unavailable") from exc
    buf = ctypes.create_string_buffer(data)
    source = _Blob(len(data), ctypes.addressof(buf))
    result = _Blob()
    # CRYPTPROTECT_UI_FORBIDDEN，不使用 LOCAL_MACHINE。
    if not crypt(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(result)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(result.data, result.size)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(result.data))


def _digest(payload, user):
    # 绑定完整账号记录，密码摘要、状态或权限变化均使旧会话失效。
    record = json.dumps(user, sort_keys=True).encode()
    return hashlib.sha256(payload + record).digest()


class LoginSession:
    def __init__(self, directory):
        self.blob = Path(directory) / "session.dpapi"
        self.verifier = Path(directory) / "session.sha256"

    def revoke(self):
        removed = False
        for path in (self.verifier, self.blob):
            try:
                path.unlink(missing_ok=True)
                removed = True
            except OSError:
                pass
        return removed  # 任一部分不存在即不可恢复

    def issue(self, username, user):
        try:
            payload = json.dumps([username, int(time.time()) + LIFETIME, secrets.token_hex(32)]).encode()
            protected = _dpapi(payload, protect=True)
            self.blob.write_bytes(protected)
            self.verifier.write_bytes(_digest(payload, user))
            return True
        except OSError:
            self.revoke()
            return False

    def restore(self, users):
        try:
            digest = self.verifier.read_bytes()
            payload = _dpapi(self.blob.read_bytes(), protect=False)
            name, expires, token = json.loads(payload)
            user = users.get(name)
            now = time.time()
            if (user and len(token) == 64 and now < expires <= now + LIFETIME
                    and hmac.compare_digest(digest, _digest(payload, user))):
                return name
        except (OSError, ValueError, TypeError):
            pass
        self.revoke()
        return None

