"""全量队列。按来源分组，独立记录依赖、关键词、分类和播放证据。"""

from __future__ import annotations

import json
import time
from contextlib import closing
from itertools import groupby

from .aggregate import RecheckSession, recheck_store, select_sites
from .audit import audit, python_site
from .bridge import Bridge, DeviceError
from .flow import Interrupted, Session
from .store import LABELS, Store, load_only

GROUP_SIZE = 20
FIRST_LATEST_GROUP = 3
PLAYBACK_FIELDS = ("parses", "flags", "rules", "doh")


def playback_config(source, verified_spider, sites):
    """分组与单站共用播放设置，只下发经过依赖核查的全局插件。"""
    return {
        "spider": verified_spider,
        "sites": sites,
        **{key: source[key] for key in PLAYBACK_FIELDS if key in source},
    }


class NoticeRequired(DeviceError):
    """第三方插件要求确认协议，停止该插件的测试。"""


class FullSession(RecheckSession):
    def ui(self):
        nodes = super().ui()
        labels = {"".join(n.text.split()) for n in nodes if n.text}
        if "我已同意" in labels and "使用须知" in labels:
            self.report("遇到插件使用须知，未点击同意，关闭测试应用并返回首页")
            self.b.shell("am", "force-stop", self.b.package)
            self.b.launch()
            time.sleep(4)
            raise NoticeRequired("使用须知尚未确认")
        return nodes


def mark_notice(store, indices, idx):
    # 同一插件内无法区分请求弹窗的站点。保留已完成记录，只标注受阻项。
    for i in indices:
        while job := store.claim(idx, i):
            store.finish(
                job,
                {
                    "status": "notice",
                    "origin": "插件提示",
                    "note": "本组插件弹出使用须知，未代为同意，未完成此项",
                },
                idx,
            )


