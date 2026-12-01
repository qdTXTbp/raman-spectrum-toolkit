# -*- coding: utf-8 -*-
"""结构数据库客户端自测：解析、多镜像回退、下载入库、失败路径。

全部用注入的假 fetcher，不联网——真站点（cod / rruff / amcsd）在国内时通时不通，
测试要是依赖它们，绿一次不代表明天还是绿的。
"""
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import structure_db as DB     # noqa: E402
import structure_import as SI  # noqa: E402

ok = [0, 0]


def check(label, cond, extra=""):
    ok[0 if cond else 1] += 1
    print("  [%s] %s %s" % ("OK" if cond else "FAIL", label, extra))


TMP = tempfile.mkdtemp(prefix="rst_db_")
LIB = os.path.join(TMP, "lib")

COD_JSON_LIST = """[
  {"file": "1000000.cif", "formula": "Fe2 O3", "title": "Hematite", "sg": "R -3 c"},
  {"file": "1010490.cif", "formula": "Ca C O3", "title": "Calcite", "sg": "R -3 c"},
  {"file": "", "formula": "junk"}
]"""

COD_JSON_DICT = '{"data": [{"file": "9005251.cif", "formula": "Si O2", "title": "Quartz"}]}'

CIF_TEXT = """data_Quartz
_cell_length_a 4.9134
_cell_length_b 4.9134
_cell_length_c 5.4052
_cell_angle_alpha 90
_cell_angle_beta 90
_cell_angle_gamma 120
_symmetry_Int_Tables_number 154
loop_
_atom_site_label
_atom_site_fract_x
_atom_site_fract_y
_atom_site_fract_z
Si1 0.4697 0.0 0.6667
O1 0.4135 0.2669 0.7858
"""

print("=== 公式识别 ===")
check("SiO2 认作化学式", DB.looks_like_formula("SiO2"))
check("Fe2 O3 认作化学式", DB.looks_like_formula("Fe2 O3"))
check("中文名不当化学式", not DB.looks_like_formula("石英"))
check("空串不当化学式", not DB.looks_like_formula(""))

print("=== JSON 解析 ===")
rows = DB.parse_cod_json(COD_JSON_LIST)
check("解析出 2 条（第 3 条没有编号被跳过）", len(rows) == 2, len(rows))
check("编号只留数字", rows[0]["id"] == "1000000", rows[0]["id"])
check("矿物名带上", rows[1]["name"] == "Calcite", rows[1]["name"])
check("空间群带上", rows[0]["extra"]["spacegroup"] == "R -3 c",
      rows[0]["extra"]["spacegroup"])
rows2 = DB.parse_cod_json(COD_JSON_DICT)
check("兼容 {\"data\": [...]} 形态", len(rows2) == 1 and rows2[0]["id"] == "9005251",
      rows2[0] if rows2 else "-")
try:
    DB.parse_cod_json("not json")
    check("坏 JSON 要报错", False)
except DB.DBError as exc:
    check("坏 JSON 报 bad_json", exc.code == "bad_json", exc.code)

print("=== 多镜像回退 ===")
calls = []


def fetcher_factory(fail_bases=(), payload=COD_JSON_LIST):
    def fetch(url):
        calls.append(url)
        for bad in fail_bases:
            if url.startswith(bad):
                raise OSError("timeout")
        return payload
    return fetch


calls.clear()
found, errors = DB.search("cod", "SiO2", fetch=fetcher_factory())
check("正常检索拿到结果", len(found) == 2, len(found))
check("请求的是 formula 端点", "formula=SiO2" in calls[0], calls[0][:70])

calls.clear()
settings = {"struct_base_cod": "https://mirror.example/cod"}
found2, errors2 = DB.search("cod", "SiO2", fetch=fetcher_factory(), settings=settings)
check("设置里的镜像优先", calls and calls[0].startswith("https://mirror.example/cod"),
      calls[0] if calls else "-")

settings_fail = {"struct_base_cod": "https://dead.example/cod"}
calls.clear()
found3, errors3 = DB.search("cod", "SiO2",
                            fetch=fetcher_factory(fail_bases=("https://dead.example",)),
                            settings=settings_fail)
check("第一个 base 失败后自动换下一个", len(found3) == 2, len(found3))
check("失败被记进 errors", errors3 and "timeout" in errors3[0]["error"], errors3[:1])
check("确实换过 base", any("crystallography.net" in c for c in calls), len(calls))

print("=== 跨源检索 ===")
calls.clear()
allrows, allerr = DB.search_all("Quartz", fetch=fetcher_factory(), limit_per_source=5)
check("跨源返回结果", len(allrows) >= 2, len(allrows))
check("结果带源标记", allrows[0]["source"] == "cod", allrows[0]["source"])

print("=== CIF 地址规则 ===")
check("COD 地址 = base/编号.cif",
      DB.cif_urls({"source": "cod", "id": "1000000"})[0].endswith("/1000000.cif"))
check("RRUFF 给了多个候选", len(DB.cif_urls({"source": "rruff", "id": "R050034"})) >= 2)
check("未知源不报错", DB.cif_urls({"source": "x", "id": "1", "url": "http://a/b"}) == ["http://a/b"])

print("=== 下载入库 ===")


def cif_fetcher(url):
    calls.append(url)
    if "fail" in url:
        raise OSError("nope")
    return CIF_TEXT


res = DB.fetch_cif({"source": "cod", "id": "9005251", "name": "Quartz"},
                   dest=LIB, fetch=cif_fetcher)
check("CIF 已落地", os.path.isfile(res["path"]), res["path"])
check("落库文件名带源与编号", os.path.basename(res["path"]).startswith("cod_9005251"),
      os.path.basename(res["path"]))
body = open(res["path"], encoding="utf-8").read()
check("文件头写了出处", body.startswith("# source: COD 9005251"), body.splitlines()[0])
check("正文仍是完整 CIF", "data_Quartz" in body)
check("索引里有这一条", any(r.get("file") == os.path.basename(res["path"])
                          for r in SI.index_rows(dest=LIB)))

def _err_code(fn, *a, **k):
    try:
        fn(*a, **k)
        return "none"
    except DB.DBError as exc:
        return exc.code


check("下载内容不是 CIF 时拒绝",
      _err_code(DB.fetch_cif, {"source": "cod", "id": "1"},
                dest=LIB, fetch=lambda u: "<html>nope</html>") == "no_cif")


print("=== 离线 AMCSD ===")
avail = DB.local_amcsd_available()
check("没装 larixite 时明确报告不可用（装了则可用）", isinstance(avail, bool), avail)

import shutil
shutil.rmtree(TMP, ignore_errors=True)

print()
print("结构数据库自测：通过 %d 项，失败 %d 项" % (ok[0], ok[1]))
sys.exit(1 if ok[1] else 0)
