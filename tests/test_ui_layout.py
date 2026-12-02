# -*- coding: utf-8 -*-
"""界面重构自测：工具栏、文件表、筛选、折叠面板、图表缩放、拖放接线。

为什么这些断言值得写：界面重构最容易"看着对、用起来错"——
比如 Treeview 的 selection_set 是替换而 Listbox 是累加，多选工具就会退化；
又比如缩放改变了坐标映射，点击补峰就会标到错误位置。
"""
import os
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import tkinter as tk   # noqa: E402
import jws2csv as T    # noqa: E402

ok = [0, 0]


def check(label, cond, extra=""):
    if cond:
        ok[0] += 1
        print("  [OK] %s %s" % (label, extra if extra != "" else ""))
    else:
        ok[1] += 1
        print("  [FAIL] %s %s" % (label, extra))


def walk(w):
    yield w
    for c in w.winfo_children():
        yield from walk(c)


class Ev(object):
    def __init__(self, x=0, y=0, delta=120):
        self.x, self.y, self.delta = x, y, delta
        self.x_root, self.y_root = x, y


def fake_mainloop(self):
    app = self
    app.update()

    print("=== 工具栏 ===")
    btns = [str(w.cget("text")) for w in walk(app) if w.winfo_class() == "TButton"]
    for want in ("添加文件", "添加文件夹", "开始转换", "保存为 PNG", "分析报告",
                 "结构视图…", "在线检索…", "衍射比对…", "设置…"):
        check("工具栏按钮「%s」" % want, want in btns)
    for seq, name in (("<Control-o>", "Ctrl+O"), ("<Control-O>", "Ctrl+Shift+O"),
                      ("<F5>", "F5"), ("<Control-s>", "Ctrl+S"),
                      ("<Control-S>", "Ctrl+Shift+C"), ("<Control-Key-0>", "Ctrl+0")):
        check("快捷键 %s 已绑定" % name, bool(app.bind_all(seq)))

    print("=== 左侧工作台选项卡 ===")
    nb = getattr(app, "left_nb", None)
    check("左侧是选项卡工作台", nb is not None and nb.winfo_class() == "TNotebook")
    if nb is not None:
        tabs = [nb.tab(i, "text") for i in range(nb.index("end"))]
        check("四个选项卡（文件/检索/结构/分析）", tabs == ["文件", "检索", "结构", "分析"], tabs)

    print("=== 文件表与筛选 ===")
    tmp = tempfile.mkdtemp(prefix="ui_layout_")
    files = []
    for name in ("alpha.csv", "beta.csv", "gamma.jws"):
        p = os.path.join(tmp, name)
        with open(p, "w", encoding="utf-8") as fh:
            fh.write("100,1\n110,2\n120,3\n")
        files.append(p)
    app._add_paths(files)
    app.update()
    check("文件表是 Treeview", app.tree.winfo_class() == "Treeview")
    check("四列（名称/类型/大小/状态）", tuple(app.tree["columns"]) ==
          ("name", "kind", "size", "status"), app.tree["columns"])
    check("加入 3 个文件", app.listbox.size() == 3, app.listbox.size())
    vals = app.tree.item(app.tree.get_children()[0], "values")
    check("行里带类型", len(vals) >= 4 and vals[1] == "CSV", vals[:2])

    app.filter_var.set("beta")
    app.update()
    vis = app.tree.get_children()
    check("筛选只剩 1 行", len(vis) == 1, len(vis))
    check("筛选不影响文件列表", len(app.files) == 3, len(app.files))
    app.filter_var.set("")
    app.update()
    check("清空筛选后 3 行都回来", len(app.tree.get_children()) == 3,
          len(app.tree.get_children()))

    app.listbox.selection_clear(0, "end")
    app.listbox.selection_set(0)
    app.listbox.selection_set(1)          # Listbox 语义：累加
    app.update()
    check("多选是累加（Treeview 适配器改对了）", app.listbox.curselection() == (0, 1),
          app.listbox.curselection())
    app.listbox.selection_clear(0, "end")
    app.listbox.selection_set(0, "end")
    check("区间选择", app.listbox.curselection() == (0, 1, 2), app.listbox.curselection())

    print("=== 最近打开 ===")
    rec = T.recent_files()
    check("最近打开记录了文件", len(rec) >= 3, len(rec))
    check("最近打开是绝对路径", all(os.path.isabs(p) for p in rec[:3]))

    print("=== 折叠面板 ===")
    setf = [w for w in walk(app) if w.winfo_class() == "TLabelframe"
            and "图表设置" in str(w.cget("text"))]
    check("图表设置默认收起", bool(setf) and not setf[0].winfo_ismapped())
    app.set_toggle.invoke()
    app.update()
    check("点一次展开", bool(setf) and setf[0].winfo_ismapped())
    app.set_toggle.invoke()
    app.update()
    check("再点收起", bool(setf) and not setf[0].winfo_ismapped())
    check("收起时有摘要", bool(app.set_summary.get()), app.set_summary.get())
    logf = [w for w in walk(app) if w.winfo_class() == "TLabelframe"
            and "运行日志" in str(w.cget("text"))]
    check("日志面板存在", bool(logf))
    check("日志默认展开（占满下方剩余空间）",
          bool(logf) and logf[0].winfo_ismapped())
    app.log_toggle.invoke()
    app.update()
    check("日志可收起", bool(logf) and not logf[0].winfo_ismapped())
    app.log_toggle.invoke()
    app.update()
    check("日志可再展开", bool(logf) and logf[0].winfo_ismapped())

    print("=== 图表缩放 ===")
    app.listbox.selection_clear(0, "end")
    app.listbox.selection_set(0)
    app.preview_selected()
    app.update()
    # 批跑时窗口可能还没完成布局（画布宽 <60 时 _paint 会直接返回），
    # 这里等视图映射真正建立再断言，否则测的是时序而不是功能。
    for _ in range(60):
        app.update()
        if app._view:
            break
        time.sleep(0.02)
    if app._last_draw and not app._view:
        app._paint(*app._last_draw)
        app.update()
    v = app._view
    check("有视图映射", bool(v))
    if v:
        cx = int(v["ml"] + v["pw"] / 2)
        cy = int(v["mt"] + v["ph"] / 2)
        span0 = v["xmax"] - v["xmin"]
        app._on_wheel(Ev(cx, cy))
        app.update()
        check("滚轮放大 X（区间变窄）", (app._view["xmax"] - app._view["xmin"]) < span0 * 0.95,
              "%.1f -> %.1f" % (span0, app._view["xmax"] - app._view["xmin"]))
        check("缩放后 _view 跟着更新（点击换算不失真）",
              abs(app._view["xmin"] - app._zoom["x"][0]) < 1e-6,
              (app._view["xmin"], app._zoom["x"][0]))
        yspan = app._view["ymax"] - app._view["ymin"]
        app._on_shift_wheel(Ev(cx, cy))
        app.update()
        check("Shift+滚轮缩放 Y", (app._view["ymax"] - app._view["ymin"]) < yspan * 0.95)
        app._pan_start(Ev(cx, cy))
        xb = app._view["xmin"]
        app._pan_move(Ev(cx + 60, cy))
        app.update()
        check("中键拖动平移", abs(app._view["xmin"] - xb) > 1e-9)
        app._pan_end()
        app.reset_zoom()
        app.update()
        check("适应窗口清空缩放", app._zoom is None)
        app._on_hover(Ev(cx, cy))
        app.update()
        check("悬停画出十字线与读数", len(app.canvas.find_withtag("hover")) >= 3,
              len(app.canvas.find_withtag("hover")))

    print("=== 拖放 ===")
    check("Windows 上拖放已接线", app._drag_drop_ok is True, app._drag_drop_ok)
    n0 = app.listbox.size()
    app._on_drop_paths([os.path.join(tmp, "dropped.csv")])
    app.update()
    check("拖放回调不会崩（不存在的文件加 0）", app.listbox.size() == n0, app.listbox.size())

    print("=== 英文模式 ===")
    import re
    CJK = re.compile(r"[\u4e00-\u9fff]")
    T.set_ui_lang("en", persist=False, apply_now=True)
    app.update()
    bad = [t for _c, t in [(w, str(w.cget("text"))) for w in walk(app)
                           if w.winfo_class() in ("TButton", "TLabel")]
           if CJK.search(t)]
    check("英文模式下新控件无中文残留", not bad, bad[:4])
    T.set_ui_lang("zh", persist=False, apply_now=True)

    app.destroy()


print("=== 界面重构自测 ===")
tk.Tk.mainloop = fake_mainloop
try:
    T._run_gui()
except SystemExit:
    raise
except Exception as exc:      # noqa: BLE001
    ok[1] += 1
    print("  [FAIL] 启动异常 %r" % (exc,))

print("\n界面重构自测：通过 %d 项，失败 %d 项" % (ok[0], ok[1]))
sys.exit(1 if ok[1] else 0)