def import_trials(store, opts, report):
    with closing(store.connect()) as db:
        if db.execute("SELECT 1 FROM history LIMIT 1").fetchone():
            return
    profile = [opts.package, opts.observe]
    batch = Store(
        select_sites(store.cfg, opts.reuse_aggregate),
        opts.keyword,
        directory=store.folder.parent,
        rounds=opts.rounds,
        profile=profile,
        aggregate=True,
    )
    review = recheck_store(batch, profile)
    evidence = {}
    for trial, origin in ((batch, "原聚合"), (review, "单源复核")):
        for row in trial.rows():
            if row["mark"] == "exclude":
                continue
            if row["count"] != row["total"]:
                raise ValueError("指定的单源复核尚未结束")
            site = trial.sites[row["index"]]
            for result in row["jobs"]:
                if result["status"] in ("device", "error", "unconfirmed"):
                    continue
                evidence[site["key"], result["word"]] = (
                    site,
                    dict(result, origin=origin),
                )
    copied = 0
    with closing(store.connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        # 仅在全量首测时导入，用户后续点单测或续跑不会被旧数据覆盖。
        if db.execute("SELECT 1 FROM history LIMIT 1").fetchone():
            return
        for job in db.execute("SELECT * FROM jobs WHERE status='pending'").fetchall():
            site = store.sites[job["site"]]
            item = evidence.get((site["key"], job["word"]))
            if not item or item[0] != site:
                continue
            result = item[1]
            payload = json.dumps(result, ensure_ascii=False)
            db.execute(
                "UPDATE jobs SET result=?,status=? WHERE id=?",
                (payload, result["status"], job["id"]),
            )
            db.execute(
                "INSERT INTO history(site,word,worker,result) VALUES(?,?,NULL,?)",
                (job["site"], job["word"], payload),
            )
            copied += 1
    report(f"复用已完成的聚合及单源记录 {copied} 项")


def prepare(store, report, stopped, *, python_client=False):
    with closing(store.connect()) as db:
        saved = {r[0]: (r[1], r[2]) for r in db.execute("SELECT * FROM checks")}
    initial = len(saved) != len(store.sites)
    # 原地更新客户端时保留同轮已测证据，只重查受能力变化影响的站点。
    targets = [
        i
        for i, s in enumerate(store.sites)
        if initial
        or (
            python_site(s) and saved[i][0] == ("unsupported" if python_client else "ok")
        )
    ]
    if targets:
        with closing(store.connect()) as cache:
            checks = audit(
                [store.sites[i] for i in targets],
                store.cfg,
                report,
                stopped,
                cache,
                python_client=python_client,
                refresh=not initial,
            )
        saved.update({i: checks[store.sites[i]["key"]] for i in targets})
        with closing(store.connect()) as db, db:
            db.executemany(
                "INSERT OR REPLACE INTO checks VALUES(?,?,?)",
                ((i, *saved[i]) for i in targets),
            )
            if python_client:
                db.executemany(
                    """UPDATE jobs SET result='{}',status='pending',worker=NULL
                       WHERE site=? AND status='unsupported'""",
                    ((i,) for i in targets if python_site(store.sites[i])),
                )
    with closing(store.connect()) as db, db:
        for i, (status, note) in saved.items():
            if status != "ok":
                result = json.dumps(
                    {"status": status, "note": note, "origin": "依赖核查"},
                    ensure_ascii=False,
                )
                db.execute(
                    "UPDATE jobs SET result=?,status=? WHERE site=? AND status='pending'",
                    (result, status, i),
                )
    # 全量输入的 CSP 已有各自的 jar，不让未确认的全局插件影响其他类型。
    global_jar = store.cfg.get("spider", "")
    verified = any(
        s.get("jar") == global_jar and saved[i][0] == "ok"
        for i, s in enumerate(store.sites)
    )
    return global_jar if verified else ""


def split_jobs(store, only=None):
    groups = {}
    singles = []
    anchor = None
    with closing(store.connect()) as db:
        repeated = {
            i
            for (i,) in db.execute(
                """SELECT site FROM history WHERE json_extract(result,'$.status')='device'
                   GROUP BY site HAVING count(*)>=2"""
            )
        }
        if store.retry_misses:
            repeated.update(
                i for (i,) in db.execute("SELECT site FROM single_rechecks")
            )
    for row in store.rows():
        i = row["index"]
        site = store.sites[i]
        if row["mark"] == "exclude":
            continue
        if (
            anchor is None
            and row["status"] == "passed"
            and not row["risk"]
            and site.get("type") == 1
            and not site.get("jar")
            and not site.get("ext")
        ):
            # 使用已验证的首页，关闭其搜索，避免慢站首页阻塞整组。
            anchor = dict(site, searchable=0, quickSearch=0)
        if only is not None and only != i:
            continue
        if not any(j["status"] == "pending" for j in row["jobs"]):
            continue
        if store.alternate or only is not None or not all(store.plan[i]) or i in repeated:
            singles.append(i)
        else:
            if python_site(site):
                family = "Python"
            elif site.get("type") != 3:
                family = "直连"
            else:
                family = "CSP" if site["api"].startswith("csp_") else "JS"
            groups.setdefault(family, []).append(i)
    batches = []
    for family in ("Python", "直连", "CSP", "JS"):
        indices = groups.get(family, [])

        def plugin(i):
            return store.sites[i].get("jar", "")

        for _, members in groupby(sorted(indices, key=plugin), key=plugin):
            part = list(members)
            # 先跑完一个小组的四类剧集，便于尽早核对新片单的年份和集号。
            if store.latest and not batches and len(part) > FIRST_LATEST_GROUP:
                batches.append((family, part[:FIRST_LATEST_GROUP]))
                part = part[FIRST_LATEST_GROUP:]
            for pos in range(0, len(part), GROUP_SIZE):
                batches.append((family, part[pos : pos + GROUP_SIZE]))
    return anchor, batches, singles


def finish_single(session, store, i, idx, cfg, report):
    site = store.sites[i]
    while True:
        session.check()
        job = store.claim(idx, i)
        if not job:
            return
        try:
            if job["word"]:
                result = session.attempt(cfg, site, job["word"])
                result["origin"] = "单源复核"
            else:
                result = Session.attempt(session, cfg, site, "")
                result["origin"] = "仅加载" if load_only(site["name"]) else "分类"
        except Interrupted:
            store.finish(job, {"status": "pending"}, idx)
            raise
        except DeviceError as exc:
            store.finish(job, {"status": "device", "note": str(exc)}, idx)
            raise
        except Exception as exc:
            store.finish(job, {"status": "error", "note": type(exc).__name__}, idx)
            raise
        store.finish(job, result, idx)
        report(f"{site['name']} · {LABELS[result['status']]}")


def reconnect(session):
    """保留首次进入时的设置，仅重建失效的连接和本次配置映射。"""
    session.report("恢复雷电连接，已完成样本保留")
    bridge = session.b
    try:
        bridge.close()
    except DeviceError:
        session.report("旧控件服务已断开，重新连接")
    bridge.recover_test_device()
    session.loaded_key = None
    session.loaded_url = None
    session.verified_url = None
    # 雷电冷启动时系统先报告 ADB 就绪，桌面和控件服务可能稍后才可用。
    for attempt, delay in enumerate((2, 5, 10)):
        session.check()
        bridge.launch()
        time.sleep(delay)
        try:
            session.home()
            session.report("雷电连接已恢复")
            return
        except NoticeRequired:
            raise
        except DeviceError:
            if attempt == 2:
                raise
            session.report("等待客户端首页和控件服务就绪")
            try:
                bridge.close()
            except DeviceError:
                session.report("控件服务已断开，将重新连接")


def run_full(runner, idx, report, only):
    store, opts = runner.store, runner.opts
    session = None

    def stage(name):
        with runner.lock:
            runner.workers[idx]["site"] = name
            runner.images.pop(idx, None)
            runner.workers[idx].pop("image", None)
        report(name)

    try:
        if opts.reuse_aggregate is not None and only is None:
            import_trials(store, opts, report)
        bridge = Bridge(opts.ld, idx, opts.package)
        bridge.driver = opts.ui
        connected = any(python_site(s) for s in store.sites)
        python_client = False
        if connected:
            bridge.connect(opts.apk)
            python_client = bridge.supports_python()
            report("Python 运行组件" + ("已检测到" if python_client else "未检测到"))
        spider = prepare(store, report, runner.halt.is_set, python_client=python_client)
        # 分组结束和建立单站任务之间也可能暂停，启动时补齐该阶段。
        if only is None:
            store.queue_misses()
        anchor, batches, singles = split_jobs(store, only)
        if store.latest and opts.recheck:
            singles.extend(i for _, group in batches for i in group)
            batches = []
        report(f"待测 {len(batches)} 个搜索组 · {len(singles)} 个独立站")
        if (not batches and not singles) or runner.halt.is_set():
            return
        if not connected:
            bridge.connect(opts.apk)
        session = FullSession(
            bridge,
            report,
            runner.halt.is_set,
            lambda frame: runner.preview(idx, frame),
            opts.observe,
        )
        session.latest = store.latest
        session.targets = store.targets
        errors = 0
        blocked_plugins = set()
        for num, (family, indices) in enumerate(batches, 1):
            session.check()
            rows = store.rows()
            indices = [i for i in indices if rows[i]["mark"] != "exclude"]
            if not indices:
                continue
            stage(f"第 {num}/{len(batches)} 组 · {family} · {len(indices)} 站")
            plugin = store.sites[indices[0]].get("jar")
            if plugin and plugin in blocked_plugins:
                mark_notice(store, indices, idx)
                continue
            names = {store.sites[i]["name"].strip(): i for i in indices}
            sites = ([anchor] if anchor else []) + [store.sites[i] for i in indices]
            cfg = playback_config(store.cfg, spider, sites)
            for attempt in range(2):
                try:
                    session.load_batch(cfg)
                    for word in store.plan[indices[0]]:
                        if any(
                            j["word"] == word and j["status"] == "pending"
                            for i in indices
                            for j in rows[i]["jobs"]
                        ):
                            session.sweep(runner, idx, word, names)
                    errors = 0
                    break
                except NoticeRequired:
                    store.retry_device_errors()
                    mark_notice(store, indices, idx)
                    if plugin:
                        blocked_plugins.add(plugin)
                    errors = 0
                    break
                except DeviceError as exc:
                    report("分组检测异常 · " + str(exc))
                    reconnect(session)
                    store.retry_device_errors()
                    if not attempt:
                        rows = store.rows()
                        continue
                    errors += 1
                    report("分组未完成 · 剩余项转入单源")
                    singles.extend(indices)
                    if errors >= 3:
                        raise
        if only is None and store.retry_misses:
            additional = store.queue_misses()
            singles = list(dict.fromkeys([*singles, *additional]))
            report(f"聚合未命中 · 新增 {len(additional)} 站转单源复核")
        for num, i in enumerate(singles, 1):
            session.check()
            site = store.sites[i]
            stage(f"单站 {num}/{len(singles)} · {site['name']}")
            if site.get("jar") in blocked_plugins:
                mark_notice(store, [i], idx)
                continue
            # 分类样本只在已确认实际首页站名后进入，不能用通用首页推荐代替。
            cfg = playback_config(store.cfg, spider, [site])
            for attempt in range(2):
                try:
                    finish_single(session, store, i, idx, cfg, report)
                    errors = 0
                    break
                except NoticeRequired:
                    store.retry_device_errors(i)
                    mark_notice(store, [i], idx)
                    if site.get("jar"):
                        blocked_plugins.add(site["jar"])
                    errors = 0
                    break
                except DeviceError as exc:
                    report("单站异常 · " + str(exc))
                    reconnect(session)
                    if not attempt:
                        store.retry_device_errors(i)
                        continue
                    errors += 1
                    if errors >= 3:
                        raise
        report("全量队列本轮结束")
    except Interrupted:
        report("全量检测已暂停")
    except (
        DeviceError,
        OSError,
        ValueError,
        RuntimeError,
        LookupError,
        TypeError,
    ) as exc:
        report(
            "全量检测中断 · "
            + (str(exc) if isinstance(exc, DeviceError) else type(exc).__name__)
        )
    finally:
        if session:
            report(f"本轮配置请求 {session.feed.reads} 次")
            try:
                session.close()
                report("已恢复原配置")
            except (OSError, DeviceError, ValueError) as exc:
                with runner.lock:
                    runner.restore_errors.add(idx)
                report("恢复未确认 · " + type(exc).__name__)
