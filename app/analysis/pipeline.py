"""一次测量的完整分析流水线。原始数组只读。"""

from __future__ import annotations

import numpy as np

from .estimators import (
    adjacent_spacing,
    cosine_fit,
    fft_period,
    regression_period,
    teaching_four_minima,
)
from .extrema import detect_extrema_robust
from .preprocess import as_arrays, sort_by_distance
from .quality import assess_quality
from .uncertainty import (
    combine_wavelength,
    speed_uncertainty,
    theory_speed,  # 兼容 analysis 包的公开导入
    theory_uncertainty,
    type_a_half,
)


def _consensus(methods):
    """以极小值回归为锚，只纳入与之相差不超过 8% 的其他算法。"""
    anchor = None
    for key in ("valley_regression", "valley_spacing", "teaching"):
        item = methods.get(key)
        if item and item.get("wavelength_cm"):
            anchor = float(item["wavelength_cm"])
            break
    values = []
    used = []
    for key in ("valley_regression", "valley_spacing", "peak_spacing", "peak_regression", "fft", "cosine"):
        item = methods.get(key)
        if not item or not item.get("wavelength_cm"):
            continue
        wavelength = float(item["wavelength_cm"])
        if key == "cosine" and (item.get("r_squared") or 0) < 0.75:
            continue
        if anchor and abs(wavelength - anchor) / anchor > 0.08:
            continue
        values.append(wavelength)
        used.append(key)
    if not values and anchor:
        values = [anchor]
        used = ["anchor"]
    if not values:
        return None
    arr = np.asarray(values, dtype=float)
    median = float(np.median(arr))
    spread = float((arr.max() - arr.min()) / median) if median else None
    return {
        "wavelength_cm": median,
        "n_methods": int(len(arr)),
        "relative_spread": spread,
        "values_cm": arr.tolist(),
        "methods_used": used,
    }


def analyze_waveform(distance_cm, pressure_db, freq_hz=None, temp_c=None, origin_mm=60.0):
    x_raw, y_raw = as_arrays(distance_cm, pressure_db)
    reversed_travel = bool(len(x_raw) >= 2 and x_raw[-1] < x_raw[0])
    x, y = sort_by_distance(x_raw, y_raw)
    # 峰谷间距和余弦初值只取自当前波形，温度、频率不参与选峰。
    spectrum = fft_period(x, y)
    expected_half = spectrum["half_wavelength_cm"] if spectrum else None
    valleys, peaks, detection = detect_extrema_robust(x, y, expected_half)

    valley_x = [p["x_cm"] for p in valleys]
    peak_x = [p["x_cm"] for p in peaks]
    methods = {
        "teaching": teaching_four_minima(valley_x),
        "valley_spacing": adjacent_spacing(valley_x, "valley_spacing", "全部极小值间距"),
        "peak_spacing": adjacent_spacing(peak_x, "peak_spacing", "全部极大值间距"),
        "valley_regression": regression_period(valley_x, "valley_regression", "极小值位置回归"),
        "peak_regression": regression_period(peak_x, "peak_regression", "极大值位置回归"),
        "fft": spectrum,
        "cosine": cosine_fit(x, y, expected_half),
    }
    consensus = _consensus(methods)

    primary = methods.get("valley_regression") or methods.get("valley_spacing") or methods.get("teaching")
    wavelength_cm = primary["wavelength_cm"] if primary else None
    half_cm = primary["half_wavelength_cm"] if primary else None

    spacing = methods.get("valley_spacing") or {}
    regression = methods.get("valley_regression") or {}
    u_a = type_a_half(spacing.get("spacing_std_cm"), spacing.get("n_intervals"))
    if regression.get("residual_std_cm") is not None and regression.get("n_used", 0) >= 3:
        # 回归残差反映定位重复性，通常比单次间距标准差更稳。
        u_reg = float(regression["residual_std_cm"]) / max(regression["n_used"] - 1, 1) ** 0.5
        u_a = u_reg if u_a is None else min(u_a, max(u_reg, 0.5 * u_a))
    u_lambda_cm = u_half_cm = None
    if wavelength_cm:
        u_lambda_cm, u_half_cm = combine_wavelength(u_a, len(valley_x))

    freq = float(freq_hz) if freq_hz else None
    v_meas = None
    speed_u = None
    if wavelength_cm and freq:
        v_meas = (wavelength_cm / 100.0) * freq  # cm * Hz / 100 = m/s
        u_l_m = (u_lambda_cm / 100.0) if u_lambda_cm else None
        speed_u = speed_uncertainty(wavelength_cm / 100.0, freq, u_l_m)

    theory = None
    if temp_c is not None:
        theory = theory_uncertainty(temp_c)

    amplitude = float(np.ptp(y)) if len(y) else 0.0
    result = {
        "point_count": int(len(x)),
        "distance_reversed": reversed_travel,
        "origin_mm": float(origin_mm),
        "valleys": valleys,
        "peaks": peaks,
        "valley_mm": [p["x_cm"] * 10.0 + origin_mm for p in valleys],
        "peak_mm": [p["x_cm"] * 10.0 + origin_mm for p in peaks],
        "detection": detection,
        "methods": methods,
        "consensus": consensus,
        "primary_method": primary["name"] if primary else None,
        "wavelength_cm": wavelength_cm,
        "half_wavelength_cm": half_cm,
        "u_wavelength_cm": u_lambda_cm,
        "u_half_cm": u_half_cm,
        "frequency_hz": freq,
        "temperature_c": temp_c,
        "v_meas_mps": v_meas,
        "speed_uncertainty": speed_u,
        "theory": theory,
        "amplitude_db": amplitude,
        "raw_unchanged": True,
        "display_note": "平滑曲线与拟合曲线仅用于显示；波长和声速来自实测峰谷或频谱，不向理论值修正。",
    }
    if theory and v_meas:
        result["delta_vs_theory_mps"] = v_meas - theory["v_mps"]
        result["rel_vs_theory"] = abs(v_meas - theory["v_mps"]) / theory["v_mps"]
    result["quality"] = assess_quality(result)
    return result


def format_analysis_brief(result):
    if not result or not result.get("wavelength_cm"):
        q = (result or {}).get("quality") or {}
        return "尚未得到可靠波长。" + (" " + "；".join(q.get("reasons") or []) if q else "")
    lines = []
    wl = result["wavelength_cm"]
    u = result.get("u_wavelength_cm")
    if u:
        lines.append(f"实测波长 {wl:.3f} ± {u:.3f} cm（{result.get('primary_method')}）")
    else:
        lines.append(f"实测波长 {wl:.3f} cm（{result.get('primary_method')}）")
    su = result.get("speed_uncertainty")
    if su:
        lines.append(f"实测声速 {su['v_mps']:.2f} ± {su['u_mps']:.2f} m/s（U95={su['U95_mps']:.2f}）")
    theory = result.get("theory")
    if theory:
        lines.append(f"理论声速 {theory['v_mps']:.2f} m/s（仅对照，不参与修正）")
    cons = result.get("consensus") or {}
    if cons.get("relative_spread") is not None:
        lines.append(f"交叉验证离散度 {cons['relative_spread']:.2%}，参与算法 {cons.get('n_methods')} 个")
    q = result.get("quality") or {}
    lines.append(f"质量 {q.get('grade', '—')}（{q.get('score', '—')} 分）")
    return "\n".join(lines)
