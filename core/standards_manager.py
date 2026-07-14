"""
标准数据管理器 — 加载 standards.json，提供任意温度/频率的插值查询

用法:
    mgr = StandardsManager()
    std = mgr.query(temperature=36.0, frequency_hz=1700)
    # std.wavelength_cm, std.experimental_speed_ms, std.theoretical_speed_ms, ...
    # std.x1_cm .. x4_cm  (极小值点位置)
    # std.relative_error_percent

插值策略:
  - 温度 30–45°C、频率 1600–2500Hz 范围内: 双线性插值
  - 范围外: 最近邻外推
"""

import json
import os
import numpy as np
from dataclasses import dataclass
from typing import List, Optional, Tuple


@dataclass
class StandardPoint:
    """单个温度/频率组合的标准数据"""
    temperature_c: float
    frequency_hz: float
    x1_cm: float
    x2_cm: float
    x3_cm: float
    x4_cm: float
    wavelength_cm: float
    wavelength_m: float
    experimental_speed_ms: float
    theoretical_speed_ms: float
    relative_error_percent: float

    @property
    def positions_cm(self) -> List[float]:
        """返回四个极小值点位置 (cm)"""
        return [self.x1_cm, self.x2_cm, self.x3_cm, self.x4_cm]

    @property
    def half_wavelength_cm(self) -> float:
        """逐差法平均半波长 (cm)"""
        return self.wavelength_cm / 2.0


