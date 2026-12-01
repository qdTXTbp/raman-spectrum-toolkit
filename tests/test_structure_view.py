# -*- coding: utf-8 -*-
"""结构视图自测：平移/缩放/三视图的几何行为，以及对话框能否真的打开并出图。

几何部分不依赖 Tk（纯函数、可重复）；界面部分沿用 test_ui_english 的做法，
把 mainloop 换掉，在进程内开一次窗口再检查控件文案（英文模式零中文残留）。
"""
import math
import os
import re
import sys
import tempfile
import time
import tkinter as tk

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import structurelib as S   # noqa: E402
import jws2csv as J        # noqa: E402

ok = [0, 0]
CJK = re.compile(r"[\u4e00-\u9fff]")


def check(label, cond, extra=""):
    ok[0 if cond else 1] += 1
    print("  [%s] %s %s" % ("OK" if cond else "FAIL", label, extra))


CIF_TEXT = """data_Quartz
_cell_length_a 4.9134
_cell_length_b 4.9134
_cell_length_c 5.4052
_cell_angle_alpha 90
_cell_angle_beta 90
_cell_angle_gamma 120
_symmetry_Int_Tables_number 154
loop_
_atom_site_label
_atom_site_fract_x
_atom_site_fract_y
_atom_site_fract_z
Si1 0.4697 0.0 0.6667
O1 0.4135 0.2669 0.1191
"""

TMP = tempfile.mkdtemp(prefix="rst_sview_")
CIF_PATH = os.path.join(TMP, "Quartz.cif")
with open(CIF_PATH, "w", encoding="utf-8") as fh:
    fh.write(CIF_TEXT)

HAVE_PIL = S._HAVE_PIL
MODEL = S.build_model(S.parse_cif(CIF_TEXT))

print("=== 视角控制（不依赖界面）===")
if HAVE_PIL:
    def geo(**kw):
        opts = {"width": 600, "height": 480, "supersample": 1}
        opts.update(kw)
        return S.render_structure(None, MODEL, opts=opts, return_geometry=True)

    base = geo()
    moved = geo(pan_x=120, pan_y=-60)
    dx = sum(a["x"] for a in moved["atoms"]) / len(moved["atoms"]) \
        - sum(a["x"] for a in base["atoms"]) / len(base["atoms"])
    dy = sum(a["y"] for a in moved["atoms"]) / len(moved["atoms"]) \
        - sum(a["y"] for a in base["atoms"]) / len(base["atoms"])
    check("平移 X 与设定一致", abs(dx - 120) < 1.5, "%.1f px" % dx)
    check("平移 Y 与设定一致", abs(dy + 60) < 1.5, "%.1f px" % dy)

    wide = geo(zoom=2.0)
    wid_x = max(a["x"] for a in wide["atoms"]) - min(a["x"] for a in wide["atoms"])
    base_x = max(a["x"] for a in base["atoms"]) - min(a["x"] for a in base["atoms"])
    check("放大 2 倍后画幅约翻倍", 1.7 < wid_x / base_x < 2.3, "%.2f×" % (wid_x / base_x))

    near = geo(zoom=0.5)
    near_x = max(a["x"] for a in near["atoms"]) - min(a["x"] for a in near["atoms"])
    check("缩小后画幅变小", near_x < base_x * 0.75, "%.2f×" % (near_x / base_x))

    rot_y = geo(yaw=1.4)
    check("旋转后几何确实变了",
          abs(sum(a["x"] for a in rot_y["atoms"]) - sum(a["x"] for a in base["atoms"])) > 1,
          "")

    print("=== 三视图 ===")
    out = os.path.join(TMP, "three.png")
    res = S.render_three_views(out, MODEL, titles=["沿 a 轴", "沿 b 轴", "沿 c 轴"],
                               opts={"panel_width": 300, "panel_height": 260})
    check("三视图文件已生成", os.path.isfile(out) and os.path.getsize(out) > 5000,
          os.path.getsize(out) if os.path.exists(out) else 0)
    check("三面板", len(res["panels"]) == 3, len(res["panels"]))
    hints = [(p["axis"], p["horizontal"], p["vertical"]) for p in res["panels"]]
    check("沿 a：横 c 纵 b", hints[0] == ("a", "c", "b"), hints[0])
    check("沿 b：横 a 纵 c", hints[1] == ("b", "a", "c"), hints[1])
    check("沿 c：横 a 纵 b", hints[2] == ("c", "a", "b"), hints[2])
    check("画布宽度 = 3 面板 + 间距",
          res["width"] == 300 * 3 + 18 * 4, res["width"])
    same = S.render_three_views(None, MODEL, opts={"panel_width": 200, "panel_height": 180})
    check("不落盘也能拿图", same["image"] is not None and same["path"] is None)
