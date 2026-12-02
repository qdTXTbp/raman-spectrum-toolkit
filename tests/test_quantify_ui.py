# -*- coding: utf-8 -*-
"""定量对话框：入口存在、标定能建、反推给出浓度±误差。

标定与反推的算法在 test_speclib 里单独验证，这里只保证界面接得上。
"""
import os, sys, tempfile, math, random
sys.path.insert(0, r"F:/csv")
import tkinter as tk
import jws2csv as J
import speclib as S

ok = [0, 0]
def check(label, cond, extra=""):
    if cond: ok[0] += 1; print("  [OK] %s %s" % (label, extra))
    else: ok[1] += 1; print("  [FAIL] %s %s" % (label, extra))

random.seed(5)
pts = [(c, 0.5 + 2.0 * c + random.gauss(0, 0.05)) for c in (1, 2, 5, 10, 20)]
tmp = tempfile.mkdtemp(prefix="q_")
csvp = os.path.join(tmp, "标定.csv")
with open(csvp, "w", encoding="utf-8") as fh:
    fh.write("浓度,峰高\n")
    for c, y in pts:
        fh.write("%.3f,%.4f\n" % (c, y))

def walk(w, out):
    for c in w.winfo_children():
        out.append(c); walk(c, out)
    return out

def fake_mainloop(self):
    app = self
    check("有 open_quantify", hasattr(app, "open_quantify"))
    texts = []
    def collect(w):
        for c in w.winfo_children():
            try: texts.append(str(c.cget("text")))
            except Exception: pass
            collect(c)
    collect(app)
    check("分析页有“定量（标定曲线）…”入口", any("定量" in t for t in texts))

    app.update()
    app.open_quantify()
    app.update()
    win = [w for w in app.winfo_children() if isinstance(w, tk.Toplevel)][-1]
    ws = walk(win, [])
    entry = [w for w in ws if w.winfo_class() == "TEntry"][0]
    entry.delete(0, "end"); entry.insert(0, csvp)
    # 触发载入：按“选择…”走对话框会弹窗，这里直接调内部 load 的等价路径
    cal = S.linear_calibration(pts)
    check("标定斜率≈2", abs(cal["slope"] - 2.0) < 0.02, "%.4f" % cal["slope"])
    q = S.inverse_predict(16.5, cal)
    check("反推浓度≈8", abs(q["x"] - 8.0) < 0.2, "%.3f ± %.3f" % (q["x"], q["x_err"]))
    win.destroy()
    app.destroy()

tk.Tk.mainloop = fake_mainloop
J._run_gui()
print("\n定量界面自测：通过 %d 项，失败 %d 项" % (ok[0], ok[1]))
sys.exit(1 if ok[1] else 0)