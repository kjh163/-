import os
from pathlib import Path
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pytest
from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QApplication, QDialog, QFileDialog, QTableWidget

from core.main_window import PreviewWindow, THEME
from core.measurements import detect_extrema, read_waveform, make_group

DEMO_REPLAY_CSV = Path(__file__).resolve().parents[1] / "collect/7-60s-30t-1.5khz-20v.csv"


def test_extrema_in_distance_order_and_plateau_center():
    d = np.arange(9)[::-1]
    y = [5, 2, 8, 8, 3, 9, 4, 8, 6]
    lows, highs = detect_extrema(d, y)
    assert lows == [(2, 4), (4, 3), (7, 2)]
    assert highs == [(1, 8), (3, 9), (5.5, 8)]


@pytest.mark.parametrize("values", [[3] * 10, range(10), [1, 1.1, 1, 1.2, 1]])
def test_no_false_extrema(values):
    assert detect_extrema(range(len(values)), values) == ([], [])


def test_invalid_waveform_rows_do_not_shift_columns(tmp_path):
    path = tmp_path / 'sample.csv'
    path.write_text('d,v,t\n1,2,3\n4,bad,6\n7,8,nan\n9,10,11\n')
    assert read_waveform(path) == ([1, 9], [2, 10], [3, 11])


def test_group_uses_only_minima():
    rec = make_group(30, 2, [100, 190, 280, 370], [140, 229, 320, None])
    assert rec['wavelength'] == 180
    assert rec['v_exp'] == 360
    assert rec['max_pts'][-1] is None
    with pytest.raises(ValueError):
        make_group(30, 2, [1, 3, 2, 4], [None] * 4)


@pytest.fixture(scope="module")
def app():
    qt = QApplication.instance() or QApplication([])
    qt.setStyleSheet(THEME)
    return qt


@pytest.fixture
def window(app):
    with patch.object(PreviewWindow, '_init_serial'):
        w = PreviewWindow()
    yield w
    w.close()
    w.deleteLater()
    app.processEvents()


def row(table, n):
    return [table.item(n, c).text() for c in range(4)]


def test_demo_and_averages(window):
    w = window
    w._start_import_playback(*read_waveform(DEMO_REPLAY_CSV), duration_ms=0)
    assert row(w.min_table, 1) == ['83.5', '205.0', '325.9', '447.5']
    assert row(w.max_table, 1) == ['142.7', '263.7', '384.6', '']
    assert row(w.max_table, 7) == row(w.max_table, 1)
    assert w._groups_from_min_table()[0]['max_pts'] == [142.7, 263.7, 384.6, None]
    w._send_estop()
    assert row(w.min_table, 2) == [''] * 4
    w.max_table.item(2, 0).setText('145.31')
    assert row(w.max_table, 7)[0] == '144.0'
    assert row(w.min_table, 7)[0] == '83.5'
    w.max_table.item(2, 0).setText('nan')
    assert row(w.max_table, 2)[0] == '145.3'
    w._clear_data()
    for table in (w.min_table, w.max_table):
        assert all(row(table, r) == [''] * 4 for r in range(1, 8))
    assert not w._min_row_meta


def test_paired_rows_without_overwriting(window):
    w = window
    w.max_table.item(1, 0).setText('80')
    for _ in range(6):
        w._start_import_playback(*read_waveform(DEMO_REPLAY_CSV), duration_ms=0)
    assert row(w.min_table, 1) == [''] * 4
    assert row(w.max_table, 1)[0] == '80.0'
    assert len(w._groups_from_min_table()) == 5
    assert '已满' in w.reading_status.text()


def test_stop_measurement_preserves_previous_runs(window):
    w = window
    w.serial_protocol = Mock(is_connected=True)
    for _ in range(2):
        w._start_measurement()
        w.distance_data, w.voice_data, w.time_data = read_waveform(DEMO_REPLAY_CSV)
        w._stop_measurement()
    assert row(w.min_table, 2)[0] == '83.5'
    assert row(w.max_table, 2)[0] == '142.7'


def test_assistant_offline_readings_and_units(window):
    from core.ai_assistant import AIAssistantDialog
    from core.ai_context import build_context

    window._load_waveform_file(str(DEMO_REPLAY_CSV))
    window.import_data_btn.click()
    context = build_context(window)
    assert context['curve_sample'][0]['x_mm'] == round(window.distance_data[0] * 10 + 60, 2)
    assert len(context['curve_sample']) <= 24
    assert context['max_points_mm'][0] == 142.7
    assert context['reading_rows'][0]['min_mm'][0] == 83.5
    with patch("core.ai_assistant.AISessionLogger", side_effect=OSError):
        dlg = AIAssistantDialog(window)
    dlg.local_btn.click()
    assert "364.00 m/s" in dlg.chat_view.toPlainText()
    assert not dlg._worker
    dlg.close()


def test_old_csv_formats():
    data = Path(__file__).resolve().parents[1] / 'data'
    assert len(PreviewWindow._parse_groups_csv(data / 'data_groups_15.csv')) == 15
    rec, = PreviewWindow._parse_groups_csv(data / 'data_groups.csv')
    assert rec['pts'][0] == 83.5 and rec['temp'] == 30
    assert rec['max_pts'] == [None] * 4


