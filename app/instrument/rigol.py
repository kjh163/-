"""RIGOL（普源）DG800 系列信号发生器驱动（pyvisa / VISA + SCPI）。

用于直接设置信号源的**波形 / 频率 / 幅值 / 偏移 / 输出**，替代 RIGOL Ultra Sigma
的相应功能。走 USB(USBTMC) 或网口，均通过 VISA 打开：

    USB0::0x1AB1::0x0641::DG1ZA000000000::INSTR   # USB(USBTMC)，需 NI-VISA 或 pyvisa-py
    TCPIP0::192.168.1.100::INSTR                  # 网口(VXI-11)

SCPI 命令依据《DG800 编程手册》（RIGOL，通道 ch ∈ {1,2}）：

    *IDN?                                          查询型号
    [:SOURce{ch}]:FUNCtion[:SHAPe] <name>          设波形（SINusoid|SQUare|RAMP|...）
    [:SOURce{ch}]:FREQuency <Hz>                   设频率（1uHz~35MHz）
    [:SOURce{ch}]:VOLTage:UNIT {VPP|VRMS|DBM}      幅值单位
    [:SOURce{ch}]:VOLTage <Vpp>                    设幅值
    [:SOURce{ch}]:VOLTage:OFFSet <V>               设直流偏移
    :OUTPut{ch}[:STATe] {ON|1|OFF|0}               输出开关
    [:SOURce{ch}]:APPLy:SINusoid <f>[,<a>[,<o>[,<p>]]]  一次性下发正弦波
    [:SOURce{ch}]:APPLy?                           查询波形/频率/幅值/偏移/相位

本模块**不依赖 Qt**，可被后台服务、脚本或其它项目直接 import。
"""

import os
import threading
from typing import List, Optional, Tuple

# `:FUNCtion` 可接受的波形名（DG800 手册；带或不带缩写后缀均可）
WAVEFORM_ALIASES = {
    "SIN": "SINusoid",
    "SINE": "SINusoid",
    "SINUSOID": "SINusoid",
    "SQU": "SQUare",
    "SQUARE": "SQUare",
    "RAMP": "RAMP",
    "PULSE": "PULSe",
    "PULS": "PULSe",
    "NOISE": "NOISe",
    "NOIS": "NOISe",
    "DC": "DC",
    "USER": "USER",
    "ARB": "USER",
    "HARM": "HARMonic",
    "HARMONIC": "HARMonic",
}


def normalize_waveform(shape: str) -> str:
    """把常用缩写规范成 DG800 手册里的波形名。未知名称原样返回。"""
    s = (shape or "").strip()
    return WAVEFORM_ALIASES.get(s.upper(), s)


def candidate_visa_libraries():
    """按优先级返回候选 VISA 库 ``(label, arg)``。

    ``arg`` 直接传给 ``pyvisa.ResourceManager(arg)``；``None`` 表示让 pyvisa 自动探测。
    顺序：显式 PYVISA_LIBRARY → System32\\nivisa64.dll（NI-VISA 本体）→ 默认探测 → pyvisa-py。

    之所以显式指定 NI-VISA：部分机器上 ``System32\\visa64.dll`` 是残缺的 IVI 路由器
    （依赖 ``visaUtilities.dll``/``visaConfMgr.dll`` 缺失而加载失败），而真正可用的是
    同目录下的 ``nivisa64.dll``。
    """
    cands = []
    env = (os.environ.get("PYVISA_LIBRARY") or "").strip()
    if env:
        cands.append(("PYVISA_LIBRARY", env))
    sysroot = os.environ.get("SystemRoot", r"C:\Windows")
    ni64 = os.path.join(sysroot, "System32", "nivisa64.dll")
    if os.path.exists(ni64):
        cands.append(("NI-VISA", ni64))
    cands.append(("默认", None))
    cands.append(("pyvisa-py", "@py"))
    return cands


def open_resource_manager():
    """尝试各候选 VISA 库，返回 ``(ResourceManager, label)``。"""
    import pyvisa

    last_err = None
    for label, arg in candidate_visa_libraries():
        try:
            rm = pyvisa.ResourceManager(arg) if arg is not None else pyvisa.ResourceManager()
            return rm, label
        except Exception as e:  # noqa: BLE001
            last_err = e
    raise RuntimeError(f"未找到可用的 VISA 后端: {last_err}")


