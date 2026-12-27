"""离线复核。只读历史 CSV，禁止设备连接、模型调用和实际保存。"""

import os
from pathlib import Path
from unittest.mock import Mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt5.QtWidgets import QApplication

from analysis.pipeline import analyze_waveform
from core.ai_context import build_context, format_context
from core.main_window import PreviewWindow
from core.measurements import read_waveform

CSV = Path(__file__).resolve().parents[1] / "collect" / "7-60s-30t-1.5khz-20v.csv"


@pytest.fixture
def window():
    app = QApplication.instance() or QApplication([])
    w = PreviewWindow(offline=True)
    w._save_to_excel = Mock()
    yield w
    w.close()
    w.deleteLater()
    app.processEvents()


def test_period_independent_of_conditions():
    d, p, _ = read_waveform(CSV)
    a = analyze_waveform(d, p, 1500, 30)
    b = analyze_waveform(d, p, 3000, 50)
    assert a["methods"] == b["methods"]
    assert b["v_meas_mps"] == pytest.approx(2 * a["v_meas_mps"])


def test_current_wave_and_previous_rows(window):
    window._load_waveform_file(str(CSV))
    window.import_data_btn.click()
    window.sig_freq_input.setValue(2)
    window._start_import_playback(*read_waveform(CSV), duration_ms=0)
    window.sig_freq_input.setValue(2.5)
    c = build_context(window)
    assert c["reading_rows"][0]["recorded_freq_khz"] == 1.5
    assert c["reading_rows"][1]["recorded_freq_khz"] is None
    assert c["formula_chain"]["row"] == 2
    assert "485.33" in format_context(c)
    assert "估算" in c["formula_chain"]["frequency_note"]
    assert "波形" in format_context(c) and "四点法" in format_context(c)


def test_partial_wave_does_not_reuse_last_speed(window):
    window._start_import_playback(*read_waveform(CSV), duration_ms=0)
    window._start_import_playback([0, 1, 2], [40, 50, 40], [0, 1, 2], duration_ms=0)
    c = build_context(window)
    assert c["formula_chain"]["steps"][4]["value"] == "未记录"
    assert "不足" in c["diagnosis"]["next_step"]


def test_no_stitched_group_from_incomplete_rows(window):
    window.min_table.item(1, 0).setText("10")
    for col in range(1, 4):
        window.min_table.item(2, col).setText(str(10 + 100 * col))
    window._on_record_group_clicked()
    window._save_to_excel.assert_not_called()
    assert "第 1 次" in window.reading_status.text()


def test_cannot_merge_import_with_device_row(window):
    window._start_import_playback(*read_waveform(CSV), duration_ms=0)
    window._set_data_source("measured")
    window._auto_fill_extrema()
    assert [row["source"] for row in build_context(window)["reading_rows"]] == ["imported", "measured"]
    window._on_record_group_clicked()
    window._save_to_excel.assert_not_called()
    assert "来源" in window.reading_status.text()


def test_demo_opens_without_serial_or_table_writes(window):
    window._rebuild_tools_menu()
    assert all("演示" not in a.text() for a in window.tools_menu.actions())
    window._open_offline_demo()  # 只保留内部隔离测试路径
    assert window._demo_dialog.isVisible()
    assert not window.distance_data and not window._min_row_meta
    assert not window.serial_protocol.is_connected


def test_estimate_in_summary_uses_original_settings(window, monkeypatch, tmp_path):
    window.sig_freq_input.setValue(1.5)
    window._start_import_playback(*read_waveform(CSV), duration_ms=0)
    window._on_record_group_clicked()
    window.sig_freq_input.setValue(2)
    out = tmp_path / "summary.txt"
    monkeypatch.setattr("PyQt5.QtWidgets.QFileDialog.getSaveFileName", lambda *a: (str(out), ""))
    window._export_analysis_summary()
    summary = out.read_text(encoding="utf-8")
    assert "导入回放" in summary and "估算" in summary
    assert "1.5 kHz" in summary and "2.0 kHz" not in summary
    assert "四点法" in summary and "U95" in summary


def test_report_keeps_playback_conditions_and_source(window, monkeypatch):
    from experiment_report.ui import ExperimentReportDialog

    window._load_waveform_file(str(CSV))
    window.sig_freq_input.setValue(2)
    window.temp_input.setValue(45)
    window.finish_replay_btn.click()
    window._data_groups.append({"source": "measured", "temp": 45, "freq_khz": 2})
    assert window._analysis_result["frequency_hz"] == 1500
    assert window._row_conditions(1) == (30, 1.5)

    def inspect(report):
        assert report.temperature == 30 and report.freq_khz == 1.5
        assert report.setting_temperature == 45 and report.setting_frequency == 2
        assert "导入回放" in report.data_source and "非实测" in report.data_source
        report.accept()

    monkeypatch.setattr(ExperimentReportDialog, "exec_", inspect)
    window._open_report()


def test_local_review_invalidated_after_edit(window, monkeypatch):
    from core.ai_assistant import AIAssistantDialog, DeepSeekConfig

    monkeypatch.setattr(DeepSeekConfig, "load", lambda: DeepSeekConfig(api_key=""))
    monkeypatch.setattr("core.ai_assistant.AISessionLogger", Mock(side_effect=OSError))
    window._load_waveform_file(str(CSV))
    window.finish_replay_btn.click()
    dlg = AIAssistantDialog(window)
    dlg.local_btn.click()
    assert dlg.copy_btn.isEnabled() and not dlg._worker
    assert "364.00" in dlg.evidence_view.toPlainText()
    window.min_table.item(1, 3).setText("")
    dlg._refresh_context()
    assert "364.00" not in dlg.evidence_view.toPlainText()
    assert not dlg.copy_btn.isEnabled()
    dlg.close()


def test_login_demo_does_not_open_workbench(window, monkeypatch):
    from core.login_dialog import LoginDialog
    from core.main_window import OfflineDemoDialog

    login = LoginDialog()
    show = Mock()
    monkeypatch.setattr(OfflineDemoDialog, "exec_", show)
    assert not hasattr(login, "demo_btn")
    show.assert_not_called()
    assert not login.logged_in_user and not login.result()
    login.close()
