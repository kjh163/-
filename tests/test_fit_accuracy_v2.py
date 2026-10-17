"""
拟合精度测试 v2：用部分数据拟合出周期，用周期预测测试集中最低点位置
只读操作，不修改任何已有数据
"""
import os, sys, re, json
import numpy as np
from scipy import signal as scipy_signal

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import importlib.util
spec = importlib.util.spec_from_file_location("fitting_thread", os.path.join(ROOT, "core", "fitting_thread.py"))
fitting_thread = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fitting_thread)
FittingThread = fitting_thread.FittingThread
import threading

COLLECT_DIR = os.path.join(ROOT, 'collect')

def parse_filename(fn):
    m = re.match(r'\d+-(\d+)s-(\d+)t-([\d.]+)khz-(\d+)v', fn)
    if not m: return None
    return {'temp': int(m.group(2)), 'freq_khz': float(m.group(3)), 'freq_hz': float(m.group(3))*1000}

def test_file(filepath, info, split_ratio=0.7):
    try:
        d = np.loadtxt(filepath, delimiter=',', skiprows=1, encoding='utf-8')
        if d.ndim != 2 or d.shape[0] < 20: return None
        dist_raw, volt_raw = d[:,0], d[:,1]
    except:
        return None

    n = len(dist_raw)
    n_train = max(int(n * split_ratio), 10)

    dist_train = dist_raw[:n_train].tolist()
    volt_train = volt_raw[:n_train].tolist()
    dist_test = dist_raw[n_train:]
    volt_test = volt_raw[n_train:]

    # 运行拟合
    fitter = FittingThread()
    result_holder = {}
    event = threading.Event()
    def on_complete(res):
        result_holder['result'] = res
        event.set()
    def on_error(err):
        result_holder['error'] = err
        event.set()
    fitter.on_fit_complete = on_complete
    fitter.on_error = on_error
    fitter.fit_data(dist_train, volt_train, frequency=info['freq_hz'], temperature=info['temp'])
    event.wait(timeout=30)

    if 'error' in result_holder: return None
    res = result_holder.get('result', {})
    if not res: return None

    # 训练数据中拟合曲线的谷底
    plot_x = np.array(res.get('plot_x', []))
    plot_y = np.array(res.get('plot_y', []))
    if len(plot_x) < 5: return None

    # 在训练段找谷底
    train_mask = plot_x <= dist_raw[n_train-1]
    if np.sum(train_mask) < 3: return None
    valley_idx, _ = scipy_signal.find_peaks(-plot_y[train_mask], distance=5)
    if len(valley_idx) < 1: return None
    valley_positions = plot_x[train_mask][valley_idx]

    # 计算周期 = 谷底间距中位数 × 2
    if len(valley_positions) >= 2:
        v_dists = np.diff(valley_positions)
        period = float(np.median(v_dists)) * 2.0
    else:
        period = res.get('wavelength', res.get('fundamental_period', 0) * 2)
        if not period: return None

    if period <= 0: return None

    # 用最后一个谷底 + period/2 预测测试段中的谷底位置
    last_valley = valley_positions[-1]
    n_periods = int((dist_test[-1] - last_valley) / (period/2)) + 1

    # 在测试段找实际谷底
    test_valley_idx, _ = scipy_signal.find_peaks(-volt_test, distance=max(3, len(volt_test)//10))
    test_valley_dists = dist_test[test_valley_idx] if len(test_valley_idx) > 0 else np.array([])

    # 对每个预测谷底，找到最近的实际谷底，计算误差
    pred_errors = []
    for k in range(1, n_periods + 1):
        pred_v = last_valley + k * period / 2.0
        if pred_v > dist_test[-1] + period/4 or pred_v < dist_test[0] - period/4:
            continue
        if len(test_valley_dists) > 0:
            nearest_idx = np.argmin(np.abs(test_valley_dists - pred_v))
            nearest_dist = test_valley_dists[nearest_idx]
            err_mm = abs(pred_v - nearest_dist) * 10
            if err_mm < period * 5:  # 排除明显跨周期的错误匹配
                pred_errors.append(err_mm)

    r2 = res.get('r_squared', 0)

    return {
        'file': os.path.basename(filepath),
        'freq_khz': info['freq_khz'],
        'temp': info['temp'],
        'n_total': n, 'n_train': n_train, 'n_test': n - n_train,
        'period_cm': period,
        'period/2_cm': period/2,
        'r2': r2,
        'source': res.get('source', '?'),
        'n_test_valleys': len(test_valley_dists),
        'n_pred_errors': len(pred_errors),
        'mean_error_mm': float(np.mean(pred_errors)) if pred_errors else None,
        'max_error_mm': float(np.max(pred_errors)) if pred_errors else None,
    }


def main():
    files = sorted(os.listdir(COLLECT_DIR))
    csv_files = [f for f in files if f.endswith('.csv') and '\u9891\u7387\u8fc7\u4f4e' not in f]

    print(f"Testing {len(csv_files)} files...")
    print(f"{'File':<32} {'f':>5} {'T':>3} {'n':>4} {'Period':>7} {'R2':>7} {'TestV':>5} {'PredOK':>6} {'MeanErr':>7} {'MaxErr':>7}")
    print("-" * 100)

    results = []
    for fn in csv_files:
        info = parse_filename(fn)
        if not info: continue
        r = test_file(os.path.join(COLLECT_DIR, fn), info)
        if r is None: continue
        results.append(r)

        me = f"{r['mean_error_mm']:.1f}" if r['mean_error_mm'] else "-"
        mx = f"{r['max_error_mm']:.1f}" if r['max_error_mm'] else "-"
        print(f"{r['file']:<32} {r['freq_khz']:>4.1f} {r['temp']:>3} {r['n_total']:>4} "
              f"{r['period_cm']:>6.2f} {r['r2']:>6.3f} {r['n_test_valleys']:>5} "
              f"{r['n_pred_errors']:>6} {me:>7} {mx:>7}")

    print("-" * 100)

    # Summary
    valid = [r for r in results if r['mean_error_mm'] is not None]
    if valid:
        errors = [r['mean_error_mm'] for r in valid]
        print(f"\nSummary: {len(valid)} files with valid predictions")
        print(f"  Mean error:     {np.mean(errors):.1f} mm")
        print(f"  Median error:   {np.median(errors):.1f} mm")
        print(f"  Max error:      {np.max(errors):.1f} mm")
        print(f"  Error <5mm:     {sum(1 for e in errors if e<5)}/{len(valid)} ({100*sum(1 for e in errors if e<5)/len(valid):.0f}%)")
        print(f"  Error <10mm:    {sum(1 for e in errors if e<10)}/{len(valid)} ({100*sum(1 for e in errors if e<10)/len(valid):.0f}%)")

    # By frequency
    print("\nBy frequency:")
    for fk in sorted(set(r['freq_khz'] for r in results)):
        fr = [r for r in results if r['freq_khz'] == fk]
        fr_valid = [r for r in fr if r['mean_error_mm'] is not None]
        print(f"  {fk:.1f} kHz: {len(fr)} files, {len(fr_valid)} valid, "
              f"avg R2={np.mean([r['r2'] for r in fr]):.3f}"
              + (f", avg err={np.mean([r['mean_error_mm'] for r in fr_valid]):.1f}mm" if fr_valid else ""))

    with open(os.path.join(ROOT, 'test_data', 'fit_accuracy_v2.json'), 'w', encoding='utf-8') as f:
        json.dump(results, f, ensure_ascii=False, indent=2)
    print(f"\nResults saved to test_data/fit_accuracy_v2.json")

if __name__ == '__main__':
    main()
