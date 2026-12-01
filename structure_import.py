# -*- coding: utf-8 -*-
"""结构文件的导入通道（CIF 识别 / 目录批量 / 文本粘贴 / 下载目录扫描 / 定位）。

为什么要有这一层（实测结论，2026-12）：
  mindat.org 与 rruff.net 都已启用 Cloudflare 人机验证——脚本抓取拿到的只是
  "Just a moment..." / "Confirm you are human" 挑战页，抓取既不可靠也违反两站条款。
  所以数据进库走三条正路：
      A. 浏览器桥：用系统浏览器打开站点搜索页，用户自己点下载；
      B. 自动导入：轮询「下载」文件夹里新出现的结构文件，识别 CIF 并入库；
      C. 手动导入：文件 / 整目录 / 粘贴文本。
  本模块只做「识别 + 入库 + 建索引 + 定位」，不联网、不依赖 Tk、不依赖 Pillow。

对外约定：本模块自身不产生面向用户的文案，一律抛 ImportError 并带 code，
由界面层（jws2csv.py）把 code 翻成中文/英文，保证双语与 --lang en 的零残留。
"""
from __future__ import annotations

import os
import re
import shutil
import time

APP_DIR = os.path.dirname(os.path.abspath(__file__))
_INDEX_NAME = "_index.csv"
_INDEX_HEADER = ["file", "mineral", "space_group", "it_number", "cell", "source", "imported_at"]
_STRUCT_SUFFIX = (".cif", ".amc", ".txt", ".dat")
_DOWNLOAD_SUFFIX = (".cif", ".amc", ".txt")
_DATA_ROOT_PROVIDER = [None]

_SEARCH_URLS = {
    "mindat": "https://www.mindat.org/search.php?search={name}",
    "rruff": "https://www.rruff.net/",
}


class ImportError_(Exception):
    """导入失败：带机器可读的 code，文案由界面层决定。"""

    def __init__(self, code, **detail):
        super().__init__(code)
        self.code = code
        self.detail = detail


# ---------------------------------------------------------------------------
# 目录
# ---------------------------------------------------------------------------
def configure(data_root_provider=None):
    """让主程序把 data_root() 注入进来（数据目录可被用户改到别处）。

    既接受"返回路径的函数"，也接受直接给路径——早先只认函数，
    传字符串时会静默退回默认目录，调用方以为换成功了。
    """
    if isinstance(data_root_provider, (str, bytes, os.PathLike)):
        path = os.fspath(data_root_provider)
        _DATA_ROOT_PROVIDER[0] = (lambda p=path: p)
    else:
        _DATA_ROOT_PROVIDER[0] = data_root_provider
    return True


def data_root():
    provider = _DATA_ROOT_PROVIDER[0]
    if callable(provider):
        try:
            got = provider()
            if got:
                return got
        except Exception:
            pass
    return os.path.join(APP_DIR, "工具数据")


def structure_dir(create=True, dest=None):
    folder = dest or os.path.join(data_root(), "晶体结构")
    if create:
        os.makedirs(folder, exist_ok=True)
    return folder


def downloads_dir():
    """用户「下载」文件夹（Windows 默认位置，允许被环境变量覆盖）。"""
    override = os.environ.get("PDFSTUDIO_DOWNLOADS") or os.environ.get("RST_DOWNLOADS")
    if override and os.path.isdir(override):
        return override
    home = os.path.expanduser("~")
    for name in ("Downloads", "下载"):
        cand = os.path.join(home, name)
        if os.path.isdir(cand):
            return cand
    return os.path.join(home, "Downloads")


# ---------------------------------------------------------------------------
# 识别
# ---------------------------------------------------------------------------
def _decode(raw):
    for enc in ("utf-8-sig", "utf-8", "gbk", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "ignore")


def read_text(path, max_bytes=4 * 1048576):
    with open(path, "rb") as fh:
        return _decode(fh.read(max_bytes))


def looks_like_cif(text):
    """判断一段文本是不是 CIF（宁可宽松：给用户一次机会，解析器再严格一次）。"""
    if not text:
        return False
    head = text[:4000].lower()
    if "<html" in head or "<!doctype" in head:
        return False                      # 挑战页 / 网页，不是结构文件
    marks = 0
    if re.search(r"(?m)^\s*data_\S", text):
        marks += 1
    if "_cell_length_a" in head or "_cell_length_a" in text[:20000]:
        marks += 1
    if re.search(r"(?m)^\s*loop_", text):
        marks += 1
    if "_atom_site" in text[:40000]:
        marks += 1
    return marks >= 2


