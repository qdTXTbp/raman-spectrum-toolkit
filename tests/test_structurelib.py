# -*- coding: utf-8 -*-
"""晶体结构引擎自测：空间群表、CIF 解析、对称展开、成键判据、扩胞、出图。

为什么这些断言值得写：几何算错时图"照样能出"，只是原子少一半、键长多 0.3 Å——
眼睛不一定看得出来。这里全部对到文献值：锆石 Si–O 1.62 Å、Zr 配位 8，
方解石 Ca–O 2.36 Å、Ca 配位 6、C 配位 3，石英晶胞 113.0 Å³。
"""
import math
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import structurelib as S   # noqa: E402

ok = [0, 0]


def check(label, cond, extra=""):
    ok[0 if cond else 1] += 1
    print("  [%s] %s %s" % ("OK" if cond else "FAIL", label, extra))


def cif(cell, it, sites, name="X", extra_lines=()):
    lines = ["data_" + name,
             "_cell_length_a %s" % cell[0], "_cell_length_b %s" % cell[1],
             "_cell_length_c %s" % cell[2],
             "_cell_angle_alpha %s" % cell[3], "_cell_angle_beta %s" % cell[4],
             "_cell_angle_gamma %s" % cell[5],
             "_symmetry_Int_Tables_number %s" % it]
    lines += list(extra_lines)
    lines += ["loop_", "_atom_site_label", "_atom_site_fract_x", "_atom_site_fract_y",
              "_atom_site_fract_z"]
    for s in sites:
        lines.append("%s %s %s %s" % s)
    return "\n".join(lines) + "\n"


# 石英的教科书坐标是 P3121 设置下的 Si(0.4697,0,1/3)、O(0.4135,0.2669,0.1191)。
# 本表的 P3221 设置原点在 z 方向差 1/3，所以 Si 取 2/3、O 取 0.1191+2/3=0.7858；
# 这样 Si–O 才落在 1.60–1.62 Å（下面是断言）。直接照抄 0.1191 会得到 1.29/1.87 Å 的假键。
QUARTZ = cif((4.9134, 4.9134, 5.4052, 90, 90, 120), 154,
             [("Si1", 0.4697, 0.0, "0.6667"), ("O1", 0.4135, 0.2669, "0.7858")], "Quartz")
ZIRCON = cif((6.607, 6.607, 5.982, 90, 90, 90), 141,
             [("Zr1", 0.0, 0.75, 0.125), ("Si1", 0.0, 0.75, 0.625),
              ("O1", 0.0, 0.0664, 0.1953)], "Zircon")
CALCITE = cif((4.99, 4.99, 17.06, 90, 90, 120), 167,
              [("Ca1", 0.0, 0.0, 0.0), ("C1", 0.0, 0.0, 0.25),
               ("O1", 0.2568, 0.0, 0.25)], "Calcite")


def bond_lengths(model, e1, e2):
    out = []
    for bond in model["bonds"]:
        pair = {model["atoms"][bond["i"]]["element"], model["atoms"][bond["j"]]["element"]}
        if pair == {e1, e2}:
            out.append(bond["d"])
    return out


print("=== 空间群表 ===")
COUNTS = {1: 1, 2: 2, 3: 2, 14: 4, 62: 8, 141: 32, 154: 6, 167: 36, 192: 24,
          194: 24, 225: 192, 230: 96}
bad = [(n, len(S.symops_for(n)), want) for n, want in COUNTS.items()
       if len(S.symops_for(n)) != want]
check("常用空间群操作数与晶体学表一致", not bad, bad)
check("全部 230 个空间群都有操作", all(S.symops_for(n) for n in range(1, 231)),
      sum(1 for n in range(1, 231) if not S.symops_for(n)))
check("每个群都含恒等操作",
      all(any(rot == [[1, 0, 0], [0, 1, 0], [0, 0, 1]] and all(abs(t) < 1e-9 for t in trans)
              for rot, trans in S.symops_for(n)) for n in range(1, 231)))
check("I41/amd 有备选设置（双原点）", bool(S.symops_for(141, alt=True)))

print("=== 对称表达式解析 ===")
rot, trans = S.parse_symop("-x,1/2+y,z+1/2")
check("解析 -x,1/2+y,z+1/2", rot == [[-1, 0, 0], [0, 1, 0], [0, 0, 1]]
      and [round(t, 4) for t in trans] == [0.0, 0.5, 0.5], (rot, trans))
rot2, _ = S.parse_symop("x-y,x,z")
check("解析 x-y", rot2[0] == [1, -1, 0], rot2)
try:
    S.parse_symop("x,y")
    check("格式不对要报错", False)
except S.StructureError as exc:
    check("格式不对报 bad_symop", exc.code == "bad_symop", exc.code)

