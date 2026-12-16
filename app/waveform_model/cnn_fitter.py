"""
CNN 波形拟合器
用 1D-CNN 学习半波形状（trough→peak），替代三角函数拟合

架构：
  位置编码 (sin/cos) → 1D-CNN 编码器-解码器 → SPL 半波曲线
  训练：周期折叠 + 对称镜像 → 最大化数据利用率
  预测：半波镜像展开 → 完整周期 → 拼接覆盖全量程

用法：
  fitter = CNNFitter()
  fitter.train(distance, voltage, frequency)
  y_pred = fitter.predict(x_grid, peak_val, valley_val, period)
  fitter.save("config/halfwave_cnn.pt")
"""

import numpy as np
import json
import os
import warnings
warnings.filterwarnings('ignore')

import torch
import torch.nn as nn
import torch.optim as optim

# 复用数据预处理模块
from waveform_model.data_pipeline import fold_halfwaves


# ============================================================
# CNN 模型定义
# ============================================================
class _HalfWaveCNN(nn.Module):
    """1D-CNN 编码器-解码器，学习半波形状"""
    def __init__(self, signal_length=200):
        super().__init__()
        self.encoder = nn.Sequential(
            nn.Conv1d(2, 16, 9, padding=4), nn.BatchNorm1d(16), nn.ReLU(), nn.MaxPool1d(2),
            nn.Conv1d(16, 32, 7, padding=3), nn.BatchNorm1d(32), nn.ReLU(), nn.MaxPool1d(2),
            nn.Conv1d(32, 64, 5, padding=2), nn.BatchNorm1d(64), nn.ReLU(), nn.MaxPool1d(2),
            nn.Conv1d(64, 64, 3, padding=1), nn.BatchNorm1d(64), nn.ReLU(),
        )
        self.decoder = nn.Sequential(
            nn.Upsample(scale_factor=2, mode='linear'),
            nn.Conv1d(64, 32, 5, padding=2), nn.BatchNorm1d(32), nn.ReLU(),
            nn.Upsample(scale_factor=2, mode='linear'),
            nn.Conv1d(32, 16, 7, padding=3), nn.BatchNorm1d(16), nn.ReLU(),
            nn.Upsample(scale_factor=2, mode='linear'),
            nn.Conv1d(16, 8, 9, padding=4), nn.BatchNorm1d(8), nn.ReLU(),
            nn.Conv1d(8, 1, 1),
        )

    def forward(self, x):
        return self.decoder(self.encoder(x))


# ============================================================
# 数据预处理：周期折叠 + 对称镜像
# ============================================================


