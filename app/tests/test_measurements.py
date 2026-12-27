import os
from pathlib import Path
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pytest
from PyQt5.QtCore import QPoint, Qt
from PyQt5.QtGui import QFontDatabase, QWheelEvent
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QDialog, QFileDialog, QLabel, QTableWidget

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
    # Windows 的 offscreen 插件可能没有任何字体，空字库会将所有数字按全角计算。
    if os.name == "nt" and not QFontDatabase().families():
        for name in ("msyh.ttc", "msyhbd.ttc", "consola.ttf", "consolab.ttf"):
            QFontDatabase.addApplicationFont(str(Path(os.environ["SystemRoot"]) / "Fonts" / name))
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
    # 独立手填的不完整行不能和导入波形共同平均。
    assert row(w.max_table, 7)[0] == row(w.min_table, 7)[0] == ""
    w._select_mean(1)
    assert row(w.max_table, 7)[0] == "142.7"
    assert row(w.min_table, 7)[0] == "83.5"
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
    QTest.qWait(50)

    for size in [(1366, 720), (1024, 650), (780, 620), (1920, 1080)]:
        w.resize(*size)
        # 跨过窄屏断点时，Qt 会在波形重绘后再更新滚动页的最小高度。
        app.processEvents()
        for _ in range(20):
            if w.record_group_btn.y() > w.max_table.geometry().bottom():
                break
            QTest.qWait(20)
        assert w.canvas.width() > 250
        assert w.analysis_panel.isVisible()
        assert w.alert_label.isVisible()
        assert "不像实验仪器" not in w.alert_label.text()
        for table in w.reading_tables:
            assert table.isVisible()
            header = table.verticalHeader()
            assert header.defaultAlignment() == Qt.AlignLeft | Qt.AlignVCenter
            for r in range(table.rowCount()):
                text_width = header.fontMetrics().horizontalAdvance(table.verticalHeaderItem(r).text())
                assert header.width() - text_width >= 4
            assert table.viewport().rect().contains(table.visualItemRect(table.item(7, 3)))
        assert w.record_group_btn.y() > w.max_table.geometry().bottom()
    assert [len(s.get_offsets()) for s in w.ax.collections] == [4, 3]


@pytest.mark.parametrize("width", [853, 1024])
def test_small_workbench_persistent_tables_and_fixed_controls(window, app, width):
    w = window
    w.resize(width, 533)
    w.show()
    QTest.qWait(50)
    assert not hasattr(w, "ready_sim_btn") and w.ready_import_btn.isVisible()
    w._start_import_playback(*read_waveform(DEMO_REPLAY_CSV), duration_ms=0)
    QTest.qWait(50)
    scroll = w.work_scroll
    viewport = scroll.viewport()
    keys = (w.start_measure_btn, w.stop_measure_btn, w.estop_btn)
    before = [b.mapTo(w, QPoint()) for b in keys]
    assert scroll.horizontalScrollBar().maximum() == 0
    assert w.canvas.isVisible() and w.canvas.height() >= 160
    for table in w.reading_tables:
        assert table.isVisible() and (table.rowCount(), table.columnCount()) == (8, 4)
        top = table.mapTo(viewport, QPoint()).y()
        assert w.canvas.mapTo(viewport, w.canvas.rect().bottomRight()).y() < top
        assert top + table.rowHeight(0) * 2 <= viewport.height()
        assert not table.horizontalScrollBar().maximum() and not table.verticalScrollBar().maximum()
        for r in range(8):
            for c in range(4):
                item = table.item(r, c)
                assert item.textAlignment() == int(Qt.AlignRight | Qt.AlignVCenter)
                assert bool(item.flags() & Qt.ItemIsEditable) == (1 <= r <= 6)
    scroll.ensureWidgetVisible(w.record_group_btn, 0, 8)
    QTest.qWait(50)
    for widget in (*w.reading_tables, w.record_group_btn):
        assert viewport.rect().contains(widget.mapTo(viewport, QPoint()))
        assert viewport.rect().contains(widget.mapTo(viewport, widget.rect().bottomRight()))
    assert before == [b.mapTo(w, QPoint()) for b in keys]


