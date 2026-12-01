# -*- coding: utf-8 -*-
"""生成 structure_data.py：空间群操作表 + 元素表。

为什么要有这个脚本（而不是手抄）：
  空间群操作有 230 个群、上万条对称操作，手抄必错。这里用 spglib（BSD-3）
  从国际晶体学表的 Hall 设置导出，脚本入库保证可复现。

用法（开发期，运行时不需要 spglib）：
    pip install spglib
    python assets/make_structure_data.py
"""
import os
import sys

import spglib

OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                   "structure_data.py")

# 共价半径（Å）。矿物学常用元素取 Cordero 2008 的通行值，其余给 1.40 的通用值。
RADII = {
    "H": 0.31, "D": 0.31, "Li": 1.28, "Be": 0.96, "B": 0.84, "C": 0.76, "N": 0.71,
    "O": 0.66, "F": 0.57, "Na": 1.66, "Mg": 1.41, "Al": 1.21, "Si": 1.11, "P": 1.07,
    "S": 1.05, "Cl": 1.02, "K": 2.03, "Ca": 1.76, "Sc": 1.70, "Ti": 1.60, "V": 1.53,
    "Cr": 1.39, "Mn": 1.39, "Fe": 1.32, "Co": 1.26, "Ni": 1.24, "Cu": 1.32,
    "Zn": 1.22, "Ga": 1.22, "Ge": 1.20, "As": 1.19, "Se": 1.20, "Br": 1.20,
    "Rb": 2.20, "Sr": 1.95, "Y": 1.90, "Zr": 1.75, "Nb": 1.64, "Mo": 1.54,
    "Ag": 1.45, "Cd": 1.44, "In": 1.42, "Sn": 1.39, "Sb": 1.39, "Te": 1.38,
    "I": 1.39, "Cs": 2.44, "Ba": 2.15, "La": 2.07, "Ce": 2.04, "Nd": 2.01,
    "Sm": 1.98, "Eu": 1.98, "Gd": 1.96, "Tb": 1.94, "Dy": 1.92, "Ho": 1.92,
    "Er": 1.89, "Tm": 1.90, "Yb": 1.87, "Lu": 1.87, "Hf": 1.75, "Ta": 1.70,
    "W": 1.62, "Re": 1.51, "Os": 1.44, "Ir": 1.41, "Pt": 1.36, "Au": 1.36,
    "Hg": 1.32, "Tl": 1.45, "Pb": 1.46, "Bi": 1.48, "Th": 2.06, "U": 1.96,
}

# 元素中文名（只收常见元素，缺的回落成符号本身）
NAMES_ZH = {
    "H": "氢", "Li": "锂", "Be": "铍", "B": "硼", "C": "碳", "N": "氮", "O": "氧",
    "F": "氟", "Na": "钠", "Mg": "镁", "Al": "铝", "Si": "硅", "P": "磷", "S": "硫",
    "Cl": "氯", "K": "钾", "Ca": "钙", "Sc": "钪", "Ti": "钛", "V": "钒", "Cr": "铬",
    "Mn": "锰", "Fe": "铁", "Co": "钴", "Ni": "镍", "Cu": "铜", "Zn": "锌",
    "Ga": "镓", "Ge": "锗", "As": "砷", "Se": "硒", "Br": "溴", "Rb": "铷",
    "Sr": "锶", "Y": "钇", "Zr": "锆", "Nb": "铌", "Mo": "钼", "Ag": "银",
    "Cd": "镉", "In": "铟", "Sn": "锡", "Sb": "锑", "Te": "碲", "I": "碘",
    "Cs": "铯", "Ba": "钡", "La": "镧", "Ce": "铈", "Nd": "钕", "Sm": "钐",
    "Eu": "铕", "Gd": "钆", "Hf": "铪", "Ta": "钽", "W": "钨", "Pt": "铂",
    "Au": "金", "Hg": "汞", "Pb": "铅", "Bi": "铋", "U": "铀",
}

# 显示色（参考 CPK 习惯配色，按元素族做了微调）
COLORS = {
    "H": (0xF0, 0xF0, 0xF0), "Li": (0xCC, 0x80, 0xFF), "Be": (0xC2, 0xFF, 0x00),
    "B": (0xFF, 0xB5, 0xB5), "C": (0x50, 0x50, 0x50), "N": (0x30, 0x50, 0xF8),
    "O": (0xFF, 0x1B, 0x1B), "F": (0x90, 0xE0, 0x50), "Na": (0xAB, 0x5C, 0xF2),
    "Mg": (0x8A, 0xFF, 0x00), "Al": (0xBF, 0xA6, 0xA6), "Si": (0xF0, 0xC8, 0xA0),
    "P": (0xFF, 0x80, 0x00), "S": (0xFF, 0xFF, 0x30), "Cl": (0x1F, 0xF0, 0x1F),
    "K": (0x8F, 0x40, 0xD4), "Ca": (0x3D, 0xFF, 0x00), "Ti": (0xBF, 0xC2, 0xC7),
    "Mn": (0x9A, 0x4F, 0xB4), "Fe": (0xE0, 0x66, 0x33), "Co": (0xF0, 0x90, 0xA0),
    "Ni": (0x50, 0xD0, 0x50), "Cu": (0xC8, 0x80, 0x33), "Zn": (0x7D, 0x80, 0xB0),
    "Zr": (0x94, 0xE0, 0xE0), "Ba": (0x00, 0xC9, 0x00), "Pb": (0x57, 0x59, 0x94),
}


