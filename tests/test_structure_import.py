# -*- coding: utf-8 -*-
"""结构导入通道自测：CIF 识别、三通道导入、索引、定位、浏览器桥、下载引擎的人机验证处理。

为什么要有这一组：mindat / rruff 都挂了 Cloudflare 人机验证（实测 403 挑战页），
抓取行不通，结构文件只能靠"浏览器下载 + 工具导入"。这条链路一旦坏掉，
用户拿不到任何结构数据，所以每一环都要有断言。
"""
import os
import shutil
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import structure_import as S   # noqa: E402
import jws2csv as J            # noqa: E402

ok = [0, 0]


def check(label, cond, extra=""):
    ok[0 if cond else 1] += 1
    print("  [%s] %s %s" % ("OK" if cond else "FAIL", label, extra))


QUARTZ = """data_Quartz
_chemical_name_mineral   'Quartz'
_cell_length_a   4.9134(3)
_cell_length_b   4.9134(3)
_cell_length_c   5.4052(4)
_cell_angle_alpha   90.0
_cell_angle_beta    90.0
_cell_angle_gamma  120.0
_symmetry_space_group_name_H-M   'P 32 2 1'
_symmetry_Int_Tables_number   154
loop_
_atom_site_label
_atom_site_type_symbol
_atom_site_fract_x
_atom_site_fract_y
_atom_site_fract_z
Si1 Si 0.4697 0.0000 0.0000
O1  O  0.4135 0.2669 0.1191
"""

ZIRCON = """data_Zircon
_chemical_name_mineral Zircon
_cell_length_a 6.607
_cell_length_b 6.607
_cell_length_c 5.982
_cell_angle_alpha 90
_cell_angle_beta 90
_cell_angle_gamma 90
loop_
_atom_site_label
_atom_site_fract_x
Zr1 0.0
"""

CHALLENGE = ("<!DOCTYPE html><html><head><title>Just a moment...</title></head>"
             "<body><div id='challenge-platform'></div></body></html>")
PLAIN = "hello, this is a note\nnot a structure\n"

tmp_root = tempfile.mkdtemp(prefix="rst_import_")


def read(path):
    with open(path, "r", encoding="utf-8") as fh:
        return fh.read()


print("=== 识别 ===")
check("真 CIF 被认出", S.looks_like_cif(QUARTZ))
check("带 data_ 与 loop_ 的 CIF 被认出", S.looks_like_cif("data_X\nloop_\n_atom_site_x\n0\n"))
check("Cloudflare 挑战页被拒", not S.looks_like_cif(CHALLENGE))
check("普通文本被拒", not S.looks_like_cif(PLAIN))
check("空文本被拒", not S.looks_like_cif(""))

print("=== 头部解析 ===")
info = S.parse_header(QUARTZ)
check("矿物名", info["mineral"] == "Quartz", info["mineral"])
check("空间群", info["space_group"] == "P 32 2 1", info["space_group"])
check("IT 号", info["it_number"] == "154", info["it_number"])
check("不确定性数字 10.23(4) 被清洗", info["cell"].startswith("4.9134 4.9134 5.4052"),
      info["cell"])
check("data_ 名兜底", S.parse_header(ZIRCON)["mineral"] == "Zircon")

print("=== 单文件导入 ===")
dest = os.path.join(tmp_root, "lib")
r1 = S.import_text(QUARTZ, "Quartz", dest=dest)
check("文本导入成功", r1["ok"] and os.path.isfile(r1["path"]))
check("落到 .cif", r1["path"].lower().endswith(".cif"), os.path.basename(r1["path"]))
r2 = S.import_text(ZIRCON, "Quartz", dest=dest)
check("同名不覆盖，自动加后缀", os.path.basename(r2["path"]) == "Quartz_2.cif",
      os.path.basename(r2["path"]))
try:
    S.import_text(PLAIN, "junk", dest=dest)
    check("非 CIF 应报错", False)
except S.ImportError_ as exc:
    check("非 CIF 报 not_cif", exc.code == "not_cif", exc.code)

outside = os.path.join(tmp_root, "incoming", "Zircon.cif")
os.makedirs(os.path.dirname(outside), exist_ok=True)
with open(outside, "w", encoding="utf-8") as fh:
    fh.write(ZIRCON)
