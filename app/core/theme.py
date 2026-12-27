"""
全局浅色 SaaS 风格主题
声速测量实验上位机 - 专业数据面板风格
"""

# Central palette used by Qt, plots, exported documents and custom paint controls.
# Paper/Carbon/Signal are the requested brand anchors. Other roles are neutral
# shades or subdued signal derivatives; only emergency stop/signal use bright red.
import re
import logging
from pathlib import Path

FONT_FAMILY = 'Source Han Sans CN'
FONT_FAMILY_ALIASES = frozenset((FONT_FAMILY, '思源黑体 CN'))
FONT_DIRECTORY = Path(__file__).resolve().parents[1] / 'packaging' / 'fonts'
FONT_PATH = FONT_DIRECTORY / 'SourceHanSansCN-Bold.otf'
FONT_WEB_PATH = FONT_DIRECTORY / 'SourceHanSansCN-Bold.woff2'
FONT_LICENSE_PATH = FONT_DIRECTORY / 'LICENSE.txt'

PALETTE = {'paper': '#EAEAEA', 'carbon': '#111111', 'signal': '#D53740', 'surface': '#F7F7F7', 'white': '#FFFFFF', 'field': '#FCFCFC', 'secondary': '#444444', 'muted': '#606060', 'dim': '#646464', 'border': '#CCCCCC', 'border_soft': '#DDDDDD', 'border_dark': '#B5B5B5', 'hover': '#E2E2E2', 'selection': '#D8D8D8', 'disabled': '#DEDEDE', 'dark_panel': '#202020', 'dark_hover': '#333333', 'dark_edge': '#494949', 'on_dark': '#F7F7F7', 'on_dark_muted': '#D6D6D6', 'on_dark_dim': '#B0B0B0', 'primary_hover': '#303030', 'primary_pressed': '#050505', 'attention': '#9E2B34', 'attention_bg': '#F4E2E3', 'attention_edge': '#D9A6AA', 'signal_hover': '#B72A32', 'signal_pressed': '#97232A', 'plot_max': '#666666', 'grid': '#D8D8D8', 'light_gray': '#F1F1F1', 'device_pending': '#696969', 'device_connected': '#4A4A4A', 'device_fault': '#9E2B34'}

_PALETTE_TOKEN = re.compile(r"@([a-z_]+)@")

def palette_text(value: str) -> str:
    """Resolve semantic color tokens in Qt/CSS/HTML or a single color value."""
    return _PALETTE_TOKEN.sub(lambda match: FONT_FAMILY if match.group(1) == 'font' else PALETTE[match.group(1)], value)


_font_id = None
_matplotlib_configured = False

def install_ui_font():
    """Register the bundled Adobe CN Bold face locally for this application."""
    global _font_id
    from PyQt5.QtGui import QFontDatabase
    families = QFontDatabase.applicationFontFamilies(_font_id) if _font_id is not None and _font_id >= 0 else []
    if not set(families).intersection(FONT_FAMILY_ALIASES):
        _font_id = QFontDatabase.addApplicationFont(str(FONT_PATH))
        families = QFontDatabase.applicationFontFamilies(_font_id) if _font_id >= 0 else []
    if not set(families).intersection(FONT_FAMILY_ALIASES):
        logging.getLogger(__name__).warning("Bundled Source Han Sans CN Bold unavailable: %s", FONT_PATH.name)
        return "Microsoft YaHei"
    return FONT_FAMILY


def app_font(size=11):
    from PyQt5.QtGui import QFont
    font = QFont(install_ui_font(), size, QFont.Bold)
    return font


def is_exact_ui_font(font):
    """Qt on Chinese Windows reports the localized family name of this face."""
    from PyQt5.QtGui import QFontInfo, QFont
    info = QFontInfo(font)
    return info.family() in FONT_FAMILY_ALIASES and info.weight() == QFont.Bold


