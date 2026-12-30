"""TVBox 独立 4K 聚合，由 4K/build_portable.py 生成。"""
from __future__ import annotations
import ast
import base64
import hashlib
import html
import io
import ipaddress
import json
import re
import secrets
import socket
import string
import threading
import time
import unicodedata
import uuid
import zlib
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor, TimeoutError, wait
from dataclasses import dataclass, field
from datetime import date
from functools import lru_cache, partial
from http.client import HTTPException
from http.cookiejar import CookieJar
from typing import Callable
from urllib.error import HTTPError
from urllib.parse import quote, unquote, urlencode, urljoin, urlsplit
from urllib.request import HTTPCookieProcessor, HTTPRedirectHandler, Request, build_opener
from xml.etree import ElementTree as XML

try:
    from Crypto.Cipher import AES, PKCS1_v1_5
    from Crypto.PublicKey import RSA
    from Crypto.Util.Padding import pad, unpad
    HAS_CRYPTO = True
except (ImportError, OSError):
    try:
        from Cryptodome.Cipher import AES, PKCS1_v1_5
        from Cryptodome.PublicKey import RSA
        from Cryptodome.Util.Padding import pad, unpad
        HAS_CRYPTO = True
    except (ImportError, OSError):
        HAS_CRYPTO = False

TARGET = '欢迎来龙餐馆'
APPROVED = {}
SOURCE_NAMES = {'huayi': '华谊影视', 'banri': '半日闲', 'bili': '哔哩影视', 'hetun': '河豚', 'juzi': '橘汁视频', 'qq': '腾讯视频'}
EXCLUDED = ['01bdf390932d7e069b0fd795a617f48baf05b97681e149ff4125e2e169eb552b', '0fbb1bbef342f400e275bbb0cbaf3229d238bb7d9454e5eed07fd45c91fb1f0a', '163fb30cb2907145fd811754bf8bc02753e47c9f5983bcefa407dffc2db73e0a', '173bc30c5799ca91bc7fdd57437f82efed608c3b07b8f8d9bae4ae9cb7ef6211', '1937a6f3704e19c438f92a7028bd53c8cf2ce0d2804fb9e8e07914001838b114', '1f02f2f14f04b05dd0de008586aee8326aacd374322d5fc254220fabc5a014ef', '27a9be3a3bf18fd365d9f9647859a97a3a0cf62a4bfb17c5443c032e003ebfba', '44efc848d3e68fbe84b3aff4e5343b280f34bc3427754013957777b53411841d', '55476f60c885b7bd3be9282f839b93672e4de209622669e73ae3a1795c1e1b93', '582903424d948a0240dd77c6f962db83f6ee72304c70707d14e0fe7b224e9803', '657b5644fcbec96c45da9a93b5a121afc28fa4e71354d5fdf5a207fc8fbbc8c8', '730c386c38aec4b99c59b5a96757d983feecd4d4a995c4c409329319a492de03', '7b087b1db9d84e48d2996906bf277571c6f7b0551481c881ce5d8f2eafa86e37', '8e40be09041b55ec72f575c55c09d43a6365c95fc83a2a8e42cad1df109826d1', '9c0c78e14f7c5dc3b6778d8f669b20bc34d791ce1a18a7527b078ee85fabbabb', '9e2249b5082c9fd0f52480e6466dbe7dd14d7386a1995775a29e9044bb951aff', 'a1e2ba5de2b451a810ca81f497d5b4fafbcdbc62f3d6b32ea8557a0b27cff126', 'a221ccf77ed9ffd842c346e89152239a78f890b43b532d7eb8427078750a14ee', 'a455e3c3e927cc715c466482763dd91e3879323c821aeee8cd96a435eb05be2b', 'af352da55c7a0b193cfaacd6846581c5ca7b895c820d34caf12761687d209b9d', 'b7ee903971fd54ec97b19f9dad4e98860358a2badd2c00ebc6715e35881c684a', 'ba87b67fca1c8d35bea0635842172e717aa997f1f2a16b0dcedea5a1f1fd0997', 'bf004d3355d87d935c944dac7b5838dfc7c53b47f070d018e303c31087f943f3', 'c72ef0e754f0d4dfcfd464c017ecbd7c74d3f5a141f8e625d597a741c66da829', 'd10c6ba8f4330c4cd3aab11a83ff3a04b6b3e634c423d0adbef725defb3b42fc', 'd4683997b99ee8c545ae9cc7f27a823a527e62b3729bae0acbfce0a4e3e9c800', 'd7f0a1102e3254f71adf73697e3b676806b7fc98561012932c65e1935f00ab5c', 'db5b5608a6d6a57d5ec869299cafb867b5522bdc08cffa1c908efce06e1009fc', 'dededaeb8ec12e615151da3378183b9c6c6b196a0fd060d1ec6582432bdaa5ae', 'e2c1ca4a1bc30b0764227c068d71308076f1bb601eb5175f8050eed5a6f711b1', 'eb0f641992f0a933e90971ce3ae5243d446b6fee0b56962093d3cc612f983dcd']
DEFAULT_MODE = 'manual'
PROFILE_REFS = {'huayi': ('https://gh-proxy.org/raw.githubusercontent.com/qist/tvbox/master/py/华谊影视.py', '1e17f36c853631b7d95a60af2c011c422a71023790176b1441480243ace21daa', ''), 'hetun': ('https://cdn.jsdelivr.net/gh/maoystv/6@main/PY/河豚.py', 'af77f1ce83174ce67a1158c472db1617bf41ef12661710ea638b1b1262380f1f', ''), 'juzi': ('https://gh-proxy.org/https://raw.githubusercontent.com/maoystv/6/main/PY/橘汁.py', '634631f3f4d721287fdee4734a05548de0594f95e8a8bbcc584557ce90c10574', ''), 'banri': ('https://cdn.jsdelivr.net/gh/maoystv/6@main/PY/app99.py', '648037000e8fccbb5f15eb98cd2713dffd60ee85344d88374eff8f402e33d5b7', '24b3244098a45a7a977e7e6ac48acfc82febc37bf8f179f4284abc2bee20f8d5')}
SUBSCRIPTION = 'https://raw.githubusercontent.com/wangjiewangjie/TVBox/main/tvbox.json'


# quality.py
UNKNOWN = (0, 0)
UHD = (3840, 2160)
SAMPLE_BYTES = 192 * 1024


def is_uhd(size):
    return size[0] >= UHD[0] and size[1] >= UHD[1]


def below_minimum(size):
    width, height = size
    return width > 0 and height > 0 and not is_uhd(size)


def video_size(data):
    if data[4:8] in (b"ftyp", b"moov"):
        fmt = "mov"
    elif data.startswith(b"\x1aE\xdf\xa3"):
        fmt = "matroska"
    elif data.startswith(b"FLV"):
        fmt = "flv"
    elif len(data) > 376 and data[0] == data[188] == data[376] == 0x47:
        fmt = "mpegts"
    else:
        return UNKNOWN
    try:
        import av
    except ImportError:
        return UNKNOWN
    try:
        with av.open(io.BytesIO(data), format=fmt, options={"protocol_whitelist": "pipe"}) as media:
            for stream in media.streams.video:
                if stream.width and stream.height:
                    return stream.width, stream.height
    except (av.FFmpegError, ValueError, OSError):
        # 容器索引位于文件尾等情况不可判定，交给播放器实测。
        return UNKNOWN
    return UNKNOWN


def playlist_size(url, data, read_sample):
    lines = [row.strip() for row in data.decode("utf-8-sig", "replace").splitlines()]
    if any(row.startswith("#EXT-X-STREAM-INF:") for row in lines):
        # 自适应清单可切换多个分辨率，不能将声明的最高档当作实际画质。
        return UNKNOWN
    if any(row.startswith(("#EXT-X-KEY:", "#EXT-X-MAP:", "#EXT-X-BYTERANGE:")) for row in lines):
        return UNKNOWN
    part = next((row for row in lines if row and not row.startswith("#")), "")
    if not part or not re.search(r"\.ts(?:\?|$)", part, re.I):
        return UNKNOWN
    return video_size(read_sample(urljoin(url, part)))


def rank(label, observed=None):
    """同档按最近一次解析与首包用时排序。未测时只把线路名用于候选排序。"""
    size, delay = observed or (UNKNOWN, float("inf"))
    if size != UNKNOWN:
        tier = 0 if is_uhd(size) else 4
    elif re.search(r"4k|2160|uhd|原画", label, re.I):
        tier = 1
    elif re.search(r"1080|蓝光|fhd", label, re.I):
        tier = 3
    else:
        tier = 4
    return tier, delay


# common.py
SKIP = re.compile(
    r"网盘|網盤|云盘|雲盤|夸克|阿里盘|百度盘|天翼云|迅雷|磁力|扫码登录|"
    r"quark|alipan|aliyundrive|pan\.baidu|pan\.xunlei|pan\.uc|cloud\.189|"
    r"115\.com|123pan|magnet:|pikpak|yun\.139\.com|(?:UC|115|123)盘", re.I,
)
DIRECT = re.compile(r"\.(?:m3u8|mp4|mpd|mkv|flv|ts|mov|webm)(?:[?#]|$)", re.I)
EXTRA = re.compile(
    r"短视频|短視頻|小视频|短片|预告|預告|先导片|花絮|片花|幕后|剪辑|剪輯|混剪|切片|"
    r"高燃片段|精彩片段|名场面|看点合集|精彩集锦|速看|速览|彩蛋|特辑|专访|解说|解說|"
    r"抢先看|试看|宣传片|一口气看完|一次看爽|(?:原著|剧情|电影|影视)解读|"
    r"[0-9一二三四五六七八九十]+分钟(?:看完|看懂|带你看)|"
    r"(?<![a-z])(?:shorts?|clips?|trailer|teaser|highlights?|pv|mv)(?![a-z])", re.I,
)
MAX_BYTES = 5 * 1024 * 1024
PROBE_BYTES = 4096
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/125.0 Safari/537.36"