@pytest.mark.parametrize("width", [853, 1024])
def test_workbench_wheel_and_full_width_readings(window, app, width):
    w = window
    w.resize(width, 533)
    w.show()
    QTest.qWait(80)
    scroll = w.work_scroll
    viewport = scroll.viewport()
    top = w._inline_readings.mapTo(viewport, QPoint()).y()
    w._load_waveform_file(str(DEMO_REPLAY_CSV))
    w.finish_replay_btn.click()
    QTest.qWait(150)
    assert w.mode_label.text() == "文件回放"
    assert w._inline_readings.mapTo(viewport, QPoint()).y() == top
    assert w._inline_readings.width() == viewport.width()
    assert w.analysis_panel.height() == w._chart_card.height()
    for label in (*w.analysis_panel.values.values(), w.table_result, w.latest_point_label, w.extrema_label):
        assert label.isVisible() and label.sizeHint().width() <= label.width() + 1
    bar = scroll.verticalScrollBar()
    stop = w.estop_btn.mapTo(w, QPoint())
    limits = w.ax.get_xlim()

    def wheel(target, modifiers=Qt.NoModifier):
        pos = target.rect().center()
        app.sendEvent(target, QWheelEvent(pos, target.mapToGlobal(pos), QPoint(), QPoint(0, -120),
                                          Qt.NoButton, modifiers, Qt.NoScrollPhase, False))

    for target in (w.canvas, w.min_table.viewport(), w.max_table.viewport()):
        bar.setValue(0)
        wheel(target)
        assert bar.value() > 0 and w.ax.get_xlim() == limits
    for _ in range(10):
        wheel(w.max_table.viewport())
    assert bar.value() == bar.maximum()
    assert viewport.rect().contains(w.record_group_btn.mapTo(viewport, w.record_group_btn.rect().bottomRight()))
    assert stop == w.estop_btn.mapTo(w, QPoint())
    record = w.record_group_btn.mapTo(viewport, QPoint())
    w.min_table.item(6, 3).setText("456.7")
    QTest.qWait(100)
    assert not w.record_group_btn.isEnabled()
    assert w.record_group_btn.mapTo(viewport, QPoint()) == record
    bar.setValue(0)
    wheel(w.canvas, Qt.ControlModifier)
    assert w.ax.get_xlim() != limits and bar.value() == 0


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



def test_report_repeated_text_and_ramp_cannot_earn_full_marks(app):
    from experiment_report.ui import ExperimentReportDialog
    from PyQt5.QtWidgets import QTableWidgetItem
    report = ExperimentReportDialog()
    assert not report.input_name.text()
    assert not report.data_table.rowCount()
    assert not report.input_wavelength.text()
    assert report._get_score_summary()["total"] is None
    report.principle_edit.setPlainText("实验目的与实验原理" * 60)
    for i in range(report.equipment_table.rowCount()):
        for j in (1, 3):
            report.equipment_table.setItem(i, j, QTableWidgetItem(report.equip_answer_table.item(i, j).text()))
    report.data_table.setRowCount(20)
    for i in range(20):
        report.data_table.setItem(i, 1, QTableWidgetItem(str(i)))
        report.data_table.setItem(i, 2, QTableWidgetItem(str(90 + i)))
    report.input_wavelength.setText("23.4")
    report.conclusion_edit.setPlainText("实验结果和误差分析" * 40)
    s = report._get_score_summary()
    assert s["total"] < 20 and s["items"][2]["score"] == 0
    assert not report.input_wavelength.text()
    assert s["items"][3]["score"] is None
    report.conclusion_edit.clear()
    assert report._get_score_summary()["total"] == s["total"] - 2
    for ext in ("txt", "md", "html"):
        content = report._generate_report_content("report." + ext)
        assert "手录 · 非实测" in content and "待人工评阅" in content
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
    assert '第 1 次' in w._group_issue()
    w.max_table.item(1, 0).setText('')
    with patch.object(w, '_save_to_excel', side_effect=PermissionError("文件正在使用")):
        w._on_record_group_clicked()
    assert '保存失败' in w.reading_status.text()
    assert not w._data_groups



@pytest.mark.parametrize("distance", [[0, 1, 4, 6, 8], [8, 6, 4, 1, 0], [1, 2, 2, 3, 0]])
def test_raw_polyline_preserves_samples_and_extrema(window, distance):
    w = window
    pressure = [70, 80, 71, 83, 78]
    w._start_import_playback(distance, pressure, list(range(5)), duration_ms=0)
    x, y = w.ax.lines[0].get_data()
    stride = (len(x) - 1) // 4
    assert stride == 1 and len(x) == len(pressure)
    assert w.ax.lines[0].get_markevery() == stride
    np.testing.assert_allclose(x[::stride], np.array(distance) * 10 + 60)
    np.testing.assert_allclose(y[::stride], pressure)
    for i, delta in enumerate(np.diff(pressure)):
        segment = y[i * stride:(i + 1) * stride + 1]
        assert np.all(np.diff(segment) * delta >= 0)
    assert w.voice_data == pressure
    assert w.distance_data == distance
    assert w._extrema == detect_extrema(distance, pressure)