def configure_matplotlib_font():
    """Use the bundled exact face, not a system-dependent fallback."""
    global _matplotlib_configured
    from matplotlib import rcParams, font_manager
    if not _matplotlib_configured and FONT_PATH.is_file():
        font_manager.fontManager.addfont(str(FONT_PATH))
        _matplotlib_configured = True
    rcParams['font.family'] = [FONT_FAMILY] if _matplotlib_configured else ["Microsoft YaHei"]
    rcParams['font.sans-serif'] = [FONT_FAMILY, "Microsoft YaHei", "DejaVu Sans"]
    rcParams['font.weight'] = "bold"
    rcParams['axes.labelweight'] = "bold"
    rcParams['axes.titleweight'] = "bold"


def mpl_font(size=9):
    from matplotlib.font_manager import FontProperties
    configure_matplotlib_font()
    return FontProperties(fname=str(FONT_PATH), size=size, weight="bold") if FONT_PATH.is_file() else FontProperties(family="Microsoft YaHei", size=size, weight="bold")


THEME = palette_text("""
/* ═══ 全局 ═══ */
QMainWindow {
    background-color: @paper@;
}

QWidget {
    background-color: transparent;
    color: @carbon@;
    font-family:Source Han Sans CN;
    font-size: 13px;
    font-weight:bold;
}

/* 独立对话框必须自带浅底，否则透明背景会落成黑底，深色文字无法阅读 */
QDialog {
    background-color: @paper@;
    color: @carbon@;
    font-family:Source Han Sans CN;
    font-size: 13px;
}
QDialog QLabel {
    color: @carbon@;
    font-size: 13px;
}

/* ═══ 卡片容器 ═══ */
QGroupBox {
    background-color: @white@;
    border: 1px solid @border@;
    border-radius: 8px;
    margin-top: 0;
    padding: 16px 12px 12px 12px;
    font-weight:bold;
    font-size: 14px;
    color: @carbon@;
}

QGroupBox::title {
    subcontrol-origin: padding;
    subcontrol-position: top left;
    left: 14px;
    top: 6px;
    padding: 2px 8px;
    color: @carbon@;
    background-color: @white@;
    font-size: 13px;
}

/* ═══ 按钮 ═══ */
QPushButton {
    background-color: @white@;
    border: 1px solid @border@;
    border-radius: 6px;
    padding: 3px 16px;
    color: @carbon@;
    font-size: 13px;
    min-height: 20px;
}

QPushButton:hover {
    background-color: @hover@;
    border-color: @carbon@;
}

QPushButton:pressed {
    background-color: @border@;
}

QPushButton:disabled {
    background-color: @paper@;
    border-color: @border@;
    color: @carbon@;
}

/* ═══ 下拉框 ═══ */
QComboBox {
    background-color: @white@;
    border: 1px solid @border@;
    border-radius: 6px;
    padding: 1px 10px;
    color: @carbon@;
    min-height: 20px;
    font-size: 13px;
}

QComboBox:hover {
    border-color: @carbon@;
}

QComboBox::drop-down {
    subcontrol-origin: padding;
    subcontrol-position: top right;
    width: 20px;
    border-left: 1px solid @border@;
    background-color: @paper@;
    border-top-right-radius: 6px;
    border-bottom-right-radius: 6px;
}

QComboBox QAbstractItemView {
    background-color: @white@;
    border: 1px solid @border@;
    border-radius: 6px;
    selection-background-color: @hover@;
    selection-color: @carbon@;
    outline: none;
}

/* ═══ 输入框 ═══ */
QLineEdit, QSpinBox, QDoubleSpinBox {
    background-color: @paper@;
    border: 1px solid @border@;
    border-radius: 6px;
    padding: 1px 8px;
    color: @carbon@;
    font-family:Source Han Sans CN;
    font-size: 13px;
    min-height: 20px;
}

QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus {
    border-color: @carbon@;
    background-color: @white@;
}

/* ═══ 表格 ═══ */
QTableWidget {
    background-color: @white@;
    border: 1px solid @border@;
    border-radius: 6px;
    gridline-color: @border@;
    selection-background-color: @hover@;
    selection-color: @carbon@;
    font-family:Source Han Sans CN;
    font-size: 13px;
    color: @carbon@;
}

QTableWidget::item {
    padding: 5px 6px;
}

QHeaderView::section {
    background-color: @paper@;
    border: none;
    border-bottom: 1px solid @border@;
    border-right: 1px solid @border@;
    padding: 6px 8px;
    color: @carbon@;
    font-weight:bold;
    font-size: 13px;
}

/* ═══ 文本编辑 ═══ */
QTextEdit {
    background-color: @paper@;
    border: 1px solid @border@;
    border-radius: 6px;
    padding: 8px;
    color: @carbon@;
    font-family:Source Han Sans CN;
    font-size: 12px;
}

/* ═══ 分割条 ═══ */
QSplitter::handle {
    background-color: @border@;
}

QSplitter::handle:horizontal {
    width: 1px;
}

QSplitter::handle:vertical {
    height: 1px;
}

QSplitter::handle:hover {
    background-color: @carbon@;
}

/* ═══ 标签 ═══ */
QLabel {
    color: @carbon@;
    font-size: 12px;
}

/* ═══ 滚动条 ═══ */
QScrollBar:vertical {
    background-color: @paper@;
    width: 8px;
    border-radius: 4px;
}

QScrollBar::handle:vertical {
    background-color: @border@;
    min-height: 20px;
    border-radius: 4px;
    margin: 2px;
}

QScrollBar::handle:vertical:hover {
    background-color: @border_dark@;
}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0;
}

QScrollBar:horizontal {
    background-color: @paper@;
    height: 8px;
    border-radius: 4px;
}

QScrollBar::handle:horizontal {
    background-color: @border@;
    min-width: 20px;
    border-radius: 4px;
    margin: 2px;
}

QScrollBar::handle:horizontal:hover {
    background-color: @border_dark@;
}

QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
    width: 0;
}

/* ═══ 复选框 ═══ */
QCheckBox {
    color: @carbon@;
    spacing: 6px;
}

QCheckBox::indicator {
    width: 16px;
    height: 16px;
    border: 1px solid @border@;
    border-radius: 3px;
    background-color: @white@;
}

QCheckBox::indicator:checked {
    background-color: @carbon@;
    border-color: @carbon@;
}

/* ═══ 提示框 ═══ */
QToolTip {
    background-color: @white@;
    border: 1px solid @border@;
    border-radius: 6px;
    color: @carbon@;
    padding: 4px 8px;
}

/* ═══ 消息框（QMessageBox）═══
   全局 QWidget 背景是 transparent，QMessageBox 若不单独设背景会渲染成黑底，
   深色文字看不清。这里显式给白底 + 深色文字。 */
QMessageBox {
    background-color: @white@;
}
QMessageBox QLabel {
    color: @carbon@;
    font-size: 13px;
}
QMessageBox QPushButton {
    min-width: 64px;
    padding: 3px 14px;
}
""")

