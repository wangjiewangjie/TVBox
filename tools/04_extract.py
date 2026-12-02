# -*- coding: utf-8 -*-
"""Step 4: extract sites / lives / parses from every usable raw config."""
import os, sys, re, json, hashlib
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import jsonlite

BASE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(BASE)
RAW = os.path.join(ROOT, "raw")
WORK = os.path.join(ROOT, "work")
os.makedirs(WORK, exist_ok=True)

srcs = {s["id"]: s for s in json.load(open(os.path.join(BASE, "sources.json"), encoding="utf-8"))}

configs = {}
for s in srcs.values():
    p = os.path.join(RAW, s["id"] + ".json")
    if not os.path.exists(p):
        continue
    try:
        d, _ = jsonlite.parse(open(p, "rb").read())
    except Exception as e:
        print("skip %-14s %s" % (s["id"], str(e)[:60]))
        continue
    if not isinstance(d, dict):
        print("skip %-14s not a dict" % s["id"])
        continue
    configs[s["id"]] = d

print("usable configs:", len(configs), list(configs))


def norm_api(u):
    if not isinstance(u, str):
        return ""
    u = u.strip()
    u = re.sub(r"^(https?):/+", r"\1://", u)
    u = u.rstrip("/")
    return u.lower()


sites, lives, parses = [], [], []
for sid, d in configs.items():
    meta = srcs[sid]
    spider = d.get("spider") if isinstance(d.get("spider"), str) else ""
    for it in d.get("sites") or []:
        if not isinstance(it, dict) or not it.get("api"):
            continue
        sites.append({
            "src": sid, "src_name": meta["name"], "spider": spider,
            "key": it.get("key") or "", "name": it.get("name") or "",
            "type": it.get("type"), "api": it.get("api"), "searchable": it.get("searchable", 1),
            "quickSearch": it.get("quickSearch", 1), "filterable": it.get("filterable", 1),
            "ext": it.get("ext"), "jar": it.get("jar"), "playerType": it.get("playerType"),
            "raw": it,
        })
    for it in d.get("lives") or []:
        if isinstance(it, dict) and it.get("url"):
            lives.append({"src": sid, "src_name": meta["name"], "name": it.get("name") or "",
                          "type": it.get("type"), "url": it.get("url"), "raw": it})
    for it in d.get("parses") or []:
        if isinstance(it, dict) and it.get("url"):
            parses.append({"src": sid, "src_name": meta["name"], "name": it.get("name") or "",
                           "type": it.get("type"), "url": it.get("url"), "raw": it})

print("raw sites %d  lives %d  parses %d" % (len(sites), len(lives), len(parses)))

by_type = {}
for s in sites:
    by_type[s["type"]] = by_type.get(s["type"], 0) + 1
print("site types:", by_type)

http_api = sum(1 for s in sites if str(s["api"]).startswith("http"))
print("sites with http api: %d ; csp/local: %d" % (http_api, len(sites) - http_api))

json.dump({"sites": sites, "lives": lives, "parses": parses,
           "configs": {k: {kk: vv for kk, vv in v.items() if kk in ("spider", "flags", "rules", "doh")} for k, v in configs.items()}},
          open(os.path.join(WORK, "extracted.json"), "w", encoding="utf-8"), ensure_ascii=False)

for sid in configs:
    n = sum(1 for s in sites if s["src"] == sid)
    print("  %-14s sites=%-4d lives=%-3d parses=%-3d spider=%s" % (
        sid, n, sum(1 for l in lives if l["src"] == sid), sum(1 for p in parses if p["src"] == sid),
        (configs[sid].get("spider") or "")[:60]))