# ============================================================
# CNN 拟合器主类
# ============================================================
class CNNFitter:
    """CNN 波形拟合器

    用法:
        fitter = CNNFitter()
        fitter.train(distance, voltage, frequency=2000)
        fitter.save("config/halfwave_cnn.pt")

        # 预测
        fitter.load("config/halfwave_cnn.pt")
        y = fitter.predict_full(x_array, peak_val, valley_val, period)
    """

    def __init__(self, n_grid: int = 200, device: str = None):
        self.n_grid = n_grid
        self.device = device or ('cuda' if torch.cuda.is_available() else 'cpu')
        self.model = _HalfWaveCNN(signal_length=n_grid).to(self.device)
        self.trained = False
        self.target_curve = None      # 训练后的半波形状 (n_grid,)
        self.train_loss_history = []

    # ---- 训练 ----
    def train(self, distance, voltage, frequency: float = None,
              n_iter: int = 5000, lr: float = 5e-3, smooth_sigma: float = 1.0,
              verbose: bool = True):
        """
        从原始数据训练 CNN

        Args:
            distance: 距离数组 (cm)
            voltage:  声压数组 (dB)
            frequency: 声波频率 (Hz, 仅用于日志)
            n_iter:   训练迭代次数
            lr:       初始学习率
            verbose:  是否打印进度
        """
        # 1. 折叠半波
        phase_grid, _, spl_smooth = fold_halfwaves(distance, voltage, self.n_grid, smooth_sigma)

        # 2. 准备训练数据
        y_tgt = torch.tensor(spl_smooth, dtype=torch.float32, device=self.device).view(1, 1, -1)

        # 位置编码：sin/cos 双通道
        pos = torch.linspace(0, np.pi, self.n_grid, device=self.device)
        pe = torch.stack([torch.sin(pos), torch.cos(pos)]).unsqueeze(0)  # (1, 2, N)

        # 3. 训练
        self.model = _HalfWaveCNN(signal_length=self.n_grid).to(self.device)
        opt = optim.Adam(self.model.parameters(), lr=lr)
        sch = optim.lr_scheduler.CosineAnnealingLR(opt, T_max=n_iter, eta_min=1e-5)
        criterion = nn.MSELoss()

        best_loss = float('inf')
        self.train_loss_history = []

        for i in range(n_iter):
            opt.zero_grad()
            loss = criterion(self.model(pe), y_tgt)
            loss.backward()
            opt.step()
            sch.step()

            lv = loss.item()
            self.train_loss_history.append(lv)
            if lv < best_loss:
                best_loss = lv

            if verbose and (i + 1) % 500 == 0:
                print(f"  [CNN] iter {i+1:5d}/{n_iter} | loss={lv:.6f} | best={best_loss:.6f}")

        # 4. 提取训练好的半波曲线
        self.model.eval()
        with torch.no_grad():
            self.target_curve = self.model(pe).squeeze().cpu().numpy()

        self.trained = True
        if verbose:
            mae = np.mean(np.abs(self.target_curve - spl_smooth))
            print(f"  [CNN] 训练完成 | final_loss={best_loss:.6f} | MAE={mae:.4f} dB")

        return self.target_curve

    # ---- 预测 ----
    def predict_halfwave(self, n_out: int = None):
        """返回 CNN 学习的半波曲线 (trough→peak, 归一化相位 0→1)

        Returns:
            halfwave: 形状 (n_out,)，值归一化到 [0, 1]
        """
        if not self.trained or self.target_curve is None:
            raise RuntimeError("CNN 尚未训练，请先调用 train() 或 load()")

        curve = self.target_curve
        if n_out and n_out != len(curve):
            from scipy.interpolate import interp1d
            x_old = np.linspace(0, 1, len(curve))
            x_new = np.linspace(0, 1, n_out)
            curve = interp1d(x_old, curve, kind='cubic')(x_new)

        return curve

    def predict_full(self, x_grid, peak_val: float, valley_val: float, period: float):
        """
        生成覆盖 x_grid 范围的完整周期波形

        Args:
            x_grid:     要预测的 x 坐标数组
            peak_val:   波峰声压值 (dB)
            valley_val: 波谷声压值 (dB)
            period:     周期长度 (cm)

        Returns:
            y_pred: 与 x_grid 同形状的预测声压值
        """
        if not self.trained:
            raise RuntimeError("CNN 尚未训练，请先调用 train() 或 load()")

        half = self.target_curve  # trough→peak, 实际 SPL 值
        # 镜像拼接: trough→peak→trough
        full_wave = np.concatenate([half, half[-2::-1]])
        n_full = len(full_wave)

        x_grid = np.asarray(x_grid, dtype=float)

        # 找到 x_grid 上每个点在其所在周期内的相位
        # 相位 0 = trough, 0.5 = peak, 1.0 = next trough
        # 起点对齐到第一个谷底
        # 找 valley_val 对应的相位 → CNN 半波的起点 (phase=0) 应该对齐 trough
        # half 的第一个值是 trough 值, 最后一个值是 peak 值
        half_min = half[0]   # trough value in CNN output
        half_max = half[-1]  # peak value in CNN output

        # 将 CNN 输出缩放到 [valley_val, peak_val]
        half_normalized = (half - half_min) / (half_max - half_min)  # [0, 1]
        half_scaled = valley_val + half_normalized * (peak_val - valley_val)

        full_scaled = np.concatenate([half_scaled, half_scaled[-2::-1]])
        n_full = len(full_scaled)

        # 找到第一个 trough 的 x 位置（用于相位对齐）
        # 默认使用 x_grid 中找到的最小值附近作为 trough 起始
        y_pred = np.zeros_like(x_grid)
        for i, x_val in enumerate(x_grid):
            phase = (x_val % period) / period  # [0, 1)
            idx = int(phase * (n_full - 1))
            idx = min(max(idx, 0), n_full - 1)
            y_pred[i] = full_scaled[idx]

        return y_pred

    # ---- 持久化 ----
    def save(self, path: str):
        """保存 CNN 模型到文件"""
        os.makedirs(os.path.dirname(path) if os.path.dirname(path) else '.', exist_ok=True)
        data = {
            'model_state': self.model.state_dict(),
            'n_grid': self.n_grid,
            'target_curve': self.target_curve.tolist() if self.target_curve is not None else None,
            'trained': self.trained,
        }
        torch.save(data, path)

    def load(self, path: str):
        """从文件加载 CNN 模型"""
        # 总是先尝试 CPU 加载，再移到目标设备
        data = torch.load(path, map_location='cpu', weights_only=False)
        self.n_grid = data.get('n_grid', 200)
        self.model = _HalfWaveCNN(signal_length=self.n_grid)
        self.model.load_state_dict(data['model_state'])
        self.model = self.model.to(self.device)
        self.model.eval()
        self.trained = data.get('trained', True)

        target = data.get('target_curve')
        if target is not None:
            self.target_curve = np.array(target)
        else:
            # 从模型重新生成
            pos = torch.linspace(0, np.pi, self.n_grid, device=self.device)
            pe = torch.stack([torch.sin(pos), torch.cos(pos)]).unsqueeze(0)
            with torch.no_grad():
                self.target_curve = self.model(pe).squeeze().cpu().numpy()

    # ---- 兼容 waveform_model 接口 ----
    def predict(self, freq_hz: float, dist_data, temperature=None):
        """
        兼容 WaveformModelManager.predict() 接口
        返回与输入距离对应的预测声压值

        Args:
            freq_hz: 目标频率 (用于确定周期)
            dist_data: 距离数组
            temperature: 温度（用于理论声速）

        Returns:
            dict: {frequency, period, waveform, peak, valley, ...}
        """
        if not self.trained:
            raise RuntimeError("CNN 尚未训练")

        dist = np.asarray(dist_data, dtype=float)

        # 用训练时的峰值/谷值
        half = self.target_curve
        valley_val = float(half[0])
        peak_val = float(half[-1])

        # 周期 = 声速 / 频率
        if temperature is not None:
            speed = (331.3 + 0.606 * temperature) * 100  # cm/s
        else:
            speed = 34300  # 20°C 声速 cm/s
        period = speed / freq_hz if freq_hz > 0 else 8.9

        waveform = self.predict_full(dist, peak_val, valley_val, period)

        return {
            'frequency': freq_hz,
            'period': period,
            'waveform': waveform,
            'peak_voltage': peak_val,
            'valley_voltage': valley_val,
            'center': (peak_val + valley_val) / 2,
            'amplitude': (peak_val - valley_val) / 2,
            'source': 'CNN',
        }

    @property
    def peak_voltage(self):
        if self.target_curve is None: return None
        return float(self.target_curve[-1])

    @property
    def valley_voltage(self):
        if self.target_curve is None: return None
        return float(self.target_curve[0])


