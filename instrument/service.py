"""无窗口后台信号源服务（RIGOL DG800，pyvisa/VISA + SCPI）。

不依赖 Qt，可无界面常驻运行。对外提供本地接口：

    TCP + JSON 行协议，默认监听 127.0.0.1:52700

每行一个 JSON 对象：

    请求: {"cmd": "<name>", "args": {...}, "id": <任意,可选>}
    响应: {"ok": true|false, "result": {...}, "error": "...", "id": <回显>}

命令一览（args 均为可选/见括注）：

    ping                     → {"pong": true, "service", "version", "pid"}
    status                   → 连接/扫描状态 + 最近一次下发值
    list                     → {"resources": [VISA 资源字符串...]}
    connect                  → {resource?, timeout_ms?}  打开仪器，返回 *IDN?
    disconnect               → 关闭连接
    apply                    → {freq_hz?, vpp?, waveform?, offset_v?, output_on?}
    set_frequency            → {freq_hz}
    set_amplitude            → {vpp}
    set_waveform             → {waveform}
    set_offset               → {offset_v}
    set_output               → {on}
    query                    → {what: "idn"|"frequency"|"amplitude"|"offset"|"output"|"waveform"|"apply"}
    raw                      → {write?: "...", query?: "..."}   原始 SCPI（高级用法）
    shutdown                 → 优雅停止服务

启动方式：``python -m instrument``（见 ``instrument/__main__.py``）。
"""

import json
import logging
import os
import socket
import socketserver
import threading
import time
from typing import Any, Dict, List, Optional

from . import __version__
from .rigol import SignalGenerator

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 52700

log = logging.getLogger("instrument.service")


class _JsonLineHandler(socketserver.StreamRequestHandler):
    """每个连接一个线程：逐行读 JSON 请求，逐行回 JSON 响应。"""

    def handle(self):
        svc: "SignalService" = self.server.service  # type: ignore[attr-defined]
        peer = self.client_address[0] if self.client_address else "?"
        log.info("客户端接入 %s", peer)
        try:
            for raw in self.rfile:
                line = raw.decode("utf-8", "replace").strip()
                if not line:
                    continue
                try:
                    req = json.loads(line)
                except Exception as e:
                    resp = {"ok": False, "error": f"JSON 解析失败: {e}"}
                else:
                    resp = svc.dispatch(req)
                self.wfile.write(
                    (json.dumps(resp, ensure_ascii=False) + "\n").encode("utf-8")
                )
                self.wfile.flush()
        except (ConnectionResetError, BrokenPipeError):
            pass
        except Exception as e:  # noqa: BLE001
            log.debug("连接处理异常: %s", e)
        finally:
            log.info("客户端断开 %s", peer)


class _ThreadingServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, addr, handler, service: "SignalService"):
        self.service = service
        super().__init__(addr, handler)