class SignalGenerator:
    """RIGOL DG800 系列信号发生器控制器（pyvisa / VISA）。

    所有涉及仪器的读写都用可重入锁（``RLock``）串行化，因此可被多线程
    （如本地服务：一个客户端线程 + 一个自动重连线程）安全共享。
    """

    def __init__(self, channel: int = 1):
        self.channel = 1 if int(channel) <= 1 else 2
        self._lock = threading.RLock()
        self._inst = None            # pyvisa Resource
        self._rm = None              # pyvisa ResourceManager
        self._idn = ""
        self._resource = ""          # 当前资源地址

    # ─── 状态 ───
    @property
    def is_connected(self) -> bool:
        return self._inst is not None

    @property
    def idn(self) -> str:
        return self._idn

    @property
    def resource(self) -> str:
        return self._resource

    # ─── VISA 探测（静态，便于 UI/服务扫描） ───
    @staticmethod
    def pyvisa_available() -> bool:
        try:
            import pyvisa  # noqa: F401
            return True
        except Exception:
            return False

    @staticmethod
    def list_visa_resources() -> List[str]:
        """列出所有可见的 VISA 资源字符串（需 pyvisa + 某个 VISA 后端）。"""
        try:
            import pyvisa
        except Exception as e:
            raise RuntimeError(
                "未安装 pyvisa，请先 pip install pyvisa（或 pyvisa-py）"
            ) from e

        rm, _label = open_resource_manager()
        try:
            return list(rm.list_resources())
        finally:
            try:
                rm.close()
            except Exception:
                pass

    # ─── 连接 ───
    def connect_visa(self, resource: str, timeout_ms: int = 3000) -> str:
        """通过 VISA 打开仪器，返回 *IDN? 结果。"""
        resource = (resource or "").strip()
        if not resource:
            raise ValueError("VISA 资源地址为空")
        try:
            import pyvisa
        except Exception as e:
            raise RuntimeError("未安装 pyvisa 库，请先 pip install pyvisa pyvisa-py") from e

        with self._lock:
            self.disconnect()

            last_err = None
            for _label, arg in candidate_visa_libraries():
                try:
                    rm = pyvisa.ResourceManager(arg) if arg is not None else pyvisa.ResourceManager()
                    inst = rm.open_resource(resource)
                    inst.timeout = timeout_ms
                    inst.write_termination = "\n"
                    inst.read_termination = "\n"
                    idn = str(inst.query("*IDN?")).strip()
                    self._inst = inst
                    self._rm = rm
                    self._idn = idn
                    self._resource = resource
                    return idn
                except Exception as e:
                    last_err = e
            raise RuntimeError(f"VISA 打开失败: {last_err}")

    def disconnect(self):
        """断开连接。"""
        with self._lock:
            if self._inst is not None:
                try:
                    self._inst.close()
                except Exception:
                    pass
            self._inst = None
            self._rm = None
            self._idn = ""
            self._resource = ""

    # ─── 底层读写 ───
    def _write(self, cmd: str):
        with self._lock:
            if self._inst is None:
                raise RuntimeError("信号源未连接")
            self._inst.write(cmd)

    def _query(self, cmd: str) -> str:
        with self._lock:
            if self._inst is None:
                raise RuntimeError("信号源未连接")
            return str(self._inst.query(cmd)).strip()

    def write_raw(self, cmd: str):
        """直接下发一条原始 SCPI（高级用法）。"""
        self._write((cmd or "").strip())

    def query_raw(self, cmd: str) -> str:
        """直接查询一条原始 SCPI（高级用法）。"""
        return self._query((cmd or "").strip())

    # ─── SCPI 命令（RIGOL DG800 系列） ───
    def _src(self) -> str:
        return f":SOURce{self.channel}"

    def set_waveform(self, shape: str = "SIN"):
        """波形：SINusoid / SQUare / RAMP / PULSe / NOISe / DC / USER ..."""
        self._write(f"{self._src()}:FUNCtion {normalize_waveform(shape)}")

    def set_frequency_hz(self, freq_hz: float):
        """设置频率（Hz）。"""
        self._write(f"{self._src()}:FREQuency {float(freq_hz):.6g}")

    def set_amplitude_vpp(self, vpp: float):
        """设置幅值（Vpp）。"""
        self._write(f"{self._src()}:VOLTage:UNIT VPP")
        self._write(f"{self._src()}:VOLTage {float(vpp):.6g}")

    def set_offset_v(self, offset_v: float):
        """设置直流偏置（V）。"""
        self._write(f"{self._src()}:VOLTage:OFFSet {float(offset_v):.6g}")

    def set_output(self, on: bool):
        """输出开关。"""
        self._write(f":OUTPut{self.channel} {'ON' if on else 'OFF'}")

    def apply(self, freq_hz: float = None, vpp: float = None, waveform: str = "SIN",
              offset_v: float = None, output_on: bool = True):
        """一次性下发：波形 + 频率 + 幅值 (+ 偏移) (+ 输出开)。

        任一命令失败会抛出异常，由调用方捕获提示。只下发传入的参数。
        """
        with self._lock:
            if waveform is not None:
                self.set_waveform(waveform)
            if freq_hz is not None:
                self.set_frequency_hz(freq_hz)
            if vpp is not None:
                self.set_amplitude_vpp(vpp)
            if offset_v is not None:
                self.set_offset_v(offset_v)
            if output_on is not None:
                self.set_output(output_on)

    # ─── 查询（可选验证） ───
    def query_idn(self) -> str:
        """重新查询 *IDN?。"""
        return self._query("*IDN?")

    def query_frequency_hz(self) -> float:
        return float(self._query(f"{self._src()}:FREQuency?"))

    def query_amplitude_vpp(self) -> float:
        return float(self._query(f"{self._src()}:VOLTage?"))

    def query_offset_v(self) -> float:
        return float(self._query(f"{self._src()}:VOLTage:OFFSet?"))

    def query_output(self) -> bool:
        return self._query(f":OUTPut{self.channel}?").strip().upper() in ("1", "ON")

    def query_waveform(self) -> str:
        return self._query(f"{self._src()}:FUNCtion?")

    def query_apply(self) -> Tuple[str, Optional[float], Optional[float], Optional[float], Optional[float]]:
        """查询 ``:APPLy?``，返回 (波形, 频率Hz, 幅值Vpp, 偏移V, 相位°)。

        返回形如 ``"SIN,1.000000E+03,2.000000E+00,3.000000E+00,4.000000E+00"``。
        DEF / 非数值项以 ``None`` 表示。
        """
        raw = self._query(f"{self._src()}:APPLy?").strip().strip('"')

        def _f(x: str) -> Optional[float]:
            try:
                return float(x)
            except Exception:
                return None

        parts = [p.strip() for p in raw.split(",")]
        while len(parts) < 5:
            parts.append("DEF")
        wave, f, a, o, p = parts[:5]
        return wave, _f(f), _f(a), _f(o), _f(p)
