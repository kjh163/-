"""R19 波形与视口回归。仅回放项目已有历史 CSV，不初始化或操作串口。"""
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pytest
from PyQt5.QtCore import QPoint, Qt
from PyQt5.QtGui import QFontDatabase
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication

from core.main_window import PreviewWindow, THEME
from core.measurements import detect_extrema, read_waveform


CSV = Path(__file__).resolve().parents[1] / "collect/7-60s-30t-1.5khz-20v.csv"


@pytest.fixture(scope="module")
def app():
    qt = QApplication.instance() or QApplication([])
    if os.name == "nt" and not QFontDatabase().families():
        for name in ("msyh.ttc", "msyhbd.ttc", "consola.ttf", "consolab.ttf"):
            QFontDatabase.addApplicationFont(str(Path(os.environ["SystemRoot"]) / "Fonts" / name))
    qt.setStyleSheet(THEME)
    return qt


@pytest.fixture
def window(app, tmp_path, monkeypatch):
    monkeypatch.setattr("core.main_window.USER_ROOT", tmp_path)
    w = PreviewWindow(offline=True)
    w.setAttribute(Qt.WA_DontShowOnScreen)
    yield w
    w.close()
    w.deleteLater()
    QTest.qWait(10)


def tick(w, count):
    elapsed = w._playback_duration / 1000 * (count + .1) / w._playback["n"]
    with patch("core.main_window.time.monotonic", return_value=w._playback_start + elapsed):
        w._playback_tick()
    QTest.qWait(45)
    assert len(w.distance_data) == count


def limits(w):
    return w.ax.get_xlim(), w.ax.get_ylim()


