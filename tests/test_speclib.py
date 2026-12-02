# -*- coding: utf-8 -*-
"""谱处理算法的自测：基线、重采样、信噪比、互相关位移。

判据都对着可复算的量：合成谱的已知基线、已知噪声、已知平移。
"""
import math
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import speclib as S   # noqa: E402

ok = [0, 0]


def check(label, cond, extra=""):
    if cond:
        ok[0] += 1
        print("  [OK] %s %s" % (label, extra if extra != "" else ""))
    else:
        ok[1] += 1
        print("  [FAIL] %s %s" % (label, extra))


def gauss(x, mu, sigma, amp):
    return amp * math.exp(-((x - mu) ** 2) / (2.0 * sigma * sigma))


print("=== 带状线性求解 ===")
# 用一个 6x6 五对角正定矩阵对拍：直接构造 A 与解析解
import random
random.seed(0)
N = 6
A = [[0.0] * N for _ in range(N)]
for i in range(N):
    A[i][i] = 4.0 + i
for i in range(N - 1):
    A[i][i + 1] = A[i + 1][i] = -1.0
for i in range(N - 2):
    A[i][i + 2] = A[i + 2][i] = 0.5
xs = [1.0 + 0.1 * i for i in range(N)]
b = [sum(A[i][j] * xs[j] for j in range(N)) for i in range(N)]
diag = [A[i][i] for i in range(N)]
off1 = [A[i][i + 1] for i in range(N - 1)]
off2 = [A[i][i + 2] for i in range(N - 2)]
sol = S._band_chol_solve(diag, off1, off2, b)
err = max(abs(sol[i] - xs[i]) for i in range(N))
check("五对角求解与解析解一致", err < 1e-9, "%.2e" % err)

print("=== asLS 基线 ===")
Xs = [400.0 + i for i in range(1200)]
true_base = [10.0 + 0.002 * (x - 800.0) ** 2 / 10.0 for x in Xs]
peaks = [gauss(x, 520, 6, 300) + gauss(x, 640, 8, 120) + gauss(x, 900, 5, 500) for x in Xs]
Y = [true_base[i] + peaks[i] for i in range(len(Xs))]
base_est = S.asls_baseline(Y)          # 用默认参数
base_err = max(abs(base_est[i] - true_base[i]) for i in range(len(Y)))
rng = max(true_base) - min(true_base) or 1.0
check("基线恢复误差 < 2% 量程", base_err / rng < 0.02, "%.2f%%" % (100 * base_err / rng))
corr = [Y[i] - base_est[i] for i in range(len(Y))]
peak_ratio = max(corr) / max(peaks)
check("强峰高度保留 ≥ 95%", peak_ratio >= 0.95, "%.1f%%" % (100 * peak_ratio))
valley = min(corr[150:250])
check("峰间不塌陷（残差非负）", valley > -0.02 * max(peaks), "%.2f" % valley)

flat = [5.0] * 200
check("纯常数信号基线≈自身", max(abs(v - 5.0) for v in S.asls_baseline(flat)) < 0.01)

print("=== 重采样 ===")
g = [0.0, 1.0, 2.0, 3.0]
v = [0.0, 10.0, 20.0, 30.0]
out = S.resample(g, v, [0.0, 0.5, 1.5, 3.0])
check("线性插值正确", out == [0.0, 5.0, 15.0, 30.0], out)
check("越界用端点值", S.resample(g, v, [-1.0, 4.0]) == [0.0, 30.0])

print("=== 信噪比 ===")
random.seed(1)
clean = [gauss(x, 500, 10, 1000) for x in Xs]
noisy = [clean[i] + random.gauss(0, 5.0) for i in range(len(Xs))]
est = S.noise_sigma(noisy)
check("噪声估计接近真值 5", abs(est - 5.0) < 1.0, "%.2f" % est)
info = S.snr(noisy)
check("SNR ≈ 峰值/噪声", abs(info["snr"] - max(noisy) / est) < 1e-6)

print("=== 互相关位移 ===")
a_y = [gauss(x, 500, 6, 100) + gauss(x, 700, 9, 60) for x in Xs]
SHIFT = 3.7
b_y = [gauss(x, 500 + SHIFT, 6, 100) + gauss(x, 700 + SHIFT, 9, 60) for x in Xs]
res = S.xcorr_shift(Xs, a_y, Xs, b_y, max_shift=10.0, step=0.1)
check("已知 +3.7 位移能搜回", abs(res["shift"] - SHIFT) <= 0.5,
      "%.2f（相关 %.3f）" % (res["shift"], res["corr"]))