# ── 公共样式辅助函数 ──

def btn_style(extra=""):
    return palette_text(f"""
        QPushButton {{
            background-color: @white@;
            border: 1px solid @border@;
            border-radius: 6px;
            color: @carbon@;
            font-size: 12px;
            padding: 2px 8px;
            {extra}
        }}
        QPushButton:hover {{ background-color: @hover@; border-color: @carbon@; }}
        QPushButton:disabled {{ background-color: @paper@; color: @carbon@; }}
    """)

def accent_btn_style(bg_color=palette_text("@white@"), border_color=palette_text("@border@"), text_color=palette_text("@carbon@"), hover_color=palette_text("@paper@")):
    return palette_text(f"""
        QPushButton {{
            background-color: {bg_color};
            border: 1px solid {border_color};
            border-radius: 6px;
            color: {text_color};
            font-size: 12px;
            font-weight:bold;
            padding: 2px 8px;
        }}
        QPushButton:hover {{ background-color: {hover_color}; }}
        QPushButton:disabled {{ background-color: @paper@; color: @carbon@; }}
    """)

def primary_btn_style():
    return palette_text("""
        QPushButton {
            background-color: @carbon@;
            border: none;
            border-radius: 6px;
            color: @white@;
            font-size: 13px;
            font-weight:bold;
            padding: 6px 16px;
        }
        QPushButton:hover { background-color: @primary_hover@; }
        QPushButton:pressed { background-color: @primary_pressed@; }
        QPushButton:disabled { background-color: @disabled@; color: @muted@; }
    """)

