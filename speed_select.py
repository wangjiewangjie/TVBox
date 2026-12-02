# -*- coding: utf-8 -*-
"""For channels with >3 URLs, keep the 3 fastest & most stable."""
from __future__ import annotations

import ssl
import time
import urllib.error
import urllib.request
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.parse import quote, urlsplit, urlunsplit

LIVE = Path(r"C:\Users\W\Desktop\TVBox\live.txt")
KEEP_N = 3
ROUNDS = 2
TIMEOUT = 4.0
WORKERS = 40
USER_AGENT = (
    "Mozilla/5.0 (Linux; Android 11; TVBox) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36"
)


def encode_url(url: str) -> str:
    parts = urlsplit(url)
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


def probe_once(url: str) -> tuple[bool, float]:
    """Return (ok, latency_ms)."""
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    try:
        req_url = encode_url(url)
    except Exception:
        return False, TIMEOUT * 1000
    req = urllib.request.Request(
        req_url,
        headers={"User-Agent": USER_AGENT, "Accept": "*/*", "Connection": "close"},
        method="GET",
    )
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT, context=ctx) as resp:
            code = getattr(resp, "status", None) or resp.getcode()
            chunk = resp.read(2048)
            ms = (time.perf_counter() - t0) * 1000
            if code and int(code) >= 400 and int(code) not in (401, 403, 405):
                return False, ms
            if chunk and (b"<html" in chunk[:80].lower() or b"<!doctype" in chunk[:80].lower()):
                return False, ms
            return True, ms
    except urllib.error.HTTPError as e:
        ms = (time.perf_counter() - t0) * 1000
        if e.code in (401, 403, 405, 406):
            return True, ms  # often playable
        return False, ms
    except Exception:
        ms = (time.perf_counter() - t0) * 1000
        return False, min(ms, TIMEOUT * 1000)


def score_url(url: str) -> tuple[str, float, int, float]:
    """Return (url, score, success_count, avg_ms). Lower score is better."""
    ok_ms: list[float] = []
    fails = 0
    for _ in range(ROUNDS):
        ok, ms = probe_once(url)
        if ok:
            ok_ms.append(ms)
        else:
            fails += 1
        time.sleep(0.05)
    success = len(ok_ms)
    if success == 0:
        return url, 1e9, 0, TIMEOUT * 1000
    avg = sum(ok_ms) / success
    # Penalize failures heavily; reward consistency (low variance)
    var = 0.0
    if success > 1:
        var = sum((x - avg) ** 2 for x in ok_ms) / success
    score = avg + fails * 2500 + (var ** 0.5) * 0.3
    return url, score, success, avg


def parse_live(text: str):
    group = None
    channels: dict[tuple[str, str], list[str]] = defaultdict(list)
    structure: list[tuple[str, object]] = []  # ('genre', name) | ('ch', (g,n)) | ('blank',)
    seen_ch: set[tuple[str, str]] = set()

    for line in text.splitlines():
        if "#genre#" in line:
            group = line.split(",")[0]
            structure.append(("genre", group))
            continue
        if not line.strip():
            structure.append(("blank", None))
            continue
        if "," not in line or group is None:
            continue
        name, url = line.split(",", 1)
        key = (group, name)
        if key not in seen_ch:
            structure.append(("ch", key))
            seen_ch.add(key)
        channels[key].append(url)
    return structure, channels


def main() -> None:
    text = LIVE.read_text(encoding="utf-8")
    structure, channels = parse_live(text)

    multi = {k: urls for k, urls in channels.items() if len(urls) > KEEP_N}
    test_urls = sorted({u for urls in multi.values() for u in urls})
    print(f"channels_total={len(channels)} multi={len(multi)} urls_to_test={len(test_urls)}")

    results: dict[str, tuple[float, int, float]] = {}
    done = 0
    with ThreadPoolExecutor(max_workers=WORKERS) as ex:
        futs = {ex.submit(score_url, u): u for u in test_urls}
        for fut in as_completed(futs):
            url, score, success, avg = fut.result()
            results[url] = (score, success, avg)
            done += 1
            if done % 40 == 0 or done == len(test_urls):
                print(f"  scored {done}/{len(test_urls)}")

    selected: dict[tuple[str, str], list[str]] = {}
    report_lines: list[str] = []
    for key, urls in channels.items():
        if len(urls) <= KEEP_N:
            selected[key] = urls
            continue
        ranked = sorted(
            urls,
            key=lambda u: (
                0 if results.get(u, (1e9, 0, 0))[1] > 0 else 1,
                results.get(u, (1e9, 0, TIMEOUT * 1000))[0],
            ),
        )
        keep = ranked[:KEEP_N]
        selected[key] = keep
        g, n = key
        detail = ", ".join(
            f"{results[u][2]:.0f}ms/{results[u][1]}ok" if u in results else "?" for u in keep
        )
        report_lines.append(f"{g}/{n}: {len(urls)} -> {len(keep)} [{detail}]")

    lines: list[str] = []
    for kind, val in structure:
        if kind == "genre":
            lines.append(f"{val},#genre#")
        elif kind == "blank":
            if lines and lines[-1] != "":
                lines.append("")
        elif kind == "ch":
            key = val  # type: ignore[assignment]
            for url in selected[key]:
                lines.append(f"{key[1]},{url}")

    # tidy trailing blanks
    while lines and not lines[-1].strip():
        lines.pop()
    LIVE.write_text("\n".join(lines) + "\n", encoding="utf-8")

    report = Path(r"C:\Users\W\Desktop\TVBox\_speed_report.txt")
    report.write_text(
        f"multi_channels={len(multi)} tested_urls={len(test_urls)} keep={KEEP_N}\n\n"
        + "\n".join(report_lines),
        encoding="utf-8",
    )
    total = sum(len(v) for v in selected.values())
    print(f"done -> {LIVE} total_urls={total}")
    print(f"report -> {report}")


if __name__ == "__main__":
    main()