r3 = S.import_file(outside, dest=dest)
check("文件导入成功", r3["ok"] and os.path.isfile(r3["path"]))
check("导入时复制了一份", r3["copied"] is True)
check("导入后矿物名解析正确", r3["mineral"] == "Zircon", r3["mineral"])
r4 = S.import_file(r3["path"], dest=dest)
check("导入库内已有文件不再复制", r4["copied"] is False)
try:
    S.import_file(os.path.join(tmp_root, "nope.cif"), dest=dest)
    check("缺失文件应报错", False)
except S.ImportError_ as exc:
    check("缺失文件报 missing_file", exc.code == "missing_file", exc.code)

print("=== 目录批量导入 ===")
batch = os.path.join(tmp_root, "batch")
os.makedirs(os.path.join(batch, "sub"), exist_ok=True)
with open(os.path.join(batch, "A.cif"), "w", encoding="utf-8") as fh:
    fh.write(QUARTZ)
with open(os.path.join(batch, "sub", "B.cif"), "w", encoding="utf-8") as fh:
    fh.write(ZIRCON)
with open(os.path.join(batch, "notes.txt"), "w", encoding="utf-8") as fh:
    fh.write(PLAIN)
rep = S.import_directory(batch, dest=dest)
check("递归导入 2 个", len(rep["imported"]) == 2, [os.path.basename(x["path"])
                                                  for x in rep["imported"]])
check("非结构文本被计入 skipped", rep["skipped"] >= 1, rep["skipped"])
rep_flat = S.import_directory(batch, recurse=False, dest=dest)
check("不递归只看到顶层 1 个", len(rep_flat["imported"]) == 1, len(rep_flat["imported"]))

print("=== 下载目录扫描 ===")
dl = os.path.join(tmp_root, "Downloads")
os.makedirs(dl, exist_ok=True)
old = os.path.join(dl, "Old.cif")
new = os.path.join(dl, "Newly.cif")
for path, body in ((old, QUARTZ), (new, ZIRCON)):
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(body)
past = time.time() - 3600
os.utime(old, (past, past))
with open(os.path.join(dl, "junk.txt"), "w", encoding="utf-8") as fh:
    fh.write(PLAIN)
found = S.scan_downloads(past + 60, downloads=dl, dest=dest)
names = sorted(os.path.basename(x["path"]) for x in found["imported"])
check("只导入新增的 1 个", len(found["imported"]) == 1, names)
check("新增的是 Newly.cif", names and names[0].startswith("Newly"), names)
found2 = S.scan_downloads(time.time() + 60, downloads=dl, dest=dest)
check("给定未来时间戳则一个都不导入", len(found2["imported"]) == 0, found2["imported"])
missing = S.scan_downloads(0, downloads=os.path.join(tmp_root, "no_such"), dest=dest)
check("下载目录不存在时不抛异常", missing["ok"] is False and missing["code"] == "missing_dir")

print("=== 索引 ===")
rows = S.index_rows(dest=dest)
check("索引有内容", len(rows) >= 3, len(rows))
names = [r["file"] for r in rows]
check("索引无重复文件", len(names) == len(set(names)), names)
row = next(r for r in rows if r["file"] == "Quartz.cif")
check("索引记了空间群", row["space_group"] == "P 32 2 1", row["space_group"])
check("索引文件以 BOM 开头可被 Excel 识别",
      open(S.index_path(dest=dest), "rb").read(3) == b"\xef\xbb\xbf")

print("=== 定位 ===")
check("按矿物名定位", (S.resolve("Quartz", dest=dest) or "").endswith("Quartz.cif"))
check("大小写与空格不敏感", S.resolve(" quartz ", dest=dest) is not None)
check("按前缀定位", S.resolve("Zirc", dest=dest) is not None)
check("按 RRUFFID 定位", S.resolve(None, "Quartz", dest=dest) is not None)
check("查不到返回 None", S.resolve("Nonexistent", dest=dest) is None)