def success_btn_style():
    return palette_text("""
        QPushButton {
            background-color: @carbon@;
            border: none;
            border-radius: 6px;
            color: @white@;
            font-size: 13px;
            font-weight:bold;
            padding: 6px 16px;
        }
        QPushButton:hover { background-color: @primary_hover@; }
        QPushButton:pressed { background-color: @primary_pressed@; }
        QPushButton:disabled { background-color: @border@; color: @white@; }
    """)

def danger_btn_style():
    return palette_text("""
        QPushButton {
            background-color: @signal@;
            border: none;
            border-radius: 6px;
            color: @white@;
            font-size: 13px;
            font-weight:bold;
            padding: 6px 16px;
        }
        QPushButton:hover { background-color: @signal_hover@; }
        QPushButton:pressed { background-color: @attention@; }
        QPushButton:disabled { background-color: @border@; color: @white@; }
    """)

card_qss = palette_text("""
    QFrame {
        background-color: @white@;
        border: 1px solid @border@;
        border-radius: 8px;
    }
""")

lbl_qss = palette_text("color: @carbon@; font-size: 11px; font-weight:bold;")
val_qss = palette_text("color: @carbon@; font-size: 15px; font-weight:bold;")


# 仅应用于测量工作区，避免影响报告和助手等独立窗口。
DASHBOARD_STYLE = palette_text("""
/* 暖米色工作台：深石墨顶栏，深青为唯一强调色 */
QWidget#workspace {
    background-color: @paper@;
    font-family:Source Han Sans CN;
    color: @carbon@;
}

/* 墨色单行顶栏 */
QFrame#masthead {
    background: @carbon@;
    border: none;
}
QFrame#masthead QLabel#appTitle {
    color: @paper@;
    font-size: 17px;
    font-weight:bold;
    letter-spacing: 0.2px;
}
QFrame#masthead QLabel#modeBadge {
    color: @on_dark_muted@;
    background-color: @dark_hover@;
    border: none;
    border-radius: 8px;
    padding: 0 12px;
    font-size: 12px;
    font-weight:bold;
}
QFrame#masthead QLabel#editionBadge {
    color: @on_dark_muted@;
    background-color: @dark_hover@;
    border: 1px solid @dark_edge@;
    border-radius: 6px;
    padding: 2px 7px;
    font-size: 12px;
    font-weight:bold;
}
QFrame#masthead QPushButton {
    background: @dark_panel@;
    border: 1px solid transparent;
    border-radius: 6px;
    color: @on_dark@;
    padding: 0;
    font-size: 13px;
    font-weight:bold;
}
QFrame#masthead QPushButton:hover { background: @dark_hover@; }
QFrame#masthead QPushButton:focus { border-color: @on_dark_dim@; }
QFrame#masthead QPushButton:pressed { background: @dark_hover@; }
QFrame#masthead QPushButton#topSecondary::menu-indicator { image: none; width: 0; }
QTabBar#seriesMode::tab, QPushButton#seriesButton {
    font:bold 13px Source Han Sans CN;
    height: 30px;
    padding: 0 8px;
    border: 1px solid transparent;
    color: @carbon@;
    background: @surface@;
    border-radius: 6px;
}
QTabBar#seriesMode::tab { width:78px; }
QTabBar#seriesMode::tab:first { border-top-right-radius:0; border-bottom-right-radius:0; }
QTabBar#seriesMode::tab:last { border-top-left-radius:0; border-bottom-left-radius:0; }
QTabBar#seriesMode::tab:hover, QPushButton#seriesButton:hover { background: @hover@; }
QTabBar#seriesMode::tab:selected {background:@selection@; color:@carbon@; font-weight:bold; border-bottom:2px solid @signal@;}
QTabBar#seriesMode::tab:focus, QPushButton#seriesButton:focus { border-color:@carbon@; }
QPushButton#seriesButton:pressed { background:@selection@; }
QPushButton#seriesButton:disabled {background:@border_soft@; color:@muted@;}
QScrollArea#settingsScroll,
QScrollArea#settingsScroll > QWidget,
QScrollArea#settingsScroll QWidget#qt_scrollarea_viewport {
    background-color: @surface@;
    border: none;
}
QFrame#settings {
    background-color: @surface@;
    border: none;
}
QFrame#settings QLabel {
    color: @carbon@;
    font-size: 12px;
}
QFrame#settings QLabel#channelName {
    color: @carbon@;
    font-size: 13px;
    font-weight:bold;
}
QFrame#settings QLabel#channelHint {
    color: @muted@;
    font-size: 12px;
}
QFrame#settings QLabel#channelStatus {
    color: @secondary@;
    font-size: 12px;
    font-weight:bold;
}
QFrame#settings QLabel#mutedHint {
    color: @muted@;
    font-size: 12px;
}
QFrame#settings QPushButton#sectionToggle {
    background-color: transparent;
    border: none;
    border-radius: 6px;
    color: @carbon@;
    font-size: 13px;
    font-weight:bold;
    text-align: left;
    padding: 8px 4px;
}
QFrame#settings QPushButton#sectionToggle:hover {
    background-color: @light_gray@;
    color: @carbon@;
}
QFrame#settings QLabel#sectionMeta {
    color: @secondary@;
    font-size: 12px;
    font-weight:bold;
}
QFrame#settings QLabel#railNote {
    color: @secondary@;
    font-size: 12px;
    padding-top: 4px;
}
QFrame#settings QPushButton {
    background-color: @field@;
    color: @carbon@;
    border: 1px solid @border@;
}
QFrame#settings QPushButton:hover {
    background-color: @light_gray@;
    border-color: @border_dark@;
    color: @carbon@;
}
QFrame#settings QPushButton#subtleBtn,
QFrame#settings QPushButton#connect_btn {
    background-color: @paper@;
    color: @carbon@;
    border: 1px solid @border@;
    font-weight:bold;
}
QFrame#settings QPushButton#subtleBtn:hover,
QFrame#settings QPushButton#connect_btn:hover {
    background-color: @paper@;
    border-color: @border_dark@;
    color: @carbon@;
}
QFrame#settings QLineEdit,
QFrame#settings QComboBox,
QFrame#settings QDoubleSpinBox,
QFrame#controls QSpinBox {
    color: @carbon@;
    background-color: @white@;
    border: 1px solid @border@;
    padding: 4px 8px;
    border-radius: 6px;
    font-family:Source Han Sans CN;
    font-size: 13px;
    min-height: 24px;
}
QFrame#settings QComboBox {
    font-family:Source Han Sans CN;
    font-size: 12px;
}
QFrame#settings QComboBox QAbstractItemView {
    background-color: @white@;
    color: @carbon@;
    selection-background-color: @hover@;
    selection-color: @carbon@;
}
QFrame#settings QLineEdit:focus,
QFrame#settings QComboBox:focus,
QFrame#settings QDoubleSpinBox:focus,
QFrame#controls QSpinBox:focus {
    background-color: @white@;
    border-color: @carbon@;
}
QFrame#settings QPushButton#connect_btn:focus, QFrame#settings QPushButton#subtleBtn:focus {
    border-color: @carbon@;
}
QFrame#settings QPushButton#connect_btn:pressed, QFrame#settings QPushButton#subtleBtn:pressed {
    background:@selection@;
}
QFrame#settings QLineEdit:read-only {
    background-color: @light_gray@;
    color: @carbon@;
    border-color: @border@;
}

/* 主工作区：暖白平面，少卡片叠层 */
QWidget#workspace {
    background-color: @paper@;
}
QFrame#panel, QFrame#analysisPanel, QFrame#readingPanel {
    background-color: @surface@;
    border: none;
    border-radius: 12px;
}
QScrollArea#workScroll {
    background: @paper@;
    border: none;
}
QLabel#tableResult {
    color: @carbon@;
    font-size: 13px;
    font-weight:bold;
}
QLabel#startLead {
    color: @secondary@;
    font-size: 13px;
}
QPushButton#emptyAction {
    color: @carbon@;
    background: transparent;
    border: 1px solid transparent;
    padding: 4px 8px;
    min-height: 34px;
    font-weight:bold;
}
QPushButton#emptyAction:hover, QPushButton#emptyAction:focus {
    background: @hover@;
}
QFrame#readingPanel QPushButton#record {
    min-height: 34px;
}
QLabel#readingsHeading {
    color: @carbon@;
    font-size: 15px;
    font-weight:bold;
}
QLabel#readingsMeta {
    color: @secondary@;
    font-size: 12px;
}
QLabel#minTableTitle {
    color: @carbon@;
    font-size: 13px;
    font-weight:bold;
}
QLabel#maxTableTitle {
    color: @secondary@;
    font-size: 13px;
    font-weight:bold;
}

/* 顶部实测结果条（等宽数字防抖动） */
QFrame#metricTile {
    background: transparent;
    border: none;
}
QLabel#sourceLine {
    color: @muted@;
    font-size: 12px;
    font-weight:bold;
}
QLabel#emptyTitle {
    color: @carbon@;
    font-size: 15px;
    font-weight:bold;
}
QLabel#conditionTitle {
    color: @secondary@;
    font-size: 12px;
    font-weight:bold;
}
QLabel#conditionCaption {
    color: @secondary@;
    font-size: 12px;
}
QLabel#conditionValue {
    color: @carbon@;
    font-family:Source Han Sans CN;
    font-size: 13px;
    font-weight:bold;
}
QLabel#metricCaption {
    color: @secondary@;
    font-size: 13px;
    font-weight:bold;
}
QLabel#metricValue {
    color: @carbon@;
    font-family:Source Han Sans CN;
    font-size: 15px;
    font-weight:bold;
}
QLabel#metricValuePrimary {
    color: @carbon@;
    font-family:Source Han Sans CN;
    font-size: 17px;
    font-weight:bold;
}
QLabel#metricValueUnc {
    color: @carbon@;
    font-family:Source Han Sans CN;
    font-size: 15px;
    font-weight:bold;
}
QLabel#metricValueRef {
    color: @secondary@;
    font-family:Source Han Sans CN;
    font-size: 15px;
    font-weight:bold;
}
QLabel#diagnosisTitle {
    color: @carbon@;
    font-size: 13px;
    font-weight:bold;
}
QLabel#diagnosisText {
    color: @secondary@;
    font-size: 13px;
}
QLabel#diagnosisSource {
    color: @carbon@;
    font-size: 12px;
    font-weight:bold;
}
QLabel#metricHint {
    color: @secondary@;
    font-size: 12px;
}
QLabel#metricSub {
    color: @muted@;
    font-family:Source Han Sans CN;
    font-size: 12px;
}


/* 离线模拟数据标识徽章（克制琥珀提示色，不与主蓝或急停红冲突） */
QLabel#simBadge {
    color: @muted@;
    font-size: 12px;
    font-weight:bold;
}
QLabel#importBadge {
    color: @muted@;
    background-color: @light_gray@;
    border: 1px solid @border@;
    border-radius: 6px;
    padding: 2px 8px;
    font-size: 12px;
    font-weight:bold;
}
QLabel#measuredBadge {
    color: @carbon@;
    background-color: @hover@;
    border: 1px solid @border_dark@;
    border-radius: 6px;
    padding: 2px 8px;
    font-size: 12px;
    font-weight:bold;
}

/* 收起左栏后的三路设备概要，状态与数据来源、运行状态分开显示 */
QFrame#deviceStrip {
    background: transparent;
    border: none;
}
QLabel#stripChannel {
    color: @secondary@;
    font-size: 13px;
}

/* 图表标题与实时点位 */
QLabel#chartTitle {
    color: @carbon@;
    font-size: 15px;
    font-weight:bold;
}
QLabel#latestPoint {
    color: @secondary@;
    font-family:Source Han Sans CN;
    font-size: 12px;
}

/* 状态提示条 */
QLabel#alertBar {
    color: @secondary@;
    background: transparent;
    font-size: 12px;
    padding: 0;
}

/* 底部控制栏 */
QFrame#controls {
    background-color: @surface@;
    border: none;
}

/* 按钮层级：默认次要描边按钮 */
QPushButton {
    background-color: @surface@;
    color: @carbon@;
    border: 1px solid @border@;
    border-radius: 6px;
    font-size: 13px;
    font-weight:bold;
    padding: 4px 8px;
}
QPushButton:hover {
    background-color: @paper@;
    border-color: @border_dark@;
}
QPushButton:pressed {
    background-color: @border_soft@;
}
QPushButton:focus {
    border-color: @carbon@;
}

/* 弱化次要按钮 */
QPushButton#subtleBtn {
    background-color: @surface@;
    color: @secondary@;
    border: 1px solid @border@;
    font-size: 13px;
    padding: 4px 8px;
}
QPushButton#subtleBtn:hover {
    background-color: @paper@;
    border-color: @border_dark@;
    color: @carbon@;
}
QPushButton#subtleBtn:checked {
    background-color: @hover@;
    border-color: @carbon@;
    color: @carbon@;
}

/* 主操作：深青，只给已具备条件的开始与记录整组 */
QPushButton#start_measure_btn, QPushButton#record {
    background-color: @carbon@;
    border: 1px solid @carbon@;
    color: @surface@;
    font-weight:bold;
    padding: 4px 8px;
    font-size: 15px;
}
QFrame#controls QPushButton#start_measure_btn,
QFrame#controls QPushButton#stop_measure_btn,
QFrame#controls QPushButton#estop_btn {
    min-height: 34px;
    padding: 4px 8px;
    font-size: 15px;
}
QFrame#controls QSpinBox, QFrame#controls QPushButton#direction, QFrame#controls QPushButton#subtleBtn {
    min-height: 22px;
    padding: 4px 8px;
}
QPushButton#start_measure_btn:hover, QPushButton#record:hover {
    background-color: @primary_hover@;
    border-color: @primary_hover@;
}
QPushButton#record:disabled {
    background-color: @border_soft@;
    border: 1px solid @border@;
    color: @muted@;
}
QPushButton#start_measure_btn:pressed, QPushButton#record:pressed {
    background-color: @primary_pressed@;
}
QPushButton#start_measure_btn[blocked="true"] {
    background-color: @paper@;
    border: 1px solid @border@;
    color: @secondary@;
    font-weight:bold;
}
QPushButton#start_measure_btn[blocked="true"]:hover {
    background-color: @border_soft@;
    border-color: @border_dark@;
    color: @secondary@;
}

/* 语义安全红：仅限急停 */
QPushButton#estop_btn {
    background-color: @signal@;
    border: 1px solid @signal@;
    color: @white@;
    font-weight:bold;
}
QPushButton#estop_btn:hover {
    background-color: @signal_hover@;
    border-color: @signal_hover@;
}

/* 方向/连接：克制中性强调（不再使用棕橘色块） */
QPushButton#direction, QPushButton#connect_btn, QPushButton#stop_measure_btn {
    background-color: @paper@;
    color: @carbon@;
    border: 1px solid @border@;
    font-weight:bold;
}
QPushButton#start_measure_btn:focus, QPushButton#stop_measure_btn:focus, QPushButton#estop_btn:focus {
    border: 1px solid @carbon@;
}
QPushButton#record:focus {
    border: 2px solid @carbon@;
}
QPushButton#direction:hover, QPushButton#connect_btn:hover, QPushButton#stop_measure_btn:hover {
    background-color: @paper@;
    border-color: @border_dark@;
    color: @carbon@;
}

QPushButton:disabled, QPushButton#start_measure_btn:disabled, QPushButton#stop_measure_btn:disabled {
    background-color: @border_soft@;
    color: @secondary@;
    border: 1px solid @border@;
}
QFrame#settings QPushButton#connect_btn:disabled, QFrame#settings QPushButton#subtleBtn:disabled,
QFrame#settings QPushButton:disabled {
    background-color: @paper@;
    color: @muted@;
    border: 1px solid @border@;
}
""")

