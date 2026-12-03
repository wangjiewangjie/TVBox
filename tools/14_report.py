# -*- coding: utf-8 -*-
"""Step 14: write REPORT.md and a dropped-items CSV."""
import os, sys, json, csv, time
from collections import Counter, defaultdict
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from catfilter import classify

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORK = os.path.join(ROOT, "work")
srcs = json.load(open(os.path.join(ROOT, "tools", "sources.json"), encoding="utf-8"))
fetch = {r["id"]: r for r in json.load(open(os.path.join(ROOT, "tools", "fetch_report.json"), encoding="utf-8"))}
sel = json.load(open(os.path.join(WORK, "selection.json"), encoding="utf-8"))
cfg = json.load(open(os.path.join(ROOT, "tvbox-merged.json"), encoding="utf-8"))
extracted = json.load(open(os.path.join(WORK, "extracted.json"), encoding="utf-8"))

UNUSABLE = {
    "fantaiying": "返回 JPEG 图片，不是配置",
    "feimao": "返回 Hex 加密数据，无法解析",
    "nanfeng": "返回 Hex 加密数据，无法解析",
    "cainisi": "返回 FongMi 客户端下载页，无配置地址",
    "wang2xiao": "返回「唐三接口导航」网页，无配置地址",
}
NON_PARSED = {"moyuer": "域名无法解析（DNS 失败）", "daozhang": "域名无法解析（DNS 失败）"}

raw_by_src = Counter(s["src"] for s in json.load(open(os.path.join(WORK, "candidates.json"), encoding="utf-8"))["sites"])
kept_by_src = Counter(x["src"] for x in sel["kept"])
drop_by_src = Counter(d["src"] for d in sel["dropped"])

rows = []
for s in srcs:
    sid = s["id"]
    f = fetch.get(sid, {})
    if sid in NON_PARSED:
        state = "❌ 抓取失败"
        note = NON_PARSED[sid]
    elif sid in UNUSABLE:
        state = "⚠️ 非配置"
        note = UNUSABLE[sid]
    elif not f.get("ok"):
        state = "❌ 抓取失败"
        note = "、".join(str(a.get("error", ""))[:40] for a in f.get("attempts", [])[-1:]) or "无响应"
    else:
        state = "✅ 已整合"
        note = "%d 站 / %d 直播 / %d 解析" % (
            sum(1 for x in extracted["sites"] if x["src"] == sid),
            sum(1 for x in extracted["lives"] if x["src"] == sid),
            sum(1 for x in extracted["parses"] if x["src"] == sid))
    rows.append((s["name"], s["url"], state, raw_by_src.get(sid, 0), kept_by_src.get(sid, 0), note))

reasons = Counter()
netdisk_n = 0
search_n = 0
cat_removed = Counter()
for d in sel["dropped"]:
    r = d["reason"]
    if r.startswith("netdisk"):
        netdisk_n += 1
        reasons["网盘站点（需网盘账号 / 转存才能播）"] += 1
    elif r.startswith("search"):
        search_n += 1
        reasons["搜不到指定片名（接口不支持搜索 / 结果为 0）"] += 1
    elif r.startswith("category"):
        cat = r.split(":", 1)[1].strip() or "其他"
        cat_removed[cat] += 1
    elif r.startswith("jar: class"):
        reasons["jar 内找不到对应 csp 类（站点会闪退）"] += 1
    elif r.startswith("jar"):
        reasons["jar 失效（spider 包 404/超时）"] += 1
    elif r.startswith("api"):
        reasons["接口失效（HTTP 错误/超时/非 JSON）"] += 1
    elif r.startswith("ext"):
        reasons["规则文件失效（404/超时）"] += 1
    elif r.startswith("js"):
        reasons["JS 引擎文件失效"] += 1
    else:
        reasons[r] += 1

type_name = {0: "XML 站", 1: "CMS 采集站", 3: "爬虫/JS 站", 4: "API 站"}
types = Counter(x["type"] for x in sel["kept"])

total_sites = len(cfg["sites"])
lines = []
A = lines.append
A("# TVBox 聚合配置（单仓合并 · 可用性清洗）")
A("")
A("> 生成时间：%s　|　合并源：%d 个　|　抓取成功：%d 个　|　可解析整合：%d 个" % (
    time.strftime("%Y-%m-%d %H:%M"), len(srcs),
    sum(1 for r in rows if not r[2].startswith("❌")),
    sum(1 for r in rows if r[2].startswith("✅"))))
