# -*- coding: utf-8 -*-
"""周期体系静电能量（C9）：Ewald 求和算 Madelung 常数与每原子静电能。

纯计算，不依赖 numpy —— 与 speclib / xrdlib / irlib 同一套路子，能脱离界面测试。

单位：长度 Å、电量取基本电荷 e、能量 eV。
库仑常数 e²/(4πε₀) = 14.3996455 eV·Å。
"""

import math

KE = 14.3996455          # eV·Å


def _cart_to_frac(cell, cart):
    """分数坐标：用 3×3 逆矩阵解，支持三斜。"""
    a, b, c, al, be, ga = cell
    al, be, ga = math.radians(al), math.radians(be), math.radians(ga)
    ca, cb, cg = math.cos(al), math.cos(be), math.cos(ga)
    sg = math.sin(ga)
    vol = a * b * c * math.sqrt(max(0.0, 1.0 - ca * ca - cb * cb - cg * cg + 2 * ca * cb * cg))
    # 显式逆矩阵（与常见约定一致：a 沿 x，b 在 xy 面内）
    ax, ay, az = a, 0.0, 0.0
    bx, by, bz = b * cg, b * sg, 0.0
    cx, cy, cz = c * cb, c * (ca - cb * cg) / sg, vol / (a * b * sg)
    det = ax * (by * cz - bz * cy) - ay * (bx * cz - bz * cx) + az * (bx * cy - by * cx)
    if abs(det) < 1e-12:
        raise ValueError("晶胞体积为 0")
    inv = [(det, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)]
    m = [[by * cz - bz * cy, -(ay * cz - az * cy), ay * bz - az * by],
         [-(bx * cz - bz * cx), ax * cz - az * cx, -(ax * bz - az * bx)],
         [bx * cy - by * cx, -(ax * cy - ay * cx), ax * by - ay * bx]]
    x, y, z = cart
    return ((m[0][0] * x + m[0][1] * y + m[0][2] * z) / det,
            (m[1][0] * x + m[1][1] * y + m[1][2] * z) / det,
            (m[2][0] * x + m[2][1] * y + m[2][2] * z) / det)


def _cell_vectors(cell):
    a, b, c, al, be, ga = cell
    al, be, ga = math.radians(al), math.radians(be), math.radians(ga)
    ca, cb, cg = math.cos(al), math.cos(be), math.cos(ga)
    sg = math.sin(ga)
    vol = a * b * c * math.sqrt(max(0.0, 1.0 - ca * ca - cb * cb - cg * cg + 2 * ca * cb * cg))
    va = (a, 0.0, 0.0)
    vb = (b * cg, b * sg, 0.0)
    vc = (c * cb, c * (ca - cb * cg) / sg, vol / (a * b * sg))
    return va, vb, vc, vol


def ewald_energy(points, charges, cell, alpha=None, r_cut=12.0, g_cut=2.6):
    """Ewald 求和一个晶胞内的静电能量（eV）。

    points: [(x, y, z), ...] 直角坐标（Å）；charges: 对应电量（e）。
    alpha 缺省按 3.5/L 取（L 为平均边长），r_cut / g_cut 控制实空间与倒空间截断。
    返回 {"total": eV, "per_atom": eV, "real": , "recip": , "self": }。
    """
    n = len(points)
    if n == 0:
        raise ValueError("没有原子")
    if len(charges) != n:
        raise ValueError("点数与电荷数不一致")
    va, vb, vc, vol = _cell_vectors(cell)
    if vol <= 0:
        raise ValueError("晶胞体积必须为正")
    L = (cell[0] + cell[1] + cell[2]) / 3.0
    if alpha is None:
        alpha = 3.5 / L

    # ---- 实空间：i≠j 加全部镜像 ----
    real = 0.0
    n_max = int(math.ceil(r_cut / max(1e-9, min(cell[0], cell[1], cell[2])))) + 1
    for i in range(n):
        xi, yi, zi = points[i]
        qi = charges[i]
        for j in range(n):
            xj, yj, zj = points[j]
            qj = charges[j]
            for ia in range(-n_max, n_max + 1):
                for ib in range(-n_max, n_max + 1):
                    for ic in range(-n_max, n_max + 1):
                        if i == j and ia == 0 and ib == 0 and ic == 0:
                            continue
                        dx = xj - xi + ia * va[0] + ib * vb[0] + ic * vc[0]
                        dy = yj - yi + ia * va[1] + ib * vb[1] + ic * vc[1]
                        dz = zj - zi + ia * va[2] + ib * vb[2] + ic * vc[2]
                        r2 = dx * dx + dy * dy + dz * dz
                        if r2 > r_cut * r_cut or r2 < 1e-12:
                            continue
                        r = math.sqrt(r2)
                        real += qi * qj * math.erfc(alpha * r) / r
    real *= 0.5 * KE

    # ---- 倒空间 ----
    # 倒格子：直接由正格子的列向量取逆的转置（这里用显式公式，避免引入矩阵库）
    det = (va[0] * (vb[1] * vc[2] - vb[2] * vc[1])
           - va[1] * (vb[0] * vc[2] - vb[2] * vc[0])
           + va[2] * (vb[0] * vc[1] - vb[1] * vc[0]))
    b1 = ((vb[1] * vc[2] - vb[2] * vc[1]) / det * 2 * math.pi,
          (vb[2] * vc[0] - vb[0] * vc[2]) / det * 2 * math.pi,
          (vb[0] * vc[1] - vb[1] * vc[0]) / det * 2 * math.pi)
    b2 = ((vc[1] * va[2] - vc[2] * va[1]) / det * 2 * math.pi,
          (vc[2] * va[0] - vc[0] * va[2]) / det * 2 * math.pi,
          (vc[0] * va[1] - vc[1] * va[0]) / det * 2 * math.pi)
    b3 = ((va[1] * vb[2] - va[2] * vb[1]) / det * 2 * math.pi,
          (va[2] * vb[0] - va[0] * vb[2]) / det * 2 * math.pi,
          (va[0] * vb[1] - va[1] * vb[0]) / det * 2 * math.pi)

    g_max = int(math.ceil(g_cut * max(cell) / (2 * math.pi))) + 1
    recip = 0.0
    for ia in range(-g_max, g_max + 1):
        for ib in range(-g_max, g_max + 1):
            for ic in range(-g_max, g_max + 1):
                if ia == 0 and ib == 0 and ic == 0:
                    continue
                gx = ia * b1[0] + ib * b2[0] + ic * b3[0]
                gy = ia * b1[1] + ib * b2[1] + ic * b3[1]
                gz = ia * b1[2] + ib * b2[2] + ic * b3[2]
                g2 = gx * gx + gy * gy + gz * gz
                if g2 > (2.0 * g_cut) ** 2 or g2 < 1e-12:
                    continue
                re_s = 0.0
                im_s = 0.0
                for k in range(n):
                    phase = gx * points[k][0] + gy * points[k][1] + gz * points[k][2]
                    re_s += charges[k] * math.cos(phase)
                    im_s += charges[k] * math.sin(phase)
                recip += math.exp(-g2 / (4.0 * alpha * alpha)) / g2 * (re_s * re_s + im_s * im_s)
    recip *= (2.0 * math.pi / vol) * KE

    self_term = -alpha / math.sqrt(math.pi) * sum(q * q for q in charges) * KE
    total = real + recip + self_term
    return {"total": total, "per_atom": total / n, "real": real,
            "recip": recip, "self": self_term, "alpha": alpha, "volume": vol}
