# TVBox 直播源

## 正确导入方式（很重要）

请填到 **设置 → 直播源 / 直播配置**，不要填到「点播/接口」地址。

### 推荐地址（已避开 jsDelivr @main 缓存）

```
https://fastly.jsdelivr.net/gh/wangjiewangjie/TVBox@v1.0.1/live.txt
```

```
https://cdn.jsdelivr.net/gh/wangjiewangjie/TVBox@v1.0.1/live.txt
```

```
https://fastly.jsdelivr.net/gh/wangjiewangjie/TVBox@latest/live.txt
```

### 备用

```
https://raw.githubusercontent.com/wangjiewangjie/TVBox/main/live.txt
```

```
https://ghproxy.net/https://raw.githubusercontent.com/wangjiewangjie/TVBox/main/live.txt
```

> 不要再用 `cdn.jsdelivr.net/...@main/...`，该路径容易缓存旧文件。

### 配置文件（含 lives 字段）

```
https://fastly.jsdelivr.net/gh/wangjiewangjie/TVBox@v1.0.1/api.json
```

## 格式说明

`live.txt` 为标准 TXT 直播源：

```
分组名,#genre#
频道名,地址1#地址2#地址3
```