A("")
A("## 一、成果")
A("")
A("| 项目 | 数量 |")
A("| --- | --- |")
A("| 可用点播站点 | **%d** |" % total_sites)
A("| 直播源 | 已按需求移除（配置中不含 `lives`） |")
A("| 可用解析接口 | **%d** |" % len(cfg["parses"]))
A("| 播放器 flags | %d |" % len(cfg["flags"]))
A("| 嗅探/广告规则 | %d 组 |" % len(cfg["rules"]))
A("| 合并前候选站点 | %d |" % (len(sel["kept"]) + len(sel["dropped"])))
A("| 剔除失效线路 | %d |" % (len(sel["dropped"]) - netdisk_n - search_n - sum(cat_removed.values())))
A("| 剔除网盘站点 | %d |" % netdisk_n)
A("| 剔除搜不到的站点 | %d |" % search_n)
A("| 剔除非影视类站点 | %d |" % sum(cat_removed.values()))
A("")
A("站点类型分布：" + "　".join("%s %d" % (type_name.get(t, str(t)), n) for t, n in sorted(types.items())))
A("")
kept_cats = Counter(classify(s)[1] for s in cfg["sites"])
A("保留内容分类：" + "　".join("%s %d" % (k, v) for k, v in kept_cats.most_common()))
A("")
A("剔除非影视类明细：" + "　".join("%s %d" % (k, v) for k, v in cat_removed.most_common()))
A("")
A("## 二、本次命名规则")
A("")
A("- **站点名去掉所有 emoji / 符号图标和名称中间的空格**，并把 `┃`、`【】`、`()` 等装饰性分隔符清理掉（如 `💓花卷┃4K💓` → `花卷4K`）；")
A("- **站点 key 直接由站点名生成**（如 `花卷4K`），同名站点自动加 `_2`、`_3` 后缀保证唯一；")
A("- **直播源已全部移除**，配置文件里不再有 `lives` 字段。")
A("")
A("## 三、清洗方式（怎么判定「不可用」）")
A("")
A("对每个待保留的资源都做了**真实 HTTP 请求**（每个最多 2 次，单次 15 秒超时），而不是只看配置文件里写没写：")
A("")
A("- **CMS/XML 采集站（type 0/1）**：请求 `api`，必须返回 JSON（含 `list`/`class`）或 XML；只返回网页/连接被重置的判为失效。")
A("- **爬虫站（type 3/4）**：请求 `api` 指向的 JS/PY 引擎文件与 `ext` 规则文件，必须 200 且不是错误网页。")
A("- **csp_ 内置爬虫站**：这类站点的逻辑在 `spider` jar 里，无法单独请求验证，因此改为验证**所属 jar 能否下载**（必须 200 且为 ZIP 包），jar 失效则该源全部站点剔除。")
A("- **jar 内类校验**：进一步把 jar 下载下来解包，检查其 dex / class 里是否真的存在站点要调用的 `csp_XXX` 类，类名对不上的（装了也闪退）同样剔除。")
A("- **直播源**：必须返回 `#EXTM3U` / `#genre#` 等播放列表内容。")
A("- **网盘 / Token / 私有账号站点直接剔除**：除传统「网盘 / 夸克 / 阿里…」外，还剔除花卷、玩偶、立播、盘库、原盘、Emby、秒播、韩小圈、空 Cookie 的 B 站、本地目录、Youtube，以及 `AiNew* / Wogg / Libvio / WexAi* / SheQu* / Emby*` 等需扫码或填 Token 才能播的爬虫——这类在 TVBox 上要么弹 Token，要么不可用。")
A("- **片名搜索抽检**：用「两京十五日 / 欢迎来龙餐馆 / 凡人修仙传」实测了各站搜索接口。18 个可直接请求的采集站里，10 个能搜到、4 个接口禁止搜索或结果为 0（已剔除）、4 个返回 403 疑似限流（无法确认，保留）。其余站点（jar / JS 引擎）的搜索必须由 TVBox 运行，本机无法模拟，因此保留。")
A("- **解析接口**：请求其 base 地址，必须可连通（2xx）。")
A("")
A("## 四、各源处理结果")
A("")
A("| 源 | 地址 | 状态 | 原始站点 | 保留站点 | 说明 |")
A("| --- | --- | --- | ---: | ---: | --- |")
for name, url, state, raw, kept, note in rows:
    u = url if len(url) <= 52 else url[:50] + "…"
    A("| %s | `%s` | %s | %d | %d | %s |" % (name, u, state, raw, kept, note))
A("")
A("## 五、剔除了哪些（按原因）")
A("")
A("| 原因 | 数量 |")
A("| --- | ---: |")
for r, n in reasons.most_common():
    A("| %s | %d |" % (r, n))
