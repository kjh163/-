"""主窗端到端回归。仅读取项目历史 CSV，全部输出写入临时目录。"""
import csv
import json
import os
from pathlib import Path
from unittest.mock import Mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import pytest
from openpyxl import load_workbook
from PyQt5.QtCore import Qt
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QFileDialog

from core.ai_context import build_context
from core.main_window import PreviewWindow
from core.measurements import read_waveform
from experiment_report.ui import ExperimentReportDialog

COLLECT = Path(__file__).resolve().parents[1] / "collect"
FILES = [next(COLLECT.glob(f"{i}-*.csv")) for i in (7, 2, 8, 25, 3, 27)]


@pytest.fixture
def windows(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr("core.main_window.DATA_DIR", tmp_path)
    monkeypatch.setattr("core.main_window.USER_ROOT", tmp_path)
    blocked = Mock(side_effect=AssertionError("offline"))
    monkeypatch.setattr("core.ai_assistant.DeepSeekClient", blocked)
    pair = [PreviewWindow(offline=True) for _ in range(2)]
    for w in pair:
        monkeypatch.setattr(w.serial_protocol, "send_control", blocked)
        w._set_motion(False)
        w.setAttribute(Qt.WA_DontShowOnScreen)
    yield pair
    for w in pair:
        w.close()
        w.deleteLater()
    app.processEvents()
    blocked.assert_not_called()


def save_and_reopen(w, opened, tmp_path, monkeypatch):
    assert w.record_group_btn.isEnabled()
    w.record_group_btn.click()
    saved, = tmp_path.glob("*.sound.json")
    expected = json.loads(json.dumps(w._trials()))
    assert json.loads(saved.read_text(encoding="utf-8"))["rows"] == expected
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args: (str(saved), ""))
    opened._open_series()
    assert opened.mode_select.currentIndex() == w.mode_select.currentIndex()
    assert opened._trials() == expected
    assert opened._data_groups == w._data_groups
    opened.record_group_btn.click()
    assert list(tmp_path.glob("*.sound.json")) == [saved]


def test_six_csv_mode_switch_reopen_row_click_report_and_exports(windows, tmp_path, monkeypatch):
    w, opened = windows
    for path in FILES:
        w._load_waveform_file(str(path))
        w.finish_replay_btn.click()
    before = w._trials()
    assert len(before) == 6
    for mode in (1, 0, 1):
        w.mode_select.setCurrentIndex(mode)
        assert w._trials() == before
        assert w.record_group_btn.isEnabled() == bool(mode)
        if not mode:
            assert "第 2 次" in w._group_issue() and "频率" in w._group_issue()
    save_and_reopen(w, opened, tmp_path, monkeypatch)
    expected = [(30, 1.5, 2, 364.95), (30, 2, 2, 360.47), (35, 1.5, 1, 367.5), (40, 1.5, 1, 370.6)]
    wb = load_workbook(tmp_path / "experiment_data.xlsx", read_only=True)
    try:
        rows = list(wb.active.values)[1:]
        assert [(r[1], r[2], r[18], r[10]) for r in rows] == expected
        assert all("非实测" in r[17] and bool(r[19]) == (r[18] > 1) for r in rows)
    finally:
        wb.close()
    opened.show()
    QApplication.processEvents()
    for i in reversed(range(6)):
        table = opened.min_table if i % 2 else opened.max_table
        p = table.visualItemRect(table.item(i + 1, 0)).center()
        QTest.mouseClick(table.viewport(), Qt.LeftButton, pos=p)
        assert opened._waveform_row == i + 1
        assert (opened.distance_data, opened.voice_data, opened.time_data) == read_waveform(FILES[i])
    assert opened.min_table.item(7, 0).text() == "95.5"
    assert build_context(opened)["trace"][0] == ("#8", "83.5", "70.30", "83.5")
    out = tmp_path / "history.csv"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *args: (str(out), ""))
    opened._export_csv()
    assert read_waveform(out) == read_waveform(FILES[0])
    with out.open(encoding="utf-8-sig") as stream:
        assert all("非实测" in row["数据来源"] for row in csv.DictReader(stream))

    def inspect(d):
        assert d.selector.count() == 5
        assert d.get_report_data()["calc"]["speed"] == 364
        for ext in ("html", "md", "txt"):
            report = d._generate_report_content("experiment." + ext)
            assert all(s in report for s in ("工作台六次读数", "已保存数据组", "非实测", "待人工评阅", "#8", "70.30"))
        for i, (_, _, _, speed) in enumerate(expected, 1):
            d.selector.setCurrentIndex(i)
            data = d.get_report_data()
            assert round(data["calc"]["speed"], 2) == speed
            assert "仅供练习" in data["scoring"]["scope"]
            assert data["scoring"]["items"][3]["score"] is None
        d.accept()

    monkeypatch.setattr(ExperimentReportDialog, "exec_", inspect)
    opened._open_report()


def test_hand_transcribed_readings_do_not_merge_with_matching_replay(windows, tmp_path, monkeypatch):
    w, opened = windows
    w._load_waveform_file(str(FILES[0]))
    w.finish_replay_btn.click()
    for c in range(4):
        w.min_table.item(2, c).setText(w.min_table.item(1, c).text())
    assert "第 2 次" in w._group_issue() and "来源" in w._group_issue()
    assert not w.record_group_btn.isEnabled()
    w.mode_select.setCurrentIndex(1)
    save_and_reopen(w, opened, tmp_path, monkeypatch)
    assert [g["source"] for g in opened._data_groups] == ["导入回放 · 非实测", "手录 · 非实测"]
    assert all(g["v_exp"] == 364 and "uncertainty" not in g for g in opened._data_groups)
    assert opened._trials()[1]["wave"] is None

