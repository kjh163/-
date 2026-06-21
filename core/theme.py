"""
全局深色主题样式表
声速测量实验上位机 - 高级配色
"""

THEME = """
/* ═══ 全局 ═══ */
QMainWindow {
    background-color: #1a1d23;
}

QWidget {
    background-color: transparent;
    color: #a8adb5;
    font-family: "Microsoft YaHei", "Segoe UI", sans-serif;
    font-size: 12px;
}

/* ═══ 分组框 ═══ */
QGroupBox {
    background-color: #22262e;
    border: 1px solid #2d323a;
    border-radius: 6px;
    margin-top: 0;
    padding: 12px 10px 8px 10px;
    font-weight: 600;
    font-size: 12px;
    color: #c0c5ce;
}

QGroupBox::title {
    subcontrol-origin: padding;
    subcontrol-position: top left;
    left: 8px;
    top: 2px;
    padding: 2px 6px;
    color: #e8b44a;
    background-color: #22262e;
}

/* ═══ 按钮 ═══ */
QPushButton {
    background-color: #2a2e36;
    border: 1px solid #363b44;
    border-radius: 4px;
    padding: 6px 14px;
    color: #c0c5ce;
    font-size: 12px;
    min-height: 14px;
}

QPushButton:hover {
    background-color: #32373f;
    border-color: #e8b44a;
    color: #e8e0d0;
}

QPushButton:pressed {
    background-color: #1e2128;
}

QPushButton:disabled {
    background-color: #1e2128;
    border-color: #2d323a;
    color: #4a4f57;
}

/* ═══ 下拉框 ═══ */
QComboBox {
    background-color: #1e2128;
    border: 1px solid #363b44;
    border-radius: 4px;
    padding: 5px 10px;
    color: #c0c5ce;
    min-height: 14px;
    font-size: 12px;
}

QComboBox:hover {
    border-color: #e8b44a;
}

QComboBox::drop-down {
    subcontrol-origin: padding;
    subcontrol-position: top right;
    width: 20px;
    border-left: 1px solid #363b44;
    background-color: #2a2e36;
}

QComboBox QAbstractItemView {
    background-color: #22262e;
    border: 1px solid #363b44;
    selection-background-color: #3d3520;
    selection-color: #e8b44a;
    outline: none;
}

/* ═══ 输入框 ═══ */
QLineEdit, QSpinBox, QDoubleSpinBox {
    background-color: #1e2128;
    border: 1px solid #363b44;
    border-radius: 4px;
    padding: 5px 8px;
    color: #e8b44a;
    font-family: "Cascadia Code", "Consolas", monospace;
    font-size: 12px;
    min-height: 14px;
}

QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus {
    border-color: #e8b44a;
}

/* ═══ 表格 ═══ */
QTableWidget {
    background-color: #1a1d23;
    border: 1px solid #2d323a;
    border-radius: 4px;
    gridline-color: #2a2e36;
    selection-background-color: #3d3520;
    selection-color: #e8b44a;
    font-family: "Cascadia Code", "Consolas", monospace;
    font-size: 11px;
    color: #a8adb5;
}

QTableWidget::item {
    padding: 5px 6px;
    border-bottom: 1px solid #2a2e36;
}

QHeaderView::section {
    background-color: #22262e;
    border: none;
    border-bottom: 2px solid #e8b44a;
    border-right: 1px solid #2d323a;
    padding: 6px 8px;
    color: #e8b44a;
    font-weight: 600;
    font-size: 11px;
}

/* ═══ 文本编辑 ═══ */
QTextEdit {
    background-color: #1a1d23;
    border: 1px solid #2d323a;
    border-radius: 4px;
    padding: 8px;
    color: #a8adb5;
    font-family: "Cascadia Code", "Consolas", monospace;
    font-size: 11px;
}

/* ═══ 分割条 ═══ */
QSplitter::handle {
    background-color: #2d323a;
}

QSplitter::handle:horizontal {
    width: 2px;
}

QSplitter::handle:vertical {
    height: 2px;
}

QSplitter::handle:hover {
    background-color: #e8b44a;
}

/* ═══ 标签 ═══ */
QLabel {
    color: #80868e;
    font-size: 11px;
}

/* ═══ 滚动条 ═══ */
QScrollBar:vertical {
    background-color: #1a1d23;
    width: 8px;
}

QScrollBar::handle:vertical {
    background-color: #363b44;
    min-height: 20px;
    border-radius: 4px;
    margin: 2px;
}

QScrollBar::handle:vertical:hover {
    background-color: #4a4f57;
}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0;
}
"""

# ── 公共样式辅助函数 ──

def btn_style(extra=""):
    """返回标准按钮样式，可选附加属性"""
    return f"""
        QPushButton {{
            background-color: #2a2e36;
            border: 1px solid #363b44;
            border-radius: 3px;
            color: #a8adb5;
            font-size: 11px;
            padding: 2px 8px;
            {extra}
        }}
        QPushButton:hover {{ border-color: #e8b44a; color: #e8b44a; }}
        QPushButton:disabled {{ background-color: #1e2128; border-color: #2d323a; color: #4a4f57; }}
    """

def accent_btn_style(bg_color="#2a2e36", border_color="#363b44", text_color="#a8adb5", hover_color="#e8b44a"):
    """返回带自定义颜色的强调按钮样式"""
    return f"""
        QPushButton {{
            background-color: {bg_color};
            border: 1px solid {border_color};
            border-radius: 3px;
            color: {text_color};
            font-size: 11px;
            font-weight: bold;
            padding: 2px 8px;
        }}
        QPushButton:hover {{ border-color: {hover_color}; color: {hover_color}; }}
        QPushButton:disabled {{ background-color: #1e2128; border-color: #2d323a; color: #4a4f57; }}
    """

card_qss = """
    QFrame {
        background-color: #22262e;
        border: 1px solid #2d323a;
        border-radius: 4px;
    }
"""

lbl_qss = "color: #80868e; font-size: 10px; font-weight: 500;"
val_qss = "color: #e8b44a; font-size: 14px; font-weight: bold;"