print("=== CIF 解析 ===")
st = S.parse_cif(QUARTZ)
check("读到空间群号", st["it_number"] == 154, st["it_number"])
check("读到晶胞", [round(v, 3) for v in st["cell"][:3]] == [4.913, 4.913, 5.405], st["cell"])
check("解析到 2 个位点", len(st["sites"]) == 2, len(st["sites"]))
check("元素从标签推断", [s["element"] for s in st["sites"]] == ["Si", "O"])
check("无告警", st["warnings"] == [], st["warnings"])

quoted = QUARTZ.replace("Si1 0.4697", "'Si1' 0.4697")
check("带引号的 CIF 也能读", len(S.parse_cif(quoted)["sites"]) == 2)
with_unc = cif((4.9134, 4.9134, 5.4052, 90, 90, 120), 154,
               [("Si1", "0.4697(3)", 0.0, "0.6667")], "Uncertainty")
check("不确定性数字 0.4697(3) 被清洗",
      abs(S.parse_cif(with_unc)["sites"][0]["fx"] - 0.4697) < 1e-9)
unknown = cif((5, 5, 5, 90, 90, 90), 1, [("C1", ".", 0.0, 0.0)], "Unknown")
try:
    S.parse_cif(unknown)
    check("未知坐标的位点应跳过", False)
except S.StructureError as exc:
    check("全是未知坐标时报 no_atoms", exc.code == "no_atoms", exc.code)
try:
    S.parse_cif("data_X\n_cell_length_a 5\n")
    check("缺晶胞参数应报错", False)
except S.StructureError as exc:
    check("缺晶胞参数报 missing_cell", exc.code == "missing_cell", exc.code)

print("=== 晶胞几何 ===")
v_quartz = S.cell_volume((4.9134, 4.9134, 5.4052, 90, 90, 120))
check("石英晶胞体积 113.0 Å³", abs(v_quartz - 113.0) < 1.0, "%.2f" % v_quartz)
v_cubic = S.cell_volume((5.0, 5.0, 5.0, 90, 90, 90))
check("立方晶胞 = a³", abs(v_cubic - 125.0) < 1e-6, v_cubic)

print("=== 对称展开 ===")
m_quartz = S.build_model(S.parse_cif(QUARTZ))
check("石英展开 9 个原子", len(m_quartz["atoms"]) == 9, len(m_quartz["atoms"]))
check("石英 Si3 O6", S.element_counts(m_quartz) == {"Si": 3, "O": 6},
      S.element_counts(m_quartz))

m_zircon = S.build_model(S.parse_cif(ZIRCON))
check("锆石展开 24 个原子", len(m_zircon["atoms"]) == 24, len(m_zircon["atoms"]))
check("锆石 Zr4 Si4 O16", S.element_counts(m_zircon) == {"Zr": 4, "Si": 4, "O": 16},
      S.element_counts(m_zircon))
check("锆石自动选对了原点设置",
      abs(m_zircon["volume"] - 261.13) < 0.5, "%.2f" % m_zircon["volume"])

m_calcite = S.build_model(S.parse_cif(CALCITE))
check("方解石展开 30 个原子", len(m_calcite["atoms"]) == 30, len(m_calcite["atoms"]))

print("=== 成键与配位（对文献值）===")
si_o = bond_lengths(m_zircon, "Si", "O")
check("锆石 Si–O = 1.62 Å", si_o and abs(sum(si_o) / len(si_o) - 1.62) < 0.03,
      "%.3f" % (sum(si_o) / len(si_o)) if si_o else "-")
zr_o = bond_lengths(m_zircon, "Zr", "O")
check("锆石 Zr–O 在 2.13–2.27 Å", zr_o and 2.10 < min(zr_o) and max(zr_o) < 2.30,
      "%.2f-%.2f" % (min(zr_o), max(zr_o)) if zr_o else "-")
co_z = S.coordination(m_zircon)["by_element"]
check("锆石 Si 配位数 4", co_z["Si"]["min"] == 4 == co_z["Si"]["max"], co_z["Si"])
check("锆石 Zr 配位数 8", co_z["Zr"]["min"] == 8 == co_z["Zr"]["max"], co_z["Zr"])

ca_o = bond_lengths(m_calcite, "Ca", "O")
check("方解石 Ca–O = 2.36 Å", ca_o and abs(ca_o[0] - 2.36) < 0.02, "%.3f" % ca_o[0])
c_o = bond_lengths(m_calcite, "C", "O")
check("方解石 C–O = 1.28 Å", c_o and abs(c_o[0] - 1.28) < 0.02, "%.3f" % c_o[0])
co_c = S.coordination(m_calcite)["by_element"]
check("方解石 Ca 配位数 6", co_c["Ca"]["min"] == 6 == co_c["Ca"]["max"], co_c["Ca"])
check("方解石 C 配位数 3", co_c["C"]["min"] == 3 == co_c["C"]["max"], co_c["C"])

