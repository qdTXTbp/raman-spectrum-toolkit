# -*- coding: utf-8 -*-
"""把当前源码 + 绿色版压缩包发布到 GitHub 仓库。

用法：
    set GH_TOKEN_FILE=C:\\path\\to\\token.txt      &  python assets/publish_github.py
    python assets/publish_github.py --token-file C:\\path\\to\\token.txt

令牌来源优先级：
    --token-file 参数  >  环境变量 GH_TOKEN_FILE  >  环境变量 GH_TOKEN
令牌只用于 HTTP 头，全程不打印、不写入任何受版本管理的文件。

流程：
    1. 取令牌 → GET /user 确认身份
    2. 逐个文件上传为 blob（含二进制）→ tree → commit → 更新 main 分支
    3. 设置仓库 topics
    4. 建 Release（已存在则沿用）并上传 dist/CrystalDataToolkit-v<版本>.zip
"""
import argparse
import base64
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OWNER = "qdTXTbp"
REPO = "raman-spectrum-toolkit"
API = "https://api.github.com"

DESC = ("Crystal Data Toolkit: convert JASCO .jws / CSV / SPC / JCAMP-DX spectra to CSV, "
        "Excel, PNG; detect, delete and fit Raman peaks, assign mineral bands, search ROD / "
        "RRUFF reference libraries, identify unknown spectra one by one or a whole folder in "
        "batch, pair measured spectra against a reference set, overlay multiple datasets with "
        "draggable legends. Bilingual EN/ZH Windows desktop tool. 晶体数据处理工具：转换 · 分析 · 矿物鉴定")

TOPICS = ["raman-spectroscopy", "raman", "spectroscopy", "spectrum-converter", "jasco",
          "jws", "mineral-identification", "rruff", "rod-database", "peak-fitting",
          "xrd", "infrared", "desktop-app", "tkinter", "python", "bilingual",
          "geoscience", "materials-science"]

FILES = [
    ".gitignore", "README.md", "LICENSE", "CHANGELOG.md", "jws2csv.py",
    "structurelib.py", "structure_data.py", "structure_import.py", "structure_db.py",
    "使用说明.txt", "User_Guide.txt", "启动晶体数据处理工具.bat",
    "assets/icon.png", "assets/icon.ico", "assets/icon_64.b64",
    "assets/make_icon.py", "assets/embed_icon.py",
    "assets/make_readme_images.py", "assets/make_release.py",
    "assets/publish_github.py", "assets/make_structure_data.py",
    "docs/example_spectrum.png", "docs/example_pairing.png", "docs/example_overlay.png",
    "tests/test_i18n_kernel.py", "tests/test_ui_english.py",
    "tests/test_output_english.py", "tests/test_cli_english.py",
    "tests/test_dialog_layout.py", "tests/test_overlay_dash.py",
    "tests/test_overlay_preview.py", "tests/test_batch_pair_identify.py",
    "tests/test_download_engine.py", "tests/test_legend_layout.py",
    "tests/test_structurelib.py", "tests/test_structure_import.py",
    "tests/test_structure_view.py", "tests/test_structure_db.py",
    "tests/test_ui_layout.py",
]

TOK = None


def release_message():
    """提交信息取 CHANGELOG 最新一节的标题 + 第一条要点。

    以前这里把某一版的文案写死在脚本里，结果 v2.6 的提交信息还是 v2.5 的
    "图例摆放…"，历史页上看着完全不对。
    """
    try:
        with open(os.path.join(ROOT, "CHANGELOG.md"), encoding="utf-8") as fh:
            lines = [ln.rstrip() for ln in fh]
    except OSError:
        return ""
    title, bullet = "", ""
    for line in lines:
        if line.startswith("## "):
            if title:
                break
            title = line[3:].strip()
            continue
        if title and not bullet and line.strip().startswith("*"):
            bullet = line.strip().lstrip("*").strip()
            break
    text = " ".join(x for x in (title, bullet) if x)
    text = text.replace("**", "").split("（")[0].strip()
    return text[:110] or ""


def version():
    src = open(os.path.join(ROOT, "jws2csv.py"), encoding="utf-8").read()
    m = re.search(r'_MANUAL_VERSION\s*=\s*"([^"]+)"', src)
    return m.group(1) if m else "0.0"


def read_token(path):
    if path:
        if not os.path.isfile(path):
            raise SystemExit("找不到令牌文件：%s" % path)
        with open(path, "r", encoding="utf-8-sig") as f:
            t = f.read().strip()
    else:
        t = (os.environ.get("GH_TOKEN") or "").strip()
    t = t.strip().strip('"').strip("'")
    if not t:
        raise SystemExit("没有拿到令牌。请用 --token-file 指定文件，"
                         "或设置环境变量 GH_TOKEN_FILE / GH_TOKEN。")
    print("· 令牌已读入（长度 %d，不回显任何字符）" % len(t))
    return t