# ============================================================
# 条件 CNN 拟合器 — 输入 (温度, 频率) → 半波形状
# ============================================================
class ConditionalCNNFitter:
    """条件 CNN：根据温度和频率预测半波形状

    用法:
        fitter = ConditionalCNNFitter()
        fitter.load("config/conditional_cnn.pt", "config/conditional_cnn_meta.json")
        halfwave_norm = fitter.predict_shape(temperature=30, freq_hz=2000)
        y = fitter.predict_full(x_grid, temperature=30, freq_hz=2000,
                                peak_val=82.0, valley_val=53.0)
    """

    def __init__(self, device: str = None):
        self.device = device or ('cuda' if torch.cuda.is_available() else 'cpu')
        self.model = None
        self.n_grid = 200
        self.X_mean = None
        self.X_std = None
        self.trained = False

    def load(self, model_path: str, meta_path: str = None):
        """加载条件 CNN 模型"""
        import json
        if meta_path is None:
            meta_path = model_path.replace('.pt', '_meta.json')

        with open(meta_path) as f:
            meta = json.load(f)
        self.n_grid = meta['n_grid']
        self.X_mean = np.array(meta['X_mean'])
        self.X_std = np.array(meta['X_std'])

        # 条件 CNN 模型结构与 CondCNN 一致
        self.model = _CondCNN(self.n_grid)
        self.model.load_state_dict(torch.load(model_path, map_location='cpu', weights_only=True))
        self.model = self.model.to(self.device)
        self.model.eval()
        self.trained = True

    def predict_shape(self, temperature: float, freq_hz: float):
        """预测归一化半波形状

        Args:
            temperature: 温度 (°C)
            freq_hz: 频率 (Hz)

        Returns:
            halfwave_norm: (n_grid,) 归一化半波 [0, 1]
        """
        if not self.trained:
            raise RuntimeError("模型未加载")

        freq_khz = freq_hz / 1000.0
        cond = np.array([[(temperature - self.X_mean[0]) / self.X_std[0],
                           (freq_khz - self.X_mean[1]) / self.X_std[1]]], dtype=np.float32)
        with torch.no_grad():
            pred = self.model(torch.tensor(cond).to(self.device))
        return pred.squeeze().cpu().numpy()

    def predict_full(self, x_grid, temperature: float, freq_hz: float,
                     peak_val: float, valley_val: float, period: float = None):
        """生成覆盖 x_grid 的完整周期波形

        Args:
            x_grid: 目标 x 坐标
            temperature: 温度 (°C)
            freq_hz: 频率 (Hz)
            peak_val: 波峰声压 (dB)
            valley_val: 波谷声压 (dB)
            period: 周期 (cm), None=物理公式计算

        Returns:
            y_pred: 与 x_grid 同形状的预测值
        """
        if period is None:
            speed_ms = 331.3 + 0.606 * temperature
            speed_cms = speed_ms * 100
            period = speed_cms / freq_hz if freq_hz > 0 else 8.9

        half_norm = self.predict_shape(temperature, freq_hz)
        half_norm = np.maximum.accumulate(np.clip(half_norm, 0, 1))
        half_norm[-1] = 1.0

        # 缩放到 [valley_val, peak_val]
        half_scaled = valley_val + half_norm * (peak_val - valley_val)

        # 完整周期
        full_wave = np.concatenate([half_scaled, half_scaled[-2::-1]])
        n_full = len(full_wave)

        x_grid = np.asarray(x_grid, dtype=float)
        y_pred = np.zeros_like(x_grid)
        for i, xv in enumerate(x_grid):
            phase = (xv % period) / period
            idx = int(phase * (n_full - 1))
            y_pred[i] = full_wave[min(max(idx, 0), n_full - 1)]

        return y_pred

    def get_peak_template(self, temperature: float, freq_hz: float):
        """返回 peak-aligned 的归一化模板（用于 fitting_thread 的 _tile_theory_anchors）"""
        half_norm = self.predict_shape(temperature, freq_hz)
        half_norm = np.maximum.accumulate(np.clip(half_norm, 0, 1))
        half_norm[-1] = 1.0
        full_tpl = np.concatenate([half_norm, half_norm[-2::-1]])
        mid = len(full_tpl) // 2
        peak_tpl = np.concatenate([full_tpl[mid:], full_tpl[:mid]])
        return peak_tpl