def text(value):
    return html.unescape(re.sub(r"<[^>]*>", "", str(value or ""))).strip()


def is_extra(*labels):
    # 仅匹配片名、类型、线路等短字段。剧情简介提到“解说”等词不应误删整部剧。
    for value in labels:
        field = unicodedata.normalize("NFKC", text(value))
        if EXTRA.search(field) or EXTRA.search(re.sub(r"[\s\u200b-\u200d\ufeff]+", "", field)):
            return True
    return False


def compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()


CATEGORIES = {"电影": ("电影", "影片"), "剧集": ("剧集", "电视剧", "连续剧", "电视"),
              "动漫": ("动漫", "动画", "番剧"), "综艺": ("综艺",), "短剧": ("短剧", "微短剧")}


def category_map(rows):
    output = {}
    for row in rows or ():
        if not isinstance(row, dict):
            continue
        label = text(row.get("name"))
        tid = str(row.get("id", ""))
        if not re.fullmatch(r"[0-9]{1,10}", tid):
            continue
        for name, names in CATEGORIES.items():
            if label in names:
                output.setdefault(name, tid)
    return output


def public(url, *, media=False):
    parts = urlsplit(url)
    if (parts.scheme not in ("http", "https") or parts.port == 0
            or not parts.hostname or parts.username is not None or "\\" in url
            or (media and SKIP.search(unquote(url)))
            or any(ord(c) <= 32 for c in url)):
        raise ValueError("无效地址")
    port = parts.port or (443 if parts.scheme == "https" else 80)
    records = socket.getaddrinfo(parts.hostname, port, type=socket.SOCK_STREAM)
    if not records or any(not ipaddress.ip_address(r[4][0]).is_global for r in records):
        raise ValueError("禁止连接内网")
    return url


def api_base(url):
    """保留原协议、端口及前缀。HTTPS 失败时绝不尝试降级。"""
    parts = urlsplit(url.strip())
    if parts.query or parts.fragment:
        raise ValueError("无效接口域名")
    return public(parts.geturl().rstrip("/"))


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Http:
    """按来源地址使用 HTTP 或 HTTPS。应用 POST 不跟随重定向。"""

    def __init__(self):
        self.opener = build_opener(NoRedirect(), HTTPCookieProcessor(CookieJar()))

    def post(self, base, path, *, body, headers):
        if not re.fullmatch(r"/[a-zA-Z0-9_-]+(?:/[a-zA-Z0-9_-]+)*", path):
            raise ValueError("接口路径无效")
        if body is None:
            raise ValueError("应用 POST 缺少请求体")
        _, data = self.read(base + path, body=body, headers=headers)
        return data

    def read(self, url, *, body=None, headers=None, probe=False, redirects=True, sample_bytes=PROBE_BYTES):
        if probe and (body is not None or not 0 < sample_bytes <= SAMPLE_BYTES):
            raise ValueError("请求类型不匹配")
        headers = {"User-Agent": UA, "Accept-Encoding": "identity", **(headers or {})}
        if probe:
            # 长 HLS 清单的第一条分片地址可能在多行说明之后。
            headers["Range"] = f"bytes=0-{sample_bytes - 1}"
        for _ in range(4):
            target = public(url, media=probe)
            req = Request(target, data=body, headers=headers)
            try:
                with self.opener.open(req, timeout=2 if probe else 4) as response:
                    data = response.read(sample_bytes if probe else MAX_BYTES + 1)
                    if len(data) > MAX_BYTES:
                        raise ValueError("响应过大")
                    return response.getheader("Content-Type", "").lower(), data
            except HTTPError as exc:
                exc.close()
                if probe and exc.code in (405, 416) and "Range" in headers:
                    del headers["Range"]
                    continue
                if not redirects or body is not None or exc.code not in (301, 302, 303, 307, 308):
                    raise
                if not exc.headers.get("Location"):
                    raise ValueError("缺少跳转地址") from None
                target = urljoin(url, exc.headers["Location"])
                if urlsplit(url).scheme == "https" and urlsplit(target).scheme != "https":
                    raise ValueError("拒绝降级跳转")
                if urlsplit(target).netloc != urlsplit(url).netloc:
                    headers = safe_headers(headers)
                url = target
        raise ValueError("跳转过多")

    def json(self, url, **kwargs):
        data = json.loads(self.read(url, **kwargs)[1])
        if not isinstance(data, dict):
            raise ValueError("响应格式错误")
        return data


def safe_headers(headers):
    return {k: v for k, v in (headers or {}).items()
            if isinstance(k, str) and k.lower() in ("user-agent", "referer", "origin")
            and isinstance(v, str) and "\r" not in v and "\n" not in v}


def probe_media(url, headers):
    """None 表示无效，(0, 0) 表示媒体可读但当前样本无法确定画质。"""
    if not url or SKIP.search(url):
        return None
    http = Http()
    headers = safe_headers(headers)

    def read_sample(target):
        return http.read(target, headers=headers, probe=True, sample_bytes=SAMPLE_BYTES)[1]

    try:
        mime, data = http.read(url, headers=headers, probe=True, sample_bytes=SAMPLE_BYTES)
        sample = data.lstrip(b"\xef\xbb\xbf \r\n\t")
        if not sample or "html" in mime or "json" in mime:
            return None
        if sample[:7].upper() == b"#EXTM3U":
            if not any(line and not line.startswith((b"#", b"<"))
                       for line in map(bytes.strip, sample.splitlines()[1:])):
                return None
            try:
                return playlist_size(url, sample, read_sample)
            except (OSError, ValueError, HTTPException):
                return UNKNOWN
        if "mpegurl" in mime or urlsplit(url).path.lower().endswith(".m3u8"):
            return None
        if sample.startswith((b"<", b"{", b"[")):
            return UNKNOWN if b"<mpd" in sample[:4096].lower() else None
        if (mime.startswith(("audio/", "video/")) or b"ftyp" in data[:32]
                or data.startswith((b"FLV", b"\x1aE\xdf\xa3", b"G"))):
            return video_size(data)
    except (OSError, ValueError, HTTPException):
        return None
    return None


def media_ok(url, headers):
    return probe_media(url, headers) is not None


@dataclass(frozen=True)
class Episode:
    line: str
    label: str
    value: tuple[str, ...]


@dataclass
class Movie:
    vid: str
    title: str
    year: str = ""
    pic: str = ""
    remarks: str = ""
    content: str = ""
    episodes: list[Episode] = field(default_factory=list)
    category: str = ""

    def is_extra(self):
        return is_extra(self.title, self.category, self.remarks)

    def add(self, line, label, *values):
        line, label = text(line) or "默认", text(label) or "正片"
        parts = tuple(str(v or "") for v in values)
        if (not any(parts) or any(SKIP.search(unquote(s)) for s in (line, label, *parts))
                or is_extra(line, label)):
            return
        self.episodes.append(Episode(line.translate(ESCAPE), label.translate(ESCAPE), parts))

    def card(self, identifier):
        return {"vod_id": identifier, "vod_name": self.title, "vod_year": self.year,
                "vod_pic": self.pic, "vod_remarks": self.remarks, "vod_content": self.content}


ESCAPE = str.maketrans({"#": "＃", "$": "＄"})


@dataclass
class Page:
    items: list[Movie]
    more: bool = False

    def __post_init__(self):
        self.items = [movie for movie in self.items if not movie.is_extra()]


@dataclass
class Play:
    url: str
    headers: dict[str, str] = field(default_factory=dict)
    web: bool = False
    tracks: tuple[str, ...] = ()
    size: tuple[int, int] = UNKNOWN

    def checked(self):
        headers = safe_headers(self.headers)
        if self.web:
            # 只把腾讯官方剧集页交给客户端解析，不声称已验证解析后的媒体。
            if not re.fullmatch(r"https?://v\.qq\.com/x/cover/[\w-]+/[\w-]+\.html", self.url):
                return None
            kind, data = Http().read(self.url, headers=headers, probe=True)
            if not data or "json" in kind:
                return None
        else:
            for index, target in enumerate(self.tracks or (self.url,)):
                size = probe_media(target, headers)
                if size is None:
                    return None
                if index == 0 and size != UNKNOWN:
                    self.size = size
        return {"parse": int(self.web), "jx": int(self.web), "url": self.url, "header": headers}


class LineUnavailable(ValueError):
    """单个解析线路失败，其他接口与登录态仍有效。"""


class Provider:
    def __init__(self):
        self.http = Http()
        self.host = ""
        self.previous_host = ""

    def search(self, key: str, page: int) -> Page:
        raise NotImplementedError

    def detail(self, vid: str) -> Movie:
        raise NotImplementedError

    def play(self, episode: Episode) -> Play:
        raise NotImplementedError


# aggregate.py
# Jun 在搜索开始后约 5 秒就可能显示“完成”，在此之前返回已到达的结果。
SEARCH_SECONDS = 4
MANUAL_SEARCH_SECONDS = 10
MANUAL_LOCK_SECONDS = 5
DETAIL_SECONDS = 10
PLAY_SECONDS = 19
SOURCE_PLAY_SECONDS = 9
COOLDOWN = 300
MAX_FAILURES = 3
CACHE_SIZE = 128
SEARCH_TTL = 30
DETAIL_TTL = 60
SCORE_TTL = 1800
VID = re.compile(r"[A-Za-z0-9_-]{1,128}")


def encode(data):
    return base64.urlsafe_b64encode(compact(data)).decode().rstrip("=")


def decode(data):
    if not isinstance(data, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,16384}", data):
        raise ValueError("无效条目")
    return json.loads(base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)))


def norm(value):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", value)).casefold()


def title_key(value):
    return re.sub(r"[^\w]", "", norm(value)).replace("权利的游戏", "权力的游戏")


def identity(movie):
    year = re.search(r"(?:19|20)\d{2}", movie.year)
    return norm(movie.title), year[0] if year else ""


