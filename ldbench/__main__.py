"""在项目根目录执行 python -m ldbench --help。"""

import argparse
import json
import socket
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from .bridge import PACKAGE, ROOT, Bridge, DeviceError, find_ld, instances
from .runner import Runner
from .store import DEFAULT_ROUNDS, LABELS, QUALITY, Store, blocked_plugins, config


def panel(runner, port):
    page = Path(__file__).with_name("panel.html").read_bytes()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, value, code=200, mime="application/json"):
            raw = (
                value
                if isinstance(value, bytes)
                else json.dumps(value, ensure_ascii=False).encode()
            )
            self.send_response(code)
            for k, v in [
                ("Content-Type", mime),
                ("Cache-Control", "no-store"),
                ("Content-Length", str(len(raw))),
                ("X-Content-Type-Options", "nosniff"),
                ("X-Frame-Options", "DENY"),
                (
                    "Content-Security-Policy",
                    "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'",
                ),
            ]:
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(raw)

        def allowed(self):
            host = f"127.0.0.1:{self.server.server_port}"
            return (
                self.headers.get("Host") == host
                and self.headers.get("Origin", "http://" + host) == "http://" + host
            )

        def do_GET(self):
            if not self.allowed():
                return self.reply({}, 403)
            path = urlsplit(self.path).path
            if path == "/":
                return self.reply(page, mime="text/html; charset=utf-8")
            if path == "/state":
                return self.reply(
                    {**runner.status(), "labels": LABELS, "quality_labels": QUALITY}
                )
            if path.startswith("/img/") and path[5:].isdigit():
                image = runner.images.get(int(path[5:]))
                if image:
                    return self.reply(image, mime="image/jpeg")
            return self.reply({}, 404)

        def do_POST(self):
            if (
                self.path != "/control"
                or not self.allowed()
                or self.headers.get("X-LD-Control") != "1"
            ):
                return self.reply({}, 403)
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length < 512:
                    raise ValueError("请求大小错误")
                params = json.loads(self.rfile.read(length))
                if not isinstance(params, dict):
                    raise TypeError("请求格式错误")
                action = params.get("action")
                i = params.get("index")
                if action in ("retry", "mark") and (
                    type(i) is not int or not 0 <= i < len(runner.store.sites)
                ):
                    raise ValueError("站点不存在")
                with runner.lock:
                    if action == "pause":
                        runner.halt.set()
                    elif action == "shutdown":
                        if runner.busy():
                            raise ValueError("请先暂停并等待恢复原配置")
                        self.reply({"message": "本地服务已停止"})
                        self.server.shutdown()
                        return
                    elif action == "start":
                        runner.start()
                    elif action == "mark":
                        runner.store.mark(i, params.get("mark"))
                    elif action == "retry":
                        if runner.busy():
                            raise ValueError("请先暂停并等待恢复原配置")
                        runner.store.reset(i)
                        runner.start(i)
                    elif action == "export":
                        folder, count = runner.store.export()
                        return self.reply(
                            {
                                "message": f"已导出报告，符合自动入选条件的站点 {count} 个。目录 {folder}"
                            }
                        )
                    else:
                        raise ValueError("未知操作")
                self.reply({"message": "操作已提交"})
            except (ValueError, TypeError) as exc:
                self.reply({"message": str(exc)}, 400)
            except OSError:
                self.reply({"message": "无法写入报告，请检查目录权限"}, 500)

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def locks(indexes, key):
    held = []
    for k in [*(f"instance-{i}" for i in indexes), f"queue-{key}"]:
        import hashlib

        s = socket.socket()
        port = 32000 + int(hashlib.sha256(k.encode()).hexdigest()[:8], 16) % 15000
        try:
            s.bind(("127.0.0.1", port))
        except OSError:
            s.close()
            raise ValueError("实例或队列已被占用") from None
        held.append(s)
    return held


