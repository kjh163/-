"""六次读数的条件、来源、重复性。仅用完整读数计算，不用理论值校正。"""

from math import isfinite, sqrt
from statistics import fmean, stdev

from .measurements import make_group


def _number(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and isfinite(x)


def source_label(row):
    source = row["source"]
    if source == "imported":
        label = "导入回放 · 非实测"
        if None in (row.get("file_conditions") or (None, None)) and not row.get("edited"):
            label += "（缺项按设定估算）"
    elif source == "measured":
        label = "历史记录 · 非实测（原实测）" if row.get("history") else "实测"
    elif source == "simulated":
        label = "离线模拟 · 非实测"
    else:
        label = "手录 · 非实测"
    return label + ("（条件已修订）" if row.get("edited") else "")


def check_row(row):
    prefix = f"第 {row['row']} 次"
    if row.get("source") not in ("none", "measured", "simulated", "imported"):
        return prefix + "来源无效，请核对原文件或重新录入"
    for key, label, low, high in (("temp", "温度", 0, 100), ("freq_khz", "频率", .001, 100000)):
        value = row.get(key)
        if not _number(value) or not low <= value <= high:
            return prefix + label + "无效，请在「逐次条件与结果」更正"
    for key, label in (("pts", "极小"), ("max_pts", "极大")):
        if not isinstance(row.get(key), list) or len(row[key]) != 4:
            return prefix + label + "值须保留四列，请核对原始读数"
        prev = None
        for i, x in enumerate(row[key], 1):
            field = f"{prefix} · {label}值第 {i} 点"
            if x is None:
                if key == "pts":
                    return field + "缺失，请补录或重测"
                continue
            if not _number(x):
                return field + "无效，请核对原始读数"
            if prev is not None and x <= prev:
                return field + f"须大于 {prev:g} mm，请更正"
            prev = x
    return ""


def split_trials(rows):
    groups = {}
    for row in rows:
        key = row["temp"], row["freq_khz"], source_label(row)
        groups.setdefault(key, []).append(row)
    return groups


def issue(rows, varied):
    for row in rows:
        error = check_row(row)
        if error:
            return error
        if not varied:
            base = rows[0]
            name = "来源" if source_label(row) != source_label(base) else (
                "温度" if row["temp"] != base["temp"] else
                "频率" if row["freq_khz"] != base["freq_khz"] else "")
            if name:
                return f"第 {row['row']} 次与第 {base['row']} 次{name}不同，请切到「变条件测量」"
    return ""


def individual(row):
    group = make_group(row["temp"], row["freq_khz"], row["pts"], row["max_pts"])
    group["source"] = source_label(row)
    return group


def summarize(rows):
    """先算未舍入的均值，再计算声速。A 类仅表示独立重复的均值标准不确定度。"""
    problem = issue(rows, varied=True)
    if problem:
        raise ValueError(problem)
    records = []
    for (temp, freq, source), members in split_trials(rows).items():
        means = []
        for name in ("pts", "max_pts"):
            cols = zip(*(r[name] for r in members))
            means.append([fmean(x for x in col if x is not None) if any(x is not None for x in col)
                          else None for col in cols])
        record = make_group(temp, freq, *means)
        record["source"] = source
        if len(members) > 1:
            speeds = [2 * (r["pts"][3] - r["pts"][0]) / 3 * freq for r in members]
            # 同一组原始采样换起点或改时间列，仍不构成独立重复。
            traces = [(r["wave"]["d"], r["wave"]["p"]) for r in members if r.get("wave")]
            duplicate = any(w == prior for i, w in enumerate(traces) for prior in traces[:i])
            record["n"] = len(members)
            record["uncertainty"] = ("重复波形，未估计" if duplicate else
                                     f"uA {stdev(speeds) / sqrt(len(speeds)):.4g} m/s")
        records.append(record)
    return records


def comparison(records):
    if not records:
        return ""
    if len(records) == 1:
        g = records[0]
        return f"同条件 {g.get('n', 1)} 次 · {g['v_exp']:.2f} m/s · " + g.get("uncertainty", "单次无法估计 uA")
    if len({g["source"] for g in records}) > 1:
        return "来源或条件依据不同，分别列示，不合并也不归因。"
    if len({g["freq_khz"] for g in records}) == 1:
        fixed = f"固定频率 {records[0]['freq_khz']:g} kHz，按温度比较"
    elif len({g["temp"] for g in records}) == 1:
        fixed = f"固定温度 {records[0]['temp']:g} ℃，按频率比较"
    else:
        return "温度、频率均有变化。请固定其中一项再比较，不能归因于单一因素。"
    delta = records[-1]["v_exp"] - records[0]["v_exp"]
    return f"{fixed}。末组比首组 {delta:+.2f} m/s。"


def restore(data):
    """先完整验证快照，再允许替换工作台。重算结果，不信任文件中的声速或评分。"""
    if (not isinstance(data, dict) or data.get("format") != "sound-speed/1"
            or type(data.get("mode")) is not int or data["mode"] not in (0, 1)):
        raise ValueError("无法识别的实验格式")
    rows = data.get("rows")
    if (not isinstance(rows, list) or not 1 <= len(rows) <= 6
            or any(not isinstance(r, dict) or type(r.get("row")) is not int or not 1 <= r["row"] <= 6 for r in rows)
            or len({r["row"] for r in rows}) != len(rows)):
        raise ValueError("请检查重复行号或空实验")
    for r in rows:
        prefix = f"第 {r['row']} 次"
        error = check_row(r)
        if error:
            raise ValueError(error)
        if any(x is not None and round(x, 1) != x for x in r["pts"] + r["max_pts"]):
            raise ValueError(prefix + "读数精度应为 0.1 mm")
        current = [r["temp"], r["freq_khz"]]
        original = r.get("original", current)
        if (not isinstance(original, list) or len(original) != 2
                or r.get("edited", False) is not (original != current)):
            raise ValueError(prefix + "修订记录与原条件不符")
        for t, f in (current, original):
            if (not _number(t) or not 0 <= t <= 100 or round(t, 1) != t
                    or not _number(f) or not .001 <= f <= 100000 or round(f, 3) != f):
                raise ValueError(prefix + "温度或频率超出范围或精度")
        conditions = r.get("file_conditions")
        if conditions is not None and (
                r["source"] != "imported" or not isinstance(conditions, (list, tuple))
                or len(conditions) != 2 or any(v is not None and (not _number(v) or v != x)
                                               for v, x in zip(conditions, original))):
            raise ValueError(prefix + "文件条件与原记录不符")
        wave = r.get("wave")
        if (wave is None) != (r["source"] == "none"):
            raise ValueError(prefix + "波形与来源不符")
        if wave is not None:
            if not isinstance(wave, dict) or not _number(wave.get("origin")):
                raise ValueError(prefix + "起点无效")
            arrays = [wave.get(key) for key in ("d", "p", "t")]
            if (any(not isinstance(a, list) or not a for a in arrays)
                    or len({len(a) for a in arrays}) != 1 or not all(_number(v) for a in arrays for v in a)):
                raise ValueError(prefix + "原始采样不完整")
        if type(r.get("history", False)) is not bool:
            raise ValueError(prefix + "来源标记无效")
        if r["source"] == "measured":
            r["history"] = True
        elif r.get("history", False) is not False:
            raise ValueError(prefix + "来源标记冲突")
    problem = issue(rows, data["mode"])
    if problem:
        raise ValueError(problem)
    return rows
