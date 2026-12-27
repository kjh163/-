"""AI settings restyle: actual dialog entry, responsive geometry, offline behavior."""
import os
from unittest.mock import Mock
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt5.QtCore import Qt
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QDialog, QLabel, QLineEdit, QPushButton, QScrollArea
from core.ai_assistant import AISettingsDialog, AIAssistantDialog, APIKeyPromptDialog, DeepSeekConfig
from core.main_window import THEME, PreviewWindow


@pytest.fixture
def app():
    q = QApplication.instance() or QApplication([])
    q.setStyleSheet(THEME)
    return q


@pytest.mark.parametrize("width,height", [(620, 530), (470, 420), (430, 390)])
def test_settings_layout(app, width, height):
    dlg = AISettingsDialog(DeepSeekConfig())
    dlg.resize(width, height)
    dlg.show()
    QTest.qWait(40)
    scroll = dlg.findChild(QScrollArea, "settingsScroll")
    footer_buttons = [dlg.findChild(QPushButton, n) for n in ("testBtn", "cancelBtn", "saveBtn")]
    assert dlg.width() == width and dlg.height() == height
    assert scroll.horizontalScrollBar().maximum() == 0
    for button in footer_buttons:
        assert button.isVisible() and button.geometry().bottom() < dlg.height()
        assert dlg.rect().contains(button.geometry())
    assert dlg.findChild(QLabel, "settingsTitle").isVisible()
    for field in [dlg.key_edit, dlg.base_edit, dlg.model_combo, dlg.timeout_spin]:
        assert field.width() >= 125
        scroll.ensureWidgetVisible(field)
        app.processEvents()
        assert field.height() >= 28
    assert dlg.findChild(QLabel, "settingsTip").wordWrap()
    assert "#EAEAEA" in dlg.styleSheet() and "#111111" in dlg.styleSheet()
    assert "#245BDB" not in dlg.styleSheet()
    dlg.close()


def test_settings_mask_validation_status_and_save(app, monkeypatch):
    cfg = DeepSeekConfig()
    network = Mock(side_effect=AssertionError("no network"))
    save = Mock()
    monkeypatch.setattr("core.ai_assistant.DeepSeekClient", network)
    monkeypatch.setattr(DeepSeekConfig, "save", save)
    reload = DeepSeekConfig(api_key="example-test-value", model="test-model", timeout=45)
    monkeypatch.setattr(DeepSeekConfig, "load", lambda: reload)
    dlg = AISettingsDialog(cfg)
    dlg.show()
    dlg.test_btn.click()
    assert dlg.status.isVisible() and "API Key" in dlg.status.text()
    assert not dlg.result()
    network.assert_not_called()
    dlg.key_edit.setText("example-test-value")
    assert dlg.key_edit.echoMode() == QLineEdit.Password
    dlg.show_key.click()
    assert dlg.key_edit.echoMode() == QLineEdit.Normal
    dlg.show_key.click()
    assert dlg.key_edit.echoMode() == QLineEdit.Password
    dlg.base_edit.setText("invalid")
    dlg.test_btn.click()
    assert dlg.status.isVisible() and "Base URL" in dlg.status.text()
    network.assert_not_called()
    dlg.base_edit.setText("https://example.invalid/v1")
    dlg.model_combo.setCurrentText("test-model")
    dlg.timeout_spin.setValue(45)
    dlg.key_edit.setFocus()
    QTest.keyClick(dlg.key_edit, Qt.Key_Return)
    save.assert_not_called()
    dlg.findChild(QPushButton, "saveBtn").click()
    save.assert_called_once()
    assert dlg.result_config is reload and dlg.result() == QDialog.Accepted