def main():
    p = argparse.ArgumentParser(description="LDPlayer TVBox 测试台")
    p.add_argument(
        "mode", nargs="?", choices=("panel", "run", "doctor", "export"), default="panel"
    )
    p.add_argument("--config", type=Path, default=ROOT / "tvbox.json")
    p.add_argument("--latest", action="store_true", help="全量分组核验热播剧最新集，独立记录进度")
    p.add_argument("--alternate", type=Path, metavar="PASSED_JSON",
                   help="排除这份已入选配置，换片逐站复查其余站点")
    p.add_argument(
        "--checks", type=Path, help="使用对应站点校验 CSV，阻止校验不符的插件运行"
    )
    p.add_argument("--ld", help="雷电安装目录")
    p.add_argument(
        "--aggregate",
        type=int,
        metavar="N",
        help="选取 N 个直连站，按词聚合搜索再按来源筛选",
    )
    p.add_argument("--instances", default="0", help="实例索引，逗号分隔")
    p.add_argument(
        "--recheck", action="store_true", help="单源复查聚合未命中站点或最新集未确认项"
    )
    p.add_argument(
        "--full", action="store_true", help="全量依赖核查、分批搜索和分类检测"
    )
    p.add_argument(
        "--retry-misses", action="store_true", help="全量聚合未命中的站点转单站复核"
    )
    p.add_argument(
        "--reuse-aggregate",
        type=int,
        metavar="N",
        help="全量首测时复用同配置的 N 站聚合和单源复核结果",
    )
    p.add_argument("--package", default=PACKAGE)
    p.add_argument("--ui", choices=("u2", "adb"), default="u2", help="控件读取方式")
    p.add_argument("--autostart", action="store_true", help="打开面板并自动开始或续测")
    p.add_argument("--apk", type=Path, help="指定仅在缺少应用时安装的 APK")
    p.add_argument("--site", action="append", help="限定站点名称或 key，可重复")
    p.add_argument(
        "--keyword", action="append", default=[], help="自定义关键词，可重复"
    )
    p.add_argument("--rounds", type=int, choices=range(1, 6), default=DEFAULT_ROUNDS)
    p.add_argument(
        "--observe", type=int, choices=range(5, 61), default=15, metavar="5..60"
    )
    p.add_argument("--retries", type=int, choices=(0, 1, 2), default=2)
    p.add_argument("--port", type=int, default=8759)
    p.add_argument("--open", action="store_true", help="打开本地管理面板")
    p.add_argument("--fresh", action="store_true", help="重新测试本队列，保留历史")
    o = p.parse_args()
    try:
        if o.alternate:
            if o.latest or o.recheck or o.retry_misses:
                raise ValueError("换片复查直接使用单站模式，不能混用其他片单或复核参数")
            o.latest = True
        if o.latest:
            if o.keyword or o.rounds != DEFAULT_ROUNDS or o.reuse_aggregate is not None:
                raise ValueError("最新集检测使用独立片单，不能混用其他关键词、轮数或旧样本")
            if o.observe < 15:
                raise ValueError("最新集检测需要至少 15 秒播放观察")
            o.full = True
        o.instances = list(dict.fromkeys(int(x) for x in o.instances.split(",")))
        if not all(0 <= i <= 99 for i in o.instances):
            raise ValueError("实例编号错误")
        if o.mode != "export":
            o.ld = find_ld(o.ld)
            Bridge(o.ld, o.instances[0], o.package)
        if o.mode == "doctor":
            states = instances(o.ld)
            print("雷电", o.ld)
            for idx in o.instances:
                print(states.get(idx, "实例不存在"))
                dev = Bridge(o.ld, idx, o.package).connect(launch=False, wait=8)
                print(dev.serial, dev.shell("wm", "size"), o.package)
            return
        data = config(o.config)
        blocked = blocked_plugins(o.checks, data["sites"]) if o.checks else set()
        if o.alternate:
            from .store import remaining_sites

            data = remaining_sites(data, config(o.alternate))
        if o.site:
            selected = [
                s for s in data["sites"] if s["name"] in o.site or s["key"] in o.site
            ]
            if not selected or any(
                not any(t in (x["name"], x["key"]) for x in selected) for t in o.site
            ):
                raise ValueError("配置中没有指定站点")
            data = {**data, "sites": selected}
        if o.recheck and not o.latest and o.aggregate is None:
            raise ValueError("--recheck 需要指定原队列的 --aggregate N 或 --latest")
        if o.latest and o.recheck and o.fresh:
            raise ValueError("最新集复核需要保留首轮记录，不能同时重置")
        if o.full and (o.aggregate is not None or len(o.instances) != 1):
            raise ValueError("全量模式使用一个实例，不能同时指定 --aggregate")
        if o.retry_misses and (not o.full or o.reuse_aggregate is not None):
            raise ValueError("--retry-misses 需要 --full 且不复用旧聚合结果")
        if o.reuse_aggregate is not None and (not o.full or o.fresh):
            raise ValueError("复用结果需要 --full 且不能与 --fresh 同用")
        if o.aggregate is not None:
            from .aggregate import select_sites

            if len(o.instances) != 1:
                raise ValueError("聚合检测一次使用一个实例")
            data = select_sites(data, o.aggregate, blocked)
            blocked = set()
        store = Store(
            data,
            o.keyword,
            rounds=o.rounds,
            profile=[o.package, o.observe],
            blocked=blocked,
            aggregate=o.aggregate is not None,
            full=o.full,
            latest=o.latest,
            alternate=bool(o.alternate),
            retry_misses=o.retry_misses,
        )
        if o.recheck and not o.latest:
            from .aggregate import recheck_store

            store = recheck_store(store, [o.package, o.observe])
        print("检测队列", store.folder, flush=True)
        if o.mode == "export":
            print(store.export())
            return
        held = locks(o.instances, store.key)
        runner = Runner(store, o)
        if o.fresh:
            store.reset()
        server = None
        try:
            if o.latest and o.recheck:
                print("最新集新增单站复核", store.queue_latest_reviews(), flush=True)
            if o.mode == "panel":
                server = panel(runner, o.port)
                link = f"http://127.0.0.1:{server.server_port}/"
                print("测试台", link, "· Ctrl+C 退出", flush=True)
                if o.autostart:
                    runner.start()
                if o.open:
                    webbrowser.open(link)
                server.serve_forever()
            else:
                runner.start()
                runner.join()
                if (
                    runner.restore_errors
                    or runner.export_error
                    or any(
                        r["status"] in ("device", "error", "ocr_error", "pending", "running")
                        for r in store.rows()
                        if r["mark"] != "exclude"
                    )
                ):
                    raise SystemExit(2)
        except KeyboardInterrupt:
            runner.halt.set()
            print("等待恢复设备配置…", flush=True)
        finally:
            if server:
                server.server_close()
            runner.join()
            for sock in held:
                sock.close()
    except (DeviceError, OSError, ValueError) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    main()