def _clean_value(value):
    if value is None:
        return ""
    value = value.strip().strip("'").strip('"')
    # 10.23(4) -> 10.23
    m = re.match(r"^([+-]?\d*\.?\d+)\(\d+\)$", value)
    return m.group(1) if m else value


def parse_header(text):
    """从 CIF 里取少量头部信息（不展开对称、不依赖 structurelib）。"""
    info = {"mineral": "", "space_group": "", "it_number": "", "cell": "", "formula": ""}
    block_name = ""
    chem_name = ""
    for raw in text.replace("\r\n", "\n").split("\n"):
        line = raw.strip()
        if not line:
            continue
        low = line.lower()
        # data_ 块名只是兜底：AMCSD 的块名普遍是 data_global，若先占住 mineral 字段，
        # 真正的矿物名（_chemical_name_mineral）就永远进不来，索引里全是 "global"，
        # 按矿物名定位结构因此失效。
        if low.startswith("data_") and not block_name:
            block_name = line[5:].strip()
            continue
        if not low.startswith("_"):
            continue
        key, _, value = line.partition(" ")
        if not value:
            key, _, value = line.partition("\t")
        key = key.strip().lower()
        value = _clean_value(value)
        if not value:
            continue
        if key in ("_chemical_name_mineral", "_chemical_name_common") and not chem_name:
            chem_name = value
        elif key in ("_chemical_formula_sum", "_chemical_formula_structural") and not info["formula"]:
            info["formula"] = value
        elif key in ("_symmetry_space_group_name_h-m", "_space_group_name_h-m_alt") \
                and not info["space_group"]:
            info["space_group"] = value
        elif key in ("_symmetry_int_tables_number", "_space_group_it_number") and not info["it_number"]:
            info["it_number"] = value
    cells = []
    for tag in ("_cell_length_a", "_cell_length_b", "_cell_length_c",
                "_cell_angle_alpha", "_cell_angle_beta", "_cell_angle_gamma"):
        m = re.search(r"(?im)^\s*" + re.escape(tag) + r"\s+([^\s]+)", text)
        if not m:
            cells = []
            break
        cells.append(_clean_value(m.group(1)))
    if len(cells) == 6:
        info["cell"] = " ".join(cells)
    fallback = "" if block_name.strip().lower() in ("global", "data_global") else block_name
    info["mineral"] = (chem_name or fallback).strip()
    return info


def source_label(path):
    """文件头里 # source: 注释（我们自己写 CIF 时会标），取不到就空。"""
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as fh:
            for _ in range(40):
                line = fh.readline()
                if not line:
                    break
                low = line.strip().lower()
                if low.startswith("# source:"):
                    return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return ""


# ---------------------------------------------------------------------------
# 索引
# ---------------------------------------------------------------------------
def index_path(dest=None):
    return os.path.join(structure_dir(dest=dest), _INDEX_NAME)


def index_rows(dest=None):
    path = index_path(dest)
    rows = []
    if not os.path.isfile(path):
        return rows
    try:
        with open(path, "r", encoding="utf-8-sig") as fh:
            header = fh.readline().strip().split(",")
            for line in fh:
                parts = line.rstrip("\n").split(",")
                if len(parts) != len(header):
                    continue
                rows.append(dict(zip(header, parts)))
    except OSError:
        return []
    return rows


def _upsert_index(path, dest=None):
    name = os.path.basename(path)
    try:
        info = parse_header(read_text(path))
    except Exception:
        info = {"mineral": "", "space_group": "", "it_number": "", "cell": ""}
    rows = [r for r in index_rows(dest) if r.get("file") != name]
    rows.append({
        "file": name,
        "mineral": info.get("mineral", ""),
        "space_group": info.get("space_group", ""),
        "it_number": info.get("it_number", ""),
        "cell": info.get("cell", ""),
        "source": source_label(path),
        "imported_at": time.strftime("%Y-%m-%d %H:%M"),
    })
    rows.sort(key=lambda r: r.get("file", ""))
    target = index_path(dest)
    tmp = target + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8-sig", newline="") as fh:
            fh.write(",".join(_INDEX_HEADER) + "\n")
            for row in rows:
                fh.write(",".join(
                    str(row.get(col, "")).replace(",", ";") for col in _INDEX_HEADER) + "\n")
        os.replace(tmp, target)
    except OSError:
        return False
    return True


