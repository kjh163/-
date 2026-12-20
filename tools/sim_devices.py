#!/usr/bin/env python3
"""用假串口模拟下位机，验证上位机（不需要任何真实硬件）。

用法::

    python tools/sim_devices.py          # 打开上位机界面
    python tools/sim_devices.py --auto   # 无界面自动自测

运行后，串口列表里会出现三个模拟设备：

- ``SIM-CART``  小车 + 声压传感器（STM32）
- ``SIM-TEMP``  YH6 温控表（Modbus RTU）
- ``SIM-SIG``   AT 信号源（ASCII）

模拟内容
========
SIM-CART 按 0x02 帧（13 字节）以 10 Hz 上报「声压 + 时间 + 带符号距离」：

    AA 55 02 voice_L voice_H time_H time_L d0 d1 d2 d3 checksum 0D

- 收到 0x01 控制帧开始走，0x02/急停停，0x03/复位回零
- 声压按驻波余弦生成（默认 1.6 kHz / 30 ℃），空间周期为 λ/2
- 距离单位 0.01 cm，速度沿用老公式：cm/s = speed × 0.00857

SIM-TEMP 应答 Modbus 读 PV / 写 SV，PV 每被读一次就向 SV 靠近 1 ℃。
SIM-SIG  收到 ``AT...`` 指令回 ``OK``。
"""

import math
import os
import struct
import sys
import threading
import time
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent.parent / "app"
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

# 让 Qt 能找到平台插件（这个环境的 venv 需要显式指定）
try:
    import PyQt5

    _plugins = Path(PyQt5.__file__).parent / "Qt5" / "plugins" / "platforms"
    if _plugins.exists():
        os.environ.setdefault("QT_QPA_PLATFORM_PLUGIN_PATH", str(_plugins))
except Exception:
    pass

import serial  # noqa: E402

PORTS = ["SIM-CART", "SIM-TEMP", "SIM-SIG"]

# ───────────────────────── 假串口 ─────────────────────────


class _EmulatorBase:
    """模拟设备基类：持有一个已打开的 FakeSerial 句柄，往里塞数据。"""

    def __init__(self, name, baud):
        self.name = name
        self.baud = baud
        self._handle = None
        self._lock = threading.Lock()

    def attach(self, handle):
        with self._lock:
            self._handle = handle

    def detach(self, handle):
        with self._lock:
            if self._handle is handle:
                self._handle = None

    def send(self, data):
        with self._lock:
            handle = self._handle
        if handle is not None:
            handle.push(data)

    def on_write(self, data):  # 子类实现：收到上位机发来的字节
        raise NotImplementedError


class FakeSerial:
    """假装自己是 serial.Serial，把读写接到模拟设备上。"""

    def __init__(self, port=None, baudrate=9600, timeout=None,
                 write_timeout=None, **kwargs):
        self.port = port
        self.baudrate = int(baudrate or 0)
        self.timeout = timeout
        self.write_timeout = write_timeout
        self.is_open = True
        self._cond = threading.Condition()
        self._rx = bytearray()
        self._emu = _get_emulator(port)
        self._emu.attach(self)

    # ── 供模拟设备调用 ──
    def push(self, data):
        with self._cond:
            self._rx.extend(data)
            self._cond.notify_all()

    # ── pyserial 接口 ──
    @property
    def in_waiting(self):
        with self._cond:
            return len(self._rx)

    def read(self, size=1):
        size = int(size or 1)
        timeout = self.timeout
        with self._cond:
            if not timeout:  # timeout=0 非阻塞，和真串口一致
                data = bytes(self._rx[:size])
                del self._rx[:size]
                return data
            deadline = time.monotonic() + float(timeout)
            while len(self._rx) < size:
                remain = deadline - time.monotonic()
                if remain <= 0:
                    break
                self._cond.wait(remain)
            data = bytes(self._rx[:size])
            del self._rx[:size]
            return data

    def readable(self):
        return True

    def readline(self):
        timeout = self.timeout or 0
        deadline = time.monotonic() + float(timeout)
        with self._cond:
            while b"\n" not in self._rx:
                remain = deadline - time.monotonic()
                if remain <= 0:
                    break
                self._cond.wait(remain)
            if b"\n" in self._rx:
                idx = self._rx.index(b"\n") + 1
                data = bytes(self._rx[:idx])
                del self._rx[:idx]
                return data
            data = bytes(self._rx)
            self._rx.clear()
            return data

    def write(self, data):
        self._emu.on_write(bytes(data))
        return len(data)

    def flush(self):
        pass

    def reset_input_buffer(self):
        with self._cond:
            self._rx.clear()

    def reset_output_buffer(self):
        pass

    def close(self):
        if self.is_open:
            self.is_open = False
            self._emu.detach(self)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


