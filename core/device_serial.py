"""YH6 温控表和 AT 信号源。每个串口由单独的工作线程打开、轮询和关闭。"""

from queue import Empty, Queue

import serial
from PyQt5.QtCore import QThread, pyqtSignal


def _with_crc(data):
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ (0xA001 if crc & 1 else 0)
    return data + crc.to_bytes(2, 'little')


def _temperature(port, target=None):
    # YH6 从站 1，现场仪表分辨率 1 ℃。PV 为 0000H，SV 为 0002H。
    port.reset_input_buffer()
    if target is not None:
        if not 0 <= target <= 100 or target != int(target):
            raise ValueError("温控表仅支持 0 到 100 之间的整数温度")
        request = _with_crc(b'\x01\x06\x00\x02' + int(target).to_bytes(2, 'big'))
        port.write(request)
        if port.read(8) != request:
            raise OSError("温控表未确认目标温度，请核对仪表")
    port.write(_with_crc(b'\x01\x03\x00\x00\x00\x01'))
    reply = port.read(7)
    if len(reply) != 7 or reply[:3] != b'\x01\x03\x02' or _with_crc(reply[:5]) != reply:
        raise OSError("温度应答无效，请检查端口、接线及仪表地址")
    return int.from_bytes(reply[3:5], 'big', signed=True)


def _signal(port, frequency=None):
    command = "AT"
    if frequency is not None:
        if not 0 < frequency * 1000 <= 65535.5:
            raise ValueError("频率超出信号源范围")
        command = f"AT+FRE+{frequency * 1000:.1f}"
    port.reset_input_buffer()
    port.write((command + "\r\n").encode("ascii"))
    if port.readline().strip().upper() != b"OK":
        raise OSError("信号源未回复 OK，请检查端口和设备")


class DeviceLink(QThread):
    received = pyqtSignal(object, object)  # 实测值、本次下发的设定值（轮询时为空）

    def __init__(self, device, port, parent):
        super().__init__(parent)
        self.device = device
        self.port = port
        self.pending = Queue()
        self.is_connected = False
        self.error = ""

    def stop(self):
        self.requestInterruption()
        self.pending.put(None)

    def run(self):
        baud, exchange = (19200, _temperature) if self.device == 'temp' else (9600, _signal)
        try:
            with serial.Serial(self.port, baud, timeout=0.6, write_timeout=0.6) as port:
                target = None
                while not self.isInterruptionRequested():
                    result = exchange(port, target)
                    self.received.emit(result, target)
                    try:
                        target = self.pending.get(timeout=2)
                    except Empty:
                        target = None
        except (OSError, ValueError) as error:
            self.error = str(error)