# ---------------------------------------------------------------------------
# 导入
# ---------------------------------------------------------------------------
def _safe_stem(name):
    stem = re.sub(r"[\\/:*?\"<>|]+", "_", os.path.basename(str(name)))
    stem = re.sub(r"\s+", "_", stem.strip())
    return stem or "structure"


def _unique(target_dir, filename):
    base, ext = os.path.splitext(filename)
    cand = os.path.join(target_dir, filename)
    n = 2
    while os.path.exists(cand):
        cand = os.path.join(target_dir, "%s_%d%s" % (base, n, ext))
        n += 1
    return cand


def import_text(text, name_hint="structure", dest=None, overwrite=False):
    if not looks_like_cif(text):
        raise ImportError_("not_cif")
    folder = structure_dir(dest=dest)
    filename = _safe_stem(name_hint)
    if not filename.lower().endswith(".cif"):
        filename += ".cif"
    target = os.path.join(folder, filename) if overwrite else _unique(folder, filename)
    with open(target, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text if text.endswith("\n") else text + "\n")
    _upsert_index(target, dest)
    return _result(target, dest)


def import_file(path, dest=None, overwrite=False):
    if not os.path.isfile(path):
        raise ImportError_("missing_file", path=path)
    try:
        text = read_text(path)
    except OSError as exc:
        raise ImportError_("unreadable", path=path, error=str(exc))
    if not looks_like_cif(text):
        raise ImportError_("not_cif", path=path)
    folder = structure_dir(dest=dest)
    filename = _safe_stem(os.path.basename(path))
    if not filename.lower().endswith(".cif"):
        filename += ".cif"
    target = os.path.join(folder, filename)
    if os.path.abspath(target) == os.path.abspath(path):
        _upsert_index(target, dest)
        return _result(target, dest, copied=False)
    target = target if overwrite else _unique(folder, filename)
    shutil.copyfile(path, target)
    _upsert_index(target, dest)
    return _result(target, dest, copied=True)


def _result(path, dest, copied=True):
    try:
        info = parse_header(read_text(path))
    except Exception:
        info = {}
    return {
        "ok": True,
        "path": path,
        "copied": copied,
        "mineral": info.get("mineral", ""),
        "space_group": info.get("space_group", ""),
        "cell": info.get("cell", ""),
        "source": source_label(path),
    }


def import_directory(folder, recurse=True, dest=None, limit=500):
    if not os.path.isdir(folder):
        raise ImportError_("missing_dir", path=folder)
    imported, skipped, errors = [], 0, []
    walked = 0
    for root, _dirs, files in os.walk(folder):
        for name in files:
            if not name.lower().endswith(_STRUCT_SUFFIX):
                continue
            walked += 1
            if walked > limit:
                break
            src = os.path.join(root, name)
            try:
                imported.append(import_file(src, dest=dest))
            except ImportError_ as exc:
                if exc.code == "not_cif":
                    skipped += 1
                else:
                    errors.append({"path": src, "code": exc.code})
            except Exception as exc:      # noqa: BLE001 - 单个坏文件不该中断批处理
                errors.append({"path": src, "code": "unexpected", "error": str(exc)})
        if not recurse:
            break
    return {"ok": True, "imported": imported, "skipped": skipped,
            "errors": errors, "walked": walked}


def scan_downloads(since_ts, downloads=None, dest=None):
    """只看新增文件：mtime 晚于 since_ts，且后缀像结构文件。"""
    folder = downloads or downloads_dir()
    if not os.path.isdir(folder):
        return {"ok": False, "imported": [], "checked": 0, "code": "missing_dir"}
    imported, checked = [], 0
    try:
        entries = list(os.scandir(folder))
    except OSError:
        return {"ok": False, "imported": [], "checked": 0, "code": "missing_dir"}
    for entry in entries:
        try:
            if not entry.is_file():
                continue
            if not entry.name.lower().endswith(_DOWNLOAD_SUFFIX):
                continue
            if entry.stat().st_mtime <= float(since_ts or 0):
                continue
        except OSError:
            continue
        checked += 1
        try:
            imported.append(import_file(entry.path, dest=dest))
        except ImportError_:
            continue
        except Exception:
            continue
    return {"ok": True, "imported": imported, "checked": checked}


