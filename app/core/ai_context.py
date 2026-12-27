"""把主窗口的实时实验状态整理成 LLM 可读的上下文。

原则：
- 只取真实控件/数据，不猜测、不补造读数；
- 控制体积：曲线最多 24 个点，数据组最多 6 条；
- 所有字段可 JSON 序列化，便于写入会话日志、做论文评测。
"""

from __future__ import annotations

import json
import math
from datetime import datetime
from typing import Any, Dict, List, Optional


def _num(value: Any) -> Optional[float]:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(out):
        return None
    return out


def _round(value: Any, digits: int = 2) -> Optional[float]:
    out = _num(value)
    return None if out is None else round(out, digits)


def _get(obj: Any, name: str, default: Any = None) -> Any:
    return getattr(obj, name, default)


def build_context(main: Any) -> Dict[str, Any]:
    """从 PreviewWindow 读取实验快照。main 可以是测试用的假对象。"""

    temp_input = _get(main, "temp_input")
    temp_target = _num(temp_input.value()) if temp_input is not None else None
    temp_cur_text = _get(main, "temp_current_input")
    temp_current = None
    if temp_cur_text is not None:
        try:
            temp_current = _num(temp_cur_text.text())
        except Exception:
            temp_current = None

    freq_input = _get(main, "sig_freq_input")
    freq_khz = _num(freq_input.value()) if freq_input is not None else None
    amp_input = _get(main, "sig_amp_input")
    amp_vpp = _num(amp_input.value()) if amp_input is not None else None
    speed_input = _get(main, "speed_input")
    speed = int(speed_input.value()) if speed_input is not None else None
    direction = int(_get(main, "_dir_value", 1) or 0)

    serial = _get(main, "serial_protocol")
    serial_connected = bool(_get(serial, "is_connected", False)) if serial else False
    port = ""
    port_combo = _get(main, "port_combo")
    if port_combo is not None and serial_connected:
        try:
            port = port_combo.currentText().strip()
        except Exception:
            port = ""

    signal = _get(main, "_links", {}).get("sig", _get(main, "signal_generator"))
    signal_connected = bool(_get(signal, "is_connected", False)) if signal else False

    position_mm = None
    try:
        position_mm = _round(main._display_mm(), 1)  # type: ignore[attr-defined]
    except Exception:
        position_mm = _round(_get(main, "_last_distance_cm", 0.0) * 10.0, 1)

    xs = _get(main, "distance_data", [])
    ys = _get(main, "voice_data", [])
    n = min(len(xs), len(ys))
    origin = _get(main, "_waveform_origin")
    if origin is None:
        origin = _get(main, "_cached_init_reading", 0.0)
    indices = range(n) if n <= 24 else [round(i * (n - 1) / 23) for i in range(24)]
    curve = [
        {"x_mm": _round(xs[i] * 10 + origin, 2), "db": _round(ys[i], 2)}
        for i in indices
    ]
    lows, highs = _get(main, "_extrema", ([], []))
    max_points = [_round(x * 10 + origin, 1) for x, _ in highs[:4]]
    rows = []
    row_source = _source_of(main)
    file_cond = _get(main, "_file_conditions")
    file_temp = file_freq = None
    if isinstance(file_cond, (tuple, list)) and file_cond:
        file_temp = _num(file_cond[0]) if len(file_cond) > 0 else None
        file_freq = _num(file_cond[1]) if len(file_cond) > 1 else None
        if file_freq is not None and file_freq <= 0:
            file_freq = None
    metas = _get(main, "_min_row_meta") or {}
    if hasattr(main, "reading_tables"):
        for row in range(1, 7):
            minima, maxima = [main._readings(table, row) for table in main.reading_tables]
            if any(v is not None for v in minima + maxima):
                temp, freq = main._row_conditions(row)
                recorded_temp = recorded_freq = None
                basis = "未记录"
                meta = metas.get(row, {})
                source = meta.get("source", row_source)
                if meta.get("edited"):
                    recorded_temp, recorded_freq = temp, freq
                    basis = "人工修订"
                elif source == "imported":
                    cond = meta.get("file_conditions", (file_temp, file_freq))
                    recorded_temp, recorded_freq = cond or (None, None)
                    if recorded_temp is not None or recorded_freq is not None:
                        basis = "文件记录"
                elif isinstance(metas, dict) and isinstance(metas.get(row), dict):
                    recorded_temp = _num(metas[row].get("temp"))
                    recorded_freq = _num(metas[row].get("freq_khz"))
                    if recorded_temp is not None or recorded_freq is not None:
                        basis = "行记录"
                rows.append(dict(
                    row=row, temp_c=temp, freq_khz=freq, min_mm=minima, max_mm=maxima,
                    recorded_temp_c=_round(recorded_temp, 1),
                    recorded_freq_khz=_round(recorded_freq, 3),
                    condition_basis=basis,
                    source="imported" if meta.get("history") else source,
                    source_label=main._row_source_label(row) if hasattr(main, "_row_source_label") else "",
                ))

    fit_result = _get(main, "fit_result") or {}
    if not isinstance(fit_result, dict):
        fit_result = {}
    wavelength_cm = _num(fit_result.get("wavelength"))
    fit_freq_hz = _num(fit_result.get("frequency_hz"))
    fit_freq_basis = "分析结果" if fit_freq_hz is not None else ""
    if fit_freq_hz is None and freq_khz is not None:
        fit_freq_hz = freq_khz * 1000.0
        fit_freq_basis = "当前设定"
    v_fit = None
    if wavelength_cm and fit_freq_hz:
        # 拟合波长单位 cm；cm/100 * Hz = m/s
        v_fit = wavelength_cm / 100.0 * fit_freq_hz

    theory = None
    if temp_target is not None:
        theory = 331.3 + 0.606 * temp_target
    theory_basis = "当前设定" if theory is not None else ""
    fit_error_pct = None
    if v_fit and theory:
        fit_error_pct = abs(v_fit - theory) / theory * 100.0

    groups: List[Dict[str, Any]] = []
    for rec in list(_get(main, "_data_groups", []) or [])[-6:]:
        if isinstance(rec, dict):
            groups.append(
                {
                    "temp_c": _round(rec.get("temp"), 1),
                    "freq_khz": _round(rec.get("freq_khz"), 3),
                    "wavelength_mm": _round(rec.get("wavelength"), 2),
                    "v_exp_mps": _round(rec.get("v_exp"), 2),
                    "v_theory_mps": _round(rec.get("v_theory"), 2),
                    "error_pct": _round(rec.get("error"), 2),
                    "source": _group_source_label(rec),
                    "uncertainty": "未记录" if rec.get("uncertainty") in (None, "") else rec.get("uncertainty"),
                    "quality": "未记录" if rec.get("quality") in (None, "") else rec.get("quality"),
                }
            )

    min_points = [
        _round(v, 2)
        for v in list(_get(main, "_min_points_list", []) or [])[-8:]
        if _num(v) is not None
    ]

    context: Dict[str, Any] = {
        "waveform_row": _get(main, "_waveform_row"),
        "captured_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "serial_connected": serial_connected,
        "cart_confirmed": bool(_get(main, "_cart_confirmed", False)),
        "serial_port": port,
        "signal_connected": signal_connected,
        "measuring": bool(_get(main, "is_measuring", False)),
        "temperature_target_c": _round(temp_target, 1),
        "temperature_current_c": _round(temp_current, 1),
        "frequency_khz": _round(freq_khz, 3),
        "amplitude_vpp": _round(amp_vpp, 2),
        "speed": speed,
        "direction": "前进" if direction == 1 else "后退",
        "position_mm": position_mm,
        "point_count": n,
        "group_count": len(_get(main, "_data_groups", []) or []),
        "curve_sample": curve,
        "min_points_mm": min_points,
        "max_points_mm": max_points,
        "reading_rows": rows,
        "replaying": bool(_get(main, "_playback")),
        "fit": {
            "available": bool(fit_result),
            "source": str(fit_result.get("source", "") or ""),
            "wavelength_cm": _round(wavelength_cm, 3),
            "frequency_hz": _round(fit_freq_hz, 1),
            "frequency_basis": fit_freq_basis,
            "v_fit_mps": _round(v_fit, 2),
            "v_theory_mps": _round(theory, 2),
            "theory_basis": theory_basis,
            "error_pct": _round(fit_error_pct, 2),
            "max_db": _round(fit_result.get("max_voltage"), 2),
            "min_db": _round(fit_result.get("min_voltage"), 2),
        },
        "data_groups": groups,
        "analysis": _analysis_snapshot(main),
    }
    context.update(_condition_snapshot(main, context))
    context["group_issue"] = main._group_issue() if hasattr(main, "_group_issue") else ""
    context["formula_chain"] = formula_chain(context)
    context["advice"] = []
    context["trace"] = []
    context["conflict"] = ""
    current = next((r for r in rows if r["row"] == context["waveform_row"]), None)
    if context["measuring"] or context["replaying"]:
        from .measurements import detect_extrema
        if n >= 8:
            lows, highs = detect_extrema(xs, ys)
            context["live_counts"] = (len(lows), len(highs))
            context["live_span"] = float(max(ys) - min(ys))
            context["min_points_mm"] = [_round(x * 10 + origin, 1) for x, _ in lows[:4]]
            context["max_points_mm"] = [_round(x * 10 + origin, 1) for x, _ in highs[:4]]
        if n:
            context["advice"].append(f"第 {n} 个采样点　{xs[n-1]*10+origin:.1f} mm · {ys[n-1]:.2f} dB")
        if n >= 8:
            context["advice"].append(f"当前声压起伏 {context['live_span']:.2f} dB。"
                                     "极值仅按已到达的采样点暂估，结束后再填表。")
    elif hasattr(main, "_trials") and rows:
        from .trials import check_row, summarize, comparison
        if current and n:
            context["trace"], context["conflict"] = _trace_valleys(xs, ys, origin, lows, current)
        if not n or current:
            valid = [r for r in main._trials() if not check_row(r)]
            records = summarize(valid)
            if len(valid) > 1:
                context["advice"].append(comparison(records))
                if len(records) > 1:
                    for g in records:
                        context["advice"].append(
                            f"{g['temp']:g} ℃ · {g['freq_khz']:g} kHz · {g['source']}　"
                            f"{g.get('n', 1)} 次，{g['v_exp']:.2f} m/s，"
                            f"相对误差 {g['error']:.2f}%　{g.get('uncertainty', '')}")
            if context["formula_chain"]["speed_mps"] is not None and context["formula_chain"]["row"]:
                context["advice"].append("报告建议　" + _report_tip(context))
    if not n and not rows and not groups and not context["measuring"] and not context["replaying"] and temp_target is not None and freq_khz:
        gap = (331.3 + .606 * temp_target) / (2 * freq_khz)
        context["advice"].append(
            f"按设定 {temp_target:g} ℃、{freq_khz:g} kHz，理论半波长约 {gap:.1f} mm。"
            f"第一谷至第四谷预计相距 {3*gap:.1f} mm，另留寻谷余量。仅用于规划。")
        if context["direction"] == "前进" and position_mm is not None and position_mm + 3 * gap >= 500:
            context["advice"].append(f"距 500 mm 上限仅余 {max(0.,500-position_mm):.1f} mm。先检查起点或调整频率，再人工确认。")
            context["travel_warning"] = True
        context["advice"].append("比较温度时保持频率不变，比较频率时保持温度不变。重复测量请独立采集。")
    context["diagnosis"] = diagnose_experiment(context)
    return context


