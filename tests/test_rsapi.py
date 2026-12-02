# -*- coding: utf-8 -*-
"""G5 公开 Python API：不碰界面跑完整链路，数值要对。"""
import math
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import rsapi   # noqa: E402

ok = [0, 0]


def check(label, cond, extra=""):
    if cond:
        ok[0] += 1
        print("  [OK] %s %s" % (label, extra))
    else:
        ok[1] += 1
        print("  [FAIL] %s %s" % (label, extra))


xs = [400.0 + i * 0.5 for i in range(1201)]
ys = [0.02 * (x - 400) + 1.0 for x in xs]
for _c, _w, _a in ((520.0, 6.0, 10.0), (640.0, 8.0, 6.0), (880.0, 10.0, 3.0)):
    for i, x in enumerate(xs):
        ys[i] += _a * math.exp(-0.5 * ((x - _c) / _w) ** 2)
ys[300] += 40.0

print("=== 构造 ===")
sp = rsapi.Spectrum(xs, ys, name="synthetic")
check("长度正确", len(sp) == 1201)
_bad = False
try:
    rsapi.Spectrum([1, 2], [1])
except ValueError:
    _bad = True
check("x/y 长度不一致报错", _bad)

print("=== 去尖刺 ===")
clean = rsapi.despine(sp, sigma=4.0)
check("尖刺被拉平 40", abs(clean.y[300] - ys[300]) > 20)
check("原对象不变", abs(sp.y[300] - ys[300]) < 1e-9)

print("=== 去基线 ===")
flat = rsapi.baseline(clean, method="asls")
check("右端接近 0", abs(flat.y[-1]) < 0.5, "%.2f" % flat.y[-1])
check("峰保留", max(flat.y) > 5, "%.1f" % max(flat.y))
check("meta 记了方法", flat.meta.get("baseline") == "asls")

print("=== 找峰 ===")
pk = rsapi.find_peaks(flat)
top = sorted(d["x"] for d in pk[:3])
check("至少 3 个峰", len(pk) >= 3, len(pk))
check("峰位 520/640/880（±8）",
      all(abs(a - b) < 8 for a, b in zip(top, (520, 640, 880))),
      [round(v, 1) for v in top])

print("=== 多峰拟合 ===")
fit = rsapi.fit_peaks(flat, pk[:3])
check("R² > 0.99", fit.get("r2", 0) > 0.99, round(fit.get("r2", 0), 4))
check("结果带名称与轴标签",
      fit.get("name") == "synthetic" and "cm-1" in fit.get("xlabel", ""))

print("=== 读写往返 ===")
tmp = tempfile.mkdtemp(prefix="rsapi_")
path = os.path.join(tmp, "out.csv")
rsapi.save_csv(flat, path)
back = rsapi.load(path)
check("长度一致", len(back) == len(flat))
check("数值一致",
      max(abs(back.y[i] - flat.y[i]) for i in range(0, len(back), 97)) < 1e-6)

print("=== 单位换算 ===")
check("500 nm = 20000 cm⁻¹", abs(rsapi.convert(500, "nm", "cm-1") - 20000) < 1e-6)
check("20000 cm⁻¹ = 500 nm", abs(rsapi.convert(20000, "cm-1", "nm") - 500) < 1e-9)
check("1 eV = 8065.544 cm⁻¹", abs(rsapi.convert(1, "ev", "cm-1") - 8065.544) < 1e-3)
check("1 Å = 0.1 nm", abs(rsapi.convert(1, "ang", "nm") - 0.1) < 1e-12)

print("=== 不拉界面 ===")
import sys as _sys   # noqa: E402
check("导入 rsapi 不会创建 Tk 主窗口", "tkinter" not in _sys.modules or
      not any(getattr(m, "Tk", None) for m in [_sys.modules.get("rsapi")]))

print("\nAPI 自测：通过 %d 项，失败 %d 项" % (ok[0], ok[1]))
sys.exit(1 if ok[1] else 0)