def call(method, url, data=None, raw=None, ctype="application/json",
         ok=(200, 201, 204), tries=4):
    """发一个 GitHub API 请求。网络抖动（连接被重置 / 超时）自动重试。"""
    global TOK
    headers = {"Authorization": "Bearer " + TOK,
               "Accept": "application/vnd.github+json",
               "X-GitHub-Api-Version": "2022-11-28",
               "User-Agent": "raman-spectrum-toolkit-publish"}
    body = None
    if raw is not None:
        body = raw
        headers["Content-Type"] = ctype
    elif data is not None:
        body = json.dumps(data).encode("utf-8")
        headers["Content-Type"] = ctype

    last = None
    for attempt in range(1, tries + 1):
        req = urllib.request.Request(url, data=body, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=900) as r:
                txt = r.read().decode("utf-8", "replace")
                return r.status, (json.loads(txt) if txt.strip() else {})
        except urllib.error.HTTPError as e:
            txt = e.read().decode("utf-8", "replace")
            if e.code in ok:
                return e.code, (json.loads(txt) if txt.strip() else {})
            # 5xx 多为服务端抖动，值得重试；4xx 是真错，直接报
            if e.code < 500:
                raise SystemExit("HTTP %s %s %s\n%s" % (e.code, method, url, txt[:400]))
            last = "HTTP %s %s" % (e.code, txt[:160])
        except Exception as e:                      # 网络类异常
            last = "%s: %s" % (type(e).__name__, e)
        if attempt < tries:
            wait = 3 * attempt
            print("   ~ 第 %d 次失败（%s），%d 秒后重试 %s"
                  % (attempt, last, wait, url.rsplit("/", 1)[-1][:40]))
            time.sleep(wait)
    raise SystemExit("多次重试仍失败 %s %s\n%s" % (method, url, last))


def main():
    global TOK
    ap = argparse.ArgumentParser()
    ap.add_argument("--token-file", default=os.environ.get("GH_TOKEN_FILE") or "")
    args = ap.parse_args()

    tag = "v" + version()
    zip_path = os.path.join(ROOT, "dist", "CrystalDataToolkit-%s.zip" % tag)
    TOK = read_token(args.token_file)

    _st, me = call("GET", API + "/user")
    login = me.get("login")
    email = "%s@users.noreply.github.com" % (me.get("id") or login)
    print("· 已认证：%s" % login)
    if login != OWNER:
        raise SystemExit("令牌身份是 %s，与预期 %s 不一致" % (login, OWNER))

    # 1) 仓库已存在则沿用（本仓库是早先建好的，这里只做兜底）
    #    细粒度令牌通常没有“创建仓库”权限，403 也当已存在处理，后面几步会真正报错
    st, r = call("POST", API + "/user/repos",
                 {"name": REPO, "description": DESC, "private": False,
                  "auto_init": False, "has_issues": True, "has_wiki": False},
                 ok=(201, 422, 403))
    if st == 201:
        print("· 仓库已创建：%s" % r.get("html_url"))
    elif st == 403:
        print("· 令牌无建仓权限，按“仓库已存在”继续")

    # 2) 空仓库必须先用 Contents API 打一个初始提交，否则 Git Data API 会 409
    st, commits = call("GET", "%s/repos/%s/%s/commits?per_page=1" % (API, OWNER, REPO),
                       ok=(200, 409))
    if st == 409:
        with open(os.path.join(ROOT, ".gitignore"), "rb") as f:
            seed = f.read()
        st, init = call("PUT", "%s/repos/%s/%s/contents/.gitignore" % (API, OWNER, REPO),
                        {"message": "chore: 初始化仓库",
                         "content": base64.b64encode(seed).decode("ascii"),
                         "branch": "main"})
        parent = init["commit"]["sha"]
        print("· 空仓库已初始化：%s" % parent[:8])
    else:
        parent = commits[0]["sha"] if commits else None
        print("· 已有提交，接续：%s" % (parent[:8] if parent else "无"))

    # 3) 逐个文件上传为 blob，然后一次性提交
    blobs = []
    for rel in FILES:
        full = os.path.join(ROOT, rel.replace("/", os.sep))
        if not os.path.isfile(full):
            print("   ! 跳过缺失文件 %s" % rel)
            continue
        with open(full, "rb") as f:
            content = f.read()
        _st, b = call("POST", "%s/repos/%s/%s/git/blobs" % (API, OWNER, REPO),
                      {"content": base64.b64encode(content).decode("ascii"),
                       "encoding": "base64"})
        blobs.append({"path": rel, "mode": "100644", "type": "blob", "sha": b["sha"]})
        print("   + %-42s %8d B" % (rel, len(content)))

    _st, tree = call("POST", "%s/repos/%s/%s/git/trees" % (API, OWNER, REPO),
                     {"tree": blobs})
    _st, commit = call("POST", "%s/repos/%s/%s/git/commits" % (API, OWNER, REPO),
                       {"message": release_message() or tag,
                        "tree": tree["sha"],
                        "parents": ([parent] if parent else []),
                        "author": {"name": login, "email": email},
                        "committer": {"name": login, "email": email}})
    st, _ref = call("POST", "%s/repos/%s/%s/git/refs" % (API, OWNER, REPO),
                    {"ref": "refs/heads/main", "sha": commit["sha"]}, ok=(201, 422))
    if st == 422:
        call("PATCH", "%s/repos/%s/%s/git/refs/heads/main" % (API, OWNER, REPO),
             {"sha": commit["sha"], "force": True})
    print("· 已提交 %d 个文件，commit %s" % (len(blobs), commit["sha"][:8]))

    # 4) topics（细粒度令牌可能没有该权限；不是必需步骤，403 只提示不中断）
    st, _t = call("PUT", "%s/repos/%s/%s/topics" % (API, OWNER, REPO),
                  {"names": TOPICS}, ok=(200, 201, 403))
    if st == 403:
        print("· 令牌无 topics 权限，跳过（仓库原有话题保持不变）")
    else:
        print("· topics 已设置：%d 个" % len(TOPICS))

    # 5) Release（已存在则沿用）
    st, rel = call("GET", "%s/repos/%s/%s/releases/tags/%s" % (API, OWNER, REPO, tag),
                   ok=(200, 404))
    if st == 200:
        print("· Release 已存在，沿用：%s" % rel.get("html_url"))
    else:
        _st, rel = call("POST", "%s/repos/%s/%s/releases" % (API, OWNER, REPO),
                        {"tag_name": tag, "target_commitish": "main",
                         "name": "%s · 晶体数据处理工具 Crystal Data Toolkit" % tag,
                         "body": release_body(tag),
                         "draft": False, "prerelease": False})
        print("· Release 已创建：%s" % rel.get("html_url"))

    # 6) 上传压缩包
    if os.path.isfile(zip_path):
        size = os.path.getsize(zip_path)
        up = ("https://uploads.github.com/repos/%s/%s/releases/%d/assets?name=%s"
              % (OWNER, REPO, rel["id"], os.path.basename(zip_path)))
        print("· 正在上传 %.1f MB …" % (size / 1048576.0))
        with open(zip_path, "rb") as f:
            _st, asset = call("POST", up, raw=f.read(),
                              ctype="application/zip", ok=(201, 422))
        print("· 附件：%s（%s）" % (asset.get("name"), asset.get("state")))
    else:
        print("! 没找到压缩包 %s（先跑 assets/make_release.py）" % zip_path)

    print("\n完成 → https://github.com/%s/%s" % (OWNER, REPO))