check("成键不跨阳离子（Zr–Si 2.99 Å 不算键）",
      not bond_lengths(m_zircon, "Zr", "Si"), bond_lengths(m_zircon, "Zr", "Si"))
check("全部键里没有重叠原子", all(b["d"] > 0.7 for b in m_zircon["bonds"]),
      min(b["d"] for b in m_zircon["bonds"]))

print("=== 石英的键长与多面体 ===")
si_o_q = bond_lengths(m_quartz, "Si", "O")
check("石英 Si–O = 1.60–1.62 Å",
      si_o_q and 1.59 < sum(si_o_q) / len(si_o_q) < 1.63,
      "%.3f" % (sum(si_o_q) / len(si_o_q)) if si_o_q else "-")
co_q = S.coordination(m_quartz)["by_element"]
check("石英 Si 配位数 4", co_q["Si"]["min"] == 4 == co_q["Si"]["max"], co_q["Si"])
dist_q = S.distortion(m_quartz)
tetra = [r for r in dist_q if r["element"] == "Si" and r["cn"] == 4]
check("石英 SiO4 四面体体积 2.1±0.2 Å³",
      tetra and all(1.9 < r["volume"] < 2.4 for r in tetra),
      [round(r["volume"], 3) for r in tetra])
check("石英四面体接近理想（Baur 畸变 < 2%）",
      tetra and all(r["baur"] < 2.0 for r in tetra),
      [round(r["baur"], 2) for r in tetra])

print("=== 粉末衍射 ===")
check("Si 的 f0(0) ≈ 14", abs(S.scattering_factor("Si", 0.0) - 14.0) < 0.05,
      "%.3f" % S.scattering_factor("Si", 0.0))
check("O 的 f0(0) ≈ 8", abs(S.scattering_factor("O", 0.0) - 8.0) < 0.05,
      "%.3f" % S.scattering_factor("O", 0.0))
check("石英 (101) 面间距 3.343 Å",
      abs((S.d_spacing((4.9134, 4.9134, 5.4052, 90, 90, 120), (1, 0, 1)) or 0) - 3.343) < 0.01,
      "%.3f" % (S.d_spacing((4.9134, 4.9134, 5.4052, 90, 90, 120), (1, 0, 1)) or 0))

pat_q = S.powder_pattern(m_quartz, two_theta=(10, 60), fwhm=0.12)
top_q = pat_q["labelled"][0]
check("石英最强峰 2θ ≈ 26.6°", abs(top_q["two_theta"] - 26.64) < 0.3,
      "%.2f° (%d%d%d)" % (top_q["two_theta"], top_q["h"], top_q["k"], top_q["l"]))
check("石英最强峰 d ≈ 3.34 Å", abs(top_q["d"] - 3.343) < 0.02, "%.3f" % top_q["d"])
check("衍射曲线归一化到 100", abs(max(pat_q["intensity"]) - 100.0) < 0.5,
      max(pat_q["intensity"]))

pat_c = S.powder_pattern(m_calcite, two_theta=(10, 70), fwhm=0.15)
top_c = pat_c["labelled"][0]
check("方解石最强峰 2θ ≈ 29.4°（104）", abs(top_c["two_theta"] - 29.40) < 0.3,
      "%.2f° (%d%d%d)" % (top_c["two_theta"], top_c["h"], top_c["k"], top_c["l"]))
check("模拟衍射是'相对强度'口径", "wavelength" in pat_q and pat_q["wavelength"] > 1.5)

print("=== 无序占位 ===")
DISORDER = cif((4.9134, 4.9134, 5.4052, 90, 90, 120), 1,
               [("Si1", 0.1, 0.1, 0.1), ("Al1", 0.1, 0.1, 0.1), ("O1", 0.4, 0.4, 0.4)], "Disorder")
st_d = S.parse_cif(DISORDER)
st_d["sites"][0]["occ"] = 0.56
st_d["sites"][1]["occ"] = 0.44
m_d = S.build_model(st_d)
check("同坐标两物种合并成一个原子", len(m_d["atoms"]) == 2, len(m_d["atoms"]))
check("占位度高的留下（Si 0.56）", m_d["atoms"][0]["element"] == "Si", m_d["atoms"][0]["element"])
check("另一物种记进 mixed", m_d["mixed"] and m_d["mixed"][0]["species"][1][0] == "Al",
      m_d["mixed"][0]["species"] if m_d["mixed"] else "-")
check("化学计量按占位度加权", abs(m_d["chemistry"].get("Al", 0) - 0.44) < 1e-6, m_d["chemistry"])