def _trace_valleys(xs, ys, origin, lows, row):
    """按真实采样序号定位波谷。平底只引用区间，不把中心当成一个采样点。"""
    trace, conflict = [], ""
    for col, (distance, pressure) in enumerate(lows[:4]):
        x = float(f"{distance * 10 + origin:.1f}")
        ref = ""
        for i, value in enumerate(ys):
            if value != pressure or i == 0 or ys[i-1] <= pressure:
                continue
            j = i
            while j + 1 < len(ys) and ys[j+1] == pressure:
                j += 1
            if j+1 < len(ys) and ys[j+1] > pressure and (xs[i]+xs[j])/2 == distance:
                ref = f"#{i+1}" if i == j else f"#{i+1}–{j+1} 中心"
                break
        if not ref:
            continue
        actual = row["min_mm"][col]
        trace.append((ref, f"{x:.1f}", f"{pressure:.2f}", "缺失" if actual is None else f"{actual:.1f}"))
        if not conflict and actual != x:
            conflict = (f"第 {row['row']} 次第 {col+1} 谷与 {ref} 不符，请核对 {x:.1f} mm。"
                        if actual is not None else
                        f"第 {row['row']} 次极小值第 {col+1} 点缺失，请核对 {ref}。")
    return trace, conflict


def _report_tip(context):
    if context["conflict"]:
        return "保留手填读数和原始采样，说明选点差异后再引用。"
    if context["group_issue"]:
        return "先处理表格中的条件或读数问题，再引用分组均值。"
    if context["estimate_from_setting"]:
        return "将声速标注为按设定估算，补查原始频率，不能作为本次实测。"
    if context["analysis"].get("v_meas_mps") is not None:
        four = context["formula_chain"]["speed_mps"]
        analysis = context["analysis"]["v_meas_mps"]
        return f"四点法 {four:.2f} m/s 与波形分析 {analysis:.2f} m/s 相差 {abs(four-analysis):.2f} m/s。核对首末谷，解释选点差异。"
    return "注明四点读数和频率依据。没有原始波形时，不引用波形分析的不确定度。"


