"""逐次编辑记录条件。这里没有任何设备输入或下发动作。"""
from core.theme import palette_text

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (QAbstractSpinBox, QDialog, QDoubleSpinBox, QGridLayout,
                             QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget)
from core.trials import check_row, individual, source_label, split_trials, summarize, comparison


class TrialConditions(QDialog):
    def __init__(self, parent, rows, varied):
        super().__init__(parent)
        self.setWindowTitle("逐次条件与结果")
        self.setWindowFlag(Qt.WindowContextHelpButtonHint, False)
        self.resize(min(900, parent.width() - 24), min(236 + 40*len(rows), parent.height() - 24))
        self.setStyleSheet(palette_text("""
            QDialog, QWidget {background:@surface@; color:@carbon@; font:bold 13px Source Han Sans CN;}
            QLabel#title {font-size:17px; font-weight:bold;}
            QLabel#hint {color:@secondary@;}
            QLabel#value {font:bold 15px Source Han Sans CN; color:@carbon@;}
            QLabel#count, QDoubleSpinBox {font:bold 15px Source Han Sans CN;}
            QDoubleSpinBox, QPushButton {border:1px solid @dim@; border-radius:6px;
                padding:4px 8px; background:@white@; min-height:26px;}
            QPushButton {min-height:34px;}
            QDoubleSpinBox[readOnly="true"] {background:@surface@; border:1px solid transparent;}
            QDoubleSpinBox:focus, QPushButton:focus {border:1px solid @carbon@;}
            QPushButton:hover {background:@hover@;}
            QPushButton:pressed {background:@selection@;}
            QPushButton#apply {color:white; background:@carbon@; border:1px solid @carbon@;}
            QPushButton#apply:hover {background:@primary_hover@;}
            QPushButton#apply:focus {border:1px solid @carbon@; background:@secondary@;}
            QPushButton#apply:pressed {background:@primary_pressed@;}
        """))
        self.rows = [dict(r) for r in rows]
        self.fields = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)
        title = QLabel("逐次条件与结果")
        title.setObjectName("title")
        layout.addWidget(title)
        hint = QLabel("修订只影响本行计算和分组，保留原条件，不向设备下发。" if varied else
                      "重复测量需同温度、同频率、同来源。切换「变条件测量」可逐行修订。")
        hint.setObjectName("hint")
        layout.addWidget(hint)
        body = QWidget()
        scroll = QScrollArea()
        scroll.setFrameShape(QScrollArea.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setWidget(body)
        layout.addWidget(scroll)
        content = QVBoxLayout(body)
        content.setContentsMargins(0, 0, 8, 0)
        content.setSpacing(12)
        grid = QGridLayout()
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(4)
        content.addLayout(grid)
        for c, label in enumerate(("次序", "温度 / ℃", "频率 / kHz", "极小 / 极大", "声速 / (m/s)", "来源与依据")):
            header = QLabel(label)
            if c in (1, 2):
                header.setContentsMargins(0, 0, 12, 0)
            grid.addWidget(header, 0, c, Qt.AlignRight if 1 <= c <= 4 else Qt.AlignLeft)
        grid.setColumnStretch(5, 1)
        for i, row in enumerate(self.rows, 1):
            r = row["row"]
            grid.addWidget(QLabel(f"第 {r} 次"), i, 0)
            fields = []
            for c, (key, name, prec, low, high) in enumerate((
                    ("temp", "温度", 1, 0, 100), ("freq_khz", "频率", 3, .001, 100000)), 1):
                field = QDoubleSpinBox()
                field.setButtonSymbols(QAbstractSpinBox.NoButtons)
                field.setAlignment(Qt.AlignRight)
                field.setDecimals(prec)
                field.setRange(low, high)
                field.setValue(row[key])
                field.setSingleStep(.1 if c == 2 else 1)
                field.setReadOnly(not varied)
                field.setFixedHeight(36)
                field.setAccessibleName(f"第 {r} 次{name}")
                field.valueChanged.connect(self.refresh)
                grid.addWidget(field, i, c)
                fields.append(field)
            counts = [str(4-row[k].count(None)) for k in ("pts", "max_pts")]
            count = QLabel(" / ".join(counts))
            count.setObjectName("count")
            grid.addWidget(count, i, 3, Qt.AlignRight)
            value, source = QLabel(), QLabel()
            value.setObjectName("value")
            source.setWordWrap(True)
            grid.addWidget(value, i, 4, Qt.AlignRight)
            grid.addWidget(source, i, 5)
            self.fields[r] = (*fields, value, source)
        self.results = QLabel()
        self.results.setWordWrap(True)
        self.results.setObjectName("hint")
        self.results.setTextInteractionFlags(Qt.TextSelectableByMouse)
        content.addWidget(self.results)
        content.addStretch()
        actions = QHBoxLayout()
        actions.setSpacing(8)
        actions.addStretch()
        close = QPushButton("取消" if varied and rows else "关闭")
        close.clicked.connect(self.reject)
        actions.addWidget(close)
        if varied and rows:
            apply = QPushButton("应用条件")
            apply.setObjectName("apply")
            apply.clicked.connect(self.accept)
            actions.addWidget(apply)
        layout.addLayout(actions)
        for button in self.findChildren(QPushButton):
            button.setFixedSize(104, 44)
            button.setAutoDefault(False)
        self.refresh()

    def refresh(self):
        lines, valid = [], []
        for row in self.rows:
            temp, freq, value, source = self.fields[row["row"]]
            row.setdefault("original", [row["temp"], row["freq_khz"]])
            row.update(temp=temp.value(), freq_khz=freq.value())
            row["edited"] = row["original"] != [temp.value(), freq.value()]
            text = source_label(row).removesuffix("（条件已修订）")
            if row["source"] == "imported":
                recorded = row.get("file_conditions") or (None, None)
                missing = "和".join(name for name, x in zip(("温度", "频率"), recorded) if x is None)
                if missing:
                    text = text.replace("（缺项按设定估算）", "")
                    text += f"（原{missing}按设定估算）"
            if row["edited"]:
                original_t, original_f = row["original"]
                text += f"\n修订前 {original_t:.1f} ℃ / {original_f:.3f} kHz"
            source.setText(text)
            error = check_row(row)
            if error:
                lines.append(error)
                value.setText("—")
            else:
                value.setText(f"{individual(row)['v_exp']:.2f}")
                valid.append(row)
        groups = summarize(valid)
        if groups:
            lines.append(comparison(groups))
            if len(groups) > 1:
                for g, members in zip(groups, split_trials(valid).values()):
                    if len(members) > 1:
                        indices = "、".join(str(r["row"]) for r in members)
                        lines.append(f"第 {indices} 次均值  {g['v_exp']:.2f} m/s    {g['uncertainty']}")
            formula = "四点法  v = 2f(x₄ − x₁) / 3，位置取 mm，频率取 kHz。"
            if any("n" in g for g in groups):
                formula += "独立重复的均值标准不确定度 uA = s(v) / √n，不含仪器分量。"
            lines.append(formula)
        elif not lines:
            lines.append("下一次测量请在参数栏设定温度和频率，核对后手动下发。停止或导入后可在这里查看每次读数。")
        self.results.setText("\n".join(lines))
