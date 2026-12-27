"""
串口二进制通信协议模块
严格按照用户提供的字节定义实现
"""

import serial
import serial.tools.list_ports
import threading
import time
from queue import Empty, Queue
from typing import Optional, Callable, Tuple


class SerialProtocol:
    """串口通信协议类"""

    # 帧头和帧尾定义
    FRAME_HEADER = bytes([0xAA, 0x55])
    FRAME_TAIL = 0x0D

    # 发送帧长度
    TX_FRAME_LENGTH = 9  # [0xAA, 0x55, ctrl, dir, speed, estop, reset, checksum, 0x0D]

    # 接收帧长度（9字节）
    # [0xAA, 0x55, 0x01, voice_L, voice_H, time_H, time_L, checksum, 0x0D]
    RX_FRAME_LENGTH = 9

    # ─── 下位机上报帧类型 ───
    RX_TYPE_VOICE_TIME = 0x01            # 9 字节：声压 + 时间
    RX_TYPE_VOICE_TIME_DISTANCE = 0x02   # 13 字节：声压 + 时间 + 带符号距离

    # 0x02 帧的长度
    # [0xAA, 0x55, 0x02, voice_L, voice_H, time_H, time_L,
    #  dist_b0, dist_b1, dist_b2, dist_b3, checksum, 0x0D]
    RX_FRAME_LENGTH_DISTANCE = 13

    # 距离字段单位：1 个计数 = 0.01 cm（0.1 mm）。
    # 下位机目前还不清楚脉冲→距离的换算常数，先统一按「计数」上报，
    # 机械常数确定后改这一行（或让下位机按实际比例缩放即可）。
    DISTANCE_UNIT_CM = 0.01

    def __init__(self):
        self.serial_port: Optional[serial.Serial] = None
        self.is_connected = False
        self.read_thread: Optional[threading.Thread] = None
        self.write_thread: Optional[threading.Thread] = None
        self.running = False
        self.buffer = bytearray()
        self.read_lock = threading.Lock()
        self.write_lock = threading.Lock()
        self.write_queue: Queue = Queue()

        # 回调函数 (voice_db: dB精度0.01, time_s: 秒精度0.01)
        self.on_data_received: Optional[Callable[[float, float], None]] = None
        # 0x02 帧回调 (voice_db, time_s, distance_cm)，距离带符号、单位 cm
        self.on_position_received: Optional[Callable[[float, float, float], None]] = None
        self.on_error: Optional[Callable[[str], None]] = None

    @staticmethod
    def list_ports() -> list:
        """扫描可用串口"""
        ports = serial.tools.list_ports.comports()
        return [port.device for port in ports]

    @staticmethod
    def list_port_info() -> list:
        """返回串口名、描述和硬件标识，供界面判断是否像实验仪器。"""
        info = []
        for port in serial.tools.list_ports.comports():
            info.append({
                "device": port.device,
                "description": port.description or "",
                "hwid": port.hwid or "",
            })
        return info

    def connect(self, port: str, baudrate: int = 9600) -> bool:
        """打开串口"""
        try:
            if self.serial_port and self.serial_port.is_open:
                self.disconnect()

            self.serial_port = serial.Serial(
                port=port,
                baudrate=baudrate,
                timeout=0,  # 读超时 = 0（非阻塞）
                write_timeout=1.0  # 写超时 = 1.0s，避免 USB 串口偶发卡顿直接判掉线
            )
            self.is_connected = True
            self.buffer.clear()

            # 启动读取线程
            self.running = True
            self.read_thread = threading.Thread(target=self._read_loop, daemon=True)
            self.read_thread.start()

            # 启动写入线程
            self.write_thread = threading.Thread(target=self._write_loop, daemon=True)
            self.write_thread.start()

            return True
        except Exception as e:
            self.is_connected = False
            if self.on_error:
                self.on_error(f"串口连接失败: {str(e)}")
            return False

    def disconnect(self, stop_motion=False):
        """关闭串口"""
        self.running = False

        # 清空写入队列
        while not self.write_queue.empty():
            try:
                self.write_queue.get_nowait()
            except:
                break

        if self.read_thread and self.read_thread.is_alive():
            self.read_thread.join(timeout=1.0)

        if self.write_thread and self.write_thread.is_alive():
            self.write_thread.join(timeout=1.0)

        # 先停止写线程，确保已排队的移动帧不会在急停后送出。
        if stop_motion and self.is_connected:
            self.send_frame_sync(self.build_tx_frame(dir=0, speed=0, estop=1, reset=0))
        self.is_connected = False
        self.buffer.clear()
        if self.serial_port and self.serial_port.is_open:
            self.serial_port.close()

    def _calculate_checksum(self, data: bytes) -> int:
        """计算校验和: sum(所有参与校验的字节) & 0xFF"""
        return sum(data) & 0xFF

    def build_tx_frame(self, dir: int, speed: int, estop: int, reset: int) -> bytes:
        """
        构建发送帧（9 字节，上位机→下位机）
        [0xAA, 0x55, ctrl, dir, speed, estop, reset, checksum, 0x0D]

        参数:
            dir: 0 = 后退，1 = 前进
            speed: 0~255
            estop: 1 = 急停，0 = 正常
            reset: 1 = 复位，0 = 正常
        """
        # 参数验证
        if dir not in (0, 1):
            raise ValueError("dir 必须为 0 或 1")
        if not (0 <= speed <= 255):
            raise ValueError("speed 必须在 0~255 范围内")
        if estop not in (0, 1):
            raise ValueError("estop 必须为 0 或 1")
        if reset not in (0, 1):
            raise ValueError("reset 必须为 0 或 1")

        ctrl = 1  # ctrl 固定为 1

        # 构建参与校验的字节: [0xAA,0x55,ctrl,dir,speed,estop,reset,0x0D]
        data_for_checksum = bytes([0xAA, 0x55, ctrl, dir, speed, estop, reset, self.FRAME_TAIL])
        checksum = self._calculate_checksum(data_for_checksum)

        # 完整帧
        frame = bytes([0xAA, 0x55, ctrl, dir, speed, estop, reset, checksum, self.FRAME_TAIL])
        return frame

    def build_move_frame(self, distance_cm: float, speed: int) -> bytes:
        """构建“移动到目标”帧（10 字节，上位机→下位机）
        [0xAA, 0x55, 0x04, d0, d1, d2, d3, speed, checksum, 0x0D]

        distance_cm: 相对当前位置的位移（cm），正=前进、负=后退，
                     下位机用位置模式走完这段距离后由驱动器自动停。
        speed: 1~255
        """
        if not (1 <= speed <= 255):
            raise ValueError("定位速度必须在 1~255 范围内")
        delta_001cm = int(round(distance_cm * 100.0))
        if not (-2147483648 <= delta_001cm <= 2147483647):
            raise ValueError("位移超出范围")

        body = (bytes([0xAA, 0x55, 0x04])
                + delta_001cm.to_bytes(4, "little", signed=True)
                + bytes([speed]))
        checksum = (sum(body) + self.FRAME_TAIL) & 0xFF
        return body + bytes([checksum, self.FRAME_TAIL])

    def send_frame(self, frame: bytes, repeat: int = 1) -> bool:
        """发送帧（立即返回，非阻塞）"""
        if not self.is_connected or not self.serial_port:
            if self.on_error:
                self.on_error("串口未连接")
            return False

        try:
            self.write_queue.put_nowait((frame, repeat))
            return True
        except Exception as e:
            if self.on_error:
                self.on_error(f"发送失败: {str(e)}")
            return False

    def send_frame_sync(self, frame: bytes) -> bool:
        """发送帧（同步，用于需要立即发送的场景）"""
        if not self.is_connected or not self.serial_port:
            if self.on_error:
                self.on_error("串口未连接")
            return False

        try:
            with self.write_lock:
                self.serial_port.write(frame)
            return True
        except Exception as e:
            if self.on_error:
                self.on_error(f"发送失败: {str(e)}")
            return False

    def _write_loop(self):
        """写入循环 - 从队列取出帧并发送"""
        while self.running and self.is_connected:
            try:
                # 使用阻塞获取，超时0.1秒
                frame, repeat_count = self.write_queue.get(timeout=0.1)
                with self.write_lock:
                    if not self.running:
                        return
                    for _ in range(repeat_count):
                        if self.serial_port and self.serial_port.is_open:
                            self.serial_port.write(frame)
                            if repeat_count > 1:
                                time.sleep(0.05)
            except Empty:
                continue
            except OSError as error:
                if self.running and self.on_error:
                    self.on_error(f"小车串口写入失败: {error}")
                return

    def send_estop(self) -> bool:
        """发送急停命令（3次重复）"""
        frame = self.build_tx_frame(dir=0, speed=0, estop=1, reset=0)
        return self.send_frame(frame, repeat=3)

    def send_reset(self, speed: int = 0) -> bool:
        """发送复位命令"""
        frame = self.build_tx_frame(dir=0, speed=speed, estop=0, reset=1)
        return self.send_frame(frame)

    def send_control(self, dir: int, speed: int) -> bool:
        """发送控制命令"""
        frame = self.build_tx_frame(dir=dir, speed=speed, estop=0, reset=0)
        return self.send_frame(frame)

    def _read_loop(self):
        """读取循环"""
        while self.running and self.is_connected:
            try:
                if self.serial_port and self.serial_port.in_waiting > 0:
                    # 读取数据
                    data = self.serial_port.read(self.serial_port.in_waiting)
                    with self.read_lock:
                        self.buffer.extend(data)
                        if len(self.buffer) > 65536:
                            self.buffer[:] = self.buffer[-4096:]
                        # 解析帧（必须在同一把锁里，否则和 clear_buffer 抢缓冲区）
                        self._parse_frames()
                else:
                    if self.serial_port and not self.serial_port.is_open:
                        raise OSError("串口已关闭")
                    time.sleep(0.05)  # 空闲时降低轮询频率，不影响数据接收
            except Exception as e:
                if self.on_error and self.running:
                    self.on_error(f"读取错误: {str(e)}")
                self.is_connected = False
                self.running = False
                return

    def _parse_frames(self):
        """解析接收帧（0x01：声压+时间；0x02：声压+时间+带符号距离）。"""
        while len(self.buffer) >= 3:
            # 查找帧头
            header_pos = -1
            for i in range(len(self.buffer) - 1):
                if self.buffer[i] == 0xAA and self.buffer[i + 1] == 0x55:
                    header_pos = i
                    break

            if header_pos == -1:
                # 分包可能正好截在 AA 和 55 之间。
                self.buffer[:] = b'\xAA' if self.buffer[-1] == 0xAA else b''
                return

            # 丢弃帧头之前的数据
            if header_pos > 0:
                del self.buffer[:header_pos]

            # 帧类型决定帧长；未知类型丢弃帧头继续找
            if len(self.buffer) < 3:
                return  # 清理噪声后可能只剩 AA 55，等待下一批数据
            frame_type = self.buffer[2]
            if frame_type == self.RX_TYPE_VOICE_TIME:
                frame_length = self.RX_FRAME_LENGTH
            elif frame_type == self.RX_TYPE_VOICE_TIME_DISTANCE:
                frame_length = self.RX_FRAME_LENGTH_DISTANCE
            else:
                del self.buffer[:2]
                continue

            if len(self.buffer) < frame_length:
                return

            frame = bytes(self.buffer[:frame_length])

            # 帧尾检查
            if frame[-1] != self.FRAME_TAIL:
                del self.buffer[:2]
                continue

            # 校验和 = (sum(除校验位和帧尾外所有字节) + 帧尾) & 0xFF
            calculated_checksum = (sum(frame[:-2]) + frame[-1]) & 0xFF
            received_checksum = frame[-2]
            if calculated_checksum != received_checksum:
                del self.buffer[:2]
                continue

            # 声压: voice_L + (voice_H << 8), 单位 0.01 dB, little-endian
            voice_raw = frame[3] | (frame[4] << 8)
            voice_db = voice_raw / 100.0

            # 时间: (time_H << 8) + time_L, 单位 0.01 秒, big-endian
            time_raw = (frame[5] << 8) | frame[6]
            time_s = time_raw / 100.0

            if frame_type == self.RX_TYPE_VOICE_TIME:
                del self.buffer[:frame_length]
                if self.on_data_received:
                    self.on_data_received(voice_db, time_s)
            else:
                # 距离: 有符号 32 位, 小端, 单位见 DISTANCE_UNIT_CM
                distance_raw = int.from_bytes(frame[7:11], 'little', signed=True)
                distance_cm = distance_raw * self.DISTANCE_UNIT_CM
                del self.buffer[:frame_length]
                if self.on_position_received:
                    self.on_position_received(voice_db, time_s, distance_cm)

    def clear_buffer(self):
        """清空缓冲区"""
        with self.read_lock:
            self.buffer.clear()
        if self.serial_port and self.serial_port.is_open:
            self.serial_port.reset_input_buffer()
            self.serial_port.reset_output_buffer()
