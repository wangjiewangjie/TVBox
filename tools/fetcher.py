# -*- coding: utf-8 -*-
"""Robust HTTP(S) fetcher with optional CONNECT proxy, IDNA, gzip and charset sniffing."""
import socket, ssl, gzip, zlib, io, time, re, json
from urllib.parse import urlsplit, urlunsplit, quote

PROXY = ("127.0.0.1", 7890)
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0 Safari/537.36 TVBox/3.1.2")


def _idna(host):
    try:
        host.encode("ascii")
        return host
    except UnicodeEncodeError:
        return ".".join(p.encode("idna").decode("ascii") for p in host.split("."))


class Resp:
    def __init__(self, url, status, headers, body, elapsed):
        self.url, self.status, self.headers, self.body, self.elapsed = url, status, headers, body, elapsed

    @property
    def ctype(self):
        return (self.headers.get("content-type") or "").lower()

    def text(self, charset=None):
        raw = self.body
        enc = charset
        if not enc:
            m = re.search(r"charset=([\w\-]+)", self.ctype)
            if m:
                enc = m.group(1)
        for cand in ([enc] if enc else []) + ["utf-8", "gb18030"]:
            try:
                return raw.decode(cand)
            except Exception:
                continue
        return raw.decode("utf-8", "replace")


def _decompress(body, enc):
    enc = (enc or "").lower()
    try:
        if "gzip" in enc:
            return gzip.decompress(body)
        if "deflate" in enc:
            try:
                return zlib.decompress(body)
            except zlib.error:
                return zlib.decompress(body, -zlib.MAX_WBITS)
        if "br" in enc:
            try:
                import brotli
                return brotli.decompress(body)
            except Exception:
                return body
    except Exception:
        return body
    return body


def _read_socket(sock, deadline, limit=None):
    chunks = []
    total = 0
    while True:
        if time.time() > deadline:
            raise TimeoutError("read timeout")
        if limit and total >= limit:
            break
        try:
            d = sock.recv(65536)
        except (ssl.SSLError, socket.timeout) as e:
            if "timed out" in str(e).lower():
                raise TimeoutError("read timeout")
            raise
        if not d:
            break
        chunks.append(d)
        total += len(d)
    return b"".join(chunks)


def _parse_head(raw):
    head, _, rest = raw.partition(b"\r\n\r\n")
    lines = head.decode("iso-8859-1", "replace").split("\r\n")
    m = re.match(r"HTTP/[\d.]+ (\d{3})", lines[0]) if lines else None
    if not m:
        raise ValueError("bad status line: %r" % lines[:1])
    status = int(m.group(1))
    headers = {}
    for line in lines[1:]:
        if ":" in line:
            k, v = line.split(":", 1)
            headers[k.strip().lower()] = v.strip()
    return status, headers, rest


def fetch(url, timeout=20, use_proxy="auto", max_body=8_000_000, method="GET", follow=4, read_limit=None):
    """use_proxy: auto|always|never. auto = try direct, fall back to proxy."""
    t0 = time.time()
    modes = {"auto": [False, True], "always": [True], "never": [False]}[use_proxy]
    last = None
    for via in modes:
        try:
            return _fetch_once(url, timeout, via, max_body, method, follow, read_limit)
        except Exception as e:
            last = e
            continue
    raise last if last else RuntimeError("unreachable")


def _fetch_once(url, timeout, via_proxy, max_body, method, follow, read_limit=None):
    t0 = time.time()
    for _ in range(follow + 1):
        sp = urlsplit(url)
        scheme = sp.scheme.lower()
        if scheme not in ("http", "https"):
            raise ValueError("unsupported scheme %s" % scheme)
        host = _idna(sp.hostname or "")
        port = sp.port or (443 if scheme == "https" else 80)
        path = (sp.path or "/") + (("?" + sp.query) if sp.query else "")
        path = quote(path, safe="/?&=%:+,;@$!*'()[]~")
        deadline = time.time() + timeout

        sock = socket.create_connection((host, port), timeout=timeout)
        sock.settimeout(timeout)
        if via_proxy:
            req = "CONNECT %s:%d HTTP/1.1\r\nHost: %s:%d\r\n\r\n" % (host, port, host, port)
            sock.sendall(req.encode())
            buf = b""
            while b"\r\n\r\n" not in buf:
                d = sock.recv(4096)
                if not d:
                    raise ConnectionError("proxy closed during CONNECT")
                buf += d
            st, _, _ = _parse_head(buf)
            if st != 200:
                raise ConnectionError("proxy CONNECT failed %d" % st)
        if scheme == "https":
            ctx = ssl.create_default_context()
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
            sock = ctx.wrap_socket(sock, server_hostname=host)

        hosthdr = host if port in (80, 443) and sp.port is None else "%s:%d" % (host, port)
        req = ("%s %s HTTP/1.1\r\nHost: %s\r\nUser-Agent: %s\r\nAccept: */*\r\n"
               "Accept-Encoding: gzip, deflate\r\nConnection: close\r\n\r\n"
               % (method, path, hosthdr, UA))
        sock.sendall(req.encode("utf-8", "replace"))

        raw = b""
        while b"\r\n\r\n" not in raw:
            d = sock.recv(65536)
            if not d:
                raise ConnectionError("closed before headers")
            raw += d
        status, headers, body = _parse_head(raw)
        if headers.get("transfer-encoding", "").lower() == "chunked":
            body = _dechunk(body, sock, deadline, read_limit)
        else:
            body += _read_socket(sock, deadline, read_limit)
        sock.close()
        body = _decompress(body, headers.get("content-encoding"))

        if status in (301, 302, 303, 307, 308) and headers.get("location"):
            loc = headers["location"]
            if loc.startswith("/"):
                loc = "%s://%s%s" % (scheme, sp.netloc, loc)
            elif not loc.startswith("http"):
                loc = "%s://%s/%s" % (scheme, sp.netloc, loc.lstrip("./"))
            url = loc
            continue
        return Resp(url, status, headers, body[:max_body], time.time() - t0)
    raise RuntimeError("too many redirects")


def _dechunk(body, sock, deadline, limit=None):
    out = b""
    while True:
        if limit and len(out) >= limit:
            return out
        while b"\r\n" not in body:
            body += sock.recv(65536)
        line, _, body = body.partition(b"\r\n")
        try:
            size = int(line.split(b";")[0].strip(), 16)
        except ValueError:
            raise ValueError("bad chunk size %r" % line[:20])
        if size == 0:
            return out
        while len(body) < size + 2:
            body += sock.recv(65536)
        out += body[:size]
        body = body[size + 2:]


if __name__ == "__main__":
    import sys
    for u in sys.argv[1:]:
        try:
            r = fetch(u, use_proxy="auto")
            print("%-70s %s %7d bytes %5.1fs %s" % (u[:70], r.status, len(r.body), r.elapsed, r.ctype[:40]))
        except Exception as e:
            print("%-70s ERR %s: %s" % (u[:70], type(e).__name__, e))
