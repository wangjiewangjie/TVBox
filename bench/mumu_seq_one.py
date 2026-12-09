# -*- coding: utf-8 -*-
"""MuMu: 指定搜索源 — 一次只勾一个源，逐个测搜索耗时，合并进排序。"""
from __future__ import annotations

import json
import re
import time
import urllib.parse
import urllib.request
from pathlib import Path

from mumu_click import (
    PKG,
    adb,
    dump_ui,
    find,
    parse_nodes,
    screenshot,
    tap,
    tap_node,
)

ROOT = Path(__file__).resolve().parent.parent
BENCH = Path(__file__).resolve().parent
SHOT = BENCH / "mumu_shot_seq"
SHOT.mkdir(exist_ok=True)
OUT_JSON = BENCH / "mumu_seq_one.json"
OUT_MD = BENCH / "mumu_seq_one.md"
MERGED_MD = BENCH / "mumu_seq_merged.md"

REMOTE = "http://127.0.0.1:19978"
API_URL = "http://10.0.2.2:8766/tvbox-merged.json"
KEYWORD = "庆余年"
PER_SOURCE_WAIT = 35  # seconds max per source
HOME = f"{PKG}/com.github.tvbox.osc.ui.activity.HomeActivity"


def post(do: str, **kv) -> str:
    data = urllib.parse.urlencode({"do": do, **kv}).encode()
    req = urllib.request.Request(f"{REMOTE}/action", data=data, method="POST")
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read().decode("utf-8", "replace")


def nodes_now():
    return parse_nodes(dump_ui())


def texts(ns):
    return [(n.get("text") or "").strip() for n in ns if (n.get("text") or "").strip()]


def bare(name: str) -> str:
    return re.sub(r"^[\W_📚🛡]+", "", name or "")


def parse_status(blob: str):
    out = {}
    m = re.search(r"搜源\s*(\d+)\s*/\s*(\d+)", blob)
    if m:
        out["done"] = int(m.group(1))
        out["total"] = int(m.group(2))
    m = re.search(r"源\s*(\d+)\s*/\s*(\d+)", blob)
    if m:
        out["done"] = int(m.group(1))
        out["total"] = int(m.group(2))
    m = re.search(r"搜索完成\s*(\d+)", blob)
    if m:
        out["complete"] = True
        out["results"] = int(m.group(1))
    m = re.search(r"结果\s*(\d+)", blob)
    if m:
        out["results"] = int(m.group(1))
    m = re.search(r"超时\s*(\d+)", blob)
    if m:
        out["timeout"] = int(m.group(1))
    m = re.search(r"待\s*(\d+)", blob)
    if m:
        out["pending"] = int(m.group(1))
    return out


def ensure_forward_and_api():
    adb("forward", "tcp:19978", "tcp:9978")
    try:
        print("api", post("api", url=API_URL), flush=True)
        time.sleep(4)
    except Exception as e:
        print("api warn", e, flush=True)


def open_search_page():
    adb("shell", "am", "start", "-n", HOME)
    time.sleep(1.0)
    # remote search opens FastSearch; first go to search UI
    ns = nodes_now()
    n = find(ns, rid="tvSearch") or find(ns, contains="搜索")
    if n:
        tap_node(n)
        time.sleep(1.0)
    return nodes_now()


def open_source_picker():
    ns = nodes_now()
    n = find(ns, contains="指定搜索源") or find(ns, text="指定搜索源")
    if not n:
        # maybe already in picker or need open search first
        open_search_page()
        ns = nodes_now()
        n = find(ns, contains="指定搜索源")
    if not n:
        raise RuntimeError("找不到「指定搜索源」: " + str(texts(ns)[:20]))
    tap_node(n)
    time.sleep(0.9)
    return nodes_now()


def click_text(label: str, ns=None):
    ns = ns or nodes_now()
    n = find(ns, text=label) or find(ns, contains=label)
    if not n:
        return False
    tap_node(n)
    time.sleep(0.35)
    return True


def find_site_node(site_name: str, ns=None):
    """Match checkbox row by display name (UI may drop emoji)."""
    ns = ns or nodes_now()
    b = bare(site_name)
    candidates = []
    for n in ns:
        t = (n.get("text") or "").strip()
        if not t:
            continue
        if t == site_name or t == b or bare(t) == b:
            candidates.append(n)
        elif b and (b in t or t in b) and 1 < len(t) <= 16:
            candidates.append(n)
    # prefer clickable / shorter exact
    if not candidates:
        return None
    candidates.sort(key=lambda n: (0 if n["text"] in (site_name, b) else 1, len(n["text"])))
    return candidates[0]


