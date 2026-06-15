"""
波形数据预处理：周期折叠 + 对称镜像

将原始距离-声压测量数据折叠成归一化半波 (trough→peak)。
核心思路：检测波谷 → 切分周期 → 以波峰为轴镜像右半 → 所有半波叠加。
"""
import numpy as np
from scipy.signal import argrelextrema, find_peaks
from scipy.interpolate import interp1d
from scipy.ndimage import gaussian_filter1d


def find_troughs(voltage, min_depth_ratio=0.3):
    """检测波谷索引

    Args:
        voltage: 声压数组
        min_depth_ratio: 最低深度阈值比例（相对振幅）

    Returns:
        list[int]: 波谷索引列表
    """
    voltage = np.asarray(voltage, dtype=float)
    trough_idx = argrelextrema(voltage, np.less, order=3)[0]
    thresh = voltage.mean() - min_depth_ratio * (voltage.max() - voltage.min())
    troughs = [int(i) for i in trough_idx if voltage[i] < thresh]

    if len(troughs) < 2:
        # 回退：用 find_peaks 找谷
        trough_idx, _ = find_peaks(-voltage, distance=max(3, len(voltage) // 8))
        troughs = [int(i) for i in trough_idx]

    return troughs


def fold_halfwaves(distance, voltage, n_grid=200, smooth_sigma=1.0):
    """折叠原始数据为归一化半波

    步骤：
      1. 检测波谷作为周期边界
      2. trough→trough 切分完整周期
      3. 每周期以波峰为对称轴 → 左半保留, 右半 x 轴镜像
      4. 所有半波叠加到 [0,1] 相位，插值到 n_grid 均匀网格

    Args:
        distance: 距离数组 (cm)
        voltage:  声压数组 (dB)
        n_grid:   输出网格点数
        smooth_sigma: 高斯平滑 sigma (默认 1.0，越小保留越多细节)

    Returns:
        tuple: (phase_grid, spl_interp, spl_smooth)
            - phase_grid: (n_grid,) 归一化相位 [0, 1], 0=trough, 1=peak
            - spl_interp: (n_grid,) 线性插值声压曲线
            - spl_smooth: (n_grid,) 高斯平滑声压曲线

    Raises:
        ValueError: 无法检测到足够波谷或无法提取半波
    """
    distance = np.asarray(distance, dtype=float)
    voltage = np.asarray(voltage, dtype=float)

    troughs = find_troughs(voltage)
    if len(troughs) < 2:
        raise ValueError(f"无法检测到足够的波谷（需要 ≥2 个，检测到 {len(troughs)} 个）")

    # 切分 + 折叠
    lefts, rights = [], []
    for i in range(len(troughs) - 1):
        ts, te = troughs[i], troughs[i + 1]
        px = distance[ts:te + 1].copy()
        py = voltage[ts:te + 1].copy()
        if len(px) < 5:
            continue

        pk = int(np.argmax(py))
        lx, ly = px[:pk + 1], py[:pk + 1]
        rx, ry = px[pk:], py[pk:]

        if len(lx) >= 3:
            ln = (lx - lx[0]) / (lx[-1] - lx[0])
            lefts.append((ln, ly))
        if len(rx) >= 3:
            rn = (rx - rx[0]) / (rx[-1] - rx[0])
            rights.append((1.0 - rn, ry))

    if not lefts and not rights:
        raise ValueError("无法提取半波（数据点不足）")

    # 合并
    all_x = np.concatenate([h[0] for h in lefts] + [h[0] for h in rights])
    all_y = np.concatenate([h[1] for h in lefts] + [h[1] for h in rights])
    order = np.argsort(all_x)
    all_x, all_y = all_x[order], all_y[order]

    # 插值到统一网格
    x_grid = np.linspace(0, 1, n_grid)
    f = interp1d(all_x, all_y, kind='linear', bounds_error=False, fill_value='extrapolate')
    y_grid = f(x_grid)
    y_smooth = gaussian_filter1d(y_grid, sigma=smooth_sigma)

    # 填充 NaN
    mask = np.isnan(y_smooth)
    if mask.any():
        valid = ~mask
        ff = interp1d(x_grid[valid], y_smooth[valid], kind='linear',
                       bounds_error=False, fill_value='extrapolate')
        y_smooth[mask] = ff(x_grid[mask])

    # 也填充插值版的 NaN
    mask_i = np.isnan(y_grid)
    if mask_i.any():
        y_grid[mask_i] = y_smooth[mask_i]

    return x_grid, y_grid, y_smooth


def unfold_to_full(halfwave, x_grid, period, valley_val=None, peak_val=None):
    """将半波曲线展开为覆盖 x_grid 全范围的完整周期波形

    Args:
        halfwave:   半波曲线 (trough→peak), 形状 (n,)
        x_grid:     目标 x 坐标数组
        period:     周期长度 (cm)
        valley_val: 目标波谷值 (None = 使用 halfwave 首尾值)
        peak_val:   目标波峰值 (None = 使用 halfwave 首尾值)

    Returns:
        np.ndarray: 与 x_grid 同形状的预测值
    """
    half = np.asarray(halfwave, dtype=float)
    x_grid = np.asarray(x_grid, dtype=float)

    # 值缩放
    if valley_val is None:
        valley_val = float(half[0])
    if peak_val is None:
        peak_val = float(half[-1])

    h_min, h_max = float(half.min()), float(half.max())
    if h_max > h_min:
        half_norm = (half - h_min) / (h_max - h_min)
    else:
        half_norm = np.zeros_like(half)
    half_scaled = valley_val + half_norm * (peak_val - valley_val)

    # 镜像拼接成完整周期: trough→peak→trough
    full_wave = np.concatenate([half_scaled, half_scaled[-2::-1]])
    n_full = len(full_wave)

    # 逐点查找相位
    y_pred = np.zeros_like(x_grid)
    for i, x_val in enumerate(x_grid):
        phase = (x_val % period) / period
        idx = int(phase * (n_full - 1))
        idx = min(max(idx, 0), n_full - 1)
        y_pred[i] = full_wave[idx]

    return y_pred


def extract_wave_template(distance, voltage, n_template=200, smooth_sigma=1.0):
    """从数据中提取波形模板（半波，trough→peak）

    这是对 fold_halfwaves 的简化封装，返回可直接用于拼接的半波模板。

    Args:
        distance: 距离数组
        voltage:  声压数组
        n_template: 模板分辨率
        smooth_sigma: 平滑度

    Returns:
        tuple: (template, valley_val, peak_val)
            - template: (n_template,) 归一化半波模板 [0, 1]
            - valley_val: 波谷声压值
            - peak_val:   波峰声压值
    """
    _, y_interp, y_smooth = fold_halfwaves(distance, voltage, n_template, smooth_sigma)

    valley_val = float(y_smooth[0])
    peak_val = float(y_smooth[-1])

    # 归一化到 [0, 1]
    ampl = peak_val - valley_val
    if ampl > 0:
        template = (y_smooth - valley_val) / ampl
    else:
        template = np.zeros_like(y_smooth)

    # 强制单调递增
    template = np.maximum.accumulate(template)

    return template, valley_val, peak_val


# ============================================================
# 兼容现有 fitting_thread 的接口
# ============================================================
def tile_template_to_anchors(x, template, anchors, period, valley_val, peak_val):
    """以锚点（峰值）为中心，将模板重复拼接到 x 坐标范围
    
    与 FittingThread._tile_theory_anchors 行为一致。
    """
    x = np.asarray(x, dtype=float)
    template = np.asarray(template)
    n = len(template)
    y = np.full_like(x, valley_val)

    for i in range(len(anchors) - 1):
        x1, x2 = anchors[i], anchors[i + 1]
        if x2 <= x1:
            continue
        mask = (x >= x1) & (x <= x2)
        if not np.any(mask):
            continue
        phase = ((x[mask] - x1) % period) / period
        idx = np.clip((phase * (n - 1)).astype(int), 0, n - 1)
        y[mask] = valley_val + (peak_val - valley_val) * template[idx]

    # 首尾填充
    if x[0] < anchors[0]:
        mask = x < anchors[0]
        phase = ((x[mask] - (anchors[0] - period)) % period) / period
        idx = np.clip((phase * (n - 1)).astype(int), 0, n - 1)
        y[mask] = valley_val + (peak_val - valley_val) * template[idx
]
    if x[-1] > anchors[-1]:
        mask = x > anchors[-1]
        phase = ((x[mask] - anchors[-1]) % period) / period
        idx = np.clip((phase * (n - 1)).astype(int), 0, n - 1)
        y[mask] = valley_val + (peak_val - valley_val) * template[idx]

    return y
