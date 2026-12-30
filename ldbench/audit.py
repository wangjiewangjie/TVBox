"""只读取配置指定的插件和规则文件，不在电脑上运行下载的代码。"""

from __future__ import annotations

import hashlib
import ipaddress
import re
import socket
import ssl
import time
from collections import Counter
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from http.client import HTTPException
from io import BytesIO
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zipfile import BadZipFile, ZipFile

from .flow import Interrupted

MAX_BYTES = 16 * 1024 * 1024
FILE_TIMEOUT = 24
FILE_EXT = re.compile(r"\.(js|py|json)$", re.IGNORECASE)
MD5_SEPARATOR = re.compile(r";md5;", re.IGNORECASE)
LEGACY_HTTP_REASON = "明文传输且未提供可执行文件摘要"
HTTP_UNVERIFIED = "HTTP 明文传输，可读，未提供可执行文件摘要"


def public_url(url):
    parts = urlsplit(url)
    if (
        parts.scheme not in ("https", "http")
        or not parts.hostname
        or parts.username is not None
        or parts.password is not None
        or parts.port == 0
        or "\\" in url
        or any(ord(c) < 32 for c in url)
    ):
        raise ValueError("地址不合法")
    host = parts.hostname.encode("idna").decode("ascii")
    port = parts.port or (443 if parts.scheme == "https" else 80)
    addresses = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    if not addresses or any(
        not ipaddress.ip_address(a[4][0]).is_global for a in addresses
    ):
        raise ValueError("非公网地址")
    return urlunsplit(
        (
            parts.scheme,
            parts.netloc.encode("idna").decode("ascii"),
            quote(parts.path, safe="/%:@!$&'()*+,;=-._~"),
            quote(parts.query, safe="/%:@!$&'()*+,;=?-._~"),
            "",
        )
    )


class PublicRedirect(HTTPRedirectHandler):
    max_redirections = 4

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if req.type == "https" and not newurl.startswith("https://"):
            raise ValueError("拒绝降级重定向")
        return super().redirect_request(req, fp, code, msg, headers, public_url(newurl))


def inspect_file(kind, data, checksum=""):
    if not data or len(data) > MAX_BYTES:
        return "dependency", "响应为空或超过大小限制"
    if checksum:
        if not re.fullmatch("[0-9a-fA-F]{32}", checksum):
            return "integrity", "校验字段格式错误"
        if hashlib.md5(data, usedforsecurity=False).hexdigest() != checksum.lower():
            return "integrity", "插件校验不符"
    if kind == "jar":
        try:
            with ZipFile(BytesIO(data)) as archive:
                if not any(n.endswith((".dex", ".class")) for n in archive.namelist()):
                    return "dependency", "缺少插件代码"
        except (BadZipFile, ValueError, OSError, NotImplementedError):
            return "dependency", "未识别插件包"
    else:
        prefix = data[:1024].lstrip(b"\xef\xbb\xbf \t\r\n").lower()
        if prefix.startswith((b"<!doctype html", b"<html", b"<head", b"<body")):
            return "dependency", "返回网页"
        if not prefix or prefix.startswith((b"404: not found", b"bad gateway")):
            return "dependency", "文件内容异常"
    return "ok", "摘要一致" if checksum else "可读，未提供摘要"


def fetch(item):
    kind, value = item
    parts = MD5_SEPARATOR.split(value)
    url = parts[0]
    if len(parts) > 2 or (len(parts) == 2 and not parts[1]):
        return "integrity", "校验字段格式错误"
    digest = parts[1] if len(parts) == 2 else ""
    deadline = time.monotonic() + FILE_TIMEOUT
    for attempt in range(2):
        try:
            req = Request(public_url(url), headers={"Accept-Encoding": "identity"})
            # 公网请求沿用系统代理，只有 ADB 和 TVBox 回环访问强制直连。
            with build_opener(PublicRedirect()).open(req, timeout=5) as response:
                data = bytearray()
                while len(data) <= MAX_BYTES:
                    if time.monotonic() >= deadline:
                        return "dependency", "单文件超时"
                    chunk = response.read1(min(65536, MAX_BYTES + 1 - len(data)))
                    if not chunk:
                        break
                    data.extend(chunk)
            status, note = inspect_file(kind, data, digest)
            if (
                status == "ok"
                and kind in ("jar", "js", "py")
                and not digest
                and urlsplit(url).scheme == "http"
            ):
                return "ok", HTTP_UNVERIFIED
            return status, note
        except HTTPError as exc:
            exc.close()
            detail = f"HTTP {exc.code}"
            if exc.code < 500 and exc.code not in (408, 429):
                break
        except (URLError, OSError, HTTPException) as exc:
            cause = getattr(exc, "reason", exc)
            detail = type(cause).__name__
            if isinstance(cause, ssl.SSLCertVerificationError):
                break
        except (ValueError, UnicodeError):
            return "dependency", "地址或重定向未通过检查"
        if time.monotonic() >= deadline:
            return "dependency", "单文件超时"
        if not attempt:
            time.sleep(0.8)
    return "dependency", detail


