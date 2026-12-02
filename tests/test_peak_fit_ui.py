# -*- coding: utf-8 -*-
"""分峰对话框的界面层自测：入口存在、拟合可跑、叠图序列正确、文本表可读。

只测逻辑（不点鼠标）：compute_peak_fit 是界面的核心，open_peak_fit 只是它的壳。
"""
import os
import sys
import math
import random

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import tkinter as tk
import jws2csv as J
import speclib as S

ok = [0, 0]


def check(label, cond, extra=""):
    if cond:
        ok[0] += 1
        print("  [OK] %s %s" % (label, extra))
    else:
        ok[1] += 1
        print("  [FAIL] %s %s" % (label, extra))


TRUE = [dict(center=1000.0, height=100.0, fwhm=12.0, eta=0.5),
        dict(center=1022.0, height=70.0, fwhm=16.0, eta=0.4),
        dict(center=1050.0, height=45.0, fwhm=20.0, eta=0.6)]
XS = [950.0 + 0.2 * i for i in range(600)]
YS = S.model_curve(XS, TRUE)
random.seed(4)
YS = [v + 20.0 + random.gauss(0, 1.0) for v in YS]


def fake_mainloop(self):
    app = self
    app.update()
    check("有分峰入口方法", hasattr(app, "open_peak_fit"))
    check("有 compute_peak_fit", hasattr(app, "compute_peak_fit"))

    # 分析页里应能看到这张卡片（按文字找）
    texts = []
    def walk(w):
        for c in w.winfo_children():
            try:
                texts.append(str(c.cget("text")))
            except Exception:
                pass
            walk(c)
    walk(app)
    check("分析页出现“分峰与不确定度…”入口",
          any("分峰" in t for t in texts))

    app._last_draw = ([("demo", XS, YS, "#123456")], "demo",
                      "Raman shift (cm-1)", "Intensity")
    res, series, txt = app.compute_peak_fit(XS, YS, 980.0, 1070.0, max_peaks=6)
    r = res["result"]
    check("识别出 3 个峰", len(r["peaks"]) == 3, len(r["peaks"]))
    check("R² > 0.99", r["r2"] > 0.99, "%.4f" % r["r2"])
    check("中心还原到 0.2 以内",
          all(abs(r["peaks"][i]["center"] - TRUE[i]["center"]) < 0.2 for i in range(3)),
          [round(q["center"], 2) for q in r["peaks"]])
    check("每个峰都有误差",
          all(q["center_err"] > 0 and q["area_err"] > 0 for q in r["peaks"]))
    check("叠图序列 = 原谱 + 拟合 + 3 分峰", len(series) == 5, len(series))
    check("分峰曲线与原谱同长",
          all(len(s[2]) == len(res["xs"]) for s in series[2:]))
    check("文本表含 ± 与 R²", ("±" in txt) and ("R²" in txt))
    band = getattr(app, "_fit_band", None)
    check("算出了置信带", bool(band) and len(band[0]) == len(res["xs"]),
          len(band[0]) if band else 0)
    check("带宽是有限正数", bool(band) and (band[2][len(band[1]) // 2]
                                          > band[1][len(band[1]) // 2]))
    check("文本里报了曲线自身 ±1σ", "±1σ" in txt)
    check("原始谱仍在叠图里（第一条）", series[0][0] == "demo")
    check("背景也被报出来", "背景" in txt)

    # 越界区间应报错而不是崩
    try:
        app.compute_peak_fit(XS, YS, 5000.0, 6000.0)
        check("空区间会报错", False)
    except Exception as exc:  # noqa: BLE001
        check("空区间会报错", "区间" in str(exc) or "点" in str(exc), type(exc).__name__)

    app.destroy()


tk.Tk.mainloop = fake_mainloop
J._run_gui()
print("\n分峰界面自测：通过 %d 项，失败 %d 项" % (ok[0], ok[1]))
sys.exit(1 if ok[1] else 0)
