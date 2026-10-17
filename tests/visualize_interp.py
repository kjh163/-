"""
插值效果可视化：展示 1.5~2.5kHz 全频率插值拟合效果
"""
import os, sys, threading, re, numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

plt.rcParams['font.sans-serif'] = ['SimHei', 'Microsoft YaHei']
plt.rcParams['axes.unicode_minus'] = False

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import importlib.util
spec = importlib.util.spec_from_file_location('ft', os.path.join(ROOT, 'core', 'fitting_thread.py'))
ft = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ft)

COLLECT = os.path.join(ROOT, 'collect')
SPLIT = 0.7

# 三个代表性数据文件
TEST_CASES = [
    ('7-60s-30t-1.5khz-20v.csv', 1.5, 30, '1.5kHz 30C 数据'),
    ('4-80s-30t-2khz-20v.csv', 2.0, 30, '2.0kHz 30C 数据'),
    ('12-60s-30t-2.5khz-20v.csv', 2.5, 30, '2.5kHz 30C 数据'),
]

# 每个文件测试这些插值频率
FREQS = [1.5, 1.7, 1.9, 2.1, 2.3, 2.5]

fig, axes = plt.subplots(3, 6, figsize=(22, 10), facecolor='#1a1d23')

for row, (fn, real_f, temp, label) in enumerate(TEST_CASES):
    d = np.loadtxt(os.path.join(COLLECT, fn), delimiter=',', skiprows=1, encoding='utf-8')
    dist_raw, volt_raw = d[:,0], d[:,1]
    n_train = max(int(len(dist_raw) * SPLIT), 10)

    for col, test_f in enumerate(FREQS):
        ax = axes[row, col]
        ax.set_facecolor('#1e2128')
        ax.tick_params(colors='#5a5f67', labelsize=6)
        ax.grid(True, alpha=0.1, color='#363b44')
        for s in ax.spines.values():
            s.set_color('#2d323a')

        fitter = ft.FittingThread()
        result = {}
        event = threading.Event()
        fitter.on_fit_complete = lambda r: (result.update({'r': r}), event.set())
        fitter.on_error = lambda e: (result.update({'e': e}), event.set())
        fitter.fit_data(dist_raw[:n_train].tolist(), volt_raw[:n_train].tolist(),
                        frequency=test_f*1000, temperature=temp)
        event.wait(30)

        if 'r' not in result:
            ax.set_title(f'{test_f}kHz FAIL', color='#ff6b6b', fontsize=8)
            continue

        r = result['r']
        r2 = r.get('r_squared', 0)
        px = np.array(r.get('plot_x', []))
        py = np.array(r.get('plot_y', []))

        # 训练数据
        ax.scatter(dist_raw[:n_train], volt_raw[:n_train], c='#4a9eff', s=4, alpha=0.5)
        # 测试数据
        ax.scatter(dist_raw[n_train:], volt_raw[n_train:], c='#5a5f67', s=3, alpha=0.3)
        # 拟合曲线
        ax.plot(px, py, color='#ff6b6b', lw=1.5, alpha=0.9)

        # 分界线
        ax.axvline(x=dist_raw[n_train-1], color='#e8b44a', ls='--', lw=0.5, alpha=0.4)

        # R2 颜色编码
        if r2 >= 0.90:
            c = '#5ac87a'
        elif r2 >= 0.80:
            c = '#a0c860'
        elif r2 >= 0.70:
            c = '#e8b44a'
        else:
            c = '#ff6b6b'

        same_freq = abs(test_f - real_f) < 0.05
        marker = '★' if same_freq else ''
        ax.set_title(f'{test_f}kHz{marker} R2={r2:.3f}', color=c, fontsize=8, pad=2)
        ax.set_xlabel('')
        ax.set_ylabel('')

        # 隐藏大部分轴标签，只保留边上的
        if col > 0:
            ax.set_yticklabels([])
        if row < 2:
            ax.set_xticklabels([])

    # 行标签
    axes[row, 0].set_ylabel(label, color='#c0c5ce', fontsize=9)

# 底部频率轴标签
for col, f in enumerate(FREQS):
    axes[2, col].set_xlabel(f'{f}kHz', color='#80868e', fontsize=7)

# === 右侧汇总面板 ===
# 在右侧添加文字汇总
for row in range(3):
    ax = axes[row, -1]
    # 在子图右上角添加汇总
    pass

plt.suptitle('频率插值效果：1.5~2.5kHz 全频段拟合验证\n★ = 真实频率   颜色: 绿>0.9  黄绿>0.8  黄>0.7  红<0.7',
             color='#e8b44a', fontsize=11, y=0.99)
plt.tight_layout(rect=[0, 0, 1, 0.96])
plt.savefig(os.path.join(ROOT, 'collect', 'interpolation_test.png'), dpi=150, bbox_inches='tight',
            facecolor='#1a1d23', edgecolor='none')
plt.close()
print("图表已保存到 collect/interpolation_test.png")
