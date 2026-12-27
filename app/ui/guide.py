"""告诉新手下一步按哪个按钮。只提示，不自动下发设备命令。"""
from core.theme import palette_text

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QDialog, QLabel, QPushButton, QVBoxLayout


STEPS = [
    ("先接设备", "在参数栏连接小车、温控和信号源。已有记录可点「导入 CSV」查看历史波形。"),
    ("核对起点", "看一下起点是不是 60.0 mm。不对就点「恢复」。小车最远不要超过 500 mm。"),
    ("设好温度和频率", "填好目标温度和频率，核对后分别点「下发」。软件不会自己改仪表。"),
    ("开始测量", "点底部绿色的「开始测量」。图上的圆点是测到的值。"),
    ("看结果", "点「停止测量」后核对波形下方的极值。四个递增的极小值可计算声速。"),
    ("重复测量", "保持温度、频率和来源一致，独立重复采集后点「保存实验」。"),
    ("变条件测量", "改变温度或频率后手动下发。点「逐次条件与结果」复核，再保存实验。"),
]


class GuideDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("怎么做实验")
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowContextHelpButtonHint)
        self.setFixedWidth(460)
        self.setStyleSheet(
            palette_text("QDialog { background: @paper@; }"
            "QLabel#guideTitle { color: @carbon@; font-size: 22px; font-weight:bold; }"
            "QLabel#guideLead { color: @muted@; font-size: 13px; }"
            "QLabel#stepTitle { color: @carbon@; font-size: 15px; font-weight:bold; }"
            "QLabel#stepBody { color: @secondary@; font-size: 13px; }"
            "QPushButton { background: @carbon@; color: white; border: none;"
            " border-radius: 8px; padding: 8px 16px; font-size: 14px; font-weight:bold; }"
            "QPushButton:hover { background: @carbon@; }")
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 22, 16)
        layout.setSpacing(10)
        title = QLabel("怎么做实验")
        title.setObjectName("guideTitle")
        lead = QLabel("按这个顺序做就行。每一步都由你自己点按钮，软件不会偷偷动仪器。")
        lead.setObjectName("guideLead")
        lead.setWordWrap(True)
        layout.addWidget(title)
        layout.addWidget(lead)
        for index, (name, detail) in enumerate(STEPS, start=1):
            step_title = QLabel(f"{index}  {name}")
            step_title.setObjectName("stepTitle")
            step_body = QLabel(detail)
            step_body.setObjectName("stepBody")
            step_body.setWordWrap(True)
            layout.addWidget(step_title)
            layout.addWidget(step_body)
        close_btn = QPushButton("知道了，开始做")
        close_btn.clicked.connect(self.accept)
        layout.addSpacing(4)
        layout.addWidget(close_btn)
        self.adjustSize()
