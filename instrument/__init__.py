"""instrument —— 无 Qt 依赖的仪器控制包（纯后台，可被任意项目 import）。

当前仅涵盖 RIGOL DG800 系列信号发生器（USB/USBTMC 或网口，经 VISA + SCPI）。

- ``instrument.rigol``   : ``SignalGenerator`` 仪器驱动（pyvisa/VISA + SCPI）
- ``instrument.service`` : 无窗口后台服务（TCP + JSON 行协议，本地接口）
- ``instrument.client``  : 线程安全的本地客户端，供上位机 / 其他程序调用

注意：本包**不得** import PyQt/其它 GUI 库，以保证“纯后台无窗口”。
"""

from .rigol import SignalGenerator  # noqa: F401

__all__ = ["SignalGenerator"]
__version__ = "1.0.0"
