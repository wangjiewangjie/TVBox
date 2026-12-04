# -*- coding: utf-8 -*-
"""Step 10: assemble final config + report."""
import os, sys, json, re, time
from collections import Counter, defaultdict
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from names import clean_name, make_key
from panfilter import is_netdisk
from catfilter import classify

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORK = os.path.join(ROOT, "work")
c = json.load(open(os.path.join(WORK, "candidates.json"), encoding="utf-8"))
probe = json.load(open(os.path.join(WORK, "probe_results.json"), encoding="utf-8"))
extracted = json.load(open(os.path.join(WORK, "extracted.json"), encoding="utf-8"))
srcs = {s["id"]: s for s in json.load(open(os.path.join(ROOT, "tools", "sources.json"), encoding="utf-8"))}
fetchrep = {r["id"]: r for r in json.load(open(os.path.join(ROOT, "tools", "fetch_report.json"), encoding="utf-8"))}


def strip_md5(u):
    return re.sub(r";md5;.*$", "", u, flags=re.I).strip()


def is_url(u):
    return isinstance(u, str) and re.match(r"^https?://", u.strip(), re.I)


def chk(u):
    if not u:
        return None
    return probe.get(strip_md5(u))


kept, dropped = [], []
missing_cls_path = os.path.join(WORK, "missing_classes.json")
missing_cls = set()
if os.path.exists(missing_cls_path):
    for m in json.load(open(missing_cls_path, encoding="utf-8")):
        if isinstance(m, dict):
            missing_cls.add((m.get("api"), m.get("jar")))

search_empty = json.load(open(os.path.join(ROOT, "tools", "search_empty.json"), encoding="utf-8"))
empty_apis = [x["api"].rstrip("/").lower() for x in search_empty["sites"]]


def is_search_empty(api):
    a = str(api).rstrip("/").lower()
    return any(a == e or a.startswith(e) for e in empty_apis)


for s in c["sites"]:
    api = str(s["api"]).strip()
    if is_search_empty(api):
        dropped.append((s, "search: 搜不到指定片名"))
        continue
    netdisk, why = is_netdisk(s)
    if netdisk:
        dropped.append((s, "netdisk: " + why))
        continue
    probe_site = dict(s)
    probe_site["name"] = clean_name(s["name"])
    keep, cat = classify(probe_site)
    if not keep:
        dropped.append((s, "category: " + cat))
        continue
    if (api, s["jar_abs"]) in missing_cls:
        dropped.append((s, "jar: class not found"))
        continue
    need = []
    if api.lower().startswith("csp_"):
        if not s["jar_abs"]:
            dropped.append((s, "no jar"))
            continue
        need.append(("jar", s["jar_abs"]))
    elif is_url(api):
        need.append(("api", api))
    elif s["api_abs"]:
        need.append(("js", s["api_abs"]))
    else:
        dropped.append((s, "unknown api"))
        continue
    if s["ext_abs"]:
        need.append(("ext", s["ext_abs"]))
    bad = None
    for kind, u in need:
        r = chk(u)
        if r is None:
            bad = "not probed"
            break
        if not r.get("ok"):
            bad = "%s: %s" % (kind, str(r.get("note"))[:46])
            break
    if bad:
        dropped.append((s, bad))
    else:
        kept.append(s)

# ---------- build site objects ----------
out_sites = []
used_keys = set()
for s in kept:
    item = dict(s["raw"])
    api = str(s["api"]).strip()
    if api.lower().startswith("csp_"):
        item["api"] = api
        if s["jar_abs"]:
            item["jar"] = s["jar_abs"]
    elif s["api_abs"]:
        item["api"] = s["api_abs"]
    if s["ext_abs"]:
        item["ext"] = s["ext_abs"]
    for f in ("searchable", "quickSearch", "filterable"):
        if item.get(f) is None:
            item[f] = s.get(f)
    # clean
    for k in list(item):
        if item[k] is None or item[k] == "":
            item.pop(k)
    name = clean_name(item.get("name") or "") or clean_name(item.get("key") or "") or "站点"
    base = make_key(name)
    key, n = base, 1
    while key in used_keys:
        n += 1
        key = "%s_%d" % (base, n)
    used_keys.add(key)
    item["key"] = key
    item["name"] = name
    item.setdefault("type", 3)
    out_sites.append(item)

