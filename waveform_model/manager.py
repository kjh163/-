"""
波形模型管理器
余弦波拟合：y = center + amplitude * cos(2πx/period + phase)

训练阶段：从多个频率的数据中提取共享的最高点/最低点，并拟合声速常数
预测阶段：给定目标频率，用校准后的声速常数推算周期，生成波形

核心原理：
- 所有频率的数据，最高点和最低点基本一致
- 周期和频率成反比：period = calibrated_speed / frequency
- calibrated_speed 从多频率数据中拟合得到（非硬编码）
- 波形公式：y = center + amplitude * cos(2πx/period + phase)
"""

import numpy as np
import json
import os


class WaveformModelManager:
    """频率+温度→波形形状映射模型管理器

    温度-声速关系使用物理公式: v = 331.3 + 0.606 * T  (m/s)
    周期 = v / frequency
    """

    # 声速物理公式常数
    SOUND_SPEED_BASE = 331.3   # 0°C 时的声速 (m/s)
    SOUND_SPEED_COEFF = 0.606  # 温度系数 (m/s/°C)

    def __init__(self):
        self.samples = []  # list of sample dicts
        self.trained = False

        # 训练后的参数
        self.peak_voltage = None   # 所有样本共享的最高点
        self.valley_voltage = None  # 所有样本共享的最低点
        self.center = None         # (peak + valley) / 2
        self.amplitude = None      # (peak - valley) / 2

        # 声速常数 (period * frequency)，由物理公式按温度计算
        # 保留多温度支持: {temperature: calibrated_speed_cm_s}
        self.calibrated_speed = None
        self.temp_speeds = {}  # {temperature: speed_cm_s}

        # 每个频率的周期和相位
        self.freq_periods = {}  # {freq_hz: period}
        self.freq_phases = {}   # {freq_hz: phase}
        self.freq_fourier = {}  # {freq_hz: [c, a1, b1, a2, b2]}

    @staticmethod
    def speed_of_sound_cm_s(temperature_c: float) -> float:
        """根据温度计算声速 (cm/s)

        v = 331.3 + 0.606 * T  (m/s)，转换为 cm/s
        """
        return (WaveformModelManager.SOUND_SPEED_BASE +
                WaveformModelManager.SOUND_SPEED_COEFF * temperature_c) * 100.0

    @staticmethod
    def theoretical_period(freq_hz: float, temperature_c: float) -> float:
        """根据频率和温度计算理论周期 (cm)

        period = speed_of_sound / frequency
        """
        speed = WaveformModelManager.speed_of_sound_cm_s(temperature_c)
        return speed / freq_hz if freq_hz > 0 else 0.0

    def add_sample(self, freq_hz, dist_data, voice_data, temperature=None):
        """从原始数据提取一个训练样本

        Args:
            freq_hz: 声波频率 (Hz)
            dist_data: 距离数据 (list/array, cm)
            voice_data: 声压数据 (list/array, dB)
            temperature: 温度 (°C)，用于计算理论声速

        Returns:
            dict: 样本摘要
        """
        dist = np.array(dist_data, dtype=float)
        voice = np.array(voice_data, dtype=float)

        if len(dist) < 10:
            raise ValueError("数据点不足，需要至少 10 个点")

        # 1. 找全局最高点和最低点
        peak_voltage = float(np.max(voice))
        valley_voltage = float(np.min(voice))

        if peak_voltage - valley_voltage < 1.0:
            raise ValueError("最高点和最低点差异太小，请检查数据")

        # 2. 通过最高点检测周期（不依赖最低点）
        period, peak_indices, peak_distances = self._detect_period_from_peaks(dist, voice, freq_hz)

        if period <= 0:
            raise ValueError("无法检测到周期，请检查数据")

        # 3. 用物理公式验证检测到的周期
        if temperature is not None:
            theoretical = self.theoretical_period(freq_hz, temperature)
            deviation = abs(period - theoretical) / theoretical if theoretical > 0 else 0
            if deviation > 0.3:
                print(f"[模型] 检测周期偏差 {deviation*100:.0f}% (检测={period:.2f}cm, 理论={theoretical:.2f}cm)，使用理论值")
                period = theoretical
            else:
                print(f"[模型] 检测周期与理论值吻合 (偏差 {deviation*100:.1f}%)")

        # 4. 傅里叶级数拟合（基频 + 3个谐波 + 谷底加权）
        fourier_coeffs = self._fit_fourier_lsq(dist, voice, period, n_harmonics=6, valley_weight=5.0)

        center = float(fourier_coeffs[0])
        a1, b1 = float(fourier_coeffs[1]), float(fourier_coeffs[2])
        fundamental_amp = np.sqrt(a1**2 + b1**2)
        phase = float(np.arctan2(-b1, a1))

        # 振幅用全局极值
        amplitude = (peak_voltage - valley_voltage) / 2

        # 5. 生成拟合曲线（全部谐波）
        fit_curve = self._build_fourier_curve(dist, fourier_coeffs, period)

        ss_res = np.sum((voice - fit_curve) ** 2)
        ss_tot = np.sum((voice - np.mean(voice)) ** 2)
        r_squared = float(1 - ss_res / ss_tot) if ss_tot > 0 else 0.0

        # 6. 生成精细拟合曲线
        x_fine = np.linspace(dist[0], dist[-1], max(len(dist) * 10, 1000))
        fit_fine = self._build_fourier_curve(x_fine, fourier_coeffs, period)

        # 7. 保存样本
        sample = {
            'freq_hz': freq_hz,
            'temperature': temperature,
            'period': period,
            'phase': phase,
            'peak_voltage': peak_voltage,
            'valley_voltage': valley_voltage,
            'center': center,
            'amplitude': amplitude,
            'fundamental_amp': fundamental_amp,
            'fourier_coeffs': fourier_coeffs.tolist(),
            'r_squared': r_squared,
            'dist': dist.tolist(),
            'fit_curve': fit_curve.tolist(),
            'plot_x': x_fine.tolist(),
            'plot_y': fit_fine.tolist(),
            'peak_indices': peak_indices.tolist() if len(peak_indices) > 0 else [],
            'peak_distances': peak_distances,
        }

        # 检查是否已存在该频率的样本
        for i, s in enumerate(self.samples):
            if abs(s['freq_hz'] - freq_hz) < 1:
                self.samples[i] = sample
                self.trained = False
                return self._sample_summary(sample)

        self.samples.append(sample)
        self.trained = False
        return self._sample_summary(sample)

    def train(self, min_r_squared: float = 0.5):
        """训练模型：提取共享参数并使用物理公式计算声速

        Args:
            min_r_squared: 最低 R² 阈值，低于此值的样本将被自动过滤
        """
        if len(self.samples) < 1:
            raise ValueError("至少需要 1 个样本才能训练")

        # 0. 质量过滤：剔除 R² 过低的样本
        valid_samples = []
        filtered_count = 0
        for s in self.samples:
            r2 = float(s.get('r_squared', 0))
            if r2 >= min_r_squared:
                valid_samples.append(s)
            else:
                freq = float(s.get('freq_hz', 0)) / 1000.0
                temp = s.get('temperature')
                t_str = f" T={temp:.0f}°C" if temp is not None else ""
                print(f"[模型] 过滤低质量样本: {freq:.1f}kHz{t_str} R²={r2:.4f} < {min_r_squared}")
                filtered_count += 1

        if not valid_samples:
            raise ValueError(f"所有 {len(self.samples)} 个样本的 R² 均低于 {min_r_squared}，请检查数据")

        if filtered_count:
            print(f"[模型] 已自动过滤 {filtered_count} 个低质量样本，保留 {len(valid_samples)} 个")
            # 同时从 self.samples 中移除被过滤的
            self.samples = valid_samples
        peak_voltages = [float(s.get('peak_voltage', s.get('peak', 0))) for s in self.samples]
        valley_voltages = [float(s.get('valley_voltage', s.get('valley', 0))) for s in self.samples]

        self.peak_voltage = float(np.median(peak_voltages))
        self.valley_voltage = float(np.median(valley_voltages))
        self.center = (self.peak_voltage + self.valley_voltage) / 2
        self.amplitude = (self.peak_voltage - self.valley_voltage) / 2

        # 2. 使用物理公式按温度计算声速
        #    v = 331.3 + 0.606*T (m/s) → 转换为 cm/s
        self.temp_speeds = {}
        temperatures_seen = set()
        for s in self.samples:
            t = s.get('temperature')
            if t is not None:
                temperatures_seen.add(float(t))

        for t in sorted(temperatures_seen):
            self.temp_speeds[t] = self.speed_of_sound_cm_s(t)

        # 取所有样本温度的平均值作为默认 calibrated_speed
        if self.temp_speeds:
            self.calibrated_speed = float(np.mean(list(self.temp_speeds.values())))
        else:
            # 无温度信息时，从数据中拟合
            speeds = []
            for s in self.samples:
                freq_hz = float(s['freq_hz'])
                period = float(s['period'])
                speeds.append(period * freq_hz)
            self.calibrated_speed = float(np.median(speeds)) if speeds else None

        # 3. 保存每个频率的周期、相位和傅里叶系数
        self.freq_periods = {}
        self.freq_phases = {}
        self.freq_fourier = {}
        for s in self.samples:
            freq_hz = float(s['freq_hz'])
            self.freq_periods[freq_hz] = float(s['period'])
            self.freq_phases[freq_hz] = float(s.get('phase', 0))
            fourier = s.get('fourier_coeffs', None)
            if fourier:
                self.freq_fourier[freq_hz] = [float(c) for c in fourier]

        self.trained = True

        print(f"[模型] 训练完成:")
        print(f"  最高点: {self.peak_voltage:.2f} dB")
        print(f"  最低点: {self.valley_voltage:.2f} dB")
        print(f"  中心: {self.center:.2f} dB")
        print(f"  振幅: {self.amplitude:.2f} dB")
        if self.temp_speeds:
            print(f"  温度-声速 (物理公式):")
            for t in sorted(self.temp_speeds):
                print(f"    {t:.0f}°C → {self.temp_speeds[t]:.0f} cm/s")
        else:
            print(f"  校准声速: {self.calibrated_speed:.0f}" if self.calibrated_speed else "  校准声速: 未拟合")
        print(f"  样本数: {len(self.samples)}")
        for s in self.samples:
            t_str = f" {s.get('temperature', '?')}°C" if s.get('temperature') is not None else ""
            print(f"    {s['freq_hz']:.0f}Hz{t_str}: period={s['period']:.2f}cm, R²={s.get('r_squared', 0):.4f}")

    def predict(self, freq_hz, temperature=None, x_data=None, y_data=None):
        """预测指定频率和温度的波形参数

        Args:
            freq_hz: 声波频率 (Hz)
            temperature: 温度 (°C)，用于物理公式计算周期
            x_data: 可选的实际距离数据
            y_data: 可选的实际声压数据
        """
        if not self.trained:
            raise RuntimeError("模型尚未训练，请先调用 train()")

        # 用物理公式按温度计算周期
        if temperature is not None:
            period = self.theoretical_period(freq_hz, temperature)
            speed = self.speed_of_sound_cm_s(temperature)
            print(f"[模型预测] T={temperature:.0f}°C, f={freq_hz:.0f}Hz → v={speed:.0f}cm/s, period={period:.2f}cm")
        elif self.calibrated_speed and self.calibrated_speed > 0:
            period = self.calibrated_speed / freq_hz
        else:
            raise RuntimeError("校准声速未拟合且未提供温度，无法预测")

        # 找相近频率的样本，获取傅里叶系数和相位
        phase = 0.0
        fourier_coeffs = None
        best_dist = float('inf')
        for sample_freq in self.freq_fourier:
            dist = abs(sample_freq - freq_hz)
            if dist < best_dist:
                best_dist = dist
                phase = self.freq_phases[sample_freq]
                fourier_coeffs = self.freq_fourier[sample_freq]

        # 如果有实际数据，用傅里叶拟合
        if x_data is not None and y_data is not None and len(x_data) >= 10:
            x_arr = np.array(x_data)
            y_arr = np.array(y_data)
            fourier_coeffs = self._fit_fourier_lsq(x_arr, y_arr, period, n_harmonics=6, valley_weight=5.0)
            phase = float(np.arctan2(-fourier_coeffs[2], fourier_coeffs[1]))

            # 振幅验证 + 温和校正（不超过 20%）
            c = float(fourier_coeffs[0])
            fit_curve = self._build_fourier_curve(x_arr, fourier_coeffs, period)
            data_max = np.max(y_arr)
            data_min = np.min(y_arr)
            fit_max = np.max(fit_curve)
            fit_min = np.min(fit_curve)

            if fit_max < data_max or fit_min > data_min:
                scale = max((data_max - c) / (fit_max - c) if fit_max > c + 0.1 else 1,
                            (c - data_min) / (c - fit_min) if fit_min < c - 0.1 else 1)
                scale = min(scale, 1.2)
                if scale > 1.01:
                    fourier_coeffs = np.array(fourier_coeffs)
                    fourier_coeffs[1:] *= scale

        if fourier_coeffs is None:
            fourier_coeffs = [self.center, self.amplitude, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0]

        return {
            'freq_hz': freq_hz,
            'period': period,
            'phase': phase,
            'peak_voltage': self.center + self.amplitude,
            'valley_voltage': self.center - self.amplitude,
            'center': float(fourier_coeffs[0]),
            'amplitude': self.amplitude,
            'fourier_coeffs': [float(c) for c in fourier_coeffs],
            'r_squared': None,
            'calibrated_speed': self.calibrated_speed,
        }

    def predict_waveform(self, freq_hz, temperature=None, x_data=None, y_data=None, n_points=500):
        """生成预测波形曲线（傅里叶级数）"""
        params = self.predict(freq_hz, temperature, x_data, y_data)

        if x_data is not None and len(x_data) > 0:
            x = np.linspace(min(x_data), max(x_data), n_points)
        else:
            x = np.linspace(0, params['period'] * 3, n_points)

        # 用傅里叶系数生成曲线（支持全部谐波）
        y = self._build_fourier_curve(x, params['fourier_coeffs'], params['period'])

        # 计算 R²
        r_squared = None
        if x_data is not None and y_data is not None and len(x_data) >= 10:
            y_pred = self._build_fourier_curve(np.array(x_data), params['fourier_coeffs'], params['period'])
            ss_res = np.sum((np.array(y_data) - y_pred) ** 2)
            ss_tot = np.sum((np.array(y_data) - np.mean(y_data)) ** 2)
            r_squared = float(1 - ss_res / ss_tot) if ss_tot > 0 else 0.0
            params['r_squared'] = r_squared

        return x, y, params

    def _estimate_period_fft(self, distance, voltage):
        """用 FFT 估算主导空间周期（粗略但鲁棒）"""
        n = len(voltage)
        if n < 8:
            return None

        # 去趋势
        y = voltage - np.mean(voltage)
        # 加窗
        window = np.hanning(n)
        y_windowed = y * window

        # FFT
        fft = np.fft.rfft(y_windowed)
        freqs = np.fft.rfftfreq(n, d=(distance[1] - distance[0]) if n > 1 else 1.0)

        # 忽略直流分量和 Nyquist
        if len(fft) < 2:
            return None

        # 找幅度最大的频率分量
        magnitudes = np.abs(fft[1:])
        freqs = freqs[1:]

        if len(magnitudes) == 0:
            return None

        idx_max = np.argmax(magnitudes)
        dominant_freq = freqs[idx_max]

        if dominant_freq <= 0:
            return None

        period_estimate = 1.0 / dominant_freq
        return period_estimate

    def _detect_period_from_peaks(self, distance, voltage, frequency=None):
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

        if frequency and self.calibrated_speed and self.calibrated_speed > 0:
            expected_period = self.calibrated_speed / frequency
        elif fft_period and fft_period > 0:
            expected_period = fft_period
        else:
            expected_period = None

        # 构建 candidate distance 值列表（数据点间距）
        if expected_period and expected_period > 0:
            expected_pts = expected_period / avg_spacing
            # 尝试 0.5x ~ 0.9x 期望间距作为 distance 参数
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
            for height_factor in [0.5, 0.0, -0.5]:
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
                            # 分数：峰数量多 + 间距一致性高 = 高分
                            score = len(peaks) / (1 + cv)

                            # 如果有期望周期，加分惩罚（检测到的间距要接近期望值）
                            if expected_period and expected_period > 0:
                                median_d = np.median(dists)
                                period_err = abs(median_d - expected_period) / expected_period
                                # 间距偏差超过 50% 则严重惩罚
                                if period_err > 0.5:
                                    score *= 0.1
                                elif period_err > 0.3:
                                    score *= 0.5
                                else:
                                    score *= (1.0 + (1.0 - period_err))  # 越接近越好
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

    @staticmethod
    def _build_fourier_curve(x, coeffs, period):
        """用傅里叶系数生成曲线"""
        theta = 2 * np.pi * np.array(x, dtype=float) / period
        y = np.full_like(theta, float(coeffs[0]))
        for k in range(1, (len(coeffs) - 1) // 2 + 1):
            ak = float(coeffs[2 * k - 1])
            bk = float(coeffs[2 * k])
            y += ak * np.cos(k * theta) + bk * np.sin(k * theta)
        return y

    def _find_peaks_simple(self, voltage):
        """简单方法找峰值（回退方案）"""
        n = len(voltage)
        peaks = []
        mean_v = np.mean(voltage)
        for i in range(1, n - 1):
            if voltage[i] > voltage[i-1] and voltage[i] > voltage[i+1]:
                if voltage[i] > mean_v:
                    peaks.append(i)
        return np.array(peaks)

    def _fit_fourier_lsq(self, distance, voltage, period, n_harmonics=4, valley_weight=3.0):
        """傅里叶级数加权最小二乘拟合

        y(x) = c + Σ [a_n*cos(n*θ) + b_n*sin(n*θ)], θ = 2πx/period

        谷底加权：声压越低的点权重越大，强制拟合曲线贴近尖锐谷底。

        返回: np.array([c, a1, b1, a2, b2, ...])
        """
        n = len(distance)
        theta = 2 * np.pi * distance / period

        cols = [np.ones(n)]
        for k in range(1, n_harmonics + 1):
            cols.append(np.cos(k * theta))
            cols.append(np.sin(k * theta))

        M = np.column_stack(cols)

        # 谷底加权
        center_est = np.mean(voltage)
        amplitude_est = (np.max(voltage) - np.min(voltage)) / 2
        if amplitude_est > 0:
            raw_weights = 1.0 + valley_weight * np.maximum(0, (center_est - voltage) / amplitude_est)
        else:
            raw_weights = np.ones(n)

        weights = raw_weights / np.mean(raw_weights)
        W = np.diag(np.sqrt(weights))
        M_weighted = W @ M
        y_weighted = W @ voltage

        coeffs, _, _, _ = np.linalg.lstsq(M_weighted, y_weighted, rcond=None)

        return coeffs

    def _fit_phase(self, distance, voltage, period, peak_indices):
        """拟合相位偏移（保留作为回退）"""
        if len(peak_indices) == 0:
            return 0.0
        first_peak_distance = distance[peak_indices[0]]
        phase = -2 * np.pi * first_peak_distance / period
        phase = phase % (2 * np.pi)
        if phase > np.pi:
            phase -= 2 * np.pi
        return phase

    def _sample_summary(self, sample):
        """返回样本摘要"""
        peak_voltage = float(sample.get('peak_voltage', sample.get('peak', 0)))
        valley_voltage = float(sample.get('valley_voltage', sample.get('valley', 0)))
        center = float(sample.get('center', (peak_voltage + valley_voltage) / 2))
        amplitude = float(sample.get('amplitude', (peak_voltage - valley_voltage) / 2))

        return {
            'freq_hz': float(sample['freq_hz']),
            'temperature': sample.get('temperature'),
            'r_squared': float(sample.get('r_squared', 0)),
            'period': float(sample['period']),
            'peak_voltage': peak_voltage,
            'valley_voltage': valley_voltage,
            'center': center,
            'amplitude': amplitude,
            'dist': sample.get('dist'),
            'fit_curve': sample.get('fit_curve'),
            'plot_x': sample.get('plot_x'),
            'plot_y': sample.get('plot_y'),
        }

    def save(self, path):
        """保存模型到JSON"""
        samples_ser = []
        for s in self.samples:
            s_copy = {k: v for k, v in s.items() if k not in ('dist', 'fit_curve')}
            samples_ser.append(s_copy)

        data = {
            'samples': samples_ser,
            'peak_voltage': self.peak_voltage,
            'valley_voltage': self.valley_voltage,
            'center': self.center,
            'amplitude': self.amplitude,
            'calibrated_speed': self.calibrated_speed,
            'temp_speeds': {str(k): v for k, v in self.temp_speeds.items()},
            'freq_periods': {str(k): v for k, v in self.freq_periods.items()},
            'freq_phases': {str(k): v for k, v in self.freq_phases.items()},
            'freq_fourier': {str(k): v for k, v in self.freq_fourier.items()},
            'trained': self.trained,
            'sound_speed_base': self.SOUND_SPEED_BASE,
            'sound_speed_coeff': self.SOUND_SPEED_COEFF,
        }
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=2, ensure_ascii=False)

    def load(self, path):
        """从JSON加载模型"""
        with open(path, 'r', encoding='utf-8') as f:
            data = json.load(f)

        self.samples = data.get('samples', [])

        # 兼容旧格式
        for s in self.samples:
            if 'peak_voltage' not in s and 'peak' in s:
                s['peak_voltage'] = s['peak']
            for key in ['freq_hz', 'period', 'peak_voltage', 'valley_voltage', 'r_squared']:
                if key in s:
                    s[key] = float(s[key])

        self.peak_voltage = float(data['peak_voltage']) if data.get('peak_voltage') is not None else None
        self.valley_voltage = float(data['valley_voltage']) if data.get('valley_voltage') is not None else None
        self.center = float(data['center']) if data.get('center') is not None else None
        self.amplitude = float(data['amplitude']) if data.get('amplitude') is not None else None
        self.calibrated_speed = float(data['calibrated_speed']) if data.get('calibrated_speed') is not None else None
        self.temp_speeds = {float(k): float(v) for k, v in data.get('temp_speeds', {}).items()}
        # 兼容旧格式：加载声速公式常数
        if 'sound_speed_base' in data:
            self.SOUND_SPEED_BASE = float(data['sound_speed_base'])
            self.SOUND_SPEED_COEFF = float(data['sound_speed_coeff'])
        self.freq_periods = {float(k): float(v) for k, v in data.get('freq_periods', {}).items()}
        self.freq_phases = {float(k): float(v) for k, v in data.get('freq_phases', {}).items()}
        self.freq_fourier = {float(k): [float(c) for c in v] for k, v in data.get('freq_fourier', {}).items()}
        self.trained = data.get('trained', False)

    @property
    def sample_count(self):
        return len(self.samples)

    def save_to(self, path):
        """保存当前模型到指定路径（用户选择的）"""
        self.save(path)
        return os.path.basename(path)

    def load_from(self, path):
        """从指定路径加载模型"""
        self.load(path)
        return os.path.basename(path)

    @staticmethod
    def delete_model(path):
        """删除指定路径的模型文件"""
        if os.path.exists(path):
            os.remove(path)
            return True
        return False

    @staticmethod
    def list_saved_models(models_dir):
        """列出指定目录下所有保存的模型文件"""
        if not os.path.exists(models_dir):
            return []
        files = [f for f in os.listdir(models_dir) if f.endswith('.json')]
        models = []
        for f in sorted(files):
            fpath = os.path.join(models_dir, f)
            try:
                size_kb = os.path.getsize(fpath) / 1024
                mtime = os.path.getmtime(fpath)
                import datetime
                models.append({
                    'name': f,
                    'path': fpath,
                    'size': f'{size_kb:.1f} KB',
                    'mtime': datetime.datetime.fromtimestamp(mtime).strftime('%Y-%m-%d %H:%M')
                })
            except Exception:
                pass
        return models

    def get_samples_summary(self):
        return [self._sample_summary(s) for s in self.samples]
