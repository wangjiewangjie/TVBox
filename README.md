# TVBox 直播源

## 正确导入方式（很重要）

请填到 **设置 → 直播源 / 直播配置**，不要填到「点播/接口」地址。

### 国内推荐（Gitee，访问更稳）

```
https://gitee.com/jiewangjiewang/tvbox/raw/master/live.txt
```

```
https://gitee.com/jiewangjiewang/tvbox/raw/main/live.txt
```

配置文件：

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

## 格式说明

`live.txt` 为标准 TXT 直播源：

```
分组名,#genre#
频道名,地址1#地址2#地址3
```

本地验证页：打开 `verify.html`（建议在仓库目录运行 `python -m http.server 8765`）。