else:
    print("  跳过：没有 Pillow")

print("=== 对话框 ===")
if not (HAVE_PIL and J.structurelib is not None):
    print("  跳过：缺少 Pillow 或 structurelib")
else:
    import tkinter.filedialog as fd
    import tkinter.messagebox as mb
    mb.showinfo = lambda *a, **k: None
    mb.showwarning = lambda *a, **k: None
    mb.showerror = lambda *a, **k: None
    fd.askopenfilename = lambda *a, **k: CIF_PATH
    fd.asksaveasfilename = lambda *a, **k: os.path.join(TMP, "exported.png")

    def walk(w, out, seen):
        for c in w.winfo_children():
            if id(c) not in seen:
                seen.add(id(c))
                out.append(c)
            walk(c, out, seen)

    def all_widgets(win):
        items = []
        walk(win, items, set())
        return [win] + items

    def texts(win):
        items = []
        for w in all_widgets(win):
            try:
                cls = w.winfo_class()
            except Exception:
                continue
            if cls in ("TLabel", "TButton", "TCheckbutton", "TRadiobutton",
                       "TLabelFrame", "TLabelframe"):
                try:
                    t = str(w.cget("text"))
                except Exception:
                    t = ""
                if t:
                    items.append((cls, t))
        return items

    def fake_mainloop(self):
        app = self
        app.update()
        win = app.open_structure(cif=CIF_PATH)
        check("对话框已创建", win is not None)
        if win is None:
            return app.destroy()
        app.update()
        win.update()
        win.after(120, lambda: None)
        for _ in range(4):
            app.update()
        canvases = [w for w in all_widgets(win) if w.winfo_class() == "Canvas"]
        check("有画布", bool(canvases), len(canvases))
        if canvases:
            items = canvases[0].find_all()
            check("画布上已画出内容", len(items) > 0, len(items))
        labels = [t for _c, t in texts(win)]
        bodies = []
        for w in all_widgets(win):
            if w.winfo_class() == "Text":
                try:
                    bodies.append(w.get("1.0", "end"))
                except Exception:
                    pass
        info = "\n".join(bodies)
        check("信息面板列出了空间群信息",
              ("P 32 2 1" in info) or ("IT 号：154" in info),
              info[:40].replace("\n", " | "))
        check("信息面板列出了晶胞与配位",
              "4.9134" in info and ("配位" in info or "Coordination" in info),
              info[:60].replace("\n", " | "))
        check("底部有导出按钮",
              any("导出" in t for t in labels), [t for t in labels if "导出" in t][:3])
        check("底部有三视图按钮", any("三视图" in t for t in labels))

        # 导出按钮要真的落盘（拦掉保存对话框，直接给路径）
        _save_dir = tempfile.mkdtemp(prefix="rst_exp_")
        _shots = {"current": os.path.join(_save_dir, "cur.png"),
                  "three": os.path.join(_save_dir, "three.png")}
        # filedialog 是在 _run_gui 内部 import 的，只能改模块对象本身
        import tkinter.filedialog as _fd
        _orig_ask = _fd.asksaveasfilename
        _queue = [_shots["current"], _shots["three"]]
        _fd.asksaveasfilename = lambda **kw: _queue.pop(0) if _queue else ""
        try:
            btns = [w for w in all_widgets(win) if w.winfo_class() == "TButton"]
            cur_btn = [b for b in btns if "当前视角" in str(b.cget("text"))]
            three_btn = [b for b in btns if "三视图" in str(b.cget("text"))]
            check("有「导出当前视角」按钮", bool(cur_btn))
            if cur_btn:
                cur_btn[0].invoke()
                for _ in range(3):
                    app.update()
                check("导出当前视角已落盘",
                      os.path.isfile(_shots["current"])
                      and os.path.getsize(_shots["current"]) > 10000,
                      os.path.getsize(_shots["current"]) if os.path.exists(_shots["current"]) else 0)
            if three_btn:
                three_btn[0].invoke()
                for _ in range(3):
                    app.update()
                check("导出三视图已落盘",
                      os.path.isfile(_shots["three"])
                      and os.path.getsize(_shots["three"]) > 10000,
                      os.path.getsize(_shots["three"]) if os.path.exists(_shots["three"]) else 0)
        finally:
            _fd.asksaveasfilename = _orig_ask

        J.set_ui_lang("en", persist=False, apply_now=True)
        app.update()
        win2 = app.open_structure(cif=CIF_PATH)
        for _ in range(4):
            app.update()
        if win2 is not None:
            bad = [t for _c, t in texts(win2) if CJK.search(t)]
            check("英文模式下结构窗口无中文残留", not bad, bad[:4])
            win2.destroy()
        else:
            check("英文模式下结构窗口可打开", False)
        J.set_ui_lang("zh", persist=False, apply_now=True)
        win.destroy()

        # 在线检索窗口：用假数据跑通"检索 → 列表 → 下载 → 打开结构"
        if J.structure_db is not None:
            fake_rows = [{"source": "cod", "id": "9005251", "name": "Quartz",
                          "formula": "Si O2"}]
            saved_cif = os.path.join(TMP, "from_db.cif")

            def fake_search_all(q, **kw):
                return fake_rows, {}

            def fake_fetch_cif(entry, **kw):
                with open(saved_cif, "w", encoding="utf-8") as fh:
                    fh.write(CIF_TEXT)
                return {"ok": True, "path": saved_cif, "mineral": "Quartz"}

            J.structure_db.search_all = fake_search_all
            J.structure_db.fetch_cif = fake_fetch_cif
            if getattr(app, "_structure_win", None) is not None:
                app._structure_win.destroy()
                app._structure_win = None
            swin = app.open_struct_search(query="Quartz")
            check("检索窗口已创建", swin is not None)
            if swin is not None:
                for _ in range(40):
                    app.update()
                    time.sleep(0.04)
                trees = [w for w in all_widgets(swin) if w.winfo_class() == "Treeview"]
                check("检索窗口有结果列表", bool(trees))
                rows = trees[0].get_children() if trees else ()
                check("检索结果已填入列表", len(rows) >= 1, len(rows))
                if rows:
                    trees[0].selection_set(rows[0])
                    btns = [w for w in all_widgets(swin)
                            if w.winfo_class() == "TButton" and "下载" in str(w.cget("text"))]
                    check("有「下载并查看」按钮", bool(btns), len(btns))
                    if btns:
                        btns[0].invoke()
                        for _ in range(40):
                            app.update()
                            time.sleep(0.04)
                        opened = getattr(app, "_structure_win", None)
                        check("下载后自动打开结构窗口", opened is not None
                              and os.path.isfile(saved_cif))
                        if opened is not None:
                            opened.destroy()
                            app._structure_win = None
            try:
                swin.destroy()
            except Exception:
                pass

            J.set_ui_lang("en", persist=False, apply_now=True)
            app.update()
            swin_en = app.open_struct_search(query="Quartz")
            for _ in range(30):
                app.update()
                time.sleep(0.04)
            if swin_en is not None:
                bad_en = [t for _c, t in texts(swin_en) if CJK.search(t)]
                check("英文模式下检索窗口无中文残留", not bad_en, bad_en[:4])
                swin_en.destroy()
            else:
                check("英文模式下检索窗口可打开", False)
            J.set_ui_lang("zh", persist=False, apply_now=True)
        app.destroy()

    tk.Tk.mainloop = fake_mainloop
    J._run_gui()

import shutil
shutil.rmtree(TMP, ignore_errors=True)

print()
print("结构视图自测：通过 %d 项，失败 %d 项" % (ok[0], ok[1]))
sys.exit(1 if ok[1] else 0)
