# -*- coding: utf-8 -*-
"""矿物晶体结构数据库客户端：COD / AMCSD / RRUFF 的检索与 CIF 获取。

为什么做成"多源 + 多镜像 + 可注入 fetcher"：
  * 这三个站点国内访问都不稳定（实测本机对 rruff.net / crystallography.net 超时，
    mindat 直接 403 人机验证），单一路径必然失败——所以每个源都带一组候选 base URL，
    按顺序试，谁先通用谁，并把成功过的记进设置，下次优先。
  * 网络不可用时也要能跑测试：所有 HTTP 都走可注入的 fetch(url)->str，
    测试里换成假数据即可，不需要联网、不需要打桩库。
  * 不依赖 pymatgen / requests / larixite 这些重库；larixite 若装了则额外支持
    AMCSD 本地 SQLite 离线检索（装了就用，没装就跳过）。

对外只抛 DBError(code)，文案由界面层翻译，保持中英双语与 --lang en 零残留。
"""
from __future__ import annotations

import json
import os
import re

try:
    import structure_import as _import
except Exception:          # noqa: BLE001
    _import = None


class DBError(Exception):
    def __init__(self, code, **detail):
        super().__init__(code)
        self.code = code
        self.detail = detail


# ---------------------------------------------------------------------------
# 源定义：每个源一组 base URL（第一个是默认，其余是镜像/备用）
# ---------------------------------------------------------------------------
DEFAULT_SOURCES = {
    "cod": {
        "label": "COD",
        "bases": ["https://www.crystallography.net/cod"],
    },
    "amcsd": {
        "label": "AMCSD",
        "bases": ["https://www.crystallography.net/amcsd"],
    },
    "rruff": {
        "label": "RRUFF",
        "bases": ["https://www.rruff.net"],
    },
}

# 设置里可覆盖的键：struct_base_cod / struct_base_amcsd / struct_base_rruff
_SETTING_KEYS = {"cod": "struct_base_cod", "amcsd": "struct_base_amcsd",
                 "rruff": "struct_base_rruff"}

_FORMULA_RX = re.compile(r"^[A-Z][A-Za-z0-9().\s]*$")


def sources(settings=None):
    """当前生效的源配置（设置里的 base 会插到最前面）。"""
    out = {}
    settings = settings or {}
    for key, conf in DEFAULT_SOURCES.items():
        bases = []
        custom = str(settings.get(_SETTING_KEYS[key]) or "").strip()
        if custom:
            bases.append(custom.rstrip("/"))
        for base in conf["bases"]:
            if base not in bases:
                bases.append(base)
        out[key] = {"label": conf["label"], "bases": bases}
    return out


def _bases(source, settings=None):
    conf = sources(settings).get(source)
    if not conf:
        raise DBError("unknown_source", source=source)
    return conf["bases"]


# ---------------------------------------------------------------------------
# 解析
# ---------------------------------------------------------------------------
def looks_like_formula(text):
    text = str(text or "").strip()
    if not text or not _FORMULA_RX.match(text):
        return False
    return bool(re.search(r"[A-Z][a-z]?\d", text) or re.search(r"[A-Z][a-z]?", text) and len(text) <= 24)


def _entry(source, ident, name="", formula="", url="", extra=None):
    return {"source": source, "id": str(ident), "name": name or str(ident),
            "formula": formula, "url": url, "extra": extra or {}}


def parse_cod_json(text, limit=30):
    """解析 COD 的 /result?format=json（字段名在不同版本略有差异，全部兜底）。"""
    try:
        data = json.loads(text)
    except Exception:
        raise DBError("bad_json")
    if isinstance(data, dict):
        rows = data.get("results") or data.get("data") or data.get("records") or []
    elif isinstance(data, list):
        rows = data
    else:
        rows = []
    out = []
    for row in rows[:limit]:
        if not isinstance(row, dict):
            continue
        raw_id = str(row.get("file") or row.get("id") or row.get("codid") or "")
        ident = re.sub(r"[^0-9]", "", raw_id) or raw_id
        if not ident:
            continue
        out.append(_entry(
            "cod", ident,
            name=str(row.get("title") or row.get("name") or row.get("mineral") or ident),
            formula=str(row.get("formula") or row.get("chemname") or ""),
            url=str(row.get("url") or ""),
            extra={"spacegroup": str(row.get("sg") or row.get("spacegroup") or "")}))
    return out


def parse_rruff_csv(text, limit=30):
    """RRUFF 的矿物索引是 CSV（name, rruffid, formula ...）；宽松解析。

    但要把"返回的其实是网页/JSON"这种情况挡住：实测拿错端点时
    整段 JSON 会被当成一行 CSV，解析出 'formula":"Si O2 [{"file"...' 这种垃圾编号。
    """
    raw = str(text or "").strip()
    if not raw:
        raise DBError("empty_response")
    head = raw[:1]
    if head in ("{", "["):
        raise DBError("unexpected_format")
    if raw[:1] == "<":
        raise DBError("html_response")
    out = []
    lines = raw.splitlines()
    header = []
    for line in lines:
        cells = [c.strip().strip('"') for c in line.split(",")]
        if not cells:
            continue
        if not header:
            low = [c.lower() for c in cells]
            if any(k in low for k in ("name", "rruffid", "mineral")):
                header = low
                continue
        ident = ""
        name = ""
        formula = ""
        for idx, col in enumerate(header or ["name", "rruffid", "formula"]):
            if idx >= len(cells):
                break
            if col in ("rruffid", "id", "rruff_id"):
                ident = cells[idx]
            elif col in ("name", "mineral", "chemname"):
                name = cells[idx]
            elif col in ("formula", "chem", "ideal_chemistry"):
                formula = cells[idx]
        if not ident:
            ident = name
        if ident:
            out.append(_entry("rruff", ident, name=name or ident, formula=formula))
        if len(out) >= limit:
            break
    return out


