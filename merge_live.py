# -*- coding: utf-8 -*-
"""Merge IPTV sources: CCTV + 省级 + 市级, drop dead URLs."""
from __future__ import annotations

import re
import socket
import ssl
import unicodedata
import urllib.error
import urllib.request
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.parse import quote, urlsplit, urlunsplit

SRC_DIR = Path(r"C:\Users\W\AppData\Local\Temp\tvbox-sources")
OUT_FILE = Path(r"C:\Users\W\Desktop\TVBox\live.txt")
REPORT_FILE = Path(r"C:\Users\W\Desktop\TVBox\_probe_report.txt")

SOURCE_FILES = [
    "youhun.txt",
    "zbds.txt",
    "migu.txt",
    "guovin.txt",
    "guovin4.txt",
    "guovin6.txt",
    "myiptv4.txt",
    "myiptv6.txt",
]

GROUP_ORDER = ["南京频道", "江苏频道", "央视频道", "卫视频道", "地方频道"]

EMOJI_RE = re.compile(
    "["
    "\U0001F300-\U0001F9FF\U0001FA00-\U0001FAFF"
    "\U00002600-\U000027BF\U0001F000-\U0001F2FF"
    "\U0001F1E0-\U0001F1FF\U0000FE00-\U0000FE0F"
    "\U0000200D\U0000203C-\U00003299"
    "]+",
    flags=re.UNICODE,
)
JUNK_RE = re.compile(r"[★☆●○◆◇■□▲△▼▽▶▷◀◁❤♥♡✦✧✨🔥📺🎬⚽🏀🎯☘️📡🌊🏛💰🎵🪁🎮🕘️]+")

SKIP_NAME = re.compile(
    r"(凤凰|星空|港澳|澳门|香港|台湾|东森|人间|澳亚|莲花|珠江卫视|"
    r"CGTN|CETV|NewTV|IHOT|咪咕|虎牙|斗鱼|埋堆堆|百事通|"
    r"购物|电视指南|怀旧剧场|第一剧场|风云剧场|风云音乐|风云足球|"
    r"高尔夫|网球|兵器科技|世界地理|发现之旅|女性时尚|文化精品|"
    r"央视精品|老故事|中学生|春晚|点播|专享|代理|卡通|动漫|动画|"
    r"游戏|音乐频道|经典剧场|电影频道|电视剧)"
)

SKIP_GROUP = re.compile(
    r"(港澳|台|国际|电影|动画|体育频道|数字|付费|NewTV|IHOT|咪咕|"
    r"虎牙|斗鱼|埋堆堆|百事通|春晚|点播|专享|代理|备用|更新|游戏|音乐)"
)

CCTV_KEEP = [
    "CCTV1", "CCTV2", "CCTV3", "CCTV4", "CCTV5", "CCTV5+",
    "CCTV6", "CCTV7", "CCTV8", "CCTV9", "CCTV10", "CCTV11",
    "CCTV12", "CCTV13", "CCTV14", "CCTV15", "CCTV16", "CCTV17",
]

WEISHI_KEEP = [
    "湖南卫视", "浙江卫视", "江苏卫视", "东方卫视", "北京卫视",
    "安徽卫视", "山东卫视", "河南卫视", "深圳卫视", "广东卫视",
    "天津卫视", "湖北卫视", "四川卫视", "重庆卫视", "辽宁卫视",
    "江西卫视", "黑龙江卫视", "吉林卫视", "河北卫视", "贵州卫视",
    "云南卫视", "广西卫视", "东南卫视", "陕西卫视", "山西卫视",
    "甘肃卫视", "宁夏卫视", "青海卫视", "新疆卫视", "西藏卫视",
    "内蒙古卫视", "海南卫视", "兵团卫视", "厦门卫视", "延边卫视",
    "三沙卫视", "大湾区卫视", "山东教育卫视",
]

NANJING_ORDER = ["南京新闻综合", "南京教科", "南京十八", "南京少儿", "南京生活", "南京影视"]
JIANGSU_ORDER = [
    "江苏卫视", "江苏城市", "江苏综艺", "江苏影视", "江苏新闻",
    "江苏教育", "江苏公共", "江苏体育",
]

