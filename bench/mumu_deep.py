# -*- coding: utf-8 -*-
"""
MuMu 深度测：清缓存 → 指定搜索源逐个 → 三关键词搜索 → 点第一条试播。
三词都搜不到或都无法播放的源标记为问题源，导出 HTML + CSV/XLSX。
"""
from __future__ import annotations

import csv
import json
import re
import time
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

from mumu_click import ADB, PKG, SERIAL, adb, dump_ui, find, parse_nodes, screenshot, tap_node

ROOT = Path(__file__).resolve().parent.parent
BENCH = Path(__file__).resolve().parent
SHOT = BENCH / "mumu_deep_shot"
SHOT.mkdir(exist_ok=True)
OUT_JSON = BENCH / "mumu_deep.json"
OUT_HTML = BENCH / "mumu_deep.html"
OUT_CSV = BENCH / "mumu_deep.csv"
OUT_XLSX = BENCH / "mumu_deep.xlsx"
PROGRESS = BENCH / "mumu_deep_progress.json"

REMOTE = "http://127.0.0.1:19978"
API_URL = "http://10.0.2.2:8766/tvbox-merged.json"
KEYWORDS = ["凡人修仙传", "欢迎来龙餐馆", "两京十五日"]
SEARCH_WAIT = 28
PLAY_WAIT = 22
HOME = f"{PKG}/com.github.tvbox.osc.ui.activity.HomeActivity"


def restart_adb():
    import subprocess

    subprocess.run([ADB, "kill-server"], capture_output=True, timeout=15)
    time.sleep(1)
    subprocess.run([ADB, "start-server"], capture_output=True, timeout=30)
    time.sleep(1)
    adb("wait-for-device")
    adb("forward", "tcp:19978", "tcp:9978")


def adb_healthy() -> bool:
    try:
        out = adb("devices")
        return SERIAL in out and "device" in out
    except Exception:
        return False


def safe_dump_ui(retries=3):
    last = None
    for i in range(retries):
        try:
            return dump_ui()
        except Exception as e:
            last = e
            print(f"dump_ui fail ({i + 1}): {e}", flush=True)
            try:
                restart_adb()
            except Exception as re:
                print("restart_adb fail", re, flush=True)
            time.sleep(1.2)
    raise last


def nodes_now_safe():
    return parse_nodes(safe_dump_ui())


# 可识别的播放成功/失败文案
PLAY_OK_HINTS = ("播放中", "正在播放", "暂停", "倍速", "选集", "线路", "总时长", "00:")
PLAY_BAD_HINTS = (
    "解析失败",
    "播放失败",
    "加载失败",
    "无法播放",
    "错误",
    "超时",
    "无地址",
    "获取失败",
    "网络异常",
    "暂不支持",
)


def post(do: str, **kv) -> str:
    data = urllib.parse.urlencode({"do": do, **kv}).encode()
    req = urllib.request.Request(f"{REMOTE}/action", data=data, method="POST")
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read().decode("utf-8", "replace")


def nodes_now():
    return nodes_now_safe()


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
    return out


def save_progress(data):
    PROGRESS.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def ensure_env():
    adb("forward", "tcp:19978", "tcp:9978")
    # serve check left to caller
    try:
        print("api", post("api", url=API_URL), flush=True)
        time.sleep(3)
    except Exception as e:
        print("api warn", e, flush=True)


