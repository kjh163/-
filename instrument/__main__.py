"""无窗口启动后台信号源服务：``python -m instrument``。

示例::

    python -m instrument                      # 默认 127.0.0.1:52700，自动扫描并连接
    python -m instrument --port 53000 -v
    python -m instrument --resource USB0::0x1AB1::0x0641::...::INSTR
    python -m instrument --no-auto            # 只起服务，不自动连接（用命令连）

退出：Ctrl+C，或给服务发一条 ``{"cmd":"shutdown"}``。
"""

import argparse
import logging
import sys

from .service import DEFAULT_HOST, DEFAULT_PORT, SignalService


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="python -m instrument",
        description="RIGOL DG800 信号源后台服务（无窗口，TCP + JSON 行协议）",
    )
    p.add_argument("--host", default=DEFAULT_HOST, help="监听地址（默认 127.0.0.1）")
    p.add_argument("--port", type=int, default=DEFAULT_PORT, help="监听端口（默认 52700）")
    p.add_argument("--channel", type=int, default=1, choices=(1, 2), help="输出通道 CH1/CH2")
    p.add_argument("--resource", default="", help="VISA 资源地址；留空则自动扫描选择")
    p.add_argument(
        "--no-auto", action="store_true",
        help="不自动连接/重连（仅起服务，之后用 connect 命令连接）",
    )
    p.add_argument(
        "--reconnect-interval", type=float, default=5.0,
        help="自动重连轮询间隔秒数（默认 5）",
    )
    p.add_argument("--timeout-ms", type=int, default=3000, help="VISA 读写超时毫秒（默认 3000）")
    p.add_argument("--log-file", default="", help="额外把日志写入该文件")
    p.add_argument("-v", "--verbose", action="store_true", help="打印调试日志")
    p.add_argument("-q", "--quiet", action="store_true", help="只打印警告及以上")
    return p


def setup_logging(verbose: bool, quiet: bool, log_file: str) -> None:
    level = logging.DEBUG if verbose else (logging.WARNING if quiet else logging.INFO)
    handlers = []
    # pythonw.exe 下没有控制台，sys.stderr 为 None —— 此时不能加 StreamHandler
    if sys.stderr is not None:
        handlers.append(logging.StreamHandler(sys.stderr))
    if log_file:
        handlers.append(logging.FileHandler(log_file, encoding="utf-8"))
    if not handlers:
        # 无控制台且未指定日志：兜底写临时文件，避免日志丢失/报错
        import os
        import tempfile

        fallback = os.path.join(tempfile.gettempdir(), "instrument_service.log")
        handlers.append(logging.FileHandler(fallback, encoding="utf-8"))
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
        datefmt="%H:%M:%S",
        handlers=handlers,
        force=True,
    )


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    setup_logging(args.verbose, args.quiet, args.log_file)

    svc = SignalService(
        host=args.host,
        port=args.port,
        channel=args.channel,
        resource=args.resource,
        auto_connect=not args.no_auto,
        reconnect_interval=args.reconnect_interval,
        timeout_ms=args.timeout_ms,
    )
    try:
        svc.start(block=True)
    except KeyboardInterrupt:
        svc.stop()
    except OSError as e:
        logging.getLogger("instrument").error("启动失败（端口被占用？）: %s", e)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