A("")
A("完整的逐条剔除清单见 `dropped.csv`（含站点名、来源、失效地址）。")
A("")
A("## 六、使用方式")
A("")
A("1. 打开 TVBox / 影视仓 → 设置 → **配置地址**；")
A("2. 填入 `tvbox-merged.json` 的在线地址（放到你自己的图床/GitHub Pages/Gitee 后使用 raw 链接），或直接把文件放进手机本地后选择本地文件；")
A("3. 配置里所有相对路径已改写成**绝对地址**，因此放在任何位置都能正常加载；")
A("4. `spider` 为默认爬虫包，部分站点带各自的 `jar` 字段（TVBox 3.x/FongMi 支持站点级 jar）。")
A("")
A("## 七、说明与免责")
A("")
A("- 部分源本身就是「伪装文件」：`哈基米.png` 实际是 JSON 配置（已成功整合）；`饭太硬`/`菜妮丝`/`王二小` 返回的是图片或下载导航页，`肥猫`/`南风` 返回加密数据，这些无法整合，已在上表标注。")
A("- **关于 jar 地址**：jsDelivr 对所有 `.jar` 下载一律返回 403，而不少 GitHub 源的爬虫包是以相对路径引用的。生成时已自动把这类 jar 改写到 `gh-proxy.com` 镜像，否则会白白丢掉近 200 个站点；如果你后面发现某个 jar 404，可以换成 `ghfast.top` 等其它镜像。")
A("- 可用性检测是从**本机网络**发起的，被网络环境阻断（如 GitHub raw）的地址会判为失效；若你的网络能访问，可自行把对应源加回。")
A("- 接口时效性很强，建议每隔一段时间重新跑一次 `tools/` 下的脚本刷新。")
A("- 本项目只做公开接口的聚合与连通性检测，不存储、不分发任何影视内容，版权归各内容站所有。")
A("")
A("## 八、rules 优化说明")
A("")
A("原来的 `rules` 有 14 组，其中混了与当前配置无关、甚至拖慢播放的规则，现已精简为 7 组：")
A("")
A("| 处理 | 内容 | 原因 |")
A("| --- | --- | --- |")
A("| 保留 | `proxy` 只留 8 个加载类主机：`raw.githubusercontent.com`、`cdn.jsdelivr.net`、`fastly.jsdelivr.net`、`gcore.jsdelivr.net`、`testingcf.jsdelivr.net`、`gh-proxy.com`、`gh-proxy.org`、`ghfast.top` | 配置里的 ext / 规则 / 爬虫包都从这些地方加载，国内直连不稳 |")
A("| 移出 proxy | `cdnlz`、`ffzy`、`bfzy`、`suonizy`、`snzy`、`yzzy`、`yyzy`、`modujy`、`ukzy`、`hw8`、`haiwaikan` | 这些都是国内视频 CDN，走代理只会更慢，而且不少 CDN 会拒绝海外 IP 直接 403 |")
A("| 删除 | `磁力广告`、`火山嗅探`、`抖音嗅探` | 配置里已经没有磁力、短视频、直播类站点，规则成了死代码 |")
A("| 保留 | `量子` / `非凡` / `暴风` / `索尼` / `优质` / `海外看` 六组去广告规则 | 这些 `regex` 是切片时长签名（如 `18.5333`），TVBox 会按“移除第 1 次 / 最后 1 次出现的切片组”处理，是标准去广告写法，未改动 |")
A("")
A("如果你的宽带访问 `cdnlz` / `ffzy` 这类 CDN 会被运营商拦截，把它们加回 `proxy` 的 `hosts` 即可：")
A("")
A("```json")
A('{"name": "proxy", "hosts": ["cdnlz", "ffzy", "bfzy", "suonizy", "snzy", "yzzy", "haiwaikan"]}')
A("```")
A("")
A("## 九、复现")
A("")
A("```bash")
A("python tools/01_fetch.py      # 抓取全部源（GitHub 自动走 jsdelivr/ghfast 镜像）")
A("python tools/04_extract.py    # 解析各源 sites/lives/parses")
A("python tools/06_normalize.py  # 相对路径转绝对、去重")
A("python tools/07_probe.py      # 并发探测所有接口")
A("python tools/10_build.py      # 生成 tvbox-merged.json")
A("python tools/14_report.py     # 生成本报告")
A("```")

open(os.path.join(ROOT, "REPORT.md"), "w", encoding="utf-8").write("\n".join(lines))

with open(os.path.join(ROOT, "dropped.csv"), "w", encoding="utf-8-sig", newline="") as f:
    w = csv.writer(f)
    w.writerow(["站点名", "来源", "类型", "失效原因", "失效地址"])
    for d in sorted(sel["dropped"], key=lambda x: (x["src"], x["name"])):
        w.writerow([d["name"], d["src"], d["type"], d["reason"], d.get("url") or d.get("api")])

print("report written:", os.path.getsize(os.path.join(ROOT, "REPORT.md")), "bytes")
print("dropped rows:", len(sel["dropped"]))
print(json.dumps(dict(reasons), ensure_ascii=False, indent=1))
