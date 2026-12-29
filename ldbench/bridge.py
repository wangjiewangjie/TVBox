"""Windows 雷电实例与 TVBox 遥控桥。只对指定实例发送命令。"""

from __future__ import annotations

import io
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from secrets import token_hex
from urllib.parse import urlencode
from urllib.request import ProxyHandler, Request, build_opener

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "work" / "ldbench"
PACKAGE = "com.github.tvbox.osc.jun"
HOME = "com.github.tvbox.osc.ui.activity.HomeActivity"
LOCAL = build_opener(ProxyHandler({}))
U2_PATH = "/data/local/tmp/ldbench-u2-3.15.4.apk"
RESTART_INTERVAL = 30 * 60


class DeviceError(RuntimeError):
    """设备或应用故障，不算站点失败。"""


class UiReader:
    """每个实例只建一次 UIAutomator2 服务。ADB 仍负责导航、截图与转发。"""

    def __init__(self, bridge):
        if (WORK / "python").is_dir() and str(WORK / "python") not in sys.path:
            sys.path.append(str(WORK / "python"))
        # 只影响本进程，保证驱动重连也使用同一个 ADB 服务。
        os.environ["ANDROID_ADB_SERVER_PORT"] = str(bridge.adb_port)
        os.environ["U2_APK_PATH"] = U2_PATH
        try:
            import adbutils
            import uiautomator2 as u2
            from uiautomator2.exceptions import BaseException as UiError
        except ImportError as exc:
            raise DeviceError(
                "缺少控件驱动，请安装 ldbench/requirements.txt 或选 --ui adb"
            ) from exc
        self.errors = (UiError, adbutils.AdbError, OSError, ValueError)
        try:
            dev = adbutils.AdbClient(host="127.0.0.1", port=bridge.adb_port).device(
                serial=bridge.serial
            )
            import stat

            mode = dev.sync.stat(U2_PATH).mode
            if mode and not stat.S_ISREG(mode):
                raise DeviceError("控件组件的临时路径被占用")
            self.client = u2.connect(dev, port=19082, timeout=8)
        except self.errors as exc:
            raise DeviceError("UIAutomator2 连接失败") from exc

    def read(self):
        try:
            return self.client.dump_hierarchy().encode("utf8")
        except self.errors as exc:
            raise DeviceError("UIAutomator2 控件读取失败") from exc

    def close(self):
        try:
            self.client.stop_uiautomator()
        except self.errors as exc:
            raise DeviceError("控件服务关闭未确认") from exc


def find_ld(folder=None):
    choices = [folder, os.getenv("LDPLAYER_HOME")]
    for disk in "CDEFGHI":
        for version in ("14", "9"):
            choices.extend(
                [
                    f"{disk}:/LDPlayer{version}",
                    f"{disk}:/leidian/LDPlayer{version}",
                    f"{disk}:/LDPlayer/LDPlayer{version}",
                ]
            )
    for loc in choices:
        if loc and all(
            (Path(loc) / name).is_file() for name in ("adb.exe", "ldconsole.exe")
        ):
            return Path(loc).resolve()
    raise DeviceError("未找到雷电，请用 --ld 指定安装目录")


