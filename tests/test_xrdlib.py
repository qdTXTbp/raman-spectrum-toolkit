# -*- coding: utf-8 -*-
"""XRD 峰形与尺寸的自测：Scherrer / W–H / Caglioti / 仪器展宽扣除。

判据全部可反算：先按物理公式造峰，再用同样的公式解回来。
"""
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import xrdlib as X   # noqa: E402

ok = [0, 0]


def check(label, cond, extra=""):
    if cond:
        ok[0] += 1
        print("  [OK] %s %s" % (label, extra))
    else:
        ok[1] += 1
        print("  [FAIL] %s %s" % (label, extra))


LAM = 1.5406

print("=== Scherrer ===")
# 已知 50 nm、2θ=28.44°：反推峰宽应当能还原尺寸
D = 50.0
TTH = 28.44
beta_deg = math.degrees(0.9 * LAM / (D * math.cos(math.radians(TTH / 2.0)))) / 10.0
back = X.scherrer_size_nm(beta_deg, TTH, LAM)
check("50 nm 反算回 50±1 nm", abs(back - 50.0) < 1.0, "%.2f nm（β=%.4f°）" % (back, beta_deg))

for target in (10.0, 100.0, 200.0):
    bd = math.degrees(0.9 * LAM / (target * math.cos(math.radians(TTH / 2.0)))) / 10.0
    got = X.scherrer_size_nm(bd, TTH, LAM)
    check("%.0f nm 反算误差 <1%%" % target, abs(got / target - 1) < 0.01, "%.2f nm" % got)

print("=== Caglioti 与仪器展宽 ===")
U, V, W = 0.004, -0.002, 0.006
tths = [15.0, 25.0, 35.0, 45.0, 60.0, 75.0, 90.0, 110.0]
std_peaks = [(t, X.caglioti_fwhm(t, U, V, W)) for t in tths]
fit = X.fit_instrument(std_peaks)
check("U 还原误差 <2%", abs(fit["u"] - U) / max(1e-9, abs(U)) < 0.02, "%.5f" % fit["u"])
check("V 还原误差 <2%", abs(fit["v"] - V) / max(1e-9, abs(V)) < 0.02, "%.5f" % fit["v"])
check("W 还原误差 <2%", abs(fit["w"] - W) / max(1e-9, abs(W)) < 0.02, "%.5f" % fit["w"])
check("标定 R² > 0.9999", fit["r2"] > 0.9999, "%.6f" % fit["r2"])

inst = X.caglioti_fwhm(40.0, U, V, W)

print("=== 扣仪器展宽 ===")
sample = 0.20
obs = math.sqrt(inst ** 2 + sample ** 2)
check("平方相加后能扣回", abs(X.correct_instrument(obs, inst) - sample) < 1e-9,
      "%.4f" % X.correct_instrument(obs, inst))
check("线性模式：直接相减", abs(X.correct_instrument(obs, inst, "linear")
                              - (obs - inst)) < 1e-9)
check("过扣时返回 0 而不是负数", X.correct_instrument(0.1, 0.3) == 0.0)

print("=== Williamson–Hall ===")
D_TRUE, EPS = 80.0, 0.002
wh_peaks = []
for t in (20.0, 30.0, 40.0, 50.0, 60.0, 70.0, 80.0):
    th = math.radians(t / 2.0)
    b_size = math.degrees(0.9 * LAM / (D_TRUE * math.cos(th))) / 10.0
    b_strain = math.degrees(4.0 * EPS * math.tan(th))
    wh_peaks.append((t, b_size + b_strain))
wh = X.williamson_hall(wh_peaks, LAM)
check("尺寸 80 nm 反算误差 <10%", abs(wh["size_nm"] / D_TRUE - 1) < 0.10,
      "%.1f nm" % wh["size_nm"])
check("应变 0.002 反算误差 <10%", abs(wh["strain"] / EPS - 1) < 0.10,
      "%.5f" % wh["strain"])
check("W–H 直线 R² > 0.999", wh["r2"] > 0.999, "%.6f" % wh["r2"])

print("=== 量纲陷阱 ===")
# 若误把「度」当「弧度」直接进公式，结果会小 57 倍
wrong = 0.9 * LAM / (math.radians(0.164) * 1.0) / 10.0
right = X.scherrer_size_nm(0.164, 0.0, LAM)
check("度→弧度换算正确（同峰宽下 D 一致）", abs(wrong - right) < 1.0,
      "%.2f vs %.2f" % (wrong, right))


print("=== 噪声鲁棒性 ===")
import random as _r
_r.seed(11)
_noisy = [(t, f * (1.0 + _r.gauss(0, 0.02))) for t, f in wh_peaks]
_whn = X.williamson_hall(_noisy, LAM)
check("峰宽抖动 2% 时尺寸误差 <25%", abs(_whn["size_nm"] / D_TRUE - 1) < 0.25,
      "%.1f nm" % _whn["size_nm"])
check("峰宽抖动 2% 时应变误差 <50%", abs(_whn["strain"] / EPS - 1) < 0.50,
      "%.5f" % _whn["strain"])

print("=== 不扣仪器展宽的后果 ===")
# 仪器展宽 0.10° 叠加在样品峰上，若不扣除，W–H 会把尺寸算小、应变算成负数
# 实测（本仓库）：仪器展宽 0.05/0.10/0.15/0.20° 会把 80 nm 算成
# 74.1 / 61.2 / 48.6 / 38.7 nm，即误差 -7% / -23% / -39% / -52%。
# 这里取 0.15°（普通实验室衍射仪的典型值）来验证"必须扣"。
_inst = 0.15
_bad = []
for _t, _f in wh_peaks:
    _bad.append((_t, math.sqrt(_f ** 2 + _inst ** 2)))
_wh_bad = X.williamson_hall(_bad, LAM)
check("不扣仪器展宽：尺寸偏小 >30%（0.15° 时实测 -39%）",
      _wh_bad["size_nm"] / D_TRUE < 0.70, "%.1f nm（应为 %.0f）" % (_wh_bad["size_nm"], D_TRUE))
_corr = [(t, X.correct_instrument(f, _inst)) for t, f in _bad]
_wh_ok = X.williamson_hall(_corr, LAM)
check("扣掉之后尺寸回到 ±10%", abs(_wh_ok["size_nm"] / D_TRUE - 1) < 0.10,
      "%.1f nm" % _wh_ok["size_nm"])
check("扣掉之后应变回到正数且接近真值",
      _wh_ok["strain"] > 0 and abs(_wh_ok["strain"] / EPS - 1) < 0.15,
      "%.5f" % _wh_ok["strain"])
print("\nXRD 峰形自测：通过 %d 项，失败 %d 项" % (ok[0], ok[1]))
sys.exit(1 if ok[1] else 0)