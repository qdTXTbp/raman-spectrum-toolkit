# -*- coding: utf-8 -*-
"""命令行：标定曲线（--calcurve）与波长校准（--calib）不能互相顶掉。

这条用例是防回归的：--calib 早就是"波长校准"，后来加定量时一度也用了同名参数，
结果 --calib 520.6,520.7 会被当成标定文件路径，波长校准时好时坏。
"""
import io
import os
import sys
import random
import tempfile
import contextlib

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import jws2csv as J   # noqa: E402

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


random.seed(5)
tmp = tempfile.mkdtemp(prefix="qc_")
cal_csv = os.path.join(tmp, "标定.csv")
with open(cal_csv, "w", encoding="utf-8") as fh:
    fh.write("浓度,峰高\n")
    for c in (1, 2, 5, 10, 20):
        fh.write("%.3f,%.4f\n" % (c, 0.5 + 2.0 * c + random.gauss(0, 0.05)))

sp_csv = os.path.join(tmp, "谱.csv")
with open(sp_csv, "w", encoding="utf-8") as fh:
    fh.write("wavenumber,intensity\n")
    for i in range(50):
        fh.write("%.1f,%.2f\n" % (500 + i, 1.0 + (i % 7)))

print("=== 标定曲线 ===")
rc, out = run(["--calcurve", cal_csv, "--quant-y", "16.5"])
check("--calcurve 正常退出", rc == 0)
check("打印了斜率与 R²", ("斜率" in out) or ("响应 =" in out))
check("反推出浓度 8.0±", "8.0" in out, [l for l in out.splitlines() if "浓度" in l][-1][:40])

print("=== 波长校准不受影响 ===")
rc2, out2 = run([sp_csv, "--calib", "520.6,520.7", "--out", os.path.join(tmp, "out")])
check("--calib 仍然按波长校准处理（没当成标定文件）",
      "读标定曲线失败" not in out2)
check("--calib 正常退出", rc2 == 0)

print("\n命令行定量自测：通过 %d 项，失败 %d 项" % (ok[0], ok[1]))
sys.exit(1 if ok[1] else 0)
