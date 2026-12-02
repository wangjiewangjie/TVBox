# -*- coding: utf-8 -*-
"""Lenient decoder/parser for TVBox-style config payloads."""
import binascii, gzip, io, json, re, zlib


def maybe_hex(b):
    s = b.strip()
    if len(s) > 200 and re.fullmatch(rb"[0-9a-fA-F\s]+", s):
        try:
            return binascii.unhexlify(re.sub(rb"\s+", b"", s))
        except Exception:
            return b
    return b


def maybe_gunzip(b):
    for fn in (gzip.decompress, zlib.decompress):
        try:
            out = fn(b)
            if out[:1] in (b"{", b"[") or out[:2] == b"\x1f\x8b":
                return out
        except Exception:
            pass
    return b


def decode(b):
    b = b.lstrip(b"\xef\xbb\xbf")
    b = maybe_hex(b)
    b = maybe_gunzip(b)
    b = maybe_hex(b)
    for enc in ("utf-8", "gb18030", "utf-16"):
        try:
            return b.decode(enc)
        except Exception:
            continue
    return b.decode("utf-8", "replace")


def strip_comments(s):
    out = []
    i, n = 0, len(s)
    in_str = False
    quote = ""
    while i < n:
        c = s[i]
        if in_str:
            out.append(c)
            if c == "\\" and i + 1 < n:
                out.append(s[i + 1])
                i += 2
                continue
            if c == quote:
                in_str = False
            i += 1
            continue
        if c in "\"'":
            in_str, quote = True, c
            out.append(c)
            i += 1
            continue
        if c == "/" and i + 1 < n and s[i + 1] == "/":
            j = s.find("\n", i)
            i = n if j < 0 else j
            continue
        if c == "/" and i + 1 < n and s[i + 1] == "*":
            j = s.find("*/", i + 2)
            i = n if j < 0 else j + 2
            continue
        out.append(c)
        i += 1
    return "".join(out)


def strip_trailing_commas(s):
    out = []
    in_str = False
    quote = ""
    i, n = 0, len(s)
    while i < n:
        c = s[i]
        if in_str:
            out.append(c)
            if c == "\\" and i + 1 < n:
                out.append(s[i + 1])
                i += 2
                continue
            if c == quote:
                in_str = False
            i += 1
            continue
        if c in "\"'":
            in_str, quote = True, c
            out.append(c)
            i += 1
            continue
        if c == ",":
            j = i + 1
            while j < n and s[j] in " \t\r\n":
                j += 1
            if j < n and s[j] in "}]":
                i += 1
                continue
        out.append(c)
        i += 1
    return "".join(out)


def strip_hash_lines(s):
    out = []
    i, n = 0, len(s)
    in_str = False
    while i < n:
        c = s[i]
        if in_str:
            out.append(c)
            if c == "\\" and i + 1 < n:
                out.append(s[i + 1]); i += 2; continue
            if c in "\"'":
                in_str = False
            i += 1
            continue
        if c in "\"'":
            in_str = True; out.append(c); i += 1; continue
        if c == "\n":
            out.append(c); i += 1
            j = i
            while j < n and s[j] in " \t":
                j += 1
            if j + 1 < n and s[j] == "#":
                k = s.find("\n", j)
                i = n if k < 0 else k
            continue
        out.append(c); i += 1
    return "".join(out)


def quote_bare_key_vals(s):
    return re.sub(r'("key"\s*:\s*)(?![\s"\[\{\-0-9tfn])([^,}\]\r\n]+?)(\s*[,}\]])', r'\1"\2"\3', s)


def parse(b):
    txt = decode(b)
    stages = [
        lambda s: s,
        strip_comments,
        strip_hash_lines,
        quote_bare_key_vals,
        strip_trailing_commas,
        lambda s: strip_trailing_commas(strip_comments(s)),
    ]
    for fn in stages:
        try:
            txt = fn(txt)
        except Exception:
            continue
        try:
            return json.loads(txt, strict=False), "json"
        except Exception:
            continue
    raise ValueError("unparseable: %s" % txt[:120].replace("\n", " "))