def test_source_labels_distinguish_import_simulation_and_measure(window):
    from core.login_dialog import LoginDialog

    w = window
    assert w.windowTitle() == "温频可控声速测量系统"
    assert all(lbl.text() != "科研版" for lbl in w.findChildren(QLabel))
    login = LoginDialog()
    assert login.windowTitle() == "温频可控声速测量系统 - 登录"
    assert any(lbl.text() == "温频可控声速测量系统" for lbl in login.findChildren(QLabel))
    login.close()

    w._start_import_playback(*read_waveform(DEMO_REPLAY_CSV), duration_ms=0)
    assert w._data_source == "imported"
    assert w.analysis_panel.speed_value[2].text() == "声速"
    assert w.analysis_panel.wave_value[2].text() == "波长 λ"
    assert w.analysis_panel.unc_value[2].text() == "不确定度"
    assert not any("模拟" in label.text() for label in w.findChildren(QLabel) if not label.isHidden())
    assert w.mode_label.text() == "文件回放"
    assert "非实测" in w._report_data_source()
    legend = [txt.get_text() for txt in w.ax.get_legend().get_texts()]
    assert "声压" in legend
    assert "极小值" in legend
    assert "极大值" in legend
    assert not any("实测" in text for text in legend)
    w._clear_data()
    assert w._data_source == "none"
    assert not w.distance_data
    assert len(w.ax.lines) == 0  # Matplotlib ArtistList: assert zero lines, independent of container type

    w.set_simulation_mode(True)
    assert w.start_measure_btn.text() == "开始模拟"
    w.serial_protocol = Mock(is_connected=True)
    w._start_measurement()
    assert w.mode_label.text() == "模拟采集中 · 非实测"
    w.distance_data, w.voice_data, w.time_data = read_waveform(DEMO_REPLAY_CSV)
    w._stop_measurement()
    assert w._data_source == "simulated"
    assert w.analysis_panel.speed_value[2].text() == "模拟声速"
    legend = [txt.get_text() for txt in w.ax.get_legend().get_texts()]
    assert "模拟声压" in legend
    assert "极小值 (模拟)" in legend
    assert not any(text == "实测声压" or text.endswith("(实测)") for text in legend)

    w.set_simulation_mode(False)
    w._start_measurement()
    w.distance_data, w.voice_data, w.time_data = read_waveform(DEMO_REPLAY_CSV)
    w._stop_measurement()
    assert w._data_source == "measured"
    assert w.start_measure_btn.text() == "开始测量"
    assert w.analysis_panel.speed_value[2].text() == "实测声速"
    legend = [txt.get_text() for txt in w.ax.get_legend().get_texts()]
    assert "实测声压" in legend
    assert "极小值 (实测)" in legend


def test_round4_layout_status_icons_and_quality_copy(window, app):
    w = window
    w._start_import_playback(*read_waveform(DEMO_REPLAY_CSV), duration_ms=0)
    w.show()
    app.processEvents()

    rare = ("▾", "▸", "◂", "□")
    assert all(ch not in w._sec_devices.toggle_btn.text() for ch in rare)
    assert not hasattr(w, "readings_toggle_btn")
    assert w.analysis_panel.speed_value[2].text() == "声速"
    assert "不等于" in (w.analysis_panel.quality_value[1].toolTip() or w.analysis_panel.toolTip())
    assert "理论" in (w.analysis_panel.toolTip() or "")

    for size in [(1440, 900), (1280, 800), (1024, 640), (853, 533)]:
        w.resize(*size)
        app.processEvents()
        assert w.estop_btn.isVisible()
        assert w.start_measure_btn.isVisible()
        assert w.chart_title_label.isVisible()
        assert w.analysis_panel.isVisible()
        assert w.analysis_panel.values["speed"].text()
        if size[0] < 1080:
            assert not w._left_scroll.isVisible()
            assert w.device_strip.isVisible()
            assert "小车" in w._strip_labels["cart"].text()
            assert "温控" in w._strip_labels["temp"].text()
            assert "信号源" in w._strip_labels["sig"].text()
            assert w.mode_label.text() == "文件回放"
        else:
            assert w._left_scroll.isVisible()

    w.resize(853, 533)
    app.processEvents()
    w.work_scroll.ensureWidgetVisible(w.record_group_btn, 0, 8)
    app.processEvents()
    assert w.estop_btn.isVisible()
    assert w.canvas.width() > 250
    assert row(w.min_table, 1)[0] == "83.5"
    w.work_scroll.verticalScrollBar().setValue(0)
    app.processEvents()
    assert all(t.isVisible() for t in w.reading_tables)
    assert row(w.min_table, 1)[0] == "83.5"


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

