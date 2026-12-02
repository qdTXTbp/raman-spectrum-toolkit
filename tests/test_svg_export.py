# -*- coding: utf-8 -*-
"""F12 矢量导出：SVG 结构、尺寸、抽稀、图例文本，以及界面接线。

判据都是能解析验证的：XML 能解析、width/height 是 mm、图例是 <text>（可编辑）、
坐标不越界、抽稀后尖峰不被削平。
"""
import math
import os
import sys
import tempfile
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import svgkit as SG   # noqa: E402

ok = [0, 0]


def check(label, cond, extra=""):
    if cond:
        ok[0] += 1
        print("  [OK] %s %s" % (label, extra))
    else:
        ok[1] += 1
        print("  [FAIL] %s %s" % (label, extra))


NS = {"s": "http://www.w3.org/2000/svg"}
xs = [400.0 + i for i in range(1200)]
s1 = [100 * math.exp(-((x - 900) ** 2) / (2 * 8 ** 2)) + 5 for x in xs]
s2 = [60 * math.exp(-((x - 1100) ** 2) / (2 * 12 ** 2)) + 2 for x in xs]

print("=== 结构与尺寸 ===")
svg, info = SG.plot_svg([("样品 A", xs, s1, "#c0392b"), ("样品 B", xs, s2, "#1a5fb4")],
                        title="拉曼对照", xlabel="Raman shift (cm-1)", ylabel="Intensity",
                        width_mm=171.0, height_mm=120.0)
root = ET.fromstring(svg)
check("能解析为 SVG", root.tag.endswith("svg"))
check("宽度 171mm（期刊双栏）", root.get("width") == "171mm")
check("viewBox 与尺寸一致", root.get("viewBox") == "0 0 171 120")

polys = root.findall(".//s:polyline", NS)
texts = [t.text or "" for t in root.findall(".//s:text", NS)]
check("每条曲线一个 polyline", len(polys) == 2, len(polys))
check("轴标签是文本", "Raman shift (cm-1)" in texts and "Intensity" in texts)
check("标题是文本", "拉曼对照" in texts)
check("图例是文本（可在 Illustrator 里改字）", "样品 A" in texts and "样品 B" in texts)

_bad = 0
for _p in polys:
    for _pair in _p.get("points").split():
        for _v in _pair.split(","):
            if not -0.01 <= float(_v) <= 171.01:
                _bad += 1
check("所有坐标都在画布内", _bad == 0, _bad)

print("=== 抽稀 ===")
check("点被抽稀（不是原样 2400 点）", info["points"] < 2400, info["points"])
_peak_y = min(float(_pair.split(",")[1]) for _pair in polys[0].get("points").split())
check("尖峰没被削平", _peak_y < 30, "最高点 y=%.1f" % _peak_y)

print("=== 单条曲线 ===")
svg2, _ = SG.plot_svg([("only", xs, s1, "#333")], xlabel="x")
check("单条曲线不画图例", "only" not in svg2)
check("单条曲线仍能解析", ET.fromstring(svg2) is not None)

print("=== 刻度 ===")
ticks, step = SG.nice_ticks(0.0, 100.0, 5)
check("步长是 1/2/5×10^k", step in (10.0, 20.0, 25.0, 50.0), step)
check("刻度不越界", all(-1e-9 <= t <= 100 + 1e-9 for t in ticks))

print("=== F1 双 Y 轴 / F5 对数轴 ===")
_y1c = [100.0] * len(xs)
_y2 = [1000.0 + 500.0 * math.sin(i / 12.0) for i in range(len(xs))]
_svg, _info = SG.plot_svg([("强度", xs, _y1c, "#c0392b")],
                          y2_series=[("透过率", xs, _y2, "#1a5fb4")],
                          ylabel="Intensity", y2_label="Transmittance (%)", xlabel="x")
_root = ET.fromstring(_svg)
_texts = [t.text or "" for t in _root.findall(".//s:text", NS)]
_polys = _root.findall(".//s:polyline", NS)
check("双轴：两条曲线", len(_polys) == 2, len(_polys))
check("双轴：右轴标签在图上", "Transmittance (%)" in _texts)
check("双轴：两套刻度各按自己的量纲",
      max(_info["y_ticks"]) < min(_info["y2_ticks"]),
      (max(_info["y_ticks"]), min(_info["y2_ticks"])))
_right_y = [float(q.split(",")[1]) for q in _polys[1].get("points").split()]
check("双轴：右轴曲线按右轴缩放（有起伏且在画布内）",
      max(_right_y) - min(_right_y) > 5 and min(_right_y) > 6 and max(_right_y) < 112)

