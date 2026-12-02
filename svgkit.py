# -*- coding: utf-8 -*-
"""矢量图导出（v2.11）：把谱线画成 SVG，不依赖 Pillow / tkinter。

为什么单独写一个：PNG 投不了稿，而 Tk 画布只能出位图。SVG 是纯文本，
既能直接给期刊，也能被 Illustrator / Inkscape 二次编辑（图例文字要能改）。

F13 尺寸模板 + F14 色盲友好配色 + F15 字体模板 都在这里定，
界面只负责选，具体数值不散落在界面代码里。
"""

import math

# F14：Okabe–Ito 色盲友好配色（8 色，红绿色盲可分辨）
OKABE_ITO = ["#0072B2", "#D55E00", "#009E73", "#CC79A7",
             "#E69F00", "#56B4E9", "#F0E442", "#000000"]

# F13：期刊尺寸模板（mm）+ F15：字号（pt，按成品尺寸缩放）
PRESETS = {
    "单栏": {"width_mm": 83.0, "height_mm": 62.0, "font_size": 7.5},
    "双栏": {"width_mm": 171.0, "height_mm": 120.0, "font_size": 9.0},
    "全页": {"width_mm": 171.0, "height_mm": 210.0, "font_size": 10.0},
    "方形": {"width_mm": 120.0, "height_mm": 120.0, "font_size": 9.0},
}

# 字体模板：中英文都能落到明确字体，避免在别人机器上变成方框
FONT_STACK = "Times New Roman, SimSun, serif"


def nice_ticks(lo, hi, target=6):
    """按 1 / 2 / 5 × 10^k 取"好看"的刻度。"""
    if hi <= lo:
        hi = lo + 1.0
    raw = (hi - lo) / max(1, int(target))
    exp = math.floor(math.log10(raw)) if raw > 0 else 0
    base = 10.0 ** exp
    for mult in (1.0, 2.0, 5.0, 10.0):
        step = mult * base
        if step >= raw:
            break
    first = math.ceil(lo / step) * step
    out = []
    v = first
    while v <= hi + step * 1e-9:
        out.append(round(v, 12))
        v += step
    return out, step


