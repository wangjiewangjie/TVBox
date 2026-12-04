# -*- coding: utf-8 -*-
"""Fetch py/js spider scripts, find content duplicates, build a lean sites list."""
from __future__ import annotations

import hashlib
import json
import os
import re
import ssl
import urllib.request
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import quote, urlsplit, urlunsplit

from pypinyin import Style, lazy_pinyin

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE = os.path.join(ROOT, "work", "spider_cache")
OUT_DEDUP = os.path.join(ROOT, "work", "spider_dedup.json")
MERGED = os.path.join(ROOT, "tvbox-merged.json")
BACKUP = os.path.join(ROOT, "backup", "watchable-sites.json")

os.makedirs(CACHE, exist_ok=True)
CTX = ssl.create_default_context()


def normalize_url(url: str) -> str:
    url = (url or "").strip()
    if "gh-proxy.org/raw.githubusercontent.com" in url and "gh-proxy.org/https://" not in url:
        url = url.replace(
            "gh-proxy.org/raw.githubusercontent.com",
            "gh-proxy.org/https://raw.githubusercontent.com",
        )
    return url


def encode_url(url: str) -> str:
    """Percent-encode non-ASCII path/query so urllib can request Chinese filenames."""
    url = normalize_url(url)
    sp = urlsplit(url)
    # For gh-proxy wrapping raw github, encode only the outer path carefully
    path = quote(sp.path, safe="/%:@&=+$,;~*")
    query = quote(sp.query, safe="=&%+")
    return urlunsplit((sp.scheme, sp.netloc, path, query, sp.fragment))


def fetch(url: str, timeout: int = 15):
    url = encode_url(url)
    if not url.startswith("http"):
        return None, "not-http"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=timeout, context=CTX) as r:
            return r.read(), None
    except Exception as e:
        return None, str(e)[:120]


def sort_key(name: str):
    name = name or ""
    parts = lazy_pinyin(name, style=Style.NORMAL, errors=lambda x: [c.lower() for c in x])
    return [p.lower() for p in parts] + [name]


def classify(site: dict):
    api = str(site.get("api") or "")
    ext = site.get("ext")
    ext_u = ext if isinstance(ext, str) else ""
    jar = str(site.get("jar") or "")

    if api.startswith("csp_"):
        return "csp", None, ("csp", api, ext_u, jar.split(";md5;")[0])
    if ".py" in api:
        return "py", api, None
    if ".js" in api or (ext_u.startswith("http") and (".js" in ext_u or ".json" in ext_u)):
        # JS engine is shared; uniqueness is usually the rule file in ext
        url = ext_u if ext_u.startswith("http") else api
        return "js", url, None
    if api.startswith("http"):
        return "cms", api, None
    return "other", None, ("other", api)