# ---------------------------------------------------------------------------
# 定位
# ---------------------------------------------------------------------------
def _norm(name):
    return re.sub(r"[^0-9a-z]+", "", str(name or "").lower())


def rebuild_index(dest=None):
    """按磁盘上现有的结构文件重建索引。

    用途：索引是增量写的，早期版本把 data_global 当成矿物名记了进去，
    那些旧行不会自己变对；重建一次即可修好（不改动 CIF 文件本身）。
    """
    folder = structure_dir(dest=dest)
    rows = []
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return {"ok": False, "count": 0}
    for name in names:
        if name == _INDEX_NAME or not name.lower().endswith(_STRUCT_SUFFIX):
            continue
        full = os.path.join(folder, name)
        try:
            with open(full, "r", encoding="utf-8", errors="ignore") as fh:
                text = fh.read(4000)
        except OSError:
            continue
        info = parse_header(text)
        rows.append({"file": name, "mineral": info.get("mineral", ""),
                     "space_group": info.get("space_group", ""),
                     "it_number": info.get("it_number", ""),
                     "cell": info.get("cell", ""),
                     "source": source_label(full),
                     "imported_at": time.strftime("%Y-%m-%d %H:%M:%S")})
    rows.sort(key=lambda r: r.get("file", ""))
    target = index_path(dest)
    tmp = target + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8-sig", newline="") as fh:
            fh.write(",".join(_INDEX_HEADER) + "\n")
            for row in rows:
                fh.write(",".join(
                    str(row.get(col, "")).replace(",", ";") for col in _INDEX_HEADER) + "\n")
        os.replace(tmp, target)
    except OSError:
        return {"ok": False, "count": 0}
    return {"ok": True, "count": len(rows)}


def resolve(mineral_en=None, rruffid=None, dest=None):
    """按 RRUFFID → 矿物名 的顺序在本地库里找结构文件。"""
    folder = structure_dir(dest=dest)
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return None
    files = [n for n in names if n.lower().endswith(_STRUCT_SUFFIX) and n != _INDEX_NAME]
    want_id = _norm(rruffid)
    if want_id:
        for name in files:
            if _norm(os.path.splitext(name)[0]) == want_id:
                return os.path.join(folder, name)
    want = _norm(mineral_en)
    if not want:
        return None
    for name in files:
        if _norm(os.path.splitext(name)[0]) == want:
            return os.path.join(folder, name)
    for name in files:
        if _norm(os.path.splitext(name)[0]).startswith(want):
            return os.path.join(folder, name)
    # 文件名常常是"中文矿名_英文名_编号"，英文名在中间：包含匹配兜底，
    # 这样旧索引（mineral 记成 global 的）也能命中。
    for name in files:
        if want in _norm(os.path.splitext(name)[0]):
            return os.path.join(folder, name)
    for row in index_rows(dest):
        if _norm(row.get("mineral")) == want:
            cand = os.path.join(folder, row.get("file", ""))
            if os.path.isfile(cand):
                return cand
    return None


# ---------------------------------------------------------------------------
# 浏览器桥（站点已启用 Cloudflare 人机验证，只能交给真浏览器）
# ---------------------------------------------------------------------------
def search_url(mineral, site="mindat"):
    from urllib.parse import quote
    template = _SEARCH_URLS.get(str(site).lower(), _SEARCH_URLS["mindat"])
    if "{name}" not in template:
        return template
    return template.replace("{name}", quote(str(mineral or "").strip()))


def open_source_page(mineral, site="mindat", note=None):
    import webbrowser
    url = search_url(mineral, site)
    try:
        opened = webbrowser.open(url)
    except Exception:
        opened = False
    return {"ok": bool(opened), "url": url, "note": note or ""}


def stats(dest=None):
    folder = structure_dir(create=False, dest=dest)
    try:
        files = [n for n in os.listdir(folder)
                 if n.lower().endswith(_STRUCT_SUFFIX) and n != _INDEX_NAME]
    except OSError:
        files = []
    total = 0
    for name in files:
        try:
            total += os.path.getsize(os.path.join(folder, name))
        except OSError:
            pass
    return {"count": len(files), "bytes": total, "folder": folder}
