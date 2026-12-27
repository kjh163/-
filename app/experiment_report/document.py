"""同一份报告内容供 Qt 预览、HTML、Markdown 和文本导出。"""
from core.theme import palette_text, app_font, FONT_FAMILY, FONT_WEB_PATH, FONT_LICENSE_PATH
from html import escape
from functools import lru_cache

from PyQt5.QtCore import QBuffer, QIODevice, QPointF, Qt
from PyQt5.QtGui import QImage, QPainter, QColor, QPen, QPolygonF, QFont

from .rubric import number, READING_RESOLUTION_MM, DEFAULT_FREQ_REL


@lru_cache(maxsize=1)
def chart(points):
    """按原始横坐标连线。PNG 内嵌，离线阅读不依赖额外文件。"""
    xs, ys = zip(*points)
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    if y0 == y1:
        y0, y1 = y0 - 1, y1 + 1
    img = QImage(1240, 330, QImage.Format_RGB32)
    img.fill(QColor(palette_text("@surface@")))
    p = QPainter(img)
    p.scale(2, 2)
    p.setRenderHint(QPainter.Antialiasing)
    font = app_font()
    font.setPixelSize(12)
    p.setFont(font)
    for i in range(5):
        x, y = 54 + 134*i, 17 + 29*i
        p.setPen(QColor(palette_text("@border_soft@")))
        p.drawLine(54, y, 590, y)
        p.setPen(QColor(palette_text("@muted@")))
        p.drawText(1, y-9, 48, 18, Qt.AlignRight | Qt.AlignVCenter, f"{y1-i*(y1-y0)/4:.1f}")
        p.drawText(x-28, 139, 56, 20, Qt.AlignCenter, f"{x0+i*(x1-x0)/4:.2f}")
    line = QPolygonF([QPointF(54 + 536*(x-x0)/(x1-x0), 17 + 116*(y1-y)/(y1-y0)) for x,y in points])
    p.setPen(QPen(QColor(palette_text("@signal@")), 1.8))
    p.drawPolyline(line)
    p.setPen(QPen(QColor(palette_text("@carbon@")), 3, Qt.SolidLine, Qt.RoundCap))
    p.drawPoints(line)
    p.end()
    buf = QBuffer()
    buf.open(QIODevice.WriteOnly)
    img.save(buf, "PNG")
    return "data:image/png;base64," + bytes(buf.data().toBase64()).decode("ascii")


def fmt(x):
    return f"{x:g}" if x is not None else "缺失"


