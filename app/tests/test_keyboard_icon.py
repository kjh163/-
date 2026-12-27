"""仅在隔离的用户目录、回放数据和模拟客户端上验证界面。"""
import os
from unittest.mock import Mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt5.QtCore import Qt
from PyQt5.QtGui import QInputMethodEvent
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QDialog, QPushButton, QLineEdit

from core.ai_assistant import (AIAssistantDialog, AISettingsDialog, APIKeyPromptDialog,
                               DeepSeekClient, DeepSeekConfig, _ChatInput)
from core.login_dialog import LoginDialog
from core.main_window import PreviewWindow, OfflineDemoDialog, THEME
from core.measurements import make_group
from core.ui_utils import NotesEdit, app_icon
from core.user_manager import UserManager
from experiment_report.ui import ExperimentReportDialog


@pytest.fixture(scope="module")
def app():
    instance = QApplication.instance() or QApplication([])
    instance.setStyleSheet(THEME)
    return instance


@pytest.fixture
def login(app, monkeypatch, tmp_path):
    manager = UserManager(tmp_path)
    monkeypatch.setattr("core.login_dialog.UserManager", lambda: manager)
    dlg = LoginDialog()
    yield dlg
    dlg.close()


def test_default_account_and_no_implicit_login(login, monkeypatch):
    assert login.user_manager.user_exists(login.user_edit.text())
    assert login.pwd_edit.echoMode() == QLineEdit.Password
    assert not login.pwd_edit.text() and not login.logged_in_user
    validate = Mock(return_value=(True, "", {"username": "test"}))
    monkeypatch.setattr(login.user_manager, "login", validate)
    login.show()
    login.pwd_edit.setText(os.urandom(8).hex())
    for field in [login.user_edit, login.pwd_edit]:
        field.setFocus()
        QTest.keyClick(field, Qt.Key_Return)
        QTest.keyClick(field, Qt.Key_Enter)
    validate.assert_not_called()
    login.findChild(QPushButton, "loginBtn").click()
    assert login.result() == QDialog.Accepted and validate.call_count == 1


def test_remembered_name_only(login):
    manager = login.user_manager
    user = "test_" + os.urandom(4).hex()
    assert manager.register(user, os.urandom(8).hex())[0]
    manager.set_auto_login(user, True)
    dlg = LoginDialog()
    assert dlg.remember_check.isChecked()
    assert dlg.user_edit.text() == user and not dlg.pwd_edit.text()
    assert dlg.logged_in_user is None and not dlg.result()
    dlg.close()


def test_no_login_demo_shortcut(login, monkeypatch):
    show = Mock()
    monkeypatch.setattr(OfflineDemoDialog, "exec_", show)
    login.show()
    QApplication.processEvents()
    assert all("演示" not in b.text() for b in login.findChildren(QPushButton))
    assert not show.called and not login.logged_in_user and not login.result()


def compose(field):
    QApplication.sendEvent(field, QInputMethodEvent("ce", []))
    QTest.keyClick(field, Qt.Key_Return)
    finish = QInputMethodEvent()
    finish.setCommitString("测")
    QApplication.sendEvent(field, finish)


@pytest.mark.parametrize("key", [Qt.Key_Return, Qt.Key_Enter])
def test_ime_and_one_newline_in_ai(app, key):
    field = _ChatInput()
    submit = Mock()
    field.submit.connect(submit)
    compose(field)
    assert field.toPlainText() == "测"
    QTest.keyClick(field, key, Qt.ShiftModifier)
    assert field.toPlainText() == "测\n"
    submit.assert_not_called()
    QTest.keyClick(field, key)
    submit.assert_called_once()
    field.close()


def test_assistant_keyboard_and_button_each_send_once(app, monkeypatch):
    monkeypatch.setattr(DeepSeekConfig, "load", lambda: DeepSeekConfig())
    monkeypatch.setattr(DeepSeekConfig, "configured", property(lambda self: True))
    monkeypatch.setattr("core.ai_assistant.AISessionLogger", Mock())
    chat = Mock(return_value=("离线测试", {}))
    monkeypatch.setattr(DeepSeekClient, "chat", chat)
    w = PreviewWindow(offline=True)
    ai = AIAssistantDialog(w)
    ai.show()
    ai.input.insertPlainText("第一行")
    QTest.keyClick(ai.input, Qt.Key_Return, Qt.ShiftModifier)
    ai.input.insertPlainText("第二行")
    QTest.keyClick(ai.input, Qt.Key_Return)
    QTest.qWait(180)
    assert chat.call_count == 1 and ai._history[0]["content"] == "第一行\n第二行"
    assert not ai.input.toPlainText()
    ai.input.setPlainText("点击发送")
    QTest.mouseClick(ai.send_btn, Qt.LeftButton)
    QTest.qWait(180)
    assert chat.call_count == 2 and ai._history[2]["content"] == "点击发送"
    ai.close()
    w.close()