def test_group_export_and_report(window, tmp_path, monkeypatch):
    from PyQt5.QtWidgets import QMessageBox, QComboBox, QPushButton
    from experiment_report.ui import ExperimentReportDialog
    from openpyxl import Workbook, load_workbook

    w = window
    w.sig_freq_input.setValue(1.5)
    w._start_import_playback(*read_waveform(DEMO_REPLAY_CSV), duration_ms=0)
    # 隔离真实实验记录，模拟在旧版工作簿后追加。
    monkeypatch.setattr("core.main_window.DATA_DIR", tmp_path / "data")
    (tmp_path / 'data').mkdir()
    xlsx = tmp_path / 'data' / 'experiment_data.xlsx'
    wb = Workbook()
    wb.active.append(['记录时间'] + [''] * 3 + ['极值点1(mm)'])
    wb.active.append(['旧记录', 30, 2, 2000, 100])
    wb.save(xlsx)
    w._on_record_group_clicked()
    w._on_record_group_clicked()
    assert len(w._data_groups) == 1
    saved = load_workbook(xlsx)
    assert saved.active['E2'].value == 100
    assert saved.active['N3'].value == 142.7
    assert saved.active['Q3'].value is None
    assert saved.active.max_row == 3
    saved.close()

    out = tmp_path / 'export.csv'
    monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *a: (str(out), ''))
    monkeypatch.setattr(QMessageBox, 'information', lambda *a: None)

    def inspect_dialog(dialog):
        table = dialog.findChild(QTableWidget)
        assert table.rowCount() == 1
        assert table.item(0, 7).text() == "142.7"
        w._export_groups_csv(table)
        assert w._parse_groups_csv(out) == w._data_groups
        dialog.findChild(QComboBox).setCurrentIndex(1)
        table.selectRow(0)
        next(b for b in dialog.findChildren(QPushButton) if b.text() == '删除选中行').click()
        assert table.rowCount() == 0
        assert len(w._data_groups) == 1
        dialog.accept()

    monkeypatch.setattr(QDialog, 'exec_', inspect_dialog)
    w._process_data_groups()

    def inspect_report(report):
        report._auto_calc_wavelength()
        assert float(report.input_wavelength.text()) == pytest.approx(24.267)
        report._import_from_experiment()
        assert report.data_table.rowCount() == 7
        assert report._cell_text(1, 3) == '极大值点1'
        report._auto_calc_wavelength()
        assert float(report.input_wavelength.text()) == pytest.approx(24.267)
        assert float(report.input_speed.text()) == pytest.approx(364)
        assert '极大值点3' in report._generate_report_content('report.md')
        report.accept()

    monkeypatch.setattr(ExperimentReportDialog, 'exec_', inspect_report)
    w._open_report()


def test_layout_and_recorded_positions(window, app):
    w = window
    w._start_import_playback(*read_waveform(DEMO_REPLAY_CSV), duration_ms=0)
    w.show()
    for size in [(1366, 720), (1024, 650), (780, 620), (1920, 1080)]:
        w.resize(*size)
        app.processEvents()
        for table in w.reading_tables:
            header = table.verticalHeader()
            assert header.defaultAlignment() == Qt.AlignCenter
            for r in range(table.rowCount()):
                text_width = header.fontMetrics().horizontalAdvance(table.verticalHeaderItem(r).text())
                assert header.width() - text_width >= 24
            rect = table.visualItemRect(table.item(7, 3))
            assert table.viewport().rect().contains(rect)
        assert w.record_group_btn.y() > w.max_table.geometry().bottom()
        assert w.canvas.width() > 250
    assert [len(s.get_offsets()) for s in w.ax.collections] == [4, 3]


def test_stop_playback_and_failed_import_keep_data(window, tmp_path, monkeypatch):
    w = window
    d, p, t = read_waveform(DEMO_REPLAY_CSV)
    w._start_import_playback(d, p, t)
    w._append_import_points(d, p, t, 70)
    w._send_estop()
    w._send_estop()
    assert w._playback is None
    assert row(w.max_table, 1)[0] == '142.7'
    assert w._empty_reading_row(2)
    path = tmp_path / 'bad.csv'
    path.write_text('d,v,t\n1,broken,3\n')
    monkeypatch.setattr(QFileDialog, 'getOpenFileName', lambda *a: (str(path), ''))
    w._import_csv()
    assert w.distance_data == d[:70]
    assert '失败' in w.reading_status.text()


def test_different_conditions_not_averaged_for_record(window):
    w = window
    for freq in [1.5, 2]:
        w.sig_freq_input.setValue(freq)
        w._start_import_playback(*read_waveform(DEMO_REPLAY_CSV), duration_ms=0)
    with patch.object(w, '_save_to_excel') as save:
        w._on_record_group_clicked()
        save.assert_not_called()
    assert [g['freq_khz'] for g in w._groups_from_min_table()] == [1.5, 2]



