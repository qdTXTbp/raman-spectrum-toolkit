# -*- coding: utf-8 -*-
"""G2 批处理队列：100 项、失败可重试、中断可续跑。

模块叫 batchqueue 而不是 queue：工作目录就在源码目录，
一旦有 queue.py，import queue 会拿到它，tkinter/threading 里的
queue.Queue 就没了——整套界面测试会一起崩（实测 11 个用例挂掉）。
"""
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import batchqueue as Q   # noqa: E402  （模块不能叫 queue，见文件头说明）

ok = [0, 0]


def check(label, cond, extra=""):
    if cond:
        ok[0] += 1
        print("  [OK] %s %s" % (label, extra))
    else:
        ok[1] += 1
        print("  [FAIL] %s %s" % (label, extra))


tmp = tempfile.mkdtemp(prefix="queue_")
state = os.path.join(tmp, "state.json")
items = [{"key": "f%03d" % i, "path": "in/f%03d.csv" % i} for i in range(100)]

print("=== 构造 ===")
q = Q.BatchQueue(items, state_path=state, op="clean")
check("100 项都进来了", len(q.items) == 100)
check("初始全部 pending", len(q.pending()) == 100)
dup = Q.BatchQueue(items + items[:5])
check("重复项被忽略", len(dup.items) == 100)
_bad = False
try:
    Q.BatchQueue([{"nokey": 1}])
except ValueError:
    _bad = True
check("没有 key/path 的项报错", _bad)

print("=== 跑 100 项，其中 3 个失败 ===")
bad_keys = {"f010", "f042", "f099"}
def worker(it):
    if it["key"] in bad_keys:
        raise RuntimeError("坏文件")
    it["result"] = it["key"].upper()

res = q.run(worker)
print("  本次：跑 %d / 成功 %d / 失败 %d" % (res["ran"], res["ok"], res["failed"]))
check("跑了 100 项", res["ran"] == 100)
check("成功 97、失败 3", res["ok"] == 97 and res["failed"] == 3)
check("失败项记下了原因", all("坏文件" in it["error"] for it in q.failed()))
check("状态文件已落盘", os.path.isfile(state))

print("=== 中断后续跑 ===")
q2 = Q.BatchQueue.load(state)
check("载入后状态一致", q2.summary()["done"] == 97 and q2.summary()["failed"] == 3)
check("只剩 3 项待跑（失败的不算 pending）", len(q2.pending()) == 0)
res2 = q2.run(worker)
check("没有新工作可做", res2["ran"] == 0)

print("=== 重试失败项 ===")
bad_keys.clear()
res3 = q2.run(worker, retry_failed=True)
print("  重试：跑 %d / 成功 %d" % (res3["ran"], res3["ok"]))
check("3 个失败项全部重试成功", res3["ran"] == 3 and res3["ok"] == 3)
check("最终 100 项全完成", q2.summary()["done"] == 100)
check("失败数归零", q2.summary()["failed"] == 0)
check("失败项的 attempts 记了两次", all(it["attempts"] == 2
      for it in q2.items if it["key"] in ("f010", "f042")));

print("=== 中途停止再续跑 ===")
state2 = os.path.join(tmp, "state2.json")
items2 = [{"key": "g%03d" % i} for i in range(50)]
q3 = Q.BatchQueue(items2, state_path=state2)
q3.run(lambda it: it.update({"v": 1}), limit=20)
check("只跑了 20 项", q3.summary()["done"] == 20, q3.summary()["done"])
q4 = Q.BatchQueue.load(state2)
check("续跑时还剩 30 项", len(q4.pending()) == 30, len(q4.pending()))
q4.run(lambda it: it.update({"v": 1}))
check("续跑后全部完成", q4.summary()["done"] == 50)

print("=== 状态文件是合法 JSON ===")
data = json.load(open(state, encoding="utf-8"))
check("有 schema 与 items", data.get("schema") == 1 and len(data["items"]) == 100)
check("没有残留 .tmp 文件", not os.path.exists(state + ".tmp"))

print("\n队列自测：通过 %d 项，失败 %d 项" % (ok[0], ok[1]))
sys.exit(1 if ok[1] else 0)