def run(exe, *args, timeout=12, binary=False):
    try:
        p = subprocess.run(
            [str(exe), *map(str, args)],
            check=False,
            capture_output=True,
            timeout=timeout,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise DeviceError(f"{Path(exe).stem} 启动失败或命令超时") from exc
    if p.returncode:
        raise DeviceError(f"{Path(exe).stem} 执行失败（{p.returncode}）")
    if binary:
        return p.stdout
    try:
        return p.stdout.decode("utf8").strip()
    except UnicodeError:
        return p.stdout.decode("gb18030", "replace").strip()


def instances(folder):
    result = {}
    for line in run(folder / "ldconsole.exe", "list2").splitlines():
        cols = line.split(",")
        if len(cols) >= 7 and cols[0].isdigit():
            idx = int(cols[0])
            result[idx] = {"index": idx, "name": cols[1], "running": cols[4] == "1"}
    return result


@dataclass(frozen=True)
class Node:
    rid: str
    text: str
    rect: tuple[int, int, int, int]
    focused: bool = False
    scrollable: bool = False
    selected: bool = False

    @property
    def center(self):
        left, top, right, bottom = self.rect
        return (left + right) // 2, (top + bottom) // 2


def parse_ui(data, package):
    start = data.find(b"<hierarchy")
    end = data.rfind(b"</hierarchy>")
    if start < 0 or end < start:
        return []
    try:
        tree = ET.fromstring(data[start : end + 12])
    except ET.ParseError:
        return []
    nodes = []
    for el in tree.iter("node"):
        if el.get("package") != package:
            continue
        rect = tuple(map(int, re.findall(r"-?\d+", el.get("bounds", ""))))
        if len(rect) == 4 and rect[2] > rect[0] and rect[3] > rect[1]:
            nodes.append(
                Node(
                    el.get("resource-id", "").split("/")[-1],
                    el.get("text") or el.get("content-desc") or "",
                    rect,
                    el.get("focused") == "true",
                    el.get("scrollable") == "true",
                    el.get("selected") == "true",
                )
            )
    return nodes


def find(nodes, *ids):
    return next((n for rid in ids for n in nodes if n.rid == rid), None)


class Bridge:
    def __init__(self, folder, index, package=PACKAGE):
        if not re.fullmatch(r"[a-zA-Z][\w.]+", package) or not 0 <= index < 100:
            raise ValueError("实例或包名不正确")
        self.folder, self.index, self.package = Path(folder), index, package
        self.exe = Path(os.getenv("LDBENCH_ADB", self.folder / "adb.exe"))
        self.console = self.folder / "ldconsole.exe"
        self.adb_port = int(os.getenv("LDBENCH_ADB_PORT", "15437"))
        self.serial = ""
        self.forward = self.reverse = None
        self.driver = "adb"
        self.reader = None
        self.last_restart = None

    def connect(self, apk=None, launch=True, wait=90):
        state = instances(self.folder).get(self.index)
        if not state:
            raise DeviceError("雷电实例不存在")
        if not state["running"]:
            if not launch:
                raise DeviceError("实例未启动")
            run(self.console, "launch", "--index", self.index)
        port = 5555 + self.index * 2
        # 雷电会额外注册 emulator-xxxx；同一实例反向转发始终走显式 TCP 连接。
        target = f"127.0.0.1:{port}"
        end = time.monotonic() + wait
        while True:
            devices = run(self.exe, "-P", self.adb_port, "devices").splitlines()
            self.serial = target if target + "\tdevice" in devices else ""
            if self.serial and self.shell("getprop", "sys.boot_completed") == "1":
                break
            if time.monotonic() >= end:
                raise DeviceError("ADB 未就绪，请在雷电中开启本地 ADB")
            if not self.serial:
                run(self.exe, "-P", self.adb_port, "connect", target, timeout=6)
            time.sleep(2)
        if (
            not self.shell("pm", "list", "packages", self.package)
            .splitlines()
            .count("package:" + self.package)
        ):
            if not apk:
                raise DeviceError("缺少 TVBox，请通过 --apk 提供本地安装包")
            if "Success" not in self.adb(
                "install", str(Path(apk).resolve()), timeout=120
            ):
                raise DeviceError("APK 安装失败")
        return self

    def adb(self, *args, **kw):
        if not self.serial:
            raise DeviceError("未连接")
        return run(self.exe, "-P", self.adb_port, "-s", self.serial, *args, **kw)

    def recover_test_device(self):
        """仅恢复已在使用的雷电实例。正常退出或仍有后端进程时不关窗口。"""
        try:
            return self.connect(launch=False, wait=15)
        except DeviceError:
            rows = run(self.console, "list2").splitlines()
            row = next(
                (x.split(",") for x in rows if x.startswith(f"{self.index},")), []
            )
            if len(row) < 7 or row[4] != "1" or row[6] != "-1":
                raise
            # 长队列可能隔几小时再次失联。短时间内反复出错仍需停止排查。
            if (
                self.last_restart is not None
                and time.monotonic() - self.last_restart < RESTART_INTERVAL
            ):
                raise
            with socket.socket() as sock:
                sock.settimeout(5)
                if sock.connect_ex(("127.0.0.1", 5555 + self.index * 2)) != 10061:
                    raise
        # 雷电 14 有时只剩无后端的外壳，且实例端口明确拒绝连接。
        self.last_restart = time.monotonic()
        run(self.console, "quit", "--index", self.index, timeout=25)
        for _ in range(25):
            if not instances(self.folder).get(self.index, {}).get("running"):
                time.sleep(2)
                return self.connect(wait=120)
            time.sleep(1)
        raise DeviceError("测试实例窗口未正常退出")

    def shell(self, *args, **kw):
        return self.adb("shell", *args, **kw)

    def launch(self):
        self.shell("am", "start", "-n", f"{self.package}/{HOME}")

    def supports_python(self):
        """同包名的 Jun 有不同构建。只读取安装包目录，不执行其中的文件。"""
        for line in self.shell("pm", "path", self.package).splitlines():
            apk = line.removeprefix("package:").strip()
            if not re.fullmatch(r"/data/app/[A-Za-z0-9_./~+=-]+\.apk", apk):
                continue
            listing = self.shell("unzip", "-l", apk, timeout=15)
            if "libchaquopy_java.so" in listing and "stdlib-common.imy" in listing:
                return True
        return False

    def key(self, code):
        self.shell("input", "keyevent", code)

    def tap(self, node):
        self.shell("input", "tap", *node.center)

    def swipe_row(self, row, forward):
        left, _, right, _ = row.rect
        x, y = row.center
        distance = (right - left) // 4
        if not forward:
            distance = -distance
        self.shell("input", "swipe", x + distance, y, x - distance, y, 550)

    def ui(self):
        if self.driver == "u2":
            if self.reader is None:
                self.reader = UiReader(self)
            return self.app_nodes(self.reader.read())
        # 动画中的播放器可能让 uiautomator 等待十秒才返回控件。
        for i in range(2):
            try:
                raw = self.adb(
                    "exec-out",
                    "uiautomator",
                    "dump",
                    "/dev/tty",
                    binary=True,
                    timeout=15,
                )
                return self.app_nodes(raw)
            except DeviceError:
                if i == 1:
                    raise
                time.sleep(1.2)

    def app_nodes(self, raw):
        nodes = parse_ui(raw, self.package)
        # 只关闭 Jun 自身的文件访问提示。不给插件授予设备权限。
        if (
            not nodes
            and self.package == PACKAGE
            and b"com.android.permissioncontroller" in raw
        ):
            dialog = parse_ui(raw, "com.android.permissioncontroller")
            msg = find(dialog, "permission_message")
            if (
                msg
                and "“TVBox”" in msg.text
                and "其他文件" in msg.text
                and find(dialog, "permission_deny_button")
            ):
                self.key(4)
                print("已返回，未授予 TVBox 文件访问权限", flush=True)
        return nodes

    def frame(self):
        raw = self.adb("exec-out", "screencap", "-p", timeout=6, binary=True)
        try:
            return Image.open(io.BytesIO(raw)).convert("RGB")
        except OSError as exc:
            raise DeviceError("ADB 截图失败") from exc

    def bind(self, port):
        self.local_port = port
        self.forward = int(self.adb("forward", "tcp:0", "tcp:9978"))
        self.reverse = int(self.adb("reverse", "tcp:0", f"tcp:{port}"))

    def ensure_reverse(self):
        pair = f"tcp:{self.reverse} tcp:{self.local_port}"
        if pair not in self.adb("reverse", "--list"):
            self.adb(
                "reverse",
                "--no-rebind",
                f"tcp:{self.reverse}",
                f"tcp:{self.local_port}",
            )

    def action(self, action, **params):
        if hasattr(self, "local_port"):
            self.ensure_reverse()
            mapping = f"{self.serial} tcp:{self.forward} tcp:9978"
            if mapping not in self.adb("forward", "--list"):
                self.forward = int(self.adb("forward", "tcp:0", "tcp:9978"))
        req = Request(
            f"http://127.0.0.1:{self.forward}/action",
            data=urlencode(dict(do=action, **params)).encode(),
        )
        try:
            with LOCAL.open(req, timeout=4) as resp:
                return resp.read(512)
        except OSError as exc:
            raise DeviceError("TVBox 遥控端口 9978 未就绪") from exc

    def close(self):
        for mode in ("reverse", "forward"):
            port = getattr(self, mode)
            if port:
                try:
                    self.adb(mode, "--remove", f"tcp:{port}")
                except DeviceError:
                    print(f"雷电 {self.index} 的 {mode} 映射未能移除", flush=True)
                setattr(self, mode, None)
        if self.reader is not None:
            reader, self.reader = self.reader, None
            reader.close()


def single_config(cfg, site):
    return {
        **{
            k: v
            for k, v in cfg.items()
            if k not in ("sites", "lives", "urls", "storeHouse")
        },
        "sites": [site],
    }


class Feed:
    """独立的回环配置服务，每一轮更换地址并等待设备真正读取。"""

    def __init__(self):
        owner = self
        self.current = None
        self.reads = 0

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                item = owner.current
                if not item or self.path != item[0]:
                    self.send_error(404)
                    return
                _, data, event = item
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(data)
                owner.reads += 1
                event.set()

        self.http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.http.server_port
        threading.Thread(target=self.http.serve_forever, daemon=True).start()

    def publish(self, reverse, cfg, site):
        return self.publish_config(reverse, single_config(cfg, site))

    def publish_config(self, reverse, cfg):
        event = threading.Event()
        path = "/" + token_hex(16) + ".json"
        data = json.dumps(cfg, ensure_ascii=False).encode()
        self.current = path, data, event
        return f"http://127.0.0.1:{reverse}{path}", event

    def close(self):
        self.current = None
        self.http.shutdown()
        self.http.server_close()
