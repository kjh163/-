"""离线验证三台设备共用一套端口列表，不访问真实硬件。"""

import os
import subprocess
import sys
from pathlib import Path
from time import monotonic
from unittest.mock import Mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QLabel

from core.ai_context import build_context
from core.device_serial import _with_crc
from core.main_window import PreviewWindow, SerialProtocol


def wait_for(predicate):
    deadline = monotonic() + 3
    while not predicate():
        assert monotonic() < deadline
        QTest.qWait(10)


@pytest.fixture
def devices(monkeypatch):
    app = QApplication.instance() or QApplication([])
    ports = ["COM2", "COM5", "COM9"]
    monkeypatch.setattr(SerialProtocol, "list_ports", staticmethod(lambda: ports.copy()))
    handles = {}

    def open_port(port, baudrate, **kwargs):
        dev = handles[port] = Mock(port=port, baudrate=baudrate, is_open=True, in_waiting=0)
        dev.__enter__ = Mock(return_value=dev)
        dev.__exit__ = Mock(return_value=False)
        dev.readline.return_value = b"OK\r\n"
        dev.read.side_effect = lambda n: (_with_crc(bytes.fromhex("0103020017")) if n == 7
                                          else dev.write.call_args.args[0])
        return dev

    monkeypatch.setattr("serial.Serial", open_port)
    w = PreviewWindow()
    app.processEvents()
    yield w, ports, handles
    w.close()
    w.deleteLater()
    app.processEvents()


def connect(w, device, port):
    combo, button, _ = w._device_rows[device]
    combo.setCurrentText(port)
    assert combo.currentText() == port
    button.click()


def test_startup_imports_stay_lightweight():
    subprocess.run([sys.executable, "-c", """
import sys
from core.login_dialog import LoginDialog
assert not {"core.main_window", "matplotlib", "torch", "scipy"} & sys.modules.keys()
from core import PreviewWindow, SerialProtocol, FittingThread, main
assert not {"torch", "scipy.signal", "experiment_report.ui"} & sys.modules.keys()
"""], check=True, cwd=Path(__file__).resolve().parents[1])


def test_split_cart_header_survives_noise():
    cart = SerialProtocol()
    cart.on_data_received = Mock()
    cart.buffer.extend(bytes(9) + b"\xaa")
    cart._parse_frames()
    cart.buffer.extend(bytes.fromhex("55 01 00 00 00 01 0e 0d"))
    cart._parse_frames()
    cart.on_data_received.assert_called_once_with(0, 0.01)


def test_cart_requires_valid_data_and_disconnects(devices):
    w, ports, handles = devices
    labels = [label.text() for label in w.findChildren(QLabel)]
    assert "初始读数" in labels and not any("演示模式" in s for s in labels)
    w._toggle_direction()
    assert w._playback is None
    connect(w, "cart", "COM2")
    assert handles["COM2"].baudrate == 115200
    assert "等待数据" in w.status_label.text()
    assert w._device_rows["temp"][0].findText("COM2") == -1
    for kind, checksum in [(1, 0), (2, 15), (1, 14)]:
        w.serial_protocol.buffer.extend([170, 85, kind, 0, 0, 0, 1, checksum, 13])
        w.serial_protocol._parse_frames()
        assert w._cart_confirmed == (kind == 1 and checksum == 14)
    assert "已连接" in w.status_label.text()
    handles["COM2"].write.assert_not_called()
    ports.remove("COM2")
    w._auto_refresh_ports()
    handles["COM2"].close.assert_called_once()
    assert "已掉线" in w.status_label.text()
    assert not w.serial_protocol.is_connected


def test_three_ports_manual_apply_import_and_unplug(devices):
    w, ports, handles = devices
    assert build_context(w)["temperature_current_c"] is None
    connect(w, "cart", "COM2")
    connect(w, "temp", "COM5")
    assert w._device_rows["sig"][0].findText("COM5") == -1
    connect(w, "sig", "COM9")
    wait_for(lambda: w.temp_apply_btn.isEnabled() and w.sig_apply_btn.isEnabled())
    temp, sig = handles["COM5"], handles["COM9"]
    assert (temp.baudrate, sig.baudrate) == (19200, 9600)
    assert w.temp_current_input.text() == "23"
    assert build_context(w)["signal_connected"]
    path = Path(__file__).resolve().parents[1] / "collect/7-60s-30t-1.5khz-20v.csv"
    w._load_waveform_file(str(path))
    assert all(c.args[0] == bytes.fromhex("010300000001840a") for c in temp.write.call_args_list)
    assert all(c.args[0] == b"AT\r\n" for c in sig.write.call_args_list)
    w.temp_apply_btn.click()
    w.sig_apply_btn.click()
    wait_for(lambda: w.temp_apply_btn.isEnabled() and w.sig_apply_btn.isEnabled())
    temp.write.assert_any_call(_with_crc(bytes.fromhex("01060002001e")))
    sig.write.assert_any_call(b"AT+FRE+1500.0\r\n")
    ports.remove("COM5")
    w._auto_refresh_ports()
    wait_for(lambda: "temp" not in w._links)
    assert not w.temp_apply_btn.isEnabled() and w.temp_current_input.text() == "—"
    assert w.serial_protocol.is_connected and w.sig_apply_btn.isEnabled()
    ports.append("COM5")
    w._auto_refresh_ports()
    combo, button, _ = w._device_rows["temp"]
    assert combo.currentText() == "COM5"
    assert button.text() == "重连"
    connect(w, "temp", "COM5")
    wait_for(w.temp_apply_btn.isEnabled)
    w.close()
    handles["COM5"].__exit__.assert_called_once()
    sig.__exit__.assert_called_once()


