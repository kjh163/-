from core.theme import palette_text
import os
from PyQt5.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,
)
from PyQt5.QtCore import Qt


class WaveformModelUI(QWidget):
    """波形预测面板 — 输入频率+温度，输出波形"""

    def __init__(self, manager=None):
        super().__init__()
        self.manager = manager  # 保留兼容性
        self._result = None
        self.setup_ui()

    # === 兼容旧接口（main_window 调用） ===
    @staticmethod
    def parse_csv_filename(filename: str) -> dict:
        import re
        basename = os.path.basename(filename)
        name_no_ext = basename.rsplit('.', 1)[0]
        name_no_ext = re.sub(r'\(.*?\)', '', name_no_ext).strip()
        result = {}
        pattern = r'^(\d+)-(\d+\.?\d*)s?-(\d+\.?\d*)t-(\d+\.?\d*)khz-(\d+\.?\d*)v'
        m = re.match(pattern, name_no_ext, re.IGNORECASE)
        if m:
            result['index'] = int(m.group(1))
            result['speed'] = float(m.group(2))
            result['temperature'] = float(m.group(3))
            result['freq_khz'] = float(m.group(4))
            result['voltage'] = float(m.group(5))
        return result

    def add_sample(self, freq_hz, dist_data, voice_data, temperature=None):
        """兼容旧接口：不执行任何操作"""
        pass

    @property
    def status_label(self):
        return self.result_label

    def setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        # 输入行
        inp = QHBoxLayout()
        inp.setSpacing(6)

        inp.addWidget(QLabel("频率 (Hz):"))
        self.freq_input = QLineEdit("2000")
        self.freq_input.setFixedWidth(80)
        self.freq_input.setStyleSheet(self._input_style())
        inp.addWidget(self.freq_input)

        inp.addWidget(QLabel("温度 (°C):"))
        self.temp_input = QLineEdit("30")
        self.temp_input.setFixedWidth(60)
        self.temp_input.setStyleSheet(self._input_style())
        inp.addWidget(self.temp_input)

        self.predict_btn = QPushButton("预测波形")
        self.predict_btn.setFixedHeight(26)
        self.predict_btn.setStyleSheet(self._btn_style(palette_text("@carbon@")))
        self.predict_btn.clicked.connect(self._predict)
        inp.addWidget(self.predict_btn)

        inp.addStretch()
        layout.addLayout(inp)

        # 结果标签
        self.result_label = QLabel("")
        self.result_label.setStyleSheet(palette_text("color: @carbon@; font-size: 11px; padding: 4px;"))
        layout.addWidget(self.result_label)

        layout.addStretch()

    def _input_style(self):
        return palette_text("""
            QLineEdit {
                background-color: @field@; border: 1px solid @border@;
                border-radius: 3px; color: @secondary@; font-size: 12px; padding: 2px 6px;
            }
            QLineEdit:focus { border-color: @carbon@; }
        """)

    def _btn_style(self, color):
        return palette_text(f"""
            QPushButton {{
                background-color: @hover@; border: 1px solid @border@;
                border-radius: 3px; color: {color}; font-size: 12px;
                font-weight:bold; padding: 2px 14px;
            }}
            QPushButton:hover {{ border-color: {color}; }}
        """)

    def _predict(self):
        try:
            freq = float(self.freq_input.text())
            temp = float(self.temp_input.text())
        except ValueError:
            self.result_label.setText("请输入有效数字")
            self.result_label.setStyleSheet(palette_text("color: @attention@; font-size: 11px;"))
            return

        try:
            from .cnn_fitter import predict_waveform
            r = predict_waveform(freq, temp)
            self._result = r
            self.result_label.setText(
                f"周期={r['period']:.2f}cm  波峰={r['peak']:.1f}dB  波谷={r['valley']:.1f}dB  "
                f"点数={len(r['x'])}"
            )
            self.result_label.setStyleSheet(palette_text("color: @carbon@; font-size: 11px; padding: 4px;"))
        except Exception as e:
            self.result_label.setText(f"预测失败: {e}")
            self.result_label.setStyleSheet(palette_text("color: @attention@; font-size: 11px;"))

    def get_result(self):
        """返回最近一次预测结果"""
        return self._result
