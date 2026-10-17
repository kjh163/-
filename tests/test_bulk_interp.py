"""批量测试 1.5-2.5kHz 全频率插值效果"""
import os, sys, threading, numpy as np
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import importlib.util
spec = importlib.util.spec_from_file_location('ft', os.path.join(ROOT, 'core', 'fitting_thread.py'))
ft = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ft)

COLLECT = os.path.join(ROOT, 'collect')

# 用 1.5, 2.0, 2.5 kHz 三个真实数据文件，测试插值到 1.5~2.5 的全部频率
test_files = [
    ('7-60s-30t-1.5khz-20v.csv', 1.5, 30),
    ('4-80s-30t-2khz-20v.csv', 2.0, 30),
    ('12-60s-30t-2.5khz-20v.csv', 2.5, 30),
]

# 1.5~2.5 每隔 0.1 kHz
test_freqs = [round(1.5 + i*0.1, 1) for i in range(11)]

print(f"{'实际数据':<30} {'插值到':>8} {'R2':>8} {'来源'}")
print("-" * 65)

all_r2 = []
for fn, real_f, temp in test_files:
    d = np.loadtxt(os.path.join(COLLECT, fn), delimiter=',', skiprows=1, encoding='utf-8')
    dist, volt = d[:,0], d[:,1]
    n_train = max(int(len(dist) * 0.7), 10)

    for test_f in test_freqs:
        fitter = ft.FittingThread()
        result = {}
        event = threading.Event()
        fitter.on_fit_complete = lambda r: (result.update({'r': r}), event.set())
        fitter.on_error = lambda e: (result.update({'e': e}), event.set())
        fitter.fit_data(dist[:n_train].tolist(), volt[:n_train].tolist(),
                        frequency=test_f * 1000, temperature=temp)
        event.wait(30)

        if 'r' in result:
            r = result['r']
            r2 = r.get('r_squared', 0)
            src = r.get('source', '?')
            print(f"{fn:<30} {test_f:>6.1f}kHz {r2:>8.4f} {src}")
            all_r2.append(r2)
        else:
            print(f"{fn:<30} {test_f:>6.1f}kHz    FAIL")

print("-" * 65)
print(f"全部 {len(all_r2)} 次测试: 平均 R2={np.mean(all_r2):.4f}, 最低={np.min(all_r2):.4f}, 最高={np.max(all_r2):.4f}")
print(f"R2>0.8: {sum(1 for r in all_r2 if r>0.8)}/{len(all_r2)} ({100*sum(1 for r in all_r2 if r>0.8)/len(all_r2):.0f}%)")
