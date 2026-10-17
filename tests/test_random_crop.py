"""
随机裁剪测试：从数据中任意位置截取一小段，频率温度已知，预测全波形
模拟实际实验中从任意位置开始测量
"""
import os, sys, threading, re, numpy as np
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import importlib.util
spec = importlib.util.spec_from_file_location('ft', os.path.join(ROOT, 'core', 'fitting_thread.py'))
ft = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ft)
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
plt.rcParams['font.sans-serif'] = ['SimHei', 'Microsoft YaHei']
plt.rcParams['axes.unicode_minus'] = False
from scipy import signal

COLLECT = os.path.join(ROOT, 'collect')

TESTS = [
    ('4-80s-30t-2khz-20v.csv', 2.0, 30, '2.0kHz 30C'),
    ('12-60s-30t-2.5khz-20v.csv', 2.5, 30, '2.5kHz 30C'),
    ('6-128s-30t-1.5khz-20v.csv', 1.5, 30, '1.5kHz 30C'),
]
RATIOS = [0.25, 0.35, 0.50]
np.random.seed(42)  # 固定随机种子，可复现

fig, axes = plt.subplots(len(TESTS), len(RATIOS), figsize=(18, 12), facecolor='#1a1d23')

for row, (fn, freq, temp, label) in enumerate(TESTS):
    d = np.loadtxt(os.path.join(COLLECT, fn), delimiter=',', skiprows=1, encoding='utf-8')
    dist_raw, volt_raw = d[:,0], d[:,1]
    n_total = len(dist_raw)

    for col, ratio in enumerate(RATIOS):
        ax = axes[row, col]
        ax.set_facecolor('#1e2128')
        ax.tick_params(colors='#5a5f67', labelsize=7)

        seg_len = max(int(n_total * ratio), 10)
        # 随机起始位置（避开首尾 5%）
        margin = max(1, n_total // 20)
        start = np.random.randint(margin, n_total - seg_len - margin)
        end = start + seg_len

        dist_seg = dist_raw[start:end].tolist()
        volt_seg = volt_raw[start:end].tolist()

        fitter = ft.FittingThread()
        result = {}
        event = threading.Event()
        fitter.on_fit_complete = lambda r: (result.update({'r': r}), event.set())
        fitter.on_error = lambda e: (result.update({'e': e}), event.set())
        fitter.fit_data(dist_seg, volt_seg, frequency=freq*1000, temperature=temp)
        event.wait(30)

        if 'r' not in result:
            ax.set_title(f'{label} {ratio:.0%} pos={start} FAIL', color='#ff6b6b', fontsize=9)
            continue

        r = result['r']
        r2 = r.get('r_squared', 0)
        px = np.array(r.get('plot_x', []))
        py = np.array(r.get('plot_y', []))

        # 绘制全范围数据
        ax.scatter(dist_raw, volt_raw, c='#5a5f67', s=5, alpha=0.3, zorder=2, label='全部数据')
        # 高亮训练段
        ax.scatter(dist_seg, volt_seg, c='#4a9eff', s=12, alpha=0.8, zorder=5, label='测量段')
        # 拟合曲线
        ax.plot(px, py, color='#ff6b6b', lw=2, alpha=0.9, zorder=4, label='拟合+外推')
        # 训练段边界
        ax.axvline(x=dist_raw[start], color='#e8b44a', ls='--', lw=1, alpha=0.5, zorder=3)
        ax.axvline(x=dist_raw[end-1], color='#e8b44a', ls='--', lw=1, alpha=0.5, zorder=3)

        # 找全数据实际谷底
        all_valleys, _ = signal.find_peaks(-volt_raw, distance=5)
        all_vx = dist_raw[all_valleys]
        ax.scatter(all_vx, volt_raw[all_valleys], c='#4a9eff', s=40, marker='s', zorder=7,
                  edgecolors='white', linewidths=0.5, alpha=0.6)

        # 找拟合曲线谷底
        fit_valleys, _ = signal.find_peaks(-py, distance=5)
        fit_vx = px[fit_valleys]
        ax.scatter(fit_vx, py[fit_valleys], c='#5ac87a', s=50, marker='v', zorder=9,
                  edgecolors='white', linewidths=0.8)

        # 计算谷底匹配误差
        errors = []
        for fvx in fit_vx:
            if len(all_vx) > 0:
                nearest = all_vx[np.argmin(np.abs(all_vx - fvx))]
                err = abs(fvx - nearest) * 10  # cm -> mm
                if err < 20:  # 排除跨周期错配
                    errors.append(err)
        mean_err = np.mean(errors) if errors else float('nan')

        if r2 >= 0.90: c = '#5ac87a'
        elif r2 >= 0.75: c = '#a0c860'
        elif r2 >= 0.60: c = '#e8b44a'
        else: c = '#ff6b6b'

        ax.set_title(f'{label} | {ratio:.0%}({seg_len}点) | pos={start} | R2={r2:.3f} err={mean_err:.1f}mm',
                    color=c, fontsize=8, pad=3)
        ax.grid(True, alpha=0.08, color='#363b44')
        for s in ax.spines.values(): s.set_color('#2d323a')
        ax.set_xlabel('距离(cm)', color='#80868e', fontsize=7)
        if col == 0:
            ax.set_ylabel('声压(dB)', color='#80868e', fontsize=7)

axes[0, 0].legend(loc='lower right', fontsize=6, facecolor='#22262e', edgecolor='#2d323a', labelcolor='#a8adb5')

plt.suptitle('随机裁剪测试：从数据中任意位置截取一小段 → 拟合 → 外推全波形\n蓝方块=实际谷底  绿三角▼=拟合曲线谷底  蓝点=测量段  灰点=全数据',
             color='#e8b44a', fontsize=12, y=0.995)
plt.tight_layout(rect=[0, 0, 1, 0.97])
plt.savefig(os.path.join(ROOT, 'collect', 'random_crop_test.png'), dpi=150, bbox_inches='tight',
            facecolor='#1a1d23', edgecolor='none')
plt.close()
print("图表已保存到 collect/random_crop_test.png")
