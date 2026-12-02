# -*- coding: utf-8 -*-
"""Step 6: resolve relative URLs, dedupe sites/lives/parses."""
import os, sys, json, re
from urllib.parse import urljoin, urlsplit
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORK = os.path.join(ROOT, "work")
d = json.load(open(os.path.join(WORK, "extracted.json"), encoding="utf-8"))
rep = {r["id"]: r.get("final_url") for r in json.load(open(os.path.join(ROOT, "tools", "fetch_report.json"), encoding="utf-8"))}


def base_of(src):
    return rep.get(src) or ""


def is_url(u):
    return isinstance(u, str) and re.match(r"^https?://", u.strip(), re.I)


def clean_url(u):
    """strip ;md5;... suffix and whitespace for probing"""
    if not isinstance(u, str):
        return ""
    u = u.strip()
    return re.sub(r";md5;.*$", "", u, flags=re.I)


def abs_url(u, base):
    u = u.strip()
    if is_url(u):
        return u
    if base and (u.startswith("./") or u.startswith("/") or u.startswith("../")):
        return urljoin(base, u)
    return ""


def tail(u):
    if not isinstance(u, str):
        return ""
    u = u.strip().lower()
    if u.startswith("http"):
        return u.rstrip("/")
    if u.startswith("{"):
        return u[:80]
    return u.split("/")[-1]


def site_key(s):
    api = str(s["api"]).strip()
    if api.lower().startswith("http"):
        ak = api.rstrip("/").lower()
    elif api.startswith("csp_"):
        ak = api.lower()
    else:
        ak = tail(api)
    ext = s.get("ext")
    ek = tail(ext) if isinstance(ext, str) else ""
    return (s["type"], ak, ek)


def mirror_jar(u):
    """jsDelivr refuses .jar downloads (403) -> route GitHub-hosted jars via a proxy mirror."""
    if not u:
        return u
    m = re.match(r"https?://cdn\.jsdelivr\.net/gh/([^/]+)/([^@/]+)@([^/]+)/(.+)$", u, re.I)
    if m and re.search(r"\.(jar|zip)(;|$)", m.group(4), re.I):
        user, repo, branch, path = m.groups()
        return "https://gh-proxy.com/https://raw.githubusercontent.com/%s/%s/%s/%s" % (user, repo, branch, path)
    return u


seen = {}
for s in d["sites"]:
    b = base_of(s["src"])
    api_abs = abs_url(str(s["api"]), b) if not str(s["api"]).startswith("csp_") else ""
    ext_abs = abs_url(s["ext"], b) if isinstance(s["ext"], str) else ""
    jar_src = s.get("jar") or s["spider"] or ""
    jar_abs = mirror_jar(abs_url(jar_src, b))
    k = site_key(s)
    if k in seen:
        seen[k]["dupes"].append(s["src"])
        continue
    rec = {
        "src": s["src"], "srcs": [s["src"]], "key": s["key"], "name": s["name"], "type": s["type"],
        "api": s["api"], "api_abs": api_abs, "ext": s["ext"], "ext_abs": ext_abs,
        "jar": s.get("jar"), "jar_abs": jar_abs, "spider": s["spider"],
        "searchable": s["searchable"], "quickSearch": s["quickSearch"], "filterable": s["filterable"],
        "playerType": s.get("playerType"), "raw": s["raw"], "dupes": [],
    }
    seen[k] = rec
sites = list(seen.values())

# lives: dedupe by url
lives, lseen = [], {}
for l in d["lives"]:
    u = str(l["url"]).strip()
    k = u.rstrip("/").lower()
    if k in lseen:
        continue
    lseen[k] = 1
    raw = dict(l["raw"])
    if not is_url(u) and base_of(l["src"]):
        raw["url"] = urljoin(base_of(l["src"]), u)
    lives.append({"src": l["src"], "name": l["name"], "raw": raw, "url": raw.get("url"), "type": l["type"]})

# parses: dedupe by url
parses, pseen = [], {}
for p in d["parses"]:
    u = str(p["url"]).strip()
    k = u.lower()
    if k in pseen:
        continue
    pseen[k] = 1
    parses.append({"src": p["src"], "name": p["name"], "raw": p["raw"], "url": u, "type": p["type"]})

print("unique sites %d (from %d)  lives %d (from %d)  parses %d (from %d)" % (
    len(sites), len(d["sites"]), len(lives), len(d["lives"]), len(parses), len(d["parses"])))
print("with jar:", sum(1 for s in sites if s["jar_abs"]))
print("csp:", sum(1 for s in sites if str(s["api"]).startswith("csp_")))
print("drpy:", sum(1 for s in sites if "drpy" in str(s["api"]).lower()))
print("http api:", sum(1 for s in sites if is_url(str(s["api"]))))
print("relative js api:", sum(1 for s in sites if s["api_abs"] and not is_url(str(s["api"]))))

json.dump({"sites": sites, "lives": lives, "parses": parses},
          open(os.path.join(WORK, "candidates.json"), "w", encoding="utf-8"), ensure_ascii=False)
