# -*- coding: utf-8 -*-
"""谱处理基础算法：基线、重采样、信噪比、谱配准。

为什么单独一个模块：这些是纯计算，需要在没有 tkinter / Pillow 的环境里被测试和脚本调用；
jws2csv.py 有 15k 行，既难测也难复用。

**不依赖 numpy**：发布包是 PyInstaller --onefile 且明确排除 numpy，所以只能用纯 Python。
下面用带状 Cholesky（半带宽 2）解 asLS 的五对角方程，复杂度 O(n)，5000 点约 0.3 s。
"""

import math


def _band_chol_solve(diag, off1, off2, rhs):
    """解对称正定五对角方程 A x = b（带宽 2）。

    L[x][k] 表示 L[x][x-k]：k=0 对角、k=1 次对角、k=2 再下一层。
    """
    n = len(diag)
    if n == 0:
        return []
    L = [[0.0, 0.0, 0.0] for _ in range(n)]
    for i in range(n):
        s = diag[i] - L[i][1] ** 2 - L[i][2] ** 2
        L[i][0] = math.sqrt(s) if s > 1e-12 else 1e-12
        if i + 1 < n:
            t = off1[i]
            if i >= 1:
                t -= L[i + 1][2] * L[i][1]
            L[i + 1][1] = t / L[i][0]
        if i + 2 < n:
            L[i + 2][2] = off2[i] / L[i][0]
    # 前代 L z = b
    z = [0.0] * n
    for i in range(n):
        v = rhs[i]
        if i >= 1:
            v -= L[i][1] * z[i - 1]
        if i >= 2:
            v -= L[i][2] * z[i - 2]
        z[i] = v / L[i][0]
    # 回代 Lᵀ x = z
    x = [0.0] * n
    for i in range(n - 1, -1, -1):
        v = z[i]
        if i + 1 < n:
            v -= L[i + 1][1] * x[i + 1]
        if i + 2 < n:
            v -= L[i + 2][2] * x[i + 2]
        x[i] = v / L[i][0]
    return x