# 数据处理 / 数据组处理对话框：纸白、碳黑、信号绯红。不改主工作台结构。
SCIENCE_DIALOG_STYLE = palette_text("""
QDialog {
    background-color: @paper@;
    color: @carbon@;
    font-family:Source Han Sans CN;
    font-size: 13px;
}
QDialog QLabel {
    color: @carbon@;
    font-size: 13px;
}
QLabel#scienceHead {
    color: @carbon@;
    font-size: 14px;
    font-weight:bold;
}
QLabel#scienceNote {
    color: @secondary@;
    font-size: 12px;
}
QFrame#sourceBanner {
    background-color: @surface@;
    border: 1px solid @border@;
    border-left: 4px solid @carbon@;
    border-radius: 6px;
}
QFrame#sourceBanner QLabel {
    color: @carbon@;
    font-size: 13px;
}
QTableWidget {
    background-color: @surface@;
    alternate-background-color: @paper@;
    border: 1px solid @border@;
    gridline-color: @disabled@;
    color: @carbon@;
    font-size: 13px;
    selection-background-color: @selection@;
    selection-color: @carbon@;
}
QHeaderView::section {
    background-color: @light_gray@;
    color: @carbon@;
    border: none;
    border-bottom: 1px solid @border@;
    border-right: 1px solid @disabled@;
    padding: 6px 6px;
    font-size: 12px;
    font-weight:bold;
}
QComboBox, QLineEdit, QTextEdit {
    background-color: @surface@;
    border: 1px solid @border@;
    border-radius: 4px;
    color: @carbon@;
    padding: 3px 8px;
}
QPushButton {
    background-color: @surface@;
    border: 1px solid @border@;
    border-radius: 4px;
    color: @carbon@;
    padding: 4px 12px;
}
QPushButton:hover {
    background-color: @paper@;
    border-color: @carbon@;
    color: @carbon@;
}
QPushButton#sciencePrimary {
    background-color: @carbon@;
    border: 1px solid @carbon@;
    color: @white@;
    font-weight:bold;
}
QPushButton#sciencePrimary:hover {
    background-color: @primary_hover@;
    color: @white@;
}
QScrollArea {
    background-color: @paper@;
    border: none;
}
QMenu {
    background-color: @surface@;
    color: @carbon@;
    border: 1px solid @border@;
    padding: 6px;
}
QMenu::item {
    padding: 7px 18px;
}
QMenu::item:selected {
    background-color: @selection@;
    color: @carbon@;
}
""")

