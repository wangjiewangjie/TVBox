"""雷电实例各占一个工作线程，站点任务通过 SQLite 原子领取。"""

from __future__ import annotations

import threading
import time
from collections import deque
from io import BytesIO

from .bridge import Bridge, DeviceError
from .flow import Interrupted, Session
from .store import LABELS


class Runner:
    def __init__(self, store, options):
        self.store, self.opts = store, options
        self.lock = threading.RLock()
        self.halt = threading.Event()
        self.log = deque(maxlen=100)
        self.workers = {}
        self.images = {}
        self.threads = []
        self.supervisor = None
        self.export_error = False
        self.report_folder = ""
        self.restore_errors = set()
        self.store.recover()

    def busy(self):
        return self.supervisor is not None and self.supervisor.is_alive()

    def report(self, idx, text):
        message = f"{time.strftime('%H:%M:%S')} · {idx} 号 · {text}"
        with self.lock:
            self.workers[idx]["stage"] = text
            self.log.appendleft(message)
        print(message, flush=True)

    def set_site(self, idx, name):
        # 图片和面板使用的版本号必须同时清除，避免换站后请求旧预览。
        with self.lock:
            self.workers[idx]["site"] = name
            self.workers[idx].pop("image", None)
            self.images.pop(idx, None)

    def make_bridge(self, idx):
        bridge = Bridge(self.opts.ld, idx, self.opts.package)
        bridge.driver = self.opts.ui
        return bridge

    def make_session(self, idx, session_type, bridge, report):
        return session_type(
            bridge,
            report,
            self.halt.is_set,
            lambda frame: self.preview(idx, frame),
            self.opts.observe,
        )

    def finish_session(self, idx, session, *, grouped=False):
        if session is not None:
            if grouped:
                self.report(idx, f"本轮配置请求 {session.feed.reads} 次")
            try:
                session.close()
            except (OSError, DeviceError, ValueError) as exc:
                with self.lock:
                    self.restore_errors.add(idx)
                self.report(idx, "恢复未确认，请核对设备当前配置 · " + type(exc).__name__)
                return
            if grouped and session.previous is not None:
                self.report(idx, "已恢复原配置")
        if not grouped:
            self.report(idx, "已暂停" if self.halt.is_set() else "已结束")

    def preview(self, idx, frame):
        frame = frame.copy()
        frame.thumbnail((640, 360))
        buf = BytesIO()
        frame.save(buf, "JPEG", quality=78)
        with self.lock:
            self.images[idx] = buf.getvalue()
            self.workers[idx]["image"] = time.monotonic_ns()

    def status(self):
        with self.lock:
            return {
                "busy": self.busy(),
                "aggregate": self.store.aggregate,
                "recheck": self.store.recheck,
                "full": self.store.full,
                "latest": self.store.latest,
                "alternate": self.store.alternate,
                "stopping": self.halt.is_set() and self.busy(),
                "instances": self.opts.instances,
                "driver": self.opts.ui,
                "report_folder": self.report_folder,
                "export_error": self.export_error,
                "restore_errors": sorted(self.restore_errors),
                "workers": [dict(w) for w in self.workers.values()],
                "log": list(self.log),
                "rows": self.store.rows(),
                "config": self.opts.config.name,
            }

    def start(self, only=None):
        with self.lock:
            if self.busy():
                raise ValueError("已有检测正在进行")
            if only is None:
                self.store.retry_device_errors()
            self.halt.clear()
            self.workers.clear()
            self.images.clear()
            self.restore_errors.clear()
            self.export_error = False
            self.report_folder = ""
            indexes = self.opts.instances if only is None else self.opts.instances[:1]
            self.threads = [
                threading.Thread(target=self.worker, args=(i, only), name=f"LD-{i}")
                for i in indexes
            ]
            for i, t in zip(indexes, self.threads):
                self.workers[i] = {"index": i, "site": "", "stage": "等待任务"}
                t.start()
            self.supervisor = threading.Thread(target=self.finalize, name="LD-export")
            self.supervisor.start()

    def finalize(self):
        for thread in self.threads:
            thread.join()
        try:
            folder, count = self.store.export()
            message = f"已自动导出，入选 {count} 站 · {folder}"
            with self.lock:
                self.report_folder = str(folder)
        except (OSError, ValueError, ImportError, RuntimeError) as exc:
            with self.lock:
                self.export_error = True
            message = (
                f"自动导出失败（{type(exc).__name__}），请检查依赖与目录权限后重新导出"
            )
        with self.lock:
            self.log.appendleft(message)
        print(message, flush=True)

    def worker(self, idx, only):
        def report(text):
            self.report(idx, text)

        if self.store.full:
            from .full import run_full

            run_full(self, idx, report, only)
            return
        if self.store.aggregate and only is None:
            from .aggregate import run_batch

            run_batch(self, idx, report)
            return

        session_type = Session
        if self.store.recheck:
            from .aggregate import RecheckSession

            session_type = RecheckSession
        b = self.make_bridge(idx)
        session = None
        errors = 0
        job = None
        try:
            while job is not None or not self.halt.is_set():
                if job is None:
                    job = self.store.claim(idx, only)
                if not job:
                    break
                site = self.store.sites[job["site"]]
                self.set_site(idx, site["name"])
                try:
                    for turn in range(self.opts.retries + 1):
                        if self.halt.is_set():
                            raise Interrupted()
                        try:
                            if session is None:
                                report("连接雷电")
                                b.connect(self.opts.apk)
                                session = self.make_session(idx, session_type, b, report)
                            result = session.attempt(self.store.cfg, site, job["word"])
                            if (
                                result.get("line_attempts")
                                or result["status"]
                                not in ("timeout", "failed", "no_detail")
                                or turn == self.opts.retries
                            ):
                                break
                            report("同站重试当前样本")
                        except DeviceError as exc:
                            if turn == self.opts.retries:
                                raise
                            report(f"{exc}，尝试恢复")
                            if self.halt.wait(2):
                                raise Interrupted()
                            b.close()
                            b.connect(self.opts.apk, wait=30)
                            if session:
                                b.launch()
                                time.sleep(1)
                                session.dismiss_update(b.ui())
                    errors = 0
                    result["tries"] = turn + 1
                except Interrupted:
                    result = {"status": "pending"}
                except DeviceError as exc:
                    errors += 1
                    result = {"status": "device", "note": str(exc)}
                except (
                    OSError,
                    RuntimeError,
                    ValueError,
                    LookupError,
                    TypeError,
                    AttributeError,
                ) as exc:
                    errors = 3
                    result = {"status": "error", "note": type(exc).__name__}
                job = self.store.finish(
                    job,
                    result,
                    idx,
                    continue_site=errors < 3 and not self.halt.is_set(),
                )
                report(
                    site["name"]
                    + " · "
                    + LABELS[result["status"]]
                    + " "
                    + result.get("note", "")
                )
                if errors >= 3:
                    report("连续设备或程序错误，停止此实例")
                    break
        finally:
            self.finish_session(idx, session)

    def join(self):
        if self.supervisor:
            while self.supervisor.is_alive():
                self.supervisor.join(0.4)