PROVINCE_PREFIXES = [
    "北京", "天津", "上海", "重庆", "河北", "山西", "辽宁", "吉林", "黑龙江",
    "江苏", "浙江", "安徽", "福建", "江西", "山东", "河南", "湖北", "湖南",
    "广东", "海南", "四川", "贵州", "云南", "陕西", "甘肃", "青海", "台湾",
    "内蒙古", "广西", "西藏", "宁夏", "新疆",
]

# Common city names (incl. Jiangsu priority cities first)
CITY_NAMES = [
    "南京", "苏州", "无锡", "常州", "南通", "扬州", "镇江", "泰州", "盐城",
    "淮安", "连云港", "徐州", "宿迁", "江宁", "六合", "浦口", "溧水", "高淳",
    "宜兴", "江阴", "张家港", "常熟", "太仓", "昆山", "吴江", "武进", "新沂",
    "东海", "杭州", "宁波", "温州", "嘉兴", "湖州", "绍兴", "金华", "台州",
    "广州", "深圳", "佛山", "东莞", "中山", "珠海", "惠州", "汕头", "江门",
    "茂名", "湛江", "揭阳", "潮州", "河源", "云浮", "汕尾",
    "成都", "绵阳", "德阳", "南充", "宜宾", "泸州", "乐山",
    "武汉", "宜昌", "襄阳", "荆州", "黄石", "十堰",
    "长沙", "株洲", "湘潭", "岳阳", "衡阳", "常德",
    "郑州", "洛阳", "开封", "新乡", "南阳", "安阳", "许昌",
    "济南", "青岛", "烟台", "潍坊", "临沂", "淄博", "济宁", "枣庄", "菏泽", "威海",
    "合肥", "芜湖", "蚌埠", "阜阳", "安庆", "马鞍山",
    "福州", "厦门", "泉州", "漳州", "莆田", "三明",
    "南昌", "赣州", "九江", "上饶", "景德镇",
    "石家庄", "唐山", "保定", "邯郸", "廊坊", "秦皇岛", "沧州",
    "太原", "大同", "临汾", "运城",
    "西安", "咸阳", "宝鸡", "渭南", "延安",
    "沈阳", "大连", "鞍山", "抚顺", "锦州",
    "长春", "吉林", "延边",
    "哈尔滨", "大庆", "齐齐哈尔", "牡丹江",
    "昆明", "大理", "曲靖", "丽江",
    "贵阳", "遵义", "六盘水",
    "南宁", "桂林", "柳州", "北海",
    "海口", "三亚",
    "兰州", "天水", "银川", "西宁", "乌鲁木齐", "拉萨", "呼和浩特", "包头",
    "青岛", "潍坊", "烟台", "青州", "城阳",
]

LOCAL_SUFFIX = re.compile(
    r"(新闻|综合|公共|都市|生活|影视|娱乐|科教|教科|教育|少儿|"
    r"经济|文体|法制|农村|三农|文旅|民生|信息|综艺|体育|戏曲|"
    r"移动|广播|台$|频道$|一套|二套|三套|四套|五套)"
)

MAX_URLS = {
    "南京频道": 20,
    "江苏频道": 20,
    "央视频道": 12,
    "卫视频道": 12,
    "地方频道": 8,
}

PROBE_WORKERS = 40
PROBE_TIMEOUT = 5
USER_AGENT = (
    "Mozilla/5.0 (Linux; Android 11; TVBox) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36"
)


def strip_emoji(s: str) -> str:
    s = EMOJI_RE.sub("", s)
    s = JUNK_RE.sub("", s)
    return "".join(
        ch for ch in s if unicodedata.category(ch) not in {"So", "Sk"} or ch in {"+", "-"}
    )


def clean_name(raw: str) -> str:
    s = strip_emoji(raw).strip()
    s = re.sub(r"[【\[][^】\]]*[】\]]", "", s)
    s = re.sub(r"[（(][^）)]*[）)]", "", s)
    s = s.replace("：", ":").replace("－", "-").replace("—", "-")
    s = re.sub(r"\s+", "", s)
    s = re.sub(r"(?i)(4K|8K|UHD|FHD|HD|超清|高清|标清|HDR)$", "", s)
    return s.strip(" -_|·.")


