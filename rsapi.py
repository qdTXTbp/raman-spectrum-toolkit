# -*- coding: utf-8 -*-
"""公开的 Python API（G5）：不碰界面，直接 import 就能跑完整条链。

```python
import rsapi
sp = rsapi.load("样品.csv")            # 读任意受支持的光谱文件
sp = rsapi.baseline(sp, method="asls") # 去基线
pk = rsapi.find_peaks(sp, min_height=0.05)
fit = rsapi.fit_peaks(sp, pk)          # 多峰拟合
rsapi.save_csv(sp, "out.csv")
```

设计原则：所有函数只吃/吐 Spectrum，不返回 UI 对象、不弹窗、不依赖 tkinter。
底层复用已有模块（speclib / xrdlib / units），不重新实现算法。
"""

import os

__all__ = [
    "Spectrum", "load", "save_csv", "baseline", "find_peaks", "fit_peaks",
    "crystallinity", "convert", "despine", "align", "normalize", "clean",
]


class Spectrum(object):
    """一条谱：x / y 两个等长序列 + 标签 + 元数据。"""

    __slots__ = ("x", "y", "xlabel", "ylabel", "name", "meta")

    def __init__(self, x, y, xlabel="Raman shift (cm-1)", ylabel="Intensity",
                 name="", meta=None):
        self.x = [float(v) for v in x]
        self.y = [float(v) for v in y]
        if len(self.x) != len(self.y):
            raise ValueError("x 与 y 长度不一致（%d vs %d）" % (len(self.x), len(self.y)))
        if len(self.x) < 2:
            raise ValueError("至少需要 2 个数据点")
        self.xlabel = xlabel
        self.ylabel = ylabel
        self.name = name
        self.meta = dict(meta or {})

    def __len__(self):
        return len(self.x)

    def __repr__(self):
        return "<Spectrum %s %d 点 %s>" % (self.name or "-", len(self.x), self.xlabel)

    def copy(self):
        return Spectrum(self.x, self.y, self.xlabel, self.ylabel, self.name, self.meta)


def load(path, index=0):
    """读一个光谱文件，取第 index 条曲线（默认第一条）。"""
    import jws2csv as _J
    xlabel, series = _J.read_any_series(str(path))
    if not series:
        raise ValueError("文件里没有可用的曲线：%s" % path)
    if index >= len(series):
        raise IndexError("只有 %d 条曲线，取不到第 %d 条" % (len(series), index))
    label, xs, ys = series[index]
    return Spectrum(xs, ys, xlabel=xlabel, name=label or os.path.basename(str(path)),
                    meta={"path": str(path), "index": index, "series": len(series)})


def save_csv(sp, path):
    """把一条谱写成两列 CSV（表头用 xlabel / ylabel）。"""
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write("%s,%s\n" % (sp.xlabel, sp.ylabel))
        for x, y in zip(sp.x, sp.y):
            fh.write("%r,%r\n" % (x, y))
    return path


def baseline(sp, method="asls", lam=1e6, p=0.01, snip_n=None):
    """去基线，返回扣过基线的新 Spectrum（原对象不变）。"""
    import speclib as _S
    m = str(method).lower()
    if m in ("asls", "airpls", "als"):
        # asls_baseline 只吃 y（内部按点序号做差分），别把 x 也塞进去
        base = _S.asls_baseline(sp.y, lam=lam, p=p)
    elif m == "snip":
        import xrdlib as _X
        base = _X.snip_background(sp.y, n=snip_n)
    elif m in ("none", "off", ""):
        return sp.copy()
    else:
        raise ValueError("不认识的基线方法：%s" % method)
    out = sp.copy()
    out.y = [sp.y[i] - base[i] for i in range(len(sp.y))]
    out.meta = dict(sp.meta)
    out.meta["baseline"] = m
    return out


def find_peaks(sp, min_height=None, min_distance_pts=3):
    """找峰，返回 [{"index","x","height"}, ...]（按高度降序）。

    min_height 缺省取 (max-min) 的 5%——绝对阈值在不同量纲下没法通用。
    """
    y = sp.y
    lo, hi = min(y), max(y)
    span = (hi - lo) or 1.0
    thr = (lo + 0.05 * span) if min_height is None else float(min_height)
    peaks = []
    for i in range(1, len(y) - 1):
        if y[i] <= y[i - 1] or y[i] < y[i + 1]:
            continue
        if y[i] < thr:
            continue
        if peaks and i - peaks[-1]["index"] < min_distance_pts:
            if y[i] > peaks[-1]["height"]:
                peaks[-1] = {"index": i, "x": sp.x[i], "height": y[i]}
            continue
        peaks.append({"index": i, "x": sp.x[i], "height": y[i]})
    peaks.sort(key=lambda d: -d["height"])
    return peaks