def select_only_source(site_name: str) -> bool:
    """Open picker, 全不选, check one site (scroll if needed), close."""
    ns = open_source_picker()
    if not click_text("全不选", ns):
        # try again after dump
        ns = nodes_now()
        if not click_text("全不选", ns):
            print("  warn: 全不选 not found", flush=True)
    time.sleep(0.4)

    # scroll grid to find site (3 columns)
    found = None
    for attempt in range(8):
        ns = nodes_now()
        found = find_site_node(site_name, ns)
        if found:
            break
        # swipe up inside dialog
        adb("shell", "input", "swipe", "960", "780", "960", "320", "280")
        time.sleep(0.45)
    if not found:
        # try swipe down from top then search again
        for _ in range(3):
            adb("shell", "input", "swipe", "960", "320", "960", "780", "280")
            time.sleep(0.35)
        for attempt in range(8):
            ns = nodes_now()
            found = find_site_node(site_name, ns)
            if found:
                break
            adb("shell", "input", "swipe", "960", "780", "960", "320", "280")
            time.sleep(0.45)
    if not found:
        adb("shell", "input", "keyevent", "KEYCODE_BACK")
        time.sleep(0.4)
        return False

    tap_node(found)
    time.sleep(0.35)
    # close dialog
    adb("shell", "input", "keyevent", "KEYCODE_BACK")
    time.sleep(0.6)
    # if still on picker, back again
    ns = nodes_now()
    if find(ns, text="全选") or find(ns, text="全不选"):
        adb("shell", "input", "keyevent", "KEYCODE_BACK")
        time.sleep(0.5)
    return True


def leave_results_to_search():
    """From FastSearch results back to search input page."""
    for _ in range(4):
        ns = nodes_now()
        tl = texts(ns)
        if find(ns, contains="指定搜索源") and find(ns, text="搜索"):
            # input page
            return
        if find(ns, contains="搜索完成") or find(ns, contains="搜源") or any(
            "源" in t and "/" in t for t in tl
        ):
            adb("shell", "input", "keyevent", "KEYCODE_BACK")
            time.sleep(0.7)
            continue
        if find(ns, rid="tvSearch"):
            tap_node(find(ns, rid="tvSearch"))
            time.sleep(0.8)
            return
        adb("shell", "input", "keyevent", "KEYCODE_BACK")
        time.sleep(0.6)
    open_search_page()


def run_one_search(site_name: str):
    """After source selected, trigger search and wait."""
    # Prefer remote search (uses current source filter)
    print(f"  search remote {KEYWORD!r}", flush=True)
    t0 = time.time()
    try:
        post("search", word=KEYWORD)
    except Exception as e:
        print("  remote search fail", e, flush=True)
        # fallback: tap history keyword or 搜索
        ns = nodes_now()
        hit = find(ns, text=KEYWORD)
        if hit:
            tap_node(hit)
        else:
            click_text("搜索", ns)
        t0 = time.time()

    last = {}
    complete_at = None
    results = 0
    timed_out = False
    while time.time() - t0 < PER_SOURCE_WAIT:
        elapsed = round(time.time() - t0, 2)
        ns = nodes_now()
        blob = "\n".join(texts(ns))
        st = parse_status(blob)
        if st and st != last:
            last = dict(st)
            print(f"  [{elapsed}s] {st}", flush=True)
        if st.get("results") is not None:
            results = st["results"]
        if st.get("complete"):
            complete_at = elapsed
            results = st.get("results", results)
            break
        # single-source: done==total==1
        if st.get("done") is not None and st.get("total") == 1 and st.get("done") >= 1:
            if st.get("pending") == 0 or "搜索完成" in blob:
                complete_at = elapsed
                break
        time.sleep(0.7)
    else:
        timed_out = True
        complete_at = round(time.time() - t0, 2)

    ms = int((complete_at or (time.time() - t0)) * 1000)
    ok = results > 0 and not (timed_out and results == 0)
    return {
        "name": site_name,
        "ok": ok,
        "ms": ms,
        "count": results,
        "complete_at_s": complete_at,
        "timeout": timed_out,
        "status": last,
    }


def load_targets():
    """Prefer failed/skipped from last seq report; else all sites."""
    cfg = json.loads((ROOT / "tvbox-merged.json").read_text(encoding="utf-8"))
    all_sites = [
        {"key": s.get("key"), "name": s.get("name"), "api": s.get("api")}
        for s in cfg.get("sites") or []
        if s.get("searchable", 1)
    ]
    seq_path = BENCH / "last_report.json"
    need = []
    if seq_path.exists():
        rep = json.loads(seq_path.read_text(encoding="utf-8"))
        if rep.get("mode") == "sequential":
            for r in rep.get("rows") or []:
                if not r.get("ok"):
                    need.append(r.get("name"))
    # always include js / jar names even if somehow ok
    for s in all_sites:
        api = str(s.get("api") or "")
        if (api.endswith(".js") or "drpy" in api.lower() or api.startswith("csp_Xdai") or api.startswith("csp_N")) and s["name"] not in need:
            # only add if not already ok in seq
            pass
    if not need:
        need = [s["name"] for s in all_sites]
    # dedupe preserve order by config order
    order = [s["name"] for s in all_sites]
    need_set = set(need)
    targets = [n for n in order if n in need_set]
    return targets, {s["name"]: s for s in all_sites}