_dec = [1.0, 10.0, 100.0, 1000.0]
_svg, _info = SG.plot_svg([("计数", xs[:4], _dec, "#333")], log_y=True, xlabel="x")
_root = ET.fromstring(_svg)
_pts = sorted(tuple(float(v) for v in q.split(","))
               for q in _root.findall(".//s:polyline", NS)[0].get("points").split())
_d1 = _pts[1][1] - _pts[0][1]
_d2 = _pts[2][1] - _pts[1][1]
check("对数 Y：每十倍等距", abs(_d1 - _d2) < 0.01, "%.3f vs %.3f" % (_d1, _d2))

_mix = [1.0, 10.0, 0.0, -5.0, 100.0]
_svg, _ = SG.plot_svg([("m", [0, 1, 2, 3, 4], _mix, "#333")], log_y=True, xlabel="x")
check("对数轴遇到 0 / 负数也不崩", _svg.endswith("</svg>\n"))
check("对数轴不产生 NaN 坐标", "nan" not in _svg.lower() and "inf" not in _svg.lower())
print("=== F4/F17 多面板拼版 ===")
_panels = [{"series": [("a", xs, s1, "#c0392b")], "title": "P%d" % i,
            "xlabel": "x", "ylabel": "y"} for i in range(4)]
_gsvg, _ginfo = SG.plot_grid(_panels, cols=2, width_mm=171, height_mm=140)
_groot = ET.fromstring(_gsvg)
check("拼版可解析", _groot.tag.endswith("svg"))
check("四张子图 / 2×2", _ginfo["panels"] == 4 and _ginfo["rows"] == 2)
_gtrans = [g for g in _groot.findall(".//s:g", NS)
           if (g.get("transform") or "").startswith("translate")]
check("每张子图一个平移组", len(_gtrans) == 4, len(_gtrans))
_gtexts = [t.text or "" for t in _groot.findall(".//s:text", NS)]
check("角标 A–D 都在", all(k in _gtexts for k in "ABCD"))
check("子图宽度 = (171−2)/2", abs(_ginfo["panel_w_mm"] - 84.5) < 1e-9,
      _ginfo["panel_w_mm"])
check("1×1 也能用", SG.plot_grid([_panels[0]], cols=1, width_mm=83, height_mm=62)[1]["panels"] == 1)
print("=== F3 断轴 ===")
_bx = [400.0 + i * 2 for i in range(801)]
_by = [100 * math.exp(-((x - 450) ** 2) / (2 * 20 ** 2))
       + 80 * math.exp(-((x - 1700) ** 2) / (2 * 25 ** 2)) for x in _bx]
_svg, _info = SG.plot_svg([("谱", _bx, _by, "#c0392b")], xlabel="x", ylabel="y",
                          break_at=(600.0, 1500.0), width_mm=171, height_mm=90)
_root = ET.fromstring(_svg)
_polys = _root.findall(".//s:polyline", NS)
check("断轴：曲线被切成两段", len(_polys) == 2, len(_polys))
check("断轴：刻度不落在空档里",
      not any(600.0 < t < 1500.0 for t in _info["x_ticks"]),
      [t for t in _info["x_ticks"]][:4])
_lm = max(float(q.split(",")[0]) for q in _polys[0].get("points").split())
_rm = min(float(q.split(",")[0]) for q in _polys[1].get("points").split())
check("断轴：两段之间留有间隙", _rm - _lm > 1.0, "%.2f mm" % (_rm - _lm))
_lines = _root.findall(".//s:line", NS)
_marks = [l for l in _lines
          if 0.3 < abs(float(l.get("x1")) - float(l.get("x2"))) < 2.5
          and abs(float(l.get("y1")) - float(l.get("y2"))) > 1.5]
check("断轴：轴线上有断口斜线", len(_marks) >= 2, len(_marks))
_raised = False
try:
    SG.plot_svg([("a", _bx, _by, "#333")], break_at=(1500.0, 600.0))
except ValueError:
    _raised = True
check("断轴：左右颠倒会报错", _raised)
print("=== 界面接线 ===")
import tkinter as tk   # noqa: E402
import jws2csv as J    # noqa: E402