def catalog_title(movie):
    # 去掉纯清晰度后缀。季号、地区、语言、剪辑版本等仍属于片名。
    name = unicodedata.normalize("NFKC", movie.title).strip()
    cleaned = re.sub(r"(?:\s+|[\[【(｜|·-])\s*(?:4K|UHD|2160P|1080P|超高清|蓝光)\s*[\]】)]?$",
                     "", name, flags=re.I).strip()
    return cleaned or name


def episode_id(label):
    value = norm(label)
    match = re.fullmatch(r"(?:第|ep?)?0*(\d{1,4})(?:集|话)?", value)
    return ("number", int(match[1])) if match else ("label", value)


def episode_lines(movie):
    """按线路和规范集号建索引，详情与播放对重复集号采用相同的第一条记录。"""
    lines = {}
    for ep in movie.episodes:
        lines.setdefault(ep.line, {}).setdefault(episode_id(ep.label), ep)
    return lines


class Source:
    """每个来源独立维护会话。失败重建客户端，后续请求重新发现域名。"""

    def __init__(self, name: str, create: Callable[[], Provider], *, browse=False, manual=False):
        self.name, self.create = name, create
        self.browse = browse
        self.manual = manual
        self.search_error = ""
        self.lock = threading.Lock()
        self.client = None
        self.previous_host = ""
        self.failures = self.retry_at = 0

    def ready(self):
        return time.monotonic() >= self.retry_at

    def call(self, action, *args):
        if not self.ready():
            return None
        searching = self.manual and action == "search"
        if not self.lock.acquire(timeout=MANUAL_LOCK_SECONDS if searching else 0.5):
            if searching:
                self.search_error = "站点忙，等待连接超时"
            if action == "play":
                # 其他请求还在使用会话，不能把未尝试的线路记成失效。
                raise TimeoutError("来源忙")
            return None
        try:
            if not self.ready():
                return None
            for attempt in range(1 if action == "play" else 2):
                try:
                    if self.client is None:
                        self.client = self.create()
                        self.client.previous_host = self.previous_host
                    result = getattr(self.client, action)(*args)
                    if action == "detail" and (not result.title or result.vid != args[0]):
                        raise ValueError("详情不匹配")
                except LineUnavailable:
                    if searching:
                        self.search_error = "接口不可用"
                    return None
                except Exception as error:
                    # 只打印错误类别。网络异常原文可能带有临时鉴权地址。
                    if searching:
                        phase = "参数加载" if self.client is None else "站点请求"
                        self.search_error = phase + "失败 · " + type(error).__name__
                    if self.client is not None:
                        self.previous_host = self.client.host
                        self.client = None
                    if action != "play" and attempt == 0:
                        continue
                    self.failures += 1
                    if self.failures >= MAX_FAILURES:
                        self.retry_at = time.monotonic() + COOLDOWN
                        self.failures = 0
                    reason = "，暂停 5 分钟" if not self.ready() else ""
                    print(f"{self.name} {action} {type(error).__name__}{reason}")
                    return None
                self.failures = 0
                if searching:
                    self.search_error = ""
                return result
        finally:
            self.lock.release()