def overview(r, compact=False):
    d = r["calc"]
    rows = r["rows"]
    wave, v, u = d["wave"], d["speed"], d["u"]
    lead = r["scoring"]["scope"]
    if r["source"] not in ("无数据", "实测"):
        lead = r["source"] + "　·　" + lead
    yield ("identity" if compact else "lead"), lead + ("　｜　" + r["selection"] if r["selection"] else "")
    yield "p", f'记录条件　{r["recorded"]}　　｜　工作台设定　{r["setting"]}　　｜　计算频率　{fmt(d["f"])} kHz'
    if d["has_data"] and ("未记录" in r["recorded"] or "估算" in r["source"]):
        yield "p", "条件有缺项。计算使用面板或手录频率，请核实后再引用结果。"
    if not d["has_data"]:
        yield "h", "还没有可计算的数据"
        yield "p", "先在工作台完成一次采集或离线回放，再打开报告。也可在「原始数据」手录距离与声压，仅用于练习。"
    else:
        yield "metrics", [("四谷声速", f"{v:.2f} m/s" if v else "待核对"),
                          ("波长", f"{wave:.3f} mm" if wave else "缺失"),
                          ("标准不确定度 · 仪器分量", f"{u:.3f} m/s" if u else "缺失")]
    group = r.get("group") or {}
    if group.get("n", 1) > 1:
        yield "p", f"本组 {group['n']} 次 · {group['uncertainty']}。与单次仪器分量分列，未合并。"
    if d["gaps"] and (d["cv"] > 5 or not d["interleaved"]):
        yield "p", "需复核　谷距离散或峰谷交替异常，请先查看下方误差线索。"
    yield "h", "极值读数　/ mm"
    yield "table", [["位置", "第 1 点", "第 2 点", "第 3 点", "第 4 点"],
                    ["极小值", *map(fmt, d["lows"])], ["极大值", *map(fmt, d["highs"])]]
    if d["n"]:
        yield "p", f'与工作台同法取前四个谷和峰。位置 = 相对距离 × 10 + 起点 {r["origin"]:g} mm，读至 0.1 mm。平顶或平底取中心。'
    if d["ordered"]:
        yield "chart", ("声压 / dB　随相对距离 / cm 变化　·　原始点连线", tuple((number(x), number(y)) for x,y,_ in rows))
    elif d["n"]:
        yield "p", f'有效配对 {d["valid"]}/{d["n"]}。需至少两个完整点且距离严格单向，未插补、未连线。'
    elif d["gaps"]:
        yield "chart", ("极小值位置 / mm　随谷序号变化　·　数据组未附原始声压", tuple(enumerate(d["lows"], 1)))
    mentor = r.get("mentor") or {}
    if mentor.get("trace"):
        yield "h", f"第 {mentor['row']} 次　·　采样与读数核对"
        yield "table", [["原始序号", "波谷 / mm", "声压 / dB", "表中 / mm"], *mentor["trace"]]
        if mentor["conflict"]:
            yield "p", mentor["conflict"] + " 本页四谷声速使用原始波形，表中修改另见读数附表。"
        analysis = mentor["analysis"]
        if v and analysis.get("v_meas_mps") is not None and analysis.get("frequency_hz") == d["f"]*1000:
            speed = analysis["v_meas_mps"]
            yield "p", f"波形分析 {speed:.2f} m/s。原始四谷法减波形分析为 {round(v,2)-speed:+.2f} m/s。请比较两种选点方法，不按理论值修正。"
    yield "h", "复算过程"
    if wave:
        yield "formula", f'λ = 2(x₄ − x₁)/3 = 2 × ({fmt(d["lows"][3])} − {fmt(d["lows"][0])}) / 3 ≈ {wave:.3f} mm'
        yield "formula", f'v = fλ ≈ {d["f"]:g} kHz × {wave:.3f} mm ≈ {v:.2f} m/s' if v else "频率缺失或无效，未计算声速。"
    else:
        yield "formula", "λ = 2(x₄ − x₁)/3，v = fλ"
        yield "p", "需要四个递增的极小值位置和正频率，缺项时不推算声速。"
    if u:
        yield "h", "不确定度　·　仪器分量"
        yield "formula", f"u(λ) = (2/3) × √2 × {READING_RESOLUTION_MM:g} mm / √12"
        yield "formula", f"u(v) = √[(f·u(λ))² + (v·{DEFAULT_FREQ_REL:.1%})²] ≈ {u:.3f} m/s，扩展分量 U = 2u ≈ {2*u:.3f} m/s"
        yield "p", (f"假设两端独立、量化误差均匀，频率相对标准不确定度暂按 {DEFAULT_FREQ_REL:.1%}。"
                    "仅为教学估计，未覆盖重复性、选点及系统误差，未经仪器标定。")
    yield "h", "误差线索与改进　·　规则提示"
    if wave:
        gaps = " / ".join(f"{x:.2f}" for x in d["gaps"])
        yield "p", f'相邻谷距 {gaps} mm。样本标准差 / 均值（CV）为 {d["cv"]:.2f}%。三段共享端点，不能替代独立复测。'
        if d["cv"] > 5:
            i = max(range(3), key=lambda j: abs(d["gaps"][j] - wave/2))
            yield "p", f"第 {i+1} 至 {i+2} 谷的间距偏离均值最多。回看这一段有无漏谷，再保持温度、频率不变重复采集。"
        if not d["interleaved"]:
            yield "p", "峰谷交替异常或峰缺失。先核对相邻两谷之间的峰，再判断结果是否可用。"
        if d["cv"] <= 5 and d["interleaved"]:
            yield "p", "本组间距较一致。建议固定探头再独立采集，比较相同条件下首末谷跨度。"
    else:
        yield "p", "暂不能判断间距稳定性。先核对原始距离顺序及声压起伏，再检查行程是否覆盖四谷。"