def is_valid_url(url: str) -> bool:
    url = url.strip()
    if not url or url.startswith("#"):
        return False
    if not re.match(r"^https?://", url, re.I):
        return False
    low = url.lower()
    if low.endswith(".mp4") and "live" not in low and "m3u8" not in low:
        return False
    return True


def normalize_cctv(name: str) -> str | None:
    n = clean_name(name)
    upper = n.upper()
    if re.search(r"CCTV\d{3,}", upper):
        return None
    if SKIP_NAME.search(n):
        return None
    if re.search(r"CCTV[-_]?5\s*\+|CCTV5\+|CCTV5＋|CCTV5PLUS", upper) or "体育赛事" in n:
        return "CCTV5+"
    m = re.search(r"CCTV[-_]?(\d{1,2})", upper)
    if m:
        canon = f"CCTV{int(m.group(1))}"
        return canon if canon in CCTV_KEEP else None
    return None


def normalize_weishi(name: str) -> str | None:
    n = clean_name(name)
    if SKIP_NAME.search(n):
        return None
    aliases = {
        "东方台": "东方卫视", "上海卫视": "东方卫视", "湖南台": "湖南卫视",
        "芒果台": "湖南卫视", "浙江台": "浙江卫视", "江苏台": "江苏卫视",
        "北京台": "北京卫视", "福建卫视": "东南卫视", "旅游卫视": "海南卫视",
        "龙江卫视": "黑龙江卫视", "内蒙卫视": "内蒙古卫视",
    }
    if n in aliases:
        return aliases[n]
    for w in sorted(WEISHI_KEEP, key=len, reverse=True):
        if n == w or n.startswith(w):
            return w
    return None


def normalize_nanjing(name: str) -> str | None:
    n = clean_name(name)
    aliases = {
        "南京综合": "南京新闻综合", "南京新闻": "南京新闻综合", "南京台": "南京新闻综合",
        "南京教育科技": "南京教科", "十八频道": "南京十八", "南京十八频道": "南京十八",
    }
    if n in aliases:
        return aliases[n]
    for c in sorted(NANJING_ORDER, key=len, reverse=True):
        if n == c or n.startswith(c):
            return c
    if n.startswith("南京") and LOCAL_SUFFIX.search(n):
        return n
    return None


def normalize_jiangsu_province(name: str) -> str | None:
    n = clean_name(name)
    if n.startswith("南京"):
        return None
    aliases = {"江苏体育休闲": "江苏体育", "江苏台": "江苏卫视"}
    if n in aliases:
        return aliases[n]
    for c in sorted(JIANGSU_ORDER, key=len, reverse=True):
        if n == c or n.startswith(c):
            return c
    # 省级频道：江苏* 且非地级市台
    if n.startswith("江苏") and not any(n.startswith(c) for c in CITY_NAMES if c != "江苏"):
        if LOCAL_SUFFIX.search(n) or n.endswith("卫视"):
            return n
    return None


def is_local_station(name: str) -> bool:
    """Provincial / city station (非卫视非CCTV)."""
    n = clean_name(name)
    if not n or SKIP_NAME.search(n):
        return False
    if n.upper().startswith("CCTV") or "卫视" in n:
        return False
    # reject bare city name / numeric junk / 影院点播感
    if re.search(r"\d+$", n) or "影院" in n or "剧场" in n:
        return False
    for city in sorted(CITY_NAMES, key=len, reverse=True):
        if n == city:
            return False
        if n.startswith(city) and LOCAL_SUFFIX.search(n):
            return True
    for prov in sorted(PROVINCE_PREFIXES, key=len, reverse=True):
        if n.startswith(prov) and LOCAL_SUFFIX.search(n):
            return True
    return False


def group_hint_ok(group: str) -> bool | None:
    """True=keep context, False=skip, None=unknown."""
    g = strip_emoji(group)
    if not g:
        return None
    if SKIP_GROUP.search(g):
        return False
    if any(x in g for x in ("央视", "卫视", "地方")):
        return True
    if g.endswith("频道") and any(p in g for p in PROVINCE_PREFIXES):
        return True
    return None


