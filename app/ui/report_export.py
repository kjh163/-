"""把当前分析和已记录的数据组写成一份能直接打开的实验结果。"""

from datetime import datetime
from pathlib import Path


def write_summary(path, analysis, groups, meta):
    path = Path(path)
    lines = [
        "声速测量实验结果",
        f"保存时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        "",
        "当前波形 · " + meta.get("source", "来源未知"),
        "记录条件　" + meta.get("conditions", "未记录"),
    ]
    if analysis:
        basis = "（缺项按设定估算）" if meta.get("estimated") else ""
        lines.append(f"分析采用 {analysis['temperature_c']:g} ℃，{analysis['frequency_hz']/1000:g} kHz"
                     f"，起点 {analysis['origin_mm']:g} mm{basis}")
    if analysis and analysis.get("wavelength_cm"):
        su = analysis.get("speed_uncertainty") or {}
        quality = analysis.get("quality") or {}
        lines += [
            f"波形分析　波长 {analysis['wavelength_cm']:.4f} cm，声速 {analysis['v_meas_mps']:.2f} m/s",
            f"标准不确定度 u = {su['u_mps']:.2f} m/s，扩展不确定度 U95 = {su['U95_mps']:.2f} m/s",
            f"波形质量　{quality.get('grade')} / {quality.get('score')}",
            *quality.get("reasons", []),
            "理论声速仅用于对照，不参与修正。以上不确定度仅适用于当前波形分析。",
        ]
        theory = analysis.get("theory") or {}
        if theory:
            lines.append(f"理论对照：{theory.get('v_mps'):.2f} m/s")
    else:
        lines.append("当前没有可用的波长。")
    lines += ["", "已存数据组 · 教学四点法  λ = 2 × (x4 − x1) ÷ 3，v = λf"]
    if groups:
        for g in groups:
            lines.append(
                f"{g.get('source', '来源未知')}　温度 {g.get('temp')} ℃，频率 {g.get('freq_khz')} kHz，"
                f"声速 {g.get('v_exp')} m/s，误差 {g.get('error')}%"
                + (f"　重复 {g['n']} 次，{g['uncertainty']}" if g.get("n") else "")
            )
    else:
        lines.append("还没有记录数据组。")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path