print("=== 索引修复与容错 ===")
# AMCSD 的块名普遍是 data_global：矿物名必须优先取 _chemical_name_mineral，
# 否则索引里全是 global，按矿物名定位失效（v2.6 实测踩到）。
GLOBAL_CIF = """data_global
_chemical_name_mineral 'Cordierite'
_cell_length_a 17.08
_cell_length_b 9.73
_cell_length_c 9.35
_cell_angle_alpha 90
_cell_angle_beta 90
_cell_angle_gamma 90
_symmetry_space_group_name_H-M 'C c c m'
_symmetry_Int_Tables_number 66
"""
g_info = S.parse_header(GLOBAL_CIF)
check("data_global 不再抢占矿物名", g_info["mineral"] == "Cordierite", g_info["mineral"])
check("没有矿物名时 data_ 块名兜底（不含 global）",
      S.parse_header("data_global\n_cell_length_a 5\n")["mineral"] == "")

fix_dest = os.path.join(tmp_root, "fix")
os.makedirs(fix_dest, exist_ok=True)
S.import_text(GLOBAL_CIF, "堇青石_Low_Cordierite_AMCSD149", dest=fix_dest)
check("文件名里带矿物名时可定位",
      (S.resolve("Cordierite", dest=fix_dest) or "").endswith(".cif"),
      S.resolve("Cordierite", dest=fix_dest))
rep = S.rebuild_index(dest=fix_dest)
check("重建索引成功", rep.get("ok") and rep.get("count", 0) >= 1, rep)
check("重建后索引里是矿物名", any(r.get("mineral") == "Cordierite"
                              for r in S.index_rows(dest=fix_dest)),
      [r.get("mineral") for r in S.index_rows(dest=fix_dest)])

# configure 传路径也要生效（早先只认函数，传字符串会静默退回默认目录）
path_root = os.path.join(tmp_root, "as_path")
S.configure(path_root)
check("configure 接受路径字符串", S.data_root() == path_root, S.data_root())
S.configure(lambda: tmp_root)
check("configure 也接受函数", S.data_root() == tmp_root, S.data_root())

print("=== 目录与统计 ===")
S.configure(lambda: tmp_root)
check("数据根可被注入", S.structure_dir() == os.path.join(tmp_root, "晶体结构"))
st = S.stats(dest=dest)
check("统计到结构文件数", st["count"] >= 3, st["count"])
check("统计到字节数", st["bytes"] > 0, st["bytes"])
check("下载目录是绝对路径", os.path.isabs(S.downloads_dir()))

print("=== 浏览器桥 ===")
url = S.search_url("Rock Crystal", "mindat")
check("mindat 搜索地址带转义", url == "https://www.mindat.org/search.php?search=Rock%20Crystal", url)
check("rruff 站点地址", S.search_url("Quartz", "rruff").startswith("https://www.rruff.net"))
check("未知站点回落到 mindat", "mindat.org" in S.search_url("X", "unknown"))

print("=== 下载引擎的人机验证处理 ===")
check("挑战页被判出", J._looks_like_challenge(b"<html><title>Just a moment...</title></html>"))
check("二进制包不误判", not J._looks_like_challenge(b"PK\x03\x04" + b"\x00" * 4000))
check("空响应不误判", not J._looks_like_challenge(b""))
hdr = J._ua_headers("https://www.rruff.net/zipped_data_files/raman/x.zip")
check("UA 是浏览器形态", "Mozilla/" in hdr.get("User-Agent", ""), hdr.get("User-Agent")[:30])
check("带同站 Referer", hdr.get("Referer") == "https://www.rruff.net/", hdr.get("Referer"))
check("额外头可附加", J._ua_headers("https://x.org/a", {"Range": "bytes=0-0"}).get("Range")
      == "bytes=0-0")
J.set_ui_lang("zh")
msg_zh = str(J._challenge_error("https://www.rruff.net/a.zip"))
check("中文提示点出站点", "www.rruff.net" in msg_zh)
check("中文提示给了出路", "导入结构文件" in msg_zh)
J.set_ui_lang("en")
msg_en = str(J._challenge_error("https://www.rruff.net/a.zip"))
check("英文提示无中文残留", not any("\u4e00" <= ch <= "\u9fff" for ch in msg_en), msg_en[:40])
J.set_ui_lang("zh")

print("=== i18n 覆盖 ===")
tbl = J.i18n_table()
key = ["该站点启用了人机验证" in k for k in tbl]
check("新文案已进翻译表", any(key), len([k for k in key if k]))

shutil.rmtree(tmp_root, ignore_errors=True)

print()
print("结构导入自测：通过 %d 项，失败 %d 项" % (ok[0], ok[1]))
sys.exit(1 if ok[1] else 0)
