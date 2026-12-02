# -*- coding: utf-8 -*-
"""C10 slab：层数、真空、原子数、键都要对得上。"""
import sys, glob
sys.path.insert(0, r"F:/csv")
import structurelib as SL

ok = [0, 0]


def check(label, cond, extra=""):
    if cond:
        ok[0] += 1
        print("  [OK] %s %s" % (label, extra))
    else:
        ok[1] += 1
        print("  [FAIL] %s %s" % (label, extra))


f = sorted(glob.glob(r"F:/csv/工具数据/晶体结构/*堇青石_低堇青石*.cif"))[0]
model = SL.build_model(SL.parse_cif(open(f, encoding="utf-8", errors="replace").read()))
n0 = len(model["atoms"])
levels = sorted({round(float(a["fz"]) % 1.0, 3) for a in model["atoms"]})
c0 = float(model["cell"][2])
print("原始 %d 原子，%d 个原子层" % (n0, len(levels)))

for layers, vac in ((1, 10.0), (2, 12.0)):
    s = SL.slab_001(model, layers=layers, vacuum=vac)
    exp_atoms = sum(1 for a in model["atoms"]
                    if round(float(a["fz"]) % 1.0, 3) in set(levels[:layers]))
    print("layers=%d vacuum=%.1f -> %d 原子, c=%.2f (原 %.2f)"
          % (layers, vac, len(s["atoms"]), s["cell"][2], c0))
    check("原子数正确", len(s["atoms"]) == exp_atoms, len(s["atoms"]))
    check("c = layers*c0 + vacuum", abs(s["cell"][2] - (c0 * layers + vac)) < 1e-6,
          s["cell"][2])
    check("键只连 slab 内原子",
          all(b["i"] < len(s["atoms"]) and b["j"] < len(s["atoms"])
              for b in s["bonds"]))
    check("记下了 slab 参数", s.get("slab", {}).get("layers") == layers)
    check("原结构未被改动", len(model["atoms"]) == n0)

s2 = SL.slab_001(model, layers=2, vacuum=15.0)
zs = [a["cart"][2] for a in s2["atoms"]]
span = max(zs) - min(zs)
check("原子 z 跨度小于新的 c", span < s2["cell"][2], "%.2f vs %.2f" % (span, s2["cell"][2]))
vac_frac = (s2["cell"][2] - span) / s2["cell"][2]
check("真空占比 > 10%", vac_frac > 0.10, "%.0f%%" % (100 * vac_frac))

geo = SL.render_structure(None, s2, opts={"width": 700, "height": 520}, return_geometry=True)
check("slab 能渲染", len(geo["atoms"]) == len(s2["atoms"]), len(geo["atoms"]))


chem = s2.get("chemistry") or {}
check("化学计量按 slab 重算（总和 = 原子数）",
      sum(chem.values()) == len(s2["atoms"]), chem)

print("slab: %d 项通过, %d 失败" % (ok[0], ok[1]))