def clear_cache_ui():
    """打开设置点「清空缓存」。失败则清应用 cache 目录（不 pm clear，避免丢订阅）。"""
    print("=== clear cache ===", flush=True)
    adb("shell", "am", "start", "-n", HOME)
    time.sleep(1.2)
    ns = nodes_now()
    n = find(ns, rid="tvSetting") or find(ns, contains="设置")
    if n:
        tap_node(n)
        time.sleep(1.0)
    # 下滑找清空缓存
    cleared = False
    for _ in range(6):
        ns = nodes_now()
        hit = find(ns, contains="清空缓存") or find(ns, text="清空缓存")
        if hit:
            tap_node(hit)
            time.sleep(0.8)
            ns = nodes_now()
            ok = find(ns, text="确定") or find(ns, text="确认") or find(ns, contains="确定")
            if ok:
                tap_node(ok)
            time.sleep(1.5)
            cleared = True
            screenshot(SHOT / "00_cache_cleared.png")
            break
        adb("shell", "input", "swipe", "960", "900", "960", "300", "300")
        time.sleep(0.4)
    if not cleared:
        print("UI 清空缓存未找到，清理外部 cache 目录", flush=True)
        adb(
            "shell",
            "sh",
            "-c",
            "rm -rf /sdcard/Android/data/%s/cache/* /sdcard/tvbox/cache/* 2>/dev/null; echo ok"
            % PKG,
        )
    # 回到首页并重新推订阅
    adb("shell", "input", "keyevent", "KEYCODE_BACK")
    time.sleep(0.5)
    adb("shell", "am", "start", "-n", HOME)
    time.sleep(1.0)
    try:
        post("api", url=API_URL)
        time.sleep(4)
    except Exception:
        pass
    screenshot(SHOT / "00_after_cache.png")


def in_source_picker(ns=None) -> bool:
    ns = ns or nodes_now()
    return bool(find(ns, text="全选") and find(ns, text="全不选"))


def in_search_input(ns=None) -> bool:
    ns = ns or nodes_now()
    return bool(
        find(ns, contains="指定搜索源")
        and (find(ns, text="搜索") or find(ns, contains="请输入") or find(ns, contains="远程搜索"))
    )


def open_search_page():
    """强制回首页再进搜索页，避免停在详情/播放/广告。"""
    for _ in range(2):
        adb("shell", "input", "keyevent", "KEYCODE_BACK")
        time.sleep(0.3)
    adb("shell", "am", "start", "-n", HOME)
    time.sleep(1.3)
    ns = nodes_now()
    # 关掉可能的弹窗
    for label in ("关闭", "取消", "知道了", "确定"):
        n = find(ns, text=label)
        if n and n["cy"] > 200:
            tap_node(n)
            time.sleep(0.4)
            ns = nodes_now()
    n = find(ns, rid="tvSearch")
    if not n:
        # 避免点到底部「搜索」以外的文字；用坐标兜底（1920x1080 常见布局）
        for cand in ns:
            if cand.get("text") == "搜索" and cand.get("clickable") and 200 < cand["cy"] < 400:
                n = cand
                break
    if n:
        tap_node(n)
    else:
        tap_node({"cx": 700, "cy": 262})  # 历史布局 tvSearch 附近
    time.sleep(1.2)
    ns = nodes_now()
    if not in_search_input(ns) and not in_source_picker(ns):
        # 再试一次
        adb("shell", "am", "start", "-n", HOME)
        time.sleep(1.0)
        ns = nodes_now()
        n = find(ns, rid="tvSearch")
        if n:
            tap_node(n)
            time.sleep(1.2)
    return nodes_now()


def click_text(label, ns=None):
    ns = ns or nodes_now()
    n = find(ns, text=label) or find(ns, contains=label)
    if not n:
        return False
    tap_node(n)
    time.sleep(0.35)
    return True


def find_site_node(site_name, ns=None):
    ns = ns or nodes_now()
    b = bare(site_name)
    cands = []
    for n in ns:
        t = (n.get("text") or "").strip()
        if not t or len(t) > 20:
            continue
        if t in ("全选", "全不选", "搜索", "清空", "删除", "远程搜索", "指定搜索源"):
            continue
        if t == site_name or t == b or bare(t) == b:
            cands.append(n)
        elif b and len(t) >= 2 and (t == b or bare(t) == b):
            cands.append(n)
    if not cands:
        return None
    cands.sort(key=lambda n: (0 if n["text"] in (site_name, b) else 1, len(n["text"])))
    return cands[0]


