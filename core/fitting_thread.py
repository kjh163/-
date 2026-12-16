"""
拟合线程模块
余弦波拟合：y = center + amplitude * cos(2πx/period + phase)
周期仅从最高点间距计算，不依赖最低点
"""

import numpy as np
from typing import Optional, Callable, Tuple, List
import threading


class FittingThread:
    """拟合线程类

    温度-声速关系使用物理公式: v = 331.3 + 0.606 * T  (m/s)，转换为 cm/s
    """

    SOUND_SPEED_BASE = 331.3   # 0°C 时的声速 (m/s)
    SOUND_SPEED_COEFF = 0.606  # 温度系数 (m/s/°C)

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

    @staticmethod
    def speed_of_sound_cm_s(temperature_c: float) -> float:
        """根据温度计算声速 (cm/s)"""
        return (FittingThread.SOUND_SPEED_BASE +
                FittingThread.SOUND_SPEED_COEFF * temperature_c) * 100.0

    def fit_data(self, distance_data: list, voltage_data: list, frequency: float = None, temperature: float = None):
        """执行拟合计算

        Args:
            distance_data: 距离数据 (cm)
            voltage_data: 声压数据 (dB)
            frequency: 声波频率 (Hz)
            temperature: 温度 (°C)，用于物理公式计算期望周期
        """
        def _request():
            try:
                if len(distance_data) < 10:
                    if self.on_error:
                        self.on_error("数据点不足，需要至少 10 个点")
                    return

                distance = np.array(distance_data, dtype=float)
                voltage = np.array(voltage_data, dtype=float)

                # 加载修正值并调整距离
                import json as _json, os as _os
                _cfg = _os.path.join(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))), "config", "app.json")
                _corr = 0.00857
                try:
                    with open(_cfg) as _f:
                        _corr = float(_json.load(_f).get("correction", "0.00857"))
                except Exception:
                    pass
                _corr_ratio = _corr / 0.00857  # 新旧修正值比
                distance = distance * _corr_ratio

                # 0. 清除野点：用局部中位数替换明显异常值
                voltage = self._remove_outliers(voltage)

                # 1. 找全局最高点和最低点
                peak_valley = self._find_peak_valley(voltage)
                if peak_valley is None:
                    if self.on_error:
                        self.on_error("无法找到最高点和最低点")
                    return

                peak_voltage, valley_voltage = peak_valley
                print(f"[拟合调试] 最高点: {peak_voltage:.2f} dB, 最低点: {valley_voltage:.2f} dB")

                # 2. 峰检测 + 谷检测，取间距更大的（谷间距通常更稳定）
                period, peak_indices, peak_distances = self._detect_period_from_peaks(
                    distance, voltage, frequency
                )

                source = "最高点检测"

                # 3. 计算理论波长和拟合周期
                #    理论波长 = 物理公式 (用于报告)
                #    拟合周期 = 检测到的峰间距 (用于曲线拟合，匹配实际波形)
                theoretical_wavelength = None
                if temperature is not None and frequency and frequency > 0:
                    theoretical_wavelength = self.speed_of_sound_cm_s(temperature) / frequency

                # 周期：检测值（对齐数据），不稳时回退
                fit_period = period  # 1.03 倍数统一在下方应用
                source = "检测周期"
                if len(peak_distances) >= 2:
                    cv = np.std(peak_distances, ddof=1) / np.mean(peak_distances)
                    if cv > 0.20 and theoretical_wavelength:
                        fit_period = theoretical_wavelength / 2.0
                        source = f"理论周期(CV={cv:.2f})"
                elif theoretical_wavelength:
                    fit_period = theoretical_wavelength / 2.0
                    source = "理论周期"

                # 理论周期强校验：检测周期偏离理论>30%则强制使用理论值
                if theoretical_wavelength and theoretical_wavelength > 0:
                    theo_half = theoretical_wavelength / 2.0
                    if fit_period < theo_half * 0.7 or fit_period > theo_half * 1.3:
                        print(f"[拟合调试] 检测周期({fit_period:.2f})偏离理论({theo_half:.2f})>30%，强制修正",
                              flush=True)
                        fit_period = theo_half
                        source = f"理论周期(偏离修正)"

                # 峰过滤：按修正后的周期剔除间距异常的假峰（双重峰问题）
                if len(peak_indices) >= 2 and fit_period > 0:
                    filtered = [peak_indices[0]]
                    for pi in peak_indices[1:]:
                        last_dist = distance[pi] - distance[filtered[-1]]
                        if last_dist >= fit_period * 0.55:  # 间距≥55%周期才保留
                            filtered.append(pi)
                        elif voltage[pi] > voltage[filtered[-1]]:
                            filtered[-1] = pi  # 替代：保留更高的峰
                    if len(filtered) >= 2:
                        peak_indices = np.array(filtered)
                        peak_distances = np.diff(distance[peak_indices])
                        print(f"[拟合调试] 峰过滤: {len(peak_indices)}个真峰 间距={[f'{d:.1f}' for d in peak_distances]}",
                              flush=True)

                print(f"[拟合调试] 拟合周期: {fit_period:.2f} cm (来源: {source})")
                if theoretical_wavelength and theoretical_wavelength > 0:
                    print(f"[拟合调试] 理论波长: {theoretical_wavelength:.2f} cm")
                print(f"[拟合调试] 检测到 {len(peak_indices)} 个最高点")
                if len(peak_distances) > 0:
                    print(f"[拟合调试] 最高点间距: {[f'{d:.1f}' for d in peak_distances]}")

                # 周期微调：统一放大 3%
                fit_period = fit_period * 1.03
                volt_mean = np.mean(voltage)
                volt_std = np.std(voltage)
                # 过滤超过 3σ 的野点后取平均
                pk_vals = voltage[peak_indices]
                pk_ok = np.abs(pk_vals - volt_mean) < 3 * volt_std
                avg_peak = float(np.mean(pk_vals[pk_ok])) if np.sum(pk_ok) > 0 else float(np.median(pk_vals))

                valley_threshold = valley_voltage + 0.12 * (peak_voltage - valley_voltage)
                v_distance = max(3, int(fit_period * 0.5 / np.median(np.diff(distance))))
                from scipy import signal
                valley_idx, _ = signal.find_peaks(-voltage, height=-valley_threshold, distance=v_distance)
                v_vals = voltage[valley_idx]
                v_ok = np.abs(v_vals - volt_mean) < 3 * volt_std
                avg_valley = float(np.mean(v_vals[v_ok])) if np.sum(v_ok) > 0 else float(np.median(v_vals))

                # 谷底间距可能比峰间距更稳定，更新周期
                v_idx = valley_idx[np.abs(voltage[valley_idx] - volt_mean) < 3 * volt_std]
                if len(v_idx) >= 2:
                    v_dists = np.diff(distance[v_idx])
                    v_cv = np.std(v_dists, ddof=1)/np.mean(v_dists) if len(v_dists)>=2 else 1
                    p_cv = np.std(peak_distances, ddof=1)/np.mean(peak_distances) if len(peak_distances)>=2 else 1
                    if v_cv < p_cv or len(v_idx) >= len(peak_indices):
                        fit_period = float(np.median(v_dists)) * 1.03
                        peak_distances = v_dists
                        source = "谷底间距"

                print(f"[拟合调试] 平均峰值: {avg_peak:.1f} dB, 平均谷值: {avg_valley:.1f} dB")

                # 起点：第一个谷底
                if len(valley_idx) > 0:
                    start_x = distance[valley_idx[0]]
                elif len(peak_indices) > 0:
                    start_x = distance[peak_indices[0]] - fit_period / 2
                else:
                    start_x = distance[0]

                # 4. 数据驱动模板（按频率学习，全局最高点锚定）
                import os as _os
                template_path = _os.path.join(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))),
                                             "config", "wave_template.json")
                freq_khz = frequency / 1000.0 if frequency else 0
                template = self._get_wave_template(template_path, freq_khz)
                full_template = np.concatenate([template, template[-2:0:-1]])
                mid = len(full_template) // 2
                peak_template = np.concatenate([full_template[mid:], full_template[:mid]])

                anchor_x = distance[np.argmax(voltage)]
                if fit_period > 0:
                    n = int((distance[-1] - distance[0]) / fit_period) + 3
                    theory_anchors = np.array([anchor_x + k * fit_period for k in range(-n//2, n//2+1)])
                    theory_anchors = theory_anchors[(theory_anchors >= distance[0] - fit_period*0.5) &
                                                     (theory_anchors <= distance[-1] + fit_period*0.5)]
                else:
                    theory_anchors = np.array([anchor_x])

                # 整体右移（高频多移，低频少移）
                shift = freq_khz * 0.05 if freq_khz > 0 else 0.1
                theory_anchors = theory_anchors + shift

                fit_curve = self._tile_theory_anchors(distance, peak_template, theory_anchors,
                                                      fit_period, avg_valley, avg_peak)
                x_fine = np.linspace(distance[0], distance[-1], max(len(distance) * 10, 1000))
                fit_curve_fine = self._tile_theory_anchors(x_fine, peak_template, theory_anchors,
                                                           fit_period, avg_valley, avg_peak)

                # 计算误差
                ss_tot = np.sum((voltage - np.mean(voltage))**2)
                residuals = voltage - fit_curve
                rmse = np.sqrt(np.mean(residuals**2))
                ss_res = np.sum(residuals**2)
                r_squared = 1 - (ss_res / ss_tot) if ss_tot > 0 else 0.0

                amplitude = (avg_peak - avg_valley) / 2
                center = (avg_peak + avg_valley) / 2

                print(f"[拟合调试] 数据驱动模板 R2={r_squared:.4f}")

                if r_squared < 0.3:
                    print(f"[拟合调试] 模板R2过低({r_squared:.2f})，尝试条件CNN拟合...", flush=True)
                    cnn_success = False
                    try:
                        from waveform_model.cnn_fitter import ConditionalCNNFitter
                        import os as _os
                        model_path = _os.path.join(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))),
                                                   "config", "conditional_cnn.pt")
                        meta_path = model_path.replace('.pt', '_meta.json')
                        if _os.path.exists(model_path) and _os.path.exists(meta_path):
                            cnn = ConditionalCNNFitter()
                            cnn.load(model_path, meta_path)

                            # 用实际温度/频率预测半波形状
                            use_temp = temperature if temperature else 30.0
                            use_freq = frequency if frequency else 2000.0
                            peak_template = cnn.get_peak_template(use_temp, use_freq)

                            if len(peak_indices) >= 2:
                                fit_curve = self._tile_multi_anchor(
                                    distance, peak_template, peak_indices, avg_valley, avg_peak)
                                x_fine = np.linspace(distance[0], distance[-1], max(len(distance)*10, 1000))
                                fit_curve_fine = self._tile_multi_anchor(
                                    x_fine, peak_template, peak_indices, avg_valley, avg_peak,
                                    is_fine=True, orig_dist=distance)
                            else:
                                fit_curve = self._tile_theory_anchors(
                                    distance, peak_template, theory_anchors, fit_period, avg_valley, avg_peak)
                                x_fine = np.linspace(distance[0], distance[-1], max(len(distance)*10, 1000))
                                fit_curve_fine = self._tile_theory_anchors(
                                    x_fine, peak_template, theory_anchors, fit_period, avg_valley, avg_peak)

                            residuals = voltage - fit_curve
                            rmse = np.sqrt(np.mean(residuals**2))
                            ss_res = np.sum(residuals**2)
                            cnn_r2 = 1 - (ss_res / ss_tot) if ss_tot > 0 else 0.0
                            print(f"[拟合调试] 条件CNN R2={cnn_r2:.4f} (T={use_temp}C f={use_freq}Hz)", flush=True)

                            if cnn_r2 > 0:
                                r_squared = cnn_r2 if not np.isnan(cnn_r2) else r_squared
                                source = f"条件CNN(T={use_temp}C)"
                                cnn_success = True
                            else:
                                print(f"[拟合调试] 条件CNN R2过低({cnn_r2:.2f})，回退到局部模板...", flush=True)
                                cnn_success = False
                            center = (avg_peak + avg_valley) / 2
                            amplitude = (avg_peak - avg_valley) / 2
                        else:
                            # 回退到旧 CNN
                            old_path = _os.path.join(_os.path.dirname(model_path), "halfwave_cnn.pt")
                            if _os.path.exists(old_path):
                                from waveform_model.cnn_fitter import CNNFitter
                                cnn2 = CNNFitter()
                                cnn2.load(old_path)
                                halfwave = cnn2.target_curve
                                h0, h1 = float(halfwave[0]), float(halfwave[-1])
                                half_norm = np.clip((halfwave-h0)/(h1-h0) if h1>h0 else np.zeros_like(halfwave),0,1)
                                half_norm = np.maximum.accumulate(half_norm); half_norm[-1]=1.0
                                full_tpl = np.concatenate([half_norm, half_norm[-2::-1]])
                                mid = len(full_tpl)//2
                                peak_template = np.concatenate([full_tpl[mid:], full_tpl[:mid]])
                                if len(peak_indices) >= 2:
                                    fit_curve = self._tile_multi_anchor(
                                        distance, peak_template, peak_indices, avg_valley, avg_peak)
                                    x_fine = np.linspace(distance[0], distance[-1], max(len(distance)*10, 1000))
                                    fit_curve_fine = self._tile_multi_anchor(
                                        x_fine, peak_template, peak_indices, avg_valley, avg_peak,
                                        is_fine=True, orig_dist=distance)
                                else:
                                    fit_curve = self._tile_theory_anchors(
                                        distance, peak_template, theory_anchors, fit_period, avg_valley, avg_peak)
                                    x_fine = np.linspace(distance[0], distance[-1], max(len(distance)*10, 1000))
                                    fit_curve_fine = self._tile_theory_anchors(
                                        x_fine, peak_template, theory_anchors, fit_period, avg_valley, avg_peak)
                                residuals = voltage - fit_curve
                                rmse = np.sqrt(np.mean(residuals**2))
                                ss_res = np.sum(residuals**2)
                                cnn_r2 = 1 - (ss_res / ss_tot) if ss_tot > 0 else 0.0
                                print(f"[拟合调试] 旧CNN R2={cnn_r2:.4f}", flush=True)
                                r_squared = cnn_r2 if not np.isnan(cnn_r2) else r_squared
                                source = "CNN拟合"
                                cnn_success = True
                                center = (avg_peak + avg_valley) / 2
                                amplitude = (avg_peak - avg_valley) / 2
                            else:
                                print(f"[拟合调试] CNN模型未找到", flush=True)
                    except Exception as _e:
                        import traceback
                        traceback.print_exc()
                        print(f"[拟合调试] CNN拟合失败: {_e}", flush=True)

                    if not cnn_success:
                        # 堆叠当前数据 + 所有同频率CSV的半周期构建模板
                        print(f"[拟合调试] CNN不可用，尝试堆叠模板...", flush=True)
                        stacked_template = self._build_stacked_template(
                            distance, voltage, fit_period, avg_valley, avg_peak,
                            valley_idx, peak_indices, freq_khz=freq_khz)
                        full_local = np.concatenate([stacked_template, stacked_template[-2:0:-1]])
                        mid = len(full_local) // 2
                        peak_local = np.concatenate([full_local[mid:], full_local[:mid]])

                        local_fit = self._tile_multi_anchor(
                            distance, peak_local, peak_indices, avg_valley, avg_peak)
                        x_fine_local = np.linspace(distance[0], distance[-1], max(len(distance)*10, 1000))
                        local_fit_fine = self._tile_multi_anchor(
                            x_fine_local, peak_local, peak_indices, avg_valley, avg_peak,
                            is_fine=True, orig_dist=distance)
                        loc_res = voltage - local_fit
                        loc_rmse = np.sqrt(np.mean(loc_res**2))
                        loc_ss_res = np.sum(loc_res**2)
                        local_r2 = 1 - (loc_ss_res / ss_tot) if ss_tot > 0 else 0.0
                        print(f"[拟合调试] 堆叠模板 R2={local_r2:.4f}", flush=True)

                        if local_r2 > 0 and local_r2 > r_squared:
                            fit_curve = local_fit
                            fit_curve_fine = local_fit_fine
                            x_fine = x_fine_local
                            rmse = loc_rmse
                            r_squared = local_r2
                            source = "堆叠模板"
                            print(f"[拟合调试] 堆叠模板优于回退方案，采用 (R2={local_r2:.4f})", flush=True)
                        else:
                            print(f"[拟合调试] 堆叠模板R2不优，切换余弦拟合...", flush=True)
                            try:
                                from scipy.optimize import curve_fit
                                def _cos1(x, c, a1, p, phi1):
                                    return c + a1*np.cos(2*np.pi*x/p + phi1)
                                c0 = float(np.mean(voltage))
                                a0 = float(np.std(voltage))
                                if theoretical_wavelength and theoretical_wavelength > 0:
                                    p0 = theoretical_wavelength / 2.0
                                else:
                                    p0 = fit_period / 1.03
                                popt, _ = curve_fit(_cos1, distance, voltage,
                                                    p0=[c0, a0, p0, 0.0], maxfev=5000)
                                fit_curve = _cos1(distance, *popt)
                                x_fine = np.linspace(distance[0], distance[-1], max(len(distance)*10, 1000))
                                fit_curve_fine = _cos1(x_fine, *popt)
                                fit_period = popt[2]
                                center = popt[0]
                                amplitude = abs(popt[1])
                                avg_peak = center + amplitude
                                avg_valley = center - amplitude
                                residuals = voltage - fit_curve
                                rmse = np.sqrt(np.mean(residuals**2))
                                ss_res = np.sum(residuals**2)
                                r_squared = 1 - (ss_res / ss_tot) if ss_tot > 0 else 0.0
                                source = "余弦拟合(回退)"
                                print(f"[拟合调试] 余弦拟合 R2={r_squared:.4f}", flush=True)
                            except Exception as _e:
                                print(f"[拟合调试] 余弦回退失败: {_e}", flush=True)

                print(f"[拟合调试] 模型波形完成")

                # === 后期相位对齐 ===
                fit_curve, fit_curve_fine, r_squared, rmse = self._align_phase(
                    distance, voltage, fit_curve, fit_curve_fine, fit_period,
                    r_squared, rmse, ss_tot)
                # 重新生成与 fit_curve_fine 匹配的 x 坐标
                x_fine = np.linspace(distance[0], distance[-1], len(fit_curve_fine))

                # 计算频率
                if frequency and frequency > 0:
                    derived_freq = frequency
                elif self.calibrated_speed and self.calibrated_speed > 0:
                    derived_freq = self.calibrated_speed / fit_period
                else:
                    derived_freq = 0

                # 构建结果
                result = {
                    "frequency_hz": derived_freq,
                    "fundamental_freq": 1.0 / fit_period if fit_period > 0 else 0,
                    "fundamental_period": fit_period,
                    "wavelength": theoretical_wavelength or fit_period,
                    "peak_voltage": avg_peak,
                    "valley_voltage": avg_valley,
                    "center": center,
                    "amplitude": amplitude,
                    "fit_curve": fit_curve.tolist(),
                    "plot_x": x_fine.tolist(),
                    "plot_y": fit_curve_fine.tolist(),
                    "max_distance": float(distance[np.argmax(voltage)]),
                    "min_distance": float(distance[np.argmin(voltage)]),
                    "max_voltage": avg_peak,
                    "min_voltage": avg_valley,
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

    @staticmethod
    def _remove_outliers(voltage: np.ndarray) -> np.ndarray:
        """清除孤立野点：比左右邻居都高很多的点"""
        voltage = voltage.copy()
        n = len(voltage)
        if n < 5:
            return voltage
        # 计算每点与局部均值的偏差
        window = 5
        half = window // 2
        cleaned = 0
        for i in range(half, n - half):
            neighbors = np.concatenate([voltage[i-half:i], voltage[i+1:i+half+1]])
            local_std = np.std(neighbors)
            if local_std < 0.1:
                continue
            # 孤立野点：比周围所有点都高，且高出 3σ（下行突变通常是真实波谷，不清理）
            if voltage[i] > np.max(neighbors) and voltage[i] - np.median(neighbors) > 3 * local_std:
                voltage[i] = np.median(neighbors)
                cleaned += 1
        if cleaned > 0:
            print(f"[拟合调试] 清除 {cleaned} 个野点", flush=True)
        return voltage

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
        elif frequency and frequency > 0:
            # 用默认温度 25C 估算
            expected_period = self.speed_of_sound_cm_s(25.0) / frequency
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

        from scipy import signal
        for distance_param in candidate_distances:
            for height_factor in [0.5, 0.0, -0.5, -1.0]:
                for prominence_factor in [0.5, 0.3]:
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
                          period: float, n_harmonics: int = 4,
                          valley_weight: float = 3.0) -> np.ndarray:
        """傅里叶级数加权最小二乘拟合

        y(x) = c + Σ [a_n*cos(n*θ) + b_n*sin(n*θ)], θ = 2πx/period

        谷底加权：声压越低的点权重越大，强制拟合曲线贴近尖锐谷底。
        weight = 1 + valley_weight * max(0, (center - voltage) / amplitude)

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

        # 谷底加权：声压低于均值的点获得更高权重
        center_est = np.mean(voltage)
        amplitude_est = (np.max(voltage) - np.min(voltage)) / 2
        if amplitude_est > 0:
            raw_weights = 1.0 + valley_weight * np.maximum(0, (center_est - voltage) / amplitude_est)
        else:
            raw_weights = np.ones(n)

        # 归一化权重，保持平均权重为 1
        weights = raw_weights / np.mean(raw_weights)

        # 加权最小二乘: W * M * x = W * y
        W = np.diag(np.sqrt(weights))
        M_weighted = W @ M
        y_weighted = W @ voltage

        coeffs, _, _, _ = np.linalg.lstsq(M_weighted, y_weighted, rcond=None)

        return coeffs

    def _fit_monotonic_wave(self, x: np.ndarray, voltage, period: float,
                            peak_val: float, valley_val: float,
                            peak_indices: np.ndarray,
                            is_fine: bool = False,
                            orig_dist=None, orig_volt=None) -> np.ndarray:
        """单调波形：四分之一正弦波连接谷→峰→谷

        谷→峰: y = valley + (peak-valley) * sin(π/2 * t),  t∈[0,1]
        峰→谷: y = peak - (peak-valley) * sin(π/2 * t),  t∈[0,1]
        保证严格单调且平滑无波浪。
        """
        x = np.asarray(x, dtype=float)

        if is_fine:
            voltage_for_detect = np.asarray(orig_volt)
            x_for_detect = np.asarray(orig_dist)
        else:
            voltage_for_detect = np.asarray(voltage)
            x_for_detect = x

        # 找谷底
        valley_threshold = valley_val + 0.12 * (peak_val - valley_val)
        from scipy import signal as scipy_signal
        distance_pts = max(3, int(period * 0.5 / np.median(np.diff(x_for_detect))))
        inv = -voltage_for_detect
        valley_indices, _ = scipy_signal.find_peaks(
            inv, height=-valley_threshold, distance=distance_pts)
        if len(valley_indices) < 1:
            valley_indices = np.array([np.argmin(voltage_for_detect)])
        valley_x = x_for_detect[valley_indices]

        # 找峰顶
        if len(peak_indices) >= 1:
            peak_x = x_for_detect[peak_indices]
        else:
            peak_threshold = peak_val - 0.05 * (peak_val - valley_val)
            pi, _ = scipy_signal.find_peaks(
                voltage_for_detect, height=peak_threshold, distance=distance_pts)
            peak_x = x_for_detect[pi] if len(pi) > 0 else np.array([x_for_detect[np.argmax(voltage_for_detect)]])
            peak_indices = pi

        if len(valley_x) < 1 or len(peak_x) < 1:
            return np.full_like(x, (peak_val + valley_val) / 2)

        # 构建交替的关键点序列
        all_valleys = sorted(valley_x)
        all_peaks = sorted(peak_x)
        keys = []
        vi, pi = 0, 0
        while vi < len(all_valleys) or pi < len(all_peaks):
            if vi < len(all_valleys) and (pi >= len(all_peaks) or all_valleys[vi] < all_peaks[pi]):
                keys.append((all_valleys[vi], False))
                vi += 1
            elif pi < len(all_peaks):
                keys.append((all_peaks[pi], True))
                pi += 1
            else:
                break

        if len(keys) < 2:
            return np.full_like(x, (peak_val + valley_val) / 2)

        # 确保首尾是谷底
        if keys[0][1]:
            keys.insert(0, (keys[0][0] - period / 2, False))
        if keys[-1][1]:
            keys.append((keys[-1][0] + period / 2, False))

        # 四分之一正弦波模板
        n_template = 100
        t = np.linspace(0, 1, n_template)
        rise_template = np.sin(np.pi / 2 * t)   # 0→1, 单调升, 有弧度
        fall_template = np.cos(np.pi / 2 * t)   # 1→0, 单调降, 有弧度

        # 拼接波形
        y = np.zeros_like(x)
        for i in range(len(keys) - 1):
            x1, is_peak1 = keys[i]
            x2, is_peak2 = keys[i + 1]
            if x2 <= x1:
                continue
            mask = (x >= x1) & (x <= x2)
            if not np.any(mask):
                continue
            y1 = peak_val if is_peak1 else valley_val
            y2 = peak_val if is_peak2 else valley_val

            seg_x_norm = (x[mask] - x1) / (x2 - x1)
            if is_peak1:  # 峰→谷（下降）
                interp = np.interp(seg_x_norm, t, fall_template)
            else:  # 谷→峰（上升）
                interp = np.interp(seg_x_norm, t, rise_template)
            y[mask] = valley_val + interp * (peak_val - valley_val)

        # 首尾填充
        if x[0] < keys[0][0]:
            y[x < keys[0][0]] = valley_val
        if x[-1] > keys[-1][0]:
            y[x > keys[-1][0]] = valley_val

        return y

    @staticmethod
    def _build_fourier_curve(x, coeffs, period):
        """用傅里叶系数生成曲线"""
        x = np.asarray(x, dtype=float)
        theta = 2 * np.pi * x / period
        y = np.full_like(theta, float(coeffs[0]))
        for k in range(1, (len(coeffs) - 1) // 2 + 1):
            ak = float(coeffs[2 * k - 1])
            bk = float(coeffs[2 * k])
            y += ak * np.cos(k * theta) + bk * np.sin(k * theta)
        return y

    def _build_perfect_wave(self, x, period, start_x, peak_val, valley_val, p=0.4):
        """基准波形：突变点距谷底 2.5%，上升段前 5% 陡，后 95% 平缓"""
        x = np.asarray(x, dtype=float)
        kink = 0.025  # 突变点离谷底仅 2.5% 全周期（= 5% 半周期）

        # 在突变点处已达 ~55% 高度
        y_kink_valley = 0.55
        p = np.log(y_kink_valley) / np.log(kink / 0.5 * 0.5) if kink > 0 else 0.4

        def one_cycle(t):
            if t < kink:
                u = t / kink
                return u ** 0.15  # 极陡
            elif t < 0.5:
                u = (t - kink) / (0.5 - kink)
                return y_kink_valley + (1.0 - y_kink_valley) * u
            elif t < 0.5 + kink:
                u = (t - 0.5) / kink
                return 1.0 - (u ** 0.15) * (1.0 - y_kink_valley)
            elif t < 1.0 - kink:
                u = (t - 0.5 - kink) / (0.5 - 2 * kink)
                return y_kink_valley + (1.0 - y_kink_valley) * (1.0 - u)
            else:
                u = (1.0 - t) / kink
                return u ** 0.15

        y = np.zeros_like(x)
        for i in range(len(x)):
            phase = ((x[i] - start_x) % period) / period
            y[i] = valley_val + (peak_val - valley_val) * one_cycle(phase)

        # 强制每个谷底最近的点 = valley_val（只一个点，保留尖形）
        k_start = int((x[0] - start_x) / period) - 1
        k_end = int((x[-1] - start_x) / period) + 2
        for k in range(k_start, k_end):
            vx = start_x + k * period
            distances = np.abs(x - vx)
            idx = np.argmin(distances)
            if distances[idx] < period * 0.06:
                y[idx] = valley_val

        return y

    def _fit_p_from_data(self, distance, voltage, period, start_x,
                         valley_val, peak_val, valley_idx, peak_indices):
        """从数据学习 t^p 的最优 p 值"""
        val_x = distance[valley_idx] if len(valley_idx) > 0 else np.array([])
        pk_x = distance[peak_indices] if len(peak_indices) > 0 else np.array([])
        if len(val_x) < 1 or len(pk_x) < 1:
            return 0.4

        all_t, all_y = [], []
        for vx in val_x:
            later = pk_x[pk_x > vx + period * 0.1]
            if len(later) == 0:
                continue
            px = later[0]
            mask = (distance >= vx) & (distance <= px)
            if np.sum(mask) < 3:
                continue
            t = (distance[mask] - vx) / (px - vx)
            y = (voltage[mask] - valley_val) / (peak_val - valley_val)
            all_t.extend(t.tolist())
            all_y.extend(y.tolist())

        if len(all_t) < 5:
            return 0.4

        all_t, all_y = np.array(all_t), np.array(all_y)
        best_p, best_err = 0.4, 1e10
        for p in np.linspace(0.15, 1.5, 40):
            err = np.mean((all_t ** p - all_y) ** 2)
            if err < best_err:
                best_err, best_p = err, p
        return best_p

    def _build_anchored_wave(self, x, peak_indices, valley_indices,
                             peak_val, valley_val, p=0.4,
                             is_fine=False, orig_dist=None):
        """用实际检测的峰谷位置构建波形，无累积误差"""
        x = np.asarray(x, dtype=float)

        if is_fine and orig_dist is not None:
            ref = np.asarray(orig_dist)
            val_x = ref[valley_indices] if len(valley_indices) > 0 else np.array([])
            pk_x = ref[peak_indices] if len(peak_indices) > 0 else np.array([])
        else:
            val_x = x[valley_indices] if len(valley_indices) > 0 else np.array([])
            pk_x = x[peak_indices] if len(peak_indices) > 0 else np.array([])

        if len(val_x) < 1 or len(pk_x) < 1:
            return np.full_like(x, (peak_val + valley_val) / 2)

        # 构建交替锚点
        keys = []
        vi, pi = 0, 0
        while vi < len(val_x) or pi < len(pk_x):
            if vi < len(val_x) and (pi >= len(pk_x) or val_x[vi] < pk_x[pi]):
                keys.append((val_x[vi], False))
                vi += 1
            elif pi < len(pk_x):
                keys.append((pk_x[pi], True))
                pi += 1
            else:
                break

        if len(keys) < 2:
            return np.full_like(x, (peak_val + valley_val) / 2)

        y = np.full_like(x, valley_val)
        for i in range(len(keys) - 1):
            x1, is_pk1 = keys[i]
            x2, is_pk2 = keys[i + 1]
            if x2 <= x1:
                continue
            mask = (x >= x1) & (x <= x2)
            if not np.any(mask):
                continue
            t = (x[mask] - x1) / (x2 - x1)
            if is_pk1:  # 峰→谷（降）
                curve = valley_val + (peak_val - valley_val) * (1 - t) ** p
            else:  # 谷→峰（升）
                curve = valley_val + (peak_val - valley_val) * t ** p
            y[mask] = curve

        # 单点谷底强制
        for vx in val_x:
            distances = np.abs(x - vx)
            idx = np.argmin(distances)
            if distances[idx] < (x[-1] - x[0]) * 0.02:
                y[idx] = valley_val

        return y

    def _build_model_wave(self, x, peak_indices, valley_indices,
                          peak_val, valley_val, period,
                          is_fine=False, orig_dist=None):
        """纯数学模型波形：峰谷交替，谷尖峰平，严格凸函数

        谷→峰: y = valley + (peak-valley) * t^p,  p=0.5 (平方根，谷尖，峰平)
        峰→谷: y = valley + (peak-valley) * (1-t)^p  (对称)
        """
        x = np.asarray(x, dtype=float)

        if is_fine and orig_dist is not None:
            ref_dist = np.asarray(orig_dist)
            # 精细模式需要重新检测峰谷位置，使用原始数据
            # 这里简单用传入的峰谷索引映射
            ref_peaks = ref_dist[peak_indices] if len(peak_indices) > 0 else np.array([])
            # 找谷底
            from scipy import signal as scipy_signal
            vd = max(3, int(period * 0.5 / np.median(np.diff(ref_dist))))
            vi, _ = scipy_signal.find_peaks(-np.ones(len(ref_dist)), height=0, distance=vd)  # dummy
            val_x = ref_dist[valley_indices] if len(valley_indices) > 0 else np.array([])
            peak_x = ref_peaks
        else:
            val_x = x[valley_indices] if len(valley_indices) > 0 else np.array([])
            peak_x = x[peak_indices] if len(peak_indices) > 0 else np.array([])

        if len(val_x) < 1 or len(peak_x) < 1:
            return np.full_like(x, (peak_val + valley_val) / 2)

        # 构建交替关键点
        keys = []
        vi, pi = 0, 0
        while vi < len(val_x) or pi < len(peak_x):
            if vi < len(val_x) and (pi >= len(peak_x) or val_x[vi] < peak_x[pi]):
                keys.append((val_x[vi], False))
                vi += 1
            elif pi < len(peak_x):
                keys.append((peak_x[pi], True))
                pi += 1
            else:
                break

        if len(keys) < 2:
            return np.full_like(x, (peak_val + valley_val) / 2)

        # 不添加人工边缘谷底，靠曲线自然延伸
        # 但如果首尾不是谷，波形可能不完整

        p = 0.5  # 平方根形状

        y = np.full_like(x, valley_val)
        for i in range(len(keys) - 1):
            x1, is_peak1 = keys[i]
            x2, is_peak2 = keys[i + 1]
            if x2 <= x1:
                continue
            mask = (x >= x1) & (x <= x2)
            if not np.any(mask):
                continue

            t = (x[mask] - x1) / (x2 - x1)  # [0, 1]
            if is_peak1:  # 峰→谷（下降）
                curve = valley_val + (peak_val - valley_val) * (1 - t) ** p
            else:  # 谷→峰（上升）
                curve = valley_val + (peak_val - valley_val) * t ** p
            y[mask] = curve

        # 首尾强制拉到 valley_val
        if len(y) > 0:
            y[0] = valley_val
            y[-1] = valley_val

        return y

    def _build_repeating_wave(self, x, voltage, period, peak_val, valley_val,
                              peak_indices, valley_indices,
                              is_fine=False, orig_dist=None, orig_volt=None):
        """构建严格重复周期波形

        波形：谷底尖点（对称），峰顶平坦
        谷→峰: y = valley + (peak-valley) * t^p,  其中 p<1 产生尖锐谷底
        峰→谷: y = valley + (peak-valley) * (1-t)^p
        p=0.4: 谷底附近导数→∞（尖锐），峰顶附近平缓
        """
        x = np.asarray(x, dtype=float)

        if is_fine and orig_dist is not None:
            ref_x = np.asarray(orig_dist)
        else:
            ref_x = x

        # 找第一个谷底作为起点
        if len(valley_indices) > 0:
            start_x = ref_x[valley_indices[0]]
        elif len(peak_indices) > 0:
            start_x = ref_x[peak_indices[0]] - period / 2
        else:
            start_x = ref_x[0]

        p = 0.25  # <1 产生尖谷底，0.25 = 四次方根，非常尖锐
        peak_frac = 0.10  # 峰顶平坦区 10%

        def wave_func(t):
            t = t % 1.0
            if t < 0.5 - peak_frac / 2:
                # 上升段：谷→峰
                u = t / (0.5 - peak_frac / 2)  # 归一化到 [0, 1]
                return valley_val + (peak_val - valley_val) * (u ** p)
            elif t < 0.5 + peak_frac / 2:
                # 峰顶平坦
                return peak_val
            else:
                # 下降段：峰→谷
                u = (1.0 - t) / (0.5 - peak_frac / 2)  # 归一化到 [0, 1]
                return valley_val + (peak_val - valley_val) * (u ** p)

        y = np.array([wave_func((xi - start_x) / period) for xi in x])

        # 每个谷底最低点附近拉低到 valley_val（保留尖锐形状）
        for k in range(int((x[0] - start_x) / period) - 1, int((x[-1] - start_x) / period) + 2):
            vx = start_x + k * period
            mask = np.abs(x - vx) < period * 0.06
            if np.any(mask):
                y[mask] = np.minimum(y[mask], valley_val + (np.max(y[mask]) - valley_val) * 
                         np.abs(x[mask] - vx) / (period * 0.06))

        return y

    def _get_wave_template(self, template_path, freq_khz=0):
        """加载或构建波形模板（按频率分别学习，支持插值）"""
        import json as _json, os as _os
        if freq_khz > 0:
            base, ext = _os.path.splitext(template_path)
            template_path = f"{base}_{freq_khz:.1f}khz{ext}"

        if _os.path.exists(template_path):
            with open(template_path, 'r') as f:
                data = _json.load(f)
            return np.array(data['template'])

        # ── 模板插值：用相邻已知频率的模板线性插值 ──
        known_freqs = [1.0, 1.5, 2.0, 2.5, 3.0]
        all_templates = {}
        for kf in known_freqs:
            kf_path = f"{base}_{kf:.1f}khz{ext}"
            if _os.path.exists(kf_path):
                with open(kf_path, 'r') as f:
                    all_templates[kf] = np.array(_json.load(f)['template'])

        if freq_khz in all_templates:
            return all_templates[freq_khz]

        if len(all_templates) >= 2 and freq_khz > 0:
            freqs = sorted(all_templates.keys())
            if freq_khz <= freqs[0]:
                print(f"[拟合调试] {freq_khz:.1f}kHz 无模板，使用最近邻 {freqs[0]:.1f}kHz", flush=True)
                return all_templates[freqs[0]]
            if freq_khz >= freqs[-1]:
                print(f"[拟合调试] {freq_khz:.1f}kHz 无模板，使用最近邻 {freqs[-1]:.1f}kHz", flush=True)
                return all_templates[freqs[-1]]

            # 线性插值
            for i in range(len(freqs) - 1):
                if freqs[i] <= freq_khz <= freqs[i+1]:
                    w = (freqs[i+1] - freq_khz) / (freqs[i+1] - freqs[i])
                    template = w * all_templates[freqs[i]] + (1 - w) * all_templates[freqs[i+1]]
                    template[0] = 0.0; template[-1] = 1.0
                    template = np.maximum.accumulate(template)
                    template[-1] = 1.0
                    print(f"[拟合调试] {freq_khz:.1f}kHz 模板由 {freqs[i]:.1f}kHz({w:.0%}) + {freqs[i+1]:.1f}kHz({1-w:.0%}) 插值", flush=True)
                    return template

        # ── 回退：从CSV数据构建 ──

        print(f"[拟合调试] 构建 {freq_khz:.1f}kHz 波形模板...", flush=True)
        collect_dir = _os.path.join(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))), "collect")
        all_rise = []

        for fn in sorted(_os.listdir(collect_dir)):
            if not fn.endswith('.csv') or '频率过低' in fn:
                continue
            import re as _re
            m = _re.search(r'([\d.]+)khz', fn)
            if not m: continue
            fn_freq = float(m.group(1))
            if abs(fn_freq - freq_khz) > 0.05: continue
            try:
                d = np.loadtxt(_os.path.join(collect_dir, fn), delimiter=',', skiprows=1, encoding='utf-8')
                dist, volt = d[:, 0], d[:, 1]
            except Exception: continue
            if len(dist) < 10: continue
            pv = np.max(volt) - np.min(volt)
            if pv < 1: continue
            mean_v = np.mean(volt); std_v = np.std(volt)
            from scipy import signal as _signal
            peaks, _ = _signal.find_peaks(volt, height=mean_v + 0.5 * std_v, distance=3)
            valleys, _ = _signal.find_peaks(-volt, height=-(mean_v - 0.5 * std_v), distance=3)
            if len(peaks) < 1 or len(valleys) < 1: continue
            pk_x = dist[peaks]
            for vx in dist[valleys]:
                later = pk_x[pk_x > vx + 0.5]
                if len(later) == 0: continue
                px = later[0]
                mask = (dist >= vx) & (dist <= px)
                if np.sum(mask) < 4: continue
                seg_x = dist[mask]; seg_y = volt[mask]
                t = (seg_x - vx) / (px - vx)
                y = (seg_y - np.min(volt)) / (np.max(volt) - np.min(volt))
                t_grid = np.linspace(0, 1, 100)
                y_grid = np.interp(t_grid, t, y)
                all_rise.append(y_grid)

        if len(all_rise) < 3:
            template = np.linspace(0, 1, 100) ** 0.4
        else:
            all_rise = np.array(all_rise)
            template = np.median(all_rise, axis=0)
            template[0] = 0.0; template[-1] = 1.0
            template = np.maximum.accumulate(template)
            template[-1] = 1.0

        print(f"[拟合调试] 从 {len(all_rise)} 个半周期学习 {freq_khz:.1f}kHz 模板", flush=True)
        _os.makedirs(_os.path.dirname(template_path), exist_ok=True)
        with open(template_path, 'w') as f:
            _json.dump({'template': template.tolist()}, f)
        return template

    def _build_local_template(self, distance, voltage, period, valley_val, peak_val,
                              valley_indices, peak_indices):
        """从当前数据构建单周期模板：提取所有谷→峰半周期，取中位数，强制单调"""
        n_template = 100
        
        # 收集所有上升段
        val_x = distance[valley_indices] if len(valley_indices) > 0 else np.array([])
        pk_x = distance[peak_indices] if len(peak_indices) > 0 else np.array([])
        
        if len(val_x) < 1 or len(pk_x) < 1:
            return np.linspace(0, 1, n_template) ** 0.4
        
        cycles = []
        for vx in val_x:
            later = pk_x[pk_x > vx + period * 0.1]
            if len(later) == 0:
                continue
            px = later[0]
            mask = (distance >= vx) & (distance <= px)
            if np.sum(mask) < 3:
                continue
            seg_x = distance[mask]; seg_y = voltage[mask]
            t_norm = (seg_x - vx) / (px - vx)
            y_norm = (seg_y - valley_val) / (peak_val - valley_val)
            y_norm = np.clip(y_norm, 0, 1)
            t_grid = np.linspace(0, 1, n_template)
            y_grid = np.interp(t_grid, t_norm, y_norm)
            cycles.append(y_grid)
        
        if len(cycles) < 1:
            return np.linspace(0, 1, n_template) ** 0.4
        
        template = np.median(cycles, axis=0)
        template[0] = 0.0
        template[-1] = 1.0
        # 强制单调上升
        template = np.maximum.accumulate(template)
        template[-1] = 1.0
        
        print(f"[拟合调试] 本地模板: {len(cycles)} 个半周期", flush=True)
        return template

    def _build_stacked_template(self, distance, voltage, period, valley_val, peak_val,
                                 valley_indices, peak_indices, freq_khz=0):
        """从当前数据 + 所有同频率CSV中提取半周期，堆叠后取中位数模板"""
        n_template = 100
        all_cycles = []

        # ── 1. 从当前数据提取 ──
        val_x = distance[valley_indices] if len(valley_indices) > 0 else np.array([])
        pk_x = distance[peak_indices] if len(peak_indices) > 0 else np.array([])
        if len(val_x) >= 1 and len(pk_x) >= 1:
            for vx in val_x:
                later = pk_x[pk_x > vx + period * 0.1]
                if len(later) == 0: continue
                px = later[0]
                mask = (distance >= vx) & (distance <= px)
                if np.sum(mask) < 3: continue
                seg_x = distance[mask]; seg_y = voltage[mask]
                t_norm = (seg_x - vx) / (px - vx)
                y_norm = (seg_y - valley_val) / (peak_val - valley_val)
                y_norm = np.clip(y_norm, 0, 1)
                t_grid = np.linspace(0, 1, n_template)
                y_grid = np.interp(t_grid, t_norm, y_norm)
                all_cycles.append(y_grid)

        # ── 2. 从同频率CSV文件提取 ──
        if freq_khz > 0:
            import os as _os
            collect_dir = _os.path.join(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))), "collect")
            for fn in sorted(_os.listdir(collect_dir)):
                if not fn.endswith('.csv') or '频率过低' in fn:
                    continue
                import re as _re
                m = _re.search(r'([\d.]+)khz', fn)
                if not m: continue
                fn_freq = float(m.group(1))
                if abs(fn_freq - freq_khz) > 0.05: continue
                try:
                    d = np.loadtxt(_os.path.join(collect_dir, fn), delimiter=',', skiprows=1, encoding='utf-8')
                    d_dist, d_volt = d[:,0], d[:,1]
                except Exception: continue
                if len(d_dist) < 10: continue
                pv = np.max(d_volt) - np.min(d_volt)
                if pv < 1: continue
                d_mean = np.mean(d_volt); d_std = np.std(d_volt)
                from scipy import signal as _signal
                d_peaks, _ = _signal.find_peaks(d_volt, height=d_mean + 0.3*d_std, distance=3)
                d_valleys, _ = _signal.find_peaks(-d_volt, height=-(d_mean - 0.3*d_std), distance=3)
                if len(d_peaks) < 1 or len(d_valleys) < 1: continue
                d_pk_x = d_dist[d_peaks]
                d_val = np.max(d_volt) - np.min(d_volt)
                for dvx in d_dist[d_valleys]:
                    later = d_pk_x[d_pk_x > dvx + period * 0.1]
                    if len(later) == 0: continue
                    dpx = later[0]
                    mask = (d_dist >= dvx) & (d_dist <= dpx)
                    if np.sum(mask) < 3: continue
                    seg_x = d_dist[mask]; seg_y = d_volt[mask]
                    t = (seg_x - dvx) / (dpx - dvx)
                    y = (seg_y - np.min(d_volt)) / (np.max(d_volt) - np.min(d_volt))
                    t_grid = np.linspace(0, 1, n_template)
                    y_grid = np.interp(t_grid, t, y)
                    all_cycles.append(y_grid)

        if len(all_cycles) < 2:
            return np.linspace(0, 1, n_template) ** 0.4

        all_cycles = np.array(all_cycles)
        template = np.median(all_cycles, axis=0)
        template[0] = 0.0; template[-1] = 1.0
        template = np.maximum.accumulate(template)
        template[-1] = 1.0
        print(f"[拟合调试] 堆叠模板: {len(all_cycles)} 个半周期 ({len(val_x)}本地 + {len(all_cycles)-len(val_x) if len(val_x)>0 else len(all_cycles)}预加载)", flush=True)
        return template
        # 按频率存不同模板
        if freq_khz > 0:
            base, ext = _os.path.splitext(template_path)
            template_path = f"{base}_{freq_khz:.1f}khz{ext}"

        if _os.path.exists(template_path):
            with open(template_path, 'r') as f:
                data = _json.load(f)
            template = np.array(data['template'])
            return template

        print(f"[拟合调试] 构建 {freq_khz:.1f}kHz 波形模板...", flush=True)
        collect_dir = _os.path.join(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))), "collect")
        all_rise = []

        for fn in sorted(_os.listdir(collect_dir)):
            if not fn.endswith('.csv') or '频率过低' in fn:
                continue
            # 只取当前频率
            import re as _re
            m = _re.search(r'([\d.]+)khz', fn)
            if not m:
                continue
            fn_freq = float(m.group(1))
            if abs(fn_freq - freq_khz) > 0.05:
                continue

            try:
                d = np.loadtxt(_os.path.join(collect_dir, fn), delimiter=',', skiprows=1, encoding='utf-8')
                dist, volt = d[:, 0], d[:, 1]
            except Exception:
                continue
            if len(dist) < 10: continue
            pv = np.max(volt) - np.min(volt)
            if pv < 1: continue
            mean_v = np.mean(volt); std_v = np.std(volt)
            from scipy import signal as _signal
            peaks, _ = _signal.find_peaks(volt, height=mean_v + 0.5 * std_v, distance=3)
            valleys, _ = _signal.find_peaks(-volt, height=-(mean_v - 0.5 * std_v), distance=3)
            if len(peaks) < 1 or len(valleys) < 1: continue
            pk_x = dist[peaks]
            for vx in dist[valleys]:
                later = pk_x[pk_x > vx + 0.5]
                if len(later) == 0: continue
                px = later[0]
                mask = (dist >= vx) & (dist <= px)
                if np.sum(mask) < 4: continue
                seg_x = dist[mask]; seg_y = volt[mask]
                t = (seg_x - vx) / (px - vx)
                y = (seg_y - np.min(volt)) / (np.max(volt) - np.min(volt))
                t_grid = np.linspace(0, 1, 100)
                y_grid = np.interp(t_grid, t, y)
                all_rise.append(y_grid)

        if len(all_rise) < 3:
            template = np.linspace(0, 1, 100) ** 0.4
        else:
            all_rise = np.array(all_rise)
            template = np.median(all_rise, axis=0)
            template[0] = 0.0; template[-1] = 1.0
            # 强制模板本身单调
            template = np.maximum.accumulate(template)
            template[-1] = 1.0

        print(f"[拟合调试] 从 {len(all_rise)} 个半周期学习 {freq_khz:.1f}kHz 模板", flush=True)
        _os.makedirs(_os.path.dirname(template_path), exist_ok=True)
        with open(template_path, 'w') as f:
            _json.dump({'template': template.tolist()}, f)
        return template

    @staticmethod
    def _tile_to_anchors(x, template, period, valley_indices, valley_val, peak_val,
                         is_fine=False, orig_dist=None):
        """以检测到的谷底为锚点拼接模板，无累积位置误差"""
        x = np.asarray(x, dtype=float)
        template = np.asarray(template)
        n = len(template)

        if is_fine and orig_dist is not None:
            ref = np.asarray(orig_dist)
            val_x = ref[valley_indices] if len(valley_indices) > 0 else np.array([])
        else:
            val_x = x[valley_indices] if len(valley_indices) > 0 else np.array([])

        if len(val_x) < 2:
            # 回退到统一周期
            start_x = val_x[0] if len(val_x) > 0 else x[0]
            return _tile_template(x, template, period, start_x, valley_val, peak_val)

        y = np.full_like(x, valley_val)
        for i in range(len(val_x) - 1):
            x1 = val_x[i]
            x2 = val_x[i + 1]
            if x2 <= x1:
                continue
            mask = (x >= x1) & (x <= x2)
            if not np.any(mask):
                continue
            # 将模板缩放到 [x1, x2] 区间
            seg_phase = (x[mask] - x1) / (x2 - x1)
            idx = (seg_phase * (n - 1)).astype(int)
            idx = np.clip(idx, 0, n - 1)
            y[mask] = valley_val + (peak_val - valley_val) * template[idx]

        # 首尾填充
        if x[0] < val_x[0]:
            mask = x < val_x[0]
            seg_phase = (x[mask] - (val_x[0] - period)) / period
            idx = (seg_phase * (n - 1)).astype(int)
            idx = np.clip(idx, 0, n - 1)
            y[mask] = valley_val + (peak_val - valley_val) * template[idx]

        return y

    @staticmethod
    def _tile_multi_anchor(x, template, peak_indices, valley_val, peak_val,
                           is_fine=False, orig_dist=None):
        """以每个峰为锚点，逐段拼接模板，零累积偏移"""
        x = np.asarray(x, dtype=float)
        template = np.asarray(template)
        n = len(template)

        if is_fine and orig_dist is not None:
            anchors = np.asarray(orig_dist)[peak_indices]
        else:
            anchors = x[peak_indices]

        if len(anchors) < 2:
            return np.full_like(x, peak_val)

        y = np.full_like(x, valley_val)
        for i in range(len(anchors) - 1):
            x1 = anchors[i]
            x2 = anchors[i + 1]
            if x2 <= x1:
                continue
            mask = (x >= x1) & (x <= x2)
            if not np.any(mask):
                continue
            period = x2 - x1
            phase = ((x[mask] - x1) % period) / period
            idx = np.clip((phase * (n - 1)).astype(int), 0, n - 1)
            y[mask] = valley_val + (peak_val - valley_val) * template[idx]

        # 首尾：外推但限制突变幅度
        if len(anchors) >= 2:
            seg = anchors[1] - anchors[0]
            if x[0] < anchors[0]:
                mask = x < anchors[0]
                dist = (anchors[0] - x[mask]) / seg
                phase = ((x[mask] - (anchors[0] - seg)) % seg) / seg
                idx = np.clip((phase * (n - 1)).astype(int), 0, n - 1)
                y[mask] = valley_val + (peak_val - valley_val) * template[idx]
                # 最远端限制：不超出 [valley_val, peak_val]
                y[mask] = np.clip(y[mask], valley_val, peak_val)
            if x[-1] > anchors[-1]:
                mask = x > anchors[-1]
                dist = (x[mask] - anchors[-1]) / seg
                phase = ((x[mask] - anchors[-1]) % seg) / seg
                idx = np.clip((phase * (n - 1)).astype(int), 0, n - 1)
                y[mask] = valley_val + (peak_val - valley_val) * template[idx]
                y[mask] = np.clip(y[mask], valley_val, peak_val)

        return y

    @staticmethod
    def _tile_theory_anchors(x, template, anchors, period, valley_val, peak_val):
        """理论锚点分段拼接，每段用统一 period，零漂移"""
        x = np.asarray(x, dtype=float)
        template = np.asarray(template)
        n = len(template)
        y = np.full_like(x, valley_val)

        for i in range(len(anchors) - 1):
            x1 = anchors[i]
            x2 = anchors[i + 1]
            if x2 <= x1:
                continue
            mask = (x >= x1) & (x <= x2)
            if not np.any(mask):
                continue
            phase = ((x[mask] - x1) % period) / period
            idx = np.clip((phase * (n - 1)).astype(int), 0, n - 1)
            y[mask] = valley_val + (peak_val - valley_val) * template[idx]

        # 首尾：外推但限制在 [valley_val, peak_val] 内
        if x[0] < anchors[0]:
            mask = x < anchors[0]
            phase = ((x[mask] - (anchors[0] - period)) % period) / period
            idx = np.clip((phase * (n - 1)).astype(int), 0, n - 1)
            y[mask] = valley_val + (peak_val - valley_val) * template[idx]
            y[mask] = np.clip(y[mask], valley_val, peak_val)
        if x[-1] > anchors[-1]:
            mask = x > anchors[-1]
            phase = ((x[mask] - anchors[-1]) % period) / period
            idx = np.clip((phase * (n - 1)).astype(int), 0, n - 1)
            y[mask] = valley_val + (peak_val - valley_val) * template[idx]
            y[mask] = np.clip(y[mask], valley_val, peak_val)

        return y

    @staticmethod
    def _enforce_monotonic(x, y, anchors, period):
        """强制单调：峰→谷严格不升，谷→峰严格不降"""
        y = np.asarray(y).copy()
        half = period / 2.0
        for i in range(len(anchors) - 1):
            x_peak = anchors[i]
            x_next_peak = anchors[i + 1]
            x_valley = x_peak + half
            if x_next_peak <= x_peak: continue

            # 峰→谷 (下降)
            mask = (x >= x_peak) & (x <= x_valley)
            if np.sum(mask) >= 2:
                seg = y[mask]
                y[mask] = np.minimum.accumulate(seg[::-1])[::-1]

            # 谷→峰 (上升)
            mask = (x >= x_valley) & (x <= x_next_peak)
            if np.sum(mask) >= 2:
                seg = y[mask]
                y[mask] = np.maximum.accumulate(seg)

        # 首尾
        if len(anchors) >= 1:
            if x[0] < anchors[0] - half:
                mask = x < anchors[0] - half
                if np.sum(mask) >= 2:
                    seg = y[mask]
                    y[mask] = np.minimum.accumulate(seg[::-1])[::-1]
        return y

    @staticmethod
    def _tile_template(x, template, period, start_x, valley_val=0.0, peak_val=1.0):
        """将模板重复拼接到 x 范围，缩放到 [valley_val, peak_val]"""
        x = np.asarray(x, dtype=float)
        template = np.asarray(template)
        n = len(template)
        y = np.zeros_like(x)
        for i in range(len(x)):
            phase = (x[i] - start_x) % period / period
            idx = int(phase * (n - 1))
            idx = min(max(idx, 0), n - 1)
            y[i] = valley_val + (peak_val - valley_val) * template[idx]
        return y

    def _pin_valleys(self, x: np.ndarray, voltage: np.ndarray or None,
                     fit_curve: np.ndarray, period: float, global_valley: float,
                     valley_positions: list = None, valley_gaps: list = None) -> tuple:
        """谷底定点加深：窄高斯凹陷拉到 global_valley"""
        x = np.asarray(x)
        fit_curve = np.asarray(fit_curve).copy()
        valley_width = period * 0.08  # 窄宽度，尖锐谷底

        if valley_positions is None or valley_gaps is None:
            if voltage is None or len(voltage) == 0:
                return fit_curve, {'positions': [], 'gaps': []}

            voltage = np.asarray(voltage)
            valley_threshold = global_valley + 0.12 * (np.max(voltage) - global_valley)

            from scipy import signal as scipy_signal
            distance_pts = max(3, int(period * 0.6 / np.median(np.diff(x))))
            valleys, _ = scipy_signal.find_peaks(
                -voltage, height=-valley_threshold, distance=distance_pts)

            if len(valleys) == 0:
                return fit_curve, {'positions': [], 'gaps': []}

            valley_positions = []
            valley_gaps = []
            for vi in valleys:
                vx = x[vi]
                v_fit = np.interp(vx, x, fit_curve)
                gap = v_fit - global_valley
                if gap > 0.3:
                    valley_positions.append(float(vx))
                    valley_gaps.append(float(gap))

        if not valley_positions or not valley_gaps:
            return fit_curve, {'positions': [], 'gaps': []}

        # 叠加高斯凹陷
        total_correction = np.zeros_like(fit_curve)
        for vx, gap in zip(valley_positions, valley_gaps):
            # 高斯：深度 = gap，宽度 = valley_width
            correction = -gap * np.exp(-((x - vx) / valley_width) ** 2)
            total_correction += correction

        fit_curve += total_correction

        info = {
            'positions': valley_positions,
            'gaps': valley_gaps,
        }
        print(f"[拟合调试] 谷底加深: {len(valley_positions)} 个谷底, 平均加深 {np.mean(valley_gaps):.1f} dB")
        return fit_curve, info

    def _pin_peaks(self, x: np.ndarray, voltage: np.ndarray or None,
                   fit_curve: np.ndarray, period: float, global_peak: float,
                   peak_positions: list = None, peak_gaps: list = None) -> tuple:
        """峰顶定点拉平：在数据峰顶位置叠加窄高斯凸起

        与 _pin_valleys 对称，把波峰统一拉到全局最高点。
        """
        x = np.asarray(x)
        fit_curve = np.asarray(fit_curve).copy()
        peak_width = period * 0.15  # 峰顶略宽于谷底

        if peak_positions is None or peak_gaps is None:
            if voltage is None or len(voltage) == 0:
                return fit_curve, {'positions': [], 'gaps': []}

            voltage = np.asarray(voltage)
            # 只检测接近全局最高点的真正峰顶（最高点 - 5% 振幅）
            peak_threshold = global_peak - 0.05 * (global_peak - np.min(voltage))

            from scipy import signal as scipy_signal
            distance_pts = max(3, int(period * 0.5 / np.median(np.diff(x))))
            prominence_req = 0.03 * (global_peak - np.min(voltage))  # 最小显著度=3%振幅
            peaks, _ = scipy_signal.find_peaks(
                voltage, height=peak_threshold, distance=distance_pts,
                prominence=prominence_req)

            if len(peaks) == 0:
                return fit_curve, {'positions': [], 'gaps': []}

            peak_positions = []
            peak_gaps = []
            for pi in peaks:
                px = x[pi]
                p_fit = np.interp(px, x, fit_curve)
                gap = global_peak - p_fit  # 正值 = 拟合低于全局最高点
                if gap > 0.5:
                    peak_positions.append(float(px))
                    peak_gaps.append(float(gap))

        if not peak_positions or not peak_gaps:
            return fit_curve, {'positions': [], 'gaps': []}

        total_correction = np.zeros_like(fit_curve)
        for px, gap in zip(peak_positions, peak_gaps):
            correction = gap * np.exp(-((x - px) / peak_width) ** 2)
            total_correction += correction

        fit_curve += total_correction

        info = {'positions': peak_positions, 'gaps': peak_gaps}
        print(f"[拟合调试] 峰顶拉平: {len(peak_positions)} 个峰顶, 平均拉高 {np.mean(peak_gaps):.1f} dB")
        return fit_curve, info

    @staticmethod
    def _smooth_curve(x: np.ndarray, y: np.ndarray, period: float, sigma_factor: float = 0.03) -> np.ndarray:
        """轻度高斯平滑，消除傅里叶级数的微小波纹

        窗口宽度 = period * sigma_factor
        """
        x = np.asarray(x)
        y = np.asarray(y)
        sigma = period * sigma_factor
        if sigma <= 0:
            return y
        dx = np.median(np.diff(x))
        half_width = int(3 * sigma / dx)
        if half_width < 2:
            return y.copy()

        # 高斯核
        kernel_x = np.arange(-half_width, half_width + 1) * dx
        kernel = np.exp(-0.5 * (kernel_x / sigma) ** 2)
        kernel /= kernel.sum()

        # 边界用镜像填充，避免边缘失真
        padded = np.pad(y, half_width, mode='reflect')
        smoothed = np.convolve(padded, kernel, mode='valid')
        return smoothed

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

    @staticmethod
    def _align_phase(distance, voltage, fit_curve, fit_curve_fine, period,
                     r_squared, rmse, ss_tot):
        """后期相位对齐：左右平移拟合曲线，找到最佳对齐
        
        搜索 ±100% 周期内最优平移量，用线性插值避免外推爆炸。
        对齐后用边缘微平滑消除不完整周期的突变。
        """
        distance = np.asarray(distance, dtype=float)
        voltage = np.asarray(voltage, dtype=float)
        fit_curve = np.asarray(fit_curve, dtype=float)
        fit_curve_fine = np.asarray(fit_curve_fine, dtype=float)

        if period <= 0 or len(distance) < 5:
            return fit_curve, fit_curve_fine, r_squared, rmse

        from scipy.interpolate import interp1d
        from scipy.ndimage import gaussian_filter1d

        # 超精细基准曲线（5000点，只用线性插值——cubic会外推爆炸）
        n_fine_align = max(len(fit_curve_fine), 5000)
        x_fine = np.linspace(distance[0], distance[-1], n_fine_align)
        f_fine = interp1d(np.linspace(distance[0], distance[-1], len(fit_curve_fine)),
                          fit_curve_fine, kind='linear', bounds_error=False, fill_value='extrapolate')
        y_fine_align = f_fine(x_fine)

        # 搜索最佳平移
        n_search = 101
        shifts = np.linspace(-period, period, n_search)
        best_shift = 0.0
        best_r2 = r_squared if not np.isnan(r_squared) else -999

        for shift in shifts:
            x_shifted = x_fine - shift
            f_interp = interp1d(x_shifted, y_fine_align, kind='linear',
                                bounds_error=False, fill_value='extrapolate')
            shifted_curve = f_interp(distance)
            ss_res = np.sum((voltage - shifted_curve) ** 2)
            r2_shifted = 1 - (ss_res / ss_tot) if ss_tot > 0 else 0.0
            if r2_shifted > best_r2:
                best_r2 = r2_shifted
                best_shift = shift

        # 应用最佳平移（始终用 linear 防止爆炸）
        if abs(best_shift) > 0.001 * period:
            original_r2 = r_squared
            x_fine_shifted = x_fine - best_shift
            f_interp = interp1d(x_fine_shifted, y_fine_align, kind='linear',
                                bounds_error=False, fill_value='extrapolate')
            fit_curve = f_interp(distance)
            # clamp 到物理合理范围
            fit_curve = np.clip(fit_curve, voltage.min() - 10, voltage.max() + 10)

            x_new = np.linspace(distance[0], distance[-1], max(len(distance)*20, 2000))
            fit_curve_fine = f_interp(x_new)
            fit_curve_fine = np.clip(fit_curve_fine, voltage.min() - 10, voltage.max() + 10)

            ss_res = np.sum((voltage - fit_curve) ** 2)
            r_squared = 1 - (ss_res / ss_tot) if ss_tot > 0 else 0.0
            rmse = np.sqrt(np.mean((voltage - fit_curve) ** 2))
            print(f"[拟合调试] 相位对齐: 平移{best_shift:.3f}cm -> R2={r_squared:.4f} "
                  f"(原R2={original_r2:.4f})", flush=True)

        # 边缘微平滑（对 fit_curve 和 fit_curve_fine 都做）
        from scipy.ndimage import gaussian_filter1d
        n_edge = len(fit_curve_fine) // 20
        if n_edge > 2:
            fit_curve_fine[:n_edge] = gaussian_filter1d(fit_curve_fine[:n_edge], sigma=1.5)
            fit_curve_fine[-n_edge:] = gaussian_filter1d(fit_curve_fine[-n_edge:], sigma=1.5)
        n_edge_c = max(len(fit_curve) // 20, 2)
        if n_edge_c > 1:
            fit_curve[:n_edge_c] = gaussian_filter1d(fit_curve[:n_edge_c], sigma=1.0)
            fit_curve[-n_edge_c:] = gaussian_filter1d(fit_curve[-n_edge_c:], sigma=1.0)

        return fit_curve, fit_curve_fine, r_squared, rmse

    @staticmethod
    def _refine_per_cycle(distance, voltage, fit_curve, period, peak_indices, valley_indices):
        """逐周期微调：用实际峰谷值校正拟合曲线振幅，提升R²"""
        if period <= 0 or len(peak_indices) < 1 or len(valley_indices) < 1:
            return fit_curve

        distance = np.asarray(distance, dtype=float)
        voltage = np.asarray(voltage, dtype=float)
        refined = np.asarray(fit_curve, dtype=float).copy()

        for pi in peak_indices:
            x0 = distance[pi]
            v0 = voltage[pi]
            mask = np.abs(distance - x0) < period * 0.35
            if np.sum(mask) < 3:
                continue
            fit_peak = np.max(refined[mask])
            if fit_peak > 0 and abs(v0 - fit_peak) > 0.5:
                scale = v0 / fit_peak
                scale = np.clip(scale, 0.85, 1.15)
                refined[mask] = refined[mask] * scale

        for vi in valley_indices:
            x0 = distance[vi]
            v0 = voltage[vi]
            mask = np.abs(distance - x0) < period * 0.35
            if np.sum(mask) < 3:
                continue
            fit_valley = np.min(refined[mask])
            if abs(v0 - fit_valley) > 0.5:
                offset = v0 - fit_valley
                offset = np.clip(offset, -2.0, 2.0)
                refined[mask] = refined[mask] + offset

        return refined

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
