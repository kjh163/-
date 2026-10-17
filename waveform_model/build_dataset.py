"""
解析 collect/ 下所有 CSV，构建 (temp, freq) → halfwave 数据集
文件命名: 序号-速度-温度-频率-幅度.csv
例: 2-60s-30t-2khz-20v.csv → speed=60, temp=30, freq=2000, amp=20
"""
import os, re, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import numpy as np
from waveform_model.data_pipeline import fold_halfwaves

collect_dir = os.path.join(ROOT, 'collect')
pattern = re.compile(
    r'(\d+)-(\d+)s?-(\d+)t?-(\d+\.?\d*)khz-(\d+)v\.csv', re.IGNORECASE)

dataset = []
errors = []

for fname in sorted(os.listdir(collect_dir)):
    if not fname.endswith('.csv'):
        continue
    m = pattern.match(fname)
    if not m:
        print(f"SKIP (no match): {fname}")
        continue

    idx = int(m.group(1))
    speed = float(m.group(2))
    temp = float(m.group(3))
    freq = float(m.group(4)) * 1000  # kHz → Hz
    amp = float(m.group(5))

    filepath = os.path.join(collect_dir, fname)
    try:
        data = np.loadtxt(filepath, delimiter=',', skiprows=1, encoding='utf-8-sig')
        dist = data[:, 0]
        spl = data[:, 1]

        # 折叠半波 — 提取 trough→peak 形状
        phase, y_interp, y_smooth = fold_halfwaves(dist, spl, n_grid=200, smooth_sigma=1.0)

        # 确保端点有效
        valley = float(y_smooth[0])
        peak = float(y_smooth[-1])

        dataset.append({
            'filename': fname,
            'index': idx,
            'speed': speed,
            'temp': temp,
            'freq': freq,
            'amp': amp,
            'halfwave': y_smooth.astype(np.float32),  # (200,) raw SPL values
            'valley': valley,
            'peak': peak,
            'amplitude': peak - valley,
            'n_raw': len(dist),
            'period_cm': None,  # 稍后计算
        })
        print(f"OK: {fname} | T={temp}C f={freq}Hz | valley={valley:.1f} peak={peak:.1f} ampl={peak-valley:.1f}")

    except Exception as e:
        errors.append((fname, str(e)))
        print(f"ERR: {fname} | {e}")

print(f"\n=== 总计: {len(dataset)} 成功, {len(errors)} 失败 ===")

if errors:
    print("失败列表:")
    for fn, err in errors:
        print(f"  {fn}: {err}")

# ========== 计算每个样本的理论周期 ==========
SOUND_SPEED_BASE = 331.3   # m/s at 0°C
SOUND_SPEED_COEFF = 0.606  # m/s/°C

for s in dataset:
    speed_ms = SOUND_SPEED_BASE + SOUND_SPEED_COEFF * s['temp']
    speed_cms = speed_ms * 100
    period_cm = speed_cms / s['freq'] if s['freq'] > 0 else 0
    s['period_cm'] = period_cm
    s['speed_cms'] = speed_cms

# ========== 统计 ==========
temps = sorted(set(s['temp'] for s in dataset))
freqs = sorted(set(s['freq'] for s in dataset))
print(f"\n温度: {temps}")
print(f"频率: {[f/1000 for f in freqs]} kHz")
print(f"幅度: 全部 20Vpp")

# 各温度下的平均 peak/valley
for t in temps:
    subs = [s for s in dataset if s['temp'] == t]
    avg_v = np.mean([s['valley'] for s in subs])
    avg_p = np.mean([s['peak'] for s in subs])
    print(f"  T={t}°C: valley={avg_v:.1f} peak={avg_p:.1f} ampl={avg_p-avg_v:.1f} (n={len(subs)})")

# ========== 保存数据集 ==========
import json
save_data = []
for s in dataset:
    save_data.append({
        'temp': s['temp'],
        'freq': s['freq'],
        'halfwave': s['halfwave'].tolist(),
        'valley': s['valley'],
        'peak': s['peak'],
        'period_cm': s['period_cm'],
        'speed_cms': s['speed_cms'],
    })

with open(os.path.join(ROOT, 'config', 'halfwave_dataset.json'), 'w') as f:
    json.dump(save_data, f)
print(f"\n数据集已保存: config/halfwave_dataset.json ({len(save_data)} 样本)")
