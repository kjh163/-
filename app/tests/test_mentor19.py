"""导师核对只读已有 CSV 或明确的离线单元测试输入，不开端口或网络。"""
import os
from pathlib import Path
from unittest.mock import Mock

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt5.QtWidgets import QApplication
from core.ai_context import build_context, local_reading_report
from core.ai_assistant import AIAssistantDialog, DeepSeekConfig
from core.main_window import PreviewWindow
from core.measurements import read_waveform
from experiment_report.ui import ExperimentReportDialog


CSV = Path(__file__).resolve().parents[1] / "collect" / "7-60s-30t-1.5khz-20v.csv"


@pytest.fixture
def bench(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr("core.main_window.USER_ROOT", tmp_path)
    monkeypatch.setattr("core.main_window.DATA_DIR", tmp_path / "data")
    monkeypatch.setattr("core.ai_assistant.AISessionLogger", Mock(side_effect=OSError))
    monkeypatch.setattr(DeepSeekConfig, "load", lambda: DeepSeekConfig(api_key=""))
    network = Mock(side_effect=AssertionError("offline"))
    monkeypatch.setattr("core.ai_assistant.DeepSeekClient", network)
    w = PreviewWindow(offline=True)
    monkeypatch.setattr(w.serial_protocol, "send_control", Mock(side_effect=AssertionError("offline")))
    w._set_motion(False)
    yield w
    network.assert_not_called()
    w.serial_protocol.send_control.assert_not_called()
    w.close()
    w.deleteLater()
    app.processEvents()


def replay(w):
    w._load_waveform_file(str(CSV))
    w.finish_replay_btn.click()


def test_plan_scales_with_settings_and_limit(bench):
    bench.sig_freq_input.setValue(1.0)
    a = build_context(bench)
    assert a["diagnosis"]["stage"] == "实验前规划"
    assert "行程不足" in a["diagnosis"]["next_step"]
    assert "524.2 mm" in "".join(a["advice"])
    bench.sig_freq_input.setValue(2.0)
    b = build_context(bench)
    assert "行程不足" not in b["diagnosis"]["next_step"]
    assert "262.1 mm" in "".join(b["advice"])
    assert not b["trace"] and not bench._min_row_meta


@pytest.mark.parametrize("n,flat,expected", [(4, False, "采样不足"), (30, True, "1 dB"), (58, False, "波谷尚不足")])
def test_running_only_uses_revealed_points(bench, n, flat, expected):
    d, p, t = read_waveform(CSV)
    if flat:
        p = [70.] * len(p)
    bench._start_import_playback(d, p, t)
    bench._playback_timer.stop()
    bench._append_import_points(d, p, t, n)
    c = build_context(bench)
    assert c["point_count"] == n
    assert expected in c["diagnosis"]["next_step"]
    assert f"第 {n} 个采样点" in c["advice"][0]
    assert not c["trace"] and not c["reading_rows"]
    assert "364.00" not in "".join(c["advice"])


def test_physical_samples_table_and_conflict(bench):
    replay(bench)
    c = build_context(bench)
    assert c["trace"][0] == ("#8", "83.5", "70.30", "83.5")
    assert c["formula_chain"]["speed_mps"] == 364.0
    assert c["analysis"]["v_meas_mps"] == 363.19
    assert len(c["trace"]) == 4 and not c["conflict"]
    bench.min_table.item(1, 0).setText("85.0")
    c = build_context(bench)
    assert c["trace"][0][-1] == "85.0"
    assert c["conflict"] == c["diagnosis"]["next_step"]
    assert "第 1 次" in c["conflict"] and "#8" in c["conflict"]
    assert "选点差异" in local_reading_report(c)
    assert bench.voice_data == read_waveform(CSV)[1]


def test_plateau_cites_both_original_indices(bench):
    bench._start_import_playback([0, 1, 2, 3], [80, 60, 60, 80], [0, 1, 2, 3], duration_ms=0)
    c = build_context(bench)
    assert c["trace"] == [("#2–3 中心", "75.0", "60.00", "75.0")]
    assert c["formula_chain"]["row"] is None


def test_report_uses_raw_while_table_keeps_edit(bench, monkeypatch):
    replay(bench)
    bench.min_table.item(1, 0).setText("85.0")

    def inspect(d):
        data = d.get_report_data()
        assert data["calc"]["speed"] == pytest.approx(364.)
        assert data["scoring"]["items"][3]["score"] is None
        assert "仅供练习" in data["scoring"]["scope"]
        for ext in ("html", "txt", "md"):
            out = d._generate_report_content("trace." + ext)
            assert all(x in out for x in ("#8", "70.30", "85.0", "83.5", "采样与读数核对"))
        d.selector.setCurrentIndex(1)
        assert "mentor" not in d.get_report_data()
        assert d.get_report_data()["calc"]["speed"] == pytest.approx(362.5)
        d.accept()

    monkeypatch.setattr(ExperimentReportDialog, "exec_", inspect)
    bench._open_report()


def test_partial_new_wave_does_not_quote_earlier_speed(bench):
    replay(bench)
    bench._start_import_playback([0, 1, 2], [80, 60, 80], [0, 1, 2], duration_ms=0)
    c = build_context(bench)
    assert c["trace"][0][0] == "#2"
    assert "364.00" not in "".join(c["advice"])


def test_offline_evidence_and_no_private_context_in_model_prompt(bench):
    replay(bench)
    d = AIAssistantDialog(bench)
    try:
        text = d.evidence_view.toPlainText()
        assert all(s in text for s in ("第 1 次", "#8", "70.30", "报告建议", "下一步"))
        d.input.setPlainText("如何复核读数")
        d._history.append({"role":"user","content":d.input.toPlainText()})
        outbound = str(d._build_messages())
        assert "测后复核" in outbound and "如何复核读数" in outbound
        assert not any(s in outbound for s in ("#8", "70.30", "83.5", "364.00", "363.19", "447.5"))
        d.local_btn.click()
        assert d.copy_btn.isEnabled() and not d._worker
        bench.min_table.item(1, 0).setText("")
        d._refresh_context()
        assert not d.copy_btn.isEnabled() and "缺失" in d.evidence_view.toPlainText()
    finally:
        d.close()