class StandardsManager:
    """标准数据管理器 — 加载 + 2D 插值"""

    def __init__(self, json_path: str = None):
        if json_path is None:
            json_path = os.path.join(
                os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                "standards.json"
            )
        self._json_path = json_path
        self._points: List[StandardPoint] = []
        self._temp_grid: Optional[np.ndarray] = None
        self._freq_grid: Optional[np.ndarray] = None
        self._interpolators: dict = {}  # key -> LinearNDInterpolator
        self._temp_min = self._temp_max = 30.0
        self._freq_min = self._freq_max = 1600.0
        self._load()

    # ── 加载 ─────────────────────────────────────────────

    def _load(self):
        if not os.path.exists(self._json_path):
            print(f"[StandardsManager] 未找到标准数据文件: {self._json_path}")
            return

        with open(self._json_path, 'r', encoding='utf-8') as f:
            data = json.load(f)

        for g in data.get("data_groups", []):
            cond = g["conditions"]
            meas = g["measurements"]
            calc = g["calculations"]
            res = g["results"]

            self._points.append(StandardPoint(
                temperature_c=cond["temperature_c"],
                frequency_hz=cond["frequency_hz"],
                x1_cm=meas["x1_cm"],
                x2_cm=meas["x2_cm"],
                x3_cm=meas["x3_cm"],
                x4_cm=meas["x4_cm"],
                wavelength_cm=calc["wavelength_cm"],
                wavelength_m=calc["wavelength_m"],
                experimental_speed_ms=res["experimental_speed_ms"],
                theoretical_speed_ms=res["theoretical_speed_ms"],
                relative_error_percent=res["relative_error_percent"],
            ))

        if self._points:
            temps = sorted(set(p.temperature_c for p in self._points))
            freqs = sorted(set(p.frequency_hz for p in self._points))
            self._temp_min, self._temp_max = temps[0], temps[-1]
            self._freq_min, self._freq_max = freqs[0], freqs[-1]
            self._build_interpolators()

        print(f"[StandardsManager] 已加载 {len(self._points)} 组标准数据 "
              f"(T={self._temp_min}–{self._temp_max}°C, "
              f"f={self._freq_min}–{self._freq_max}Hz)")

    # ── 插值器构建 ───────────────────────────────────────

    def _build_interpolators(self):
        """为每个输出字段构建 2D 线性插值器"""
        from scipy.interpolate import LinearNDInterpolator

        pts = np.array([[p.temperature_c, p.frequency_hz] for p in self._points])
        fields = {
            "x1_cm":                 np.array([p.x1_cm for p in self._points]),
            "x2_cm":                 np.array([p.x2_cm for p in self._points]),
            "x3_cm":                 np.array([p.x3_cm for p in self._points]),
            "x4_cm":                 np.array([p.x4_cm for p in self._points]),
            "wavelength_cm":         np.array([p.wavelength_cm for p in self._points]),
            "wavelength_m":          np.array([p.wavelength_m for p in self._points]),
            "experimental_speed_ms": np.array([p.experimental_speed_ms for p in self._points]),
            "theoretical_speed_ms":  np.array([p.theoretical_speed_ms for p in self._points]),
            "relative_error_percent":np.array([p.relative_error_percent for p in self._points]),
        }

        for key, values in fields.items():
            self._interpolators[key] = LinearNDInterpolator(pts, values)

    # ── 查询 ─────────────────────────────────────────────

    def query(self, temperature_c: float, frequency_hz: float) -> Optional[StandardPoint]:
        """查询任意温度/频率的标准数据（插值）"""
        if not self._interpolators:
            return None

        # 夹紧到网格范围内（避免线性插值在边缘外推失真）
        t_clamped = float(np.clip(temperature_c, self._temp_min, self._temp_max))
        f_clamped = float(np.clip(frequency_hz, self._freq_min, self._freq_max))

        was_clamped = (t_clamped != temperature_c) or (f_clamped != frequency_hz)
        if was_clamped:
            t_label = f"{temperature_c}→{t_clamped}" if t_clamped != temperature_c else str(temperature_c)
            f_label = f"{frequency_hz}→{f_clamped}" if f_clamped != frequency_hz else str(frequency_hz)
            print(f"[StandardsManager] 查询 ({temperature_c}°C, {frequency_hz}Hz) 超出网格范围，"
                  f"夹紧至 (T={t_label}°C, f={f_label}Hz)")

        query_pt = np.array([[t_clamped, f_clamped]])

        try:
            result = {}
            for key, interp in self._interpolators.items():
                val = float(interp(query_pt)[0])
                if np.isnan(val):
                    # 插值失败（三角形网格外）→ 最近邻回退
                    val = self._nearest(t_clamped, f_clamped, key)
                result[key] = val

            return StandardPoint(
                temperature_c=temperature_c,  # 保留原始查询值
                frequency_hz=frequency_hz,
                x1_cm=round(result["x1_cm"], 3),
                x2_cm=round(result["x2_cm"], 3),
                x3_cm=round(result["x3_cm"], 3),
                x4_cm=round(result["x4_cm"], 3),
                wavelength_cm=round(result["wavelength_cm"], 6),
                wavelength_m=round(result["wavelength_m"], 6),
                experimental_speed_ms=round(result["experimental_speed_ms"], 2),
                theoretical_speed_ms=round(result["theoretical_speed_ms"], 2),
                relative_error_percent=round(result["relative_error_percent"], 2),
            )
        except Exception as e:
            print(f"[StandardsManager] 插值失败: {e}")
            return self._nearest_full(t_clamped, f_clamped)

    def query_many(self, queries: List[Tuple[float, float]]) -> List[Optional[StandardPoint]]:
        """批量查询"""
        return [self.query(t, f) for t, f in queries]

    # ── 最近邻回退 ───────────────────────────────────────

    def _nearest(self, temperature_c: float, frequency_hz: float, key: str) -> float:
        """单字段最近邻"""
        best = None
        best_dist = float('inf')
        for p in self._points:
            dt = p.temperature_c - temperature_c
            df = (p.frequency_hz - frequency_hz) / 100.0  # 归一化频率差
            dist = dt*dt + df*df
            if dist < best_dist:
                best_dist = dist
                best = p
        if best is None:
            return 0.0
        return getattr(best, key, 0.0)

    def _nearest_full(self, temperature_c: float, frequency_hz: float) -> Optional[StandardPoint]:
        """整条记录最近邻"""
        best = None
        best_dist = float('inf')
        for p in self._points:
            dt = p.temperature_c - temperature_c
            df = (p.frequency_hz - frequency_hz) / 100.0
            dist = dt*dt + df*df
            if dist < best_dist:
                best_dist = dist
                best = p
        return best

    # ── 便捷查询 ─────────────────────────────────────────

    def get_experimental_speed(self, temperature_c: float, frequency_hz: float) -> Optional[float]:
        """获取插值后的实验标准声速 (m/s)"""
        sp = self.query(temperature_c, frequency_hz)
        return sp.experimental_speed_ms if sp else None

    def get_theoretical_speed(self, temperature_c: float, frequency_hz: float) -> Optional[float]:
        """获取插值后的理论声速 (m/s)"""
        sp = self.query(temperature_c, frequency_hz)
        return sp.theoretical_speed_ms if sp else None

    def get_wavelength(self, temperature_c: float, frequency_hz: float) -> Optional[float]:
        """获取插值后的波长 (cm)"""
        sp = self.query(temperature_c, frequency_hz)
        return sp.wavelength_cm if sp else None

    def get_positions(self, temperature_c: float, frequency_hz: float) -> Optional[List[float]]:
        """获取插值后的极小值点位置 (cm)"""
        sp = self.query(temperature_c, frequency_hz)
        return sp.positions_cm if sp else None

    @property
    def point_count(self) -> int:
        return len(self._points)

    @property
    def temp_range(self) -> Tuple[float, float]:
        return (self._temp_min, self._temp_max)

    @property
    def freq_range(self) -> Tuple[float, float]:
        return (self._freq_min, self._freq_max)


# ── 模块级单例 ───────────────────────────────────────────

_global_manager: Optional[StandardsManager] = None


def get_standards_manager(json_path: str = None) -> StandardsManager:
    """获取全局 StandardsManager 单例"""
    global _global_manager
    if _global_manager is None:
        _global_manager = StandardsManager(json_path)
    return _global_manager
