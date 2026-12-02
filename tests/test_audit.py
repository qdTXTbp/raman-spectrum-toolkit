# -*- coding: utf-8 -*-
"""G1/G3 审计与重放：侧车内容、幂等写、重放逐位相同、篡改能被发现。"""
import glob
import io
import json
import os
import sys
import tempfile
import contextlib

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import audit           # noqa: E402
import jws2csv as J    # noqa: E402

ok = [0, 0]


def check(label, cond, extra=""):
    if cond:
        ok[0] += 1
        print("  [OK] %s %s" % (label, extra))
    else:
        ok[1] += 1
        print("  [FAIL] %s %s" % (label, extra))


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
tmp = tempfile.mkdtemp(prefix="audit_")
os.chdir(tmp)

print("=== 侧车基本结构 ===")
a = os.path.join(tmp, "a.txt")
open(a, "w", encoding="utf-8").write("hello")
entry = audit.build_entry(["--demo", a], inputs=[a], outputs=[a], tool_version="9.9")
check("有 schema / argv / inputs / outputs",
      all(k in entry for k in ("schema", "argv", "inputs", "outputs")))
check("记录了 SHA-256", entry["inputs"][0]["sha256"] == audit.sha256_file(a))
check("记录了版本", entry["tool_version"] == "9.9")

print("=== 写入是幂等的（同内容同字节）===")
f1, f2 = os.path.join(tmp, "s1.json"), os.path.join(tmp, "s2.json")
audit.write(f1, entry)
audit.write(f2, entry)
check("两次写出的文件逐字节相同", open(f1, "rb").read() == open(f2, "rb").read())
check("能被 load 回来", audit.load(f1)["tool_version"] == "9.9")

print("=== 比较逻辑 ===")
same = audit.compare(entry, entry)
check("同一份内容判定相同", same["same"] and same["files"] == 1, same)
other = audit.build_entry(["--demo"], outputs=[], tool_version="9.9")
d = audit.compare(entry, other)
check("少一个输出会被发现", not d["same"] and "没有产出" in d["diffs"][0]["why"],
      d["diffs"][:1])

print("=== 端到端：CLI 侧车 + 重放 ===")
cifs = sorted(glob.glob(os.path.join(ROOT, "工具数据", "晶体结构", "*.cif")))
if not cifs:
    print("  （没有 CIF，跳过端到端）")
else:
    side = os.path.join(tmp, "run.json")
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = J._cli(["--structure", cifs[0], "--structure-png", "s.png",
                     "--audit", side])
    check("第一次运行成功", rc == 0 and os.path.isfile(side))
    data = json.load(open(side, encoding="utf-8"))
    check("侧车记了 1 个输入", len(data["inputs"]) == 1, len(data["inputs"]))
    check("侧车记了输出且有哈希",
          data["outputs"] and len(data["outputs"][0]["sha256"]) == 64)
    check("输出没有被误记成输入",
          all(not e["path"].endswith("s.png") for e in data["inputs"]))

    _h = audit.sha256_file(os.path.join(tmp, "s.png"))
    buf2 = io.StringIO()
    with contextlib.redirect_stdout(buf2):
        rc2 = J._cli(["--replay", side])
    check("重放返回 0（逐位相同）", rc2 == 0, rc2)
    check("重放后 PNG 哈希不变",
          audit.sha256_file(os.path.join(tmp, "s.png")) == _h)
    check("重放输出里写明了逐位相同", "逐位相同" in buf2.getvalue(),
          buf2.getvalue().strip().splitlines()[-1][:40])

print("\n审计自测：通过 %d 项，失败 %d 项" % (ok[0], ok[1]))
sys.exit(1 if ok[1] else 0)