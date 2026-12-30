"""持久化队列和单轮测试快照。数据库不保存站点凭据或配置地址。"""

from __future__ import annotations

import csv
import hashlib
import json
import re
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path
from statistics import mean, median

from .bridge import WORK
from .episodes import ALTERNATES, AS_OF, TARGETS

DEFAULT_WORDS = ("两京十五日", "凡人修仙传", "欢迎来龙餐馆", "权利的游戏")
DEFAULT_ROUNDS = len(DEFAULT_WORDS)
FULL_HD = (1920, 1080)
SCREEN_BLOCKS = ("sponsor", "ocr_error")
# 批次计划与实际领取共用排除规则。正在执行的站点由领取事务单独判断。
PENDING_JOBS = """FROM jobs AS j WHERE j.status='pending'
    AND NOT EXISTS (SELECT 1 FROM marks WHERE site=j.site AND mark='exclude')"""
QUALITY = {"low": "低于 1080p", "hd": "1080p 及以上", "unknown": "分辨率未知"}

LABELS = {
    "pending": "待测",
    "running": "检测中",
    "passed": "通过",
    "failed": "播放报错",
    "timeout": "播放超时",
    "no_match": "未匹配",
    "no_detail": "无详情",
    "no_episode": "未找到目标集",
    "wrong_episode": "集号或片长不符",
    "review": "待复核",
    "login": "登录提示",
    "cloud": "疑似网盘",
    "sponsor": "黄字赞助广告",
    "ocr_error": "OCR 识别异常",
    "device": "设备异常",
    "integrity": "插件校验不符，未执行",
    "dependency": "依赖检查未通过",
    "unsupported": "当前客户端不支持",
    "notice": "插件要求确认使用须知",
    "loaded": "仅配置加载",
    "unconfirmed": "站点加载未确认",
    "error": "程序异常",
}
FIELDS = {
    "name": "站点",
    "status": "结论",
    "count": "完成数",
    "passed": "通过数",
    "score": "评分",
    "search_ms": "搜索毫秒",
    "play_ms": "首个进度毫秒",
    "size": "实测分辨率",
    "line": "播放线路",
    "risk": "风险提示",
    "note": "最近记录",
}


def config(path):
    data = json.loads(Path(path).read_text("utf-8-sig"))
    if (
        not isinstance(data, dict)
        or not isinstance(data.get("sites"), list)
        or not data["sites"]
    ):
        raise ValueError("需要含 sites 的非空 JSON")
    keys = set()
    for s in data["sites"]:
        if not isinstance(s, dict) or not all(
            isinstance(s.get(k), str) and s[k].strip() for k in ("key", "name", "api")
        ):
            raise ValueError("站点缺少 key、name 或 api")
        if s["key"] in keys:
            raise ValueError("配置含重复 key")
        keys.add(s["key"])
    return data


def remaining_sites(cfg, passed):
    """按完整站点参数相等的 key 排除已过站，避免拿别的订阅做差集。"""
    current = {s["key"]: s for s in cfg["sites"]}
    if any(current.get(s["key"]) != s for s in passed["sites"]):
        raise ValueError("上次入选配置与原站点参数不一致")
    keys = {s["key"] for s in passed["sites"]}
    selected = [s for s in cfg["sites"] if s["key"] not in keys]
    if not selected:
        raise ValueError("所有站点均已入选，无需换片")
    return {**cfg, "sites": selected}


def blocked_plugins(path, sites):
    """只使用与当前站名集合完整对应的校验报告。"""
    with path.open(encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))
    if (
        len(rows) != len(sites)
        or {r.get("站点") for r in rows} != {s["name"] for s in sites}
        or any(not r.get("结论") for r in rows)
    ):
        raise ValueError("插件校验报告与输入配置不一致")
    return {r["站点"] for r in rows if r["结论"] == "插件校验不符"}