def grading(s):
    total = "暂不计分" if s["total"] is None else f'{s["total"]:g} / {s["maximum"]}'
    yield "lead", f'规则小计　{total}　　｜　人工待评　{s["pending"]} 分'
    yield "p", f'{s["scope"]}。R12 形成性评价，满分 100，非教师成绩。各项按通过数 / 检查数 × 本项满分，保留两位小数后相加。'
    table = [["项目", "得分 / 满分", "核对依据　✓ 通过　× 未满足", "下一步"]]
    for item in s["items"]:
        score = "待评" if item["name"] == "误差解释与改进" else "—" if item["score"] is None else fmt(item["score"])
        table.append([item["name"], f'{score} / {item["maximum"]}', item["evidence"], item["action"]])
    yield "scores", table
    yield "p", "学生复算对照本组未舍入结果，波长容差 ±0.005 mm，声速容差 ±0.005 m/s。内容理解、误差解释和改进可行性留给教师。理论偏差、文本长度、自评和 AI 建议均不计分。"


def report(r):
    st = r["student"]
    yield "title", "声速测量实验报告"
    for fields in ((("姓名","name"),("学号","student_id"),("班级","class"),("组号","group")),
                   (("教师","teacher"),("同组人","partner"),("填报日期","date"))):
        yield "identity", "　　".join(label + "  " + (st[key] or "未填写") for label,key in fields)
    yield from overview(r)
    yield "p", "人工补充　" + "　".join(label + (st[k]+unit if st[k] else "未记录") for label,k,unit in
                                        [("温度 ","temp"," ℃"),("湿度 ","humidity"," %"),("气压 ","pressure"," kPa")])
    yield "h", "学生结论、误差解释与改进"
    yield "p", f'学生复算　波长 {st["wave_check"] or "未填写"} mm　｜　声速 {st["speed_check"] or "未填写"} m/s'
    yield "p", r["conclusion"] or "未填写 · 待人工评阅"
    se = r["self_eval"]
    yield "p", "学生自评　" + "　".join([name for key,name in zip(("op_correct","data_valid","complete"),("操作规范","数据有效","内容完整")) if se[key]] + [se["score"] or "等级未填写"])
    yield "h", "形成性评价　·　教师复核"
    yield from grading(r["scoring"])
    yield "h", "原理与器材　·　学生填写"
    yield "p", r["principle"] or "原理未填写"
    yield "p", "　".join(k + (val or "未填写") for k,val in zip(("声速　","波长　","补充说明　"),r["formulas"].values()))
    if r["equipment"]:
        yield "table", [["器材名称","规格","用途"],*r["equipment"]]
    else:
        yield "p", "器材未填写"
    for label, records in r["archive"]:
        yield "h", label + "　·　独立列示，未混合计算"
        for key, kind in (("pts","极小值"),("max_pts","极大值")):
            yield "archive", [[kind+" / mm","来源","℃","kHz","1","2","3","4"],
                            *[[str(i), rec["source"],fmt(rec["temp"]),fmt(rec["freq_khz"]),
                               *map(fmt,(list(rec.get(key, []))+[None]*4)[:4])] for i, rec in enumerate(records,1)]]
        valid = [(i, g) for i, g in enumerate(records, 1) if g.get("v_exp") is not None]
        if valid:
            yield "table", [["序号", "℃", "kHz", "来源", "四点法 m/s", "重复性"],
                            *[[str(i), fmt(g["temp"]), fmt(g["freq_khz"]), g["source"],
                               f"{g['v_exp']:.2f}", f"{g['n']} 次 · {g['uncertainty']}" if g.get("n") else "—"]
                              for i, g in valid]]
            if any(g.get("n") for _, g in valid):
                yield "p", "同温度、频率和来源的独立重复测量，均值标准不确定度 uA = s(v) / √n。与单次仪器分量分列。"
            if len(valid) > 1:
                yield "p", "比较时固定另一个条件并核对来源。温度和频率同时变化的差异不能归因于单一因素。"
    yield ("appendix" if len(r["rows"]) >= 90 else "h"), "附录　·　当前数据原表"
    if r["rows"]:
        yield "raw", [["序号","位置 / cm" if r["group"] else "相对距离 / cm","声压 / dB","备注"],
                        *[[str(i), x, y, note or "—"] for i,(x,y,note) in enumerate(r["rows"],1)]]
    else:
        yield "p", "未记录"



