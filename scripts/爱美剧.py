# -*- coding: utf-8 -*-
# 爱美剧 TVBox Python 爬虫
# 站点：https://aimeiju.org/（amjXX.com 为跳转镜像）
# 线路策略：只保留名称含「AMJ」或「蓝光」的线路
# 播放：encrypt=4 时 POST /amj-play.php 用 token 换真实地址
import base64
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

sys.path.append("..")
try:
    from base.spider import Spider as BaseSpider
except Exception:
    class BaseSpider(object):
        def init(self, extend=""):
            pass

        def fetch(self, url, headers=None, timeout=15, **kwargs):
            req = urllib.request.Request(url, headers=headers or {})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                raw = r.read()

            class _Resp(object):
                def __init__(self, data):
                    self.content = data
                    try:
                        self.text = data.decode("utf-8", "replace")
                    except Exception:
                        self.text = ""

            return _Resp(raw)


class Spider(BaseSpider):
    name = "爱美剧"
    host = "https://aimeiju.org"
    play_api = "/amj-play.php"
    timeout = 20
    UA = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    )

    classes = [
        {"type_id": "1", "type_name": "电影"},
        {"type_id": "2", "type_name": "电视剧"},
        {"type_id": "126", "type_name": "短剧"},
        {"type_id": "4", "type_name": "动漫"},
        {"type_id": "3", "type_name": "综艺"},
    ]

    # 线路名需命中其一（大小写不敏感匹配 AMJ）
    LINE_KEEP = ("AMJ", "蓝光")

    def getName(self):
        return self.name

    def init(self, extend=""):
        host = ""
        if isinstance(extend, str) and extend.strip():
            raw = extend.strip()
            if raw.startswith("{"):
                try:
                    host = str(json.loads(raw).get("host") or "").strip()
                except Exception:
                    host = ""
            elif raw.startswith("http"):
                host = raw
        if host:
            self.host = host.rstrip("/")
        self.headers = {
            "User-Agent": self.UA,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "zh-CN,zh;q=0.9",
            # 不声明 zstd，避免壳子环境缺 zstandard 库时解压失败
            "Accept-Encoding": "gzip, deflate",
            "Referer": self.host + "/",
        }

    # ---------------- transport ----------------
    def _decode_raw(self, data):
        if not data:
            return ""
        if data[:2] == b"\x1f\x8b":
            import gzip

            try:
                data = gzip.decompress(data)
            except Exception:
                pass
        elif data[:4] == b"\x28\xb5\x2f\xfd":
            try:
                import zstandard as zstd

                data = zstd.ZstdDecompressor().decompress(data, max_output_size=8_000_000)
            except Exception:
                pass
        text = data.decode("utf-8", "replace")
        # 少数路径 Content-Type=json，body 是 HTML 字符串
        s = text.lstrip()
        if len(s) >= 2 and s[0] == '"' and ("<!DOCTYPE" in s or "<html" in s or "\\u003c" in s):
            try:
                loaded = json.loads(s)
                if isinstance(loaded, str):
                    return loaded
            except Exception:
                pass
        return text

    def _normalize_html(self, text):
        if not text:
            return ""
        s = text.lstrip()
        if s.startswith('"') and ("<!DOCTYPE" in s or "<html" in s or "\\u003c" in s):
            try:
                loaded = json.loads(s)
                if isinstance(loaded, str):
                    return loaded
            except Exception:
                pass
        return text

    def _get(self, url, headers=None, retries=2):
        hdrs = dict(self.headers)
        if headers:
            hdrs.update(headers)
        last = ""
        for i in range(retries):
            # 优先标准库，便于处理 zstd / gzip
            try:
                req = urllib.request.Request(url, headers=hdrs)
                with urllib.request.urlopen(req, timeout=self.timeout) as r:
                    last = self._normalize_html(self._decode_raw(r.read()))
                    if last and ("<html" in last.lower() or "/vod" in last):
                        return last
            except Exception:
                pass
            try:
                resp = self.fetch(url, headers=hdrs, timeout=self.timeout)
                if resp is None:
                    continue
                data = getattr(resp, "content", None)
                if data:
                    last = self._normalize_html(self._decode_raw(data))
                    if last:
                        return last
                text = getattr(resp, "text", None)
                if text:
                    last = self._normalize_html(text)
                    if last:
                        return last
            except Exception:
                time.sleep(0.25 * (i + 1))
        return last

    def _post_form(self, url, form, headers=None):
        hdrs = dict(self.headers)
        hdrs["Content-Type"] = "application/x-www-form-urlencoded"
        hdrs["Accept"] = "application/json"
        hdrs["Origin"] = self.host
        if headers:
            hdrs.update(headers)
        body = urllib.parse.urlencode(form).encode("utf-8")
        # 优先标准库，保证 form POST 行为稳定
        try:
            req = urllib.request.Request(url, data=body, method="POST", headers=hdrs)
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                return self._decode_raw(r.read())
        except Exception:
            pass
        try:
            resp = self.fetch(url, headers=hdrs, timeout=self.timeout, data=body)
            if resp is None:
                return ""
            text = getattr(resp, "text", None)
            if text:
                return text
            data = getattr(resp, "content", None)
            return self._decode_raw(data) if data else ""
        except Exception:
            return ""

    # ---------------- helpers ----------------
    @staticmethod
    def _abs(host, url):
        if not url:
            return ""
        url = url.replace("&amp;", "&").strip()
        if url.startswith("//"):
            return "https:" + url
        if url.startswith("http"):
            return url
        if url.startswith("/"):
            return host + url
        return host + "/" + url

    @staticmethod
    def _keep_line(name):
        if not name:
            return False
        upper = name.upper()
        if "AMJ" in upper:
            return True
        return "蓝光" in name

    @staticmethod
    def _decode_play_url(raw, encrypt):
        raw = str(raw or "")
        enc = str(encrypt or "0").strip()
        if enc == "1":
            return urllib.parse.unquote(raw)
        if enc == "2":
            try:
                return urllib.parse.unquote(
                    base64.b64decode(raw + "===").decode("utf-8", "ignore")
                )
            except Exception:
                return urllib.parse.unquote(raw)
        return raw

    def _parse_cards(self, html):
        items = []
        seen = set()
        # 海报卡片：带 voddetail 的 a
        for m in re.finditer(
            r'<a[^>]+href="(/voddetail/(\d+)\.html)"[^>]*>([\s\S]*?)</a>', html, re.I
        ):
            href, vid, inner = m.group(1), m.group(2), m.group(3)
            if vid in seen:
                continue
            title = ""
            t = re.search(r'(?:title|alt)="([^"]+)"', inner) or re.search(
                r'(?:title|alt)="([^"]+)"', m.group(0)
            )
            if t:
                title = t.group(1).strip()
            if not title:
                plain = re.sub(r"<[^>]+>", "", inner).strip()
                title = plain.split("\n")[0].strip()[:80]
            if not title:
                continue
            pic = ""
            p = re.search(r'(?:data-src|src)="([^"]+)"', inner)
            if p:
                pic = self._abs(self.host, p.group(1))
            remarks = ""
            r = re.search(
                r'class="[^"]*(?:public-list-prb|module-item-note|pic-text|feature-meta)[^"]*"[^>]*>([^<]+)',
                inner,
            )
            if r:
                remarks = r.group(1).strip()
            seen.add(vid)
            items.append(
                {
                    "vod_id": vid,
                    "vod_name": title,
                    "vod_pic": pic,
                    "vod_remarks": remarks,
                }
            )
        # 首页文字链补漏
        if not items:
            for m in re.finditer(r'href="/voddetail/(\d+)\.html"[^>]*>([^<]{1,60})</a>', html):
                vid, title = m.group(1), m.group(2).strip()
                if vid in seen or not title:
                    continue
                seen.add(vid)
                items.append(
                    {
                        "vod_id": vid,
                        "vod_name": title,
                        "vod_pic": "",
                        "vod_remarks": "",
                    }
                )
        return items

    def _parse_sources(self, html, vod_id):
        """返回 [(line_name, [(ep_name, play_path), ...]), ...]，已按 AMJ/蓝光过滤。"""
        # sid -> name（保留第一次出现顺序）
        order = []
        names = {}
        for m in re.finditer(
            r'data-source-sid="(\d+)"[^>]*data-source-name="([^"]+)"'
            r'|data-source-name="([^"]+)"[^>]*data-source-sid="(\d+)"',
            html,
        ):
            if m.group(1):
                sid, name = m.group(1), m.group(2)
            else:
                name, sid = m.group(3), m.group(4)
            if sid in names:
                continue
            names[sid] = name.strip()
            order.append(sid)

        # 面板选集
        panels = {}
        for m in re.finditer(
            r'data-pk-source-panel="(\d+)"[^>]*>([\s\S]*?)(?=<div[^>]+data-pk-source-panel=|$)',
            html,
        ):
            sid, block = m.group(1), m.group(2)
            eps = []
            for em in re.finditer(
                r'href="(/vodplay/%s-%s-(\d+)\.html)"[^>]*>([^<]*)</a>' % (re.escape(vod_id), re.escape(sid)),
                block,
            ):
                path, nid, label = em.group(1), em.group(2), em.group(3).strip()
                if not label:
                    label = "第%s集" % nid
                eps.append((label, path))
            if eps:
                panels[sid] = eps

        # 兜底：全页按 sid 扫选集
        if not panels:
            for sid in order:
                eps = []
                for em in re.finditer(
                    r'href="(/vodplay/%s-%s-(\d+)\.html)"[^>]*>([^<]*)</a>'
                    % (re.escape(vod_id), re.escape(sid)),
                    html,
                ):
                    path, nid, label = em.group(1), em.group(2), em.group(3).strip()
                    if not label:
                        label = "第%s集" % nid
                    eps.append((label, path))
                # 去重保序
                seen = set()
                uniq = []
                for label, path in eps:
                    if path in seen:
                        continue
                    seen.add(path)
                    uniq.append((label, path))
                if uniq:
                    panels[sid] = uniq

        result = []
        for sid in order:
            name = names.get(sid, "")
            if not self._keep_line(name):
                continue
            eps = panels.get(sid) or []
            if not eps:
                continue
            result.append((name, eps))
        return result

    def _player_data(self, html):
        m = re.search(
            r'<script[^>]*id=["\']amj-player-data["\'][^>]*>([\s\S]*?)</script>',
            html,
            re.I,
        )
        if m:
            try:
                return json.loads(m.group(1).strip())
            except Exception:
                pass
        m = re.search(r"window\.player_aaaa\s*=\s*JSON\.parse\([^)]+\)", html)
        # 再试经典赋值
        m = re.search(
            r'(?:var\s+|window\.)?player_aaaa\s*=\s*(\{(?:[^{}]|\{[^{}]*\})*\})\s*;',
            html,
            re.S,
        )
        if m:
            try:
                return json.loads(m.group(1))
            except Exception:
                pass
        return {}

    def _resolve_media(self, token, referer):
        raw = self._post_form(
            self.host + self.play_api,
            {"token": token},
            headers={"Referer": referer},
        )
        if not raw:
            return ""
        try:
            data = json.loads(raw)
        except Exception:
            return ""
        if data.get("error"):
            return ""
        url = str(data.get("url") or "").strip()
        return url

    def _play_headers(self, media_url="", referer=""):
        """播放头：不带 Origin，避免部分壳子/CDN 拒播。"""
        h = {"User-Agent": self.UA, "Accept": "*/*"}
        # doapi / 站内解析链：带站点 Referer 更稳
        if "110.42.52.12" in (media_url or "") or "/doapi/" in (media_url or ""):
            h["Referer"] = self.host + "/"
        elif referer:
            h["Referer"] = self.host + "/"
        return h

    def _needs_proxy(self, media_url):
        u = media_url or ""
        # IP 防盗链 / 特殊 doapi / 校验参数类，走本地代理更稳
        return any(
            x in u
            for x in (
                "110.42.52.12",
                "/doapi/",
                "whip=",
                "verify=",
                "auth_key=",
            )
        )

    def _proxy_play_url(self, media_url):
        # FongMi / 影视仓 Python 代理约定
        return "proxy://do=py&url=" + urllib.parse.quote(media_url, safe="")

    def _http_get_bytes(self, url, headers=None, timeout=20):
        hdrs = {"User-Agent": self.UA, "Accept": "*/*"}
        if headers:
            hdrs.update(headers)
        try:
            import ssl

            ctx = ssl.create_default_context()
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
            req = urllib.request.Request(url, headers=hdrs)
            with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
                return r.status, r.headers.get("Content-Type") or "", r.read()
        except Exception:
            try:
                req = urllib.request.Request(url, headers=hdrs)
                with urllib.request.urlopen(req, timeout=timeout) as r:
                    return r.status, r.headers.get("Content-Type") or "", r.read()
            except Exception:
                return 0, "", b""

    def _rewrite_m3u8(self, text, base_url):
        """把 m3u8 内分片改写到本地代理，避免二次防盗链失败。"""
        out = []
        for line in text.splitlines():
            raw = line.strip()
            if not raw or raw.startswith("#"):
                out.append(line)
                continue
            seg = raw
            if not seg.startswith("http"):
                seg = urllib.parse.urljoin(base_url, seg)
            out.append(self._proxy_play_url(seg))
        return "\n".join(out) + "\n"

    # ---------------- spider API ----------------
    def homeContent(self, filter):
        result = {"class": self.classes, "list": []}
        # 简单筛选：类型/年份（走 vodshow 槽位）
        filters = {}
        years = [{"n": "全部", "v": ""}] + [
            {"n": str(y), "v": str(y)} for y in range(2026, 2009, -1)
        ]
        for c in self.classes:
            tid = c["type_id"]
            filters[tid] = [
                {
                    "key": "class",
                    "name": "剧情",
                    "value": [
                        {"n": "全部", "v": ""},
                        {"n": "动作", "v": "动作"},
                        {"n": "喜剧", "v": "喜剧"},
                        {"n": "爱情", "v": "爱情"},
                        {"n": "科幻", "v": "科幻"},
                        {"n": "恐怖", "v": "恐怖"},
                        {"n": "剧情", "v": "剧情"},
                        {"n": "战争", "v": "战争"},
                        {"n": "武侠", "v": "武侠"},
                        {"n": "古装", "v": "古装"},
                        {"n": "犯罪", "v": "犯罪"},
                        {"n": "奇幻", "v": "奇幻"},
                        {"n": "冒险", "v": "冒险"},
                    ],
                },
                {"key": "year", "name": "年份", "value": years},
            ]
        result["filters"] = filters
        return result

    def homeVideoContent(self):
        # 优先分类页（海报完整）；首页偶发压缩/反爬异常时再回退
        best = []
        for path in ("/vodshow/1-----------.html", "/label/today.html", "/"):
            html = self._get(self.host + path)
            items = self._parse_cards(html)
            if not items:
                continue
            with_pic = sum(1 for x in items if x.get("vod_pic"))
            if with_pic >= max(1, len(items) // 3):
                return {"list": items[:48]}
            if len(items) > len(best):
                best = items
        return {"list": best[:48]}

    def categoryContent(self, tid, pg, filter, extend):
        pg = str(pg or "1")
        extend = extend or {}
        if isinstance(extend, str) and extend:
            try:
                extend = json.loads(extend)
            except Exception:
                extend = {}
        class_v = str(extend.get("class") or "")
        year_v = str(extend.get("year") or "")
        # /vodshow/{tid}---{class}--------{page}---{year}.html  （MacCMS 常见槽）
        # 实测可用：/vodshow/1---动作--------.html 、分页用 /vodshow/1-----------{page}.html
        if class_v or year_v:
            path = "/vodshow/{}---{}--------{}---{}.html".format(
                tid, urllib.parse.quote(class_v), "" if pg in ("", "1") else pg, year_v
            )
            # 空页码时去掉多余段，改用更稳的分页写法
            if pg in ("", "1") and not year_v:
                path = "/vodshow/{}---{}--------.html".format(
                    tid, urllib.parse.quote(class_v)
                )
            elif pg not in ("", "1") and not class_v and not year_v:
                path = "/vodshow/{}-----------{}.html".format(tid, pg)
        elif pg in ("", "1"):
            path = "/vodshow/{}-----------.html".format(tid)
        else:
            path = "/vodshow/{}-----------{}.html".format(tid, pg)

        html = self._get(self.host + path)
        items = self._parse_cards(html)
        return {
            "list": items,
            "page": int(pg) if str(pg).isdigit() else 1,
            "pagecount": 9999,
            "limit": 48,
            "total": 999999,
        }

    def detailContent(self, ids):
        if not ids:
            return {"list": []}
        vod_id = str(ids[0]).strip()
        html = self._get(self.host + "/voddetail/{}.html".format(vod_id))
        if not html:
            return {"list": []}

        title = ""
        m = re.search(r"<h1[^>]*>(.*?)</h1>", html, re.S)
        if m:
            title = re.sub(r"<[^>]+>", "", m.group(1)).strip()
        if not title:
            m = re.search(r'<meta[^>]+property="og:title"[^>]+content="([^"]+)"', html)
            if m:
                title = m.group(1).strip()

        pic = ""
        m = re.search(r'<meta[^>]+property="og:image"[^>]+content="([^"]+)"', html)
        if m:
            pic = self._abs(self.host, m.group(1))
        if not pic:
            m = re.search(r'(?:data-src|src)="(https?://[^"]+\.(?:jpg|jpeg|png|webp)[^"]*)"', html, re.I)
            if m:
                pic = m.group(1)

        desc = ""
        m = re.search(r'<meta[^>]+name="description"[^>]+content="([^"]+)"', html)
        if m:
            desc = m.group(1).strip()

        remarks = ""
        m = re.search(r'class="[^"]*(?:module-info-item-content|pic-text|score)[^"]*"[^>]*>([^<]+)', html)
        if m:
            remarks = m.group(1).strip()

        sources = self._parse_sources(html, vod_id)
        play_from = []
        play_url = []
        for name, eps in sources:
            play_from.append(name)
            play_url.append("#".join("{}${}".format(ep, path) for ep, path in eps))

        vod = {
            "vod_id": vod_id,
            "vod_name": title or vod_id,
            "vod_pic": pic,
            "vod_remarks": remarks,
            "vod_content": desc,
            "vod_play_from": "$$$".join(play_from),
            "vod_play_url": "$$$".join(play_url),
        }
        return {"list": [vod]}

    def searchContent(self, key, quick, pg="1"):
        pg = str(pg or "1")
        q = urllib.parse.quote(key)
        if pg in ("", "1"):
            url = self.host + "/vodsearch/-------------.html?wd={}".format(q)
        else:
            url = self.host + "/vodsearch/{}----------{}.html?wd={}".format(
                urllib.parse.quote(key), pg, q
            )
        html = self._get(url)
        return {"list": self._parse_cards(html)}

    def playerContent(self, flag, id, vipFlags):
        # id 期望为 /vodplay/{id}-{sid}-{nid}.html 或完整 URL
        path = str(id or "").strip()
        # 已是直链/代理链时直接播
        if path.startswith("proxy://") or path.startswith("http://127.0.0.1:9978/proxy"):
            return {"parse": 0, "url": path, "header": self._play_headers()}
        if path.startswith("http") and not path.startswith(self.host) and (
            ".m3u8" in path or ".mp4" in path or "/doapi/" in path
        ):
            media = path
            headers = self._play_headers(media)
            if self._needs_proxy(media):
                return {"parse": 0, "url": self._proxy_play_url(media), "header": headers}
            return {"parse": 0, "url": media, "header": headers}

        if path.startswith("http"):
            play_page = path
        elif path.startswith("/"):
            play_page = self.host + path
        elif re.match(r"^\d+-\d+-\d+$", path):
            play_page = self.host + "/vodplay/{}.html".format(path)
        else:
            play_page = self.host + "/" + path.lstrip("/")

        html = self._get(play_page, headers={"Referer": self.host + "/"})
        if not html:
            # AMJ 加密线路页面嗅探无效，避免误导性 parse=1
            return {"parse": 0, "url": "", "header": self._play_headers()}

        data = self._player_data(html)
        token = str(data.get("url") or "")
        encrypt = str(data.get("encrypt", 0))
        media = ""

        if token and encrypt == "4":
            # AMJ 专线：必须走 /amj-play.php，页面嗅探拿不到真实地址
            media = self._resolve_media(token, play_page)
        elif token:
            media = self._decode_play_url(token, encrypt)

        if media:
            if media.startswith("//"):
                media = "https:" + media
            headers = self._play_headers(media, play_page)
            # 加密线路 / 防盗链地址走本地代理，壳子直链常因头/证书失败
            if encrypt == "4" or self._needs_proxy(media):
                return {
                    "parse": 0,
                    "url": self._proxy_play_url(media),
                    "header": headers,
                }
            return {"parse": 0, "url": media, "header": headers}

        # 蓝光等明文失败时，才允许回退嗅探
        if encrypt != "4" and "AMJ" not in str(flag or "").upper():
            return {
                "parse": 1,
                "url": play_page,
                "header": self._play_headers(referer=play_page),
            }
        return {"parse": 0, "url": "", "header": self._play_headers()}

    def isVideoFormat(self, url):
        u = str(url or "")
        if u.startswith("proxy://") or "127.0.0.1:9978/proxy" in u:
            return True
        return bool(re.search(r"\.(?:m3u8|mp4|flv|ts)(?:$|\?)", u, re.I) or "/doapi/" in u)

    def manualVideoCheck(self):
        return True

    def localProxy(self, param):
        try:
            if isinstance(param, dict):
                url = param.get("url") or param.get("url=") or ""
                if not url and param:
                    # 某些壳子把整段 query 拆开传入
                    raw = urllib.parse.urlencode(param)
                    qs = urllib.parse.parse_qs(raw)
                    url = (qs.get("url") or [""])[0]
            else:
                raw = str(param or "")
                if raw.startswith("proxy://"):
                    raw = raw[len("proxy://") :]
                qs = urllib.parse.parse_qs(raw)
                url = (qs.get("url") or [""])[0]
            url = urllib.parse.unquote(url or "")
            if not url.startswith("http"):
                return [404, "text/plain", {}, b"bad url"]

            headers = self._play_headers(url)
            status, ctype, body = self._http_get_bytes(url, headers=headers)
            if status != 200 or not body:
                return [404, "text/plain", {}, b"fetch failed"]

            text_head = body[:256].decode("utf-8", "ignore")
            is_m3u8 = (
                "mpegurl" in (ctype or "").lower()
                or "#EXTM3U" in text_head
                or ".m3u8" in url.split("?")[0].lower()
            )
            if is_m3u8:
                try:
                    text = body.decode("utf-8", "replace")
                except Exception:
                    text = text_head
                rewritten = self._rewrite_m3u8(text, url)
                return [
                    200,
                    "application/vnd.apple.mpegurl",
                    {},
                    rewritten.encode("utf-8"),
                ]

            return [200, ctype or "application/octet-stream", {}, body]
        except Exception:
            return [404, "text/plain", {}, b"proxy error"]

    def destroy(self):
        pass
