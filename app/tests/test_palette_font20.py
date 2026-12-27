"""Central user palette and locally bundled exact Source Han Sans CN Bold."""
import os, re
from pathlib import Path
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt5.QtGui import QFontInfo, QFontDatabase
from PyQt5.QtWidgets import QApplication, QLabel, QPushButton
from core.theme import PALETTE, THEME, DASHBOARD_STYLE, app_font, FONT_FAMILY, FONT_PATH, FONT_WEB_PATH, FONT_LICENSE_PATH, palette_text, is_exact_ui_font
from core.ai_assistant import AISettingsDialog, DeepSeekConfig
from experiment_report.document import embed_report_font, render


def contrast(a,b):
    def luminance(code):
        values = [int(code[i:i+2],16)/255 for i in (1,3,5)]
        linear = [v/12.92 if v<=.04045 else ((v+.055)/1.055)**2.4 for v in values]
        return sum(v*w for v,w in zip(linear,(.2126,.7152,.0722)))
    a,b = sorted((luminance(a),luminance(b)))
    return (b+.05)/(a+.05)


def test_user_palette():
    assert [PALETTE[x] for x in ("paper","carbon","signal")] == ["#EAEAEA","#111111","#D53740"]
    for role in ("carbon","secondary","muted","dim","attention"):
        assert contrast(PALETTE[role], PALETTE["paper"]) >= 4.5
    assert contrast(PALETTE["white"], PALETTE["signal"]) >= 4.5
    assert re.search(r"QPushButton#estop_btn\s*\{[^}]*background-color: #D53740;[^}]*color: #FFFFFF;", DASHBOARD_STYLE)
    assert re.search(r"QPushButton#start_measure_btn, QPushButton#record\s*\{[^}]*background-color: #111111;", DASHBOARD_STYLE)
    assert "#0F766E" not in THEME+DASHBOARD_STYLE


def test_bundled_exact_font_and_settings_widgets():
    q = QApplication.instance() or QApplication([])
    assert FONT_PATH.is_file() and FONT_WEB_PATH.is_file() and FONT_LICENSE_PATH.is_file()
    font = app_font(11)
    assert is_exact_ui_font(font)
    assert "Bold" in QFontDatabase().styles(FONT_FAMILY)
    dlg = AISettingsDialog(DeepSeekConfig())
    dlg.show(); q.processEvents()
    for w in (dlg.findChild(QLabel,"settingsTitle"), dlg.key_edit, dlg.model_combo, dlg.findChild(QPushButton,"saveBtn")):
        info=QFontInfo(w.font())
        assert is_exact_ui_font(w.font()), (w.objectName(),info.family(),info.weight())
    dlg.close()


def test_export_embeds_complete_web_font_and_license():
    html = render([("p","示例")], "html")
    assert FONT_FAMILY in html and "@font-face" not in html
    # Preview stays small while the actual exported document is self-contained.
    exported = embed_report_font(html)
    assert "data:font/woff2;base64," in exported
    assert "SIL Open Font License" in exported
    assert "font-weight:700" in exported
