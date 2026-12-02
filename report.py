# -*- coding: utf-8 -*-
"""报告模板（G4）：从审计侧车生成 HTML 报告，两套模板。

- **journal（期刊）**：只留方法与结果——命令行、输入文件、输出文件、工具版本。
  审稿人要能照着复现，所以要短、要能读。
- **internal（内部）**：把环境、全部哈希、提醒都摆出来，用于排查与留档。

为什么从侧车生成而不是让用户填：报告里的每个数字都必须能溯源到一个文件哈希，
手填的报告迟早会和数据脱节。
"""

import html
import os

SCHEMA = 1
STYLES = ("journal", "internal")


def _esc(text):
    return html.escape(str(text), quote=True)


def _short_sha(sha):
    return (sha or "")[:16] + "..." if sha else "—"


def _size_text(n):
    if n is None:
        return "—"
    n = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return ("%d %s" % (n, unit)) if unit == "B" else ("%.1f %s" % (n, unit))
        n /= 1024.0
    return "%.1f GB" % n


def _file_rows(items, full_hash=False):
    rows = []
    for e in items or []:
        name = os.path.basename(str(e.get("path") or ""))
        sha = e.get("sha256") or ""
        shown = sha if full_hash else _short_sha(sha)
        rows.append("<tr><td>%s</td><td class=\"num\">%s</td>"
                    "<td class=\"mono\" title=\"%s\">%s</td></tr>"
                    % (_esc(name), _size_text(e.get("size")), _esc(sha), _esc(shown)))
    return "\n".join(rows)


_BASE_CSS = (
    "body{font-family:\"Times New Roman\",SimSun,serif;max-width:900px;"
    "margin:36px auto;color:#1b1f24;line-height:1.55}"
    "h1{font-size:24px;margin:0 0 4px}"
    "h2{font-size:16px;margin:26px 0 8px;border-bottom:1px solid #d6dde6;padding-bottom:4px}"
    "table{border-collapse:collapse;width:100%;font-size:13px}"
    "th,td{padding:5px 8px;border-bottom:1px solid #e6ebf1;text-align:left}"
    "th{color:#475569;font-weight:600}"
    ".num{text-align:right;white-space:nowrap}"
    ".mono{font-family:Consolas,monospace;font-size:12px}"
    "code{font-family:Consolas,monospace;background:#f4f6f9;padding:2px 5px;border-radius:3px}"
    ".meta{color:#64748b;font-size:12px}"
    ".warn{background:#fff8e6;border-left:3px solid #f0b429;padding:8px 12px;"
    "margin:10px 0;font-size:13px}"
)


def _css(style):
    if style == "journal":
        return _BASE_CSS + "body{max-width:780px}.mono{font-size:11px}"
    return _BASE_CSS + ".mono{font-size:11px}"


def render(entry, style="journal", title="", notes=None):
    """把一份审计侧车渲染成 HTML 报告。style: journal / internal。"""
    if style not in STYLES:
        raise ValueError("不认识的报告模板：%s（可选 %s）" % (style, "/".join(STYLES)))
    if not isinstance(entry, dict) or "outputs" not in entry:
        raise ValueError("侧车内容不像 audit 记录（缺 outputs）")

    argv = " ".join(entry.get("argv") or [])
    inputs = entry.get("inputs") or []
    outputs = entry.get("outputs") or []
    env = entry.get("env") or {}
    full = (style == "internal")
    head = title or "分析报告"

    parts = [
        "<!DOCTYPE html>",
        "<html lang=\"zh\"><head><meta charset=\"utf-8\">",
        "<title>%s</title><style>%s</style></head><body>" % (_esc(head), _css(style)),
        "<h1>%s</h1>" % _esc(head),
        "<p class=\"meta\">工具 jws2csv %s · 报告模板 %s</p>"
        % (_esc(entry.get("tool_version") or "—"), _esc(style)),
    ]

    parts.append("<h2>复现命令</h2>")
    parts.append("<p><code>%s</code></p>" % _esc(argv or "（未记录命令行）"))

    parts.append("<h2>输入文件</h2>")
    if inputs:
        parts.append("<table><tr><th>文件</th><th class=\"num\">大小</th>"
                     "<th>SHA-256</th></tr>%s</table>" % _file_rows(inputs, full))
    else:
        parts.append("<p class=\"meta\">（侧车里没有输入文件记录）</p>")

    parts.append("<h2>输出文件</h2>")
    if outputs:
        parts.append("<table><tr><th>文件</th><th class=\"num\">大小</th>"
                     "<th>SHA-256</th></tr>%s</table>" % _file_rows(outputs, full))
    else:
        parts.append("<p class=\"meta\">（侧车里没有输出文件记录）</p>")

    if full:
        parts.append("<h2>环境</h2><table>")
        for k, v in sorted(env.items()):
            parts.append("<tr><th>%s</th><td class=\"mono\">%s</td></tr>"
                         % (_esc(k), _esc(v)))
        parts.append("</table>")

    for note in (notes or []):
        parts.append("<div class=\"warn\">%s</div>" % _esc(note))

    parts.append("<p class=\"meta\">报告由 audit 侧车生成；表中哈希可与实际文件核对。</p>")
    parts.append("</body></html>")
    return "\n".join(parts)


def write(path, entry, style="journal", title="", notes=None):
    text = render(entry, style=style, title=title, notes=notes)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    return path