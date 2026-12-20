#!/usr/bin/env python3
"""e2e 共用的一套（v0.4.0 e2e 第 1 轮加的：e2e_court040.py、e2e_compat.py 用；文件名不以 e2e 开头 ——
CI 跑的是 tests/e2e*.py，这个不会被当成测试跑；跟 fake_astr.py 一样只是帮手）。

  真的 AstrBot（先找 python 旁边的 astrbot 命令，没有再找 PATH）+ 本插件 + 假 QQ 端（假 NapCat 反向 WebSocket：
    群身份 sender.role / get_group_member_info、合并转发 send_private_forward_msg（可以设成「按消息 id 转的一律拒」）、
    引用（get_msg 拿得到机器人发过的话）、通知（撤回、戳一戳）、加群申请）
  + 假模型（OpenAI 兼容：会流式（SSE）、会调工具、会按要求报错 / 慢一下；每个 e2e 自己写「怎么回」）
  + 测试用的小插件「旁观者」（排在法庭门口后面：记下它看到的每个事件，写进临时目录的 watch.jsonl，不打日志）
约定（统一做法五.2）：临时目录、随机端口、不连外网（代理指到 127.0.0.1:9）；每条打印「[过] / [没过]」；
  只用编的号码（5 位以内）和名字；对时间敏感的等待乘 E2E_SLOW（默认 1，CI 是 2）
"""

import asyncio
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import aiohttp
from aiohttp import web
import jwt
import websockets

PLUGIN_SRC = Path(
    sys.argv[1]
    if len(sys.argv) > 1 and not sys.argv[1].startswith("--")
    else Path(__file__).resolve().parent.parent
).resolve()
KEEP = "--keep" in sys.argv
ALONE = "--alone" in sys.argv  # 这几个文件不装兄弟插件（照收这个参数，不影响）
PNAME = PLUGIN_SRC.name
BIN = Path(sys.executable).parent
ASTRBOT = str(BIN / "astrbot") if (BIN / "astrbot").exists() else (shutil.which("astrbot") or "astrbot")
try:
    SLOW = max(1.0, float(os.environ.get("E2E_SLOW") or 1))
except ValueError:
    SLOW = 1.0
VER = re.search(
    r'^VERSION = "([^"]+)"', (PLUGIN_SRC / "main.py").read_text(encoding="utf-8"), re.M
).group(1)
TOOL = "fatfish_court_file"
SECRET = "e2e-secret-abcdefghij-klmnopqrst-uvwxyzabcd"  # 测试用的面板 JWT 密钥（文件里不放 6 位以上的数）
USAGE = {"prompt_tokens": 100, "completion_tokens": 10, "total_tokens": 110}
WATCH = "astrbot_plugin_e2e_watch"
GROUP_NAME = "鱼塘测试群"  # 假 QQ 给每条群消息带的群名（隐私守护也搜它）
ERR_WORDS = ("LLM 响应错误", "Error occurred during AI execution", "All chat models failed", "LLM 请求失败", "e2e-fake-broken")
RES = []
CMD_LOG = []  # 群里发的指令 → 机器人在群里回的（隐私守护：群里的指令回复里不能有号码、名字）


def check(cond, msg, why=""):
    RES.append((bool(cond), msg))
    print(
        ("  [过]   " if cond else "  [没过] ")
        + msg
        + ("" if cond or not why else f"\n           {str(why)[:900]}"),
        flush=True,
    )
    return bool(cond)


def finish(roots):
    """打结果、留不留临时目录、退出码（有没过的 → 1、留着目录）"""
    ok = sum(1 for c, _ in RES if c)
    bad = [m for c, m in RES if not c]
    print("\n" + "=" * 60)
    print(f"  结果：{ok} 项过了" + (f"，{len(bad)} 项没过" if bad else "，全过"))
    for m in bad:
        print("    -", m)
    print("=" * 60, flush=True)
    for r in roots:
        if KEEP or bad:
            print("AstrBot 目录留着：", r)
        else:
            shutil.rmtree(r, ignore_errors=True)
    sys.exit(1 if bad else 0)


_EXCLUDED = None


