"""离线报告验收。所有数值仅为单元测试输入，实测分支仅测试标签。"""
import os
from unittest.mock import Mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import pytest
from PyQt5.QtWidgets import (QApplication, QDialog, QDialogButtonBox, QSpinBox,
                             QFileDialog, QPushButton, QTextBrowser, QTextEdit, QTableWidgetItem)
from PyQt5.QtTest import QSignalSpy
from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QToolButton, QFrame, QLabel

from experiment_report.ui import ExperimentReportDialog
from experiment_report.rubric import calculate, evaluate, DEFAULT

STUDENT = dict(name="单测", student_id="TEST", date="2026-12-26", wave_check="200",
               speed_check="400", **{"class": "mock"})
VALLEYS = [100, 200, 300, 400]
PEAKS = [150, 250, 350, 450]


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def sample(app):
    r = ExperimentReportDialog(distance_data=list(range(0, 51, 5)),
                               voice_data=[5,9,1,9,1,9,1,9,1,9,5],
                               init_reading=0, freq_khz=2, data_source="离线模拟",
                               setting_frequency=3, recorded_condition="30 ℃ · 2 kHz")
    yield r
    r.close()


def test_empty_is_ungraded_and_has_no_chart(app):
    r = ExperimentReportDialog(data_source="实测")
    r.conclusion_edit.setPlainText("任意内容")
    assert r._get_score_summary()["total"] is None
    assert all(x["score"] is None for x in r._get_score_summary()["items"])
    html = r._generate_html()
    assert "暂不计分" in html and "data:image" not in html and "实测 · 形成性反馈" not in html
    r.close()


def test_normal_reproducible_and_never_uses_theory(sample):
    d = sample.get_report_data()["calc"]
    assert d["wave"] == 200 and d["speed"] == 400
    assert d["u"] == pytest.approx((.4**2 + (2*2/3*.1)**2 / 6)**.5)
    assert d["lows"] == VALLEYS
    results = [evaluate(d, "实测", f"{temp} ℃ · 2 kHz", STUDENT, "反思") for temp in (20, 20, 50)]
    assert results[0] == results[1]
    for result in results:
        assert result["total"] == result["maximum"] == 80
        assert result["items"][3]["score"] is None and result["pending"] == 20
        assert all(i["evidence"] and i["action"] for i in result["items"])
    assert sample.get_report_data()["calc"] == d


@pytest.mark.parametrize("kind", ["离线模拟", "导入回放", "合成示例", "来源未知"])
def test_not_a_measured_grade(sample, kind):
    sample.data_source = kind
    for ext in ("md","html","txt"):
        text = sample._generate_report_content("x."+ext)
        assert "仅供练习" in text and "待人工评阅" in text and kind in text
        assert "30 ℃ · 2 kHz" in text and "30 ℃ · 3 kHz" in text
        if kind != "来源未知":
            assert "非实测" in text


@pytest.mark.parametrize("freq", [0, None, -1, "NaN", "inf"])
def test_missing_frequency_does_not_invent_speed(freq):
    d = calculate([], dict(pts=VALLEYS), 0, freq)
    assert d["wave"] == 200 and d["speed"] is None and d["u"] is None


@pytest.mark.parametrize("pts", [[1,2,3], [1,None,3,4], [1,1,2,3], [1,3,2,4]])
def test_missing_or_disordered_cannot_borrow_other_points(pts):
    d = calculate([], dict(pts=pts, max_pts=PEAKS), 0, 2)
    assert not d["wave"] and not d["u"]


def test_bad_gap_reduces_quality_without_adjusting_result():
    d = calculate([], dict(pts=[100, 110, 300, 400], max_pts=PEAKS), 0, 2)
    assert d["speed"] == 400 and d["cv"] > 10
    result = evaluate(d, "实测", "30 ℃ · 2 kHz", STUDENT, "反思")
    item = result["items"][2]
    assert item["score"] == 5 and "复测" in item["action"]
    assert "×" in item["evidence"]
    assert result["items"][0]["score"] == 20  # 缺声压原表


