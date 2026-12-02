# -*- coding: utf-8 -*-
"""v2.12 B11 / E14 红外换算：T↔A、波长↔波数、Kubelka–Munk、ATR 校正。

ATR 那条是本文件的核心：沿波数方向，穿透深度按 1/ν 变，
同一强度的吸收带在高波数看起来会矮一半以上。校正的目的就是把这种"假差"拉平，
所以判据是「校正后两峰高度差 <5%，且与真值对拍 <5%」。
"""
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import irlib as IR   # noqa: E402

ok = [0, 0]


def check(label, cond, extra=""):
    if cond:
        ok[0] += 1
        print("  [OK] %s %s" % (label, extra))
    else:
        ok[1] += 1
        print("  [FAIL] %s %s" % (label, extra))


print("=== 透过率 / 吸光度 ===")
T = [100.0, 50.0, 10.0, 1.0]
A = IR.transmittance_to_absorbance(T)
check("100% → 0", abs(A[0]) < 1e-12)
check("10% → 1.0", abs(A[2] - 1.0) < 1e-9, "%.6f" % A[2])
T2 = IR.absorbance_to_transmittance(A)
check("往返误差 <1e-9", max(abs(T2[i] - T[i]) for i in range(len(T))) < 1e-9)
check("T=0 给下限不崩", IR.transmittance_to_absorbance([0.0])[0] > 5)

print("=== 波长 / 波数 ===")
check("1000 cm-1 = 10 µm", abs(IR.wavenumber_to_wavelength(1000) - 10.0) < 1e-12)
check("往返一致", abs(IR.wavelength_to_wavenumber(IR.wavenumber_to_wavelength(1725)) - 1725) < 1e-9)

print("=== Kubelka–Munk ===")
R = [80.0, 50.0, 20.0, 5.0]
F = IR.kubelka_munk(R)
check("R=50% → F=0.25", abs(F[1] - 0.25) < 1e-9)
check("KM 往返误差 <1e-6",
      max(abs(IR.kubelka_munk_inverse(F)[i] - R[i]) for i in range(len(R))) < 1e-6)
check("反射率越低 F 越大", all(F[i] < F[i + 1] for i in range(len(F) - 1)))

print("=== ATR ===")
_d1 = IR.atr_penetration_depth(1000)
_d2 = IR.atr_penetration_depth(2000)
check("波数翻倍 → 深度减半", abs(_d1 / _d2 - 2.0) < 1e-9)
check("深度在 µm 量级", 0.2 < _d1 < 5.0, "%.2f µm" % _d1)

_nu = [400.0 + i * 8.0 for i in range(450)]
_true = [0.5 * math.exp(-((v - 1050) ** 2) / (2 * 25 ** 2))
         + 0.5 * math.exp(-((v - 3400) ** 2) / (2 * 60 ** 2)) for v in _nu]
_meas = [_true[i] * IR.atr_penetration_depth(v) / IR.atr_penetration_depth(4000.0)
         for i, v in enumerate(_nu)]
_corr, _ref = IR.atr_correct(_nu, _meas, reference=4000.0)


def _peak(vals, lo, hi):
    idx = [i for i, v in enumerate(_nu) if lo <= v <= hi]
    return max(vals[i] for i in idx)


_lo_t, _hi_t = _peak(_true, 800, 1400), _peak(_true, 3000, 3800)
_lo_m, _hi_m = _peak(_meas, 800, 1400), _peak(_meas, 3000, 3800)
_lo_c, _hi_c = _peak(_corr, 800, 1400), _peak(_corr, 3000, 3800)
check("未校正时高波数峰只有低波数的 3 成左右", _hi_m / _lo_m < 0.5,
      "比值 %.2f" % (_hi_m / _lo_m))
check("校正后两峰高度差 <5%", abs(_hi_c - _lo_c) / _lo_c < 0.05,
      "%.3f vs %.3f" % (_hi_c, _lo_c))
check("校正后与真值对拍 <5%", abs(_hi_c / _hi_t - 1) < 0.05,
      "%.3f vs %.3f" % (_hi_c, _hi_t))

print("=== 参数检查 ===")
_raised = False
try:
    IR.atr_penetration_depth(1000, n_sample=2.5, n_crystal=2.4)
except ValueError:
    _raised = True
check("折射率不满足全反射时明确报错", _raised)
_raised = False
try:
    IR.wavenumber_to_wavelength(0)
except ValueError:
    _raised = True
check("波数 0 报错", _raised)


print("=== 接进预处理链 ===")
import jws2csv as J   # noqa: E402

# 范围要覆盖到 3000 cm-1 那个峰（之前只到 2792，峰根本不在数据里，比值算出来是 0）
_xs = [400.0 + i * 10.0 for i in range(300)]
_raw = [0.5 * math.exp(-((v - 1050) ** 2) / (2 * 25 ** 2))
        + 0.5 * math.exp(-((v - 3000) ** 2) / (2 * 60 ** 2)) for v in _xs]
_meas2 = [_raw[i] * IR.atr_penetration_depth(v) / IR.atr_penetration_depth(3000.0)
          for i, v in enumerate(_xs)]

_p = J._plot_opts(None)
_p["ir_correct"] = "none"
_out_none = J._process_signal(list(_meas2), _p, _xs)
_p2 = J._plot_opts(None)
_p2["ir_correct"] = "atr"
_out_atr = J._process_signal(list(_meas2), _p2, _xs)


def _pk(vals, lo, hi):
    idx = [i for i, v in enumerate(_xs) if lo <= v <= hi]
    return max(vals[i] for i in idx)


_r_none = _pk(_out_none, 2600, 3400) / _pk(_out_none, 800, 1400)
_r_atr = _pk(_out_atr, 2600, 3400) / _pk(_out_atr, 800, 1400)
check("不做校正时两峰比值约 0.4", _r_none < 0.7, "%.2f" % _r_none)
check("接进预处理后比值接近 1", abs(_r_atr - 1.0) < 0.10, "%.2f" % _r_atr)

_p3 = J._plot_opts(None)
_p3["ir_correct"] = "km"
_out_km = J._process_signal([50.0] * 50, _p3, [float(i) for i in range(50)])
check("km 模式能跑通且数值有限", all(abs(v) < 1e6 for v in _out_km))

print("\n红外换算自测：通过 %d 项，失败 %d 项" % (ok[0], ok[1]))
sys.exit(1 if ok[1] else 0)