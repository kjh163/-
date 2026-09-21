"""
全局浅色 SaaS 风格主题
声速测量实验上位机 - 专业数据面板风格
"""

THEME = """
/* ═══ 全局 ═══ */
QMainWindow {
    background-color: #FFFFFF;
}

QWidget {
    background-color: transparent;
    color: #2D3748;
    font-family: "Microsoft YaHei", "Segoe UI", sans-serif;
    font-size: 13px;
}

/* ═══ 卡片容器 ═══ */
QGroupBox {
    background-color: #FFFFFF;
    border: 1px solid #E5E7EB;
    border-radius: 8px;
    margin-top: 0;
    padding: 16px 12px 12px 12px;
    font-weight: 600;
    font-size: 14px;
    color: #2D3748;
}

QGroupBox::title {
    subcontrol-origin: padding;
    subcontrol-position: top left;
    left: 14px;
    top: 6px;
    padding: 2px 8px;
    color: #000000;
    background-color: #FFFFFF;
    font-size: 13px;
}

/* ═══ 按钮 ═══ */
QPushButton {
    background-color: #FFFFFF;
    border: 1px solid #E5E7EB;
    border-radius: 6px;
    padding: 3px 16px;
    color: #2D3748;
    font-size: 13px;
    min-height: 20px;
}

QPushButton:hover {
    background-color: #F5F7FA;
    border-color: #3182CE;
}

QPushButton:pressed {
    background-color: #E5E7EB;
}

QPushButton:disabled {
    background-color: #F9FAFC;
    border-color: #E5E7EB;
    color: #000000;
}

/* ═══ 下拉框 ═══ */
QComboBox {
    background-color: #FFFFFF;
    border: 1px solid #E5E7EB;
    border-radius: 6px;
    padding: 1px 10px;
    color: #2D3748;
    min-height: 20px;
    font-size: 13px;
}

QComboBox:hover {
    border-color: #3182CE;
}

QComboBox::drop-down {
    subcontrol-origin: padding;
    subcontrol-position: top right;
    width: 20px;
    border-left: 1px solid #E5E7EB;
    background-color: #F9FAFC;
    border-top-right-radius: 6px;
    border-bottom-right-radius: 6px;
}

QComboBox QAbstractItemView {
    background-color: #FFFFFF;
    border: 1px solid #E5E7EB;
    border-radius: 6px;
    selection-background-color: #EBF4FF;
    selection-color: #2D3748;
    outline: none;
}

/* ═══ 输入框 ═══ */
QLineEdit, QSpinBox, QDoubleSpinBox {
    background-color: #F9FAFC;
    border: 1px solid #E5E7EB;
    border-radius: 6px;
    padding: 1px 8px;
    color: #2D3748;
    font-family: "Cascadia Code", "Consolas", monospace;
    font-size: 13px;
    min-height: 20px;
}

QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus {
    border-color: #3182CE;
    background-color: #FFFFFF;
}

/* ═══ 表格 ═══ */
QTableWidget {
    background-color: #FFFFFF;
    border: 1px solid #E5E7EB;
    border-radius: 6px;
    gridline-color: #E5E7EB;
    selection-background-color: #EBF4FF;
    selection-color: #2D3748;
    font-family: "Cascadia Code", "Consolas", monospace;
    font-size: 13px;
    color: #2D3748;
}

QTableWidget::item {
    padding: 5px 6px;
}

QHeaderView::section {
    background-color: #F9FAFC;
    border: none;
    border-bottom: 1px solid #E5E7EB;
    border-right: 1px solid #E5E7EB;
    padding: 6px 8px;
    color: #000000;
    font-weight: 500;
    font-size: 13px;
}

/* ═══ 文本编辑 ═══ */
QTextEdit {
    background-color: #F9FAFC;
    border: 1px solid #E5E7EB;
    border-radius: 6px;
    padding: 8px;
    color: #2D3748;
    font-family: "Cascadia Code", "Consolas", monospace;
    font-size: 12px;
}

/* ═══ 分割条 ═══ */
QSplitter::handle {
    background-color: #E5E7EB;
}

QSplitter::handle:horizontal {
    width: 1px;
}

QSplitter::handle:vertical {
    height: 1px;
}

QSplitter::handle:hover {
    background-color: #3182CE;
}

/* ═══ 标签 ═══ */
QLabel {
    color: #000000;
    font-size: 12px;
}

/* ═══ 滚动条 ═══ */
QScrollBar:vertical {
    background-color: #F9FAFC;
    width: 8px;
    border-radius: 4px;
}

QScrollBar::handle:vertical {
    background-color: #CBD5E0;
    min-height: 20px;
    border-radius: 4px;
    margin: 2px;
}

QScrollBar::handle:vertical:hover {
    background-color: #A0AEC0;
}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0;
}

QScrollBar:horizontal {
    background-color: #F9FAFC;
    height: 8px;
    border-radius: 4px;
}

QScrollBar::handle:horizontal {
    background-color: #CBD5E0;
    min-width: 20px;
    border-radius: 4px;
    margin: 2px;
}

QScrollBar::handle:horizontal:hover {
    background-color: #A0AEC0;
}

QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
    width: 0;
}

/* ═══ 复选框 ═══ */
QCheckBox {
    color: #2D3748;
    spacing: 6px;
}

QCheckBox::indicator {
    width: 16px;
    height: 16px;
    border: 1px solid #E5E7EB;
    border-radius: 3px;
    background-color: #FFFFFF;
}

QCheckBox::indicator:checked {
    background-color: #3182CE;
    border-color: #3182CE;
}

/* ═══ 提示框 ═══ */
QToolTip {
    background-color: #FFFFFF;
    border: 1px solid #E5E7EB;
    border-radius: 6px;
    color: #2D3748;
    padding: 4px 8px;
}

/* ═══ 消息框（QMessageBox）═══
   全局 QWidget 背景是 transparent，QMessageBox 若不单独设背景会渲染成黑底，
   深色文字看不清。这里显式给白底 + 深色文字。 */
QMessageBox {
    background-color: #FFFFFF;
}
QMessageBox QLabel {
    color: #2D3748;
    font-size: 13px;
}
QMessageBox QPushButton {
    min-width: 64px;
    padding: 3px 14px;
}
"""