# ───────────────────────── 小车 + 声压传感器 ─────────────────────────

UART_FRAME_LEN = 9


class CartEmulator(_EmulatorBase):
    """模拟 STM32：解析 9 字节控制帧，按 0x02 帧上报。"""

    def __init__(self, freq_hz=1600.0, temperature=30.0):
        super().__init__("SIM-CART", 115200)
        self.freq_hz = float(freq_hz)
        self.temperature = float(temperature)
        self.measuring = False
        self.speed = 0
        self.direction = 1
        self.pos = 0.0          # 当前电机位置，单位 0.01 cm
        self.ref = 0.0          # 本次测量起点
        self.start = 0.0        # 本轮开始时刻
        self.move_target = None # 0x04 相对移动的终点（0.01 cm）
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    # ── 收到上位机指令帧 ──
    def on_write(self, data):
        # 0x04：相对移动到目标（10 字节）
        if len(data) >= 10 and data[0] == 0xAA and data[1] == 0x55 and data[2] == 0x04:
            frame = data[:10]
            if frame[9] != 0x0D:
                return
            if ((sum(frame[:8]) + frame[9]) & 0xFF) != frame[8]:
                return
            delta = int.from_bytes(frame[3:7], "little", signed=True)
            speed = frame[7]
            if delta == 0 or speed == 0:
                return
            self.start = time.monotonic()
            self.ref = self.pos
            self.measuring = True
            self.move_target = self.pos + delta
            self.direction = 1 if delta > 0 else 0
            self.speed = speed
            return

        if len(data) < UART_FRAME_LEN:
            return
        frame = data[:UART_FRAME_LEN]
        if frame[0] != 0xAA or frame[1] != 0x55 or frame[8] != 0x0D:
            return
        if ((sum(frame[:7]) + frame[8]) & 0xFF) != frame[7]:
            return
        ctrl, direction, speed, estop, reset = frame[2:7]
        now = time.monotonic()
        self.move_target = None
        if ctrl == 0x03 or reset == 1:
            # 复位：停、位置回零
            self.measuring = False
            self.pos = 0.0
        elif ctrl == 0x02 or estop == 1:
            self.measuring = False
        elif ctrl == 0x01:
            if not self.measuring:
                self.start = now
                self.ref = self.pos
                self.measuring = True
            self.direction = direction
            self.speed = speed

    # ── 生成 0x02 帧 ──
    def _make_frame(self):
        elapsed = time.monotonic() - self.start
        time_01s = min(65535, int(elapsed * 100))
        distance = int(round(self.pos - self.ref))

        x_cm = self.pos / 100.0
        v_sound = 331.3 + 0.606 * self.temperature      # m/s
        wavelength_cm = v_sound * 100.0 / self.freq_hz  # cm
        if wavelength_cm > 0:
            # 驻波声压幅度以 λ/2 为空间周期：相邻同相点（峰-峰/谷-谷）间隔 λ/2，
            # 相邻峰谷间隔 λ/4。参考真实数据：1.5 kHz 时相邻极小值约 12 cm。
            db = 83.0 + 13.0 * math.cos(4 * math.pi * x_cm / wavelength_cm)
        else:
            db = 83.0
        voice_01db = max(0, min(65535, int(round(db * 100))))

        body = (bytes([0xAA, 0x55, 0x02])
                + struct.pack("<H", voice_01db)
                + struct.pack(">H", time_01s)
                + struct.pack("<i", distance))
        checksum = (sum(body) + 0x0D) & 0xFF
        return body + bytes([checksum, 0x0D])

    def _run(self):
        next_tick = time.monotonic() + 0.1
        last = time.monotonic()
        while not self._stop.wait(0.005):
            now = time.monotonic()
            if self.measuring:
                dt = now - last
                # 老公式：cm/s = speed × 0.00857 → 0.01cm/s = speed × 0.857
                sign = 1 if self.direction == 1 else -1
                self.pos += sign * self.speed * 0.857 * dt
                if self.move_target is not None:
                    reached = ((self.pos >= self.move_target) if self.direction == 1
                               else (self.pos <= self.move_target))
                    if reached:
                        self.pos = self.move_target
                        self.measuring = False       # 到位停止
                        self.move_target = None
                        self.send(self._make_frame())  # 最后一帧（位置=目标）
            last = now
            if now >= next_tick:
                next_tick += 0.1
                if self.measuring:
                    self.send(self._make_frame())


# ───────────────────────── 温控表（YH6 / Modbus） ─────────────────────────