print("=== 扩胞 ===")
big = S.supercell(m_quartz, (2, 2, 1))
check("2×2×1 原子数 = 4 倍", len(big["atoms"]) == 4 * len(m_quartz["atoms"]),
      "%d -> %d" % (len(m_quartz["atoms"]), len(big["atoms"])))
check("2×2×1 体积 = 4 倍", abs(big["volume"] - 4 * m_quartz["volume"]) < 0.5)
check("扩胞后 a、b 翻倍",
      abs(big["cell"][0] - 2 * m_quartz["cell"][0]) < 1e-6
      and abs(big["cell"][2] - m_quartz["cell"][2]) < 1e-6, big["cell"])

print("=== 出图 ===")
if not S._HAVE_PIL:
    print("  跳过：没有 Pillow（pip install pillow 后再跑这一段）")
    tmp = None
    png = None
else:
    tmp = tempfile.mkdtemp(prefix="rst_struct_")
    png = os.path.join(tmp, "q.png")
    geo = S.render_structure(png, m_zircon, title="Zircon", return_geometry=True,
                             opts={"width": 640, "height": 480})
    check("返回几何信息", geo and len(geo["atoms"]) == len(m_zircon["atoms"]), len(geo["atoms"]))
    check("PNG 已落盘且非空", os.path.isfile(png) and os.path.getsize(png) > 5000,
          os.path.getsize(png) if os.path.exists(png) else 0)
    check("尺寸按参数走", geo["width"] == 640 and geo["height"] == 480,
          (geo["width"], geo["height"]))
    xs = [a["x"] for a in geo["atoms"]]
    ys = [a["y"] for a in geo["atoms"]]
    check("原子在画布内",
          all(0 <= x <= 640 for x in xs) and all(0 <= y <= 480 for y in ys),
          (round(min(xs)), round(max(xs)), round(min(ys)), round(max(ys))))
    # 版面改成"先给文字留位"之后，判据要对着 plot 矩形而不是整幅画布：
    # 留了图例列和标题带，结构本来就该只占 plot 那部分。
    plot = geo["boxes"]["plot"]
    plot_w = plot[2] - plot[0]
    plot_h = plot[3] - plot[1]
    check("原子云铺得开（不是中间一粒米）",
          (max(xs) - min(xs)) > plot_w * 0.45 and (max(ys) - min(ys)) > plot_h * 0.45,
          (round(max(xs) - min(xs)), round(max(ys) - min(ys)), plot_w, plot_h))
    check("深度序可用（无 NaN）", all(a["depth"] == a["depth"] for a in geo["atoms"]))
    check("球半径为正", all(a["r"] > 0 for a in geo["atoms"]))

    print("=== 遮挡顺序与透视 ===")
    _two = {"atoms": [
        {"element": "O", "cart": (0., 0., -2.), "r": 0.66, "occ": 1.0,
         "fx": 0, "fy": 0, "fz": 0, "label": "O1", "moment": None},
        {"element": "Na", "cart": (0., 0., 2.), "r": 1.02, "occ": 1.0,
         "fx": 0, "fy": 0, "fz": 0, "label": "Na1", "moment": None}],
        "bonds": [], "cell_matrix": ((6, 0, 0), (0, 6, 0), (0, 0, 6)),
        "sg_name": "", "it_number": None}
    _g2 = S.render_structure(None, _two, return_geometry=True,
                             opts={"width": 420, "height": 320, "yaw": 0., "pitch": 0.})
    check("远处的原子先画（近的盖住远的）", _g2["draw_order"] == [1, 0], _g2["draw_order"])
    _rn = [a for a in _g2["atoms"] if a["element"] == "Na"][0]["r"]
    _ro = [a for a in _g2["atoms"] if a["element"] == "O"][0]["r"]
    check("近处原子按透视放大（半径也乘透视因子）", _ro / 0.66 > _rn / 1.02,
          "O %.2f Na %.2f" % (_ro, _rn))

    # 点选要落在"看得见的那颗"上
    _geo = [{"index": 1, "element": "Na", "x": 100, "y": 100, "r": 20, "depth": -2.0},
            {"index": 0, "element": "O", "x": 100, "y": 100, "r": 18, "depth": 2.0}]
    check("点选命中前排原子", S.pick_atom(_geo, 100, 100)["element"] == "O")
    check("点空白返回 None", S.pick_atom(_geo, 400, 400) is None)

    _gi = S.render_structure(None, m_quartz, return_geometry=True,
                             opts={"width": 600, "height": 480})
    check("geometry.index 覆盖所有原子",
          sorted(a["index"] for a in _gi["atoms"]) == list(range(len(m_quartz["atoms"]))))
    check("geometry.index 的元素对得上",
          all(m_quartz["atoms"][a["index"]]["element"] == a["element"] for a in _gi["atoms"]))

    print("=== 四种显示样式 ===")
    _styles = {}
    for _style in ("ball", "poly", "spacefill", "wire"):
        _g = S.render_structure(None, m_zircon, return_geometry=True,
                                opts={"width": 700, "height": 560, "style": _style})
        _styles[_style] = [a["r"] for a in _g["atoms"]]
    check("线框：视半径明显更小",
          max(_styles["wire"]) < max(_styles["ball"]) * 0.5,
          "%.2f vs %.2f" % (max(_styles["wire"]), max(_styles["ball"])))
    check("空间填充：视半径明显更大",
          max(_styles["spacefill"]) > max(_styles["ball"]) * 1.5,
          "%.2f vs %.2f" % (max(_styles["spacefill"]), max(_styles["ball"])))
    # 多面体顶点落在周期像上时，那些原子必须补画，否则顶点悬空（实测 21%）
    _tiny = {"atoms": [
        {"element": "Si", "cart": (0., 0., 0.), "r": 1.11, "occ": 1.0,
         "fx": 0, "fy": 0, "fz": 0, "label": "Si1", "moment": None},
        {"element": "O", "cart": (1., 0., 0.), "r": 0.66, "occ": 1.0,
         "fx": 0, "fy": 0, "fz": 0, "label": "O1", "moment": None},
        {"element": "O", "cart": (0., 1., 0.), "r": 0.66, "occ": 1.0,
         "fx": 0, "fy": 0, "fz": 0, "label": "O2", "moment": None},
        {"element": "O", "cart": (0., 0., 1.), "r": 0.66, "occ": 1.0,
         "fx": 0, "fy": 0, "fz": 0, "label": "O3", "moment": None}],
        "bonds": [{"i": 0, "j": 1, "d": 1.0, "shift": (0, 0, 0)},
                  {"i": 0, "j": 2, "d": 1.0, "shift": (0, 0, 0)},
                  {"i": 0, "j": 3, "d": 1.0, "shift": (0, 0, 0)},
                  {"i": 0, "j": 1, "d": 1.0, "shift": (1, 0, 0), "image": True}],
        "cell_matrix": ((4, 0, 0), (0, 4, 0), (0, 0, 4)), "sg_name": "", "it_number": None}
    _tp = S.polyhedra(_tiny)
    check("跨像键也算进配位", _tp and _tp[0]["cn"] == 4,
          _tp[0]["cn"] if _tp else None)
    _tg = S.render_structure(None, _tiny, return_geometry=True,
                             opts={"width": 420, "height": 320, "style": "poly"})
    _extra = [a for a in _tg["atoms"] if a["index"] < 0]
    check("多面体视图补画周期像顶点原子", len(_extra) == 1, len(_extra))

    _polys = S.polyhedra(m_quartz)
    check("石英能算出 3 个 SiO4 四面体", len(_polys) == 3, len(_polys))
    check("每个四面体 4 个三角面",
          all(len(p["faces"]) == 4 for p in _polys),
          [len(p["faces"]) for p in _polys])
    _polys_z = S.polyhedra(m_zircon)
    check("锆石 Zr 是 8 配位多面体",
          any(p["cn"] == 8 for p in _polys_z), [p["cn"] for p in _polys_z][:5])

    print("=== 版面：文字不压结构 ===")

    def _area(a, b):
        if not a or not b:
            return 0
        w = min(a[2], b[2]) - max(a[0], b[0])
        h = min(a[3], b[3]) - max(a[1], b[1])
        return max(0, w) * max(0, h)

    for pos in ("right", "top", "bottom"):
        lay = S.render_structure(None, m_zircon, title="Zircon", return_geometry=True,
                                 opts={"width": 900, "height": 700, "legend": pos})
        box = lay["boxes"]
        model_box = lay["model_box"]
        check("%s：结构框不与标题重叠" % pos, _area(model_box, box["title"]) == 0,
              _area(model_box, box["title"]))
        check("%s：结构框不与图例重叠" % pos, _area(model_box, box["legend"]) == 0,
              _area(model_box, box["legend"]))
        check("%s：结构框不与信息行重叠" % pos, _area(model_box, box["info"]) == 0,
              _area(model_box, box["info"]))
        check("%s：结构框在 plot 区域内" % pos,
              model_box[0] >= box["plot"][0] - 2 and model_box[1] >= box["plot"][1] - 2
              and model_box[2] <= box["plot"][2] + 2 and model_box[3] <= box["plot"][3] + 2,
              (model_box, box["plot"]))

    hide = S.render_structure(None, m_zircon, title="", return_geometry=True,
                              opts={"width": 700, "height": 560, "legend": "none",
                                    "show_info": False})
    check("图例可隐藏", hide["boxes"]["legend"] is None)
    check("信息行可隐藏", hide["boxes"]["info"] is None)
    check("没有标题时不留标题带", hide["boxes"]["title"] is None)
    wide = S.render_structure(None, m_zircon, title="自定标题 · 可编辑", return_geometry=True,
                              opts={"width": 700, "height": 560, "legend": "right"})
    check("自定义标题不报错且留了标题带", wide["boxes"]["title"] is not None,
          wide["boxes"]["title"])

