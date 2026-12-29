"""一份无插件的直连配置，按关键词搜索，再逐个选择左侧来源。"""

from __future__ import annotations

import json
import re
import time
from urllib.parse import urlsplit

from .bridge import Bridge, DeviceError, find
from .episodes import matching_hits
from .flow import Interrupted, PageTimeout, Session, address, pick_result
from .store import LABELS, Store, load_only, words


def recheck_store(batch, profile):
    """从已完成的聚合快照选出全程未命中的站点，保留原始测试队列。"""
    rows = batch.rows()
    if not batch.aggregate or any(
        r["count"] != r["total"] for r in rows if r["mark"] != "exclude"
    ):
        raise ValueError("请先完成对应的聚合队列")
    sites = [
        batch.sites[r["index"]]
        for r in rows
        if r["mark"] != "exclude"
        and all(
            j.get("search_title")
            and not j.get("matched")
            and j["status"] in ("no_match", "review")
            for j in r["jobs"]
        )
    ]
    if not sites:
        raise ValueError("当前聚合队列没有需要单独复核的未命中站点")
    return Store(
        {**batch.cfg, "sites": sites},
        batch.plan[0],
        directory=batch.folder.parent,
        rounds=len(batch.plan[0]),
        profile=[*profile, batch.key],
        recheck=True,
    )


def select_sites(cfg, limit, blocked=()):
    if limit <= 0:
        raise ValueError("聚合站点数必须大于零")
    sites, hosts, names = [], set(), set()
    for site in cfg["sites"]:
        if site.get("type") != 1 or not all(words(site)):
            continue
        u = urlsplit(site["api"])
        name = site["name"].strip()
        if (
            name in blocked
            or name in names
            or name == "全部"
            or u.scheme != "https"
            or not u.hostname
            or u.hostname in hosts
            or u.query
            or u.username
            or u.password
            or u.fragment
            or "/provide/vod" not in u.path
            or any(k in site for k in ("jar", "ext", "playUrl", "playurl"))
        ):
            continue
        sites.append(site)
        names.add(name)
        hosts.add(u.hostname)
    if len(sites) < limit:
        raise ValueError(f"可用的独立直连接口仅 {len(sites)} 个")
    # 优先用明确启用快速搜索且没有线路后缀的标准接口作为首页。
    home = next(
        (
            s
            for s in sites
            if s.get("quickSearch")
            and urlsplit(s["api"]).path.rstrip("/") == "/api.php/provide/vod"
        ),
        sites[0],
    )
    sites.remove(home)
    return {"spider": "", "sites": [home, *sites[: limit - 1]]}


def on_results(nodes, word):
    title = find(nodes, "mSearchTitle")
    return bool(
        title
        and any(
            n.rid == "tvSearchWord"
            and n.text.strip() == word
            and n.center[1] < title.rect[3]
            for n in nodes
        )
    )


def search_complete(nodes, expected):
    title = find(nodes, "mSearchTitle")
    counts = re.search(r"(\d+)\s*/\s*(\d+)", title.text) if title else None
    return bool(
        counts and "完成" in title.text and int(counts[1]) == int(counts[2]) == expected
    )


def source_tabs(nodes):
    title = find(nodes, "mSearchTitle")
    if not title:
        return []
    return sorted(
        (
            n
            for n in nodes
            if n.rid == "tvSearchWord"
            and n.center[0] <= title.rect[2]
            and n.center[1] >= title.rect[3]
        ),
        key=lambda n: n.center[1],
    )


def filtered(nodes, word, name):
    # “全部”页可能有同名影片，只有结果卡片全部标明同一来源才允许点选。
    sources = {n.text.strip() for n in nodes if n.rid == "tvSite"}
    return on_results(nodes, word) and sources == {name} and bool(find(nodes, "tvName"))


