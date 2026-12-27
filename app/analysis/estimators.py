"""多种波长估计。全部基于实测位置，不向理论声速靠拢。"""

from __future__ import annotations

import numpy as np
from scipy.optimize import curve_fit

from .preprocess import resample_uniform, sort_by_distance


def _spacing_stats(positions):
    pos = np.asarray(positions, dtype=float)
    if len(pos) < 2:
        return None
    gaps = np.diff(pos)
    gaps = gaps[gaps > 0]
    if len(gaps) == 0:
        return None
    median = float(np.median(gaps))
    mad = float(np.median(np.abs(gaps - median)))
    if mad > 0 and len(gaps) >= 3:
        keep = np.abs(gaps - median) <= max(3.0 * 1.4826 * mad, 0.25 * median)
        if np.count_nonzero(keep) >= 2:
            gaps = gaps[keep]
    half = float(np.mean(gaps))
    std = float(np.std(gaps, ddof=1)) if len(gaps) >= 2 else 0.0
    return {
        "half_wavelength_cm": half,
        "wavelength_cm": 2.0 * half,
        "n_intervals": int(len(gaps)),
        "spacing_std_cm": std,
        "spacing_cv": float(std / half) if half else None,
        "gaps_cm": gaps.tolist(),
    }


def teaching_four_minima(valley_x_cm):
    """兼容教学规则：按位置取前 4 个极小值，λ = 2*(x4-x1)/3。单位 cm。"""
    xs = sorted(float(v) for v in valley_x_cm)
    if len(xs) < 4:
        return None
    pts = xs[:4]
    half = (pts[-1] - pts[0]) / 3.0
    return {
        "name": "teaching_four_minima",
        "label": "教学四点法",
        "wavelength_cm": 2.0 * half,
        "half_wavelength_cm": half,
        "n_used": 4,
        "points_cm": pts,
    }


def adjacent_spacing(positions, name, label):
    stats = _spacing_stats(positions)
    if not stats:
        return None
    return {
        "name": name,
        "label": label,
        **stats,
        "n_used": stats["n_intervals"] + 1,
    }


def regression_period(positions, name, label):
    xs = np.asarray(sorted(positions), dtype=float)
    if len(xs) < 3:
        return None
    idx = np.arange(len(xs), dtype=float)
    slope, intercept = np.polyfit(idx, xs, 1)
    if slope <= 0:
        return None
    fitted = intercept + slope * idx
    residual = xs - fitted
    dof = max(len(xs) - 2, 1)
    sigma = float(np.sqrt(np.sum(residual ** 2) / dof))
    return {
        "name": name,
        "label": label,
        "half_wavelength_cm": float(slope),
        "wavelength_cm": float(2.0 * slope),
        "n_used": int(len(xs)),
        "residual_std_cm": sigma,
        "r_squared": float(1.0 - np.sum(residual ** 2) / np.sum((xs - xs.mean()) ** 2))
        if np.ptp(xs) > 0 else 0.0,
    }


def fft_period(distance_cm, pressure_db):
    x, y = sort_by_distance(distance_cm, pressure_db)
    if len(x) < 16 or np.ptp(x) <= 0:
        return None
    grid, yu = resample_uniform(x, y)
    yu = yu - np.mean(yu)
    window = np.hanning(len(yu))
    spec = np.abs(np.fft.rfft(yu * window))
    dx = grid[1] - grid[0]
    freqs = np.fft.rfftfreq(len(grid), d=dx)
    if len(spec) < 4:
        return None
    spec[0] = 0
    # 忽略过低频（行程不足一个周期）和过高频（噪声）
    span = grid[-1] - grid[0]
    valid = (freqs > 1.0 / max(span, 1e-6)) & (freqs < 1.0 / max(4 * dx, 1e-6))
    if not np.any(valid):
        return None
    idx = np.argmax(np.where(valid, spec, 0))
    if freqs[idx] <= 0:
        return None
    half = 1.0 / float(freqs[idx])
    return {
        "name": "fft",
        "label": "空间频谱",
        "half_wavelength_cm": half,
        "wavelength_cm": 2.0 * half,
        "peak_magnitude": float(spec[idx]),
        "n_used": int(len(grid)),
    }


def cosine_fit(distance_cm, pressure_db, half_guess_cm=None):
    x, y = sort_by_distance(distance_cm, pressure_db)
    if len(x) < 12:
        return None

    def model(xx, center, amp, half, phase):
        return center + amp * np.cos(2 * np.pi * xx / half + phase)

    center0 = float(np.mean(y))
    amp0 = float(0.5 * np.ptp(y))
    if half_guess_cm and half_guess_cm > 0:
        half0 = float(half_guess_cm)
    else:
        fft = fft_period(x, y)
        half0 = fft["half_wavelength_cm"] if fft else max(np.ptp(x) / 4.0, 1.0)
    try:
        popt, pcov = curve_fit(
            model, x, y,
            p0=[center0, amp0, half0, 0.0],
            bounds=([-np.inf, 0.0, 0.3 * half0, -2 * np.pi],
                    [np.inf, np.inf, 1.8 * half0, 2 * np.pi]),
            maxfev=8000,
        )
    except Exception:
        return None
    half = abs(float(popt[2]))
    fitted = model(x, *popt)
    ss_tot = float(np.sum((y - y.mean()) ** 2))
    ss_res = float(np.sum((y - fitted) ** 2))
    r2 = 1.0 - ss_res / ss_tot if ss_tot > 0 else 0.0
    perr = np.sqrt(np.diag(pcov)) if pcov is not None else [np.nan] * 4
    return {
        "name": "cosine",
        "label": "余弦驻波拟合",
        "half_wavelength_cm": half,
        "wavelength_cm": 2.0 * half,
        "r_squared": float(r2),
        "rmse_db": float(np.sqrt(np.mean((y - fitted) ** 2))),
        "half_stderr_cm": float(perr[2]) if np.isfinite(perr[2]) else None,
        "n_used": int(len(x)),
        "params": {
            "center": float(popt[0]),
            "amplitude": float(popt[1]),
            "phase": float(popt[3]),
        },
        "fit_y": fitted.tolist(),
    }
