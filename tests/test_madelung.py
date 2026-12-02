# -*- coding: utf-8 -*-
"""C9 Madelung（Ewald）：用 NaCl / CsCl 的公认常数对拍。

两个必须记住的坑：
1) 定义 E_pair = −M·KE/r₀，而 per_atom 是"每离子"——漏掉 ×2 会算出正好一半（0.8738）。
2) BVS 取整不保证电中性，混占位结构尤其明显；按氧摊平残差可以，但**必须报出来**。
"""
import glob
import math
import os
import sys
import time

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


def rocksalt(a):
    atoms = []
    for fx, fy, fz in ((0, 0, 0), (0, .5, .5), (.5, 0, .5), (.5, .5, 0)):
        atoms.append({"element": "Na", "cart": (fx * a, fy * a, fz * a), "r": 1.0,
                      "occ": 1.0, "fx": fx, "fy": fy, "fz": fz, "label": "Na", "moment": None})
    for fx, fy, fz in ((.5, 0, 0), (0, .5, 0), (0, 0, .5), (.5, .5, .5)):
        atoms.append({"element": "Cl", "cart": (fx * a, fy * a, fz * a), "r": 1.0,
                      "occ": 1.0, "fx": fx, "fy": fy, "fz": fz, "label": "Cl", "moment": None})
    bonds = []
    for i in range(4):
        for j in range(4, 8):
            d = math.dist(atoms[i]["cart"], atoms[j]["cart"])
            if abs(d - a / 2) < 1e-6:
                bonds.append({"i": i, "j": j, "d": d})
    return {"atoms": atoms, "bonds": bonds, "cell": (a, a, a, 90, 90, 90),
            "cell_matrix": ((a, 0, 0), (0, a, 0), (0, 0, a)), "volume": a ** 3,
            "sg_name": "", "it_number": None}


print("=== 岩盐 NaCl（标准 1.7476）===")
res = SL.madelung_energy(rocksalt(5.6402), {"Na": 1, "Cl": -1})
check("Madelung 常数 = 1.7476（±0.002）", abs(res["madelung"] - 1.7476) < 0.002,
      "%.4f" % res["madelung"])
check("每原子约 −4.46 eV", abs(res["per_atom_eV"] + 4.462) < 0.02,
      "%.3f" % res["per_atom_eV"])
check("能量为负", res["total_eV"] < 0)

print("=== CsCl（标准 1.7627）===")
A = 4.11
cs = {"atoms": [
    {"element": "Cs", "cart": (0, 0, 0), "r": 1.0, "occ": 1.0, "fx": 0, "fy": 0, "fz": 0,
     "label": "Cs", "moment": None},
    {"element": "Cl", "cart": (A / 2, A / 2, A / 2), "r": 1.0, "occ": 1.0,
     "fx": .5, "fy": .5, "fz": .5, "label": "Cl", "moment": None}],
    "bonds": [{"i": 0, "j": 1, "d": math.sqrt(3) * A / 2}],
    "cell": (A, A, A, 90, 90, 90), "cell_matrix": ((A, 0, 0), (0, A, 0), (0, 0, A)),
    "volume": A ** 3, "sg_name": "", "it_number": None}
r2 = SL.madelung_energy(cs, {"Cs": 1, "Cl": -1})
check("CsCl 的 M = 1.7627（±0.002）", abs(r2["madelung"] - 1.7627) < 0.002,
      "%.4f" % r2["madelung"])

print("=== 电荷处理 ===")
_raised = False
try:
    SL.madelung_energy(rocksalt(5.6402), {"Na": 1, "Cl": -0.5})
except ValueError:
    _raised = True
check("无氧结构净电荷不平时报错", _raised)

print("=== 真实 CIF ===")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
files = sorted(glob.glob(os.path.join(ROOT, "工具数据", "晶体结构", "*.cif")))
if files:
    model = SL.build_model(SL.parse_cif(
        open(files[0], encoding="utf-8", errors="replace").read()))
    t0 = time.time()
    r3 = SL.madelung_energy(model, r_cut=8.0, g_cut=2.0)
    dt = time.time() - t0
    check("真实结构能算出来", r3["total_eV"] < 0, "%.2f eV" % r3["per_atom_eV"])
    check("用时 < 10 s", dt < 10.0, "%.1fs" % dt)
    if r3.get("balanced"):
        check("电荷不平衡时调了氧并记录", True,
              "O %.2f → %.2f" % (r3["balanced"]["from"], r3["balanced"]["to"]))

print("\nMadelung 自测：通过 %d 项，失败 %d 项" % (ok[0], ok[1]))
sys.exit(1 if ok[1] else 0)