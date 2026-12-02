# -*- coding: utf-8 -*-
"""C7 磁矩箭头：数量、可见性、随晶胞缩放。

可见性用"箭头颜色的像素数"来判，不靠肉眼：
第一版把箭头画在深度排序里，被前景原子盖住，只剩 14 个像素——肉眼看图几乎发现不了。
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


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
files = sorted(glob.glob(os.path.join(ROOT, "工具数据", "晶体结构", "*.cif")))
if not files:
    print("  （没有 CIF，跳过）")
    print("\n磁矩自测：通过 0 项，失败 0 项（跳过）")
    sys.exit(0)

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_mag_tmp.png")


def build():
    st = SL.parse_cif(open(files[0], encoding="utf-8", errors="replace").read())
    return SL.build_model(st)


print("=== 箭头生成 ===")
model = build()
for atom in model["atoms"][:6]:
    atom["moment"] = (0.0, 0.0, 3.0)
arrows = SL.magnetic_arrows(model)
check("箭头数 = 带磁矩原子数", len(arrows) == 6, len(arrows))
check("箭头有方向（长度 > 0）", all(math.dist(a["start"], a["end"]) > 0.1 for a in arrows))
_len = math.dist(arrows[0]["start"], arrows[0]["end"])
check("长度按晶胞尺寸取（0.6–3.0 Å）", 0.6 <= _len <= 3.0, "%.2f Å" % _len)

model2 = build()
for atom in model2["atoms"][:6]:
    atom["moment"] = (0.0, 0.0, 3.0)
short = SL.magnetic_arrows(model2, scale=0.2)
check("显式 scale 生效", math.dist(short[0]["start"], short[0]["end"]) < _len,
      "%.2f vs %.2f" % (math.dist(short[0]["start"], short[0]["end"]), _len))

print("=== 渲染可见性 ===")
geo = SL.render_structure(OUT, model, opts={"width": 500, "height": 380},
                          return_geometry=True)
check("render 返回箭头计数", geo.get("arrows") == 6, geo.get("arrows"))

from PIL import Image   # noqa: E402


def count_color(path, target, tol=20):
    img = Image.open(path).convert("RGB")
    px = img.load()
    n = 0
    for y in range(img.height):
        for x in range(img.width):
            r, g, b = px[x, y]
            if abs(r - target[0]) <= tol and abs(g - target[1]) <= tol and abs(b - target[2]) <= tol:
                n += 1
    return n


_on = count_color(OUT, (226, 58, 200))
check("箭头在图上可见（品红像素 > 200）", _on > 200, _on)

model3 = build()
for atom in model3["atoms"][:6]:
    atom["moment"] = (0.0, 0.0, 3.0)
SL.render_structure(OUT, model3, opts={"width": 500, "height": 380, "magnetic": False})
_off = count_color(OUT, (226, 58, 200))
check("关掉磁矩后没有箭头像素", _off == 0, _off)

print("=== 边界 ===")
model4 = build()
SL.render_structure(OUT, model4, opts={"width": 320, "height": 240, "magnetic": True})
check("没有磁矩的结构也能渲染", os.path.getsize(OUT) > 2000)

model5 = build()
for atom in model5["atoms"][:3]:
    atom["moment"] = (0.0, 0.0, -3.0)
SL.render_structure(OUT, model5, opts={"width": 400, "height": 300}, return_geometry=True)
_blue = count_color(OUT, (40, 196, 224))
check("反平行磁矩用另一种颜色（青色）", _blue > 100, _blue)

try:
    os.remove(OUT)
except OSError:
    pass

print("\n磁矩自测：通过 %d 项，失败 %d 项" % (ok[0], ok[1]))
sys.exit(1 if ok[1] else 0)