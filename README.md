# TVBox 直播源

## 正确导入方式（很重要）

请填到 **设置 → 直播源 / 直播配置**，不要填到「点播/接口」地址。

### 方式一：直接填直播列表（推荐）

```
https://cdn.jsdelivr.net/gh/wangjiewangjie/TVBox@main/live.txt
```

备用：

```
https://raw.githubusercontent.com/wangjiewangjie/TVBox/main/live.txt
```

```
https://ghproxy.net/https://raw.githubusercontent.com/wangjiewangjie/TVBox/main/live.txt
```

### 方式二：填配置文件（含 lives 字段）

```
https://cdn.jsdelivr.net/gh/wangjiewangjie/TVBox@main/api.json
```

部分壳子把配置当地址用时，用这个。

## 格式说明

`live.txt` 为标准 TXT 直播源：

```
分组名,#genre#
频道名,地址1#地址2#地址3
```
