# -*- coding: utf-8 -*-
"""
吉利蛋资源 · TVBox / FongMi Python 爬虫

直连底层接口（从现有站点脚本反查得到），不再二次包装别人的采集脚本 / MacCMS provide/vod：

1) 南瓜底层：https://api.apinangua.com
   /api/home  /api/config  /api/channel/{tid}  /api/search  /api/video/{id}

2) mw-movie 底层：https://www.lwdys.com （同源签名协议）
   /api/mw-movie/anonymous/home/hotSearch
   /api/mw-movie/anonymous/video/searchByWord
   /api/mw-movie/anonymous/video/detail
   /api/mw-movie/anonymous/v2/video/episode/url

vod_id 形如：ng::123 / mw::456
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import quote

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


NG_HOST = "https://api.apinangua.com"
MW_HOST = "https://www.lwdys.com"
MW_SIGN_KEY = "cb808529bae6b6be45ecfab29a4889bc"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
TIMEOUT = 10
PAGE_SIZE = 24

# mw 分类（站点原始 type1）
MW_CLASS = [
    {"type_id": "mw:1", "type_name": "华视·电影"},
    {"type_id": "mw:2", "type_name": "华视·电视剧"},
    {"type_id": "mw:3", "type_name": "华视·综艺"},
    {"type_id": "mw:4", "type_name": "华视·动漫"},
]


class Spider(BaseSpider):
    def __init__(self):
        self.ng_host = NG_HOST
        self.mw_host = MW_HOST
        self._img_bases = []
        self._ng_home_cache = None

    def init(self, extend=""):
        conf = {}
        if isinstance(extend, str) and extend.strip().startswith("{"):
            try:
                conf = json.loads(extend)
            except Exception:
                conf = {}
        elif isinstance(extend, dict):
            conf = extend
        if conf.get("ng_host"):
            self.ng_host = str(conf["ng_host"]).rstrip("/")
        if conf.get("mw_host"):
            self.mw_host = str(conf["mw_host"]).rstrip("/")
        return None

    def getName(self):
        return "吉利蛋资源"

    def isVideoFormat(self, url):
        return bool(re.search(r"\.(?:m3u8|mp4|mkv|flv|ts|mov|webm|m4v|mpd)(?:\?|$)", str(url or ""), re.I))

    def manualVideoCheck(self):
        return False

    def destroy(self):
        pass

    # ---------------- HTTP ----------------
    def _http_get(self, url, headers=None):
        if _ur is None:
            return None
        h = {"User-Agent": UA, "Accept": "application/json,text/plain,*/*"}
        if headers:
            h.update(headers)
        try:
            req = _ur.Request(url, headers=h)
            with _ur.urlopen(req, timeout=TIMEOUT) as r:
                return r.read()
        except Exception:
            return None

    def _http_json(self, url, headers=None):
        raw = self._http_get(url, headers=headers)
        if not raw:
            return None
        try:
            return json.loads(raw.decode("utf-8", "ignore"))
        except Exception:
            return None

    def _build_qs(self, params):
        pairs = []
        for k, v in (params or {}).items():
            if v is None or v == "":
                continue
            pairs.append("%s=%s" % (quote(str(k), safe=""), quote(str(v), safe="")))
        return "&".join(pairs)

    # ---------------- 南瓜底层 ----------------
    def _ng_get(self, path, params=None):
        url = self.ng_host.rstrip("/") + path
        qs = self._build_qs(params)
        if qs:
            url += "?" + qs
        body = self._http_json(url)
        if not isinstance(body, dict):
            return None
        # code 可能是整数 0，不能用 `or ""`（0 会被当成假值）
        if "code" not in body:
            code = ""
        else:
            code = str(body.get("code"))
        if code.lower() in ("0", "200", "ok", "success") and "data" in body:
            return body["data"]
        return None

    def _ng_img(self, path):
        url = str(path or "")
        if not url:
            return ""
        if re.match(r"^https?://", url, re.I):
            return url
        if self._img_bases:
            return self._img_bases[0].rstrip("/") + "/" + url.lstrip("/")
        return url

    def _ng_load_config(self):
        data = self._ng_get("/api/config")
        if isinstance(data, dict):
            bases = data.get("storageBases")
            if isinstance(bases, list):
                self._img_bases = [
                    str(b).rstrip("/")
                    for b in bases
                    if re.match(r"^https?://", str(b or ""), re.I)
                ]

    def _ng_card(self, row):
        if not isinstance(row, dict) or row.get("id") is None:
            return None
        return {
            "vod_id": "ng::%s" % row.get("id"),
            "vod_name": str(row.get("title") or ""),
            "vod_pic": self._ng_img(row.get("cover") or row.get("wide")),
            "vod_remarks": "南瓜 · %s" % (row.get("latest") or row.get("category") or ""),
            "vod_year": str(row.get("year") or ""),
            "vod_area": str(row.get("region") or ""),
        }

    def _ng_home(self):
        if self._ng_home_cache:
            return self._ng_home_cache
        self._ng_load_config()
        data = self._ng_get("/api/home")
        classes, seen = [], set()
        picks, pick_seen = [], set()
        if isinstance(data, dict):
            for row in data.get("rows") or []:
                if not isinstance(row, dict):
                    continue
                ch = str(row.get("channel") or "")
                if ch and ch not in seen:
                    seen.add(ch)
                    nm = str(row.get("name") or ch)
                    classes.append({"type_id": "ng:%s" % ch, "type_name": "南瓜·%s" % nm})
                for video in list(row.get("videos") or []) + list(row.get("ranking") or []):
                    card = self._ng_card(video)
                    if card and card["vod_id"] not in pick_seen:
                        pick_seen.add(card["vod_id"])
                        picks.append(card)
            for row in data.get("hero") or []:
                card = self._ng_card(row)
                if card and card["vod_id"] not in pick_seen:
                    pick_seen.add(card["vod_id"])
                    picks.append(card)
        if not classes:
            classes = [
                {"type_id": "ng:movie", "type_name": "南瓜·电影"},
                {"type_id": "ng:tv", "type_name": "南瓜·剧集"},
                {"type_id": "ng:variety", "type_name": "南瓜·综艺"},
                {"type_id": "ng:anime", "type_name": "南瓜·动漫"},
            ]
        self._ng_home_cache = {"class": classes, "list": picks}
        return self._ng_home_cache

    def _ng_category(self, tid, pg, extend):
        page = max(1, int(pg or 1))
        params = {"page": page, "size": PAGE_SIZE, "sort": "new"}
        if isinstance(extend, dict):
            for k in ("genre", "region", "year"):
                v = str(extend.get(k) or "")
                if v and v != "all":
                    params[k] = v
            sort = str(extend.get("sort") or "")
            if sort and sort != "all":
                params["sort"] = sort
        data = self._ng_get("/api/channel/" + quote(tid, safe=""), params)
        rows = []
        total = 0
        if isinstance(data, dict):
            rows = data.get("list") or []
            total = int(data.get("total") or 0)
        elif isinstance(data, list):
            rows = data
        items = [c for c in (self._ng_card(r) for r in rows) if c]
        pagecount = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE) if total else page
        if len(items) < PAGE_SIZE:
            pagecount = page
        return {"list": items, "page": page, "pagecount": pagecount, "limit": PAGE_SIZE, "total": total or len(items)}

    def _ng_search(self, key, pg):
        page = max(1, int(pg or 1))
        data = self._ng_get("/api/search", {"q": key, "page": page, "size": PAGE_SIZE})
        rows = []
        total = 0
        if isinstance(data, dict):
            rows = data.get("list") or []
            total = int(data.get("total") or 0)
        items = [c for c in (self._ng_card(r) for r in rows) if c]
        return items, total

    def _ng_detail(self, vod_id):
        data = self._ng_get("/api/video/" + quote(str(vod_id), safe=""))
        if not isinstance(data, dict):
            return None
        actors = data.get("actors") if isinstance(data.get("actors"), list) else []
        item = {
            "vod_id": "ng::%s" % (data.get("id") or vod_id),
            "vod_name": str(data.get("title") or ""),
            "vod_pic": self._ng_img(data.get("cover") or data.get("wide")),
            "vod_year": str(data.get("year") or ""),
            "vod_remarks": str(data.get("latest") or data.get("category") or ""),
            "vod_area": str(data.get("region") or ""),
            "vod_director": str(data.get("director") or ""),
            "vod_actor": ",".join([str(a) for a in actors if a]),
            "type_name": str(data.get("category") or ""),
            "vod_content": re.sub(r"<[^>]*>", "", str(data.get("description") or "")),
        }
        froms, urls = [], []
        for src in data.get("sources") or []:
            if not isinstance(src, dict):
                continue
            eps = src.get("episodes") if isinstance(src.get("episodes"), list) else []
            parts = []
            for i, ep in enumerate(eps):
                if not isinstance(ep, dict) or not ep.get("url"):
                    continue
                nm = str(ep.get("name") or ("第%d集" % (i + 1)))
                parts.append("%s$%s" % (nm, ep.get("url")))
            if not parts:
                continue
            froms.append("南瓜-%s" % (src.get("name") or "线路"))
            urls.append("#".join(parts))
        item["vod_play_from"] = "$$$".join(froms) if froms else "南瓜"
        item["vod_play_url"] = "$$$".join(urls)
        return item

    # ---------------- mw-movie 底层 ----------------
    def _mw_sign(self, params_str):
        t = str(int(time.time() * 1000))
        raw = (params_str + "&key=" + MW_SIGN_KEY + "&t=" + t) if params_str else ("key=" + MW_SIGN_KEY + "&t=" + t)
        sign = hashlib.sha1(hashlib.md5(raw.encode("utf-8")).hexdigest().encode("utf-8")).hexdigest()
        return t, sign

    def _mw_json(self, path, params_str):
        t, sign = self._mw_sign(params_str)
        headers = {
            "User-Agent": UA,
            "Referer": self.mw_host + "/",
            "Accept": "application/json,text/plain,*/*",
            "t": t,
            "sign": sign,
        }
        return self._http_json(self.mw_host.rstrip("/") + path, headers=headers)

    def _mw_card(self, row):
        if not isinstance(row, dict) or row.get("vodId") is None:
            return None
        remarks = row.get("vodRemarks") or row.get("vodVersion") or ""
        return {
            "vod_id": "mw::%s" % row.get("vodId"),
            "vod_name": str(row.get("vodName") or ""),
            "vod_pic": str(row.get("vodPic") or ""),
            "vod_remarks": "华视 · %s" % remarks,
        }

    def _mw_search(self, key, pg):
        page = max(1, int(pg or 1))
        params_str = "keyword=%s&pageNum=%s&pageSize=%s" % (key, page, PAGE_SIZE)
        path = "/api/mw-movie/anonymous/video/searchByWord?keyword=%s&pageNum=%s&pageSize=%s" % (
            quote(key, safe="!*()'"),
            page,
            PAGE_SIZE,
        )
        data = self._mw_json(path, params_str)
        rows, total = [], 0
        if isinstance(data, dict):
            inner = data.get("data")
            if isinstance(inner, dict):
                result = inner.get("result") if isinstance(inner.get("result"), dict) else {}
                rows = result.get("list") or []
                total = int(result.get("totalCount") or 0)
        items = [c for c in (self._mw_card(r) for r in rows) if c]
        return items, total

    def _mw_hot(self):
        data = self._mw_json("/api/mw-movie/anonymous/home/hotSearch", "")
        rows = data.get("data") if isinstance(data, dict) else []
        if not isinstance(rows, list):
            return []
        return [c for c in (self._mw_card(r) for r in rows) if c]

    def _mw_category(self, type1, pg):
        page = max(1, int(pg or 1))
        tid = str(type1 or "1")
        params_str = "pageNum=%s&pageSize=%s&type1=%s" % (page, PAGE_SIZE, tid)
        path = "/api/mw-movie/anonymous/video/list?%s" % params_str
        data = self._mw_json(path, params_str)
        rows, total = [], 0
        if isinstance(data, dict):
            inner = data.get("data")
            if isinstance(inner, dict):
                rows = inner.get("list") or []
                total = int(inner.get("totalCount") or 0)
        items = [c for c in (self._mw_card(r) for r in rows) if c]
        pagecount = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE) if total else page
        if len(items) < PAGE_SIZE:
            pagecount = page
        return {
            "list": items,
            "page": page,
            "pagecount": pagecount,
            "limit": PAGE_SIZE,
            "total": total or len(items),
        }

    def _mw_detail(self, vod_id):
        data = self._mw_json("/api/mw-movie/anonymous/video/detail?id=%s" % vod_id, "id=%s" % vod_id)
        inner = data.get("data") if isinstance(data, dict) else None
        if not isinstance(inner, dict):
            return None
        item = {
            "vod_id": "mw::%s" % vod_id,
            "vod_name": str(inner.get("vodName") or ""),
            "vod_pic": str(inner.get("vodPic") or ""),
            "vod_year": str(inner.get("vodYear") or ""),
            "vod_remarks": str(inner.get("vodRemarks") or ""),
            "vod_actor": str(inner.get("vodActor") or ""),
            "vod_content": str(inner.get("vodContent") or ""),
            "type_name": str(inner.get("typeName") or ""),
        }
        parts = []
        for i, ep in enumerate(inner.get("episodeList") or []):
            if not isinstance(ep, dict) or ep.get("nid") is None:
                continue
            nm = str(ep.get("name") or ep.get("sort") or (i + 1))
            env = json.dumps({"vodId": str(vod_id), "nid": str(ep.get("nid"))}, ensure_ascii=False)
            parts.append("%s$%s" % (nm, env))
        item["vod_play_from"] = "华视"
        item["vod_play_url"] = "#".join(parts)
        return item

    def _mw_play(self, vod_id, nid):
        params_str = "id=%s&nid=%s" % (vod_id, nid)
        path = "/api/mw-movie/anonymous/v2/video/episode/url?id=%s&nid=%s" % (vod_id, nid)
        data = self._mw_json(path, params_str)
        if isinstance(data, dict):
            inner = data.get("data")
            if isinstance(inner, dict):
                lst = inner.get("list")
                if isinstance(lst, list) and lst and isinstance(lst[0], dict):
                    return str(lst[0].get("url") or "")
        return ""

    # ---------------- TVBox 入口 ----------------
    def homeContent(self, filter):
        ng = self._ng_home()
        classes = list(ng.get("class") or []) + list(MW_CLASS)
        # 来源筛选
        filters = {}
        for c in classes:
            filters[c["type_id"]] = [
                {
                    "key": "src",
                    "name": "来源",
                    "value": [
                        {"n": "全部", "v": ""},
                        {"n": "南瓜底层", "v": "ng"},
                        {"n": "华视底层", "v": "mw"},
                    ],
                }
            ]
        return {"class": classes, "filters": filters}

    def homeVideoContent(self):
        items = list(self._ng_home().get("list") or [])[:16]
        for c in self._mw_hot()[:8]:
            items.append(c)
        return {"list": items[:24]}

    def categoryContent(self, tid, pg, filter, extend):
        extend = extend or {}
        if isinstance(extend, str):
            try:
                extend = json.loads(extend) if extend else {}
            except Exception:
                extend = {}
        tid = str(tid or "")
        src = str(extend.get("src") or "")

        if tid.startswith("mw:"):
            return self._mw_category(tid.split(":", 1)[1], pg)

        # ng:xxx
        real = tid.split(":", 1)[1] if tid.startswith("ng:") else tid
        if src == "mw":
            return self._mw_category("1", pg)
        return self._ng_category(real, pg, extend)

    def searchContent(self, key, quick, pg=1):
        key = str(key or "").strip()
        if not key:
            return {"list": [], "page": 1, "pagecount": 1, "limit": PAGE_SIZE, "total": 0}

        items = []
        totals = []

        def ng():
            return self._ng_search(key, pg)

        def mw():
            return self._mw_search(key, pg)

        with ThreadPoolExecutor(max_workers=2) as ex:
            futs = [ex.submit(ng), ex.submit(mw)]
            for f in as_completed(futs):
                try:
                    part, total = f.result()
                    items.extend(part or [])
                    totals.append(int(total or 0))
                except Exception:
                    pass

        # 按 vod_id 去重（同名不同源都保留）
        seen, uniq = set(), []
        for it in items:
            vid = it.get("vod_id")
            if not vid or vid in seen:
                continue
            seen.add(vid)
            uniq.append(it)
        total = sum(totals) if totals else len(uniq)
        page = max(1, int(pg or 1))
        return {
            "list": uniq,
            "page": page,
            "pagecount": page + (1 if len(uniq) >= PAGE_SIZE else 0),
            "limit": PAGE_SIZE,
            "total": total,
        }

    def detailContent(self, ids):
        if not ids:
            return {"list": []}
        raw = str(ids[0] if isinstance(ids, list) else ids)
        if raw.startswith("mw::"):
            item = self._mw_detail(raw.split("::", 1)[1])
        elif raw.startswith("ng::"):
            item = self._ng_detail(raw.split("::", 1)[1])
        else:
            # 兼容裸 id：先南瓜后华视
            item = self._ng_detail(raw) or self._mw_detail(raw)
        return {"list": [item] if item else []}

    def playerContent(self, flag, id, vipFlags=None):
        raw = str(id or "").strip()
        # mw 播放信封
        if raw.startswith("{"):
            try:
                env = json.loads(raw)
            except Exception:
                env = None
            if isinstance(env, dict) and env.get("vodId") and env.get("nid"):
                url = self._mw_play(str(env["vodId"]), str(env["nid"]))
                if url:
                    return {
                        "parse": 0 if self.isVideoFormat(url) else 1,
                        "url": url,
                        "header": {"User-Agent": UA, "Referer": self.mw_host + "/"},
                    }
                return {"parse": 0, "url": "", "msg": "未能提取播放地址"}

        # 南瓜直链
        if raw.startswith("http"):
            return {
                "parse": 0 if self.isVideoFormat(raw) else 1,
                "url": raw,
                "header": {"User-Agent": UA, "Referer": self.ng_host + "/"},
            }
        return {"parse": 1, "url": raw, "header": {"User-Agent": UA}}


if __name__ == "__main__":
    sp = Spider()
    sp.init("")
    print("home class", [c["type_name"] for c in sp.homeContent(True)["class"][:8]])
    print("homeVideo", len(sp.homeVideoContent()["list"]))
    cat = sp.categoryContent("ng:movie", "1", True, {})
    print("cat", cat.get("total"), [x["vod_name"] for x in cat["list"][:3]])
    sr = sp.searchContent("凡人", True, 1)
    print("search", sr.get("total"), [(x["vod_name"], x["vod_id"][:12]) for x in sr["list"][:6]])
    if sr["list"]:
        d = sp.detailContent([sr["list"][0]["vod_id"]])
        it = d["list"][0]
        print("detail", it["vod_name"], it["vod_play_from"], bool(it.get("vod_play_url")))
        first = (it.get("vod_play_url") or "").split("#")[0]
        if "$" in first:
            play_id = first.split("$", 1)[1]
            print("player", sp.playerContent(it["vod_play_from"].split("$$$")[0], play_id, []))
