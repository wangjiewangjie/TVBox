"""仅在临时目录和回环端口运行，不接触模拟器或实际配置。"""

import csv
import hashlib
import json
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request
from zipfile import ZipFile

from openpyxl import load_workbook
from PIL import Image, ImageDraw

from .__main__ import panel
from .aggregate import (
    AggregateSession,
    RecheckSession,
    filtered,
    on_results,
    recheck_store,
    search_complete,
    select_sites,
    source_tabs,
)
from .audit import (
    HTTP_UNVERIFIED,
    LEGACY_HTTP_REASON,
    audit,
    dependencies,
    fetch,
    inspect_file,
    public_url,
    python_site,
)
from .bridge import LOCAL, Bridge, DeviceError, Feed, Node, parse_ui, single_config
from .episodes import ALTERNATES, TARGETS, episode_number, episode_page, locate_episode, matching_hits
from .flow import (
    LOGIN,
    Interrupted,
    PageTimeout,
    Session,
    crop,
    hints,
    line_tabs,
    motion,
    pick_result,
    seconds,
    selected_tab,
    verdict,
)
from .full import (
    FullSession,
    NoticeRequired,
    import_trials,
    mark_notice,
    playback_config,
    prepare,
    reconnect,
    split_jobs,
)
from .runner import Runner
from .sponsor import RecognitionError, SponsorDetector
from .store import Store, blocked_plugins, config, quality, remaining_sites, words


def example():
    return {
        "spider": "test.jar",
        "lives": [{"name": "直播"}],
        "sites": [
            {"name": s, "key": str(i), "api": "example.invalid", "ext": {"x": 42}}
            for i, s in enumerate(["甲", "乙", "丙"])
        ],
    }


def node(rid, text):
    return Node(rid, text, (0, 0, 40, 40))


class AlternateTests(unittest.TestCase):
    def test_export_uses_qualifying_dimensions_then_median_speed(self):
        with TemporaryDirectory() as folder:
            store = Store(example(), directory=folder, full=True, alternate=True)
            for i, cases in enumerate((
                [("1920x1080", 200), ("1920x1080", 600), ("2560x1066", 1)],
                [("3840x1610", 300)],
                [("3840x2160", 900)],
            )):
                for size, delay in cases:
                    store.finish(store.claim(0, i), dict(status="passed", size=size, play_ms=delay), 0)
                while job := store.claim(0, i):
                    store.finish(job, dict(status="no_match"), 0)
            self.assertEqual(store.rows()[0]["size"], "1920x1080")
            dest, count = store.export()
            self.assertEqual(count, 3)
            self.assertEqual([s["name"] for s in config(dest / "passed.json")["sites"]],
                             ["丙", "乙", "甲"])

    def test_remaining_sites_rejects_changed_or_foreign_sites(self):
        cfg = example()
        first, second, third = cfg["sites"]
        result = remaining_sites(cfg, {"sites": [second]})
        self.assertEqual(result, {**cfg, "sites": [first, third]})
        self.assertEqual(cfg, example())
        for wrong in [dict(second, key="other"), dict(second, api="other.invalid")]:
            with self.assertRaises(ValueError):
                remaining_sites(cfg, {"sites": [wrong]})
        with self.assertRaises(ValueError):
            remaining_sites(cfg, cfg)

    def test_alternate_queue_is_separate_and_single_site(self):
        with TemporaryDirectory() as folder:
            base = Store(example(), directory=folder, full=True, latest=True)
            trial = Store(example(), directory=folder, full=True, alternate=True)
            self.assertNotEqual(base.key, trial.key)
            self.assertEqual(trial.plan[1], list(ALTERNATES))
            self.assertEqual(split_jobs(trial)[1:], ([], [0, 1, 2]))
            self.assertEqual(trial.rows()[1]["jobs"][2]["target"], "电影 · 哪吒之魔童闹海 正片")
            folder_out, count = trial.export()
            self.assertEqual(count, 0)
            with closing(load_workbook(folder_out / "report.xlsx", read_only=True)) as book:
                self.assertIn("换片复查", book.sheetnames)
                self.assertEqual(book["换片复查"]["G1"].value, "电影 · 哪吒之魔童闹海 正片")
            self.assertEqual(base.plan[1], list(TARGETS))

    def test_movie_requires_feature_label_and_exact_title(self):
        target = ALTERNATES["哪吒之魔童闹海"]
        self.assertTrue(target.detail_matches([node("tvName", target.word), node("tvYear", "2025")]))
        self.assertFalse(target.detail_matches([node("tvName", target.word), node("tvYear", "2019")]))
        for label in ["正片", "HD国语", "1080P", "1", target.word]:
            self.assertTrue(target.player_matches(target.word + " " + label, target.word))
        for label in ["预告片", "解说", "片段", "花絮", "HD预告片", "抢先版"]:
            self.assertFalse(target.part_matches(label))
            self.assertFalse(target.player_matches(target.word + " " + label, target.word))
        self.assertFalse(target.player_matches("哪吒之魔童降世 正片", target.word))
        nodes = [node("tvSeries", "预告片"), node("tvSeries", "HD")]
        self.assertEqual(locate_episode(unittest.mock.Mock(), nodes, target)[1], nodes[1])

    def test_recheck_season_and_episode(self):
        us = ALTERNATES["怪奇物语"]
        self.assertTrue(us.player_matches("怪奇物语第五季 08", "怪奇物语第五季"))
        self.assertFalse(us.player_matches("怪奇物语第五季 07", "怪奇物语第五季"))
        self.assertFalse(us.player_matches("怪奇物语第四季 08", "怪奇物语第四季"))
        self.assertFalse(ALTERNATES["狂飙"].title_matches("狂飙兄弟"))
        self.assertFalse(ALTERNATES["仙逆"].part_matches("第173集预告"))


class LatestEpisodes(unittest.TestCase):
    def test_exact_number_and_supplements(self):
        for label in ["第031集", "31", "EP31", "第31集（完结）"]:
            self.assertEqual(episode_number(label), 31)
        for label in ["第31集预告", "花絮31", "1 - 31", "20261231", "31-32", "第31集解说"]:
            self.assertIsNone(episode_number(label))

    def test_season_movie_and_same_title(self):
        us = TARGETS["艾米丽在巴黎"]
        titles = ["艾米丽在巴黎", "艾米丽在巴黎第五季", "艾米丽在巴黎 第六季海报",
                  "艾米丽在巴黎第六季（预告片）"]
        self.assertEqual([n.text for n in matching_hits([node("tvName", t) for t in titles], us)],
                         [titles[2]])
        uk = TARGETS["双城记"]
        self.assertFalse(uk.detail_matches([node("tvName", "双城记"), node("tvYear", "年份：1935")]))
        self.assertTrue(uk.detail_matches([node("tvName", "双城记2026")]))
        anime = TARGETS["凡人修仙传"]
        self.assertFalse(anime.title_matches("凡人修仙传真人版"))
        self.assertFalse(anime.title_matches("凡人修仙传重制版"))
        self.assertFalse(anime.detail_matches([node("tvName", "凡人修仙传"), node("tvYear", "2025")]))
        self.assertTrue(anime.player_matches("凡人修仙传 第206集", "凡人修仙传"))
        for other in ["凡人修仙传 205", "凡人修仙传206预告", "其他剧 206", "凡人修仙传 1"]:
            self.assertFalse(anime.player_matches(other, "凡人修仙传"))

    @patch("ldbench.episodes.time.sleep")
    def test_reverse_page_requires_real_episode_button(self, sleep):
        target = TARGETS["凡人修仙传"]
        session = unittest.mock.Mock()
        current = Node("tvSeriesFlag", "206 - 147", (20, 300, 120, 330))
        nodes = [Node("mSeriesGroupView", "", (10, 295, 900, 335)),
                 Node("tvSeriesFlag", "181 - 206", (10, 250, 110, 280)), current,
                 Node("tvSeriesFlag", "26 - 1", (300, 300, 400, 330))]
        self.assertEqual(episode_page(nodes, 206), current)
        session.ui.return_value = [node("tvSeries", "第206集预告"), node("tvSeries", "205")]
        self.assertIsNone(locate_episode(session, nodes, target)[1])
        session.b.tap.assert_called_once_with(current)
        session.ui.return_value.append(node("tvSeries", "第206集"))
        self.assertEqual(locate_episode(session, nodes, target)[1].text, "第206集")

    def test_recheck_only_ambiguous_samples_and_keep_history(self):
        with TemporaryDirectory() as folder:
            store = Store(example(), directory=folder, full=True, latest=True)
            with self.assertRaises(ValueError):
                store.queue_latest_reviews()
            for i in (0, 1, 2):
                for status in ("passed", "review", "no_match", "no_episode"):
                    job = store.claim(0, i)
                    result = dict(status=status, origin="单源复核" if i == 2 else "分组聚合",
                                  search_title="搜索完成 3/3 · 超时 1", filtered=(i == 1))
                    store.finish(job, result, 0)
            self.assertEqual(store.queue_latest_reviews(), 3)
            self.assertEqual(store.queue_latest_reviews(), 0)
            self.assertEqual([r["passed"] for r in store.rows()], [1, 1, 1])
            self.assertEqual([r["count"] for r in store.rows()], [2, 3, 4])
            with closing(store.connect()) as db:
                self.assertEqual(db.execute("SELECT count(*) FROM history").fetchone()[0], 12)

    def test_separate_queue_and_hd_export(self):
        with TemporaryDirectory() as folder:
            normal = Store(example(), list(TARGETS), directory=folder, full=True)
            store = Store(example(), directory=folder, full=True, latest=True)
            self.assertNotEqual(normal.key, store.key)
            self.assertEqual(store.plan[0], list(TARGETS))
            for i in (0, 1, 2):
                while job := store.claim(0, i):
                    if job["word"] == "新聊斋":
                        result = dict(status="passed", episode="31", player_title="新聊斋 31",
                                      duration=2500, size="1280x640" if not i else "1920x1080",
                                      has_cloud=(i == 2))
                    else:
                        result = dict(status="no_episode")
                    store.finish(job, result, 0)
            self.assertEqual(store.rows()[0]["jobs"][0]["target"], TARGETS["新聊斋"].label)
            path, count = store.export()
            self.assertEqual(count, 1)
            self.assertEqual(config(path / "passed.json")["sites"], [example()["sites"][1]])
            with closing(load_workbook(path / "report.xlsx", read_only=True)) as book:
                matrix = list(book["最新集对照"].values)
                self.assertEqual(matrix[1][:3], ("甲", 1, 0))
                self.assertEqual(matrix[2][4:6], ("1920x1080", "未找到目标集"))
                rows = list(book["逐次记录"].values)
                self.assertIn("全屏标题", rows[0])
                self.assertEqual(sum("新聊斋 31" in r for r in rows[1:]), 3)
            self.assertTrue(all(r["count"] == 0 for r in normal.rows()))


