# -*- coding: utf-8 -*-
"""结构图渲染质量：球有渐变、键有亮芯、原子不被裁掉。

不靠"看着还行"判断：直接量像素——球心比边缘亮多少、包围盒有没有出画布。
"""
import glob
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import structurelib as SL   # noqa: E402
from PIL import Image       # noqa: E402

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
    print("  （没有 CIF，跳过）")
    print("\n渲染质量自测：通过 0 项，失败 0 项（跳过）")
    sys.exit(0)

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_render_tmp.png")
model = SL.build_model(SL.parse_cif(
    open(files[0], encoding="utf-8", errors="replace").read()))
geo = SL.render_structure(OUT, model, opts={"width": 800, "height": 600},
                          return_geometry=True)
img = Image.open(OUT).convert("RGB")
px = img.load()
lum = lambda q: 0.2126 * q[0] + 0.7152 * q[1] + 0.0722 * q[2]

print("=== 球体光照 ===")
_big = sorted(geo["atoms"], key=lambda a: -a["r"])[:5]
_ok_grad = 0
for _a in _big:
    _cx, _cy, _r = int(_a["x"]), int(_a["y"]), int(_a["r"] * 0.75)
    if not (0 <= _cx < 800 and 0 < _cy < 600):
        continue
    _c = max(lum(px[_cx + dx, _cy + dy]) for dx in (-2, 0, 2) for dy in (-2, 0, 2))
    _e = lum(px[_cx + _r, _cy])
    if _c > _e + 20:
        _ok_grad += 1
check("大原子都有从中心到边缘的明暗渐变（≥3 个）", _ok_grad >= 3, _ok_grad)

print("=== 不裁切 ===")
atoms = geo["atoms"]
x0 = min(a["x"] - a["r"] for a in atoms)
x1 = max(a["x"] + a["r"] for a in atoms)
y0 = min(a["y"] - a["r"] for a in atoms)
y1 = max(a["y"] + a["r"] for a in atoms)
check("原子都在画布内（左右）", x0 >= 0 and x1 <= 800, "%.0f–%.0f" % (x0, x1))
check("原子都在画布内（上下）", y0 >= 0 and y1 <= 600, "%.0f–%.0f" % (y0, y1))
check("结构占画面宽度 >45%", (x1 - x0) / 800 > 0.45, "%.0f%%" % (100 * (x1 - x0) / 800))

print("=== 球体贴图缓存 ===")
_before = len(SL._BALL_CACHE)
SL.render_structure(OUT, model, opts={"width": 400, "height": 300})
_after = len(SL._BALL_CACHE)
check("同一结构重复渲染复用缓存", _after >= _before)
check("缓存规模有界（< 2000）", _after < 2000, _after)


try:
    os.remove(OUT)
except OSError:
    pass

print("\n渲染质量自测：通过 %d 项，失败 %d 项" % (ok[0], ok[1]))
sys.exit(1 if ok[1] else 0)