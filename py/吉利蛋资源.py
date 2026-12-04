# -*- coding: utf-8 -*-
"""
吉利蛋资源 · TVBox / FongMi Python 聚合爬虫

基于当前仓库已筛选可用的苹果 CMS（MacCMS）采集接口做多源聚合：
首页分类、分类翻页、搜索、详情、播放。

仅用于个人学习测试，请勿用于商业用途。
"""
from __future__ import annotations

import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import quote, urlencode, urlsplit, urlunsplit
from xml.etree import ElementTree as ET

try:
    import urllib.request as _ur
except Exception:
    _ur = None

sys.path.append("..")
try:
    from base.spider import Spider as BaseSpider
except Exception:
    class BaseSpider(object):
        pass


# 来自 tvbox-merged.json 中实测可用的 JSON/XML 采集源
SOURCES = [
    {"key": "hongniu", "name": "红牛", "api": "https://www.hongniuzy2.com/api.php/provide/vod/", "fmt": "json"},
    {"key": "hhzy", "name": "豪华", "api": "https://hhzyapi.com/api.php/provide/vod/", "fmt": "json"},
    {"key": "modu", "name": "魔都", "api": "https://www.mdzyapi.com/api.php/provide/vod/", "fmt": "json"},
    {"key": "bdzy", "name": "烂大街", "api": "https://api.apibdzy.com/api.php/provide/vod/", "fmt": "json"},
    {"key": "zy360", "name": "360", "api": "https://360zy.com/api.php/provide/vod/", "fmt": "json"},
    {"key": "iqiyi", "name": "异果", "api": "https://iqiyizyapi.com/api.php/provide/vod/", "fmt": "json"},
]

# 统一分类（各源 type_id 不完全一致时，用名称映射；请求时按源侧 class 再对齐）
HOME_CLASS = [
    {"type_id": "1", "type_name": "电影"},
    {"type_id": "2", "type_name": "连续剧"},
    {"type_id": "3", "type_name": "综艺"},
    {"type_id": "4", "type_name": "动漫"},
]

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
TIMEOUT = 10


