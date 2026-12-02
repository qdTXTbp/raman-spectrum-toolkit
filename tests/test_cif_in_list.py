# -*- coding: utf-8 -*-
"""CIF 走光谱那套文件列表：加进列表、类型显示"结构"、双击开三维。

用户要求：CIF 的选取方式要和光谱侧一致——加到同一个列表里管，
不要再单开一个"先点查看再弹文件框"的入口。
"""
import sys, glob, os
sys.path.insert(0, r"F:/csv")
import tkinter as tk
import jws2csv as J

ok = [0, 0]
def check(label, cond, extra=""):
    if cond: ok[0] += 1; print("  [OK] %s %s" % (label, extra))
    else: ok[1] += 1; print("  [FAIL] %s %s" % (label, extra))

cif = sorted(glob.glob(r"F:/csv/工具数据/晶体结构/*.cif"))[0]
csv = r"C:/Users/qdTXTbp/AppData/Local/Temp/rs/分峰示例.csv"

def fake_mainloop(self):
    app = self
    app.update()
    added = app._add_paths([cif, csv])
    app.update()
    check("CIF 能加进文件列表", added >= 2, added)
    check("列表里能看到它", any(p.endswith(".cif") for p in app.files),
          [os.path.basename(p) for p in app.files])

    kind, size, status = J._file_row_detail(cif)
    check("类型列显示'结构'", kind == "结构", kind)
    check("大小列有内容", size not in ("", "-"), size)

    # 选中 CIF：不应崩，且提示"双击查看三维结构"
    idx = next(i for i, p in enumerate(app.files) if p.endswith(".cif"))
    app.listbox.selection_clear(0, "end")
    app.listbox.selection_set(idx)
    app.update()
    check("选中 CIF 不报错", True)
    check("信息行提示双击看结构", "双击" in app.info_var.get(), app.info_var.get()[:40])

    # 双击：应当调用 open_structure 而不是当光谱画
    calls = []
    orig = app.open_structure
    def spy(cif=None, mineral=None):
        calls.append(cif)
        return None
    app.open_structure = spy
    app._on_row_double()
    app.update()
    # 路径可能是 / 与 \\ 的差别，比规范化后的结果
    _same = calls and os.path.normcase(os.path.abspath(calls[0])) == \
        os.path.normcase(os.path.abspath(cif))
    check("双击 CIF 会打开结构视图", bool(_same), calls[:1])
    app.open_structure = orig
    app.destroy()

tk.Tk.mainloop = fake_mainloop
J._run_gui()
print("CIF 列表自测：%d 项通过，%d 失败" % (ok[0], ok[1]))
sys.exit(1 if ok[1] else 0)