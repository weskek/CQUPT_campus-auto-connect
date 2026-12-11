"""Windows 校园网守护程序；断网后使用 Edge 操作真实登录页。"""
from __future__ import annotations

import argparse
import ctypes
from ctypes import wintypes
import getpass
import gzip
import http.cookiejar
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import subprocess
import sys
import time
import urllib.request
import zlib

ROOT = Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent
GATEWAY = "http://192.168.200.2"
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) CampusReconnect/1.0"
CARRIERS = {
    "1": ("联通", "@unicom"),
    "2": ("移动", "@cmcc"),
    "3": ("电信", "@telecom"),
    "4": ("教师", "@xyw"),
}


class SafeError(Exception):
    """允许写入日志的错误，不包含原始 URL、账号或密码。"""


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Http:
    def __init__(self, timeout=5, settings=None):
        self.timeout = timeout
        self.settings = settings or {}
        # 直接检测当前电脑网络，避免本地代理和认证跳转造成误判。
        self.opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}),
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()),
            NoRedirect(),
        )

    def get(self, url):
        request = urllib.request.Request(url, headers={
            "User-Agent": USER_AGENT, "Accept-Encoding": "identity",
            "Cache-Control": "no-cache", "Pragma": "no-cache",
        })
        with self.opener.open(request, timeout=self.timeout) as response:
            body = response.read(1024 * 1024)
            encoding = response.headers.get("Content-Encoding", "").lower()
            if encoding == "gzip" or body.startswith(b"\x1f\x8b"):
                body = gzip.decompress(body)
            elif encoding == "deflate":
                body = zlib.decompress(body)
            return response.status, body


def internet_available(http):
    # HTTPS 必须通过正常证书验证；不跟随跳转，不把认证页面当成联网成功。
    probes = (
        ("https://www.msftconnecttest.com/connecttest.txt", 200, b"Microsoft Connect Test"),
        ("https://connectivitycheck.platform.hicloud.com/generate_204", 204, b""),
        ("https://www.baidu.com/", 200, b"baidu"),
    )
    for url, status, expected in probes:
        try:
            actual, body = http.get(url)
            if actual == status and (
                body == expected if status == 204 else expected in body
            ):
                return True
        except Exception:
            continue
    return False


def login(http, credentials):
    from browser_login import BrowserLoginError, login_in_browser
    try:
        return login_in_browser(credentials, http.settings, lambda: (ROOT / "stop.flag").exists())
    except BrowserLoginError as error:
        raise SafeError(str(error)) from None


class DataBlob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_ubyte))]


def dpapi(data, decrypt=False):
    if os.name != "nt":
        raise SafeError("凭据加密功能仅支持 Windows")
    crypt = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    operation = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    operation.argtypes = [ctypes.POINTER(DataBlob), ctypes.c_void_p, ctypes.POINTER(DataBlob),
                          ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(DataBlob)]
    operation.restype = wintypes.BOOL
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    buffer = ctypes.create_string_buffer(data)
    source = DataBlob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte)))
    target = DataBlob()
    if not operation(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(target)):
        raise SafeError("Windows 凭据加解密失败，请使用保存凭据时的 Windows 用户")
    try:
        return ctypes.string_at(target.pbData, target.cbData)
    finally:
        kernel.LocalFree(target.pbData)


def save_credentials(account, password, carrier="@unicom"):
    if not account.strip() or not password:
        raise SafeError("账号和密码不能为空")
    if carrier not in {suffix for _, suffix in CARRIERS.values()}:
        raise SafeError("运营商选项无效")
    protected = dpapi(json.dumps({"account": account.strip(), "password": password, "carrier": carrier}).encode())
    temporary = ROOT / "credentials.tmp"
    temporary.write_bytes(protected)
    temporary.replace(ROOT / "credentials.bin")


def load_credentials():
    try:
        data = json.loads(dpapi((ROOT / "credentials.bin").read_bytes(), decrypt=True))
        if not isinstance(data.get("account"), str) or not isinstance(data.get("password"), str):
            raise ValueError()
        return data
    except SafeError:
        raise
    except Exception:
        raise SafeError("无法读取凭据，请先运行 setup.cmd") from None


