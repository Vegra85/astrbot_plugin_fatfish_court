# -*- coding: utf-8 -*-
"""测试共用的假 astrbot 包、假 Ctx、假事件（文件名不叫 test_*：CI 不会把它当测试跑）。

用法（测试文件里，先把 tests/ 放进 sys.path）：
    import fake_astr as fa
    main = fa.load_main(插件目录)          # 先装假的 astrbot.*，再用一个假包名导入插件的 main.py（相对导入照常）
    ctx = fa.Ctx(admins=["10009"])
    star = main.FatfishCourt(ctx, {...})
    ev = fa.Event("10009", name="管理员甲", gid="75011", admin=True, text="法庭 名单")
    outs = await fa.run(star.court_list(ev))   # 指令是 async generator：收集它 yield 的回复
日志都记在 fa.LOG.lines 里（假 logger 没有 addFilter：fishkit 的日志兜底装不上，正好测「装不上也不报错」）。
假 Ctx 只有 tests/test_court_031.py 里那个有的东西（get_config / get_registered_star / register_web_api / send_message /
llm_generate / get_current_chat_provider_id / platform_manager）—— main.py 对 context 的调用都得 getattr + try。
号码、名字都是编的（号码 5 位以内）。"""

import importlib
import sys
import tempfile
import types
from pathlib import Path


class Log:
    """假的 astrbot.api.logger：只记下来（没有 addFilter / filters）"""

    def __init__(self):
        self.lines = []

    def info(self, m, *a, **k):
        self.lines.append(str(m))

    warning = debug = error = critical = exception = info


class _Group:
    def command(self, *a, **k):
        return lambda f: f

    def group(self, *a, **k):
        return lambda f: _Group()


class _Filter:
    class CustomFilter:
        pass

    class EventMessageType:
        ALL = "all"

    class PermissionType:
        ADMIN = "admin"

    @staticmethod
    def command_group(*a, **k):
        return lambda f: _Group()

    def __getattr__(self, name):
        return lambda *a, **k: (lambda f: f)


class _Comp:
    def __init__(self, **kw):
        self.__dict__.update(kw)


class Plain(_Comp):
    pass


class At(_Comp):
    """@ 谁：At(qq="10001", name="阿木")"""


class Reply(_Comp):
    """引用：Reply(id="m1", sender_id="10001", message_str="被引用的那条的字")"""


class Image(_Comp):
    pass


class TextPart:
    def __init__(self, text=""):
        self.text = text

    def mark_as_temp(self):
        return self


class Star:
    def __init__(self, context=None, config=None):
        self.context = context


LOG = Log()
_MODS = (
    "astrbot",
    "astrbot.api",
    "astrbot.api.event",
    "astrbot.api.provider",
    "astrbot.api.star",
    "astrbot.api.message_components",
    "astrbot.core",
    "astrbot.core.agent",
    "astrbot.core.agent.message",
)


def install():
    """把假的 astrbot.* 放进 sys.modules（已经装过就不再装）→ 那几个模块"""
    if getattr(sys.modules.get("astrbot"), "_fake_astr", False):
        return {n: sys.modules[n] for n in _MODS}
    mods = {}
    for name in _MODS:
        m = types.ModuleType(name)
        m.__path__ = []
        m._fake_astr = True
        mods[name] = sys.modules[name] = m
    api = mods["astrbot.api"]
    api.logger, api.AstrBotConfig = LOG, dict
    api.message_components = mods["astrbot.api.message_components"]
    ev = mods["astrbot.api.event"]
    ev.AstrMessageEvent, ev.MessageEventResult = object, object
    ev.MessageChain = lambda chain=None: list(chain or [])
    ev.filter = _Filter()
    mods["astrbot.api.provider"].ProviderRequest = object
    st = mods["astrbot.api.star"]
    st.Context, st.Star = object, Star
    st.StarTools = types.SimpleNamespace(get_data_dir=lambda name: Path(tempfile.mkdtemp()) / name)
    cm = mods["astrbot.api.message_components"]
    cm.Plain, cm.At, cm.Reply, cm.Image = Plain, At, Reply, Image
    for nm in ("Forward", "Node", "Nodes"):
        setattr(cm, nm, type(nm, (_Comp,), {}))
    mods["astrbot.core.agent.message"].TextPart = TextPart
    return mods


