"""
拟合线程模块
余弦波拟合：y = center + amplitude * cos(2πx/period + phase)
周期仅从最高点间距计算，不依赖最低点
"""

import numpy as np
from scipy import signal
from typing import Optional, Callable, Tuple, List
import threading


class FittingThread:
    """拟合线程类"""

    def __init__(self):
        self.lock = threading.Lock()

        # 跨频率校准的声速常数（由 waveform_model 训练得到）
        # period * frequency = calibrated_speed
        self.calibrated_speed: Optional[float] = None

        # 回调函数
        self.on_fit_complete: Optional[Callable[[dict], None]] = None
        self.on_error: Optional[Callable[[str], None]] = None

    def set_calibrated_speed(self, speed: float):
        """设置校准后的声速常数 (period * frequency)"""
        self.calibrated_speed = speed

    def fit_data(self, distance_data: list, voltage_data: list, frequency: float = None):
        """执行拟合计算，frequency 为用户指定的声波频率(Hz)"""
        def _request():
            try:
                if len(distance_data) < 10:
                    if self.on_error:
                        self.on_error("数据点不足，需要至少 10 个点")
                    return

                distance = np.array(distance_data, dtype=float)
                voltage = np.array(voltage_data, dtype=float)

                # 1. 找全局最高点和最低点（波峰可靠，波谷不可靠但不影响周期计算）
                peak_valley = self._find_peak_valley(voltage)
                if peak_valley is None:
                    if self.on_error:
                        self.on_error("无法找到最高点和最低点")
                    return

                peak_voltage, valley_voltage = peak_valley
                print(f"[拟合调试] 最高点: {peak_voltage:.2f} dB, 最低点: {valley_voltage:.2f} dB")

                # 2. 通过最高点计算周期（核心：不依赖最低点）
                period, peak_indices, peak_distances = self._detect_period_from_peaks(
                    distance, voltage, frequency
                )

                source = "最高点检测"

                # 3. 如果用户指定了频率且有校准声速，验证检测结果
                if frequency and frequency > 0 and len(peak_distances) >= 2:
                    # 用检测到的周期计算声速常数
                    detected_speed = period * frequency

                    if self.calibrated_speed and self.calibrated_speed > 0:
                        # 有校准声速时，检查检测结果是否合理
                        deviation = abs(detected_speed - self.calibrated_speed) / self.calibrated_speed
                        if deviation > 0.3:
                            # 检测结果偏差过大，使用校准声速推算周期
                            print(f"[拟合调试] 检测周期偏差 {deviation*100:.0f}% (检测={period:.2f}cm, 期望≈{self.calibrated_speed/frequency:.2f}cm)，使用校准值")
                            period = self.calibrated_speed / frequency
                            source = f"校准声速推算 ({self.calibrated_speed:.0f})"
                        else:
                            # 检测结果合理，更新校准声速（移动平均）
                            alpha = 0.3
                            self.calibrated_speed = (1 - alpha) * self.calibrated_speed + alpha * detected_speed
                            source = "最高点检测（已校准验证）"
                    else:
                        # 首次测量，用检测结果初始化校准声速
                        self.calibrated_speed = detected_speed
                        source = "最高点检测（初始化校准）"
                        print(f"[拟合调试] 初始化校准声速: {self.calibrated_speed:.0f} (period*freq)")
                elif frequency and frequency > 0 and self.calibrated_speed and self.calibrated_speed > 0:
                    # 波峰太少无法检测周期，使用校准声速推算
                    period = self.calibrated_speed / frequency
                    source = f"校准声速推算 ({self.calibrated_speed:.0f})"
                    print(f"[拟合调试] 波峰不足，使用校准声速推算周期: {period:.2f} cm")

                if period <= 0:
                    if self.on_error:
                        self.on_error("无法检测到周期，请检查数据")
                    return

                print(f"[拟合调试] 周期: {period:.2f} cm (来源: {source})")
                print(f"[拟合调试] 检测到 {len(peak_indices)} 个最高点")
                if len(peak_distances) > 0:
                    print(f"[拟合调试] 最高点间距: {[f'{d:.1f}' for d in peak_distances]}")

                # 4. 傅里叶级数拟合（基频 + 1个谐波，捕获波峰宽/波谷窄的不对称性）
                #    y = c + a1*cos(θ) + b1*sin(θ) + a2*cos(2θ) + b2*sin(2θ)
                fourier_coeffs = self._fit_fourier_lsq(distance, voltage, period, n_harmonics=2)

                center = float(fourier_coeffs[0])
                a1, b1 = float(fourier_coeffs[1]), float(fourier_coeffs[2])
                a2, b2 = float(fourier_coeffs[3]), float(fourier_coeffs[4])

                fundamental_amp = np.sqrt(a1**2 + b1**2)
                phase = float(np.arctan2(-b1, a1))
                harmonic_ratio = np.sqrt(a2**2 + b2**2) / fundamental_amp if fundamental_amp > 0 else 0

                # 振幅用全局极值（用户确认这是对的）
                amplitude = (peak_voltage - valley_voltage) / 2

                # 5. 生成拟合曲线（傅里叶级数）
                theta = 2 * np.pi * distance / period
                fit_curve = (center +
                             a1 * np.cos(theta) + b1 * np.sin(theta) +
                             a2 * np.cos(2 * theta) + b2 * np.sin(2 * theta))

                # 6. 生成精细拟合曲线
                x_fine = np.linspace(distance[0], distance[-1], max(len(distance) * 10, 1000))
                theta_fine = 2 * np.pi * x_fine / period
                fit_curve_fine = (center +
                                  a1 * np.cos(theta_fine) + b1 * np.sin(theta_fine) +
                                  a2 * np.cos(2 * theta_fine) + b2 * np.sin(2 * theta_fine))

                # 7. 计算拟合误差
                residuals = voltage - fit_curve
                rmse = np.sqrt(np.mean(residuals**2))
                ss_res = np.sum(residuals**2)
                ss_tot = np.sum((voltage - np.mean(voltage))**2)
                r_squared = 1 - (ss_res / ss_tot) if ss_tot > 0 else 0.0

                print(f"[拟合调试] 傅里叶拟合: fundamental_amp={fundamental_amp:.2f}, harmonic_ratio={harmonic_ratio:.3f}")

                # 8. 计算反推出的频率
                if frequency and frequency > 0:
                    derived_freq = frequency
                else:
                    derived_freq = self.calibrated_speed / period if self.calibrated_speed else 0

                # 9. 构建结果
                result = {
                    "frequency_hz": derived_freq,
                    "fundamental_freq": 1.0 / period if period > 0 else 0,
                    "fundamental_period": period,
                    "wavelength": period,
                    "peak_voltage": peak_voltage,
                    "valley_voltage": valley_voltage,
                    "center": center,
                    "amplitude": amplitude,
                    "phase": phase,
                    "harmonic_ratio": harmonic_ratio,
                    "fourier_coeffs": [center, a1, b1, a2, b2],
                    "fit_curve": fit_curve.tolist(),
                    "plot_x": x_fine.tolist(),
                    "plot_y": fit_curve_fine.tolist(),
                    "max_distance": float(distance[np.argmax(voltage)]),
                    "min_distance": float(distance[np.argmin(voltage)]),
                    "max_voltage": peak_voltage,
                    "min_voltage": valley_voltage,
                    "rmse": rmse,
                    "r_squared": r_squared,
                    "source": source,
                    "peak_indices": peak_indices.tolist() if len(peak_indices) > 0 else [],
                    "peak_distances": peak_distances,
                    "calibrated_speed": self.calibrated_speed,
                }

                if self.on_fit_complete:
                    self.on_fit_complete(result)

            except Exception as e:
                import traceback
                traceback.print_exc()
                if self.on_error:
                    self.on_error(f"拟合计算失败: {str(e)}")

        thread = threading.Thread(target=_request, daemon=True)
        thread.start()

    def _find_peak_valley(self, voltage: np.ndarray) -> Tuple[float, float]:
        """找全局最高点和最低点"""
        peak_voltage = np.max(voltage)
        valley_voltage = np.min(voltage)

        if peak_voltage - valley_voltage < 1.0:
            return None

        return peak_voltage, valley_voltage

    def _estimate_period_fft(self, distance: np.ndarray, voltage: np.ndarray) -> Optional[float]:
        """用 FFT 估算主导空间周期（粗略但鲁棒）"""
        n = len(voltage)
        if n < 8:
            return None

        y = voltage - np.mean(voltage)
        window = np.hanning(n)
        y_windowed = y * window

        fft = np.fft.rfft(y_windowed)
        freqs = np.fft.rfftfreq(n, d=(distance[1] - distance[0]) if n > 1 else 1.0)

        if len(fft) < 2:
            return None

        magnitudes = np.abs(fft[1:])
        freqs = freqs[1:]

        if len(magnitudes) == 0:
            return None

        idx_max = np.argmax(magnitudes)
        dominant_freq = freqs[idx_max]

        if dominant_freq <= 0:
            return None

        return 1.0 / dominant_freq

    def _detect_period_from_peaks(self, distance: np.ndarray, voltage: np.ndarray,
                                   frequency: float = None) -> Tuple[float, np.ndarray, List[float]]:
        """通过最高点检测周期

        核心改进：
        1. FFT 预估周期作为先验
        2. 多 distance 值扫描 + 多 height/prominence 扫描
        3. 基于峰值间距一致性打分
        4. MAD-based 异常值过滤
        """
        n = len(voltage)
        mean_voltage = np.mean(voltage)
        std_voltage = np.std(voltage)
        avg_spacing = (distance[-1] - distance[0]) / (n - 1) if n > 1 else 1.0

        # 估算期望周期
        fft_period = self._estimate_period_fft(distance, voltage)

        if frequency and frequency > 0 and self.calibrated_speed and self.calibrated_speed > 0:
            expected_period = self.calibrated_speed / frequency
        elif fft_period and fft_period > 0:
            expected_period = fft_period
        else:
            expected_period = None

        # 构建 candidate distance 值列表（数据点间距）
        if expected_period and expected_period > 0:
            expected_pts = expected_period / avg_spacing
            candidate_distances = [
                max(3, int(expected_pts * r))
                for r in [0.5, 0.6, 0.7, 0.8, 0.9]
            ]
        else:
            candidate_distances = [max(3, n // r) for r in [5, 10, 15, 20, 30]]

        best_peaks = None
        best_score = -1

        for distance_param in candidate_distances:
            for height_factor in [0.5, 0.0, -0.5]:
                for prominence_factor in [0.5, 0.3, 0.1]:
                    height = mean_voltage + height_factor * std_voltage
                    prominence = prominence_factor * std_voltage

                    peaks, _ = signal.find_peaks(
                        voltage,
                        height=height,
                        distance=distance_param,
                        prominence=prominence
                    )

                    if len(peaks) >= 2:
                        dists = np.diff(distance[peaks])
                        if len(dists) >= 2:
                            cv = np.std(dists) / np.mean(dists)
                            score = len(peaks) / (1 + cv)

                            if expected_period and expected_period > 0:
                                median_d = np.median(dists)
                                period_err = abs(median_d - expected_period) / expected_period
                                if period_err > 0.5:
                                    score *= 0.1
                                elif period_err > 0.3:
                                    score *= 0.5
                                else:
                                    score *= (1.0 + (1.0 - period_err))
                        else:
                            score = len(peaks)
                    elif len(peaks) == 1:
                        score = 0.5
                    else:
                        score = 0

                    if score > best_score:
                        best_score = score
                        best_peaks = peaks

        if best_peaks is None or len(best_peaks) < 2:
            best_peaks = self._find_peaks_simple(voltage)

        if len(best_peaks) < 2:
            return 0.0, best_peaks if best_peaks is not None else np.array([]), []

        # 计算相邻峰值间距
        all_dists = np.array([abs(distance[best_peaks[i]] - distance[best_peaks[i-1]])
                              for i in range(1, len(best_peaks))])

        # MAD-based 异常值过滤
        if len(all_dists) >= 3:
            median_dist = np.median(all_dists)
            mad = np.median(np.abs(all_dists - median_dist))
            if mad > 0:
                threshold = max(3 * mad, 0.3 * median_dist)
                valid = np.abs(all_dists - median_dist) < threshold
                filtered = all_dists[valid]
                if len(filtered) >= 2:
                    all_dists = filtered

        period = float(np.median(all_dists))
        peak_distances = [float(d) for d in all_dists]

        return period, best_peaks, peak_distances

    def _find_peaks_simple(self, voltage: np.ndarray) -> np.ndarray:
        """简单方法找峰值（回退方案）"""
        n = len(voltage)
        peaks = []
        mean_v = np.mean(voltage)

        for i in range(1, n - 1):
            if voltage[i] > voltage[i-1] and voltage[i] > voltage[i+1]:
                if voltage[i] > mean_v:
                    peaks.append(i)

        return np.array(peaks)

    def _fit_phase_lsq(self, distance: np.ndarray, voltage: np.ndarray,
                        period: float, center: float, amplitude: float) -> float:
        """最小二乘法拟合相位

        线性化：y = center + amplitude*cos(2πx/T + φ)
              = center + A*cos(2πx/T) + B*sin(2πx/T)
        其中 A = amplitude*cos(φ), B = -amplitude*sin(φ)

        但我们已知 center 和 amplitude，只需拟合 φ。
        用网格搜索找到最佳相位。
        """
        # 网格搜索最佳相位
        n_search = 200
        phases = np.linspace(-np.pi, np.pi, n_search)
        best_phase = 0.0
        best_cost = np.inf

        cos_term = np.cos(2 * np.pi * distance / period)
        sin_term = np.sin(2 * np.pi * distance / period)

        for phase in phases:
            y_pred = center + amplitude * (cos_term * np.cos(phase) - sin_term * np.sin(phase))
            cost = np.sum((voltage - y_pred) ** 2)
            if cost < best_cost:
                best_cost = cost
                best_phase = phase

        return best_phase

    def _fit_fourier_lsq(self, distance: np.ndarray, voltage: np.ndarray,
                          period: float, n_harmonics: int = 2) -> np.ndarray:
        """傅里叶级数最小二乘拟合

        y(x) = c + Σ [a_n*cos(n*θ) + b_n*sin(n*θ)], θ = 2πx/period

        返回: [c, a1, b1, a2, b2, ...]  (长度 = 1 + 2*n_harmonics)
        """
        n = len(distance)
        theta = 2 * np.pi * distance / period

        # 构建设计矩阵: M = [1, cos(θ), sin(θ), cos(2θ), sin(2θ), ...]
        cols = [np.ones(n)]
        for k in range(1, n_harmonics + 1):
            cols.append(np.cos(k * theta))
            cols.append(np.sin(k * theta))

        M = np.column_stack(cols)

        # 线性最小二乘
        coeffs, _, _, _ = np.linalg.lstsq(M, voltage, rcond=None)

        return coeffs

    def _fit_phase(self, distance: np.ndarray, voltage: np.ndarray,
                   period: float, peak_indices: np.ndarray) -> float:
        """拟合相位偏移，使得最高点对齐（保留作为回退）"""
        if len(peak_indices) == 0:
            return 0.0

        first_peak_distance = distance[peak_indices[0]]
        phase = -2 * np.pi * first_peak_distance / period

        phase = phase % (2 * np.pi)
        if phase > np.pi:
            phase -= 2 * np.pi

        return phase

    def predict_slow_zone(self, current_distance: float, period: float) -> dict:
        """预测下一个需要减速的区域（最低点附近）"""
        if period <= 0:
            return None

        phase = (current_distance % period) / period

        if phase < 0.5:
            dist_to_valley = (0.5 - phase) * period
        else:
            dist_to_valley = (1.5 - phase) * period

        if phase < 0.0:
            dist_to_peak = (0.0 - phase) * period
        else:
            dist_to_peak = (1.0 - phase) * period

        slow_margin = 0.15 * period
        next_valley = current_distance + dist_to_valley
        next_peak = current_distance + dist_to_peak

        return {
            'slow_start': next_valley - slow_margin,
            'slow_end': next_valley + slow_margin,
            'next_peak': next_peak,
            'next_valley': next_valley,
            'period': period,
        }
