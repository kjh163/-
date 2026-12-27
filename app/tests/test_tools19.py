"""菜单不启动嵌套事件循环，也不截走学生的急停点击。"""
import os
from unittest.mock import Mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt5.QtCore import QPoint, Qt
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication

from core.main_window import PreviewWindow


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def window(app, tmp_path, monkeypatch):
    monkeypatch.setattr("core.main_window.USER_ROOT", tmp_path)
    w = PreviewWindow(offline=True)
    w.setAttribute(Qt.WA_DontShowOnScreen)
    w.resize(760, 520)
    w.show()
    QTest.qWait(50)
    yield w
    w.close()
    w.deleteLater()
    app.processEvents()


def test_popup_reverses_without_jump_and_leaves_stop_reachable(window):
    w = window
    p = w.tools_popup
    w.ai_btn.motion = True
    assert w.tools_btn.menu() is None
    w.tools_btn.click()
    p.motion.setCurrentTime(90)
    mid = (p.opacity.opacity(), p.pos())
    assert 0 < mid[0] < 1
    for _ in range(3):
        w.tools_btn.click()
        assert p.motion.direction() == p.motion.Backward
        assert (p.opacity.opacity(), p.pos()) == mid
        w.tools_btn.click()
        assert p.motion.direction() == p.motion.Forward
        assert (p.opacity.opacity(), p.pos()) == mid
    QTest.qWait(250)
    assert p.isVisible() and p.opacity.opacity() == 1
    assert p.geometry().bottom() < w.estop_btn.mapTo(w, QPoint()).y()
    assert w.rect().contains(p.geometry())
    QTest.keyClick(p, Qt.Key_Escape)
    QTest.qWait(250)
    assert p.isHidden()


def test_menu_keys_dynamic_actions_and_reduced_motion(window):
    w = window
    w.ai_btn.motion = False
    w._open_series = Mock()
    p = w.tools_popup
    w.tools_btn.click()
    assert p.isVisible() and p.opacity.opacity() == 1
    assert p.motion.state() == p.motion.Stopped
    assert all("演示" not in a.text() for a in w.tools_menu.actions())
    sub = next(r for r in p.rows if r.text() == "导出")
    QTest.keyClick(sub, Qt.Key_Right)
    assert p.active_menu.title() == "导出"
    QTest.keyClick(p, Qt.Key_Left)
    assert p.active_menu is w.tools_menu
    QTest.keyClick(next(r for r in p.rows if r.text().startswith("打开")), Qt.Key_Return)
    assert p.isHidden()
    w._open_series.assert_called_once()
    w.is_measuring = True
    w.tools_btn.click()
    assert not next(r for r in p.rows if r.text().startswith("打开")).isEnabled()
    QTest.keyClick(p, Qt.Key_Escape)
    w.is_measuring = False


def test_outside_click_still_delivers_emergency_stop_during_animation(window, monkeypatch):
    w = window
    w.ai_btn.motion = True
    serial = Mock(is_connected=True)
    monkeypatch.setattr(w, "serial_protocol", serial)
    w.tools_btn.click()
    w.tools_popup.motion.setCurrentTime(80)
    QTest.mouseClick(w.estop_btn, Qt.LeftButton)
    assert not w.tools_popup.opened
    serial.send_estop.assert_called_once()
    serial.is_connected = False


def test_disabling_motion_cancels_active_popup_immediately(window):
    w = window
    w.ai_btn.motion = True
    w.tools_btn.click()
    p = w.tools_popup
    p.motion.setCurrentTime(95)
    w._set_motion(False)
    assert p.isHidden() and not p.opened
    assert p.motion.state() == p.motion.Stopped
    w.tools_btn.click()
    assert p.isVisible() and p.opacity.opacity() == 1