class Aggregate:
    def __init__(self, sources: dict[str, Source], *, samples=None, review=False, manual=False):
        self.sources = sources
        self.samples = samples
        self.review = review
        self.manual = manual
        self.pool = ThreadPoolExecutor(max_workers=max(2, len(sources) + 1))
        self.lock = threading.Lock()
        self.inflight = {}
        self.last_search = None
        self.pages = OrderedDict()
        self.titles = OrderedDict()
        self.records = OrderedDict()
        self.rejected = OrderedDict()
        self.scores = OrderedDict()
        self.recent = OrderedDict()

    def close(self):
        self.pool.shutdown(wait=False, cancel_futures=True)

    def _submit(self, job):
        # 相同请求共享正在进行的任务，避免 TVBox 快搜和普通搜索争抢同一站的会话。
        with self.lock:
            if job in self.inflight:
                return self.inflight[job]
            future = self.pool.submit(*job)
            self.inflight[job] = future

        def release(_):
            with self.lock:
                self.inflight.pop(job, None)

        # 已完成的 Future 会立即执行回调，必须在锁外注册。
        future.add_done_callback(release)
        return future

    def collect(self, jobs, timeout=DETAIL_SECONDS, *, remember=None):
        pending = {key: self._submit(args) for key, args in jobs.items()
                   if self.sources[key].ready()}
        if remember is not None:
            # 保存这一轮的任务，用户重新打开结果时可直接读取迟到的响应。
            self.last_search = (remember, pending)
        # 超时只结束当前等待，其他请求仍可使用在途结果。
        done, _ = wait(pending.values(), timeout=timeout)
        return {key: result for key, f in pending.items()
                if f in done and not f.cancelled() and (result := f.result()) is not None}

    def _load_page(self, code, action, *args):
        lookup = (code, action, *args)
        result = self._cached(self.pages, lookup)
        if result is None:
            result = self.sources[code].call(action, *args)
            if result and result.items:
                self._remember(self.pages, lookup, result, SEARCH_TTL)
        return result

    def search(self, key, page=1, *, quick=False):
        if (not isinstance(key, str) or not key.strip() or len(key) > 128
                or type(page) is not int or not 1 <= page <= 1000):
            raise ValueError("搜索参数错误")
        # “权利的游戏”是快捷搜索沿用的写法，上游普遍收录为“权力的游戏”。
        key = key.strip()
        if key == "权利的游戏":
            key = "权力的游戏"
        jobs = {code: (self._load_page, code, "search", key, page)
                for code in self.sources if self._allowed_source(code)}
        timeout = MANUAL_SEARCH_SECONDS if self.manual and not quick else SEARCH_SECONDS
        results = self.collect(jobs, timeout, remember=(key, page) if self.manual else None)
        return self._cards(results, page, query=title_key(key))

    def search_snapshot(self):
        """仅查看最近一轮真实搜索，既不发新请求，也不把未完成当成无结果。"""
        snapshot = self.last_search
        if not self.manual or not snapshot:
            return {"list": [], "msg": "请先搜索影片"}, {}
        (key, page), pending = snapshot
        results, status = {}, {}
        for code, source in self.sources.items():
            task = pending.get(code)
            if task is None:
                status[code] = "连续失败，暂时停用"
            elif not task.done():
                status[code] = "请求中，请稍后重进"
            elif task.cancelled() or task.exception() is not None:
                status[code] = "请求中断"
            elif task.result() is None:
                status[code] = source.search_error or "请求失败"
            else:
                results[code] = task.result()
        counts = {}
        cards = self._cards(results, page, query=title_key(key), counts=counts)
        for code in results:
            count = counts.get(code, 0)
            status[code] = f"{count} 条" if count else "无匹配正片"
        return cards, status

    def _allowed_source(self, code):
        return self.review or self.manual or bool(self.samples and code in self.samples.sources)

    def _eligible(self, route):
        if self.manual:
            return bool(self.samples and not self.samples.blocked(route))
        return self.review or bool(self.samples and self.samples.eligible(route))

    def category(self, name, page=1, year=""):
        if type(page) is not int or not 1 <= page <= 1000:
            raise ValueError("分类页码错误")
        if name == "最近点播":
            with self.lock:
                rows = list(reversed(self.recent.values())) if page == 1 else []
            if not self.review:
                rows = [card for card in rows if self._refs(card["vod_id"])[1]]
            return {"list": rows, "page": page, "pagecount": page}
        if not isinstance(year, str) or (year and not re.fullmatch(r"(19|20)[0-9]{2}", year)):
            raise ValueError("无效分类")
        if name not in CATEGORIES:
            raise ValueError("无效分类")
        jobs = {code: (self._load_page, code, "category", name, page, year)
                for code, source in self.sources.items() if source.browse and self._allowed_source(code)}
        return self._cards(self.collect(jobs, SEARCH_SECONDS), page, year_filter=year)

    def _cards(self, results, page, *, query="", year_filter="", counts=None):
        candidates, years = [], {}
        for code, data in results.items():
            for movie in data.items:
                if not VID.fullmatch(movie.vid) or not movie.title:
                    continue
                # 腾讯的推荐区也混有混剪专辑，只保留片名相关的条目。
                if code == "qq" and query and query not in title_key(movie.title):
                    continue
                title, year = self._identity(movie)
                if not self._allowed_source(code):
                    continue
                if year_filter and year != year_filter:
                    continue
                candidates.append((code, movie, title, year))
                if year:
                    years.setdefault(title, set()).add(year)
        groups = {}
        for code, movie, title, year in candidates:
            known = years.get(title, set())
            if self.manual and not year and len(known) == 1:
                year = next(iter(known))
            # 同名翻拍同时出现时，缺年记录不猜测对应的版本。
            merge = year or (self.manual and not known)
            group = (title, year, "" if merge else (code, movie.vid))
            _, refs = groups.setdefault(group, (movie, {}))
            refs.setdefault(code, movie.vid)
        rows = []
        for (title, year, _), (movie, refs) in groups.items():
            card = movie.card(encode([(title, year), refs]))
            tag = self.sources[next(iter(refs))].name if len(refs) == 1 else f"{len(refs)} 源"
            if self.manual:
                card["vod_name"] = catalog_title(movie)
                card["vod_year"] = year
                self._remember(self.titles, (title, year), card["vod_name"], SCORE_TTL)
                tag = f"手测 · {len(refs)} 站命中"
            if counts is not None:
                for code in refs:
                    counts[code] = counts.get(code, 0) + 1
            card["vod_remarks"] = (tag + " · " + movie.remarks).strip(" ·")
            rows.append(card)
        more = any(data.more for data in results.values())
        result = {"page": page, "pagecount": page + int(more), "list": rows}
        if not self.review and not any(self._allowed_source(code) for code in self.sources):
            result["msg"] = "暂时没有通过指定影片 4K 实测的线路"
        return result

    def _refs(self, token):
        (title, year), refs = decode(token)
        if (not isinstance(title, str) or not isinstance(year, str) or not isinstance(refs, dict)
                or len(refs) > 8 or (len(refs) > 1 and not year and not self.manual)):
            raise ValueError("无效影片")
        return (title, year), {k: v for k, v in refs.items()
                              if k in self.sources and isinstance(v, str) and VID.fullmatch(v)
                              and self._allowed_source(k)}

    def _remember(self, cache, key, value, ttl=DETAIL_TTL):
        with self.lock:
            cache[key] = (time.monotonic() + ttl, value)
            cache.move_to_end(key)
            if len(cache) > CACHE_SIZE:
                cache.popitem(last=False)

    def _cached(self, cache, key):
        with self.lock:
            entry = cache.get(key)
            if entry is None:
                return None
            if entry[0] <= time.monotonic():
                del cache[key]
                return None
            cache.move_to_end(key)
            return entry[1]

    def _blocked(self, route):
        return (not self._eligible(route) or self._cached(self.rejected, route) is not None
                or bool(self.samples and self.samples.blocked(route)))

    def _rank(self, code, vid, line):
        key = (code, vid, line)
        measured = self.samples.score(key) if self.samples else None
        return rank(line, measured or self._cached(self.scores, key))

    def _identity(self, movie):
        title, year = identity(movie)
        return (norm(catalog_title(movie)), year) if self.manual else (title, year)

    def _matches(self, movie: Movie, expected):
        if movie is None or movie.is_extra():
            return False
        name, year = self._identity(movie)
        return name == expected[0] and (not expected[1] or year == expected[1] or (self.manual and not year))

    def _movie(self, code, vid, expected, *, refresh=False):
        if not refresh:
            cached = self._cached(self.records, (code, vid))
            if self._matches(cached, expected):
                return cached
        movie = self.sources[code].call("detail", vid)
        if self._matches(movie, expected) and movie.episodes:
            self._remember(self.records, (code, vid), movie)
            return movie
        return None

    def _locate(self, code, vid, expected):
        """旧影片 ID 失效时只接受同站、同片名和同年份的唯一新 ID。"""
        if not expected[1] or not self.sources[code].ready():
            return None
        page = self.sources[code].call("search", expected[0], 1)
        if page is None:
            return None
        ids = {row.vid for row in page.items
               if self._identity(row) == expected and VID.fullmatch(row.vid)}
        if len(ids) != 1 or vid in ids:
            return None
        candidate = ids.pop()
        replacement = self._movie(code, candidate, expected, refresh=True)
        if replacement:
            self._remember(self.records, (code, vid), replacement)
        return replacement

    def _supplement(self, code, expected, keyword, pending):
        """首屏未返回的站点先复用同轮搜索，再按正片名精确匹配。"""
        page = None
        if pending is not None:
            try:
                page = pending.result(timeout=SEARCH_SECONDS)
            except TimeoutError:
                return None
        if page is None or not any(self._matches(row, expected) for row in page.items):
            page = self._load_page(code, "search", keyword, 1)
        if not page:
            return None
        matches = {row.vid: self._identity(row)[1] for row in page.items
                   if VID.fullmatch(row.vid) and self._matches(row, expected)}
        if expected[1] and expected[1] in matches.values():
            matches = {vid: year for vid, year in matches.items() if year == expected[1]}
        if len(matches) != 1:
            return None
        return self._movie(code, next(iter(matches)), expected)

    def _station_line(self, code, movie, film, blocked):
        # 一站只占一个播放标签。每集保留站内最优候选的真实线路名，点播时不会串站。
        choices = {}
        for line, episodes in episode_lines(movie).items():
            key = (code, movie.vid, line)
            priority = (not self.samples.eligible(key), self._rank(*key), -len(episodes))
            for target, ep in episodes.items():
                route = (*key, target)
                if route in blocked or not self._eligible(route):
                    continue
                if target not in choices or priority < choices[target][0]:
                    choices[target] = (priority, line, ep)
        if not choices:
            return None
        if all(key[0] == "number" for key in choices):
            choices = dict(sorted(choices.items()))
        parts = [ep.label + "$" + encode([film, code, line, ep.label])
                 for _, line, ep in choices.values()]
        return min(row[0] for row in choices.values()), self.sources[code].name, "#".join(parts)

    def detail(self, token):
        expected, refs = self._refs(token)
        jobs = {code: (self._movie, code, vid, expected) for code, vid in refs.items()}
        if self.manual and refs and 0 < len(expected[0]) <= 128:
            keyword = self._cached(self.titles, expected) or expected[0]
            recent = self.last_search
            pending = recent[1] if recent and title_key(recent[0][0]) in title_key(keyword) else {}
            for code in self.sources:
                if code not in refs:
                    jobs[code] = (self._supplement, code, expected, keyword, pending.get(code))
        results = self.collect(jobs)
        # 已有可用来源时不为其他慢站延长首屏等待。仅在旧记录全失效时补搜。
        if not results:
            results = self.collect({code: (self._locate, code, vid, expected)
                                    for code, vid in refs.items()})
        if self.manual and not expected[1]:
            # 缺年卡片以原始命中站详情为准，补搜到的其他年份不能串进来。
            years = {code: self._identity(movie)[1] for code, movie in results.items()}
            year = next((years[c] for c in refs if years.get(c)), "")
            if not year and len(set(filter(bool, years.values()))) == 1:
                year = next(y for y in years.values() if y)
            results = {c: movie for c, movie in results.items() if not years[c] or years[c] == year}
            expected = (expected[0], year)
        lines, card = [], None
        valid = {code: movie.vid for code, movie in results.items()}
        if not valid:
            return {"list": [], "msg": "暂无可用正片"}
        # 播放标识只含影片 ID、源、线路和集名，临时 URL 仅保留在内存。
        film = encode([expected if self.manual else identity(next(iter(results.values()))), valid])
        with self.lock:
            now = time.monotonic()
            blocked = {route for route, (until, _) in self.rejected.items() if until > now}
        for code, movie in results.items():
            if self.manual:
                station = self._station_line(code, movie, film, blocked)
                if station:
                    card = card or movie.card(token)
                    lines.append(station)
                continue
            for line, episodes in sorted(episode_lines(movie).items()):
                parts = []
                for target, ep in episodes.items():
                    route = (code, movie.vid, line, target)
                    if not self._eligible(route) or route in blocked or (self.samples and self.samples.blocked(route)):
                        continue
                    identifier = encode([film, code, line, ep.label])
                    parts.append(ep.label + "$" + identifier)
                if parts:
                    card = card or movie.card(token)
                    label = self.sources[code].name + "｜" + line
                    lines.append((self._rank(code, movie.vid, line), label, "#".join(parts)))
        if not card:
            return {"list": [], "msg": "本片线路暂不可用"}
        lines.sort(key=lambda row: row[0])
        if self.manual:
            card["vod_name"] = catalog_title(next(iter(results.values())))
            card["vod_year"] = expected[1]
            card["vod_remarks"] = f"{len(lines)} 条站点线路 · 手测，画质待验证"
        card["vod_play_from"] = "$$$".join(row[1] for row in lines)
        card["vod_play_url"] = "$$$".join(row[2] for row in lines)
        return {"list": [card]}

    def _candidates(self, code, movie, preferred, target):
        lines = episode_lines(movie)
        if self.manual:
            # 手测只重取当前线路的地址，不能用另一条线路的画面代替。
            episode = lines.get(preferred, {}).get(target)
            return {preferred: episode} if episode else {}
        order = sorted(lines, key=lambda line: (line != preferred, self._rank(code, movie.vid, line)))
        return {line: lines[line][target] for line in order if target in lines[line]}

    def _try_source(self, code, vid, expected, preferred, target, deadline):
        source = self.sources[code]
        movie = self._movie(code, vid, expected) or self._locate(code, vid, expected)
        if movie is None:
            return None
        candidates = self._candidates(code, movie, preferred, target)
        refreshed = False
        while candidates and source.ready() and time.monotonic() < deadline:
            line = next(iter(candidates))
            episode = candidates.pop(line)
            route = (code, movie.vid, line, target)
            if self._blocked(route):
                continue
            started = time.monotonic()
            play = source.call("play", episode)
            try:
                checked = play.checked() if play else None
            except (OSError, ValueError, TypeError, HTTPException):
                checked = None
            if checked:
                if below_minimum(play.size):
                    # 确认低清后直接换线，不浪费一次地址刷新。只屏蔽这一集。
                    self._remember(self.rejected, route, True, COOLDOWN)
                    if self.samples:
                        self.samples.record(route, {"status": "low", "size": "%dx%d" % play.size},
                                            title=movie.title)
                    continue
                delay = time.monotonic() - started
                self._remember(self.scores, route[:3], (play.size, delay), SCORE_TTL)
                return checked, route
            if time.monotonic() >= deadline:
                return None
            if not refreshed:
                # 一次刷新覆盖本站所有线路。优先重试原线路，新出现的同集线路也可参与换线。
                refreshed = True
                fresh = self._movie(code, movie.vid, expected, refresh=True)
                if fresh is None and time.monotonic() < deadline:
                    fresh = self._locate(code, movie.vid, expected)
                if fresh:
                    movie = fresh
                    candidates = self._candidates(code, movie, line, target)
                    continue
                # 详情暂时不可用时，继续尝试原详情中的其他同集线路。
            if time.monotonic() >= deadline:
                return None
            self._remember(self.rejected, route, True, COOLDOWN)
        return None

    def play(self, token, *, on_select=None):
        film, first, line, label = decode(token)
        expected, refs = self._refs(film)
        if not self.review and first not in refs:
            return {"url": "", "parse": 0, "msg": "此来源未通过 4K 验证"}
        if first not in refs or not isinstance(label, str) or not isinstance(line, str):
            raise ValueError("未知播放项")
        if not self._eligible((first, refs[first], line, episode_id(label))):
            return {"url": "", "parse": 0, "msg": "此线路未通过 4K 验证"}
        if self.manual:
            refs = {first: refs[first]}
        deadline = time.monotonic() + PLAY_SECONDS
        for code in sorted(refs, key=lambda c: c != first):
            if not self.sources[code].ready():
                continue
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            budget = min(remaining, SOURCE_PLAY_SECONDS if len(refs) > 1 else PLAY_SECONDS)
            future = self.pool.submit(self._try_source, code, refs[code], expected,
                                      line if code == first else "", episode_id(label),
                                      time.monotonic() + budget)
            try:
                result = future.result(timeout=budget)
            except TimeoutError:
                future.cancel()
                continue
            if result:
                response, route = result
                if on_select:
                    on_select(route)
                movie = self._cached(self.records, (code, refs[code]))
                if movie:
                    card = movie.card(film)
                    card["vod_remarks"] = "最近点播 · " + label
                    key = identity(movie) if expected[1] else (code, movie.vid)
                    with self.lock:
                        self.recent[key] = card
                        self.recent.move_to_end(key)
                        if len(self.recent) > 40:
                            self.recent.popitem(last=False)
                return response
        return {"url": "", "parse": 0, "msg": "本集暂无可用线路，请稍后刷新"}