def test_env_key_not_copied_to_disk(app, monkeypatch):
    source = DeepSeekConfig(api_key="example-env-key-not-secret", source="env")
    dlg = AISettingsDialog(source)
    assert not dlg.key_edit.text() and dlg._current_config().api_key == source.api_key
    assert source.api_key not in dlg.key_edit.placeholderText()
    saved = []
    monkeypatch.setattr(DeepSeekConfig, "save", lambda cfg: saved.append(cfg.api_key))
    monkeypatch.setattr(DeepSeekConfig, "load", lambda: source)
    dlg.findChild(QPushButton, "saveBtn").click()
    assert saved == [""]


def test_settings_real_assistant_entry(app, tmp_path, monkeypatch):
    monkeypatch.setattr("core.main_window.USER_ROOT", tmp_path)
    monkeypatch.setattr("core.main_window.DATA_DIR", tmp_path / "data")
    monkeypatch.setattr("core.ai_assistant.AISessionLogger", Mock(side_effect=OSError))
    monkeypatch.setattr(DeepSeekConfig, "load", lambda: DeepSeekConfig(prompt_dismissed=True))
    network = Mock(side_effect=AssertionError("no network"))
    monkeypatch.setattr("core.ai_assistant.DeepSeekClient", network)
    w = PreviewWindow(offline=True)
    monkeypatch.setattr(w.serial_protocol, "send_control", Mock(side_effect=AssertionError("offline")))
    ai = AIAssistantDialog(w)
    opened = []
    def inspect(dialog):
        dialog.show()
        app.processEvents()
        assert dialog.findChild(QLabel, "settingsTitle").text() == "AI 设置"
        assert dialog.findChild(QPushButton, "saveBtn").isVisible()
        opened.append(dialog)
        dialog.reject()
        return QDialog.Rejected
    monkeypatch.setattr(AISettingsDialog, "exec_", inspect)
    ai.settings_btn.click()
    assert len(opened) == 1
    network.assert_not_called()
    ai.close()
    w.close()

def test_settings_arrow_controls_remain_interactive(app, monkeypatch):
    from PyQt5.QtWidgets import QStyle, QStyleOptionComboBox, QStyleOptionSpinBox
    dlg = AISettingsDialog(DeepSeekConfig(timeout=60))
    dlg.show()
    QTest.qWait(30)
    spin = dlg.timeout_spin
    opt = QStyleOptionSpinBox()
    spin.initStyleOption(opt)
    up = spin.style().subControlRect(QStyle.CC_SpinBox, opt, QStyle.SC_SpinBoxUp, spin)
    down = spin.style().subControlRect(QStyle.CC_SpinBox, opt, QStyle.SC_SpinBoxDown, spin)
    assert not up.isEmpty() and not down.isEmpty()
    QTest.mouseClick(spin, Qt.LeftButton, pos=up.center())
    assert spin.value() == 61
    QTest.mouseClick(spin, Qt.LeftButton, pos=down.center())
    assert spin.value() == 60
    combo = dlg.model_combo
    opt = QStyleOptionComboBox()
    combo.initStyleOption(opt)
    arrow = combo.style().subControlRect(QStyle.CC_ComboBox, opt, QStyle.SC_ComboBoxArrow, combo)
    assert not arrow.isEmpty()
    opened = []
    original_show_popup = type(combo).showPopup
    def tracked_show_popup(widget):
        opened.append(widget)
        original_show_popup(widget)
    monkeypatch.setattr(type(combo), "showPopup", tracked_show_popup)
    dlg.activateWindow()
    combo.setFocus()
    QTest.qWait(30)
    QTest.mouseClick(combo, Qt.LeftButton, pos=arrow.center())
    QTest.qWait(60)
    # Native Windows can immediately dismiss a popup on focus transfer in a
    # hidden/isolated harness. The actual arrow still must dispatch showPopup.
    assert opened == [combo] or combo.view().isVisible()
    combo.hidePopup()
    before = combo.currentIndex()
    QTest.keyClick(combo, Qt.Key_Down)
    assert combo.currentIndex() != before
    dlg.close()