@pytest.mark.parametrize("width,height,rail", [
    (1280, 669, True), (1024, 533, False), (853, 533, True), (853, 533, False), (1440, 900, True),
])
def test_replay_never_rescales_or_shows_unplayed_samples(window, width, height, rail):
    w = window
    w.resize(width, height)
    w.show()
    w._set_motion(False)
    if width == 853 and not rail:
        # 右栏从表下切回图旁后，首帧不能沿用上次布局的高度。
        w.settings_btn.setChecked(True)
        w._load_waveform_file(str(CSV))
        w.finish_replay_btn.click()
        QTest.qWait(55)
        w._clear_data()
        QTest.qWait(55)
    w.settings_btn.setChecked(rail)
    QTest.qWait(55)
    icon = w.settings_btn
    assert not icon.text() and icon.width() == icon.height() == 44
    assert icon.isChecked() == rail and icon.isChecked() == w._left_scroll.isVisible()
    assert icon.accessibleName() == icon.toolTip() == ("收起参数栏" if rail else "展开参数栏")
    assert icon.geometry().center().y() == w.ai_btn.geometry().center().y()
    controls = [w.ai_btn, w.tools_btn]
    assert len({(b.width(), b.height(), b.mapTo(w, QPoint()).y()) for b in controls}) == 1
    if rail:
        buttons = [w.connect_btn, w.temp_apply_btn, w.sig_apply_btn]
        assert len({(b.width(), b.height()) for b in buttons}) == 1
    stop = w.estop_btn.mapTo(w, QPoint())
    d, p, t = read_waveform(CSV)
    w._load_waveform_file(str(CSV))
    w._playback_timer.stop()
    frames = []
    for n in (1, len(d)//2, len(d)-1, len(d)):
        tick(w, n)
        line, = w.ax.lines
        np.testing.assert_array_equal(line.get_xdata(), np.asarray(d[:n])*10 + w._waveform_origin)
        np.testing.assert_array_equal(line.get_ydata(), p[:n])
        assert w.time_data == t[:n]
        assert not line.get_path().should_simplify
        (x0, x1), (y0, y1) = limits(w)
        assert x0 < min(d)*10+w._waveform_origin <= max(d)*10+w._waveform_origin < x1
        assert y0 < min(p) <= max(p) < y1
        if n < len(d):
            assert not w.ax.collections and w._empty_reading_row(1)
        frames.append((limits(w), tuple(w.ax.bbox.bounds), w.canvas.mapTo(w, QPoint()), w.canvas.size()))
        assert stop == w.estop_btn.mapTo(w, QPoint()) and w.estop_btn.isEnabled()
        assert w.work_scroll.horizontalScrollBar().maximum() == 0
    assert frames[1:] == [frames[0]] * 3
    assert w._extrema == detect_extrema(d, p)
    assert w._readings(w.min_table, 1) == [83.5, 205, 325.9, 447.5]
    assert w._readings(w.max_table, 1) == [142.7, 263.7, 384.6, None]
    assert "非实测" in w._report_data_source()


def test_manual_zoom_and_pan_survive_playback_and_reset(window):
    w = window
    w._load_waveform_file(str(CSV))
    w._playback_timer.stop()
    tick(w, 1)
    full = limits(w)
    w._on_chart_scroll(SimpleNamespace(inaxes=w.ax, button="up", xdata=200, ydata=85))
    zoom = limits(w)
    assert zoom != full
    tick(w, 45)
    assert limits(w) == zoom
    w._on_chart_press(SimpleNamespace(inaxes=w.ax, button=1, dblclick=False, x=100, y=100))
    w._on_chart_motion(SimpleNamespace(inaxes=w.ax, x=124, y=90))
    w._on_chart_release(None)
    moved = limits(w)
    assert moved != zoom
    w.finish_replay_btn.click()
    assert limits(w) == moved
    w._on_chart_press(SimpleNamespace(inaxes=w.ax, button=1, dblclick=True))
    assert limits(w) == full


def test_unknown_live_limits_expand_only_when_needed(window):
    w = window
    d, p, _ = read_waveform(CSV)
    x, y = np.array(d)*10 + 60, np.array(p)
    w._expand_live_limits(x[:1], y[:1])
    initial = w._chart_limits
    w._expand_live_limits(x[:2], y[:2])
    assert w._chart_limits == initial
    for n in range(3, len(x)+1):
        (a, b), (c, e) = w._chart_limits
        w._expand_live_limits(x[:n], y[:n])
        (lo, hi), (low, high) = w._chart_limits
        assert lo <= a < b <= hi and low <= c < e <= high
        assert lo < x[n-1] < hi and low < y[n-1] < high
    assert w._chart_limits != initial


def test_rail_keyboard_and_rapid_reversal_preserve_wave_and_stop(window, monkeypatch):
    w = window
    w.resize(1024, 533)
    w.show()
    w._load_waveform_file(str(CSV))
    w.finish_replay_btn.click()
    QTest.qWait(120)
    w.ai_btn.motion = True
    icon, rail = w.settings_btn, w._rail
    assert icon.focusPolicy() == Qt.StrongFocus and not icon.isChecked()
    assert icon.x() < 10 and "已收起" in icon.accessibleDescription()
    original = (limits(w), tuple(w.distance_data), tuple(w.voice_data))
    stop = w.estop_btn.mapTo(w, w.estop_btn.rect().center())
    animation = rail.animation
    draws = []
    cid = w.canvas.mpl_connect("draw_event", lambda e: draws.append(e))
    QTest.keyClick(icon, Qt.Key_Return)
    assert 180 <= animation.duration() <= 240
    for ms in (40, 75, 100, 130, 155):
        animation.setCurrentTime(ms)
        app_rect = rail.width()
        assert 0 < app_rect < w._left_rail_width()
        assert w.childAt(stop) is w.estop_btn
        QTest.mouseClick(icon, Qt.LeftButton)
        assert animation.direction() == animation.Backward
        assert rail.width() == app_rect
        QTest.mouseClick(icon, Qt.LeftButton)
        assert animation.direction() == animation.Forward
        assert rail.width() == app_rect
    assert not draws
    QTest.qWait(330)
    assert len(draws) <= 2 and w.canvas.preview is None
    w.canvas.mpl_disconnect(cid)
    assert w._left_scroll.isVisible() and "已展开" in icon.accessibleDescription()
    assert (limits(w), tuple(w.distance_data), tuple(w.voice_data)) == original
    QTest.keyClick(icon, Qt.Key_Space)
    animation.setCurrentTime(110)
    port = Mock(is_connected=True)
    monkeypatch.setattr(w, "serial_protocol", port)
    QTest.mouseClick(w.estop_btn, Qt.LeftButton)
    port.send_estop.assert_called_once()
    port.is_connected = False
    w._set_motion(False)
    assert not w._left_scroll.isVisible() and animation.state() == animation.Stopped
    icon.click()
    assert w._left_scroll.isVisible() and w.canvas.preview is None


def test_parameter_section_interrupt_and_reduced_motion(window):
    w = window
    w.resize(1280, 660)
    w.show()
    QTest.qWait(40)
    w.ai_btn.motion = True
    section = w._sec_devices
    anim = section.slide.animation
    height = section.body.height()
    section.toggle_btn.click()
    anim.setCurrentTime(105)
    mid = section.slide.height()
    assert 0 < mid < height
    assert section.body.height() == height
    section.toggle_btn.click()
    assert section.slide.height() == mid and anim.direction() == anim.Forward
    w._set_motion(False)
    assert section.body.isVisible() and anim.state() == anim.Stopped
    section.toggle_btn.click()
    assert not section.body.isVisible()
    section.toggle_btn.click()
    assert section.body.isVisible() and anim.state() == anim.Stopped


@pytest.mark.parametrize("width", [760, 853, 1024, 1440])
def test_parameter_buttons_never_clipped_or_misaligned(window, width):
    w = window
    w._set_motion(False)
    w.resize(width, 533)
    w.show()
    w.settings_btn.setChecked(True)
    QTest.qWait(65)
    buttons = [w.connect_btn, w.temp_apply_btn, w.sig_apply_btn]
    assert len({b.mapTo(w, QPoint()).x() for b in buttons}) == 1
    for b in buttons:
        assert b.parentWidget().rect().contains(b.geometry())
    for field, b in [(w.temp_input, w.temp_apply_btn), (w.sig_freq_input, w.sig_apply_btn)]:
        assert b.x() - field.geometry().right() >= 7