def dependencies(site, cfg):
    api = site["api"]
    if site.get("jar"):
        yield "jar", site["jar"]
    elif site.get("type") == 3 and api.startswith("csp_") and cfg.get("spider"):
        yield "jar", cfg["spider"]
    for url in (api, site.get("ext")):
        if isinstance(url, str) and url.startswith(("http://", "https://")):
            ext = FILE_EXT.search(urlsplit(MD5_SEPARATOR.split(url, 1)[0]).path)
            if ext:
                yield ext[1].lower(), url


def python_site(site):
    return urlsplit(MD5_SEPARATOR.split(site["api"], 1)[0]).path.lower().endswith(".py")


def audit(sites, cfg, report, stopped, db=None, *, python_client=False, refresh=False):
    files = {s["key"]: list(dependencies(s, cfg)) for s in sites}
    items = list(dict.fromkeys(f for targets in files.values() for f in targets))
    report(f"检查依赖 · {len(sites)} 站 · {len(items)} 个不同文件")
    # 缓存中只存文件标识的哈希与核查结论，不落盘原始地址或远程代码。
    ids = {k: hashlib.sha256(repr(k).encode()).hexdigest() for k in items}
    saved = {}
    if db is not None and not refresh:
        saved = {r[0]: (r[1], r[2]) for r in db.execute("SELECT * FROM files")}
    checks = {
        k: saved[v] for k, v in ids.items()
        if v in saved and saved[v] != ("dependency", LEGACY_HTTP_REASON)
    }
    pending = iter(k for k in items if k not in checks)
    if checks:
        report(f"依赖断点 {len(checks)}/{len(items)}")
    with ThreadPoolExecutor(max_workers=5) as pool:
        active = {}
        while len(checks) < len(items):
            while len(active) < 5 and not stopped():
                item = next(pending, None)
                if item is None:
                    break
                active[pool.submit(fetch, item)] = (item, time.monotonic())
            if not active:
                raise Interrupted()
            ready, _ = wait(active, timeout=1, return_when=FIRST_COMPLETED)
            for future, (item, start) in list(active.items()):
                if future in ready:
                    result = future.result()
                elif time.monotonic() - start >= FILE_TIMEOUT:
                    future.cancel()
                    result = ("dependency", "单文件超时")
                else:
                    continue
                del active[future]
                checks[item] = result
                if db is not None:
                    with db:
                        db.execute(
                            "INSERT OR REPLACE INTO files VALUES(?,?,?)",
                            (ids[item], *result),
                        )
                if len(checks) % 20 == 0 or len(checks) == len(items):
                    report(f"依赖检查 {len(checks)}/{len(items)}")
    unverified = sum(note == HTTP_UNVERIFIED for _, note in checks.values())
    if unverified:
        report(f"HTTP 明文传输且无摘要的可执行文件 {unverified} 个，仅核查可读性和格式")
    results = {}
    for site in sites:
        statuses = []
        notes = []
        for item in files[site["key"]]:
            status, text = checks[item]
            statuses.append(status)
            notes.append(item[0].upper() + " " + text)
        status = "ok"
        if "integrity" in statuses:
            status = "integrity"
        elif python_site(site) and not python_client:
            status = "unsupported"
            notes.append("未检测到 Python 运行组件")
        elif "dependency" in statuses:
            status = "dependency"
        results[site["key"]] = (status, " · ".join(notes) or "无独立插件或规则文件")
    report("依赖结论 " + str(dict(Counter(s for s, _ in results.values()))))
    return results