# 条件 CNN 模型定义 (与 conditional_cnn.py 中的 CondCNN 一致)
class _CondCNN(nn.Module):
    def __init__(self, n=200):
        super().__init__()
        self.n = n
        self.cond_emb = nn.Sequential(nn.Linear(2,32), nn.ReLU(), nn.Linear(32,64), nn.ReLU())
        self.fg = nn.ModuleList([nn.Linear(64,16), nn.Linear(64,32), nn.Linear(64,64)])
        self.fb = nn.ModuleList([nn.Linear(64,16), nn.Linear(64,32), nn.Linear(64,64)])
        self.e1 = nn.Sequential(nn.Conv1d(2,16,9,padding=4), nn.BatchNorm1d(16), nn.ReLU(), nn.MaxPool1d(2))
        self.e2 = nn.Sequential(nn.Conv1d(16,32,7,padding=3), nn.BatchNorm1d(32), nn.ReLU(), nn.MaxPool1d(2))
        self.e3 = nn.Sequential(nn.Conv1d(32,64,5,padding=2), nn.BatchNorm1d(64), nn.ReLU(), nn.MaxPool1d(2))
        self.e4 = nn.Sequential(nn.Conv1d(64,64,3,padding=1), nn.BatchNorm1d(64), nn.ReLU())
        self.bc = nn.Sequential(nn.Linear(64, 64*25), nn.ReLU())
        self.d1 = nn.Sequential(nn.Upsample(scale_factor=2,mode='linear'),
                                nn.Conv1d(128,32,5,padding=2), nn.BatchNorm1d(32), nn.ReLU())
        self.d2 = nn.Sequential(nn.Upsample(scale_factor=2,mode='linear'),
                                nn.Conv1d(32,16,7,padding=3), nn.BatchNorm1d(16), nn.ReLU())
        self.d3 = nn.Sequential(nn.Upsample(scale_factor=2,mode='linear'),
                                nn.Conv1d(16,8,9,padding=4), nn.BatchNorm1d(8), nn.ReLU())
        self.out = nn.Sequential(nn.Conv1d(8,1,1), nn.Softplus())

    def forward(self, cond):
        B = cond.size(0)
        c = self.cond_emb(cond)
        pos = torch.linspace(0, np.pi, self.n, device=cond.device)
        pe = torch.stack([torch.sin(pos), torch.cos(pos)]).unsqueeze(0).expand(B,-1,-1)
        def film(x,i):
            g=self.fg[i](c).unsqueeze(-1)+1; b=self.fb[i](c).unsqueeze(-1); return x*g+b
        e1=self.e1[0](pe); e1=self.e1[1](film(e1,0)); e1=self.e1[2](e1); e1=self.e1[3](e1)
        e2=self.e2[0](e1); e2=self.e2[1](film(e2,1)); e2=self.e2[2](e2); e2=self.e2[3](e2)
        e3=self.e3[0](e2); e3=self.e3[1](film(e3,2)); e3=self.e3[2](e3); e3=self.e3[3](e3)
        e4=self.e4(e3)
        cs=self.bc(c).view(B,64,25); b=torch.cat([e4,cs],1)
        d1=self.d1(b); d2=self.d2(d1); d3=self.d3(d2)
        delta=self.out(d3).squeeze(1)
        hw=torch.cumsum(delta,dim=1); hw=hw/(hw[:,-1:]+1e-8)
        return hw