class SignalService:
    """后台信号源服务：管理仪器连接并对外暴露本地 TCP 接口。"""

    def __init__(
        self,
        host: str = DEFAULT_HOST,
        port: int = DEFAULT_PORT,
        channel: int = 1,
        resource: str = "",
        auto_connect: bool = True,
        reconnect_interval: float = 5.0,
        timeout_ms: int = 3000,
    ):
        self.host = host
        self.port = int(port)
        self.channel = 1 if int(channel) <= 1 else 2
        self.resource = (resource or "").strip()
        self.auto_connect = bool(auto_connect)
        self.reconnect_interval = float(reconnect_interval)
        self.timeout_ms = int(timeout_ms)

        self.sig = SignalGenerator(self.channel)

        self._op_lock = threading.RLock()      # 串行化所有仪器操作
        self._state_lock = threading.Lock()    # 保护下面的状态标志
        self._scanning = False
        self._connecting = False
        self._last_error = ""
        self._last_applied: Dict[str, Any] = {}

        self._stop = threading.Event()
        self._server: Optional[_ThreadingServer] = None
        self._server_thread: Optional[threading.Thread] = None
        self._reconnect_thread: Optional[threading.Thread] = None

        self._commands = {
            "ping": self._cmd_ping,
            "status": self._cmd_status,
            "list": self._cmd_list,
            "connect": self._cmd_connect,
            "disconnect": self._cmd_disconnect,
            "apply": self._cmd_apply,
            "set_frequency": self._cmd_set_frequency,
            "set_amplitude": self._cmd_set_amplitude,
            "set_waveform": self._cmd_set_waveform,
            "set_offset": self._cmd_set_offset,
            "set_output": self._cmd_set_output,
            "query": self._cmd_query,
            "raw": self._cmd_raw,
            "shutdown": self._cmd_shutdown,
        }

    # ────────────────────────── 生命周期 ──────────────────────────
    def start(self, block: bool = False):
        """启动服务。``block=True`` 时在当前线程阻塞直到 stop()。"""
        self._server = _ThreadingServer((self.host, self.port), _JsonLineHandler, self)
        # 解析实际端口（port=0 时由系统分配）
        self.port = self._server.server_address[1]
        log.info("信号源后台服务已启动：%s:%s（通道 CH%d）", self.host, self.port, self.channel)

        self._server_thread = threading.Thread(
            target=self._server.serve_forever, name="instr-serve", daemon=True
        )
        self._server_thread.start()

        if self.auto_connect:
            self._reconnect_thread = threading.Thread(
                target=self._reconnect_loop, name="instr-reconnect", daemon=True
            )
            self._reconnect_thread.start()

        if block:
            try:
                while not self._stop.is_set():
                    time.sleep(0.5)
            finally:
                self.stop()

    def stop(self):
        """优雅停止：关闭监听、断开仪器。"""
        if self._stop.is_set():
            return
        self._stop.set()
        if self._server is not None:
            try:
                self._server.shutdown()
            except Exception:
                pass
            try:
                self._server.server_close()
            except Exception:
                pass
        try:
            self.sig.disconnect()
        except Exception:
            pass
        log.info("信号源后台服务已停止")

    # ────────────────────────── 请求分发 ──────────────────────────
    def dispatch(self, req: Any) -> Dict[str, Any]:
        if not isinstance(req, dict):
            return {"ok": False, "error": "请求必须是 JSON 对象"}
        cmd = str(req.get("cmd", "")).strip()
        args = req.get("args")
        if args is None:
            args = {}
        rid = req.get("id")

        fn = self._commands.get(cmd)
        resp: Dict[str, Any] = {"id": rid}
        if fn is None:
            resp.update(ok=False, error=f"未知命令: {cmd!r}")
            return resp
        if not isinstance(args, dict):
            resp.update(ok=False, error="args 必须是 JSON 对象")
            return resp
        try:
            resp.update(ok=True, result=fn(args))
        except Exception as e:  # noqa: BLE001
            self._last_error = str(e)
            log.warning("命令 %s 失败: %s", cmd, e)
            resp.update(ok=False, error=str(e))
        return resp

    # ────────────────────────── 命令实现 ──────────────────────────
    def _cmd_ping(self, args: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "pong": True,
            "service": "instrument",
            "version": __version__,
            "pid": os.getpid(),
            "host": self.host,
            "port": self.port,
        }

    def _cmd_status(self, args: Dict[str, Any]) -> Dict[str, Any]:
        with self._state_lock:
            scanning, connecting, last_error = self._scanning, self._connecting, self._last_error
        return {
            "connected": self.sig.is_connected,
            "idn": self.sig.idn,
            "resource": self.sig.resource,
            "channel": self.channel,
            "scanning": scanning,
            "connecting": connecting,
            "auto_connect": self.auto_connect,
            "pyvisa_available": SignalGenerator.pyvisa_available(),
            "last_error": last_error,
            "last_applied": dict(self._last_applied),
        }

    def _list_resources(self) -> List[str]:
        with self._state_lock:
            self._scanning = True
        try:
            return SignalGenerator.list_visa_resources()
        finally:
            with self._state_lock:
                self._scanning = False

    def _pick_resource(self, resources: List[str]) -> Optional[str]:
        rigol = [r for r in resources if "0x1ab1" in r.lower() or "rigol" in r.lower()]
        pick = (rigol or resources)
        return pick[0] if pick else None

    def _cmd_list(self, args: Dict[str, Any]) -> Dict[str, Any]:
        return {"resources": self._list_resources()}

    def _cmd_connect(self, args: Dict[str, Any]) -> Dict[str, Any]:
        resource = str(args.get("resource") or "").strip()
        timeout_ms = int(args.get("timeout_ms") or self.timeout_ms)
        if not resource:
            resource = self.resource or (self._pick_resource(self._list_resources()) or "")
        if not resource:
            raise RuntimeError("未指定资源地址，且未扫描到任何 VISA 设备")
        self.resource = resource
        idn = self._connect_impl(resource, timeout_ms)
        return {"idn": idn, "resource": resource, "channel": self.channel}

    def _connect_impl(self, resource: str, timeout_ms: Optional[int] = None) -> str:
        with self._state_lock:
            self._connecting = True
        try:
            with self._op_lock:
                idn = self.sig.connect_visa(resource, timeout_ms or self.timeout_ms)
            self._last_error = ""
            return idn
        except Exception as e:
            self._last_error = str(e)
            raise
        finally:
            with self._state_lock:
                self._connecting = False

    def _cmd_disconnect(self, args: Dict[str, Any]) -> Dict[str, Any]:
        with self._op_lock:
            self.sig.disconnect()
        return {"connected": False}

    def _cmd_apply(self, args: Dict[str, Any]) -> Dict[str, Any]:
        freq_hz = args.get("freq_hz", None)
        vpp = args.get("vpp", None)
        waveform = args.get("waveform", None)
        offset_v = args.get("offset_v", None)
        output_on = args.get("output_on", True)
        with self._op_lock:
            if not self.sig.is_connected:
                raise RuntimeError("信号源未连接")
            self.sig.apply(
                freq_hz=None if freq_hz is None else float(freq_hz),
                vpp=None if vpp is None else float(vpp),
                waveform="SIN" if waveform is None else str(waveform),
                offset_v=None if offset_v is None else float(offset_v),
                output_on=None if output_on is None else bool(output_on),
            )
        applied = {
            k: v for k, v in {
                "freq_hz": freq_hz, "vpp": vpp, "waveform": waveform,
                "offset_v": offset_v, "output_on": output_on,
            }.items() if v is not None
        }
        self._last_applied.update(applied)
        return {"applied": applied, "channel": self.channel}

    def _cmd_set_frequency(self, args: Dict[str, Any]) -> Dict[str, Any]:
        hz = float(args["freq_hz"])
        with self._op_lock:
            self._require_connected()
            self.sig.set_frequency_hz(hz)
        self._last_applied["freq_hz"] = hz
        return {"freq_hz": hz}

    def _cmd_set_amplitude(self, args: Dict[str, Any]) -> Dict[str, Any]:
        vpp = float(args["vpp"])
        with self._op_lock:
            self._require_connected()
            self.sig.set_amplitude_vpp(vpp)
        self._last_applied["vpp"] = vpp
        return {"vpp": vpp}

    def _cmd_set_waveform(self, args: Dict[str, Any]) -> Dict[str, Any]:
        shape = str(args["waveform"])
        with self._op_lock:
            self._require_connected()
            self.sig.set_waveform(shape)
        self._last_applied["waveform"] = shape
        return {"waveform": shape}

    def _cmd_set_offset(self, args: Dict[str, Any]) -> Dict[str, Any]:
        off = float(args["offset_v"])
        with self._op_lock:
            self._require_connected()
            self.sig.set_offset_v(off)
        self._last_applied["offset_v"] = off
        return {"offset_v": off}

    def _cmd_set_output(self, args: Dict[str, Any]) -> Dict[str, Any]:
        on = bool(args["on"])
        with self._op_lock:
            self._require_connected()
            self.sig.set_output(on)
        self._last_applied["output_on"] = on
        return {"output_on": on}

    def _cmd_query(self, args: Dict[str, Any]) -> Dict[str, Any]:
        what = str(args.get("what") or "apply").strip().lower()
        with self._op_lock:
            self._require_connected()
            if what == "idn":
                return {"idn": self.sig.query_idn()}
            if what == "frequency":
                return {"freq_hz": self.sig.query_frequency_hz()}
            if what == "amplitude":
                return {"vpp": self.sig.query_amplitude_vpp()}
            if what == "offset":
                return {"offset_v": self.sig.query_offset_v()}
            if what == "output":
                return {"output_on": self.sig.query_output()}
            if what == "waveform":
                return {"waveform": self.sig.query_waveform()}
            if what == "apply":
                wave, f, a, o, p = self.sig.query_apply()
                return {
                    "waveform": wave, "freq_hz": f, "vpp": a,
                    "offset_v": o, "phase_deg": p,
                }
        raise ValueError(f"未知查询项: {what!r}")

    def _cmd_raw(self, args: Dict[str, Any]) -> Dict[str, Any]:
        write_cmd = args.get("write")
        query_cmd = args.get("query")
        out: Dict[str, Any] = {}
        with self._op_lock:
            self._require_connected()
            if write_cmd:
                self.sig.write_raw(str(write_cmd))
                out["written"] = str(write_cmd)
            if query_cmd:
                out["response"] = self.sig.query_raw(str(query_cmd))
        if not out:
            raise ValueError("raw 需要 'write' 或 'query' 之一")
        return out

    def _cmd_shutdown(self, args: Dict[str, Any]) -> Dict[str, Any]:
        threading.Thread(target=self.stop, name="instr-shutdown", daemon=True).start()
        return {"stopping": True}

    def _require_connected(self):
        if not self.sig.is_connected:
            raise RuntimeError("信号源未连接")

    # ────────────────────────── 自动连接/重连 ──────────────────────────
    def _reconnect_loop(self):
        if not SignalGenerator.pyvisa_available():
            log.warning(
                "未安装 pyvisa，后台自动连接已禁用（pip install pyvisa，或先装 NI-VISA 运行时）"
            )
            return
        log.info("自动连接/重连线程已启动（间隔 %.1fs）", self.reconnect_interval)
        while not self._stop.is_set():
            try:
                if not self.sig.is_connected:
                    self._auto_connect_once()
            except Exception as e:  # noqa: BLE001
                log.debug("自动连接轮询异常: %s", e)
            self._stop.wait(self.reconnect_interval)

    def _auto_connect_once(self):
        with self._state_lock:
            if self._connecting:
                return
        try:
            res = self._list_resources()
        except Exception as e:  # noqa: BLE001
            self._last_error = str(e)
            return
        pick = self.resource or self._pick_resource(res)
        if not pick:
            return
        try:
            idn = self._connect_impl(pick, self.timeout_ms)
            self.resource = pick
            log.info("已自动连接信号源: %s (%s)", idn, pick)
        except Exception as e:  # noqa: BLE001
            self._last_error = str(e)
            log.debug("自动连接失败: %s", e)


def discover_port(host: str = DEFAULT_HOST, port: int = DEFAULT_PORT) -> bool:
    """探测本地服务是否已在监听（供脚本判断服务是否已启动）。"""
    try:
        with socket.create_connection((host, port), timeout=0.5):
            return True
    except OSError:
        return False