def _crc16(data):
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ (0xA001 if crc & 1 else 0)
    return crc


def _with_crc(data):
    return bytes(data) + _crc16(data).to_bytes(2, "little")


class TempEmulator(_EmulatorBase):
    """模拟 YH6 温控表：支持 03 读 PV / 06 写 SV。"""

    def __init__(self):
        super().__init__("SIM-TEMP", 19200)
        self.pv = 25
        self.sv = 25

    def on_write(self, data):
        if len(data) < 8 or data[0] != 1:
            return
        if _with_crc(data[:6]) != data[:8]:
            return
        function = data[1]
        if function == 0x03:
            # 每读一次，PV 向 SV 靠近 1℃
            if self.pv < self.sv:
                self.pv += 1
            elif self.pv > self.sv:
                self.pv -= 1
            reply = bytes([0x01, 0x03, 0x02,
                           (self.pv >> 8) & 0xFF, self.pv & 0xFF])
            self.send(_with_crc(reply))
        elif function == 0x06:
            reg = (data[2] << 8) | data[3]
            value = (data[4] << 8) | data[5]
            if reg == 0x0002:
                self.sv = value
            self.send(data[:8])  # 原样回显


# ───────────────────────── 信号源（AT） ─────────────────────────


class SignalEmulator(_EmulatorBase):
    """模拟 AT 信号源：收到 AT... 指令回 OK。"""

    def __init__(self):
        super().__init__("SIM-SIG", 9600)

    def on_write(self, data):
        if data.strip().upper().startswith(b"AT"):
            if data.startswith(b"AT+FRE+"):
                _get_emulator("SIM-CART").freq_hz = float(data.strip()[7:])
            self.send(b"OK\r\n")


# ───────────────────────── 注册与打补丁 ─────────────────────────

_emulators = {}
_emulator_lock = threading.Lock()


def _get_emulator(port):
    with _emulator_lock:
        if port not in _emulators:
            if port == "SIM-CART":
                _emulators[port] = CartEmulator()
            elif port == "SIM-TEMP":
                _emulators[port] = TempEmulator()
            elif port == "SIM-SIG":
                _emulators[port] = SignalEmulator()
            else:
                raise OSError(f"未知的模拟串口: {port}")
        return _emulators[port]


def install():
    """把 serial.Serial 和 SerialProtocol.list_ports 换成模拟的。"""
    from core.serial_protocol import SerialProtocol

    serial.Serial = FakeSerial
    SerialProtocol.list_ports = staticmethod(lambda: list(PORTS))


# ───────────────────────── 自动自测 ─────────────────────────


def _wait(condition, timeout, what):
    from PyQt5.QtTest import QTest

    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > deadline:
            raise AssertionError(f"等待超时: {what}")
        QTest.qWait(20)