# ── 公共样式辅助函数 ──

def btn_style(extra=""):
    return f"""
        QPushButton {{
            background-color: #FFFFFF;
            border: 1px solid #E5E7EB;
            border-radius: 6px;
            color: #2D3748;
            font-size: 12px;
            padding: 2px 8px;
            {extra}
        }}
        QPushButton:hover {{ background-color: #F5F7FA; border-color: #3182CE; }}
        QPushButton:disabled {{ background-color: #F9FAFC; color: #000000; }}
    """

def accent_btn_style(bg_color="#FFFFFF", border_color="#E5E7EB", text_color="#2D3748", hover_color="#F5F7FA"):
    return f"""
        QPushButton {{
            background-color: {bg_color};
            border: 1px solid {border_color};
            border-radius: 6px;
            color: {text_color};
            font-size: 12px;
            font-weight: bold;
            padding: 2px 8px;
        }}
        QPushButton:hover {{ background-color: {hover_color}; }}
        QPushButton:disabled {{ background-color: #F9FAFC; color: #000000; }}
    """

def primary_btn_style():
    return """
        QPushButton {
            background-color: #3182CE;
            border: none;
            border-radius: 6px;
            color: #FFFFFF;
            font-size: 13px;
            font-weight: bold;
            padding: 6px 16px;
        }
        QPushButton:hover { background-color: #2B6CB0; }
        QPushButton:pressed { background-color: #2C5282; }
        QPushButton:disabled { background-color: #CBD5E0; color: #FFFFFF; }
    """

def success_btn_style():
    return """
        QPushButton {
            background-color: #38A169;
            border: none;
            border-radius: 6px;
            color: #FFFFFF;
            font-size: 13px;
            font-weight: bold;
            padding: 6px 16px;
        }
        QPushButton:hover { background-color: #2F855A; }
        QPushButton:pressed { background-color: #276749; }
        QPushButton:disabled { background-color: #CBD5E0; color: #FFFFFF; }
    """

def danger_btn_style():
    return """
        QPushButton {
            background-color: #E53E3E;
            border: none;
            border-radius: 6px;
            color: #FFFFFF;
            font-size: 13px;
            font-weight: bold;
            padding: 6px 16px;
        }
        QPushButton:hover { background-color: #C53030; }
        QPushButton:pressed { background-color: #9B2C2C; }
        QPushButton:disabled { background-color: #CBD5E0; color: #FFFFFF; }
    """

card_qss = """
    QFrame {
        background-color: #FFFFFF;
        border: 1px solid #E5E7EB;
        border-radius: 8px;
    }
"""

lbl_qss = "color: #000000; font-size: 11px; font-weight: 500;"
val_qss = "color: #3182CE; font-size: 15px; font-weight: bold;"