# ---------------------------------------------------------------------------
# 检索
# ---------------------------------------------------------------------------
def search_urls(source, query, base):
    """一个源在一个 base 下的候选检索 URL（按顺序试）。"""
    q = str(query or "").strip()
    from urllib.parse import quote
    if source == "cod":
        if looks_like_formula(q):
            return ["%s/result?formula=%s&format=json" % (base, quote(q))]
        return ["%s/result?text=%s&format=json" % (base, quote(q)),
                "%s/result?formula=%s&format=json" % (base, quote(q))]
    if source == "amcsd":
        return ["%s/result?formula=%s&format=json" % (base, quote(q)),
                "%s/result?text=%s&format=json" % (base, quote(q))]
    if source == "rruff":
        return ["%s/ima/ima.csv" % base, "%s/ima/" % base]
    return []


def search(source, query, limit=20, fetch=None, settings=None):
    """在某个源里检索；返回 (entries, errors)。errors 里记每个 URL 的失败原因。"""
    if fetch is None:
        raise DBError("no_fetcher")
    entries, errors = [], []
    for base in _bases(source, settings):
        for url in search_urls(source, query, base):
            try:
                text = fetch(url)
            except Exception as exc:      # noqa: BLE001
                errors.append({"url": url, "error": str(exc)[:200]})
                continue
            try:
                if source == "cod" or source == "amcsd":
                    found = parse_cod_json(text, limit=limit)
                else:
                    found = parse_rruff_csv(text, limit=limit)
            except DBError as exc:
                errors.append({"url": url, "error": exc.code})
                continue
            if found:
                for item in found:
                    item["source"] = source
                return found[:limit], errors
    return [], errors


def search_all(query, limit_per_source=10, fetch=None, settings=None, order=None):
    """跨源检索：按 order（默认 cod → amcsd → rruff）依次找，凑够就停。"""
    order = order or ["cod", "amcsd", "rruff"]
    results, errors = [], {}
    for source in order:
        try:
            found, errs = search(source, query, limit=limit_per_source,
                                 fetch=fetch, settings=settings)
        except DBError as exc:
            errors[source] = [{"url": "", "error": exc.code}]
            continue
        if errs:
            errors[source] = errs
        results.extend(found)
        if len(results) >= limit_per_source:
            break
    return results, errors


# ---------------------------------------------------------------------------
# 取 CIF
# ---------------------------------------------------------------------------
def cif_urls(entry, base=None):
    """给定条目的候选 CIF 地址（COD 有确定规则；RRUFF/AMCSD 多备几种写法）。"""
    source = entry.get("source")
    ident = str(entry.get("id") or "")
    if source == "cod":
        base = base or DEFAULT_SOURCES["cod"]["bases"][0]
        return ["%s/%s.cif" % (base, ident)]
    if source == "amcsd":
        base = base or DEFAULT_SOURCES["amcsd"]["bases"][0]
        return ["%s/%s.cif" % (base, ident)]
    if source == "rruff":
        base = base or DEFAULT_SOURCES["rruff"]["bases"][0]
        return ["%s/rruff_1.0/uploads/%s__CIF.txt" % (base, ident),
                "%s/rruff_1.0/uploads/%s.cif" % (base, ident),
                "%s/%s.cif" % (base, ident)]
    return [entry.get("url") or ""]


def fetch_cif(entry, dest=None, fetch=None, filename=None, settings=None):
    """下载一个条目的 CIF 并入库（复用 structure_import 的导入与索引）。"""
    if fetch is None:
        raise DBError("no_fetcher")
    text = None
    errors = []
    bases = _bases(entry.get("source"), settings)
    for base in bases:
        for url in cif_urls(entry, base):
            if not url:
                continue
            try:
                candidate = fetch(url)
            except Exception as exc:      # noqa: BLE001
                errors.append({"url": url, "error": str(exc)[:200]})
                continue
            if _import is not None and _import.looks_like_cif(candidate):
                text = candidate
                break
            errors.append({"url": url, "error": "not_cif"})
        if text:
            break
    if text is None:
        raise DBError("no_cif", errors=errors)

    name = filename or "%s_%s" % (entry.get("source"), entry.get("id"))
    if _import is None:
        return {"ok": True, "path": "", "text": text, "bytes": len(text)}
    head = "# source: %s %s\n" % (str(entry.get("source")).upper(), entry.get("id"))
    result = _import.import_text(head + text, name, dest=dest)
    result["source"] = entry.get("source")
    result["id"] = entry.get("id")
    return result


# ---------------------------------------------------------------------------
# 离线：装了 larixite 就能查 AMCSD 的本地 SQLite
# ---------------------------------------------------------------------------
def local_amcsd_available():
    try:
        import larixite   # noqa: F401
        return True
    except Exception:      # noqa: BLE001
        return False


def local_amcsd_search(query, limit=20):
    """在 larixite 自带的 AMCSD 数据库里按矿物名/化学式找结构。"""
    try:
        from larixite import cifdb
    except Exception:      # noqa: BLE001
        raise DBError("no_larixite")
    rows = []
    try:
        db = cifdb.CifDB()
        hits = db.cif_database_lookup(query, limit=limit)
        for item in hits or []:
            rows.append(_entry("amcsd", item.get("file") or item.get("id") or "",
                               name=str(item.get("name") or ""),
                               formula=str(item.get("formula") or "")))
    except Exception as exc:      # noqa: BLE001
        raise DBError("local_query_failed", error=str(exc)[:200])
    return rows


def summary(entries):
    return [{"source": e.get("source"), "id": e.get("id"), "name": e.get("name"),
             "formula": e.get("formula")} for e in entries]
