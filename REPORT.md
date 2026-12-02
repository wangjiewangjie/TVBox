# TVBox 聚合配置（单仓合并 · 可用性清洗）

> 生成时间：2026-12-02 16:47　|　合并源：26 个　|　抓取成功：24 个　|　可解析整合：19 个

## 一、成果

| 项目 | 数量 |
| --- | --- |
| 可用点播站点 | **804** |
| 直播源 | 已按需求移除（配置中不含 `lives`） |
| 可用解析接口 | **40** |
| 播放器 flags | 84 |
| 嗅探/广告规则 | 14 组 |
| 合并前候选站点 | 1218 |
| 剔除失效线路 | 288 |
| 剔除网盘站点 | 126 |

站点类型分布：XML 站 1　CMS 采集站 15　爬虫/JS 站 784　API 站 4

## 二、本次命名规则

- **站点名去掉所有 emoji / 符号图标和名称中间的空格**，并把 `┃`、`【】`、`()` 等装饰性分隔符清理掉（如 `💓花卷┃4K💓` → `花卷4K`）；
- **站点 key 直接由站点名生成**（如 `花卷4K`），同名站点自动加 `_2`、`_3` 后缀保证唯一；
- **直播源已全部移除**，配置文件里不再有 `lives` 字段。

## 三、清洗方式（怎么判定「不可用」）

对每个待保留的资源都做了**真实 HTTP 请求**（每个最多 2 次，单次 15 秒超时），而不是只看配置文件里写没写：

- **CMS/XML 采集站（type 0/1）**：请求 `api`，必须返回 JSON（含 `list`/`class`）或 XML；只返回网页/连接被重置的判为失效。
- **爬虫站（type 3/4）**：请求 `api` 指向的 JS/PY 引擎文件与 `ext` 规则文件，必须 200 且不是错误网页。
- **csp_ 内置爬虫站**：这类站点的逻辑在 `spider` jar 里，无法单独请求验证，因此改为验证**所属 jar 能否下载**（必须 200 且为 ZIP 包），jar 失效则该源全部站点剔除。
- **jar 内类校验**：进一步把 jar 下载下来解包，检查其 dex / class 里是否真的存在站点要调用的 `csp_XXX` 类，类名对不上的（装了也闪退）同样剔除。
- **直播源**：必须返回 `#EXTM3U` / `#genre#` 等播放列表内容。
- **网盘类站点直接剔除**：站名含「网盘 / 云盘 / 盘搜 / 夸克 / 阿里 / 115 / 天翼 / 百度 / 迅雷 / 光鸭」，或爬虫类名属于 `Pan*`、`Quark*`、`Xunlei*`、`TgSearch*网盘` 等网盘体系的，一律不收录——这类线路必须登录网盘并转存自己的账号才能播放。
- **解析接口**：请求其 base 地址，必须可连通（2xx）。

## 四、各源处理结果