def _analysis_snapshot(main):
    result = _get(main, "_analysis_result") or {}
    if not isinstance(result, dict) or not result:
        return {"available": False}
    quality = result.get("quality") or {}
    speed = result.get("speed_uncertainty") or {}
    theory = result.get("theory") or {}
    consensus = result.get("consensus") or {}
    return {
        "available": True,
        "wavelength_cm": _round(result.get("wavelength_cm"), 4),
        "u_wavelength_cm": _round(result.get("u_wavelength_cm"), 4),
        "v_meas_mps": _round(result.get("v_meas_mps"), 2),
        "u_mps": _round(speed.get("u_mps"), 2),
        "U95_mps": _round(speed.get("U95_mps"), 2),
        "v_theory_mps": _round(theory.get("v_mps"), 2),
        "delta_vs_theory_mps": _round(result.get("delta_vs_theory_mps"), 2),
        "primary_method": result.get("primary_method"),
        "spread": _round(consensus.get("relative_spread"), 4) if consensus.get("n_methods", 0) > 1 else None,
        "quality_score": quality.get("score"),
        "quality_grade": quality.get("grade"),
        "quality_reasons": quality.get("reasons") or [],
        "n_valleys": len(result.get("valleys") or []),
        "n_peaks": len(result.get("peaks") or []),
        "valley_mm": [_round(v, 1) for v in list(result.get("valley_mm") or [])[:8]],
        "peak_mm": [_round(v, 1) for v in list(result.get("peak_mm") or [])[:8]],
        "half_wavelength_cm": _round(result.get("half_wavelength_cm"), 4),
        "frequency_hz": _round(result.get("frequency_hz"), 1),
        "temperature_c": _round(result.get("temperature_c"), 1),
        "frequency_basis": "分析时设定",
        "temperature_basis": "分析时当前设定",
        "note": "理论声速只作对照，不得建议修改原始数据去贴近理论值。",
    }


SOURCE_SPEED_LABELS = {
    "measured": "实测声速",
    "simulated": "模拟声速 · 非实测",
    "imported": "回放声速 · 非实测",
    "none": "声速",
}

STAGE_NAMES = ("实验前规划", "采集与校验", "测后复核", "报告审核")

STAGE_PROMPTS = {
    "实验前规划": "根据当前设备连接和当前设定，说明实验前还要确认哪些事项。不要把当前设定写成记录条件。",
    "采集与校验": "结合当前曲线、采样点和极小/极大数量，说明还缺哪些证据，以及下一步如何校验。",
    "测后复核": "按极小值四点、相邻间距、平均半波长、波长和 v=λf 复核当前结果，并区分数据来源、当前设定与记录条件。",
    "报告审核": "根据已有记录、质量原因和公式证据，列出报告结论依据，以及仍需人工确认的内容。",
}

REVIEW_PROMPTS = {
    "processing": (
        "请复核数据处理页的温度-声速与频率-声速趋势、异常点和误差来源。"
        "拟合、散点和相关系数只能依据原始实验点，不得把插值点当作实验数据。"
        "请区分数据来源、当前设定与记录条件。不要修改原始数据，结论需人工审核。"
    ),
    "report": (
        "请复核当前报告的数据来源、当前设定、记录条件、公式链、不确定度和结论是否一致。"
        "没有记录的条件应视为未记录。不要自动填写结论，结论需人工审核。"
    ),
}


def _group_source_label(rec: Any) -> str:
    """历史组没有来源字段时只能写来源未知，不得套用当前采集模式。"""
    raw = ""
    if isinstance(rec, dict):
        raw = str(rec.get("source_label") or rec.get("source") or rec.get("data_source") or "").strip()
    key = raw.lower()
    mapping = {
        "measured": "实测",
        "实测": "实测",
        "imported": "导入回放 · 非实测",
        "导入": "导入回放 · 非实测",
        "导入回放": "导入回放 · 非实测",
        "导入回放 · 非实测": "导入回放 · 非实测",
        "导入回放 · 非实测（缺项按设定估算）": "导入回放 · 非实测（缺项按设定估算）",
        "离线模拟 · 非实测": "离线模拟 · 非实测",
        "合成示例 · 非实测": "合成示例 · 非实测",
        "simulated": "离线模拟 · 非实测",
        "模拟": "离线模拟 · 非实测",
        "离线模拟": "离线模拟 · 非实测",
        "synthetic": "合成示例 · 非实测",
        "合成": "合成示例 · 非实测",
        "合成示例": "合成示例 · 非实测",
        "unknown": "来源未知",
        "来源未知": "来源未知",
    }
    for label in ("手录 · 非实测", "历史记录 · 非实测（原实测）"):
        mapping[label] = label
    label = mapping.get(key, mapping.get(raw, "来源未知"))
    if raw.endswith("（条件已修订）") and raw.removesuffix("（条件已修订）") in mapping:
        label = raw
    if raw.startswith("CSV 导入 · 非实测（原标记 ") and raw.endswith("）"):
        return raw
    return f"CSV 导入 · 非实测（原标记 {label}）" if isinstance(rec, dict) and rec.get("from_csv") else label