class Monitor:
    def __init__(self, http, credentials, config, clock=time.monotonic, check=internet_available, authenticate=login):
        self.http, self.credentials, self.config = http, credentials, config
        self.clock, self.check, self.authenticate = clock, check, authenticate
        self.failures = 0
        self.retry_at = 0
        self.delay = config["retry_seconds"]
        self.state = None
        self.attempts = 0

    def note(self, state, text):
        if state != self.state:
            logging.info(text)
            self.state = state

    def tick(self, once=False):
        if self.check(self.http):
            self.failures = 0
            self.retry_at = 0
            self.delay = self.config["retry_seconds"]
            self.attempts = 0
            self.note("online", "外网正常，无需登录")
            return True
        self.failures += 1
        self.note("offline", "外网检测失败，等待连续失败确认")
        if (not once and self.failures < self.config["failure_threshold"]) or self.clock() < self.retry_at:
            return False
        # 请求开始前也检查停止标记。
        if (ROOT / "stop.flag").exists():
            return False
        try:
            self.attempts += 1
            logging.info("第 %d 次重连：启动浏览器进行联通认证（不限次数）", self.attempts)
            result = self.authenticate(self.http, self.credentials)
            if result == "online":
                self.failures = 0
                self.retry_at = 0
                self.delay = self.config["retry_seconds"]
                self.attempts = 0
                self.note("online", "外网正常（浏览器已验证）")
                return True
        except SafeError as error:
            logging.warning("%s", error)
        except Exception:
            logging.error("发生内部异常，已隐藏请求详情；将在冷却后重试")
        self.retry_at = self.clock() + self.delay
        logging.info("本次未恢复网络，%d 秒后继续尝试（不限次数、不限断网时长）", self.delay)
        self.delay = min(self.delay * 2, self.config["max_retry_seconds"])
        return False


def instance_lock(filename="instance.lock"):
    import msvcrt
    handle = (ROOT / filename).open("a+b")
    handle.seek(0)
    if not handle.read(1):
        handle.write(b"0")
        handle.flush()
    handle.seek(0)
    try:
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        handle.close()
        raise SafeError("校园网守护程序已经在运行") from None
    return handle


def setup_logging(filename="campus.log"):
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", handlers=[
        RotatingFileHandler(ROOT / filename, maxBytes=1024 * 1024, backupCount=2, encoding="utf-8"),
        logging.StreamHandler(),
    ])


def stop_requested():
    return (ROOT / "stop.flag").exists()


def wait_for_stop(seconds):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline and not stop_requested():
        time.sleep(min(0.5, max(0, deadline - time.monotonic())))


def run_forever(monitor, config, stopped=stop_requested, wait=wait_for_stop):
    logging.info("校园网守护程序已启动：断网期间不限次数、持续重连")
    while not stopped():
        try:
            monitor.tick()
        except Exception:
            # 包括网络检查等尚未进入认证处理的异常；不输出可能含凭据的原文。
            logging.error("本轮监测发生异常，程序继续运行，稍后重新检测")
        wait(config["check_interval_seconds"])
    logging.info("校园网守护程序已收到手动停止请求")


def keep_worker_running(spawn, stopped=stop_requested, wait=wait_for_stop):
    """工作进程无论退出码是否为零，只要没有手动停止就重新启动。"""
    while not stopped():
        try:
            worker = spawn()
            while worker.poll() is None:
                if stopped():
                    try:
                        worker.wait(timeout=120)
                    except subprocess.TimeoutExpired:
                        # 只终止本守护程序创建的工作进程及其独立浏览器。
                        subprocess.run(["taskkill", "/PID", str(worker.pid), "/T", "/F"],
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=15)
                    return
                wait(1)
        except Exception:
            logging.error("工作进程启动或监测异常，将继续重试")
        if not stopped():
            logging.warning("工作进程已退出，10 秒后重新启动（不限重启次数）")
            wait(10)


