"""程序内启动/复用后台信号源服务（**无控制台窗口**）。

两种用法，按需选：

1. ``ensure_service()`` —— 若本地服务未在监听，则以**无窗口**方式
   （``pythonw.exe`` + ``DETACHED_PROCESS``）拉起 ``python -m instrument`` 子进程，
   再返回可用客户端；已在运行则直接复用。适合“上位机/任何程序需要信号源能力”。

2. ``start_threaded_service()`` —— 不拉子进程，直接在当前进程的后台线程里
   跑服务的 TCP 监听，连子进程/控制台都不需要。适合把本包嵌进你自己的程序。

示例::

    from instrument.launcher import ensure_service
    sg = ensure_service()                 # 无窗口后台服务 + 客户端
    sg.apply(freq_hz=2000, vpp=10.0)      # 波形/频率/幅值……
    # sg.shutdown()                       # 需要时停掉后台服务

    # 或者：完全在进程内，无任何子进程/控制台
    from instrument.launcher import start_threaded_service
    from instrument.client import SignalServiceClient
    start_threaded_service()
    SignalServiceClient().apply(freq_hz=2000, vpp=10.0)
"""

import os
import subprocess
import sys
import tempfile
import threading
import time

from .client import SignalServiceClient
from .service import DEFAULT_HOST, DEFAULT_PORT, SignalService, discover_port

# Windows 进程创建标志
_DETACHED_PROCESS = 0x00000008
_CREATE_NEW_PROCESS_GROUP = 0x00000200
_CREATE_NO_WINDOW = 0x08000000

_DEFAULT_LOG = os.path.join(tempfile.gettempdir(), "instrument_service.log")


def _project_root() -> str:
    """instrument 包的上级目录（项目根），用于让子进程能 import instrument。"""
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _pythonw(executable: str = None):
    """找与当前解释器同目录的 pythonw.exe（无控制台版）；找不到返回 None。"""
    exe = executable or sys.executable
    folder = os.path.dirname(exe)
    for name in ("pythonw.exe", "pythonw"):
        p = os.path.join(folder, name)
        if os.path.isfile(p):
            return p
    return None


def is_service_running(host: str = DEFAULT_HOST, port: int = DEFAULT_PORT) -> bool:
    """探测本地服务是否已在监听。"""
    return discover_port(host, port)


def start_service_process(
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    resource: str = "",
    channel: int = 1,
    log_file: str = None,
    no_console: bool = True,
    wait: float = 15.0,
    extra_args=(),
):
    """以无窗口方式拉起后台服务子进程；已在监听则返回 ``None``。

    返回 ``subprocess.Popen``（已 detach，进程会常驻，与调用方生命周期无关）。
    就绪超时抛 ``RuntimeError``。
    """
    if is_service_running(host, port):
        return None

    log_file = log_file or _DEFAULT_LOG
    args = [
        "-m", "instrument",
        "--host", str(host),
        "--port", str(port),
        "--channel", str(channel),
        "--log-file", log_file,
    ]
    if resource:
        args += ["--resource", resource]
    args += list(extra_args)

    root = _project_root()
    env = dict(os.environ)
    env["PYTHONPATH"] = root + os.pathsep + env.get("PYTHONPATH", "")

    pythonw = _pythonw() if no_console else None
    if pythonw:
        exe = pythonw
        creationflags = _DETACHED_PROCESS | _CREATE_NEW_PROCESS_GROUP
    else:
        # 没有 pythonw 时退而求其次：python.exe + CREATE_NO_WINDOW 也不显示控制台
        exe = sys.executable
        creationflags = _DETACHED_PROCESS | _CREATE_NEW_PROCESS_GROUP | _CREATE_NO_WINDOW
    if os.name != "nt":
        creationflags = 0

    proc = subprocess.Popen(
        [exe] + args,
        cwd=root,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
        creationflags=creationflags,
    )

    deadline = time.time() + max(wait, 0.1)
    while time.time() < deadline:
        if is_service_running(host, port):
            return proc
        if proc.poll() is not None:
            raise RuntimeError(
                f"后台服务进程已退出（code={proc.returncode}），见日志: {log_file}"
            )
        time.sleep(0.2)
    raise RuntimeError(f"后台服务未在 {wait:.0f}s 内就绪，见日志: {log_file}")


def ensure_service(host: str = DEFAULT_HOST, port: int = DEFAULT_PORT, **kw) -> SignalServiceClient:
    """确保本地后台服务在运行（无窗口），返回客户端。"""
    start_service_process(host=host, port=port, **kw)
    return SignalServiceClient(host=host, port=port)


# ───────────── 进程内模式（无子进程、无控制台） ─────────────

_threaded_lock = threading.Lock()
_threaded_service: SignalService = None


def start_threaded_service(host: str = DEFAULT_HOST, port: int = DEFAULT_PORT, **kw) -> SignalService:
    """在当前进程的后台线程里启动服务；返回 ``SignalService``（幂等）。

    不会配置全局日志、不拉起子进程。
    """
    global _threaded_service
    with _threaded_lock:
        svc = _threaded_service
        if svc is not None and not svc._stop.is_set():
            return svc
        svc = SignalService(host=host, port=port, **kw)
        svc.start()  # 非阻塞：内部起 serve_forever / 重连线程
        _threaded_service = svc
        return svc


def stop_threaded_service():
    """停止进程内启动的服务（若有）。"""
    global _threaded_service
    with _threaded_lock:
        if _threaded_service is not None:
            _threaded_service.stop()
            _threaded_service = None