print("=== 晶体形貌（BDF / Wulff）===")
CUBIC = (5.0, 5.0, 5.0, 90.0, 90.0, 90.0)
f100, warn100 = S.parse_bdf_text("{100} 1.0")
check("家族写法 {100} 展开成 6 个面", len(f100) == 6 and not warn100,
      (len(f100), warn100))
cube = S.wulff(CUBIC, f100)
check("立方体：6 面 8 顶点", cube["count"] == 6 and len(cube["vertices"]) == 8,
      (cube["count"], len(cube["vertices"])))
check("立方体体积 = a³（5 Å 晶胞 → 125 Å³）", abs(cube["volume"] - 125.0) < 0.5,
      "%.2f" % cube["volume"])

f_oct, _w = S.parse_bdf_text("{111} 1.0")
octa = S.wulff(CUBIC, f_oct)
check("八面体：8 面 6 顶点", octa["count"] == 8 and len(octa["vertices"]) == 6,
      (octa["count"], len(octa["vertices"])))

f_cubo, _w = S.parse_bdf_text("{100} 1.0\n{111} 2.0")
cubo = S.wulff(CUBIC, f_cubo)
check("立方八面体：14 面 12 顶点",
      cubo["count"] == 14 and len(cubo["vertices"]) == 12,
      (cubo["count"], len(cubo["vertices"])))
