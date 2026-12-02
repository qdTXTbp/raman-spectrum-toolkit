# -*- coding: utf-8 -*-
"""A11 原位序列：逐帧跟踪同一个反射，量峰位与半高宽随温度的变化。

合成序列按"热膨胀 + 展宽"造（中心 26.64 − 0.00055·(T−25)，半宽 0.18 + 0.00012·(T−25)），
所以能判对错：位置要误差 <0.05°、单调下降，半宽要单调上升。
"""
import io
import math
import os
import random
import sys
import tempfile
import contextlib

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import xrdlib as X   # noqa: E402
import jws2csv as J  # noqa: E402

ok = [0, 0]


def check(label, cond, extra=""):
    if cond:
        ok[0] += 1
        print("  [OK] %s %s" % (label, extra))
    else:
        ok[1] += 1
        print("  [FAIL] %s %s" % (label, extra))


random.seed(3)
XS = [20.0 + 0.02 * i for i in range(1500)]


def frame(t, c=None, w=None):
    cc = 26.64 - 0.00055 * (t - 25) if c is None else c
    ww = 0.18 + 0.00012 * (t - 25) if w is None else w
    ys = []
    for x in XS:
        v = 20.0 + 600 * math.exp(-((x - cc) ** 2) / (2 * (ww / 2.355) ** 2))
        ys.append(v + random.gauss(0, 2.0))
    return cc, ww, ys


print("=== 单帧跟踪 ===")
c0, w0, y0 = frame(25)
r0 = X.track_peak(XS, y0, 26.6, window=1.2)
check("峰位还原 <0.02°", abs(r0["center"] - c0) < 0.02, "%.4f" % r0["center"])
check("半高宽还原 <0.02°", abs(r0["fwhm"] - w0) < 0.02, "%.4f" % r0["fwhm"])
check("拟合给出了误差", r0["center_err"] > 0 and r0["fwhm_err"] > 0)

try:
    X.track_peak(XS, y0, 45.0, window=0.5)
    check("窗口里没峰要报错", False)
except ValueError:
    check("窗口里没峰要报错", True)

print("=== 序列 ===")
TEMPS = (25, 200, 400, 600, 800)
frames, truth = [], []
for t in TEMPS:
    cc, ww, ys = frame(t)
    frames.append((t, XS, ys))
    truth.append((t, cc, ww))
rows = X.sequence_track(frames, 26.6, window=1.2)
check("每帧都有结果", all("error" not in r for r in rows), len(rows))
_err = [abs(r["center"] - tr[1]) for r, tr in zip(rows, truth) if "error" not in r]
check("峰位误差都 <0.05°", max(_err) < 0.05, "最大 %.4f" % max(_err))
_centers = [r["center"] for r in rows if "error" not in r]
check("峰位随温度单调下降", all(_centers[i] > _centers[i + 1] for i in range(len(_centers) - 1)))
_widths = [r["fwhm"] for r in rows if "error" not in r]
check("半高宽随温度上升", all(_widths[i] < _widths[i + 1] for i in range(len(_widths) - 1)),
      "%.3f → %.3f" % (_widths[0], _widths[-1]))

print("=== 命令行 ===")
tmp = tempfile.mkdtemp(prefix="ser_")
for t in (25, 400, 800):
    cc, ww, ys = frame(t)
    p = os.path.join(tmp, "T%d.csv" % t)
    with open(p, "w", encoding="utf-8") as fh:
        fh.write("2theta,intensity\n")
        for x, y in zip(XS, ys):
            fh.write("%.3f,%.2f\n" % (x, y))


def run(args):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = J._cli(args)
    return rc, buf.getvalue()


rc, out = run(["--xrd-series", tmp, "--series-peak", "26.6", "--series-window", "1.2"])
check("--xrd-series 正常退出", rc == 0)
check("按文件名里的温度排序", out.index("25") < out.index("800"))
check("给出了峰位变化量", "Δ=" in out, [l for l in out.splitlines() if "Δ" in l][-1][:40])
rc2, out2 = run(["--xrd-series", tmp])
check("不给 --series-peak 时明确报错", rc2 != 0 or "series-peak" in out2)

print("\n原位序列自测：通过 %d 项，失败 %d 项" % (ok[0], ok[1]))
sys.exit(1 if ok[1] else 0)