def _esc(text):
    return (str(text).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def _fmt(v):
    """坐标保留 2 位小数即可；1e6 这种大数别写成科学计数。"""
    return ("%.2f" % v).rstrip("0").rstrip(".") or "0"


def _decimate(xs, ys, limit):
    """点太多时按屏幕宽度抽稀（保留首尾与极值，避免把尖峰削平）。"""
    n = len(xs)
    if n <= limit or limit < 8:
        return list(xs), list(ys)
    out_x, out_y = [], []
    stepf = n / float(limit)
    for k in range(limit):
        a = int(k * stepf)
        b = min(n, int((k + 1) * stepf))
        if b <= a:
            b = a + 1
        seg = range(a, b)
        i_max = max(seg, key=lambda i: ys[i])
        i_min = min(seg, key=lambda i: ys[i])
        if abs(i_max - i_min) <= 1:
            idxs = [a]
        else:
            idxs = sorted([i_min, i_max])
        for i in idxs:
            out_x.append(xs[i])
            out_y.append(ys[i])
    return out_x, out_y


def apply_preset(preset, palette=None, series=None):
    """按模板给出画布尺寸、字号，并可选地把配色换成色盲友好顺序。"""
    p = dict(PRESETS.get(preset or "双栏", PRESETS["双栏"]))
    out = {"width_mm": p["width_mm"], "height_mm": p["height_mm"],
           "font_size": p["font_size"], "font_family": FONT_STACK}
    if palette and series:
        cols = list(palette)
        out["colors"] = [cols[i % len(cols)] for i in range(len(series))]
    return out


def caption(labels, xlabel="", ylabel="", title=None, index=1, extra=""):
    """F16 图注：把"这张图是什么"写成一句能直接贴进稿件的文字。"""
    parts = []
    head = ("图 %d" % index) if index else ""
    if title:
        head = (head + "  " + str(title)).strip()
    if head:
        parts.append(head + "。")
    if labels:
        parts.append("曲线：%s。" % "、".join(str(x) for x in labels))
    axes = []
    if xlabel:
        axes.append("横轴 %s" % xlabel)
    if ylabel:
        axes.append("纵轴 %s" % ylabel)
    if axes:
        parts.append("；".join(axes) + "。")
    if extra:
        parts.append(str(extra))
    return "".join(parts)


def _log_pos(v, lo, hi):
    """对数轴上的"位置"：返回 log10 值；非正要单独处理。"""
    return math.log10(v) if v > 0 else None


def _decade_ticks(lo, hi):
    """对数轴的刻度：整十进位，并给 2/5 的次刻度。"""
    if lo <= 0 or hi <= 0 or hi <= lo:
        return [], []
    e0 = int(math.floor(math.log10(lo)))
    e1 = int(math.ceil(math.log10(hi)))
    main = [10.0 ** e for e in range(e0, e1 + 1) if lo * 0.999 <= 10.0 ** e <= hi * 1.001]
    minor = []
    for e in range(e0, e1):
        for m in (2.0, 5.0):
            v = m * 10.0 ** e
            if lo * 0.999 <= v <= hi * 1.001:
                minor.append(v)
    return main, minor


def plot_svg(series, title="", xlabel="", ylabel="",
             width_mm=171.0, height_mm=120.0, show_legend=True,
             grid=True, font_family="Times New Roman, SimSun, serif",
             font_size=9.0, x_range=None, y_range=None,
             preset=None, palette=None,
             y2_series=None, y2_label="", log_x=False, log_y=False, log_y2=False,
             break_at=None):
    """生成 SVG 文本。

    series:   [(标签, xs, ys, 颜色)]，用左轴（y）。
    y2_series:可选，用右轴（y2）——双 Y 轴，用于量纲不同的两条线（如强度 vs 透过率）。
    log_x / log_y / log_y2：把对应轴换成对数（强度跨数量级时用）。
    """
    if preset is not None:
        cfg = apply_preset(preset, palette=palette, series=list(series) + list(y2_series or []))
        width_mm = cfg["width_mm"]
        height_mm = cfg["height_mm"]
        font_size = cfg["font_size"]
        font_family = cfg["font_family"]
        if cfg.get("colors"):
            allser = list(series) + list(y2_series or [])
            allser = [(lab, xs2, ys2, cfg["colors"][i])
                      for i, (lab, xs2, ys2, _c) in enumerate(allser)]
            series = allser[:len(series)]
            if y2_series:
                y2_series = allser[len(series):]

    sers = [(str(lab), list(xs), list(ys), str(col)) for lab, xs, ys, col in series if xs]
    sers2 = [(str(lab), list(xs), list(ys), str(col))
             for lab, xs, ys, col in (y2_series or []) if xs]
    if not sers and not sers2:
        raise ValueError("没有可画的数据")

    alles = sers + sers2
    xmin = min(min(s[1]) for s in alles)
    xmax = max(max(s[1]) for s in alles)
    if x_range:
        xmin, xmax = float(x_range[0]), float(x_range[1])
    if xmax <= xmin:
        xmax = xmin + 1.0

    def _range_of(kind):
        if kind == "y" and sers:
            ys = [v for s in sers for v in s[2]]
        elif kind == "y2" and sers2:
            ys = [v for s in sers2 for v in s[2]]
        else:
            return None
        return min(ys), max(ys)

    def _tf(v, log):
        if not log:
            return v
        return math.log10(v) if v > 0 else None

    rng1 = _range_of("y")
    rng2 = _range_of("y2")
    if y_range:
        rng1 = (float(y_range[0]), float(y_range[1]))
    if rng1:
        lo, hi = rng1
        if log_y:
            lo = max(lo, 1e-12)
            hi = max(hi, lo * 10.0)
            lo, hi = math.log10(lo), math.log10(hi)
        if hi <= lo:
            hi = lo + 1.0
        pad = (hi - lo) * 0.06
        rng1 = (lo - pad, hi + pad)
    if rng2:
        lo, hi = rng2
        if log_y2:
            lo = max(lo, 1e-12)
            hi = max(hi, lo * 10.0)
            lo, hi = math.log10(lo), math.log10(hi)
        if hi <= lo:
            hi = lo + 1.0
        pad = (hi - lo) * 0.06
        rng2 = (lo - pad, hi + pad)

    W = float(width_mm)
    H = float(height_mm)
    ml = 14.0
    legend_right = 34.0 if show_legend else 3.0
    y2_right = 16.0 if rng2 else 0.0
    mr = legend_right + y2_right
    mt, mb = 8.0, 12.0
    pw = max(1.0, W - ml - mr)
    ph = max(1.0, H - mt - mb)

    # F3 断轴：把 (b0, b1) 这段整体剪掉，左右各占按数据宽度分配的像素
    segs = []
    if break_at:
        b0, b1 = float(break_at[0]), float(break_at[1])
        if not (xmin < b0 < b1 < xmax):
            raise ValueError("断轴区间要落在数据范围内且左小右大")
        span_l = b0 - xmin
        span_r = xmax - b1
        gap_px = 3.0
        usable = max(1.0, pw - gap_px)
        w_l = usable * span_l / (span_l + span_r)
        segs = [(xmin, b0, ml, w_l), (b1, xmax, ml + w_l + gap_px, usable - w_l)]
    else:
        segs = [(xmin, xmax, ml, pw)]

    def sx(v):
        if log_x:
            a, b = math.log10(max(xmin, 1e-12)), math.log10(max(xmax, 1e-12))
            return ml + (math.log10(max(v, 1e-12)) - a) / (b - a) * pw
        for lo_s, hi_s, x0, w_s in segs:
            if lo_s <= v <= hi_s:
                return x0 + (v - lo_s) / (hi_s - lo_s) * w_s
        if break_at and b0 < v < b1:
            return None
        return None

    def sy1(v):
        t = _tf(v, log_y)
        if t is None or not rng1:
            return None
        return mt + ph - (t - rng1[0]) / (rng1[1] - rng1[0]) * ph

    def sy2(v):
        t = _tf(v, log_y2)
        if t is None or not rng2:
            return None
        return mt + ph - (t - rng2[0]) / (rng2[1] - rng2[0]) * ph

    if log_x:
        xs_t, xs_minor = _decade_ticks(xmin, xmax)
        _xs_step = None
    else:
        xs_t, _xs_step = nice_ticks(xmin, xmax)
        xs_minor = []
    if break_at:
        # 每段各自取刻度，断口两侧都不会出现"跨空档"的刻度
        xs_t = []
        for lo_s, hi_s, _x0, _w in segs:
            if log_x:
                part, _ = _decade_ticks(lo_s, hi_s)
            else:
                part, _ = nice_ticks(lo_s, hi_s)
            xs_t.extend(part)

    def ticks_for(kind):
        if kind == "y" and not rng1:
            return [], []
        if kind == "y2" and not rng2:
            return [], []
        log = log_y if kind == "y" else log_y2
        rng = rng1 if kind == "y" else rng2
        if log:
            lo, hi = 10.0 ** rng[0], 10.0 ** rng[1]
            main, minor = _decade_ticks(lo, hi)
            return main, minor
        return nice_ticks(rng[0], rng[1])

    ys_t1, _ys_minor1 = ticks_for("y")
    ys_t2, _ys_minor2 = ticks_for("y2")

    out = []
    out.append('<?xml version="1.0" encoding="UTF-8"?>')
    out.append('<svg xmlns="http://www.w3.org/2000/svg" width="%smm" height="%smm"'
               % (_fmt(W), _fmt(H)))
    out.append('     viewBox="0 0 %s %s">' % (_fmt(W), _fmt(H)))
    out.append('  <rect x="0" y="0" width="%s" height="%s" fill="#ffffff"/>' % (_fmt(W), _fmt(H)))
    out.append('  <g font-family="%s" font-size="%s" fill="#222222">'
               % (font_family, _fmt(font_size)))
    if grid:
        for xv in xs_t:
            gx = sx(xv)
            out.append('    <line x1="%s" y1="%s" x2="%s" y2="%s" stroke="#e8e8e8" stroke-width="0.15"/>'
                       % (_fmt(gx), _fmt(mt), _fmt(gx), _fmt(mt + ph)))
        for yv in ys_t1:
            gy = sy1(yv)
            if gy is None:
                continue
            out.append('    <line x1="%s" y1="%s" x2="%s" y2="%s" stroke="#e8e8e8" stroke-width="0.15"/>'
                       % (_fmt(ml), _fmt(gy), _fmt(ml + pw), _fmt(gy)))
    out.append('    <line x1="%s" y1="%s" x2="%s" y2="%s" stroke="#333" stroke-width="0.3"/>'
               % (_fmt(ml), _fmt(mt + ph), _fmt(ml + pw), _fmt(mt + ph)))
    out.append('    <line x1="%s" y1="%s" x2="%s" y2="%s" stroke="#333" stroke-width="0.3"/>'
               % (_fmt(ml), _fmt(mt), _fmt(ml), _fmt(mt + ph)))
    for xv in xs_t:
        gx = sx(xv)
        out.append('    <line x1="%s" y1="%s" x2="%s" y2="%s" stroke="#333" stroke-width="0.25"/>'
                   % (_fmt(gx), _fmt(mt + ph), _fmt(gx), _fmt(mt + ph + 1.2)))
        out.append('    <text x="%s" y="%s" text-anchor="middle" font-size="%s">%s</text>'
                   % (_fmt(gx), _fmt(mt + ph + 4.0), _fmt(font_size * 0.85), _esc("%g" % xv)))
    for yv in ys_t1:
        gy = sy1(yv)
        if gy is None:
            continue
        out.append('    <line x1="%s" y1="%s" x2="%s" y2="%s" stroke="#333" stroke-width="0.25"/>'
                   % (_fmt(ml - 1.2), _fmt(gy), _fmt(ml), _fmt(gy)))
        out.append('    <text x="%s" y="%s" text-anchor="end" font-size="%s">%s</text>'
                   % (_fmt(ml - 2.0), _fmt(gy + 1.0), _fmt(font_size * 0.85), _esc("%g" % yv)))
    # 右轴（双 Y 轴）
    if rng2:
        xr = ml + pw
        out.append('    <line x1="%s" y1="%s" x2="%s" y2="%s" stroke="%s" stroke-width="0.3"/>'
                   % (_fmt(xr), _fmt(mt), _fmt(xr), _fmt(mt + ph), "#555"))
        for yv in ys_t2:
            gy = sy2(yv)
            if gy is None:
                continue
            out.append('    <line x1="%s" y1="%s" x2="%s" y2="%s" stroke="#555" stroke-width="0.25"/>'
                       % (_fmt(xr), _fmt(gy), _fmt(xr + 1.2), _fmt(gy)))
            out.append('    <text x="%s" y="%s" text-anchor="start" font-size="%s">%s</text>'
                       % (_fmt(xr + 2.0), _fmt(gy + 1.0), _fmt(font_size * 0.85), _esc("%g" % yv)))
        if y2_label:
            out.append('    <text x="%s" y="%s" text-anchor="middle" transform="rotate(90 %s %s)">%s</text>'
                       % (_fmt(xr + 12.0), _fmt(mt + ph / 2.0), _fmt(xr + 12.0),
                          _fmt(mt + ph / 2.0), _esc(y2_label)))
    total_pts = 0
    def _emit_series(items, sy, dash=""):
        """把一组序列写成 polyline；遇到断轴空档就断开成多段，不能跨空档连线。"""
        for lab, xs, ys, col in items:
            dx, dy = _decimate(xs, ys, int(pw * 3))
            runs = []
            cur = []
            for x, y in zip(dx, dy):
                if not (xmin <= x <= xmax):
                    if cur:
                        runs.append(cur)
                        cur = []
                    continue
                gx = sx(x)
                gy = sy(y)
                if gx is None or gy is None:
                    if cur:
                        runs.append(cur)
                        cur = []
                    continue
                cur.append("%s,%s" % (_fmt(gx), _fmt(gy)))
            if cur:
                runs.append(cur)
            for run in runs:
                if len(run) < 2:
                    continue
                out.append('    <polyline fill="none" stroke="%s" stroke-width="0.45"%s'
                           % (col, dash))
                out.append('              points="%s"/>' % " ".join(run))

    _emit_series(sers, sy1)
    _emit_series(sers2, sy2, dash=' stroke-dasharray="2 1"')
    if xlabel:
        out.append('    <text x="%s" y="%s" text-anchor="middle">%s</text>'
                   % (_fmt(ml + pw / 2.0), _fmt(H - 3.0), _esc(xlabel)))
    if ylabel:
        out.append('    <text x="%s" y="%s" text-anchor="middle" transform="rotate(-90 %s %s)">%s</text>'
                   % (_fmt(3.0), _fmt(mt + ph / 2.0), _fmt(3.0), _fmt(mt + ph / 2.0),
                      _esc(ylabel)))
    if title:
        out.append('    <text x="%s" y="%s" text-anchor="middle" font-size="%s">%s</text>'
                   % (_fmt(ml + pw / 2.0), _fmt(mt - 3.0), _fmt(font_size * 1.1), _esc(title)))
    legend = list(sers) + list(sers2)
    if show_legend and len(legend) > 1:
        lx = ml + pw + (y2_right or 0.0) + 3.0
        ly = mt + 3.0
        for k, (lab, _xs, _ys, col) in enumerate(legend):
            yy = ly + k * (font_size * 1.6)
            dash = "" if k < len(sers) else ' stroke-dasharray="2 1"'
            out.append('    <line x1="%s" y1="%s" x2="%s" y2="%s" stroke="%s" stroke-width="0.5"%s/>'
                       % (_fmt(lx), _fmt(yy - 1.0), _fmt(lx + 5.0), _fmt(yy - 1.0), col, dash))
            out.append('    <text x="%s" y="%s" font-size="%s">%s</text>'
                       % (_fmt(lx + 6.5), _fmt(yy), _fmt(font_size * 0.9), _esc(lab)))
    # F3 断口标记：在 x 轴上画两道斜线，读者一眼知道"这里剪掉了"
    if break_at:
        gx = ml + (segs[0][3]) + 1.5
        for k in (-0.8, 0.8):
            out.append('    <line x1="%s" y1="%s" x2="%s" y2="%s" stroke="#333" stroke-width="0.3"/>'
                       % (_fmt(gx + k), _fmt(mt + ph - 1.2), _fmt(gx - k), _fmt(mt + ph + 1.2)))
        for k in (-0.8, 0.8):
            out.append('    <line x1="%s" y1="%s" x2="%s" y2="%s" stroke="#333" stroke-width="0.3"/>'
                       % (_fmt(gx + k), _fmt(mt - 1.2), _fmt(gx - k), _fmt(mt + 1.2)))
    out.append("  </g>")
    out.append("</svg>")
    info = {"series": len(legend), "points": total_pts, "width_mm": W, "height_mm": H,
            "x_ticks": xs_t, "y_ticks": ys_t1, "y2_ticks": ys_t2,
            "dual_axis": bool(rng2), "log_x": bool(log_x), "log_y": bool(log_y)}
    return "\n".join(out) + "\n", info


def _inner_body(svg_text):
    """从 plot_svg 的输出里取出"画布内容"（不含 xml 头与最外层 svg 标签）。"""
    import re
    m = re.search(r"<rect\b.*</svg>", svg_text, re.S)
    if not m:
        raise ValueError("无法拆分单个子图的 SVG")
    # 只砍掉外层 </svg>：之前用 (.*)</g> 当分隔，会把子图自己的 </g> 也吃掉，
    # 拼出来的 SVG 标签不配对（解析报 mismatched tag）。
    return m.group(0)[:-len("</svg>")].rstrip()


def plot_grid(panels, rows=None, cols=None, width_mm=171.0, height_mm=140.0,
              gap_mm=2.0, labels="ABCDEFGH", font_family=None, font_size=9.0,
              preset=None, show_letters=True):
    """F4/F17 多面板拼版：把若干张图排成网格，每张自动带 A/B/C 角标。

    panels: [{"series": [...], "title": ..., "xlabel": ..., "ylabel": ...,
              "y2_series": ..., "log_y": bool, "inset": {...}}, ...]
    实现方式是**嵌套**：每张子图照常用 plot_svg 画在自己的 mm 坐标里，
    再整体平移到网格位置——这样坐标轴、刻度、图例的代码一份都不必改。
    """
    import math as _m
    if not panels:
        raise ValueError("没有子图")
    n = len(panels)
    cols = int(cols or min(3, n))
    rows = int(rows or _m.ceil(n / float(cols)))
    cols = max(1, cols)
    rows = max(1, rows)
    W = float(width_mm)
    H = float(height_mm)
    pw = (W - gap_mm * (cols - 1)) / cols
    ph = (H - gap_mm * (rows - 1)) / rows
    out = []
    out.append('<?xml version="1.0" encoding="UTF-8"?>')
    out.append('<svg xmlns="http://www.w3.org/2000/svg" width="%smm" height="%smm"'
               % (_fmt(W), _fmt(H)))
    out.append('     viewBox="0 0 %s %s">' % (_fmt(W), _fmt(H)))
    out.append('  <rect x="0" y="0" width="%s" height="%s" fill="#ffffff"/>' % (_fmt(W), _fmt(H)))
    placed = 0
    for i, p in enumerate(panels[:rows * cols]):
        r = i // cols
        c = i % cols
        x = c * (pw + gap_mm)
        y = r * (ph + gap_mm)
        body, _info = plot_svg(
            p.get("series") or [], title=p.get("title", ""),
            xlabel=p.get("xlabel", ""), ylabel=p.get("ylabel", ""),
            width_mm=pw, height_mm=ph,
            font_family=font_family or FONT_STACK, font_size=font_size,
            show_legend=p.get("show_legend", True),
            grid=p.get("grid", True),
            y2_series=p.get("y2_series"), y2_label=p.get("y2_label", ""),
            log_x=bool(p.get("log_x")), log_y=bool(p.get("log_y")),
            x_range=p.get("x_range"), y_range=p.get("y_range"))
        inner = _inner_body(body)
        out.append('  <g transform="translate(%s,%s)">' % (_fmt(x), _fmt(y)))
        out.append(inner)
        out.append("  </g>")
        if show_letters and i < len(labels):
            out.append('  <text x="%s" y="%s" font-family="%s" font-size="%s"'
                       % (_fmt(x + 1.5), _fmt(y + 4.0), font_family or FONT_STACK,
                          _fmt(font_size * 1.25)))
            out.append('        font-weight="bold">%s</text>' % _esc(labels[i]))
        placed += 1
    out.append("</svg>")
    info = {"panels": placed, "rows": rows, "cols": cols,
            "panel_w_mm": pw, "panel_h_mm": ph,
            "width_mm": W, "height_mm": H}
    return "\n".join(out) + "\n", info
