# -*- coding: utf-8 -*-
"""E13 数据清洗：SG 平滑 / 裁剪 / 重采样 / 串成一条链。"""
import math
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import speclib as S   # noqa: E402
import rsapi          # noqa: E402

ok = [0, 0]


def check(label, cond, extra=""):
    if cond:
        ok[0] += 1
        print("  [OK] %s %s" % (label, extra))
    else:
        ok[1] += 1
        print("  [FAIL] %s %s" % (label, extra))


def _sigma(ys):
    d = [ys[i + 1] - ys[i] for i in range(len(ys) - 1)]
    return math.sqrt(sum(v * v for v in d) / (2 * len(d)))


random.seed(7)
XS = [400.0 + i * 0.5 for i in range(801)]
TRUE = [10 * math.exp(-0.5 * ((x - 550) / 6.0) ** 2) for x in XS]
NOISY = [TRUE[i] + random.gauss(0, 1.0) for i in range(len(TRUE))]

print("=== SG 平滑 ===")
sm = S.savitzky_golay(NOISY, window=11, order=2)
check("噪声降到 60% 以下", _sigma(sm) < _sigma(NOISY) * 0.6,
      "%.1f%%" % (100 * _sigma(sm) / _sigma(NOISY)))
check("峰高保留 90% 以上", max(sm) > max(TRUE) * 0.9, "%.2f" % max(sm))
i_true = max(range(len(TRUE)), key=lambda k: TRUE[k])
i_sm = max(range(len(sm)), key=lambda k: sm[k])
check("峰位不漂（±1 点）", abs(i_true - i_sm) <= 1, abs(i_true - i_sm))
check("长度不变", len(sm) == len(NOISY))

print("=== 端点 ===")
flat = [5.0] * 101
check("常数序列仍是常数", max(abs(v - 5.0) for v in S.savitzky_golay(flat, 9, 2)) < 1e-9)
lin = [float(i) for i in range(101)]
check("线性序列平滑后不变（含端点）",
      max(abs(S.savitzky_golay(lin, 9, 2)[i] - lin[i]) for i in range(101)) < 1e-6)

print("=== 裁剪与重采样 ===")
tx, ty = S.trim(XS, NOISY, lo=450, hi=650)
check("裁剪后都在区间内", min(tx) >= 450 and max(tx) <= 650)
check("点数正确", len(tx) == 401, len(tx))
_bad = False
try:
    S.trim(XS, NOISY, lo=5000, hi=6000)
except ValueError:
    _bad = True
check("区间外无点报错", _bad)
gx, gy = S.resample_linear(XS, NOISY, step=1.0, lo=400, hi=800)
check("步长正确", abs((gx[1] - gx[0]) - 1.0) < 1e-9)
check("覆盖 400–800", abs(gx[0] - 400) < 1e-9 and abs(gx[-1] - 800) < 1e-9)

print("=== clean() 串链 ===")
sp = rsapi.Spectrum(XS, NOISY, name="noisy")
sp.y[300] += 40.0
out = rsapi.clean(sp, despine_sigma=4.0, smooth=11,
                   trim_range=(450, 650), resample_step=1.0)
check("尖刺被去掉", abs(out.y[min(range(len(out.y)), key=lambda k: abs(out.x[k] - 550))]) < 20)
check("区间被裁到 450–650", min(out.x) >= 450 and max(out.x) <= 650)
check("步长变成 1", abs((out.x[1] - out.x[0]) - 1.0) < 1e-9)
check("meta 里记了每一步",
      out.meta.get("clean") == ["despine(4)", "sg(11,2)", "trim(450,650)", "resample(1)"],
      out.meta.get("clean"))
check("原对象没被改", len(sp.x) == 801 and abs(sp.x[1] - sp.x[0] - 0.5) < 1e-9)

print("\n清洗自测：通过 %d 项，失败 %d 项" % (ok[0], ok[1]))
sys.exit(1 if ok[1] else 0)