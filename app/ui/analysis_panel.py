"""右侧精密读数区：按数据来源展示声速、不确定度、波长、理论对照、质量与已有条件。"""

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout

SOURCE_CAPTIONS = {
    "measured": ("实测声速", "实测波长 λ", "实测不确定度"),
    "simulated": ("模拟声速", "模拟波长 λ", "模拟不确定度"),
    "imported": ("声速", "波长 λ", "不确定度"),
    "none": ("声速", "波长 λ", "不确定度"),
}

SOURCE_BADGES = {
    "simulated": ("离线模拟", "当前为离线模拟数据，不是真实硬件采集结果"),
    "imported": ("导入回放", "当前为导入或回放波形，不是本次硬件实测"),
    "measured": ("硬件实测", "当前为真实硬件采集结果"),
}

SOURCE_TIPS = {
    "measured": "实测值由原始采样直接计算，理论值仅作物理对照、不替代实测",
    "simulated": "模拟值由离线模拟采样直接计算，理论值仅作物理对照、不替代模拟结果",
    "imported": "回放值由导入波形原始采样直接计算，理论值仅作物理对照、不替代回放结果",
    "none": "结果由原始采样直接计算，理论值仅作物理对照",
}

QUALITY_TIP = (
    "数据质量只评价波形完整度、周期稳定性和多种算法是否一致，"
    "不等于与理论声速的吻合程度。理论差值单独列在「理论对照」中："
    "正值表示当前结果高于理论值，负值表示低于理论值。"
    "质量评分不会因为接近或偏离理论值而改写声速、波长或不确定度。"
)

SOURCE_LINES = {
    "measured": "硬件实测",
    "simulated": "离线模拟 · 非实测",
    "imported": "导入回放 · 非实测",
    "none": "尚无数据",
}


