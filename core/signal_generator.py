"""兼容垫片：信号发生器驱动已迁移到 ``instrument.rigol``。

保留此前 ``from .signal_generator import SignalGenerator`` 的导入路径不变，
实际实现见 ``instrument/rigol.py``（无 Qt 依赖，可被后台服务/脚本复用）。
"""

from instrument.rigol import SignalGenerator  # noqa: F401

__all__ = ["SignalGenerator"]