def run_auto():
    """无界面自动测试：把主要按钮流程跑一遍并打印 PASS/FAIL。"""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PyQt5.QtWidgets import QApplication

    install()

    app = QApplication.instance() or QApplication([])
    from core.main_window import PreviewWindow

    window = PreviewWindow()
    window.setWindowTitle("【模拟设备】" + window.windowTitle())
    window.show()
    from PyQt5.QtTest import QTest

    QTest.qWait(100)
    window._auto_refresh_ports()   # 让端口列表填上模拟串口
    results = []

    def check(name, ok, detail=""):
        results.append(ok)
        print(("PASS  " if ok else "FAIL  ") + name + (f"   {detail}" if detail else ""))

    # 1. 连接小车
    combo, button, _ = window._device_rows["cart"]
    combo.setCurrentText("SIM-CART")
    button.click()
    _wait(lambda: window.serial_protocol.is_connected, 3, "小车串口打开")
    check("小车串口连接", window.serial_protocol.is_connected)

    # 2. 开始测量
    window.speed_input.setValue(200)
    window._dir_value = 1
    window._update_dir_btn()
    window._start_measurement()
    _wait(lambda: len(window.distance_data) >= 5, 5, "收到第一帧 0x02")
    check("开始测量并收到 0x02 数据", len(window.distance_data) >= 5,
          f"已收 {len(window.distance_data)} 点")
    check("小车状态变为已连接", window._cart_confirmed)

    n0 = len(window.distance_data)
    d_a = window.distance_data[-1]
    _wait(lambda: len(window.distance_data) >= n0 + 5, 5, "继续收数据")
    d_b = window.distance_data[-1]
    check("距离随前进增大", d_b > d_a, f"{d_a:.2f} -> {d_b:.2f} cm")

    # 3. 切换方向
    window._toggle_direction()
    n1 = len(window.distance_data)
    _wait(lambda: len(window.distance_data) >= n1 + 5, 5, "换向后继续收数据")
    d_c = window.distance_data[-1]
    check("切换方向后距离减小", d_c < d_b, f"{d_b:.2f} -> {d_c:.2f} cm")
    window._toggle_direction()

    # 4. 停止测量
    window._stop_measurement()
    n_after_stop = len(window.distance_data)
    from PyQt5.QtTest import QTest
    QTest.qWait(600)
    check("停止后不再收到数据", len(window.distance_data) == n_after_stop)

    # 5. 复位
    window._send_reset()
    QTest.qWait(300)
    check("模拟小车复位", _get_emulator("SIM-CART").pos == 0)

    # 6. 温控表
    combo, button, status = window._device_rows["temp"]
    combo.setCurrentText("SIM-TEMP")
    button.click()
    _wait(lambda: "已连接" in status.text(), 5, "温控表连接")
    check("温控表连接成功并读回 PV", window.temp_current_input.text().isdigit(),
          f"PV={window.temp_current_input.text()}")
    window.temp_input.setValue(27)
    window.temp_apply_btn.click()
    QTest.qWait(300)
    _wait(lambda: window.temp_current_input.text() == "27", 10, "温控表升到 27℃")
    check("温控表下发 SV=27 并读到 PV=27", window.temp_current_input.text() == "27")

    # 7. 信号源
    combo, button, status = window._device_rows["sig"]
    combo.setCurrentText("SIM-SIG")
    button.click()
    _wait(lambda: "已连接" in status.text(), 5, "信号源连接")
    check("信号源连接成功", "已连接" in status.text())
    window.sig_freq_input.setValue(2.0)
    window.sig_apply_btn.click()
    QTest.qWait(500)
    check("信号源下发频率", _get_emulator("SIM-CART").freq_hz == 2000.0)

    # 8. 拟合：把模拟频率切到 2.5 kHz，重新采一段再拟合
    cart = _get_emulator("SIM-CART")
    window.sig_freq_input.setValue(2.5)
    window.sig_apply_btn.click()
    _wait(lambda: cart.freq_hz == 2500.0, 3, "切换到 2.5 kHz")
    window.speed_input.setValue(255)
    window._start_measurement()
    t0 = time.monotonic()
    while time.monotonic() - t0 < 15:
        QTest.qWait(100)
    window._stop_measurement()
    n_fit = len(window.distance_data)
    window._fit_waveform()
    t0 = time.monotonic()
    while window.fit_result is None and time.monotonic() - t0 < 60:
        QTest.qWait(200)
    wavelength = (window.fit_result or {}).get("wavelength", 0) or 0
    check("拟合完成（2.5 kHz 波长≈13.98 cm）", abs(wavelength - 13.98) < 1.0,
          f"{n_fit} 点, 波长={wavelength:.2f} cm")

    # 9. 移动到目标位置（不开始测量、不记录数据）
    window._sync_position(0.0)
    window._refresh_cached_config()
    window.speed_input.setValue(255)
    n_before_move = len(window.distance_data)
    window.target_pos_input.setValue(120.0)   # 起点 60 + 60 mm 位移
    window.move_to_btn.click()
    t0 = time.monotonic()
    while window._positioning and time.monotonic() - t0 < 15:
        QTest.qWait(50)
    current_mm = window._display_mm()
    check("移动到目标 120 mm", (not window._positioning) and abs(current_mm - 120.0) <= 5.0,
          f"当前 {current_mm:.1f} mm")
    check("到达后起点更新为当前位置",
          window.init_read_input.text() == f"{current_mm:.1f}",
          f"起点={window.init_read_input.text()} mm")
    check("移动过程不记录测量数据", len(window.distance_data) == n_before_move)

    window._stop_measurement()
    window.close()

    success = all(results)
    print(f"\n{'全部通过' if success else '存在失败项'}：{sum(results)}/{len(results)}")
    return 0 if success else 1


# ───────────────────────── 入口 ─────────────────────────


def main():
    if "--auto" in sys.argv:
        return run_auto()

    from PyQt5.QtWidgets import QApplication
    from PyQt5.QtGui import QFont

    install()
    app = QApplication(sys.argv)
    app.setFont(QFont("Microsoft YaHei", 11))

    from core.main_window import PreviewWindow

    window = PreviewWindow()
    window.setWindowTitle("【模拟设备】" + window.windowTitle())
    window.show()
    print("模拟设备已就绪：SIM-CART / SIM-TEMP / SIM-SIG", flush=True)
    print("在左侧「设备」里选择对应串口并点连接即可。", flush=True)
    return app.exec_()


if __name__ == "__main__":
    raise SystemExit(main())