# providers/web.py
def cover(url):
    return "https:" + url if url.startswith("//") else url


def dash_play(dash, headers):
    duration = float(dash["duration"])
    if not 0 < duration <= 86400:
        raise ValueError("无效时长")
    root = XML.Element("MPD", xmlns="urn:mpeg:dash:schema:mpd:2011", type="static",
                       profiles="urn:mpeg:dash:profile:isoff-on-demand:2011",
                       mediaPresentationDuration=f"PT{duration}S", minBufferTime="PT1.5S")
    period = XML.SubElement(root, "Period", start="PT0S")
    tracks = []
    size = (0, 0)
    for kind in ("video", "audio"):
        choices = [s for s in dash[kind] if (s.get("baseUrl") or s.get("base_url"))
                   and (s.get("SegmentBase") or s.get("segment_base"))]
        stream = max(choices, key=lambda s: (int(s.get("height", 0)), int(s["bandwidth"])))
        url = stream.get("baseUrl") or stream["base_url"]
        if kind == "video" and stream.get("width") and stream.get("height"):
            size = (int(stream["width"]), int(stream["height"]))
        tracks.append(url)
        group = XML.SubElement(period, "AdaptationSet", mimeType=kind + "/mp4")
        attrs = {k: str(stream[k]) for k in ("bandwidth", "codecs", "width", "height", "frameRate")
                 if k in stream}
        rep = XML.SubElement(group, "Representation", id=kind, **attrs)
        XML.SubElement(rep, "BaseURL").text = url
        parts = stream.get("SegmentBase") or stream["segment_base"]
        seg = XML.SubElement(rep, "SegmentBase", indexRange=parts.get("indexRange") or parts["index_range"])
        XML.SubElement(seg, "Initialization", range=parts.get("Initialization") or parts["initialization"])
    mpd = base64.b64encode(XML.tostring(root, encoding="utf-8")).decode()
    return Play("data:application/dash+xml;base64," + mpd, headers, tracks=tuple(tracks), size=size)


class Bili(Provider):
    BASE = "https://api.bilibili.com"
    HEADERS = {"Referer": "https://www.bilibili.com/"}
    ORDER = (46, 47, 18, 2, 53, 8, 23, 32, 15, 50, 10, 31, 58, 3, 45, 35,
             27, 43, 5, 49, 33, 9, 42, 19, 29, 28, 14, 39, 12, 38, 41, 13)

    def _get(self, path):
        result = self.http.json(self.BASE + path, headers=self.HEADERS)
        if result.get("code") != 0:
            raise ValueError("番剧接口不可用")
        return result.get("result") or result["data"]

    def search(self, key, page):
        nav = self.http.json(self.BASE + "/x/web-interface/nav", headers=self.HEADERS)
        imgs = nav["data"]["wbi_img"]
        pair = "".join(urlsplit(imgs[name]).path.rsplit("/", 1)[-1].split(".")[0]
                       for name in ("img_url", "sub_url"))
        mixin = "".join(pair[i] for i in self.ORDER)
        params = {"page_size": 20, "page": page, "platform": "pc", "wts": int(time.time()),
                  "keyword": re.sub(r"[!'()*]", "", key)}
        query = urlencode(sorted(params.items()), quote_via=quote)
        digest = hashlib.md5((query + mixin).encode(), usedforsecurity=False).hexdigest()
        data = self._get("/x/web-interface/wbi/search/all/v2?" + query + "&w_rid=" + digest)
        items = []
        for group in data["result"]:
            if group.get("result_type") not in ("media_ft", "media_bangumi"):
                continue
            for item in group.get("data") or []:
                title = text(item.get("title"))
                if item.get("season_id") and not is_extra(title, item.get("season_type_name")):
                    items.append(Movie(str(item["season_id"]), title, text(item.get("year")),
                                       cover(item.get("cover") or ""), text(item.get("index_show"))))
        return Page(items, bool(items) and int(data.get("numPages") or 1) > page)

    def detail(self, vid):
        data = self._get("/pgc/view/web/season?season_id=" + vid)
        date = (data.get("publish") or {}).get("pub_time", "")
        movie = Movie(str(data["season_id"]), text(data["title"]), text(date)[:4],
                      cover(data.get("cover") or ""), content=text(data.get("evaluate")))
        episodes = data.get("episodes") or next(
            (s["episodes"] for s in data.get("section") or []
             if s.get("title") == "正片" and s.get("episodes")), [])
        for ep in episodes:
            label = text(ep.get("title"))
            if (not ep.get("cid") or not ep.get("id") or ep.get("drm_tech_type")
                    or is_extra(label, ep.get("long_title"), ep.get("badge"))):
                continue
            movie.add("番剧", label or ep.get("long_title"), ep["cid"], ep["id"])
        return movie

    def play(self, episode):
        cid, eid = episode.value
        params = {"cid": cid, "ep_id": eid, "qn": 127, "fnver": 0, "fnval": 16, "fourk": 1}
        data = self._get("/pgc/player/web/playurl?" + urlencode(params))
        if data.get("is_preview") or data.get("drm_type"):
            raise ValueError("仅有试看或受保护的内容")
        if data.get("dash"):
            return dash_play(data["dash"], self.HEADERS)
        if len(data.get("durl", [])) == 1:
            return Play(data["durl"][0]["url"], self.HEADERS)
        raise ValueError("没有完整音视频")


class Tencent(Provider):
    # 腾讯也会把若干分钟的用户短视频打包成“专辑”，只有类型判断仍会漏掉。
    MIN_FEATURE_SECONDS = 600
    SEARCH = "https://pbaccess.video.qq.com/trpc.videosearch.mobile_search.MultiTerminalSearch/MbSearch?vplatform=2"
    HEADERS = {"Origin": "https://v.qq.com", "Referer": "https://v.qq.com/"}

    @classmethod
    def short_album(cls, info):
        kind = text(info.get("typeName"))
        if is_extra(kind, info.get("title"), info.get("subTitle"), info.get("titleSuffix")):
            return True
        if "短剧" in kind:
            return False
        durations = [(info.get("coverDoc") or {}).get("timeLong")]
        for site in info.get("playSites") or []:
            if text(site.get("enName")).lower() == "qq":
                durations.extend(e.get("duration") for e in site.get("episodeInfoList") or [])
        known = [int(str(v)) for v in durations if re.fullmatch(r"[0-9]{1,8}", str(v))]
        return 0 < max(known, default=0) < cls.MIN_FEATURE_SECONDS

    def search(self, key, page):
        body = {"query": key, "pagenum": page - 1, "pagesize": 30, "clientType": 1,
                "version": "25042201", "queryFrom": 0, "isneedQc": True, "isPrefetch": True,
                "extraInfo": {"multi_terminal_pc": "1", "isNewMarkLabel": "1"}}
        data = self.http.json(self.SEARCH, body=compact(body),
                              headers={**self.HEADERS, "Content-Type": "application/json"})["data"]
        rows = {}
        for box in [data.get("normalList") or {}, *(data.get("areaBoxList") or [])]:
            for entry in box.get("itemList") or []:
                doc = entry.get("doc") or {}
                # dataType=1 是单条短视频，其 ID 不能用于专辑详情接口。
                if str(doc.get("dataType", 2)) != "2":
                    continue
                vid = text(doc.get("id"))
                info = entry.get("videoInfo") or {}
                sites = info.get("playSites")
                title = text(info.get("title"))
                if (not vid or not title or self.short_album(info)
                        or sites and not any(str(s.get("enName")).lower() == "qq" for s in sites)):
                    continue
                rows.setdefault(vid, Movie(vid, title, text(info.get("year")),
                                           cover(info.get("imgUrl") or ""), text(info.get("secondLine"))))
        return Page(list(rows.values()), len(rows) >= 30)

    def detail(self, vid):
        info = self.http.json("https://node.video.qq.com/x/api/float_vinfo2?cid=" + vid,
                              headers=self.HEADERS).get("c")
        if not info or not info.get("video_ids"):
            return Movie(vid, "")
        movie = Movie(vid, text(info["title"]), text(info.get("year")),
                      cover(info.get("pic") or ""), content=text(info.get("description")))
        ids = info["video_ids"]
        if not isinstance(ids, list):
            raise ValueError("无效专辑")
        clips = {str(v) for v in info.get("clips_ids") or []}
        for index, item in enumerate(ids, 1):
            if str(item) not in clips and re.fullmatch(r"[\w-]+", str(item), re.ASCII):
                # 专辑列表只有视频 ID。保留 ID，不能把第 N 个条目当成别站的第 N 集。
                label = "正片" if len(ids) == 1 else f"视频 {index} · {item}"
                movie.add("腾讯网页", label, vid, item)
        return movie

    def play(self, episode):
        cid, vid = episode.value
        return Play(f"https://v.qq.com/x/cover/{cid}/{vid}.html", self.HEADERS, web=True)


# v5.py
def varint(number):
    if not 0 <= number < 1 << 64:
        raise ValueError("整数超出范围")
    out = bytearray()
    while number >= 128:
        out.append((number & 127) | 128)
        number >>= 7
    return bytes(out) + bytes([number])