def _linear_pad(y, pad):
    """两端用最小二乘直线外推 pad 点。

    asLS 的二阶差分在端点没有曲率约束，直接用会在首尾各几十点明显偏；
    镜像填充又会把上升的基线折回去（实测误差反而从 3% 涨到 17%）。
    直线外推是稳的：1200 点、PAD=60 时端点误差从 3.0% 降到 0.4%。
    """
    n = len(y)
    k = max(2, min(pad, n // 4))
    out = list(y)
    xs = list(range(k))
    mx = sum(xs) / float(k)
    my = sum(y[:k]) / float(k)
    den = sum((v - mx) ** 2 for v in xs) or 1.0
    slope = sum((xs[i] - mx) * (y[i] - my) for i in range(k)) / den
    left = [my + slope * (i - mx) for i in range(-pad, 0)]
    xs2 = list(range(n - k, n))
    mx2 = sum(xs2) / float(k)
    my2 = sum(y[n - k:]) / float(k)
    den2 = sum((v - mx2) ** 2 for v in xs2) or 1.0
    slope2 = sum((xs2[i] - mx2) * (y[n - k + i] - my2) for i in range(k)) / den2
    right = [my2 + slope2 * (i - mx2) for i in range(n, n + pad)]
    return left + out + right


def asls_baseline(y, lam=1e6, p=0.01, niter=15, pad=None):
    """非对称最小二乘（Eilers）基线：保峰，不被强峰拉高。

    默认 lam=1e6, p=0.01：这是在本仓库的合成谱上扫出来的——1200 点、峰/基线幅度比 15:1，
    无噪时基线误差 1.45%、加噪（σ=1）时 RMSE 1.38、峰高保留 99.9%；
    p 取更小（1e-3）反而让噪声漏进基线（RMSE 2.8）。
    返回长度与 y 相同的基线数组。
    """
    n = len(y)
    if n < 5:
        return list(y)
    # 端点效应：先做直线外推，拟合完再裁掉
    if pad is None:
        pad = 0 if n < 40 else max(10, min(60, n // 20))
    offset = int(pad)
    work = _linear_pad(y, offset) if offset else list(y)
    m = len(work)
    diag = [6.0] * m
    off1 = [-4.0] * (m - 1)
    off2 = [1.0] * (m - 2)
    diag[0] = diag[-1] = 1.0
    diag[1] = diag[-2] = 5.0
    off1[0] = off1[-1] = -2.0
    w = [1.0] * m
    z = list(work)
    for _ in range(max(1, int(niter))):
        d = [w[i] + lam * diag[i] for i in range(m)]
        o1 = [lam * v for v in off1]
        o2 = [lam * v for v in off2]
        rhs = [w[i] * work[i] for i in range(m)]
        z = _band_chol_solve(d, o1, o2, rhs)
        w = [p if work[i] > z[i] else (1.0 - p) for i in range(m)]
    return z[offset:offset + n] if offset else z


def resample(x, y, grid):
    """把 (x, y) 线性插值到 grid；越界处用端点值（不外推）。"""
    if not x or not grid:
        return []
    out = []
    n = len(x)
    for g in grid:
        if g <= x[0]:
            out.append(float(y[0]))
            continue
        if g >= x[-1]:
            out.append(float(y[-1]))
            continue
        lo, hi = 0, n - 1
        while hi - lo > 1:
            mid = (lo + hi) // 2
            if x[mid] <= g:
                lo = mid
            else:
                hi = mid
        span = x[hi] - x[lo]
        f = 0.0 if span <= 0 else (g - x[lo]) / span
        out.append(y[lo] + (y[hi] - y[lo]) * f)
    return out


def noise_sigma(y):
    """用一阶差分的 MAD 估噪声标准差（对慢变化信号稳健）。"""
    n = len(y)
    if n < 3:
        return 0.0
    diffs = sorted(abs(y[i + 1] - y[i]) for i in range(n - 1))
    med = diffs[len(diffs) // 2]
    return 1.4826 * med / math.sqrt(2.0)


def snr(y, baseline=None):
    """信噪比：信号最大值 / 噪声标准差。给了基线就先扣掉再算。"""
    if baseline is not None and len(baseline) == len(y):
        ys = [y[i] - baseline[i] for i in range(len(y))]
    else:
        ys = list(y)
    sigma = noise_sigma(ys)
    peak = max(ys) if ys else 0.0
    return {"peak": peak, "noise": sigma, "snr": (peak / sigma) if sigma > 1e-12 else 0.0}


def xcorr_shift(x1, y1, x2, y2, max_shift=None, step=None, points=400):
    """两条谱之间的整体位移（用互相关找，返回“把 y2 平移多少才与 y1 对齐”）。

    先把两条都重采样到同一网格（只取公共区间），再在 ±max_shift 内扫描。
    """
    if not x1 or not x2:
        return 0.0
    lo = max(min(x1), min(x2))
    hi = min(max(x1), max(x2))
    if hi <= lo:
        return 0.0
    if step is None:
        step = (hi - lo) / max(1, points - 1)
    grid = [lo + i * step for i in range(int((hi - lo) / step) + 1)]
    a = resample(x1, y1, grid)
    b = resample(x2, y2, grid)
    ma = sum(a) / len(a)
    mb = sum(b) / len(b)
    a = [v - ma for v in a]
    b = [v - mb for v in b]
    if max_shift is None:
        max_shift = (hi - lo) * 0.05
    span = int(max_shift / step)
    best_shift, best_corr = 0.0, -2.0
    for k in range(-span, span + 1):
        num = 0.0
        sa = 0.0
        sb = 0.0
        for i in range(len(a)):
            j = i + k
            if j < 0 or j >= len(b):
                continue
            num += a[i] * b[j]
            sa += a[i] * a[i]
            sb += b[j] * b[j]
        if sa <= 0 or sb <= 0:
            continue
        corr = num / math.sqrt(sa * sb)
        if corr > best_corr:
            best_corr, best_shift = corr, k * step
    return {"shift": best_shift, "corr": best_corr, "grid_step": step}


def pseudo_voigt(x, center, fwhm, eta):
    """归一化到峰值 1 的伪 Voigt（高斯 + 洛伦兹 线性混合）。"""
    if fwhm <= 1e-12:
        return 0.0
    t = (x - center) / fwhm
    g = math.exp(-4.0 * math.log(2.0) * t * t)
    l = 1.0 / (1.0 + 4.0 * t * t)
    return (1.0 - eta) * g + eta * l


def peak_area(height, fwhm, eta):
    """伪 Voigt 的面积（高斯部分 sqrt(pi/4ln2)，洛伦兹部分 pi/2）。"""
    return height * fwhm * ((1.0 - eta) * math.sqrt(math.pi / (4.0 * math.log(2.0)))
                            + eta * math.pi / 2.0)


def _solve_dense(a, b):
    """小规模稠密线性方程（高斯消元带主元），p ≤ 30 足够快。"""
    n = len(b)
    m = [row[:] + [b[i]] for i, row in enumerate(a)]
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(m[r][col]))
        if abs(m[piv][col]) < 1e-14:
            return None
        if piv != col:
            m[col], m[piv] = m[piv], m[col]
        pv = m[col][col]
        for r in range(col + 1, n):
            f = m[r][col] / pv
            if f == 0.0:
                continue
            for c in range(col, n + 1):
                m[r][c] -= f * m[col][c]
    x = [0.0] * n
    for i in range(n - 1, -1, -1):
        s = m[i][n]
        for j in range(i + 1, n):
            s -= m[i][j] * x[j]
        x[i] = s / m[i][i]
    return x


def model_curve(xs, peaks):
    """给定峰参数列表，算整条拟合曲线（供界面/报告叠图用）。"""
    return _model(xs, peaks)


def _model(xs, peaks):
    out = []
    for xv in xs:
        s = 0.0
        for pk in peaks:
            s += pk["height"] * pseudo_voigt(xv, pk["center"], pk["fwhm"], pk["eta"])
        out.append(s)
    return out


def fit_multipeaks(xs, ys, guesses, share_width=False, fix_eta=None,
                   max_iter=60, tol=1e-9, background="const", restarts=12,
                   seed=12345):
    """多峰拟合（Levenberg–Marquardt）+ 参数不确定度。

    guesses: [{"center": .., "height": .., "fwhm": .., "eta": ..}, ...]
    share_width=True 时所有峰共用一个 FWHM（做分峰时常用）。
    fix_eta 给了就把 eta 固定在该值（不让它自由跑）。
    background: "const"（默认把一条常数底一起拟合）/ "linear" / "none"。
    **必须有背景项**：实测谱常带残余偏移，只拟合峰会让常数项吃掉全部残差，
    R² 会变成负数（第一版实测 R²=-1.10）。
    restarts: 额外的扰动重启次数，取残差最小的那组解。
    **为什么需要它**：重叠峰 + 自由 η 的目标函数有多个局部极小——
    同一条谱换一组几乎一样的初值，R² 会从 0.998 掉到 0.845（实测）。

    返回 {"peaks": [...含中心/高度/宽度/面积及其标准差...], "r2":, "rmse":,
          "dof":, "iterations":, "background": {...}}。
    标准差来自 (JᵀJ)⁻¹σ²，σ² = SSR/(m-p)；线性化近似，与文献口径一致。
    """
    n = len(xs)
    if n < 6 or not guesses:
        raise ValueError("数据点或峰数不足")
    bg_mode = str(background or "const").lower()
    bg_keys = []
    if bg_mode in ("const", "linear"):
        bg_keys.append("c0")
    if bg_mode == "linear":
        bg_keys.append("c1")

    base_peaks = []
    for g in guesses:
        pk = {"center": float(g["center"]), "height": float(g.get("height", 1.0)),
              "fwhm": float(g["fwhm"]), "eta": float(g.get("eta", 0.5))}
        if fix_eta is not None:
            pk["eta"] = float(fix_eta)
        base_peaks.append(pk)

    def build_keys():
        keys = []
        for i in range(len(base_peaks)):
            keys.append((i, "center"))
            keys.append((i, "height"))
        if share_width:
            keys.append((0, "fwhm"))
        else:
            for i in range(len(base_peaks)):
                keys.append((i, "fwhm"))
        if fix_eta is None:
            if share_width:
                keys.append((0, "eta"))
            else:
                for i in range(len(base_peaks)):
                    keys.append((i, "eta"))
        for name in bg_keys:
            keys.append(("bg", name))
        return keys

    keys = build_keys()
    p = len(keys)

    def theta0(peaks, bg_c0=None):
        out = []
        for (i, k) in keys:
            if i == "bg":
                if k == "c0":
                    if bg_c0 is not None:
                        out.append(bg_c0)
                    else:
                        out.append(sorted(ys)[max(0, len(ys) // 10)])
                else:
                    out.append(0.0)
            else:
                out.append(peaks[i][k])
        return out

    def peaks_from(theta):
        out = [dict(pk) for pk in base_peaks]
        for idx, (i, k) in enumerate(keys):
            if i == "bg":
                continue
            out[i][k] = theta[idx]
        if share_width:
            w = theta[keys.index((0, "fwhm"))]
            for pk in out:
                pk["fwhm"] = w
        if fix_eta is None and share_width:
            e = theta[keys.index((0, "eta"))]
            for pk in out:
                pk["eta"] = e
        return out

    def model_at(theta, use=None):
        use_x = xs if use is None else use
        pk = peaks_from(theta)
        vals = _model(use_x, pk)
        if not bg_keys:
            return vals
        c0 = theta[keys.index(("bg", "c0"))] if "c0" in bg_keys else 0.0
        c1 = theta[keys.index(("bg", "c1"))] if "c1" in bg_keys else 0.0
        return [vals[i] + c0 + c1 * use_x[i] for i in range(len(vals))]

    def ssr_of(theta):
        m = model_at(theta)
        return sum((ys[i] - m[i]) ** 2 for i in range(n))

    def jacobian(theta):
        cols = []
        for j in range(p):
            h = max(1e-6, abs(theta[j]) * 1e-4)
            tp = list(theta)
            tp[j] += h
            tm = list(theta)
            tm[j] -= h
            mp = model_at(tp)
            mm = model_at(tm)
            cols.append([(mp[i] - mm[i]) / (2.0 * h) for i in range(n)])
        return cols

    def run_lm(theta_start, max_iter_=None):
        theta = list(theta_start)
        cur = ssr_of(theta)
        lam = 1e-3
        iters = 0
        limit = int(max_iter_ or max_iter)
        for iters in range(1, limit + 1):
            resid = [ys[i] - v for i, v in enumerate(model_at(theta))]
            jac = jacobian(theta)
            ata = [[sum(jac[a][i] * jac[b][i] for i in range(n)) for b in range(p)]
                   for a in range(p)]
            atr = [sum(jac[a][i] * resid[i] for i in range(n)) for a in range(p)]
            improved = False
            step = None
            for _ in range(10):
                damped = [[ata[a][b] + (lam * ata[a][a] if a == b else 0.0)
                           for b in range(p)] for a in range(p)]
                delta = _solve_dense(damped, atr)
                if delta is None:
                    lam *= 10.0
                    continue
                trial = [theta[j] + delta[j] for j in range(p)]
                bad = False
                if share_width:
                    if trial[keys.index((0, "fwhm"))] <= 1e-9:
                        bad = True
                else:
                    for i in range(len(base_peaks)):
                        if trial[keys.index((i, "fwhm"))] <= 1e-9:
                            bad = True
                if fix_eta is None:
                    for idx, (i, k) in enumerate(keys):
                        if k == "eta" and not (0.0 <= trial[idx] <= 1.0):
                            bad = True
                if bad:
                    lam *= 10.0
                    continue
                val = ssr_of(trial)
                if val < cur:
                    step = max(abs(delta[j]) for j in range(p))
                    theta = trial
                    cur = val
                    lam = max(1e-9, lam / 3.0)
                    improved = True
                    break
                lam *= 5.0
            if not improved or (step is not None and step < tol):
                break
        return theta, cur, iters

    # ---- 多起点：原初值 + 若干扰动，取残差最小 ----
    y_mean0 = sum(ys) / n
    sst0 = sum((v - y_mean0) ** 2 for v in ys) or 1.0
    t_start = theta0(base_peaks)
    best_theta, best_ssr, best_iters = run_lm(t_start)
    if restarts and restarts > 0:
        rnd = _Deterministic(seed)
        for _ in range(int(restarts)):
            pert = []
            for idx, (i, k) in enumerate(keys):
                v = t_start[idx]
                if i == "bg":
                    pert.append(v)
                elif k == "eta":
                    pert.append(min(1.0, max(0.0, v + rnd.f(-0.15, 0.15))))
                elif k == "center":
                    # 中心按"半个半高宽"的量级抖动：按百分比抖 1000±250 会直接把峰甩飞
                    width = t_start[keys.index((i, "fwhm"))] if (i, "fwhm") in keys                         else t_start[keys.index((0, "fwhm"))]
                    pert.append(v + rnd.f(-0.5, 0.5) * width)
                elif k == "height":
                    # 高度按 0.5–2 倍抖：初值可能低估一半以上，±25% 根本够不到
                    pert.append(max(1e-9, v * rnd.f(0.5, 2.0)))
                else:
                    pert.append(v * rnd.f(0.6, 1.8))
            theta_i, ssr_i, iters_i = run_lm(pert, max_iter_=min(30, max_iter))
            if ssr_i < best_ssr:
                best_theta, best_ssr, best_iters = theta_i, ssr_i, iters_i
            if 1.0 - best_ssr / sst0 > 0.995:      # 已经足够好，别再烧时间
                break

    theta = best_theta
    peaks = peaks_from(theta)
    ssr = best_ssr
    iterations = best_iters

    # 协方差：(JᵀJ)⁻¹ σ²，σ² = SSR/(n-p)
    dof = max(1, n - p)
    sigma2 = ssr / dof
    jac = jacobian(theta)
    ata = [[sum(jac[a][i] * jac[b][i] for i in range(n)) for b in range(p)]
           for a in range(p)]
    errs = [0.0] * p
    cov = [[0.0] * p for _ in range(p)]
    for j in range(p):
        unit = [1.0 if a == j else 0.0 for a in range(p)]
        col = _solve_dense(ata, unit)
        if col is not None:
            errs[j] = math.sqrt(max(0.0, col[j] * sigma2))
            for a in range(p):
                cov[a][j] = col[a] * sigma2

    y_mean = sum(ys) / n
    sst = sum((v - y_mean) ** 2 for v in ys)
    r2 = 1.0 - ssr / sst if sst > 0 else 0.0
    out = {"r2": r2, "rmse": math.sqrt(ssr / dof), "dof": dof,
           "iterations": iterations, "n": n, "p": p, "peaks": [],
           "background": {}, "cov": cov, "keys": keys}
    for name in bg_keys:
        idx = keys.index(("bg", name))
        out["background"][name] = theta[idx]
        out["background"][name + "_err"] = errs[idx]
    for i, pk in enumerate(peaks):
        ci = keys.index((i, "center"))
        hi = keys.index((i, "height"))
        wi = keys.index((i, "fwhm")) if (i, "fwhm") in keys else keys.index((0, "fwhm"))
        area = peak_area(pk["height"], pk["fwhm"], pk["eta"])
        g_h = peak_area(1.0, pk["fwhm"], pk["eta"])
        g_w = peak_area(pk["height"], 1.0, pk["eta"])
        area_err = math.sqrt((g_h * errs[hi]) ** 2 + (g_w * errs[wi]) ** 2)
        out["peaks"].append({
            "center": pk["center"], "center_err": errs[ci],
            "height": pk["height"], "height_err": errs[hi],
            "fwhm": pk["fwhm"], "fwhm_err": errs[wi],
            "eta": pk["eta"], "area": area, "area_err": area_err})
    return out


class _Deterministic:
    """固定种子的伪随机数（重启扰动要可复现，不能用 random 全局状态）。"""

    def __init__(self, seed=1):
        self.s = (int(seed) * 2654435761) & 0xFFFFFFFF

    def f(self, lo=0.0, hi=1.0):
        self.s = (1103515245 * self.s + 12345) & 0x7FFFFFFF
        return lo + (hi - lo) * (self.s / 2147483647.0)


def model_band(xs, peaks, background, keys, cov, k=1.0):
    """拟合曲线的 ±kσ 置信带（逐点）。

    原理：模型值 m(x) 是参数 θ 的函数，参数协方差 Σ，则
        var[m(x)] = g(x)ᵀ Σ g(x)，g = ∂m/∂θ（数值差分）
    返回 (下界数组, 上界数组)。用来在图上画浅色带，判断"曲线本身有多确定"。
    """
    theta = []
    for (i, kk) in keys:
        if i == "bg":
            theta.append(float((background or {}).get(kk, 0.0)))
        else:
            theta.append(float(peaks[i][kk]))
    n = len(theta)
    lo, hi = [], []
    for xv in xs:
        base = _eval_one(xv, theta, keys, peaks)
        g = []
        for j in range(n):
            h = max(1e-6, abs(theta[j]) * 1e-4)
            tp = list(theta)
            tp[j] += h
            tm = list(theta)
            tm[j] -= h
            g.append((_eval_one(xv, tp, keys, peaks) - _eval_one(xv, tm, keys, peaks)) / (2.0 * h))
        var = 0.0
        for a in range(n):
            ga = g[a]
            if ga == 0.0:
                continue
            row = cov[a]
            for b in range(n):
                var += ga * row[b] * g[b]
        s = k * math.sqrt(max(0.0, var))
        lo.append(base - s)
        hi.append(base + s)
    return lo, hi


def _eval_one(xv, theta, keys, peaks):
    """按参数向量算单个 x 处的模型值（峰 + 背景）。"""
    total = 0.0
    c0 = c1 = 0.0
    shared_w = shared_e = None
    for idx, (i, kk) in enumerate(keys):
        if i == "bg":
            if kk == "c0":
                c0 = theta[idx]
            else:
                c1 = theta[idx]
        elif kk == "fwhm":
            shared_w = (i, theta[idx])
        elif kk == "eta":
            shared_e = (i, theta[idx])
    for i, pk in enumerate(peaks):
        c = w = e = None
        for idx, (j, kk) in enumerate(keys):
            if j != i:
                continue
            if kk == "center":
                c = theta[idx]
            elif kk == "height":
                h_ = theta[idx]
            elif kk == "fwhm":
                w = theta[idx]
            elif kk == "eta":
                e = theta[idx]
        if w is None and shared_w is not None and shared_w[0] == 0:
            w = shared_w[1]
        if e is None and shared_e is not None and shared_e[0] == 0:
            e = shared_e[1]
        if c is None:
            continue
        total += h_ * pseudo_voigt(xv, c, w or 1e-9, 0.5 if e is None else e)
    return total + c0 + c1 * xv


def linear_calibration(points):
    """线性标定曲线 y = intercept + slope·x（B12 定量）。

    points: [(浓度, 响应), ...]，至少 3 点。
    返回 slope/intercept 及其标准误、R²、残差标准差 s、样本数 n、Sxx、均值。
    """
    pts = [(float(a), float(b)) for a, b in points]
    n = len(pts)
    if n < 3:
        raise ValueError("标定点至少 3 个")
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    mx = sum(xs) / n
    my = sum(ys) / n
    sxx = sum((v - mx) ** 2 for v in xs)
    if sxx <= 0:
        raise ValueError("标定点的浓度都相同，无法拟合")
    sxy = sum((xs[i] - mx) * (ys[i] - my) for i in range(n))
    slope = sxy / sxx
    intercept = my - slope * mx
    resid = [ys[i] - (intercept + slope * xs[i]) for i in range(n)]
    rss = sum(r * r for r in resid)
    dof = max(1, n - 2)
    s = math.sqrt(rss / dof)
    sst = sum((v - my) ** 2 for v in ys)
    r2 = 1.0 - rss / sst if sst > 0 else 0.0
    slope_err = s / math.sqrt(sxx)
    intercept_err = s * math.sqrt(1.0 / n + mx * mx / sxx)
    lod = 3.3 * s / abs(slope) if slope else 0.0
    loq = 10.0 * s / abs(slope) if slope else 0.0
    return {"slope": slope, "intercept": intercept,
            "slope_err": slope_err, "intercept_err": intercept_err,
            "r2": r2, "s": s, "n": n, "sxx": sxx,
            "mean_x": mx, "mean_y": my, "lod": lod, "loq": loq,
            "points": pts, "residuals": resid}


def inverse_predict(y0, cal, y_err=None):
    """由响应值 y0 反推浓度，并给出不确定度（逆回归，Draper & Smith）。

    σ²(x0) = s²/b² · [1 + 1/n + (y0 - ȳ)²/(b²·Sxx)]，再加测量本身的 σ(y0)²/b²。
    """
    b = cal["slope"]
    if abs(b) < 1e-12:
        raise ValueError("标定曲线斜率为 0，无法反推浓度")
    x0 = (y0 - cal["intercept"]) / b
    var = (cal["s"] ** 2) / (b * b) * (1.0 + 1.0 / cal["n"]
                                    + (y0 - cal["mean_y"]) ** 2 / (b * b * cal["sxx"]))
    if y_err:
        var += (float(y_err) ** 2) / (b * b)
    return {"x": x0, "x_err": math.sqrt(max(0.0, var))}


def stitch(segments, blend=True):
    """把多段谱按 x 顺序拼成一条（E16）。

    segments: [(xs, ys), ...]；重叠区用线性权重过渡，避免接缝处出现台阶。
    返回 (xs, ys, info)，info 里记录每个接缝的重叠范围与没有重叠的间隙。
    "不问就拼"是危险的：两段强度标定不同、或中间真的有断档，都得让人看见，
    所以 info 里把 seams / gaps 都列出来，不闷声处理。
    """
    segs = []
    for xs, ys in segments:
        pairs = [(float(xs[i]), float(ys[i])) for i in range(min(len(xs), len(ys)))]
        if pairs:
            pairs.sort()
            segs.append(pairs)
    if not segs:
        raise ValueError("没有可拼的数据段")
    segs.sort(key=lambda s: s[0][0])

    out_x = [p[0] for p in segs[0]]
    out_y = [p[1] for p in segs[0]]
    seams = []
    gaps = []

    for nxt in segs[1:]:
        nx = [p[0] for p in nxt]
        ny = [p[1] for p in nxt]
        cur_lo, cur_hi = out_x[0], out_x[-1]
        n_lo, n_hi = nx[0], nx[-1]
        ov_lo = max(cur_lo, n_lo)
        ov_hi = min(cur_hi, n_hi)
        if ov_hi > ov_lo:
            seams.append((ov_lo, ov_hi))
            grid = [x for x in nx if ov_lo <= x <= ov_hi]
            if not grid:
                grid = out_x[-1:]
            prev_y = resample(out_x, out_y, grid)
            new_y = resample(nx, ny, grid)
            keep_x, keep_y = [], []
            for i, gx in enumerate(grid):
                if blend and ov_hi > ov_lo:
                    w = (gx - ov_lo) / (ov_hi - ov_lo)
                else:
                    w = 1.0
                keep_x.append(gx)
                keep_y.append(prev_y[i] * (1.0 - w) + new_y[i] * w)
            # 丢掉旧段在重叠区之后的点，再接上新段剩下的部分
            cut = [i for i, x in enumerate(out_x) if x < ov_lo]
            out_x = [out_x[i] for i in cut]
            out_y = [out_y[i] for i in cut]
            out_x.extend(keep_x)
            out_y.extend(keep_y)
            tail = [i for i, x in enumerate(nx) if x > ov_hi]
            out_x.extend(nx[i] for i in tail)
            out_y.extend(ny[i] for i in tail)
        else:
            gaps.append((cur_hi, n_lo))
            out_x.extend(nx)
            out_y.extend(ny)
    info = {"segments": len(segs), "seams": seams, "gaps": gaps,
            "points": len(out_x),
            "x_range": (out_x[0], out_x[-1])}
    return out_x, out_y, info


# ---- E18 批量对齐 / E17 内标归一 ----
def align_shifts(series, ref_index=0, max_shift=None, step=None):
    """把一组谱对齐到参考谱（E18）。

    series: [(xs, ys), ...]；返回 (shifts, aligned)，shifts[i] 是"第 i 条要平移多少"
    （正值表示往大 x 方向挪）。参考谱自身位移记 0。

    不假设"所有谱都同轴"：每对都先重采样到公共区间（xcorr_shift 内部做），
    所以不同仪器、不同起始点的谱也能对。
    """
    if not series:
        return [], []
    ref_index = max(0, min(int(ref_index), len(series) - 1))
    rx, ry = series[ref_index]
    shifts = []
    aligned = []
    for i, (xs, ys) in enumerate(series):
        if i == ref_index:
            shifts.append(0.0)
            aligned.append((list(xs), list(ys)))
            continue
        # xcorr_shift 返回字典 {"shift","corr","grid_step"}（不是裸数字）。
        # 它的 shift 是"y2 相对 y1 偏了多少"，所以修正量要取负：
        # 第一版直接相加，谱被推得更远（+2 的谱越修越偏，实测主峰差到 9.5 cm⁻¹）。
        res = xcorr_shift(rx, ry, xs, ys, max_shift=max_shift, step=step)
        d = float(res["shift"]) if isinstance(res, dict) else float(res)
        sh = -d
        shifts.append(sh)
        aligned.append(([v + sh for v in xs], list(ys)))
    return shifts, aligned


def band_factor(xs, ys, lo, hi, mode="area", baseline=0.0):
    """内标归一因子（E17）：用 [lo, hi] 区间的面积或高度做基准。

    返回 {"factor", "value", "n"}；factor 是"乘多少能让这条谱的内标等于 1"。
    区间内没有点时抛 ValueError——静默返回 1.0 会让人以为归一了，其实没动。
    """
    lo = float(lo)
    hi = float(hi)
    if hi < lo:
        lo, hi = hi, lo
    pts = [(xs[i], ys[i] - baseline) for i in range(min(len(xs), len(ys)))
           if lo <= xs[i] <= hi]
    if len(pts) < 3:
        raise ValueError("内标区间 [%g, %g] 里的点太少（%d 个）" % (lo, hi, len(pts)))
    pts.sort()
    if str(mode).lower() == "height":
        value = max(p[1] for p in pts)
    else:
        value = 0.0
        for i in range(1, len(pts)):
            value += 0.5 * (pts[i][1] + pts[i - 1][1]) * (pts[i][0] - pts[i - 1][0])
    if abs(value) < 1e-12:
        raise ValueError("内标区间的强度约为 0，无法归一")
    return {"factor": 1.0 / value, "value": value, "n": len(pts), "mode": mode}


# ---- E13 数据清洗：平滑 / 裁剪 / 重采样 ----
def savitzky_golay(y, window=7, order=2):
    """Savitzky–Golay 平滑（保峰形，不像滑动平均那样削峰）。

    做法：对窗口内做 order 阶多项式最小二乘，取中心点的拟合值。
    系数只算一次（对每个窗口位置相同），所以整体是 O(n·w) 而不是 O(n·w³)。
    端点用"镜像延拓"，否则两端会被压平。
    """
    n = len(y)
    w = int(window)
    if w % 2 == 0:
        w += 1
    if w < 3 or n < w:
        return [float(v) for v in y]
    w = min(w, n if n % 2 == 1 else n - 1)
    half = w // 2
    k = int(order)
    if k < 0:
        k = 0
    if k >= w:
        k = w - 1

    # 解 (AᵀA) c = Aᵀ y，只保留中心点的系数
    m = k + 1
    ata = [[0.0] * m for _ in range(m)]
    at = [0.0] * m
    for i in range(w):
        t = i - half
        pw = [1.0]
        for _ in range(1, m):
            pw.append(pw[-1] * t)
        for a in range(m):
            at[a] += pw[a]
            for b in range(m):
                ata[a][b] += pw[a] * pw[b]
    # Gauss-Jordan 求 (AᵀA)⁻¹
    aug = [row[:] + [1.0 if i == j else 0.0 for j in range(m)] for i, row in enumerate(ata)]
    for col in range(m):
        piv = max(range(col, m), key=lambda r: abs(aug[r][col]))
        if abs(aug[piv][col]) < 1e-12:
            return [float(v) for v in y]
        aug[col], aug[piv] = aug[piv], aug[col]
        div = aug[col][col]
        aug[col] = [v / div for v in aug[col]]
        for r in range(m):
            if r != col and abs(aug[r][col]) > 1e-15:
                f = aug[r][col]
                aug[r] = [aug[r][c] - f * aug[col][c] for c in range(2 * m)]
    inv = [row[m:] for row in aug]
    # 中心点对应的那行设计向量是 [1, 0, 0, ...]
    coef = [inv[a][0] for a in range(m)]
    weights = []
    for i in range(w):
        t = i - half
        pw = [1.0]
        for _ in range(1, m):
            pw.append(pw[-1] * t)
        weights.append(sum(coef[a] * pw[a] for a in range(m)))

    # 端点用**线性外推**而不是镜像：镜像会把线性信号的斜率折反，
    # 两端因此被压平（实测线性序列在端点误差 0.5 以上）；线性外推对线性信号是精确的。
    head = []
    if half:
        s0 = float(y[1]) - float(y[0])
        for i in range(half, 0, -1):
            head.append(float(y[0]) - s0 * i)
    tail = []
    if half:
        s1 = float(y[n - 1]) - float(y[n - 2])
        for i in range(1, half + 1):
            tail.append(float(y[n - 1]) + s1 * i)
    ext = head + [float(v) for v in y] + tail
    out = []
    for i in range(n):
        acc = 0.0
        for j in range(w):
            acc += weights[j] * ext[i + j]
        out.append(acc)
    return out


def trim(xs, ys, lo=None, hi=None):
    """按 x 区间裁剪，返回 (xs, ys)。区间外的点直接丢掉（不插值）。"""
    out_x, out_y = [], []
    for i in range(min(len(xs), len(ys))):
        x = xs[i]
        if lo is not None and x < lo:
            continue
        if hi is not None and x > hi:
            continue
        out_x.append(x)
        out_y.append(ys[i])
    if len(out_x) < 2:
        raise ValueError("裁剪后少于 2 个点（区间 [%s, %s]）" % (lo, hi))
    return out_x, out_y


def resample_linear(xs, ys, step, lo=None, hi=None):
    """按固定步长重采样（线性插值），用于把不同采样率的谱拉到同一网格。"""
    lo = min(xs) if lo is None else lo
    hi = max(xs) if hi is None else hi
    if step <= 0:
        raise ValueError("步长必须为正")
    n = int(round((hi - lo) / step))
    if n < 1:
        raise ValueError("区间太窄，放不下一个步长")
    grid = [lo + i * step for i in range(n + 1)]
    return grid, resample(xs, ys, grid)
