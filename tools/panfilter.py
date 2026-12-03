# -*- coding: utf-8 -*-
"""Detect sites that need cloud-drive token / private account / Emby login."""
import json
import re

# 名称里出现这些词，基本就是网盘资源站 / 盘搜 / 需登录
NAME_RE = re.compile(
    r"网盘|云盘|盘搜|盘友|盘圈|盘Ta|夸克|夸氪|阿里|115|天翼|天懿|百度|迅雷|UC盘|123盘|光鸭|盘迷|小米网盘"
    r"|人人网盘|木偶网盘|夸社网盘|pansou|quark|alist"
    r"|花卷|玩偶|木偶哥哥|立播|盘库|原盘|虎斑|蜡笔|多多4K|观影4K|七味4K|蜗牛4K|逸动4K"
    r"|闪电4K|Sed4K|小丑|即刻\*4K|双星|Emby|WebDAV|AList|LIBVIO|Libvio|韩小圈|秒播",
    re.I,
)

# csp 类名：网盘聚合 / 需 Token / 私有媒体库
CLASS_RE = re.compile(
    r"PanQuark|PanUC|PanBaidu|PanXunlei|PanGuangya|PanTianyi|Pan123|PanAli|PanWebShare|PanSou|PanSearch"
    r"|PanTa|Panyq|YunPan|MyPan|MyQuark|MyXunlei|MyTianYi|MyAli|MyBaiDu|MIPanSo|KKPan|AiPan|MiPan"
    r"|QuPanSo|QuarkPanso|Quark|TgSearch|TgYunPan|PanHj|Pan1Me|115Share|Xunlei|KuaKeS|RenRen|PanConfig"
    r"|PanSoo|PanSoGuard|HunHePan|XiongDiPan|TianYiSo|NiNi|GuiGui|KuLe|Baiku|TGSou|PanSouFish|Qupans"
    # 常见「4K 网盘 / 秒播盘」站点类
    r"|HuaJuan|Wogg|Wobg|MuOu|Mogg|Libvio|PianKu|HuBan|DuoDuo|KuaiYing|LaBi|JuTou"
    r"|ZhiNan|Zhinan|WoNiu|YiDong|Qiwei|QiWei|Gying|GuanYing|SeedHub|SheQu"
    r"|AiNewHuaJuan|AiNewWogg|AiNewGuanYing|AiQwMkv|AiNewPianKu|AiNewHuBan|AiNewMuOu"
    r"|AiNewDuoDuo|AiNewKuaiYing|AiNewLaBi|AiNewJuTou|AiNewLibvio|AiNewZhiNan|AiNewWoNiu|AiNewYiDong"
    r"|WoggAmns|LibvioAmns|QiweiAmns|GyingAmns|ZhinanAmns|SheQuydAmns|SheQu123Amns|SheQuwonAmns"
    r"|SeedHubAmns|WobgAmns|MyUC|MyAllAmns|MyQuark"
    # 王二小/嗷呜「秒播」Guard、韩小圈 —— 多数要扫码/Token/专属 jar 配置
    r"|WexAi|WexFeng|WexApp|HxqAmns|HanXiaoQuan|GuaziAmns|JinPaiAmns|NewGrV2Amns"
    # Emby / 本地 / Youtube（需账号或本机路径，TVBox 默认不可用）
    r"|Emby|LocalFile|^Local$|Youtube|YouTube",
    re.I,
)

# 明确不是网盘的例外（纯影视站名误伤保护；「原盘/盘库」在此场景就是网盘资源）
NOT_PAN_NAME = re.compile(r"^$", re.I)

# ext 里带这些键 / 值，说明要填 Cookie / Token / 账号密码
EXT_TOKEN_RE = re.compile(
    r"token|refresh_token|cookie|authorization|password|username|userid|user_id"
    r"|quark|aliyundrive|aliyun|115\.com|baidu|扫码|账号",
    re.I,
)


def _ext_blob(site):
    parts = []
    for ext in (site.get("ext"), (site.get("raw") or {}).get("ext")):
        if ext is None or ext == "":
            continue
        if isinstance(ext, (dict, list)):
            parts.append(json.dumps(ext, ensure_ascii=False))
        else:
            parts.append(str(ext))
    return "\n".join(parts)


def is_netdisk(site):
    name = str(site.get("name") or "")
    api = str(site.get("api") or "")
    cls = api[4:] if api.lower().startswith("csp_") else api
    if NAME_RE.search(name):
        return True, "名称含网盘/Token站点关键词"
    if NOT_PAN_NAME.search(name):
        return False, ""
    if cls and CLASS_RE.search(cls):
        return True, "爬虫类名 %s" % cls
    blob = _ext_blob(site)
    # Emby / 网盘类 ext 直接带账号密码或 cookie（空 cookie 的 B 站也算需配置）
    if blob and EXT_TOKEN_RE.search(blob):
        if re.search(r'"cookie"\s*:\s*""', blob) or re.search(r"cookie=\s*(&|$)", blob, re.I):
            return True, "ext 需填写 Cookie/Token"
        if re.search(r"password|username|token|refresh_token|quark|aliyun|115", blob, re.I):
            return True, "ext 含账号/Token 字段"
    return False, ""