def _excluded_ports():
    """Windows 的「保留端口段」（Hyper-V / WSL / winnat 占着的）：AstrBot 往里绑会 WinError 10013（不是「被占用」，是「不许用」）。
    netsh 查一次缓存；非 Windows / 没有 netsh → 空集合。"""
    global _EXCLUDED
    if _EXCLUDED is not None:
        return _EXCLUDED
    _EXCLUDED = set()
    try:
        out = subprocess.run(["netsh", "interface", "ipv4", "show", "excludedportrange", "protocol=tcp"],
                             capture_output=True, text=True, timeout=20).stdout
        for a, b in re.findall(r"^\s*(\d{2,5})\s+(\d{2,5})", out, re.M):
            if int(a) <= int(b):
                _EXCLUDED.update(range(int(a), int(b) + 1))
    except Exception:  # noqa: BLE001 —— 查不到就当没有（Linux CI 上没有 netsh）
        pass
    return _EXCLUDED


def _can_bind(port, host="127.0.0.1"):
    s = socket.socket()
    try:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind((host, port))
        return True
    except OSError:
        return False
    finally:
        s.close()


def free_port(tries=40):
    """一个现在真能绑的端口：候选端口再用 wildcard（0.0.0.0）和 127.0.0.1 各试一次 —— 只绑 127.0.0.1 试得出来、
    换成 AstrBot / hypercorn 那种绑法却可能 WinError 10013（Windows 的保留端口段）。保留段里的直接跳过。"""
    bad = _excluded_ports()
    for _ in range(tries):
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        p = s.getsockname()[1]
        s.close()
        if p in bad or not _can_bind(p, "0.0.0.0") or not _can_bind(p):
            continue
        return p
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def text_of(m):
    c = m.get("content")
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        return "\n".join(p.get("text", "") for p in c if isinstance(p, dict) and p.get("type") == "text")
    return ""


def first_text(m):
    c = m.get("content")
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        return next((p.get("text", "") for p in c if isinstance(p, dict) and p.get("type") == "text"), "")
    return ""


def privacy_hits(text, nums, names, groups=()):
    """隐私守护（统一做法一.2 / 五.2）：text 里还有哪些测试号码（按整段数字认：时间戳、编号里碰巧有这几位不算）、名字、群号"""
    s = str(text or "")
    out = [str(n) for n in nums if re.search(r"(?<![\d.])" + str(n) + r"(?![\d.])", s)]
    out += [str(g) for g in groups if re.search(r"(?<![\d.])" + str(g) + r"(?![\d.])", s)]
    return out + [n for n in names if n in s]


def outside_own_dir(root, pname=None):
    """v0.4.2（插件市场规则：插件只读写 data/plugin_data/<插件名>/）：跑完以后临时 AstrBot 的 data/plugin_data 下
    除了本插件的目录、装在这个 AstrBot 里的别的插件（data/plugins/ 下的目录名：旁观者、兄弟插件…）各自的目录以外还有什么 → [名字…]
    （fatfish_common 不是哪个插件的目录名：建了就算）"""
    pname = pname or PNAME
    pd = Path(root) / "data" / "plugin_data"
    if not pd.is_dir():
        return []
    pl = Path(root) / "data" / "plugins"
    others = {p.name for p in pl.iterdir() if p.is_dir()} if pl.is_dir() else set()
    return sorted(x.name for x in pd.iterdir() if x.name != pname and x.name not in others)


def check_own_dir(root, pname=None):
    """e2e 收尾：盐在本插件自己的数据目录里、plugin_data 下没有本插件建出来的别的目录或文件"""
    pname = pname or PNAME
    pd = Path(root) / "data" / "plugin_data"
    extra = outside_own_dir(root, pname)
    check((pd / pname / "fishkit_mask_salt.txt").is_file() and not extra,
          "只写自己的目录：盐在 data/plugin_data/<本插件>/ 里，plugin_data 下没有别的目录或文件（没建 fatfish_common）",
          {"多出来的": extra, "plugin_data 下": sorted(x.name for x in pd.iterdir()) if pd.is_dir() else []})


def err_text(s):
    """这句是 AstrBot 自己的报错文案吗（模型出错时它替模型发的那句）"""
    t = str(s or "")
    return any(w in t for w in ERR_WORDS)


async def wait_for(fn, timeout=20.0, step=0.3):
    """等 fn()（协程）给出真值；等多久乘 E2E_SLOW、用单调时钟（WSL 的墙上时钟会往回拨）"""
    end = time.monotonic() + timeout * SLOW
    while time.monotonic() < end:
        v = await fn()
        if v:
            return v
        await asyncio.sleep(step)
    return None


async def now_(v):
    return v


