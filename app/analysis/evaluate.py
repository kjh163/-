"""用 collect 中的真实 CSV 评估原算法与新算法。按文件评估，不把同一波形拆进训练/测试。"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path

from core.measurements import detect_extrema, make_group, read_waveform

from .pipeline import analyze_waveform

ROOT = Path(__file__).resolve().parents[1]
COLLECT = ROOT / "collect"
OUT = ROOT / "test_data" / "analysis_eval.json"


def _meta(name):
    freq = re.search(r"([\d.]+)khz", name)
    temp = re.search(r"(\d+)t", name)
    return (
        float(freq.group(1)) if freq else None,
        float(temp.group(1)) if temp else None,
    )


def evaluate(collect_dir=COLLECT):
    rows = []
    t0 = time.perf_counter()
    for path in sorted(Path(collect_dir).glob("*.csv")):
        freq, temp = _meta(path.name)
        d, p, _ = read_waveform(path)
        lows, highs = detect_extrema(d, p)
        old = None
        if freq and len(lows) >= 4:
            pts = [cm * 10 + 60 for cm, _ in lows[:4]]
            old = make_group(temp or 30, freq, pts, [None] * 4)
        t1 = time.perf_counter()
        new = analyze_waveform(d, p, freq_hz=(freq or 0) * 1000, temp_c=temp, origin_mm=60)
        dt = time.perf_counter() - t1
        cons = new.get("consensus") or {}
        su = new.get("speed_uncertainty") or {}
        rows.append({
            "file": path.name,
            "freq_khz": freq,
            "temp_c": temp,
            "n": len(d),
            "old_n_min": len(lows),
            "old_v": None if not old else old["v_exp"],
            "old_err_pct": None if not old else old["error"],
            "new_n_min": len(new["valleys"]),
            "new_v": new.get("v_meas_mps"),
            "new_u": su.get("u_mps"),
            "new_U95": su.get("U95_mps"),
            "new_rel_theory": None if new.get("rel_vs_theory") is None else round(new["rel_vs_theory"] * 100, 2),
            "spread": cons.get("relative_spread"),
            "quality": (new.get("quality") or {}).get("score"),
            "grade": (new.get("quality") or {}).get("grade"),
            "primary": new.get("primary_method"),
            "elapsed_ms": round(dt * 1000, 2),
        })
    elapsed = time.perf_counter() - t0
    usable_old = [r for r in rows if r["old_v"] is not None]
    usable_new = [r for r in rows if r["new_v"] is not None]
    summary = {
        "files": len(rows),
        "old_success": len(usable_old),
        "new_success": len(usable_new),
        "old_mean_abs_theory_pct": _mean([r["old_err_pct"] for r in usable_old]),
        "new_mean_abs_theory_pct": _mean([r["new_rel_theory"] for r in usable_new]),
        "new_mean_spread": _mean([r["spread"] for r in usable_new if r["spread"] is not None]),
        "new_mean_quality": _mean([r["quality"] for r in usable_new]),
        "elapsed_s": round(elapsed, 3),
        "note": "相对理论声速的偏差只作诊断，不作为把结果修正到理论值的目标。",
        "rows": rows,
    }
    return summary


def _mean(values):
    values = [v for v in values if v is not None]
    return None if not values else round(sum(values) / len(values), 3)


def main():
    summary = evaluate()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in summary.items() if k != "rows"}, ensure_ascii=False, indent=2))
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