def open_source_picker():
    ns = nodes_now()
    # 已经在选择框里
    if in_source_picker(ns):
        return ns
    if not in_search_input(ns):
        open_search_page()
        ns = nodes_now()
        if in_source_picker(ns):
            return ns
    n = find(ns, contains="指定搜索源") or find(ns, text="指定搜索源")
    if not n:
        # 再强制回搜索页一次
        open_search_page()
        ns = nodes_now()
        if in_source_picker(ns):
            return ns
        n = find(ns, contains="指定搜索源")
    if not n:
        raise RuntimeError("无指定搜索源: " + str(texts(ns)[:15]))
    tap_node(n)
    time.sleep(1.0)
    ns = nodes_now()
    if not in_source_picker(ns):
        # 有时要点两次
        n2 = find(ns, contains="指定搜索源")
        if n2:
            tap_node(n2)
            time.sleep(1.0)
            ns = nodes_now()
    if not in_source_picker(ns):
        raise RuntimeError("打开源选择失败: " + str(texts(ns)[:15]))
    return ns


def select_only_source(site_name: str) -> bool:
    for attempt in range(3):
        try:
            open_source_picker()
        except Exception as e:
            print(f"  picker retry {attempt+1}: {e}", flush=True)
            open_search_page()
            continue
        if not click_text("全不选"):
            click_text("全不选", nodes_now())
        time.sleep(0.45)
        found = None
        for _ in range(10):
            found = find_site_node(site_name)
            if found:
                break
            adb("shell", "input", "swipe", "960", "820", "960", "280", "320")
            time.sleep(0.45)
        if not found:
            for _ in range(4):
                adb("shell", "input", "swipe", "960", "280", "960", "820", "320")
                time.sleep(0.35)
            for _ in range(10):
                found = find_site_node(site_name)
                if found:
                    break
                adb("shell", "input", "swipe", "960", "820", "960", "280", "320")
                time.sleep(0.45)
        if not found:
            adb("shell", "input", "keyevent", "KEYCODE_BACK")
            time.sleep(0.5)
            open_search_page()
            continue
        tap_node(found)
        time.sleep(0.4)
        adb("shell", "input", "keyevent", "KEYCODE_BACK")
        time.sleep(0.7)
        # 确认离开 picker
        for _ in range(3):
            if not in_source_picker():
                break
            adb("shell", "input", "keyevent", "KEYCODE_BACK")
            time.sleep(0.5)
        return True
    return False


def back_to_search_input():
    for _ in range(8):
        ns = nodes_now()
        if in_search_input(ns):
            return
        if in_source_picker(ns):
            adb("shell", "input", "keyevent", "KEYCODE_BACK")
            time.sleep(0.55)
            continue
        adb("shell", "input", "keyevent", "KEYCODE_BACK")
        time.sleep(0.55)
    open_search_page()


def wait_search(keyword: str):
    """Trigger search and wait complete. Returns dict."""
    # dismiss leftover
    t0 = time.time()
    try:
        post("search", word=keyword)
    except Exception:
        ns = nodes_now()
        hit = find(ns, text=keyword)
        if hit:
            tap_node(hit)
        else:
            click_text("搜索")
        t0 = time.time()

    last = {}
    results = 0
    complete = False
    while time.time() - t0 < SEARCH_WAIT:
        elapsed = round(time.time() - t0, 2)
        blob = "\n".join(texts(nodes_now()))
        st = parse_status(blob)
        if st:
            last = st
            if st.get("results") is not None:
                results = st["results"]
            if st.get("complete") or (
                st.get("total") == 1 and st.get("done", 0) >= 1 and "搜索完成" in blob
            ):
                complete = True
                results = st.get("results", results)
                break
            # 单源：有结果且不再「待」
            if st.get("total") == 1 and results > 0 and "待" not in blob:
                # 再等一会直到完成标记
                if elapsed > 3 and st.get("done", 0) >= 1:
                    complete = True
                    break
        time.sleep(0.65)
    ms = int((time.time() - t0) * 1000)
    if not complete:
        # 最终再读一次
        st = parse_status("\n".join(texts(nodes_now())))
        last = st or last
        results = last.get("results", results)
        if results > 0:
            complete = True
    return {
        "search_ms": ms,
        "search_ok": results > 0,
        "results": results,
        "search_complete": complete,
        "status": last,
    }