class SponsorScreen(unittest.TestCase):
    @staticmethod
    def output(*items):
        return SimpleNamespace(
            txts=[text for text, *_ in items],
            boxes=[[(x, y), (end, y), (end, y + 20), (x, y + 20)]
                   for _, x, end, y in items],
            scores=[0.96] * len(items),
        )

    def setUp(self):
        self.detector = SponsorDetector()
        self.detector.engine = unittest.mock.Mock()
        self.frame = Image.new("RGB", (240, 90), "black")
        self.draw = ImageDraw.Draw(self.frame)
        for x in range(70, 150, 10):
            self.draw.rectangle((x, 29, x + 5, 40), fill=(255, 210, 15))

    def test_unknown_name_and_spaces(self):
        self.detector.engine.return_value = self.output(("本片由&#x20;任意品牌 赞助播出", 10, 230, 25))
        self.assertTrue(self.detector.detect(self.frame))
        self.detector.engine.return_value = self.output(("本片由****贊助播出", 10, 230, 25))
        self.assertTrue(self.detector.detect(self.frame))

    def test_split_boxes_and_unreadable_logo(self):
        prefix = ("本片由", 10, 70, 25)
        suffix = ("赞助播出", 150, 230, 26)
        self.detector.engine.return_value = self.output(suffix, prefix, ("某品牌", 70, 150, 24))
        self.assertTrue(self.detector.detect(self.frame))
        self.detector.engine.return_value = self.output(prefix, suffix)
        self.assertTrue(self.detector.detect(self.frame))
        self.detector.engine.return_value = self.output(prefix, ("赞助播出", 150, 230, 62))
        self.assertFalse(self.detector.detect(self.frame))

    def test_yellow_elsewhere_or_unrelated_subtitle_is_not_an_ad(self):
        self.detector.engine.return_value = self.output(("片头普通字幕", 10, 230, 25))
        self.assertFalse(self.detector.detect(self.frame))
        self.detector.engine.return_value = self.output(("本片由任意品牌赞助播出", 10, 230, 60))
        self.assertFalse(self.detector.detect(self.frame))
        self.detector.engine.reset_mock()
        self.assertFalse(self.detector.detect(Image.new("RGB", self.frame.size, "white")))
        self.detector.engine.assert_not_called()

    def test_engine_failure_is_distinct_from_a_clean_frame(self):
        self.detector.engine.side_effect = RuntimeError("private OCR data")
        with self.assertRaises(RecognitionError) as err:
            self.detector.detect(self.frame)
        self.assertNotIn("private", str(err.exception))

    def test_block_wins_over_success_manual_mark_and_baseline(self):
        with TemporaryDirectory() as folder:
            cfg = example()
            store = Store(cfg, ["甲片", "乙片"], directory=folder, full=True)
            for i, status in enumerate(("sponsor", "ocr_error", "passed")):
                store.finish(store.claim(0, i), dict(status="passed", size="1920x1080"), 0)
                store.finish(store.claim(0, i), dict(status=status, size="1920x1080"), 0)
                if i < 2:
                    store.mark(i, "keep")
            self.assertEqual([r["status"] for r in store.rows()], ["sponsor", "ocr_error", "passed"])
            merged, _ = store.ranked_subscription(cfg, {})
            self.assertEqual(merged["sites"], cfg["sites"][2:])
            dest, count = store.export()
            self.assertEqual(count, 1)
            self.assertFalse((dest / "manual.json").exists())
            self.assertEqual(config(dest / "passed.json")["sites"], cfg["sites"][2:])
            store.retry_device_errors()
            self.assertEqual([r["status"] for r in store.rows()], ["sponsor", "pending", "passed"])


class Evidence(unittest.TestCase):
    @patch("ldbench.flow.Feed")
    def test_dismiss_update_requires_tip_and_cancel(self, feed):
        bridge = unittest.mock.Mock()
        session = Session(bridge, lambda _: None, lambda: False, lambda _: None)
        tip, cancel = node("tipInfo", "更新"), node("rightBtn", "取消")
        self.assertFalse(session.dismiss_update([cancel]))
        self.assertFalse(session.dismiss_update([tip, node("rightBtn", "确认")]))
        bridge.tap.assert_not_called()
        self.assertTrue(session.dismiss_update([tip, cancel]))
        bridge.tap.assert_called_once_with(cancel)

    @patch("ldbench.flow.time.sleep")
    @patch("ldbench.flow.Feed")
    def test_stalled_progress_does_not_flood_screenshots(self, feed, sleep):
        b = unittest.mock.Mock()
        session = Session(b, lambda _: None, lambda: False, lambda _: None)
        frame = Image.new("RGB", (120, 60))
        b.frame.return_value = frame
        progress = [node("mVideoView", ""), node("curr_time", "00:00")]
        b.ui.side_effect = [progress, progress, progress, [node("msg", "请登录")]]
        self.assertEqual(session.observe_video({}, time.monotonic()), "login")
        b.frame.assert_called_once()

    @patch("ldbench.flow.time.sleep")
    @patch("ldbench.flow.Feed")
    def test_same_site_reuses_feed_and_returns_home(self, feed, sleep):
        cfg = example()
        b = unittest.mock.Mock()
        b.forward = 111
        session = Session(b, lambda _: None, lambda: False, lambda _: None)
        read = threading.Event()
        read.set()
        feed.return_value.publish.return_value = ("local", read)
        session.set_config = unittest.mock.Mock()

        def home(name):
            return [node("tvSetting", ""), node("tvName", name)]

        search = [node("mSearchTitle", "已完成"), node("tvName", "测试片")]
        b.ui.side_effect = [
            home("甲"),
            search,
            [node("msg", "请登录")],
            search,
            home("甲"),
            search,
            [node("msg", "请登录")],
            home("甲"),
            home("乙"),
            home("乙"),
        ]
        for _ in range(2):
            self.assertEqual(
                session.attempt(cfg, cfg["sites"][0], "测试片")["status"], "login"
            )
        self.assertEqual(
            session.attempt(cfg, cfg["sites"][0], "")["status"], "no_match"
        )
        b.key.assert_called_once_with(4)
        self.assertEqual(feed.return_value.publish.call_count, 1)
        session.set_config.assert_called_once_with("local")
        self.assertEqual(session.load(cfg, cfg["sites"][1]), home("乙"))
        self.assertEqual(feed.return_value.publish.call_count, 2)
        b.forward = None
        self.assertEqual(session.load(cfg, cfg["sites"][1]), home("乙"))
        self.assertEqual(feed.return_value.publish.call_count, 3)

    @patch("ldbench.flow.Feed")
    def test_site_mismatch_cannot_search(self, feed):
        cfg = example()
        b = unittest.mock.Mock()
        session = Session(b, lambda _: None, lambda: False, lambda _: None)
        session.loaded_key = "0"
        b.ui.return_value = [node("tvSetting", ""), node("tvName", "乙")]
        with patch.object(session, "wait", side_effect=PageTimeout()):
            result = session.attempt(cfg, cfg["sites"][0], "测试词")
        self.assertEqual(result["status"], "unconfirmed")
        b.action.assert_not_called()
        feed.return_value.publish.assert_not_called()

    def test_load_only_never_taps_player(self):
        b = unittest.mock.Mock()
        session = Session(b, lambda _: None, lambda: False, lambda _: None)
        self.addCleanup(session.close)
        session.load = unittest.mock.Mock(return_value=[node("tvTitle", "热播")])
        site = {"name": "示例┃MV"}
        self.assertEqual(words(site), [""])
        self.assertEqual(session.attempt({}, site, "")["status"], "loaded")
        self.assertEqual(words({"name": "影视 | cokemv[js]"})[0], "两京十五日")
        session.load.return_value = None
        self.assertEqual(session.attempt({}, site, "")["status"], "unconfirmed")
        b.tap.assert_not_called()
        b.action.assert_not_called()

    def test_nodes(self):
        raw = b'log<hierarchy><node package="app" resource-id="app:id/test" text="OK" bounds="[2,4][8,12]"/><node package="other" bounds="[0,0][2,3]"/></hierarchy>log'
        nodes = parse_ui(raw, "app")
        self.assertEqual([Node("test", "OK", (2, 4, 8, 12))], nodes)
        self.assertEqual(nodes[0].center, (5, 8))
        self.assertEqual(parse_ui(raw[:30], "app"), [])
        titles = [node("tvName", "庆余年 第二季"), node("tvName", "庆余年")]
        self.assertIsNone(pick_result(titles, "庆余年"))
        self.assertEqual(
            pick_result([node("tvSearchWord", "庆余年"), *titles], "庆余年"), titles[-1]
        )
        self.assertFalse(LOGIN.search(hints([node("tvName", "请登录")])))
        self.assertTrue(LOGIN.search(hints([node("message", "请先登录")])))

    def test_time(self):
        self.assertEqual(seconds("1:03:07"), 3787)
        self.assertEqual(seconds("04:13"), 253)
        for x in ("--:--", "60:60", "23", "00:99"):
            self.assertIsNone(seconds(x))
        good = [(0, 1, False), (5, 6, True), (10, 11, True)]
        self.assertTrue(verdict(good, 10))
        self.assertFalse(verdict(good, 11))
        self.assertFalse(verdict(good[:2], 5))
        for end in ((10, 6, True), (10, 1, True), (10, 61, True), (10, 11, False)):
            self.assertFalse(verdict(good[:2] + [end], 10))

    def test_motion(self):
        dark = Image.new("RGB", (960, 540))
        overlay = dark.copy()
        ImageDraw.Draw(overlay).rectangle((0, 490, 960, 540), fill="white")
        self.assertFalse(motion(crop(dark), crop(overlay)))
        ImageDraw.Draw(overlay).rectangle((260, 160, 630, 360), fill="white")
        self.assertTrue(motion(crop(dark), crop(overlay)))
        self.assertFalse(motion(crop(overlay), crop(overlay)))

    def test_cloud_and_login(self):
        cfg = example()
        b = unittest.mock.Mock()
        session = Session(b, lambda _: None, lambda: False, lambda _: None)
        self.addCleanup(session.close)
        session.load = unittest.mock.Mock(return_value=[])
        hit = [node("tvSearchWord", "测试"), node("tvName", "测试")]
        for dialog, status in [
            ([node("msg", "请先登录")], "login"),
            ([node("tvSeriesFlag", "夸克网盘")], "cloud"),
        ]:
            b.ui.side_effect = [hit, dialog]
            with patch("ldbench.flow.now", side_effect=range(20)):
                self.assertEqual(
                    session.attempt(cfg, cfg["sites"][0], "测试")["status"], status
                )
        b.ui.side_effect = [hit + [node("tvSite", "乙")]]
        with self.assertRaises(DeviceError):
            session.attempt(cfg, cfg["sites"][0], "测试")

    def test_search_list_can_arrive_after_completion_label(self):
        cfg = example()
        b = unittest.mock.Mock()
        session = Session(b, lambda _: None, lambda: False, lambda _: None)
        self.addCleanup(session.close)
        session.load = unittest.mock.Mock(return_value=[])
        completed = node("mSearchTitle", "已完成")
        b.ui.side_effect = [
            [completed],
            [completed, node("tvName", "测试")],
            [node("msg", "请先登录")],
        ]
        with patch("ldbench.flow.time.sleep"):
            status = session.attempt(cfg, cfg["sites"][0], "测试")["status"]
        self.assertEqual(status, "login")
        b.tap.assert_called_once_with(node("tvName", "测试"))

    def test_per_request_config(self):
        cfg = example()
        with closing(Feed()) as feed:
            url, seen = feed.publish(feed.port, cfg, cfg["sites"][0])
            with LOCAL.open(url, timeout=3) as resp:
                self.assertEqual(
                    json.load(resp), {"spider": "test.jar", "sites": cfg["sites"][:1]}
                )
            self.assertTrue(seen.wait(1))
            _, next_read = feed.publish(feed.port, cfg, cfg["sites"][1])
            with self.assertRaises(HTTPError) as failure:
                LOCAL.open(url, timeout=3)
            self.assertEqual(failure.exception.code, 404)
            failure.exception.close()
            self.assertFalse(next_read.is_set())