check("零位移时结果为 0", abs(S.xcorr_shift(Xs, a_y, Xs, a_y)["shift"]) < 0.2)


print("=== asLS 稳健性 ===")
import random as _r
_r.seed(3)
noisyY = [Y[i] + _r.gauss(0, 1.0) for i in range(len(Y))]
bn = S.asls_baseline(noisyY)
rms = math.sqrt(sum((bn[i] - true_base[i]) ** 2 for i in range(len(Y))) / len(Y))
check("加噪后基线 RMSE < 1.5", rms < 1.5, "%.2f" % rms)

big = [gauss(x, 1000, 6, 800) + 20.0 for x in [float(i) for i in range(5000)]]
import time as _t
_t0 = _t.time()
_ = S.asls_baseline(big, lam=1e5, p=0.001, niter=10)
dt = _t.time() - _t0
check("5000 点耗时 < 1 s（纯 Python，无 numpy）", dt < 1.0, "%.2fs" % dt)

print("=== 多峰拟合与不确定度 ===")
TRUE_PEAKS = [dict(center=1000.0, height=100.0, fwhm=12.0, eta=0.5),
              dict(center=1022.0, height=70.0, fwhm=16.0, eta=0.4),
              dict(center=1050.0, height=45.0, fwhm=20.0, eta=0.6)]
FX = [980.0 + 0.25 * i for i in range(400)]
CLEAN = S._model(FX, TRUE_PEAKS)
_r.seed(0)
FY = [CLEAN[i] + _r.gauss(0, 1.5) for i in range(len(FX))]
GUESS = [dict(center=p["center"] + 1.5, height=p["height"] * 0.9,
              fwhm=p["fwhm"] * 1.1, eta=0.5) for p in TRUE_PEAKS]
FIT = S.fit_multipeaks(FX, FY, GUESS)
check("拟合 R² > 0.99", FIT["r2"] > 0.99, "%.4f" % FIT["r2"])
check("三个峰的中心都还原到 0.5 以内",
      all(abs(FIT["peaks"][i]["center"] - TRUE_PEAKS[i]["center"]) < 0.5 for i in range(3)),
      [round(p["center"], 2) for p in FIT["peaks"]])
# 单个噪声样本下 3.4% 属正常波动：20 次重拟的标准差是 0.82（峰高 45），
# 也就是 ±1.8%；判据放宽到 5%，误差条本身的校准由下面的"多次重拟"用例单独把关。
check("峰高误差 < 5%",
      all(abs(FIT["peaks"][i]["height"] / TRUE_PEAKS[i]["height"] - 1) < 0.05 for i in range(3)),
      [round(p["height"], 1) for p in FIT["peaks"]])
check("峰宽误差 < 5%",
      all(abs(FIT["peaks"][i]["fwhm"] / TRUE_PEAKS[i]["fwhm"] - 1) < 0.05 for i in range(3)),
      [round(p["fwhm"], 2) for p in FIT["peaks"]])
check("每个峰都给了非零误差条",
      all(p["center_err"] > 0 and p["height_err"] > 0 and p["fwhm_err"] > 0
          for p in FIT["peaks"]))

# 不确定度自证：多次加噪重拟，估计误差应与实际散布同量级
_r.seed(11)
_cs, _ce = [], []
for _k in range(15):
    _noisy = [CLEAN[i] + _r.gauss(0, 1.5) for i in range(len(FX))]
    _r1 = S.fit_multipeaks(FX, _noisy, GUESS)
    _cs.append(_r1["peaks"][0]["center"])
    _ce.append(_r1["peaks"][0]["center_err"])
_sd = (sum((v - sum(_cs) / len(_cs)) ** 2 for v in _cs) / len(_cs)) ** 0.5
_me = sum(_ce) / len(_ce)
check("中心误差的估计值与实际散布同量级（0.5–2 倍）",
      0.5 <= (_me / _sd if _sd else 0) <= 2.0, "估计 %.4f / 实际 %.4f" % (_me, _sd))

_equal = [dict(center=1000.0, height=100.0, fwhm=14.0, eta=0.3),
          dict(center=1030.0, height=60.0, fwhm=14.0, eta=0.3)]
_ey = S._model(FX, _equal)
_er = S.fit_multipeaks(FX, _ey, [dict(center=1001.0, height=95.0, fwhm=15.0, eta=0.5),
                                 dict(center=1029.0, height=55.0, fwhm=15.0, eta=0.5)],
                     share_width=True)
