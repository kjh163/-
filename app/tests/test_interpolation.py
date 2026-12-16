"""测试频率/温度插值效果"""
import os, sys, threading, numpy as np
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import importlib.util
spec = importlib.util.spec_from_file_location('ft', os.path.join(ROOT, 'core', 'fitting_thread.py'))
ft = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ft)

COLLECT = os.path.join(ROOT, 'collect')
tests = [
    ('4-80s-30t-2khz-20v.csv',    2.0, 2.2, 30, 30, '2.0kHz数据 -> 2.2kHz模板'),
    ('12-60s-30t-2.5khz-20v.csv',  2.5, 2.3, 30, 30, '2.5kHz数据 -> 2.3kHz模板'),
    ('6-128s-30t-1.5khz-20v.csv',  1.5, 1.7, 30, 30, '1.5kHz数据 -> 1.7kHz模板'),
    ('4-80s-30t-2khz-20v.csv',     2.0, 2.0, 30, 38, '2.0kHz 30C  -> 38C温度'),
    ('6-128s-30t-1.5khz-20v.csv',  1.5, 1.5, 30, 37, '1.5kHz 30C  -> 37C温度'),
    ('29-60s-40t-2.5khz-20v.csv',  2.5, 2.7, 40, 42, '2.5kHz 40C -> 2.7kHz 42C'),
]

for fn, real_f, test_f, real_t, test_t, label in tests:
    d = np.loadtxt(os.path.join(COLLECT, fn), delimiter=',', skiprows=1, encoding='utf-8')
    dist, volt = d[:,0], d[:,1]
    n_train = max(int(len(dist) * 0.7), 10)

    fitter = ft.FittingThread()
    result = {}
    event = threading.Event()
    fitter.on_fit_complete = lambda r: (result.update({'r': r}), event.set())
    fitter.on_error = lambda e: (result.update({'e': e}), event.set())
    fitter.fit_data(dist[:n_train].tolist(), volt[:n_train].tolist(),
                    frequency=test_f * 1000, temperature=test_t)
    event.wait(30)

    if 'r' in result:
        r = result['r']
        r2 = r.get('r_squared', 0)
        src = r.get('source', '?')
        print(f"[OK] {label}: R2={r2:.4f}, {src}")
    else:
        print(f"[FAIL] {label}")
