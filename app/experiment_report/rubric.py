"""报告的单组读数、计算与可复核规则。评分函数不接收理论声速或 AI 输出。"""
from math import isfinite, sqrt, hypot
from statistics import stdev

from analysis.uncertainty import READING_RESOLUTION_MM, DEFAULT_FREQ_REL

NAMES = ("数据完整与追溯", "方法与计算", "质量与不确定度", "误差解释与改进", "报告规范")
DEFAULT = (25, 25, 20, 20, 10)


def number(value):
    try:
        x = float(value)
        return x if isfinite(x) else None
    except (TypeError, ValueError):
        return None


def calculate(rows, group, origin, frequency):
    """保留缺项。波形和组读数互斥，绝不跨行补对。"""
    pairs = [(number(x), number(y)) for x, y, _ in rows] if group is None else []
    valid = [(x, y) for x, y in pairs if None not in (x, y)]
    ordered = bool(len(valid) > 1 and len(valid) == len(pairs) and
                   (all(a[0] < b[0] for a, b in zip(valid, valid[1:])) or
                    all(a[0] > b[0] for a, b in zip(valid, valid[1:]))))
    lows, highs = [], []
    if group is not None:
        lows = list(map(number, group["pts"]))
        highs = list(map(number, group.get("max_pts", [])))
    elif ordered:
        from core.measurements import detect_extrema
        for positions, points in zip((lows, highs), detect_extrema(*zip(*valid))):
            positions.extend(float(f"{x * 10 + origin:.1f}") for x, _ in points[:4])
    lows = (lows + [None]*4)[:4]
    highs = (highs + [None]*4)[:4]
    f = number(frequency)
    out = dict(lows=lows, highs=highs, valid=len(valid), ordered=ordered, n=len(pairs),
               has_data=bool(valid or any(x is not None for x in lows + highs)),
               f=f if f and f > 0 else None, wave=None, speed=None, u=None, cv=None,
               gaps=[], interleaved=False)
    if None in lows or any(a >= b for a, b in zip(lows, lows[1:])):
        return out
    gaps = [b - a for a, b in zip(lows, lows[1:])]
    wave = 2 * (lows[3] - lows[0]) / 3
    peaks = [x for x in highs if x is not None]
    out.update(gaps=gaps, wave=wave, cv=stdev(gaps) * 200 / wave,
               interleaved=all(sum(a < p < b for p in peaks) == 1
                               for a, b in zip(lows, lows[1:])))
    if out["f"]:
        # 两端读数分辨力独立，频率取项目默认相对标准不确定度。
        # 共享端点的三个间距不视为三次独立测量。
        u_wave = (2 / 3) * sqrt(2) * READING_RESOLUTION_MM / sqrt(12)
        speed = wave * f
        out.update(speed=speed, u=hypot(f * u_wave, speed * DEFAULT_FREQ_REL))
    return out


def evaluate(d, source, recorded, student, conclusion, weights=DEFAULT):
    if len(weights) != 5 or min(weights) <= 0 or sum(weights) != 100:
        raise ValueError("五项均须为正，合计须为 100")
    active = d["has_data"]
    scope = "无数据 · 暂不计分" if not active else (
        "实测 · 形成性反馈" if source == "实测" else "仅供练习 · 不计实测成绩")
    low, high = (4 - d[key].count(None) for key in ("lows", "highs"))
    complete = d["wave"] is not None
    calculated = d["speed"] is not None
    cv = d["cv"]
    cv_text = f"{cv:.2f}%" if cv is not None else "缺失"
    raw = (f"有效配对 {d['valid']}/{d['n']}" if d["n"] else "无声压序列")
    known = "来源未知" not in source and "手录" not in source and "来源不一" not in source
    conditions = recorded and "未记录" not in recorded and "估算" not in source and d["f"]

    def check_answer(key, label, expected, action):
        entry = student.get(key, "").strip()
        val = number(entry)
        if not entry:
            return False, label + "未填", action
        if expected is None:
            return False, label + "缺少依据", "先补齐计算依据"
        if val is None:
            return False, label + "无效", "只填写数字"
        passed = abs(val-expected) <= .005000001
        return passed, label + ("吻合" if passed else "超差"), action

    # 各项内部等分；按同一套检查生成分数、原因和动作，防止三者漂移。
    checks = [
        [(known, source, "核对记录来源"),
         (conditions, recorded, "补录采集时的温度和频率"),
         (d["ordered"], raw + "，距离单向" if d["ordered"] else raw + "，缺项或距离非单向", "检查原始序列的空格、重复与折返"),
         (low == 4, f"极小 {low}/4", "扩展行程以记录四个谷"),
         (high == 4, f"极大 {high}/4", "查看波形两端，缺峰时补采")],
        [(complete, "四谷递增", "检查四个极小值是否齐全且递增"),
         (d["f"], "正频率", "核对频率及 kHz 单位"),
         (calculated, "可从读数复算声速", "补齐四谷和频率"),
         check_answer("wave_check", "复算波长", d["wave"], "在反思页用首末谷差乘 2/3，单位 mm"),
         check_answer("speed_check", "复算声速", d["speed"], "用未舍入波长乘频率 kHz，填写声速")],
        [(d["interleaved"], "每段恰有一个峰", "核对每对相邻谷之间是否恰有一个峰"),
         (cv is not None and cv <= 10, f"CV {cv_text}（限 10%）", "核对漏谷或误选的谷"),
         (cv is not None and cv <= 5, f"CV {cv_text}（限 5%）", "固定探头后同条件复测，比较三段间距"),
         (d["u"] is not None, "仪器分量可估", "补齐读数与频率，再估算不确定度")],
        [],
        [(student["name"].strip(), "姓名", "填写姓名"), (student["student_id"].strip(), "学号", "填写学号"),
         (student["class"].strip(), "班级", "填写班级"), (student["date"], "日期", "确认实验日期"),
         (conclusion.strip(), "有结论", "写出结果、局限与下一步")],
    ]
    items = []
    for name, weight, tests in zip(NAMES, weights, checks):
        if not tests:
            items.append(dict(name=name, maximum=weight, score=None, evidence="待人工评阅 · " +
                              ("已填写" if conclusion.strip() else "未填写"),
                              action="引用一段读数，解释偏差方向，提出可验证的改进。由教师判断合理性。"))
            continue
        hits = sum(bool(ok) for ok, _, _ in tests)
        score = round(weight * hits / len(tests), 2) if active else None
        evidence = "　".join(("✓ " if ok else "× ") + str(label) for ok, label, _ in tests)
        action = "；".join(action for ok, _, action in tests if not ok) or "已满足，保留原始记录"
        items.append(dict(name=name, maximum=weight, score=score, evidence=evidence, action=action))
    return dict(scope=scope, items=items, maximum=100-weights[3], pending=weights[3],
                total=round(sum(i["score"] or 0 for i in items), 2) if active else None)