class AggregateSession(Session):
    def load_batch(self, cfg):
        if not self.b.forward:
            self.b.launch()
            self.b.bind(self.feed.port)
            time.sleep(1.5)
        self.home()
        url, read = self.feed.publish_config(self.b.reverse, cfg)
        self.set_config(url)
        if not read.wait(12):
            raise DeviceError("未收到聚合配置请求")
        names = {s["name"].strip() for s in cfg["sites"]}
        self.wait(
            lambda n: (
                find(n, "tvSetting")
                and find(n, "tvName")
                and find(n, "tvName").text.strip() in names
            ),
            50,
        )
        self.report(f"聚合配置已读 · {len(names)} 站 · GET {self.feed.reads}")

    def search(self, word, count):
        ns = self.home()
        search = find(ns, "tvSearch")
        if not search:
            raise DeviceError("未找到搜索入口")
        self.b.tap(search)
        time.sleep(1)
        ns = self.ui()
        chosen = next(
            (n for n in ns if n.rid == "tvSearchWord" and n.text == word), None
        )
        started = time.monotonic()
        self.report(("单源搜索 " if count == 1 else "聚合搜索 ") + word)
        if chosen:
            self.b.tap(chosen)
        else:
            try:
                self.b.action("search", word=word)
            except DeviceError:
                time.sleep(1)
                if not on_results(self.ui(), word):
                    self.b.action("search", word=word)
        ns = self.wait(lambda n: on_results(n, word), 14)
        limit = 30 if count == 1 else 75
        while time.monotonic() - started < limit and not search_complete(ns, count):
            self.check()
            time.sleep(0.6)
            ns = self.ui()
        time.sleep(1)
        ns = self.ui()
        if not on_results(ns, word):
            raise DeviceError("未能确认当前搜索词")
        title = find(ns, "mSearchTitle").text.replace("\n", " ")
        self.report(f"{word} · {title}")
        return ns, {
            "search_ms": round((time.monotonic() - started) * 1000),
            "search_title": title,
            "complete": search_complete(ns, count),
        }

    def back_to_results(self, word):
        for _ in range(6):
            ns = self.ui()
            if on_results(ns, word):
                return ns
            if find(ns, "tvSetting", "mSearchTitle"):
                break
            self.b.key(4)
            time.sleep(0.75)
        raise DeviceError("原搜索页已丢失，保留未测任务")

    def scroll_sources(self, tabs):
        if len(tabs) < 2:
            return
        x, y = tabs[-1].center
        self.b.shell("input", "swipe", x, y, x, tabs[len(tabs) // 3].center[1], 480)
        time.sleep(0.55)

    def check_source(self, tab, word, site, meta):
        name = site["name"].strip()
        self.report(f"筛选 {name} · {word}")
        self.b.tap(tab)
        time.sleep(0.55)
        result = {**meta, "word": word, "has_cloud": False, "filtered": False}
        try:
            ns = self.wait(lambda n: filtered(n, word, name), 4)
        except PageTimeout:
            return dict(result, status="review", note="筛选后无法确认结果来源")
        result.update(filtered=True, source=name)
        return self.play_filtered(site, ns, result)

    def play_filtered(self, site, ns, result):
        word = result["word"]
        candidates = matching_hits(ns, self.targets[word]) if self.latest else [pick_result(ns, word)]
        if not candidates or not candidates[0] or load_only(candidates[0].text):
            return dict(result, status="no_match", note="已确认来源，可见片名或季数未匹配")
        for i, hit in enumerate(candidates):
            if i:
                # 旧版电影、同名剧排在前面时回到同一来源，重新获取坐标。
                ns = self.back_to_results(word)
                if not filtered(ns, word, site["name"].strip()):
                    return dict(result, status="review", note="返回后来源未确认")
                hits = matching_hits(ns, self.targets[word])
                if i >= len(hits) or hits[i].text != hit.text:
                    return dict(result, status="review", note="返回后候选列表已变化")
                hit = hits[i]
            outcome = self.play_hit(site, hit, dict(result, matched=True, hit_title=hit.text))
            if not outcome.get("wrong_version"):
                return outcome
        return outcome

    def sweep(self, runner, idx, word, names):
        store = runner.store
        nodes, meta = self.search(word, len(names))
        if store.full:
            meta["origin"] = "分组聚合"
        pages = set()
        seen = set()
        while True:
            self.check()
            tabs = source_tabs(nodes)
            labels = tuple(t.text.strip() for t in tabs)
            if any(label not in names and label != "全部" for label in labels):
                meta["complete"] = False
            tab = next(
                (
                    t
                    for t in tabs
                    if t.text.strip() in names and t.text.strip() not in seen
                ),
                None,
            )
            if tab is None:
                if labels in pages or len(tabs) < 2:
                    break
                pages.add(labels)
                self.scroll_sources(tabs)
                nodes = self.ui()
                if not on_results(nodes, word):
                    raise DeviceError("滚动后无法确认搜索页")
                continue
            name = tab.text.strip()
            seen.add(name)
            i = names[name]
            job = store.claim(idx, i, word=word)
            if not job:
                continue
            with runner.lock:
                runner.workers[idx]["site"] = name
                runner.images.pop(idx, None)
            try:
                result = self.check_source(tab, word, store.sites[i], meta)
            except Interrupted:
                store.finish(job, {"status": "pending"}, idx)
                raise
            except (
                DeviceError,
                OSError,
                RuntimeError,
                ValueError,
                LookupError,
                TypeError,
                AttributeError,
            ) as exc:
                store.finish(job, {"status": "device", "note": type(exc).__name__}, idx)
                raise
            store.finish(job, result, idx)
            self.report(
                f"{name} · {word} · {LABELS[result['status']]} "
                + result.get("note", "")
            )
            nodes = self.back_to_results(word)
            pages.clear()
        self.report(
            f"{word} · 左侧来源 {len(seen)}/{len(names)} · GET {self.feed.reads}"
        )
        for name, i in names.items():
            if name in seen:
                continue
            job = store.claim(idx, i, word=word)
            if job:
                store.finish(
                    job,
                    dict(
                        meta,
                        word=word,
                        filtered=False,
                        status="no_match" if meta["complete"] else "review",
                        note="聚合列表未显示该来源，待单独复核"
                        if meta["complete"]
                        else "搜索覆盖未确认，待单独复核",
                    ),
                    idx,
                )


class RecheckSession(AggregateSession):
    """保持与聚合模式相同的搜索入口、关键词校验和播放标准。"""

    verified_url = None

    def home_matches(self, nodes, site):
        if super().home_matches(nodes, site):
            return True
        if not all(words(site)):
            return False
        # 接口首页请求失败后，Jun 仍可能只显示 TVBox 标题和搜索入口。
        title = find(nodes, "tvName")
        return bool(
            find(nodes, "tvSetting")
            and find(nodes, "tvSearch")
            and (not title or title.text.strip().casefold() in ("", "tvbox"))
        )

    def confirm_url(self, site):
        if not self.loaded_url or self.loaded_key != site["key"]:
            return False
        if self.loaded_url == self.verified_url:
            return True
        # 只回读当前配置，不点确定，避免触发第二次加载。
        nodes = self.dialog()
        try:
            same = address(nodes, "input") == self.loaded_url
        finally:
            self.b.key(4)
            self.wait(lambda n: find(n, "llApi") and not find(n, "inputConfirm"))
            self.b.key(4)
        self.wait(lambda n: self.home_matches(n, site))
        if same:
            self.verified_url = self.loaded_url
            self.report("首页无站名，已核实单源配置地址 · " + site["name"])
        return same

    def attempt(self, cfg, site, word):
        name = site["name"].strip()
        home = self.load(cfg, site)
        if home is None:
            # 首页推荐一直加载时，返回键可关闭等待层。仍需核对配置再搜索。
            home = self.home()
            if not self.home_matches(home, site):
                return {"status": "unconfirmed", "note": "单源已读取，未能核对首页站名"}
        named = super().home_matches(home, site)
        if not named and not self.confirm_url(site):
            return {"status": "unconfirmed", "note": "未能回读核对当前单源地址"}
        nodes, meta = self.search(word, 1)
        title = meta.pop("search_title")
        result = dict(
            meta,
            word=word,
            single_title=title,
            confirmed_by="首页站名" if named else "配置回读",
            reads=self.feed.reads,
            has_cloud=False,
            note=title,
        )
        if not meta["complete"]:
            return dict(result, status="review", note=title + " · 单站搜索未完成")
        if re.search(r"超时\s*[:：]?\s*[1-9]", title):
            return dict(result, status="review", note=title + " · 单站搜索超时")
        if not find(nodes, "tvName"):
            if not re.search(r"完成\s*0(?=\s|源|$)", title):
                return dict(result, status="review", note=title + " · 未能确认列表")
            return dict(result, status="no_match")
        if not filtered(nodes, word, name):
            return dict(result, status="review", note=title + " · 无法核实来源")
        result.update(source=name, filtered=True)
        return self.play_filtered(site, nodes, result)


def run_batch(runner, idx, report):
    opts, store = runner.opts, runner.store
    bridge = Bridge(opts.ld, idx, opts.package)
    bridge.driver = opts.ui
    session = None
    try:
        names = {s["name"].strip(): i for i, s in enumerate(store.sites)}
        (store.folder / "aggregate.json").write_text(
            json.dumps(store.cfg, ensure_ascii=False), encoding="utf8"
        )
        for word in store.plan[0]:
            if runner.halt.is_set():
                raise Interrupted()
            if not any(
                j["word"] == word and j["status"] == "pending"
                for r in store.rows()
                if r["mark"] != "exclude"
                for j in r["jobs"]
            ):
                continue
            if session is None:
                bridge.connect(opts.apk)
                session = AggregateSession(
                    bridge,
                    report,
                    runner.halt.is_set,
                    lambda frame: runner.preview(idx, frame),
                    opts.observe,
                )
                session.load_batch(store.cfg)
            session.sweep(runner, idx, word, names)
        report("聚合检测结束")
    except Interrupted:
        report("聚合检测已暂停")
    except (
        DeviceError,
        OSError,
        RuntimeError,
        ValueError,
        LookupError,
        TypeError,
        AttributeError,
    ) as exc:
        report(
            "聚合检测中断 · "
            + (str(exc) if isinstance(exc, DeviceError) else type(exc).__name__)
        )
    finally:
        if session:
            report(f"本次聚合配置请求 {session.feed.reads} 次")
            try:
                session.close()
                report("已恢复原配置")
            except (OSError, DeviceError, ValueError) as exc:
                with runner.lock:
                    runner.restore_errors.add(idx)
                report("恢复未确认 · " + type(exc).__name__)
