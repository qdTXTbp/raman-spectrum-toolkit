# -*- coding: utf-8 -*-
"""处理审计与流水线重放（G3 + G1）。

每次处理写一份 JSON 侧车文件：命令行、版本、环境、输入文件指纹、输出文件指纹。
`replay()` 拿这份侧车重跑一遍，输出哈希必须**逐位相同**——这是"可复现"唯一能验证的方式。

设计上的取舍：只记录"能算回来的东西"（路径、大小、SHA-256），不记录时间戳，
这样同一份输入重放时侧车本身也是可比的（时间戳会让每次都很像，却掩盖真实差异）。
"""

import hashlib
import json
import os
import platform
import sys

SCHEMA = 1


def sha256_file(path, chunk=1 << 20):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            block = fh.read(chunk)
            if not block:
                break
            h.update(block)
    return h.hexdigest()


def file_entry(path):
    """一个文件的审计条目：路径、大小、SHA-256。取不到就记 None，不抛。"""
    p = str(path)
    out = {"path": p, "size": None, "sha256": None}
    try:
        out["size"] = os.path.getsize(p)
        out["sha256"] = sha256_file(p)
    except OSError:
        pass
    return out


def build_entry(argv, inputs=None, outputs=None, tool_version="", extra=None):
    """组装侧车内容。inputs/outputs 是路径列表；存在几个就记几个。"""
    entry = {
        "schema": SCHEMA,
        "tool": "jws2csv",
        "tool_version": tool_version,
        "argv": [str(a) for a in argv],
        "env": {"python": sys.version.split()[0], "platform": platform.system()},
        "inputs": [file_entry(p) for p in (inputs or [])],
        "outputs": [file_entry(p) for p in (outputs or []) if os.path.exists(str(p))],
    }
    if extra:
        entry["extra"] = extra
    return entry


def write(path, entry):
    """写侧车。用 sort_keys + 固定缩进，保证同一内容写出来逐字节一致。"""
    text = json.dumps(entry, ensure_ascii=False, indent=2, sort_keys=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
        fh.write("\n")
    return path


def load(path):
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    if data.get("schema") != SCHEMA:
        raise ValueError("侧车版本不支持：%s" % data.get("schema"))
    return data


def compare(before, after):
    """比对两份侧车的输出哈希，返回 {"same": bool, "diffs": [...]}。"""
    b = {os.path.basename(e["path"]): e.get("sha256") for e in before.get("outputs") or []}
    a = {os.path.basename(e["path"]): e.get("sha256") for e in after.get("outputs") or []}
    diffs = []
    for name in sorted(set(b) | set(a)):
        if name not in a:
            diffs.append({"file": name, "why": "重放后没有产出"})
        elif name not in b:
            diffs.append({"file": name, "why": "原始记录里没有这个文件"})
        elif b[name] != a[name]:
            diffs.append({"file": name, "why": "哈希不同",
                          "before": b[name], "after": a[name]})
    return {"same": not diffs, "diffs": diffs, "files": len(b)}