# ───────────── 假模型 ─────────────
class FakeLLM:
    """OpenAI 兼容的假模型。brain(info) → {"text": 字} / {"tool": 参数, "tool_name": 工具名} / {"error": (状态码, 话)}，
    可以再带 "delay": 秒。info = {"body", "msgs", "stream", "system", "last", "last_role", "first", "tools", "all", "t"}。
    请求里 stream=true → 按 SSE 一小段一小段回（AstrBot 开着「流式输出」时）"""

    def __init__(self, brain, routes=()):
        self.brain = brain
        self.routes = list(routes)  # [(方法, 路径, handler)]：假搜索之类
        self.port = free_port()
        self.reqs = []  # 每个请求：{"stream": bool, "first": 他那句的开头, "kind": brain 标的}
        self._runner = None

    async def start(self):
        app = web.Application()
        app.router.add_post("/v1/chat/completions", self._chat)
        app.router.add_get("/v1/models", self._models)
        for meth, path, fn in self.routes:
            app.router.add_route(meth, path, fn)
        self._runner = web.AppRunner(app)
        await self._runner.setup()
        await web.TCPSite(self._runner, "127.0.0.1", self.port).start()

    async def stop(self):
        if self._runner is not None:
            await self._runner.cleanup()

    async def _models(self, request):
        return web.json_response({"object": "list", "data": [{"id": "fake-model", "object": "model"}]})

    async def _chat(self, request):
        body = await request.json()
        msgs = body.get("messages") or []
        users = [m for m in msgs if m.get("role") == "user"]
        info = {
            "body": body,
            "msgs": msgs,
            "stream": bool(body.get("stream")),
            "system": "\n".join(text_of(m) for m in msgs if m.get("role") == "system"),
            "last": text_of(msgs[-1]) if msgs else "",
            "last_role": (msgs[-1].get("role") if msgs else ""),
            "first": first_text(users[-1]) if users else "",
            "tools": [((t.get("function") or {}).get("name")) for t in body.get("tools") or [] if isinstance(t, dict)],
            "all": json.dumps(msgs, ensure_ascii=False),
            "t": time.time(),
        }
        spec = await self.brain(info) or {}
        self.reqs.append({"stream": info["stream"], "first": info["first"][:200], "kind": spec.get("kind", "")})
        if spec.get("delay"):
            await asyncio.sleep(float(spec["delay"]))
        if spec.get("error"):
            st, msg = spec["error"]
            return web.json_response(
                {"error": {"message": msg, "type": "invalid_request_error", "code": "e2e_fake"}}, status=int(st)
            )
        if info["stream"]:
            return await self._sse(request, spec, body)
        return web.json_response(self._completion(spec, body))

    @staticmethod
    def _tool_call(spec):
        return {
            "id": f"call_{int(time.time() * 1000) % 99999}",
            "type": "function",
            "function": {"name": spec.get("tool_name") or TOOL, "arguments": json.dumps(spec["tool"], ensure_ascii=False)},
        }

    def _completion(self, spec, body):
        if spec.get("tool") is not None:
            msg, fin = {"role": "assistant", "content": None, "tool_calls": [self._tool_call(spec)]}, "tool_calls"
        else:
            msg, fin = {"role": "assistant", "content": str(spec.get("text") or "")}, "stop"
        return {
            "id": "x",
            "object": "chat.completion",
            "created": int(time.time()),
            "model": body.get("model") or "fake-model",
            "choices": [{"index": 0, "message": msg, "finish_reason": fin}],
            "usage": USAGE,
        }

    async def _sse(self, request, spec, body):
        resp = web.StreamResponse(status=200, headers={"Content-Type": "text/event-stream", "Cache-Control": "no-cache"})
        await resp.prepare(request)
        base = {"id": "x", "object": "chat.completion.chunk", "created": int(time.time()), "model": body.get("model") or "fake-model"}

        async def put(choices, usage=None):
            d = dict(base, choices=choices)
            if usage:
                d["usage"] = usage
            await resp.write(("data: " + json.dumps(d, ensure_ascii=False) + "\n\n").encode("utf-8"))

        if spec.get("tool") is not None:
            tc = dict(self._tool_call(spec), index=0)
            await put([{"index": 0, "delta": {"role": "assistant", "content": None, "tool_calls": [tc]}, "finish_reason": None}])
            await put([{"index": 0, "delta": {}, "finish_reason": "tool_calls"}])
        else:
            text = str(spec.get("text") or "")
            await put([{"index": 0, "delta": {"role": "assistant", "content": ""}, "finish_reason": None}])
            for i in range(0, len(text), 4):
                await put([{"index": 0, "delta": {"content": text[i : i + 4]}, "finish_reason": None}])
                await asyncio.sleep(0.02)
            await put([{"index": 0, "delta": {}, "finish_reason": "stop"}])
        await put([], usage=USAGE)
        await resp.write(b"data: [DONE]\n\n")
        await resp.write_eof()
        return resp