def test_workbench_one_playback_source_and_matching_controls(window, app):
    w = window
    wave = read_waveform(DEMO_REPLAY_CSV)
    w.show()
    w._start_import_playback(*wave, duration_ms=60000)
    w._playback_timer.stop()
    w._playback_tick()
    assert w.mode_label.text() == "回放中"
    assert "回放" not in w.analysis_panel.diag_next.text()
    assert "显示全部" in w.analysis_panel.diag_next.text()
    w.finish_replay_btn.click()
    assert (w.distance_data, w.voice_data, w.time_data) == wave

    def check_controls():
        app.processEvents()
        keys = (w.start_measure_btn, w.stop_measure_btn, w.estop_btn)
        assert {(b.width(), b.height()) for b in keys} == {(112, 44)}
        assert len({b.y() for b in keys}) == 1
        assert all(b.isVisible() and w.rect().contains(b.mapTo(w, b.rect().bottomRight())) for b in keys)

    for size in [(1440, 900), (1080, 768), (853, 533), (760, 520)]:
        w.resize(*size)
        check_controls()
        sources = [l.text() for l in w.findChildren(QLabel) if l.isVisible()
                   and ("回放" in l.text() or "非实测" in l.text())]
        assert sources == ["文件回放"]
        w.work_scroll.ensureWidgetVisible(w.record_group_btn, 0, 8)
        check_controls()
        assert w.mode_label.isVisible() and all(t.isVisible() for t in w.reading_tables)
    assert "非实测" in w._report_data_source()
    w._clear_data()
    w.set_simulation_mode(True)
    w.serial_protocol = Mock(is_connected=True)
    w._start_measurement()
    check_controls()
    assert w.stop_measure_btn.isEnabled() and w.estop_btn.isEnabled()
    w._stop_measurement()
    check_controls()

@pytest.mark.parametrize("size", [(1365, 710), (1280, 666), (1536, 820)])
def test_standard_workbench_fits_without_scroll(window, app, size):
    from core.theme import app_font
    old_font = app.font()
    app.setFont(app_font(11))
    w = window
    try:
        w.resize(*size)
        w.show()
        w._set_motion(False)
        w.settings_btn.setChecked(True)
        QTest.qWait(100)
        sections = (w._sec_devices, w._sec_params, w._sec_position, w._sec_session)
        assert all(not s.meta_label.text() and not s.meta_label.isVisible() for s in sections)
        for stage in ("empty", "single", "mixed"):
            if stage == "single":
                w._load_waveform_file(str(DEMO_REPLAY_CSV))
                w.finish_replay_btn.click()
            if stage == "mixed":
                f = next(DEMO_REPLAY_CSV.parent.glob("2-*.csv"))
                w._load_waveform_file(str(f))
                w.finish_replay_btn.click()
            for rail in (True, False):
                w.settings_btn.setChecked(rail)
                QTest.qWait(100)
                scroll = w.work_scroll
                assert scroll.verticalScrollBar().maximum() == 0
                assert scroll.horizontalScrollBar().maximum() == 0
                for widget in (*w.reading_tables, w.record_group_btn, w.table_result, w.canvas):
                    assert scroll.viewport().rect().contains(widget.mapTo(scroll.viewport(), QPoint()))
                    assert scroll.viewport().rect().contains(widget.mapTo(scroll.viewport(), widget.rect().bottomRight()))
                assert w.estop_btn.isVisible()
                assert all(t.rowCount() == 8 and t.columnCount() == 4 for t in w.reading_tables)
                if rail and size[1] >= 710:
                    assert w._left_scroll.verticalScrollBar().maximum() == 0
    finally:
        app.setFont(old_font)
