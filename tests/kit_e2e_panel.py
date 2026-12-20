#!/usr/bin/env python3
"""e2e_panel.py 的帮手（文件名不以 e2e 开头，CI 只跑 tests/e2e*.py 时不会把它当测试）。
  无头 Chrome / Edge（自己找，找不到返回 None）+ 只用 Python 写的 CDP（aiohttp 的 WebSocket，不依赖 Node / playwright）：
    · flatten 自动挂到插件页 iframe 的子目标（sandbox 不带 allow-same-origin → 一般是独立进程的 iframe 目标）；
      要是同一进程，就退回"主页面会话 + 那个 frame 的默认执行上下文"用 contextId 执行。
    · 收：未捕获异常（Runtime.exceptionThrown）、console 的 error / warning、Log 的 error、
      Network.loadingFailed、HTTP ≥ 400（responseReceived）、每个请求的 URL（给 loadingFailed 配对）。
    · 截图先试 iframe 目标的 Page.captureScreenshot（Chrome 不一定支持），不支持就截主页面
      （面板 iframe 铺满内容区，主页面截图里能看到它）。
  只给 tests/e2e_panel.py 用；用法看那个文件。
"""

import asyncio
import base64
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time

import aiohttp

BROWSER_PATHS = (
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
)

W, H = 1600, 1000


def find_browser():
    """第一个存在的 Chrome / Edge 可执行文件；都没有 → None（测试那边打「[没测] 没有浏览器」退出 0）"""
    for p in BROWSER_PATHS:
        if os.path.isfile(p):
            return p
    return None


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


class CDPError(RuntimeError):
    pass


class CDP:
    """一条到浏览器（或页面）的 WebSocket：发命令、等回执、把事件分给 handlers。
    flatten 的会话用 sessionId 顶格发（协议允许在根连接上直接指定子会话）。"""

    def __init__(self, ws, session):
        self.ws = ws
        self._http = session
        self.seq = 0
        self.pending = {}
        self.handlers = []
        self.closed = False
        self.task = None

    @classmethod
    async def connect(cls, ws_url):
        http = aiohttp.ClientSession()
        try:
            ws = await http.ws_connect(ws_url, max_msg_size=0, heartbeat=None)
        except Exception:
            await http.close()
            raise
        self = cls(ws, http)
        self.task = asyncio.create_task(self._recv())
        return self

    async def _recv(self):
        try:
            async for msg in self.ws:
                if msg.type != aiohttp.WSMsgType.TEXT:
                    continue
                try:
                    d = json.loads(msg.data)
                except ValueError:
                    continue
                mid = d.get("id")
                if mid is not None:
                    fut = self.pending.pop(mid, None)
                    if fut is not None and not fut.done():
                        if "error" in d:
                            fut.set_exception(CDPError(str((d.get("error") or {}).get("message") or d["error"])))
                        else:
                            fut.set_result(d.get("result") or {})
                    continue
                for fn in list(self.handlers):
                    try:
                        fn(d)
                    except Exception:  # noqa: BLE001  收集器出问题不能把收事件的那条协程带死
                        pass
        except Exception:
            pass
        finally:
            for fut in list(self.pending.values()):
                if not fut.done():
                    fut.set_exception(CDPError("CDP 连接断了"))
            self.pending.clear()

    async def send(self, method, params=None, session_id=None, timeout=20.0):
        if self.closed:
            raise CDPError("CDP 连接已经关了")
        self.seq += 1
        mid = self.seq
        fut = asyncio.get_running_loop().create_future()
        self.pending[mid] = fut
        msg = {"id": mid, "method": method}
        if params:
            msg["params"] = params
        if session_id:
            msg["sessionId"] = session_id
        await self.ws.send_json(msg)
        try:
            return await asyncio.wait_for(fut, timeout)
        except asyncio.TimeoutError:
            self.pending.pop(mid, None)
            raise CDPError(f"{method} 超时（{timeout} 秒）")

    async def close(self):
        self.closed = True
        try:
            await self.ws.close()
        except Exception:
            pass
        try:
            await self._http.close()
        except Exception:
            pass