class Spider(BaseSpider):
    def __init__(self):
        self.name = "吉利蛋资源"
        self.sources = [dict(x) for x in SOURCES]
        self._class_map = {}  # src_key -> {type_name: type_id}
        self._session_headers = {"User-Agent": UA, "Accept": "application/json,text/plain,*/*"}

    def init(self, extend=""):
        # extend 可覆盖源列表 JSON：[{"key","name","api","fmt"}]
        if isinstance(extend, str) and extend.strip().startswith("["):
            try:
                custom = json.loads(extend)
                if isinstance(custom, list) and custom:
                    self.sources = custom
            except Exception:
                pass
        return None

    def getName(self):
        return self.name

    def isVideoFormat(self, url):
        return bool(re.search(r"\.(m3u8|mp4|flv|mkv)(\?|$)", str(url or ""), re.I))

    def manualVideoCheck(self):
        return False

    def destroy(self):
        pass

    # ---------------- HTTP ----------------
    def _encode(self, url):
        sp = urlsplit(url)
        path = quote(sp.path, safe="/%:@&=+$,;~*")
        query = quote(sp.query, safe="=&%+")
        return urlunsplit((sp.scheme, sp.netloc, path, query, sp.fragment))

    def _get(self, url):
        if _ur is None:
            return None
        req = _ur.Request(self._encode(url), headers=self._session_headers)
        try:
            with _ur.urlopen(req, timeout=TIMEOUT) as r:
                return r.read()
        except Exception:
            return None

    def _api(self, src, params):
        base = (src.get("api") or "").rstrip("/")
        if not base:
            return None
        # 兼容已带 query 的地址
        joiner = "&" if "?" in base else "?"
        url = base + joiner + urlencode(params, doseq=True)
        raw = self._get(url)
        if not raw:
            return None
        text = raw.decode("utf-8", "ignore")
        fmt = (src.get("fmt") or "json").lower()
        if fmt == "xml" or text.lstrip().startswith("<"):
            return self._parse_xml(text)
        try:
            return json.loads(text)
        except Exception:
            return None

    def _parse_xml(self, text):
        # 简化 XML：尽量抽出 list/video 字段
        try:
            root = ET.fromstring(text)
        except Exception:
            return None
        out = {"list": [], "class": [], "page": 1, "pagecount": 1, "total": 0}
        for cls in root.findall(".//class/ty"):
            out["class"].append({"type_id": cls.get("id") or (cls.text or ""), "type_name": (cls.text or "").strip()})
        lst = root.find("list")
        if lst is not None:
            out["page"] = int(lst.get("page") or 1)
            out["pagecount"] = int(lst.get("pagecount") or 1)
            out["total"] = int(lst.get("recordcount") or lst.get("total") or 0)
            for v in lst.findall("video"):
                item = {}
                for child in list(v):
                    item[child.tag] = (child.text or "").strip()
                out["list"].append(item)
        return out

    # ---------------- helpers ----------------
    def _ensure_class_map(self, src):
        key = src["key"]
        if key in self._class_map:
            return self._class_map[key]
        data = self._api(src, {"ac": "list"})
        mapping = {}
        if data:
            for c in data.get("class") or []:
                name = str(c.get("type_name") or "").strip()
                tid = str(c.get("type_id") or "").strip()
                if name and tid:
                    mapping[name] = tid
        self._class_map[key] = mapping
        return mapping

    def _resolve_tid(self, src, tid):
        tid = str(tid or "")
        mapping = self._ensure_class_map(src)
        # 直接可用
        if tid in set(mapping.values()):
            return tid
        # 按首页统一名映射
        name = None
        for c in HOME_CLASS:
            if c["type_id"] == tid:
                name = c["type_name"]
                break
        if name and name in mapping:
            return mapping[name]
        # 模糊包含
        if name:
            for k, v in mapping.items():
                if name in k or k in name:
                    return v
        return tid

    def _pack_id(self, src_key, vod_id):
        return "%s::%s" % (src_key, vod_id)

    def _unpack_id(self, vod_id):
        s = str(vod_id or "")
        if "::" in s:
            a, b = s.split("::", 1)
            return a, b
        return self.sources[0]["key"], s

    def _src_by_key(self, key):
        for s in self.sources:
            if s["key"] == key:
                return s
        return self.sources[0]

    def _card(self, src, item):
        vod_id = item.get("vod_id") or item.get("id") or ""
        name = item.get("vod_name") or item.get("name") or ""
        pic = item.get("vod_pic") or item.get("pic") or ""
        remarks = item.get("vod_remarks") or item.get("vod_score") or item.get("type_name") or ""
        src_name = src.get("name") or src.get("key")
        if remarks:
            remarks = "%s · %s" % (src_name, remarks)
        else:
            remarks = src_name
        return {
            "vod_id": self._pack_id(src["key"], vod_id),
            "vod_name": name,
            "vod_pic": pic,
            "vod_remarks": remarks,
        }

    def _page(self, items, pg, limit=20, total=None):
        pg = int(pg or 1)
        limit = int(limit or 20)
        if total is None:
            total = len(items)
        return {
            "list": items,
            "page": pg,
            "pagecount": max(1, (int(total) + limit - 1) // limit) if limit else 1,
            "limit": limit,
            "total": int(total),
        }

    # ---------------- TVBox API ----------------
    def homeContent(self, filter):
        filters = {}
        src_values = [{"n": "全部源", "v": ""}] + [{"n": s["name"], "v": s["key"]} for s in self.sources]
        for c in HOME_CLASS:
            filters[c["type_id"]] = [
                {"key": "src", "name": "来源", "value": src_values},
            ]
        return {"class": list(HOME_CLASS), "filters": filters}

    def homeVideoContent(self):
        # 取前几个源首页电影类第一页混排
        items = []
        for src in self.sources[:3]:
            tid = self._resolve_tid(src, "1")
            data = self._api(src, {"ac": "detail", "t": tid, "pg": 1})
            if not data:
                continue
            for it in (data.get("list") or [])[:8]:
                items.append(self._card(src, it))
        # 去重同名
        seen = set()
        uniq = []
        for it in items:
            k = it.get("vod_name")
            if not k or k in seen:
                continue
            seen.add(k)
            uniq.append(it)
        return {"list": uniq[:24]}

    def categoryContent(self, tid, pg, filter, extend):
        extend = extend or {}
        if isinstance(extend, str):
            try:
                extend = json.loads(extend) if extend else {}
            except Exception:
                extend = {}
        src_key = str(extend.get("src") or "")
        sources = [self._src_by_key(src_key)] if src_key else self.sources

        # 单源：直接翻页；多源：只取各源当前页再混排（避免深度翻页过慢）
        merged = []
        total = 0
        for src in sources:
            real_tid = self._resolve_tid(src, tid)
            data = self._api(src, {"ac": "detail", "t": real_tid, "pg": pg})
            if not data:
                continue
            total += int(data.get("total") or 0)
            for it in data.get("list") or []:
                merged.append(self._card(src, it))
        # 多源时 total 用累加近似
        limit = 20 * len(sources) if len(sources) > 1 else 20
        return self._page(merged, pg, limit=limit, total=total or len(merged))

    def searchContent(self, key, quick, pg=1):
        key = (key or "").strip()
        if not key:
            return {"list": [], "page": 1, "pagecount": 1, "limit": 20, "total": 0}

        def one(src):
            data = self._api(src, {"ac": "detail", "wd": key, "pg": pg})
            if not data:
                return []
            return [self._card(src, it) for it in (data.get("list") or [])]

        items = []
        with ThreadPoolExecutor(max_workers=min(6, len(self.sources))) as ex:
            futs = [ex.submit(one, s) for s in self.sources]
            for f in as_completed(futs):
                try:
                    items.extend(f.result() or [])
                except Exception:
                    pass

        # 同名去重，保留先到源
        seen = set()
        uniq = []
        for it in items:
            n = it.get("vod_name")
            if not n or n in seen:
                continue
            seen.add(n)
            uniq.append(it)
        return self._page(uniq, pg, limit=40, total=len(uniq))

    def detailContent(self, ids):
        if not ids:
            return {"list": []}
        vod_id = ids[0] if isinstance(ids, list) else ids
        src_key, real_id = self._unpack_id(vod_id)
        src = self._src_by_key(src_key)
        data = self._api(src, {"ac": "detail", "ids": real_id})
        if not data or not data.get("list"):
            return {"list": []}
        item = data["list"][0]
        play_from = item.get("vod_play_from") or "吉利蛋"
        play_url = item.get("vod_play_url") or ""
        # 给线路名加源前缀，避免多源撞名
        prefix = src.get("name") or src_key
        parts = [p for p in str(play_from).split("$$$") if p]
        play_from2 = "$$$".join(["%s-%s" % (prefix, p) for p in parts]) if parts else prefix

        return {
            "list": [
                {
                    "vod_id": self._pack_id(src_key, item.get("vod_id") or real_id),
                    "vod_name": item.get("vod_name") or "",
                    "vod_pic": item.get("vod_pic") or "",
                    "type_name": item.get("type_name") or "",
                    "vod_year": item.get("vod_year") or "",
                    "vod_area": item.get("vod_area") or "",
                    "vod_actor": item.get("vod_actor") or "",
                    "vod_director": item.get("vod_director") or "",
                    "vod_content": item.get("vod_content") or item.get("vod_blurb") or "",
                    "vod_remarks": item.get("vod_remarks") or "",
                    "vod_play_from": play_from2,
                    "vod_play_url": play_url,
                }
            ]
        }

    def playerContent(self, flag, id, vipFlags):
        url = str(id or "")
        # 详情里已是直链时直接播
        if self.isVideoFormat(url) or url.startswith("http"):
            return {
                "parse": 0 if self.isVideoFormat(url) else 1,
                "url": url,
                "header": {"User-Agent": UA, "Referer": url},
            }
        return {"parse": 1, "url": url, "header": {"User-Agent": UA}}


if __name__ == "__main__":
    # 本地冒烟：搜索 + 详情
    sp = Spider()
    sp.init("")
    print("home", sp.homeContent(False).get("class"))
    print("homeVideo", len(sp.homeVideoContent().get("list") or []))
    sr = sp.searchContent("凡人修仙传", True, 1)
    print("search", sr.get("total"), [x["vod_name"] for x in (sr.get("list") or [])[:5]])
    if sr.get("list"):
        d = sp.detailContent([sr["list"][0]["vod_id"]])
        item = (d.get("list") or [{}])[0]
        print("detail", item.get("vod_name"), item.get("vod_play_from"))
