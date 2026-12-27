"""隔离的逐行计算、实验文件和条件编辑测试。测量样本来自项目既有 CSV。"""

from math import sqrt
from pathlib import Path
from statistics import fmean, stdev

import pytest

from core import trials
from core.measurements import detect_extrema, read_waveform


def reading(i=1, **changes):
    row = dict(row=i, temp=30., freq_khz=1.5, source="none",
               pts=[80., 200., 320., 440.], max_pts=[140., 260., 380., None])
    row.update(changes)
    return row


def replay():
    path = Path(__file__).resolve().parents[1] / "collect/7-60s-30t-1.5khz-20v.csv"
    d, p, t = read_waveform(path)
    mins, peaks = detect_extrema(d, p)

    def points(values):
        return ([round(10*x + 60., 1) for x, _ in values] + [None]*4)[:4]

    return reading(source="imported", file_conditions=[30., 1.5],
                   pts=points(mins), max_pts=points(peaks),
                   wave=dict(d=d, p=p, t=t, origin=60.))


def test_six_same_settings_ua_uses_unrounded_individual_speeds():
    rows = [reading(i, freq_khz=1.627, pts=[80., 200., 320., 440.+.1*i]) for i in range(1, 7)]
    assert trials.issue(rows, False) == ""
    grouped, = trials.summarize(rows)
    speeds = [2 * (360 + .1*i) * 1.627 / 3 for i in range(1, 7)]
    assert grouped["n"] == 6
    assert grouped["v_exp"] == round(fmean(speeds), 2)
    assert grouped["uncertainty"] == f"uA {stdev(speeds)/sqrt(6):.4g} m/s"
    assert grouped["max_pts"] == [140., 260., 380., None]


def test_varied_six_nonadjacent_repeats_and_controls():
    rows = [reading(i, temp=t, freq_khz=f) for i, (t, f) in enumerate(
        ((30, 1.5), (35, 1.5), (30, 2), (30, 1.5), (35, 2), (35, 1.5)), 1)]
    problem = trials.issue(rows, False)
    assert "第 2 次" in problem and "温度" in problem and "变条件测量" in problem
    assert not trials.issue(rows, True)
    groups = trials.summarize(rows)
    assert [(g["temp"], g["freq_khz"], g.get("n", 1)) for g in groups] == [
        (30, 1.5, 2), (35, 1.5, 2), (30, 2, 1), (35, 2, 1)]
    assert "不能归因" in trials.comparison(groups)
    assert "固定频率" in trials.comparison(groups[:2])
    assert "固定温度" in trials.comparison([groups[0], groups[2]])
    assert "uncertainty" not in groups[2] and groups[2]["v_exp"] == 480


def test_source_and_condition_basis_never_mix():
    rows = [reading(1, source="measured"), reading(2, source="simulated"),
            reading(3, source="imported", file_conditions=[30., 1.5]),
            reading(4, source="imported", file_conditions=[None, None]),
            reading(5), reading(6, source="measured", history=True)]
    assert "来源" in trials.issue(rows, False)
    assert not trials.issue(rows, True)
    groups = trials.summarize(rows)
    assert len(groups) == 6 and all("uncertainty" not in g for g in groups)
    assert "来源" in trials.comparison(groups)
    assert all("非实测" in g["source"] for g in groups[1:])


def test_same_csv_replayed_with_another_origin_is_not_an_independent_repeat():
    first = replay()
    second = dict(first, row=2, wave=dict(first["wave"], origin=70.),
                  pts=[x+10 for x in first["pts"]])
    assert trials.individual(first)["v_exp"] == 364.
    result, = trials.summarize([first, second])
    assert result["v_exp"] == 364. and "未估计" in result["uncertainty"]


@pytest.mark.parametrize("changes,where", [
    ({"pts": [80, 200, None, 440]}, "极小值第 3 点"),
    ({"max_pts": [150, None, 140, None]}, "极大值第 3 点"),
    ({"pts": [80, 200, 200, 440]}, "极小值第 3 点"),
    ({"pts": [80, 200, 320, float("inf")]}, "极小值第 4 点"),
    ({"freq_khz": 0}, "频率"),
    ({"temp": None}, "温度"),
])
def test_invalid_evidence_never_enters_a_mean(changes, where):
    rows = [reading(), reading(6, **changes)]
    problem = trials.issue(rows, True)
    assert "第 6 次" in problem and where in problem
    with pytest.raises(ValueError, match=where):
        trials.summarize(rows)