check("立方八面体含两种单形",
      {S.form_key(f["hkl"]) for f in cubo["faces"]} == {"{100}", "{111}"},
      sorted({S.form_key(f["hkl"]) for f in cubo["faces"]}))

f_rho, _w = S.parse_bdf_text("{100} 1.0\n{110} 1.0")
rho = S.wulff(CUBIC, f_rho)
check("菱形十二面体：12 面 14 顶点",
      rho["count"] == 12 and len(rho["vertices"]) == 14,
      (rho["count"], len(rho["vertices"])))

bad_faces, bad_warn = S.parse_bdf_text("这不是 BDF\n1 0 0 1.0")
check("坏行被记进 warnings 且不影响好行", bad_warn and len(bad_faces) == 1,
      (bad_warn, len(bad_faces)))
try:
    S.wulff(CUBIC, [])
    check("空 BDF 要报错", False)
except S.StructureError as exc:
    check("空 BDF 报 no_faces", exc.code == "no_faces", exc.code)

if S._HAVE_PIL:
    morph_png = os.path.join(tempfile.mkdtemp(prefix="rst_morph_"), "morph.png")
    mg = S.render_morphology(morph_png, cubo, title="立方八面体", return_geometry=True)
    check("形貌图已生成", os.path.isfile(morph_png) and os.path.getsize(morph_png) > 5000,
          os.path.getsize(morph_png) if os.path.exists(morph_png) else 0)
    check("形貌图统计到两种单形", len(mg["forms"]) == 2, mg["forms"])

print("=== 磁矩 ===")
FE_CIF = """data_Fe
_cell_length_a 4.0
_cell_length_b 4.0
_cell_length_c 4.0
_cell_angle_alpha 90
_cell_angle_beta 90
_cell_angle_gamma 90
_symmetry_Int_Tables_number 221
loop_
_atom_site_label
_atom_site_fract_x
_atom_site_fract_y
_atom_site_fract_z
_atom_site_moment_cartn_x
_atom_site_moment_cartn_y
_atom_site_moment_cartn_z
Fe1 0.0 0.0 0.0 0.0 0.0 3.2
"""
m_fe = S.build_model(S.parse_cif(FE_CIF))
with_moment = [a for a in m_fe["atoms"] if a.get("moment")]
check("读到磁矩", len(with_moment) == len(m_fe["atoms"]) and len(with_moment) > 0,
      "%d/%d" % (len(with_moment), len(m_fe["atoms"])))
arrows = S.magnetic_arrows(m_fe)
check("磁矩箭头数 = 位点数", len(arrows) == len(with_moment), len(arrows))
check("磁矩大小读对（3.2 μB）", abs(arrows[0]["magnitude"] - 3.2) < 1e-6,
      arrows[0]["magnitude"] if arrows else "-")
no_moment = S.magnetic_arrows(m_zircon)
check("没有磁矩时不画箭头", not no_moment, len(no_moment))

