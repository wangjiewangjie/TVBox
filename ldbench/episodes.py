"""按开测时核实的正片进度选择剧集。卡片上的更新数仅用于排序。"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass

from .bridge import find


@dataclass(frozen=True)
class Target:
    category: str
    word: str
    number: int | None
    title_pattern: str
    years: tuple[str, ...] = ("2026",)
    min_seconds: int = 600
    season: str = ""

    @property
    def label(self):
        part = f"第{self.number}集" if self.number is not None else "正片"
        return f"{self.category} · {self.word}{self.season} {part}"

    def title_matches(self, title):
        return bool(re.fullmatch(self.title_pattern, clean_title(title), re.I))

    def detail_matches(self, ns):
        name, year = find(ns, "tvName"), find(ns, "tvYear")
        if not name or not self.title_matches(name.text):
            return False
        years = set(re.findall(r"(?:19|20)\d{2}", year.text if year else ""))
        if years and not years.intersection(self.years):
            return False
        if self.word == "双城记":
            # 同名老电影和国内节目都可能排在搜索页第一项。
            area, kind = find(ns, "tvArea"), find(ns, "tvType")
            if kind and re.search("电影|综艺|纪录片|解说", kind.text):
                return False
            if area and re.search("大陆|中国|台湾|香港", area.text):
                return False
            return "2026" in years or "2026" in name.text or bool(
                area and "英国" in area.text and "季" in name.text
            )
        return True

    def part_matches(self, label):
        if self.number is not None:
            return episode_number(label) == self.number
        # 电影线路可能只给画质标签。仍须在全屏复核片名与正片片长。
        part = clean_title(label)
        return self.title_matches(part) or bool(re.fullmatch(
            r"(?:正片|高清|超清|蓝光|完整版|国语|普通话|中字|国配|中英双字|"
            r"2160P|1080P|720P|4K|高清版|HD|BD|DVD|第?0?1集?|播放)+",
            part, re.I,
        ))

    def player_matches(self, text, title):
        # 全屏标题包括剧名及所选集，不允许只用尾部数字命中。
        if not title or not self.title_matches(title):
            return False
        head = re.sub(r"\s+", "", title)
        full = re.sub(r"\s+", "", text)
        if not full.startswith(head):
            return False
        tail = full[len(head):].lstrip("·|-｜：:")
        return (self.number is None and not tail) or self.part_matches(tail)


# 此处与队列标识绑定，更新集号或剧名后会形成新的进度库。
AS_OF = "2026-12-29 上午"
TARGETS = {
    t.word: t
    for t in (
        Target("国产剧", "新聊斋", 31, r"新聊斋(?:2026)?"),
        Target("美剧", "艾米丽在巴黎", 10, r"艾米丽在巴黎(?:第?[六6]季|S0?6)(?:2026)?",
               season="第六季"),
        Target("英剧", "双城记", 4, r"双城记(?:2026)?(?:第?[一1]季|S0?1|ATaleofTwoCities)?"),
        Target("动画", "凡人修仙传", 206, r"凡人修仙传(?:2020|年番[四4]?|慕兰之战)?",
               ("2020", "2026")),
    )
}

# 对照组用不同片名，长片设保守的时长下限，排除预告及短解说。
ALTERNATES = {
    t.word: t
    for t in (
        Target("国产剧", "狂飙", 39, r"狂飙(?:2023)?", ("2023",), 1800),
        Target("美剧", "怪奇物语", 8, r"怪奇物语(?:第?[五5]季|S0?5)(?:2025)?",
               ("2025", "2026"), 6000, "第五季"),
        Target("电影", "哪吒之魔童闹海", None, r"哪吒(?:2)?之魔童闹海(?:2025)?",
               ("2025",), 7200),
        Target("动画", "仙逆", 173, r"仙逆(?:2023|年番[三3]?|第[四4]季)?",
               ("2023", "2024", "2025", "2026"), 900),
    )
}


def clean_title(text):
    return re.sub(r"[\s·（）()：:\-]", "", text).removesuffix("海报")


def episode_number(label):
    # 集号必须是完整正片标签，拒绝预告、解说、日期、合辑及“第31集预告”等。
    match = re.fullmatch(
        r"(?:第|EP?|Episode)?0*(\d{1,3})(?:集|话|期)?(?:大结局|完结|END)?",
        re.sub(r"[\s（）()]", "", label),
        re.I,
    )
    return int(match[1]) if match else None


def matching_hits(ns, target):
    notes = [n for n in ns if n.rid == "tvNote"]
    hits = []
    for node in ns:
        if node.rid != "tvName" or not target.title_matches(node.text):
            continue
        x, y = node.center
        note = next((n.text for n in notes if 0 < y - n.center[1] < 60
                     and abs(x - n.center[0]) < 90), "")
        if re.search("预告|解说|花絮|预览|片段|特辑|抢先版", note):
            continue
        score = 5 if target.number and re.search(rf"(?<!\d)0*{target.number}\s*[集话]", note) else 0
        score += 3 if any(y in node.text for y in target.years) else 0
        score += 2 if "英国" in note or "第一季" in node.text else 0
        if re.search("正片|HD|电影|期全|中字", note, re.I):
            score += 4 if target.number is None else -4
        hits.append((score, node))
    return [n for _, n in sorted(hits, key=lambda pair: -pair[0])]


def episode_page(ns, number):
    row = find(ns, "mSeriesGroupView")
    pages = []
    if row:
        for n in ns:
            x, y = n.center
            if n.rid != "tvSeriesFlag" or not (
                row.rect[0] <= x < row.rect[2] and row.rect[1] <= y < row.rect[3]
            ):
                continue
            match = re.fullmatch(r"\s*(\d+)\s*[-~至]\s*(\d+)\s*", n.text)
            if match:
                a, b = sorted(map(int, match.groups()))
                pages.append((a <= number <= b, b, n))
    # 页码按条目计数，含花絮时与集号并不一致。最终仍须读到准确的集名。
    return max(pages, key=lambda item: item[:2])[2] if pages else None


def locate_episode(session, ns, target):
    """正序、倒序均保留用户设置。分页后在剧集区内滑动。"""
    page = episode_page(ns, target.number) if target.number is not None else None
    if page:
        session.b.tap(page)
        time.sleep(0.45)
        ns = session.ui()
    seen = set()
    for _ in range(9):
        session.check()
        eps = [n for n in ns if n.rid == "tvSeries"]
        for ep in eps:
            if target.part_matches(ep.text):
                return ns, ep
        if target.number is None:
            break
        visible = tuple(n.text for n in eps)
        grid = find(ns, "mGridView")
        if not grid or not grid.scrollable or visible in seen:
            break
        seen.add(visible)
        nums = [num for n in eps if (num := episode_number(n.text)) is not None]
        sort = find(ns, "mSeriesSortTv")
        descending = nums[-1] < nums[0] if len(nums) > 1 else bool(sort and sort.text == "倒序")
        forward = not nums or target.number > max(nums)
        top, bottom = grid.rect[1] + 9, grid.rect[3] - 10
        x = grid.center[0]
        start, end = (bottom, top) if forward != descending else (top, bottom)
        session.b.shell("input", "swipe", x, start, x, end, 160)
        time.sleep(0.7)
        ns = session.ui()
    return ns, None