class AnalysisPanel(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("analysisPanel")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        self.source_line = QLabel("尚无数据")
        self.source_line.setObjectName("sourceLine")
        self.source_line.setWordWrap(True)
        layout.addWidget(self.source_line, 0, Qt.AlignTop)

        self.empty_box = QFrame()
        self.empty_box.setObjectName("emptySummary")
        empty = QVBoxLayout(self.empty_box)
        empty.setContentsMargins(0, 0, 0, 0)
        empty.setSpacing(8)
        self.empty_title = QLabel("测量流程")
        self.empty_title.setObjectName("emptyTitle")
        empty.addWidget(self.empty_title)
        for step in ("01   连接设备，核对温度与频率", "02   开始测量，停止后自动填表", "03   核对极值与条件，保存实验"):
            label = QLabel(step)
            label.setObjectName("diagnosisText")
            empty.addWidget(label)
        layout.addWidget(self.empty_box)

        self.result_box = QFrame()
        self.result_box.setObjectName("resultBox")
        result = QVBoxLayout(self.result_box)
        result.setContentsMargins(0, 0, 0, 0)
        result.setSpacing(12)

        self.primary_group = QFrame()
        self.primary_group.setObjectName("readingPrimary")
        primary = QVBoxLayout(self.primary_group)
        primary.setContentsMargins(0, 0, 0, 0)
        primary.setSpacing(4)
        self.speed_value = self._metric("声速", "—", primary=True)
        self.unc_value = self._metric("不确定度", "—", uncertainty=True)
        primary.addWidget(self.speed_value[0])
        primary.addWidget(self.unc_value[0])
        result.addWidget(self.primary_group)

        self.secondary_group = QFrame()
        self.secondary_group.setObjectName("readingSecondary")
        secondary = QVBoxLayout(self.secondary_group)
        secondary.setContentsMargins(0, 0, 0, 0)
        secondary.setSpacing(8)
        self.wave_value = self._metric("波长 λ", "—")
        self.theory_value = self._metric("理论对照", "—", muted=True)
        self.quality_value = self._metric("数据质量", "—", muted=True)
        self.quality_value[0].setToolTip(QUALITY_TIP)
        self.quality_value[2].setToolTip(QUALITY_TIP)
        self.theory_value[0].setToolTip("理论声速仅作物理对照。括号内为当前结果减理论值，正值表示偏高。")
        secondary.addWidget(self.wave_value[0])
        secondary.addWidget(self.theory_value[0])
        secondary.addWidget(self.quality_value[0])
        result.addWidget(self.secondary_group)
        layout.addWidget(self.result_box, 1)

        self.sim_badge = QLabel("离线模拟")
        self.sim_badge.setObjectName("simBadge")
        self.sim_badge.setFixedHeight(24)
        self.sim_badge.setAlignment(Qt.AlignCenter)
        self.sim_badge.setToolTip("当前显示离线模拟波形，并非真实硬件实测结果")
        self.sim_badge.hide()
        layout.addWidget(self.sim_badge)

        self.metrics = self.speed_value[1]
        self.reason = QLabel("")
        self.reason.hide()
        self.title = QLabel("")
        self.title.hide()
        self.values = {
            "wavelength": self.wave_value[1],
            "speed": self.speed_value[1],
            "uncertainty": self.unc_value[1],
            "theory": self.theory_value[1],
            "spread": self.quality_value[1],
            "quality": self.quality_value[1],
        }
        self.next_label = QLabel("下一步：连接设备，或导入波形")
        self.next_label.setObjectName("metricHint")
        self.next_label.setWordWrap(True)
        self.next_label.hide()
        layout.addWidget(self.next_label)

        self.diagnosis_card = QFrame()
        self.diagnosis_card.setObjectName("diagnosisCard")
        diag = QVBoxLayout(self.diagnosis_card)
        diag.setContentsMargins(0, 0, 0, 0)
        diag.setSpacing(4)
        self.diag_title = QLabel("实验诊断")
        self.diag_title.setObjectName("diagnosisTitle")
        diag.addWidget(self.diag_title)
        self.diag_stage = QLabel("当前阶段：实验前规划")
        self.diag_evidence = QLabel("证据完整度：采样 0 点")
        self.diag_quality = QLabel("数据质量：尚无质量评估")
        self.diag_next = QLabel("下一步：确认设备与当前设定")
        self.diag_source = QLabel("本地确定性诊断")
        for label in (self.diag_evidence, self.diag_quality):
            label.setWordWrap(True)
            label.setObjectName("metricHint")
        for label in (self.diag_stage, self.diag_next, self.diag_source):
            label.setWordWrap(True)
            label.setObjectName("diagnosisText")
            diag.addWidget(label)
        self.diag_source.setObjectName("diagnosisSource")
        self.diag_stage.setObjectName("diagnosisTitle")
        layout.addWidget(self.diagnosis_card, 0, Qt.AlignBottom)

        self.condition_group = QFrame()
        self.condition_group.setObjectName("readingConditions")
        conditions = QHBoxLayout(self.condition_group)
        conditions.setContentsMargins(0, 0, 0, 0)
        conditions.setSpacing(16)
        self.cond_target = self._condition_row(conditions, "设定温度")
        self.cond_actual = self._condition_row(conditions, "实测温度")
        self.cond_freq = self._condition_row(conditions, "设定频率")
        self.cond_record = self._condition_row(conditions, "记录条件")

        self.setMinimumWidth(280)
        self.setMinimumHeight(0)
        self.setMaximumHeight(16777215)
        self._compact = False
        self._result = None
        self._is_simulated = False
        self._source = "none"
        self._context = {}
        self._diagnosis = {}
        self._apply_source_captions()
        self._show_empty_state(True)
        self._apply_diagnosis_density()

    def _metric(self, caption, text, primary=False, muted=False, uncertainty=False):
        box = QFrame()
        box.setObjectName("metricTile")
        col = QHBoxLayout(box)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(8)
        label = QLabel(caption)
        label.setObjectName("metricCaption")
        value = QLabel(text)
        if primary:
            name = "metricValuePrimary"
        elif uncertainty:
            name = "metricValueUnc"
        elif muted:
            name = "metricValueRef"
        else:
            name = "metricValue"
        value.setObjectName(name)
        value.setTextInteractionFlags(Qt.TextSelectableByMouse)
        value.setWordWrap(False)
        value.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        value.setMinimumHeight(24)
        col.addWidget(label, 0, Qt.AlignBaseline)
        col.addWidget(value, 1, Qt.AlignBaseline)
        return box, value, label

    def _condition_row(self, layout, caption):
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        label = QLabel(caption)
        label.setObjectName("conditionCaption")
        value = QLabel("—")
        value.setObjectName("conditionValue")
        value.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        value.setWordWrap(True)
        row.addWidget(label, 0, Qt.AlignBaseline)
        row.addWidget(value, 1, Qt.AlignBaseline)
        layout.addLayout(row)
        return value

    def set_simulated(self, simulated: bool):
        self.set_source("simulated" if simulated else ("measured" if self._source == "simulated" else self._source))

    def set_source(self, source: str):
        source = source if source in SOURCE_CAPTIONS else "none"
        self._source = source
        self._is_simulated = source == "simulated"
        self._apply_source_captions()
        badge = SOURCE_BADGES.get(source)
        if badge:
            self.sim_badge.setText(badge[0])
            self.sim_badge.setToolTip(badge[1])
            self.sim_badge.setObjectName("importBadge" if source == "imported" else (
                "measuredBadge" if source == "measured" else "simBadge"
            ))
            self.sim_badge.style().unpolish(self.sim_badge)
            self.sim_badge.style().polish(self.sim_badge)
            self.sim_badge.hide()
        else:
            self.sim_badge.hide()
        if self._result:
            self.show_result(self._result)
        else:
            self._show_empty_state(True)

    def set_context(self, context):
        self._context = dict(context or {})
        self._apply_context()

    def _apply_context(self):
        ctx = self._context
        source_text = ctx.get("source_text") or SOURCE_LINES.get(self._source, "尚无数据")
        # 回放和模拟来源已在固定顶栏标明。
        if self._source in ("imported", "simulated"):
            source_text = ""
        if self._result:
            method = self._result.get("primary_method")
            method_text = {"valley_regression": "波谷回归", "valley_spacing": "波谷间距"}.get(method, "波形分析")
            source_text = "   /   ".join(filter(None, (source_text, method_text)))
        self.source_line.setText(source_text)
        self.cond_target.setText(ctx.get("target_temp") or "—")
        self.cond_actual.setText(ctx.get("actual_temp") or "—")
        self.cond_freq.setText(ctx.get("frequency") or "—")
        record = ctx.get("record_condition") or "未记录"
        self.cond_record.setText("未记录" if record in ("—", "-", "") else record)
        self.source_line.setVisible(self._source != "none" and bool(source_text))

    def _apply_source_captions(self):
        speed, wave, unc = SOURCE_CAPTIONS.get(self._source, SOURCE_CAPTIONS["none"])
        self.speed_value[2].setText(speed)
        self.wave_value[2].setText(wave)
        self.unc_value[2].setText(unc)
        self.source_line.setText(SOURCE_LINES.get(self._source, "尚无数据"))

    def set_compact(self, compact):
        compact = bool(compact)
        if compact == self._compact:
            return
        self._compact = compact
        margin = 12 if compact else 16
        # 短窗口留足两行校验提示，编辑第六次时表尾保持原位。
        vertical = 4 if compact else margin
        self.layout().setContentsMargins(margin, vertical, margin, vertical)
        self.layout().setSpacing(4 if compact else 12)
        self.result_box.layout().setSpacing(4 if compact else 8)
        self.secondary_group.layout().setSpacing(4 if compact else 8)
        self._apply_diagnosis_density()

    def set_diagnosis(self, diagnosis):
        self._diagnosis = dict(diagnosis or {})
        self._apply_diagnosis_density()

    def _apply_diagnosis_density(self):
        diagnosis = self._diagnosis or {}
        stage = diagnosis.get("stage") or "实验前规划"
        evidence = diagnosis.get("evidence") or "采样 0 点"
        quality = diagnosis.get("quality") or "尚无质量评估"
        next_step = diagnosis.get("next_step") or "确认设备与当前设定"
        source = diagnosis.get("source_label") or "本地确定性诊断"
        self.diag_stage.setText("下一步   ·   " + stage)
        self.diag_next.setText(next_step.removeprefix("回放中，"))
        self.diag_next.setWordWrap(True)
        # Reserve two lines with the real UI font, rather than making the
        # worksheet move when a success hint becomes a validation warning.
        self.diag_next.ensurePolished()
        metrics = self.diag_next.fontMetrics()
        self.diag_next.setMinimumHeight(2 * metrics.lineSpacing() + 1)
        self.diagnosis_card.setVisible(stage != "实验前规划")
        self._show_empty_state(not self._result)
        self.diag_title.hide()
        self.diag_source.hide()
        # 表旁只列本次采样与极值，保存组数由保存反馈和逐次结果显示。
        self.diag_evidence.setText(evidence.partition(" · 已存 ")[0])
        self.diag_evidence.setVisible(stage != "实验前规划")
        # 评级已在波形旁，表尾仅保留质量原因。
        reason = quality.partition("；")[2]
        self.diag_quality.setText(reason)
        self.diag_quality.setVisible(bool(reason))
        self.diagnosis_card.setToolTip(
            source + "，不是模型推理。质量：" + quality
            + (("。 " + (diagnosis.get("data_source_note") or "")) if diagnosis.get("data_source_note") else "")
        )

    def _show_empty_state(self, empty):
        stage = self._diagnosis.get("stage", "实验前规划")
        self.empty_box.setVisible(empty and stage == "实验前规划")
        self.result_box.setVisible(not empty or stage == "采集与校验")
        self.diag_stage.setVisible(not self._compact)
        self.next_label.setVisible(False)

    def clear(self):
        self._result = None
        for block in (
            self.speed_value,
            self.wave_value,
            self.unc_value,
            self.quality_value,
            self.theory_value,
        ):
            block[1].setText("—")
        self.next_label.setText("下一步：连接设备，或导入波形")
        self.reason.setText("")
        self.setToolTip("")
        self.quality_value[1].setToolTip(QUALITY_TIP)
        self._show_empty_state(True)
        self._apply_context()

    def show_result(self, result):
        if not result:
            self.clear()
            return
        self._result = result
        wl = result.get("wavelength_cm")
        u = result.get("u_wavelength_cm")
        wave = "—" if not wl else (f"{wl:.3f} ± {u:.3f} cm" if u else f"{wl:.3f} cm")
        su = result.get("speed_uncertainty") or {}
        speed = "—" if not su else f"{su['v_mps']:.2f} m/s"
        unc = "—" if not su else f"± {su['u_mps']:.2f} m/s"
        theory = result.get("theory") or {}
        quality = result.get("quality") or {}
        grade = f"{quality.get('grade', '—')} · {quality.get('score', '—')}"

        if theory and "v_mps" in theory:
            delta = result.get("delta_vs_theory_mps")
            delta_txt = "" if delta is None else f" ({delta:+.2f})"
            theory_txt = f"{theory['v_mps']:.2f} m/s{delta_txt}"
        else:
            theory_txt = "—"

        self.speed_value[1].setText(speed)
        self.wave_value[1].setText(wave)
        self.unc_value[1].setText(unc)
        self.quality_value[1].setText(grade)
        self.theory_value[1].setText(theory_txt)
        self._show_empty_state(False)

        tips = [SOURCE_TIPS.get(self._source, SOURCE_TIPS["none"]), QUALITY_TIP]
        badge = SOURCE_BADGES.get(self._source)
        if badge and self._source != "measured":
            tips.insert(0, f"【{badge[0]}】{badge[1]}")
        if theory and "v_mps" in theory:
            delta = result.get("delta_vs_theory_mps")
            extra = "" if delta is None else f"，当前结果减理论值为 {delta:+.2f} m/s"
            tips.append(f"理论对照 {theory['v_mps']:.2f} m/s{extra}")
        tips.extend(quality.get("reasons") or [])
        text = "；".join(tips)
        self.reason.setText(text)
        self.setToolTip(text)
        self.quality_value[1].setToolTip(QUALITY_TIP + " " + "；".join(quality.get("reasons") or []))
        if theory and "v_mps" in theory:
            delta = result.get("delta_vs_theory_mps")
            direction = "当前结果与理论值一致" if not delta else (
                f"当前结果比理论值高 {delta:.2f} m/s" if delta > 0 else f"当前结果比理论值低 {abs(delta):.2f} m/s"
            )
            self.theory_value[1].setToolTip(direction + "。理论值只作对照，不改写测量结果。")
        self._apply_context()
