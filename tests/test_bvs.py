# -*- coding: utf-8 -*-
"""C8 键价和（BVS）：拿真实 CIF 对拍已知氧化态。

堇青石 Mg2Al4Si5O18 是很好的标尺：三种阳离子价态分别是 +2 / +3 / +4，
BVS 应当各自贴近 2 / 3 / 4。表里没有的离子（如通道里的 Cs）必须报"缺参数"，
而不是拿个错的 R0 算出像模像样的数。
"""
import glob
import io
import os
import sys
import contextlib

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import structurelib as SL   # noqa: E402
import jws2csv as J         # noqa: E402

ok = [0, 0]


def check(label, cond, extra=""):
    if cond:
        ok[0] += 1
        print("  [OK] %s %s" % (label, extra))
    else:
        ok[1] += 1
        print("  [FAIL] %s %s" % (label, extra))


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
files = sorted(glob.glob(os.path.join(ROOT, "工具数据", "晶体结构", "*.cif")))
if not files:
    print("  （本机没有 CIF，跳过）")
    print("\nBVS 自测：通过 0 项，失败 0 项（跳过）")
    sys.exit(0)


def load(path):
    st = SL.parse_cif(open(path, encoding="utf-8", errors="replace").read())
    return SL.build_model(st)


print("=== 堇青石（Mg2Al4Si5O18）===")
cord = [f for f in files if "堇青石" in f or "印度石" in f]
check("找到堇青石/印度石 CIF", bool(cord), len(cord))

means = {"Al": [], "Mg": [], "Si": []}
missing_any = set()
unknown_any = set()
for f in cord:
    res = SL.bond_valence_sum(load(f))
    missing_any.update(res["missing"])
    unknown_any.update(res["unknown_pairs"])
    for el, s in res["summary"].items():
        if el in means:
            means[el].append(s["mean"])

check("每个样本都算出 Al/Mg/Si", all(means.values()),
      {k: len(v) for k, v in means.items()})
al = sum(means["Al"]) / len(means["Al"])
mg = sum(means["Mg"]) / len(means["Mg"])
si = sum(means["Si"]) / len(means["Si"])
print("  平均 BVS： Al %.3f  Mg %.3f  Si %.3f" % (al, mg, si))
check("Al 接近 +3（±0.3）", abs(al - 3.0) < 0.3, "%.3f" % al)
check("Mg 接近 +2（±0.2）", abs(mg - 2.0) < 0.2, "%.3f" % mg)
check("Si 接近 +4（±0.35）", abs(si - 4.0) < 0.35, "%.3f" % si)

print("=== 缺参数与未知离子对 ===")
check("通道里的 Cs 报为缺参数（不瞎算）", "Cs" in missing_any, sorted(missing_any))
check("非氧阴离子（N）报为未知离子对",
      any(pair[1] == "N" for pair in unknown_any), sorted(unknown_any)[:2])

print("=== 结构与统计 ===")
one = SL.bond_valence_sum(load(cord[0]))
check("rows 只含阳离子", all(r["element"] not in SL.ANIONS for r in one["rows"]))
check("每个 row 都有整数氧化态",
      all(isinstance(r["oxidation"], int) for r in one["rows"]))
check("deviation = bvs − 最近整数",
      all(abs(r["deviation"] - (r["bvs"] - r["oxidation"])) < 1e-12
          for r in one["rows"]))
check("summary 的 n 与 rows 计数一致",
      sum(s["n"] for s in one["summary"].values()) == len(one["rows"]))

print("=== 自定义参数表 ===")
tiny = dict(SL.BOND_VALENCE_R0)
r1 = SL.bond_valence_sum(load(cord[0]), r0_table=tiny)
check("传入自定义表不报错", "Si" in r1["summary"])
tiny.pop("Si")
r2 = SL.bond_valence_sum(load(cord[0]), r0_table=tiny)
check("删掉 Si 后进入 missing", "Si" in r2["missing"])

print("=== 命令行 --bvs ===")
buf = io.StringIO()
png = os.path.join(ROOT, "_bvs_tmp.png")
with contextlib.redirect_stdout(buf):
    rc = J._cli(["--structure", cord[0], "--bvs", "--structure-png", png])
out = buf.getvalue()
check("--bvs 正常退出", rc == 0)
check("打印了 BVS 表头", "键价和" in out)
check("表里出现 Al / Mg / Si", all(el in out for el in ("Al", "Mg", "Si")))
try:
    os.remove(png)
except OSError:
    pass

print("\nBVS 自测：通过 %d 项，失败 %d 项" % (ok[0], ok[1]))
sys.exit(1 if ok[1] else 0)