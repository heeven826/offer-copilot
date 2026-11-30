"""Chrome 接管与登录态管理（基于 DrissionPage）。

工作方式：
- 若 debug_port 上已有 Chrome 调试实例在运行 → 直接接管（复用登录态）；
- 否则用项目内独立的 user_data_dir 启动本机 Chrome（首次需扫码登录一次，
  之后登录态持久保存在 chrome_profile/ 中）。
"""
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

from DrissionPage import Chromium, ChromiumOptions
from loguru import logger

from .risk import check_risk

ZHIPIN_HOME = "https://www.zhipin.com/"


def _port_open(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", int(port)), timeout=0.5):
            return True
    except OSError:
        return False


def _chrome_path() -> str:
    """常见 Chrome 安装路径（Windows/macOS/Linux 都尽量覆盖）。"""
    if sys.platform == "win32":
        bases = [os.environ.get("PROGRAMFILES", r"C:\Program Files"),
                 os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)"),
                 os.environ.get("LOCALAPPDATA", "")]
        for b in bases:
            if b:
                p = Path(b) / "Google" / "Chrome" / "Application" / "chrome.exe"
                if p.exists():
                    return str(p)
    elif sys.platform == "darwin":
        p = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
        if p.exists():
            return str(p)
    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser"):
        from shutil import which
        found = which(name)
        if found:
            return found
    return ""


class BossBrowser:
    def __init__(self, cfg: dict, project_root: Path):
        b = cfg.get("browser", {})
        self.port = b.get("debug_port", 9222)
        self.auto_launch = b.get("auto_launch", True)
        self.user_data_dir = (project_root / b.get("user_data_dir", "./chrome_profile")).resolve()
        self.browser = None
        self.tab = None

    def _launch_detached(self) -> bool:
        """用独立进程拉起 Chrome（R37-1：避免随父命令结束被回收）。

        DrissionPage 默认把 Chrome 作为当前 Python 进程的子进程，CLI 一退出
        Chrome 就被回收，表现为"每隔一阵就 chrome_not_running"。这里用
        DETACHED_PROCESS / 新会话方式启动，命令结束后浏览器继续存活。
        """
        exe = _chrome_path()
        if not exe:
            logger.debug("未找到 Chrome 可执行文件，交给 DrissionPage 拉起")
            return False
        args = [exe,
                f"--remote-debugging-port={self.port}",
                f"--user-data-dir={self.user_data_dir}",
                "--no-first-run", "--no-default-browser-check"]
        try:
            flags = 0
            if sys.platform == "win32":
                flags = (subprocess.DETACHED_PROCESS       # 0x8
                         | subprocess.CREATE_NEW_PROCESS_GROUP)  # 0x200
            subprocess.Popen(args, creationflags=flags, close_fds=True,
                             stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
            logger.info(f"已用独立进程启动 Chrome (port={self.port})")
            return True
        except Exception as e:
            logger.debug(f"独立进程启动 Chrome 失败，回退: {e}")
            return False

    def connect(self):
        """连接/启动 Chrome，返回可用的 tab 对象。

        browser.auto_launch=false 时：调试端口未开则立即报错（不尝试拉起），
        供受限桌面/沙箱环境避免 30 秒拉起超时；默认 true 保持冷启动能力。
        """
        import socket
        if not self.auto_launch:
            try:
                with socket.create_connection(
                        ("127.0.0.1", int(self.port)), timeout=0.5):
                    pass   # 端口开，正常接管
            except OSError:
                raise RuntimeError(
                    f"chrome_not_running：调试端口 {self.port} 未开且 auto_launch=false。"
                    f"请在**宿主终端**手动启动（不要从会被回收的子进程/沙箱里起）："
                    f"chrome --remote-debugging-port={self.port} "
                    "--user-data-dir=./chrome_profile（然后重跑，CLI 会自动接管）")
        # R37-1：先用**独立进程**拉起 Chrome（脱离父进程，命令结束后不被回收），
        # 再让 DrissionPage 接管；失败才回退它自己的拉起逻辑。
        if self.auto_launch and not _port_open(self.port):
            if self._launch_detached():
                for _ in range(40):                 # 最多等 20s
                    if _port_open(self.port):
                        break
                    time.sleep(0.5)

        opts = ChromiumOptions()
        opts.set_local_port(self.port)
        opts.set_user_data_path(str(self.user_data_dir))
        # 降低自动化特征
        opts.set_argument("--disable-blink-features=AutomationControlled")
        # R28-1：最小化窗口会让聊天编辑器塌成 0 高度、发送静默失败 —— 拉起时最大化
        opts.set_argument("--start-maximized")
        # 注意：不使用 headless —— 无头模式极易被识别

        self.browser = Chromium(opts)   # 已有实例则自动接管
        self.tab = self.browser.latest_tab
        logger.info(f"Chrome 已连接，当前页面: {self.tab.url}")
        return self.tab

    def open(self, url: str):
        """打开 URL 并做风控检查。"""
        self.tab.get(url)
        check_risk(self.tab)
        return self.tab

    # ---------- 登录 ----------

    def ensure_login(self, timeout: int = 300) -> bool:
        """确认已登录；未登录则提示扫码，程序自动轮询检测（不反复刷新页面）。"""
        self.open(ZHIPIN_HOME)
        start = time.time()
        prompted = False
        while time.time() - start < timeout:
            if self._looks_logged_in():
                logger.success("登录态正常")
                return True
            if not prompted:
                logger.warning("未检测到登录态 —— 请在弹出的浏览器窗口中扫码登录，"
                               "登录成功后程序会自动继续（无需其他操作）")
                prompted = True
            time.sleep(5)
        logger.error("等待登录超时")
        return False

    def session_alive(self, max_wait: int = 10) -> bool:
        """真实登录态复核：cookie 可能存在但服务端会话已失效（假阳性）。

        打开期望页看「期望职位标签」是否渲染——只有真登录才会出现。
        """
        from .expect_page import EXPECT_URL, SELECTORS as EP_SEL
        try:
            self.tab.get(EXPECT_URL)
            deadline = time.time() + max_wait
            while time.time() < deadline:
                try:
                    if self.tab.eles(EP_SEL["expect_tabs"], timeout=2):
                        return True
                except Exception:
                    pass
                time.sleep(1.5)
        except Exception:
            pass
        return False

    def _looks_logged_in(self) -> bool:
        """粗略判断登录态。

        TODO(字段提取阶段一起校准)：改用更可靠的元素判断（如头像/用户名节点）。
        当前逻辑：Boss直聘登录后会种下 wt2 / bst 等 cookie。
        注：DrissionPage 的 cookies() 返回 dict 列表。
        """
        try:
            names = {c["name"] if isinstance(c, dict) else c.name()
                     for c in self.tab.cookies()}
        except Exception:
            return False
        return bool(names & {"wt2", "bst", "wbg", "bstbai"})