class LinePlayback(unittest.TestCase):
    def setUp(self):
        self.b = unittest.mock.Mock()
        self.s = Session(self.b, lambda _: None, lambda: False, lambda _: None)
        self.addCleanup(self.s.close)
        self.site = {"name": "甲"}
        self.result = {"has_cloud": False}

    def detail(self, *labels, active=0, scrollable=False):
        nodes = [
            node("tvSite", "来源：甲"),
            node("tvName", "样片"),
            node("tvPlay", "全屏"),
            Node("mGridViewFlag", "", (0, 80, 900, 120), scrollable=scrollable),
            Node("tvSeriesFlag", "1 - 50", (0, 130, 70, 155)),
            Node("tvSeriesFlagSelect", "", (4, 155, 64, 159)),
            node("tvSeries", "第1集"),
            node("tvSeries", "第2集"),
        ]
        for i, label in enumerate(labels):
            nodes.append(Node("tvSeriesFlag", label, (i * 80, 85, i * 80 + 70, 108)))
            if i == active:
                nodes.append(
                    Node("tvSeriesFlagSelect", "", (i * 80 + 5, 108, i * 80 + 65, 111))
                )
        return nodes

    def test_cloud_and_episode_groups_are_never_selected(self):
        ns = self.detail("夸克网盘", "阿里云盘", "百度网盘", "UC盘", "磁力")
        tabs = line_tabs(ns)
        self.assertEqual(len(tabs), 5)
        self.assertTrue(selected_tab(ns, tabs[0]))
        self.assertFalse(selected_tab(ns, tabs[1]))
        self.assertEqual(self.s.play_lines(self.site, ns, self.result, 1), "cloud")
        self.b.tap.assert_not_called()

    def test_sponsor_before_time_controls_prevents_pass(self):
        self.b.ui.return_value = [node("mVideoView", "")]
        self.s.sponsor.detect = unittest.mock.Mock(return_value=True)
        self.assertEqual(self.s.observe_video(self.result, time.monotonic()), "sponsor")
        self.assertIn("赞助播出", self.result["note"])
        self.b.tap.assert_not_called()

    def test_blocked_picture_is_not_overwritten_by_later_line(self):
        for status in ("sponsor", "ocr_error"):
            self.s.try_line = unittest.mock.Mock(side_effect=["failed", status, "passed"])
            ns = self.detail("甲", "乙", "丙")
            self.s.detail_again = unittest.mock.Mock(return_value=ns)
            result = {"has_cloud": False}
            self.assertEqual(self.s.play_lines(self.site, ns, result, 1), status)
            self.assertEqual(self.s.try_line.call_count, 2)

    @patch("ldbench.flow.time.sleep")
    def test_missing_latest_never_falls_back_to_first_episode(self, sleep):
        self.s.latest = True
        ns = self.detail("普通A", "网盘", "普通B")
        chosen = self.detail("普通A", "网盘", "普通B", active=2)
        chosen.append(node("tvSeries", "第31集"))
        for view in [ns, chosen]:
            view[1] = node("tvName", "新聊斋")
        self.result["word"] = "新聊斋"
        self.s.detail_again = unittest.mock.Mock(return_value=ns)
        self.s.observe_video = unittest.mock.Mock(return_value="passed")
        self.b.ui.side_effect = [chosen, chosen, [node("mVideoView", "")]]
        self.assertEqual(self.s.play_lines(self.site, ns, self.result, 1), "passed")
        self.assertEqual([a["status"] for a in self.result["line_attempts"]],
                         ["no_episode", "passed"])
        self.assertEqual([c.args[0].text for c in self.b.tap.call_args_list],
                         ["普通B", "第31集"])

    def test_player_detects_other_episode_before_capture(self):
        self.s.latest = True
        self.b.ui.return_value = [node("mVideoView", ""), node("curr_time", "00:05"),
                                  node("tv_info_name1", "新聊斋 01")]
        result = dict(target_word="新聊斋", detail_title="新聊斋")
        self.assertEqual(self.s.observe_video(result, time.monotonic() - 5), "wrong_episode")
        self.b.frame.assert_not_called()

    @patch("ldbench.flow.time.sleep")
    def test_switch_checks_marker_then_taps_same_episode(self, sleep):
        ns = self.detail("普通A", "网盘", "普通B")
        target = line_tabs(ns)[2]
        chosen = self.detail("普通A", "网盘", "普通B", active=2)
        ns.append(node("tvPlayUrl", "原地址"))
        full = [node("mVideoView", ""), node("tvPlayUrl", "新地址")]
        self.b.ui.side_effect = [chosen, chosen, full]
        self.s.observe_video = unittest.mock.Mock(return_value="passed")
        self.assertEqual(self.s.try_line(ns, target, {}, 1, "第2集"), "passed")
        self.assertEqual(
            [v.args[0] for v in self.b.tap.call_args_list],
            [target, node("tvSeries", "第2集")],
        )

    @patch("ldbench.flow.time.sleep")
    def test_stale_address_is_not_success(self, sleep):
        ns = self.detail("甲", "乙")
        chosen = self.detail("甲", "乙", active=1)
        for nodes in (ns, chosen):
            nodes.append(node("tvPlayUrl", "原地址"))
        self.s.wait = unittest.mock.Mock(side_effect=[chosen, PageTimeout()])
        self.b.ui.return_value = chosen
        self.s.observe_video = unittest.mock.Mock()
        self.assertEqual(
            self.s.try_line(ns, line_tabs(ns)[1], {}, 1, "第1集"), "review"
        )
        self.s.observe_video.assert_not_called()

    def test_stop_after_success_and_keep_risk(self):
        ns = self.detail("甲", "夸克", "乙", "丙", "丁")
        self.s.detail_again = unittest.mock.Mock(return_value=ns)

        def run_line(nodes, tab, sample, start, episode):
            sample["progress"] = 17 if tab.text == "丙" else 0
            return {"甲": "failed", "乙": "timeout", "丙": "passed"}[tab.text]

        self.s.try_line = run_line
        self.assertEqual(self.s.play_lines(self.site, ns, self.result, 1), "passed")
        self.assertEqual(
            [a["line"] for a in self.result["line_attempts"]], ["甲", "乙", "丙"]
        )
        self.assertTrue(self.result["has_cloud"])
        self.assertEqual((self.result["progress"], self.result["line"]), (17, "丙"))

    def test_all_fail_including_scrolled_tab(self):
        ns = self.detail("甲", "乙", scrollable=True)
        other = self.detail("乙", "丙", scrollable=True)
        self.s.next_page = unittest.mock.Mock(side_effect=[None, other, None])
        self.s.detail_again = unittest.mock.Mock(side_effect=[ns, ns, other])
        self.s.try_line = unittest.mock.Mock(return_value="failed")
        self.assertEqual(self.s.play_lines(self.site, ns, self.result, 1), "failed")
        self.assertEqual(
            [a["line"] for a in self.result["line_attempts"]], ["甲", "乙", "丙"]
        )

    def test_last_page_has_multiple_untried_tabs(self):
        ns = self.detail("甲", "乙", scrollable=True)
        other = self.detail("乙", "丙", "丁")
        self.s.next_page = unittest.mock.Mock(side_effect=[None, other])
        self.s.detail_again = unittest.mock.Mock(side_effect=[ns, ns, other])
        self.s.try_line = unittest.mock.Mock(side_effect=["failed"] * 3 + ["passed"])
        self.assertEqual(self.s.play_lines(self.site, ns, self.result, 1), "passed")
        self.assertEqual(
            [a["line"] for a in self.result["line_attempts"]], ["甲", "乙", "丙", "丁"]
        )

    @patch("ldbench.flow.time.sleep")
    def test_short_cloud_label_does_not_match_resource_number(self, sleep):
        self.s.observe_video = unittest.mock.Mock(return_value="passed")
        ns = self.detail("普通")
        for url, expected in [
            ("https://pan.quark.cn/s/123", "cloud"),
            ("https://example.org/115/a.mp4", "passed"),
        ]:
            page = [*ns, node("tvPlayUrl", url)]
            self.assertEqual(
                self.s.try_line(page, line_tabs(ns)[0], {}, 1, "第1集"), expected
            )
        self.s.observe_video.assert_called_once()

    def test_cannot_continue_in_other_title(self):
        ns = self.detail("甲", "乙")
        other = self.detail("甲", "乙")
        other[1] = node("tvName", "另一个片名")
        self.b.ui.return_value = other
        self.s.try_line = unittest.mock.Mock(return_value="failed")
        self.assertEqual(self.s.play_lines(self.site, ns, self.result, 1), "review")
        self.assertEqual(self.s.try_line.call_count, 1)

    def test_disabled_client_switch_remains_disabled(self):
        ns = [node("autoSwitchLine", ""), node("autoSwitchLineText", "关闭")]
        self.s.switch_auto(ns, False)
        self.assertFalse(self.s.restore_auto)
        self.b.tap.assert_not_called()


