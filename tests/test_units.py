# -*- coding: utf-8 -*-
"""E14 单位换算：往返自洽 + 已知常数对拍。

判据都是"能算回来的数"：500 nm 必须等于 20000 cm⁻¹，1 eV 必须等于 1239.84 nm。
"""
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import units as U   # noqa: E402

ok = [0, 0]


def check(label, cond, extra=""):
    if cond:
        ok[0] += 1
        print("  [OK] %s %s" % (label, extra))
    else:
        ok[1] += 1
        print("  [FAIL] %s %s" % (label, extra))


print("=== 波数 ↔ 波长 ===")
check("500 nm = 20000 cm⁻¹", abs(U.wavelength_nm_to_wavenumber(500) - 20000) < 1e-6)
check("1000 cm⁻¹ = 10000 nm", abs(U.wavenumber_to_wavelength_nm(1000) - 10000) < 1e-6)
_lam = 532.0
check("532 nm 往返", abs(U.wavenumber_to_wavelength_nm(
    U.wavelength_nm_to_wavenumber(_lam)) - _lam) < 1e-9)
_bad = False
try:
    U.wavelength_nm_to_wavenumber(0)
except ValueError:
    _bad = True
check("波长 0 报错", _bad)

print("=== 能量换算 ===")
check("1 eV = 8065.544 cm⁻¹", abs(U.convert_energy(1, "ev", "cm-1") - 8065.544) < 1e-3)
check("1 eV = 1239.84 nm", abs(U.energy_to_wavelength_nm(1, "ev") - 1239.841984) < 1e-6)
check("1 THz = 33.356 cm⁻¹", abs(U.convert_energy(1, "thz", "cm-1") - 33.35641) < 1e-5)
check("1 kJ/mol = 83.593 cm⁻¹", abs(U.convert_energy(1, "kj/mol", "cm-1") - 83.59346) < 1e-5)
check("1000 meV = 1 eV", abs(U.convert_energy(1000, "mev", "ev") - 1.0) < 1e-12)

_rt = [0.1, 1.0, 2.5, 10.0]
_ok_rt = True
for _v in _rt:
    for _a, _b in (("ev", "cm-1"), ("thz", "kj/mol"), ("mev", "ev")):
        _back = U.convert_energy(U.convert_energy(_v, _a, _b), _b, _a)
        if abs(_back - _v) > 1e-9:
            _ok_rt = False
check("三种单位对之间往返误差 < 1e-9", _ok_rt)

print("=== 长度换算 ===")
check("1 Å = 0.1 nm", abs(U.length_convert(1, "ang", "nm") - 0.1) < 1e-12)
check("1 µm = 1000 nm", abs(U.length_convert(1, "um", "nm") - 1000) < 1e-9)
check("2.5 nm 往返", abs(U.length_convert(U.length_convert(2.5, "nm", "m"), "m", "nm") - 2.5) < 1e-12)

print("=== 透过率 / 吸光度 ===")
T = [100.0, 50.0, 10.0, 1.0]
A = U.transmittance_to_absorbance(T)
check("100% → 0", abs(A[0]) < 1e-12)
check("10% → 1.0", abs(A[2] - 1.0) < 1e-9)
T2 = U.absorbance_to_transmittance(A)
check("往返误差 < 1e-9", max(abs(T2[i] - T[i]) for i in range(len(T))) < 1e-9)

print("=== 与 irlib 一致（避免两套实现漂移）===")
import irlib as IR   # noqa: E402
check("两边的 T→A 结果相同",
      max(abs(U.transmittance_to_absorbance(T)[i] -
              IR.transmittance_to_absorbance(T)[i]) for i in range(len(T))) < 1e-12)
check("两边波长换算一致",
      abs(U.wavelength_nm_to_wavenumber(532) - IR.wavelength_to_wavenumber(0.532)) < 1e-9)

print("\n单位换算自测：通过 %d 项，失败 %d 项" % (ok[0], ok[1]))
sys.exit(1 if ok[1] else 0)