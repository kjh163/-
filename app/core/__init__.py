"""登录和工具模块无需预先加载测量窗口及其依赖。"""

__all__ = ["PreviewWindow", "main", "FittingThread", "SerialProtocol"]


def __getattr__(name):
    if name in ("PreviewWindow", "main"):
        from . import main_window
        return getattr(main_window, name)
    if name == "FittingThread":
        from .fitting_thread import FittingThread
        return FittingThread
    if name == "SerialProtocol":
        from .serial_protocol import SerialProtocol
        return SerialProtocol
    raise AttributeError(name)
