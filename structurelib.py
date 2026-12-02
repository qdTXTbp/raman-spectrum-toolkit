# -*- coding: utf-8 -*-
"""晶体结构引擎：CIF 解析 · 对称展开 · 成键 · 三维渲染。

设计约束（与主程序的既有策略一致）：
  * 不 import tkinter、不 import numpy、不 import matplotlib；
  * Pillow 可选导入，缺了只影响出图，解析与几何照常；
  * 纯标准库 + 内置静态表（structure_data），运行时零第三方依赖。

坐标约定：分数坐标 (fx,fy,fz) 经晶胞矩阵换算成笛卡尔坐标，a 轴沿 x。
"""
from __future__ import annotations

import math
import os
import re

try:
    from PIL import Image, ImageDraw, ImageFont
    _HAVE_PIL = True
except Exception:          # noqa: BLE001
    Image = ImageDraw = ImageFont = None
    _HAVE_PIL = False

try:
    import structure_data as D
except Exception:          # noqa: BLE001
    D = None


class StructureError(Exception):
    """结构相关的错误（带 code，文案由界面层决定）。"""

    def __init__(self, code, **detail):
        super().__init__(code)
        self.code = code
        self.detail = detail


# ---------------------------------------------------------------------------
# 静态表
# ---------------------------------------------------------------------------
def _tables():
    if D is None:
        raise StructureError("no_data_table")
    return D




# ---- 球体贴图缓存（渲染质量优化）----
# 每个 (半径, 颜色, 明度) 只生成一次，之后直接 paste。比每个原子画 30 个同心圆快得多，
# 也比"平涂圆 + 一个小高光"更像球：边缘暗、偏左上亮，符合单光源直觉。
_BALL_CACHE = {}


def _ball_sprite(radius, color, shade=1.0, alpha=255):
    """生成一个带径向渐变的球体贴图（RGBA）。"""
    key = (int(radius), tuple(color), round(float(shade), 3), int(alpha))
    hit = _BALL_CACHE.get(key)
    if hit is not None:
        return hit
    r = max(1, int(radius))
    size = r * 2 + 2
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    base = [c * float(shade) for c in color]
    cx = cy = size / 2.0
    for k in range(r, 0, -1):
        t = k / float(r)                       # 1 = 边缘，0 = 圆心
        # 光照：左上亮、右下暗；用 1 - t^2 做球面法向的近似。
        # 底亮度从 0.55 提到 0.68：小原子（O 只有 8px 半径）边缘全黑会像个甜甜圈。
        lit = 0.68 + 0.32 * (1.0 - t * t)
        # 左上那一侧再亮一点（方向性），右下略压暗
        ox = -r * 0.28 * (1.0 - t)
        oy = -r * 0.28 * (1.0 - t)
        col = tuple(min(255, int(max(0, c * lit + 40 * (1.0 - t) ** 3 * (c / 255.0))))
                    for c in base)
        d.ellipse([cx - k + ox, cy - k + oy, cx + k + ox, cy + k + oy], fill=col + (alpha,))
    # 镜面高光：左上一个小亮点。只有漫反射的球看起来像"塑料"，加了高光才有体积感
    # （VESTA / 3Dmol 的球都是"漫反射 + 一点镜面"两层）。
    if r >= 4:
        hr = max(1.0, r * 0.30)
        hx = cx - r * 0.34
        hy = cy - r * 0.36
        d.ellipse([hx - hr, hy - hr, hx + hr, hy + hr],
                  fill=(min(255, int(base[0] * 0.35 + 165)),
                        min(255, int(base[1] * 0.35 + 165)),
                        min(255, int(base[2] * 0.35 + 165)),
                        int(alpha * 0.55)))
    # 最外一圈画一道稍暗的轮廓，深色背景上轮廓才不会糊掉
    d.ellipse([cx - r, cy - r, cx + r, cy + r],
              outline=(max(0, int(base[0] * 0.45)), max(0, int(base[1] * 0.45)),
                       max(0, int(base[2] * 0.45)), min(255, alpha)),
              width=1)
    _BALL_CACHE[key] = img
    return img


def element_radius(sym):
    return _tables().RADII.get(sym, 1.40)


def element_color(sym):
    return _tables().COLORS.get(sym, (0xB0, 0xB0, 0xB8))


def element_name_zh(sym):
    return _tables().NAMES_ZH.get(sym, sym)


# ---------------------------------------------------------------------------
# CIF 词法
# ---------------------------------------------------------------------------
def _tokens(text):
    """把 CIF 拆成 token；处理引号、分号块、注释。"""
    out = []
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if ch in " \t\r\n":
            i += 1
            continue
        if ch == "#":
            while i < n and text[i] != "\n":
                i += 1
            continue
        if ch == "'" or ch == '"':
            quote = ch
            i += 1
            buf = []
            while i < n:
                if text[i] == quote:
                    if i + 1 < n and text[i + 1] == quote:
                        buf.append(quote)
                        i += 2
                        continue
                    i += 1
                    break
                buf.append(text[i])
                i += 1
            out.append("".join(buf))
            continue
        if ch == ";" and (i == 0 or text[i - 1] == "\n"):
            i += 1
            buf = []
            while i < n:
                if text[i] == "\n" and i + 1 < n and text[i + 1] == ";":
                    i += 2
                    break
                if text[i] == "\n" and i + 1 >= n:
                    i += 1
                    break
                buf.append(text[i])
                i += 1
            out.append("".join(buf).strip("\n"))
            continue
        j = i
        while j < n and text[j] not in " \t\r\n":
            j += 1
        out.append(text[i:j])
        i = j
    return out


def _num(value):
    """CIF 数字：支持 10.23(4)；. 与 ? 视为未知。"""
    if value is None:
        return None
    text = str(value).strip()
    if text in ("", ".", "?"):
        return None
    m = re.match(r"^([+-]?\d*\.?\d+(?:[eE][+-]?\d+)?)(\(\d+\))?$", text)
    if m:
        try:
            return float(m.group(1))
        except ValueError:
            return None
    try:
        return float(text)
    except ValueError:
        return None


def _blocks(tokens):
    """切成 {name, items:[(tag, value)], loops:[(tags, rows)]}。"""
    blocks, cur = [], None
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        low = tok.lower()
        if low.startswith("data_"):
            cur = {"name": tok[5:], "items": [], "loops": []}
            blocks.append(cur)
            i += 1
            continue
        if cur is None:
            cur = {"name": "", "items": [], "loops": []}
            blocks.append(cur)
        if low == "loop_":
            i += 1
            tags = []
            while i < len(tokens) and tokens[i].startswith("_"):
                tags.append(tokens[i].lower())
                i += 1
            values = []
            while i < len(tokens):
                head = tokens[i].lower()
                if head == "loop_" or head.startswith("data_") or head.startswith("_"):
                    break
                values.append(tokens[i])
                i += 1
            rows = []
            if tags:
                width = len(tags)
                for start in range(0, len(values) - width + 1, width):
                    rows.append(values[start:start + width])
            cur["loops"].append((tags, rows))
            continue
        if tok.startswith("_"):
            if i + 1 < len(tokens) and not tokens[i + 1].startswith("_"):
                cur["items"].append((low, tokens[i + 1]))
                i += 2
            else:
                cur["items"].append((low, ""))
                i += 1
            continue
        i += 1
    return blocks


# ---------------------------------------------------------------------------
# 对称操作
# ---------------------------------------------------------------------------
def _parse_axis(expr):
    """把 'x-y'、'1/2+x'、'-y'、'2x' 解析成 (系数三元组, 常数)。"""
    vec = [0.0, 0.0, 0.0]
    const = 0.0
    text = str(expr).strip().replace(" ", "")
    if not text:
        return vec, const
    # 在 - 前加空格（但不在开头、也不在 e 指数后）
    spaced = []
    for idx, ch in enumerate(text):
        if ch in "+-" and idx > 0 and text[idx - 1] not in "+-*/^":
            spaced.append(" ")
        spaced.append(ch)
    for term in "".join(spaced).split():
        if not term:
            continue
        sign = 1.0
        if term[0] in "+-":
            sign = -1.0 if term[0] == "-" else 1.0
            term = term[1:]
        if not term:
            continue
        lower = term.lower()
        var = None
        for letter in ("x", "y", "z"):
            if letter in lower:
                var = "xyz".index(letter)
                break
        if var is None:
            if "/" in term:
                a, b = term.split("/", 1)
                try:
                    const += sign * float(a) / float(b)
                except (ValueError, ZeroDivisionError):
                    pass
            else:
                try:
                    const += sign * float(term)
                except ValueError:
                    pass
            continue
        coeff = lower.replace("x", "").replace("y", "").replace("z", "") or "1"
        if coeff == "-":
            coeff = "-1"
        try:
            value = float(coeff)
        except ValueError:
            if "/" in coeff:
                a, b = coeff.split("/", 1)
                value = float(a) / float(b)
            else:
                value = 1.0
        vec[var] += sign * value
    return vec, const


def parse_symop(expr):
    """'1/2+x,1/2-y,1/2+z' -> (3x3 整数旋转, 平移三元组)。"""
    parts = str(expr).split(",")
    if len(parts) != 3:
        raise StructureError("bad_symop", expr=expr)
    rot = [[0.0, 0.0, 0.0], [0.0, 0.0, 0.0], [0.0, 0.0, 0.0]]
    trans = [0.0, 0.0, 0.0]
    for row, part in enumerate(parts):
        vec, const = _parse_axis(part)
        for col in range(3):
            rot[row][col] = int(round(vec[col]))
        trans[row] = round(const, 10)
    return rot, trans


def decode_packed(op_text):
    """解出 structure_data.SYMOPS 里的紧凑串。"""
    digits = {"0": 0, "1": 1, "2": -1}
    out = []
    for chunk in str(op_text).split(";"):
        if not chunk:
            continue
        body, _, tail = chunk.partition("|")
        if len(body) != 9 or len(tail) != 3:
            raise StructureError("bad_packed_op", text=chunk)
        vals = [digits[c] for c in body]
        rot = [vals[0:3], vals[3:6], vals[6:9]]
        trans = [int(c, 16) / 12.0 for c in tail]
        out.append((rot, trans))
    return out


def symops_for(it_number, alt=False):
    """按 IT 号取对称操作；alt=True 取该群的另一种合法设置（例如原点选择 1）。"""
    tables = _tables()
    source = getattr(tables, "SYMOPS_ALT", {}) if alt else tables.SYMOPS
    packed = source.get(int(it_number))
    return decode_packed(packed) if packed else []


def _overlap_score(cell, sites, ops, merge=False):
    """用一组对称操作展开后，有多少对原子挤在一起（<0.5 Å）。

    设置选错时（原点选择不对）同一 Wyckoff 位置会重复展开，原子成对叠在一起，
    这个分数会明显变大。用它来挑设置比"猜"可靠。
    """
    probe = {"cell": cell, "sites": sites, "ops": ops}
    atoms = expand(probe, merge_disorder=merge)
    if len(atoms) < 2:
        return 0
    carts = [to_cart(cell, (a["fx"], a["fy"], a["fz"])) for a in atoms]
    bad = 0
    for i in range(len(carts)):
        for j in range(i + 1, len(carts)):
            dx = carts[i][0] - carts[j][0]
            dy = carts[i][1] - carts[j][1]
            dz = carts[i][2] - carts[j][2]
            if dx * dx + dy * dy + dz * dz < 0.25:      # 0.5 Å
                bad += 1
    return bad


# ---------------------------------------------------------------------------
# 解析
# ---------------------------------------------------------------------------
_CIF_SUFFIX = (".cif", ".amc", ".txt", ".dat")
_ELEMENT_FIX = {"wat": "O", "wat1": "O", "ow": "O", "o_w": "O"}


def guess_element(label, type_symbol=""):
    """从 _atom_site_type_symbol 或标签前缀取元素符号（AMCSD 的 CIF 常常只有标签）。"""
    raw = str(type_symbol or "").strip()
    raw = re.sub(r"\d.*$", "", raw)
    if raw and raw[:1].isupper() and raw.capitalize() in _tables().RADII:
        return raw.capitalize()
    key = str(label or "").strip().lower()
    if key in _ELEMENT_FIX:
        return _ELEMENT_FIX[key]
    base = re.sub(r"\d.*$", "", key)
    if base in _ELEMENT_FIX:
        return _ELEMENT_FIX[base]
    if not base:
        return ""
    cand = base[:1].upper() + base[1:2].lower()
    if cand in _tables().RADII:
        return cand
    if base[:1].upper() in _tables().RADII:
        return base[:1].upper()
    return ""


def parse_cif(text):
    """解析 CIF：晶胞 / 空间群 / 对称操作 / 原子位点。"""
    if not text or not str(text).strip():
        raise StructureError("empty_cif")
    blocks = _blocks(_tokens(text))
    best = None
    for block in blocks:
        has_cell = any(tag.startswith("_cell_length_a") for tag, _ in block["items"])
        has_atoms = any(tag.startswith("_atom_site_") for tag, _ in block["items"]) \
            or any(t.startswith("_atom_site_") for tags, _ in block["loops"] for t in tags)
        score = (2 if has_cell else 0) + (2 if has_atoms else 0)
        if score and (best is None or score > best[0]):
            best = (score, block)
    if best is None:
        raise StructureError("not_a_cif")
    block = best[1]

    items = {}
    for tag, value in block["items"]:
        items.setdefault(tag, value)

    cell = []
    for tag in ("_cell_length_a", "_cell_length_b", "_cell_length_c",
                "_cell_angle_alpha", "_cell_angle_beta", "_cell_angle_gamma"):
        value = _num(items.get(tag))
        if value is None:
            raise StructureError("missing_cell", tag=tag)
        cell.append(value)

    sg_name = items.get("_symmetry_space_group_name_h-m") \
        or items.get("_space_group_name_h-m_alt") or ""
    it_number = _num(items.get("_symmetry_int_tables_number")
                     or items.get("_space_group_it_number"))
    it_number = int(it_number) if it_number else None

    symops = []
    for tags, rows in block["loops"]:
        lowered = [t.lower() for t in tags]
        for key in ("_space_group_symop_operation_xyz",
                    "_symmetry_equiv_pos_as_xyz"):
            if key in lowered:
                idx = lowered.index(key)
                for row in rows:
                    expr = row[idx] if idx < len(row) else ""
                    if expr:
                        symops.append(expr)
    for key in ("_space_group_symop_operation_xyz", "_symmetry_equiv_pos_as_xyz"):
        if key in items and items[key]:
            symops.append(items[key])

    sites = []
    for tags, rows in block["loops"]:
        lowered = [t.lower() for t in tags]
        if "_atom_site_fract_x" not in lowered:
            continue
        def col(name):
            return lowered.index(name) if name in lowered else None

        cx, cy, cz = col("_atom_site_fract_x"), col("_atom_site_fract_y"), col("_atom_site_fract_z")
        clabel = col("_atom_site_label")
        ctype = col("_atom_site_type_symbol")
        cocc = col("_atom_site_occupancy")
        cu = col("_atom_site_u_iso_or_equiv")
        moment_cols = None
        for triple in _MOMENT_TAGS:
            if all(name in lowered for name in triple):
                moment_cols = tuple(lowered.index(name) for name in triple)
                break
        for row in rows:
            try:
                fx = _num(row[cx]) if cx is not None else None
                fy = _num(row[cy]) if cy is not None else None
                fz = _num(row[cz]) if cz is not None else None
            except IndexError:
                continue
            if fx is None or fy is None or fz is None:
                continue
            label = row[clabel] if clabel is not None and clabel < len(row) else ""
            type_symbol = row[ctype] if ctype is not None and ctype < len(row) else ""
            element = guess_element(label, type_symbol)
            occ = _num(row[cocc]) if cocc is not None and cocc < len(row) else 1.0
            uiso = _num(row[cu]) if cu is not None and cu < len(row) else None
            moment = None
            if moment_cols and max(moment_cols) < len(row):
                vals = [_num(row[idx]) for idx in moment_cols]
                if all(v is not None for v in vals):
                    moment = tuple(float(v) for v in vals)
            sites.append({
                "label": label or (element or "X"),
                "element": element or "X",
                "fx": fx, "fy": fy, "fz": fz,
                "occ": 1.0 if occ is None else float(occ),
                "u": uiso,
                "moment": moment,
            })
    if not sites:
        raise StructureError("no_atoms")

    warnings = []
    if symops:
        ops = []
        for expr in symops:
            try:
                ops.append(parse_symop(expr))
            except StructureError:
                warnings.append("bad_symop:%s" % expr)
        if not ops:
            warnings.append("no_symmetry")
    elif it_number:
        candidates = [("default", symops_for(it_number))]
        alt = symops_for(it_number, alt=True)
        if alt:
            candidates.append(("alt", alt))
        best = None
        for label, cand in candidates:
            if not cand:
                continue
            score = _overlap_score(tuple(cell), sites, cand)
            if best is None or score < best[0]:
                best = (score, label, cand)
        if best is None:
            warnings.append("no_symmetry")
            ops = [([[1, 0, 0], [0, 1, 0], [0, 0, 1]], [0.0, 0.0, 0.0])]
        else:
            if best[1] == "alt":
                warnings.append("alt_setting")
            ops = best[2]
    else:
        warnings.append("no_symmetry")
        ops = []

    if not ops:
        ops = [([[1, 0, 0], [0, 1, 0], [0, 0, 1]], [0.0, 0.0, 0.0])]

    name = (items.get("_chemical_name_mineral")
            or items.get("_chemical_name_common")
            or items.get("_chemical_name_systematic")
            or block["name"] or "")
    if str(name).strip().lower() in ("global", "data_global"):
        name = ""
    return {
        "name": str(name).strip(),
        "cell": tuple(cell),
        "sg_name": str(sg_name).strip(),
        "it_number": it_number,
        "sites": sites,
        "ops": ops,
        "warnings": warnings,
    }


def parse_structure(src):
    if "\n" in src or src.lstrip().startswith("data_"):
        text = src
    else:
        if not os.path.isfile(src):
            raise StructureError("missing_file", path=src)
        with open(src, "rb") as fh:
            raw = fh.read(4 * 1048576)
        for enc in ("utf-8-sig", "utf-8", "gbk", "latin-1"):
            try:
                text = raw.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        else:
            text = raw.decode("utf-8", "ignore")
    st = parse_cif(text)
    st["source"] = "" if "\n" in src else src
    return st