class Browser:
    """无头浏览器 + 一个页面的主会话；收集事件、执行 JS、截图、收尾。"""

    def __init__(self, exe, proc, profile, cdp):
        self.exe = exe
        self.proc = proc
        self.profile = profile
        self.cdp = cdp
        self.page_sid = None
        self.page_target = None
        self.targets = {}      # sessionId → {"type", "url", "targetId"}
        self._enabled = set()
        self.contexts = []     # [{"session", "id", "frameId", "isDefault"}]
        self.exceptions = []   # [{"session", "text", "url"}]
        self.console = []      # [{"session", "level", "text"}]
        self.logs = []         # [{"session", "level", "text", "url"}]
        self.failed = []       # [{"session", "url", "error", "canceled", "type"}]
        self.responses = []    # [{"session", "url", "status", "mime"}]
        self.requests = {}     # (session, requestId) → url

    # ── 起 / 收 ──
    @classmethod
    async def launch(cls):
        exe = find_browser()
        if not exe:
            return None
        port = free_port()
        profile = tempfile.mkdtemp(prefix="zc-e2e-panel-", dir=tempfile.gettempdir())
        args = [
            exe,
            "--headless=new",
            "--disable-gpu",
            "--hide-scrollbars",
            "--mute-audio",
            "--no-first-run",
            "--no-default-browser-check",
            f"--remote-debugging-port={port}",
            f"--user-data-dir={profile}",
            f"--window-size={W},{H}",
        ]
        if os.environ.get("CI"):
            args.append("--no-sandbox")
        args.append("about:blank")
        proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        ver = None
        http = aiohttp.ClientSession()
        try:
            end = time.monotonic() + 30
            while time.monotonic() < end and not ver:
                try:
                    async with http.get(f"http://127.0.0.1:{port}/json/version", timeout=1) as r:
                        ver = await r.json(content_type=None)
                except Exception:
                    await asyncio.sleep(0.15)
        finally:
            await http.close()
        if not ver:
            try:
                proc.kill()
            except Exception:
                pass
            shutil.rmtree(profile, ignore_errors=True)
            raise RuntimeError("浏览器起来了但 DevTools 端口没响应")

        cdp = await CDP.connect(ver["webSocketDebuggerUrl"])
        self = cls(exe, proc, profile, cdp)
        cdp.handlers.append(self._on_event)

        infos = (await cdp.send("Target.getTargets")).get("targetInfos") or []
        page = next((t for t in infos if t.get("type") == "page"), None)
        if page is None:
            raise RuntimeError("浏览器里没有页面目标")
        self.page_target = page.get("targetId")
        res = await cdp.send("Target.attachToTarget", {"targetId": self.page_target, "flatten": True})
        self.page_sid = res.get("sessionId")
        if not self.page_sid:
            raise RuntimeError("挂不上页面目标")
        await self._enable(self.page_sid)
        # 让插件页 iframe（独立进程的 OOPIF）自己挂上来
        await cdp.send("Target.setAutoAttach", {"autoAttach": True, "waitForDebuggerOnStart": False, "flatten": True},
                       session_id=self.page_sid)
        await cdp.send("Emulation.setDeviceMetricsOverride", {"width": W, "height": H, "deviceScaleFactor": 1,
                                                             "mobile": False}, session_id=self.page_sid)
        return self

    async def _enable(self, sid):
        if sid in self._enabled:
            return
        self._enabled.add(sid)
        for m in ("Page.enable", "Runtime.enable", "Log.enable", "Network.enable"):
            try:
                await self.cdp.send(m, {}, session_id=sid, timeout=10)
            except Exception:  # noqa: BLE001  iframe 目标不支持 Page 就跳过，其余照开
                pass

    async def close(self):
        try:
            await self.cdp.send("Browser.close", {}, timeout=5)
        except Exception:
            pass
        try:
            await self.cdp.close()
        except Exception:
            pass
        end = time.monotonic() + 5
        while self.proc.poll() is None and time.monotonic() < end:
            await asyncio.sleep(0.1)
        if self.proc.poll() is None:
            try:
                if os.name == "nt":
                    subprocess.run(["taskkill", "/PID", str(self.proc.pid), "/T", "/F"],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
                else:
                    self.proc.kill()
                    self.proc.wait(5)
            except Exception:
                pass
        for _ in range(6):
            shutil.rmtree(self.profile, ignore_errors=True)
            if not os.path.isdir(self.profile):
                break
            await asyncio.sleep(0.3)

    # ── 事件 ──
    def _on_event(self, d):
        method = d.get("method") or ""
        p = d.get("params") or {}
        sid = d.get("sessionId") or ""

        if method == "Target.attachedToTarget":
            info = p.get("targetInfo") or {}
            child = p.get("sessionId") or ""
            self.targets[child] = {"type": info.get("type"), "url": info.get("url"), "targetId": info.get("targetId")}
            if child:
                asyncio.ensure_future(self._enable(child))
            return
        if method == "Target.targetInfoChanged":
            info = p.get("targetInfo") or {}
            # 这个事件是从父会话（页面）里发出来的：sessionId 是父的，不能拿它当 key，
            # 只能按 targetId 找（否则会把主页面那条的 URL 覆盖成 iframe 的）。
            key = next((k for k, v in self.targets.items() if v.get("targetId") == info.get("targetId")), "")
            if key:
                self.targets[key]["url"] = info.get("url")
            return
        if method == "Target.detachedFromTarget":
            self.targets.pop(p.get("sessionId") or "", None)
            return
        if method == "Runtime.executionContextCreated":
            c = p.get("context") or {}
            aux = c.get("auxData") or {}
            self.contexts.append({"session": sid, "id": c.get("id"), "frameId": aux.get("frameId"),
                                  "isDefault": bool(aux.get("isDefault"))})
            return
        if method == "Runtime.exceptionThrown":
            x = p.get("exceptionDetails") or {}
            ex = x.get("exception") or {}
            self.exceptions.append({"session": sid, "text": ex.get("description") or x.get("text") or "exception",
                                    "url": x.get("url") or ""})
            return
        if method == "Runtime.consoleAPICalled" and p.get("type") in ("error", "warning"):
            txt = " ".join(str(a.get("value", a.get("description", a.get("type", "")))) for a in p.get("args") or [])
            self.console.append({"session": sid, "level": p.get("type"), "text": txt[:600]})
            return
        if method == "Log.entryAdded":
            e = p.get("entry") or {}
            if e.get("level") in ("error", "warning"):
                self.logs.append({"session": sid, "level": e.get("level"), "text": str(e.get("text") or "")[:600],
                                  "url": str(e.get("url") or "")})
            return
        if method == "Network.requestWillBeSent":
            req = p.get("request") or {}
            self.requests[(sid, p.get("requestId"))] = req.get("url") or ""
            return
        if method == "Network.responseReceived":
            r = p.get("response") or {}
            self.responses.append({"session": sid, "url": r.get("url") or "", "status": int(r.get("status") or 0),
                                   "mime": r.get("mimeType") or ""})
            return
        if method == "Network.loadingFailed":
            url = self.requests.get((sid, p.get("requestId")), "")
            self.failed.append({"session": sid, "url": url, "error": str(p.get("errorText") or ""),
                                "canceled": bool(p.get("canceled")), "type": p.get("type") or ""})
            return

    # ── 执行 / 找 iframe ──
    async def evaluate(self, expr, session_id=None, context_id=None, await_promise=False, timeout=15.0):
        params = {"expression": expr, "returnByValue": True, "awaitPromise": await_promise}
        if context_id is not None:
            params["contextId"] = context_id
        r = await self.cdp.send("Runtime.evaluate", params, session_id=session_id or self.page_sid, timeout=timeout)
        if r.get("exceptionDetails"):
            x = r["exceptionDetails"]
            msg = (x.get("exception") or {}).get("description") or x.get("text") or "页面里执行出错"
            raise CDPError(str(msg)[:400])
        return (r.get("result") or {}).get("value")

    async def wait_panel_session(self, needle, timeout=20.0):
        """等一个 URL 含 needle 的 iframe 目标挂上来；没有就自己去 Target.getTargets 里找再挂"""
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            for sid, t in list(self.targets.items()):
                if needle in (t.get("url") or ""):
                    return sid
            try:
                infos = (await self.cdp.send("Target.getTargets", {}, timeout=5)).get("targetInfos") or []
                for t in infos:
                    url = t.get("url") or ""
                    if needle in url and t.get("targetId"):
                        res = await self.cdp.send("Target.attachToTarget", {"targetId": t["targetId"], "flatten": True},
                                                  timeout=5)
                        sid = res.get("sessionId")
                        if sid:
                            self.targets[sid] = {"type": t.get("type"), "url": url, "targetId": t.get("targetId")}
                            await self._enable(sid)
                            return sid
            except Exception:
                pass
            await asyncio.sleep(0.2)
        return None

    async def frame_for_url(self, needle, session_id=None):
        """主页面 frame 树里 URL 含 needle 的 frameId（给同进程 iframe 的退路）"""
        try:
            tree = (await self.cdp.send("Page.getFrameTree", {}, session_id=session_id or self.page_sid,
                                        timeout=5)).get("frameTree")
        except Exception:
            return None
        stack = [tree]
        while stack:
            n = stack.pop()
            if not n:
                continue
            f = n.get("frame") or {}
            if needle in (f.get("url") or ""):
                return f.get("id")
            for c in n.get("childFrames") or []:
                stack.append(c)
        return None

    def default_context(self, frame_id, session_id=None):
        for c in reversed(self.contexts):
            if c.get("isDefault") and c.get("frameId") == frame_id and (session_id is None or c.get("session") == session_id):
                return c.get("id")
        return None

    async def screenshot(self, path):
        r = await self.cdp.send("Page.captureScreenshot", {"format": "png", "captureBeyondViewport": False},
                                session_id=self.page_sid, timeout=20)
        data = base64.b64decode(r.get("data") or "")
        with open(path, "wb") as f:
            f.write(data)
        return len(data)