# ───────────── 假 QQ 端（NapCat 反向 WebSocket） ─────────────
class FakeQQ:
    def __init__(self, self_id, names, roles=None, friends=()):
        self.self_id = self_id
        self.ws = None
        self.mid = 70000 + int(time.time()) % 100 * 10  # 消息号跟测试号码错开（隐私守护按整段数字搜号码）
        self.sent, self.actions, self.store = [], [], {}
        self.forwards = []  # (发给谁, 节点[], 收了没有)
        self.reject_by_id = False  # True：按消息 id 转发（节点里带 data.id）的一律拒（像 QQ 拒了那几条）
        self.names = dict(names)
        self.roles = dict(roles or {})
        self.friends = set(friends)
        self.new_sent = asyncio.Event()

    async def connect(self, ws_port):
        for _ in range(240):
            try:
                self.ws = await websockets.connect(
                    f"ws://127.0.0.1:{ws_port}/ws/",
                    additional_headers={"X-Self-ID": str(self.self_id), "X-Client-Role": "Universal"},
                )
                break
            except Exception:
                await asyncio.sleep(0.5)
        if not self.ws:
            raise RuntimeError("连不上 AstrBot 的反向 WebSocket")
        asyncio.create_task(self.loop())
        await self.ws.send(json.dumps({"post_type": "meta_event", "meta_event_type": "lifecycle", "sub_type": "connect",
                                       "self_id": self.self_id, "time": int(time.time())}))

    def _bot_msg(self, gid, msg, text):
        """机器人发出去的一条 → 存起来（get_msg 拿得到：群里 / 私聊各按 OneBot 的样子）"""
        ev = {"post_type": "message", "sub_type": "normal", "message_id": self.mid, "user_id": self.self_id,
              "self_id": self.self_id, "time": int(time.time()), "message": msg if isinstance(msg, list) else [],
              "raw_message": text, "font": 0,
              "sender": {"user_id": self.self_id, "nickname": self.names.get(self.self_id, "机器人"), "card": "", "role": "member"}}
        if gid > 0:
            ev.update(message_type="group", group_id=gid, group_name=GROUP_NAME)
        else:
            ev.update(message_type="private", sub_type="friend", target_id=-gid)
        self.store[self.mid] = ev

    async def loop(self):
        try:
            async for raw in self.ws:
                try:
                    d = json.loads(raw)
                except Exception:
                    continue
                if "action" not in d:
                    continue
                act, p, echo = d["action"], d.get("params") or {}, d.get("echo")
                self.actions.append((act, p, time.time()))
                data, status, retcode = {}, "ok", 0
                if act in ("send_group_msg", "send_msg", "send_private_msg"):
                    self.mid += 1
                    msg = p.get("message")
                    text = (
                        "".join((s.get("data") or {}).get("text", "") for s in msg if isinstance(s, dict) and s.get("type") == "text")
                        if isinstance(msg, list) else str(msg)
                    )
                    gid = int(p.get("group_id") or 0) or -int(p.get("user_id") or 0)
                    self.sent.append((gid, text, time.time(), self.mid))
                    self._bot_msg(gid, msg, text)
                    data = {"message_id": self.mid}
                    self.new_sent.set()
                elif act == "send_private_forward_msg":
                    nodes = p.get("messages") or []
                    by_id = any(isinstance(n, dict) and (n.get("data") or {}).get("id") for n in nodes)
                    ok = not (self.reject_by_id and by_id)
                    self.forwards.append((int(p.get("user_id") or 0), nodes, ok))
                    if ok:
                        self.mid += 1
                        data = {"message_id": self.mid, "res_id": "e2e"}
                    else:
                        data, status, retcode = None, "failed", 100
                elif act == "get_group_member_info":
                    uid = int(p.get("user_id") or 0)
                    data = {"user_id": uid, "group_id": int(p.get("group_id") or 0), "nickname": self.names.get(uid, str(uid)),
                            "card": self.names.get(uid, ""), "role": self.roles.get(uid, "member")}
                elif act == "get_stranger_info":
                    uid = int(p.get("user_id") or 0)
                    data = {"user_id": uid, "nickname": self.names.get(uid, str(uid))}
                elif act == "get_msg":
                    data = self.store.get(int(p.get("message_id") or 0)) or {}
                elif act == "get_login_info":
                    data = {"user_id": self.self_id, "nickname": self.names.get(self.self_id, "机器人")}
                elif act == "get_friend_list":
                    data = [{"user_id": u, "nickname": self.names.get(u, str(u))} for u in sorted(self.friends)]
                elif act == "get_group_info":
                    data = {"group_id": int(p.get("group_id") or 0), "group_name": GROUP_NAME, "member_count": 9}
                elif act == "delete_friend":
                    self.friends.discard(int(p.get("user_id") or 0))
                reply = {"status": status, "retcode": retcode, "data": data, "echo": echo}
                if status != "ok":
                    reply.update(message="e2e：按消息 id 转发被拒", wording="e2e：按消息 id 转发被拒")
                await self.ws.send(json.dumps(reply, ensure_ascii=False))
        except Exception:
            pass

    def _sender(self, uid, group=True):
        s = {"user_id": uid, "nickname": self.names.get(uid, str(uid))}
        if group:
            s.update(card=self.names.get(uid, ""), role=self.roles.get(uid, "member"))
        return s

    async def say(self, gid, uid, text="", at_bot=False, quote=None):
        self.mid += 1
        segs = []
        if quote:
            segs.append({"type": "reply", "data": {"id": str(quote)}})
        if at_bot:
            segs.append({"type": "at", "data": {"qq": str(self.self_id)}})
        if text:
            segs.append({"type": "text", "data": {"text": (" " if at_bot else "") + text}})
        ev = {"post_type": "message", "message_type": "group", "sub_type": "normal", "message_id": self.mid,
              "group_id": gid, "group_name": GROUP_NAME, "user_id": uid, "self_id": self.self_id, "time": int(time.time()),
              "message": segs, "raw_message": text, "font": 0, "sender": self._sender(uid)}
        self.store[self.mid] = dict(ev)
        await self.ws.send(json.dumps(ev, ensure_ascii=False))
        return self.mid

    async def say_private(self, uid, text, quote=None):
        self.mid += 1
        segs = []
        if quote:
            segs.append({"type": "reply", "data": {"id": str(quote)}})
        if text:
            segs.append({"type": "text", "data": {"text": text}})
        ev = {"post_type": "message", "message_type": "private", "sub_type": "friend", "message_id": self.mid,
              "user_id": uid, "self_id": self.self_id, "time": int(time.time()), "message": segs, "raw_message": text,
              "font": 0, "sender": self._sender(uid, group=False)}
        self.store[self.mid] = dict(ev)
        await self.ws.send(json.dumps(ev, ensure_ascii=False))
        return self.mid

    async def event(self, ev):
        """通知 / 请求（撤回、戳一戳、加群申请……）原样发过去"""
        ev = dict(ev, self_id=self.self_id, time=int(time.time()))
        await self.ws.send(json.dumps(ev, ensure_ascii=False))

    async def recall(self, gid, uid, mid):
        await self.event({"post_type": "notice", "notice_type": "group_recall", "group_id": gid, "user_id": uid,
                          "operator_id": uid, "message_id": mid})

    async def poke(self, gid, uid, target=None):
        await self.event({"post_type": "notice", "notice_type": "notify", "sub_type": "poke", "group_id": gid,
                          "user_id": uid, "target_id": target or self.self_id})

    async def join_request(self, gid, uid, comment=""):
        await self.event({"post_type": "request", "request_type": "group", "sub_type": "add", "group_id": gid,
                          "user_id": uid, "comment": comment, "flag": f"flag-g-{uid}-{int(time.time()) % 9999}"})

    async def wait_sent(self, gid, since, timeout=15.0, pred=None):
        """等发到 gid（私聊：-QQ）的、消息号比 since 大的那几条；水位用假 QQ 自增的消息号（WSL 的墙上时钟会往回拨），等多久用单调时钟"""
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            got = [s for s in self.sent if s[0] == gid and s[3] > since and (pred is None or pred(s[1]))]
            if got:
                return got
            self.new_sent.clear()
            try:
                await asyncio.wait_for(self.new_sent.wait(), max(0.05, end - time.monotonic()))
            except asyncio.TimeoutError:
                pass
        return []

    def to(self, gid, since=0):
        """发到 gid（私聊：-QQ）的、消息号比 since 大的字"""
        return [x[1] for x in self.sent if x[0] == gid and x[3] > since]