def merge_and_apply(mumu_rows):
    """Merge MuMu timings into last_report / config sort."""
    from server import apply_sort_from_report  # local import

    seq_path = BENCH / "last_report.json"
    if seq_path.exists():
        report = json.loads(seq_path.read_text(encoding="utf-8"))
    else:
        report = {"keyword": KEYWORD, "rows": [], "mode": "merged"}

    by_name = {r.get("name"): r for r in report.get("rows") or []}
    for m in mumu_rows:
        name = m["name"]
        prev = by_name.get(name) or {
            "key": name,
            "name": name,
            "ok": False,
            "ms": None,
            "count": 0,
            "clarity": 0,
            "score": 0,
            "kind": "mumu",
            "error": "",
        }
        if m.get("ok"):
            prev["ok"] = True
            prev["ms"] = m["ms"]
            prev["count"] = m.get("count") or prev.get("count") or 0
            prev["score"] = round(max(0, 100 - min(m["ms"], 8000) / 80), 1)
            prev["error"] = ""
            prev["kind"] = (prev.get("kind") or "") + "+mumu" if prev.get("kind") else "mumu"
            prev["mumu"] = m
        else:
            prev["mumu"] = m
            if not prev.get("ok"):
                prev["error"] = (prev.get("error") or "") + f" | mumu no-hit {m.get('ms')}ms"
        by_name[name] = prev

    rows = list(by_name.values())

    def rank(r):
        if r.get("ok") and r.get("ms") is not None:
            return (0, r["ms"], -(r.get("count") or 0), r.get("name") or "")
        return (1, 10**9, 0, r.get("name") or "")

    rows.sort(key=rank)
    report["rows"] = rows
    report["mode"] = "sequential+mumu"
    report["mumu_keyword"] = KEYWORD
    seq_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    # markdown
    lines = [
        "# MuMu 指定搜索源 逐个补测",
        "",
        f"- Keyword: {KEYWORD}",
        f"- Tested: {len(mumu_rows)}",
        "",
        "| name | ok | ms | results | note |",
        "|---|---|---:|---:|---|",
    ]
    for m in mumu_rows:
        lines.append(
            f"| {m['name']} | {'Y' if m['ok'] else 'N'} | {m['ms']} | {m.get('count') or 0} | "
            f"{'timeout' if m.get('timeout') else ''} |"
        )
    OUT_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")

    merged_lines = [
        "# 合并排序（PC串行 + MuMu 单源）",
        "",
        "| # | ms | n | name | kind |",
        "|---:|---:|---:|---|---|",
    ]
    for i, r in enumerate(rows, 1):
        flag = "" if r.get("ok") else " ❌"
        merged_lines.append(
            f"| {i} | {r.get('ms')} | {r.get('count') or 0} | {r.get('name')}{flag} | {r.get('kind')} |"
        )
    MERGED_MD.write_text("\n".join(merged_lines) + "\n", encoding="utf-8")

    result = apply_sort_from_report(report)
    return result, rows


def main():
    print("MuMu single-source sequential bench", flush=True)
    ensure_forward_and_api()
    targets, meta = load_targets()
    print(f"targets={len(targets)} keyword={KEYWORD}", flush=True)
    for i, n in enumerate(targets, 1):
        print(f"  plan {i}. {n}", flush=True)

    open_search_page()
    screenshot(SHOT / "00_search.png")

    rows = []
    for i, name in enumerate(targets, 1):
        print(f"\n=== [{i}/{len(targets)}] {name} ===", flush=True)
        try:
            leave_results_to_search()
            ok_sel = select_only_source(name)
            if not ok_sel:
                print("  FAIL select", flush=True)
                rows.append(
                    {
                        "name": name,
                        "ok": False,
                        "ms": None,
                        "count": 0,
                        "error": "select_failed",
                        "timeout": False,
                    }
                )
                screenshot(SHOT / f"{i:02d}_{bare(name)}_sel_fail.png")
                continue
            screenshot(SHOT / f"{i:02d}_{bare(name)}_selected.png")
            result = run_one_search(name)
            rows.append(result)
            print(
                f"  => ok={result['ok']} ms={result['ms']} n={result['count']}",
                flush=True,
            )
            screenshot(SHOT / f"{i:02d}_{bare(name)}_done.png")
            # persist progress
            OUT_JSON.write_text(
                json.dumps({"keyword": KEYWORD, "rows": rows}, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except Exception as e:
            print("  ERR", e, flush=True)
            rows.append(
                {
                    "name": name,
                    "ok": False,
                    "ms": None,
                    "count": 0,
                    "error": str(e)[:160],
                    "timeout": False,
                }
            )
            OUT_JSON.write_text(
                json.dumps({"keyword": KEYWORD, "rows": rows}, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )

    OUT_JSON.write_text(
        json.dumps({"keyword": KEYWORD, "rows": rows}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    result, merged = merge_and_apply(rows)
    print("\napplied", result["count"], flush=True)
    print("top:", " / ".join(result["order"][:12]), flush=True)
    print("wrote", OUT_MD, MERGED_MD, flush=True)


if __name__ == "__main__":
    main()
