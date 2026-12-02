# -*- coding: utf-8 -*-
"""E18 批量对齐 / E17 内标归一。

两个符号坑都记在这里：
· xcorr_shift 的 shift 是"y2 相对 y1 偏了多少"，修正量要取负，否则越修越偏；
· 拿它返回的字典当数字用会直接 TypeError（它返回 {"shift","corr","grid_step"}）。
"""
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import speclib as S   # noqa: E402

ok = [0, 0]


def check(label, cond, extra=""):
    if cond:
        ok[0] += 1
        print("  [OK] %s %s" % (label, extra))
    else:
        ok[1] += 1
        print("  [FAIL] %s %s" % (label, extra))


def _gauss(xs, c, w, a):
    return [a * math.exp(-0.5 * ((x - c) / w) ** 2) for x in xs]


XS = [400.0 + i for i in range(601)]
PEAKS = ((500.0, 8.0, 10.0), (560.0, 6.0, 6.0), (620.0, 10.0, 4.0))


def synth(dx=0.0, amp=1.0):
    y = [0.0] * len(XS)
    for c, w, a in PEAKS:
        g = _gauss(XS, c + dx, w, a * amp)
        y = [y[i] + g[i] for i in range(len(XS))]
    return y


base = synth()

print("=== E18 已知位移能否找回 ===")
series = [(XS, base), (XS, synth(2.0)), (XS, synth(-3.0)), (XS, synth(0.5, 0.8))]
shifts, aligned = S.align_shifts(series)
check("参考谱修正量为 0", abs(shifts[0]) < 1e-9)
check("+2 的谱修正量约 -2", abs(shifts[1] + 2.0) < 0.6, "%.2f" % shifts[1])
check("-3 的谱修正量约 +3", abs(shifts[2] - 3.0) < 0.6, "%.2f" % shifts[2])
check("+0.5 的谱修正量约 -0.5", abs(shifts[3] + 0.5) < 0.8, "%.2f" % shifts[3])


def peak_pos(x, y):
    return x[max(range(len(y)), key=lambda k: y[k])]


pos = [peak_pos(x, y) for x, y in aligned]
check("对齐后主峰落在同一位置（±1.5）", max(pos) - min(pos) < 1.5,
      "%.1f" % (max(pos) - min(pos)))
check("对齐不会改动点数", all(len(x) == len(XS) for x, _ in aligned))

print("=== E17 内标归一 ===")
a1 = base
a2 = [v * 4.0 for v in base]
f1 = S.band_factor(XS, a1, 615.0, 625.0, mode="height")
f2 = S.band_factor(XS, a2, 615.0, 625.0, mode="height")
check("第二条内标是第一条的 4 倍", abs(f2["value"] / f1["value"] - 4.0) < 0.01,
      "%.3f" % (f2["value"] / f1["value"]))
n1 = [v * f1["factor"] for v in a1]
n2 = [v * f2["factor"] for v in a2]
check("归一后内标都等于 1",
      abs(max(n1[215:226]) - 1.0) < 0.01 and abs(max(n2[215:226]) - 1.0) < 0.01)
check("归一后两条谱一致", max(abs(n1[i] - n2[i]) for i in range(len(n1))) < 0.02)

fa = S.band_factor(XS, a2, 450.0, 650.0, mode="area")
check("面积法因子为正", fa["factor"] > 0)
check("面积值大于高度值（量级合理）", fa["value"] > f2["value"])
check("点数统计正确", fa["n"] == 201, fa["n"])

print("=== 边界 ===")
_b1 = False
try:
    S.band_factor(XS, a1, 5000.0, 6000.0)
except ValueError:
    _b1 = True
check("区间没点时报错", _b1)
_b2 = False
try:
    S.band_factor(XS, [0.0] * len(XS), 450.0, 650.0)
except ValueError:
    _b2 = True
check("区间全零时报错", _b2)
check("空输入返回空", S.align_shifts([]) == ([], []))

print("\n对齐/归一自测：通过 %d 项，失败 %d 项" % (ok[0], ok[1]))
sys.exit(1 if ok[1] else 0)