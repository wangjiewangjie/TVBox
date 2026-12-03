# -*- coding: utf-8 -*-
"""Keep only movie / TV-series / variety / anime sites; drop other categories."""
import re

RULES = [
    ("短剧/短视频", re.compile(r"短剧|漫短|短视频", re.I)),
    ("听书/音频", re.compile(r"听书|有声|评书|小说|相声|播客|(?<![A-Za-z])FM|电台|广播|音乐|(?<![A-Za-z])MV(?![A-Za-z])|KTV|歌曲|舞曲|戏曲|音频|(?<![A-Za-z])DJ", re.I)),
    ("直播/电视", re.compile(r"直播|Live|央视|电视(?!剧)|卫视", re.I)),
    ("体育", re.compile(r"体育|足球|篮球|NBA|看球|球通|球吧|球赛|格斗", re.I)),
    ("少儿/教育", re.compile(r"儿歌|少儿|儿童|亲子|幼儿|宝宝|小学|初中|高中|教育|课堂|教学|绘本|童趣|兔小贝|贝乐虎", re.I)),
    ("漫画/游戏", re.compile(r"漫画|游戏", re.I)),
    ("工具/配置", re.compile(r"商店|壁纸|WebDAV|SMB|数据库|配置|设置|工具|推送|公告|测试|导航|DIY|搜索|磁力", re.I)),
]

PAN_CLASS = re.compile(r"Pan$|Pan[A-Z0-9]|PanGuard", re.I)


def classify(site):
    """Return (keep, category_or_reason)."""
    name = str(site.get("name") or "")
    api = str(site.get("api") or "")
    cls = api[4:] if api.lower().startswith("csp_") else ""
    # 电视剧必须在“电视”规则之前放行
    tv_series = re.search(r"电视剧|剧集|追剧|连续剧|剧场|短剧", name)
    for label, rx in RULES:
        if label == "直播/电视" and tv_series and not re.search(r"直播|Live|央视|卫视", name):
            continue
        if label == "短剧/短视频" and re.search(r"电视剧", name):
            continue
        if rx.search(name):
            return False, label
    if cls and PAN_CLASS.search(cls):
        return False, "网盘"
    if re.search(r"Pan$", name, re.I):
        return False, "网盘"
    return True, movie_category(name, cls)


def movie_category(name, cls):
    text = name + " " + cls
    if re.search(r"动漫|动画|番剧|二次元|anime|dongman|donghua|acg|漫", text, re.I):
        return "动漫"
    if re.search(r"综艺|variety|show", text, re.I):
        return "综艺"
    if re.search(r"电视剧|剧集|追剧|连续剧|剧场", text, re.I):
        return "电视剧"
    return "电影/综合"
