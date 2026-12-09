# -*- coding: utf-8 -*-
"""按 MuMu 深度测速度排序写回 tvbox-merged.json。"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "tvbox-merged.json"
DEEP = Path(__file__).resolve().parent / "mumu_deep.json"
KEYWORDS = ["凡人修仙传", "欢迎来龙餐馆", "两京十五日"]


def site_score(row: dict):
    """越小越靠前。优先：可播 > 仅能搜 > 问题/异常。"""
    by = row.get("by_kw") or {}
    search_ms = []
    play_ms = []
    search_ok_n = 0
    play_ok_n = 0
    for kw in KEYWORDS:
        r = by.get(kw) or {}
        if r.get("search_ok") and r.get("search_ms") is not None:
            search_ok_n += 1
            search_ms.append(int(r["search_ms"]))
        if r.get("play_ok") and r.get("play_ms") is not None:
            play_ok_n += 1
            play_ms.append(int(r["play_ms"]))

    avg_search = sum(search_ms) / len(search_ms) if search_ms else None
    avg_play = sum(play_ms) / len(play_ms) if play_ms else None
    flag = row.get("flag") or ""

    # tier: 0=有可播, 1=能搜不能播, 2=问题/无数据
    if play_ok_n > 0:
        tier = 0
        # 可播次数多优先，再按平均点播耗时、搜索耗时
        key = (tier, -play_ok_n, avg_play or 10**9, avg_search or 10**9, row.get("name") or "")
    elif search_ok_n > 0:
        tier = 1
        key = (tier, -search_ok_n, avg_search or 10**9, 10**9, row.get("name") or "")
    else:
        tier = 2
        key = (tier, 0, 10**9, 10**9, row.get("name") or "")

    return {
        "name": row.get("name"),
        "tier": tier,
        "play_ok_n": play_ok_n,
        "search_ok_n": search_ok_n,
        "avg_search": round(avg_search, 1) if avg_search is not None else None,
        "avg_play": round(avg_play, 1) if avg_play is not None else None,
        "flag": flag,
        "sort_key": key,
    }


def main():
    deep = json.loads(DEEP.read_text(encoding="utf-8"))
    rows = deep.get("sites") or []
    scored = [site_score(r) for r in rows]
    scored.sort(key=lambda x: x["sort_key"])

    cfg = json.loads(CONFIG.read_text(encoding="utf-8"))
    by_name = {s.get("name"): s for s in cfg.get("sites") or []}
    by_key = {s.get("key"): s for s in cfg.get("sites") or []}

    new_sites = []
    seen = set()
    for s in scored:
        name = s["name"]
        site = by_name.get(name)
        if not site:
            # try match by key in deep row
            continue
        k = site.get("key")
        if k in seen:
            continue
        new_sites.append(site)
        seen.add(k)

    for s in cfg.get("sites") or []:
        k = s.get("key")
        if k not in seen:
            new_sites.append(s)
            seen.add(k)

    cfg["sites"] = new_sites
    CONFIG.write_text(json.dumps(cfg, ensure_ascii=False, indent=4) + "\n", encoding="utf-8")

    print(f"sorted {len(new_sites)} sites -> {CONFIG}")
    print("top 15:")
    for i, s in enumerate(scored[:15], 1):
        print(
            f"{i:02d} tier={s['tier']} play={s['play_ok_n']}/3 search={s['search_ok_n']}/3 "
            f"avg_s={s['avg_search']} avg_p={s['avg_play']} {s['name']} [{s['flag'] or 'ok'}]"
        )
    print("...")
    print("bottom 8:")
    for i, s in enumerate(scored[-8:], len(scored) - 7):
        print(
            f"{i:02d} tier={s['tier']} play={s['play_ok_n']}/3 search={s['search_ok_n']}/3 "
            f"{s['name']} [{s['flag'] or 'ok'}]"
        )


if __name__ == "__main__":
    main()