def fake_mainloop(self):
    app = self
    app.update()
    check("有 save_preview_svg", hasattr(app, "save_preview_svg"))
    _texts = []

    def collect(w):
        for c in w.winfo_children():
            try:
                _texts.append(str(c.cget("text")))
            except Exception:      # noqa: BLE001
                pass
            collect(c)
    collect(app)
    check("视图条上有 保存为 SVG", "保存为 SVG" in _texts)
    check("默认双栏尺寸", app._svg_width_mm == 171.0, app._svg_width_mm)

    app._last_draw = ([("demo", xs, s1, "#c0392b")], "demo", "x", "y")
    _svg, _info = SG.plot_svg(app._last_draw[0], title="demo", xlabel="x",
                              width_mm=app._svg_width_mm, height_mm=app._svg_height_mm)
    _p = os.path.join(tempfile.mkdtemp(prefix="svg_"), "图.svg")
    with open(_p, "w", encoding="utf-8") as fh:
        fh.write(_svg)
    check("落盘后能解析", ET.fromstring(open(_p, encoding="utf-8").read()).tag.endswith("svg"))
    check("文件非空", os.path.getsize(_p) > 500, os.path.getsize(_p))
    app.destroy()


tk.Tk.mainloop = fake_mainloop
J._run_gui()


print("=== F13 尺寸模板 / F14 配色 / F15 字体 / F16 图注 ===")
for _name, _w in (("单栏", 83.0), ("双栏", 171.0), ("全页", 171.0), ("方形", 120.0)):
    _svg, _info = SG.plot_svg([("A", xs, s1, "#111")], preset=_name, xlabel="x")
    check("%s 宽度 %.0f mm" % (_name, _w), _info["width_mm"] == _w, _info["width_mm"])
check("单栏字号小于双栏",
      SG.PRESETS["单栏"]["font_size"] < SG.PRESETS["双栏"]["font_size"])

_three = [("A", xs, s1, "#111"), ("B", xs, s1, "#222"), ("C", xs, s1, "#333")]
_svg, _ = SG.plot_svg(_three, preset="双栏", palette=SG.OKABE_ITO, xlabel="x")
_root = ET.fromstring(_svg)
_cols = [p.get("stroke") for p in _root.findall(".//s:polyline", NS)]
check("换成了 Okabe–Ito 前 3 色", _cols == SG.OKABE_ITO[:3], _cols)
check("字体栈同时含中英字体",
      "Times New Roman" in SG.FONT_STACK and "SimSun" in SG.FONT_STACK)

_cap = SG.caption(["样品 A", "样品 B"], xlabel="Raman shift (cm-1)", ylabel="Intensity",
                  title="对照图", index=1)
check("图注含图号/标题/曲线/轴",
      all(k in _cap for k in ("图 1", "对照图", "样品 A", "Raman shift", "Intensity")))

print("=== 界面接线 ===")
import tkinter as tk   # noqa: E402
import jws2csv as J    # noqa: E402


def _walk(w, out):
    for c in w.winfo_children():
        out.append(c)
        _walk(c, out)
    return out


def fake_mainloop(self):
    app = self
    app.update()
    check("有 save_preview_svg", hasattr(app, "save_preview_svg"))
    _texts = []

    def collect(w):
        for c in w.winfo_children():
            try:
                _texts.append(str(c.cget("text")))
            except Exception:      # noqa: BLE001
                pass
            collect(c)
    collect(app)
    check("视图条上有 保存为 SVG", "保存为 SVG" in _texts)
    check("默认模板是双栏", app._svg_preset == "双栏", app._svg_preset)

    app._last_draw = ([("demo", xs, s1, "#c0392b")], "demo", "x", "y")
    app.save_preview_svg()
    app.update()
    _tops = [w for w in app.winfo_children() if isinstance(w, tk.Toplevel)]
    check("弹出导出对话框", len(_tops) >= 1, len(_tops))
    if _tops:
        _ws = _walk(_tops[-1], [])
        _combos = [w for w in _ws if w.winfo_class() == "TCombobox"]
        check("有尺寸模板下拉且四个选项",
              len(_combos) == 1 and len(_combos[0].cget("values")) == 4,
              list(_combos[0].cget("values")) if _combos else 0)
        # 对话框里现在有多个输入框（断轴两个端点 + 图注），按内容找而不是按位置找
        _ents = [w for w in _ws if w.winfo_class() == "TEntry"]
        _cap_ent = [w for w in _ents if "曲线" in w.get()]
        check("图注预填了内容", bool(_cap_ent),
              (_cap_ent[0].get()[:24] if _cap_ent else "没找到图注框"))
        check("有断轴两个输入框", len(_ents) >= 3, len(_ents))
        _tops[-1].destroy()
    app.destroy()


tk.Tk.mainloop = fake_mainloop
J._run_gui()

print("\nSVG 导出自测：通过 %d 项，失败 %d 项" % (ok[0], ok[1]))
sys.exit(1 if ok[1] else 0)