# ============================================================
# 简洁预测接口 — 只需频率+温度
# ============================================================
def predict_waveform(freq_hz: float, temperature: float, n_points: int = 500):
    """根据频率和温度预测一个完整周期的波形

    Args:
        freq_hz: 频率 (Hz), 如 2000
        temperature: 温度 (°C), 如 30
        n_points: 输出点数

    Returns:
        dict: {
            'x': 距离数组 (cm), 一个完整周期
            'y': 声压数组 (dB),
            'period': 周期 (cm),
            'peak': 波峰 (dB),
            'valley': 波谷 (dB),
        }
    """
    import os
    base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    model_path = os.path.join(base, 'config', 'conditional_cnn.pt')
    meta_path = os.path.join(base, 'config', 'conditional_cnn_meta.json')

    fitter = ConditionalCNNFitter()
    fitter.load(model_path, meta_path)

    # 物理周期
    speed_ms = 331.3 + 0.606 * temperature
    speed_cms = speed_ms * 100
    period = speed_cms / freq_hz if freq_hz > 0 else 8.9

    # 归一化半波
    half_norm = fitter.predict_shape(temperature, freq_hz)
    half_norm = np.maximum.accumulate(np.clip(half_norm, 0, 1))
    half_norm[-1] = 1.0

    # 从数据集查峰谷值（同温同频最近样本）
    import json
    ds_path = os.path.join(base, 'config', 'halfwave_dataset.json')
    peak, valley = 82.0, 55.0  # 默认
    if os.path.exists(ds_path):
        with open(ds_path) as f:
            ds = json.load(f)
        best = None
        for s in ds:
            d = abs(s['temp'] - temperature) + abs(s['freq'] - freq_hz) / 1000
            if best is None or d < best[0]:
                best = (d, s['peak'], s['valley'])
        if best:
            peak, valley = best[1], best[2]

    # 生成完整周期 x 和 y
    x = np.linspace(0, period, n_points)
    half_scaled = valley + half_norm * (peak - valley)
    full_wave = np.concatenate([half_scaled, half_scaled[-2::-1]])
    n_full = len(full_wave)
    y = np.array([full_wave[min(int((xi % period) / period * (n_full - 1)), n_full - 1)] for xi in x])

    return {'x': x, 'y': y, 'period': period, 'peak': peak, 'valley': valley}
