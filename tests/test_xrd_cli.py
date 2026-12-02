# -*- coding: utf-8 -*-
"""命令行：--xrd-peaks（+ 可选 --xrd-instrument）给出尺寸与应变。

合成数据完全按物理公式造（尺寸 + 应变 + 仪器展宽），所以能判对错。
"""
import io
import os
import sys
import math
import tempfile
import contextlib

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import jws2csv as J   # noqa: E402
import xrdlib as X   # noqa: E402

ok = [0, 0]


def check(label, cond, extra=""):
    if cond:
        ok[0] += 1
        print("  [OK] %s %s" % (label, extra))
    else:
        ok[1] += 1
        print("  [FAIL] %s %s" % (label, extra))


def run(args):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = J._cli(args)
    return rc, buf.getvalue()


LAM = 1.5406
U, V, W = 0.004, -0.002, 0.006
D_TRUE, EPS = 80.0, 0.002
tmp = tempfile.mkdtemp(prefix="xrdc_")

std = [(t, X.caglioti_fwhm(t, U, V, W)) for t in (15, 25, 35, 45, 60, 75, 90, 110)]
p_std = os.path.join(tmp, "标准样.csv")
with open(p_std, "w", encoding="utf-8") as fh:
    fh.write("2theta,FWHM\n")
    for t, f in std:
        fh.write("%.2f,%.4f\n" % (t, f))

sample = []
for t in (20.0, 30.0, 40.0, 50.0, 60.0, 70.0, 80.0):
    th = math.radians(t / 2.0)
    b_size = math.degrees(0.9 * LAM / (D_TRUE * math.cos(th))) / 10.0
    b_strain = math.degrees(4.0 * EPS * math.tan(th))
    b_inst = X.caglioti_fwhm(t, U, V, W)
    sample.append((t, math.sqrt((b_size + b_strain) ** 2 + b_inst ** 2)))
p_sam = os.path.join(tmp, "样品.csv")
with open(p_sam, "w", encoding="utf-8") as fh:
    fh.write("2theta,FWHM\n")
    for t, f in sample:
        fh.write("%.2f,%.4f\n" % (t, f))

print("=== 有无标准样 ===")
rc, out = run(["--xrd-peaks", p_sam, "--xrd-instrument", p_std])
check("带标准样能跑通", rc == 0)
check("打印了仪器标定参数", "U=" in out)
check("W–H 尺寸回到 80 nm（±10%）",
      any("80.0 nm" in l or "79." in l or "81." in l for l in out.splitlines() if "W–H" in l or "Williamson" in l),
      [l for l in out.splitlines() if "size" in l.lower() or "尺寸" in l][-1][:60])
check("应变回到 0.002", "0.00200" in out)

rc2, out2 = run(["--xrd-peaks", p_sam])
check("不给标准样也能算（不扣仪器展宽）", rc2 == 0)
check("不给标准样时不打印标定行", "U=" not in out2)

print("=== 坏输入 ===")
bad = os.path.join(tmp, "bad.csv")
with open(bad, "w", encoding="utf-8") as fh:
    fh.write("2theta,FWHM\n20.0,0.2\n")
rc3, out3 = run(["--xrd-peaks", bad])
check("只有 1 个峰时明确报错而不是崩", rc3 != 0 or "至少" in out3)

print("\n命令行 XRD 尺寸自测：通过 %d 项，失败 %d 项" % (ok[0], ok[1]))
sys.exit(1 if ok[1] else 0)