def classify(name: str, group: str = "") -> tuple[str, str] | None:
    hint = group_hint_ok(group)
    if hint is False:
        # still allow explicit CCTV/卫视/南京/江苏 by name
        pass

    nj = normalize_nanjing(name)
    if nj:
        return ("南京频道", nj)

    # 江苏卫视 / 省级江苏频道
    n = clean_name(name)
    if n == "江苏卫视" or n.startswith("江苏卫视"):
        return ("江苏频道", "江苏卫视")
    js = normalize_jiangsu_province(name)
    if js:
        return ("江苏频道", js)

    cctv = normalize_cctv(name)
    if cctv:
        return ("央视频道", cctv)

    ws = normalize_weishi(name)
    if ws:
        if ws == "江苏卫视":
            return ("江苏频道", ws)
        return ("卫视频道", ws)

    if hint is False:
        return None

    if is_local_station(name):
        # Jiangsu city stations stay in 地方频道 but Nanjing already handled
        return ("地方频道", clean_name(name))

    return None


def parse_all(text: str) -> list[tuple[str, str, str]]:
    """Return list of (name, url, group)."""
    items: list[tuple[str, str, str]] = []
    if "#EXTINF" in text or text.lstrip().startswith("#EXTM3U"):
        lines = text.splitlines()
        i = 0
        while i < len(lines):
            line = lines[i].strip()
            if line.startswith("#EXTINF:"):
            name = line.split(",")[-1].strip() if "," in line else ""
            m = re.search(r'tvg-name="([^"]+)"', line)
            if m:
                name = m.group(1).strip()
            # prefer tvg-id when display name is a 4K/quality alias
            tid = re.search(r'tvg-id="([^"]+)"', line)
            if tid and re.search(r"(?i)4k|8k|高清|超清", name):
                name = tid.group(1).strip() or name
            g = ""
            gm = re.search(r'group-title="([^"]+)"', line)
            if gm:
                g = gm.group(1).strip()
                j = i + 1
                while j < len(lines):
                    nxt = lines[j].strip()
                    if not nxt or nxt.startswith("#"):
                        j += 1
                        continue
                    if is_valid_url(nxt):
                        items.append((name, nxt, g))
                    break
                i = j
            i += 1
        return items

    group = ""
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        if "#genre#" in line:
            group = line.split(",")[0].strip()
            continue
        if line.startswith("#") or "," not in line:
            continue
        name, url = line.split(",", 1)
        name, url = name.strip(), url.strip()
        if name and is_valid_url(url):
            items.append((name, url, group))
    return items


def encode_url(url: str) -> str:
    """Percent-encode non-ASCII so urllib can open the request."""
    parts = urlsplit(url)
    # netloc may contain non-ascii host — leave as-is if already idna-friendly
    try:
        host = parts.hostname.encode("idna").decode("ascii") if parts.hostname else ""
    except Exception:
        host = parts.hostname or ""
    netloc = host
    if parts.port:
        netloc = f"{netloc}:{parts.port}"
    if parts.username:
        auth = parts.username
        if parts.password:
            auth += f":{parts.password}"
        netloc = f"{auth}@{netloc}"
    path = quote(parts.path, safe="/%:@!$&'()*+,;=-._~")
    query = quote(parts.query, safe="=&%:@+/!$&'()*+,;=-._~")
    frag = quote(parts.fragment, safe="=&%:@+/!$&'()*+,;=-._~")
    return urlunsplit((parts.scheme, netloc, path, query, frag))


def probe_url(url: str) -> tuple[str, bool, str]:
    """Return (url, ok, reason). Original url is returned for map keys."""
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    try:
        req_url = encode_url(url)
    except Exception:
        return url, False, "encode_error"
    req = urllib.request.Request(
        req_url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "*/*",
            "Connection": "close",
        },
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=PROBE_TIMEOUT, context=ctx) as resp:
            code = getattr(resp, "status", None) or resp.getcode()
            if code and int(code) >= 400:
                return url, False, f"http_{code}"
            chunk = resp.read(1024)
            if not chunk:
                # empty body can still be a valid long-poll stream start
                return url, True, "empty_ok"
            low = chunk[:80].lower()
            if b"<html" in low or b"<!doctype" in low:
                return url, False, "html"
            return url, True, "ok"
    except urllib.error.HTTPError as e:
        # hard dead
        if e.code in (404, 410, 451, 502, 503, 520, 521, 522, 523, 524):
            return url, False, f"http_{e.code}"
        # 401/403 often still play in TVBox players
        if e.code in (401, 403, 405, 406):
            return url, True, f"soft_{e.code}"
        if 200 <= e.code < 400:
            return url, True, f"http_{e.code}"
        return url, False, f"http_{e.code}"
    except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError, OSError) as e:
        return url, False, type(e).__name__
    except Exception as e:  # noqa: BLE001
        return url, False, type(e).__name__


