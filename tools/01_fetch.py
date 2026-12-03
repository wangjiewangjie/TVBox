# -*- coding: utf-8 -*-
"""Step 1: fetch every source with fallback strategies, store raw payloads."""
import json, os, sys, hashlib, re
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fetcher

BASE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(BASE)
RAW = os.path.join(ROOT, "raw")
os.makedirs(RAW, exist_ok=True)

srcs = json.load(open(os.path.join(BASE, "sources.json"), encoding="utf-8"))


def candidate_urls(u):
    out = [u]
    m = re.match(r"https?://raw\.githubusercontent\.com/([^/]+)/([^/]+)/([^/]+)/(.+)", u)
    if m:
        user, repo, branch, path = m.groups()
        for br in [branch, "main", "master"]:
            out.append("https://cdn.jsdelivr.net/gh/%s/%s@%s/%s" % (user, repo, br, path))
        out.append("https://ghfast.top/" + u)
    m2 = re.match(r"https?://([\w.-]*github\.io)/([^/]+)/(.+)", u)
    if m2:
        host, repo, path = m2.groups()
        user = host.split(".")[0]
        for br in ["main", "master", "gh-pages"]:
            out.append("https://cdn.jsdelivr.net/gh/%s/%s@%s/%s" % (user, repo, br, path))
    return out


results = []
for s in srcs:
    rec = {"id": s["id"], "name": s["name"], "url": s["url"], "attempts": []}
    saved = False
    for u in candidate_urls(s["url"]):
        try:
            r = fetcher.fetch(u, timeout=20, use_proxy="auto")
        except Exception as e:
            rec["attempts"].append({"url": u, "error": "%s: %s" % (type(e).__name__, str(e)[:90])})
            continue
        rec["attempts"].append({"url": u, "status": r.status, "ctype": r.ctype, "size": len(r.body)})
        if r.status == 200 and len(r.body) > 100:
            ext = ".json"
            rec.update(ok=True, final_url=r.url, status=r.status, ctype=r.ctype,
                       size=len(r.body), sha1=hashlib.sha1(r.body).hexdigest()[:10])
            with open(os.path.join(RAW, s["id"] + ext), "wb") as f:
                f.write(r.body)
            saved = True
            break
    if not saved:
        rec["ok"] = False
    results.append(rec)
    print("%-14s %-6s %s" % (s["id"], "OK" if saved else "FAIL",
                             (rec.get("final_url") or rec["attempts"][-1].get("url", ""))[:80]))
    print("   ", rec.get("size"), rec.get("ctype"))

json.dump(results, open(os.path.join(BASE, "fetch_report.json"), "w", encoding="utf-8"),
          ensure_ascii=False, indent=1)
print("\nOK %d / %d" % (sum(1 for r in results if r.get("ok")), len(results)))
