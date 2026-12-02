# -*- coding: utf-8 -*-
"""XRD 峰形与晶粒尺寸（v2.10）：仪器展宽、Scherrer、Williamson–Hall。

和 speclib 一样：纯计算、不依赖 numpy / tkinter，能脱离界面测试。

单位约定：**角度用度，宽度换算成弧度后再进公式**；波长用 Å；尺寸用 nm。
（Scherrer 里 β 必须是弧度，直接用度数会差 57 倍——这是最常见的量纲错。）
"""

import math

try:                    # asLS 用作“非晶包络”：它本来就擅长“跟背景、不理尖峰”
    import speclib as _sp
except Exception:       # noqa: BLE001
    _sp = None


def caglioti_fwhm(two_theta_deg, u, v, w):
    """Caglioti 峰宽：FWHM² = U·tan²θ + V·tanθ + W（返回度）。"""
    th = math.radians(float(two_theta_deg) / 2.0)
    t = math.tan(th)
    val = u * t * t + v * t + w
    return math.sqrt(val) if val > 0 else 0.0


def _solve3(a, b):
    """3×3 高斯消元（带主元）。"""
    m = [row[:] + [b[i]] for i, row in enumerate(a)]
    for col in range(3):
        piv = max(range(col, 3), key=lambda r: abs(m[r][col]))
        if abs(m[piv][col]) < 1e-14:
            return None
        if piv != col:
            m[col], m[piv] = m[piv], m[col]
        pv = m[col][col]
        for r in range(col + 1, 3):
            f = m[r][col] / pv
            if f:
                for c in range(col, 4):
                    m[r][c] -= f * m[col][c]
    x = [0.0] * 3
    for i in (2, 1, 0):
        s = m[i][3]
        for j in range(i + 1, 3):
            s -= m[i][j] * x[j]
        x[i] = s / m[i][i]
    return x


def fit_instrument(peaks):
    """用标准样（LaB6 / Si）的峰宽拟合 Caglioti 三参数 U、V、W。

    peaks: [(2θ°, FWHM°), ...]，至少 3 个峰且角度要拉开。
    返回 {"u","v","w","r2","points","rmse"}。
    """
    pts = [(float(a), float(b)) for a, b in peaks if float(b) > 0]
    if len(pts) < 3:
        raise ValueError("标准样至少要 3 个峰")
    rows = []
    rhs = []
    for tth, fw in pts:
        th = math.radians(tth / 2.0)
        t = math.tan(th)
        rows.append((t * t, t, 1.0))
        rhs.append(fw * fw)
    ata = [[sum(r[i] * r[j] for r in rows) for j in range(3)] for i in range(3)]
    atb = [sum(rows[k][i] * rhs[k] for k in range(len(rows))) for i in range(3)]
    sol = _solve3(ata, atb)
    if sol is None:
        raise ValueError("标准样峰位太集中，U/V/W 解不出来")
    u, v, w = sol
    pred = [caglioti_fwhm(tth, u, v, w) for tth, _ in pts]
    mean = sum(f for _, f in pts) / len(pts)
    ss_res = sum((pts[i][1] - pred[i]) ** 2 for i in range(len(pts)))
    ss_tot = sum((f - mean) ** 2 for _, f in pts)
    r2 = 1.0 - ss_res / ss_tot if ss_tot > 0 else 0.0
    return {"u": u, "v": v, "w": w, "r2": r2, "points": pts,
            "rmse": math.sqrt(ss_res / len(pts))}


def correct_instrument(fwhm_obs_deg, fwhm_inst_deg, mode="quadrature"):
    """扣除仪器展宽。

    mode="quadrature"（高斯近似，默认）：β² = β_obs² − β_inst²
    mode="linear"（洛伦兹近似）：β = β_obs − β_inst
    扣除后为负则返回 0（说明样品峰比仪器峰还窄，数据有问题）。
    """
    obs = float(fwhm_obs_deg)
    inst = float(fwhm_inst_deg)
    if mode == "linear":
        return max(0.0, obs - inst)
    val = obs * obs - inst * inst
    return math.sqrt(val) if val > 0 else 0.0



def scherrer_size_nm(fwhm_deg, two_theta_deg, wavelength_a=1.5406, k=0.9):
    """Scherrer：D = Kλ / (β cosθ)，返回 nm（λ 用 Å，故除以 10）。"""
    beta = math.radians(float(fwhm_deg))
    if beta <= 0:
        return float("inf")
    th = math.radians(float(two_theta_deg) / 2.0)
    return k * float(wavelength_a) / (beta * math.cos(th)) / 10.0


