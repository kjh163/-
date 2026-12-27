"""波形预处理。所有操作都在副本上进行，不改写调用方的原始采样。"""

from __future__ import annotations

import numpy as np


def as_arrays(distance_cm, pressure_db):
    x = np.asarray(distance_cm, dtype=float)
    y = np.asarray(pressure_db, dtype=float)
    n = min(len(x), len(y))
    x, y = x[:n], y[:n]
    mask = np.isfinite(x) & np.isfinite(y)
    return x[mask], y[mask]


def sort_by_distance(x, y):
    order = np.argsort(x, kind="mergesort")
    return x[order], y[order]


def hampel_flags(y, window=5, n_sigma=3.5):
    """只标记向上的孤立尖峰。驻波谷底又窄又深，不能当成野点抹掉。"""
    y = np.asarray(y, dtype=float)
    flags = np.zeros(len(y), dtype=bool)
    if len(y) < window:
        return flags
    half = window // 2
    for i in range(len(y)):
        lo, hi = max(0, i - half), min(len(y), i + half + 1)
        neighborhood = np.concatenate([y[lo:i], y[i + 1:hi]])
        if len(neighborhood) < 3:
            continue
        med = np.median(neighborhood)
        mad = np.median(np.abs(neighborhood - med))
        scale = 1.4826 * mad if mad > 1e-9 else np.std(neighborhood)
        if scale < 1e-9:
            continue
        if y[i] > np.max(neighborhood) and (y[i] - med) > n_sigma * scale:
            flags[i] = True
    return flags


def detection_trace(y, flags=None):
    """生成仅用于峰谷搜索的副本。窄谷保持原样，只替换向上尖峰。"""
    y = np.asarray(y, dtype=float).copy()
    if flags is not None and np.any(flags):
        idx = np.arange(len(y))
        good = ~flags
        if np.count_nonzero(good) >= 2:
            y[flags] = np.interp(idx[flags], idx[good], y[good])
    return y


def resample_uniform(x, y, n=None):
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    if len(x) < 4:
        return x, y
    if n is None:
        n = max(len(x) * 4, 256)
    grid = np.linspace(x[0], x[-1], n)
    return grid, np.interp(grid, x, y)