@pytest.mark.parametrize("dialog", [APIKeyPromptDialog, AISettingsDialog])
def test_configuration_enter_never_saves(app, monkeypatch, dialog):
    save = Mock()
    monkeypatch.setattr(dialog, "_save", save)
    dlg = dialog(DeepSeekConfig())
    dlg.show()
    dlg.key_edit.setFocus()
    QTest.keyClick(dlg.key_edit, Qt.Key_Return)
    assert not dlg.result()
    save.assert_not_called()
    dlg.close()


def test_report_multiline_and_single_line_never_submit(app):
    dlg = ExperimentReportDialog()
    dlg.show()
    actions = Mock()
    for b in dlg.findChildren(QPushButton):
        b.clicked.connect(actions)
    for i, field in [(2, dlg.input_name), (3, dlg.principle_edit), (5, dlg.conclusion_edit)]:
        dlg.tabs.setCurrentIndex(i)
        field.setFocus()
        if isinstance(field, NotesEdit):
            compose(field)
            QTest.keyClick(field, Qt.Key_Return)
            field.insertPlainText("量")
            assert field.toPlainText() == "测\n量"
        else:
            field.setText("单行")
            QTest.keyClick(field, Qt.Key_Return)
            assert field.text() == "单行"
    assert not dlg.result()
    actions.assert_not_called()
    dlg.close()


@pytest.mark.parametrize("tab", [1, 4])
def test_table_notes_enter_and_tab_commit(app, tab):
    dlg = ExperimentReportDialog()
    dlg.show()
    dlg.tabs.setCurrentIndex(tab)
    dlg._add_data_row()
    table = dlg.data_table if tab == 1 else dlg.equipment_table
    table.setCurrentCell(0, 3)
    table.edit(table.currentIndex())
    app.processEvents()
    field = table.findChild(NotesEdit)
    assert field is not None
    compose(field)
    QTest.keyClick(field, Qt.Key_Return)
    field.insertPlainText("备注")
    QTest.keyClick(field, Qt.Key_Tab)
    app.processEvents()
    assert table.item(0,3).text() == "测\n备注"
    if tab == 1:
        assert "测<br>备注" in dlg._generate_html()
    assert not dlg.result()
    dlg.close()


def test_data_group_conclusion_multiline(app, monkeypatch):
    w = PreviewWindow(offline=True)
    w._data_groups = [dict(make_group(30, 2, [100,200,300,400], [150,250,350,None]), source="simulated")]
    def inspect(dialog):
        edit = dialog.findChild(NotesEdit)
        edit.setPlainText("首行")
        edit.moveCursor(edit.textCursor().End)
        QTest.keyClick(edit, Qt.Key_Enter)
        edit.insertPlainText("次行")
        assert edit.toPlainText() == "首行\n次行" and not dialog.result()
        dialog.accept()
    monkeypatch.setattr(QDialog, "exec_", inspect)
    w._process_data_groups()
    w.close()


def test_icons_and_primary_hierarchy(app, login):
    icon = app_icon()
    assert {x.width() for x in icon.availableSizes()} == {16,20,24,32,40,48,64,96,128,256}
    w = PreviewWindow(offline=True)
    for window in [login, w]:
        assert window.windowIcon().pixmap(16).toImage() == icon.pixmap(16).toImage()
    w.show()
    for width,height in [(1440,900),(1080,768),(853,533),(760,520)]:
        w.resize(width,height)
        app.processEvents()
        assert w.start_measure_btn.height() > w.reset_btn.height()
        assert w.estop_btn.height() >= w.start_measure_btn.height() > w.ai_btn.height()
        w.work_scroll.ensureWidgetVisible(w.record_group_btn, 0, 8)
        app.processEvents()
        for table in w.reading_tables:
            assert table.isVisible() and table.viewport().rect().contains(table.visualItemRect(table.item(7,3)))
        assert w.record_group_btn.isVisible()
    w.close()