@pytest.mark.parametrize("device", ["temp", "sig"])
def test_wrong_device_is_released(devices, monkeypatch, device):
    w, _, _ = devices
    port = Mock()
    port.__enter__ = Mock(return_value=port)
    port.__exit__ = Mock(return_value=False)
    port.read.return_value = bytes.fromhex("01030200170000")
    port.readline.return_value = b"NOT OK\r\n"
    monkeypatch.setattr("serial.Serial", Mock(return_value=port))
    connect(w, device, "COM9")
    wait_for(lambda: device not in w._links)
    assert "连接失败" in w._device_rows[device][2].text()
    assert w.port_combo.findText("COM9") > 0
    port.__exit__.assert_called_once()


def test_cart_mixed_frames_after_noise_and_split_header():
    cart = SerialProtocol()
    cart.on_position_received = Mock()
    cart.on_data_received = Mock()
    cart.buffer.extend(bytes.fromhex("00 aa 55"))
    cart._parse_frames()
    body = bytes.fromhex("aa 55 02 d2 04 00 64 a2 fe ff ff")
    frame = body + bytes([(sum(body) + 13) % 256, 13])
    cart.buffer.extend(frame[2:8])
    cart._parse_frames()
    cart.on_position_received.assert_not_called()
    cart.buffer.extend(frame[8:] + bytes.fromhex("aa 55 01 00 00 00 01 0e 0d"))
    cart._parse_frames()
    cart.on_position_received.assert_called_once_with(12.34, 1.0, -3.5)
    cart.on_data_received.assert_called_once_with(0, 0.01)
    assert not cart.buffer
    assert cart.build_move_frame(-3.5, 10) == bytes.fromhex("aa 55 04 a2 fe ff ff 0a b8 0d")


def test_target_move_protection(devices):
    w, _, handles = devices
    connect(w, "cart", "COM2")
    w.speed_input.setValue(0)
    w.target_pos_input.setValue(120)
    w.move_to_btn.click()
    assert not w._positioning
    w.speed_input.setValue(100)
    w.move_to_btn.click()
    assert w._positioning and not w.init_read_input.isEnabled()
    w._handle_serial_data(80, 3)
    assert w._display_mm() == 60
    w._on_move_watchdog()
    assert not w._positioning and w.init_read_input.isEnabled()
    assert not len(w.distance_data)
    stop = w.serial_protocol.build_tx_frame(dir=0, speed=0, estop=1, reset=0)
    wait_for(lambda: any(c.args[0] == stop for c in handles["COM2"].write.call_args_list))


def test_close_stops_positioning(devices):
    w, _, handles = devices
    connect(w, "cart", "COM2")
    w.speed_input.setValue(100)
    w.target_pos_input.setValue(120)
    w.move_to_btn.click()
    assert w._positioning
    w.close()
    stop = w.serial_protocol.build_tx_frame(dir=0, speed=0, estop=1, reset=0)
    assert handles["COM2"].write.call_args.args[0] == stop
    assert not w._move_watchdog.isActive()


def test_reverse_target_and_measurement_baseline(devices):
    w, _, _ = devices
    connect(w, "cart", "COM2")
    w._sync_position(10.0)
    w.speed_input.setValue(120)
    w.target_pos_input.setValue(120)
    w.move_to_btn.click()
    assert w._positioning and w._dir_value == 0
    w._handle_serial_data(80, 1, -2.0)
    assert w._display_mm() == 140
    w._handle_serial_data(80, 2, -4.0)
    assert not w._positioning and not w.distance_data
    assert w._cached_init_reading == w._display_mm() == 120
    w._toggle_direction()
    w._start_measurement()
    w._handle_serial_data(80, 1, 1.0)
    assert w._display_mm() == 130
    assert w.distance_data[-1] == 1.0
