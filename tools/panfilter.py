# -*- coding: utf-8 -*-
"""Detect sites that depend on a cloud drive (网盘) account."""
import re

# 名称里出现这些词，基本就是网盘资源站 / 盘搜
NAME_RE = re.compile(
    r"网盘|云盘|盘搜|盘友|盘圈|盘Ta|夸克|夸氪|阿里|115|天翼|天懿|百度|迅雷|UC盘|123盘|光鸭|盘迷|小米网盘"
    r"|人人网盘|木偶网盘|夸社网盘|pansou|quark|alist", re.I)

# csp 类名里出现这些片段，说明该站点的逻辑就是操作网盘
CLASS_RE = re.compile(
    r"PanQuark|PanUC|PanBaidu|PanXunlei|PanGuangya|PanTianyi|Pan123|PanAli|PanWebShare|PanSou|PanSearch"
    r"|PanTa|Panyq|YunPan|MyPan|MyQuark|MyXunlei|MyTianYi|MyAli|MyBaiDu|MIPanSo|KKPan|AiPan|MiPan"
    r"|QuPanSo|QuarkPanso|Quark|TgSearch|TgYunPan|PanHj|Pan1Me|115Share|Xunlei|KuaKeS|RenRen|PanConfig"
    r"|PanSoo|PanSoGuard|HunHePan|XiongDiPan|TianYiSo|NiNi|GuiGui|KuLe|Baiku|TGSou|PanSouFish|Qupans", re.I)

# 明确不是网盘的站名（片库 / 原盘 属于影视库，不是网盘）
NOT_PAN_NAME = re.compile(r"片库|原盘", re.I)


def is_netdisk(site):
    name = str(site.get("name") or "")
    api = str(site.get("api") or "")
    cls = api[4:] if api.lower().startswith("csp_") else ""
    if NAME_RE.search(name):
        return True, "名称含网盘关键词"
    if NOT_PAN_NAME.search(name):
        return False, ""
    if cls and CLASS_RE.search(cls):
        return True, "爬虫类名 %s" % cls
    return False, ""
