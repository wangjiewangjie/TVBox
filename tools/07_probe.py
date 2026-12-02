# -*- coding: utf-8 -*-
"""Step 7: probe every unique endpoint concurrently."""
import os, sys, json, re, time, threading
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit, urlunsplit
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fetcher

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORK = os.path.join(ROOT, "work")
d = json.load(open(os.path.join(WORK, "candidates.json"), encoding="utf-8"))


def is_url(u):
    return isinstance(u, str) and re.match(r"^https?://", u.strip(), re.I)


def strip_md5(u):
    return re.sub(r";md5;.*$", "", u, flags=re.I).strip()


def base_endpoint(u):
    """for parse urls like http://x/api/?key=...&url= -> http://x/api/"""
    sp = urlsplit(u)
    return urlunsplit((sp.scheme, sp.netloc, sp.path or "/", "", ""))


targets = {}


def add(url, kind, ref):
    url = strip_md5(url)
    if not is_url(url):
        return
    t = targets.setdefault(url, {"url": url, "kinds": set(), "refs": []})
    t["kinds"].add(kind)
    if len(t["refs"]) < 5:
        t["refs"].append(ref)


for s in d["sites"]:
    ref = s["key"] or s["name"]
    api = str(s["api"])
    if is_url(api):
        add(api, "cms" if s["type"] in (0, 1) else "api", ref)
    elif s["api_abs"]:
        add(s["api_abs"], "js", ref)
    if s["ext_abs"]:
        add(s["ext_abs"], "ext", ref)
    if s["jar_abs"]:
        add(s["jar_abs"], "jar", ref)

for l in d["lives"]:
    add(l["url"], "live", l["name"])
for p in d["parses"]:
    if is_url(p["url"]):
        add(base_endpoint(p["url"]), "parse", p["name"])

print("unique probe targets:", len(targets))
kinds = {}
for t in targets.values():
    for k in t["kinds"]:
        kinds[k] = kinds.get(k, 0) + 1
print("by kind:", kinds)


def looks_json(text):
    t = text.lstrip("\ufeff \t\r\n")
    if not t or t[0] not in "{[":
        return False
    try:
        json.loads(t, strict=False)
        return True
    except Exception:
        return False


def probe(url, kind, timeout=15):
    attempts = 2
    last = None
    for _ in range(attempts):
        try:
            r = fetcher.fetch(url, timeout=timeout, use_proxy="never",
                              read_limit=262144 if kind in ("cms", "api", "live") else 65536)
            text = r.text()
            low = text[:800].lstrip().lower()
            size = len(r.body)
            res = {"status": r.status, "ctype": r.ctype[:40], "size": size,
                   "head": text[:120].replace("\n", " ")}
            if r.status >= 400:
                res.update(ok=False, note="http %d" % r.status)
                return res
            if kind == "parse":
                res.update(ok=True, note="reachable %d" % r.status)
                return res
            if "<html" in low or "<!doctype" in low:
                res.update(ok=False, note="html page")
                return res
            if kind == "cms":
                ok = looks_json(text) or "<rss" in low or "<?xml" in low
                if not ok and "?" not in url:
                    try:
                        r2 = fetcher.fetch(url + "?ac=list", timeout=timeout, use_proxy="never", read_limit=131072)
                        if r2.status == 200 and looks_json(r2.text()):
                            res.update(ok=True, note="json(ac=list)")
                            return res
                    except Exception:
                        pass
                res.update(ok=bool(ok), note="json" if looks_json(text) else ("xml" if ok else "no json"))
                return res
            if kind == "api":
                ok = size > 0 and not looks_json(text) or looks_json(text)
                res.update(ok=size > 0, note="json" if looks_json(text) else "content %d" % size)
                return res
            if kind == "live":
                body = text[:4000]
                ok = "#EXTM3U" in body.upper() or "#genre#" in body.lower() or body.count(",") > 2
                res.update(ok=bool(ok), note="playlist" if ok else "not playlist")
                return res
            if kind == "jar":
                cl = int(r.headers.get("content-length") or 0)
                ok = size > 2000 or cl > 2000
                res.update(ok=bool(ok), note="jar %d" % (cl or size))
                return res
            res.update(ok=size > 20, note="asset %d" % size)
            return res
        except Exception as e:
            last = e
            time.sleep(0.4)
    return {"ok": False, "note": "%s: %s" % (type(last).__name__, str(last)[:70])}


lock = threading.Lock()
done = [0]
results = {}


def work(item):
    url, info = item
    order = ["jar", "cms", "api", "live", "parse", "js", "ext"]
    kind = sorted(info["kinds"], key=lambda k: order.index(k) if k in order else 9)[0]
    try:
        r = probe(url, kind)
    except Exception as e:
        r = {"ok": False, "note": "worker: %s: %s" % (type(e).__name__, str(e)[:60])}
    with lock:
        results[url] = r
        done[0] += 1
        if done[0] % 100 == 0:
            print("  probed %d/%d" % (done[0], len(targets)), flush=True)


t0 = time.time()
with ThreadPoolExecutor(max_workers=40) as ex:
    list(ex.map(work, targets.items()))

ok = sum(1 for r in results.values() if r.get("ok"))
print("done in %.0fs: ok=%d fail=%d" % (time.time() - t0, ok, len(results) - ok))
json.dump(results, open(os.path.join(WORK, "probe_results.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=0)
