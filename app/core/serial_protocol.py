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
        self.on_error: Optional[Callable[[str], None]] = None

    @staticmethod
    def list_ports() -> list:
        """扫描可用串口"""
        ports = serial.tools.list_ports.comports()
        return [port.device for port in ports]

    def connect(self, port: str, baudrate: int = 9600) -> bool:
        """打开串口"""
        try:
            if self.serial_port and self.serial_port.is_open:
                self.disconnect()

            self.serial_port = serial.Serial(
                port=port,
                baudrate=baudrate,
                timeout=0,  # 读超时 = 0（非阻塞）
                write_timeout=0.2  # 写超时 = 0.2s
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

    def disconnect(self):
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

                    # 解析帧
                    self._parse_frames()
                else:
                    time.sleep(0.05)  # 空闲时降低轮询频率，不影响数据接收
            except Exception as e:
                if self.on_error and self.running:
                    self.on_error(f"读取错误: {str(e)}")
                time.sleep(0.1)

    def _parse_frames(self):
        """解析接收帧"""
        while len(self.buffer) >= self.RX_FRAME_LENGTH:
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

            # 检查是否有足够的数据
            if len(self.buffer) < self.RX_FRAME_LENGTH:
                return

            # 提取 9 字节
            frame = bytes(self.buffer[:self.RX_FRAME_LENGTH])

            # 检查帧尾（字节8 = 0x0D）
            if frame[2] != 0x01 or frame[8] != self.FRAME_TAIL:
                # 帧类型或帧尾不匹配，丢弃帧头
                del self.buffer[:2]
                continue

            # 校验和验证
            # 新帧格式: [0xAA, 0x55, 0x01, voice_L, voice_H, time_H, time_L, checksum, 0x0D]
            # 校验和 = (0xAA + 0x55 + 0x01 + voice_L + voice_H + time_H + time_L + 0x0D) & 0xFF
            calculated_checksum = (sum(frame[:7]) + frame[8]) & 0xFF
            received_checksum = frame[7]

            if calculated_checksum != received_checksum:
                # 校验和不匹配，丢弃帧头
                del self.buffer[:2]
                continue

            # 解析数据（新协议）
            # 声压: voice_L + (voice_H << 8), 单位 0.01 dB, little-endian
            voice_raw = frame[3] | (frame[4] << 8)
            voice_db = voice_raw / 100.0

            # 时间: (time_H << 8) + time_L, 单位 0.01 秒, big-endian
            time_raw = (frame[5] << 8) | frame[6]
            time_s = time_raw / 100.0

            # 删除已解析的数据
            del self.buffer[:self.RX_FRAME_LENGTH]

            # 回调
            if self.on_data_received:
                self.on_data_received(voice_db, time_s)

    def clear_buffer(self):
        """清空缓冲区"""
        with self.read_lock:
            self.buffer.clear()
        if self.serial_port and self.serial_port.is_open:
            self.serial_port.reset_input_buffer()
            self.serial_port.reset_output_buffer()