print("=== 体数据（CUBE / 切片 / 等值面）===")
SIGMA = 0.8
NG = 41
SPAN_LO, SPAN_HI = -4.0, 4.0
STEP = (SPAN_HI - SPAN_LO) / (NG - 1)
_cube_lines = ["synthetic gaussian (ANGSTROM)", "level test",
               "    0   %.6f %.6f %.6f" % (SPAN_LO, SPAN_LO, SPAN_LO),
               "%d   %.6f 0.0 0.0" % (NG, STEP),
               "%d   0.0 %.6f 0.0" % (NG, STEP),
               "%d   0.0 0.0 %.6f" % (NG, STEP)]
_vals = []
for _i in range(NG):
    for _j in range(NG):
        for _k in range(NG):
            _x = SPAN_LO + _i * STEP
            _y = SPAN_LO + _j * STEP
            _z = SPAN_LO + _k * STEP
            _vals.append("%.6f" % math.exp(-(_x * _x + _y * _y + _z * _z)
                                           / (2 * SIGMA * SIGMA)))
CUBE_TEXT = "\n".join(_cube_lines) + "\n" + " ".join(_vals) + "\n"

vol = S.read_volume(CUBE_TEXT)
check("CUBE 形状读对", tuple(vol["shape"]) == (NG, NG, NG), vol["shape"])
check("CUBE 单位认作 Å（注释里写了 ANGSTROM）", vol["unit"] == "angstrom", vol["unit"])
check("CUBE 棱长 = 8 Å", abs(S.volume_lengths(vol)[0] - 8.0) < 1e-3,
      "%.3f" % S.volume_lengths(vol)[0])

