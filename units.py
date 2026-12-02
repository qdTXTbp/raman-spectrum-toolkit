# -*- coding: utf-8 -*-
"""单位换算集中化（E14）：光谱/衍射里会用到的那一小撮换算，只在这里定义一次。

为什么单独一个模块：以前 `1e7/λ`、`-lg(T)`、`8065.5` 这类常数散落在各处，
改一个地方就漏一个，而且没人能对拍。集中之后所有换算都走同一条路径，
并有往返测试与已知常数对拍（500 nm = 20000 cm⁻¹、1 eV = 1239.84 nm …）。

约定：全部用国际单位制的基本量做中转（数值 → float，单位 → 字符串）。
"""

import math

# 物理常数（CODATA 2018 / 常用换算）
CM_PER_EV = 8065.544        # 1 eV = 8065.544 cm⁻¹
CM_PER_THZ = 33.35641       # 1 THz = 33.35641 cm⁻¹
CM_PER_KJMOL = 83.59346     # 1 kJ/mol = 83.59346 cm⁻¹
NM_PER_EV = 1239.841984     # E(eV) × λ(nm) = 1239.84 eV·nm


def _to_cm(value, unit):
    """把"能量型/波数型"的量统一换算到 cm⁻¹。"""
    u = str(unit).strip().lower().replace("−", "-")
    v = float(value)
    if u in ("cm-1", "cm^-1", "cm−1", "1/cm", "wavenumber"):
        return v
    if u in ("ev", "electronvolt"):
        return v * CM_PER_EV
    if u in ("thz",):
        return v * CM_PER_THZ
    if u in ("kj/mol", "kjmol", "kj mol-1"):
        return v * CM_PER_KJMOL
    if u in ("mev",):
        return v * CM_PER_EV * 1e-3
    raise ValueError("不认识的单位：%s" % unit)


def _from_cm(value_cm, unit):
    u = str(unit).strip().lower().replace("−", "-")
    if u in ("cm-1", "cm^-1", "cm−1", "1/cm", "wavenumber"):
        return value_cm
    if u in ("ev", "electronvolt"):
        return value_cm / CM_PER_EV
    if u in ("thz",):
        return value_cm / CM_PER_THZ
    if u in ("kj/mol", "kjmol", "kj mol-1"):
        return value_cm / CM_PER_KJMOL
    if u in ("mev",):
        return value_cm / (CM_PER_EV * 1e-3)
    raise ValueError("不认识的单位：%s" % unit)


def convert_energy(value, from_unit, to_unit):
    """能量/波数类换算：cm⁻¹ ↔ eV ↔ THz ↔ kJ·mol⁻¹ ↔ meV。"""
    return _from_cm(_to_cm(value, from_unit), to_unit)


def wavenumber_to_wavelength_nm(cm1):
    """波数（cm⁻¹）→ 波长（nm）：λ = 1e7/ν。"""
    nu = float(cm1)
    if nu <= 0:
        raise ValueError("波数必须为正")
    return 1e7 / nu


def wavelength_nm_to_wavenumber(nm):
    """波长（nm）→ 波数（cm⁻¹）。"""
    lam = float(nm)
    if lam <= 0:
        raise ValueError("波长必须为正")
    return 1e7 / lam


def energy_to_wavelength_nm(value, unit="ev"):
    """能量 → 波长：λ(nm) = 1239.84 / E(eV)。"""
    ev = convert_energy(value, unit, "ev")
    if ev <= 0:
        raise ValueError("能量必须为正")
    return NM_PER_EV / ev


def length_convert(value, from_unit, to_unit):
    """长度换算：m / mm / um / nm / ang. """
    tbl = {"m": 1.0, "mm": 1e-3, "um": 1e-6, "µm": 1e-6, "nm": 1e-9,
           "a": 1e-10, "å": 1e-10, "ang": 1e-10, "angstrom": 1e-10}
    a = str(from_unit).strip().lower()
    b = str(to_unit).strip().lower()
    if a not in tbl or b not in tbl:
        raise ValueError("不认识的长度单位：%s → %s" % (from_unit, to_unit))
    return float(value) * tbl[a] / tbl[b]


def transmittance_to_absorbance(t_percent):
    """%T → 吸光度 A = −lg(T)。T≤0 时取下限，避免 log(0)。"""
    out = []
    for t in t_percent:
        v = float(t) / 100.0
        if v <= 0:
            v = 1e-6
        out.append(-math.log10(v))
    return out


def absorbance_to_transmittance(a):
    """吸光度 → %T = 100·10^(−A)。"""
    return [100.0 * (10.0 ** (-float(v))) for v in a]


def kk_atan2(imag, real):
    """Kramers–Kronig 常用相位角（度），集中在这里避免各写一份。"""
    return math.degrees(math.atan2(float(imag), float(real)))
