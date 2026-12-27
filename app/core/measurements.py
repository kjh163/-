"""声压波形、极值读数和数据组计算。"""

import csv
from math import isfinite

import numpy as np


def read_waveform(path):
    """整行校验后再追加，确保距离、声压和时间始终一一对应。"""
    distance, pressure, time = [], [], []
    with open(path, encoding='utf-8-sig', newline='') as f:
        rows = csv.reader(f)
        next(rows, None)
        for row in rows:
            try:
                d, p, t = map(float, row[:3])
            except ValueError:
                continue
            if all(map(isfinite, (d, p, t))):
                distance.append(d)
                pressure.append(p)
                time.append(t)
    if not distance:
        raise ValueError("没有有效的距离、声压和时间数据")
    return distance, pressure, time


def detect_extrema(distance_cm, pressure_db):
    """按位置返回谷底、波峰的 (cm, dB)。平顶或平底取两端位置的中点。"""
    d = np.asarray(distance_cm, dtype=float)
    p = np.asarray(pressure_db, dtype=float)
    if len(p) < 3 or np.ptp(p) < 1.0:
        return [], []

    from scipy.signal import find_peaks

    def points(signal):
        indices, edges = find_peaks(signal, prominence=0.2 * np.ptp(p),
                                    distance=2, plateau_size=1)
        centers = (d[edges['left_edges']] + d[edges['right_edges']]) / 2
        return sorted(zip(centers.tolist(), p[indices].tolist()))

    return points(-p), points(p)


def make_group(temp, freq_khz, pts, max_pts):
    """相邻极小值点间距为半波长。极大值独立保存，缺测项为 None。"""
    if not all(isfinite(x) for x in [temp, freq_khz, *pts, *max_pts] if x is not None):
        raise ValueError("读数必须为有限数值")
    if freq_khz <= 0 or len(pts) != 4 or any(a >= b for a, b in zip(pts, pts[1:])):
        raise ValueError("频率须为正数，4 个极小值读数须依次递增")
    half_wl = (pts[-1] - pts[0]) / 3
    wavelength = 2 * half_wl
    v_exp = wavelength * freq_khz
    v_theory = 331.3 + 0.606 * temp
    error = abs(v_exp - v_theory) / v_theory * 100
    return {
        'temp': temp, 'freq_khz': freq_khz, 'freq_hz': freq_khz * 1000,
        'pts': pts, 'max_pts': max_pts, 'half_wl': round(half_wl, 2),
        'wavelength': round(wavelength, 2), 'v_exp': round(v_exp, 2),
        'v_theory': round(v_theory, 2), 'error': round(error, 2),
    }


def read_groups(path):
    """兼容六列读数表和带序号、计算结果的导出表。"""
    groups = []
    with open(path, encoding='utf-8-sig', newline='') as f:
        rows = csv.reader(f)
        headers = [s.strip() for s in next(rows, [])]
        start = 1 if headers and headers[0] == '序号' else 0
        source_col = headers.index("数据来源") if "数据来源" in headers else None
        peak_cols = [i for i, h in enumerate(headers) if h.startswith('极大值')][:4]
        for row in rows:
            if len(row) < start + 6:
                continue
            try:
                temp, freq, *pts = map(float, row[start:start + 6])
                peaks = [None] * 4
                for c, i in enumerate(peak_cols):
                    if i < len(row) and row[i].strip():
                        peaks[c] = float(row[i])
                group = make_group(temp, freq, pts, peaks)
                if source_col is not None and source_col < len(row):
                    from .ai_context import _group_source_label
                    label = _group_source_label({"source": row[source_col]})
                    if label != "来源未知":
                        group["source"] = label
                groups.append(group)
            except ValueError:
                continue
    return groups