class Queue(unittest.TestCase):
    def setUp(self):
        d = TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.cfg = example()
        self.root = Path(d.name)
        self.store = Store(self.cfg, ["甲片", "乙片"], directory=self.root)
        self.opts = SimpleNamespace(
            config=Path("test.json"),
            instances=[0],
            ui="u2",
            ld=self.root,
            package="app.test",
            retries=1,
            apk=None,
            observe=10,
        )

    def test_pending_queries_skip_excluded_and_finished_without_scoring(self):
        store = self.store
        store.mark(1, "exclude")
        store.mark(2, "keep")
        first = store.claim(0, 0, word="甲片")
        with patch("ldbench.store.summarize", side_effect=AssertionError):
            self.assertEqual(store.pending_by_site([]), {})
            self.assertEqual(store.pending_by_site([0, 1]), {0: {"乙片"}})
            self.assertTrue(store.has_pending_word("甲片"))
            self.assertIsNone(store.claim(1, 0, word="乙片"))
            self.assertIsNone(store.claim(1, 1))
            other = store.claim(1, word="甲片")
            self.assertEqual(other["site"], 2)
            for job, worker in ((first, 0), (other, 1)):
                store.finish(job, {"status": "passed"}, worker)
            self.assertFalse(store.has_pending_word("甲片"))
            self.assertEqual(
                store.pending_by_site(range(3)), {0: {"乙片"}, 2: {"乙片"}}
            )
            store.mark(1, "auto")
            self.assertTrue(store.has_pending_word("甲片"))

    def test_legacy_queue_reopens_without_reordering_or_losing_history(self):
        # 只在本测试的临时库里模拟旧队列，关键词顺序故意与字典序相反。
        labels = ["Z", "A"]
        store = Store(self.cfg, labels, directory=self.root)
        store.mark(1, "exclude")
        store.finish(store.claim(0, 2), {"status": "passed"}, 0)
        with closing(store.connect()) as db, db:
            db.execute("DROP INDEX jobs_pending_site")
        resumed = Store(self.cfg, labels, directory=self.root)
        self.assertEqual(store.path, resumed.path)
        with closing(resumed.connect()) as db:
            indexes = {r["name"] for r in db.execute("PRAGMA index_list(jobs)")}
            self.assertIn("jobs_pending_site", indexes)
            self.assertEqual(db.execute("SELECT count(*) FROM history").fetchone()[0], 1)
        order = []
        while job := resumed.claim(0):
            order.append((job["site"], job["word"]))
            resumed.finish(job, {"status": "passed"}, 0)
        self.assertEqual(order, [(0, "Z"), (0, "A"), (2, "A")])

    def test_empty_word_only_claims_category_job(self):
        self.assertIsNone(self.store.claim(0, 0, word=""))
        for _ in range(2):
            self.store.finish(self.store.claim(0, 0), {"status": "no_match"}, 0)
        self.assertEqual(self.store.pending_by_site([0]), {0: {""}})
        self.assertTrue(self.store.has_pending_word(""))
        self.assertEqual(self.store.claim(0, word="")["site"], 0)

    def test_restore_errors_are_visible_in_both_modes(self):
        runner = Runner(self.store, self.opts)
        for idx, grouped in enumerate((False, True)):
            runner.workers[idx] = {}
            session = unittest.mock.Mock()
            session.feed.reads = 1
            session.close.side_effect = DeviceError("详情不应出现在面板")
            runner.finish_session(idx, session, grouped=grouped)
            session.close.assert_called_once_with()
            stage = runner.workers[idx]["stage"]
            self.assertIn("恢复未确认", stage)
            self.assertNotIn("详情", stage)
        self.assertEqual(runner.restore_errors, {0, 1})

    @patch("ldbench.runner.Bridge")
    @patch("ldbench.full.prepare", return_value="")
    @patch("ldbench.full.reconnect")
    @patch("ldbench.full.FullSession")
    def test_group_reconnect_keeps_only_unfinished_sites_and_words(
        self, session_type, reconnect_mock, prepare_mock, bridge
    ):
        store = Store(self.cfg, ["甲片", "乙片"], directory=self.root, full=True)
        store.finish(store.claim(0, 0, word="乙片"), {"status": "no_match"}, 0)
        self.opts.reuse_aggregate = None
        runner = Runner(store, self.opts)
        runner.workers[0] = {}
        session = session_type.return_value
        session.feed.reads = 2

        def sweep(runner, idx, word, names):
            if word == "甲片":
                store.mark(2, "exclude")
            for i in names.values():
                if job := store.claim(idx, i, word=word):
                    store.finish(job, {"status": "no_match"}, idx)
            if word == "甲片":
                raise DeviceError("模拟断线")

        session.sweep.side_effect = sweep
        with patch.object(store, "rows", wraps=store.rows) as rows:
            runner.worker(0, None)
            rows.assert_called_once_with()
        reconnect_mock.assert_called_once_with(session)
        batches = [args.args[0]["sites"] for args in session.load_batch.call_args_list]
        self.assertEqual(batches, [store.sites, store.sites[1:2]])
        self.assertEqual(
            [c.args[2] for c in session.sweep.call_args_list], ["甲片", "乙片"]
        )
        self.assertEqual(store.pending_by_site(range(3)), {})
        self.assertEqual([r["count"] for r in store.rows()], [2, 2, 0])
        session.close.assert_called_once_with()

    def test_quality_threshold_and_unknown(self):
        for size in ("1919x1080", "1920x1038", "1280x720", "1080x1920"):
            self.assertEqual(quality(size), "low")
        for size in ("1920x1080", "1920 × 1080", "3840X2160"):
            self.assertEqual(quality(size), "hd")
        for size in ("0x0", "0x720", "1080p", "", None, "1920x0"):
            self.assertEqual(quality(size), "unknown")

    def test_quality_does_not_change_playback_or_exclusions(self):
        store = Store(self.cfg, ["甲片", "乙片"], directory=self.root, full=True)
        for i, cases in enumerate(
            [
                [("passed", "1280x720"), ("failed", "3840x2160")],
                [("passed", "1080x1920"), ("passed", "1920x1080")],
                [("passed", "0x0"), ("login", "")],
            ]
        ):
            for status, size in cases:
                store.finish(store.claim(0, i), {"status": status, "size": size}, 0)
        a, b, c = store.rows()
        self.assertEqual(
            (a["status"], a["quality"], a["size"]), ("passed", "low", "1280x720")
        )
        self.assertEqual(a["jobs"][1]["quality"], "")
        self.assertEqual((b["quality"], b["size"]), ("hd", "1920x1080"))
        self.assertEqual(b["jobs"][0]["quality"], "low")
        self.assertEqual(c["quality"], "unknown")
        self.assertTrue(c["risk"])
        folder, count = store.export()
        self.assertEqual(count, 2)
        with (folder / "report.csv").open(encoding="utf-8-sig") as fh:
            records = {r["站点"]: r["画质状态"] for r in csv.DictReader(fh)}
        self.assertEqual(records[a["name"]], "低于 1080p")
        with closing(load_workbook(folder / "report.xlsx", read_only=True)) as book:
            counts = {r[0]: r[1] for r in book["全量汇总"].values}
            self.assertEqual(counts["低于 1080p"], 1)
            self.assertEqual(counts["1080p 及以上"], 1)
            self.assertEqual(counts["分辨率未知"], 0)
            self.assertIn(
                ("1280x720", "低于 1080p"), [r[-2:] for r in book["逐次记录"].values]
            )

    def test_blocked_plugins_cannot_be_requeued(self):
        path = self.root / "checks.csv"
        path.write_text(
            "站点,结论\n甲,插件校验不符\n乙,可检测\n丙,可检测\n", encoding="utf8"
        )
        blocked = blocked_plugins(path, self.cfg["sites"])
        store = Store(self.cfg, directory=self.root, blocked=blocked)
        store.reset(0)
        store.reset()
        self.assertEqual(store.rows()[0]["status"], "integrity")
        self.assertEqual(store.rows()[0]["total"], 1)
        self.assertIsNone(store.claim(0, 0))
        self.assertEqual(store.claim(0)["site"], 1)
        with self.assertRaises(ValueError):
            blocked_plugins(path, self.cfg["sites"][1:])

    def test_inputs(self):
        path = self.root / "bad.json"
        for doc in [
            {},
            {"sites": []},
            {"sites": [{}]},
            {"sites": self.cfg["sites"] * 2},
        ]:
            path.write_text(json.dumps(doc), encoding="utf8")
            with self.assertRaises(ValueError):
                config(path)
        self.assertEqual(words({"name": "动漫", "searchable": 0}, ["关键词"]), [""])
        titles = ["两京十五日", "凡人修仙传", "欢迎来龙餐馆", "权利的游戏"]
        for name in ("电影", "动漫", "韩剧", "美剧", "儿童"):
            self.assertEqual(words({"name": name}), titles)
        self.assertEqual(words({"name": "短剧"}), [""])
        self.assertEqual(words({"name": "美剧"}, ["甲", "乙", "甲"]), ["甲", "乙"])

    def test_four_titles_and_fallback_in_order(self):
        store = Store(self.cfg, directory=self.root)
        for title in ["两京十五日", "凡人修仙传", "欢迎来龙餐馆", "权利的游戏", ""]:
            job = store.claim(0, 0)
            self.assertEqual(job["word"], title)
            store.finish(job, {"status": "no_match"}, 0)
        self.assertIsNone(store.claim(0, 0))
        self.assertEqual(store.rows()[0]["count"], 5)

    def test_completed_legacy_site_only_gets_new_words_on_reset(self):
        store = Store(self.cfg, directory=self.root)
        with closing(store.connect()) as db, db:
            db.execute("DELETE FROM jobs WHERE site=0")
            db.execute("INSERT INTO jobs(site,word,status) VALUES(0,'旧片名','passed')")
        resumed = Store(self.cfg, directory=self.root)
        self.assertIsNone(resumed.claim(1, 0))
        self.assertEqual(resumed.rows()[0]["passed"], 1)
        resumed.reset(0)
        self.assertEqual(
            [j["word"] for j in resumed.rows()[0]["jobs"]], words(self.cfg["sites"][0])
        )

    def test_previous_results_do_not_block_new_category_fallback(self):
        with closing(self.store.connect()) as db, db:
            db.execute(
                "INSERT INTO jobs(site,word,status) VALUES(0,'旧片名','timeout')"
            )
        for _ in range(2):
            self.store.finish(self.store.claim(0, 0), {"status": "no_match"}, 0)
        self.assertEqual(self.store.claim(0, 0)["word"], "")

    def test_concurrent_claim_and_recover(self):
        with ThreadPoolExecutor(4) as pool:
            jobs = list(pool.map(self.store.claim, range(4)))
        self.assertEqual(sorted(j["site"] for j in jobs if j), [0, 1, 2])
        self.assertIn(None, jobs)
        self.store.recover()
        self.assertEqual(self.store.claim(5)["site"], 0)

    def test_station_reservation_includes_dynamic_fallback(self):
        first = self.store.claim(0)
        second = self.store.finish(first, {"status": "no_match"}, 0, continue_site=True)
        self.assertEqual(
            (first["site"], second["site"], second["word"]), (0, 0, "乙片")
        )
        self.assertEqual(self.store.claim(1)["site"], 1)
        fallback = self.store.finish(
            second, {"status": "no_match"}, 0, continue_site=True
        )
        self.assertEqual((fallback["site"], fallback["word"]), (0, ""))
        self.assertEqual(self.store.claim(2)["site"], 2)
        self.assertIsNone(
            self.store.finish(fallback, {"status": "pending"}, 0, continue_site=True)
        )
        self.assertEqual(self.store.claim(3)["id"], fallback["id"])

    def test_excluding_site_stops_continuation(self):
        job = self.store.claim(0)
        self.store.mark(0, "exclude")
        self.assertIsNone(
            self.store.finish(job, {"status": "no_match"}, 0, continue_site=True)
        )
        self.assertEqual(self.store.claim(0)["site"], 1)

    def test_fallback_only_for_misses(self):
        for _ in range(2):
            job = self.store.claim(0, 0)
            self.store.finish(job, {"status": "no_match"}, 0)
        fallback = self.store.claim(0, 0)
        self.assertEqual(fallback["word"], "")
        self.store.finish(fallback, {"status": "passed", "play_ms": 1000}, 0)
        self.store.reset(0)
        self.assertEqual(self.store.rows()[0]["total"], 2)
        with closing(self.store.connect()) as db:
            self.assertEqual(
                db.execute("SELECT count(*) FROM history").fetchone()[0], 3
            )

    def test_device_error_retries_on_next_batch_only(self):
        job = self.store.claim(0, 0)
        self.store.finish(job, {"status": "device"}, 0)
        second = self.store.claim(0, 0)
        self.store.finish(second, {"status": "no_match"}, 0)
        self.assertIsNone(self.store.claim(0, 0))
        self.store.retry_device_errors()
        self.assertEqual(self.store.claim(0, 0)["id"], job["id"])

    def test_ranked_subscription_requires_completion_and_keeps_baseline(self):
        cfg = example()
        cfg["sites"] = [
            {**cfg["sites"][0], "key": str(i), "name": str(i)} for i in range(7)
        ]
        old = {"sites": [cfg["sites"][i] for i in (2, 0, 1)]}
        sizes = {"2": "1920x1080", "0": "3840x2160"}
        store = Store(cfg, ["甲", "乙"], directory=self.root, full=True)
        with self.assertRaises(ValueError):
            store.ranked_subscription(old, sizes)
        for i, size in enumerate(
            ["1920x1080", "", "", "2560x1440", "1920x1080", "3840x2160", "1280x720"]
        ):
            for j in range(2):
                store.finish(
                    store.claim(0, i),
                    {
                        "status": "no_match" if i == 2 else "passed",
                        "size": size if j or not size else "640x480",
                        "has_cloud": i == 5,
                    },
                    0,
                )
        store.mark(6, "exclude")
        result, used = store.ranked_subscription(old, sizes)
        self.assertEqual([s["key"] for s in result["sites"]], ["3", "2", "0", "4", "1"])
        self.assertEqual(used["0"], "1920x1080")
        self.assertEqual(used["2"], "1920x1080")
        self.assertEqual(used["1"], "")
        self.assertEqual(len(cfg["sites"]), 7)
        self.assertEqual(len(old["sites"]), 3)

    def test_export_boundaries(self):
        for i in range(3):
            for j in range(2):
                self.store.finish(
                    self.store.claim(0, i),
                    {
                        "status": "passed",
                        "size": "1920x1080",
                        "play_ms": 2000,
                        "has_cloud": (i == 1 and j == 1),
                        "line": "=test",
                    },
                    0,
                )
        self.store.mark(2, "exclude")
        self.store.mark(1, "keep")
        folder, count = self.store.export()
        self.assertEqual(count, 1)
        for index, filename in enumerate(["passed.json", "manual.json"]):
            out = config(folder / filename)
            self.assertEqual(out["sites"], [self.cfg["sites"][index]])
            self.assertEqual(out["spider"], self.cfg["spider"])
        with (folder / "report.csv").open(encoding="utf-8-sig") as f:
            rows = list(csv.reader(f))
            self.assertEqual(len(rows), 4)
            self.assertIn("'=test", rows[1])
        with closing(load_workbook(folder / "report.xlsx", read_only=True)) as book:
            self.assertEqual(book["逐次记录"].max_row, 7)

    @patch("ldbench.runner.Bridge")
    @patch("ldbench.runner.Session")
    def test_pause_resume_and_retry(self, session, bridge):
        r = Runner(self.store, self.opts)
        ready = threading.Event()

        def wait_for_pause(*args):
            ready.set()
            r.halt.wait(3)
            raise Interrupted()

        session.return_value.attempt.side_effect = wait_for_pause
        r.start(0)
        try:
            self.assertTrue(ready.wait(3))
            with self.assertRaises(ValueError):
                r.start()
        finally:
            r.halt.set()
            r.join()
        self.assertEqual(self.store.rows()[0]["count"], 0)
        self.assertTrue((Path(r.report_folder) / "report.xlsx").is_file())
        self.assertFalse((Path(r.report_folder) / "passed.json").exists())
        session.return_value.close.assert_called_once()
        session.return_value.attempt.side_effect = [
            {"status": "timeout"},
            {"status": "passed"},
            {"status": "no_match"},
        ]
        r.start(0)
        r.join()
        row = self.store.rows()[0]
        self.assertEqual(
            (row["passed"], row["count"], row["jobs"][0]["tries"]), (1, 2, 2)
        )
        self.assertEqual(self.store.rows()[1]["count"], 0)
        self.assertEqual(
            config(Path(r.report_folder) / "passed.json")["sites"],
            self.cfg["sites"][:1],
        )

    @patch("ldbench.runner.Bridge")
    @patch("ldbench.runner.Session")
    def test_runner_never_restarts_exhausted_lines(self, session, bridge):
        session.return_value.attempt.side_effect = [
            {
                "status": "timeout",
                "line_attempts": [{"line": "甲", "status": "timeout"}],
            },
            {"status": "failed", "line_attempts": [{"line": "甲", "status": "failed"}]},
        ]
        runner = Runner(self.store, self.opts)
        runner.start(0)
        runner.join()
        self.assertEqual(session.return_value.attempt.call_count, 2)
        self.assertEqual([r["tries"] for r in self.store.rows()[0]["jobs"]], [1, 1])

    def test_loopback_panel(self):
        server = panel(Runner(self.store, self.opts), 0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base = f"http://127.0.0.1:{server.server_port}"
        with LOCAL.open(base + "/state", timeout=3) as response:
            self.assertNotIn("example.invalid", response.read().decode())
        payload = json.dumps({"action": "mark", "index": 0, "mark": "exclude"}).encode()
        headers = {"X-LD-Control": "1"}
        for h in [{}, {**headers, "Origin": "https://example.invalid"}]:
            with self.assertRaises(HTTPError) as e:
                LOCAL.open(Request(base + "/control", payload, h), timeout=3)
            self.assertEqual(e.exception.code, 403)
            e.exception.close()
        with LOCAL.open(
            Request(base + "/control", payload, headers), timeout=3
        ) as response:
            self.assertEqual(response.status, 200)
        self.assertEqual(self.store.rows()[0]["mark"], "exclude")
        self.assertEqual(self.store.claim(0)["site"], 1)


class AggregateTests(unittest.TestCase):
    def setUp(self):
        self.cfg = example()
        for i, site in enumerate(self.cfg["sites"]):
            site.pop("ext")
            site.update(type=1, api=f"https://{i}.example.invalid/api.php/provide/vod")
        self.batch = select_sites(self.cfg, 3)

    def page(self, labels, result="甲", word="样片"):
        return [
            Node("mSearchTitle", "搜索完成 2\n源 3/3 · 超时 1", (15, 8, 180, 45)),
            Node("tvSearchWord", word, (210, 8, 288, 38)),
            *[
                Node("tvSearchWord", n, (15, 53 + i * 40, 180, 91 + i * 40))
                for i, n in enumerate(labels)
            ],
            Node("tvName", word, (215, 241, 371, 271)),
            Node("tvSite", result, (215, 66, 283, 87)),
        ]

    def test_selection_isolated_and_excludes_plugins(self):
        self.assertEqual(self.batch["spider"], "")
        self.assertNotIn("lives", self.batch)
        self.assertEqual(self.cfg["spider"], "test.jar")
        for change in (
            {"type": 3},
            {"api": self.cfg["sites"][1]["api"]},
            {"jar": "x.jar"},
            {"searchable": 0},
            {"name": "音乐"},
            {"ext": "extra"},
            {"api": "ftp://a.example.invalid/provide/vod"},
            {"api": "http://user@a.example.invalid/provide/vod"},
            {"api": "http://a.example.invalid:0/provide/vod"},
            {"api": "http://a.example.invalid:abc/provide/vod"},
            {"api": "http://1.example.invalid/provide/vod"},
        ):
            cfg = {
                "sites": [{**self.cfg["sites"][0], **change}, *self.cfg["sites"][1:]]
            }
            with self.subTest(change=change), self.assertRaises(ValueError):
                select_sites(cfg, 3)
        self.assertEqual(
            select_sites(self.cfg, 2, {"乙"})["sites"], self.batch["sites"][::2]
        )

    def test_mixed_http_and_https_keep_original_scheme_and_port(self):
        api = "http://0.example.invalid:8080/api.php/provide/vod"
        self.cfg["sites"][0]["api"] = api
        selected = select_sites(self.cfg, 3)["sites"]
        self.assertCountEqual(selected, self.cfg["sites"])
        self.assertIn(api, [s["api"] for s in selected])

    def test_recheck_resumes_only_missing_sources_in_separate_queue(self):
        with TemporaryDirectory() as directory:
            batch = Store(self.batch, ["甲词", "乙词"], directory, aggregate=True)
            with self.assertRaises(ValueError):
                recheck_store(batch, ["test", 15])
            while job := batch.claim(0):
                batch.finish(
                    job,
                    {
                        "status": "no_match" if job["site"] != 1 else "failed",
                        "matched": job["site"] == 1,
                        "search_title": "搜索完成 1 源 3/3",
                    },
                    0,
                )
            batch.mark(2, "exclude")
            before = batch.rows()
            review = recheck_store(batch, ["test", 15])
            self.assertNotEqual(batch.key, review.key)
            self.assertEqual(review.sites, self.batch["sites"][:1])
            self.assertEqual(review.plan, [["甲词", "乙词"]])
            for status in ("unconfirmed", "no_match"):
                review.finish(review.claim(0), {"status": status}, 0)
            review.retry_device_errors()
            job = review.claim(0)
            self.assertEqual(job["word"], "甲词")
            review.finish(job, {"status": "no_match"}, 0)
            self.assertIsNone(review.claim(0))
            self.assertEqual(batch.rows(), before)
            dest, n = review.export()
            self.assertEqual(n, 0)
            with closing(load_workbook(dest / "report.xlsx", read_only=True)) as book:
                self.assertEqual(book["逐次记录"].max_column, 19)

    @patch("ldbench.flow.Feed")
    def test_recheck_generic_home_requires_current_url_and_correct_source(self, feed):
        site = self.batch["sites"][0]
        session = RecheckSession(
            unittest.mock.Mock(), lambda msg: None, lambda: False, lambda img: None
        )
        home = [node("tvSetting", ""), node("tvSearch", ""), node("tvName", "TVBox")]
        self.assertTrue(session.home_matches(home, site))
        self.assertFalse(session.home_matches([*home[:2], node("tvName", "乙")], site))
        session.loaded_key = site["key"]
        session.loaded_url = "current"
        session.load = unittest.mock.Mock(return_value=home)
        session.dialog = unittest.mock.Mock(return_value=[node("input", "previous")])
        session.wait = unittest.mock.Mock()
        session.search = unittest.mock.Mock()
        session.play_hit = unittest.mock.Mock()
        result = session.attempt(self.batch, site, "样片")
        self.assertEqual(result["status"], "unconfirmed")
        session.search.assert_not_called()
        session.dialog.return_value = [node("input", "current")]
        meta = {"search_title": "搜索完成 1 源 1/1", "complete": True}
        session.search.return_value = (self.page(["全部", "乙"], "乙"), meta)
        result = session.attempt(self.batch, site, "样片")
        self.assertEqual(result["status"], "review")
        self.assertEqual(result["confirmed_by"], "配置回读")
        session.play_hit.assert_not_called()

    @patch("ldbench.flow.Feed")
    def test_single_search_timeout_empty_or_verified_hit(self, feed):
        session = RecheckSession(
            unittest.mock.Mock(), lambda msg: None, lambda: False, lambda img: None
        )
        site = self.batch["sites"][0]
        session.load = unittest.mock.Mock(
            return_value=[node("tvSetting", ""), node("tvName", "甲")]
        )
        session.play_hit = unittest.mock.Mock(side_effect=lambda s, h, r: r)
        for title, status in [
            ("搜索完成 0 源 1/1 · 超时 1", "review"),
            ("搜索完成 0 源 1/1", "no_match"),
            ("搜索完成 3 源 1/1", "review"),
        ]:
            session.search = unittest.mock.Mock(
                return_value=([], {"search_title": title, "complete": True})
            )
            self.assertEqual(session.attempt({}, site, "样片")["status"], status)
        session.play_hit.assert_not_called()
        session.search.return_value = (
            self.page(["全部", "甲"]),
            {"search_title": "搜索完成 1 源 1/1", "complete": True},
        )
        result = session.attempt({}, site, "样片")
        self.assertEqual(result["source"], "甲")
        self.assertEqual(result["hit_title"], "样片")
        self.assertTrue(result["matched"])
        session.play_hit.assert_called_once()

    def test_card_and_keyword_must_both_match(self):
        page = self.page(["全部", "甲", "乙"])
        self.assertEqual([t.text for t in source_tabs(page)], ["全部", "甲", "乙"])
        self.assertTrue(on_results(page, "样片"))
        self.assertFalse(on_results(page, "乙"))
        self.assertTrue(search_complete(page, 3))
        self.assertFalse(search_complete(page, 30))
        self.assertTrue(filtered(page, "样片", "甲"))
        self.assertFalse(filtered(page, "样片", "乙"))
        self.assertFalse(filtered(page + [node("tvSite", "乙")], "样片", "甲"))
        self.assertFalse(filtered(page[:-1], "样片", "甲"))
        self.assertFalse(filtered(page, "其他", "甲"))

    def test_feed_serves_all_sites_with_one_get(self):
        feed = Feed()
        self.addCleanup(feed.close)
        url, event = feed.publish_config(feed.port, self.batch)
        with LOCAL.open(url, timeout=3) as resp:
            self.assertEqual(json.load(resp), self.batch)
        self.assertTrue(event.wait(2))
        self.assertEqual(feed.reads, 1)

    def test_resume_by_word_and_no_implicit_category(self):
        with TemporaryDirectory() as directory:
            agg = Store(self.batch, ["一", "二"], directory=directory, aggregate=True)
            single = Store(self.batch, ["一", "二"], directory=directory)
            self.assertNotEqual(agg.key, single.key)
            for word in ("二", "一"):
                job = agg.claim(0, 1, word=word)
                self.assertEqual(job["word"], word)
                agg.finish(job, {"status": "no_match"}, 0)
                self.assertIsNone(agg.claim(0, 1, word=word))
            self.assertIsNone(agg.claim(0, 1))
            self.assertEqual(len(agg.rows()[1]["jobs"]), 2)

    @patch("ldbench.flow.Feed")
    def test_incomplete_search_never_counts_as_playback_failure(self, feed):
        with TemporaryDirectory() as directory:
            store = Store(self.batch, ["样片"], directory=directory, aggregate=True)
            runner = Runner(store, SimpleNamespace(instances=[0], ui="u2"))
            session = AggregateSession(
                unittest.mock.Mock(), lambda msg: None, lambda: False, lambda img: None
            )
            session.search = unittest.mock.Mock(
                return_value=(self.page(["全部"]), {"complete": False})
            )
            session.sweep(runner, 0, "样片", {"甲": 0, "乙": 1, "丙": 2})
            self.assertEqual([row["status"] for row in store.rows()], ["review"] * 3)
            session.b.tap.assert_not_called()

    def test_aggregate_export_counts_sites_separately_from_results(self):
        with TemporaryDirectory() as directory:
            store = Store(self.batch, ["样片"], directory=directory, aggregate=True)
            meta = {"search_title": "搜索完成 6 源 3/3 · 超时 1", "search_ms": 15300}
            for i in range(3):
                job = store.claim(0, i, word="样片")
                result = dict(meta, status="no_match")
                if i == 0:
                    result.update(
                        status="passed",
                        filtered=True,
                        matched=True,
                        source="甲",
                        line_attempts=[{"line": "线路一", "status": "passed"}],
                    )
                store.finish(job, result, 0)
            self.assertIsNone(store.rows()[0]["search_ms"])
            dest, count = store.export()
            self.assertEqual(count, 1)
            with closing(load_workbook(dest / "report.xlsx", read_only=True)) as book:
                summary = list(book["聚合搜索"].values)
                self.assertEqual(summary[1][2:7], (3, 1, 1, 1, 1))
                self.assertEqual(book["待单独复核"].max_row, 3)
                self.assertEqual(book["逐次记录"].max_row, 4)

    @patch("ldbench.flow.Feed")
    def test_results_scroll_resume_and_empty_sites(self, feed):
        with TemporaryDirectory() as directory:
            store = Store(self.batch, ["样片"], directory=directory, aggregate=True)
            runner = Runner(store, SimpleNamespace(instances=[0], ui="u2"))
            runner.workers[0] = {"image": 1, "site": "甲"}
            runner.images[0] = b"previous"
            session = AggregateSession(
                unittest.mock.Mock(), lambda msg: None, lambda: False, lambda img: None
            )
            first = self.page(["全部", "甲"])
            last = self.page(["甲", "乙"])
            session.search = unittest.mock.Mock(
                return_value=(first, {"complete": True})
            )
            session.scroll_sources = unittest.mock.Mock()
            session.ui = unittest.mock.Mock(return_value=last)
            session.back_to_results = unittest.mock.Mock(return_value=last)
            session.check_source = unittest.mock.Mock(
                return_value={"status": "timeout"}
            )
            previous = store.claim(0, 0, word="样片")
            store.finish(previous, {"status": "passed"}, 0)
            session.sweep(runner, 0, "样片", {"甲": 0, "乙": 1, "丙": 2})
            session.search.assert_called_once_with("样片", 3)
            self.assertEqual(runner.workers[0]["site"], "乙")
            self.assertNotIn("image", runner.workers[0])
            self.assertNotIn(0, runner.images)
            self.assertEqual(session.check_source.call_count, 1)
            self.assertEqual(session.check_source.call_args.args[0].text, "乙")
            self.assertEqual(
                [r["status"] for r in store.rows()], ["passed", "timeout", "no_match"]
            )

    @patch("ldbench.aggregate.time.sleep")
    @patch("ldbench.flow.Feed")
    def test_filter_timeout_never_plays_wrong_result(self, feed, sleep):
        session = AggregateSession(
            unittest.mock.Mock(), lambda msg: None, lambda: False, lambda img: None
        )
        session.wait = unittest.mock.Mock(side_effect=PageTimeout())
        session.play_hit = unittest.mock.Mock()
        result = session.check_source(
            node("tvSearchWord", "乙"), "样片", self.batch["sites"][1], {}
        )
        self.assertEqual(result["status"], "review")
        session.play_hit.assert_not_called()


class FullQueueTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = tmp.name
        self.cfg = {
            "spider": "",
            "sites": [
                {
                    "name": f"样本站{i}",
                    "key": str(i),
                    "type": 1,
                    "api": f"https://{i}.example.invalid/api.php/provide/vod",
                }
                for i in range(27)
            ],
        }

    def test_playback_settings_in_batch_and_single(self):
        settings = {
            "parses": [{"name": "聚合", "type": 3, "url": "Web"}],
            "flags": ["qq", "QY"],
            "rules": [{"name": "规则", "hosts": ["example.invalid"]}],
            "doh": [{"name": "DNS", "url": "https://example.invalid/dns-query"}],
        }
        source = dict(self.cfg, **settings, spider="unchecked", lives=["直播"])
        sites = self.cfg["sites"][:2]
        batch = playback_config(source, "checked", sites)
        self.assertEqual(batch, dict(settings, spider="checked", sites=sites))
        single = single_config(playback_config(source, "", sites), sites[1])
        self.assertEqual(single, dict(settings, spider="", sites=sites[1:]))
        self.assertEqual(source["spider"], "unchecked")
        self.assertEqual(playback_config(self.cfg, "", []), {"spider": "", "sites": []})

    def test_single_recheck_is_durable_and_never_repeats(self):
        cfg = {**self.cfg, "sites": self.cfg["sites"][:8]}
        cfg["sites"][-1]["searchable"] = 0
        opts = {"directory": self.directory, "full": True}
        plain = Store(cfg, **opts)
        store = Store(cfg, retry_misses=True, **opts)
        self.assertNotEqual(store.key, plain.key)
        for i in range(8):
            for pos in range(len(store.plan[i])):
                if i == 6 and pos:
                    break
                result = {"origin": "分组聚合", "status": "no_match"}
                if i == 1:
                    result.update(status="review")
                if i == 2 and not pos:
                    result.update(matched=True, status="review")
                if i == 3:
                    result.update(origin="单源复核")
                if i == 4:
                    result.update(has_cloud=True)
                store.finish(store.claim(0, i), result, 0)
        store.mark(5, "exclude")
        self.assertEqual(store.queue_misses(), [0, 1])
        self.assertEqual(store.queue_misses(), [])
        self.assertEqual(store.rows()[2]["count"], 4)
        first = store.claim(0, 0)
        store.finish(first, {"origin": "单源复核", "status": "passed"}, 0)
        store.claim(0, 0)
        resumed = Store(cfg, retry_misses=True, **opts)
        resumed.recover()
        _, groups, singles = split_jobs(resumed)
        self.assertEqual(singles, [0, 1])
        self.assertEqual(groups, [("直连", [6])])
        self.assertEqual(resumed.rows()[0]["passed"], 1)
        with closing(resumed.connect()) as db:
            count = db.execute("SELECT COUNT(*) FROM history WHERE site=0").fetchone()
            self.assertEqual(count[0], 5)
        resumed.reset(1)
        self.assertEqual(split_jobs(resumed)[2], [0])
        with self.assertRaises(ValueError):
            Store(cfg, directory=self.directory, retry_misses=True)

    def test_file_integrity_and_public_destinations(self):
        with self.assertRaises(ValueError):
            public_url("http://127.0.0.1/plugin.jar")
        with self.assertRaises(ValueError):
            public_url("file:///a.js")
        self.assertEqual(inspect_file("js", b"<html>oops")[0], "dependency")
        self.assertEqual(inspect_file("jar", b"bad")[0], "dependency")
        out = BytesIO()
        with ZipFile(out, "w") as jar:
            jar.writestr("classes.dex", b"example")
        raw = out.getvalue()
        digest = hashlib.md5(raw, usedforsecurity=False).hexdigest()
        self.assertEqual(inspect_file("jar", raw, digest)[0], "ok")
        self.assertEqual(inspect_file("jar", raw, "0" * 32)[0], "integrity")

    @patch("ldbench.audit.socket.getaddrinfo", return_value=[(None, None, None, None, ("93.184.216.34", 80))])
    @patch("ldbench.audit.build_opener")
    def test_http_files_checked_for_content_and_supplied_digest(self, opener, dns):
        read = opener.return_value.open
        out = BytesIO()
        with ZipFile(out, "w") as jar:
            jar.writestr("classes.dex", b"sample")
        for kind, data in (("js", b"let a = 1"), ("py", b"a = 1"), ("jar", out.getvalue())):
            url = f"http://example.invalid/source.{kind}"
            digest = hashlib.md5(data, usedforsecurity=False).hexdigest()
            with self.subTest(kind=kind):
                read.return_value = BytesIO(data)
                self.assertEqual(fetch((kind, url)), ("ok", HTTP_UNVERIFIED))
                self.assertEqual(dns.call_args.args[1], 80)
                self.assertEqual(read.call_args.args[0].full_url, url)
                read.return_value = BytesIO(data)
                self.assertEqual(fetch((kind, url + ";md5;" + digest)), ("ok", "摘要一致"))
                read.return_value = BytesIO(data)
                self.assertEqual(fetch((kind, url + ";md5;" + "0" * 32))[0], "integrity")
                read.return_value = BytesIO(b"<html>error")
                self.assertEqual(fetch((kind, url))[0], "dependency")
        read.return_value = BytesIO(b"a = 1")
        self.assertEqual(fetch(("py", "https://example.invalid/source.py")), ("ok", "可读，未提供摘要"))
        self.assertEqual(dns.call_args.args[1], 443)

    def test_digest_suffix_does_not_hide_script_type(self):
        api = "http://example.invalid/test.py;MD5;" + "0" * 32
        ext = "http://example.invalid/file.js;md5;invalid"
        site = {"type": 3, "api": api, "ext": ext}
        self.assertTrue(python_site(site))
        self.assertEqual(list(dependencies(site, {})), [("py", api), ("js", ext)])

    @patch("ldbench.full.time.sleep")
    @patch("ldbench.flow.Feed")
    def test_plugin_notice_is_never_accepted_or_mixed_with_other_plugins(
        self, feed, sleep
    ):
        b = unittest.mock.Mock()
        b.ui.return_value = [node("", "使 用 须 知"), node("", "我 已 同 意")]
        session = FullSession(b, lambda _: None, lambda: False, lambda _: None)
        with self.assertRaises(NoticeRequired):
            session.ui()
        b.tap.assert_not_called()
        b.shell.assert_called_once_with("am", "force-stop", b.package)
        for i, site in enumerate(self.cfg["sites"]):
            site.update(jar=f"plugin-{i % 2}", type=3, api="csp_example")
        store = Store(self.cfg, directory=self.directory, full=True)
        _, groups, _ = split_jobs(store)
        self.assertEqual(len(groups), 2)
        first = groups[0][1]
        self.assertEqual({store.sites[i]["jar"] for i in first}, {"plugin-0"})
        mark_notice(store, first, 2)
        self.assertEqual(store.rows()[0]["status"], "notice")
        self.assertEqual(store.rows()[1]["status"], "pending")

    @patch("ldbench.bridge.time.sleep")
    @patch("ldbench.bridge.socket.socket")
    @patch("ldbench.bridge.run")
    def test_recovery_never_closes_healthy_or_stopped_instance(self, run, sock, sleep):
        b = Bridge(".", 0)
        b.connect = unittest.mock.Mock(side_effect=DeviceError("断开"))
        for state in ("0,LD,0,0,0,0,-1", "0,LD,1,1,1,11,12"):
            run.return_value = state
            with self.assertRaises(DeviceError):
                b.recover_test_device()
        sock.assert_not_called()
        run.return_value = "0,LD,1,1,1,11,-1"
        sock.return_value.__enter__.return_value.connect_ex.return_value = 0
        with self.assertRaises(DeviceError):
            b.recover_test_device()
        self.assertFalse(any("quit" in call.args for call in run.call_args_list))
        sock.return_value.__enter__.return_value.connect_ex.return_value = 10061
        b.connect.side_effect = [DeviceError("断开"), b]
        with patch("ldbench.bridge.instances", return_value={0: {"running": False}}):
            self.assertIs(b.recover_test_device(), b)
        self.assertIsNotNone(b.last_restart)
        b.connect.side_effect = DeviceError("断开")
        with self.assertRaises(DeviceError):
            b.recover_test_device()
        self.assertEqual(sum("quit" in c.args for c in run.call_args_list), 1)
        b.last_restart -= 3600
        b.connect.side_effect = [DeviceError("断开"), b]
        with patch("ldbench.bridge.instances", return_value={0: {"running": False}}):
            self.assertIs(b.recover_test_device(), b)
        self.assertEqual(sum("quit" in c.args for c in run.call_args_list), 2)

    @patch("ldbench.audit.fetch")
    def test_shared_dependency_and_unsupported_client(self, fetch):
        for site in self.cfg["sites"][:2]:
            site.update(type=3, api="https://example.invalid/rule.py")
        fetch.return_value = ("ok", "文件可读")
        checks = audit(self.cfg["sites"], self.cfg, lambda _: None, lambda: False)
        fetch.assert_called_once()
        self.assertEqual(checks["0"][0], "unsupported")
        self.assertEqual(checks["1"][0], "unsupported")
        self.assertEqual(checks["2"][0], "ok")

    @patch("ldbench.full.time.sleep")
    def test_reconnect_waits_for_home_and_preserves_previous_config(self, sleep):
        session = unittest.mock.Mock()
        session.previous = ("original", "live")
        session.home.side_effect = [DeviceError("控件未启动"), []]
        reconnect(session)
        self.assertEqual(session.b.launch.call_count, 2)
        self.assertEqual(session.previous, ("original", "live"))
        self.assertIsNone(session.loaded_key)
        self.assertIsNone(session.verified_url)

    @patch("ldbench.flow.time.sleep")
    @patch("ldbench.flow.Feed")
    def test_settings_clicks_settled_coordinates(self, feed, sleep):
        b = unittest.mock.Mock()
        session = Session(b, lambda _: None, lambda: False, lambda _: None)
        moving = node("tvSetting", "旧位置")
        settled = node("tvSetting", "新位置")
        settings = [node("llApi", "接口")]
        b.ui.side_effect = [[moving], [moving], [settled], settings, settings]
        self.assertEqual(session.settings(), settings)
        b.tap.assert_called_once_with(settled)

    def test_only_dismiss_tvbox_file_permission_prompt(self):
        bridge = Bridge(".", 0)
        bridge.key = unittest.mock.Mock()
        dialog = (
            '<hierarchy><node package="com.android.permissioncontroller" '
            'resource-id="android:id/permission_message" bounds="[2,3][90,40]" '
            'text="要允许“TVBox”访问此设备上的照片、视频、音乐、音频和其他文件吗？" />'
            '<node package="com.android.permissioncontroller" bounds="[2,44][60,60]" '
            'resource-id="android:id/permission_deny_button" text="不允许"/></hierarchy>'
        )
        bridge.app_nodes(dialog.replace("TVBox", "其他应用").encode())
        bridge.app_nodes(dialog.replace("其他文件", "位置信息").encode())
        bridge.key.assert_not_called()
        self.assertEqual(bridge.app_nodes(dialog.encode()), [])
        bridge.key.assert_called_once_with(4)

    def test_python_client_detects_components_without_trusting_package_name(self):
        bridge = Bridge(".", 0)
        path = "package:/data/app/~~a-b==/com.example.c==/base.apk"
        files = "lib/arm64-v8a/libchaquopy_java.so\nassets/chaquopy/stdlib-common.imy"
        with patch.object(bridge, "shell", side_effect=[path, files, path, ""]):
            self.assertTrue(bridge.supports_python())
            self.assertFalse(bridge.supports_python())
        with patch.object(bridge, "shell", return_value=path + ";invalid") as shell:
            self.assertFalse(bridge.supports_python())
            shell.assert_called_once()

    @patch("ldbench.audit.fetch")
    def test_upgraded_client_rechecks_only_unsupported_sources(self, fetch):
        cfg = {**self.cfg, "sites": self.cfg["sites"][:3]}
        for i in (0, 1):
            cfg["sites"][i].update(type=3, api=f"https://example.invalid/{i}.py?x=1")
        store = Store(cfg, directory=self.directory, full=True)
        fetch.return_value = ("ok", "可读")
        prepare(store, lambda _: None, lambda: False)
        self.assertEqual(store.rows()[0]["status"], "unsupported")
        store.finish(store.claim(0, 2), {"status": "passed"}, 0)
        fetch.side_effect = lambda item: (
            ("dependency", "HTTP 404") if "1.py" in item[1] else ("ok", "可读")
        )
        prepare(store, lambda _: None, lambda: False, python_client=True)
        self.assertEqual(fetch.call_count, 4)
        rows = store.rows()
        self.assertEqual(rows[1]["status"], "dependency")
        self.assertEqual(rows[2]["passed"], 1)
        self.assertEqual(split_jobs(store)[1][0], ("Python", [0]))
        store.finish(store.claim(0, 0), {"status": "passed"}, 0)
        prepare(store, lambda _: None, lambda: False, python_client=True)
        self.assertEqual(fetch.call_count, 4)
        self.assertEqual(store.rows()[0]["passed"], 1)

    @patch("ldbench.audit.fetch")
    def test_resume_rechecks_only_legacy_http_dependency_failures(self, download):
        cfg = {**self.cfg, "sites": self.cfg["sites"][:4]}
        js = "http://example.invalid/source.js"
        cfg["sites"][0].update(type=3, api=js, ext="https://example.invalid/data.json")
        cfg["sites"][1].update(type=3, api="http://example.invalid/missing.js")
        cfg["sites"][2].update(type=3, api="http://example.invalid/bad.js")
        store = Store(cfg, directory=self.directory, full=True)
        prior = {
            js: ("dependency", LEGACY_HTTP_REASON),
            cfg["sites"][1]["api"]: ("dependency", "HTTP 404"),
            cfg["sites"][2]["api"]: ("integrity", "插件校验不符"),
        }
        download.side_effect = lambda item: prior.get(item[1], ("ok", "可读"))
        prepare(store, lambda _: None, lambda: False)
        self.assertEqual(store.rows()[0]["status"], "dependency")
        store.finish(store.claim(0, 3), {"status": "passed"}, 0)
        before = store.rows()
        download.reset_mock()
        download.side_effect = None
        download.return_value = ("ok", HTTP_UNVERIFIED)
        reports = []
        prepare(store, reports.append, lambda: False)
        download.assert_called_once_with(("js", js))
        self.assertTrue(any("无摘要" in text for text in reports))
        rows = store.rows()
        self.assertEqual(rows[0]["status"], "pending")
        self.assertEqual(rows[1:], before[1:])
        prepare(store, reports.append, lambda: False)
        self.assertEqual(download.call_count, 1)

    @patch("ldbench.audit.fetch")
    def test_audit_resumes_files_after_pause(self, fetch):
        for i, s in enumerate(self.cfg["sites"]):
            s.update(api=f"https://{i}.example.invalid/rule.js", type=3)
        store = Store(self.cfg, directory=self.directory, full=True)
        fetch.return_value = ("ok", "测试读取")
        with closing(store.connect()) as cache:
            with self.assertRaises(Interrupted):
                audit(
                    store.sites,
                    store.cfg,
                    lambda _: None,
                    lambda: fetch.call_count >= 2,
                    cache,
                )
            n = cache.execute("SELECT count(*) FROM files").fetchone()[0]
            self.assertTrue(2 <= n < len(store.sites))
            audit(store.sites, store.cfg, lambda _: None, lambda: False, cache)
            self.assertEqual(fetch.call_count, 27)
            ids = [x[0] for x in cache.execute("SELECT id FROM files")]
            self.assertTrue(all(len(k) == 64 for k in ids))
            store.reset()
            self.assertFalse(cache.execute("SELECT 1 FROM files").fetchone())

    @patch("ldbench.full.audit")
    def test_batch_size_category_and_checked_exclusions(self, check):
        self.cfg["sites"][24]["searchable"] = 0
        store = Store(self.cfg, directory=self.directory, full=True)
        checks = {str(i): ("ok", "通过") for i in range(27)}
        checks["25"] = ("integrity", "校验不符")
        checks["26"] = ("dependency", "缺少脚本")
        check.return_value = checks
        prepare(store, lambda _: None, lambda: False)
        for word in store.plan[0]:
            store.finish(store.claim(0, 0), {"word": word, "status": "passed"}, 0)
        anchor, groups, single = split_jobs(store)
        self.assertEqual(anchor["searchable"], 0)
        self.assertEqual([len(g) for _, g in groups], [20, 3])
        self.assertEqual(single, [24])
        self.assertIsNone(store.claim(0, 25))
        store.reset(26)
        prepare(store, lambda _: None, lambda: False)
        check.assert_called_once()
        self.assertIsNone(store.claim(0, 26))
        store.mark(25, "keep")
        dest, n = store.export()
        self.assertEqual(n, 1)
        self.assertFalse((dest / "manual.json").exists())
        self.assertNotIn("searchable", config(dest / "passed.json")["sites"][0])
        with closing(load_workbook(dest / "report.xlsx", read_only=True)) as book:
            self.assertEqual(book["站点评分"].max_row, 28)
            self.assertEqual(book["逐次记录"].max_column, 19)

    def test_import_uses_single_results_and_respects_existing_progress(self):
        profile = ["app", 15]
        args = SimpleNamespace(
            reuse_aggregate=2, package="app", observe=15, keyword=[], rounds=4
        )
        batch = Store(
            select_sites(self.cfg, 2),
            directory=self.directory,
            profile=profile,
            aggregate=True,
        )
        while job := batch.claim(0):
            batch.finish(
                job,
                {
                    "status": "passed" if job["site"] == 0 else "no_match",
                    "search_title": "完成 1 源 2/2",
                },
                0,
            )
        small = recheck_store(batch, profile)
        with self.assertRaises(ValueError):
            import_trials(
                Store(self.cfg, directory=self.directory, full=True), args, print
            )
        while job := small.claim(0):
            small.finish(
                job, {"status": "review", "single_title": "完成 0 源 1/1 · 超时 1"}, 0
            )
        store = Store(self.cfg, directory=self.directory, full=True)
        import_trials(store, args, lambda _: None)
        self.assertEqual([r["count"] for r in store.rows()[:3]], [4, 4, 0])
        self.assertEqual(store.rows()[1]["status"], "review")
        store.reset(1)
        import_trials(store, args, lambda _: None)
        self.assertEqual(store.rows()[1]["count"], 0)


if __name__ == "__main__":
    unittest.main()