def message(*fields):
    data = bytearray()
    for number, value in enumerate(fields, 1):
        if isinstance(value, int):
            data.extend(varint(number << 3) + varint(value))
        else:
            raw = value.encode() if isinstance(value, str) else value
            data.extend(varint(number << 3 | 2) + varint(len(raw)) + raw)
    return bytes(data)


class Fields:
    """只解释 v5 使用的字段。保留重复字段并拒绝截断包。"""

    def __init__(self, raw):
        self.values = {}
        offset = 0

        def integer():
            nonlocal offset
            number = 0
            for shift in range(0, 70, 7):
                if offset >= len(raw):
                    break
                octet = raw[offset]
                offset += 1
                number |= (octet & 127) << shift
                if octet < 128 and number < 1 << 64:
                    return number
            raise ValueError("无效的变长整数")

        while offset < len(raw):
            tag, wire = divmod(integer(), 8)
            if not tag or wire not in (0, 1, 2, 5):
                raise ValueError("不支持的消息字段")
            if wire == 0:
                value = integer()
            else:
                size = integer() if wire == 2 else {1: 8, 5: 4}[wire]
                if offset + size > len(raw):
                    raise ValueError("消息被截断")
                value = raw[offset:offset + size]
                offset += size
            self.values.setdefault(tag, []).append(value)

    def get(self, tag):
        return self.values.get(tag, (b"",))[0]

    def string(self, tag):
        value = self.get(tag)
        return str(value) if isinstance(value, int) else value.decode("utf-8", "replace").strip()

    def children(self, tag):
        for value in self.values.get(tag, ()):
            if isinstance(value, bytes):
                yield Fields(value)


def raw_bytes(value):
    return value if isinstance(value, bytes) else value.encode()


def b64(data):
    return base64.b64encode(data).decode("ascii")


def legacy_field(value, key):
    # 现有 v5 接口约定的字段编码，传输协议由站点配置或域名公告指定。
    return b64(AES.new(raw_bytes(key), AES.MODE_ECB).encrypt(pad(value.encode(), 16)))


def seal(value, public):
    key = RSA.import_key(base64.b64decode(public)).public_key()
    return b64(PKCS1_v1_5.new(key).encrypt(value.encode()))


class V5Protocol(Provider):
    """只共享消息格式和业务接口。站点子类实现设备、请求头与会话。"""

    page_size = 21
    zone_fields = (2, 3, 4, 5)
    nonce_size = 8

    def __init__(self, options):
        super().__init__()
        self.cfg = options
        self.zone = ""
        self.ua = options.get("UA", "okhttp/3.12.1")
        self.categories = {}

    def _headers(self):
        raise NotImplementedError

    def _random(self, size):
        raise NotImplementedError

    def _prepare(self):
        """仅需账号的来源在首次请求时建立登录会话。"""

    def _zone_fields(self, nonce):
        return self._random(16), nonce, self._random(16)

    def _query_text(self, path, params):
        return "&".join(f"{k}={v}" for k, v in params.items() if v is not None and str(v))

    def _discover(self):
        default = self.cfg.get("host") or self.cfg.get("HOST")
        sites = self.cfg.get("site") or []
        discovery = [sites] if isinstance(sites, str) else list(sites)
        if default and default.endswith((".txt", ".json")):
            discovery.append(default)
            default = None
        for url in discovery:
            try:
                info = self.http.json(url)
                if info.get("domain") and info.get("enabled") not in (False, "0"):
                    yield api_base(info["domain"])
            except (OSError, ValueError, TypeError, AttributeError, HTTPException):
                continue
        if default:
            try:
                yield api_base(default)
            except (OSError, ValueError):
                return

    def _hosts(self):
        # 某些旧地址仍能建立会话但已无法搜索。重建时优先尝试公告里的其他域名。
        seen = set()
        for host in self._discover():
            if host not in seen and host != self.previous_host:
                yield host
            seen.add(host)
        if self.previous_host in seen:
            yield self.previous_host

    def _post(self, path, body):
        raw = self.http.post(self.host, path, body=body, headers=self._headers())
        result = Fields(raw)
        if result.get(1) != 200:
            raise ValueError("v5 接口不可用")
        # 空列表在 protobuf 中可以完全省略字段。不能把它误报为登录失效并重建会话。
        if 3 not in result.values and path not in ("/api/proto/v5/drama/category",
                                                   "/api/proto/v5/drama/search"):
            raise ValueError("v5 缺少必要数据")
        return Fields(result.get(3))

    def _connect(self):
        self._prepare()
        for host in self._hosts():
            self.host = host
            now, nonce = int(time.time() * 1000), self._random(16)
            request = message(now, seal(str(now) + nonce, self.public),
                              *self._zone_fields(nonce))
            try:
                zone = self._post("/api/v5/find/app/zone", request)
                value = "".join(zone.string(i) for i in self.zone_fields)
                RSA.import_key(base64.b64decode(value))
                self.zone = value
                return
            except (OSError, ValueError, TypeError, HTTPException):
                continue
        raise ValueError("没有可用的 v5 域名")

    def _query(self, path, params):
        if not self.zone:
            self._connect()
        query = self._query_text(path, params)
        now = int(time.time() * 1000)
        nonce = self._random(self.nonce_size)
        data = nonce + legacy_field(query + str(now), self.data_key)
        body = message(data[:20], data[20:], self._random(20), now, nonce)
        return self._post("/api/proto/v5/" + path, body)

    @staticmethod
    def _movie(row, detail=False):
        art = next(row.children(2), None)
        pic = (art.string(2) or art.string(1)) if art else ""
        fields = (4, 9, 18, 26, 6) if detail else (3, 5, 14, 13, 4)
        vid, title, year, note, desc = (text(row.string(i)) for i in fields)
        return Movie(vid, title, year, pic, note, desc, category=row.string(13 if detail else 12))

    def _page(self, result, page):
        movies = [self._movie(row) for row in result.children(1)]
        total = result.get(16)
        size = self.page_size
        return Page(movies, page * size < total if isinstance(total, int) else len(movies) >= size)

    def _search_params(self, key, page):
        return {"searchKeys": key, "page": page, "pagesize": self.page_size}

    def search(self, key, page):
        return self._page(self._query("drama/search", self._search_params(key, page)), page)

    def _category_id(self, name):
        if not self.categories:
            if not self.zone:
                self._connect()
            data = self.http.json(self.host + "/api/v3/drama/getCategory?orderBy=type_id",
                                  headers={"User-Agent": self.ua, "Accept": "application/json"})["data"]
            self.categories = category_map(json.loads(data) if isinstance(data, str) else data)
        return self.categories.get(name)

    def _category_params(self, tid, page, year):
        return {"pagesize": self.page_size, "typeId1": tid, "page": page,
                "vodOrderBy": "最新", "vodYear": year}

    def category(self, name, page, year):
        tid = self._category_id(name)
        if not tid:
            return Page([])
        params = self._category_params(tid, page, year)
        return self._page(self._query("drama/category", params), page)

    def detail(self, vid):
        row = self._query("drama/getDetail", {"id": vid})
        movie = self._movie(row, True)
        movie.vid = movie.vid or vid
        for item in row.children(29):
            name, source = item.string(10), item.string(9) or item.string(11)
            path = item.string(4)
            if path and not is_extra(item.string(3)):
                line = f"{name} ({source})" if name and source and name != source else name or source
                movie.add(line, item.string(2) or item.string(3), source, path)
        return movie

    def play(self, episode):
        source, path = episode.value
        headers = {"User-Agent": self.ua}
        if DIRECT.search(path):
            return Play(path, headers)
        data = self._query("videoUsableUrl", {"vodPlayFrom": source, "playUrl": path})
        headers.update({h.string(1): h.string(2) for h in data.children(6)})
        return Play(data.string(1), headers)


# providers/mobile.py
class Mobile(V5Protocol):
    def __init__(self, options):
        super().__init__(options)
        self.public = options["publicKey"]
        self.iv = options["dataIv"]
        self.data_key = options.get("dataKey") or options["mSafeCode"]
        self.version = (options.get("version") or options.get("vName") or "").replace(".", "") or "3019"

    def _random(self, size):
        # 原站把末尾的等号计算在固定长度内。
        pool = string.ascii_letters + string.digits
        return "".join(secrets.choice(pool) for _ in range(size - 1)) + "="

    def _headers(self):
        cfg = self.cfg
        uid = uuid.uuid4().hex.upper()
        params = dict(pkg=cfg["pkg"], appName=cfg["appName"], vName=cfg.get("version") or cfg["vName"],
                      udid=uid, uuid=uid, plat="android", v=1, young=0, lang="zh", country="CN",
                      net="1", chid="10000", cpu="arm64-v8a", tenantId="", vApp=self.version,
                      androidID=uid[:16].lower(), device=0, vOs=self.os_version, _vOsCode=self.os_code,
                      cpuId="MT6893Z%2FCZA", facturer="Xiaomi", resolution="1080x2272",
                      mac="02%3A00%3A00%3A00%3A00%3A00", abid="397", model="M2012K11AC",
                      dpi="440", brand="Xiaomi", density="2.75", carrier=quote("联通"))
        now, nonce = int(time.time() * 1000), self._random(16)
        stamp = str(now) + nonce
        parts = legacy_field(stamp, self.iv)
        params.update(timestamp=now, random_str=nonce, sig2=parts[:8], sig3=parts[8:],
                      sig=seal(stamp + self.version, self.zone or self.public))
        key = raw_bytes(cfg["common"])
        encrypted = AES.new(key, AES.MODE_CBC, iv=key).encrypt(pad(compact(params), 16))
        return {"User-Agent": self.ua, "Content-Type": "application/x-protobuf",
                "Accept": "application/x-protobuf",
                "publicParams": compact({"paramsData": encrypted.hex()}).decode("ascii")}


class Huayi(Mobile):
    os_version, os_code = "13", 33


