"""鲁棒峰谷识别。位置单位与输入距离一致（默认 cm）。"""

from __future__ import annotations

import numpy as np
from scipy.signal import find_peaks

from .preprocess import detection_trace, hampel_flags, sort_by_distance


def _parabolic_x(x, y, i):
    if i <= 0 or i >= len(y) - 1:
        return float(x[i]), float(y[i])
    y0, y1, y2 = float(y[i - 1]), float(y[i]), float(y[i + 1])
    denom = y0 - 2 * y1 + y2
    if abs(denom) < 1e-12:
        return float(x[i]), float(y[i])
    delta = 0.5 * (y0 - y2) / denom
    delta = float(np.clip(delta, -0.6, 0.6))
    if delta >= 0:
        xpos = x[i] + delta * (x[i + 1] - x[i])
    else:
        xpos = x[i] + delta * (x[i] - x[i - 1])
    ypos = y1 - 0.25 * (y0 - y2) * delta
    return float(xpos), float(ypos)


def _min_distance_samples(x, expected_half_cm):
    if len(x) < 3:
        return 2
    spacing = float(np.median(np.diff(x)))
    if spacing <= 0:
        return 2
    if expected_half_cm and expected_half_cm > 0:
        return max(2, int(0.35 * expected_half_cm / spacing))
    return 2


def detect_extrema_robust(distance_cm, pressure_db, expected_half_cm=None):
    """返回谷、峰列表。每项为 dict: x_cm, y_db, index, refined。"""
    x, y = sort_by_distance(np.asarray(distance_cm, float), np.asarray(pressure_db, float))
    if len(y) < 5 or np.ptp(y) < 1.0:
        return [], [], {"outlier_count": 0}

    flags = hampel_flags(y)
    trace = detection_trace(y, flags)
    prominence = max(0.18 * np.ptp(trace), 0.4)
    distance = _min_distance_samples(x, expected_half_cm)

    valleys, vprop = find_peaks(-trace, prominence=prominence, distance=distance, plateau_size=1)
    peaks, pprop = find_peaks(trace, prominence=prominence, distance=distance, plateau_size=1)

    def pack(indices, props, signal):
        points = []
        sample_dx = float(np.median(np.diff(x))) if len(x) > 1 else 0.0
        for k, i in enumerate(indices):
            i = int(i)
            if "left_edges" in props and props["left_edges"][k] != props["right_edges"][k]:
                left, right = int(props["left_edges"][k]), int(props["right_edges"][k])
                xpos = 0.5 * (x[left] + x[right])
                ypos = float(signal[i])
            else:
                xpos, ypos = _parabolic_x(x, signal, i)
                if sample_dx > 0 and abs(xpos - x[i]) > sample_dx:
                    xpos, ypos = float(x[i]), float(signal[i])
            points.append({
                "x_cm": float(xpos),
                "y_db": float(ypos),
                "index": i,
                "refined": True,
            })
        points.sort(key=lambda p: p["x_cm"])
        return points

    valleys = pack(valleys, vprop, y)
    peaks = pack(peaks, pprop, y)
    valleys, peaks = _enforce_alternating(valleys, peaks)
    rejected = _rejected_trailing(x, y, valleys, peaks, expected_half_cm)
    return valleys, peaks, {
        "outlier_count": int(np.count_nonzero(flags)),
        "outlier_indices": np.flatnonzero(flags).tolist(),
        "prominence_db": float(prominence),
        "min_distance_samples": int(distance),
        "rejected_trailing": rejected,
    }


def _rejected_trailing(x, y, valleys, peaks, expected_half_cm):
    """标出行程末端、间距明显小于半波长的局部起伏。不把它们写回实测极值。"""
    if len(x) < 5 or np.ptp(y) < 1.0:
        return []
    half = expected_half_cm
    if not half or half <= 0:
        kept = [p["x_cm"] for p in valleys]
        if len(kept) >= 3:
            half = float(np.median(np.diff(kept)))
        else:
            return []
    loose_prom = max(0.2 * np.ptp(y), 0.4)
    loose_v, _ = find_peaks(-y, prominence=loose_prom, distance=2, plateau_size=1)
    loose_p, _ = find_peaks(y, prominence=loose_prom, distance=2, plateau_size=1)
    kept_v = [p["x_cm"] for p in valleys]
    kept_p = [p["x_cm"] for p in peaks]
    rejected = []
    span_end = float(x[-1])
    for kind, indices, kept in (("valley", loose_v, kept_v), ("peak", loose_p, kept_p)):
        for i in indices:
            xpos = float(x[int(i)])
            if any(abs(xpos - kx) <= 0.35 for kx in kept):
                continue
            if span_end - xpos > 0.55 * half:
                continue
            nearest = min((abs(xpos - kx) for kx in kept), default=None)
            if nearest is None or nearest >= 0.45 * half:
                continue
            rejected.append({
                "kind": kind,
                "x_cm": xpos,
                "y_db": float(y[int(i)]),
                "nearest_kept_cm": float(nearest),
                "reason": "间距小于半波长，视为行程末端不完整半波",
            })
    rejected.sort(key=lambda item: item["x_cm"])
    return rejected


def _enforce_alternating(valleys, peaks):
    """去掉夹在同类极值之间、幅度更弱的假点。"""
    events = [("v", p) for p in valleys] + [("p", p) for p in peaks]
    events.sort(key=lambda item: item[1]["x_cm"])
    cleaned = []
    for kind, point in events:
        if cleaned and cleaned[-1][0] == kind:
            prev = cleaned[-1][1]
            if kind == "v":
                cleaned[-1] = (kind, point if point["y_db"] < prev["y_db"] else prev)
            else:
                cleaned[-1] = (kind, point if point["y_db"] > prev["y_db"] else prev)
        else:
            cleaned.append((kind, point))
    valleys = [p for k, p in cleaned if k == "v"]
    peaks = [p for k, p in cleaned if k == "p"]
    return valleys, peaks