# ---------------------------------------------------------------------------
# 对称展开 / 晶胞
# ---------------------------------------------------------------------------
def cell_matrix(cell):
    a, b, c, alpha, beta, gamma = [float(v) for v in cell]
    al, be, ga = [math.radians(v) for v in (alpha, beta, gamma)]
    cos_al, cos_be, cos_ga = math.cos(al), math.cos(be), math.cos(ga)
    sin_ga = math.sin(ga)
    ax = a
    bx, by = b * cos_ga, b * sin_ga
    cx = c * cos_be
    cy = c * (cos_al - cos_be * cos_ga) / (sin_ga if abs(sin_ga) > 1e-12 else 1e-12)
    cz2 = c * c - cx * cx - cy * cy
    cz = math.sqrt(cz2) if cz2 > 0 else 0.0
    return ((ax, 0.0, 0.0), (bx, by, 0.0), (cx, cy, cz))


def cell_volume(cell):
    m = cell_matrix(cell)
    (ax, _, _), (bx, by, _), (cx, cy, cz) = m
    return abs(ax * by * cz)


def _wrap(v):
    v = v - math.floor(v)
    return 0.0 if v > 0.99999 else v


def expand(st, max_atoms=3000, merge_disorder=True):
    """按对称操作展开位点，并按坐标去重。

    merge_disorder：同一坐标上的多个物种（例如堇青石通道里的 Wat/Li/Na/Ca/K，
    占位度 0.48/0.12/0.10/0.03/0.02）只保留占位度最高的那个物种，
    其余记进 alts。不合并的话，同一个点上会叠五个球、成键数也会翻几倍，
    看起来像一坨、统计也不对。
    """
    raw = []
    seen = set()
    for site in st["sites"]:
        f = (site["fx"], site["fy"], site["fz"])
        for rot, trans in st["ops"]:
            g = [
                rot[i][0] * f[0] + rot[i][1] * f[1] + rot[i][2] * f[2] + trans[i]
                for i in range(3)
            ]
            g = [_wrap(v) for v in g]
            key = (site["element"], round(g[0], 4) % 1, round(g[1], 4) % 1, round(g[2], 4) % 1)
            if key in seen:
                continue
            seen.add(key)
            raw.append(dict(site, fx=g[0], fy=g[1], fz=g[2]))
    if not merge_disorder:
        return raw[:max_atoms]

    by_pos = {}
    order = []
    for atom in raw:
        key = (round(atom["fx"], 3) % 1, round(atom["fy"], 3) % 1, round(atom["fz"], 3) % 1)
        if key not in by_pos:
            by_pos[key] = dict(atom, alts=[])
            order.append(key)
            continue
        host = by_pos[key]
        if atom["occ"] > host["occ"]:
            atom = dict(atom, alts=host.get("alts", []) + [(host["element"], host["occ"])])
            by_pos[key] = atom
        else:
            host.setdefault("alts", []).append((atom["element"], atom["occ"]))
    return [by_pos[key] for key in order][:max_atoms]


def to_cart(cell, frac):
    m = cell_matrix(cell)
    return (
        m[0][0] * frac[0] + m[1][0] * frac[1] + m[2][0] * frac[2],
        m[0][1] * frac[0] + m[1][1] * frac[1] + m[2][1] * frac[2],
        m[0][2] * frac[0] + m[1][2] * frac[1] + m[2][2] * frac[2],
    )


# 阴离子（用于默认成键规则）：只把"金属/半金属 ↔ 阴离子"算作键。
# 只用半径和判据会把 Zr–Si(2.99 Å)、Ca–O(3.0 Å 次近邻) 这种也算进来：
# 实测锆石 Si 配位数虚高到 5、方解石 Ca 虚高到 8。按"一阴一阳"过滤后回到 4 / 6。
ANIONS = frozenset(("O", "F", "Cl", "Br", "I", "S", "Se", "Te", "N", "P", "As"))


def _pair_bonds(a, b, rule):
    if rule == "all":
        return True
    if rule == "anion":
        return (a["element"] in ANIONS) != (b["element"] in ANIONS)
    return True


def build_model(st, bond_scale=1.12, padding=0.15, max_images=1, merge_disorder=True,
                bond_rule="anion"):
    """展开 + 成键。返回原子（带笛卡尔坐标）、键表、无序位点与化学计量。"""
    atoms = expand(st, merge_disorder=merge_disorder)
    cell = st["cell"]
    lengths = [float(cell[0]), float(cell[1]), float(cell[2])]
    for atom in atoms:
        atom["cart"] = to_cart(cell, (atom["fx"], atom["fy"], atom["fz"]))
        atom["r"] = element_radius(atom["element"])
        atom.setdefault("moment", None)
    shifts = []
    for i in range(-max_images, max_images + 1):
        for j in range(-max_images, max_images + 1):
            for k in range(-max_images, max_images + 1):
                shifts.append((i, j, k))
    m = cell_matrix(cell)
    vec = [(m[0][0] * s[0] + m[1][0] * s[1] + m[2][0] * s[2],
            m[0][1] * s[0] + m[1][1] * s[1] + m[2][1] * s[2],
            m[0][2] * s[0] + m[1][2] * s[1] + m[2][2] * s[2]) for s in shifts]
    bonds = []
    n = len(atoms)
    for i in range(n):
        ai = atoms[i]
        for j in range(i + 1, n):
            aj = atoms[j]
            if not _pair_bonds(ai, aj, bond_rule):
                continue
            cutoff = bond_scale * (ai["r"] + aj["r"]) + padding
            best = None
            best_shift = (0, 0, 0)
            for idx, vec_shift in enumerate(vec):
                dx = aj["cart"][0] + vec_shift[0] - ai["cart"][0]
                dy = aj["cart"][1] + vec_shift[1] - ai["cart"][1]
                dz = aj["cart"][2] + vec_shift[2] - ai["cart"][2]
                d = math.sqrt(dx * dx + dy * dy + dz * dz)
                if d <= cutoff and (best is None or d < best):
                    best = d
                    best_shift = shifts[idx]
            if best is not None and best > 0.4:
                # image=True 的键是靠某个周期像才连上的：统计配位要用它，
                # 但画线不能把它画成"从晶胞这头穿到那头"的长棍，所以渲染时跳过。
                bonds.append({"i": i, "j": j, "d": best,
                              "shift": best_shift,
                              "image": best_shift != (0, 0, 0)})
    # 无序位点（堇青石 T 位 Si/Al 互代、通道里的水与碱金属）：画图只画占位度最高的那个，
    # 但要把"这一窝里还有谁"一并带出去，否则信息面板会把 Si0.56Al0.44 说成纯 Si。
    mixed = []
    for atom in atoms:
        alts = atom.get("alts") or []
        if not alts:
            continue
        species = [(atom["element"], round(atom["occ"], 3))]
        species += [(sym, round(occ, 3)) for sym, occ in alts]
        species.sort(key=lambda item: -item[1])
        mixed.append({
            "frac": (round(atom["fx"], 4), round(atom["fy"], 4), round(atom["fz"], 4)),
            "label": atom.get("label", ""),
            "species": species,
        })

    # 化学计量按"占位度加权"统计（不合并），和 CIF 的 _chemical_formula_sum 对得上
    chemistry = {}
    for atom in expand(st, merge_disorder=False):
        chemistry[atom["element"]] = round(chemistry.get(atom["element"], 0.0) + atom["occ"], 2)

    return {
        "cell": cell,
        "cell_matrix": cell_matrix(cell),
        "volume": cell_volume(cell),
        "atoms": atoms,
        "bonds": bonds,
        "mixed": mixed,
        "chemistry": chemistry,
        "sg_name": st.get("sg_name", ""),
        "it_number": st.get("it_number"),
        "name": st.get("name", ""),
        "warnings": st.get("warnings", []),
        "source": st.get("source", ""),
    }


def supercell(model, reps=(2, 1, 1), bond_scale=1.15, padding=0.3):
    """按 (na, nb, nc) 扩胞：原子与晶胞一起放大，键重新算。

    输入是 build_model() 的产物（原子已展开），所以扩胞时用恒等操作，
    不会把对称操作再套一遍导致重复原子。
    """
    na, nb, nc = [max(1, int(v)) for v in reps]
    cell = model["cell"]
    new_cell = (float(cell[0]) * na, float(cell[1]) * nb, float(cell[2]) * nc,
                float(cell[3]), float(cell[4]), float(cell[5]))
    sites = []
    for i in range(na):
        for j in range(nb):
            for k in range(nc):
                for atom in model["atoms"]:
                    sites.append({
                        "label": atom.get("label", atom["element"]),
                        "element": atom["element"],
                        "fx": (atom["fx"] + i) / float(na),
                        "fy": (atom["fy"] + j) / float(nb),
                        "fz": (atom["fz"] + k) / float(nc),
                        "occ": atom.get("occ", 1.0),
                        "u": atom.get("u"),
                    })
    st = {
        "name": model.get("name", ""),
        "cell": new_cell,
        "sg_name": model.get("sg_name", ""),
        "it_number": model.get("it_number"),
        "sites": sites,
        "ops": [([[1, 0, 0], [0, 1, 0], [0, 0, 1]], [0.0, 0.0, 0.0])],
        "warnings": list(model.get("warnings", [])),
        "source": model.get("source", ""),
    }
    out = build_model(st, bond_scale=bond_scale, padding=padding, merge_disorder=False)
    out["reps"] = (na, nb, nc)
    return out


def polyhedra(model, max_cn=8):
    """每个中心原子的配位多面体（凸包三角面）。

    小配位数（3–8）直接暴力求凸包：对每个三元组，若其余所有点都在同一侧，
    它就是一个外表面。比通用凸包算法短、也不会在退化构型上崩。
    """
    atoms = model["atoms"]
    m = model["cell_matrix"]

    def shifted(index, shift):
        base = atoms[index]["cart"]
        s = shift or (0, 0, 0)
        return (base[0] + m[0][0] * s[0] + m[1][0] * s[1] + m[2][0] * s[2],
                base[1] + m[0][1] * s[0] + m[1][1] * s[1] + m[2][1] * s[2],
                base[2] + m[0][2] * s[0] + m[1][2] * s[1] + m[2][2] * s[2])

    # 邻居既记位置也记"是不是周期像"：多面体顶点落在周期像上时，
    # 那个位置本来是没画原子的，渲染层要把它补画出来，否则顶点悬空。
    neighbours = {i: [] for i in range(len(atoms))}
    for bond in model["bonds"]:
        shift = bond.get("shift") or (0, 0, 0)
        opposite = (-shift[0], -shift[1], -shift[2])
        neighbours[bond["i"]].append(
            (shifted(bond["j"], shift), bond["j"], bool(bond.get("image"))))
        neighbours[bond["j"]].append(
            (shifted(bond["i"], opposite), bond["i"], bool(bond.get("image"))))

    out = []
    for index, atom in enumerate(atoms):
        if atom["element"] in ANIONS:
            continue
        entries = neighbours[index]
        pts = [e[0] for e in entries]
        if not (3 <= len(pts) <= max_cn):
            continue
        centre = atom["cart"]
        faces = []
        n = len(pts)
        for i in range(n):
            for j in range(i + 1, n):
                for k in range(j + 1, n):
                    a, b, c = pts[i], pts[j], pts[k]
                    u = [b[t] - a[t] for t in range(3)]
                    v = [c[t] - a[t] for t in range(3)]
                    normal = [u[1] * v[2] - u[2] * v[1],
                              u[2] * v[0] - u[0] * v[2],
                              u[0] * v[1] - u[1] * v[0]]
                    nn = math.sqrt(sum(t * t for t in normal)) or 1.0
                    normal = [t / nn for t in normal]
                    d = sum(normal[t] * a[t] for t in range(3))
                    side = None
                    ok = True
                    for idx2 in range(n):
                        if idx2 in (i, j, k):
                            continue
                        val = sum(normal[t] * pts[idx2][t] for t in range(3)) - d
                        if abs(val) < 1e-6:
                            continue
                        s = 1 if val > 0 else -1
                        if side is None:
                            side = s
                        elif side != s:
                            ok = False
                            break
                    if not ok:
                        continue
                    # 让法向朝外（远离中心）
                    if sum(normal[t] * (a[t] - centre[t]) for t in range(3)) < 0:
                        a, c = c, a
                    faces.append((a, b, c))
        if faces:
            out.append({"index": index, "element": atom["element"], "faces": faces,
                        "cn": len(pts),
                        "neighbours": [{"pos": e[0], "index": e[1], "image": e[2],
                                        "element": atoms[e[1]]["element"]}
                                       for e in entries]})
    return out


def pick_atom(geo_atoms, x, y, slack=1.3):
    """鼠标点选命中的原子：**取最靠前的那个**，不是二维距离最近的。

    以前对话框直接按"离点击点最近"挑，被前面的球挡住的原子也会被选中——
    视觉上明明点的是前排的球。这里先看点击是否落在球内（按投影半径），
    落在多个球里就取 depth 最大（最靠前，见 render_structure 的深度约定）；
    都没落进去时，才退化为"附近最近的原子"。
    """
    if not geo_atoms:
        return None
    inside = []
    for atom in geo_atoms:
        dx = atom["x"] - x
        dy = atom["y"] - y
        if dx * dx + dy * dy <= (atom["r"] * 1.05) ** 2:
            inside.append(atom)
    if inside:
        return max(inside, key=lambda a: (a.get("depth", 0.0), a["r"]))
    best, best_d = None, float("inf")
    for atom in geo_atoms:
        d = math.hypot(atom["x"] - x, atom["y"] - y)
        if d <= max(atom["r"] * slack, 8.0):
            if d < best_d or (abs(d - best_d) < 1e-9 and best is not None
                              and atom.get("depth", 0.0) > best.get("depth", 0.0)):
                best, best_d = atom, d
    return best


def element_counts(model):
    counts = {}
    for atom in model["atoms"]:
        counts[atom["element"]] = counts.get(atom["element"], 0) + 1
    return counts


def coordination(model):
    """配位数统计：{元素: {邻居元素: 次数}}，以及每个原子的邻居数。"""
    per_atom = [0] * len(model["atoms"])
    detail = {}
    for bond in model["bonds"]:
        per_atom[bond["i"]] += 1
        per_atom[bond["j"]] += 1
        a, b = model["atoms"][bond["i"]], model["atoms"][bond["j"]]
        detail.setdefault(a["element"], {}).setdefault(b["element"], 0)
        detail[a["element"]][b["element"]] += 1
        detail.setdefault(b["element"], {}).setdefault(a["element"], 0)
        detail[b["element"]][a["element"]] += 1
    stats = {}
    for atom, count in zip(model["atoms"], per_atom):
        stats.setdefault(atom["element"], []).append(count)
    summary = {}
    for sym, counts in stats.items():
        summary[sym] = {
            "min": min(counts),
            "max": max(counts),
            "mean": round(sum(counts) / float(len(counts)), 2),
        }
    return {"per_atom": per_atom, "by_element": summary, "pairs": detail}


# ---------------------------------------------------------------------------
# 渲染
# ---------------------------------------------------------------------------
def _font(size):
    fonts_dir = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
    for name in ("msyh.ttc", "msyh.ttf", "simhei.ttf", "simsun.ttc", "arial.ttf"):
        try:
            return ImageFont.truetype(os.path.join(fonts_dir, name), size)
        except Exception:
            continue
    try:
        return ImageFont.load_default()
    except Exception:
        return None


def _rotate(point, yaw, pitch):
    x, y, z = point
    cy, sy = math.cos(yaw), math.sin(yaw)
    x, z = x * cy + z * sy, -x * sy + z * cy
    cp, sp = math.cos(pitch), math.sin(pitch)
    y, z = y * cp - z * sp, y * sp + z * cp
    return x, y, z


# 投影不在模块级做：比例要按"旋转后的包围盒"定，见 render_structure 里的 project()。