def williamson_hall(peaks, wavelength_a=1.5406, k=0.9):
    """Williamson–Hall：βcosθ = Kλ/D + 4ε·sinθ。

    peaks: [(2θ°, FWHM°), ...]（FWHM 应已扣仪器展宽）。
    横轴 4sinθ、纵轴 βcosθ（都用弧度），斜率 = 微应变 ε，截距 = Kλ/D。
    返回 {"size_nm","strain","r2","points"}。
    """
    pts = [(float(a), float(b)) for a, b in peaks if float(b) > 0]
    if len(pts) < 2:
        raise ValueError("W–H 至少要 2 个峰")
    xs, ys = [], []
    for tth, fw in pts:
        th = math.radians(tth / 2.0)
        beta = math.radians(fw)
        xs.append(4.0 * math.sin(th))
        ys.append(beta * math.cos(th))
    n = len(xs)
    mx = sum(xs) / n
    my = sum(ys) / n
    sxx = sum((v - mx) ** 2 for v in xs)
    if sxx <= 0:
        raise ValueError("峰位太集中，W–H 直线定不出来")
    slope = sum((xs[i] - mx) * (ys[i] - my) for i in range(n)) / sxx
    intercept = my - slope * mx
    resid = [ys[i] - (intercept + slope * xs[i]) for i in range(n)]
    ss_res = sum(r * r for r in resid)
    ss_tot = sum((v - my) ** 2 for v in ys)
    r2 = 1.0 - ss_res / ss_tot if ss_tot > 0 else 0.0
    # 截距 = Kλ/D  →  D = Kλ/截距（λ Å / D 得 Å，再转 nm）
    size_nm = (k * float(wavelength_a) / intercept / 10.0) if intercept > 0 else float("inf")
    return {"size_nm": size_nm, "strain": slope, "r2": r2, "points": pts}


