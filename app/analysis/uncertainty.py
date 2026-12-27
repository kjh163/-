"""声速测量的不确定度。区分 A 类统计不确定度与仪器分辨力。"""

from __future__ import annotations

import math


# 0x02 协议距离计数 0.1 mm = 0.01 cm；CSV 常见精度同量级。
POSITION_RESOLUTION_CM = 0.01
# 教学表读数到 0.1 mm。
READING_RESOLUTION_MM = 0.1
# 频率面板常见步进 0.001 kHz；未给出时按 0.1% 相对不确定度。
DEFAULT_FREQ_REL = 0.001
# YH6 现场分辨率 1 ℃。
TEMP_RESOLUTION_C = 1.0
SOUND_SPEED_BASE = 331.3
SOUND_SPEED_COEFF = 0.606


def theory_speed(temp_c):
    return SOUND_SPEED_BASE + SOUND_SPEED_COEFF * float(temp_c)


def type_a_half(spacing_std_cm, n_intervals):
    if spacing_std_cm is None or n_intervals is None or n_intervals < 2:
        return None
    return float(spacing_std_cm) / math.sqrt(n_intervals)


def combine_wavelength(u_half_a, n_points, resolution_cm=POSITION_RESOLUTION_CM):
    """半波长的 A 类与位置分辨力合成，再乘 2 得到波长不确定度。"""
    u_b = resolution_cm / math.sqrt(12.0)  # 均匀分布
    parts = [u_b]
    if u_half_a is not None:
        parts.append(u_half_a)
    # 两端点定位：每个极值一次，半波长间距用两个端点
    u_half = math.sqrt(sum(p * p for p in parts) + 2 * u_b * u_b)
    return 2.0 * u_half, u_half


def speed_uncertainty(wavelength_m, freq_hz, u_wavelength_m, u_freq_hz=None):
    if not wavelength_m or not freq_hz:
        return None
    speed = wavelength_m * freq_hz
    rel_f = (u_freq_hz / freq_hz) if u_freq_hz else DEFAULT_FREQ_REL
    rel_l = (u_wavelength_m / wavelength_m) if u_wavelength_m else 0.0
    u = abs(speed) * math.sqrt(rel_l ** 2 + rel_f ** 2)
    return {
        "v_mps": speed,
        "u_mps": u,
        "U95_mps": 2.0 * u,
        "relative": u / speed if speed else None,
    }


def theory_uncertainty(temp_c, u_temp_c=TEMP_RESOLUTION_C):
    v = theory_speed(temp_c)
    u = abs(SOUND_SPEED_COEFF * u_temp_c) / math.sqrt(3.0)  # 1 ℃ 分辨力按均匀分布
    return {"v_mps": v, "u_mps": u, "U95_mps": 2.0 * u}
