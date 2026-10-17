"""
拟合精度测试：从已有CSV截取部分数据，测试最低点预测准确性
只读操作，不修改任何已有数据
"""
import os, sys, re, json
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

# 直接导入 fitting_thread 避免触发 main_window 的导入链
import importlib.util
spec = importlib.util.spec_from_file_location("fitting_thread", os.path.join(ROOT, "core", "fitting_thread.py"))
fitting_thread = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fitting_thread)
FittingThread = fitting_thread.FittingThread
import threading

COLLECT_DIR = os.path.join(ROOT, 'collect')
RESULTS = []

def parse_filename(fn):
    """解析文件名: {id}-{dist}s-{temp}t-{freq}khz-{voltage}v.csv"""
    m = re.match(r'\d+-(\d+)s-(\d+)t-([\d.]+)khz-(\d+)v', fn)
    if not m:
        return None
    return {
        'dist_mm': int(m.group(1)),
        'temp': int(m.group(2)),
        'freq_khz': float(m.group(3)),
        'freq_hz': float(m.group(3)) * 1000,
        'voltage': int(m.group(4)),
    }

def test_single_file(filepath, info, split_ratio=0.7):
    """对单个文件测试拟合精度
    split_ratio: 用于拟合的数据比例（前split_ratio用于训练）
    """
    try:
        d = np.loadtxt(filepath, delimiter=',', skiprows=1, encoding='utf-8')
        if d.ndim != 2 or d.shape[0] < 20:
            return None
        dist_raw, volt_raw = d[:, 0], d[:, 1]
    except Exception as e:
        return {'error': str(e), 'file': os.path.basename(filepath)}

    n = len(dist_raw)
    n_train = max(int(n * split_ratio), 10)

    # 截取前 n_train 个点用于拟合
    dist_train = dist_raw[:n_train].tolist()
    volt_train = volt_raw[:n_train].tolist()
    # 剩余数据用于验证
    dist_test = dist_raw[n_train:]
    volt_test = volt_raw[n_train:]

    freq_hz = info['freq_hz']
    temp = info['temp']

    # 从全部数据中找实际最低点(作为参考)
    actual_min_idx = np.argmin(volt_raw)
    actual_min_dist = float(dist_raw[actual_min_idx])
    actual_min_volt = float(volt_raw[actual_min_idx])

    # 运行拟合
    fitter = FittingThread()
    result_holder = {}
    error_holder = {}
    event = threading.Event()

    def on_complete(res):
        result_holder['result'] = res
        event.set()

    def on_error(err):
        error_holder['error'] = err
        event.set()

    fitter.on_fit_complete = on_complete
    fitter.on_error = on_error
    fitter.fit_data(dist_train, volt_train, frequency=freq_hz, temperature=temp)
    event.wait(timeout=30)

    if 'error' in error_holder:
        return {'error': error_holder['error'], 'file': os.path.basename(filepath)}

    if 'result' not in result_holder:
        return {'error': 'no result', 'file': os.path.basename(filepath)}

    res = result_holder['result']

    # 从拟合曲线中找最低点
    plot_x = np.array(res.get('plot_x', []))
    plot_y = np.array(res.get('plot_y', []))
    if len(plot_x) < 2:
        return {'error': 'no plot data', 'file': os.path.basename(filepath)}

    pred_min_idx = np.argmin(plot_y)
    pred_min_dist = float(plot_x[pred_min_idx])
    pred_min_volt = float(plot_y[pred_min_idx])

    # 找到拟合曲线在测试范围内的所有谷底
    from scipy import signal
    valley_idx, _ = signal.find_peaks(-plot_y, distance=max(3, len(plot_y)//20))
    valley_dists = plot_x[valley_idx] if len(valley_idx) > 0 else np.array([])

    # 在测试数据范围内找验证最低点
    if len(volt_test) > 0:
        test_min_idx = np.argmin(volt_test)
        test_min_dist = float(dist_test[test_min_idx])
        test_min_volt = float(volt_test[test_min_idx])
    else:
        test_min_dist = None
        test_min_volt = None

    # 计算错误: 预测最低点 vs 实际最低点(全数据)
    dist_error_mm = (pred_min_dist - actual_min_dist) * 10  # cm -> mm

    return {
        'file': os.path.basename(filepath),
        'freq_khz': info['freq_khz'],
        'temp': temp,
        'n_total': n,
        'n_train': n_train,
        'n_test': n - n_train,
        'actual_min_dist_cm': actual_min_dist,
        'actual_min_volt': actual_min_volt,
        'pred_min_dist_cm': pred_min_dist,
        'pred_min_volt': pred_min_volt,
        'dist_error_mm': dist_error_mm,
        'r_squared': res.get('r_squared', 0),
        'source': res.get('source', '?'),
        'valley_count': len(valley_idx),
        'test_min_dist_cm': test_min_dist,
        'test_min_volt': test_min_volt,
    }


def main():
    files = sorted(os.listdir(COLLECT_DIR))
    csv_files = [f for f in files if f.endswith('.csv') and '频率过低' not in f]

    print(f"测试 {len(csv_files)} 个CSV文件...")
    print("=" * 100)
    print(f"{'文件':<35} {'f':>5} {'T':>3} {'n':>4} {'实际最低(cm)':>12} {'预测最低(cm)':>12} {'误差(mm)':>8} {'R2':>7} {'来源':<20}")
    print("-" * 100)

    errors = []
    for fn in csv_files:
        info = parse_filename(fn)
        if not info:
            continue
        filepath = os.path.join(COLLECT_DIR, fn)
        r = test_single_file(filepath, info, split_ratio=0.7)

        if r is None:
            continue
        if 'error' in r:
            print(f"{fn:<35} ERROR: {r['error']}")
            continue

        RESULTS.append(r)
        errors.append(abs(r['dist_error_mm']))

        print(f"{r['file']:<35} {r['freq_khz']:>4.1f} {r['temp']:>3} {r['n_total']:>4} "
              f"{r['actual_min_dist_cm']:>11.4f} {r['pred_min_dist_cm']:>11.4f} "
              f"{r['dist_error_mm']:>7.1f} {r['r_squared']:>6.3f} {r['source']:<20}")

    print("-" * 100)

    # 汇总统计
    if errors:
        print(f"\n汇总: {len(errors)} 个文件")
        print(f"  平均绝对误差: {np.mean(errors):.2f} mm")
        print(f"  中位误差:     {np.median(errors):.2f} mm")
        print(f"  最大误差:     {np.max(errors):.2f} mm")
        print(f"  误差<5mm:     {sum(1 for e in errors if e < 5)}/{len(errors)} ({100*sum(1 for e in errors if e < 5)/len(errors):.0f}%)")
        print(f"  误差<10mm:    {sum(1 for e in errors if e < 10)}/{len(errors)} ({100*sum(1 for e in errors if e < 10)/len(errors):.0f}%)")

    # 按频率汇总
    print("\n按频率汇总:")
    for fk in sorted(set(r['freq_khz'] for r in RESULTS)):
        freq_results = [r for r in RESULTS if r['freq_khz'] == fk]
        freq_errors = [abs(r['dist_error_mm']) for r in freq_results]
        avg_r2 = np.mean([r['r_squared'] for r in freq_results])
        print(f"  {fk:.1f} kHz: {len(freq_results)}个, 平均误差={np.mean(freq_errors):.1f}mm, 平均R2={avg_r2:.3f}")

    # 保存结果
    with open(os.path.join(ROOT, 'test_data', 'fit_accuracy_results.json'), 'w', encoding='utf-8') as f:
        json.dump(RESULTS, f, ensure_ascii=False, indent=2)
    print(f"\n结果已保存到 test_data/fit_accuracy_results.json")


if __name__ == '__main__':
    main()