# ───────────── 真的 AstrBot ─────────────
class Bot:
    def __init__(self, tag, llm):
        self.root = Path(tempfile.mkdtemp(prefix=f"astrbot-e2e-{tag}-"))
        self.ws_port, self.dash_port = free_port(), free_port()
        self.llm = llm
        self.env = dict(os.environ, ASTRBOT_ROOT=str(self.root), DASHBOARD_PORT=str(self.dash_port), PYTHONUNBUFFERED="1")
        for k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
            self.env[k] = "http://127.0.0.1:9"
        self.env["NO_PROXY"] = self.env["no_proxy"] = "127.0.0.1,localhost"
        self.env["ASTRBOT_DISABLE_METRICS"] = "1"
        self.proc, self.log, self.qq, self.session = None, None, None, None
        token = jwt.encode({"username": "astrbot", "exp": int(time.time()) + 4 * 3600}, SECRET, algorithm="HS256")
        self.hdr = {"Authorization": f"Bearer {token}"}

    @property
    def cfg_path(self):
        return self.root / "data" / "cmd_config.json"

    @property
    def pdata(self):
        return self.root / "data" / "plugin_data" / PNAME

    def setup(self, admins, modalities=("text", "tool_use"), patch=None, plugin_cfg=None, watcher=False):
        subprocess.run([ASTRBOT, "init", "-y"], cwd=self.root, env=self.env, check=True, capture_output=True)
        shutil.copytree(PLUGIN_SRC, self.root / "data" / "plugins" / PNAME,
                        ignore=shutil.ignore_patterns("__pycache__", "dev", "*.pyc", ".git", "tests"))
        code = f"from astrbot.core.config.astrbot_config import AstrBotConfig;AstrBotConfig(config_path=r'{self.cfg_path}')"
        subprocess.run([sys.executable, "-c", code], cwd=self.root, env=self.env, check=True, capture_output=True)

        def base(cfg):
            cfg["platform"] = [{"id": "napcat", "type": "aiocqhttp", "enable": True, "ws_reverse_host": "127.0.0.1",
                                "ws_reverse_port": self.ws_port, "ws_reverse_token": ""}]
            cfg["platform_settings"]["rate_limit"]["count"] = 1000
            cfg["provider_ltm_settings"]["group_icl_enable"] = True
            cfg["admins_id"] = [str(x) for x in admins]
            cfg.setdefault("dashboard", {}).update(port=self.dash_port, host="127.0.0.1", jwt_secret=SECRET)
            cfg["provider"] = [{"id": "fake", "type": "openai_chat_completion", "provider_type": "chat_completion",
                                "enable": True, "key": ["sk-fake"], "api_base": f"http://127.0.0.1:{self.llm.port}/v1",
                                "timeout": 30, "model": "fake-model", "modalities": list(modalities)}]
            cfg.setdefault("provider_settings", {})["default_provider_id"] = "fake"
            if patch:
                patch(cfg)

        self.patch_cmd(base)
        if plugin_cfg is not None:
            self.plugin_cfg(plugin_cfg)
        if watcher:
            self.add_watcher()
        self.log = open(self.root / "astrbot_stdout.log", "w", encoding="utf-8")

    def patch_cmd(self, fn):
        """改 AstrBot 的 cmd_config.json（停着的时候改）"""
        cfg = json.loads(self.cfg_path.read_text(encoding="utf-8-sig"))
        fn(cfg)
        self.cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")

    def plugin_cfg(self, d):
        cdir = self.root / "data" / "config"
        cdir.mkdir(parents=True, exist_ok=True)
        (cdir / f"{PNAME}_config.json").write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")

    def add_watcher(self):
        """测试用的小插件「旁观者」：排在法庭门口后面（priority -100），把看到的每个事件记一行进 watch.jsonl（不打日志）"""
        d = self.root / "data" / "plugins" / WATCH
        d.mkdir(parents=True, exist_ok=True)
        (d / "metadata.yaml").write_text(
            f"name: {WATCH}\ndesc: e2e 测试用（门口后面的旁观者：记下它看到的事件）\nversion: v0.0.1\nauthor: e2e\n", encoding="utf-8"
        )
        out = self.root / "watch.jsonl"
        (d / "main.py").write_text(
            "import json\nimport time\n\n"
            "from astrbot.api.event import AstrMessageEvent, filter\n"
            "from astrbot.api.star import Context, Star\n\n"
            f"OUT = {str(out)!r}\n\n\n"
            "class Watch(Star):\n"
            "    def __init__(self, context: Context, config=None):\n"
            "        super().__init__(context)\n\n"
            "    @filter.event_message_type(filter.EventMessageType.ALL, priority=-100)\n"
            "    async def see(self, event: AstrMessageEvent):\n"
            "        raw = getattr(event.message_obj, 'raw_message', None)\n"
            "        try:\n"
            "            d = dict(raw) if raw is not None else {}\n"
            "        except Exception:\n"
            "            d = {}\n"
            "        row = {k: d.get(k) for k in ('post_type', 'notice_type', 'request_type', 'sub_type')}\n"
            "        row['uid'] = str(d.get('user_id') or event.get_sender_id() or '')\n"
            "        row['text'] = str(event.message_str or '')\n"
            "        row['t'] = time.time()\n"
            "        with open(OUT, 'a', encoding='utf-8') as f:\n"
            "            f.write(json.dumps(row, ensure_ascii=False) + '\\n')\n",
            encoding="utf-8",
        )

    def watched(self):
        p = self.root / "watch.jsonl"
        if not p.exists():
            return []
        out = []
        for ln in p.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                out.append(json.loads(ln))
            except ValueError:
                continue
        return out

    def log_text(self):
        p = self.root / "astrbot_stdout.log"
        return p.read_text(encoding="utf-8", errors="replace") if p.exists() else ""

    def mine_tb(self):
        return [blk[:400] for blk in self.log_text().split("Traceback (most recent call last)")[1:]
                if PNAME in blk[:6000].replace("\\", "/")]

    def mine_lines(self):
        return [x for x in self.log_text().splitlines() if "[法庭]" in x or "[纠错]" in x]

    async def start(self, qq):
        """起 AstrBot、等假 QQ 连上反向 WebSocket。

        Windows 上第一次绑端口偶尔会吃 WinError 10013（系统保留端口段 / 上一轮进程没退干净）：这时 AstrBot 起得来、但 NapCat 那个
        平台任务直接失败，假 QQ 怎么都连不上。这种一次性的环境问题不该让整轮测试白跑 —— 认出来就换一对端口、改配置、重来（最多三次）。
        """
        last = None
        for attempt in range(3):
            n0 = self.log_text().count(f"[法庭] v{VER} 已启用")
            self.proc = subprocess.Popen([ASTRBOT, "run"], cwd=self.root, env=self.env, stdout=self.log, stderr=subprocess.STDOUT)
            self.qq = qq
            try:
                await qq.connect(self.ws_port)
            except RuntimeError as e:  # 只有「连不上」这一种：看看是不是端口被系统拒了
                last = e
                refused = re.search(r"WinError 10013|PermissionError.*bind|Address already in use|WinError 10048", self.log_text())
                if attempt == 2 or not refused:
                    raise
                self._say(f"端口 {self.ws_port} 没绑上（{refused.group(0)[:40]}）：换一对端口重来（第 {attempt + 2} 次）")
                await self.stop()
                self.ws_port, self.dash_port = free_port(), free_port()
                self.env["DASHBOARD_PORT"] = str(self.dash_port)
                ws, dash = self.ws_port, self.dash_port

                def use_new_ports(cfg, _ws=ws, _dash=dash):
                    cfg["platform"][0]["ws_reverse_port"] = _ws
                    cfg.setdefault("dashboard", {}).update(port=_dash)

                self.patch_cmd(use_new_ports)
                continue
            end = time.monotonic() + 60 * SLOW
            while time.monotonic() < end and self.log_text().count(f"[法庭] v{VER} 已启用") <= n0:
                await asyncio.sleep(0.5)
            await asyncio.sleep(3)
            if self.session is None:
                self.session = aiohttp.ClientSession()
            return qq
        raise last  # 三次都不行：照实抛（测试里看得到原因）

    def _say(self, text):
        """测试输出一行（跟 check 一样的缩进，能看出重试过）"""
        print(f"  [环境] {text}")

    async def stop(self, graceful=False):
        """停 AstrBot。graceful=False：SIGTERM —— AstrBot 没装 SIGTERM 的处理，进程直接没了、插件的 terminate 不会跑（像 docker stop、
        崩了）：只剩平时存档循环写下的。graceful=True：SIGINT（像 Ctrl+C）—— asyncio 取消主任务 → AstrBot 的 core_lifecycle.stop()
        → 每个插件的 terminate（法庭在这里把 state.json、msgs.json 最后写一次）；30 秒没停下来就硬杀"""
        if self.proc is not None:
            if graceful:
                self.proc.send_signal(signal.SIGINT)
            else:
                self.proc.terminate()
            end = time.monotonic() + (30 if graceful else 20)
            while self.proc.poll() is None and time.monotonic() < end:
                await asyncio.sleep(0.2)  # 别堵住事件循环：关的时候插件可能还在等假模型 / 假 QQ 回话
            if self.proc.poll() is None:
                self.proc.kill()
                try:
                    self.proc.wait(5)
                except Exception:
                    pass
            self.proc = None

    async def close(self):
        await self.stop()
        if self.session is not None:
            await self.session.close()
            self.session = None
        if self.log is not None:
            self.log.close()

    # ── 面板接口（本插件的）和 AstrBot 自己的 WebUI 接口 ──
    async def ext_raw(self, path, params=None):
        async with self.session.get(f"http://127.0.0.1:{self.dash_port}/api/v1/plugins/extensions/{PNAME}/{path}",
                                    headers=self.hdr, params=params or {}) as r:
            return r.status, await r.text()

    async def ext(self, path, params=None):
        code, t = await self.ext_raw(path, params)
        try:
            d = json.loads(t)
        except ValueError:
            d = {}
        return code, (d or {}).get("data") or {}, d

    async def state(self):
        """原号结构（full=1：按原号找案子、读名单；面板「显示完整号码」用的同一份）"""
        return (await self.ext("state", {"full": "1"}))[1]

    async def action(self, body):
        async with self.session.post(f"http://127.0.0.1:{self.dash_port}/api/v1/plugins/extensions/{PNAME}/action",
                                     headers=self.hdr, json=body) as r:
            try:
                return r.status, await r.json(content_type=None)
            except Exception:
                return r.status, {}

    async def dash(self, method, path, body=None):
        """AstrBot 自己的 WebUI 接口（会话管理、函数工具……）→ (状态码, JSON)"""
        async with self.session.request(method, f"http://127.0.0.1:{self.dash_port}{path}", headers=self.hdr,
                                        json=body if body is not None else None) as r:
            try:
                return r.status, await r.json(content_type=None)
            except Exception:
                return r.status, {}

    async def astrbot_ver(self):
        return str((await self.ext("state"))[1].get("astrbot") or "")