def main():
    cfg = json.load(open(MERGED, encoding="utf-8"))
    sites = cfg["sites"]

    targets = []
    for s in sites:
        kind, url, static_fp = classify(s)
        targets.append({"site": s, "kind": kind, "url": url, "static_fp": static_fp})

    urls = sorted({normalize_url(t["url"]) for t in targets if t["url"]})
    print("sites", len(sites), "urls", len(urls))

    fetched = {}

    def dig(url):
        data, err = fetch(url)
        if data is None:
            return url, None, err
        h = hashlib.sha256(data).hexdigest()
        safe = hashlib.md5(url.encode()).hexdigest()
        open(os.path.join(CACHE, safe + ".bin"), "wb").write(data)
        open(os.path.join(CACHE, safe + ".url"), "w", encoding="utf-8").write(url)
        # light content sniff
        text = ""
        try:
            text = data[:400].decode("utf-8", errors="ignore")
        except Exception:
            pass
        return url, {"sha256": h, "size": len(data), "snip": re.sub(r"\s+", " ", text)[:120]}, None

    with ThreadPoolExecutor(max_workers=10) as ex:
        futs = [ex.submit(dig, u) for u in urls]
        for i, f in enumerate(as_completed(futs), 1):
            url, meta, err = f.result()
            fetched[url] = {"meta": meta, "err": err}
            if meta:
                print(f"{i}/{len(urls)} OK {meta['size']:7d} {url[:100]}")
            else:
                print(f"{i}/{len(urls)} FAIL {url[:100]} :: {err}")

    groups = defaultdict(list)
    rows = []
    for t in targets:
        s = t["site"]
        kind = t["kind"]
        url = normalize_url(t["url"]) if t["url"] else None
        if t["static_fp"] is not None:
            fp = t["static_fp"]
            ok = True
            size = None
        else:
            info = fetched.get(url) or {}
            meta = info.get("meta")
            if meta:
                fp = (kind, meta["sha256"])
                ok = True
                size = meta["size"]
            else:
                fp = (kind, "FAIL", url)
                ok = False
                size = None
        item = {
            "name": s.get("name"),
            "key": s.get("key"),
            "kind": kind,
            "url": url,
            "api": s.get("api"),
            "ext": s.get("ext") if isinstance(s.get("ext"), str) else None,
            "fp": list(fp),
            "ok": ok,
            "size": size,
            "site": s,
        }
        rows.append(item)
        groups[fp].append(item)

    # Prefer keep order: ok fetch > shorter host path stability > name pinyin
    def keep_rank(item):
        host = urlsplit(item["url"] or "").netloc if item["url"] else ""
        prefer = 0
        if "jsdelivr" in host or "githubusercontent" in host or "gh-proxy" in host:
            prefer = 0
        elif host.endswith("360zy.com") or "api" in host:
            prefer = 1
        else:
            prefer = 2
        return (0 if item["ok"] else 1, prefer, sort_key(item["name"] or ""))

    kept = []
    dropped = []
    for fp, items in groups.items():
        items_sorted = sorted(items, key=keep_rank)
        keep = items_sorted[0]
        kept.append(keep)
        for d in items_sorted[1:]:
            dropped.append(
                {
                    "name": d["name"],
                    "key": d["key"],
                    "kind": d["kind"],
                    "reason": "duplicate_content",
                    "kept": keep["name"],
                    "kept_key": keep["key"],
                    "fp": list(fp)[:3],
                }
            )

    # Also collapse exact same display name if still both kept with different content?
    # User asked content duplicates; keep different implementations of same name unless identical.

    kept_sites = [x["site"] for x in kept]
    kept_sites.sort(key=lambda s: sort_key(s.get("name") or ""))

    report = {
        "total": len(sites),
        "kept": len(kept_sites),
        "dropped": len(dropped),
        "fail_fetch": sum(1 for r in rows if not r["ok"] and r["kind"] in ("py", "js", "cms")),
        "by_kind_before": {k: sum(1 for r in rows if r["kind"] == k) for k in ("py", "js", "csp", "cms", "other")},
        "by_kind_after": {
            k: sum(1 for s in kept_sites if classify(s)[0] == k) for k in ("py", "js", "csp", "cms", "other")
        },
        "duplicate_groups": [
            {
                "kind": list(fp)[0],
                "count": len(items),
                "sites": [f"{i['name']}/{i['key']}" for i in items],
                "sha_or_sig": list(fp)[1] if len(fp) > 1 else None,
            }
            for fp, items in groups.items()
            if len(items) > 1
        ],
        "dropped_detail": dropped,
        "rows": [
            {
                "name": r["name"],
                "key": r["key"],
                "kind": r["kind"],
                "url": r["url"],
                "ok": r["ok"],
                "size": r["size"],
                "fp0": r["fp"][0],
                "fp1": r["fp"][1] if len(r["fp"]) > 1 else None,
            }
            for r in rows
        ],
    }
    json.dump(report, open(OUT_DEDUP, "w", encoding="utf-8"), ensure_ascii=False, indent=2)

    cfg["sites"] = kept_sites
    json.dump(cfg, open(MERGED, "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    # sync backup to same allowlist
    if os.path.exists(BACKUP):
        b = json.load(open(BACKUP, encoding="utf-8"))
        b["sites"] = kept_sites
        b["removed_count"] = len(kept_sites)
        b["updated_note"] = "deduped spider scripts by content hash"
        json.dump(b, open(BACKUP, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        names = sorted({s.get("name") for s in kept_sites}, key=sort_key)
        open(os.path.join(ROOT, "backup", "watchable-names.txt"), "w", encoding="utf-8").write(
            "\n".join(names) + "\n"
        )

    print("\n=== summary ===")
    print("total", report["total"], "kept", report["kept"], "dropped", report["dropped"])
    print("fail_fetch", report["fail_fetch"])
    print("by_kind before", report["by_kind_before"])
    print("by_kind after", report["by_kind_after"])
    print("dup groups", len(report["duplicate_groups"]))
    for g in sorted(report["duplicate_groups"], key=lambda x: -x["count"]):
        print(f"  x{g['count']} {g['kind']}: {', '.join(g['sites'])}")


if __name__ == "__main__":
    main()