def test_missing_samples_no_shift_or_fitted_fallback(app):
    r = ExperimentReportDialog(distance_data=[1,2,3,4], voice_data=[3,4,float("nan")],
                               fit_result={"wavelength": 22}, data_source="导入回放")
    data = r.get_report_data()
    assert len(data["rows"]) == 4
    assert data["calc"]["valid"] == 2 and data["calc"]["speed"] is None
    assert "未插补" in r._generate_html()
    r.close()


def test_student_checks_against_readings_only(sample):
    sample.wave_check.setText("200.00")
    sample.speed_check.setText("400.00")
    score = sample._get_score_summary()
    assert score["items"][1]["score"] == 25
    sample.speed_check.setText("349.48")
    assert sample._get_score_summary()["items"][1]["score"] == 20
    assert sample.input_speed.text() == "400.00"
    sample.input_score.setText("100")
    assert sample._get_score_summary()["total"] == score["total"] - 5


def test_weight_editor_and_export(sample, monkeypatch):
    def edit(dlg):
        boxes = dlg.findChildren(QSpinBox)
        buttons = dlg.findChild(QDialogButtonBox)
        boxes[0].setValue(35)
        assert not buttons.button(QDialogButtonBox.Ok).isEnabled()
        boxes[3].setValue(10)
        assert buttons.button(QDialogButtonBox.Ok).isEnabled()
        return QDialog.Accepted
    monkeypatch.setattr(QDialog, "exec_", edit)
    sample._adjust_weights()
    assert sample.weights == (35,25,20,10,10)
    assert sample._get_score_summary()["maximum"] == 90
    assert "人工待评　10 分" in sample._generate_html()
    with pytest.raises(ValueError):
        evaluate({}, "", "", {}, "", (30,*DEFAULT[1:]))


def test_preview_matches_actual_export_and_escapes_input(sample, tmp_path, monkeypatch):
    sample.conclusion_edit.setPlainText("观察 <script>坏</script>\n第二行 | 复测")
    sample.input_name.setText("A&B")
    captured = []
    original = QTextBrowser.setHtml
    def capture(view, html):
        captured.append(html)
        original(view, html)
    monkeypatch.setattr(QTextBrowser, "setHtml", capture)
    monkeypatch.setattr(QDialog, "exec_", lambda dlg: QDialog.Accepted)
    sample._preview_report()
    assert "data:image/png;base64," in captured[-1]
    assert "<script>" not in captured[-1] and "A&amp;B" in captured[-1]
    for ext in ("html", "md", "txt"):
        path = tmp_path / ("sample."+ext)
        monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *args: (str(path),""))
        sample._export_report()
        body = path.read_text(encoding="utf-8")
        if ext == "html":
            from experiment_report.document import embed_report_font
            assert body == embed_report_font(captured[-1])
        assert "400.00 m/s" in body and "第二行" in body and "相对距离 / cm" in body
        assert "极小值" in body and "极大值" in body and "仪器分量" in body


def test_print_preserves_rows_formulas_and_evidence(sample):
    before = sample.get_report_data()
    html = sample._generate_html()
    assert "@page" in html and "size:A4 portrait" in html
    assert html.count("<thead>") == html.count("<tbody>") == 3
    raw = html.split('<table class="raw"', 1)[1].split("</tbody>", 1)[0]
    # Three lanes, all samples present in their original order. The empty
    # note column is replaced by an explicit summary, not discarded silently.
    from math import ceil
    from html import unescape
    import re
    assert raw.count("</tr>") == ceil(len(before["rows"]) / 3) + 1
    cells = [unescape(x) for x in re.findall(r"<td[^>]*>(.*?)</td>", raw)]
    height = ceil(len(before["rows"]) / 3)
    records = [cells[(r*3+c)*3:(r*3+c+1)*3] for c in range(3) for r in range(height)]
    assert [rec for rec in records if rec[0]] == [
        [str(i), x or "缺失", y or "缺失"] for i,(x,y,_) in enumerate(before["rows"],1)]
    assert "每组按序号从上到下阅读" in html
    assert "全部数据点均无备注" in html
    assert html.index("极小值") < html.index("原始点连线") < html.index("复算过程")
    assert all(x in html for x in ("λ = 2", "v = fλ", "u(λ)", "u(v)", "待人工评阅"))
    assert all(item["name"] in html for item in before["scoring"]["items"])
    assert sample.get_report_data() == before


