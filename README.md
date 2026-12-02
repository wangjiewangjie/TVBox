# TVBox 配置仓库

## 仓库内容

| 文件 | 说明 |
| --- | --- |
| `tvbox-merged.json` | **单仓聚合配置**：合并 26 个接口源、剔除失效线路后的成品 |
| `REPORT.md` | 聚合与可用性检测报告（各源状态、剔除原因、使用方式） |
| `dropped.csv` | 被剔除线路的逐条清单（站点名 / 来源 / 失效原因 / 失效地址） |
| `live.txt` | TVBox 直播源（TXT 格式） |
| `tools/` | 可复现的抓取、解析、探测、生成脚本 |

## 一、单仓聚合配置（推荐）

`tvbox-merged.json` 由 26 个单仓接口合并而成，**只保留真实连通、且能返回有效内容**的线路：

| 项目 | 数量 |
| --- | ---: |
| 可用点播站点 | 890 |
| 可用解析接口 | 40 |
| 合并前候选站点 | 1218 |
| 剔除失效站点 | 328 |

站点命名规则：

- 站点名**已去掉全部 emoji / 符号图标以及名称中间的空格**，并清理 `┃`、`【】`、`()` 等装饰（如 `💓花卷┃4K💓` → `花卷4K`）；
- 名称取的是**网站自己的名字**，名字里夹带的网址 / 域名片段会被去掉（如 `豆瓣 主线：http://嗷呜.cc/tv` → `豆瓣主线`）；
- 站点 `key` **直接由站点名生成**（如 `花卷4K`），重名自动加 `_2`、`_3`；
- **配置中不含直播源**（`lives` 已移除）。

怎么导入：TVBox / 影视仓 → 设置 → **配置地址**，填本文件的在线 raw 地址或选择本地文件。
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

### 在线订阅地址

Gitee（国内访问更稳）：

```
https://gitee.com/jiewangjiewang/tvbox/raw/master/live.txt
```

```
https://gitee.com/jiewangjiewang/tvbox/raw/main/live.txt
```

GitHub：

```
https://raw.githubusercontent.com/wangjiewangjie/TVBox/main/live.txt
```

### 在线查看

Gitee 仓库：<https://gitee.com/jiewangjiewang/tvbox>

### 格式说明

`live.txt` 为标准 TXT 直播源：

```
分组名,#genre#
频道名,地址1#地址2#地址3
```

## 免责声明

本项目只做公开接口的聚合与连通性检测，不存储、不分发任何影视内容，版权归各内容站所有。