def load_main(d, pkg="court_plugin_fake"):
    """装假的 astrbot.* → 用假包名 pkg 导入插件目录 d 里的 main.py"""
    install()
    if pkg not in sys.modules:
        p = types.ModuleType(pkg)
        p.__path__ = [str(d)]
        sys.modules[pkg] = p
    return importlib.import_module(pkg + ".main")


PID = "aiocqhttp"  # 平台实例 id（AstrBot 默认就叫这个；会话写成「aiocqhttp:GroupMessage:群号」）


class Platform:
    def meta(self):
        return types.SimpleNamespace(id=PID, name="aiocqhttp")


class Ctx:
    """假 Context：只有 test_court_031 里那几样；发出去的私聊记在 sent（(会话, 字)）"""

    def __init__(self, admins=("10009",)):
        self.admins = [str(x) for x in admins]
        self.send = True  # send_message 的结果：True 发了 / False 没有这个平台 / 异常
        self.sent = []
        self.reply = ""
        self.platform_manager = types.SimpleNamespace(platform_insts=[Platform()])

    def get_config(self, umo=None):
        return {"admins_id": list(self.admins)}

    def get_registered_star(self, name):
        return None

    def register_web_api(self, *a, **k):
        pass

    async def send_message(self, session, chain):
        if isinstance(self.send, Exception):
            raise self.send
        if self.send:
            self.sent.append((session, "".join(str(getattr(c, "text", "")) for c in chain or [])))
        return self.send

    async def get_current_chat_provider_id(self, umo):
        return "fake"

    async def llm_generate(self, chat_provider_id=None, prompt=None, system_prompt=None):
        return types.SimpleNamespace(completion_text=self.reply)


class Event:
    """假的消息事件：gid 空 = 私聊；admin = AstrBot 管理员（AstrBot 按 admins_id 设的身份）；comps = 消息段（At / Reply / Plain）；
    text = message_str（AstrBot 去掉唤醒前缀以后的，像「法庭 撤销 10001」）；走过唤醒阶段（extra 里有 activated_handlers）"""

    def __init__(self, uid, name="", gid="", admin=False, text="", comps=(), self_id="20000", role="member"):
        self.uid, self.name, self.gid, self.admin = str(uid), name, str(gid or ""), bool(admin)
        self.self_id = str(self_id)
        self.message_str = text
        self.comps = list(comps) or ([Plain(text=text)] if text else [])
        self.extra = {"activated_handlers": []}
        self.unified_msg_origin = (
            f"{PID}:GroupMessage:{self.gid}" if self.gid else f"{PID}:FriendMessage:{self.uid}"
        )
        raw = {"post_type": "message", "sender": {"user_id": self.uid, "role": role if self.gid else ""}}
        self.message_obj = types.SimpleNamespace(message_id="m1", message_str=text, raw_message=raw)
        self.is_at_or_wake_command = True
        self.stopped = False
        self.sent = []

    def get_sender_id(self):
        return self.uid

    def get_sender_name(self):
        return self.name

    def get_group_id(self):
        return self.gid

    def get_self_id(self):
        return self.self_id

    def is_private_chat(self):
        return not self.gid

    def is_admin(self):
        return self.admin

    def get_messages(self):
        return list(self.comps)

    def get_platform_name(self):
        return "aiocqhttp"

    def get_platform_id(self):
        return PID

    def plain_result(self, text):
        return text

    def get_extra(self, k, default=None):
        return self.extra.get(k, default)

    def set_extra(self, k, v):
        self.extra[k] = v

    def stop_event(self):
        self.stopped = True

    def is_stopped(self):
        return self.stopped

    async def send(self, chain):
        self.sent.append(chain)


async def run(agen):
    """指令（async generator）→ 它 yield 的那几条回复"""
    return [x async for x in agen]
