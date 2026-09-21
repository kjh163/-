"""信号源后台服务的本地客户端（TCP + JSON 行协议）。

供上位机 / 脚本 / 其他程序调用。线程安全：内部持锁串行化请求，断线自动重连一次。

用法::

    from instrument.client import SignalServiceClient

    with SignalServiceClient() as c:
        print(c.ping())
        print(c.status())
        c.apply(freq_hz=2000, vpp=10.0, waveform="SIN")

也可用底层 ``c.call("raw", query="*IDN?")`` 直接跑任意对象命令。
"""

import json
import socket
import threading
from typing import Any, Dict, Optional

from .service import DEFAULT_HOST, DEFAULT_PORT


class SignalServiceError(RuntimeError):
    """服务端返回 ok=false，或连接层错误。"""


class SignalServiceClient:
    def __init__(
        self,
        host: str = DEFAULT_HOST,
        port: int = DEFAULT_PORT,
        timeout: float = 5.0,
    ):
        self.host = host
        self.port = int(port)
        self.timeout = float(timeout)
        self._lock = threading.Lock()
        self._sock: Optional[socket.socket] = None
        self._rf = None
        self._id = 0

    # ─── 连接管理 ───
    def _ensure(self):
        if self._sock is not None:
            return
        s = socket.create_connection((self.host, self.port), timeout=self.timeout)
        s.settimeout(self.timeout)
        self._sock = s
        self._rf = s.makefile("rb")

    def _close_sock(self):
        for obj in (self._rf, self._sock):
            try:
                if obj is not None:
                    obj.close()
            except Exception:
                pass
        self._sock = None
        self._rf = None

    def close(self):
        with self._lock:
            self._close_sock()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    # ─── 请求 ───
    def call(self, cmd: str, **args: Any) -> Dict[str, Any]:
        """发送一条命令，返回 result 字典；失败抛 ``SignalServiceError``。"""
        with self._lock:
            self._id += 1
            rid = self._id
            payload = json.dumps(
                {"cmd": cmd, "args": args, "id": rid}, ensure_ascii=False
            ).encode("utf-8") + b"\n"

            last_err: Optional[Exception] = None
            for attempt in (1, 2):  # 首次失败重连后重试一次
                try:
                    self._ensure()
                    self._sock.sendall(payload)
                    line = self._rf.readline()
                    if not line:
                        raise ConnectionError("服务端关闭了连接")
                    resp = json.loads(line.decode("utf-8"))
                    if not resp.get("ok"):
                        raise SignalServiceError(resp.get("error") or "未知错误")
                    return resp.get("result") or {}
                except SignalServiceError:
                    raise
                except Exception as e:  # noqa: BLE001
                    last_err = e
                    self._close_sock()
            raise SignalServiceError(f"无法连接服务 {self.host}:{self.port} — {last_err}")

    # ─── 便捷封装 ───
    def ping(self) -> Dict[str, Any]:
        return self.call("ping")

    def status(self) -> Dict[str, Any]:
        return self.call("status")

    def list_resources(self) -> list:
        return self.call("list").get("resources", [])

    def connect(self, resource: str = "", timeout_ms: Optional[int] = None) -> Dict[str, Any]:
        args: Dict[str, Any] = {}
        if resource:
            args["resource"] = resource
        if timeout_ms is not None:
            args["timeout_ms"] = timeout_ms
        return self.call("connect", **args)

    def disconnect(self) -> Dict[str, Any]:
        return self.call("disconnect")

    def apply(
        self,
        freq_hz: Optional[float] = None,
        vpp: Optional[float] = None,
        waveform: Optional[str] = None,
        offset_v: Optional[float] = None,
        output_on: Optional[bool] = True,
    ) -> Dict[str, Any]:
        args: Dict[str, Any] = {}
        if freq_hz is not None:
            args["freq_hz"] = freq_hz
        if vpp is not None:
            args["vpp"] = vpp
        if waveform is not None:
            args["waveform"] = waveform
        if offset_v is not None:
            args["offset_v"] = offset_v
        if output_on is not None:
            args["output_on"] = output_on
        return self.call("apply", **args)

    def set_frequency(self, freq_hz: float) -> Dict[str, Any]:
        return self.call("set_frequency", freq_hz=freq_hz)

    def set_amplitude(self, vpp: float) -> Dict[str, Any]:
        return self.call("set_amplitude", vpp=vpp)

    def set_waveform(self, waveform: str) -> Dict[str, Any]:
        return self.call("set_waveform", waveform=waveform)

    def set_offset(self, offset_v: float) -> Dict[str, Any]:
        return self.call("set_offset", offset_v=offset_v)

    def set_output(self, on: bool) -> Dict[str, Any]:
        return self.call("set_output", on=bool(on))

    def query(self, what: str = "apply") -> Dict[str, Any]:
        return self.call("query", what=what)

    def raw(self, write: str = "", query: str = "") -> Dict[str, Any]:
        args: Dict[str, Any] = {}
        if write:
            args["write"] = write
        if query:
            args["query"] = query
        return self.call("raw", **args)

    def shutdown(self) -> Dict[str, Any]:
        return self.call("shutdown")