def review_prompt(kind: str) -> str:
    return REVIEW_PROMPTS.get(kind, REVIEW_PROMPTS["processing"])


def _source_of(main: Any) -> str:
    if hasattr(main, "_active_source"):
        try:
            source = main._active_source()
            if source in SOURCE_SPEED_LABELS:
                return source
        except Exception:
            pass
    source = _get(main, "_data_source")
    if source in ("measured", "simulated", "imported"):
        return source
    if _get(main, "_playback"):
        return "imported"
    return "none"


def _condition_snapshot(main: Any, context: Dict[str, Any]) -> Dict[str, Any]:
    source = _source_of(main)
    recorded_temp = None
    recorded_freq = None
    if source == "imported":
        file_cond = _get(main, "_file_conditions")
        if isinstance(file_cond, (tuple, list)) and file_cond:
            recorded_temp = _num(file_cond[0]) if len(file_cond) > 0 else None
            recorded_freq = _num(file_cond[1]) if len(file_cond) > 1 else None
            if recorded_freq is not None and recorded_freq <= 0:
                recorded_freq = None
    elif source in ("measured", "simulated"):
        metas = _get(main, "_min_row_meta") or {}
        if context.get("point_count") and "waveform_row" in context:
            row = context["waveform_row"]
            metas = {row: metas[row]} if row in metas else {}
        if isinstance(metas, dict) and metas:
            temps = {_round(item.get("temp"), 3) for item in metas.values() if isinstance(item, dict)}
            freqs = {_round(item.get("freq_khz"), 3) for item in metas.values() if isinstance(item, dict)}
            temps.discard(None)
            freqs.discard(None)
            if len(temps) == 1:
                recorded_temp = next(iter(temps))
            if len(freqs) == 1:
                recorded_freq = next(iter(freqs))
    row_meta = (_get(main, "_min_row_meta") or {}).get(context.get("waveform_row"), {})
    if row_meta.get("edited"):
        recorded_temp, recorded_freq = row_meta["temp"], row_meta["freq_khz"]
    estimated = source == "imported" and recorded_freq is None and bool(
        (context.get("analysis") or {}).get("available") or context.get("reading_rows")
    )
    speed_label = SOURCE_SPEED_LABELS.get(source, "声速")
    recorded_bits = []
    recorded_bits.append("未记录" if recorded_temp is None else f"{recorded_temp:g} ℃")
    recorded_bits.append("未记录" if recorded_freq is None else f"{recorded_freq:g} kHz")
    return {
        "data_source": source,
        "speed_label": speed_label,
        "setting_temperature_c": context.get("temperature_target_c"),
        "setting_frequency_khz": context.get("frequency_khz"),
        "recorded_temperature_c": _round(recorded_temp, 1),
        "recorded_frequency_khz": _round(recorded_freq, 3),
        "recorded_condition_text": " · ".join(recorded_bits),
        "estimate_from_setting": estimated,
        "source_note": main._row_source_label(context["waveform_row"]) if row_meta and hasattr(main, "_row_source_label") else {
            "measured": "硬件实测",
            "simulated": "离线模拟 · 非实测",
            "imported": "导入回放 · 非实测",
            "none": "尚无数据",
        }.get(source, "尚无数据"),
    }


def _fmt(value: Any, unit: str = "", digits: int = 2) -> str:
    number = _num(value)
    if number is None:
        return "未记录"
    text = f"{number:.{digits}f}".rstrip("0").rstrip(".")
    return f"{text} {unit}".strip()


