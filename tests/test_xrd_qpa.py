# -*- coding: utf-8 -*-
"""A8 RIR 定量 + A13 结晶度。

结晶度这块改动过三轮（找峰法 / 滑动平均 / asLS），三个失败模式都写进了代码注释，
这里只守住"混合 / 全非晶 / 全晶"三个端点不跑偏。
"""
import math
import os
import sys
import random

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


print("=== A8 RIR 定量 ===")
TRUE = {"石英": 0.50, "方解石": 0.30, "赤铁矿": 0.20}
RIR = {"石英": 3.4, "方解石": 2.0, "赤铁矿": 1.2}
phases = [{"name": n, "intensity": 1000.0 * RIR[n] * TRUE[n], "rir": RIR[n]} for n in TRUE]
res = X.qpa_rir(phases)
for r in res:
    check("%s → %.2f" % (r["name"], TRUE[r["name"]]),
          abs(r["fraction"] - TRUE[r["name"]]) < 0.005,
          "%.3f ± %.4f" % (r["fraction"], r["err"]))
check("和为 1", abs(sum(r["fraction"] for r in res) - 1.0) < 1e-9)

random.seed(7)
_errs = []
for _ in range(50):
    _noisy = [{"name": p["name"], "rir": p["rir"],
               "intensity": p["intensity"] * (1 + random.gauss(0, 0.03))} for p in phases]
    _errs.append(abs(X.qpa_rir(_noisy)[0]["fraction"] - TRUE["石英"]))
check("3% 强度噪声下偏差 < 0.03", max(_errs) < 0.03, "最大 %.4f" % max(_errs))

_perr = [{"name": p["name"], "intensity": p["intensity"], "rir": p["rir"],
          "err": p["intensity"] * 0.05} for p in phases]
check("给了强度误差就有分数误差", all(r["err"] > 0 for r in X.qpa_rir(_perr)))
try:
    X.qpa_rir([{"name": "x", "intensity": 0, "rir": 0}])
    check("RIR=0 要报错", False)
except ValueError:
    check("RIR=0 要报错", True)

print("=== A13 结晶度 ===")
xs = [10.0 + 0.02 * i for i in range(3000)]
base = 20.0
halo = [300 * math.exp(-((x - 25.0) ** 2) / (2 * 6.0 ** 2)) for x in xs]
cry = [[h * math.exp(-((x - c) ** 2) / (2 * (w / 2.355) ** 2)) for x in xs]
       for c, h, w in ((20.0, 500, 0.20), (26.6, 400, 0.22), (36.5, 250, 0.25))]
dx = 0.02
a_h = sum(halo) * dx
a_c = sum(sum(p) for p in cry) * dx
true = a_c / (a_c + a_h)
mixed = [base + halo[i] + sum(p[i] for p in cry) for i in range(len(xs))]
g = X.crystallinity(xs, mixed)
check("混合样品：误差 < 6 个百分点", abs(g["fraction"] - true) < 0.06,
      "%.1f%% vs 真值 %.1f%%" % (100 * g["fraction"], 100 * true))
check("找到 3 个晶峰", len(g["peaks"]) == 3, len(g["peaks"]))

pure_am = [base + halo[i] for i in range(len(xs))]
pure_cr = [base + sum(p[i] for p in cry) for i in range(len(xs))]
f_am = X.crystallinity(xs, pure_am)["fraction"]
f_cr = X.crystallinity(xs, pure_cr)["fraction"]
check("全非晶 → 接近 0", f_am < 0.05, "%.1f%%" % (100 * f_am))
check("全晶体 → 接近 100", f_cr > 0.95, "%.1f%%" % (100 * f_cr))


print("=== 命令行接口 ===")
import io as _io
import tempfile as _tf
import contextlib as _cl
import jws2csv as _J   # noqa: E402


def _run(args):
    _buf = _io.StringIO()
    with _cl.redirect_stdout(_buf):
        _rc = _J._cli(args)
    return _rc, _buf.getvalue()


_tmp = _tf.mkdtemp(prefix="qpa_")
_csv = os.path.join(_tmp, "定量表.csv")
with open(_csv, "w", encoding="utf-8") as _fh:
    _fh.write("相名,强度,RIR,强度误差\n石英,1700,3.4,50\n方解石,600,2.0,20\n赤铁矿,240,1.2,10\n")
_rc, _out = _run(["--xrd-qpa", _csv])
check("--xrd-qpa 正常退出", _rc == 0)
check("石英 50%", "50.00%" in _out)
check("三相同在", "方解石" in _out and "赤铁矿" in _out)

_sp = os.path.join(_tmp, "谱.csv")
with open(_sp, "w", encoding="utf-8") as _fh:
    _fh.write("2theta,intensity\n")
    for _i in range(len(xs)):
        _fh.write("%.3f,%.2f\n" % (xs[_i], mixed[_i]))
_rc2, _out2 = _run(["--xrd-crystallinity", _sp])
check("--xrd-crystallinity 正常退出", _rc2 == 0)
check("输出给了结晶度百分比", "%" in _out2 and "结晶度" in _out2, _out2.strip()[:50])
print("\nQPA/结晶度：通过 %d 项，失败 %d 项" % (ok[0], ok[1]))
sys.exit(1 if ok[1] else 0)