sl = S.slice_grid(vol, axis=2)
check("切片中心值 ≈ 1", abs(sl["grid"][NG // 2][NG // 2] - 1.0) < 0.02,
      "%.4f" % sl["grid"][NG // 2][NG // 2])
check("切片范围 = 8×8 Å",
      abs((sl["u"][-1] - sl["u"][0]) - 8.0) < 1e-3 and abs((sl["v"][-1] - sl["v"][0]) - 8.0) < 1e-3,
      (round(sl["u"][-1] - sl["u"][0], 3), round(sl["v"][-1] - sl["v"][0], 3)))
check("切片值域 0–1", abs(sl["max"] - 1.0) < 0.02 and sl["min"] < 0.01,
      (round(sl["min"], 4), round(sl["max"], 4)))

surf = S.iso_surface(vol, 0.5)
_r = max(math.sqrt(p[0] ** 2 + p[1] ** 2 + p[2] ** 2)
         for tri in surf["triangles"] for p in tri)
_expect = SIGMA * math.sqrt(2 * math.log(2))
check("等值面半径误差 < 2%（σ√(2ln2)=0.942 Å）",
      abs(_r - _expect) / _expect < 0.02,
      "%.4f vs %.4f (%.2f%%)" % (_r, _expect, 100 * abs(_r - _expect) / _expect))
check("等值面三角形数量合理", 200 < surf["count"] < 5000, surf["count"])

bad_cube = "\n".join(_cube_lines) + "\n1.0 1.0\n"
try:
    S.read_volume(bad_cube)
    check("数据不足的 CUBE 要报错", False)
except S.StructureError as exc:
    check("数据不足报 bad_cube_data", exc.code == "bad_cube_data", exc.code)

XSF_TEXT = "ATOMS\nBEGIN_BLOCK_DATAGRID_3D\ndata\ndensity\nBEGIN_DATAGRID_3D\n" + \
           "0.0 0.0 0.0\n2 2 2\n2.0 0.0 0.0\n0.0 2.0 0.0\n0.0 0.0 2.0\n" + \
           " ".join(["0.5"] * 8) + "\nEND_DATAGRID_3D\nEND_BLOCK_DATAGRID_3D\n"
xsf = S.read_volume(XSF_TEXT)
check("XSF 形状读对", tuple(xsf["shape"]) == (2, 2, 2), xsf["shape"])
check("XSF 轴步长按下标平均", abs(xsf["axes"][0][0] - 1.0) < 1e-6,
      xsf["axes"][0][0])

if S._HAVE_PIL:
    _dir = tempfile.mkdtemp(prefix="rst_vol_")
    _p1 = os.path.join(_dir, "slice.png")
    _p2 = os.path.join(_dir, "iso.png")
    S.render_slice(_p1, sl, title="切片", opts={"levels": [0.3, 0.6]})
    S.render_isosurface(_p2, surf, title="等值面")
    check("切片图已生成", os.path.isfile(_p1) and os.path.getsize(_p1) > 5000,
          os.path.getsize(_p1) if os.path.exists(_p1) else 0)
    check("等值面图已生成", os.path.isfile(_p2) and os.path.getsize(_p2) > 5000,
          os.path.getsize(_p2) if os.path.exists(_p2) else 0)

print("=== 实测 XRD 比对 ===")
_sim_q = S.powder_pattern(m_quartz, two_theta=(5, 60), fwhm=0.12)
import random as _random
_random.seed(5)
_lines = ["# 2theta,intensity", ";; synthetic"]
# 合成实测谱：已知零点 +0.15°、2% 噪声、5% 本底（真实实验的大致量级）。
# 早先这里把信号砍到 8%，噪声占比反而超过信号，任何峰判别都失去意义。
for _x, _y in zip(_sim_q["two_theta"], _sim_q["intensity"]):
    _lines.append("%.4f,%.3f" % (_x + 0.15, 1.0 * _y + 5.0 + _random.gauss(0, 1.5)))
_meas = S.read_powder_pattern("\n".join(_lines))
check("读入实测谱并归一化到 100", abs(max(_meas["intensity"]) - 100.0) < 1e-6,
      max(_meas["intensity"]))
check("实测谱按 2θ 升序", all(_meas["two_theta"][i] <= _meas["two_theta"][i + 1]
                          for i in range(len(_meas["two_theta"]) - 1)))
_peaks = S.pick_powder_peaks(_meas["two_theta"], _meas["intensity"])
check("找得到实测峰", len(_peaks) >= 5, len(_peaks))

_res = S.match_powder(_sim_q, _meas)
check("同物相：零点偏移 ≈ +0.15°", abs(_res["shift"] - 0.15) <= 0.05, _res["shift"])
check("同物相：相关系数 ≥ 0.85", _res["r"] >= 0.85, _res["r"])
check("同物相：峰位命中率 ≥ 0.85", _res["recall"] >= 0.85, _res["recall"])
check("同物相：判定为可信匹配", _res["verdict"] == "good", _res["verdict"])
check("平均 |Δ2θ| < 0.1°", _res["mean_delta"] is not None and _res["mean_delta"] < 0.1,
      _res["mean_delta"])

_sim_z = S.powder_pattern(m_zircon, two_theta=(5, 60), fwhm=0.12)
_res_bad = S.match_powder(_sim_z, _meas)
check("错物相（锆石 vs 石英实测）判定不是可信",
      _res_bad["verdict"] != "good", _res_bad["verdict"])
check("错物相的峰位命中率明显更低", _res_bad["recall"] < _res["recall"],
      "%.2f vs %.2f" % (_res_bad["recall"], _res["recall"]))

if S._HAVE_PIL:
    _mp = os.path.join(tempfile.mkdtemp(prefix="rst_xrdm_"), "match.png")
    S.render_xrd_match(_mp, _meas, _sim_q, _res, title="比对")
    check("比对图已生成", os.path.isfile(_mp) and os.path.getsize(_mp) > 8000,
          os.path.getsize(_mp) if os.path.exists(_mp) else 0)

print("=== 文档 ===")
import jws2csv as J   # noqa: E402  （只为了核对说明书章节）

check("说明书版本 ≥ 2.6（跟着代码走）",
      tuple(int(x) for x in J._MANUAL_VERSION.split(".")[:2]) >= (2, 6),
      J._MANUAL_VERSION)
for _lang, _keys in (("zh", ("晶体结构视图", "衍射与几何", "体数据与形貌")),
                     ("en", ("Crystal structure view", "Diffraction and geometry",
                             "Volumetric data"))):
    _text = J.manual_text(_lang)
    check("说明书（%s）含三个新章节" % _lang,
          all(k in _text for k in _keys),
          [k for k in _keys if k not in _text])
    check("说明书（%s）章节数与代码一致" % _lang,
          len(J.manual_sections(_lang)) == 22, len(J.manual_sections(_lang)))
_line = [ln for ln in J.manual_text("zh").splitlines() if "XtalDraw" in ln]
check("说明书里 XtalDraw 已标为已实现",
      bool(_line) and "未实现" not in _line[0], _line[:1])

print("=== 依赖与可移植性 ===")
src = open(os.path.join(ROOT, "structurelib.py"), encoding="utf-8").read()
code = "\n".join(line for line in src.splitlines() if not line.lstrip().startswith("#"))
imports = [line for line in code.splitlines()
           if line.startswith("import ") or line.startswith("from ")]
banned = [line for line in imports
          if any(name in line for name in ("tkinter", "numpy", "matplotlib", "scipy"))]
check("不依赖 tkinter / numpy / matplotlib", not banned, banned)
check("数据表可独立加载", S._tables() is not None)

import shutil
if tmp:
    shutil.rmtree(tmp, ignore_errors=True)

print()
print("结构引擎自测：通过 %d 项，失败 %d 项" % (ok[0], ok[1]))
sys.exit(1 if ok[1] else 0)
