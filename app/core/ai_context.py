"""把主窗口的实时实验状态整理成 LLM 可读的上下文。

原则：
- 只取真实控件/数据，不猜测、不补造读数；
- 控制体积：曲线最多 24 个点，数据组最多 5 条；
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
    _, highs = _get(main, "_extrema", ([], []))
    max_points = [_round(x * 10 + origin, 1) for x, _ in highs[:4]]
    rows = []
    if hasattr(main, "reading_tables"):
        for row in range(1, 7):
            minima, maxima = [main._readings(table, row) for table in main.reading_tables]
            if any(v is not None for v in minima + maxima):
                temp, freq = main._row_conditions(row)
                rows.append(dict(row=row, temp_c=temp, freq_khz=freq, min_mm=minima, max_mm=maxima))

    fit_result = _get(main, "fit_result") or {}
    if not isinstance(fit_result, dict):
        fit_result = {}
    wavelength_cm = _num(fit_result.get("wavelength"))
    fit_freq_hz = _num(fit_result.get("frequency_hz"))
    if fit_freq_hz is None and freq_khz is not None:
        fit_freq_hz = freq_khz * 1000.0
    v_fit = None
    if wavelength_cm and fit_freq_hz:
        # 拟合波长单位 cm；cm/100 * Hz = m/s
        v_fit = wavelength_cm / 100.0 * fit_freq_hz

    theory = None
    if temp_target is not None:
        theory = 331.3 + 0.606 * temp_target
    fit_error_pct = None
    if v_fit and theory:
        fit_error_pct = abs(v_fit - theory) / theory * 100.0

    groups: List[Dict[str, Any]] = []
    for rec in list(_get(main, "_data_groups", []) or [])[-5:]:
        if isinstance(rec, dict):
            groups.append(
                {
                    "temp_c": _round(rec.get("temp"), 1),
                    "freq_khz": _round(rec.get("freq_khz"), 2),
                    "wavelength_mm": _round(rec.get("wavelength"), 2),
                    "v_exp_mps": _round(rec.get("v_exp"), 2),
                    "v_theory_mps": _round(rec.get("v_theory"), 2),
                    "error_pct": _round(rec.get("error"), 2),
                }
            )

    min_points = [
        _round(v, 2)
        for v in list(_get(main, "_min_points_list", []) or [])[-8:]
        if _num(v) is not None
    ]

    context: Dict[str, Any] = {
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
            "v_fit_mps": _round(v_fit, 2),
            "v_theory_mps": _round(theory, 2),
            "error_pct": _round(fit_error_pct, 2),
            "max_db": _round(fit_result.get("max_voltage"), 2),
            "min_db": _round(fit_result.get("min_voltage"), 2),
        },
        "data_groups": groups,
    }
    return context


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
        f"温度：目标 {context.get('temperature_target_c')} ℃ / 当前 "
        f"{context['temperature_current_c'] if context.get('temperature_current_c') is not None else '—'} ℃；"
        f"频率：{context.get('frequency_khz')} kHz；幅值：{context.get('amplitude_vpp')} Vpp",
        f"电机：速度 {context.get('speed')}，方向 {context.get('direction')}，"
        f"位置 {context.get('position_mm')} mm（500 mm 为软件限位）",
        f"数据点：{context.get('point_count')} 个；曲线抽样：{curve_text or '无'}",
        f"拟合：{'有' if fit.get('available') else '无'}；"
        f"波长 {fit.get('wavelength_cm')} cm；声速 {fit.get('v_fit_mps')} m/s；"
        f"理论 {fit.get('v_theory_mps')} m/s；相对误差 {fit.get('error_pct')}%；"
        f"极大/极小 {fit.get('max_db')}/{fit.get('min_db')} dB；来源 {fit.get('source') or '—'}",
    ]
    lines.append(f"本次波形极小值位置 (mm)：{context.get('min_points_mm') or '暂无'}，"
                 f"极大值位置 (mm)：{context.get('max_points_mm') or '暂无'}")
    groups = context.get("data_groups") or []
    if groups:
        lines.append("最近数据组：")
        for g in groups:
            lines.append(
                f"- T={g.get('temp_c')}℃ f={g.get('freq_khz')}kHz "
                f"λ={g.get('wavelength_mm')}mm v={g.get('v_exp_mps')}m/s "
                f"误差={g.get('error_pct')}%"
            )
    else:
        lines.append("最近数据组：无")

    if context.get("reading_rows"):
        lines.append("读数表（单位 mm，含手工修改）")
        lines.append(json.dumps(context["reading_rows"], ensure_ascii=False, separators=(",", ":")))
    return "\n".join(lines)


def context_digest(context: Dict[str, Any]) -> str:
    """界面上的一行摘要。"""
    fit = context.get("fit") or {}
    bits = [
        f"{context.get('temperature_target_c')}℃",
        f"{context.get('frequency_khz')}kHz",
        f"{context.get('point_count')}点",
    ]
    if fit.get("v_fit_mps"):
        bits.append(f"v={fit.get('v_fit_mps')}m/s")
        if fit.get("error_pct") is not None:
            bits.append(f"误差{fit.get('error_pct')}%")
    bits.append("测量中" if context.get("measuring") else "待机")
    return " · ".join(str(b) for b in bits)
