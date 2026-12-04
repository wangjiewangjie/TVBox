# TVBox 配置仓库

## 仓库内容

| 文件 | 说明 |
| --- | --- |
| `tvbox-merged.json` | **单仓聚合配置**：只保留电影 / 电视剧 / 综艺 / 动漫四类，已剔除失效、网盘/Token、非影视线路（502 站点） |
| `REPORT.md` | 聚合与可用性检测报告（各源状态、剔除原因、使用方式） |
| `dropped.csv` | 被剔除线路的逐条清单（站点名 / 来源 / 失效原因 / 失效地址） |
| `live.txt` | TVBox 直播源（TXT 格式） |
| `api.json` | 直播配置（含 `lives` 字段，给「配置地址」型壳子用） |
| `verify.html` | 本地验证页 |
| `tools/` | 可复现的抓取、解析、探测、生成脚本 |

## 一、单仓聚合配置（推荐）

`tvbox-merged.json` 由 26 个单仓接口合并而成，**只保留真实连通、且能返回有效内容**的线路：

| 项目 | 数量 |
| --- | ---: |
| 可用点播站点 | 393 |
| 可用解析接口 | 15 |
| 合并前候选站点 | 1218 |
| 剔除失效线路 | ~206 |
| 剔除网盘/Token 站点 | 245 |
| 剔除非影视类站点 | 275 |
| 剔除搜不到的站点 | 4 |

站点命名规则：

- 站点名**已去掉全部 emoji / 符号图标以及名称中间的空格**，并清理 `┃`、`【】`、`()` 等装饰（如 `💓花卷┃4K💓` → `花卷4K`）；
- 名称取的是**网站自己的名字**，名字里夹带的网址 / 域名片段会被去掉（如 `豆瓣 主线：http://嗷呜.cc/tv` → `豆瓣主线`）；
- 站点 `key` **直接由站点名生成**（如 `花卷4K`），重名自动加 `_2`、`_3`；
- **只保留四类内容**：电影 / 电视剧 / 综艺 / 动漫。短剧、听书、音乐、直播、体育、少儿教育、漫画游戏、工具配置、资源搜索等全部剔除；
- **网盘 / Token / 私有账号线路已剔除**：花卷、玩偶、立播、盘库、原盘、Emby、秒播、韩小圈、B 站空 Cookie、本地目录、Youtube 等；以及 `AiNew* / Wogg / Libvio / WexAi* / SheQu* / Emby*` 等需扫码或填 Token 才能播的爬虫类（TVBox 上要么弹 Token，要么直接不可用）；
- **配置中不含直播源**（`lives` 已移除）；
- **rules 已精简为 7 组**：`proxy` 只保留 GitHub / jsDelivr / 镜像等加载类主机，去掉了 11 个国内视频 CDN（走代理反而更慢、部分还拒绝海外 IP）和 3 条已无对应站点的死规则（磁力广告、火山嗅探、抖音嗅探）；六组去广告规则保持原样。

### 访问地址

jsDelivr（推荐，国内通常可用，带版本号不会被缓存）：

```
https://cdn.jsdelivr.net/gh/wangjiewangjie/TVBox@v1.0.12/tvbox-merged.json
```

```
https://fastly.jsdelivr.net/gh/wangjiewangjie/TVBox@v1.0.12/tvbox-merged.json
```

GitHub 加速镜像（国内可用）：

```
https://ghfast.top/https://raw.githubusercontent.com/wangjiewangjie/TVBox/main/tvbox-merged.json
```

```
https://gh-proxy.com/https://raw.githubusercontent.com/wangjiewangjie/TVBox/main/tvbox-merged.json
```

GitHub 原始地址（海外 / 有代理时）：

```
https://raw.githubusercontent.com/wangjiewangjie/TVBox/main/tvbox-merged.json
```

> Gitee 仓库已同步同一份代码，但 `tvbox-merged.json` 的 raw 访问会被 Gitee 内容审核拦截（HTTP 451），所以国内请用上面的 jsDelivr / ghfast 地址。

导入方式：TVBox / 影视仓 → 设置 → **配置地址**，填上面任一地址或选择本地文件。
配置里所有相对路径已改写成绝对地址，放在任何位置都能加载。

> 检测细节、每个源的存活情况、以及被剔除线路的原因，见 [REPORT.md](REPORT.md)。

### 重新生成

```bash
python tools/01_fetch.py      # 抓取全部源（GitHub 自动走 jsdelivr / ghfast 镜像）
python tools/04_extract.py    # 解析各源 sites / lives / parses
python tools/06_normalize.py  # 相对路径转绝对地址、跨源去重
python tools/07_probe.py      # 并发探测所有接口
python tools/10_build.py      # 生成 tvbox-merged.json
python tools/17_jarclasses.py # 校验 csp 站点在 jar 中是否存在对应类
python tools/14_report.py     # 生成 REPORT.md 与 dropped.csv
```

## 二、直播源（live.txt）

请填到 **设置 → 直播源 / 直播配置**，不要填到「点播/接口」地址。

### 国内推荐（Gitee，访问更稳）

```
https://gitee.com/jiewangjiewang/tvbox/raw/master/live.txt
```

```
https://gitee.com/jiewangjiewang/tvbox/raw/main/live.txt
```

配置文件（含 `lives` 字段）：

```
https://gitee.com/jiewangjiewang/tvbox/raw/master/api.json
```

### 国际 / CDN 备用

```
https://fastly.jsdelivr.net/gh/wangjiewangjie/TVBox@v1.0.3/live.txt
```

```
https://cdn.jsdelivr.net/gh/wangjiewangjie/TVBox@v1.0.3/live.txt
```

```
https://raw.githubusercontent.com/wangjiewangjie/TVBox/main/live.txt
```

> 不要再用 `cdn.jsdelivr.net/...@main/...`，该路径容易缓存旧文件。

### 在线查看

Gitee 仓库：<https://gitee.com/jiewangjiewang/tvbox>

## 格式说明

`live.txt` 为标准 TXT 直播源：

```
分组名,#genre#
频道名,地址1#地址2#地址3
```

本地验证页：打开 `verify.html`（建议在仓库目录运行 `python -m http.server 8765`）。

## 免责声明

本项目只做公开接口的聚合与连通性检测，不存储、不分发任何影视内容，版权归各内容站所有。
