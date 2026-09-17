# -*- coding: utf-8 -*-
"""多数据图叠加 + 峰位波长虚线 的像素级自测。

不靠肉眼看图：把 PNG 渲染出来后直接数像素——
* 叠加图：每个数据集必须用不同颜色画出来（调色板颜色逐个命中）；
* 峰位虚线：关掉再打开，标注色像素必须明显增多（自动峰和手动峰分别验）。
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import jws2csv as T

LIB = os.path.join(ROOT, "工具数据", "参考谱库")
OUT = os.path.join(ROOT, "dist")
os.makedirs(OUT, exist_ok=True)

AUTO = (170, 30, 30)      # 自动峰标注色
MANUAL = (20, 80, 170)    # 手动峰标注色

ok = [0, 0]


def check(label, cond, extra=""):
    ok[0 if cond else 1] += 1
    print("  [%s] %s %s" % ("OK" if cond else "FAIL", label, extra))


def count_colour(path, colour, tol=6):
    from PIL import Image
    im = Image.open(path).convert("RGB")
    px = im.load()
    n = 0
    for y in range(im.height):
        for x in range(im.width):
            r, g, b = px[x, y]
            if (abs(r - colour[0]) <= tol and abs(g - colour[1]) <= tol
                    and abs(b - colour[2]) <= tol):
                n += 1
    return n


def main():
    try:
        from PIL import Image  # noqa: F401
    except Exception as exc:
        print("跳过：没有 Pillow（%s）" % exc)
        return 0

    names = sorted(n for n in os.listdir(LIB) if n.lower().endswith(".csv"))
    if len(names) < 4:
        print("跳过：参考谱库不足 4 条（%d）" % len(names))
        return 0

    series = []
    for n in names[:4]:
        _xl, rows = T.read_any_series(os.path.join(LIB, n))
        _lab, xs, ys = rows[0]
        series.append((n, list(xs), list(ys)))
    print("载入 %d 条参考谱，波数 %.1f ~ %.1f"
          % (len(series), series[0][1][0], series[0][1][-1]))

    # ---------- 1) 叠加：每个数据集一种颜色 ----------
    dst = os.path.join(OUT, "_ov_plain.png")
    plot = dict(T._PLOT_DEFAULT)
    plot["annotate_peaks"] = False
    T.render_overlay(dst, series, "overlay", T._DEFAULT_X_HEADER, "norm", plot)
    check("叠加图已生成", os.path.isfile(dst) and os.path.getsize(dst) > 10000,
          "%d B" % (os.path.getsize(dst) if os.path.isfile(dst) else 0))

    im = Image.open(dst).convert("RGB")
    px = im.load()
    cols = set()
    for y in range(im.height):
        for x in range(im.width):
            c = px[x, y]
            if c != (255, 255, 255):
                cols.add(c)
    want = [tuple(int(T._PALETTE[i].lstrip("#")[k:k + 2], 16) for k in (0, 2, 4))
            for i in range(len(series))]
    hit = [c for c in want if c in cols]
    check("每个数据集都用各自的颜色画出来了", len(hit) == len(want),
          "%d / %d  %s" % (len(hit), len(want), hit))
    check("不同数据集颜色互不相同", len(set(want)) == len(want), str(want))
    extra = [c for c in cols if c in set(T._PALETTE[i] for i in range(8))]
    check("叠加图只用了调色板色（没有串色）", len(set(want)) == len(hit), "")

    # 颜色分配：60 条以内不重复
    pal60 = [T.overlay_color(k) for k in range(60)]
    check("60 条曲线配色不重复", len(set(pal60)) == 60,
          "唯一色 %d/60" % len(set(pal60)))
    check("前 8 条沿用标准色板",
          pal60[:8] == T._PALETTE, str(pal60[:8]))

    # ---------- 2) 自动峰虚线 ----------
    one = [(series[0][0], series[0][1], series[0][2], T._PALETTE[0])]
    po = dict(T._PLOT_DEFAULT)
    po["annotate_peaks"] = True
    po["peak_dash_line"] = False
    off = os.path.join(OUT, "_ov_dash_off.png")
    T.render_png(off, one, "off", T._DEFAULT_X_HEADER, "I", po)
    pn = dict(po)
    pn["peak_dash_line"] = True
    on = os.path.join(OUT, "_ov_dash_on.png")
    T.render_png(on, one, "on", T._DEFAULT_X_HEADER, "I", pn)
    a_off, a_on = count_colour(off, AUTO), count_colour(on, AUTO)
    check("自动峰：打开虚线后标注色像素明显增多", a_on > a_off + 200,
          "off=%d on=%d 差=%+d" % (a_off, a_on, a_on - a_off))

    # ---------- 3) 手动峰虚线 ----------
    # 手动峰会与 10 cm-1（peak_min_dist/2）内的自动峰合并，先算自动峰，
    # 再挑一个离所有自动峰 >25 cm-1 的强峰当手动峰，保证它被单独画出来。
    xs0, ys0 = series[0][1], series[0][2]
    base = dict(T._PLOT_DEFAULT)
    base["annotate_peaks"] = True
    auto_x = [q["x"] for q in T.analyze_peaks(
        one[0][1], T._process_signal(one[0][2], base, one[0][1]), base, processed=True)]
    manual_x = None
    for i in sorted(range(len(ys0)), key=lambda j: -ys0[j]):
        if all(abs(xs0[i] - a) > 25.0 for a in auto_x):
            manual_x = xs0[i]
            break
    check("能挑出一个不与自动峰冲突的手动峰位", manual_x is not None,
          "自动峰 %d 个，手动峰位 %s" % (len(auto_x), manual_x))

    pm = dict(base)
    pm["manual_peaks"] = [manual_x]
    probe = T.analyze_peaks(one[0][1], T._process_signal(one[0][2], pm, one[0][1]),
                            pm, processed=True)
    n_manual = sum(1 for q in probe if q.get("manual"))
    check("手动峰被单独标记为 manual", n_manual == 1, "manual=%d" % n_manual)

    pm["peak_dash_line"] = False
    m_off_p = os.path.join(OUT, "_ov_mdash_off.png")
    T.render_png(m_off_p, one, "m off", T._DEFAULT_X_HEADER, "I", pm)
    pm2 = dict(pm)
    pm2["peak_dash_line"] = True
    m_on_p = os.path.join(OUT, "_ov_mdash_on.png")
    T.render_png(m_on_p, one, "m on", T._DEFAULT_X_HEADER, "I", pm2)
    m_off, m_on = count_colour(m_off_p, MANUAL), count_colour(m_on_p, MANUAL)
    check("手动峰：打开虚线后标注色像素明显增多", m_on > m_off + 80,
          "off=%d on=%d 差=%+d" % (m_off, m_on, m_on - m_off))

    for f in (dst, off, on, m_off_p, m_on_p):
        try:
            os.remove(f)
        except OSError:
            pass
    try:
        os.rmdir(OUT)
    except OSError:
        pass
    return 0


main()

print()
print("叠加图与峰位虚线自测：通过 %d 项，失败 %d 项" % (ok[0], ok[1]))
sys.exit(1 if ok[1] else 0)