async def turn(qq, calls, gid, uid, text, expect=True, quiet=4.0, at_bot=True, quote=None):
    """群里说一句 → 等机器人回（expect=False：等 quiet 秒确认没回）→ (回了的话[], 这一轮的回话请求[])。
    指令（「/」开头的）记进 CMD_LOG（隐私守护查群里的指令回复）"""
    nc, m0 = len(calls), qq.mid
    await qq.say(gid, uid, text, at_bot=at_bot, quote=quote)
    got = await qq.wait_sent(gid, m0, timeout=(20 if expect else quiet) * SLOW)
    await asyncio.sleep(0.8 if got else 0.2)
    out = qq.to(gid, m0)
    if text.startswith("/") and gid > 0:
        CMD_LOG.append((text, out))
    return out, calls[nc:]


async def pturn(qq, calls, uid, text, expect=True, quiet=4.0, quote=None):
    nc, m0 = len(calls), qq.mid
    await qq.say_private(uid, text, quote=quote)
    got = await qq.wait_sent(-uid, m0, timeout=(20 if expect else quiet) * SLOW)
    await asyncio.sleep(0.8 if got else 0.2)
    return qq.to(-uid, m0), calls[nc:]


ASTR_DENY = "的权限不足以使用此指令"  # AstrBot 自己的「权限不足」回复（带发指令的人自己的号；AstrBot 设置 platform_settings.no_permission_reply 管，不是本插件的话）


def cmd_reply_hits(nums, names, groups=()):
    """群里的指令回复里有没有号码、名字（豁免：回执里回显管理员自己在这条指令里打的号；AstrBot 自己的「权限不足」那句）→ [(指令, 命中)]"""
    bad = []
    for cmd, outs in CMD_LOG:
        typed = set(re.findall(r"\d+", cmd))
        for o in outs:
            if ASTR_DENY in o:
                continue
            hs = [h for h in privacy_hits(o, nums, names, groups) if h not in typed]
            if hs:
                bad.append((cmd[:30], hs, o[:80]))
    return bad