# ---------- parses ----------
parses_path = os.path.join(ROOT, "tools", "parses.json")
if os.path.exists(parses_path):
    out_parses = json.load(open(parses_path, encoding="utf-8"))
else:
    out_parses = []
    seen_parse = set()
    for p in c["parses"]:
        from urllib.parse import urlsplit, urlunsplit
        sp = urlsplit(p["url"])
        base = urlunsplit((sp.scheme, sp.netloc, sp.path or "/", "", ""))
        r = probe.get(base)
        if r and r.get("ok"):
            raw = dict(p["raw"])
            sig = (raw.get("url") or "").strip().lower()
            if sig in seen_parse:
                continue
            seen_parse.add(sig)
            out_parses.append(raw)

# ---------- global spider & extras ----------
jar_counts = Counter(s["jar_abs"] for s in kept if str(s["api"]).startswith("csp_"))
top_jar = jar_counts.most_common(1)[0][0] if jar_counts else ""
spider_path = os.path.join(ROOT, "tools", "spider.txt")
if os.path.exists(spider_path):
    spider = open(spider_path, encoding="utf-8").read().strip() or top_jar
else:
    spider = top_jar

src_kept = Counter(s["src"] for s in kept)
main_src = src_kept.most_common(1)[0][0] if src_kept else ""
main_cfg = extracted["configs"].get(main_src, {})

flags_path = os.path.join(ROOT, "tools", "flags.json")
if os.path.exists(flags_path):
    flags = json.load(open(flags_path, encoding="utf-8"))
else:
    flags = []
    for sid in [main_src] + list(src_kept):
        for f in (extracted["configs"].get(sid, {}).get("flags") or []):
            if isinstance(f, str) and f not in flags:
                flags.append(f)

rules_path = os.path.join(ROOT, "tools", "rules.json")
rules = json.load(open(rules_path, encoding="utf-8")) if os.path.exists(rules_path) else (main_cfg.get("rules") or [])

doh_path = os.path.join(ROOT, "tools", "doh.json")
doh = json.load(open(doh_path, encoding="utf-8")) if os.path.exists(doh_path) else (main_cfg.get("doh") or [])

config = {
    "spider": spider,
    "sites": out_sites,
    "parses": out_parses,
    "flags": flags,
    "rules": rules,
    "doh": doh,
}

out_path = os.path.join(ROOT, "tvbox-merged.json")
with open(out_path, "w", encoding="utf-8") as f:
    json.dump(config, f, ensure_ascii=False, indent=1)

print("sites kept %d, dropped %d" % (len(out_sites), len(dropped)))
print("parses %d, flags %d, rules %d, doh %d" % (
    len(out_parses), len(flags), len(config["rules"]), len(config["doh"])))
print("top jar:", top_jar[:90], jar_counts.most_common(1))
print("main source:", main_src, src_kept.most_common(3))
print("bytes:", os.path.getsize(out_path))

# save intermediate for report
json.dump({"kept": [{"src": s["src"], "name": s["name"], "key": s["key"], "type": s["type"], "api": s["api"]} for s in kept],
           "dropped": [{"src": s["src"], "name": s["name"], "key": s["key"], "type": s["type"], "api": s["api"],
                        "reason": r, "url": s["api_abs"] or s["ext_abs"] or s["jar_abs"]} for s, r in dropped],
           "src_kept": dict(src_kept)},
          open(os.path.join(WORK, "selection.json"), "w", encoding="utf-8"), ensure_ascii=False)