@pytest.mark.parametrize("width,height", [(680,500), (1100,760)])
def test_report_fits_window(sample, app, width, height):
    sample.resize(width, height)
    sample.show()
    for view in (sample.summary, sample.score_view):
        sample.tabs.setCurrentWidget(view)
        app.processEvents()
        assert view.horizontalScrollBar().maximum() == 0
        assert "仅供练习" in view.toPlainText()
    assert sample.summary.toPlainText().count("离线模拟") == 1
    assert "离线模拟" in sample.score_view.toPlainText()
    assert sample.adjust.isVisible()


@pytest.mark.parametrize("width", [680, 760, 1100, 1440])
def test_report_tab_spacing_and_source(sample, app, width):
    sample.resize(width, 580)
    sample.show()
    app.processEvents()
    bar = sample.tabs.tabBar()
    assert bar.elideMode() == Qt.ElideNone
    banner = sample.findChild(QFrame, "reportHead")
    assert not any("模拟" in label.text() for label in banner.findChildren(QLabel))
    tools = [b for b in bar.findChildren(QToolButton) if b.isVisible()]
    assert bool(tools) == (width <= 760)
    limit = min([b.x() for b in tools] + [bar.width()])
    for i in range(7):
        sample.tabs.setCurrentIndex(i)
        app.processEvents()
        rect = bar.tabRect(i)
        assert 0 <= rect.left() and rect.right() < limit
        assert rect.height() == bar.tabRect(0).height()
        assert rect.width() >= bar.fontMetrics().horizontalAdvance(bar.tabText(i)) + 48


def test_ai_uses_summary_only_and_cannot_grade(sample, monkeypatch):
    from core.ai_assistant import DeepSeekClient, DeepSeekConfig, DeepSeekWorker
    sample.input_name.setText("机密姓名")
    sample.input_student_id.setText("ID_PRIVATE")
    sample.conclusion_edit.setPlainText("个人草稿")
    before = sample._generate_html()
    monkeypatch.setattr(DeepSeekConfig, "load", lambda: DeepSeekConfig(api_key="mock"))
    chat = Mock(return_value=("独立复测", {}))
    monkeypatch.setattr(DeepSeekClient, "chat", chat)
    start = DeepSeekWorker.start
    signals = []
    def watch(worker):
        signals.append(QSignalSpy(worker.finished))
        start(worker)
    monkeypatch.setattr(DeepSeekWorker, "start", watch)
    def inspect(dlg):
        chat.assert_not_called()
        dlg.findChild(QPushButton).click()
        finished, = signals
        assert len(finished) or finished.wait(3000)
        QApplication.processEvents()
        assert any("独立复测" in box.toPlainText() for box in dlg.findChildren(QTextEdit))
        dlg.accept()
    monkeypatch.setattr(QDialog, "exec_", inspect)
    sample._open_ai_review()
    chat.assert_called_once()
    text = str(chat.call_args)
    assert "离线模拟" in before and "400.0" in before
    assert "复核方法" in text and "人工待评" in text and "不得假定具体结果" in text
    assert "离线模拟" not in text and "400.0" not in text
    assert not any(ch.isdigit() for ch in text)
    assert all(x not in text for x in ("机密姓名","ID_PRIVATE","个人草稿"))
    assert sample._generate_html() == before