def render_structure(path, model, title="", opts=None, return_geometry=False):
    """球棍模型渲染。opts: width/height/yaw/pitch/zoom/style/bg/supersample。"""
    if not _HAVE_PIL:
        raise StructureError("no_pillow")
    opts = dict(opts or {})
    width = int(opts.get("width") or 900)
    height = int(opts.get("height") or 720)
    scale_up = max(1, int(opts.get("supersample") or 2))
    W, H = width * scale_up, height * scale_up
    yaw = float(opts.get("yaw", math.radians(25)))
    pitch = float(opts.get("pitch", math.radians(18)))
    zoom = float(opts.get("zoom", 1.0))
    pan_x = float(opts.get("pan_x", 0.0))       # 画布像素，正值向右
    pan_y = float(opts.get("pan_y", 0.0))       # 画布像素，正值向下
    perspective = bool(opts.get("perspective", True))
    style = str(opts.get("style") or "ball")
    bg = opts.get("bg") or (18, 22, 30)

    img = Image.new("RGB", (W, H), bg)
    draw = ImageDraw.Draw(img, "RGBA")

    atoms = model["atoms"]
    if not atoms:
        raise StructureError("no_atoms")

    # 显示控制：先按元素过滤，再按 rep 复制（顺序不能反——
    # 先复制再过滤会把重复工作做 na*nb*nc 遍）
    _hide = set(opts.get("hide_elements") or [])
    if _hide:
        model = filter_elements(model, _hide)
        atoms = model["atoms"]
    _rep = opts.get("repeat")
    if _rep and any(int(v) > 1 for v in _rep):
        model = replicate_model(model, _rep)
        atoms = model["atoms"]
    if not atoms:
        raise StructureError("no_atoms")

    # ---------------- 版面：先给文字留位，再把结构塞进剩下的区域 ----------------
    # 以前文字是"画完结构再往上压"，图例必然盖住右上角的原子。现在反过来：
    # 标题带 / 图例带 / 信息带先占好位置，结构只往 plot 矩形里放，天然不遮挡。
    pad = float(opts.get("pad", 16))
    title_text = str(opts.get("title_text") or title or "")
    show_info = bool(opts.get("show_info", True))
    legend_pos = str(opts.get("legend", "right")).lower()
    counts = element_counts(model) if model.get("atoms") else {}

    f_size_title = max(12, int(height / 30))
    f_size_note = max(9, int(height / 52))
    title_band = (f_size_title * 2.2) if title_text else 0.0
    # 信息带高度按实际行数算：用户可能只要一行，也可能要五六行（晶胞/键长/配位/BVS）
    _pre_info = []
    if show_info:
        if opts.get("info_text"):
            _pre_info = str(opts["info_text"]).split("\n")
        else:
            try:
                _pre_info = summary_lines(model, opts.get("info_items"))
            except Exception:      # noqa: BLE001
                _pre_info = []
    info_band = (f_size_note * (1.4 + 1.15 * max(1, len(_pre_info)))) if show_info else 0.0
    row_h = f_size_note * 1.9
    legend_w = 132.0 if (legend_pos == "right" and counts) else 0.0
    legend_band = (row_h * len(counts) + 6) if (legend_pos in ("top", "bottom") and counts) else 0.0

    plot_x0, plot_y0 = pad, pad + title_band
    plot_x1, plot_y1 = width - pad - legend_w, height - pad - info_band
    if legend_band:
        if legend_pos == "top":
            plot_y0 += legend_band
        elif legend_pos == "bottom":
            plot_y1 -= legend_band
    plot_x1 = max(plot_x0 + 120, plot_x1)
    plot_y1 = max(plot_y0 + 90, plot_y1)

    # 投影用超采样坐标，版面用最终坐标：只在这里乘/除 scale_up
    cx = (plot_x0 + plot_x1) / 2.0 * scale_up
    cy = (plot_y0 + plot_y1) / 2.0 * scale_up
    plot_w = (plot_x1 - plot_x0) * scale_up
    plot_h = (plot_y1 - plot_y0) * scale_up

    m = model["cell_matrix"]
    corners = [(m[0][0] * i + m[1][0] * j + m[2][0] * k,
                m[0][1] * i + m[1][1] * j + m[2][1] * k,
                m[0][2] * i + m[1][2] * j + m[2][2] * k)
               for i in (0, 1) for j in (0, 1) for k in (0, 1)]
    # 多面体视图要显示边界原子（见下面的补画），包围盒也得把它们算进来，
    # 否则补画的原子会被裁到画布外。
    poly_shapes = polyhedra(model) if style == "poly" else []
    pts = [_rotate(a["cart"], yaw, pitch) for a in atoms]
    pts += [_rotate(c, yaw, pitch) for c in corners]
    if poly_shapes:
        for _shape in poly_shapes:
            for _nb in _shape["neighbours"]:
                pts.append(_rotate(_nb["pos"], yaw, pitch))
    # 以旋转后包围盒的中心为原点，否则晶胞从原点长出来、整幅图会偏到右上角
    mid_x = (max(p[0] for p in pts) + min(p[0] for p in pts)) / 2.0
    mid_y = (max(p[1] for p in pts) + min(p[1] for p in pts)) / 2.0
    span_x = (max(p[0] for p in pts) - min(p[0] for p in pts)) / 2.0 or 1.0
    span_y = (max(p[1] for p in pts) - min(p[1] for p in pts)) / 2.0 or 1.0
    max_z = max(abs(p[2]) for p in pts) or 1.0
    # 只按"原子云"定尺寸，晶胞框允许略微出画。
    # 之前用"原子 + 晶胞角点"的包围盒：角的跨度比原子大一圈，
    # 结构只占画面宽度 48%，四周全是空的（实测 800×600）。
    # 尺寸按"透视投影后的原子云"来定：
    # 早期用正交包围盒算 scale，但近处原子会被透视放大到 1.7 倍，
    # 结果边缘原子被裁出画布；改成直接量透视后的最大偏移。
    # 0.94：留一点点边，别让球贴着框。
    def _persp_raw(point):
        if not perspective:
            return 1.0
        return 1.0 / (1.0 + _rotate(point, yaw, pitch)[2] / (2.4 * max_z))

    # 尺寸按**原子云**定（不是"原子 + 晶胞角点"）：
    # 角点的跨度往往比原子大一圈，按它定尺寸会让结构只占画面一半、四周全空。
    # 代价是晶胞框可能出画——所以下面画框时会裁到 plot 矩形里，不会压到图例上。
    _half_w = 1.0
    _half_h = 1.0
    for _a in atoms:
        _rx, _ry, _rz = _rotate(_a["cart"], yaw, pitch)
        _pf = _persp_raw(_a["cart"])
        _half_w = max(_half_w, abs((_rx - mid_x) * _pf))
        _half_h = max(_half_h, abs((_ry - mid_y) * _pf))
    # 还要给"球半径"留位置：上面算的是原子中心的跨度，
    # 球的半径（rad = r·scale·0.46·透视）会让边缘原子戳出 plot。
    # 透视最远/最近的比例是 1.71，这里全额计入。
    _max_vr = max((a.get("r") or 0.3) for a in atoms) if atoms else 0.5
    _pad_world = _max_vr * 0.46 * 1.75
    scale = (min(plot_w / (2.0 * (_half_w + _pad_world)),
                 plot_h / (2.0 * (_half_h + _pad_world))) * 0.94) * zoom

    def persp_of(point):
        """透视因子：z 越大越远、越小（负得越多）越近。半径与位置共用它。"""
        if not perspective:
            return 1.0
        return 1.0 / (1.0 + _rotate(point, yaw, pitch)[2] / (2.4 * max_z))

    def project(point):
        x, y, z = _rotate(point, yaw, pitch)
        persp = persp_of(point)
        return (cx + pan_x * scale_up + (x - mid_x) * scale * persp,
                cy + pan_y * scale_up - (y - mid_y) * scale * persp, -z)

    # 晶胞框（先画，压在最底）
    if opts.get("show_cell", True):
        scr = [project(c) for c in corners]
        edges = []
        for a in range(8):
            for b in range(a + 1, 8):
                diff = sum(1 for t in range(3) if ((a >> t) & 1) != ((b >> t) & 1))
                if diff == 1:
                    edges.append((a, b))
        # 框按 plot 矩形裁剪：结构铺满画面时角点会出界，
        # 不裁就会画到图例/信息行上去（自测会报重叠面积 240 / 8008）。
        # plot 在超采样坐标里是 plot_x0..plot_x1 / plot_y0..plot_y1
        _px0, _py0 = plot_x0 * scale_up, plot_y0 * scale_up
        _px1, _py1 = plot_x1 * scale_up, plot_y1 * scale_up

        def _clip_line(x0, y0, x1, y1):
            """Liang–Barsky 直线裁剪，返回裁剪后的端点或 None。"""
            dx = x1 - x0
            dy = y1 - y0
            t0, t1 = 0.0, 1.0
            for p, q in ((-dx, x0 - _px0), (dx, _px1 - x0),
                         (-dy, y0 - _py0), (dy, _py1 - y0)):
                if abs(p) < 1e-12:
                    if q < 0:
                        return None
                    continue
                r = q / p
                if p < 0:
                    if r > t1:
                        return None
                    if r > t0:
                        t0 = r
                else:
                    if r < t0:
                        return None
                    if r < t1:
                        t1 = r
            return (x0 + t0 * dx, y0 + t0 * dy, x0 + t1 * dx, y0 + t1 * dy)

        for a, b in edges:
            _seg = _clip_line(scr[a][0], scr[a][1], scr[b][0], scr[b][1])
            if _seg is None:
                continue
            draw.line([_seg[0], _seg[1], _seg[2], _seg[3]],
                      fill=(90, 104, 126, 150), width=max(1, scale_up // 2 + 1))

    # ---------------- 画家算法：键 / 多面体面 / 原子放进同一个列表排序 ----------------
    # 深度约定：project 返回 depth = -z，**depth 越大越近**（透视除数越大越远，见 project）。
    # 排序必须升序（远→近），最后一个画的才在最前面。v2.6 初版这几处写成了降序，
    # 结果近处原子先画、远处原子盖在上面 —— 遮挡关系整个反了。
    poly_faces = 0
    items = []

    for bond in model["bonds"]:
        if bond.get("image"):
            continue                     # 跨周期像的键只进统计，不画（见 build_model 注释）
        sa = project(atoms[bond["i"]]["cart"])
        sb = project(atoms[bond["j"]]["cart"])
        # 键要让给两端的原子：减一点深度，同深度时原子压在上面
        # 屏幕半径：和画球时用同一套公式，锥形键的粗细才对得上
        _ai = atoms[bond["i"]]
        _aj = atoms[bond["j"]]
        _vis_i = _ai["r"] * (1.9 if style == "spacefill" else
                             0.22 if style == "wire" else 1.0)
        _vis_j = _aj["r"] * (1.9 if style == "spacefill" else
                             0.22 if style == "wire" else 1.0)
        _ra = max(1.2 * scale_up, _vis_i * scale * 0.46 * persp_of(_ai["cart"]))
        _rb = max(1.2 * scale_up, _vis_j * scale * 0.46 * persp_of(_aj["cart"]))
        items.append(((sa[2] + sb[2]) * 0.5 - 1e-3, 0,
                      (sa, sb, atoms[bond["i"]], atoms[bond["j"]], _ra, _rb)))

    if style == "poly":
        # 先把"周期像上的顶点原子"补画出来：不补的话多面体顶点悬空，
        # 和画面上的球对不上（实测 21% 的顶点属于这种）。
        seen_pos = []
        for shape in poly_shapes:
            for nb in shape["neighbours"]:
                if not nb["image"]:
                    continue
                pos = nb["pos"]
                if any(abs(pos[0]-q[0]) < 1e-6 and abs(pos[1]-q[1]) < 1e-6
                       and abs(pos[2]-q[2]) < 1e-6 for q in seen_pos):
                    continue
                seen_pos.append(pos)
                sx, sy, depth = project(pos)
                elem = nb["element"]
                rad = max(1.2 * scale_up,
                          element_radius(elem) * scale * 0.46 * persp_of(pos))
                items.append((depth, 2, (sx, sy, rad,
                                         {"element": elem, "occ": 1.0, "r": element_radius(elem)},
                                         -1 - len(seen_pos))))
        for shape in poly_shapes:
            for face in shape["faces"]:
                scr3 = [project(p) for p in face]
                depth = sum(p[2] for p in scr3) / 3.0 - 5e-4
                items.append((depth, 1, (scr3, shape["element"])))
                poly_faces += 1

    for index, atom in enumerate(atoms):
        sx, sy, depth = project(atom["cart"])
        if style == "spacefill":
            visual = atom["r"] * 1.9
        elif style == "wire":
            visual = atom["r"] * 0.22      # 线框：只留小点，靠键线看结构
        else:
            visual = atom["r"]
        # 半径也要乘透视因子：否则远近原子一样大，深度线索全丢
        rad = max(1.2 * scale_up, visual * scale * 0.46 * persp_of(atom["cart"]))
        items.append((depth, 2, (sx, sy, rad, atom, index)))

    # ---- 磁矩箭头（C7）：magnetic_arrows 早就算好了 3D 端点，这里只做投影与绘制 ----
    arrow_count = 0
    arrow_items = []
    if opts.get("magnetic", True):
        try:
            _ms = opts.get("magnetic_scale")
            _arrows = magnetic_arrows(model, scale=float(_ms) if _ms else None)
        except Exception:      # noqa: BLE001
            _arrows = []
        for _arr in _arrows:
            _sx, _sy, _sd = project(_arr["start"])
            _ex, _ey, _ed = project(_arr["end"])
            # 指向观察者用"末端比起点更近"判断：这是唯一能在 2D 投影里保留的方向信息
            _sign = 1.0 if _ed < _sd else -1.0
            # 不放进深度排序：箭头是"标注"，不是实体，
            # 混进排序会被前面的原子挡住（实测只露出 14 个像素）。
            arrow_items.append(((_sx, _sy), (_ex, _ey), _arr["magnitude"], _sign))
            arrow_count += 1

    items.sort(key=lambda it: it[0])
    atom_draws = []          # (depth, sx, sy, rad, atom, index) —— 供 geometry 回传
    draw_order = []          # 原子索引的绘制顺序（远→近），供自测核对遮挡
    for _depth, kind, payload in items:
        if kind == 0:
            sa, sb, a1, a2, ra, rb = payload
            # 锥形键：宽度按两端球的半径收，画成四边形而不是等宽线——
            # 等宽线在两端会"戳进"球里，看着像牙签插在球上（VESTA/3Dmol 都按锥形画）。
            dx = sb[0] - sa[0]
            dy = sb[1] - sa[1]
            seg = math.hypot(dx, dy) or 1.0
            nx, ny = -dy / seg, dx / seg
            # 键的粗细取半径的一小部分，并且不小于 1 像素
            ta = max(1.0, ra * 0.16)
            tb = max(1.0, rb * 0.16)
            mid = ((sa[0] + sb[0]) * 0.5, (sa[1] + sb[1]) * 0.5)
            tm = (ta + tb) * 0.5
            # 两半各用自己的元素颜色，四边形顶点 = 端点 ± 法向 × 半径
            for (p0, t0, p1, t1, el) in ((sa, ta, mid, tm, a1["element"]),
                                         (mid, tm, sb, tb, a2["element"])):
                c = element_color(el)
                quad = [(p0[0] + nx * t0, p0[1] + ny * t0),
                        (p1[0] + nx * t1, p1[1] + ny * t1),
                        (p1[0] - nx * t1, p1[1] - ny * t1),
                        (p0[0] - nx * t0, p0[1] - ny * t0)]
                draw.polygon(quad, fill=c + (255,))
                # 亮芯：沿法向偏移一点点，模拟圆柱受光
                hi = tuple(min(255, int(v + (255 - v) * 0.40)) for v in c)
                off = max(0.5, (t0 + t1) * 0.28)
                quad_hi = [(p0[0] + nx * (t0 * 0.55 + off), p0[1] + ny * (t0 * 0.55 + off)),
                           (p1[0] + nx * (t1 * 0.55 + off), p1[1] + ny * (t1 * 0.55 + off)),
                           (p1[0] + nx * off, p1[1] + ny * off),
                           (p0[0] + nx * off, p0[1] + ny * off)]
                draw.polygon(quad_hi, fill=hi + (170,))
        elif kind == 1:
            scr3, element = payload
            color = element_color(element)
            draw.polygon([(p[0], p[1]) for p in scr3],
                         fill=color + (60,), outline=color + (150,))
        else:
            sx, sy, rad, atom, atom_index = payload
            draw_order.append(atom_index)
            atom_draws.append((_depth, sx, sy, rad, atom, atom_index))
            color = element_color(atom["element"])
            alpha = 255 if atom["occ"] >= 0.95 else 150
            # 远雾下限从 0.45 提到 0.62：最远的原子原来暗到看不清结构，
            # 而深度线索已经由"半径随透视缩小"提供了，不需要再压这么狠。
            fade = max(0.62, min(1.0, (_depth + max_z) / (2.0 * max_z)))
            # 用带渐变的球体贴图替换"平涂圆 + 小高光"：边缘暗、左上亮，
            # 深浅由远处雾化系数 fade 控制（不额外压暗，否则暗场里会糊成一团黑）
            sprite = _ball_sprite(rad, color, shade=fade, alpha=alpha)
            img.paste(sprite, (int(sx - sprite.width / 2), int(sy - sprite.height / 2)),
                      sprite)

    # ---- 箭头统一画在所有原子之后（标注层），保证不被遮挡 ----
    for (ax, ay), (bx, by), _mag, _sign in arrow_items:
        # 颜色避开元素色：O 红、Mg 绿，早期用红/蓝直接糊在氧键上看不出来
        _col = (226, 58, 200, 240) if _sign > 0 else (40, 196, 224, 240)
        _w = max(2, int(3.0 * scale_up))
        draw.line([ax, ay, bx, by], fill=_col, width=_w)
        _dx, _dy = bx - ax, by - ay
        _len = math.hypot(_dx, _dy)
        if _len > 1e-6:
            _ux, _uy = _dx / _len, _dy / _len
            _hl = max(4.0 * scale_up, _len * 0.45)
            _hx, _hy = bx - _ux * _hl, by - _uy * _hl
            _px, _py = -_uy * _hl * 0.5, _ux * _hl * 0.5
            draw.polygon([(bx, by), (_hx + _px, _hy + _py), (_hx - _px, _hy - _py)],
                         fill=_col)

    # ---------------- 文字层（降采样后再画，保证清晰；位置全在预留带里） ----------------
    img = img.resize((width, height), Image.LANCZOS)
    draw = ImageDraw.Draw(img, "RGBA")
    f_title = _font(f_size_title)
    f_note = _font(f_size_note)
    boxes = {"plot": (round(plot_x0), round(plot_y0), round(plot_x1), round(plot_y1)),
             "title": None, "legend": None, "info": None}

    if title_text:
        tx = pad if str(opts.get("title_align", "left")) != "center" else width / 2.0
        anchor = "la" if str(opts.get("title_align", "left")) != "center" else "ma"
        draw.text((tx, pad + f_size_title * 0.15), title_text, font=f_title,
                  fill=opts.get("title_color") or (238, 242, 248), anchor=anchor)
        boxes["title"] = (round(pad), round(pad), round(width - pad),
                          round(pad + title_band))

    drawn_bonds = sum(1 for b in model["bonds"] if not b.get("image"))
    if opts.get("info_text"):
        _info_lines = str(opts["info_text"]).split("\n")
    elif _pre_info:
        _info_lines = _pre_info
    else:
        _info_lines = ["%s  ·  %d 原子  ·  %d 键（晶胞内，另 %d 条跨周期像）" % (
            model.get("sg_name") or ("IT %s" % model["it_number"] if model.get("it_number") else ""),
            len(atoms), drawn_bonds, len(model["bonds"]) - drawn_bonds)]
    if show_info:
        _icol = opts.get("info_color") or (150, 162, 180)
        _n = len(_info_lines)
        for _k, _ln in enumerate(_info_lines):
            _iy = height - pad - f_size_note * (1.25 + 1.15 * (_n - 1 - _k))
            draw.text((pad, _iy), _ln, font=f_note, fill=_icol)
        boxes["info"] = (round(pad), round(height - pad - info_band),
                         round(width - pad), round(height - pad))

    if counts and legend_pos != "none":
        ordered = sorted(counts, key=lambda s: (-counts[s], s))
        if legend_pos == "inside":
            lx, ly = plot_x1 - 120, plot_y0 + 8
        elif legend_pos in ("top", "bottom"):
            lx = plot_x0
            ly = (plot_y0 - legend_band + 2) if legend_pos == "top" else (plot_y1 + 4)
        else:      # right
            lx, ly = plot_x1 + 10, plot_y0 + 2
        lw = 0.0
        custom = opts.get("legend_labels") or {}
        for idx, sym in enumerate(ordered):
            yy = ly + idx * row_h
            color = element_color(sym)
            draw.rectangle([lx, yy + row_h * 0.22, lx + f_size_note, yy + row_h * 0.78],
                           fill=color)
            # 图例文字可改：legend_labels 里给了就用给的（例如 O → 氧），否则默认"元素 数量"
            label = str(custom.get(sym) or "").strip() or ("%s %d" % (sym, counts[sym]))
            draw.text((lx + f_size_note + 6, yy), label, font=f_note,
                      fill=opts.get("legend_color") or (214, 222, 234))
            try:
                lw = max(lw, draw.textlength(label, font=f_note) + f_size_note + 8)
            except Exception:
                lw = max(lw, 9.0 * len(label))
        boxes["legend"] = (round(lx), round(ly), round(lx + lw),
                           round(ly + row_h * len(ordered)))

    if path is not None:
        os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
        img.save(path)

    if return_geometry:
        # 坐标按"最终画布"回传：超采样只是抗锯齿手段，调用方（对话框命中测试、
        # 报告排版）拿到的必须是 width×height 坐标系里的像素。
        final = [{"index": item[5], "element": item[4]["element"],
                  "x": item[1] / float(scale_up),
                  "y": item[2] / float(scale_up),
                  "r": item[3] / float(scale_up),
                  "depth": item[0]} for item in atom_draws]
        if final:
            model_box = (round(min(a["x"] - a["r"] for a in final)),
                         round(min(a["y"] - a["r"] for a in final)),
                         round(max(a["x"] + a["r"] for a in final)),
                         round(max(a["y"] + a["r"] for a in final)))
        else:
            model_box = None
        return {
            "atoms": final,
            "image": img,
            "bonds": len(model["bonds"]),
            "arrows": arrow_count,
            "counts": counts,
            "width": width,
            "height": height,
            "boxes": boxes,
            "model_box": model_box,
            "draw_order": draw_order,
        }

    return path


# ---------------------------------------------------------------------------
# 三视图 / 正交投影
# ---------------------------------------------------------------------------
# 三视图必须用正交投影：带透视时"沿 a 轴看"的两条平行棱会画成斜的，
# 量出来的面就不是矩形了。所以三视图一律 perspective=False。
VIEW_C = (0.0, 0.0)                    # 沿 c 轴（看 a-b 面）
VIEW_B = (0.0, math.pi / 2.0)          # 沿 b 轴（看 a-c 面）
VIEW_A = (math.pi / 2.0, 0.0)          # 沿 a 轴（看 c-b 面）


def axis_hints(cell, yaw, pitch):
    """这个视角下，横轴/纵轴最接近哪条晶轴（用来在图注里写清"横 a 纵 b"）。"""
    m = cell_matrix(cell)
    vectors = {"a": (m[0][0], m[0][1], m[0][2]),
               "b": (m[1][0], m[1][1], m[1][2]),
               "c": (m[2][0], m[2][1], m[2][2])}
    best_h = ("", -1.0)
    best_v = ("", -1.0)
    for name, vec in vectors.items():
        x, y, _z = _rotate(vec, yaw, pitch)
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        if abs(x) / norm > best_h[1]:
            best_h = (name, abs(x) / norm)
        if abs(y) / norm > best_v[1]:
            best_v = (name, abs(y) / norm)
    return best_h[0], best_v[0]


def render_three_views(path, model, titles=None, opts=None, gap=18, label_h=34,
                       save=True):
    """把沿 a / b / c 三个方向的正交投影拼成一张图（左→右：a、b、c）。

    titles：三个面板的标题（双语由调用方给）；缺省用 "a / b / c 轴"。
    返回 {"image": img, "panels": [...], "path": path}。
    """
    if not _HAVE_PIL:
        raise StructureError("no_pillow")
    opts = dict(opts or {})
    width = int(opts.get("panel_width") or opts.get("width") or 520)
    height = int(opts.get("panel_height") or opts.get("height") or 460)
    bg = opts.get("bg") or (18, 22, 30)
    views = [(VIEW_A, "a"), (VIEW_B, "b"), (VIEW_C, "c")]
    if titles is None:
        titles = ["%s 轴" % name for _v, name in views]

    panels = []
    total_w = width * len(views) + gap * (len(views) + 1)
    total_h = height + label_h + gap * 2
    canvas = Image.new("RGB", (total_w, total_h), bg)
    for idx, ((yaw, pitch), axis) in enumerate(views):
        sub_opts = dict(opts)
        sub_opts.update({"width": width, "height": height, "yaw": yaw, "pitch": pitch,
                         "zoom": float(opts.get("zoom", 1.0)), "perspective": False,
                         "pan_x": 0.0, "pan_y": 0.0})
        sub_opts.pop("panel_width", None)
        sub_opts.pop("panel_height", None)
        res = render_structure(None, model, title="", opts=sub_opts, return_geometry=True)
        img = res["image"]
        h_label, v_label = axis_hints(model["cell"], yaw, pitch)
        x0 = gap + idx * (width + gap)
        y0 = gap
        canvas.paste(img, (x0, y0))
        draw = ImageDraw.Draw(canvas, "RGBA")
        draw.rectangle([x0, y0, x0 + width - 1, y0 + height - 1],
                       outline=(70, 82, 100, 160))
        f_lab = _font(max(12, int(height / 34)))
        label = "%s  ·  横 %s、纵 %s" % (titles[idx], h_label, v_label)
        draw.text((x0 + 10, y0 + height + 8), label, font=f_lab, fill=(210, 220, 234))
        panels.append({"axis": axis, "x": x0, "y": y0, "width": width, "height": height,
                       "horizontal": h_label, "vertical": v_label})

    if save and path:
        os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
        canvas.save(path)
    return {"image": canvas, "panels": panels, "path": path, "width": total_w,
            "height": total_h}







# ---------------------------------------------------------------------------
# 实测粉末衍射：读入 + 与模拟峰位比对
# ---------------------------------------------------------------------------
# 用途：手上有一张实测 XRD（两列文本/CSV），想知道"这套 CIF 到底对不对得上"。
# 只做峰位与整体形状的比对，不做精修——精修要精修程序和仪器标定，这里给的是交叉验证。
def read_powder_pattern(src, x_col=0, y_col=1):
    """读实测谱：两列数字（2θ, 强度）。自动跳过注释行，按 2θ 升序整理。"""
    if os.path.isfile(str(src)):
        with open(str(src), "r", encoding="utf-8", errors="ignore") as fh:
            text = fh.read()
        name = os.path.basename(str(src))
    else:
        text = str(src)
        name = "<text>"
    xs, ys = [], []
    for raw in text.replace("\r\n", "\n").split("\n"):
        line = raw.strip()
        if not line or line[0] in "#;/!" or line[0].isalpha():
            continue
        parts = re.split(r"[,;\t ]+", line)
        if len(parts) <= max(x_col, y_col):
            continue
        try:
            xv = float(parts[x_col].replace(",", "."))
            yv = float(parts[y_col].replace(",", "."))
        except ValueError:
            continue
        xs.append(xv)
        ys.append(yv)
    if len(xs) < 20:
        raise StructureError("bad_powder_data", count=len(xs))
    order = sorted(range(len(xs)), key=lambda i: xs[i])
    xs = [xs[i] for i in order]
    ys = [ys[i] for i in order]
    # 合并同一 2θ 的重复点（有的导出会有重复行）
    mxs, mys = [xs[0]], [ys[0]]
    for x, y in zip(xs[1:], ys[1:]):
        if abs(x - mxs[-1]) < 1e-9:
            mys[-1] = max(mys[-1], y)
        else:
            mxs.append(x)
            mys.append(y)
    top = max(mys) or 1.0
    return {"two_theta": mxs, "intensity": [100.0 * v / top for v in mys],
            "min": mxs[0], "max": mxs[-1], "points": len(mxs), "name": name}


def _rolling_median(vals, window):
    """滑动中值：当"基线"用，噪声和窄峰都能被它滤掉。"""
    n = len(vals)
    if n < 3 or window < 3:
        return list(vals)
    half = window // 2
    out = []
    for i in range(n):
        lo = max(0, i - half)
        hi = min(n, i + half + 1)
        seg = sorted(vals[lo:hi])
        out.append(seg[len(seg) // 2])
    return out


def pick_powder_peaks(xs, ys, prominence=0.04, min_sep=0.12):
    """找实测峰：局部极大 + 相对突出度门槛 + 最小间距。返回 [(2θ, 相对强度)]。

    噪声大的实测谱里"局部极大"遍地都是（第一版在合成谱上挑出 308 个峰，
    导致任何物相都能"命中"）。这里改成对**扣掉滑动中值基线之后**的信号判峰，
    门槛取 max(prominence*最大值, 4 倍噪声)，噪声用 MAD 估。
    """
    n = len(ys)
    if n < 3:
        return []
    top = max(ys) or 1.0
    step = (xs[-1] - xs[0]) / max(1, n - 1)
    base_win = max(5, int(2.0 / max(1e-9, step)) | 1)      # 约 2° 的滑动中值
    smooth_win = max(3, int(0.06 / max(1e-9, step)) | 1)   # 约 0.06° 平滑，压噪声
    base = _rolling_median(ys, base_win)
    sig = _smooth([ys[i] - base[i] for i in range(n)], smooth_win)
    resid = [ys[i] - base[i] - sig[i] for i in range(n)]
    ordered = sorted(resid)
    med = ordered[len(ordered) // 2]
    noise = 1.4826 * (sorted(abs(v - med) for v in resid)[len(resid) // 2]) or 1e-9
    floor = max(prominence * top, 4.0 * noise)
    win = max(2, int(min_sep / max(1e-9, step)))
    cands = []
    for i in range(1, n - 1):
        if sig[i] < sig[i - 1] or sig[i] < sig[i + 1]:
            continue
        if sig[i] < floor:
            continue
        cands.append(i)
    picked = []
    for i in sorted(cands, key=lambda k: -ys[k]):
        if any(abs(xs[i] - xs[j]) < min_sep for j in picked):
            continue
        picked.append(i)
    picked.sort()
    return [(xs[i], ys[i]) for i in picked]


def _interp(xs, ys, x):
    """线性插值（xs 升序）；越界返回 None。"""
    if not xs or x < xs[0] or x > xs[-1]:
        return None
    lo, hi = 0, len(xs) - 1
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if xs[mid] <= x:
            lo = mid
        else:
            hi = mid
    span = xs[hi] - xs[lo]
    if span <= 0:
        return ys[lo]
    f = (x - xs[lo]) / span
    return ys[lo] + (ys[hi] - ys[lo]) * f


def _smooth(vals, window=5):
    """滑动平均：实测谱带噪声时，直接算相关系数会被噪声压到 0.7 以下。"""
    n = len(vals)
    if n < 3 or window < 2:
        return list(vals)
    half = window // 2
    out = []
    for i in range(n):
        lo = max(0, i - half)
        hi = min(n, i + half + 1)
        seg = vals[lo:hi]
        out.append(sum(seg) / len(seg))
    return out


def _pearson(a, b):
    n = min(len(a), len(b))
    if n < 3:
        return 0.0
    ma = sum(a[:n]) / n
    mb = sum(b[:n]) / n
    num = sum((a[i] - ma) * (b[i] - mb) for i in range(n))
    da = math.sqrt(sum((a[i] - ma) ** 2 for i in range(n)))
    db = math.sqrt(sum((b[i] - mb) ** 2 for i in range(n)))
    if da <= 0 or db <= 0:
        return 0.0
    return num / (da * db)


def match_powder(sim, meas, tol=0.3, shift_range=(-1.0, 1.0), shift_step=0.02,
                 scale_range=(0.995, 1.005), scale_step=0.001, min_rel=5.0,
                 max_peaks=30):
    """实测 vs 模拟：搜索（零点偏移, 晶格缩放），给出相关系数与峰位命中率。

    * 相关系数 r：把模拟曲线按当前 (shift, scale) 挪到实测坐标上，逐点比形状。
    * 峰位命中：模拟里相对强度 ≥ min_rel 的峰，在实测里 tol 度内有峰就算命中。
    两项都返回，判读由调用方决定——单一数字容易骗人，所以给两个。
    """
    sx = list(sim["two_theta"])
    sy = list(sim["intensity"])
    mx = list(meas["two_theta"])
    my = list(meas["intensity"])
    mpeaks = pick_powder_peaks(mx, my)

    best = None
    sh = float(shift_range[0])
    scales = []
    sc = float(scale_range[0])
    while sc <= float(scale_range[1]) + 1e-12:
        scales.append(round(sc, 6))
        sc += float(scale_step)
    while sh <= float(shift_range[1]) + 1e-12:
        for scale in scales:
            sim_at = []
            meas_at = []
            for i, x in enumerate(sx):
                # 模拟位置 x 在实测坐标里应该是 x*scale + shift（早先写成 (x-sh)/scale，
                # 符号反了：真值 +0.15° 会被搜成 -0.16°）
                xm = x * scale + sh
                v = _interp(mx, my, xm)
                if v is None:
                    continue
                sim_at.append(sy[i])
                meas_at.append(v)
            if len(sim_at) < 30:
                continue
            # 先扣掉各自的滑动中值基线，再轻微平滑：噪声和背景对逐点
            # 相关系数的杀伤比想象的大（不扣基线时石英只有 0.68）
            _w = max(5, int(2.0 / max(1e-9, (sx[-1] - sx[0]) / max(1, len(sx) - 1))) | 1)
            _sa = _smooth(sim_at, 5)
            _ma = _smooth(meas_at, 5)
            _sb = _rolling_median(_sa, _w)
            _mb = _rolling_median(_ma, _w)
            r = _pearson([_sa[i] - _sb[i] for i in range(len(_sa))],
                         [_ma[i] - _mb[i] for i in range(len(_ma))])
            if best is None or r > best["r"]:
                best = {"r": r, "shift": round(sh, 4), "scale": scale,
                        "points": len(sim_at)}
        sh += float(shift_step)
    if best is None:
        raise StructureError("no_overlap")

    # 用最佳参数算峰位命中
    strong = [ref for ref in sim.get("reflections", [])
              if ref.get("rel", 0.0) >= min_rel]
    strong.sort(key=lambda ref: -ref["rel"])
    strong = strong[:max_peaks]
    matched, deltas = [], []
    for ref in strong:
        pred = ref["two_theta"] * best["scale"] + best["shift"]
        near = None
        for px, py in mpeaks:
            d = abs(px - pred)
            if d <= tol and (near is None or d < near[1]):
                near = (px, d, py)
        if near is not None:
            matched.append({"h": ref["h"], "k": ref["k"], "l": ref["l"],
                            "sim": ref["two_theta"], "pred": pred,
                            "obs": near[0], "delta": near[0] - pred,
                            "rel": ref.get("rel", 0.0)})
            deltas.append(abs(near[1]))
        else:
            matched.append({"h": ref["h"], "k": ref["k"], "l": ref["l"],
                            "sim": ref["two_theta"], "pred": pred,
                            "obs": None, "delta": None, "rel": ref.get("rel", 0.0)})
    hit = sum(1 for m in matched if m["obs"] is not None)
    recall = hit / float(len(matched)) if matched else 0.0
    # 实测峰里被解释掉的比例（少一个强峰没对上，说明可能有第二相）
    used = [m["obs"] for m in matched if m["obs"] is not None]
    explained = sum(1 for px, _py in mpeaks
                    if any(abs(px - u) <= tol for u in used))
    precision = explained / float(len(mpeaks)) if mpeaks else 0.0
    if best["r"] >= 0.80 and recall >= 0.80:
        verdict = "good"
    elif best["r"] >= 0.60 and recall >= 0.55:
        verdict = "partial"
    else:
        verdict = "poor"
    return {"r": round(best["r"], 4), "shift": best["shift"], "scale": best["scale"],
            "recall": round(recall, 4), "precision": round(precision, 4),
            "hit": hit, "total": len(matched), "verdict": verdict,
            "mean_delta": round(sum(deltas) / len(deltas), 4) if deltas else None,
            "matches": matched, "observed_peaks": mpeaks,
            "tol": tol, "points": best["points"]}


def render_xrd_match(path, meas, sim, result, title="", opts=None,
                     return_geometry=False):
    """把实测曲线、模拟棒图与命中情况画在一张图上。"""
    if not _HAVE_PIL:
        raise StructureError("no_pillow")
    opts = dict(opts or {})
    width = int(opts.get("width") or 980)
    height = int(opts.get("height") or 540)
    su = 2
    W, H = width * su, height * su
    img = Image.new("RGB", (W, H), opts.get("bg") or (16, 18, 24))
    draw = ImageDraw.Draw(img, "RGBA")
    pad = 18 * su
    title_h = (32 * su) if title else 0
    note_h = 26 * su
    plot = (pad + 46 * su, pad + title_h, W - pad, H - pad - note_h)

    mx = meas["two_theta"]
    my = meas["intensity"]
    lo = max(min(mx), min(sim["two_theta"]))
    hi = min(max(mx), max(sim["two_theta"]))
    if hi <= lo:
        lo, hi = min(mx), max(mx)
    top = max(max(my), 105.0)

    # 上下分带：上面画实测曲线，下面画模拟棒图 —— 叠在一起谁也读不出来
    band_h = plot[3] - plot[1]
    curve_bottom = plot[1] + band_h * 0.72
    curve_h = curve_bottom - plot[1]

    def sx(v):
        return plot[0] + (v - lo) / max(1e-9, hi - lo) * (plot[2] - plot[0])

    def sy(v):
        return curve_bottom - (v / top) * curve_h

    # 网格（只在曲线带里）
    for k in range(5):
        y = plot[1] + k * curve_h / 4.0
        draw.line([plot[0], y, plot[2], y], fill=(38, 44, 56, 150), width=1)
        draw.text((plot[0] - 8 * su, y), "%d" % int(top * (1 - k / 4.0)),
                  font=_font(max(9, int(height / 52))), fill=(140, 148, 162), anchor="rm")
    # 实测曲线
    pts = [(sx(x), sy(y)) for x, y in zip(mx, my) if lo <= x <= hi]
    if len(pts) > 1:
        draw.line(pts, fill=(90, 170, 255, 255), width=max(1, su))
    # 分带线
    draw.line([plot[0], curve_bottom + 4 * su, plot[2], curve_bottom + 4 * su],
              fill=(70, 78, 92, 200), width=1)
    # 模拟棒图（按最佳 shift/scale 挪到实测坐标，从底线向上）
    stick_top = curve_bottom + 4 * su
    stick_max = band_h * 0.22
    for ref in sim.get("reflections", []):
        if ref.get("rel", 0) < 2.0:
            continue
        x = ref["two_theta"] * result["scale"] + result["shift"]
        if not (lo <= x <= hi):
            continue
        h = (ref.get("rel", 0.0) / 100.0) * stick_max
        draw.line([sx(x), stick_top, sx(x), stick_top + h],
                  fill=(255, 170, 70, 230), width=max(1, su))
    # 命中标记（画在棒图下方，短刻度）
    for m in result.get("matches", []):
        if m["obs"] is None:
            continue
        x = sx(m["pred"])
        draw.line([x, stick_top + stick_max + 5 * su, x, stick_top + stick_max + 12 * su],
                  fill=(120, 230, 140, 220), width=max(1, su))
    f_note = _font(max(9, int(height / 50)))
    if title:
        draw.text((pad, 12 * su), title, font=_font(max(12, int(height / 30))),
                  fill=(236, 240, 248))
    note = ("r=%.3f · 峰位命中 %d/%d · 零点 %.2f° · 缩放 %.4f · 平均偏差 %s°"
            % (result["r"], result["hit"], result["total"], result["shift"],
               result["scale"],
               "%.3f" % result["mean_delta"] if result["mean_delta"] is not None else "-"))
    draw.text((pad, H - 20 * su), note, font=f_note, fill=(150, 158, 172))
    draw.text((plot[0] + 6 * su, plot[1] + 2 * su), "实测", font=f_note,
              fill=(90, 170, 255), anchor="la")
    draw.text((plot[0] + 6 * su, stick_top + 2 * su), "模拟", font=f_note,
              fill=(255, 170, 70), anchor="la")
    img = img.resize((width, height), Image.LANCZOS)
    if path is not None:
        os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
        img.save(path)
    if return_geometry:
        return {"image": img, "plot": plot, "width": width, "height": height}
    return path


# ---------------------------------------------------------------------------
# 体数据（CUBE / XSF / grd）：切片与等值面
# ---------------------------------------------------------------------------
# 用途：把 DFT 算出来的电子密度 / ELF / 差分电荷密度画成图。**只做显示，不做计算**——
# 从第一性原理算这些是 DFT 程序的事，任何可视化软件都不算。
BOHR = 0.529177210903


def _volume_dict(origin, axes, shape, values, unit="angstrom", warnings=None):
    return {"origin": tuple(float(v) for v in origin),
            "axes": tuple(tuple(float(v) for v in axis) for axis in axes),
            "shape": tuple(int(v) for v in shape),
            "values": list(values),
            "unit": unit,
            "warnings": list(warnings or [])}


def parse_cube_text(text):
    """Gaussian CUBE：2 行注释 + 1 行 (原子数, 原点) + 原子行 + 3×行(格点数, 轴矢量) + 数据。"""
    lines = str(text).splitlines()
    if len(lines) < 6:
        raise StructureError("bad_cube")
    # 单位：CUBE 默认是 bohr；作者常在开头两行注释里写一句 ANGSTROM。
    # 之前只在第 3 行找单位，注释里写的根本不认，结果整幅图的尺度差 1.89 倍。
    head_text = "\n".join(lines[:3]).upper()
    unit = "angstrom" if ("ANGSTROM" in head_text or "ANGSTROMS" in head_text) else "bohr"
    try:
        parts = lines[2].split()
        natoms = int(parts[0])
        origin = [float(v) for v in parts[1:4]]
    except (ValueError, IndexError):
        raise StructureError("bad_cube")
    idx = 3 + max(0, natoms)
    axes, shape = [], []
    for k in range(3):
        if idx + k >= len(lines):
            raise StructureError("bad_cube")
        row = lines[idx + k].split()
        if len(row) >= 4:
            if row[0].upper().startswith("ANGSTROM"):
                unit = "angstrom"
                row = row[1:]
        try:
            n = abs(int(float(row[0])))
            vec = [float(v) for v in row[1:4]]
        except (ValueError, IndexError):
            raise StructureError("bad_cube")
        shape.append(n)
        axes.append(vec)
    body = " ".join(lines[idx + 3:]).split()
    values = []
    for token in body:
        try:
            values.append(float(token))
        except ValueError:
            continue
    expected = shape[0] * shape[1] * shape[2]
    if len(values) < expected:
        raise StructureError("bad_cube_data", got=len(values), want=expected)
    scale = 1.0 if unit == "angstrom" else BOHR
    return _volume_dict([v * scale for v in origin],
                        [[v * scale for v in axis] for axis in axes],
                        shape, values[:expected], unit)


def parse_xsf_text(text):
    """XSF 的 BEGIN_DATAGRID_3D 段（origin + 3 个晶格矢量 + 3 个格点数 + 数据）。"""
    lines = [ln.strip() for ln in str(text).splitlines()]
    start = None
    for i, line in enumerate(lines):
        if line.upper().startswith("BEGIN_DATAGRID_3D"):
            start = i
            break
    if start is None:
        raise StructureError("bad_xsf")
    try:
        origin = [float(v) for v in lines[start + 1].split()[:3]]
        shape = [int(v) for v in lines[start + 2].split()[:3]]
        axes = [[float(v) for v in lines[start + 3 + k].split()[:3]] for k in range(3)]
    except (ValueError, IndexError):
        raise StructureError("bad_xsf")
    body = []
    for line in lines[start + 6:]:
        if line.upper().startswith("END_DATAGRID_3D"):
            break
        body.extend(line.split())
    values = []
    for token in body:
        try:
            values.append(float(token))
        except ValueError:
            continue
    expected = shape[0] * shape[1] * shape[2]
    if len(values) < expected:
        raise StructureError("bad_xsf_data", got=len(values), want=expected)
    # XSF 的轴矢量已经乘过格点数，单格步长要除回去
    steps = [[axis[t] / max(1, shape[t]) for t in range(3)] for axis in axes]
    return _volume_dict(origin, steps, shape, values[:expected], "angstrom")


def read_volume(src):
    """读体数据：按内容判断 CUBE / XSF。src 可以是路径或文本。"""
    if os.path.isfile(str(src)):
        with open(str(src), "r", encoding="utf-8", errors="ignore") as fh:
            text = fh.read()
        name = os.path.basename(str(src))
    else:
        text = str(src)
        name = "<text>"
    head = text[:2000].upper()
    if "BEGIN_DATAGRID_3D" in head:
        vol = parse_xsf_text(text)
    else:
        vol = parse_cube_text(text)
    vol["name"] = name
    return vol


def volume_lengths(vol):
    """三条棱的物理长度（Å）。"""
    return [math.sqrt(sum(c * c for c in axis)) * (vol["shape"][i] - 1)
            for i, axis in enumerate(vol["axes"])]


def volume_value(vol, i, j, k):
    nx, ny, nz = vol["shape"]
    i %= nx
    j %= ny
    k %= nz
    return vol["values"][(i * ny + j) * nz + k]


def slice_grid(vol, axis=2, index=None):
    """沿某个轴取一层：返回 2D 值场 + 两个面内坐标（Å）。"""
    axis = int(axis) % 3
    nx, ny, nz = vol["shape"]
    if index is None:
        index = vol["shape"][axis] // 2
    index = max(0, min(int(index), vol["shape"][axis] - 1))
    axes = vol["axes"]
    origin = vol["origin"]
    other = [a for a in (0, 1, 2) if a != axis]
    na, nb = vol["shape"][other[0]], vol["shape"][other[1]]
    u = [origin[other[0]] + axes[other[0]][other[0]] * i
         + axes[axis][other[0]] * index for i in range(na)]
    v = [origin[other[1]] + axes[other[1]][other[1]] * j
         + axes[axis][other[1]] * index for j in range(nb)]
    grid = []
    for i in range(na):
        row = []
        for j in range(nb):
            coord = [0, 0, 0]
            coord[axis] = index
            coord[other[0]] = i
            coord[other[1]] = j
            row.append(volume_value(vol, coord[0], coord[1], coord[2]))
        grid.append(row)
    flat = [val for row in grid for val in row]
    return {"axis": axis, "index": index, "u": u, "v": v, "grid": grid,
            "min": min(flat), "max": max(flat),
            "u_unit": "Å", "v_unit": "Å"}


_CMAP = [(0.00, (12, 18, 44)), (0.20, (24, 68, 150)), (0.40, (30, 150, 190)),
         (0.60, (120, 210, 120)), (0.80, (250, 220, 90)), (1.00, (220, 60, 40))]


def _cmap_color(t):
    t = max(0.0, min(1.0, float(t)))
    for idx in range(len(_CMAP) - 1):
        t0, c0 = _CMAP[idx]
        t1, c1 = _CMAP[idx + 1]
        if t0 <= t <= t1:
            f = (t - t0) / max(1e-9, t1 - t0)
            return tuple(int(c0[i] + (c1[i] - c0[i]) * f) for i in range(3))
    return _CMAP[-1][1]


def render_slice(path, sl, title="", opts=None, return_geometry=False):
    """画切片：填色 + 等值线 + 色标（中文标题由调用方给）。"""
    if not _HAVE_PIL:
        raise StructureError("no_pillow")
    opts = dict(opts or {})
    width = int(opts.get("width") or 760)
    height = int(opts.get("height") or 640)
    scale_up = 2
    W, H = width * scale_up, height * scale_up
    img = Image.new("RGB", (W, H), opts.get("bg") or (16, 18, 24))
    draw = ImageDraw.Draw(img, "RGBA")
    pad = 18 * scale_up
    title_h = (30 * scale_up) if title else 0
    bar_w = 22 * scale_up
    plot = (pad, pad + title_h, W - pad - bar_w - 26 * scale_up, H - pad - 26 * scale_up)
    nx, ny = len(sl["u"]), len(sl["v"])
    span = max(1e-12, sl["max"] - sl["min"])
    # 保持数据本身的横纵比：正方形切片不能拉成宽条（否则形状直接看错）
    ext_u = abs(sl["u"][-1] - sl["u"][0]) or 1.0
    ext_v = abs(sl["v"][-1] - sl["v"][0]) or 1.0
    pw = plot[2] - plot[0]
    ph = plot[3] - plot[1]
    if pw / ph > ext_u / ext_v:
        new_w = ph * ext_u / ext_v
        plot = ((plot[0] + plot[2]) / 2 - new_w / 2, plot[1],
                (plot[0] + plot[2]) / 2 + new_w / 2, plot[3])
    else:
        new_h = pw * ext_v / ext_u
        plot = (plot[0], (plot[1] + plot[3]) / 2 - new_h / 2,
                plot[2], (plot[1] + plot[3]) / 2 + new_h / 2)
    pw = plot[2] - plot[0]
    ph = plot[3] - plot[1]
    cell_w = pw / max(1, nx)
    cell_h = ph / max(1, ny)
    levels = opts.get("levels")
    for i in range(nx):
        for j in range(ny):
            t = (sl["grid"][i][j] - sl["min"]) / span
            color = _cmap_color(t)
            x0 = plot[0] + i * cell_w
            y0 = plot[3] - (j + 1) * cell_h
            draw.rectangle([x0, y0, x0 + cell_w + 1, y0 + cell_h + 1], fill=color)
    # 等值线（按格子线性插值，画在边界上）
    if levels:
        for level in levels:
            if not (sl["min"] < level < sl["max"]):
                continue
            for i in range(nx):
                for j in range(ny):
                    v = sl["grid"][i][j]
                    if j + 1 < ny:
                        w = sl["grid"][i][j + 1]
                        if (v - level) * (w - level) < 0:
                            f = (level - v) / (w - v)
                            y = plot[3] - (j + 1 + f) * cell_h
                            draw.line([plot[0] + i * cell_w, y,
                                       plot[0] + (i + 1) * cell_w, y],
                                      fill=(250, 250, 250, 180), width=1)
                    if i + 1 < nx:
                        w = sl["grid"][i + 1][j]
                        if (v - level) * (w - level) < 0:
                            f = (level - v) / (w - v)
                            x = plot[0] + (i + f) * cell_w
                            draw.line([x, plot[3] - (j + 1) * cell_h,
                                       x, plot[3] - j * cell_h],
                                      fill=(250, 250, 250, 180), width=1)
    # 色标
    bar_x = plot[2] + 14 * scale_up
    seg = int((plot[3] - plot[1]) / 40) + 1
    for s in range(seg):
        t = 1.0 - s / float(seg)
        y0 = plot[1] + s * (plot[3] - plot[1]) / seg
        y1 = plot[1] + (s + 1) * (plot[3] - plot[1]) / seg
        draw.rectangle([bar_x, y0, bar_x + bar_w, y1 + 1], fill=_cmap_color(t))
    f_note = _font(max(9, int(height / 52)))
    draw.text((bar_x + bar_w + 4 * scale_up, plot[1]),
              "%.3g" % sl["max"], font=f_note, fill=(200, 208, 220), anchor="la")
    draw.text((bar_x + bar_w + 4 * scale_up, plot[3]),
              "%.3g" % sl["min"], font=f_note, fill=(200, 208, 220), anchor="ls")
    if title:
        draw.text((pad, 12 * scale_up), title, font=_font(max(12, int(height / 30))),
                  fill=(232, 238, 246))
    axis_name = "abc"[sl["axis"]]
    note = "切片 ⊥%s 轴 · 第 %d 层 · %s×%s" % (axis_name, sl["index"],
                                             "%.2f" % (sl["u"][-1] - sl["u"][0]),
                                             "%.2f" % (sl["v"][-1] - sl["v"][0]))
    draw.text((pad, H - 22 * scale_up), note, font=f_note, fill=(150, 158, 172))
    img = img.resize((width, height), Image.LANCZOS)
    if path is not None:
        os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
        img.save(path)
    if return_geometry:
        return {"image": img, "plot": plot, "width": width, "height": height,
                "levels": levels or []}
    return path


def iso_surface(vol, level, max_grid=80):
    """等值面：逐格看 8 个顶点与 level 的关系，收集棱上的交点，按扇形拆三角形。

    不用标准 marching-cubes 查表：那是 256 项的表，手写易错；这种"逐格求交 + 扇形"
    在小于 max_grid³ 的网格上足够快，画出来也干净（代价是三角形不保证共边，
    对可视化无所谓）。网格超过上限时按整数步长抽稀，不改变形状。
    """
    nx, ny, nz = vol["shape"]
    sx = max(1, int(math.ceil(nx / float(max_grid))))
    sy = max(1, int(math.ceil(ny / float(max_grid))))
    sz = max(1, int(math.ceil(nz / float(max_grid))))
    axes = vol["axes"]
    origin = vol["origin"]

    def pos(i, j, k):
        return (origin[0] + axes[0][0] * i + axes[1][0] * j + axes[2][0] * k,
                origin[1] + axes[0][1] * i + axes[1][1] * j + axes[2][1] * k,
                origin[2] + axes[0][2] * i + axes[1][2] * j + axes[2][2] * k)

    tris = []
    corners = [(0, 0, 0), (1, 0, 0), (0, 1, 0), (1, 1, 0),
               (0, 0, 1), (1, 0, 1), (0, 1, 1), (1, 1, 1)]
    edges = [(0, 1), (2, 3), (4, 5), (6, 7), (0, 2), (1, 3),
             (4, 6), (5, 7), (0, 4), (1, 5), (2, 6), (3, 7)]
    for i in range(0, nx - 1, sx):
        for j in range(0, ny - 1, sy):
            for k in range(0, nz - 1, sz):
                vals = [volume_value(vol, i + c[0], j + c[1], k + c[2]) for c in corners]
                if min(vals) > level or max(vals) < level:
                    continue
                pts = []
                for a, b in edges:
                    va, vb = vals[a], vals[b]
                    if (va - level) * (vb - level) > 0 or va == vb:
                        continue
                    f = (level - va) / (vb - va)
                    pa = corners[a]
                    pb = corners[b]
                    ii = i + pa[0] + (pb[0] - pa[0]) * f
                    jj = j + pa[1] + (pb[1] - pa[1]) * f
                    kk = k + pa[2] + (pb[2] - pa[2]) * f
                    pts.append(pos(ii, jj, kk))
                if len(pts) < 3:
                    continue
                cx = sum(p[0] for p in pts) / len(pts)
                cy = sum(p[1] for p in pts) / len(pts)
                cz = sum(p[2] for p in pts) / len(pts)
                normal = [sum(v - c for c, v in zip((cx, cy, cz), p)) for p in ([0, 0, 0],)]
                # 用顶点相对中心的法向近似（格内绕序不稳定，直接按质心扇形拆）
                pts.sort(key=lambda p: math.atan2(p[2] - cz, p[0] - cx))
                for idx in range(1, len(pts) - 1):
                    tris.append((pts[0], pts[idx], pts[idx + 1]))
    if not tris:
        raise StructureError("empty_isosurface", level=level)
    return {"triangles": tris, "count": len(tris), "level": level,
            "box": (min(p[0] for t in tris for p in t), min(p[1] for t in tris for p in t),
                    min(p[2] for t in tris for p in t), max(p[0] for t in tris for p in t),
                    max(p[1] for t in tris for p in t), max(p[2] for t in tris for p in t))}


def render_isosurface(path, surf, title="", opts=None, return_geometry=False):
    """画等值面：画家算法 + 逐面 Lambert 明暗。"""
    if not _HAVE_PIL:
        raise StructureError("no_pillow")
    opts = dict(opts or {})
    width = int(opts.get("width") or 760)
    height = int(opts.get("height") or 680)
    scale_up = 2
    W, H = width * scale_up, height * scale_up
    yaw = float(opts.get("yaw", math.radians(30)))
    pitch = float(opts.get("pitch", math.radians(22)))
    img = Image.new("RGB", (W, H), opts.get("bg") or (16, 18, 24))
    draw = ImageDraw.Draw(img, "RGBA")
    pad = 16 * scale_up
    title_h = (30 * scale_up) if title else 0
    plot = (pad, pad + title_h, W - pad, H - pad)
    cx = (plot[0] + plot[2]) / 2.0
    cy = (plot[1] + plot[3]) / 2.0

    tris = surf["triangles"]
    pts = [p for tri in tris for p in tri]
    centre = [sum(p[t] for p in pts) / len(pts) for t in range(3)]
    local = [[[p[0] - centre[0], p[1] - centre[1], p[2] - centre[2]] for p in tri]
             for tri in tris]
    span = max(max(abs(c) for c in p) for tri in local for p in tri) or 1.0
    scale = (min(plot[2] - plot[0], plot[3] - plot[1]) * 0.46 / span) \
        * float(opts.get("zoom", 1.0))

    def project(p):
        x, y, z = _rotate(p, yaw, pitch)
        return cx + x * scale, cy - y * scale, z

    light = [0.4, 0.55, 0.72]
    ln = math.sqrt(sum(v * v for v in light)) or 1.0
    light = [v / ln for v in light]
    base = opts.get("color") or (96, 168, 232)

    drawn = []
    for tri in local:
        u = [tri[1][i] - tri[0][i] for i in range(3)]
        v = [tri[2][i] - tri[0][i] for i in range(3)]
        n = [u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2],
             u[0] * v[1] - u[1] * v[0]]
        nn = math.sqrt(sum(t * t for t in n)) or 1.0
        n = [t / nn for t in n]
        rot_n = _rotate(n, yaw, pitch)
        shade = max(0.18, abs(sum(rot_n[i] * light[i] for i in range(3))))
        # 这里取的是原始 z（没有取负）：z 越大越远，所以降序才是"远的先画"
        depth = sum(_rotate(p, yaw, pitch)[2] for p in tri) / 3.0
        drawn.append((depth, tri, shade))
    drawn.sort(key=lambda item: -item[0])
    for depth, tri, shade in drawn:
        screen = [project(p) for p in tri]
        color = tuple(int(base[i] * (0.35 + 0.85 * shade)) for i in range(3))
        draw.polygon([(p[0], p[1]) for p in screen],
                     fill=color + (255,), outline=(10, 14, 20, 60))
    if title:
        draw.text((pad, 12 * scale_up), title, font=_font(max(12, int(height / 30))),
                  fill=(232, 238, 246))
    f_note = _font(max(9, int(height / 52)))
    draw.text((pad, H - 22 * scale_up),
              "等值面 level=%.4g · %d 个三角形" % (surf["level"], surf["count"]),
              font=f_note, fill=(150, 158, 172))
    img = img.resize((width, height), Image.LANCZOS)
    if path is not None:
        os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
        img.save(path)
    if return_geometry:
        return {"image": img, "triangles": surf["count"], "level": surf["level"],
                "width": width, "height": height}
    return path


# ---------------------------------------------------------------------------
# 晶体形貌：BDF 读入 + Wulff 构造（半空间求交）
# ---------------------------------------------------------------------------
# BDF = Bravais–Donnay–Harker：每个晶面给一个"到中心的距离"，面心距 ∝ 面网密度。
# 只有 hkl 时用 d_hkl 当相对距离（DH 定律的近似），也接受 {hkl} 家族写法。
_BDF_SKIP = ("#", "!", ";", "%")


def parse_bdf_text(text):
    """解析 BDF 文本：每行 h k l [d]，或 {hkl} d。返回 [(h,k,l,d|None)]。"""
    faces = []
    warnings = []
    for raw in str(text or "").replace("\r\n", "\n").split("\n"):
        line = raw.strip()
        if not line or line.startswith(_BDF_SKIP):
            continue
        tokens = line.replace(",", " ").split()
        if not tokens:
            continue
        head = tokens[0]
        if head.startswith("{") and head.endswith("}"):
            inner = head.strip("{}")
            # {100} 是逐位表示的指数（1,0,0），不是数字 100——之前用 \d+ 只抓到"100"
            # 一个 token，家族写法整行被当成坏行丢掉。
            digits = re.findall(r"-?\d", inner)
            if len(digits) != 3:
                warnings.append(line)
                continue
            h, k, l = [abs(int(v)) for v in digits]
            dist = _num(tokens[1]) if len(tokens) > 1 else None
            seen = {f[:3] for f in faces}
            for perm in {(h, k, l), (h, l, k), (k, h, l), (k, l, h), (l, h, k), (l, k, h)}:
                for signs in ((1, 1, 1), (1, 1, -1), (1, -1, 1), (-1, 1, 1),
                              (1, -1, -1), (-1, 1, -1), (-1, -1, 1), (-1, -1, -1)):
                    tri = (perm[0] * signs[0], perm[1] * signs[1], perm[2] * signs[2])
                    if tri in seen:
                        continue
                    seen.add(tri)
                    faces.append((tri[0], tri[1], tri[2], dist))
            continue
        try:
            h, k, l = int(tokens[0]), int(tokens[1]), int(tokens[2])
        except (ValueError, IndexError):
            warnings.append(line)
            continue
        dist = _num(tokens[3]) if len(tokens) > 3 else None
        faces.append((h, k, l, dist))
    return faces, warnings


def read_bdf(src):
    """src 可以是路径或文本。"""
    if os.path.isfile(str(src)):
        with open(src, "r", encoding="utf-8", errors="ignore") as fh:
            text = fh.read()
    else:
        text = str(src)
    faces, warnings = parse_bdf_text(text)
    return {"faces": faces, "warnings": warnings}


def donnhay_faces(cell, hkl_max=2, limit=40):
    """Donnay–Harker 近似：按 d_hkl 从大到小取低指数面做候选。"""
    rows = []
    for h in range(0, hkl_max + 1):
        for k in range(0, hkl_max + 1):
            for l in range(0, hkl_max + 1):
                if h == k == l == 0:
                    continue
                d = d_spacing(cell, (h, k, l))
                if d:
                    rows.append((h, k, l, d))
    rows.sort(key=lambda r: -r[3])
    return [(h, k, l, None) for h, k, l, _d in rows[:limit]]


def wulff(cell, faces):
    """半空间求交：n_i·x ≤ d_i 的交集，就是 BDF 形貌的凸多面体。

    faces 可以是 [(h,k,l,d|None), ...]，也可以是 read_bdf() 返回的字典。
    法向 = h a* + k b* + l c* 的归一化；距离 d = d_hkl/2 × 相对发育系数。
    顶点 = 三平面交点里满足全部约束的那些；面 = 落在该平面上的顶点按角度排序。
    """
    if isinstance(faces, dict):
        faces = faces.get("faces") or []
    if not faces:
        raise StructureError("no_faces")
    inv = _mat_inverse3(cell_matrix(cell))
    planes = []
    for h, k, l, scale in faces:
        if h == 0 and k == 0 and l == 0:
            continue
        g = [inv[0][0] * h + inv[0][1] * k + inv[0][2] * l,
             inv[1][0] * h + inv[1][1] * k + inv[1][2] * l,
             inv[2][0] * h + inv[2][1] * k + inv[2][2] * l]
        norm = math.sqrt(g[0] ** 2 + g[1] ** 2 + g[2] ** 2)
        if norm < 1e-12:
            continue
        unit = [g[0] / norm, g[1] / norm, g[2] / norm]
        # |g| = 1/d，所以 d = 1/norm。距离约定：默认取 d_hkl/2（原点在晶胞中心，
        # 这样立方 {100} 形貌正好就是那个晶胞本身，体积 = a³）；给了系数就乘上去，
        # 系数 1.0 表示"与默认一样"，0.7 表示这一族发育得小一些。
        d_hkl = 1.0 / norm
        dist = (d_hkl / 2.0) * (1.0 if scale is None else float(scale))
        planes.append({"hkl": (h, k, l), "n": unit, "d": dist})
    if len(planes) < 4:
        raise StructureError("too_few_faces", count=len(planes))

    def solve3(p1, p2, p3):
        # 解 N·x = d，N 的**行**是三个平面的法向。之前把 N 转置着拼进矩阵，
        # 立方 {100} 因为对称碰巧还对，一换成 {110}/{111} 就整片错（顶点全错位、
        # 面一个都找不到），立方八面体直接算空。
        a = p1["n"], p2["n"], p3["n"]
        b = [p1["d"], p2["d"], p3["d"]]
        m = [[a[0][0], a[0][1], a[0][2]],
             [a[1][0], a[1][1], a[1][2]],
             [a[2][0], a[2][1], a[2][2]]]
        det = (m[0][0] * (m[1][1] * m[2][2] - m[1][2] * m[2][1])
               - m[0][1] * (m[1][0] * m[2][2] - m[1][2] * m[2][0])
               + m[0][2] * (m[1][0] * m[2][1] - m[1][1] * m[2][0]))
        if abs(det) < 1e-12:
            return None
        inv2 = _mat_inverse3(tuple(tuple(row) for row in m))
        return [sum(inv2[i][j] * b[j] for j in range(3)) for i in range(3)]

    eps = 1e-7
    vertices = []
    for i in range(len(planes)):
        for j in range(i + 1, len(planes)):
            for k in range(j + 1, len(planes)):
                point = solve3(planes[i], planes[j], planes[k])
                if point is None:
                    continue
                if all(sum(p["n"][t] * point[t] for t in range(3)) <= p["d"] + 1e-6
                       for p in planes):
                    if not any(sum((point[t] - v[t]) ** 2 for t in range(3)) < eps
                               for v in vertices):
                        vertices.append(tuple(point))
    if len(vertices) < 4:
        raise StructureError("degenerate_polytope")

    out_faces = []
    for plane in planes:
        n = plane["n"]
        ring = [v for v in vertices if abs(sum(n[t] * v[t] for t in range(3))
                                           - plane["d"]) < 1e-5]
        if len(ring) < 3:
            continue
        centre = [sum(v[t] for v in ring) / len(ring) for t in range(3)]
        # 平面内建一组正交基，按极角排序
        helper = [1.0, 0.0, 0.0] if abs(n[0]) < 0.9 else [0.0, 1.0, 0.0]
        u = [helper[1] * n[2] - helper[2] * n[1],
             helper[2] * n[0] - helper[0] * n[2],
             helper[0] * n[1] - helper[1] * n[0]]
        un = math.sqrt(sum(t * t for t in u)) or 1.0
        u = [t / un for t in u]
        v = [n[1] * u[2] - n[2] * u[1], n[2] * u[0] - n[0] * u[2], n[0] * u[1] - n[1] * u[0]]
        ring.sort(key=lambda p: math.atan2(
            sum((p[t] - centre[t]) * v[t] for t in range(3)),
            sum((p[t] - centre[t]) * u[t] for t in range(3))))
        out_faces.append({"hkl": plane["hkl"], "n": n, "d": plane["d"], "poly": ring})

    volume = 0.0
    for face in out_faces:
        ring = face["poly"]
        for idx in range(1, len(ring) - 1):
            a, b, c = ring[0], ring[idx], ring[idx + 1]
            u1 = [b[t] - a[t] for t in range(3)]
            u2 = [c[t] - a[t] for t in range(3)]
            cross = [u1[1] * u2[2] - u1[2] * u2[1],
                     u1[2] * u2[0] - u1[0] * u2[2],
                     u1[0] * u2[1] - u1[1] * u2[0]]
            volume += abs(sum(cross[t] * a[t] for t in range(3))) / 6.0
    # 上面按四面体分解算的是"从原点张开的体积"，凸多面体且含原点时即体积
    return {"faces": out_faces, "vertices": vertices, "volume": volume,
            "count": len(out_faces)}


def form_key(hkl):
    """把 (h,k,l) 归到一个单形：绝对值降序拼接，(1,0,0)→{100}、(1,1,0)→{110}。"""
    return "{%s}" % "".join(str(v) for v in sorted((abs(x) for x in hkl), reverse=True))


_FORM_COLORS = [(0x6F, 0xA8, 0xDC), (0xDC, 0x9F, 0x6F), (0x8C, 0xD9, 0x9A),
                (0xD9, 0x8C, 0xC4), (0xC9, 0xD9, 0x8C), (0x9A, 0x8C, 0xD9)]


def render_morphology(path, morph, title="", opts=None, return_geometry=False):
    """画形貌多面体：按单形配色 + 面指数标注。"""
    if not _HAVE_PIL:
        raise StructureError("no_pillow")
    opts = dict(opts or {})
    width = int(opts.get("width") or 800)
    height = int(opts.get("height") or 720)
    scale_up = max(1, int(opts.get("supersample") or 2))
    W, H = width * scale_up, height * scale_up
    yaw = float(opts.get("yaw", math.radians(28)))
    pitch = float(opts.get("pitch", math.radians(22)))
    bg = opts.get("bg") or (18, 22, 30)
    img = Image.new("RGB", (W, H), bg)
    draw = ImageDraw.Draw(img, "RGBA")

    pad = 16 * scale_up
    title_h = (30 * scale_up) if title else 0
    plot = (pad, pad + title_h, W - pad, H - pad)
    cx = (plot[0] + plot[2]) / 2.0
    cy = (plot[1] + plot[3]) / 2.0

    pts = [_rotate(v, yaw, pitch) for v in morph["vertices"]]
    span = max(max(abs(p[0]), abs(p[1])) for p in pts) or 1.0
    scale = (min(plot[2] - plot[0], plot[3] - plot[1]) * 0.44 / span) \
        * float(opts.get("zoom", 1.0))

    def project(point):
        x, y, z = _rotate(point, yaw, pitch)
        return cx + x * scale, cy - y * scale, -z

    forms = {}
    order = []
    for face in morph["faces"]:
        key = form_key(face["hkl"])
        if key not in forms:
            forms[key] = _FORM_COLORS[len(forms) % len(_FORM_COLORS)]
            order.append(key)

    drawn = []
    for face in morph["faces"]:
        poly = [project(v) for v in face["poly"]]
        depth = sum(p[2] for p in poly) / len(poly)
        drawn.append((depth, face, poly))
    # project 给的是 depth = -z（越大越近），所以升序才是"远的先画"
    drawn.sort(key=lambda item: item[0])
    for depth, face, poly in drawn:
        color = forms[form_key(face["hkl"])]
        fade = max(0.45, min(1.0, 0.55 + 0.45 * (depth + span) / (2 * span or 1.0)))
        shade = tuple(int(c * fade) for c in color)
        draw.polygon([(p[0], p[1]) for p in poly], fill=shade + (228,),
                     outline=(240, 244, 250, 200))
        if opts.get("label_faces", True) and depth > 0:
            mx = sum(p[0] for p in poly) / len(poly)
            my = sum(p[1] for p in poly) / len(poly)
            draw.text((mx, my), form_key(face["hkl"]), font=_font(max(9, int(height / 46))),
                      fill=(16, 20, 28), anchor="mm")

    img = img.resize((width, height), Image.LANCZOS)
    draw = ImageDraw.Draw(img, "RGBA")
    if title:
        draw.text((16, 12), title, font=_font(max(12, int(height / 30))),
                  fill=(238, 242, 248))
    legend_y = height - 16 - 18 * len(order)
    f_note = _font(max(9, int(height / 50)))
    for idx, key in enumerate(order):
        yy = legend_y + idx * 18
        draw.rectangle([16, yy + 3, 30, yy + 14], fill=forms[key])
        draw.text((36, yy), key, font=f_note, fill=(214, 222, 234))
    if path is not None:
        os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
        img.save(path)
    if return_geometry:
        return {"faces": len(morph["faces"]), "forms": order, "volume": morph["volume"],
                "image": img, "width": width, "height": height}
    return path


# ---------------------------------------------------------------------------
# 磁矩
# ---------------------------------------------------------------------------
_MOMENT_TAGS = (("_atom_site_moment_cartn_x", "_atom_site_moment_cartn_y",
                 "_atom_site_moment_cartn_z"),
                ("_atom_site_moment.crystalaxis_x", "_atom_site_moment.crystalaxis_y",
                 "_atom_site_moment.crystalaxis_z"))


def magnetic_arrows(model, scale=None):
    """把带磁矩的原子转成箭头端点。

    长度默认按晶胞尺寸取（0.12×平均边长，限制在 0.6–3.0 Å）——
    固定 1.2 Å 在 20 Å 的大晶胞里短得看不见，在 5 Å 的小晶胞里又戳出画外。
    """
    """把带磁矩的原子转成箭头端点（沿磁矩方向，长度按阿托姆占位度缩放）。"""
    arrows = []
    for atom in model["atoms"]:
        moment = atom.get("moment")
        if not moment:
            continue
        mag = math.sqrt(sum(v * v for v in moment))
        if mag <= 1e-9:
            continue
        unit = [v / mag for v in moment]
        if scale is None:
            cell = model.get("cell") or (10.0, 10.0, 10.0)
            length = max(0.6, min(3.0, 0.12 * (sum(cell) / 3.0)))
        else:
            length = 1.2 * float(scale)
        start = atom["cart"]
        end = [start[i] + unit[i] * length for i in range(3)]
        arrows.append({"index": model["atoms"].index(atom), "element": atom["element"],
                       "start": start, "end": end, "magnitude": mag})
    return arrows


# ---------------------------------------------------------------------------
# 粉末 X 射线衍射（模拟）
# ---------------------------------------------------------------------------
# 用途说清楚：这是"用结构算出来的峰位 + 相对强度"，用来和实测 Raman/XRPD 对峰位，
# 不是 Rietveld 精修，也不打算给出定量相含量。强度只做到 |F|²×LP，未做消光、
# 择优取向、仪器因子修正——所以文案里一律写"相对强度"。
CUKA = 1.54056          # Cu Kα1 / Kα2 平均，Å


def _mat_inverse3(m):
    (a, b, c), (d, e, f), (g, h, i) = m
    det = a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g)
    if abs(det) < 1e-12:
        raise StructureError("degenerate_cell")
    inv = [[(e * i - f * h) / det, (c * h - b * i) / det, (b * f - c * e) / det],
           [(f * g - d * i) / det, (a * i - c * g) / det, (c * d - a * f) / det],
           [(d * h - e * g) / det, (b * g - a * h) / det, (a * e - b * d) / det]]
    return inv


def d_spacing(cell, hkl):
    """由晶胞和 (hkl) 算面间距 d（Å）。倒易格 = 正空间矩阵逆的转置。"""
    m = cell_matrix(cell)
    inv = _mat_inverse3(m)
    # 倒易矢量 = inv * (h,k,l)，因为 M 的行是 a,b,c
    h, k, l = hkl
    g = [inv[0][0] * h + inv[0][1] * k + inv[0][2] * l,
         inv[1][0] * h + inv[1][1] * k + inv[1][2] * l,
         inv[2][0] * h + inv[2][1] * k + inv[2][2] * l]
    norm = math.sqrt(g[0] ** 2 + g[1] ** 2 + g[2] ** 2)
    if norm < 1e-12:
        return None
    return 1.0 / norm


def scattering_factor(element, q):
    """f0(sinθ/λ)：查采样表并线性插值；表里没有的元素给个保守常数。"""
    tables = _tables()
    table = getattr(tables, "SCATTER", {}).get(element)
    if not table:
        return 8.0
    q0 = float(getattr(tables, "SCATTER_Q0", 0.0))
    dq = float(getattr(tables, "SCATTER_DQ", 0.02)) or 0.02
    if q <= q0:
        return float(table[0])
    pos = (q - q0) / dq
    idx = int(pos)
    if idx >= len(table) - 1:
        return float(table[-1]) * 0.5          # 超出采样范围后继续衰减
    frac = pos - idx
    return float(table[idx]) * (1 - frac) + float(table[idx + 1]) * frac


def structure_factor(model, hkl, q=None):
    """结构因子 F(hkl)（复数），含占位度与温度因子。"""
    cell = model["cell"]
    if q is None:
        d = d_spacing(cell, hkl)
        if not d:
            return 0j
        q = 1.0 / (2.0 * d)
    h, k, l = hkl
    re_sum = 0.0
    im_sum = 0.0
    twopi = 2.0 * math.pi
    for atom in model["atoms"]:
        f0 = scattering_factor(atom["element"], q) * float(atom.get("occ", 1.0))
        u = atom.get("u")
        if u:
            # U_iso (Å²) → B = 8π²U；温度因子 exp(-B q²)
            f0 *= math.exp(-8.0 * math.pi ** 2 * float(u) * q * q)
        if f0 == 0.0:
            continue
        phase = twopi * (h * atom["fx"] + k * atom["fy"] + l * atom["fz"])
        re_sum += f0 * math.cos(phase)
        im_sum += f0 * math.sin(phase)
    return complex(re_sum, im_sum)


def _hkl_hashes(cell, two_theta_max, wavelength, d_min=None):
    """枚举半个倒易空间（hkl 与 -h-k-l 等价，只取一次）。"""
    lengths = [float(cell[0]), float(cell[1]), float(cell[2])]
    if d_min is None:
        theta = math.radians(two_theta_max / 2.0)
        sin_t = math.sin(theta)
        d_min = wavelength / (2.0 * sin_t) if sin_t > 1e-9 else min(lengths)
    out = []
    for h in range(0, int(lengths[0] / d_min) + 2):
        for k in range(-int(lengths[1] / d_min) - 2, int(lengths[1] / d_min) + 3):
            for l in range(-int(lengths[2] / d_min) - 2, int(lengths[2] / d_min) + 3):
                if h == 0 and k == 0 and l <= 0:
                    continue
                if h == 0 and k < 0:
                    continue
                d = d_spacing(cell, (h, k, l))
                if not d or d < d_min:
                    continue
                out.append((h, k, l, d))
    out.sort(key=lambda item: item[3])
    return out


def pseudo_voigt(x, fwhm, eta=0.5):
    if fwhm <= 0:
        return 0.0
    w2 = fwhm * fwhm
    g = math.exp(-4.0 * math.log(2.0) * x * x / w2)
    lor = 1.0 / (1.0 + 4.0 * x * x / w2)
    return eta * lor + (1.0 - eta) * g


def powder_pattern(model, wavelength=CUKA, two_theta=(5.0, 90.0), fwhm=0.12,
                   eta=0.5, step=None, d_min=None, caglioti=None):
    """模拟粉末衍射：返回曲线 + 反射列表（相对强度，归一化到 100）。

    caglioti=(U, V, W) 时，每个反射用 FWHM = sqrt(U·tan²θ + V·tanθ + W)，
    角度越高峰越宽——和实测谱对得上；不给则所有反射共用一个 fwhm（默认 0.12°）。
    """
    cell = model["cell"]
    lo, hi = float(two_theta[0]), float(two_theta[1])
    if hi <= lo:
        raise StructureError("bad_range")
    use_cag = bool(caglioti) and len(tuple(caglioti)) == 3
    widest = float(fwhm)
    if use_cag:
        _u, _v, _w = [float(x) for x in caglioti]
        for _tt in (lo, hi):
            _th = math.radians(_tt / 2.0)
            _t = math.tan(_th)
            _val = _u * _t * _t + _v * _t + _w
            if _val > 0:
                widest = max(widest, math.sqrt(_val))
    if step is None:
        step = max(0.005, min(0.02, widest / 6.0))
    n = int((hi - lo) / step) + 1
    xs = [lo + i * step for i in range(n)]
    ys = [0.0] * n

    reflections = []
    for h, k, l, d in _hkl_hashes(cell, hi, wavelength, d_min=d_min):
        sin_theta = wavelength / (2.0 * d)
        if sin_theta <= 0 or sin_theta >= 1.0:
            continue
        theta = math.asin(sin_theta)
        tt = math.degrees(2.0 * theta)
        if tt < lo or tt > hi:
            continue
        q = 1.0 / (2.0 * d)
        f = structure_factor(model, (h, k, l), q)
        inten = (f.real ** 2 + f.imag ** 2)
        cos_t = math.cos(theta)
        sin_t = math.sin(theta)
        # Lorentz-偏振（Bragg-Brentano）
        lp = (1.0 + math.cos(2.0 * theta) ** 2) / max(1e-9, (sin_t ** 2) * cos_t)
        inten *= lp
        if inten <= 0:
            continue
        reflections.append({"h": h, "k": k, "l": l, "d": d, "two_theta": tt,
                            "q": q, "i": inten, "f": abs(f)})
        # 累加到曲线（每个反射的展宽可以不同）
        if use_cag:
            _th = math.radians(tt / 2.0)
            _t = math.tan(_th)
            _val = _u * _t * _t + _v * _t + _w
            fwhm_i = math.sqrt(_val) if _val > 0 else 0.02
        else:
            fwhm_i = float(fwhm)
        half = int(3.0 * fwhm_i / step) + 1
        centre = (tt - lo) / step
        for idx in range(max(0, int(centre) - half), min(n, int(centre) + half + 2)):
            ys[idx] += inten * pseudo_voigt(xs[idx] - tt, fwhm_i, eta)

    peak = max(ys) if ys else 0.0
    if peak <= 0:
        raise StructureError("no_reflections")
    ys = [100.0 * v / peak for v in ys]

    # 反射按强度排序，并在同一 2θ 附近只留最强的一条做标注
    reflections.sort(key=lambda r: -r["i"])
    labelled = []
    used = []
    for ref in reflections:
        if any(abs(ref["two_theta"] - u) < fwhm for u in used):
            continue
        used.append(ref["two_theta"])
        labelled.append(ref)
        if len(labelled) >= 12:
            break
    top_i = reflections[0]["i"] if reflections else 1.0
    for ref in reflections:
        ref["rel"] = 100.0 * ref["i"] / top_i

    return {
        "two_theta": xs,
        "intensity": ys,
        "reflections": reflections,
        "labelled": labelled,
        "wavelength": wavelength,
        "fwhm": fwhm,
        "caglioti": tuple(caglioti) if use_cag else None,
        "range": (lo, hi),
        "count": len(reflections),
        "cell_volume": model.get("volume"),
    }


def render_powder(path, pattern, title="", opts=None):
    """把模拟衍射画成图：曲线 + 主峰 hkl 标注（中文标题由调用方给）。"""
    if not _HAVE_PIL:
        raise StructureError("no_pillow")
    opts = dict(opts or {})
    width = int(opts.get("width") or 1000)
    height = int(opts.get("height") or 460)
    scale_up = 2
    W, H = width * scale_up, height * scale_up
    bg = opts.get("bg") or (255, 255, 255)
    img = Image.new("RGB", (W, H), bg)
    draw = ImageDraw.Draw(img, "RGBA")

    pad_l, pad_r, pad_t, pad_b = 84 * scale_up, 24 * scale_up, 46 * scale_up, 52 * scale_up
    xs = pattern["two_theta"]
    ys = pattern["intensity"]
    lo, hi = pattern["range"]
    f_num = _font(11 * scale_up)
    f_title = _font(15 * scale_up)
    f_lab = _font(10 * scale_up)

    def sx(v):
        return pad_l + (v - lo) / max(1e-9, (hi - lo)) * (W - pad_l - pad_r)

    def sy(v):
        return H - pad_b - (v / 100.0) * (H - pad_t - pad_b)

    # 网格
    for frac in (0, 0.25, 0.5, 0.75, 1.0):
        y = sy(frac * 100.0)
        draw.line([pad_l, y, W - pad_r, y], fill=(228, 231, 236, 255), width=1)
        draw.text((pad_l - 8 * scale_up, y), "%d" % int(frac * 100), font=f_num,
                  fill=(110, 118, 130), anchor="rm")
    xt = [lo + i * (hi - lo) / 8.0 for i in range(9)]
    for v in xt:
        x = sx(v)
        draw.line([x, H - pad_b, x, H - pad_b + 5 * scale_up], fill=(120, 128, 140), width=1)
        draw.text((x, H - pad_b + 8 * scale_up), "%.0f" % v, font=f_num,
                  fill=(110, 118, 130), anchor="ma")

    # 曲线
    pts = [(sx(x), sy(y)) for x, y in zip(xs, ys)]
    if len(pts) > 1:
        draw.line(pts, fill=(180, 40, 40), width=max(1, 2 * scale_up))

    # 主峰标注（密集区做避让：同一横向位置反复出现时把标签往上抬）
    placed = []
    for ref in pattern.get("labelled", [])[:8]:
        x = sx(ref["two_theta"])
        top = sy(min(100.0, ref["rel"])) if ref["rel"] > 5 else sy(12)
        draw.line([x, H - pad_b, x, top], fill=(200, 90, 90, 120), width=1)
        label = "(%d%d%d)" % (ref["h"], ref["k"], ref["l"])
        ly = top - 4 * scale_up
        bump = 0
        while any(abs(x - px) < 46 * scale_up and abs(ly - py) < 15 * scale_up
                  for px, py in placed) and bump < 4:
            bump += 1
            ly -= 15 * scale_up
        placed.append((x, ly))
        draw.text((x, ly), label, font=f_lab, fill=(120, 60, 60), anchor="mb")

    if title:
        draw.text((pad_l, 14 * scale_up), title, font=f_title, fill=(30, 34, 40))
    note = "Cu Kα %.4f Å · 2θ %.0f–%.0f° · 相对强度（峰位交叉验证用，非 Rietveld 精修）" % (
        pattern["wavelength"], lo, hi)
    draw.text((pad_l, H - 22 * scale_up), note, font=f_lab, fill=(120, 128, 140))

    img = img.resize((width, height), Image.LANCZOS)
    if path is not None:
        os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
        img.save(path)
    return img


# ---------------------------------------------------------------------------
# 配位多面体的几何畸变
# ---------------------------------------------------------------------------
def distortion(model):
    """每个中心原子的配位多面体：键长方差、Baur 畸变指数、体积（CN 3/4 可算）。"""
    atoms = model["atoms"]
    # 邻居坐标必须用"加上周期像位移"的位置：否则跨晶胞的键会指向反方向，
    # 四面体体积算出来能差一倍（实测石英三个 Si 位 2.63 / 2.63 / 3.78 Å³，
    # 而理想值都该是 2.2 左右）。
    m = model["cell_matrix"]

    def shifted(index, shift):
        base = atoms[index]["cart"]
        s = shift or (0, 0, 0)
        return (base[0] + m[0][0] * s[0] + m[1][0] * s[1] + m[2][0] * s[2],
                base[1] + m[0][1] * s[0] + m[1][1] * s[1] + m[2][1] * s[2],
                base[2] + m[0][2] * s[0] + m[1][2] * s[1] + m[2][2] * s[2])

    neighbours = {i: [] for i in range(len(atoms))}
    for bond in model["bonds"]:
        shift = bond.get("shift") or (0, 0, 0)
        reverse = (-shift[0], -shift[1], -shift[2])
        neighbours[bond["i"]].append((bond["j"], bond["d"], shifted(bond["j"], shift)))
        neighbours[bond["j"]].append((bond["i"], bond["d"], shifted(bond["i"], reverse)))

    rows = []
    for index, atom in enumerate(atoms):
        if atom["element"] in ANIONS:
            continue
        shell = neighbours[index]
        if len(shell) < 3:
            continue
        lengths = [item[1] for item in shell]
        n = len(lengths)
        mean = sum(lengths) / n
        sigma2 = sum((v - mean) ** 2 for v in lengths) / n
        baur = 100.0 * sum(abs(v - mean) / mean for v in lengths) / n
        volume = None
        pts = [item[2] for item in shell]
        if n == 4:
            a, b, c, d = pts
            u = [b[i] - a[i] for i in range(3)]
            v = [c[i] - a[i] for i in range(3)]
            w = [d[i] - a[i] for i in range(3)]
            det = (u[0] * (v[1] * w[2] - v[2] * w[1])
                   - u[1] * (v[0] * w[2] - v[2] * w[0])
                   + u[2] * (v[0] * w[1] - v[1] * w[0]))
            volume = abs(det) / 6.0
        elif n == 3:
            a, b, c = pts
            u = [b[i] - a[i] for i in range(3)]
            v = [c[i] - a[i] for i in range(3)]
            cross = [u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2],
                     u[0] * v[1] - u[1] * v[0]]
            volume = math.sqrt(sum(t * t for t in cross)) / 2.0
        rows.append({
            "label": atom.get("label", atom["element"]),
            "element": atom["element"],
            "cn": n,
            "mean": mean,
            "sigma2": sigma2,
            "baur": baur,
            "volume": volume,
        })
    return rows




# ---- 键价和（BVS）：Brown & Altermatt 的 R0 参数，b = 0.37 Å ----
# 只收常见"阳离子–O"的 R0；表里没有的离子对会明确报"未知"，不瞎猜。
BOND_VALENCE_R0 = {
    "Si": 1.624, "Al": 1.651, "Mg": 1.693, "Ca": 1.967, "Na": 1.803,
    "K": 2.132, "Li": 1.466, "Ti": 1.815, "Zr": 2.005, "Fe2": 1.734,
    "Fe3": 1.759, "Mn2": 1.790, "Mn3": 1.760, "Zn": 1.704, "Cu2": 1.679,
    "Ni": 1.654, "Cr3": 1.724, "C": 1.390, "P": 1.617, "S6": 1.624,
    "B": 1.371, "Be": 1.381, "Ba": 2.285, "Sr": 2.118, "Rb": 2.263,
}


def bond_valence_sum(model, b=0.37, r0_table=None):
    """逐原子的键价和 Σ exp((R0−d)/b)，用于判氧化态、查 CIF 合理性。

    返回 {"rows": [...], "summary": {...}, "unknown_pairs": [...], "missing": [...]}。
    表里查不到的阳离子不参与求和，并在 missing 里列出——宁可说"不知道"，
    也不要拿一个错的 R0 算出一个像模像样的数。
    """
    table = dict(BOND_VALENCE_R0 if r0_table is None else r0_table)
    atoms = model["atoms"]
    n = len(atoms)
    per_atom = [0.0] * n
    unknown = set()
    missing = set()

    def _r0(sym):
        """元素符号 → R0；带氧化态后缀的（Fe2/Fe3）先精确匹配，再退回元素。"""
        if sym in table:
            return table[sym]
        for key in table:
            if key.startswith(sym) and key[len(sym):].isdigit():
                return table[key]
        return None

    for bond in model["bonds"]:
        ia, ib = bond["i"], bond["j"]
        ea = atoms[ia]["element"]
        eb = atoms[ib]["element"]
        ca, an = ea, eb
        if ea in ANIONS and eb not in ANIONS:
            ca, an = eb, ea
        elif ea in ANIONS and eb in ANIONS:
            continue
        if an != "O":
            unknown.add((ca, an))
            continue
        r0 = _r0(ca)
        if r0 is None:
            missing.add(ca)
            continue
        s = math.exp((r0 - float(bond["d"])) / b)
        per_atom[ia] += s
        per_atom[ib] += s

    rows = []
    for i, atom in enumerate(atoms):
        if atom["element"] in ANIONS:
            continue
        if per_atom[i] <= 0:
            continue
        rows.append({"index": i, "element": atom["element"], "bvs": per_atom[i]})

    summary = {}
    for row in rows:
        summary.setdefault(row["element"], []).append(row["bvs"])
    for el, vals in summary.items():
        vs = sorted(vals)
        summary[el] = {"n": len(vs), "mean": sum(vs) / len(vs),
                       "min": vs[0], "max": vs[-1]}

    for row in rows:
        near = round(row["bvs"])
        row["oxidation"] = near
        row["deviation"] = row["bvs"] - near
    return {"rows": rows, "summary": summary,
            "unknown_pairs": sorted(unknown), "missing": sorted(missing)}


# ---- 结构数据摘要（用户要求：a/b/c 轴长、α/β/γ 夹角、键长键角、配位、BVS 都要能看）----
SUMMARY_ITEMS = ("cell", "symmetry", "bonds", "angles", "coordination",
                 "bvs", "counts")


def structure_summary(model):
    """把结构里"能报出来的数"整理成字典（供界面/导出按需显示）。

    包含：晶胞 a/b/c/α/β/γ、体积、空间群、原子与键数、键长统计、
    配位数统计、键价和（BVS）统计。缺什么就省略什么，不编。
    """
    out = {}
    cell = model.get("cell")
    if cell:
        out["cell"] = {"a": float(cell[0]), "b": float(cell[1]), "c": float(cell[2]),
                       "alpha": float(cell[3]) if len(cell) > 3 else 90.0,
                       "beta": float(cell[4]) if len(cell) > 4 else 90.0,
                       "gamma": float(cell[5]) if len(cell) > 5 else 90.0,
                       "volume": float(model.get("volume") or 0.0)}
    out["symmetry"] = {"sg": model.get("sg_name") or "",
                       "it": model.get("it_number"),
                       "formula": model.get("formula") or ""}
    atoms = model.get("atoms") or []
    bonds = model.get("bonds") or []
    drawn = [b for b in bonds if not b.get("image")]
    out["counts"] = {"atoms": len(atoms), "bonds": len(drawn),
                     "image_bonds": len(bonds) - len(drawn)}
    if drawn:
        ds = sorted(float(b["d"]) for b in drawn)
        out["bonds"] = {"n": len(ds), "min": ds[0], "max": ds[-1],
                        "mean": sum(ds) / len(ds)}
    try:
        coord = coordination(model)
        # coordination() 返回的是 by_element（不是 summary）——之前写错键名，
        # 配位这一行永远是空的，界面上也不会报错，只是悄悄少一行。
        summary = (coord or {}).get("by_element") or {}
        if summary:
            out["coordination"] = {k: {"min": v["min"], "max": v["max"], "mean": v["mean"]}
                                   for k, v in summary.items()}
    except Exception:      # noqa: BLE001
        pass
    try:
        ba = bond_angles(model)
        if ba.get("by_element"):
            out["angles"] = {k: {"min": v["min"], "max": v["max"], "mean": v["mean"]}
                             for k, v in ba["by_element"].items()}
    except Exception:      # noqa: BLE001
        pass
    try:
        bv = bond_valence_sum(model)
        if bv.get("summary"):
            out["bvs"] = {k: {"mean": v["mean"], "min": v["min"], "max": v["max"]}
                          for k, v in bv["summary"].items()}
    except Exception:      # noqa: BLE001
        pass
    return out


def summary_lines(model, items=None, max_chars=120):
    """把 structure_summary 变成可以直接画的几行文字。

    items 是要显示哪几项（见 SUMMARY_ITEMS），默认全显示。
    多行之间用 "\n" 连接，渲染时按行数决定信息带高度。
    """
    want = tuple(items) if items else SUMMARY_ITEMS
    s = structure_summary(model)
    lines = []
    if "cell" in want and s.get("cell"):
        c = s["cell"]
        lines.append("晶胞  a=%.3f  b=%.3f  c=%.3f Å   α=%.2f  β=%.2f  γ=%.2f°   V=%.2f Å³"
                     % (c["a"], c["b"], c["c"], c["alpha"], c["beta"], c["gamma"],
                        c["volume"]))
    if "symmetry" in want and s.get("symmetry"):
        sym = s["symmetry"]
        bits = []
        if sym.get("sg"):
            bits.append(sym["sg"])
        if sym.get("it"):
            bits.append("IT %s" % sym["it"])
        if sym.get("formula"):
            bits.append(sym["formula"])
        if bits:
            lines.append("对称性  " + "  ·  ".join(bits))
    if "counts" in want and s.get("counts"):
        cnt = s["counts"]
        lines.append("规模  %d 原子  ·  %d 键（晶胞内）  ·  另有 %d 条跨周期像"
                     % (cnt["atoms"], cnt["bonds"], cnt["image_bonds"]))
    if "bonds" in want and s.get("bonds"):
        b = s["bonds"]
        lines.append("键长  %.3f ~ %.3f Å（均值 %.3f，n=%d）"
                     % (b["min"], b["max"], b["mean"], b["n"]))
    if "angles" in want and s.get("angles"):
        parts = []
        for el, v in sorted(s["angles"].items()):
            if el in ANIONS:
                continue
            parts.append("%s %.1f°" % (el, v["mean"]) if abs(v["max"] - v["min"]) < 0.5
                         else "%s %.0f–%.0f°" % (el, v["min"], v["max"]))
        if parts:
            lines.append("键角  " + "  ·  ".join(parts))
    if "coordination" in want and s.get("coordination"):
        parts = []
        for el, v in sorted(s["coordination"].items()):
            if el in ANIONS:
                continue        # 阴离子的"配位数"容易被误读成阳离子配位，这里只列阳离子
            parts.append("%s %g" % (el, v["mean"]) if v["min"] == v["max"]
                         else "%s %g~%g" % (el, v["min"], v["max"]))
        lines.append("配位  " + "  ·  ".join(parts))
    if "bvs" in want and s.get("bvs"):
        parts = []
        for el, v in sorted(s["bvs"].items()):
            parts.append("%s %.2f" % (el, v["mean"]))
        lines.append("键价和  " + "  ·  ".join(parts))
    return [ln if len(ln) <= max_chars else ln[:max_chars - 1] + "…" for ln in lines]


# ---- 显示控制：隐藏元素 / 周期性复制（用户要求）----
def filter_elements(model, hide):
    """去掉指定元素的原子及其键，返回新 model（不改原对象）。"""
    hide = set(hide or [])
    if not hide:
        return model
    keep = [i for i, a in enumerate(model["atoms"]) if a["element"] not in hide]
    if len(keep) == len(model["atoms"]):
        return model
    remap = {old: new for new, old in enumerate(keep)}
    atoms = [model["atoms"][i] for i in keep]
    bonds = []
    for b in model["bonds"]:
        if b["i"] in remap and b["j"] in remap:
            nb = dict(b)
            nb["i"] = remap[b["i"]]
            nb["j"] = remap[b["j"]]
            bonds.append(nb)
    out = dict(model)
    out["atoms"] = atoms
    out["bonds"] = bonds
    return out


def replicate_model(model, rep):
    """把晶胞沿三个方向复制 rep=(na, nb, nc) 次，用来观察单胞在整体晶体里的环境。

    只复制晶胞内的原子与键（跨周期像的键本来就不画）。
    """
    try:
        ra, rb, rc = [max(1, int(v)) for v in (rep or (1, 1, 1))]
    except Exception:      # noqa: BLE001
        return model
    if (ra, rb, rc) == (1, 1, 1):
        return model
    m = model["cell_matrix"]
    atoms = []
    index = {}
    for i in range(ra):
        for j in range(rb):
            for k in range(rc):
                off = tuple(i * m[0][t] + j * m[1][t] + k * m[2][t] for t in range(3))
                for idx, atom in enumerate(model["atoms"]):
                    na = dict(atom)
                    na["cart"] = tuple(atom["cart"][t] + off[t] for t in range(3))
                    index[(i, j, k, idx)] = len(atoms)
                    atoms.append(na)
    bonds = []
    for i in range(ra):
        for j in range(rb):
            for k in range(rc):
                for b in model["bonds"]:
                    if b.get("image"):
                        continue
                    bonds.append({"i": index[(i, j, k, b["i"])],
                                  "j": index[(i, j, k, b["j"])],
                                  "d": b["d"]})
    out = dict(model)
    out["atoms"] = atoms
    out["bonds"] = bonds
    out["repeat"] = (ra, rb, rc)
    return out


def bond_angles(model, min_angle=0.0):
    """中心原子的键角统计（∠X–Y–Z），按中心元素汇总。

    对每个有 ≥2 个邻居的原子，取两两邻居的夹角；返回
    {"by_element": {元素: {n, min, mean, max}}, "per_atom": [...]}。
    """
    atoms = model["atoms"]
    m = model.get("cell_matrix") or ((1, 0, 0), (0, 1, 0), (0, 0, 1))
    nb = {i: [] for i in range(len(atoms))}
    # 跨周期像的键必须带动平移量：只取 base 坐标会把"邻居"算到别的地方去，
    # 于是出现 8.8° 这种四面体不可能的角（实测堇青石就撞上了）。
    for b in model["bonds"]:
        sh = b.get("shift") or (0, 0, 0)
        off = tuple(sh[0] * m[0][k] + sh[1] * m[1][k] + sh[2] * m[2][k] for k in range(3))
        nb[b["i"]].append((b["j"], off))
        off2 = tuple(-off[k] for k in range(3))
        nb[b["j"]].append((b["i"], off2))

    def _vec(p, q):
        return [q[k] - p[k] for k in range(3)]

    def _angle(u, v):
        nu = math.sqrt(sum(c * c for c in u))
        nv = math.sqrt(sum(c * c for c in v))
        if nu < 1e-9 or nv < 1e-9:
            return None
        c = sum(u[k] * v[k] for k in range(3)) / (nu * nv)
        c = max(-1.0, min(1.0, c))
        return math.degrees(math.acos(c))

    per_atom = []
    agg = {}
    for idx, atom in enumerate(atoms):
        nbrs = nb.get(idx) or []
        if len(nbrs) < 2:
            continue
        pos = atom["cart"]

        def _nbr_pos(item):
            j, off = item
            c = atoms[j]["cart"]
            return (c[0] + off[0], c[1] + off[1], c[2] + off[2])

        vals = []
        for a in range(len(nbrs)):
            for b in range(a + 1, len(nbrs)):
                ang = _angle(_vec(pos, _nbr_pos(nbrs[a])),
                             _vec(pos, _nbr_pos(nbrs[b])))
                if ang is not None and ang >= min_angle:
                    vals.append(ang)
        if vals:
            per_atom.append({"index": idx, "element": atom["element"],
                             "n": len(vals), "min": min(vals),
                             "max": max(vals), "mean": sum(vals) / len(vals)})
            agg.setdefault(atom["element"], []).extend(vals)
    by_el = {}
    for el, vals in agg.items():
        by_el[el] = {"n": len(vals), "min": min(vals),
                     "max": max(vals), "mean": sum(vals) / len(vals)}
    return {"by_element": by_el, "per_atom": per_atom}


def slab_001(model, layers=2, vacuum=10.0):
    """按 (001) 切出表面 slab：保留最低的 layers 个原子层，上方加真空层。

    **这是 (001) 近似**：只沿 c 方向切，不重建新的二维单胞；对三斜/单斜晶胞，
    切出来的"层"仍按原晶胞的 fz 分，几何上是原晶胞的一段 + 真空。
    对正交/四方体系（α=β=γ=90°）是准确的；其它晶系给出的是"沿 c 的切段"，
    够用来观察层间环境，但不适合做表面能计算。
    返回新的 model（atoms/bonds 重建，cell 的 c 改为 layers·c + vacuum）。
    """
    atoms = model.get("atoms") or []
    if not atoms:
        raise ValueError("结构里没有原子")
    cell = list(model["cell"])
    try:
        n_layers = max(1, int(layers))
        vac = max(0.0, float(vacuum))
    except Exception:      # noqa: BLE001
        raise ValueError("layers/vacuum 参数不合法")

    # 按 fz 分出"原子层"（四舍五入到 1e-3，避免浮点把同一层拆成两层）
    levels = sorted({round(float(a["fz"]) % 1.0, 3) for a in atoms})
    keep = set(levels[:n_layers])
    new_atoms = []
    for a in atoms:
        if round(float(a["fz"]) % 1.0, 3) in keep:
            na = dict(a)
            na["cart"] = tuple(float(v) for v in a["cart"])
            new_atoms.append(na)
    if not new_atoms:
        raise ValueError("没切出任何原子")

    # 新晶胞：c 方向 = layers·c + 真空；a/b 与角度保持不变（(001) 近似的前提）
    old_c = float(cell[2])
    new_c = old_c * n_layers + vac
    new_cell = [float(cell[0]), float(cell[1]), new_c,
                float(cell[3]), float(cell[4]), float(cell[5])] if len(cell) >= 6 \
        else [float(cell[0]), float(cell[1]), new_c]

    # 重建晶胞矩阵（正交部分按新 c）
    m_old = model.get("cell_matrix")
    if m_old:
        scale_z = new_c / old_c if old_c else 1.0
        new_m = (tuple(m_old[0]), tuple(m_old[1]),
                 tuple(v * scale_z for v in m_old[2]))
    else:
        new_m = ((new_cell[0], 0, 0), (0, new_cell[1], 0), (0, 0, new_c))

    # 键：只保留两端都在 slab 里的（跨切面的键会指向被切掉的原子）
    old_index = {id(a): k for k, a in enumerate(atoms)}
    idx_map = {}
    for k, a in enumerate(atoms):
        if round(float(a["fz"]) % 1.0, 3) in keep:
            idx_map[k] = len([x for x in idx_map])
    bonds = []
    for b in model.get("bonds") or []:
        if b.get("image"):
            continue
        if b["i"] in idx_map and b["j"] in idx_map:
            nb = dict(b)
            nb["i"] = idx_map[b["i"]]
            nb["j"] = idx_map[b["j"]]
            bonds.append(nb)

    out = dict(model)
    out["atoms"] = new_atoms
    out["bonds"] = bonds
    out["cell"] = new_cell
    out["cell_matrix"] = new_m
    try:
        va, vb, vc = new_m
        vol = abs(va[0] * (vb[1] * vc[2] - vb[2] * vc[1])
                  - va[1] * (vb[0] * vc[2] - vb[2] * vc[0])
                  + va[2] * (vb[0] * vc[1] - vb[1] * vc[0]))
        out["volume"] = vol
    except Exception:      # noqa: BLE001
        pass
    # 化学计量要按 slab 重新数：否则报告里还是"整块晶体"的组成，
    # 和图上 28 个原子对不上（实测 CLI 输出里 Al16/Si20 与 4 个 Al 原子并存）。
    chem = {}
    for a in new_atoms:
        chem[a["element"]] = chem.get(a["element"], 0) + 1
    out["chemistry"] = chem
    out["slab"] = {"layers": n_layers, "vacuum": vac, "hkl": (0, 0, 1)}
    return out


# ---- 静电能量（C9）：Ewald 求和，电量默认取 BVS 推出来的整数氧化态 ----
def madelung_energy(model, charges=None, r_cut=10.0, g_cut=2.4):
    """计算晶体的静电（Madelung）能量。

    charges: {元素: 电量}；不给就按键价和推出来的最近整数氧化态自动取。
    返回 {"total_eV","per_atom_eV","madelung","charges","skipped"}。
    madelung 以"最近邻距离 + 单位电荷"为基准，便于和文献值对拍；
    混合价态体系看 total/per_atom 更有意义。
    """
    import ewald as _ew

    atoms = model["atoms"]
    if not atoms:
        raise ValueError("结构里没有原子")

    qmap = dict(charges or {})
    skipped = []
    if True:      # 用户给的 charges 覆盖默认值，但没提到的元素仍走默认推导
        # 阴离子必须先给固定电价，否则"只给阳离子正价"会让净电荷永远不为零
        # （实测堇青石净电荷 +74 e，Ewald 直接没法做）。
        for el, qv in (("O", -2.0), ("S", -2.0), ("Se", -2.0), ("Te", -2.0),
                       ("F", -1.0), ("Cl", -1.0), ("Br", -1.0), ("I", -1.0),
                       ("N", -3.0), ("P", -3.0), ("As", -3.0)):
            if el not in qmap:      # 用户显式给过就不要覆盖
                qmap[el] = qv
        try:
            bv = bond_valence_sum(model)
            for el, s in (bv.get("summary") or {}).items():
                if el not in qmap:
                    qmap[el] = float(round(s["mean"]))
                elif abs(float(charges.get(el, 0.0))) < 1e-9:
                    qmap[el] = float(round(s["mean"]))
            skipped = list(bv.get("missing") or [])
        except Exception:      # noqa: BLE001
            pass

    pts, qs, missing = [], [], set()
    pts_atoms_idx = []
    for _k, a in enumerate(atoms):
        el = a["element"]
        if el in ANIONS and el not in qmap:
            continue                      # 阴离子没给电量就先跳过
        qv = qmap.get(el)
        if qv is None:
            missing.add(el)
            continue
        if abs(qv) < 1e-9:
            continue                      # 中性原子不进求和
        pts.append(tuple(float(v) for v in a["cart"]))
        qs.append(float(qv))
        pts_atoms_idx.append(_k)
    if not pts:
        raise ValueError("没有带非零电量的原子（请显式给 charges）")
    total_q = sum(qs)
    balance = None
    if abs(total_q) > 1e-6:
        # BVS 取整得到的电价不保证电中性（混占位结构尤其明显）。这里按"最常用的做法"
        # 把残差摊到氧上，并把调整量原样报出去——不报就等于偷偷改了电荷。
        n_o = sum(1 for a in atoms if a["element"] == "O")
        if n_o:
            old_o = qmap.get("O")
            new_o = (old_o * n_o - total_q) / float(n_o)
            qmap["O"] = new_o
            qs = [new_o if atoms[idx]["element"] == "O" else qs[k]
                  for k, idx in enumerate(pts_atoms_idx)]
            total_q = sum(qs)
            balance = {"element": "O", "from": old_o, "to": new_o}
        if abs(total_q) > 1e-6:
            _miss = sorted(set(a["element"] for a in atoms) - set(qmap))
            _hint = ("；没有电量的元素：%s" % "、".join(_miss)) if _miss else ""
            raise ValueError("晶胞净电荷不为零（%+.2f e），无法做周期静电求和%s"
                             % (total_q, _hint))

    res = _ew.ewald_energy(pts, qs, model["cell"], r_cut=r_cut, g_cut=g_cut)

    # 最近邻距离（用已有键长，没有键就退回最小两点距离）
    ds = sorted(float(b["d"]) for b in (model.get("bonds") or []) if not b.get("image"))
    r_nn = ds[0] if ds else None
    mad = None
    if r_nn:
        # 定义：E_pair = -M·KE/r0，而 per_atom 是"每离子"，所以这里要乘 2。
        # 第一版漏了这个 2，NaCl 算出 0.8738（正好是 1.7476 的一半）。
        mad = -res["per_atom"] * 2.0 * r_nn / _ew.KE
    out = {"total_eV": res["total"], "per_atom_eV": res["per_atom"],
           "balanced": balance,
           "madelung": mad, "r_nn": r_nn, "charges": qmap,
           "missing": sorted(missing), "n_atoms": len(pts),
           "real_eV": res["real"], "recip_eV": res["recip"],
           "self_eV": res["self"]}
    return out
