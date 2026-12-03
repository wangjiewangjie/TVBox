# -*- coding: utf-8 -*-
"""Verify every csp_ site's class name is present inside its jar (dex string table or .class)."""
import os, sys, json, re, zipfile, hashlib
from collections import Counter
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fetcher

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORK = os.path.join(ROOT, "work")
CACHE = os.path.join(WORK, "jars")
os.makedirs(CACHE, exist_ok=True)
cfg = json.load(open(os.path.join(ROOT, "tvbox-merged.json"), encoding="utf-8"))


def bare(u):
    return re.sub(r";md5;.*$", "", u, flags=re.I)


jars = sorted({s["jar"] for s in cfg["sites"] if s.get("jar") and str(s["api"]).startswith("csp_")})
blobs, cls_sets = {}, {}
for j in jars:
    u = bare(j)
    fn = os.path.join(CACHE, hashlib.sha1(u.encode()).hexdigest()[:12] + ".jar")
    if not os.path.exists(fn):
        try:
            r = fetcher.fetch(u, timeout=90, use_proxy="never")
            open(fn, "wb").write(r.body)
        except Exception as e:
            print("DL FAIL", type(e).__name__, u[:70])
            blobs[u], cls_sets[u] = b"", set()
            continue
    try:
        z = zipfile.ZipFile(fn)
        names = z.namelist()
        cls_sets[u] = {n.split("/")[-1][:-6] for n in names if n.endswith(".class")}
        blobs[u] = b"".join(z.read(n) for n in names if n.endswith(".dex") or n.endswith(".class"))
    except Exception as e:
        print("BAD ZIP", type(e).__name__, u[:70], e)
        blobs[u], cls_sets[u] = b"", set()

missing = Counter()
bad = []
for s in cfg["sites"]:
    if not str(s["api"]).startswith("csp_") or not s.get("jar"):
        continue
    u = bare(s["jar"])
    name = s["api"][4:]
    ok = name in cls_sets.get(u, set()) or name.encode("utf-8", "ignore") in blobs.get(u, b"")
    if not ok:
        missing[name] += 1
        bad.append({"key": s["key"], "api": s["api"], "jar": s["jar"]})

print("csp sites checked:", sum(1 for s in cfg["sites"] if str(s["api"]).startswith("csp_") and s.get("jar")))
print("class missing:", len(bad))
print("top:", missing.most_common(10))
json.dump(bad, open(os.path.join(WORK, "missing_classes.json"), "w", encoding="utf-8"), ensure_ascii=False)
