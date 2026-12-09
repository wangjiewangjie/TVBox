# -*- coding: utf-8 -*-
"""逐个源串行测搜索速度，再按耗时排序写回 tvbox-merged.json。"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from server import (  # noqa: E402
    BENCH,
    CONFIG,
    apply_sort_from_report,
    bench_one,
    load_config,
)

KEYWORDS = ["庆余年", "两京十五日", "欢迎来龙餐馆"]


def bench_sequential(keywords: list[str]):
    cfg = load_config()
    sites = [s for s in cfg.get("sites") or [] if s.get("searchable", 1)]
    # 每个源对多关键词取「有结果时的最快 ms」；全无结果则取最慢一次作垫底参考
    agg = {}
    print(f"sites={len(sites)} keywords={keywords}", flush=True)

    for i, site in enumerate(sites, 1):
        key = site.get("key") or site.get("name")
        name = site.get("name") or key
        best_ok = None
        best_any = None
        samples = []
        kind = ""
        errors = []
        for kw in keywords:
            t0 = time.time()
            row = bench_one(site, kw)
            wall = int((time.time() - t0) * 1000)
            kind = row.get("kind") or kind
            ms = row.get("ms") if row.get("ms") is not None else wall
            entry = {
                "kw": kw,
                "ok": bool(row.get("ok")),
                "ms": ms,
                "count": row.get("count") or 0,
                "clarity": row.get("clarity") or 0,
                "score": row.get("score") or 0,
                "error": row.get("error") or "",
            }
            samples.append(entry)
            if entry["error"]:
                errors.append(f"{kw}:{entry['error'][:80]}")
            if best_any is None or ms < best_any["ms"]:
                best_any = entry
            if entry["ok"] and (best_ok is None or ms < best_ok["ms"]):
                best_ok = entry
            flag = "OK" if entry["ok"] else "NO"
            err = (entry["error"] or "")[:40]
            print(
                f"[{i}/{len(sites)}] {name} | {kw} | {flag} {ms}ms n={entry['count']} {err}",
                flush=True,
            )

        ok = best_ok is not None
        pick = best_ok or best_any or {"ms": 10**9, "count": 0, "clarity": 0, "score": 0}
        # 速度分：有结果用最快 ms；无结果大幅降权
        ms = pick["ms"]
        if ok:
            # 与 server.speed_score 一致思路，但主排序直接用 ms
            speed_rank = ms
            score = round(
                (pick.get("clarity") or 0) * 0.35
                + max(0, 100 - min(ms, 8000) / 80) * 0.65,
                1,
            )
        else:
            speed_rank = 10**9 + (ms or 0)
            score = 0

        agg[key] = {
            "key": key,
            "name": name,
            "type": site.get("type"),
            "api": str(site.get("api") or "")[:120],
            "ok": ok,
            "ms": ms if ok else (best_any or {}).get("ms"),
            "count": pick.get("count") or 0,
            "clarity": pick.get("clarity") or 0,
            "speed": 0,
            "score": score,
            "speed_rank": speed_rank,
            "samples": samples,
            "error": "; ".join(errors)[:180],
            "kind": kind,
        }

    rows = list(agg.values())
    rows.sort(
        key=lambda r: (
            0 if r.get("ok") else 1,
            r.get("speed_rank") if r.get("speed_rank") is not None else 10**9,
            -(r.get("clarity") or 0),
            r.get("name") or "",
        )
    )
    # 去掉内部字段再落盘（保留 ms/score 给 apply_sort）
    out_rows = []
    for r in rows:
        out_rows.append({k: v for k, v in r.items() if k != "speed_rank"})

    report = {
        "keyword": "+".join(keywords),
        "mode": "sequential",
        "keywords": keywords,
        "rows": out_rows,
        "ts": int(time.time()),
    }
    (BENCH / "last_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (BENCH / "seq_report.md").write_text(to_md(report), encoding="utf-8")
    return report


def to_md(report: dict) -> str:
    lines = [
        "# 逐源串行测速报告",
        "",
        f"- Keywords: {', '.join(report.get('keywords') or [])}",
        f"- Mode: sequential (one site at a time)",
        "",
        "| # | ms | n | score | kind | name |",
        "|---:|---:|---:|---:|---|---|",
    ]
    for i, r in enumerate(report["rows"], 1):
        ms = r.get("ms")
        ms_s = "—" if ms is None else str(ms)
        flag = "" if r.get("ok") else " ❌"
        lines.append(
            f"| {i} | {ms_s} | {r.get('count') or 0} | {r.get('score') or 0} | "
            f"{r.get('kind') or ''} | {r.get('name')}{flag} |"
        )
    return "\n".join(lines) + "\n"


def main():
    kws = sys.argv[1:] if len(sys.argv) > 1 else KEYWORDS
    report = bench_sequential(kws)
    result = apply_sort_from_report(report)
    print("\n=== sorted top 15 ===", flush=True)
    for i, name in enumerate(result["order"][:15], 1):
        row = next((r for r in report["rows"] if r.get("name") == name), {})
        print(
            f"{i:02d} {row.get('ms')}ms n={row.get('count')} [{row.get('kind')}] {name}",
            flush=True,
        )
    print("applied", result["count"], "->", CONFIG, flush=True)
    print("report", BENCH / "seq_report.md", flush=True)


if __name__ == "__main__":
    main()
