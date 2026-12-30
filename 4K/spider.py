"""TVBox 单站客户端。采集和地址更新由本机的聚合服务处理。"""

import json
import re
from datetime import date
from http.client import HTTPException
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener


class _LocalOnly(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Spider:
    shortcuts = ("两京十五日", "凡人修仙传", "欢迎来龙餐馆", "权利的游戏")
    sections = ("电影", "剧集", "动漫", "综艺", "短剧", "最近点播")
    max_response = 8 * 1024 * 1024

    def getName(self):
        return "4K 候选检测" if getattr(self, "review", False) else "4K 聚合"

    def getDependence(self):
        return []

    def init(self, extend=""):
        config = json.loads(extend) if isinstance(extend, str) else extend
        self.shared = config == {"mode": "local4k"}
        if self.shared:
            # GitHub 订阅只指定模式。固定入口仅提供正式 4K 目录和播放，不分发本机参数。
            self.endpoint = "http://127.0.0.1:8764/4k/v1/call"
        else:
            endpoint = config["endpoint"]
            if not re.fullmatch(r"http://127\.0\.0\.1:8764/[\w-]{32}/call", endpoint):
                raise ValueError("聚合服务地址错误")
            self.endpoint = endpoint
        self.review = config.get("review") is True
        self.opener = build_opener(ProxyHandler({}), _LocalOnly())

    def _call(self, action, **fields):
        data = json.dumps(dict(fields, action=action), ensure_ascii=False).encode()
        headers = {"Content-Type": "application/json"}
        if self.shared:
            headers["X-TVBox-4K"] = "1"
        request = Request(self.endpoint, data=data, headers=headers)
        try:
            with self.opener.open(request, timeout=23) as response:
                body = response.read(self.max_response + 1)
            if len(body) > self.max_response:
                raise ValueError("响应过大")
            result = json.loads(body)
            if not isinstance(result, dict):
                raise ValueError("响应格式错误")
            return result
        except (OSError, ValueError, HTTPException, RecursionError):
            failure = {"url": "", "parse": 0} if action == "play" else {"list": []}
            failure["msg"] = "请检查本机 4K 聚合服务"
            return failure

    def homeContent(self, filter=False):
        sections = tuple(s for s in self.sections if not self.shared or s != "最近点播")
        categories = [{"type_id": title, "type_name": title} for title in sections]
        if not self.review:
            categories.extend({"type_id": str(i), "type_name": title}
                              for i, title in enumerate(self.shortcuts, 1))
        result = {"class": categories}
        if filter:
            years = [{"n": "全部", "v": ""}]
            years.extend({"n": str(date.today().year - i), "v": str(date.today().year - i)}
                         for i in range(10))
            result["filters"] = {title: [{"key": "year", "name": "年份", "value": years}]
                                 for title in sections if title != "最近点播"}
        return result

    def homeVideoContent(self):
        return {"list": []} if self.review else self.categoryContent("剧集")

    def categoryContent(self, tid, pg=1, filter=False, extend=None):
        if tid in self.sections:
            if not re.fullmatch(r"[0-9]{1,4}", str(pg)) or not 1 <= int(pg) <= 1000:
                return {"list": []}
            year = extend.get("year", "") if isinstance(extend, dict) else ""
            return self._call("category", name=tid, page=int(pg), year=year)
        if str(tid) not in {str(i) for i in range(1, len(self.shortcuts) + 1)}:
            return {"list": []}
        return self.searchContent(self.shortcuts[int(tid) - 1], False, pg)

    def searchContent(self, key, quick=False, pg="1"):
        page = str(pg or 1)
        if not re.fullmatch(r"[0-9]{1,4}", page) or not 1 <= int(page) <= 1000:
            return {"list": []}
        return self._call("search", key=key, page=int(page))

    def searchContentPage(self, key, quick, pg):
        return self.searchContent(key, quick, pg)

    def detailContent(self, ids):
        return self._call("detail", token=ids[0]) if ids else {"list": []}

    def playerContent(self, flag, id, vipFlags=None):
        return self._call("play", token=id)

    def isVideoFormat(self, url):
        return bool(re.search(r"\.(?:mp4|m3u8|mpd|flv|mkv)(?:[?#]|$)", url, re.I))

    def manualVideoCheck(self):
        return False

    def localProxy(self, params):
        return [404, "text/plain", b"", {}]

    def destroy(self):
        return None