def compact_raw(data):
    """原始点按连续序号分组，各组自上而下排列；有备注保留备注列。

    不抽样、不截断、不改写原始记录。None 仅用于分组尾部补齐的空格。
    """
    header, *records = data
    has_notes = any(row[3] != "—" for row in records)
    columns = 4 if has_notes else 3
    lanes = 2 if has_notes else 3
    packed = [header[:columns] * lanes]
    height = (len(records) + lanes - 1) // lanes
    for row_index in range(height):
        row = []
        for lane in range(lanes):
            index = lane * height + row_index
            row.extend(records[index][:columns] if index < len(records) else [None] * columns)
        packed.append(row)
    widths = (7, 13, 10, 20) * lanes if has_notes else (7, 14, 12) * lanes
    caption = f"完整保留 {len(records)} 个原始数据点；每组按序号从上到下阅读，再看右侧下一组。"
    if not has_notes:
        caption += "全部数据点均无备注。"
    return packed, widths, columns, caption


def render(blocks, kind="html"):
    html, md = kind == "html", kind == "md"
    out = []
    def safe(x):
        text = str(x or "缺失")
        if html:
            return escape(text).replace("\n","<br>")
        if md:
            return escape(text).replace("|","&#124;").replace("\n","<br>").replace("[","&#91;").replace("*","&#42;").replace("\x60","&#96;")
        return text
    if html:
        out.append(palette_text("""<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">
        <meta name="viewport" content="width=device-width,initial-scale=1">
        <title>声速测量实验报告</title><style>
        body{margin:0;color:@carbon@;background:@surface@;font:bold 15px Source Han Sans CN,sans-serif;line-height:120%}
        h1,h2{color:@carbon@;margin:16px 0 6px;font-size:17px;break-after:avoid}
        h1{font-size:24px;margin-top:0} p{margin:6px 0;overflow-wrap:anywhere}
        .identity{margin:2px 0}.identity,.caption{font-size:14px;color:@muted@}
        .lead{font-size:17px;font-weight:bold;color:@carbon@;break-after:avoid}
        .formula{color:@carbon@;font-size:16px;font-weight:bold;margin:4px 0;break-inside:avoid}
        table{line-height:120%;border-collapse:collapse;margin:6px 0;font-variant-numeric:tabular-nums}
        td,th{border-bottom:1px solid @border_soft@;vertical-align:middle;overflow-wrap:anywhere;text-align:center}
        th{color:@carbon@} .scores td,.scores th,.metrics td,.raw td.note,.raw th.note{text-align:left}
        .metrics strong{font-size:21px;color:@carbon@}
        .raw td,.raw th{padding:2px 3px;font-size:13px;line-height:115%}
        .raw .group-start{border-left:1px solid @border@}
        .caption,thead{break-after:avoid} thead{display:table-header-group}
        img{max-width:100%;height:auto} tr,img,.metrics{break-inside:avoid}
        @media screen{
          html{background:@paper@} body{max-width:960px;margin:20px auto;padding:28px 4%;
          border-top:6px solid @carbon@;border-radius:10px}
          table{width:100%} .formula{border-left:3px solid @carbon@;padding-left:12px}
        }
        @media print{
          body{background:white;font-size:10pt;line-height:1.45;print-color-adjust:exact}
          h1{font-size:18pt;border-bottom:2pt solid @carbon@;padding-bottom:5pt}
          h2{font-size:12pt;margin:9pt 0 4pt} h2.appendix{break-before:page;margin-top:0} p{margin:3pt 0;orphans:2;widows:2}
          .identity,.caption{font-size:9pt} .lead,.formula{font-size:11pt}
          table{width:100%;font-size:9.5pt;line-height:1.45} td,th{padding:4pt}
          .metrics td{padding:7pt} .metrics strong{font-size:15pt}
          .raw td,.raw th{font-size:9pt;line-height:1.2;padding:1.6pt 2pt} .archive{break-inside:avoid} .archive + .archive{break-before:avoid}
          .scores td{padding:8pt 4pt}
        }
        @page{size:A4 portrait;margin:15mm 16mm 17mm;
          @bottom-left{content:"声速测量实验报告";font:bold 9pt Source Han Sans CN;color:@muted@}
          @bottom-right{content:counter(page)" / "counter(pages);font:bold 9pt Source Han Sans CN;color:@muted@}}
        </style></head><body>"""))
    for tag, data in blocks:
        if tag == "metrics":
            if html:
                out.append('<table class="metrics" width="98%" cellspacing="0" cellpadding="10"><tr>'+''.join(
                    f'<td bgcolor="{color}" width="33%">{a}<br><strong>{b}</strong></td>'
                    for (a,b), color in zip(data, (palette_text("@selection@"),palette_text("@paper@"),palette_text("@paper@"))))+'</tr></table>')
            else:
                out.append("　　".join(a+" "+b for a,b in data))
        elif tag in ("table","scores","archive","raw"):
            raw_columns = None
            if tag == "raw":
                data, widths, raw_columns, caption = compact_raw(data)
                out.append(f'<p class="caption">{safe(caption)}</p>' if html else caption)
            if html:
                if tag != "raw":
                    widths = {"scores":(23,43,34), "archive":(16,22,10,10,10,10,10,10)}.get(tag)
                padding = 2 if tag == "raw" else 6
                out.append(f'<table class="{tag}" width="98%" cellspacing="0" cellpadding="{padding}"><thead>')
                for i,row in enumerate(data):
                    t = "td" if i else "th"
                    color = palette_text("@hover@") if not i else palette_text("@surface@") if i%2 else palette_text("@paper@")
                    cells = ["" if tag == "raw" and cell is None else safe(cell) for cell in row]
                    if tag == "scores":
                        if i:
                            evidence = cells[2].replace("　✓ ", "<br>✓ ").replace("　× ", "<br>× ")
                            evidence = evidence.replace("✓ ", palette_text('<b style="color:@carbon@">✓</b> ')).replace("× ", palette_text('<b style="color:@attention@">×</b> '))
                            cells = [f"<b>{cells[0]}</b><br>{cells[1]}", evidence, cells[3]]
                        else:
                            cells = ["项目 · 得分 / 满分", cells[2], cells[3]]
                    out.append(f'<tr bgcolor="{color}">')
                    for j,cell in enumerate(cells):
                        width = f' width="{widths[j]}%"' if widths and not i else ""
                        classes = []
                        if tag == "raw":
                            if j and j % raw_columns == 0:
                                classes.append("group-start")
                            if raw_columns == 4 and j % raw_columns == 3:
                                classes.append("note")
                        css_class = f' class="{" ".join(classes)}"' if classes else ""
                        out.append(f'<{t}{width}{css_class}>{cell}</{t}>')
                    out.append("</tr>" if i else "</tr></thead><tbody>")
                out.append("</tbody></table>")
            else:
                lines = ["| "+" | ".join("" if tag == "raw" and x is None else safe(x) for x in row)+" |" for row in data]
                if md:
                    lines.insert(1,"|"+ "---|" * len(data[0]))
                out.append("\n".join(lines))
        elif tag == "chart":
            caption, points = data
            if html:
                out.append(f'<p class="caption" align="center">{caption}</p><p align="center" style="line-height:100%"><img alt="{caption}" width="560" src="{chart(points)}"></p>')
            elif md:
                out.append(f"{caption}\n\n![{caption}]({chart(points)})")
            else:
                out.append(caption + "（文本版见表中坐标）")
        elif html:
            t = {"title":"h1","h":"h2","appendix":"h2"}.get(tag,"p")
            out.append(f'<{t} class="{tag}">{safe(data)}</{t}>')
        else:
            out.append(({"title":"# ","h":"## ","appendix":"## "}.get(tag,"") if md else "") + safe(data))
    if html:
        out.append("</body></html>")
    return ("\n" if html else "\n\n").join(out)


@lru_cache(maxsize=1)
def _embedded_font_header():
    """Compute the portable font header once, only when exporting HTML."""
    import base64
    font_data = base64.b64encode(FONT_WEB_PATH.read_bytes()).decode("ascii")
    license_text = FONT_LICENSE_PATH.read_text(encoding="utf-8")
    face = ('@font-face{font-family:"' + FONT_FAMILY + '";font-style:normal;font-weight:700;'
            'src:url(data:font/woff2;base64,' + font_data + ') format("woff2");}')
    # License is included in the exported file, not an extra printed page.
    return "<!-- " + license_text.replace("--", "—") + " --><style>" + face


def embed_report_font(html_text):
    """Embed the complete OFL face for portable HTML, never in Qt preview."""
    return html_text.replace("<style>", _embedded_font_header(), 1)
