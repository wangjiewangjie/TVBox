# -*- coding: utf-8 -*-
"""MuMu/adb helpers for TVBox UI automation."""
import re
import subprocess
import time
from pathlib import Path

ADB = r"C:\Code\HBuilderX\plugins\launcher-tools\tools\adbs\adb.exe"
SERIAL = "emulator-5554"
PKG = "com.github.tvbox.osc.jun"
ROOT = Path(__file__).resolve().parent.parent
UI = Path(__file__).resolve().parent / "mumu_ui_live.xml"


def _adb_raw(args, timeout=60, with_serial=True):
    cmd = [ADB] + (["-s", SERIAL] if with_serial else []) + list(args)
    p = subprocess.run(cmd, capture_output=True, timeout=timeout)
    out = (p.stdout or b"").decode("utf-8", "replace")
    err = (p.stderr or b"").decode("utf-8", "replace")
    return p.returncode, out, err


def adb_restart():
    _adb_raw(["kill-server"], timeout=20, with_serial=False)
    time.sleep(1.0)
    _adb_raw(["start-server"], timeout=30, with_serial=False)
    time.sleep(1.0)
    _adb_raw(["wait-for-device"], timeout=40, with_serial=True)


def adb(*args, timeout=60):
    code, out, err = _adb_raw(list(args), timeout=timeout)
    if code != 0 and err:
        # one recovery attempt for daemon / device glitches
        low = err.lower()
        if any(
            x in low
            for x in (
                "daemon",
                "offline",
                "device not found",
                "error: closed",
                "connection reset",
                "failed to get feat",
            )
        ):
            try:
                adb_restart()
            except Exception:
                pass
            code, out, err = _adb_raw(list(args), timeout=timeout)
        if code != 0 and err:
            raise RuntimeError("adb fail: " + err.strip()[:300])
    return out


def dump_ui():
    last_err = None
    for attempt in range(3):
        try:
            adb("shell", "uiautomator", "dump", "/sdcard/ui.xml")
            adb("pull", "/sdcard/ui.xml", str(UI))
            txt = UI.read_text(encoding="utf-8")
            if "null root node" in txt or len(txt) < 50:
                raise RuntimeError("empty/null ui dump")
            return txt
        except Exception as e:
            last_err = e
            time.sleep(0.8 + attempt)
            try:
                adb_restart()
            except Exception:
                pass
    raise RuntimeError("dump_ui fail: " + str(last_err)[:200])


def parse_nodes(xml):
    nodes = []
    for m in re.finditer(r"<node\b([^>]*)/?>", xml):
        attrs = dict(re.findall(r'([\w\-]+)="([^"]*)"', m.group(1)))
        b = attrs.get("bounds") or ""
        mm = re.match(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", b)
        if not mm:
            continue
        x1, y1, x2, y2 = map(int, mm.groups())
        nodes.append(
            {
                "text": attrs.get("text") or "",
                "id": attrs.get("resource-id") or "",
                "desc": attrs.get("content-desc") or "",
                "cls": attrs.get("class") or "",
                "clickable": attrs.get("clickable") == "true",
                "cx": (x1 + x2) // 2,
                "cy": (y1 + y2) // 2,
                "bounds": (x1, y1, x2, y2),
            }
        )
    return nodes


def tap(x, y):
    adb("shell", "input", "tap", str(x), str(y))


def tap_node(n):
    tap(n["cx"], n["cy"])


def find(nodes, *, text=None, rid=None, contains=None):
    for n in nodes:
        if rid and rid in n["id"]:
            return n
        if text is not None and n["text"] == text:
            return n
        if contains and contains in (n["text"] + n["desc"]):
            return n
    return None


def input_text(s):
    # clear + type; for Chinese use adb keyboard or broadcast
    adb("shell", "input", "text", s.replace(" ", "%s"))


def input_chinese(s):
    # MuMu often supports am broadcast or just paste via cmd
    # Use `adb shell input text` only for ascii; for zh push via clipper if available
    # Fallback: use `adb shell am broadcast -a ADB_INPUT_TEXT --es msg`
    try:
        adb(
            "shell",
            "am",
            "broadcast",
            "-a",
            "ADB_INPUT_TEXT",
            "--es",
            "msg",
            s,
        )
        return
    except Exception:
        pass
    # last resort: write file and hope IME; use keyevents for ascii only
    # Encode as URL and use intent to search activity if possible
    adb("shell", "input", "text", urllib_quote_ascii(s))


def urllib_quote_ascii(s):
    import urllib.parse

    # if non-ascii, use percent for input? won't work for input text
    try:
        s.encode("ascii")
        return s.replace(" ", "%s")
    except Exception:
        return urllib.parse.quote(s)


def screenshot(path):
    adb("shell", "screencap", "-p", "/sdcard/screen.png")
    adb("pull", "/sdcard/screen.png", str(path))


def main_dump():
    xml = dump_ui()
    nodes = parse_nodes(xml)
    for n in nodes:
        if n["text"] or "tv" in n["id"]:
            print(n["text"][:40], n["id"].split("/")[-1], n["cx"], n["cy"], n["clickable"])


if __name__ == "__main__":
    main_dump()
