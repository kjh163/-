"""实验质量实时判断与异常原因解释。"""

from __future__ import annotations


def assess_quality(result):
    reasons = []
    score = 100
    n = result.get("point_count") or 0
    valleys = result.get("valleys") or []
    peaks = result.get("peaks") or []
    amp = result.get("amplitude_db") or 0
    methods = result.get("methods") or {}
    consensus = result.get("consensus") or {}

    if n < 20:
        score -= 25
        reasons.append("采样点偏少，行程或速度可能导致波形不完整。")
    if amp < 8:
        score -= 20
        reasons.append("声压起伏小于 8 dB，共振可能偏弱或幅值过低。")
    if len(valleys) < 4:
        score -= 25
        reasons.append("有效极小值不足 4 个，教学四点法无法给出波长。")
    elif len(valleys) < 5:
        score -= 8
        reasons.append("完整半波数量刚够教学读数，统计不确定度会偏大。")
    if len(peaks) < 3:
        score -= 8
        reasons.append("极大值偏少，峰间距交叉验证能力不足。")

    cv = None
    spacing = methods.get("valley_spacing") or {}
    cv = spacing.get("spacing_cv")
    if cv is not None and cv > 0.08:
        score -= 15
        reasons.append(f"相邻极小值间距变异系数 {cv:.1%}，波形周期不够稳定。")
    elif cv is not None and cv > 0.04:
        score -= 6
        reasons.append(f"极小值间距略有起伏（CV={cv:.1%}）。")

    spread = consensus.get("relative_spread")
    if spread is not None and spread > 0.04:
        score -= 15
        reasons.append(f"多种算法波长相差 {spread:.1%}，建议检查漏检峰谷或行程方向是否单调。")
    elif spread is not None and spread > 0.02:
        score -= 6
        reasons.append(f"算法间波长差异 {spread:.1%}，结果可用但宜复核读数。")

    outliers = (result.get("detection") or {}).get("outlier_count") or 0
    if outliers >= 3:
        score -= 8
        reasons.append(f"检测到 {outliers} 个孤立野点，分析时已隔离，原始曲线仍保留。")
    elif outliers:
        reasons.append(f"检测到 {outliers} 个孤立野点，分析时已隔离，原始曲线仍保留。")

    rejected = (result.get("detection") or {}).get("rejected_trailing") or []
    if rejected:
        reasons.append("行程末端有间距过近的局部起伏，已按半波长间距剔除不完整半波，未计入实测波长。")

    if result.get("distance_reversed"):
        score -= 5
        reasons.append("采样距离整体递减，已按位置排序后分析，请确认回程测量是否需要单独记录。")

    score = max(0, min(100, score))
    if score >= 85:
        grade = "优"
    elif score >= 70:
        grade = "良"
    elif score >= 55:
        grade = "中"
    else:
        grade = "需重测"
    if not reasons:
        reasons.append("波形完整、周期稳定，交叉验证一致。")
    return {"score": score, "grade": grade, "reasons": reasons}