def load_only(name):
    # 只确认音乐专源能被客户端加载，不进入曲目或音乐视频。
    return bool(
        re.search(
            r"音乐|音樂|演唱会|听歌|歌曲|儿歌|舞曲|酷狗|酷我|爱听|戏曲|KTV|(?<![a-z])(?:DJ|M\s*T?\s*V)|music",
            name,
            re.IGNORECASE,
        )
    )


def words(site, custom=()):
    name = site["name"]
    if load_only(name) or not site.get("searchable", 1):
        return [""]
    if custom:
        return list(dict.fromkeys(custom))
    if any(tag in name for tag in ("短剧", "直播", "有声", "体育")):
        return [""]
    return list(DEFAULT_WORDS)


def avg(values):
    vals = [v for v in values if v is not None]
    return round(mean(vals)) if vals else None


def has_risk(sample):
    return bool(
        sample["status"] in ("cloud", "login", *SCREEN_BLOCKS)
        or sample.get("has_cloud")
        or sample.get("has_login")
    )


def dimensions(size):
    match = re.fullmatch(r"\s*([0-9]{1,5})\s*[xX×]\s*([0-9]{1,5})\s*", str(size))
    if match:
        width, height = map(int, match.groups())
        if width and height:
            return width, height
    return 0, 0


def quality(size):
    width, height = dimensions(size)
    if not width or not height:
        return "unknown"
    return "hd" if is_full_hd(width, height) else "low"


def is_full_hd(width, height):
    return width >= FULL_HD[0] and height >= FULL_HD[1]


def resolution_tier(width, height):
    if width >= 3840 and height >= 2160:
        return 2
    return int(is_full_hd(width, height))


def alternate_order(row):
    """同组比较本轮最佳尺寸的成功线路起播中位数。无测速记录放在组末。"""
    size = dimensions(row["size"])
    delays = [
        j["play_ms"] for j in row["jobs"]
        if j["status"] == "passed" and dimensions(j.get("size")) == size
        and j.get("play_ms") is not None
    ]
    return -resolution_tier(*size), median(delays) if delays else float("inf")


def pixels(size):
    width, height = dimensions(size)
    return width * height


def summarize(site, jobs, mark):
    # 从已有播放证据回算画质，不改数据库的通过、失败或风险状态。
    jobs = [
        {**j, "quality": quality(j.get("size")) if j["status"] == "passed" else ""}
        for j in jobs
    ]
    done = [r for r in jobs if r["status"] not in ("running", "pending")]
    ok = [r for r in done if r["status"] == "passed"]
    flags = {r["status"] for r in jobs}
    block = next((s for s in SCREEN_BLOCKS if s in flags), "")
    risk = any(has_risk(r) for r in jobs)
    last = done[-1] if done else {}
    status = next(
        (s for s in ("running", "pending", "device", "error") if s in flags), None
    )
    status = status or block or (
        "passed"
        if ok
        else next(
            (
                s
                for s in [
                    "integrity",
                    "dependency",
                    "unsupported",
                    "notice",
                    "login",
                    "cloud",
                    "failed",
                    "timeout",
                    "wrong_episode",
                    "no_episode",
                    "review",
                    "no_detail",
                    "unconfirmed",
                    "loaded",
                ]
                if s in flags
            ),
            "no_match",
        )
    )
    # 整轮聚合用时不代表单个站点的响应时间，不能参与站点评分。
    search = avg([r.get("search_ms") for r in done if not r.get("search_title")])
    play = avg([r.get("play_ms") for r in ok])
    sizes = [dimensions(r.get("size")) for r in ok if r["quality"] != "unknown"]
    width, height = max(
        sizes,
        # 宽银幕版本像素总数较多，也不能覆盖同站已有的合格正片。
        key=lambda wh: (resolution_tier(*wh), wh[0] * wh[1]),
        default=(0, 0),
    )
    size = f"{width}x{height}" if width else ""
    score = 0
    if ok:
        parts = [
            (40, len(ok) / len(jobs)),
            (25, max(0, 1 - (play or 0) / 25000)),
            (15, mean(1 / (1 + r.get("stalls", 0)) for r in ok)),
        ]
        if search is not None:
            parts.append((15, max(0, 1 - search / 20000)))
        if size:
            parts.append((5, min(1, height / FULL_HD[1])))
        score = round(100 * sum(w * v for w, v in parts) / sum(w for w, v in parts), 1)
    return {
        "name": site["name"],
        "status": status,
        "count": len(done),
        "total": len(jobs),
        "passed": len(ok),
        "score": score,
        "search_ms": search,
        "play_ms": play,
        "size": size,
        "quality": quality(size) if ok else "",
        "line": next((r.get("line", "") for r in ok), ""),
        "risk": risk,
        "block": block,
        "mark": mark,
        "note": LABELS[block] if block else (
            ok[-1] if ok and ok[-1].get("search_title") else last
        ).get("note", ""),
        "jobs": jobs,
    }