def tap_first_result():
    """点结果区第一个海报/条目（避开侧栏源名）。"""
    ns = nodes_now()
    # 优先点带 ivThumb / mItemFrame 的
    for n in ns:
        rid = n.get("id") or ""
        if "ivThumb" in rid or "mItemFrame" in rid:
            if n["cx"] > 280:  # 避开左侧源列表
                tap_node(n)
                time.sleep(1.2)
                return True
    # 次选：右侧较大的可点节点
    cands = [
        n
        for n in ns
        if n.get("clickable")
        and n["cx"] > 400
        and n["cy"] > 180
        and (n["bounds"][2] - n["bounds"][0]) > 80
    ]
    if not cands:
        return False
    cands.sort(key=lambda n: (n["cy"], n["cx"]))
    tap_node(cands[0])
    time.sleep(1.2)
    return True


def tap_play_button():
    ns = nodes_now()
    for label in ("立即播放", "播放", "第1集", "第01集", "01", "1"):
        n = find(ns, text=label) or find(ns, contains=label)
        if n and n["cy"] > 200:
            tap_node(n)
            time.sleep(0.8)
            return True
    # 点右侧选集区第一个可点
    for n in ns:
        t = n.get("text") or ""
        if re.match(r"^第?\d+集?$", t) or t in ("正片", "HD", "蓝光"):
            tap_node(n)
            time.sleep(0.8)
            return True
    return False


def detect_play_state(ns=None):
    ns = ns or nodes_now()
    blob = " ".join(texts(ns))
    focus = ""
    try:
        focus = adb("shell", "dumpsys", "window", "windows")
    except Exception:
        pass
    # Activity hint
    playing_activity = any(
        x in focus
        for x in ("PlayActivity", "PlayerActivity", "DetailActivity", "FastSearchActivity")
    )
    bad = any(h in blob for h in PLAY_BAD_HINTS)
    good = any(h in blob for h in PLAY_OK_HINTS)
    # Exo/IJK surface often has little text; treat PlayActivity + no error as ok after wait
    return {"blob": blob[:200], "bad": bad, "good": good, "focus_playish": "Play" in focus}


def try_play():
    """点第一条 → 进详情/播放 → 判断可否播。"""
    t0 = time.time()
    if not tap_first_result():
        return {
            "play_ok": False,
            "play_ms": int((time.time() - t0) * 1000),
            "play_note": "no_result_click",
        }
    time.sleep(0.8)
    tap_play_button()
    play_ok = False
    note = "timeout"
    while time.time() - t0 < PLAY_WAIT:
        st = detect_play_state()
        if st["bad"]:
            note = "error_ui:" + st["blob"][:60]
            play_ok = False
            break
        if st["good"]:
            note = "ui_playing"
            play_ok = True
            break
        # 进入播放页且无错误文案，持续 >4s 视为可播
        if st["focus_playish"] and (time.time() - t0) > 5 and not st["bad"]:
            note = "play_activity_ok"
            play_ok = True
            break
        time.sleep(0.8)
    ms = int((time.time() - t0) * 1000)
    # 最后再判一次
    if not play_ok:
        st = detect_play_state()
        if st["good"] or (st["focus_playish"] and not st["bad"]):
            play_ok = True
            note = "late_ok"
        elif st["bad"]:
            note = "error_ui"
    return {"play_ok": play_ok, "play_ms": ms, "play_note": note}


def load_sites():
    cfg = json.loads((ROOT / "tvbox-merged.json").read_text(encoding="utf-8"))
    return [
        {"key": s.get("key"), "name": s.get("name"), "api": s.get("api")}
        for s in cfg.get("sites") or []
        if s.get("searchable", 1) and s.get("name")
    ]


def _is_infra_fail(row) -> bool:
    reason = str(row.get("flag_reason") or "")
    note = " ".join(
        str((row.get("by_kw") or {}).get(k, {}).get("play_note") or "")
        for k in KEYWORDS
    )
    blob = reason + " " + note
    return any(
        x in blob
        for x in (
            "adb fail",
            "dump_ui",
            "null root",
            "无指定搜索源: []",
            "daemon",
            "exception",
            "UiTestAutomationBridge",
        )
    )