def _complete_min_row(context: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    for row in reversed(context.get("reading_rows") or []):
        if context.get("point_count") and "waveform_row" in context and row["row"] != context["waveform_row"]:
            continue
        lows = row.get("min_mm") or []
        if len(lows) == 4 and all(_num(v) is not None for v in lows):
            return row
    return None


def _row_condition_note(row: Optional[Dict[str, Any]], context: Dict[str, Any]) -> Dict[str, Any]:
    """选中行只用该行真实记录；没有记录时才标明按记录时设定估算。"""

    source = (row or {}).get("source") or context.get("data_source") or "none"
    recorded_temp = _num((row or {}).get("recorded_temp_c"))
    recorded_freq = _num((row or {}).get("recorded_freq_khz"))
    setting_temp = _num((row or {}).get("temp_c", context.get("setting_temperature_c")))
    setting_freq = _num((row or {}).get("freq_khz", context.get("setting_frequency_khz")))
    estimated = recorded_freq is None or recorded_temp is None
    if recorded_temp is not None and recorded_freq is not None:
        condition_text = f"记录条件 {recorded_temp:g} ℃ · {recorded_freq:g} kHz"
        estimated = False
    elif recorded_temp is not None or recorded_freq is not None:
        condition_text = (
            f"记录条件 {_fmt(recorded_temp, '℃', 1)} · {_fmt(recorded_freq, 'kHz', 3)}；"
            "缺项按记录时设定估算"
        )
    else:
        condition_text = "记录条件未记录，按记录时设定估算"
    return {
        "source": source,
        "recorded_temp_c": recorded_temp,
        "recorded_freq_khz": recorded_freq,
        "setting_temp_c": setting_temp,
        "setting_freq_khz": setting_freq,
        "estimated": estimated and source != "none",
        "condition_text": condition_text,
        "basis": (row or {}).get("condition_basis") or "未记录",
    }


def formula_chain(context: Dict[str, Any]) -> Dict[str, Any]:
    """把已有读数和分析结果排成可核对的公式证据链，缺项不补造，不重算。"""

    analysis = context.get("analysis") or {}
    row = _complete_min_row(context)
    minima = []
    minima_origin = "待采集"
    if row:
        minima = [_num(v) for v in row["min_mm"]]
        minima_origin = f"极值表第 {row.get('row')} 次"
    elif analysis.get("valley_mm"):
        minima = [_num(v) for v in analysis.get("valley_mm")[:4]]
        minima_origin = "波形分析已检出的极小值"
    maxima = []
    if row:
        maxima = [v for v in (row.get("max_mm") or []) if _num(v) is not None]
    elif context.get("max_points_mm"):
        maxima = list(context.get("max_points_mm") or [])

    gaps = []
    if len(minima) == 4 and all(v is not None for v in minima):
        gaps = [round(minima[i + 1] - minima[i], 2) for i in range(3)]

    note = _row_condition_note(row, context)
    source = note["source"]
    half = wavelength_mm = speed = theory = error = None
    evidence_origin = "本次波形分析结果"
    speed_label = SOURCE_SPEED_LABELS.get(source, "声速")
    if row:
        # 选中行的物理计算仅使用该行的真实条件；缺失时沿用已有
        # 读数核对算法按记录时的设定估算，绝不拼接另一段波形分析的结果。
        from .measurements import make_group
        rt, rf = note.get("recorded_temp_c"), note.get("recorded_freq_khz")
        t = rt if rt is not None else note.get("setting_temp_c")
        f = rf if rf is not None else note.get("setting_freq_khz")
        frequency_basis = "该行记录频率" if rf is not None else "记录时设定频率（估算）"
        temperature_basis = "该行记录温度" if rt is not None else "记录时设定温度（估算）"
        freq_note = f"{frequency_basis} {_fmt(f, 'kHz', 3)}"
        temp_note = f"{temperature_basis} {_fmt(t, '℃', 1)}"
        if note.get("estimated") and source == "measured":
            speed_label = "按设定估算声速"
        evidence_origin = f"第 {row.get('row')} 次读数 · 四点法"
        if t is not None and f is not None and f > 0:
            try:
                high_values = list(row.get("max_mm") or [])[:4]
                high_values += [None] * (4-len(high_values))
                g = make_group(t, f, list(row["min_mm"]), high_values)
                half, wavelength_mm = g.get("half_wl"), g.get("wavelength")
                speed, theory, error = g.get("v_exp"), g.get("v_theory"), g.get("error")
            except (ValueError, TypeError):
                pass
    else:
        if analysis.get("half_wavelength_cm") is not None:
            half = round(float(analysis["half_wavelength_cm"]) * 10.0, 2)
        if analysis.get("wavelength_cm") is not None:
            wavelength_mm = round(float(analysis["wavelength_cm"]) * 10.0, 2)
        speed = analysis.get("v_meas_mps")
        theory = analysis.get("v_theory_mps")
        if speed is not None and theory:
            error = abs(float(speed) - float(theory)) / float(theory) * 100.0
        freq_note = f"{analysis.get('frequency_basis') or '分析时设定'} {_fmt(analysis.get('frequency_hz'), 'Hz', 1)}"
        temp_note = f"{analysis.get('temperature_basis') or '分析时设定'} {_fmt(analysis.get('temperature_c'), '℃', 1)}"

    def step(name, value, origin):
        return {"name": name, "value": value, "origin": origin}

    steps = [
        step(
            "极小值四点",
            "待采集" if len(minima) < 4 or any(v is None for v in minima)
            else "、".join(f"{v:.1f} mm" for v in minima),
            minima_origin if minima else "待采集",
        ),
        step(
            "相邻间距",
            "待采集" if len(gaps) < 3 else "、".join(f"{g:.2f} mm" for g in gaps),
            "由已记录极小值位置相减" if gaps else "待采集",
        ),
        step(
            "平均半波长",
            "未记录" if half is None else f"{float(half):.2f} mm",
            evidence_origin if half is not None else "未记录",
        ),
        step(
            "波长 λ",
            "未记录" if wavelength_mm is None else f"{float(wavelength_mm):.2f} mm",
            evidence_origin if wavelength_mm is not None else "未记录",
        ),
        step(
            "v = λf",
            "未记录" if speed is None else f"{speed_label} {float(speed):.2f} m/s",
            freq_note,
        ),
        step(
            "理论对照 / 相对误差",
            "未记录" if theory is None else (
                f"理论 {float(theory):.2f} m/s"
                + ("" if error is None else f" · 相对误差 {float(error):.2f}%")
            ),
            temp_note,
        ),
    ]
    return {
        "steps": steps,
        "maxima_mm": maxima,
        "maxima_note": "极大值单独记录，不参与极小值波长计算。",
        "u_mps": analysis.get("u_mps"),
        "U95_mps": analysis.get("U95_mps"),
        "quality_grade": analysis.get("quality_grade"),
        "quality_score": analysis.get("quality_score"),
        "quality_reasons": list(analysis.get("quality_reasons") or []),
        "speed_label": speed_label,
        "frequency_note": freq_note,
        "temperature_note": temp_note,
        "estimated_from_setting": bool(note.get("estimated")),
        "condition_text": note.get("condition_text"),
        "row": None if not row else row.get("row"),
        "speed_mps": speed,
        "wavelength_mm": wavelength_mm,
    }


def _shown(value: Any) -> str:
    text = "" if value is None else str(value).strip()
    if text in ("", "待采集", "—", "None"):
        return "未记录"
    return text


def evidence_sections(context: Dict[str, Any]) -> Dict[str, Any]:
    """AI 页紧凑证据。只整理已有公式链和分析值，缺项写未记录，不重算。"""

    chain = context.get("formula_chain") or formula_chain(context)
    steps = {str(step.get("name") or ""): step for step in (chain.get("steps") or [])}

    def step_value(name: str) -> str:
        return _shown((steps.get(name) or {}).get("value"))

    speed = step_value("v = λf")
    theory = step_value("理论对照 / 相对误差")
    u_mps = chain.get("u_mps")
    u95 = chain.get("U95_mps")
    if u_mps is None and u95 is None:
        uncertainty = "未记录"
    else:
        uncertainty = (
            f"{'未记录' if u_mps is None else u_mps} / "
            f"{'未记录' if u95 is None else u95} m/s"
        )
    grade = chain.get("quality_grade")
    score = chain.get("quality_score")
    reasons = [str(item) for item in (chain.get("quality_reasons") or []) if item]
    if grade in (None, "") and score in (None, "") and not reasons:
        quality = "未记录"
    else:
        bits = []
        if grade not in (None, ""):
            bits.append(str(grade))
        if score not in (None, ""):
            bits.append(str(score))
        quality = " · ".join(bits)
        if reasons:
            quality = (quality + "；" if quality else "") + "；".join(reasons)
        elif not quality:
            quality = "未记录"

    setting_temp = _fmt(context.get("setting_temperature_c"), "℃", 1)
    setting_freq = _fmt(context.get("setting_frequency_khz"), "kHz", 3)
    return {
        "conclusion": "声速：未记录" if speed == "未记录" else speed,
        "source": _shown(context.get("source_note") or "尚无数据"),
        "settings": f"{setting_temp} · {setting_freq}",
        "recorded": _shown(context.get("recorded_condition_text") or "未记录 · 未记录"),
        "chain": [
            ("极小值四点", step_value("极小值四点")),
            ("相邻间距", step_value("相邻间距")),
            ("平均半波长", step_value("平均半波长")),
            ("波长 λ", step_value("波长 λ")),
            ("声速", speed),
            ("理论差", theory),
            ("u / U95", uncertainty),
            ("质量原因", quality),
        ],
    }


def review_lines(context):
    """界面和提问共用同一份核对依据。四点法与波形分析各自使用原有结果。"""
    chain = context["formula_chain"]
    analysis = context["analysis"]
    lines = []
    if chain["row"] is not None:
        lines.append(f"第 {chain['row']} 次 · 教学四点法　{chain['steps'][4]['value']}")
        if not context.get("trace"):
            lines.append(f"极小值　{chain['steps'][0]['value']}")
        lines.append(f"相邻间距　{chain['steps'][1]['value']}")
        if chain["speed_mps"] is not None:
            lines.append(f"λ = 2 × (x₄ − x₁) ÷ 3 = {chain['steps'][3]['value']}")
            lines.append(f"v = λf　{chain['frequency_note']}，毫米乘千赫即为米每秒。")
            lines.append(chain["steps"][5]["value"] + "　" + chain["temperature_note"])
        else:
            lines.append("暂不计算，请核对极小值顺序和频率。")
        lines.append(f"极大值已填 {len(chain['maxima_mm'])} / 4 个，单独记录，不参与四点法。")
    elif context["point_count"] and not (context.get("measuring") or context.get("replaying")):
        lines.append("本次没有完整的四点读数，暂不计算教学声速。")
    speed = analysis.get("v_meas_mps")
    if speed is not None:
        method = {"valley_regression": "极小值位置回归", "valley_spacing": "极小值间距",
                  "teaching_four_minima": "四点法"}.get(analysis["primary_method"], "波谷分析")
        lines.append(f"波形分析 · {method}　{speed:.2f} m/s")
        lines.append(f"使用 {analysis['n_valleys']} 个波谷　分析频率 {_fmt(analysis['frequency_hz'], 'Hz', 1)}")
        if chain["speed_mps"] is not None and chain["row"] is not None:
            delta = chain["speed_mps"] - speed
            lines.append(f"四点法减波形分析 = {delta:+.2f} m/s。四点法用表中首尾点，波形分析用算法定位的波谷。")
        if context["estimate_from_setting"]:
            lines.append("文件未提供频率，声速按导入时的设定估算。")
        lines.append(f"仅波形分析　标准不确定度 u = {_fmt(analysis['u_mps'], 'm/s')}　"
                     f"扩展不确定度 U95 = {_fmt(analysis['U95_mps'], 'm/s')}")
        lines.append(f"理论对照　{_fmt(analysis['v_theory_mps'], 'm/s')}，不参与修正。")
    if analysis.get("available"):
        lines.append("质量依据　" + context["diagnosis"]["quality"])
        if analysis.get("spread") is not None:
            lines.append(f"算法间波长离散度 {analysis['spread']:.1%}。质量分反映波形和算法一致性，不代表接近理论值。")
    return lines


def diagnose_experiment(context: Dict[str, Any]) -> Dict[str, Any]:
    """本地确定性诊断。只根据快照判断阶段、证据和下一步，不调用模型。"""

    points = int(context.get("point_count") or 0)
    rows = context.get("reading_rows") or []
    groups = context.get("data_groups") or []
    analysis = context.get("analysis") or {}
    minima = context.get("min_points_mm") or []
    maxima = context.get("max_points_mm") or []
    complete = _complete_min_row(context) is not None
    score = analysis.get("quality_score")
    reasons = [str(item) for item in (analysis.get("quality_reasons") or []) if item]
    source_note = context.get("source_note") or "尚无数据"
    measuring = bool(context.get("measuring"))

    if points <= 0 and not rows and not groups and not measuring and not context.get("replaying"):
        stage = "实验前规划"
        next_step = ("核对温度、频率与行程，再开始测量。" if context.get("serial_connected")
                     else "先选择小车串口并连接，再核对温度和频率。")
    elif context.get("replaying"):
        stage = "采集与校验"
        next_step = "回放中，点「显示全部」可直接填表。"
    elif groups and not rows and not points:
        stage = "报告审核"
        next_step = "到「实验工具 → 比较结果」核对来源和条件。"
    elif measuring or not complete:
        stage = "采集与校验"
        next_step = ("采集中，停止后自动填入极值表。" if measuring else
                     "本次极小值不足 4 个，请核对波谷与行程。")
        if points and len(minima) >= 4 and not measuring:
            next_step = "本次四点未入表，请检查空行和读数。"
    elif (context.get("formula_chain") or {}).get("speed_mps") is None:
        stage = "测后复核"
        next_step = "检查极小值是否递增、频率是否有效。"
    elif score is not None and float(score) < 55:
        stage = "测后复核"
        next_step = "质量偏低，先核对波形和读数，再决定是否重测。"
    elif not groups:
        stage = "测后复核"
        next_step = "核对四个波谷位置，再保存实验。"
    else:
        stage = "报告审核"
        next_step = "到「实验工具 → 生成报告」核对来源和结论。"

    if measuring or context.get("replaying"):
        lows, highs = context.get("live_counts", (0, 0))
        if points < 8:
            advice = "采样不足，等待更多点。"
        elif context.get("live_span", 0) < 1:
            advice = "声压变化不足 1 dB，核对信号与探头。"
        elif lows < 4:
            advice = "波谷尚不足，留意行程与信号。"
        else:
            advice = "已出现四个波谷，停止后核对间距。"
        next_step = advice + (" 可点「显示全部」。" if context.get("replaying") else "")
    elif context.get("travel_warning"):
        next_step = "预计行程不足，先核对起点和频率。"
    elif context.get("conflict"):
        next_step = context["conflict"]
    elif context.get("group_issue") and (complete or not points):
        next_step = context["group_issue"]
    elif context.get("estimate_from_setting") and complete and not measuring:
        next_step = "缺少记录频率，按记录时设定估算。请核对原文件。"

    if analysis.get("available"):
        quality = f"{analysis.get('quality_grade') or '—'} · {analysis.get('quality_score') if score is not None else '—'}"
        if reasons:
            quality += "；" + "；".join(reasons[:3])
    else:
        quality = "尚无质量评估"

    evidence = (
        f"采样 {points} 点 · 极小 {context.get('live_counts', (len(minima), len(maxima)))[0]} · "
        f"极大 {context.get('live_counts', (len(minima), len(maxima)))[1]} · "
        f"已存 {context.get('group_count', len(groups))} 组"
    )
    return {
        "stage": stage,
        "stage_index": STAGE_NAMES.index(stage),
        "evidence": evidence,
        "quality": quality,
        "next_step": next_step,
        "source_label": "本地确定性诊断",
        "data_source_note": source_note,
        "prompt": STAGE_PROMPTS[stage],
        "generated_by_model": False,
    }


def local_reading_report(context: Dict[str, Any]) -> str:
    """本地核对读数。沿用已有 make_group 结果，并标明来源与条件。"""

    rows = context.get("reading_rows") or []
    source = context.get("data_source") or "none"
    speed_label = context.get("speed_label") or SOURCE_SPEED_LABELS.get(source, "声速")
    lines = [
        f"本机计算　当前设定 {_fmt(context.get('setting_temperature_c'), '℃', 1)} · "
        f"{_fmt(context.get('setting_frequency_khz'), 'kHz', 3)}",
    ]
    if context.get("estimate_from_setting"):
        lines.append("未记录频率的回放按记录时设定估算。")
    if not rows:
        lines.append("当前还没有读数。请完成一次测量，或在主窗口导入波形并点击「显示全部」。")
        return "\n".join(lines)

    from .measurements import make_group

    for row in rows:
        lows, highs = row.get("min_mm") or [], row.get("max_mm") or []
        note = _row_condition_note(row, context)
        recorded_temp = note.get("recorded_temp_c")
        recorded_freq = note.get("recorded_freq_khz")
        temp = recorded_temp if recorded_temp is not None else row.get("temp_c")
        freq = recorded_freq if recorded_freq else row.get("freq_khz")
        heading = f"**第 {row.get('row')} 次**　{_group_source_label(row)}　{note.get('condition_text')}"
        if note["estimated"]:
            heading += f"（采用 {_fmt(temp, '℃', 1)} · {_fmt(freq, 'kHz', 3)}）"
        if None in lows or len(lows) < 4:
            lines.append(heading + f"\n还缺 {list(lows).count(None)} 个极小值，暂不计算声速。")
            continue
        if temp is None or not freq:
            lines.append(heading + "\n该行没有可用的温度或频率，暂不计算声速。")
            continue
        try:
            result = make_group(temp, freq, lows, highs)
        except ValueError as error:
            lines.append(heading + "\n" + str(error))
            continue
        peaks = [x for x in highs if x is not None]
        peak_note = f"极大值已记录 {len(peaks)} / 4 个，不参与波长计算。"
        if any(a >= b for a, b in zip(peaks, peaks[1:])):
            peak_note = "极大值位置未依次递增，请对照波形复核。极大值不参与波长计算。"
        row_label = SOURCE_SPEED_LABELS.get(row.get("source") or source, speed_label)
        if note.get("estimated") and note.get("source") == "measured":
            row_label = "按设定估算声速"
        lines.append(
            f"{heading}\n平均间距 {result['half_wl']:.2f} mm　波长 {result['wavelength']:.2f} mm\n"
            f"{row_label} **{result['v_exp']:.2f} m/s**　理论值 {result['v_theory']:.2f} m/s　"
            f"相对误差 {result['error']:.2f}%\n{peak_note}"
        )
    if context.get("conflict"):
        lines.append(context["conflict"])
    if context.get("trace"):
        lines.append(f"第 {context['waveform_row']} 次采样依据　" + "，".join(
            f"{ref} {x} mm / {p} dB" for ref, x, p, _ in context["trace"]))
    lines.append("计算依据　波长 = 2 × (第 4 个极小值位置 − 第 1 个位置) ÷ 3。极大值单独记录。")
    lines.extend(context.get("advice", []))
    return "\n\n".join(lines)


def stage_brief(context: Dict[str, Any]) -> Dict[str, Any]:
    """当前阶段的证据摘要，供助手首屏直接展示。"""

    diagnosis = context.get("diagnosis") or diagnose_experiment(context)
    chain = context.get("formula_chain") or formula_chain(context)
    stage = diagnosis.get("stage")
    lines = [
        f"数据来源：{context.get('source_note') or '尚无数据'}",
        f"当前设定温度：{_fmt(context.get('setting_temperature_c'), '℃', 1)}",
        f"当前设定频率：{_fmt(context.get('setting_frequency_khz'), 'kHz', 3)}",
        f"记录条件：{context.get('recorded_condition_text') or '未记录 · 未记录'}",
        f"证据完整度：{diagnosis.get('evidence')}",
        f"数据质量：{diagnosis.get('quality')}",
    ]
    if stage == "实验前规划":
        cart = "已连接" if context.get("cart_confirmed") else (
            "等待数据" if context.get("serial_connected") else "未连接"
        )
        lines.extend([
            f"小车：{cart}",
            f"信号源：{'已连接' if context.get('signal_connected') else '未连接'}",
            "待确认：串口连接、参数下发和开始测量都需人工操作。",
        ])
    elif stage == "采集与校验":
        lines.extend([
            f"极小值位置：{context.get('min_points_mm') or '待采集'}",
            f"极大值位置：{context.get('max_points_mm') or '待采集'}",
            "极大值单独记录，不进入极小值波长计算。",
        ])
    elif stage == "测后复核":
        if chain.get("u_mps") is not None:
            lines.append(f"当前波形分析 u / U95：{chain.get('u_mps')} / {chain.get('U95_mps')} m/s")
        lines.append(chain.get("condition_text") or "记录条件未记录")
    else:
        groups = context.get("data_groups") or []
        lines.append(f"已存数据组：{len(groups)}")
        lines.append(f"结论依据：{context.get('speed_label') or '声速'}，须能追溯到读数或分析结果。")
        lines.append("待人工确认：来源是否为实测、记录条件是否完整、报告结论是否超出证据。")
    lines.extend(context.get("advice", []))
    return {
        "stage": stage,
        "title": stage,
        "lines": lines,
        "next_step": diagnosis.get("next_step"),
        "prompt": diagnosis.get("prompt"),
        "source_label": "本地确定性诊断",
    }


def format_context(context: Dict[str, Any]) -> str:
    """给系统提示词用的紧凑中文说明。"""

    fit = context.get("fit") or {}
    curve = context.get("curve_sample") or []
    curve_text = "、".join(
        f"({p.get('x_mm')}mm,{p.get('db')}dB)" for p in curve
    )

    lines = [
        "【实验快照】",
        f"时间：{context.get('captured_at')}",
        f"小车：{'已连接' if context.get('cart_confirmed') else '等待数据' if context.get('serial_connected') else '未连接'}"
        f"{(' ' + context.get('serial_port', '')) if context.get('serial_port') else ''}；"
        f"信号源：{'已连接' if context.get('signal_connected') else '未连接'}；"
        f"测量中：{'是' if context.get('measuring') else '否'}",
        f"当前设定温度：{context.get('setting_temperature_c', context.get('temperature_target_c'))} ℃；"
        f"当前温度读数：{context['temperature_current_c'] if context.get('temperature_current_c') is not None else '未记录'} ℃；"
        f"当前设定频率：{context.get('setting_frequency_khz', context.get('frequency_khz'))} kHz；"
        f"记录条件：{context.get('recorded_condition_text') or '未记录 · 未记录'}；"
        f"幅值：{context.get('amplitude_vpp')} Vpp",
        f"电机：速度 {context.get('speed')}，方向 {context.get('direction')}，"
        f"位置 {context.get('position_mm')} mm（500 mm 为软件限位）",
        f"数据点：{context.get('point_count')} 个；曲线抽样：{curve_text or '无'}",
        f"数据来源：{context.get('source_note') or '尚无数据'}；"
        f"声速称谓：{context.get('speed_label') or '声速'}",
        f"拟合：{'有' if fit.get('available') else '无'}；"
        f"波长 {fit.get('wavelength_cm')} cm；{context.get('speed_label') or '声速'} {fit.get('v_fit_mps')} m/s；"
        f"理论 {fit.get('v_theory_mps')} m/s（按{fit.get('theory_basis') or '当前设定'}温度）；"
        f"相对误差 {fit.get('error_pct')}%；"
        f"拟合频率依据：{fit.get('frequency_basis') or '未记录'}；"
        f"极大/极小 {fit.get('max_db')}/{fit.get('min_db')} dB；拟合来源 {fit.get('source') or '—'}",
    ]
    if context.get("estimate_from_setting"):
        lines.append("记录频率未保存。若给出声速，只能称为按记录时设定估算，非实测，不得写成实验声速或实测声速。")
    analysis = context.get("analysis") or {}
    if analysis.get("available"):
        lines.append(
            f"科研分析：波长 {analysis.get('wavelength_cm')}±{analysis.get('u_wavelength_cm')} cm；"
            f"{context.get('speed_label') or '声速'} {analysis.get('v_meas_mps')} m/s，"
            f"u={analysis.get('u_mps')}，U95={analysis.get('U95_mps')}；"
            f"理论对照 {analysis.get('v_theory_mps')} m/s，偏差 {analysis.get('delta_vs_theory_mps')} m/s；"
            f"主算法 {analysis.get('primary_method')}；交叉离散 {analysis.get('spread')}；"
            f"质量 {analysis.get('quality_grade')} {analysis.get('quality_score')}；"
            f"原因：{'；'.join(analysis.get('quality_reasons') or [])}"
        )
        lines.append(analysis.get("note") or "")
    else:
        lines.append("科研分析：当前没有")
    lines.append(f"本次波形极小值位置 (mm)：{context.get('min_points_mm') or '暂无'}，"
                 f"极大值位置 (mm)：{context.get('max_points_mm') or '暂无'}")
    groups = context.get("data_groups") or []
    if groups:
        lines.append("最近数据组：")
        for g in groups:
            lines.append(
                f"- T={g.get('temp_c')}℃ f={g.get('freq_khz')}kHz "
                f"λ={g.get('wavelength_mm')}mm v={g.get('v_exp_mps')}m/s "
                f"来源={g.get('source') or '来源未知'}；"
                f"不确定度={g.get('uncertainty') or '未记录'}；"
                f"质量={g.get('quality') or '未记录'}；"
                f"误差={g.get('error_pct')}%"
            )
    else:
        lines.append("最近数据组：无")

    if context.get("formula_chain"):
        lines.extend(review_lines(context))
        if context.get("trace"):
            lines.append("采样序号、波谷 mm、声压 dB、表中位置 mm：" + str(context["trace"]))
        lines.append("分别说明四点法与波形分析，u 和 U95 仅属于波形分析。缺失项不得补造。")
    if context.get("reading_rows"):
        lines.append("读数表（单位 mm，含手工修改）")
        lines.append(json.dumps(context["reading_rows"], ensure_ascii=False, separators=(",", ":")))
    diagnosis = context.get("diagnosis") or {}
    if diagnosis:
        lines.append(
            f"本地确定性诊断（不是模型结论）：阶段 {diagnosis.get('stage')}；"
            f"{diagnosis.get('evidence')}；质量 {diagnosis.get('quality')}；"
            f"下一步 {diagnosis.get('next_step')}"
        )
    return "\n".join(lines)


def context_digest(context: Dict[str, Any]) -> str:
    """界面上的一行摘要。"""
    fit = context.get("fit") or {}
    bits = [
        f"当前设定 {context.get('temperature_target_c')}℃",
        f"当前设定 {context.get('frequency_khz')}kHz",
        f"{context.get('point_count')}点",
    ]
    if fit.get("v_fit_mps"):
        bits.append(f"{context.get('speed_label') or '声速'} {fit.get('v_fit_mps')}m/s")
        if fit.get("error_pct") is not None:
            bits.append(f"误差{fit.get('error_pct')}%")
    bits.append("测量中" if context.get("measuring") else "待机")
    return " · ".join(str(b) for b in bits)