def changelog_section(version=None):
    """取 CHANGELOG 里某一版的小节正文（去掉标题行），用来生成 Release 说明。

    以前这份正文是写死在脚本里的，发 v2.6 时贴的还是 v2.5 的内容；
    改成从 CHANGELOG 取，正文与版本天然一致。
    """
    ver = (version or version_of_code()).lstrip("v")
    try:
        with open(os.path.join(ROOT, "CHANGELOG.md"), encoding="utf-8") as fh:
            lines = [ln.rstrip() for ln in fh]
    except OSError:
        return ""
    out, grab = [], False
    for line in lines:
        if line.startswith("## "):
            if grab:
                break
            # 标题可能带后缀（如"## v2.9（进行中）"），只取版本号部分比较：
            # 以前是整行比较，标题一加括号就取不到正文，Release 说明悄悄变成空模板。
            head = line[3:].strip().lstrip("v")
            m2 = re.match(r"(\d+(?:\.\d+)*)", head)
            grab = bool(m2) and m2.group(1) == ver
            continue
        if grab:
            out.append(line)
    return "\n".join(out).strip()


def release_body(tag):
    """Release 正文：说明 + 下载方式 + CHANGELOG 最新一节的要点。"""
    intro = """## 晶体数据处理工具 · Crystal Data Toolkit {tag}

JASCO `.jws` 光谱转换 · 拉曼峰分析 · 矿物鉴定 · 晶体结构 · 衍射 · 体数据（中英双语，Windows 绿色版）

### 下载
下载下面的压缩包，解压到任意目录，双击 `CrystalDataToolkit.exe` 即可。
免安装、不写注册表，所有数据都写在解压目录的 `工具数据/` 里。
"""
    notes = changelog_section(tag)
    body = intro.format(tag=tag)
    if notes:
        body += "\n### 本次更新\n" + notes + "\n"
    body += ("\n### 说明\n"
             "- 模拟粉末衍射只给峰位与相对强度，用于交叉验证，不是 Rietveld 精修。\n"
             "- 体数据只做显示：电子密度 / ELF / 差分电荷请先用 DFT 算好再导入。\n"
             "- 不打包任何第三方晶体学软件（VESTA 的许可禁止再分发）。\n")
    return body


if __name__ == "__main__":
    main()