class Hetun(Mobile):
    os_version, os_code = "11", 30


# providers/apps.py
def movie_of(data, base):
    pic = data.get("pic")
    return Movie(str(data["id"]), text(data["name"]), text(data.get("year")),
                 urljoin(base, pic) if pic else "",
                 " · ".join(text(data[k]) for k in ("badge", "remarks") if data.get(k)),
                 text(data.get("content") or data.get("content_html") or data.get("blurb")),
                 category=text(data.get("class") or data.get("type_name")))


class Banri(Provider):
    # 从站点的解析表核对主机及端口，保留实际协议。查询参数由站点下发，不落盘。
    PARSER_ENDPOINTS = {
        ("coffee-api.1ljx.com", None), ("jf.hxx2023.cc", None),
        ("json.cfysoft.cc", None), ("json.vidz.asia", None),
        ("202.189.10.30", 5678), ("175.24.181.180", 5000), ("43.248.3.46", 1212),
        ("110.42.37.69", 6688), ("110.42.49.74", 2222),
    }

    def __init__(self, options):
        super().__init__()
        self.cfg = options
        self.host = api_base(options["host"])
        self.uid = options.get("uuid") or str(uuid.uuid4())
        self.ua = options.get("ua") or "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
        self.token = options.get("token", "")
        self.players = None
        self.parsers = {}
        self.categories = {}

    def _send(self, path, payload, session=True):
        nonce = base64.b64encode(secrets.token_bytes(16)).decode()
        ts = str(int(time.time() * 1000))
        payload.update(timestamp=ts, nonce=nonce)
        if session:
            payload["token"] = self.token
        key = self.uid.replace("-", "").encode()
        if len(key) not in (16, 24, 32):
            key = key.ljust(32, b"0")[:32]
        aes = AES.new(key, AES.MODE_CBC)
        body = base64.b64encode(aes.iv + aes.encrypt(pad(compact(payload), 16)))
        app = self.cfg["appkey"]
        check = ":".join((body.decode(), ts, nonce, self.token, app))
        headers = {"User-Agent": self.ua, "Content-Type": "application/json", "Accept": "application/json",
                   "client_type": "android", "timestamp": ts, "uuid": self.uid, "nonce": nonce,
                   "appkey": app, "api_version": "v1", "version": self.cfg["version"],
                   "sign": hashlib.sha256(check.encode()).hexdigest()}
        raw = self.http.post(self.host, path, body=body, headers=headers)
        blob = base64.b64decode(raw)
        plain = AES.new(key, AES.MODE_CBC, blob[:16]).decrypt(blob[16:])
        try:
            decoder = zlib.decompressobj()
            content = decoder.decompress(plain, MAX_BYTES + 1)
            if not decoder.eof or len(content) > MAX_BYTES:
                raise ValueError("响应解压错误")
        except zlib.error:
            content = unpad(plain, 16)
        result = json.loads(content)
        if not isinstance(result, dict):
            raise ValueError("响应无效")
        return result

    def _update_parsers(self, data):
        rows = data.get("parser_api") or data.get("parserapi") or data.get("parses")
        if not isinstance(rows, list):
            return
        for row in rows:
            if not isinstance(row, dict) or row.get("id") is None:
                continue
            api = next((row.get(k) for k in ("api_url", "apiurl", "apiUrl", "url") if row.get(k)), "")
            if not isinstance(api, str):
                continue
            try:
                parts = urlsplit(api)
                default_port = 443 if parts.scheme == "https" else 80
                endpoint = (parts.hostname, None if parts.port == default_port else parts.port)
                if (parts.scheme in ("http", "https") and endpoint in self.PARSER_ENDPOINTS
                        and not parts.fragment and "{url}" not in parts.netloc
                        and parts.username is None and "\\" not in api):
                    self.parsers[str(row["id"])] = api
            except ValueError:
                continue

    def _init_session(self):
        cfg = self.cfg
        info = self._send("/app/systemInit", {"v": cfg["versionName"], "n": cfg["name"],
                          "s": cfg["buildSignature"], "pl": "1", "apiVersion": "v2", "token": ""}, False)
        players = info.get("player") or {}
        rows = info.get("categorys") or info.get("categories") or []
        self.categories = category_map(rows.get("data") if isinstance(rows, dict) else rows)
        self._update_parsers(info)
        if not self.token:
            paths = (cfg.get("LoginPath") or "/app/log", "/app/log", "/app/userInfo")
            for path in dict.fromkeys(paths):
                fields = {k: cfg[k] for k in ("appkey", "package", "buildNumber", "buildSignature")}
                fields.update(uuid=self.uid, appName=cfg["name"], version=cfg["versionName"])
                try:
                    session = self._send(path, fields, False)
                except (OSError, ValueError, HTTPException):
                    continue
                data = session.get("data") or {}
                if not isinstance(data, dict):
                    data = {}
                self.token = (data.get("token") or data.get("usertoken")
                              or (session.get("userInfo") or {}).get("user_token") or "")
                self.uid = data.get("uuid") or self.uid
                players = data.get("player") or players
                self._update_parsers(data)
                if self.token:
                    break
        self.players = players

    def _request(self, path, **params):
        if self.players is None:
            self._init_session()
        return self._send(path, params)["data"]

    def search(self, key, page):
        for order in ("vod_hits_month", "vodhitsmonth"):
            rows = self._request("/vod/search", kw=key, page=page, limit=21, orderBy=order, sort="desc")
            if isinstance(rows, list) and rows:
                break
        if not isinstance(rows, list):
            raise ValueError("半日闲未返回搜索列表")
        return Page([movie_of(row, self.host) for row in rows], len(rows) >= 21)

    def category(self, name, page, year):
        if self.players is None:
            self._init_session()
        if name not in self.categories:
            return Page([])
        params = dict(kw="", page=str(page), limit=21, pid=self.categories[name],
                      orderBy="time", isCategory=1)
        if year:
            params["year"] = year
        rows = self._request("/vod/search", **params)
        return Page([movie_of(row, self.host) for row in rows], len(rows) >= 21)

    def detail(self, vid):
        data = self._request("/vod/detail", id=vid, eps="1", v="2.0.0", pl=1)
        movie = movie_of(data, self.host)
        flags = (data.get("play_from") or data.get("playfrom") or "").split("$$$")
        blocks = (data.get("play_url") or data.get("playurl") or "").split("$$$")
        for flag, block in zip(flags, blocks):
            flag = flag.strip()
            info = self.players.get(flag) or {}
            line = info.get("name") or flag
            if self._needs_parser(info) and not self._apis(info):
                continue
            for part in block.split("#"):
                label, sep, url = part.partition("$")
                if sep and url:
                    movie.add(line, label, flag, url)
        return movie

    @staticmethod
    def _needs_parser(info):
        return str(info.get("type") or 0) != "0"

    def _apis(self, info):
        ids = str(info.get("parseUrl") or info.get("parseurl") or "").split(",")
        return [self.parsers[k.strip()] for k in ids if k.strip() in self.parsers]

    def play(self, episode):
        flag, value = episode.value
        # 缓存中的分集可能来自重建前的会话，解析表需要在当前会话中重新获取。
        if self.players is None:
            self._init_session()
        info = self.players.get(flag, {})
        headers = {"User-Agent": self.ua}
        if not self._needs_parser(info):
            return Play(value, headers)
        if SKIP.search(value) or not value:
            raise ValueError("不可用的播放项")
        # 新会话只传该线路返回的播放标识，不转发本站的登录头、Cookie 或本机参数。
        for api in self._apis(info):
            encoded = quote(value, safe="")
            target = api.replace("{url}", encoded) if "{url}" in api else api + encoded
            try:
                data = Http().json(target, headers=headers, redirects=False)
                for obj in (data, data.get("data"), data.get("result")):
                    if isinstance(obj, dict):
                        url = obj.get("url") or obj.get("playUrl") or obj.get("play_url")
                        if isinstance(url, str) and url.startswith(("http://", "https://")):
                            extra = data.get("header")
                            return Play(url, extra if isinstance(extra, dict) else headers)
            except (OSError, ValueError, HTTPException):
                continue
        raise LineUnavailable("本站指定的解析接口未返回媒体")