# 离线演示对话框：独立预览，不改主工作台。
DEMO_DIALOG_STYLE = palette_text("""
QDialog {
    background-color: @paper@;
    color: @carbon@;
    font-family:Source Han Sans CN;
    font-size: 13px;
}
QLabel#demoBanner {
    color: @attention@;
    background-color: @attention_bg@;
    border: 1px solid @attention_edge@;
    border-radius: 6px;
    padding: 8px 12px;
    font-size: 16px;
    font-weight:bold;
}
QLabel#demoStep {
    color: @carbon@;
    font-size: 16px;
    font-weight:bold;
}
QLabel#demoSource, QLabel#demoHint, QLabel#demoBody {
    color: @secondary@;
    font-size: 13px;
}
QLabel#demoHint {
    color: @muted@;
    font-size: 12px;
}
QFrame#demoCard {
    background-color: @surface@;
    border: 1px solid @border@;
    border-radius: 8px;
}
QTextEdit#demoDraft {
    background-color: @surface@;
    border: 1px solid @border@;
    color: @carbon@;
    font-size: 13px;
}
QPushButton#demoNext {
    background-color: @carbon@;
    border: 1px solid @carbon@;
    color: @white@;
    font-weight:bold;
    padding: 6px 14px;
}
QPushButton#demoNext:hover {
    background-color: @primary_hover@;
    color: @white@;
}
QTableWidget {
    background-color: @surface@;
    border: 1px solid @border@;
    gridline-color: @disabled@;
    color: @carbon@;
}
QLabel#demoHero { color: @carbon@; font-size: 27px; font-weight:bold; }
QLabel#demoSubtitle { color: @muted@; font-size: 13px; }
QFrame#demoMetric { background: @light_gray@; border: 1px solid @border@; border-radius: 7px; }
QLabel#demoMetricLabel { color: @secondary@; font-size: 13px; font-weight:bold; }
QLabel#demoMetricValue { color: @carbon@; font-family:Source Han Sans CN; font-size: 25px; font-weight:bold; }
QLabel#demoBody { font-size: 15px; }
""")
