"""TVBox Jun 的 UI 适配、播放证据与单次检测。"""

from __future__ import annotations

import re
import time
from itertools import pairwise

from PIL import ImageChops, ImageStat

from .bridge import Bridge, DeviceError, Feed, find
from .episodes import TARGETS, Target, locate_episode
from .sponsor import RecognitionError, SponsorDetector
from .store import LABELS, SCREEN_BLOCKS, load_only

LOGIN = re.compile(
    r"扫码登录|扫码授权|请.{0,4}登录|登录后.{0,4}(播放|观看)|输入.{0,5}(token|cookie)|请.{0,4}(转存|绑定账号)|授权登录|绑定网盘",
    re.IGNORECASE,
)
CLOUD_LINK = re.compile(
    r"网盘|云盘|雲盤|網盤|夸克|阿里云|天翼云|百度云|阿里盘|百度盘|UC盘|移动云|迅雷|"
    r"115盘|123盘|蓝奏|quark|alipan|aliyundrive|pikpak|pan\.baidu|"
    r"pan\.uc|123pan|cloud\.189|115\.com|yun\.139\.com|pan\.xunlei|磁力|magnet:",
    re.IGNORECASE,
)
# 短线路名可能出现在 IP 或普通资源编号里，只用于识别标签。
CLOUD = re.compile(
    CLOUD_LINK.pattern + r"|"
    r"(?<![a-z0-9])(?:115|uc|夸盘|天翼|阿里|百度)(?![a-z0-9])",
    re.IGNORECASE,
)
ERROR = re.compile(
    r"播放失败|播放错误|播放出错|解析失败|视频加载失败|无法播放|解码失败|播放地址为空|网络连接失败"
)
now = time.monotonic


class Interrupted(Exception):
    pass


class PageTimeout(DeviceError):
    pass


def seconds(text):
    if not re.fullmatch(r"(?:\d+:)?[0-5]?\d:[0-5]\d", text):
        return None
    total = 0
    for part in text.split(":"):
        total = total * 60 + int(part)
    return total