# providers/juzi.py
class Juzi(V5Protocol):
    page_size = 24
    zone_fields = (1, 2, 4, 5)
    nonce_size = 16

    def __init__(self, options):
        super().__init__(options)
        self.uid = options.get("udid") or secrets.token_hex(8).upper()
        self.token = options.get("token", "")
        self.public = options["PUB1_B64"]
        self.iv = options["SAFE"]
        self.version = options["VC"]
        app = "{}######{}~~~~~~{}>>>+++{}".format(
            options["CERT_MD5"], options["CERT_SHA1"], options["PKG"], self.version)
        encoded = b64(legacy_field(app, options["PW_SAFE"]).encode())
        self.data_key = (encoded[:16] + encoded[-16:]).upper()

    def _discover(self):
        # 账号和业务请求固定使用同一配置目标，不将登录头转到其他发现地址。
        yield api_base(self.cfg["HOST"])


    def _random(self, size):
        return secrets.token_hex(size // 2)

    def _zone_fields(self, nonce):
        return nonce, nonce, nonce

    def _headers(self):
        params = dict(plat="tv", vOs="16", _vOsCode="36", vApp=self.version, vName="3.0.2.6",
                      pkg=self.cfg["PKG"], appName=quote("橘汁"), udid=self.uid, uuid=self.uid,
                      chid="10000", androidID=self.uid, net="1", young=0, tenantId="*",
                      v=1, device=0, lang="zh", country="CN", cpu="arm64-v8a")
        headers = {"User-Agent": self.ua, "Content-Type": "application/x-protobuf",
                   "Accept": "application/x-protobuf", "Cache-Control": "no-cache"}
        if self.zone:
            now, nonce = int(time.time() * 1000), self._random(16)
            stamp = str(now) + nonce
            parts = legacy_field(stamp, self.iv)
            params.update(timestamp=now, random_str=nonce, sig2=parts[:8], sig3=parts[8:],
                          sig=seal(stamp + self.version, self.zone), cpuId="", facturer="OnePlus",
                          resolution="1080x2256", mac="02%3A00%3A00%3A00%3A00", abid="7470",
                          model="PJX110", dpi="480", brand="OnePlus", density="3.0", carrier=quote("联通"))
            if self.token:
                headers["token"] = self.token
        headers["publicParams"] = compact(params).decode("latin1")
        return headers

    def _search_params(self, key, page):
        return {"page": page, "pagesize": self.page_size, "searchKeys": key}

    def _category_id(self, name):
        # 电视端的分类清单偶尔为空，原版保留了独立于手机端的备用编号。
        try:
            tid = super()._category_id(name)
        except (OSError, ValueError, KeyError, HTTPException):
            tid = None
        if not self.categories:
            self.categories = {"电影": "21", "剧集": "22", "动漫": "25", "综艺": "26", "短剧": "27"}
        return tid or self.categories.get(name)

    def _category_params(self, tid, page, year):
        return {"page": page, "pagesize": self.page_size, "typeId1": tid, "vodYear": year}

    def _query_text(self, path, params):
        if path == "videoUsableUrl":
            return urlencode(params, quote_via=quote)
        return super()._query_text(path, params)


# profiles.py
def parse_profile(code, raw, ext=None):
    """调用方已校验来源摘要。只取协议所需的字面量，不执行原件。"""
    tree = ast.parse(raw.decode("utf-8-sig"))

    if code == "banri":
        config = dict(ext or {})
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "get" and len(node.args) == 2
                    and isinstance(node.args[0], ast.Constant) and node.args[0].value == "version"):
                config.setdefault("version", ast.literal_eval(node.args[1]))
                break
        return config

    # 单次遍历建立索引。只解析所需常量，保留原来的首次赋值优先规则。
    values = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target = node.targets[0]
            if isinstance(target, ast.Name):
                values.setdefault(target.id, node.value)
            elif isinstance(target, ast.Attribute):
                values.setdefault(target.attr, node.value)

    def literal(name):
        if name not in values:
            raise ValueError("缺少站点参数")
        return ast.literal_eval(values[name])

    if code == "juzi":
        keys = ("PUB1_B64", "SAFE", "PW_SAFE", "CERT_MD5", "CERT_SHA1", "PKG", "VC", "HOST", "UA")
        return {k: literal(k) for k in keys}
    config = literal("CONFIG")
    if code == "huayi":
        config.update(common=literal("PARAMS_AES_KEY"), host=literal("DEFAULT_HOST"))
    else:
        config.update(common=literal("common_key"))
    return config


# samples.py
def fingerprint(route):
    return hashlib.sha256(compact(route)).hexdigest()


def channel(route):
    return fingerprint((route[0], route[2]))


# spider.py
class BoxClient:
    shortcuts = ("两京十五日", "凡人修仙传", "欢迎来龙餐馆", "权利的游戏")
    sections = ("电影", "剧集", "动漫", "综艺", "短剧", "最近点播")
    max_response = 8 * 1024 * 1024

    def getName(self):
        return "4K 候选检测" if getattr(self, "review", False) else "4K 聚合"

    def getDependence(self):
        return []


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


# device.py.in
class DeviceSamples:
    """只读发布时通过的线路。运行中确认低清的验收片线路在当前会话立即停用。"""

    def __init__(self, approved):
        self.good = dict(approved)
        self.excluded = set(EXCLUDED)
        self.sources = {item[0] for item in self.good.values()}
        self.lock = threading.Lock()

    def eligible(self, route):
        row = self.good.get(channel(route))
        return bool(row and row[0] == route[0] and is_uhd(row[1]))

    def blocked(self, route):
        return channel(route) in self.excluded

    def score(self, route):
        row = self.good.get(channel(route))
        return row[1:] if row else None

    def record(self, route, result, *, title):
        if title == TARGET and result.get("status") == "low":
            with self.lock:
                key = channel(route)
                self.good.pop(key, None)
                self.excluded.add(key)
                self.sources = {item[0] for item in self.good.values()}


def profile_urls(url):
    """同一仓库和版本优先使用 CDN，所有下载地址仍核对同一摘要。"""
    proxy = re.fullmatch(r"https://gh-proxy\.org/(?:https://)?raw\.githubusercontent\.com/"
                         r"([\w.-]+/[\w.-]+)/([\w.-]+)/(.+)", url)
    cdn = re.fullmatch(r"https://cdn\.jsdelivr\.net/gh/([\w.-]+/[\w.-]+)@([\w.-]+)/(.+)", url)
    if proxy:
        yield f"https://cdn.jsdelivr.net/gh/{proxy[1]}@{proxy[2]}/{proxy[3]}"
    yield url
    if cdn:
        yield f"https://raw.githubusercontent.com/{cdn[1]}/{cdn[2]}/{cdn[3]}"


def device_options(code):
    url, expected, ext_hash = PROFILE_REFS[code]
    http = Http()
    error = ValueError("站点参数地址不可用")
    for candidate in profile_urls(url):
        try:
            raw = http.read(quote(candidate, safe=":/@%"))[1]
        except (OSError, HTTPException, ValueError) as exc:
            error = exc
            continue
        if hashlib.sha256(raw).hexdigest() == expected:
            break
        error = ValueError("站点参数版本已变化，需重新核验")
    else:
        raise error
    ext = {}
    if code == "banri":
        # 某些网络只能经 CDN 读取主订阅，两个入口使用相同的参数摘要校验。
        try:
            data = http.json("https://cdn.jsdelivr.net/gh/wangjiewangjie/TVBox@main/tvbox.json")
        except (OSError, HTTPException, ValueError):
            data = http.json(SUBSCRIPTION)
        ext = next((s.get("ext") for s in data["sites"] if s.get("api") == url), None)
        if not isinstance(ext, dict) or hashlib.sha256(compact(ext)).hexdigest() != ext_hash:
            raise ValueError("站点配置已变化")
        required = ("host", "appkey", "versionName", "name", "package", "buildNumber", "buildSignature")
        ext = {key: ext[key] for key in required}
    return parse_profile(code, raw, ext)


def device_source(code, *, load_options=device_options):
    if code == "bili":
        return Bili()
    if code == "qq":
        return Tencent()
    if not HAS_CRYPTO:
        raise ImportError("此来源需要客户端的 Crypto 模块")
    options = load_options(code)
    return {"huayi": Huayi, "hetun": Hetun, "juzi": Juzi, "banri": Banri}[code](options)


class Spider(BoxClient):
    review = False
    shared = False
    service = None

    def init(self, extend=""):
        self.destroy()
        config = json.loads(extend) if isinstance(extend, str) and extend.strip() else extend
        mode = config.get("mode", DEFAULT_MODE) if isinstance(config, dict) else DEFAULT_MODE
        manual = mode == "manual"
        samples = DeviceSamples(APPROVED)
        load_options = lru_cache(maxsize=len(PROFILE_REFS))(device_options)
        sources = {
            code: Source(name, partial(device_source, code, load_options=load_options),
                         browse=code in PROFILE_REFS, manual=manual)
            for code, name in SOURCE_NAMES.items()
            if (manual or code in samples.sources) and (code not in PROFILE_REFS or HAS_CRYPTO)
        }
        self.service = Aggregate(sources, samples=samples, manual=manual)

    def homeContent(self, filter=False):
        data = super().homeContent(filter)
        if self.service and self.service.manual:
            data["class"][1:1] = [{"type_id": "last", "type_name": "上次搜索"},
                                  {"type_id": "status", "type_name": "搜索状态"}]
        return data

    def categoryContent(self, tid, pg=1, filter=False, extend=None):
        if tid not in ("last", "status") or not self.service or not self.service.manual:
            return super().categoryContent(tid, pg, filter, extend)
        if str(pg) != "1":
            return {"list": [], "page": 1, "pagecount": 1}
        cards, states = self.service.search_snapshot()
        if tid == "last":
            return {**cards, "page": 1, "pagecount": 1}
        rows = []
        for code, name in SOURCE_NAMES.items():
            state = states.get(code, "尚未搜索") if code in self.service.sources else "缺少 Crypto 模块"
            rows.append({"vod_id": "status:" + code, "vod_name": name + " · " + state,
                         "vod_remarks": state, "vod_pic": "", "vod_content": state})
        return {"list": rows, "page": 1, "pagecount": 1}

    def detailContent(self, ids):
        if ids and str(ids[0]).startswith("status:"):
            return {"list": [s for s in self.categoryContent("status")["list"] if s["vod_id"] == ids[0]]}
        return super().detailContent(ids)

    def searchContent(self, key, quick=False, pg="1"):
        page = str(pg or 1)
        if not re.fullmatch(r"[0-9]{1,4}", page) or not 1 <= int(page) <= 1000:
            return {"list": []}
        return self._call("search", key=key, page=int(page), quick=quick)

    def _call(self, action, **fields):
        service = self.service
        if service is None:
            return self._empty(action, "请重新加载 4K 聚合")
        if not service.sources:
            message = "客户端缺少 Crypto 模块" if APPROVED else "《" + TARGET + "》暂无实测通过的 4K 线路"
            return self._empty(action, message)
        try:
            if action == "search":
                return service.search(fields["key"], fields["page"], quick=fields.get("quick", False))
            if action == "category":
                return service.category(fields["name"], fields["page"], fields.get("year", ""))
            if action == "detail":
                return service.detail(fields["token"])
            if action == "play":
                return service.play(fields["token"])
        except (KeyError, ValueError, IndexError, TypeError, RecursionError, RuntimeError):
            return self._empty(action, "条目不可用，请刷新")
        return self._empty(action, "不支持此操作")

    @staticmethod
    def _empty(action, message):
        result = {"url": "", "parse": 0} if action == "play" else {"list": []}
        result["msg"] = message
        return result

    def destroy(self):
        if self.service is not None:
            self.service.close()
            self.service = None
