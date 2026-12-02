# -*- coding: utf-8 -*-
"""批处理队列（G2）：跑一批文件，失败可重试、中断可续跑。

状态存成一个 JSON，**每处理完一项就落盘**——不是最后才写。
中途崩了、按了 Ctrl+C、机器重启，下次 resume() 从没做完的地方接着跑。

状态文件用"写临时文件再 rename"的方式更新，避免写到一半断电留下半个 JSON。
"""

import json
import os
import time

SCHEMA = 1
PENDING = "pending"
DONE = "done"
FAILED = "failed"


def _atomic_write(path, text):
    tmp = str(path) + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    os.replace(tmp, str(path))


class BatchQueue(object):
    """一批待处理项 + 它们的完成状态。

    items: [{"key": 唯一名, "path": 输入路径, ...}]
    """

    def __init__(self, items, state_path=None, op=""):
        self.items = []
        seen = set()
        for it in items:
            item = dict(it)
            key = str(item.get("key") or item.get("path") or "")
            if not key:
                raise ValueError("每一项都必须有 key 或 path")
            if key in seen:
                continue          # 重复项直接跳过，免得同一文件被跑两遍
            seen.add(key)
            item["key"] = key
            item.setdefault("status", PENDING)
            item.setdefault("attempts", 0)
            item.setdefault("error", "")
            self.items.append(item)
        self.state_path = str(state_path) if state_path else None
        self.op = op

    # ---------- 状态 ----------
    def pending(self):
        return [it for it in self.items if it["status"] == PENDING]

    def failed(self):
        return [it for it in self.items if it["status"] == FAILED]

    def done(self):
        return [it for it in self.items if it["status"] == DONE]

    def summary(self):
        return {"total": len(self.items), "done": len(self.done()),
                "failed": len(self.failed()), "pending": len(self.pending()),
                "op": self.op}

    def to_dict(self):
        return {"schema": SCHEMA, "op": self.op, "items": self.items}

    def save(self, path=None):
        target = path or self.state_path
        if not target:
            return None
        _atomic_write(target, json.dumps(self.to_dict(), ensure_ascii=False,
                                    indent=2, sort_keys=True) + "\n")
        self.state_path = str(target)
        return target

    @classmethod
    def load(cls, path):
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        if data.get("schema") != SCHEMA:
            raise ValueError("队列状态版本不支持：%s" % data.get("schema"))
        q = cls(data.get("items") or [], state_path=path, op=data.get("op") or "")
        return q

    # ---------- 执行 ----------
    def run(self, worker, retry_failed=False, limit=None, on_progress=None):
        """逐个处理 pending（可选：先重试 failed）。返回本次的处理统计。

        worker(item) 抛异常即视为该项失败，异常文本记进 item["error"]，
        **队列继续跑**——一个坏文件不该让 99 个好文件白等。
        """
        if retry_failed:
            for it in self.failed():
                it["status"] = PENDING
                it["error"] = ""
        todo = self.pending()
        if limit is not None:
            todo = todo[:int(limit)]
        ok = fail = 0
        for it in todo:
            it["attempts"] = int(it.get("attempts") or 0) + 1
            try:
                worker(it)
                it["status"] = DONE
                it["error"] = ""
                ok += 1
            except Exception as exc:      # noqa: BLE001
                it["status"] = FAILED
                it["error"] = "%s: %s" % (type(exc).__name__, exc)
                fail += 1
            if self.state_path:
                self.save()          # 每项落盘，中断也不丢进度
            if on_progress:
                on_progress(it, self.summary())
        return {"ran": len(todo), "ok": ok, "failed": fail,
                "summary": self.summary()}