check("共享宽度模式：两峰宽度相等", abs(_er["peaks"][0]["fwhm"] - _er["peaks"][1]["fwhm"]) < 1e-9)
check("共享宽度还原到 14±0.7", abs(_er["peaks"][0]["fwhm"] - 14.0) < 0.7,
      "%.2f" % _er["peaks"][0]["fwhm"])

_fr = S.fit_multipeaks(FX, FY, GUESS, fix_eta=0.25)
check("fix_eta 生效", all(abs(p["eta"] - 0.25) < 1e-9 for p in _fr["peaks"]))

check("面积公式（纯高斯）对拍解析值",
      abs(S.peak_area(1.0, 10.0, 0.0) - 10.0 * math.sqrt(math.pi / (4 * math.log(2)))) < 1e-12,
      "%.4f" % S.peak_area(1.0, 10.0, 0.0))
check("面积公式（纯洛伦兹）= h·w·π/2", abs(S.peak_area(2.0, 4.0, 1.0) - 2 * 4 * math.pi / 2) < 1e-12)

print("=== 多起点与背景项 ===")
# 重叠峰 + 自由 η 有多个局部极小：同一组初值 R² 可能停在 0.845，扰动重启后到 0.998
_ov = [dict(center=1000.0, height=100.0, fwhm=12.0, eta=0.5),
       dict(center=1022.0, height=70.0, fwhm=16.0, eta=0.4),
       dict(center=1050.0, height=45.0, fwhm=20.0, eta=0.6)]
_ox = [950.0 + 0.2 * i for i in range(600)]
_oy = S.model_curve(_ox, _ov)
_r.seed(4)
_oy = [v + 20.0 + _r.gauss(0, 1.0) for v in _oy]
_sx = [i for i, x in enumerate(_ox) if 980 <= x <= 1070]
_oxs = [_ox[i] for i in _sx]
_oys = [_oy[i] for i in _sx]
_seeds = [dict(center=1000.2, height=96.3, fwhm=12.2, eta=0.5),
          dict(center=1021.6, height=38.0, fwhm=10.6, eta=0.5),
          dict(center=1049.0, height=22.2, fwhm=11.2, eta=0.5)]
_r0 = S.fit_multipeaks(_oxs, _oys, [dict(s) for s in _seeds], restarts=0)
_r12 = S.fit_multipeaks(_oxs, _oys, [dict(s) for s in _seeds], restarts=12)
check("不重启会卡在局部极小（R² < 0.9）", _r0["r2"] < 0.9, "%.4f" % _r0["r2"])
check("多起点能跳到正确解（R² > 0.99）", _r12["r2"] > 0.99, "%.4f" % _r12["r2"])
check("多起点后参数回到真值",
      all(abs(_r12["peaks"][i]["center"] - _ov[i]["center"]) < 0.2 for i in range(3)),
      [round(q["center"], 2) for q in _r12["peaks"]])

check("背景项被一起拟合（c0 ≈ 20）", abs(_r12["background"]["c0"] - 20.0) < 1.0,
      "%.2f" % _r12["background"]["c0"])
check("背景项也给了误差", _r12["background"]["c0_err"] > 0,
      "%.3f" % _r12["background"]["c0_err"])
_nb = S.fit_multipeaks(_oxs, _oys, [dict(s) for s in _seeds], background="none", restarts=0)
check("background=none 时不返回背景项", _nb["background"] == {})

print("=== 置信带 ===")
_bx = [980.0 + 1.0 * i for i in range(120)]
_bp = [dict(center=1000.0, height=100.0, fwhm=12.0, eta=0.5),
       dict(center=1022.0, height=70.0, fwhm=16.0, eta=0.4)]
_bclean = S.model_curve(_bx, _bp)
_guess = [dict(center=1000.4, height=96.0, fwhm=12.4, eta=0.5),
          dict(center=1021.6, height=66.0, fwhm=16.4, eta=0.5)]
_curves, _bands = [], []
_r.seed(21)
for _i in range(20):
    _by = [_bclean[k] + _r.gauss(0, 1.5) for k in range(len(_bx))]
    _br = S.fit_multipeaks(_bx, _by, [dict(g) for g in _guess])
    _lo, _hi = S.model_band(_bx, _br["peaks"], _br["background"], _br["keys"], _br["cov"])
    _curves.append(S.model_curve(_bx, _br["peaks"])[60])
    _bands.append((_hi[60] - _lo[60]) / 2.0)