def load_done_keys(progress):
    """只跳过真正测完的源；adb/UI 基建失败的不算完成，要重测。"""
    done = set()
    for row in progress.get("sites") or []:
        if row.get("finished") and not _is_infra_fail(row):
            # 至少有一次真实 search_ms 才算有效
            by = row.get("by_kw") or {}
            if any((by.get(k) or {}).get("search_ms") is not None for k in KEYWORDS):
                done.add(row.get("name"))
    return done


def export_reports(sites_result):
    # CSV
    fields = [
        "name",
        "flag",
        "kw",
        "search_ok",
        "search_ms",
        "results",
        "play_ok",
        "play_ms",
        "play_note",
    ]
    with OUT_CSV.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for s in sites_result:
            for kw, r in (s.get("by_kw") or {}).items():
                w.writerow(
                    {
                        "name": s["name"],
                        "flag": s.get("flag") or "",
                        "kw": kw,
                        "search_ok": r.get("search_ok"),
                        "search_ms": r.get("search_ms"),
                        "results": r.get("results"),
                        "play_ok": r.get("play_ok"),
                        "play_ms": r.get("play_ms"),
                        "play_note": r.get("play_note") or "",
                    }
                )

    # XLSX
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Font, PatternFill

        wb = Workbook()
        ws = wb.active
        ws.title = "deep"
        ws.append(fields)
        red = PatternFill("solid", fgColor="FFC7CE")
        green = PatternFill("solid", fgColor="C6EFCE")
        yellow = PatternFill("solid", fgColor="FFEB9C")
        for s in sites_result:
            for kw, r in (s.get("by_kw") or {}).items():
                row = [
                    s["name"],
                    s.get("flag") or "",
                    kw,
                    r.get("search_ok"),
                    r.get("search_ms"),
                    r.get("results"),
                    r.get("play_ok"),
                    r.get("play_ms"),
                    r.get("play_note") or "",
                ]
                ws.append(row)
                fill = None
                if s.get("flag") == "问题源":
                    fill = red
                elif r.get("search_ok") and r.get("play_ok"):
                    fill = green
                elif r.get("search_ok") and not r.get("play_ok"):
                    fill = yellow
                if fill:
                    for cell in ws[ws.max_row]:
                        cell.fill = fill
        # summary sheet
        ws2 = wb.create_sheet("问题源")
        ws2.append(["name", "reason"])
        for s in sites_result:
            if s.get("flag") == "问题源":
                ws2.append([s["name"], s.get("flag_reason") or ""])
                ws2[ws2.max_row][0].font = Font(color="9C0006")
        wb.save(OUT_XLSX)
        xlsx_ok = True
    except Exception as e:
        print("xlsx skip:", e, flush=True)
        xlsx_ok = False

    # HTML
    problem = [s for s in sites_result if s.get("flag") == "问题源"]
    ok_sites = [s for s in sites_result if s.get("flag") != "问题源"]
    rows_html = []
    for s in sites_result:
        cells = [f"<td><b>{html_esc(s['name'])}</b></td>", f"<td class='flag'>{html_esc(s.get('flag') or '正常')}</td>"]
        for kw in KEYWORDS:
            r = (s.get("by_kw") or {}).get(kw) or {}
            so = r.get("search_ok")
            po = r.get("play_ok")
            cls = "bad"
            if so and po:
                cls = "good"
            elif so and not po:
                cls = "warn"
            cells.append(
                "<td class='%s'>搜%s %sms n=%s<br/>播%s %sms<br/><small>%s</small></td>"
                % (
                    cls,
                    "✓" if so else "✗",
                    r.get("search_ms") or "—",
                    r.get("results") if r.get("results") is not None else "—",
                    "✓" if po else "✗",
                    r.get("play_ms") or "—",
                    html_esc((r.get("play_note") or "")[:40]),
                )
            )
        rows_html.append("<tr class='%s'>%s</tr>" % ("problem" if s.get("flag") == "问题源" else "", "".join(cells)))

    html = f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"/>