def snapshot(*rows):
    return {"format": "sound-speed/1", "mode": 1, "rows": list(rows)}


@pytest.mark.parametrize("changes", [
    {"source": "unknown"}, {"source": "measured"}, {"row": True}, {"temp": True},
    {"pts": [True, 2, 3, 4]}, {"original": []}, {"original": [30, 1.6], "edited": False},
    {"edited": "false"}, {"edited": True}, {"file_conditions": []},
    {"freq_khz": 1.2345}, {"source": "none", "wave": {"d": [1], "p": [2], "t": [0], "origin": 60}},
])
def test_malformed_metadata_is_rejected_before_loading(changes):
    with pytest.raises(ValueError):
        trials.restore(snapshot(reading(**changes)))


def test_restoring_historical_evidence_preserves_file_basis_and_recomputes():
    row = replay()
    row.update(edited=True, original=[30, 1.5], freq_khz=2, v_exp=999.)
    restored, = trials.restore(snapshot(row))
    assert trials.individual(restored)["v_exp"] == 485.33
    assert restored["file_conditions"] == [30, 1.5]
    assert "修订" in trials.source_label(restored)
    device = replay()
    device.update(source="measured", file_conditions=None)
    historic, = trials.restore(snapshot(device))
    assert "非实测" in trials.source_label(historic)
    assert historic["wave"] == row["wave"]


def test_malformed_waveform_or_inconsistent_condition_fails_before_loading():
    for key, bad in (("d", [1]), ("t", []), ("p", None), ("origin", float("nan"))):
        row = replay()
        row["wave"][key] = bad
        with pytest.raises(ValueError):
            trials.restore(snapshot(row))
    row = replay()
    row["file_conditions"][0] = 37
    with pytest.raises(ValueError):
        trials.restore(snapshot(row))
    doc = snapshot(reading(), reading(2, temp=31.))
    doc["mode"] = 0
    with pytest.raises(ValueError):
        trials.restore(doc)


def test_narrow_editor_preserves_original_and_accepts_only_explicit_apply():
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PyQt5.QtCore import Qt
    from PyQt5.QtGui import QFontDatabase
    from PyQt5.QtTest import QTest
    from PyQt5.QtWidgets import QApplication, QWidget, QPushButton, QScrollArea
    from ui.trial_conditions import TrialConditions
    app = QApplication.instance() or QApplication([])
    if os.name == "nt" and not QFontDatabase().families():
        for name in ("msyh.ttc", "msyhbd.ttc", "consola.ttf", "consolab.ttf"):
            QFontDatabase.addApplicationFont(str(Path(os.environ["SystemRoot"]) / "Fonts" / name))
    parent = QWidget()
    parent.resize(760, 520)
    row = replay()
    dlg = TrialConditions(parent, [row], True)
    dlg.setAttribute(Qt.WA_DontShowOnScreen)
    dlg.show()
    app.processEvents()
    field = dlg.fields[1][1]
    field.setFocus()
    field.selectAll()
    QTest.keyClicks(field, "2.000")
    QTest.keyClick(field, Qt.Key_Return)
    app.processEvents()
    assert dlg.isVisible() and dlg.rows[0]["edited"]
    assert row["freq_khz"] == 1.5 and dlg.rows[0]["original"] == [30., 1.5]
    assert dlg.fields[1][2].text() == "485.33"
    assert "1.500" in dlg.fields[1][3].text()
    assert not dlg.findChild(QScrollArea).horizontalScrollBar().maximum()
    buttons = dlg.findChildren(QPushButton)
    assert {(b.width(), b.height()) for b in buttons} == {(104, 44)}
    dlg.findChild(QPushButton, "apply").click()
    assert dlg.result() == dlg.Accepted
    repeat = TrialConditions(parent, dlg.rows, False)
    assert all(f.isReadOnly() for f in repeat.fields[1][:2])
    repeat.close()
    parent.close()
