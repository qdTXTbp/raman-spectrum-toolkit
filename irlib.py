# -*- coding: utf-8 -*-
"""红外谱的物理换算（v2.12 B11 / E14）：ATR 校正、Kubelka–Munk、单位互换。

纯计算、不依赖 numpy / tkinter —— 和 speclib、xrdlib 一样能脱离界面测试。

单位约定：波数 cm^-1、波长 µm、透过率/反射率用百分数（0–100）、吸光度为无量纲。
"""

import math


# 这些换算的"唯一实现"在 units.py（E14 单位换算集中化），这里只做转发。
# 保留同名函数是为了不破坏已有调用方。
try:
    import units as _units
except Exception:       # noqa: BLE001
    _units = None


def transmittance_to_absorbance(t_percent):
    """%T → 吸光度 A = -lg(T)。"""
    if _units is not None:
        return _units.transmittance_to_absorbance(t_percent)
    out = []
    for t in t_percent:
        v = float(t) / 100.0
        if v <= 0:
            v = 1e-6
        out.append(-math.log10(v))
    return out


def absorbance_to_transmittance(a):
    """吸光度 → %T = 100·10^(-A)。"""
    if _units is not None:
        return _units.absorbance_to_transmittance(a)
    return [100.0 * (10.0 ** (-float(v))) for v in a]


def wavelength_to_wavenumber(um):
    """波长（µm）→ 波数（cm^-1）。"""
    if float(um) <= 0:
        raise ValueError("波长必须为正")
    if _units is not None:
        return _units.wavelength_nm_to_wavenumber(float(um) * 1000.0)
    return 10000.0 / float(um)


def wavenumber_to_wavelength(nu):
    """波数（cm^-1）→ 波长（µm）。"""
    if float(nu) <= 0:
        raise ValueError("波数必须为正")
    if _units is not None:
        return _units.wavenumber_to_wavelength_nm(float(nu)) / 1000.0
    return 10000.0 / float(nu)


def kubelka_munk(r_percent):
    """漫反射 → Kubelka–Munk 函数 F(R) = (1-R)²/(2R)。R 用百分数。"""
    out = []
    for r in r_percent:
        v = float(r) / 100.0
        if v <= 0:
            v = 1e-6
        elif v >= 1:
            v = 1.0 - 1e-9
        out.append((1.0 - v) ** 2 / (2.0 * v))
    return out


def kubelka_munk_inverse(f):
    """F(R) → 反射率（百分数）：R = 1 + F - sqrt(F² + 2F)。"""
    out = []
    for v in f:
        fv = max(0.0, float(v))
        r = 1.0 + fv - math.sqrt(fv * fv + 2.0 * fv)
        out.append(100.0 * (r if 0.0 < r < 1.0 else max(1e-6, min(1.0 - 1e-9, r))))
    return out


def atr_penetration_depth(nu_cm1, n_sample=1.5, n_crystal=2.4, angle_deg=45.0):
    """ATR 穿透深度（µm）。

    d_p = λ / (2π · sqrt(n1²sin²θ − n2²))，λ = 10⁴/ν（µm）。
    默认值：ZnSe 晶体 n=2.4、45°，有机样品 n≈1.5（常见中红外配置）。
    """
    nu = float(nu_cm1)
    if nu <= 0:
        raise ValueError("波数必须为正")
    lam = 1e4 / nu
    th = math.radians(float(angle_deg))
    s = (n_crystal * math.sin(th)) ** 2 - n_sample ** 2
    if s <= 0:
        raise ValueError("这个角度/折射率下没有全反射，无法做 ATR")
    return lam / (2.0 * math.pi * math.sqrt(s))


def atr_correct(nu, y, n_sample=1.5, n_crystal=2.4, angle_deg=45.0,
                reference="max"):
    """ATR 校正：按"穿透深度随波长变"把吸光度拉平。

    ATR 谱里同一个吸收带在高波数处看起来更弱（穿透深、有效光程短），
    所以要按 d_p(ν_ref)/d_p(ν) = ν/ν_ref 把吸光度放大。
    reference="max" 用最强点做基准（保持相对强度可比），也可以给具体数值。
    返回 (校正后的数组, 基准波数)。
    """
    xs = [float(v) for v in nu]
    ys = [float(v) for v in y]
    if len(xs) != len(ys) or not xs:
        raise ValueError("数据为空或长度不一致")
    if reference == "max":
        ref = max(xs)
    else:
        ref = float(reference)
    if ref <= 0:
        raise ValueError("基准波数必须为正")
    d_ref = atr_penetration_depth(ref, n_sample, n_crystal, angle_deg)
    out = []
    for i in range(len(xs)):
        d = atr_penetration_depth(xs[i], n_sample, n_crystal, angle_deg)
        out.append(ys[i] * d_ref / d)
    return out, ref