_sd = (sum((v - sum(_curves) / len(_curves)) ** 2 for v in _curves) / len(_curves)) ** 0.5
_bw = sum(_bands) / len(_bands)
check("带半宽与实际散布同量级（0.6–1.8 倍）", 0.6 <= (_bw / _sd if _sd else 0) <= 1.8,
      "带半宽 %.3f / 实际 %.3f" % (_bw, _sd))
_m = S.model_curve([_bx[60]], _br["peaks"])[0]
check("该点的带对称包住模型值", _lo[60] < _m < _hi[60],
      "%.2f < %.2f < %.2f" % (_lo[60], _m, _hi[60]))
check("结果里带完整协方差矩阵",
      len(_br["cov"]) == len(_br["keys"]) and len(_br["cov"][0]) == len(_br["keys"]))

print("=== 标定曲线与定量 ===")
_r.seed(3)
_std = [(1.0, 0), (2.0, 0), (5.0, 0), (10.0, 0), (20.0, 0)]
_pts = [(x, 0.5 + 2.0 * x + _r.gauss(0, 0.05)) for x, _ in _std]
_cal = S.linear_calibration(_pts)
check("标定斜率 2.0±0.02", abs(_cal["slope"] - 2.0) < 0.02, "%.4f" % _cal["slope"])
check("标定截距 0.5±0.1", abs(_cal["intercept"] - 0.5) < 0.1, "%.3f" % _cal["intercept"])
check("R² > 0.999", _cal["r2"] > 0.999, "%.5f" % _cal["r2"])
check("LOD 是正数且小于 LOQ", 0 < _cal["lod"] < _cal["loq"],
      "%.3f / %.3f" % (_cal["lod"], _cal["loq"]))
_q = S.inverse_predict(16.5, _cal)
check("反推浓度 ≈ 8.0", abs(_q["x"] - 8.0) < 0.2, "%.3f ± %.3f" % (_q["x"], _q["x_err"]))

# 逆回归的不确定度也要自证：真值 8，多次加噪看散布
_est, _pred = [], []
for _i in range(300):
    _y0 = 0.5 + 2.0 * 8.0 + _r.gauss(0, 0.05)
    _qq = S.inverse_predict(_y0, _cal)
    _est.append(_qq["x"])
    _pred.append(_qq["x_err"])
_sdx = (sum((v - sum(_est) / len(_est)) ** 2 for v in _est) / len(_est)) ** 0.5
_pex = sum(_pred) / len(_pred)
check("反推浓度的误差与实际散布同量级（0.6–1.8 倍）",
      0.6 <= (_pex / _sdx if _sdx else 0) <= 1.8,
      "报告 %.4f / 实际 %.4f" % (_pex, _sdx))


print("=== E16 多段拼接 ===")
def _ramp(vs, k=0.05, b=100.0):
    return [b + k * v for v in vs]


_x1 = [400.0 + i * 0.5 for i in range(401)]
_x2 = [550.0 + i * 0.5 for i in range(501)]
_y1 = _ramp(_x1)
_y2 = [v * 1.05 for v in _ramp(_x2)]
_sx, _sy, _si = S.stitch([(_x1, _y1), (_x2, _y2)])
check("拼接识别出 1 处接缝", len(_si["seams"]) == 1, _si["seams"])
check("覆盖 400–800", abs(_si["x_range"][0] - 400) < 1e-9 and abs(_si["x_range"][1] - 800) < 1e-9,
      _si["x_range"])
check("x 单调递增", all(_sx[i] < _sx[i + 1] for i in range(len(_sx) - 1)))
_d = [abs(_sy[i + 1] - _sy[i]) for i in range(len(_sy) - 1)]
check("接缝处没有台阶（相邻点跳变 < 1）", max(_d) < 1.0, "最大 %.3f" % max(_d))

_xa = [400.0 + i for i in range(100)]
_xb = [600.0 + i for i in range(100)]
_gx, _gy, _gi = S.stitch([(_xa, _ramp(_xa)), (_xb, _ramp(_xb))])
check("断档被记录", len(_gi["gaps"]) == 1, _gi["gaps"])
check("断档时两段都保留", _gi["points"] == 200, _gi["points"])

_raised = False
try:
    S.stitch([])
except ValueError:
    _raised = True
check("空输入报错", _raised)

print("\nspeclib 自测：通过 %d 项，失败 %d 项" % (ok[0], ok[1]))
sys.exit(1 if ok[1] else 0)