class Store:
    def __init__(
        self,
        cfg,
        custom=(),
        directory=WORK,
        rounds=DEFAULT_ROUNDS,
        profile="",
        blocked=(),
        aggregate=False,
        recheck=False,
        full=False,
        retry_misses=False,
        latest=False,
        alternate=False,
    ):
        self.alternate = alternate
        self.targets = ALTERNATES if alternate else TARGETS
        self.latest = latest = latest or alternate
        if latest:
            if not full or custom or any(not all(words(s, self.targets)) for s in cfg["sites"]):
                raise ValueError("定集检测仅接受可搜索的全量模式站点")
            custom = list(self.targets)
            rounds = len(custom)
        if retry_misses and not full:
            raise ValueError("未命中自动复核需要全量模式")
        self.retry_misses = retry_misses
        self.cfg = cfg
        self.aggregate = aggregate
        self.recheck = recheck
        self.full = full
        self.sites = cfg["sites"]
        spec = [
            cfg,
            list(custom) if custom else {"default": DEFAULT_WORDS},
            rounds,
            profile,
        ]
        self.blocked = {
            i for i, site in enumerate(self.sites) if site["name"] in blocked
        }
        self.plan = [
            [""] if i in self.blocked else words(site, custom)[:rounds]
            for i, site in enumerate(self.sites)
        ]
        if blocked:
            spec.append(sorted(blocked))
        if aggregate:
            spec.append("aggregate")
        if recheck:
            spec.append("recheck")
        if full:
            spec.append("full")
        if alternate:
            spec.append(["alternate", AS_OF, [vars(t) for t in self.targets.values()]])
        elif latest:
            spec.append(["latest", AS_OF, [t.label for t in TARGETS.values()]])
        if retry_misses:
            spec.append("retry_misses")
        # 旧记录从未检查过片头，不把它们当作已通过 OCR 的样本。
        spec.append("sponsor-ocr-v1")
        self.key = hashlib.sha256(
            json.dumps(spec, sort_keys=True).encode()
        ).hexdigest()[:20]
        self.folder = Path(directory) / self.key
        self.folder.mkdir(parents=True, exist_ok=True)
        self.path = self.folder / "queue.db"
        with closing(self.connect()) as db, db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS jobs(
              id INTEGER PRIMARY KEY,site INTEGER,word TEXT,status TEXT DEFAULT 'pending',
              result TEXT DEFAULT '{}', worker INTEGER,UNIQUE(site,word));
            -- 局部索引按站点和隐含的行号 id 排列，领取下一项时跳过已完成的历史。
            CREATE INDEX IF NOT EXISTS jobs_pending_site ON jobs(site) WHERE status='pending';
            CREATE TABLE IF NOT EXISTS marks(site INTEGER PRIMARY KEY,mark TEXT);
            CREATE TABLE IF NOT EXISTS history(
              id INTEGER PRIMARY KEY,stamp TEXT DEFAULT CURRENT_TIMESTAMP,site INTEGER,word TEXT,
              worker INTEGER,result TEXT);
            """)
            # 续跑时以已保存的任务为准，不向已完成的站点补加新词。
            if self.full:
                db.execute(
                    "CREATE TABLE IF NOT EXISTS files(id TEXT PRIMARY KEY, status TEXT, note TEXT)"
                )
                db.execute(
                    "CREATE TABLE IF NOT EXISTS checks(site INTEGER PRIMARY KEY, status TEXT, note TEXT)"
                )
            if self.retry_misses:
                db.execute(
                    "CREATE TABLE IF NOT EXISTS single_rechecks(site INTEGER PRIMARY KEY)"
                )
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("SELECT 1 FROM jobs LIMIT 1").fetchone():
                self._add_jobs(db, range(len(self.sites)))

    def _add_jobs(self, db, sites):
        db.executemany(
            "INSERT OR IGNORE INTO jobs(site,word,status) VALUES(?,?,?)",
            (
                (i, w, "integrity" if i in self.blocked else "pending")
                for i in sites
                for w in self.plan[i]
            ),
        )

    def connect(self):
        con = sqlite3.connect(self.path, timeout=10)
        con.row_factory = sqlite3.Row
        return con

    def recover(self):
        with closing(self.connect()) as db, db:
            db.execute(
                "UPDATE jobs SET status='pending',worker=NULL WHERE status='running'"
            )

    def retry_device_errors(self, site=None):
        # 仅在用户发起下一批次时重排，避免断线时循环领取同一条。
        with closing(self.connect()) as db, db:
            db.execute(
                """UPDATE jobs SET status='pending', result='{}', worker=NULL
                     WHERE (status IN ('device','ocr_error') OR (? AND status='unconfirmed'))
                   AND (? IS NULL OR site=?)
                   AND site NOT IN (SELECT site FROM marks WHERE mark='exclude')""",
                (self.recheck, site, site),
            )

    def queue_latest_reviews(self):
        """只重排伴随聚合超时的缺失来源及待确认样本，原始证据保留在 history。"""
        if not self.latest:
            raise ValueError("需要指定最新集队列")
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute(
                """SELECT 1 FROM jobs j WHERE status IN ('running','pending')
                   AND site NOT IN (SELECT site FROM marks WHERE mark='exclude')
                   AND NOT EXISTS (SELECT 1 FROM history h WHERE h.site=j.site
                   AND h.word=j.word) LIMIT 1"""
            ).fetchone():
                raise ValueError("请先完成最新集分组检测")
            changed = db.execute(
                """UPDATE jobs AS j SET status='pending',worker=NULL,result='{}'
                   WHERE site NOT IN (SELECT site FROM marks WHERE mark='exclude')
                   AND json_extract(result,'$.origin')='分组聚合'
                   AND (status='review' OR (status='no_match'
                       AND json_extract(result,'$.filtered')=0
                       AND json_extract(result,'$.search_title') LIKE '%超时%'))
                   AND EXISTS (SELECT 1 FROM history h WHERE h.site=j.site
                       AND h.word=j.word AND h.result=j.result)"""
            )
            return changed.rowcount

    def queue_misses(self):
        """完整聚合搜索未命中才转单站。历史留在 history，阶段和待测项同时提交。"""
        if not self.retry_misses:
            return []
        selected = [
            row["index"]
            for row in self.rows()
            if row["mark"] != "exclude"
            and not row["risk"]
            and row["total"] == len(self.plan[row["index"]])
            and all(
                j["word"]
                and j.get("origin") == "分组聚合"
                and j["status"] in ("no_match", "review")
                and not j.get("matched")
                for j in row["jobs"]
            )
        ]
        queued = []
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            for i in selected:
                added = db.execute(
                    """INSERT OR IGNORE INTO single_rechecks(site)
                       SELECT ? WHERE NOT EXISTS
                       (SELECT 1 FROM marks WHERE site=? AND mark='exclude')""",
                    (i, i),
                )
                if added.rowcount:
                    db.execute(
                        "UPDATE jobs SET status='pending',worker=NULL,result='{}' WHERE site=?",
                        (i,),
                    )
                    queued.append(i)
        return queued

    def pending_by_site(self, indices):
        """只读当前检测组的待测词，无需解码结果或生成全库评分。"""
        indices = tuple(indices)
        if not indices:
            return {}
        slots = ",".join("?" for _ in indices)
        sql = f"SELECT j.site,j.word {PENDING_JOBS} AND j.site IN ({slots})"
        pending = {}
        with closing(self.connect()) as db:
            for site, word in db.execute(sql, indices):
                pending.setdefault(site, set()).add(word)
        return pending

    def has_pending_word(self, word):
        with closing(self.connect()) as db:
            return db.execute(
                f"SELECT 1 {PENDING_JOBS} AND j.word=? LIMIT 1", (word,)
            ).fetchone() is not None

    def claim(self, worker, only=None, *, word=None):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            return self._claim(db, worker, only, word)

    @staticmethod
    def _claim(db, worker, only, word=None):
        # 定向领取用已有 (site, word) 索引，避免可空条件导致每次都遍历整张表。
        sql = f"""SELECT j.* {PENDING_JOBS}
            AND NOT EXISTS (SELECT 1 FROM jobs AS busy
                            WHERE busy.site=j.site AND busy.status='running')"""
        params = []
        if only is not None:
            sql += " AND j.site=?"
            params.append(only)
        if word is not None:
            sql += " AND j.word=?"
            params.append(word)
        job = db.execute(sql + " ORDER BY j.site,j.id LIMIT 1", params).fetchone()
        if job:
            db.execute(
                "UPDATE jobs SET status='running',worker=? WHERE id=?",
                (worker, job["id"]),
            )
            return dict(job)

    def finish(self, job, result, worker, *, continue_site=False):
        payload = json.dumps(result, ensure_ascii=False)
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            cur = db.execute(
                """UPDATE jobs SET result=?,status=?,worker=NULL
                           WHERE id=? AND status='running' AND worker=?""",
                (payload, result["status"], job["id"], worker),
            )
            if not cur.rowcount:
                raise RuntimeError("任务归属已变更")
            if result["status"] != "pending":
                db.execute(
                    "INSERT INTO history(site,word,worker,result) VALUES(?,?,?,?)",
                    (job["site"], job["word"], worker, payload),
                )
            if (
                not self.aggregate
                and not self.recheck
                and not self.full
                and result["status"] == "no_match"
                and job["word"]
            ):
                # 换词时保留旧结果，但只按当前词表判断是否需要分类补测。
                statuses = dict(
                    db.execute(
                        "SELECT word,status FROM jobs WHERE site=?", (job["site"],)
                    )
                )
                if all(statuses.get(w) == "no_match" for w in self.plan[job["site"]]):
                    db.execute(
                        "INSERT OR IGNORE INTO jobs(site,word) VALUES(?,'')",
                        (job["site"],),
                    )
            # 同一事务内保存当前结果并领取本站下一项，避免多实例抢走剩余关键词。
            if continue_site and result["status"] != "pending":
                return self._claim(db, worker, job["site"])

    def reset(self, site=None):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute(
                "SELECT 1 FROM jobs WHERE status='running' AND (? IS NULL OR site=?)",
                (site, site),
            ).fetchone():
                raise ValueError("请先暂停正在检测的站点")
            # 明确要求重测时才按新词表重建，历史和人工标记独立保存。
            db.execute(
                "DELETE FROM jobs WHERE (? IS NULL OR site=?) AND status!='integrity'",
                (site, site),
            )
            self._add_jobs(db, range(len(self.sites)) if site is None else [site])
            if self.retry_misses:
                db.execute(
                    "DELETE FROM single_rechecks WHERE ? IS NULL OR site=?",
                    (site, site),
                )
            if self.full and site is None:
                db.execute("DELETE FROM checks")
                db.execute("DELETE FROM files")

    def mark(self, site, mark):
        if mark not in ("exclude", "keep", "auto"):
            raise ValueError("未知标记")
        with closing(self.connect()) as db, db:
            db.execute("INSERT OR REPLACE INTO marks VALUES(?,?)", (site, mark))

    def rows(self):
        with closing(self.connect()) as db:
            db.execute("BEGIN")
            checks = (
                dict(db.execute("SELECT site,note FROM checks")) if self.full else {}
            )
            marks = dict(db.execute("SELECT site,mark FROM marks").fetchall())
            jobs = [[] for _ in self.sites]
            for j in db.execute("SELECT * FROM jobs ORDER BY id"):
                record = dict(json.loads(j["result"]), word=j["word"], status=j["status"])
                if self.latest and j["word"] in self.targets:
                    record["target"] = self.targets[j["word"]].label
                jobs[j["site"]].append(record)
        return [
            dict(
                summarize(s, jobs[i], marks.get(i, "auto")),
                index=i,
                check=checks.get(i, ""),
            )
            for i, s in enumerate(self.sites)
        ]

    def ranked_subscription(self, previous, previous_sizes):
        """按实测像素数合并原站与新增站。未完成的队列只能导出进度快照。"""
        rows = self.rows()
        old = {s["key"]: s for s in previous["sites"]}
        current = {s["key"]: s for s in self.sites}
        if not all(current.get(k) == site for k, site in old.items()):
            raise ValueError("旧订阅与本轮站点字段不一致")
        # 历史保留和手动保留都不能覆盖赞助广告屏蔽。
        blocked = {self.sites[r["index"]]["key"] for r in rows if r["block"]}
        selected = [site for key, site in old.items() if key not in blocked]
        sizes = {}
        for row in rows:
            if row["total"] != len(self.plan[row["index"]]) or row["status"] in (
                "pending",
                "running",
                "error",
                "device",
            ):
                raise ValueError("尚有未完成的检测任务")
            site = self.sites[row["index"]]
            key = site["key"]
            if key in blocked:
                continue
            if key in old:
                sizes[key] = row["size"] or previous_sizes.get(key, "")
            elif (
                row["status"] == "passed"
                and not row["risk"]
                and row["mark"] != "exclude"
            ):
                selected.append(site)
                sizes[key] = row["size"]
        # Python 的稳定排序保留等像素原站顺序，新增站沿用输入顺序。
        selected.sort(key=lambda site: pixels(sizes[site["key"]]), reverse=True)
        return {**self.cfg, "sites": selected}, sizes

    def export(self):
        from openpyxl import Workbook

        rows = self.rows()
        if self.alternate:
            rows.sort(key=alternate_order)
        else:
            rows.sort(key=lambda r: pixels(r["size"]), reverse=True)
        dest = self.folder / "exports" / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        dest.mkdir(parents=True)
        accepted = []
        accepted_quality = []
        manual = []
        for row in rows:
            item = self.sites[row["index"]]
            if row["block"] or row["mark"] == "exclude" or row["status"] in (
                "integrity",
                "dependency",
                "unsupported",
                "notice",
            ):
                continue
            if row["mark"] == "keep":
                manual.append(item)
            if row["status"] == "passed" and not row["risk"] and (
                not self.latest or row["quality"] == "hd"
            ):
                accepted.append(item)
                accepted_quality.append(row["quality"])
        for name, selection in [("passed", accepted), ("manual", manual)]:
            if selection:
                output = {**self.cfg, "sites": selection}
                if self.full and not any(
                    s.get("jar") or s.get("type") == 3 for s in selection
                ):
                    output["spider"] = ""
                (dest / (name + ".json")).write_text(
                    json.dumps(output, ensure_ascii=False, indent=2) + "\n",
                    "utf8",
                )

        def safe(v):
            return (
                "'" + v
                if isinstance(v, str) and v.lstrip().startswith(("=", "-", "+", "@"))
                else v
            )

        book = Workbook()
        sheet = book.active
        sheet.title = "站点评分"
        if self.full:
            overview = book.create_sheet("全量汇总", 0)
            overview.append(["项目", "站点数", "说明"])
            overview.append(["输入站点", len(rows), "按原始 key 计数"])
            overview.append(["自动入选", len(accepted), "至少一部指定正片通过且达 1080p，整站无风险"
                             if self.latest else "完整检测通过且无已知风险"])
            for key, label in QUALITY.items():
                count = accepted_quality.count(key)
                overview.append([label, count, "自动入选站点，按最佳通过样本统计"])
            overview.append(
                [
                    "尝试播放",
                    sum(any(j.get("line_attempts") for j in r["jobs"]) for r in rows),
                    "至少一次实际尝试普通线路",
                ]
            )
            overview.append(
                [
                    "搜索命中",
                    sum(any(j.get("matched") for j in r["jobs"]) for r in rows),
                    "核对来源和片名，不代表可播放",
                ]
            )
            overview.append(
                [
                    "风险待核",
                    sum(r["risk"] for r in rows),
                    "发现登录、网盘、黄字赞助广告或 OCR 异常，可能与其他计数重叠",
                ]
            )
            for status, label in LABELS.items():
                count = sum(r["status"] == status for r in rows)
                if count:
                    overview.append([label, count, "按站点最终状态归类"])
        if self.aggregate:
            summary = book.create_sheet("聚合搜索")
            summary.append(
                [
                    "关键词",
                    "TVBox 搜索统计",
                    "已记录任务",
                    "来源已核实",
                    "有匹配片名",
                    "已尝试线路",
                    "播放通过",
                    "聚合耗时毫秒",
                ]
            )
            for word in self.plan[0]:
                jobs = [
                    j
                    for r in rows
                    for j in r["jobs"]
                    if j["word"] == word and j.get("search_title")
                ]
                titles = dict.fromkeys(j["search_title"] for j in jobs)
                times = sorted(
                    {j["search_ms"] for j in jobs if j.get("search_ms") is not None}
                )
                summary.append(
                    [
                        safe(word),
                        safe(" / ".join(titles)),
                        len(jobs),
                        sum(bool(j.get("filtered")) for j in jobs),
                        sum(bool(j.get("matched")) for j in jobs),
                        sum(bool(j.get("line_attempts")) for j in jobs),
                        sum(j["status"] == "passed" for j in jobs),
                        " / ".join(map(str, times)),
                    ]
                )
            review = book.create_sheet("待单独复核")
            review.append(["站点", "已测词数", "复核原因"])
            for r in rows:
                if r["count"] == r["total"] and not any(
                    j.get("matched") or j["status"] == "passed" for j in r["jobs"]
                ):
                    review.append(
                        [
                            safe(r["name"]),
                            r["count"],
                            "各关键词均未确认匹配，需单站复核",
                        ]
                    )
        samples = book.create_sheet("逐次记录")
        samples.append(
            [
                "站点",
                "关键词",
                "结论",
                "聚合耗时毫秒"
                if self.aggregate
                else "本次搜索毫秒"
                if self.full
                else "搜索毫秒",
                "首个进度毫秒",
                "进度秒",
                "观察秒",
                "采样次数",
                "画面变化次数",
                "停顿",
                "线路",
                "风险",
                "详情",
                *(["核实来源", "TVBox 搜索统计"] if self.aggregate else []),
                *(
                    ["核实来源", "单站搜索统计", "核对方式", "匹配片名"]
                    if self.recheck
                    else []
                ),
                *(
                    ["检测方式", "核实来源", "搜索统计", "匹配片名"]
                    if self.full
                    else []
                ),
                "实测分辨率",
                "画质状态",
                *(["目标正片", "点击集名", "全屏标题", "总时长秒", "尝试线路数"] if self.latest else []),
            ]
        )
        with (dest / "report.csv").open("w", encoding="utf-8-sig", newline="") as fh:
            writer = csv.writer(fh)

            def add(values):
                cells = list(map(safe, values))
                writer.writerow(cells)
                sheet.append(cells)

            fields = {**FIELDS, "check": "依赖核查"} if self.full else FIELDS.copy()
            fields["quality"] = "画质状态"
            add(fields.values())
            for r in rows:
                view = {
                    **r,
                    "status": LABELS[r["status"]],
                    "quality": QUALITY.get(r["quality"], ""),
                    "risk": LABELS[r["block"]] if r["block"] else ("需复核" if r["risk"] else ""),
                }
                add(view[k] for k in fields)
                for j in r["jobs"]:
                    samples.append(
                        list(
                            map(
                                safe,
                                [
                                    r["name"],
                                    j["word"] or "分类",
                                    LABELS[j["status"]],
                                    *[
                                        j.get(k)
                                        for k in (
                                            "search_ms",
                                            "play_ms",
                                            "progress",
                                            "observed",
                                            "frames",
                                            "changes",
                                            "stalls",
                                            "line",
                                        )
                                    ],
                                    has_risk(j),
                                    j.get("note"),
                                    *(
                                        [j.get("source"), j.get("search_title")]
                                        if self.aggregate
                                        else []
                                    ),
                                    *(
                                        [
                                            j.get("source"),
                                            j.get("single_title"),
                                            j.get("confirmed_by"),
                                            j.get("hit_title"),
                                        ]
                                        if self.recheck
                                        else []
                                    ),
                                    *(
                                        [
                                            j.get("origin"),
                                            j.get("source"),
                                            j.get("search_title")
                                            or j.get("single_title"),
                                            j.get("hit_title"),
                                        ]
                                        if self.full
                                        else []
                                    ),
                                    j.get("size"),
                                    QUALITY.get(j["quality"], ""),
                                    *([j.get("target"), j.get("episode"), j.get("player_title"),
                                       j.get("duration"), len(j.get("line_attempts", []))]
                                      if self.latest else []),
                                ],
                            )
                        )
                    )
        if self.latest:
            matrix = book.create_sheet("换片复查" if self.alternate else "最新集对照", 1)
            matrix.append(["站点", "可播部数", "达标部数", "风险提示",
                           *(t.label for t in self.targets.values())])
            for row in sorted(rows, key=lambda r: r["index"]):
                by_word = {job["word"]: job for job in row["jobs"]}
                titles = []
                for word in self.targets:
                    job = by_word.get(word)
                    if not job:
                        titles.append(LABELS[row["status"]])
                    elif job["status"] == "passed":
                        titles.append(job.get("size") or "可播，画质未知")
                    else:
                        titles.append(LABELS[job["status"]])
                count = sum(j["quality"] == "hd" for j in row["jobs"])
                risk = LABELS[row["block"]] if row["block"] else ("需复核" if row["risk"] else "")
                matrix.append([safe(row["name"]), row["passed"], count, risk, *titles])
        for sh in book:
            sh.freeze_panes = "B2"
            sh.auto_filter.ref = sh.dimensions
            for col in sh.columns:
                sh.column_dimensions[col[0].column_letter].width = (
                    24 if col[0].column in (1, 2, 3, 10, 11) else 16
                )
        if self.latest:
            for col in "EFGH":
                matrix.column_dimensions[col].width = 36
            for col in ("T", "V"):
                samples.column_dimensions[col].width = 36
        if self.aggregate:
            summary.column_dimensions["B"].width = 60
            review.column_dimensions["C"].width = 45
        if self.aggregate or self.recheck:
            samples.column_dimensions["M"].width = 55
            samples.column_dimensions["O"].width = 55
            samples.column_dimensions["N"].width = 28
        if self.recheck:
            samples.column_dimensions["Q"].width = 32
        if self.full:
            overview.column_dimensions["C"].width = 55
            sheet.column_dimensions["K"].width = 54
            sheet.column_dimensions["L"].width = 64
            for letter, width in zip("MNOPQ", (54, 24, 28, 52, 32)):
                samples.column_dimensions[letter].width = width
        book.save(dest / "report.xlsx")
        return dest, len(accepted)