def encode_group(rots, trans):
    """把一组操作压成短串：9 个旋转位（0/1/2 = 0/+1/-1）+ '|' + 3 个 1/12 单位平移。"""
    digits = {0: "0", 1: "1", -1: "2"}
    hexd = "0123456789abcdef"
    parts = []
    for rot, t in zip(rots, trans):
        body = "".join(digits[int(round(v))] for row in rot for v in row)
        frac = []
        for v in t:
            n = int(round(float(v) * 12.0))
            if abs(float(v) * 12.0 - n) > 1e-6:
                raise SystemExit("平移不是 1/12 的整数倍：%r" % (t,))
            frac.append(hexd[n % 12])
        parts.append(body + "|" + "".join(frac))
    return ";".join(parts)


def sample_f0(symbols, q_max=1.4, step=0.02):
    """把 f0(sinθ/λ) 采样成表（生成期用 periodictable，运行时不依赖它）。

    为什么采样而不是抄 Cromer–Mann 系数：periodictable 给的是能量表 + f0 函数，
    不是 CM 九参数；采样后线性插值在 0–1.4 Å⁻¹ 上的偏差 <0.01 电子，
    对"峰位交叉验证"用途远远够用，而且不引入拟合误差。
    """
    try:
        import periodictable as pt
    except Exception:
        print("· 跳过散射因子表（没装 periodictable：pip install periodictable）")
        return {}, {}
    grid = []
    q = 0.0
    while q <= q_max + 1e-9:
        grid.append(round(q, 4))
        q += step
    table = {}
    for sym in sorted(symbols):
        try:
            element = getattr(pt, sym, None)
            if element is None:
                continue
            vals = [round(float(element.xray.f0(qv)), 3) for qv in grid]
            table[sym] = vals
        except Exception:
            continue
    return {"q0": 0.0, "dq": step, "grid": grid}, table


def main():
    # 有些空间群有多个合法设置（典型的"原点选择 1 / 2"，如 I41/amd）。
    # 选错原点时，同一 Wyckoff 位置会展开成两倍原子、键长也乱——实测 I41/amd
    # 用 choice 1 得 8 个 Zr（应为 4）。所以每组都留一份备选，解析时按"有没有重叠原子"挑。
    by_number = {}
    for hall in range(1, 531):
        info = spglib.get_spacegroup_type(hall)
        if not info:
            continue
        number = int(info.number)
        data = spglib.get_symmetry_from_database(hall)
        packed = encode_group(data["rotations"], data["translations"])
        by_number.setdefault(number, []).append((str(info.choice or ""), hall, packed))

    groups, alts = {}, {}
    for number, entries in by_number.items():
        # 首选：choice 2（双原点群的晶体学常用设置）→ choice b/a → 第一个
        entries.sort(key=lambda e: ({"2": 0, "b": 1, "a": 2}.get(e[0], 3), e[1]))
        seen = []
        for choice, hall, packed in entries:
            if packed not in seen:
                seen.append(packed)
        groups[number] = seen[0]
        if len(seen) > 1:
            alts[number] = seen[1]
    if len(groups) != 230:
        raise SystemExit("空间群数量不对：%d" % len(groups))

    lines = [
        "# -*- coding: utf-8 -*-",
        '"""晶体学静态数据（自动生成，勿手改）。',
        "",
        "生成脚本：assets/make_structure_data.py",
        "空间群操作来源：spglib %s 的 Hall 设置（BSD-3）——与国际晶体学表同源；" % spglib.__version__,
        "元素半径：Cordero 2008 公开值；配色参考 CPK 习惯。",
        '"""',
        "",
        "SPGLIB_VERSION = %r" % spglib.__version__,
        "",
        "# IT 号 -> 操作串。操作格式：9 位旋转(0/1/2=0/+1/-1) + '|' + 3 位 1/12 单位平移(十六进制)",
        "SYMOPS = {",
    ]
    for number in range(1, 231):
        lines.append("    %d: %r," % (number, groups[number]))
    lines.append("}")
    lines.append("")
    lines.append("# 备选设置（同一空间群的另一种合法原点/轴选择），只有多设置的空间群才有")
    lines.append("SYMOPS_ALT = {")
    for number in sorted(alts):
        lines.append("    %d: %r," % (number, alts[number]))
    lines.append("}")
    lines.append("")
    lines.append("RADII = {")
    for sym, val in sorted(RADII.items()):
        lines.append("    %r: %.2f," % (sym, val))
    lines.append("}")
    lines.append("")
    lines.append("NAMES_ZH = {")
    for sym, val in sorted(NAMES_ZH.items()):
        lines.append("    %r: %r," % (sym, val))
    lines.append("}")
    lines.append("")
    lines.append("COLORS = {")
    for sym, val in sorted(COLORS.items()):
        lines.append("    %r: (%d, %d, %d)," % (sym, val[0], val[1], val[2]))
    lines.append("}")

    meta, scatter = sample_f0(RADII.keys())
    if scatter:
        lines.append("")
        lines.append("# 原子散射因子 f0(sinθ/λ)，等间隔采样（q0 + dq*i）。")
        lines.append("# 生成期用 periodictable 取值；运行时线性插值，不依赖 periodictable。")
        lines.append("SCATTER_Q0 = %r" % meta["q0"])
        lines.append("SCATTER_DQ = %r" % meta["dq"])
        lines.append("SCATTER = {")
        for sym, vals in scatter.items():
            lines.append("    %r: %r," % (sym, vals))
        lines.append("}")
    lines.append("")
    with open(OUT, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join(lines))
    print("wrote %s (%.1f KB), groups=%d" % (OUT, os.path.getsize(OUT) / 1024.0, len(groups)))


if __name__ == "__main__":
    sys.exit(main())