def crop(frame):
    w, h = frame.size
    return (
        frame.crop((w // 7, h // 5, 6 * w // 7, 3 * h // 4))
        .convert("L")
        .resize((96, 54))
    )


def motion(a, b):
    # 排除顶栏、进度条及小范围转圈，要求足够多的有效像素在变。
    if a is None or ImageStat.Stat(b).stddev[0] < 7:
        return False
    diff = ImageChops.difference(a, b)
    return sum(diff.histogram()[12:]) > b.width * b.height * 0.06


def verdict(samples, seconds_needed):
    # 进度必须连续前进。跳集、拖动进度条或一次闪屏不足以证明可播。
    if len(samples) < 3:
        return False
    elapsed = samples[-1][0] - samples[0][0]
    delta = samples[-1][1] - samples[0][1]
    return (
        elapsed >= seconds_needed
        and delta >= max(2, elapsed * 0.55)
        and sum(s[2] for s in samples[1:]) >= 2
        and all(
            0 < b[1] - a[1] <= (b[0] - a[0]) * 1.8 + 2 for a, b in pairwise(samples)
        )
    )


def pick_result(ns, word):
    if not find(ns, "mSearchTitle", "tvSearchWord"):
        return None

    def norm(t):
        return re.sub(r"[^\w]", "", t.casefold())

    q = norm(word)
    hits = [x for x in ns if x.rid == "tvName" and q and q in norm(x.text)]
    return min(hits, key=lambda x: len(x.text), default=None)


def address(nodes, rid):
    item = find(nodes, rid)
    if not item:
        raise DeviceError("配置输入框无法识别")
    return "" if item.text.startswith("请输入") else item.text.strip()


def hints(ns):
    return " ".join(
        x.text
        for x in ns
        if x.rid
        not in (
            "tvName",
            "tvSite",
            "tvPlayUrl",
            "tvDes",
            "tvSeries",
            "tvSeriesFlag",
            "tvSearchWord",
        )
    )


def line_tabs(nodes):
    # Jun 的线路和剧集分页共用 tvSeriesFlag，分页形如“1 - 50”。
    row = find(nodes, "mGridViewFlag")

    def inside(node):
        if not row:
            return not re.fullmatch(r"\s*\d+\s*[-~至]\s*\d+\s*", node.text)
        x, y = node.center
        left, top, right, bottom = row.rect
        return left <= x < right and top <= y < bottom

    return sorted(
        (n for n in nodes if n.rid == "tvSeriesFlag" and inside(n)),
        key=lambda n: n.center[0],
    )


def selected_tab(nodes, tab):
    # 选中线在文字下方，不能把焦点或剧集分页下划线当成选中状态。
    if tab.selected:
        return True
    left, top, right, bottom = tab.rect
    return any(
        n.rid == "tvSeriesFlagSelect"
        and left <= n.center[0] <= right
        and top <= n.center[1] <= bottom + max(4, (bottom - top) // 2)
        for n in nodes
    )


def full_screen(nodes):
    view = find(nodes, "mVideoView")
    return bool(view and view.rect[:2] == (0, 0))


def line_name(tab):
    if not tab:
        return "默认线路"
    return (
        re.sub(
            r"(?:https?://|magnet:).*", "[地址]", tab.text.strip(), flags=re.IGNORECASE
        )[:64]
        or "未命名线路"
    )


class Session:
    latest = False
    targets = TARGETS

    def __init__(self, bridge: Bridge, report, stop, preview, observe=15):
        self.b = bridge
        self.report = report
        self.stop = stop
        self.preview = preview
        self.observe = observe
        self.sponsor = SponsorDetector()
        self.previous = None
        self.feed = Feed()
        self.restoring = False
        self.loaded_key = None
        self.loaded_url = None
        self.restore_auto = False

    def check(self):
        if not self.restoring and self.stop():
            raise Interrupted()

    def ui(self):
        for _ in range(3):
            self.check()
            ns = self.b.ui()
            if ns:
                return ns
            time.sleep(0.5)
        raise DeviceError("TVBox 控件不可读或应用已离开前台")

    def wait(self, predicate, timeout=14):
        end = now() + timeout
        while True:
            ns = self.ui()
            if predicate(ns):
                return ns
            if now() >= end:
                raise PageTimeout("页面切换超时")
            time.sleep(0.35)

    def dismiss_update(self, nodes):
        button = find(nodes, "rightBtn")
        if button and button.text == "取消" and find(nodes, "tipInfo"):
            self.b.tap(button)
            return True
        return False

    def home(self):
        for _ in range(9):
            ns = self.ui()
            if self.dismiss_update(ns):
                time.sleep(0.6)
                continue
            if find(ns, "tvSetting") and not find(ns, "tvPlay", "inputConfirm"):
                return ns
            self.b.key(4)
            time.sleep(0.65)
        raise DeviceError("无法返回 TVBox 首页")

    def settings(self):
        ns = self.ui()
        if find(ns, "inputConfirm"):
            self.b.key(4)
            ns = self.wait(lambda x: find(x, "llApi"))
        if not find(ns, "llApi"):
            self.home()
            # 新版从其他页返回时首页入口仍在移动，旧坐标会误点收藏。
            time.sleep(0.65)
            ns = self.wait(lambda x: find(x, "tvSetting"), 5)
            self.b.tap(find(ns, "tvSetting"))
            ns = self.wait(lambda x: find(x, "llApi"))
        time.sleep(0.5)
        return self.wait(lambda x: find(x, "llApi") and not find(x, "inputConfirm"), 5)

    def switch_auto(self, ns, enabled):
        # 客户端自带的自动换线会抢先播放相邻线路，包括网盘线路。
        control = find(ns, "autoSwitchLine")
        state = find(ns, "autoSwitchLineText")
        if not control or not state or state.text not in ("开启", "关闭"):
            raise DeviceError("无法确认客户端自动换线开关")
        target = "开启" if enabled else "关闭"
        if state.text == target:
            return ns
        if not enabled:
            self.restore_auto = True
        self.report("恢复客户端自动换线" if enabled else "暂时关闭客户端自动换线")
        self.b.tap(control)
        return self.wait(
            lambda x: (
                find(x, "autoSwitchLineText")
                and find(x, "autoSwitchLineText").text == target
            ),
            5,
        )

    def dialog(self):
        ns = self.settings()
        if not self.restoring:
            ns = self.switch_auto(ns, False)
        self.b.tap(find(ns, "llApi"))
        return self.wait(lambda x: find(x, "inputConfirm"))

    def set_config(self, url, live=None):
        ns = self.dialog()
        if self.previous is None:
            self.previous = (address(ns, "input"), address(ns, "inputLive"))
        self.loaded_key = None
        self.b.action("api", url=url)
        if live is not None and live != url:
            self.b.action("liveApi", url=live)
        time.sleep(0.35)
        ns = self.wait(
            lambda x: find(x, "inputConfirm") and address(x, "input") == url, 8
        )
        if live is not None and address(ns, "inputLive") != live:
            raise DeviceError("直播地址回填未确认")
        self.b.tap(find(ns, "inputConfirm"))
        ns = self.wait(lambda x: find(x, "llApi", "tvSetting"))
        if self.restoring and self.restore_auto and find(ns, "llApi"):
            ns = self.switch_auto(self.settings(), True)
            self.restore_auto = False
        if find(ns, "llApi"):
            self.b.key(4)
        time.sleep(0.65)

    def close(self):
        self.restoring = True
        try:
            if self.previous is not None:
                self.report("恢复原配置")
                for attempt in range(2):
                    try:
                        if not self.b.forward:
                            self.b.connect(launch=False, wait=15)
                            self.b.bind(self.feed.port)
                        self.set_config(*self.previous)
                        break
                    except DeviceError:
                        if attempt:
                            raise
                        self.b.close()
                        self.b.connect(launch=False, wait=15)
                        self.b.launch()
                        time.sleep(1)
        finally:
            try:
                if self.restore_auto:
                    self.switch_auto(self.settings(), True)
                    self.restore_auto = False
                    self.b.key(4)
            finally:
                self.feed.close()
                self.b.close()

    def home_matches(self, nodes, site):
        title = find(nodes, "tvName")
        return bool(
            find(nodes, "tvSetting")
            and title
            and title.text.strip() == site["name"].strip()
        )

    def load(self, cfg, site):
        def matches(nodes):
            return self.home_matches(nodes, site)

        # 同站搜索、分类补测和播放重试都从首页开始，不能沿用上一页的结果。
        self.check()
        if self.b.forward and self.loaded_key == site["key"]:
            ns = self.home()
            if not matches(ns):
                try:
                    ns = self.wait(matches, 3)
                except PageTimeout:
                    self.report("站名未确认，跳过本次样本")
                    return None
            self.report("复用单源 · " + site["name"])
            return ns

        self.loaded_key = None
        self.loaded_url = None
        self.report("切换单源 · " + site["name"])
        if not self.b.forward:
            self.b.launch()
            self.b.bind(self.feed.port)
            time.sleep(0.8)
        url, read = self.feed.publish(self.b.reverse, cfg, site)
        self.set_config(url)
        for _ in range(12):
            if read.wait(1):
                break
            self.check()
        else:
            raise DeviceError("未收到当前配置的读取请求")
        # 只记录本实例已经读取的配置，每个样本仍须独立核对首页站名。
        self.loaded_key = site["key"]
        self.loaded_url = url
        try:
            ns = self.wait(matches, 50)
        except PageTimeout:
            # 已确认设备读取了本轮配置，首页站名仍未匹配，禁止用旧首页继续测。
            return None
        if Session.home_matches(self, ns, site):
            self.report("已核对站名")
        if self.previous and self.previous[0] and self.previous[0] != url:
            self.report("单源已加载，结束后恢复原订阅")
        return ns

    def diagnostics(self):
        """只保留播放器信号类型，不将原始日志、片名或地址写入报告。"""
        signals = []
        try:
            pid = self.b.shell("pidof", "-s", self.b.package)
            if not pid.isdigit():
                return "播放器进程未确认"
            logs = self.b.adb("logcat", "-d", "-t", "160", "--pid=" + pid, timeout=5)
            for pattern, label in [
                (r"MediaCodecVideoRenderer|video/avc|video/hevc", "视频解码器"),
                (r"renderedFirstFrame|onRenderedFirstFrame", "首帧日志"),
                (
                    r"ExoPlaybackException|Playback error|MediaCodec.*Exception",
                    "播放异常日志",
                ),
            ]:
                if re.search(pattern, logs, re.IGNORECASE):
                    signals.append(label)
            state = self.b.shell("dumpsys", "media_session", timeout=4)
            own = state.partition("package=" + self.b.package)[2].partition("package=")[
                0
            ]
            if re.search(r"state=(?:PLAYING|3\b)", own):
                signals.append("媒体会话播放中")
        except DeviceError:
            signals.append("辅助日志不可读")
        return "、".join(signals)

    def inspect_frame(self, frame, result):
        try:
            if self.sponsor.detect(frame):
                result["note"] = "本片由…赞助播出（中间黄字）"
                return "sponsor"
        except RecognitionError as exc:
            result["note"] = str(exc)
            return "ocr_error"
        return None

    def observe_video(self, result, start):
        self.report("观察播放进度和画面")
        series = []
        previous = None
        stalls = 0
        last_change = now()
        first = None
        last_scan = None
        end = now() + 25 + self.observe
        while now() < end:
            self.check()
            ns = self.ui()
            text = hints(ns)
            if LOGIN.search(text):
                return "login"
            if ERROR.search(text):
                return "failed"
            view = find(ns, "mVideoView")
            if not view:
                # 详情页先绘制按钮，视频容器在解码器初始化后才出现。
                if now() - start > 18:
                    return "review"
                time.sleep(0.5)
                continue
            if view.rect[0] > 0 or view.rect[1] > 0:
                full = find(ns, "tvPlay")
                if full and full.text == "全屏":
                    self.b.tap(full)
                    time.sleep(0.65)
                    continue
                return "review"
            progress = find(ns, "curr_time")
            # 片头有时早于播放器时间控件出现，先检查未被控制栏遮住的画面。
            if not progress and (last_scan is None or now() - last_scan >= 0.8):
                last_scan = now()
                if blocked := self.inspect_frame(self.b.frame(), result):
                    return blocked
            if not progress:
                self.b.tap(view)
                time.sleep(0.25)
                ns = self.ui()
                progress = find(ns, "curr_time")
            if not progress:
                if first is None and now() - start > 25:
                    return "review"
                continue
            value = seconds(progress.text)
            if self.latest:
                target = self.targets[result["target_word"]]
                shown = find(ns, "tv_info_name1")
                duration = find(ns, "total_time")
                length = seconds(duration.text) if duration else None
                if length:
                    result["duration"] = length
                if shown and shown.text:
                    if not target.player_matches(shown.text, result["detail_title"]):
                        if now() - start < 4:
                            time.sleep(0.5)
                            continue
                        return "wrong_episode"
                    result["player_title"] = shown.text[:100]
                # 无法确认全屏标题的画面不能作为最新集证据。
                if not result.get("player_title"):
                    if now() - start > 10:
                        return "review"
                    time.sleep(0.4)
                    continue
            size = find(ns, "tv_videosize")
            if size:
                wh = re.search(r"(\d+)\s*[Xx×]\s*(\d+)", size.text)
                if wh:
                    result["size"] = wh[1] + "x" + wh[2]
            # 时间停住时仍有可能出现插播，但重复画面不计入进度证据。
            if value is None or (series and series[-1][1] == value):
                stamp = now()
                if last_scan is None or stamp - last_scan >= 1:
                    last_scan = stamp
                    if blocked := self.inspect_frame(self.b.frame(), result):
                        return blocked
                if stamp - last_change >= 5:
                    stalls += 1
                    series.clear()
                    last_change = stamp
                if first is None and stamp - start > 25:
                    break
                time.sleep(0.8)
                continue
            frame = self.b.frame()
            stamp = last_scan = now()
            if blocked := self.inspect_frame(frame, result):
                return blocked
            self.preview(frame)
            current = crop(frame)
            moved = motion(previous, current)
            previous = current
            if value > 0 and first is None:
                first = stamp
                result["play_ms"] = round((stamp - start) * 1000)
                # 首次正进度可能来得很晚，仍要给至少两次完整采样留出时间。
                end = max(end, stamp + self.observe + 30)
            if series and (
                value < series[-1][1]
                or value - series[-1][1] > (stamp - series[-1][0]) * 1.8 + 2
            ):
                series.clear()
            last_change = stamp
            series.append((stamp, value, moved))
            result.update(
                progress=value,
                frames=len(series),
                changes=sum(x[2] for x in series[1:]),
                stalls=stalls,
                observed=round(stamp - series[0][0], 1),
            )
            self.report(f"进度 {value}s · 已观察 {result['observed']}s")
            if verdict(series, self.observe):
                if self.latest:
                    if not result.get("duration"):
                        return "review"
                    if result["duration"] < target.min_seconds:
                        return "wrong_episode"
                return "passed"
            time.sleep(0.8)
        return "review" if first is not None else "timeout"

    def detail_again(self, site, title):
        """只退回当前影片的详情页，不能在搜索结果或其他影片上继续点选。"""
        for _ in range(3):
            ns = self.ui()
            if not full_screen(ns) and line_tabs(ns):
                source = find(ns, "tvSite")
                name = find(ns, "tvName")
                if (
                    source
                    and source.text.split("：")[-1].strip() != site["name"].strip()
                ):
                    return None
                if title and (not name or name.text != title):
                    return None
                return ns
            if not (
                full_screen(ns)
                or find(ns, "tipInfo", "play_load_error")
                or LOGIN.search(hints(ns))
            ):
                return None
            self.b.key(4)
            time.sleep(0.7)
        return None

    def next_page(self, ns, forward):
        row = find(ns, "mGridViewFlag")
        if not row or not row.scrollable:
            return None
        self.check()
        self.b.swipe_row(row, forward)
        time.sleep(0.5)
        updated = self.ui()
        if not line_tabs(updated) or line_tabs(updated) == line_tabs(ns):
            return None
        return updated

    def try_line(self, ns, tab, sample, start, episode):
        self.check()
        # 换线路只会更新剧集列表，须再次点选剧集，播放器才会请求新地址。
        switched = tab and not selected_tab(ns, tab)
        old = find(ns, "tvPlayUrl") if switched else None
        if switched:
            self.b.tap(tab)

            def confirmed(nodes):
                return any(
                    n.text == tab.text and selected_tab(nodes, n)
                    for n in line_tabs(nodes)
                )

            try:
                ns = self.wait(confirmed, 3)
            except PageTimeout:
                sample["note"] = "未确认选中"
                return "review"
            time.sleep(0.4)
            ns = self.ui()
            if not confirmed(ns):
                sample["note"] = "选中标记已变化"
                return "review"
        if isinstance(episode, Target):
            if LOGIN.search(hints(ns)):
                return "login"
            ns, ep = locate_episode(self, ns, episode)
            if not ep:
                return "no_episode" if find(ns, "tvSeries") else "no_detail"
            if tab and not any(t.text == tab.text and selected_tab(ns, t) for t in line_tabs(ns)):
                return "review"
            if not episode.detail_matches(ns):
                return "review"
            sample.update(episode=ep.text, target_word=episode.word,
                          detail_title=find(ns, "tvName").text)
            self.report(f"点选正片 · {episode.label}")
        elif switched:
            ep = next(
                (n for n in ns if n.rid == "tvSeries" and n.text == episode),
                find(ns, "tvSeries"),
            )
        if switched or isinstance(episode, Target):
            if not ep:
                return "login" if LOGIN.search(hints(ns)) else "no_detail"
            start = now()
            self.b.tap(ep)
            time.sleep(0.75)
            ns = self.ui()
            if old and old.text:
                # 不记录播放地址。旧地址未替换时不能拿上一条线路的播放进度判定成功。
                def changed(nodes):
                    url = find(nodes, "tvPlayUrl")
                    return (url and url.text and url.text != old.text) or LOGIN.search(
                        hints(nodes)
                    )

                if not changed(ns):
                    try:
                        ns = self.wait(changed, 4)
                    except PageTimeout:
                        sample["note"] = "未确认播放地址切换"
                        return "review"
        if LOGIN.search(hints(ns)):
            return "login"
        url = find(ns, "tvPlayUrl")
        if url and CLOUD_LINK.search(url.text):
            return "cloud"
        if not full_screen(ns):
            play = find(ns, "tvPlay") if self.latest else find(ns, "tvPlay", "tvSeries")
            if not play:
                return "no_detail"
            self.b.tap(play)
            time.sleep(0.7)
        return self.observe_video(sample, start)

    def play_lines(self, site, ns, result, start):
        name = find(ns, "tvName")
        title = name.text if name else ""
        ep = find(ns, "tvSeries")
        episode = ep.text if ep else ""
        if self.latest:
            episode = self.targets[result["word"]]
        attempts = result["line_attempts"] = []
        seen = set()
        pages = set()
        # 续播时当前选项可能停在中间，先回到线路行的最左侧。
        while line_tabs(ns) and tuple(line_tabs(ns)) not in pages:
            pages.add(tuple(line_tabs(ns)))
            prev = self.next_page(ns, False)
            if not prev:
                break
            ns = prev
        pages.clear()
        incomplete = False
        while True:
            self.check()
            tabs = line_tabs(ns)
            result["has_cloud"] |= any(CLOUD.search(n.text) for n in tabs)
            candidates = [t for t in tabs if not CLOUD.search(t.text)]
            # 同名选项按出现次序区分；每次返回详情后都重新获取控件坐标。
            counts = {}
            for tab in candidates or ([None] if not tabs and not seen else []):
                key = tab.text if tab else None
                counts[key] = counts.get(key, 0) + 1
                ident = (key, counts[key])
                if ident not in seen:
                    break
            else:
                page = tuple(tabs)
                if not tabs or page in pages:
                    break
                pages.add(page)
                more = self.next_page(ns, True)
                if not more:
                    break
                ns = more
                continue
            seen.add(ident)
            sample = {"line": line_name(tab)}
            self.report(f"尝试线路 {len(attempts) + 1} · {sample['line']}")
            status = self.try_line(ns, tab, sample, start, episode)
            sample["status"] = status
            attempts.append(sample)
            self.report(sample["line"] + " · " + LABELS[status])
            if status == "passed" or status in SCREEN_BLOCKS:
                break
            if status == "cloud":
                result["has_cloud"] = True
            if status == "login":
                result["has_login"] = True
            row = find(ns, "mGridViewFlag")
            if tab is None or (tab == candidates[-1] and not (row and row.scrollable)):
                break
            ns = self.detail_again(site, title)
            if not ns:
                incomplete = True
                break
            start = now()
        if not attempts:
            return "cloud" if result["has_cloud"] else "review"
        result.update(attempts[-1])
        notes = [
            a["line"] + "（" + a.get("note", LABELS[a["status"]]) + "）"
            for a in attempts
        ]
        if incomplete:
            notes.append("未能返回原影片，剩余线路待复核")
        result["note"] = " → ".join(notes)
        status = attempts[-1]["status"]
        if status == "passed" or status in SCREEN_BLOCKS:
            return status
        if self.latest and not incomplete and all(a["status"] == "no_episode" for a in attempts):
            return "no_episode"
        if incomplete or any(a["status"] == "review" for a in attempts):
            return "review"
        if result.get("has_login"):
            return "login"
        if self.latest and status == "no_episode":
            return next((a["status"] for a in reversed(attempts)
                         if a["status"] != "no_episode"), "review")
        return status

    def attempt(self, cfg, site, word):
        result = {
            "word": word,
            "search_ms": None,
            "play_ms": None,
            "size": "",
            "line": "",
            "has_cloud": False,
        }

        def finish(status):
            result["status"] = status
            return result

        ns = self.load(cfg, site)
        if ns is None:
            result["note"] = "单源已读取，未能核对首页站名"
            return finish("unconfirmed")
        if load_only(site["name"]):
            result["note"] = "音乐专源，仅核对配置和站名"
            return finish("loaded")
        if word and site.get("searchable", 1):
            self.report("搜索 " + word)
            started = now()
            self.b.action("search", word=word)
            end = started + 20
            hit = None
            while now() < end:
                ns = self.ui()
                if LOGIN.search(hints(ns)):
                    return finish("login")
                hit = pick_result(ns, word)
                if hit:
                    source = find(ns, "tvSite")
                    if source and source.text.strip() != site["name"].strip():
                        raise DeviceError("结果来源不匹配")
                    result["search_ms"] = round((now() - started) * 1000)
                    break
                title = find(ns, "mSearchTitle")
                # TVBox 可能先显示“完成”，随后才将网络结果交给列表。
                if title and "完成" in title.text and now() - started >= 5:
                    break
                time.sleep(0.45)
            if not hit:
                if not find(ns, "mSearchTitle", "tvSearchWord"):
                    raise DeviceError("无法确认搜索页面")
                return finish("no_match")
        else:
            self.report("读取首页推荐")
            # 仅选择确认属于当前站点的分类列表，避免豆瓣推荐串源。
            tab = next(
                (
                    x
                    for x in ns
                    if x.rid == "tvTitle" and x.text != "主页" and not load_only(x.text)
                ),
                None,
            )
            if not tab:
                return finish("no_match")
            self.b.tap(tab)
            try:
                ns = self.wait(
                    lambda x: (
                        not find(x, "tvSetting")
                        and any(n.rid == "tvName" and n.rect[1] > 90 for n in x)
                    )
                )
            except PageTimeout:
                result["note"] = "分类页未出现可确认的影片"
                return finish("review")
            hit = next(
                (
                    n
                    for n in ns
                    if n.rid == "tvName" and n.rect[1] > 90 and not load_only(n.text)
                ),
                None,
            )
            if not hit:
                return finish("review")
        return self.play_hit(site, hit, result)

    def play_hit(self, site, hit, result):
        def finish(status):
            result["status"] = status
            return result

        self.report("检查详情和线路")
        self.b.tap(hit)
        start = now()
        while now() - start < 15:
            ns = self.ui()
            if LOGIN.search(hints(ns)) and not line_tabs(ns):
                return finish("login")
            if (
                line_tabs(ns)
                and all(CLOUD.search(n.text) for n in line_tabs(ns))
                and now() - start >= 2
            ):
                break
            play = find(ns, "tvPlay")
            if (
                play
                and play.text == "全屏"
                and find(ns, "mVideoView")
                and now() - start >= 1.6
            ):
                break
            if now() - start > 5 and find(ns, "tvPlay", "tvSeries"):
                break
            time.sleep(0.4)
        if not find(ns, "tvPlay", "tvSeriesFlag", "tvSeries"):
            return finish("no_detail")
        source = find(ns, "tvSite")
        if source and source.text.split("：")[-1].strip() != site["name"].strip():
            result["note"] = "详情来源不匹配，未进入播放"
            return finish("review")
        if self.latest:
            if not source:
                return finish("review")
            if not self.targets[result["word"]].detail_matches(ns):
                result.update(wrong_version=True, matched=False, note="同名其他版本或年份未确认")
                return finish("no_match")
        status = self.play_lines(site, ns, result, start)
        if result["line_attempts"]:
            result["note"] = " · ".join(
                filter(None, [result.get("note"), self.diagnostics()])
            )
        return finish(status)
