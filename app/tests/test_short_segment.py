"""
短数据段预测测试：频率和温度已知，只用一小段数据拟合，预测后续波形
模拟实际实验中只测一小段就预测最低点位置的场景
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

COLLECT = os.path.join(ROOT, 'collect')

# 测试场景：用不同的测量比例（30%, 40%, 50%）和不同频率
TESTS = [
    ('4-80s-30t-2khz-20v.csv', 2.0, 30, '2.0kHz 30C'),
    ('6-128s-30t-1.5khz-20v.csv', 1.5, 30, '1.5kHz 30C'),
    ('12-60s-30t-2.5khz-20v.csv', 2.5, 30, '2.5kHz 30C'),
]
RATIOS = [0.3, 0.4, 0.5]  # 只用 30%/40%/50% 的数据

fig, axes = plt.subplots(len(TESTS), len(RATIOS), figsize=(18, 12), facecolor='#1a1d23')

for row, (fn, freq, temp, label) in enumerate(TESTS):
    d = np.loadtxt(os.path.join(COLLECT, fn), delimiter=',', skiprows=1, encoding='utf-8')
    dist_raw, volt_raw = d[:,0], d[:,1]

    for col, ratio in enumerate(RATIOS):
        ax = axes[row, col]
        ax.set_facecolor('#1e2128')
        ax.tick_params(colors='#5a5f67', labelsize=7)

        n_train = max(int(len(dist_raw) * ratio), 8)
        if n_train < 8:
            continue

        dist_train = dist_raw[:n_train].tolist()
        volt_train = volt_raw[:n_train].tolist()

        fitter = ft.FittingThread()
        result = {}
        event = threading.Event()
        fitter.on_fit_complete = lambda r: (result.update({'r': r}), event.set())
        fitter.on_error = lambda e: (result.update({'e': e}), event.set())
        fitter.fit_data(dist_train, volt_train, frequency=freq*1000, temperature=temp)
        event.wait(30)

        if 'r' not in result:
            ax.set_title(f'{label} {ratio:.0%} FAIL', color='#ff6b6b', fontsize=9)
            continue

        r = result['r']
        r2 = r.get('r_squared', 0)
        px_full = np.array(r.get('plot_x', []))
        py_full = np.array(r.get('plot_y', []))

        # 分三区绘制
        split_x = dist_raw[n_train-1]

        # 蓝色：训练段实际数据
        ax.scatter(dist_raw[:n_train], volt_raw[:n_train], c='#4a9eff', s=10, alpha=0.7, zorder=5, label='训练段')

        # 灰色：未测段实际数据
        ax.scatter(dist_raw[n_train:], volt_raw[n_train:], c='#5a5f67', s=6, alpha=0.35, zorder=3, label='未测段')

        # 红色实线：训练段拟合
        train_mask = px_full <= split_x
        ax.plot(px_full[train_mask], py_full[train_mask], color='#ff6b6b', lw=2.5, alpha=0.95, zorder=4)

        # 红色虚线：外推预测段
        pred_mask = px_full > split_x
        ax.plot(px_full[pred_mask], py_full[pred_mask], color='#ff6b6b', lw=2, ls='--', alpha=0.7, zorder=4, label='外推预测')

        # 分界线
        ax.axvline(x=split_x, color='#e8b44a', ls='-', lw=1.5, alpha=0.6, zorder=6)

        # 找预测谷底 vs 实际谷底
        from scipy import signal
        # 训练段拟合曲线中的最低点
        train_curve_y = py_full[train_mask]
        train_curve_x = px_full[train_mask]
        valleys, _ = signal.find_peaks(-train_curve_y, distance=5)
        if len(valleys) >= 1:
            last_vx = train_curve_x[valleys[-1]]
            # 计算周期
            if len(valleys) >= 2:
                periods = np.diff(train_curve_x[valleys]) * 2
                period = float(np.median(periods))
            else:
                period = r.get('fundamental_period', 0) * 2

            if period > 0:
                # 预测后续谷底
                n_pred = int((dist_raw[-1] - last_vx) / (period/2)) + 1
                pred_vx = [last_vx + k * period/2 for k in range(1, n_pred+1)]
                pred_vx = [x for x in pred_vx if x <= dist_raw[-1] + period/4]
                pred_vy = [float(np.interp(x, px_full, py_full)) for x in pred_vx]
                ax.scatter(pred_vx, pred_vy, c='#5ac87a', s=80, marker='v', zorder=10,
                          edgecolors='white', linewidths=1)

                # 未测段实际谷底
                test_volt = volt_raw[n_train:]
                test_dist = dist_raw[n_train:]
                if len(test_volt) > 3:
                    tv, _ = signal.find_peaks(-test_volt, distance=5)
                    if len(tv) > 0:
                        ax.scatter(test_dist[tv], test_volt[tv], c='#4a9eff', s=50, marker='s', zorder=8,
                                  edgecolors='white', linewidths=0.5)

                # 计算误差
                if len(pred_vx) > 0 and len(test_dist[tv]) > 0 if len(tv)>0 else False:
                    pass

        # 颜色编码
        if r2 >= 0.90: c = '#5ac87a'
        elif r2 >= 0.75: c = '#a0c860'
        elif r2 >= 0.60: c = '#e8b44a'
        else: c = '#ff6b6b'

        n_data = n_train
        ax.set_title(f'{label} | 仅用{ratio:.0%}({n_data}点) | R2={r2:.3f}',
                    color=c, fontsize=9, pad=4)
        ax.grid(True, alpha=0.1, color='#363b44')
        for s in ax.spines.values(): s.set_color('#2d323a')
        ax.set_xlabel('距离(cm)', color='#80868e', fontsize=7)
        if col == 0:
            ax.set_ylabel('声压(dB)', color='#80868e', fontsize=7)

# 图例
axes[0, 0].legend(loc='upper right', fontsize=6, facecolor='#22262e', edgecolor='#2d323a', labelcolor='#a8adb5')

plt.suptitle('短数据段预测测试：仅用部分数据拟合 → 外推预测后续波形\n实线=训练段拟合  虚线=外推预测  ▼绿三角=预测谷底  ■蓝方块=实际谷底',
             color='#e8b44a', fontsize=12, y=0.995)
plt.tight_layout(rect=[0, 0, 1, 0.97])
plt.savefig(os.path.join(ROOT, 'collect', 'short_segment_test.png'), dpi=150, bbox_inches='tight',
            facecolor='#1a1d23', edgecolor='none')
plt.close()
print("图表已保存到 collect/short_segment_test.png")
