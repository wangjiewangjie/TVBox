# TVBox 精选配置

手工精选的点播配置，去掉失效源、网盘/Token 线路和同源换皮站，只留能搜能播的影视源。

## 订阅地址

jsDelivr（推荐，带版本号，国内通常可用）：

```
https://cdn.jsdelivr.net/gh/wangjiewangjie/TVBox@v1.0.21/tvbox-merged.json
```

```
https://fastly.jsdelivr.net/gh/wangjiewangjie/TVBox@v1.0.21/tvbox-merged.json
```

GitHub 加速镜像：

```
https://ghfast.top/https://raw.githubusercontent.com/wangjiewangjie/TVBox/main/tvbox-merged.json
```

```
https://gh-proxy.com/https://raw.githubusercontent.com/wangjiewangjie/TVBox/main/tvbox-merged.json
```

GitHub 原始地址：

```
https://raw.githubusercontent.com/wangjiewangjie/TVBox/main/tvbox-merged.json
```

> 不要使用 `@main` 的 jsDelivr 路径，容易命中旧缓存。Gitee raw 会被内容审核拦截（HTTP 451），国内请用 jsDelivr / 加速镜像。

TVBox / 影视仓 → 设置 → **配置地址**，填上面任一 URL。

## 当前内容

| 项目 | 数量 |
| --- | ---: |
| 点播站点 | 51 |
| 解析接口 | 15 |
| DoH | 5 |
| 去广告 / 代理规则 | 10 |

配置字段：`spider`、`sites`、`parses`、`flags`、`rules`、`doh`。不含直播（`lives` 已移除）。

站点约定：

- 名称去掉 emoji、装饰符号和夹带域名
- `key` 与站名一致，重名加 `_2`
- 同源换皮只留一个
- 不做网盘 / Token / 私有账号线路

## 仓库结构

| 路径 | 说明 |
| --- | --- |
| `tvbox-merged.json` | 点播订阅配置（主文件） |
| `live.txt` | 直播源（TXT），填到「直播源」，不要填到点播配置 |
| `api.json` | 含 `lives` 的直播配置，给部分壳子用 |
| `verify.html` | 本地核对页 |
| `tools/` | 可手工维护的配置片段：`doh` / `flags` / `parses` / `rules` / `spider` |

## 直播源

填到 **设置 → 直播源 / 直播配置**：

```
https://gitee.com/jiewangjiewang/tvbox/raw/main/live.txt
```

```
https://cdn.jsdelivr.net/gh/wangjiewangjie/TVBox@v1.0.3/live.txt
```

`live.txt` 格式：

```
分组名,#genre#
频道名,地址1#地址2
```

本地预览：在仓库目录执行 `python -m http.server 8765`，浏览器打开 `verify.html`。

## 免责声明

本仓库只聚合公开接口地址，不存储、不分发任何影视内容；版权归各内容方所有。