| 源 | 地址 | 状态 | 原始站点 | 保留站点 | 说明 |
| --- | --- | --- | ---: | ---: | --- |
| 饭太硬 | `http://www.饭太硬.net/tv` | ⚠️ 非配置 | 0 | 0 | 返回 JPEG 图片，不是配置 |
| 肥猫 | `http://肥猫.net` | ⚠️ 非配置 | 0 | 0 | 返回 Hex 加密数据，无法解析 |
| 摸鱼儿 | `http://我不是.摸鱼儿.top` | ❌ 抓取失败 | 0 | 0 | 域名无法解析（DNS 失败） |
| 王二小放牛娃 | `http://tvbox.王二小放牛娃.top` | ⚠️ 非配置 | 0 | 0 | 返回「唐三接口导航」网页，无配置地址 |
| 王二小放牛娃新 | `https://9280.kstore.vip/newwex.json` | ✅ 已整合 | 83 | 75 | 95 站 / 2 直播 / 4 解析 |
| 哈基米 | `https://17264.kstore.space/哈基米.png` | ✅ 已整合 | 145 | 85 | 164 站 / 11 直播 / 6 解析 |
| 动漫城 | `https://www.yingm.cc/dm/dm.json` | ✅ 已整合 | 26 | 25 | 27 站 / 0 直播 / 20 解析 |
| 俊佬 | `http://home.jundie.top:81/top98.json` | ✅ 已整合 | 24 | 0 | 24 站 / 1 直播 / 15 解析 |
| 道长 | `https://cdn.gitmirror.com/bb/xduo/libs/master/inde…` | ❌ 抓取失败 | 0 | 0 | 域名无法解析（DNS 失败） |
| 南风 | `https://raw.githubusercontent.com/yoursmile66/TVBo…` | ⚠️ 非配置 | 0 | 0 | 返回 Hex 加密数据，无法解析 |
| 菜妮丝 | `https://tv.菜妮丝.top` | ⚠️ 非配置 | 0 | 0 | 返回 FongMi 客户端下载页，无配置地址 |
| HG | `https://api.hgyx.vip/hgyx.json` | ✅ 已整合 | 8 | 1 | 9 站 / 0 直播 / 11 解析 |
| dxawi | `https://dxawi.github.io/0/0.json` | ✅ 已整合 | 35 | 21 | 48 站 / 4 直播 / 0 解析 |
| 小盒子单仓 | `http://xhztv.top/xhz` | ✅ 已整合 | 41 | 26 | 54 站 / 1 直播 / 6 解析 |
| 小盒子4K | `http://xhztv.top/4k.json` | ✅ 已整合 | 40 | 3 | 53 站 / 1 直播 / 17 解析 |
| 香雅情 | `https://raw.githubusercontent.com/xyq254245/xyqonl…` | ✅ 已整合 | 46 | 41 | 48 站 / 3 直播 / 10 解析 |
| 宝盒VIP | `https://raw.githubusercontent.com/guot55/YGBH/main…` | ✅ 已整合 | 120 | 29 | 144 站 / 1 直播 / 30 解析 |
| 真心 | `https://www.252035.xyz/z/FongMi.json` | ✅ 已整合 | 25 | 12 | 43 站 / 0 直播 / 0 解析 |
| 高天流云 | `https://raw.githubusercontent.com/gaotianliuyun/ga…` | ✅ 已整合 | 274 | 208 | 298 站 / 2 直播 / 11 解析 |
| 分享 | `https://raw.githubusercontent.com/maoystv/6/main/0…` | ✅ 已整合 | 140 | 116 | 164 站 / 9 直播 / 17 解析 |
| 短剧 | `http://box.ufuzi.com/tv/qq/短剧频道/api.json` | ✅ 已整合 | 33 | 32 | 35 站 / 1 直播 / 4 解析 |
| 东篱 | `https://raw.githubusercontent.com/chitue/dongliTV/…` | ✅ 已整合 | 48 | 33 | 93 站 / 12 直播 / 9 解析 |
| 嗷呜 | `https://9763.kstore.vip/aowu.json` | ✅ 已整合 | 78 | 75 | 84 站 / 6 直播 / 2 解析 |
| L佬 | `https://android.lushunming.qzz.io/json/index.json` | ✅ 已整合 | 32 | 20 | 45 站 / 4 直播 / 35 解析 |
| 苹果CMS | `https://pastebin.com/raw/gtbKvnE1` | ✅ 已整合 | 19 | 1 | 21 站 / 0 直播 / 51 解析 |
| 星光影库 | `https://xkykmovie.com/api/tvbox/config` | ✅ 已整合 | 1 | 1 | 3 站 / 0 直播 / 2 解析 |

## 五、剔除了哪些（按原因）

| 原因 | 数量 |
| --- | ---: |
| 网盘站点（需网盘账号 / 转存才能播） | 126 |
| 规则文件失效（404/超时） | 109 |
| 接口失效（HTTP 错误/超时/非 JSON） | 105 |
| jar 失效（spider 包 404/超时） | 68 |
| jar 内找不到对应 csp 类（站点会闪退） | 4 |
| unknown api | 1 |
| JS 引擎文件失效 | 1 |

完整的逐条剔除清单见 `dropped.csv`（含站点名、来源、失效地址）。

## 六、使用方式

1. 打开 TVBox / 影视仓 → 设置 → **配置地址**；
2. 填入 `tvbox-merged.json` 的在线地址（放到你自己的图床/GitHub Pages/Gitee 后使用 raw 链接），或直接把文件放进手机本地后选择本地文件；
3. 配置里所有相对路径已改写成**绝对地址**，因此放在任何位置都能正常加载；
4. `spider` 为默认爬虫包，部分站点带各自的 `jar` 字段（TVBox 3.x/FongMi 支持站点级 jar）。

## 七、说明与免责

- 部分源本身就是「伪装文件」：`哈基米.png` 实际是 JSON 配置（已成功整合）；`饭太硬`/`菜妮丝`/`王二小` 返回的是图片或下载导航页，`肥猫`/`南风` 返回加密数据，这些无法整合，已在上表标注。
- **关于 jar 地址**：jsDelivr 对所有 `.jar` 下载一律返回 403，而不少 GitHub 源的爬虫包是以相对路径引用的。生成时已自动把这类 jar 改写到 `gh-proxy.com` 镜像，否则会白白丢掉近 200 个站点；如果你后面发现某个 jar 404，可以换成 `ghfast.top` 等其它镜像。
- 可用性检测是从**本机网络**发起的，被网络环境阻断（如 GitHub raw）的地址会判为失效；若你的网络能访问，可自行把对应源加回。
- 接口时效性很强，建议每隔一段时间重新跑一次 `tools/` 下的脚本刷新。
- 本项目只做公开接口的聚合与连通性检测，不存储、不分发任何影视内容，版权归各内容站所有。

## 八、复现

```bash
python tools/01_fetch.py      # 抓取全部源（GitHub 自动走 jsdelivr/ghfast 镜像）
python tools/04_extract.py    # 解析各源 sites/lives/parses
python tools/06_normalize.py  # 相对路径转绝对、去重
python tools/07_probe.py      # 并发探测所有接口
python tools/10_build.py      # 生成 tvbox-merged.json
python tools/14_report.py     # 生成本报告
```