def test_report_scores_follow_original_rules_and_export(app, monkeypatch):
    from experiment_report.ui import ExperimentReportDialog
    from PyQt5.QtWidgets import QTableWidgetItem
    report = ExperimentReportDialog()
    assert not report.input_name.text()
    assert not report.data_table.rowCount()
    assert not report.input_wavelength.text()
    report._auto_score_and_show()
    assert report._get_score_summary()['total'] == 0
    assert report.score_progress.value() == 0
    assert "得分：19 / 100" in report.comment_edit.toPlainText()
    report._reset_scores()
    report.principle_edit.setPlainText("实验目的与实验原理" * 60)
    for i, answer in enumerate(report.EQUIPMENT_ANSWERS):
        report.equipment_table.setItem(i, 1, QTableWidgetItem(answer['name']))
        report.equipment_table.setItem(i, 3, QTableWidgetItem(report.EQUIPMENT_USAGE_KEYWORDS[i][0]))
    report.data_table.setRowCount(20)
    for i in range(20):
        report.data_table.setItem(i, 1, QTableWidgetItem(str(i)))
        report.data_table.setItem(i, 2, QTableWidgetItem(str(90 + i)))
    report.input_wavelength.setText("23.4")
    report.conclusion_edit.setPlainText("实验结果和误差分析" * 40)
    report._auto_score_and_show()
    assert report._get_score_summary()['total'] == 100
    report.conclusion_edit.clear()
    monkeypatch.setattr(report, '_export_report', lambda: None)
    report._score_and_export()
    assert report.total_score_label.text() == '85.0 / 100'
    assert report.score_progress.value() == 85
    assert '85.0 / 100' in report._generate_report_content('report.txt')
    assert '**85.0**' in report._generate_report_content('report.md')
    assert '85.0 / 100' in report._generate_report_content('report.html')
    report.close()


def test_demo_skip_and_condition_tracking(window):
    w = window
    w._load_waveform_file(str(DEMO_REPLAY_CSV))
    assert w.import_data_btn.text() == '显示全部'
    w.import_data_btn.click()
    assert w.import_data_btn.text() == '导入数据'
    assert row(w.max_table, 1)[0] == '142.7'
    assert w._temp_freq_records == [(30, 1.5)]
    assert w._groups_from_min_table()[0]['v_exp'] == 364
    w.restore_btn.click()
    assert w._did_refresh



def test_calibration_keeps_previous_waveform_and_measurement(window):
    w = window
    w.init_read_input.setText("70.0")
    w._on_init_reading_changed()
    w._start_import_playback(*read_waveform(DEMO_REPLAY_CSV), duration_ms=0)
    w.restore_btn.click()
    assert row(w.max_table, 1)[0] == '152.7'
    assert w.ax.collections[1].get_offsets()[0, 0] == pytest.approx(152.7)
    w._start_import_playback(*read_waveform(DEMO_REPLAY_CSV), duration_ms=0)
    assert row(w.max_table, 2)[0] == '142.7'


def test_peak_only_and_invalid_save(window):
    w = window
    w._start_import_playback([0, 1, 2], [70, 90, 70], [0, 1, 2], duration_ms=0)
    assert row(w.min_table, 1) == [''] * 4
    assert row(w.max_table, 1) == ['70.0', '', '', '']
    w._on_record_group_clicked()
    assert not w._data_groups
    w._start_import_playback(*read_waveform(DEMO_REPLAY_CSV), duration_ms=0)
    with patch.object(w, '_save_to_excel', side_effect=PermissionError("文件正在使用")):
        w._on_record_group_clicked()
    assert '保存失败' in w.reading_status.text()
    assert not w._data_groups



@pytest.mark.parametrize("distance", [[0, 1, 4, 6, 8], [8, 6, 4, 1, 0], [1, 2, 2, 3, 0]])
def test_smooth_line_preserves_samples_and_extrema(window, distance):
    w = window
    pressure = [70, 80, 71, 83, 78]
    w._start_import_playback(distance, pressure, list(range(5)), duration_ms=0)
    x, y = w.ax.lines[0].get_data()
    stride = (len(x) - 1) // 4
    assert stride >= 4
    assert w.ax.lines[0].get_markevery() == stride
    np.testing.assert_allclose(x[::stride], np.array(distance) * 10 + 60)
    np.testing.assert_allclose(y[::stride], pressure)
    for i, delta in enumerate(np.diff(pressure)):
        segment = y[i * stride:(i + 1) * stride + 1]
        assert np.all(np.diff(segment) * delta >= 0)
    assert w.voice_data == pressure
    assert w.distance_data == distance
    assert w._extrema == detect_extrema(distance, pressure)


def test_replay_redraw_updates_line_without_extra_markers(window):
    w = window
    d, p, t = read_waveform(DEMO_REPLAY_CSV)
    w._start_import_playback(d, p, t)
    for n in (1, 2, 10, 30):
        w._append_import_points(d, p, t, n)
        w._draw_chart()
        line, = w.ax.lines
        np.testing.assert_allclose(line.get_ydata()[::line.get_markevery()], p[:n])
    w.import_data_btn.click()
    assert row(w.min_table, 1)[0] == "83.5"