def fit_peaks(sp, peaks=None, n=6, background="const", restarts=12):
    """多峰拟合。peaks 给的是初始位置（取前 n 个最高的）。"""
    import speclib as _S
    if peaks is None:
        peaks = find_peaks(sp)[:n]
    if not peaks:
        raise ValueError("没有可拟合的峰")
    # fit_multipeaks 要的是"初值字典"（center/height/fwhm/eta），不是单纯的中心
    seeds = []
    for d in peaks[:n]:
        _idx = int(d.get("index", 0))
        _h = float(d.get("height", 1.0))
        # 用半高宽做初值：从峰顶往两侧找到跌到一半的位置，找不到就给个保守值
        half = _h * 0.5
        _left = _idx
        while _left > 0 and sp.y[_left] > half:
            _left -= 1
        _right = _idx
        while _right < len(sp.y) - 1 and sp.y[_right] > half:
            _right += 1
        fwhm = abs(sp.x[_right] - sp.x[_left]) or abs(sp.x[1] - sp.x[0]) * 8.0
        seeds.append({"center": float(d["x"]), "height": _h,
                      "fwhm": float(fwhm), "eta": 0.5})
    res = _S.fit_multipeaks(sp.x, sp.y, seeds, background=background, restarts=restarts)
    out = dict(res)
    out["xlabel"] = sp.xlabel
    out["name"] = sp.name
    return out


def crystallinity(sp):
    """结晶度（面积法，SNIP 包络）。返回 0-100 的百分数。"""
    import xrdlib as _X
    return _X.crystallinity(sp.x, sp.y)


_LEN_UNITS = ("m", "mm", "um", "nm", "a", "ang", "angstrom")


_WAVENUMBER_UNITS = ("cm-1", "cm^-1", "cm−1", "1/cm", "wavenumber")


def convert(value, from_unit, to_unit):
    """单位换算（转发到 units.py，保证与界面同一套常数）。

    跨"长度 ↔ 波数"要单独处理：λ(nm) ↔ ν(cm⁻¹)，不是纯比例换算。
    """
    import units as _U
    fu = str(from_unit).strip().lower()
    tu = str(to_unit).strip().lower()
    if fu in _LEN_UNITS and tu in _WAVENUMBER_UNITS:
        return _U.wavelength_nm_to_wavenumber(_U.length_convert(value, from_unit, "nm"))
    if fu in _WAVENUMBER_UNITS and tu in _LEN_UNITS:
        return _U.length_convert(_U.wavenumber_to_wavelength_nm(value), "nm", to_unit)
    if fu in _LEN_UNITS and tu in _LEN_UNITS:
        return _U.length_convert(value, from_unit, to_unit)
    return _U.convert_energy(value, from_unit, to_unit)


def despine(sp, sigma=3.0):
    """去宇宙射线/尖刺：偏离局部中位数超过 sigma 个噪声标准差的点拉回中位数。"""
    import speclib as _S
    noise = _S.noise_sigma(sp.y) or 1e-12
    out = sp.copy()
    ys = list(sp.y)
    for i in range(2, len(ys) - 2):
        nb = sorted([ys[i - 2], ys[i - 1], ys[i + 1], ys[i + 2]])
        med = 0.5 * (nb[1] + nb[2])
        if abs(ys[i] - med) > sigma * noise:
            ys[i] = med
    out.y = ys
    out.meta = dict(sp.meta)
    out.meta["despined"] = sigma
    return out

def align(spectra, reference=0, max_shift=None):
    """把多条谱对齐到参考谱（E18）。返回 (shifts, aligned_spectra)。

    shifts[i] 是"第 i 条 x 要加多少"，直接和 rsapi.Spectrum 配合使用。
    """
    import speclib as _S
    series = [(sp.x, sp.y) for sp in spectra]
    shifts, aligned = _S.align_shifts(series, ref_index=reference, max_shift=max_shift)
    out = []
    for i, (xs, ys) in enumerate(aligned):
        s = spectra[i].copy()
        s.x = xs
        s.y = ys
        s.meta = dict(spectra[i].meta)
        s.meta["align_shift"] = shifts[i]
        out.append(s)
    return shifts, out


def normalize(sp, lo, hi, mode="area"):
    """内标归一（E17）：让 [lo, hi] 区间的内标值等于 1。返回新的 Spectrum。"""
    import speclib as _S
    f = _S.band_factor(sp.x, sp.y, lo, hi, mode=mode)
    out = sp.copy()
    out.y = [v * f["factor"] for v in sp.y]
    out.meta = dict(sp.meta)
    out.meta["normalized"] = {"lo": lo, "hi": hi, "mode": mode,
                              "factor": f["factor"], "value": f["value"]}
    return out


def clean(sp, despine_sigma=None, smooth=None, smooth_order=2,
          trim_range=None, resample_step=None):
    """数据清洗链（E13）：去尖刺 → 平滑 → 裁剪 → 重采样，按给出的参数依次执行。

    每一步都记进 meta["clean"]，报告里能说清"这条谱被怎么处理过"。
    """
    import speclib as _S
    out = sp.copy()
    steps = []
    if despine_sigma:
        out = despine(out, sigma=despine_sigma)
        steps.append("despine(%g)" % despine_sigma)
    if smooth:
        out.y = _S.savitzky_golay(out.y, window=int(smooth), order=int(smooth_order))
        steps.append("sg(%d,%d)" % (int(smooth), int(smooth_order)))
    if trim_range:
        out.x, out.y = _S.trim(out.x, out.y, lo=trim_range[0], hi=trim_range[1])
        steps.append("trim(%g,%g)" % (trim_range[0], trim_range[1]))
    if resample_step:
        out.x, out.y = _S.resample_linear(out.x, out.y, float(resample_step))
        steps.append("resample(%g)" % float(resample_step))
    out.meta = dict(sp.meta)
    out.meta["clean"] = steps
    return out