def snip_background(y, iterations=None):
    """SNIP 背景（Statistics-sensitive Non-linear IncPlicit）：迭代削峰估背景。

    做法：log-log-sqrt 变换把峰压平 → 逐级取邻域最小值 → 反变换。
    这是 XRD/γ 谱求背景的经典方法，比多项式更适合"峰很多、背景缓慢"的谱。
    iterations 约取峰宽（点数）的 2 倍；两端做边界钳位（否则谱尾的峰削不掉）。
    返回与 y 等长的背景数组。
    """
    n = len(y)
    if n < 8:
        return list(y)
    # 窗口默认值不是拍脑袋：本仓库合成谱（峰宽 12.5 点）上扫过 m=5..60，
    # 偏差 1263% / 133% / 26% / 6.9% / **5.6%（m=25）** / 7.4% / 11% / 20%。
    # 规律是 **m ≈ 2×峰宽（点）**，太小削不动峰，太大把背景也啃下去。
    # 拿不到峰宽时按数据长度估：n/80（2000 点 → 25）。
    m = int(iterations or max(10, min(60, round(n / 80.0))))
    m = min(m, max(4, n // 3))
    # 变换：v = ln(ln(sqrt(y+1)+1)+1)，保证非负且压缩动态范围
    v = [0.0] * n
    for i in range(n):
        val = float(y[i])
        if val < 0:
            val = 0.0
        v[i] = math.log(math.log(math.sqrt(val + 1.0) + 1.0) + 1.0)
    # 注意：两端必须钳到边界，否则最后 m 个点一次也削不到——
    # 如果峰正好落在谱尾（很常见），那一段背景会被原样留下（实测偏差 900%）。
    for p in range(1, m + 1):
        for i in range(n):
            a = i - p if i - p >= 0 else 0
            b = i + p if i + p < n else n - 1
            avg = 0.5 * (v[a] + v[b])
            if avg < v[i]:
                v[i] = avg
    out = []
    for i in range(n):
        e = math.exp(v[i]) - 1.0
        e = math.exp(e) - 1.0
        val = e * e - 1.0
        out.append(val if val > 0 else 0.0)
    return out


def qpa_rir(phases):
    """RIR 法定量相分析（Reference Intensity Ratio）。

    phases: [{"name": "石英", "intensity": 1200.0, "rir": 3.4, "err": 40.0}, ...]
        intensity = 该相定量峰的积分强度（面积），rir = 该峰相对刚玉的强度比。
    公式：w_i = (I_i / RIR_i) / Σ_j (I_j / RIR_j)
    返回每相的质量分数（0–1，和为 1）及其一手传播的绝对误差。

    注意：RIR 法的前提是各相吸收/密度接近，强吸收差异大的体系要用 Rietveld。
    """
    items = []
    for p in phases:
        rir = float(p.get("rir") or 0.0)
        inten = float(p.get("intensity") or 0.0)
        if rir <= 0 or inten < 0:
            raise ValueError("RIR 必须为正、强度不能为负")
        items.append({"name": str(p.get("name") or "?"), "i": inten, "rir": rir,
                      "err": float(p.get("err") or 0.0)})
    if not items:
        raise ValueError("至少要给一个相")
    terms = [it["i"] / it["rir"] for it in items]
    total = sum(terms)
    if total <= 0:
        raise ValueError("所有相的强度都是 0，无法定量")
    out = []
    for it, t in zip(items, terms):
        w = t / total
        # 误差传播：w_i = t_i/T，∂w/∂t_i = (1-w)/T，∂w/∂t_j = -w/T
        var = ((1.0 - w) / total) ** 2 * (it["err"] / it["rir"]) ** 2
        for jt, j in zip(items, terms):
            if jt is it:
                continue
            var += (w / total) ** 2 * (jt["err"] / jt["rir"]) ** 2
        out.append({"name": it["name"], "fraction": w, "err": math.sqrt(max(0.0, var))})
    return out


def _moving_average_win(y, k):
    m = len(y)
    out = []
    for i in range(m):
        lo_i = max(0, i - k)
        hi_i = min(m, i + k + 1)
        out.append(sum(y[lo_i:hi_i]) / float(hi_i - lo_i))
    return out


def crystallinity(xs, ys, lo=None, hi=None, width_pts=None):
    """结晶度：晶相峰面积 /（晶相峰面积 + 非晶鼓包面积）。

    三次才做对，弯路都记在这里：
      1) 找局部极大 + 半高宽窗口：非晶鼓包本身也是局部极大（宽 10° 以上），
         被当成晶峰 → 合成谱算出 98.9%（真值 5.6%）。
      2) 宽窗滑动平均当包络：只有尖峰时滑动平均把峰抹成"假鼓包" →
         全晶样品只算出 47.6%（应 ~100%）。
      3) asLS 当包络：asLS 是"下包络基线"，会贴着鼓包下方走，鼓包被算进晶相 →
         全非晶样品算出 38.8%（应 ~0）。
    现在用 **SNIP**：它的窗口只削尖峰、保留宽鼓包，正好给出"背景 + 非晶"这条包络。
    """
    n = len(ys)
    if n < 32 or len(xs) != n:
        raise ValueError("数据点太少")
    a = float(lo) if lo is not None else float(xs[0])
    b = float(hi) if hi is not None else float(xs[-1])
    idx = [i for i in range(n) if a <= xs[i] <= b]
    if len(idx) < 32:
        raise ValueError("区间内点太少")
    x = [xs[i] for i in idx]
    y = [ys[i] for i in idx]
    m = len(y)

    dx = [0.0] * m
    for i in range(1, m):
        dx[i] = abs(x[i] - x[i - 1])
    dx[0] = dx[1] if m > 1 else 1.0

    if width_pts is None:
        width_pts = _estimate_width_pts(y)
    env = snip_background(y, iterations=int(width_pts))

    q = max(2, m // 20)
    left = sorted(y[:q])[q // 2]
    right = sorted(y[-q:])[q // 2]

    cry = 0.0
    amo = 0.0
    for i in range(m):
        over = y[i] - env[i]
        if over > 0:
            cry += over * dx[i]
        t = i / float(m - 1) if m > 1 else 0.0
        bg = left + (right - left) * t
        hump = env[i] - bg
        if hump > 0:
            amo += hump * dx[i]
    total = cry + amo
    frac = cry / total if total > 0 else 0.0

    peaks = []
    span = max(y) - min(y)
    for i in range(1, m - 1):
        if y[i] > env[i] and y[i] >= y[i - 1] and y[i] > y[i + 1]:
            height = y[i] - env[i]
            if height > 0.02 * span:
                peaks.append({"index": i, "x": x[i], "height": height})
    return {"crystalline": cry, "amorphous": amo, "fraction": frac, "peaks": peaks}


def _estimate_width_pts(y):
    """从数据里估"晶峰半宽（点数）"，给 SNIP 当窗口用。

    做法：轻平滑后找局部极大，量它们的半高半宽，取中位数再乘 2（≈峰宽）。
    估不出来就退回 len//300（窄峰假设）。这个数直接决定结晶度：在合成谱上
    width_pts=10 得 6.5%（真值 5.6），30 就得 15.6%、37 得 23.8%——所以不能拍脑袋写死。
    """
    m = len(y)
    if m < 64:
        return max(5, m // 300 or 5)
    sm = _moving_average_win(y, 2)
    base = min(sm)
    span = max(sm) - base
    if span <= 0:
        return max(5, m // 300 or 5)
    widths = []
    for i in range(2, m - 2):
        if sm[i] >= sm[i - 1] and sm[i] > sm[i + 1]:
            amp = sm[i] - base
            if amp < 0.2 * span:
                continue
            half = base + amp / 2.0
            l = i
            while l > 0 and sm[l] > half:
                l -= 1
            r = i
            while r < m - 1 and sm[r] > half:
                r += 1
            w = (r - l) / 2.0
            # 只认"窄于全谱 2%"的峰：非晶鼓包本身也是极大值，但它占谱宽 10–60%，
            # 把它当峰会让 width_pts 变得很大，SNIP 会把鼓包削平——全非晶样品因此算出 100%。
            if 1.0 <= w <= 0.02 * m:
                widths.append(w)
    if not widths:
        return max(5, m // 300 or 5)
    widths.sort()
    med = widths[len(widths) // 2]
    return max(5, int(round(2.0 * med)))


def track_peak(xs, ys, center_guess, window=2.0, subtract_bg=True):
    """在 center_guess ± window 内找并拟合**一个**峰，返回中心/半高宽/高度及其误差。

    原位 XRD 的做法：盯住某个反射，逐帧量它的位置与宽度（温度升高→位置左移、变宽）。
    这里复用 speclib 的多峰拟合（单峰 + 常数底），所以误差同样是协方差口径。
    """
    if _sp is None:
        raise ValueError("需要 speclib 模块")
    a = float(center_guess) - float(window)
    b = float(center_guess) + float(window)
    idx = [i for i in range(len(xs)) if a <= xs[i] <= b]
    if len(idx) < 8:
        raise ValueError("窗口里点太少（扩大 window）")
    xs_w = [xs[i] for i in idx]
    ys_w = [ys[i] for i in idx]
    if subtract_bg:
        try:
            bg = snip_background(ys_w)
            ys_w = [ys_w[i] - bg[i] for i in range(len(ys_w))]
        except Exception:      # noqa: BLE001
            pass
    # 显著性判断要用**没扣过背景的原始窗口**：
    # SNIP 在纯噪声窗口里会把背景压到噪声峰之下，残留能到 6.5（噪声 σ≈2），
    # 拿它当峰高就会把空白区判成"有峰"（实测 45° 附近本该报错，却拟合出 0.31° 的假峰）。
    raw = [ys[i] for i in idx]
    med = sorted(raw)[len(raw) // 2]
    prom = max(raw) - med
    sigma = _sp.noise_sigma(raw) if _sp is not None else 0.0
    if sigma > 0 and prom < 5.0 * sigma:
        raise ValueError("窗口里没有明显的峰（峰高只有噪声的 %.1f 倍）"
                         % (prom / sigma if sigma else 0.0))
    peak = max(ys_w)
    if peak <= 0:
        raise ValueError("窗口里没有峰")
    step = abs(xs_w[1] - xs_w[0]) if len(xs_w) > 1 else 1.0
    # 初值：最高点位置；宽度先用窗口的 10%
    k = ys_w.index(peak)
    guess = [{"center": xs_w[k], "height": peak,
              "fwhm": max(3.0 * step, (b - a) * 0.1), "eta": 0.5}]
    res = _sp.fit_multipeaks(xs_w, ys_w, guess, restarts=2, background="const")
    p = res["peaks"][0]
    return {"center": p["center"], "center_err": p["center_err"],
            "fwhm": p["fwhm"], "fwhm_err": p["fwhm_err"],
            "height": p["height"], "height_err": p["height_err"],
            "area": p["area"], "area_err": p["area_err"],
            "r2": res["r2"]}


def sequence_track(frames, center_guess, window=2.0, subtract_bg=True):
    """对一序列谱逐帧跟踪同一个反射。

    frames: [(标签, xs, ys), ...]，标签可以是温度或帧号（原样带出）。
    返回 [{label, center, center_err, fwhm, ...}]；某帧拟合失败时该帧给 None 并继续。
    """
    out = []
    for label, xs, ys in frames:
        try:
            row = track_peak(xs, ys, center_guess, window=window,
                             subtract_bg=subtract_bg)
            row["label"] = label
        except Exception as exc:      # noqa: BLE001
            row = {"label": label, "error": str(exc)}
        out.append(row)
    return out
