# -*- coding: utf-8 -*-
"""键角（∠X–Y–Z）：理想几何反算 + 真实结构合理性。

踩过的坑：跨周期像的键必须带动平移量，只取 base 坐标会算出 8.8° 这种
四面体根本不可能的角——而界面上它只是一个"看起来更尖的四面体"，不会报错。
"""
import glob
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import structurelib as SL   # noqa: E402

ok = [0, 0]


def check(label, cond, extra=""):
    if cond:
        ok[0] += 1
        print("  [OK] %s %s" % (label, extra))
    else:
        ok[1] += 1
        print("  [FAIL] %s %s" % (label, extra))


def _mk(center, nbrs, elem="Si"):
    atoms = [{"element": elem, "cart": center, "r": 1.0, "occ": 1.0,
              "fx": 0, "fy": 0, "fz": 0, "label": "C", "moment": None}]
    bonds = []
    for k, pos in enumerate(nbrs):
        atoms.append({"element": "O", "cart": pos, "r": 0.7, "occ": 1.0,
                      "fx": 0, "fy": 0, "fz": 0, "label": "O%d" % k, "moment": None})
        bonds.append({"i": 0, "j": k + 1, "d": 1.6})
    return {"atoms": atoms, "bonds": bonds, "cell": (10, 10, 10, 90, 90, 90),
            "cell_matrix": ((10, 0, 0), (0, 10, 0), (0, 0, 10)),
            "sg_name": "", "it_number": None, "volume": 1000.0}


print("=== 理想几何 ===")
t = 1.0 / math.sqrt(3.0)
tet = [(t, t, t), (t, -t, -t), (-t, t, -t), (-t, -t, t)]
si = SL.bond_angles(_mk((0, 0, 0), tet))["by_element"]["Si"]
check("四面体键角 = 109.47°（±0.5）", abs(si["mean"] - 109.4712) < 0.5, "%.2f" % si["mean"])
check("四面体六个角相等", abs(si["max"] - si["min"]) < 0.01)

sq = [(1, 0, 0), (0, 1, 0), (-1, 0, 0), (0, -1, 0)]
sqr = SL.bond_angles(_mk((0, 0, 0), sq))["by_element"]["Si"]
check("平面四配位出现 90°", abs(sqr["min"] - 90.0) < 0.01, "%.2f" % sqr["min"])
check("平面四配位出现 180°", abs(sqr["max"] - 180.0) < 0.01, "%.2f" % sqr["max"])
check("单配位没有键角", SL.bond_angles(_mk((0, 0, 0), [(1, 0, 0)]))["by_element"] == {})

print("=== 真实结构（含跨周期像）===")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
files = sorted(glob.glob(os.path.join(ROOT, "工具数据", "晶体结构", "*.cif")))
if not files:
    print("  （没有 CIF，跳过真实结构部分）")
    print("\n键角自测：通过 %d 项，失败 %d 项" % (ok[0], ok[1]))
    sys.exit(1 if ok[1] else 0)
model = SL.build_model(SL.parse_cif(
    open(files[0], encoding="utf-8", errors="replace").read()))
res = SL.bond_angles(model)
si4 = [a for a in res["per_atom"] if a["element"] == "Si" and a["n"] == 6]
check("找到四配位 Si", bool(si4), len(si4))
if si4:
    lo = min(a["min"] for a in si4)
    hi = max(a["max"] for a in si4)
    check("四配位 Si 键角在 95–125°（说明跨周期像平移正确）",
          lo > 95 and hi < 125, "%.1f–%.1f" % (lo, hi))
_all = [a for a in res["per_atom"]]
check("所有键角都在 (0, 180]", all(0 < a["min"] and a["max"] <= 180.0001 for a in _all))

print("=== 接进结构摘要 ===")
lines = SL.summary_lines(model, items=("angles",))
check("摘要里能单独显示键角行", len(lines) == 1 and "键角" in lines[0], lines)
s = SL.structure_summary(model)
check("summary 里有 angles", "angles" in s)

print("\n键角自测：通过 %d 项，失败 %d 项" % (ok[0], ok[1]))
sys.exit(1 if ok[1] else 0)