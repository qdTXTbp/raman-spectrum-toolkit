# -*- coding: utf-8 -*-
"""A9 Caglioti 峰形进模拟谱 + A12 SNIP 背景。

峰形用「肩部强度」判断，不用半高宽：模拟谱的峰高被归一成同一值，
更宽的峰会在±0.3° 处留下更多强度，这是能直接量出来的差别。
"""
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import structurelib as SL   # noqa: E402
import xrdlib as X          # noqa: E402

ok = [0, 0]


def check(label, cond, extra=""):
    if cond:
        ok[0] += 1
        print("  [OK] %s %s" % (label, extra))
    else:
        ok[1] += 1
        print("  [FAIL] %s %s" % (label, extra))


cands = []
for root, _d, files in os.walk(os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "工具数据")):
    for f in files:
        if f.lower().endswith(".cif"):
            cands.append(os.path.join(root, f))

model = None
for c in cands:
    try:
        st = SL.parse_cif(open(c, encoding="utf-8", errors="replace").read())
        model = SL.build_model(st)
        break
    except Exception:      # noqa: BLE001
        continue

if model is None:
    print("  （本机没有可解析的 CIF，跳过峰形检查）")
    print("\nA9/A12：通过 0 项，失败 0 项（跳过）")
    sys.exit(0)

print("=== A9 Caglioti 峰形 ===")
# U=0.05,V=0,W=0.002：低角比固定 0.12° 窄，高角比它宽
U, V, W = 0.05, 0.0, 0.002
p_fix = SL.powder_pattern(model, two_theta=(10, 80), fwhm=0.12)
p_cag = SL.powder_pattern(model, two_theta=(10, 80), fwhm=0.12, caglioti=(U, V, W))
check("两种峰形都出得来", len(p_fix["intensity"]) > 100 and len(p_cag["intensity"]) > 100)
check("pattern 记录了 caglioti", p_cag.get("caglioti") == (U, V, W))
check("固定峰形时 caglioti 为 None", p_fix.get("caglioti") is None)


def value_at(pat, x):
    xs, ys = pat["two_theta"], pat["intensity"]
    i = min(range(len(xs)), key=lambda k: abs(xs[k] - x))
    return ys[i]


refl = sorted(p_cag["reflections"], key=lambda r: r["two_theta"])
high = [r for r in refl if r["two_theta"] > 60 and r.get("rel", 0) > 10]
low = [r for r in refl if r["two_theta"] < 25 and r.get("rel", 0) > 30]
if high:
    xh = high[0]["two_theta"]
    hi_c, hi_f = value_at(p_cag, xh + 0.3), value_at(p_fix, xh + 0.3)
    check("高角肩部：Caglioti 版更强（峰更宽）", hi_c > hi_f * 1.05,
          "%.2f vs %.2f" % (hi_c, hi_f))
if low:
    xl = low[0]["two_theta"]
    lo_c, lo_f = value_at(p_cag, xl + 0.15), value_at(p_fix, xl + 0.15)
    check("低角肩部：Caglioti 版更弱（峰更窄）", lo_c < lo_f,
          "%.2f vs %.2f" % (lo_c, lo_f))

print("=== A12 SNIP 背景 ===")
ys = [100 + 20 * math.exp(-i / 50.0) for i in range(400)]
for c, h in ((80, 500), (150, 300), (260, 200)):
    for i in range(len(ys)):
        ys[i] += h * math.exp(-((i - c) ** 2) / (2 * 4.0 ** 2))
bg = X.snip_background(ys)
true_bg = [100 + 20 * math.exp(-i / 50.0) for i in range(400)]
_err = max(abs(bg[i] - true_bg[i]) for i in range(400))
check("短序列背景偏差 < 8（量程 20）", _err < 8, "%.2f" % _err)
check("背景处处不超过原谱", all(bg[i] <= ys[i] + 1e-6 for i in range(400)))

_y2 = list(ys)
_y2[-1] += 400.0          # 人为在最后一点放个大峰
_bg2 = X.snip_background(_y2)
check("尾部突峰不会把背景顶上去", _bg2[-1] < ys[-1] + 50, "%.1f" % _bg2[-1])

print("=== SNIP 接进预处理链 ===")
import jws2csv as J   # noqa: E402

_xs = [float(i) for i in range(400)]
_p = J._plot_opts(None)
_p["baseline"] = "snip"
_out = J._process_signal(list(ys), _p, _xs)
_valley = min(_out[300:380])
check("baseline=snip 把峰间压到接近 0", abs(_valley) < 10, "谷底 %.2f" % _valley)
check("peak 仍保留（>400）", max(_out) > 400, "%.0f" % max(_out))

print("\nA9/A12 自测：通过 %d 项，失败 %d 项" % (ok[0], ok[1]))
sys.exit(1 if ok[1] else 0)