def order_key(group: str, name: str) -> tuple:
    tables = {
        "南京频道": NANJING_ORDER,
        "江苏频道": JIANGSU_ORDER,
        "央视频道": CCTV_KEEP,
        "卫视频道": [w for w in WEISHI_KEEP if w != "江苏卫视"],
    }
    order = tables.get(group, [])
    if name in order:
        return (0, order.index(name))
    # Jiangsu cities first within 地方频道
    for i, city in enumerate(CITY_NAMES):
        if name.startswith(city):
            return (1, i, name)
    return (2, name)


def main() -> None:
    groups: dict[str, OrderedDict[str, OrderedDict[str, None]]] = {
        g: OrderedDict() for g in GROUP_ORDER
    }
    stats = {"parsed": 0, "classified": 0}

    for fname in SOURCE_FILES:
        path = SRC_DIR / fname
        if not path.exists():
            print("skip", fname)
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        for name, url, gtitle in parse_all(text):
            stats["parsed"] += 1
            hit = classify(name, gtitle)
            if not hit:
                continue
            group, canon = hit
            bucket = groups[group]
            if canon not in bucket:
                bucket[canon] = OrderedDict()
            urls = bucket[canon]
            if url in urls:
                continue
            if len(urls) >= MAX_URLS.get(group, 8):
                continue
            urls[url] = None
            stats["classified"] += 1

    # unique URLs to probe
    url_set: list[str] = []
    seen = set()
    for g in GROUP_ORDER:
        for ch, urls in groups[g].items():
            for u in urls:
                if u not in seen:
                    seen.add(u)
                    url_set.append(u)

    print(f"parsed={stats['parsed']} kept_before_probe={stats['classified']} unique_urls={len(url_set)}")
    print(f"probing with {PROBE_WORKERS} workers, timeout={PROBE_TIMEOUT}s ...")

    alive: set[str] = set()
    dead_reasons: dict[str, int] = {}
    done = 0
    with ThreadPoolExecutor(max_workers=PROBE_WORKERS) as ex:
        futs = {ex.submit(probe_url, u): u for u in url_set}
        for fut in as_completed(futs):
            url, ok, reason = fut.result()
            done += 1
            if done % 50 == 0 or done == len(url_set):
                print(f"  probe {done}/{len(url_set)} alive={len(alive)}")
            if ok:
                alive.add(url)
            else:
                dead_reasons[reason] = dead_reasons.get(reason, 0) + 1

    # rebuild output with only alive urls; drop empty channels
    lines: list[str] = []
    summary: list[str] = []
    kept_urls = 0
    for group in GROUP_ORDER:
        channels = groups[group]
        kept_names: list[str] = []
        for name in sorted(channels.keys(), key=lambda n: order_key(group, n)):
            good = [u for u in channels[name] if u in alive]
            if not good:
                continue
            kept_names.append(name)
            if not any(l.startswith(f"{group},#genre#") for l in lines[-3:] if lines):
                # genre header once
                pass
        if not kept_names:
            continue
        lines.append(f"{group},#genre#")
        for name in kept_names:
            good = [u for u in channels[name] if u in alive]
            for u in good:
                lines.append(f"{name},{u}")
                kept_urls += 1
        lines.append("")
        summary.append(f"{group}({len(kept_names)}): " + ", ".join(kept_names))

    OUT_FILE.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
    report = [
        f"unique={len(url_set)} alive={len(alive)} dead={len(url_set)-len(alive)} kept_lines={kept_urls}",
        "dead_reasons:",
        *[f"  {k}: {v}" for k, v in sorted(dead_reasons.items(), key=lambda x: -x[1])],
        "",
        *summary,
    ]
    REPORT_FILE.write_text("\n".join(report), encoding="utf-8")
    print("\n".join(report[:8]))
    for s in summary:
        print(s)
    print("->", OUT_FILE)


if __name__ == "__main__":
    # avoid slow DNS hangs a bit
    socket.setdefaulttimeout(PROBE_TIMEOUT)
    main()