def supervise():
    lock = instance_lock("watchdog.lock")
    try:
        (ROOT / "stop.flag").unlink(missing_ok=True)
        logging.info("进程守护已启动；工作进程异常退出时自动拉起")
        def spawn():
            return subprocess.Popen(
                worker_command(),
                cwd=str(ROOT), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        keep_worker_running(spawn)
        logging.info("进程守护已按手动停止请求退出")
        return 0
    finally:
        lock.close()


def worker_command():
    if getattr(sys, "frozen", False):
        return [sys.executable, "--worker"]
    return [sys.executable, "-B", str(ROOT / "campus_connect.py"), "--worker"]


def self_test():
    # 只使用虚拟数据和本地 HTML，不访问校园网或读取真实凭据。
    from playwright.sync_api import sync_playwright
    dummy = b"campus-environment-test"
    if dpapi(dpapi(dummy), decrypt=True) != dummy:
        raise SafeError("Windows 凭据加密自检失败")
    print("Windows 凭据加密：正常")
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="msedge", headless=True, timeout=30000)
        try:
            page = browser.new_page()
            page.set_content('<input name="environment-check" value="ready">')
            if page.locator('[name="environment-check"]').input_value() != "ready":
                raise SafeError("Edge 页面控制自检失败")
        finally:
            browser.close()
    print("Edge 浏览器与 Playwright：正常")
    print("环境检查通过，未提交校园网登录。")
    return 0


def main():
    parser = argparse.ArgumentParser(description="校园网自动重连")
    parser.add_argument("--setup", action="store_true", help="交互式保存加密凭据")
    parser.add_argument("--once", action="store_true", help="立即检测一次；仅断网时尝试登录")
    parser.add_argument("--check", action="store_true", help="仅检测网络，不提交登录")
    parser.add_argument("--supervise", action="store_true", help="持续重连，并在工作进程退出后自动重启")
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--self-test", action="store_true", help="检查加密与 Edge 控制，不访问校园网")
    args = parser.parse_args()
    if args.self_test:
        return self_test()
    if args.setup:
        account = input("校园网账号：")
        password = getpass.getpass("校园网密码（不回显）：")
        print("选择运营商：")
        for key, (name, _) in CARRIERS.items():
            print(f"  {key}. {name}")
        while True:
            choice = input("请输入编号 [1-4]（默认 1 联通）：").strip() or "1"
            if choice in CARRIERS:
                break
            print("请输入 1、2、3 或 4。")
        carrier_name, carrier = CARRIERS[choice]
        save_credentials(account, password, carrier)
        print(f"账号、密码和运营商（{carrier_name}）已通过 Windows DPAPI 加密保存。")
        return 0
    setup_logging("watchdog.log" if args.supervise else "campus.log")
    if args.supervise:
        return supervise()
    config = json.loads((ROOT / "config.json").read_text(encoding="utf-8-sig"))
    required = ("check_interval_seconds", "failure_threshold", "retry_seconds", "max_retry_seconds", "timeout_seconds",
                "browser_timeout_seconds", "browser_verify_seconds")
    if any(not isinstance(config.get(k), int) or config[k] < 1 for k in required):
        raise SafeError("config.json 中的间隔和次数必须为正整数")
    if config["retry_seconds"] > config["max_retry_seconds"]:
        raise SafeError("初始重试间隔不能超过最大重试间隔")
    http = Http(config["timeout_seconds"], config)
    if args.check:
        online = internet_available(http)
        logging.info("仅检测结果：%s", "外网正常" if online else "外网不可用")
        return 0 if online else 1
    lock = instance_lock()
    try:
        if not args.worker:
            (ROOT / "stop.flag").unlink(missing_ok=True)
        monitor = Monitor(http, load_credentials(), config)
        if args.once:
            verified = monitor.tick(once=True)
            # 登录后再检测一次实际外网，不只信任接口的成功返回。
            online = verified or internet_available(http)
            logging.info("单次运行结果：%s", "外网正常" if online else "外网尚未恢复，可查看日志")
            return 0 if online else 1
        run_forever(monitor, config)
        return 0
    finally:
        lock.close()


if __name__ == "__main__":
    if os.name == "nt":
        ctypes.windll.kernel32.SetConsoleOutputCP(65001)
        ctypes.windll.kernel32.SetConsoleCP(65001)
    for console_stream in (sys.stdin, sys.stdout, sys.stderr):
        if console_stream is not None and hasattr(console_stream, "reconfigure"):
            console_stream.reconfigure(encoding="utf-8", errors="replace")
    try:
        sys.exit(main())
    except SafeError as error:
        if not logging.getLogger().handlers:
            setup_logging()
        logging.error("%s", error)
        sys.exit(2)
    except KeyboardInterrupt:
        sys.exit(0)
    except Exception:
        if not logging.getLogger().handlers:
            setup_logging()
        logging.error("启动失败，请检查配置文件、Python 环境和目录读写权限")
        sys.exit(2)
