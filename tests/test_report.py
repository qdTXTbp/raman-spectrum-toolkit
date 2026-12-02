# -*- coding: utf-8 -*-
"""G4 报告模板：两套模板各自能渲染，且数字必须与侧车对得上。

报告最容易出的错不是排版，是**数字与数据脱节**。这里逐条比对：
报告里的哈希必须等于实际文件的 SHA-256，缺一个就不算通过。
"""
import glob
import io
import json
import os
import re
import sys
import tempfile
import contextlib

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import audit           # noqa: E402
import report          # noqa: E402
import jws2csv as J    # noqa: E402

ok = [0, 0]


def check(label, cond, extra=""):
    if cond:
        ok[0] += 1
        print("  [OK] %s %s" % (label, extra))
    else:
        ok[1] += 1
        print("  [FAIL] %s %s" % (label, extra))


print("=== 模板基本行为 ===")
fake = {"schema": 1, "tool": "jws2csv", "tool_version": "9.9",
        "argv": ["--demo", "a.csv"], "env": {"python": "3.11", "platform": "Linux"},
        "inputs": [{"path": "/x/a.csv", "size": 2048, "sha256": "ab" * 32}],
        "outputs": [{"path": "/x/b.png", "size": 4096, "sha256": "cd" * 32}]}
j = report.render(fake, style="journal", title="标题J")
i = report.render(fake, style="internal", title="标题I")
check("期刊模板含标题与命令", "标题J" in j and "--demo" in j)
check("期刊模板不含环境表", "python" not in j)
check("内部模板含环境", "python" in i and "3.11" in i)
check("两套模板都给出完整哈希（title 属性）", ("ab" * 32) in j and ("cd" * 32) in i)
check("文件名出现在表里", "a.csv" in j and "b.png" in j)

_bad = False
try:
    report.render(fake, style="nope")
except ValueError:
    _bad = True
check("未知模板报错", _bad)
_bad2 = False
try:
    report.render({"argv": []}, style="journal")
except ValueError:
    _bad2 = True
check("不像侧车的内容报错", _bad2)

print("=== HTML 转义 ===")
evil = dict(fake)
evil["argv"] = ["--demo", "<script>alert(1)</script>"]
h = report.render(evil, style="journal")
check("尖括号被转义", "<script>alert" not in h and "&lt;script&gt;" in h)

print("=== 端到端：报告数字要与侧车一致 ===")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
cifs = sorted(glob.glob(os.path.join(ROOT, "工具数据", "晶体结构", "*.cif")))
if not cifs:
    print("  （没有 CIF，跳过端到端）")
else:
    tmp = tempfile.mkdtemp(prefix="report_")
    os.chdir(tmp)
    for style in ("journal", "internal"):
        out = "r_%s.html" % style
        side = "r_%s.json" % style
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = J._cli(["--structure", cifs[0], "--structure-png", "s.png",
                         "--audit", side, "--report", out,
                         "--report-style", style, "--report-title", "报告%s" % style])
        check("%s：命令成功且报告存在" % style, rc == 0 and os.path.isfile(out))
        html = open(out, encoding="utf-8").read()
        data = json.load(open(side, encoding="utf-8"))
        _by_name = {os.path.basename(e["path"]): e["sha256"] for e in data["outputs"]}
        sha = _by_name.get("s.png", "")
        check("%s：侧车里有 s.png 的输出哈希" % style, bool(sha), sorted(_by_name))
        check("%s：报告里带着输出文件的真实哈希" % style, sha in html, sha[:12])
        check("%s：哈希与文件对得上" % style,
              sha == audit.sha256_file(os.path.join(tmp, "s.png")))
        check("%s：报告标题生效" % style, "报告%s" % style in html)
        check("%s：报告里能看到输入文件名" % style,
              os.path.basename(cifs[0]) in html)

print("\n报告自测：通过 %d 项，失败 %d 项" % (ok[0], ok[1]))
sys.exit(1 if ok[1] else 0)