<title>MuMu 深度测报告</title>
<style>
body{{font-family:"Segoe UI","Microsoft YaHei",sans-serif;background:#0f1419;color:#e7eef7;margin:0;padding:24px}}
h1{{margin:0 0 8px}} .sub{{color:#8b9bb0;margin-bottom:20px}}
.cards{{display:flex;gap:12px;flex-wrap:wrap;margin-bottom:20px}}
.card{{background:#1a222d;border:1px solid #2a3544;border-radius:12px;padding:14px 18px;min-width:140px}}
.card b{{font-size:22px;display:block}}
table{{border-collapse:collapse;width:100%;font-size:13px}}
th,td{{border:1px solid #2a3544;padding:8px;vertical-align:top}}
th{{background:#1a222d;position:sticky;top:0}}
tr.problem{{outline:1px solid #f07178}}
.good{{background:#143028}} .warn{{background:#3a2e14}} .bad{{background:#3a181c}}
.flag{{white-space:nowrap}}
a{{color:#3d9cfd}}
</style></head><body>
<h1>MuMu 深度测报告</h1>
<p class="sub">清缓存后 · 指定搜索源逐个 · 关键词：{" / ".join(KEYWORDS)} · {datetime.now().strftime("%Y-%m-%d %H:%M")}</p>
<div class="cards">
  <div class="card"><span>源数</span><b>{len(sites_result)}</b></div>
  <div class="card"><span>问题源</span><b style="color:#f07178">{len(problem)}</b></div>
  <div class="card"><span>可用源</span><b style="color:#3ecf8e">{len(ok_sites)}</b></div>
</div>
<p>下载：<a href="mumu_deep.csv">CSV</a>
{" · <a href='mumu_deep.xlsx'>Excel</a>" if xlsx_ok else ""}
 · <a href="mumu_deep.json">JSON</a></p>
<h2>问题源（三词均搜不到或均无法播放）</h2>
<ul>{"".join(f"<li><b>{html_esc(s['name'])}</b> — {html_esc(s.get('flag_reason') or '')}</li>" for s in problem) or "<li>无</li>"}</ul>
<h2>明细</h2>
<table>
<thead><tr><th>源</th><th>标记</th>{"".join(f"<th>{html_esc(k)}</th>" for k in KEYWORDS)}</tr></thead>
<tbody>
{"".join(rows_html)}
</tbody></table>
</body></html>
"""
    OUT_HTML.write_text(html, encoding="utf-8")
    return xlsx_ok


def html_esc(s):
    return (
        str(s)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def classify_site(by_kw: dict):
    """三词都搜不到，或（有搜到的词全部不能播 / 全无搜到）→ 问题源。"""
    rows = [by_kw.get(k) or {} for k in KEYWORDS]
    any_search = any(r.get("search_ok") for r in rows)
    if not any_search:
        return "问题源", "三词均无搜索结果"
    # 对有结果的词，是否都能播
    playable_tries = [r for r in rows if r.get("search_ok")]
    if playable_tries and not any(r.get("play_ok") for r in playable_tries):
        return "问题源", "有搜索结果但均无法播放"
    # 用户要求：三个搜索都没有搜出来或者无法播放
    # 解读为：每个词要么搜不到要么无法播 → 全部失败
    all_fail = all((not r.get("search_ok")) or (not r.get("play_ok")) for r in rows)
    if all_fail:
        return "问题源", "三词均搜索失败或无法播放"
    return "", ""


def main():
    print("MuMu deep bench start", flush=True)
    if not adb_healthy():
        print("adb unhealthy, restarting...", flush=True)
        restart_adb()
    ensure_env()
    try:
        clear_cache_ui()
    except Exception as e:
        print("clear_cache warn, restart adb:", e, flush=True)
        restart_adb()
        ensure_env()
        clear_cache_ui()

    sites = load_sites()
    progress = {"sites": [], "keyword": KEYWORDS}
    if PROGRESS.exists():
        try:
            progress = json.loads(PROGRESS.read_text(encoding="utf-8"))
        except Exception:
            pass
    done = load_done_keys(progress)
    # rebuild map — drop unfinished/adb-failed so they can be overwritten
    by_name = {}
    for s in progress.get("sites") or []:
        n = s.get("name")
        if n in done:
            by_name[n] = s

    open_search_page()
    total = len(sites)
    for i, site in enumerate(sites, 1):
        name = site["name"]
        if name in done and by_name.get(name, {}).get("finished"):
            print(f"skip done {name}", flush=True)
            continue
        print(f"\n=== [{i}/{total}] {name} ===", flush=True)
        row = {"name": name, "key": site.get("key"), "api": site.get("api"), "by_kw": {}, "finished": False}
        try:
            if not adb_healthy():
                restart_adb()
            time.sleep(0.6)
            open_search_page()
            if not select_only_source(name):
                # retry once after adb bounce
                restart_adb()
                open_search_page()
                if not select_only_source(name):
                    for kw in KEYWORDS:
                        row["by_kw"][kw] = {
                            "search_ok": False,
                            "search_ms": None,
                            "results": 0,
                            "play_ok": False,
                            "play_ms": None,
                            "play_note": "select_failed",
                        }
                    row["flag"], row["flag_reason"] = "问题源", "无法勾选该搜索源"
                    row["finished"] = True
                    by_name[name] = row
                    progress["sites"] = list(by_name.values())
                    save_progress(progress)
                    continue

            for kw in KEYWORDS:
                print(f"  -> {kw}", flush=True)
                back_to_search_input()
                sres = wait_search(kw)
                print(
                    f"     search ok={sres['search_ok']} n={sres['results']} {sres['search_ms']}ms",
                    flush=True,
                )
                if not sres["search_ok"]:
                    row["by_kw"][kw] = {
                        **sres,
                        "play_ok": False,
                        "play_ms": None,
                        "play_note": "no_search",
                    }
                    screenshot(SHOT / f"{i:02d}_{bare(name)}_{kw[:4]}_nosearch.png")
                    continue
                pres = try_play()
                print(
                    f"     play ok={pres['play_ok']} {pres['play_ms']}ms {pres['play_note']}",
                    flush=True,
                )
                screenshot(SHOT / f"{i:02d}_{bare(name)}_{kw[:4]}_play.png")
                row["by_kw"][kw] = {**sres, **pres}
                back_to_search_input()

            row["flag"], row["flag_reason"] = classify_site(row["by_kw"])
            row["finished"] = True
        except Exception as e:
            print("  ERR", e, flush=True)
            msg = str(e)[:160]
            # adb/UI 抖动：不标记 finished，下次可续跑
            transient = any(
                x in msg
                for x in ("adb fail", "daemon", "UiTestAutomation", "null root", "device offline")
            )
            row["flag"] = "问题源" if not transient else ""
            row["flag_reason"] = msg
            row["finished"] = not transient
            for kw in KEYWORDS:
                row["by_kw"].setdefault(
                    kw,
                    {
                        "search_ok": False,
                        "search_ms": None,
                        "results": 0,
                        "play_ok": False,
                        "play_ms": None,
                        "play_note": "exception",
                    },
                )
            if transient:
                try:
                    restart_adb()
                except Exception:
                    pass

        by_name[name] = row
        progress["sites"] = list(by_name.values())
        save_progress(progress)
        OUT_JSON.write_text(json.dumps(progress, ensure_ascii=False, indent=2), encoding="utf-8")

    # order by config
    ordered = []
    for s in sites:
        ordered.append(by_name.get(s["name"]) or {"name": s["name"], "by_kw": {}, "flag": "问题源", "flag_reason": "missing"})

    OUT_JSON.write_text(
        json.dumps({"keywords": KEYWORDS, "sites": ordered, "ts": time.time()}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    xlsx_ok = export_reports(ordered)
    prob = sum(1 for s in ordered if s.get("flag") == "问题源")
    print(f"\nDONE sites={len(ordered)} problem={prob}", flush=True)
    print("HTML", OUT_HTML, flush=True)
    print("CSV", OUT_CSV, flush=True)
    if xlsx_ok:
        print("XLSX", OUT_XLSX, flush=True)


if __name__ == "__main__":
    main()