def test_group_import_does_not_inherit_measurement_or_drafts(app, tmp_path, monkeypatch):
    from core.main_window import PreviewWindow
    w = PreviewWindow(offline=True)
    path = tmp_path / "mock.csv"
    path.write_text("温度,频率,x1,x2,x3,x4,数据来源\n30,2,100,200,300,400,实测\n35,1,10,40,70,100,模拟\n",
                    encoding="utf-8")
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args: (str(path),""))
    w._import_groups_csv()
    assert len(w._data_groups) == 2
    def check(d):
        assert "模拟" in d.data_source
        assert d.input_speed.text() == "60.00"
        d.wave_check.setText("60")
        d.input_temp.setText("35")
        d.selector.setCurrentIndex(0)
        assert d.input_speed.text() == "400.00"
        assert not d.wave_check.text() and not d.input_temp.text()
        assert "仅供练习" in d._get_score_summary()["scope"]
        text = d._generate_html()
        assert "CSV 导入 · 非实测" in text and "已保存组 1" in text
        assert "工作台六次读数" in text and "数据组未附原始声压" in text
        d.selector.setCurrentIndex(1)
        assert d.wave_check.text() == "60" and d.input_temp.text() == "35"
        d.accept()
    monkeypatch.setattr(ExperimentReportDialog, "exec_", check)
    w._open_report()
    w.close()


def test_five_and_ten_percent_edges_are_inclusive():
    def marks(delta):
        d = calculate([], dict(pts=[0,100-delta,200-delta,300], max_pts=[50,150,250,350]), 0, 2)
        return evaluate(d, "实测", "30 ℃ · 2 kHz", STUDENT, "反思")["items"][2]["score"]
    assert [marks(x) for x in [5,6,10,11]] == [20,15,15,10]

def test_raw_appendix_with_notes_keeps_every_point_and_escapes(sample):
    from html import unescape
    from math import ceil
    import re
    from experiment_report.document import render
    sample.data_table.setItem(1, 3, QTableWidgetItem("保留 <观察> & 原文"))
    data = sample.get_report_data()
    html = sample._generate_html()
    raw = html.split('<table class="raw"', 1)[1].split("</tbody>", 1)[0]
    assert raw.count("</tr>") == ceil(len(data["rows"]) / 2) + 1
    cells = [unescape(x) for x in re.findall(r"<td[^>]*>(.*?)</td>", raw)]
    height = ceil(len(data["rows"]) / 2)
    records = [cells[(r*2+c)*4:(r*2+c+1)*4] for c in range(2) for r in range(height)]
    assert [rec for rec in records if rec[0]] == [
        [str(i), x or "缺失", y or "缺失", note or "—"] for i,(x,y,note) in enumerate(data["rows"],1)]
    assert "保留 &lt;观察&gt; &amp; 原文" in html
    assert "全部数据点均无备注" not in html
    assert sample.get_report_data() == data

@pytest.mark.parametrize("count", [0, 1, 2, 3, 4, 5, 6, 7, 120, 121, 122])
@pytest.mark.parametrize("with_notes", [False, True])
def test_raw_appendix_column_major_boundary_cases(count, with_notes):
    from experiment_report.document import compact_raw
    raw = [["序号","相对距离 / cm","声压 / dB","备注"]] + [
        [str(i+1), f"{i}.123", f"{i}.987", "记录原文" if with_notes and i == 0 else "—"]
        for i in range(count)]
    table, widths, columns, caption = compact_raw(raw)
    lanes = 2 if count and with_notes else 3
    height = (count+lanes-1)//lanes
    assert len(table) == height+1
    assert len(table[0]) == lanes*columns == len(widths)
    for lane in range(lanes):
        expected = raw[1+lane*height:1+(lane+1)*height]
        actual = [row[lane*columns:(lane+1)*columns] for row in table[1:]]
        assert actual == [r[:columns] for r in expected] + [[None]*columns]*(height-len(expected))
    assert f"完整保留 {count} 个原始数据点" in caption
    assert "每组按序号从上到下阅读" in caption
