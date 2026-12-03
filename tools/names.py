# -*- coding: utf-8 -*-
"""Name normalisation helpers: strip emoji/decorations, derive site keys from names."""
import re

EMOJI = re.compile(
    "[\U0001F000-\U0001F0FF\U0001F100-\U0001F1FF\U0001F200-\U0001F2FF"
    "\U0001F300-\U0001F5FF\U0001F600-\U0001F64F\U0001F650-\U0001F67F"
    "\U0001F680-\U0001F6FF\U0001F700-\U0001F77F\U0001F780-\U0001F7FF"
    "\U0001F800-\U0001F8FF\U0001F900-\U0001F9FF\U0001FA00-\U0001FAFF"
    "\U00002600-\U000026FF\U00002700-\U000027BF\U00002B00-\U00002BFF"
    "\U00002300-\U000023FF\U00002190-\U000021FF"
    "\U0000FE00-\U0000FE0F\U0000200D\U000020E3\U0000200B-\U0000200F"
    "\U00003030\U0000303D\U00003297\U00003299"
    "\U000000A9\U000000AE\U00002122"
    "]+")
EDGE = " \t\u3000·•-—–|┃｜【】[]()（）<>《》\"'“”‘’、,，"


TLD = re.compile(r"\.(com|cc|top|xyz|net|cn|vip|me|tv|io|org|site|club|live|fun|app|cf|ml|ga|tk|us|co|info|pro|biz)\b", re.I)
URL = re.compile(r"https?://\S+", re.I)
ENGINE = re.compile(r"\s+(js|py|jar|v2|app|tvbox)$", re.I)


def clean_name(s):
    s = EMOJI.sub("", str(s or ""))
    s = URL.sub(" ", s)
    for ch in "┃｜|【】[]()（）<>《》":
        s = s.replace(ch, " ")
    s = TLD.sub(" ", s)
    s = re.sub(r"[:：]\s*$", "", s)
    s = re.sub(r"\s+", " ", s).strip()
    s = s.strip(EDGE).strip()
    s = s.strip(",，、:：;；.。").strip()
    prev = None
    while prev != s:                     # drop trailing engine markers like " js"
        prev = s
        s = ENGINE.sub("", s).strip(EDGE).strip()
    return re.sub(r"\s+", "", s)


def make_key(name):
    k = re.sub(r"[\s\-—–_·•|┃｜【】\[\]()（）<>《》\"'“”‘’、,，.。:：;；/\\]+", "", name or "")
    return k or "站点"
