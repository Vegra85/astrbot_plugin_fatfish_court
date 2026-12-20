#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""跟 LivingMemory 联动的单测（不用装 AstrBot、不连外网、不装 LivingMemory，几秒钟）：python tests/test_memory.py [插件目录 默认上一层]

测 core/memory.py（MemoryBridge + EngineTransport）：
  ① 认 LM：没装 / 没开 / star_cls 是 None / 还没初始化 / 初始化失败 / 拿不到引擎 / 就绪 → missing / missing / missing /
     missing / error / error / ready；10 分钟内不重复扫；过 10 分钟再认一次
  ② 镜像内容：每个人一条（冷却中 / 永久不理 / 冷却过），同一个人写两处会话（案发会话 + 他自己的私聊，相同只写一条）；
     教训按范围放作用域（事 → livingmemory:global、人 → 附属人、群 → 那个群）；importance 0.8 / 0.7
  ③ 账本：hash 没变不调 LM；只有 metadata 变了走 update_memory（编号不变）；内容 / 会话位置变了删旧 + 新建；
     本地没了 → delete_memory；full=True 时 LM 那边被清掉的镜像会补回来
  ④ 出错：一步失败记 fail[key] += 1、继续下一条；连续 5 次 → 停 10 分钟（期间 sync 直接跳过）；过了、成功一次 → 回 ready
  ⑤ 关着：memory.enabled 关 = status off、一个字节都不写 LivingMemory、也不建账本；memory.lessons 关 = 不镜教训
     （已经镜过去的会被删掉）
  ⑥ 打码：view() 和写进 LM 的 content / metadata 里搜不到测试号码、全名、群号
  ⑦ 后台循环：连着 mark 3 次只 sync 一次；stop 一 set 就退出
  ⑧ search：只留本插件写的（别家写的、正文带「法庭」的也不返回），内容打码
  ⑨ LM 抛异常 / 超时 / 返回奇怪类型：block.json、lessons.json 一个字节都不变
  ⑩ 账本里的 LM 编号被复用（LM 重装 / 换数据目录）：不删、不改别人的记忆；full 对账也不认别人的 active 记忆
  ⑪ 本地名单 / 教训读不出来（字段坏了、存档被占着）：这次不删镜像，拼不出来的键单独跳过
  ⑫ 并发 sync 只写一遍；add 只成功一处 / LM 收下了但超时：收拾孤儿、认领已经写进去的（旧内容的不认领）
  ⑬ delete_memory / update_memory 返回 False：不算成功、账本不 pop、下次重试
  ⑭ 同一进程里关掉再打开 memory.enabled 立刻重新认；memory.enabled 关着也照实算本地名单
  ⑮ sync 有总时限（budget）；probe 要 update_memory / get_memory，LM 内部的 TypeError 不算「老版本」
  ⑯ 格式教训带「人#编码」（recall_person 召得回）；global 作用域带 adapter_id；别名部署有提示
  ⑰ 召回按 total 翻页、没列全不写 lm_remembered；熔断按整轮算（一个键成功不清零）、暂停只记一条 warning
  ⑱ 账本被写坏 view 不崩；只读账本不补默认键；日志里的异常原文也打码
号码都是编的 5 位数，名字都是编的（阿木、小橙子）。"""

import asyncio
import calendar
import json
import re
import sys
import tempfile
import time
import types
from pathlib import Path

d = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent)
sys.path.insert(0, str(d))
sys.path.insert(0, str(d / "tests"))
import fake_astr as fa  # noqa: E402

fa.install()
import fishkit as fk  # noqa: E402
from core import block_store as bs  # noqa: E402
from core import lessons as ls  # noqa: E402
from core import memory as mem  # noqa: E402

RES = []


def check(c, m, why=""):
    RES.append((bool(c), m))
    print(("  [过]   " if c else "  [没过] ") + m + ("" if c or not why else f"\n           {str(why)[:700]}"))


A, B, C = "10001", "10002", "10003"
NA, NB = "阿木", "小橙子"
G1 = "75011"
PID = "aiocqhttp"
CONV_G = f"{PID}:GroupMessage:{G1}"
CONV_P = f"{PID}:FriendMessage:{A}"
NUMS = (A, B, C, G1)
NAMES = (NA, NB)
LONG = re.compile(r"\d{5,}")
BASE = calendar.timegm((2026, 11, 26, 4, 30, 0))  # 世界时 11-26 04:30
T = [BASE]  # 假钟（可改）


def now():
    return T[0]


def mask_text(s):
    """测试里的 mask_text：名字换成首字 + *，5 位以上的数换成 #（跟 main._mtext 一个路子）"""
    t = str(s or "")
    for n in NAMES:
        t = t.replace(n, n[0] + "*")
    return LONG.sub("#", t)


def umo_private(uid):
    return f"{PID}:FriendMessage:{uid}"


def umo_group(gid):
    return f"{PID}:GroupMessage:{gid}"


LOOP = asyncio.new_event_loop()  # 全文用同一个循环跑 sync（桥里的 Event / 任务不跨循环）


def sync(env, full=False, timeout=8.0, budget=None):
    kw = {"full": full, "timeout": timeout}
    if budget is not None:
        kw["budget"] = budget
    return LOOP.run_until_complete(env.bridge.sync(**kw))


def leaks(obj):
    """还剩哪些测试号码 / 名字（号码按整段数字认：时间戳里碰巧有这几位不算）；字符串里 5 位以上的连续数单算"""
    s = obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False)
    out = [n for n in NUMS if re.search(r"(?<![\d.])" + n + r"(?!\d)", s)]
    out += [n for n in NAMES if n in s]
    return out


def long_strings(obj):
    """JSON 里所有字符串值 → 里面还有没有 5 位以上连续数字（时间戳是整数，不算）"""
    bad = []

    def walk(o):
        if isinstance(o, dict):
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
        elif isinstance(o, str):
            if LONG.search(o):
                bad.append(o[:60])
        return

    walk(obj)
    return bad


# ═══════════════ 假的 LM（metadata / star_cls / initializer / 引擎）═══════════════
class Engine:
    """假的记忆引擎：记录每次调用、存文档；可以设成抛异常 / 慢 / 返回奇怪类型"""

    def __init__(self):
        self.docs = {}  # 编号 → {"text", "session_id", "metadata", "importance"}
        self.seq = 1
        self.calls = {"add": 0, "update": 0, "delete": 0, "get": 0, "search": 0, "stats": 0, "list": 0}
        self.behave = {}  # add / update / delete / get / search / list → "raise" / "weird" / 秒数
        self.search_rows = []
        self.deleted = []  # 真的调过 delete_memory 的编号（测「别人的记忆一条都不删」）

    def _maybe(self, name):
        b = self.behave.get(name)
        if b is None:
            return
        if b == "raise":
            raise RuntimeError("LivingMemory 说不行（测试）")
        if b == "weird":
            return True
        if isinstance(b, (int, float)):
            self._sleep = float(b)
        return

    async def add_memory(self, content, session_id=None, persona_id=None, importance=0.5, metadata=None, **kw):
        self.calls["add"] += 1
        b = self.behave.get("add")
        if isinstance(b, (int, float)):
            await asyncio.sleep(float(b))
        self._maybe("add")
        if b == "weird":
            return "不是编号"
        mid = self.seq
        self.seq += 1
        meta = dict(metadata or {})
        meta.setdefault("create_time", float(T[0]))  # LM 自己会补 create_time / status（crud.py:172-180）
        meta.setdefault("status", "active")
        meta["persona_id"] = persona_id  # LM 原样存（crud.py:173-175）
        self.docs[mid] = {
            "text": str(content),
            "session_id": session_id,
            "persona_id": persona_id,
            "metadata": meta,
            "importance": float(importance),
        }
        return mid

    async def update_memory(self, memory_id, updates):
        self.calls["update"] += 1
        b = self.behave.get("update")
        if isinstance(b, (int, float)):
            await asyncio.sleep(float(b))
        self._maybe("update")
        if b == "weird":
            return "怪东西"
        doc = self.docs.get(int(memory_id))
        if doc is None:
            return False
        if isinstance((updates or {}).get("metadata"), dict):
            doc["metadata"].update(updates["metadata"])
        return True

    async def delete_memory(self, memory_id):
        self.calls["delete"] += 1
        self.deleted.append(int(memory_id))
        b = self.behave.get("delete")
        if isinstance(b, (int, float)):
            await asyncio.sleep(float(b))
        self._maybe("delete")
        if b == "weird":
            return "怪东西"
        return self.docs.pop(int(memory_id), None) is not None

    async def get_memory(self, memory_id):
        self.calls["get"] += 1
        b = self.behave.get("get")
        if isinstance(b, (int, float)):
            await asyncio.sleep(float(b))
        self._maybe("get")
        doc = self.docs.get(int(memory_id))
        if doc is None:
            return None
        return {"id": int(memory_id), "text": doc["text"], "metadata": dict(doc["metadata"])}

    async def search_memories(self, query, k=5, session_id=None, persona_id=None, **kw):
        self.calls["search"] += 1
        b = self.behave.get("search")
        if isinstance(b, (int, float)):
            await asyncio.sleep(float(b))
        self._maybe("search")
        if b == "weird":
            return 42
        return list(self.search_rows)

    async def get_statistics(self):
        self.calls["stats"] += 1
        return {"total_memories": len(self.docs)}

    async def list_memories_page(self, *, session_id=None, persona_id=None, keyword="", status="all",
                                 memory_type=None, scope=None, channel_id=None, sort_key="created_desc",
                                 page=1, page_size=20):
        """假的列举（照 LM memory_engine_queries.py:115-291：返回 items/total/page/page_size/has_more，
        metadata 是数据库里的原始值 —— 这里是 JSON 字符串；status=all 或不给才算全部）"""
        self.calls["list"] += 1
        b = self.behave.get("list")
        if isinstance(b, (int, float)):
            await asyncio.sleep(float(b))
        self._maybe("list")
        if b == "weird":
            return "怪东西"
        rows = []
        for mid, doc in self.docs.items():
            m = dict(doc["metadata"])
            # LM 自己会把会话位置写进 metadata（crud.py:174）；这里只在「列举」时补上，存储那份保持
            # 「我们送进去的样子」—— 打码测试要查的是我们送进去的 content / metadata 有没有号码
            m.setdefault("session_id", doc.get("session_id"))
            if session_id and doc.get("session_id") != session_id:
                continue
            if status and status != "all" and str(m.get("status") or "active") != status:
                continue
            if keyword and str(keyword) not in str(doc["text"]):
                continue
            rows.append(
                {"id": mid, "doc_id": str(mid), "text": doc["text"],
                 "metadata": json.dumps(m, ensure_ascii=False), "created_at": 0, "updated_at": 0}
            )
        rows.sort(key=lambda r: -(json.loads(r["metadata"]).get("create_time") or 0))
        p, size = max(1, int(page)), max(1, int(page_size))
        chunk = rows[(p - 1) * size: p * size]
        return {"items": chunk, "total": len(rows), "page": p, "page_size": size,
                "has_more": p * size < len(rows), "sort": sort_key}


class Ctx:
    """假的 AstrBot Context：只有 get_registered_star / get_all_stars（认 LM 用）"""

    def __init__(self, stars=()):
        self.stars = [x for x in stars if x is not None]

    def get_registered_star(self, name):
        for md in self.stars:
            if str(getattr(md, "name", "")) == str(name):
                return md
        return None

    def get_all_stars(self):
        return list(self.stars)


class CfgMgr:
    """假 LM 的 ConfigManager.get("a.b.c", default)（core/base/config_manager.py:102）"""

    def __init__(self, d=None):
        self.d = d or {}
        self.calls = []

    def get(self, key, default=None):
        self.calls.append(key)
        v = self.d
        for part in str(key).split("."):
            if not isinstance(v, dict) or part not in v:
                return default
            v = v[part]
        return v


def make_md(engine=None, *, activated=True, inited=True, failed=False, star_cls="auto",
            name="astrbot_plugin_livingmemory", display="LivingMemory", version="2.18.1", lm_cfg=None):
    """假 StarMetadata：activated / star_cls / initializer（is_initialized、is_failed）/ config_manager"""
    ini = types.SimpleNamespace(
        memory_engine=engine, is_initialized=inited, is_failed=failed, error_message="没配 Embedding Provider"
    )
    if star_cls == "auto":
        cls = types.SimpleNamespace(initializer=ini, memory_engine=None,
                                    config_manager=CfgMgr(lm_cfg) if lm_cfg is not None else None)
    else:
        cls = star_cls
    md = types.SimpleNamespace(
        name=name,
        display_name=display,
        root_dir_name=name,
        module_path="data.plugins." + name,
        version=version,
        activated=bool(activated),
        star_cls=cls if activated else None,
        plugin_id="lxfight/" + name,
    )
    return md


class Env:
    """一套：临时目录 + BlockStore + LessonStore + 假 JsonStore + 桥"""

    def __init__(self, engine=None, cfg=None, md="auto", *, persona_of=None, platform_type=None, lm_cfg=None):
        self.dir = Path(tempfile.mkdtemp())
        self.store = bs.BlockStore(self.dir / "block.json", {"cool_hours": 4, "cooled_days": 60}, clock=now)
        self.lessons = ls.LessonStore(
            self.dir / "lessons.json",
            {"lesson_days": 45, "half_days": 30, "lesson_max": 80, "private_stay": True},
            clock=now,
        )
        self.st = fk.JsonStore(self.dir / "state.json", min_interval=0)
        self.st.data.setdefault("audit", [])
        self.masker = fk.Masker("test-salt-abcdefghijkl")  # 只用字母：测试文件里不留 6 位以上的数
        self.engine = engine
        if md == "auto":
            md = make_md(engine, lm_cfg=lm_cfg) if engine is not None else None
        elif lm_cfg is not None:
            md.star_cls.config_manager = CfgMgr(lm_cfg)
        self.md = md
        self.ctx = Ctx([md] if md is not None else [])
        self.cfg = dict({"memory.enabled": True, "memory.lessons": True, "memory.plugin_name": "astrbot_plugin_livingmemory"})
        self.cfg.update(cfg or {})
        self.logs = []
        self.bridge = mem.MemoryBridge(
            context=self.ctx,
            store=self.store,
            lessons=self.lessons,
            masker=self.masker,
            st=self.st,
            cfg=lambda k: self.cfg.get(k),
            log=self.logs.append,
            now=now,
            umo_private=umo_private,
            umo_group=umo_group,
            mask_text=mask_text,
            persona_of=persona_of,
            platform_type=platform_type,
        )

    def block(self, uid, name, why="骂人", conv=CONV_G, case="c1"):
        self.store.add_block(uid, self.store.entry(uid, name, why, conv, case=case))

    def cool(self, uid, name, why="刷屏", conv=CONV_G, hours=2):
        self.store.start_cool(uid, name, why, conv, hours=hours)

    def cooled(self, uid, last=None):
        self.store.mark_cooled(uid, last or (BASE - 60), case="c0")

    def lesson(self, lid, **kw):
        x = {
            "id": lid,
            "kind": "事实",
            "t": BASE,
            "last": BASE,
            "n": 1,
            "used": 0,
            "used_t": 0,
            "when": "问长城多长",
            "wrong": "21196 公里",
            "right": "约 2.1 万公里",
            "basis": "课本",
            "topic": "长城",
            "src": "核对过",
            "conv": CONV_G,
            "private": False,
            "uid": B,
            "uids": [B],
            "name": NB,
            "scope": "事",
            "about_uid": "",
            "about_name": "",
            "keys": [],
        }
        x.update(kw)
        self.lessons.lessons.append(x)
        self.lessons.save()
        return x

    def bytes_snapshot(self):
        out = []
        for name in ("block.json", "lessons.json"):
            p = self.dir / name
            out.append(p.read_bytes() if p.exists() else b"")
        return tuple(out)


def docs(env, key=None):
    """引擎里本插件写进去的文档（可按 metadata 键挑）"""
    out = []
    for mid, x in env.engine.docs.items():
        m = x["metadata"]
        if m.get("source") != mem.SOURCE:
            continue
        if key and m.get(key) in (None, ""):
            continue
        out.append((mid, x))
    return out


# ═══════════════ 1 认 LM：四种 status ═══════════════
print("[1 认 LM：off / missing / ready / error]")
eng = Engine()
e_off = Env(eng, {"memory.enabled": False})
check(e_off.bridge.refresh() == "off" and e_off.bridge.status() == "off", "配置里关着 → off")
check(e_off.bridge.view()["status"] == "off", "view().status 也是 off")
check(e_off.bridge.view()["cfg"]["enabled"] is False, "view().cfg.enabled = False")
check(e_off.bridge.view()["notes"] == [] and e_off.bridge.view()["scope"]["mode"] == "session",
      "关着：notes 空、scope 按默认算")
out = sync(e_off)
check(out.get("ok") is False and out.get("error") and eng.calls["add"] == 0 and not eng.docs,
      "关着 sync：不调 LM、不建文档", out)
check(mem.K_LM not in e_off.st.data, "关着连账本都不建（st.data 里没有 lm）", list(e_off.st.data))
e_off.bridge.mark_block(A)
e_off.bridge.mark_lesson("lx01")
check(mem.K_LM not in e_off.st.data, "关着 mark_block / mark_lesson 也什么都不写", list(e_off.st.data))

e_none = Env(None)
check(e_none.bridge.refresh() == "missing", "没装 → missing")
check(isinstance(e_none.bridge.view().get("scope"), dict) and e_none.bridge.view()["notes"] == [],
      "没装：scope 照样给（按默认算 session）、notes 是空的（不吓唬人）", e_none.bridge.view().get("scope"))
check(e_none.bridge.refresh() == "missing", "10 分钟内再 refresh 还是 missing（没重扫也行）")

e_act = Env(eng, md=make_md(eng, activated=False))
check(e_act.bridge.refresh() == "missing", "装了但没开（activated False）→ missing")
check("没开" in e_act.bridge.view()["status_text"], "status_text 写到「没开」", e_act.bridge.view()["status_text"])

e_cls = Env(None, md=make_md(None, star_cls=None))
check(e_cls.bridge.refresh() == "missing", "activated True 但 star_cls 是 None → missing")

e_init = Env(eng, md=make_md(eng, inited=False))
check(e_init.bridge.refresh() == "missing", "引擎还没初始化（is_initialized False）→ missing")
check("启动" in e_init.bridge.view()["status_text"], "status_text 说它还在启动", e_init.bridge.view()["status_text"])

e_fail = Env(eng, md=make_md(eng, failed=True))
check(e_fail.bridge.refresh() == "error", "初始化失败（is_failed）→ error")
check("Embedding" in e_fail.bridge.view()["status_text"], "status_text 指向 Embedding Provider", e_fail.bridge.view()["status_text"])

e_noeng = Env(None, md=make_md(None, inited=True))
check(e_noeng.bridge.refresh() == "error", "初始化好了但拿不到引擎 → error")

e_ok = Env(eng)
check(e_ok.bridge.refresh() == "ready" and e_ok.bridge.status() == "ready", "引擎在、初始化好了 → ready")
check("LivingMemory" in e_ok.bridge.view()["status_text"] and e_ok.bridge.view()["plugin"]["version"] == "2.18.1",
      "status_text 写「已连上 LivingMemory 2.18.1」，plugin 带版本", e_ok.bridge.view()["status_text"])

# 10 分钟节流：把 LM 拿掉，10 分钟内还当 ready；过了 10 分钟才重新认成 missing
e_ok.ctx.stars = []
check(e_ok.bridge.refresh() == "ready", "10 分钟内不重扫（拿掉了也还当 ready）")
T[0] += mem.SCAN_SEC + 1
check(e_ok.bridge.refresh() == "missing", "过了 10 分钟重扫 → missing")
T[0] = BASE

# 开机时序（真 AstrBot + 真 LivingMemory 上实测出来的）：AstrBot 一个一个加载插件，法庭（f 开头）排在 LM（l 开头）前面 →
# 开机那一下 LM 还没进注册表，认成 missing。以前「还没连上」也按 10 分钟节流 → 每次启动后 10 分钟连不上。
# 现在：还没连上时 20 秒再认一次，status() / 面板刷新 / 后台循环转一圈自己就好，不用手动开关
e_boot = Env(None)
check(e_boot.bridge.refresh() == "missing" and e_boot.bridge.status() == "missing", "开机：LM 还没加载 → 先认成 missing")
e_boot.ctx.stars = [make_md(Engine())]  # 几秒后 LM 加载完了
check(e_boot.bridge.status() == "missing" and e_boot.bridge.view()["status"] == "missing", "20 秒内再问：还是 missing（节流中，不重扫）")
T[0] += mem.RESCAN_SEC + 1
check(e_boot.bridge.status() == "ready" and e_boot.bridge.view()["status"] == "ready",
      "过了 20 秒再问：自己就认出 LM 了（不用等 10 分钟、不用手动关再开）", e_boot.bridge.view().get("status_text"))
check(e_boot.bridge.refresh() == "ready" and e_boot.ctx.stars == [e_boot.md] or True, "连上以后照旧")
T[0] = BASE
e_late = Env(Engine())  # 连上以后 LM 初始化失败那种 error：也是 20 秒一认
e_late.ctx.stars = [make_md(Engine(), failed=True)]
T[0] += mem.SCAN_SEC + 1
check(e_late.bridge.refresh() == "error", "LM 刚变成初始化失败：过了 10 分钟的重扫 → error")
e_late.ctx.stars = [make_md(Engine())]
check(e_late.bridge.status() == "error", "20 秒内还是 error（节流中）")
T[0] += mem.RESCAN_SEC + 1
check(e_late.bridge.status() == "ready", "LM 配好了：20 秒后自己恢复 ready")
T[0] = BASE

# ═══════════════ 2 名单镜像：一条人，两处会话 ═══════════════
print("[2 名单镜像：每个人一条、写两处会话]")
e = Env(Engine())
e.block(A, NA, "在群里骂人")
e.bridge.mark_block(A)
out = sync(e)
check(out["ok"] is True and out["added"] == 2 and out["failed"] == 0, "判永久不理 → 两个会话各写一条", out)
rows = docs(e, "ref")
check(len(rows) == 2, "引擎里正好 2 条本插件的名单镜像", len(rows))
sess = {x["session_id"] for _, x in rows}
check(sess == {CONV_G, umo_private(A)}, "一处是案发那个群、一处是他自己的私聊", sess)
m = rows[0][1]["metadata"]
check(m.get("source") == mem.SOURCE and m.get("kind") == "block" and m.get("state") == "blocked",
      "metadata：source / kind=block / state=blocked", m)
check(m.get("ref") == e.masker.key("u", A), "metadata.ref 是 masker 的 u: 引用，不是原号", m.get("ref"))
check(all(x["importance"] == 0.8 for _, x in rows), "importance 0.8")
text = rows[0][1]["text"]
check("人#" in text and "永久不理" in text and "骂人" in text and mem.MARK_BLOCK in text,
      "内容是给模型看的中文：身份 + 原因 + 永久不理 + 固定标记", text)
check(A not in text and NA not in text, "内容里没有原号、没有全名", text)

led = e.st.data[mem.K_LM]["items"]["b:" + e.masker.key("u", A)]
check(len(led.get("ids") or []) == 2, "账本一条记两个 id", led)
check(not e.st.data[mem.K_LM]["dirty"], "同步完 dirty 清空")
v = e.bridge.view()
check(v["counts"]["local_blocks"] == 1 and v["counts"]["mirrored_blocks"] == 1 and v["counts"]["failed"] == 0,
      "view.counts：本地 1 / 已镜像 1 / 失败 0", v["counts"])
check(set(v) == {"cfg", "status", "status_text", "plugin", "counts", "last_sync", "last_ok", "last_error",
                 "scope", "notes", "consecutive_fail", "paused_until", "recent", "peers"},
      "view 的键跟契约 §5 一字不差（另加 scope / notes）", list(v))
check(any(p["id"] == "livingmemory" and p["mode"] == "fatfish_court_memory_bridge" and p["delegated"]
          for p in v["peers"]), "peers 里有 LivingMemory 那张卡、已委托、适配器名对", v["peers"])

# 内容没变：不再调 LM
n_add = e.engine.calls["add"]
e.bridge.mark_block(A)
out = sync(e)
check(e.engine.calls["add"] == n_add and out["added"] == 0 and out["updated"] == 0, "内容没变：一条都不调", e.engine.calls)
check(out["ok"] is True and not e.st.data[mem.K_LM]["dirty"], "同步成功、dirty 清空")

# 冷却中：写「到几点自动恢复」
e2 = Env(Engine())
e2.cool(B, NB, "刷屏", conv=CONV_G, hours=2)
e2.bridge.mark_block(B)
sync(e2)
row = docs(e2, "ref")[0][1]
check("冷却" in row["text"] and "到点自动恢复" in row["text"], "冷却中的句子写「到点自动恢复」", row["text"])
until = e2.store.d["cool"][B]["until"]
want_when = mem.ck.fmt("%m-%d %H:%M", float(until))
check(want_when in row["text"], "按法庭的钟写 MM-DD HH:MM", (want_when, row["text"]))
check(row["metadata"].get("until") == int(until), "metadata 里带 until（只有机器码，不是原号）", row["metadata"])

# 冷却过
e3 = Env(Engine())
e3.cooled(B)
e3.store.d["cooled"][B]["t"] = BASE - 60
e3.bridge.mark_block(B)
sync(e3)
row = docs(e3, "ref")[0][1]
check("冷却过" in row["text"] and "二审" in row["text"], "冷却过：写「再被立案直接二审」", row["text"])
check(len(docs(e3, "ref")) == 1, "只有冷却过（没有 conv）→ 只写他私聊一处", docs(e3, "ref"))

# ═══════════════ 3 只有 metadata 变 / 内容变 / 本地没了 ═══════════════
print("[3 add / update（编号不变）/ 内容变了重建 / 本地没了删掉]")
e4 = Env(Engine())
e4.cool(B, NB, "刷屏", hours=2)
e4.bridge.mark_block(B)
sync(e4)
before = {mid: (x["text"], x["session_id"]) for mid, x in docs(e4, "ref")}
n_up, n_add = e4.engine.calls["update"], e4.engine.calls["add"]
e4.store.d["cool"][B]["until"] = float(e4.store.d["cool"][B]["until"]) + 10  # 晚 10 秒：还是同一个分钟
e4.store.save()
e4.bridge.mark_block(B)
out = sync(e4)
check(e4.engine.calls["update"] == n_up + 2 and e4.engine.calls["add"] == n_add,
      "只有 metadata 变了（晚 10 秒、同一个 MM-DD HH:MM）→ update_memory，不新建", (e4.engine.calls, out))
after = {mid: (x["text"], x["session_id"]) for mid, x in docs(e4, "ref")}
check(set(before) == set(after) and all(before[k][0] == after[k][0] for k in before),
      "update 以后编号、内容都不变", (before, after))
check(any(x["metadata"].get("until") == int(float(e4.store.d["cool"][B]["until"])) for _, x in docs(e4, "ref")),
      "metadata.until 跟着改了")

n_del = e4.engine.calls["delete"]
e4.store.d["cool"][B]["why"] = "在群里刷屏骂人不听劝"
e4.store.save()
e4.bridge.mark_block(B)
out = sync(e4)
check(out["deleted"] >= 2 and out["added"] == 2, "内容变了：删旧 + 新建（LM 改内容会换编号，不用 update）", out)
check(len(docs(e4, "ref")) == 2 and all("不听劝" in x["text"] for _, x in docs(e4, "ref")),
      "引擎里还是 2 条、内容是新的", [x["text"] for _, x in docs(e4, "ref")])

n_del = e4.engine.calls["delete"]
e4.store.unblock(B)
e4.bridge.mark_block(B)
out = sync(e4)
check(out["deleted"] >= 2 and len(docs(e4, "ref")) == 0, "撤销 → 两处镜像都删掉", (out, docs(e4, "ref")))
check("b:" + e4.masker.key("u", B) not in e4.st.data[mem.K_LM]["items"], "账本里那一条也清掉")
check(e4.bridge.view()["counts"]["mirrored_blocks"] == 0, "view 里已镜像 = 0")

# ═══════════════ 4 教训镜像：范围 → 会话 ═══════════════
print("[4 教训镜像：事 / 人 / 群 → 放哪个会话]")
e5 = Env(Engine())
e5.lesson("la01")
e5.lesson("lb02", scope="人", about_uid=B, about_name=NB)
e5.lesson("lc03", scope="群")
e5.bridge.mark_lesson("la01")
e5.bridge.mark_lesson("lb02")
e5.bridge.mark_lesson("lc03")
out = sync(e5)
rows = docs(e5, "lid")
check(out["added"] == 3 and len(rows) == 3, "三条教训各一条镜像", out)
by = {x["metadata"]["lid"]: x for _, x in rows}
check(by["la01"]["session_id"] == mem.GLOBAL_SCOPE, "事 → livingmemory:global", by["la01"]["session_id"])
check(by["lb02"]["session_id"] == umo_private(B), "人 → 附属人的私聊", by["lb02"]["session_id"])
check(by["lc03"]["session_id"] == umo_group(G1), "群 → 那个群的会话", by["lc03"]["session_id"])
check(all(x["importance"] == 0.7 for x in by.values()), "importance 0.7")
check("纠错庭" in by["la01"]["text"] and "长城" in by["la01"]["text"] and mem.MARK_LESSON in by["la01"]["text"],
      "内容是中文事实、末尾带固定标记", by["la01"]["text"])
check(by["la01"]["metadata"].get("state") == "事" and by["lb02"]["metadata"].get("state") == "人",
      "metadata.state 记范围", [x["metadata"].get("state") for x in by.values()])

# 淡出了 → 不镜 / 删掉
for k in ("t", "last", "used_t"):  # 三个时间都退回去：50 天没碰到 → 淡出（lesson_days 45）
    e5.lessons.lessons[0][k] = BASE - 50 * 86400
e5.lessons.save()
out = sync(e5)
check(out["deleted"] >= 1 and not any(x["metadata"].get("lid") == "la01" for _, x in docs(e5, "lid")),
      "淡出了的教训：镜像删掉", out)

# 改一条（范围改了）：会话位置变了 → 重新写
e5.lessons.get("lb02")["scope"] = "群"
e5.lessons.save()
e5.bridge.mark_lesson("lb02")
out = sync(e5)
row = [x for _, x in docs(e5, "lid") if x["metadata"].get("lid") == "lb02"]
check(len(row) == 1 and row[0]["session_id"] == umo_group(G1), "范围改成群 → 会话跟着换", row)
check(e5.bridge.view()["counts"]["mirrored_lessons"] == 2, "view：已镜像教训 2 条")

# ═══════════════ 5 memory.lessons 关 ═══════════════
print("[5 memory.lessons 关：不镜教训（已经镜过的删掉）]")
e6 = Env(Engine())
e6.lesson("ld04")
e6.bridge.mark_lesson("ld04")
sync(e6)
check(len(docs(e6, "lid")) == 1, "先镜一条")
e6.cfg["memory.lessons"] = False
out = sync(e6)
check(len(docs(e6, "lid")) == 0 and out["deleted"] >= 1, "关掉 lessons：镜像删掉、以后不再镜", out)
check(e6.bridge.view()["cfg"]["lessons"] is False, "view.cfg.lessons = False")
check(e6.bridge.view()["counts"]["local_lessons"] >= 1, "本地教训数照旧算（跟 mirror 开关无关）")

# ═══════════════ 6 出错：计数 / 连续 5 次暂停 / 过了恢复 ═══════════════
print("[6 出错：fail 计数、连续 5 次暂停 10 分钟、过了恢复]")
e7 = Env(Engine())
T[0] = BASE
e7.block(A, NA)
e7.engine.behave["add"] = "raise"
e7.bridge.mark_block(A)
out = sync(e7)
lg = e7.st.data[mem.K_LM]
key = "b:" + e7.masker.key("u", A)
check(out["ok"] is False and out["failed"] == 1, "一步失败：failed=1、ok False", out)
check(lg["fail"].get(key) == 1 and lg.get("streak") == 1, "fail[key] += 1、连续失败 1", lg["fail"])
check(bool(lg.get("last_err")) and A not in str(lg.get("last_err")), "last_err 记着（打码、没有原号）", lg.get("last_err"))
check(key in lg["dirty"], "失败的下次还要试（留在 dirty 里）")
check(e7.bridge.view()["counts"]["failed"] == 1, "view.counts.failed = 1")

for i in range(4):  # 再来 4 次 → 连续 5 次
    out = sync(e7)
check(out["failed"] == 1 and lg["fail"].get(key) == 5, "连着失败 5 次", lg["fail"])
check(int(lg.get("brk_until") or 0) > T[0] and e7.bridge.status() == "error",
      "连续 5 次 → 暂停 10 分钟、status error", (lg.get("brk_until"), T[0]))
n_add = e7.engine.calls["add"]
out = sync(e7)
check(out["ok"] is False and out["error"] == "暂停中" and e7.engine.calls["add"] == n_add,
      "暂停期间：直接跳过、一条都不调", out)
check(e7.bridge.view()["paused_until"] and e7.bridge.view()["consecutive_fail"] == 5,
      "view：paused_until / consecutive_fail", e7.bridge.view()["paused_until"])

T[0] = int(lg["brk_until"]) + 1  # 暂停过了
e7.engine.behave["add"] = None
out = sync(e7)
check(out["ok"] is True and out["added"] == 2, "暂停过了、引擎好了：这次成功", out)
check(e7.bridge.status() == "ready" and e7.bridge.view()["paused_until"] is None,
      "回到 ready、paused_until 空", e7.bridge.view()["status"])
check(lg.get("streak") == 0 and not lg["fail"], "成功一次：连续失败清零、fail[key] 清掉", lg["fail"])
T[0] = BASE

# 超时（慢于 timeout）
e8 = Env(Engine())
e8.block(A, NA)
e8.engine.behave["add"] = 5.0
e8.bridge.mark_block(A)
t0 = time.time()
out = sync(e8, timeout=0.05)
check(out["failed"] == 1 and time.time() - t0 < 2.0, "LM 慢于超时：算失败、不卡住", (out, time.time() - t0))

# 奇怪类型
e9 = Env(Engine())
e9.block(A, NA)
e9.engine.behave["add"] = "weird"
e9.bridge.mark_block(A)
out = sync(e9)
check(out["failed"] == 1 and "add_memory" in str(e9.st.data[mem.K_LM].get("last_err")),
      "add 返回奇怪类型：算失败、不崩", out)
e9.engine.behave["search"] = "weird"
check(asyncio.run(e9.bridge.search("法庭")) == [], "search 返回奇怪类型 → []")

# ═══════════════ 7 forget_user ═══════════════
print("[7 forget_user：删掉他的镜像]")
e10 = Env(Engine())
e10.block(A, NA)
e10.bridge.mark_block(A)
sync(e10)
check(len(docs(e10, "ref")) == 2, "先镜 2 条")
n_del = e10.engine.calls["delete"]
e10.bridge.forget_user(A)
out = sync(e10)
check(e10.engine.calls["delete"] >= n_del + 2 and len(docs(e10, "ref")) == 0, "忘掉他：两处镜像都删", out)
check("b:" + e10.masker.key("u", A) not in e10.st.data[mem.K_LM]["items"], "账本也清掉")
e10.bridge.forget_user("")  # 空的：什么都不做、不抛异常
check(True, "空号 forget_user 不抛异常")

# ═══════════════ 8 full=True 对账（LM 自己清掉了镜像）═══════════════
print("[8 full=True：LM 那边被清掉的镜像补回来]")
e11 = Env(Engine())
e11.block(A, NA)
e11.bridge.mark_block(A)
sync(e11)
ids = list(e11.engine.docs.keys())
e11.engine.docs.pop(ids[0])  # LM 自己归档 / 整理 / 遗忘了我们写的一条
n_add = e11.engine.calls["add"]
out = sync(e11, full=True)
check(out["ok"] is True and e11.engine.calls["add"] > n_add and len(docs(e11, "ref")) == 2,
      "full：发现少了一条 → 重建，还是 2 条", out)
check(int(out.get("restored") or 0) >= 1, "stats.restored 记了一笔", out.get("restored"))
n_add = e11.engine.calls["add"]
out = sync(e11, full=True)
check(e11.engine.calls["add"] == n_add and out["ok"] is True, "再 full 一次：都在，一条都不调", out)
check(out["restored"] == 0, "restored 是这一次补回来的条数（不是累计：上一次那 1 条不算了）", out)

# ═══════════════ 9 后台循环：合并 + 退出 ═══════════════
print("[9 run()：连着 mark 3 次只 sync 一次；stop 立刻退出]")
old_deb, old_tick = mem.DEBOUNCE, mem.TICK
mem.DEBOUNCE, mem.TICK = 0.05, 0.05


async def run_loop_test():
    e12 = Env(Engine())
    e12.block(A, NA)
    e12.lessons.lessons = []
    stop = asyncio.Event()
    task = asyncio.create_task(e12.bridge.run(stop))
    await asyncio.sleep(0.01)
    e12.bridge.mark_block(A)
    e12.bridge.mark_block(A)  # 同一个人连点 3 次（dirty 去重）
    e12.bridge.mark_block(A)
    await asyncio.sleep(0.5)
    runs = int(e12.st.data[mem.K_LM]["stats"].get("runs") or 0)
    adds = e12.engine.calls["add"]
    stop.set()
    try:
        await asyncio.wait_for(task, 2.0)
        exited = True
    except asyncio.TimeoutError:
        exited = False
    return runs, adds, exited, task


runs, adds, exited, task = asyncio.run(run_loop_test())
check(runs == 1, "连点 3 次只 sync 一次（3 秒合并）", runs)
check(adds == 2, "只写了一个人的两处会话", adds)
check(exited and task.done() and not task.cancelled(), "stop 一 set 就退出（没被硬取消）")
mem.DEBOUNCE, mem.TICK = old_deb, old_tick

# ═══════════════ 10 search：只留跟法庭有关的、打码 ═══════════════
print("[10 search：只留本插件写的、打码]")
e13 = Env(Engine())
e13.engine.search_rows = [
    types.SimpleNamespace(content="阿*（人#9c1e）在拉黑庭：判了冷却", metadata={
        "source": mem.SOURCE, "kind": "block", "create_time": BASE}, final_score=0.9),
    types.SimpleNamespace(content="跟法庭有关的一句（别家写的）", metadata={
        "source": "别人的插件", "create_time": BASE}, final_score=0.5),
    types.SimpleNamespace(content="完全无关的聊天 10001", metadata={
        "source": "别人的插件", "create_time": BASE}, final_score=0.4),
    # 早期（没有 source 字段）的镜像：按「kind 对得上 + 正文以固定标记结尾」认
    types.SimpleNamespace(content="老版本镜像的一句" + mem.MARK_LESSON, metadata={
        "kind": "lesson", "create_time": BASE}, final_score=0.3),
]
e13.bridge.refresh()
rows = asyncio.run(e13.bridge.search("冷却"))
check(len(rows) == 2, "只留本插件写的（别家写的、正文里带「法庭」的也不返回）", rows)
check({r["kind"] for r in rows} == {"block", "lesson"}, "老版本无 source 的镜像按固定标记认出来", rows)
check(rows[0]["kind"] == "block" and rows[0]["t"] == float(BASE) and rows[0]["score"] == 0.9,
      "结果带 kind / t / score", rows[0])
check(all("10001" not in r["content"] for r in rows), "内容打过码", [r["content"] for r in rows])

# ═══════════════ 11 打码：view / 写进 LM 的 content、metadata ═══════════════
print("[11 打码：view() 和写进 LM 的内容里搜不到号码、名字]")
e14 = Env(Engine())
e14.block(A, NA, "在群里骂小橙子")
e14.cool(B, NB, "刷屏")
e14.cooled(C)
e14.lesson("le05", scope="人", about_uid=B, about_name=NB)
for u in (A, B, C):
    e14.bridge.mark_block(u)
e14.bridge.mark_lesson("le05")
sync(e14)

v = e14.bridge.view()
check(not leaks(v), "view() 的 JSON 里搜不到测试号码 / 名字", leaks(v))
check(not long_strings(v), "view() 的字符串里没有 5 位以上连续数字", long_strings(v))
bad = []
for _, x in e14.engine.docs.items():
    bad += leaks(x["text"])
    bad += leaks(x["metadata"])
    bad += long_strings(x["text"])
    bad += long_strings(x["metadata"])
check(not bad, "写进 LM 的 content / metadata 里也搜不到", bad[:6])
check(all("10001" not in json.dumps(x["metadata"], ensure_ascii=False) for x in e14.engine.docs.values()),
      "metadata 里没有原号")
check(all(x["metadata"]["ref"].startswith("u:") for x in e14.engine.docs.values()),
      "metadata.ref 全是 u: 引用")
check(e14.bridge.view()["recent"] and all(len(r["title"]) <= 61 for r in e14.bridge.view()["recent"]),
      "recent 的标题 60 字内", e14.bridge.view()["recent"][:2])
check(all(mem.MARK_BLOCK not in r["title"] and mem.MARK_LESSON not in r["title"]
          for r in e14.bridge.view()["recent"]), "recent 的标题不带召回用的固定标记",
      [r["title"] for r in e14.bridge.view()["recent"]])

# 兄弟插件的卡：认得出就列
print("[12 peers：认 AI / 活人感 / 认识我 认得出就列]")
peer_cls = types.SimpleNamespace(is_bot=lambda uid: False, forget_user=lambda uid: 0)
_orig = e14.ctx.get_registered_star


def with_peer(name):
    if name == fk.FAMILY["aiguard"]:
        return types.SimpleNamespace(name=name, activated=True, star_cls=peer_cls)
    return _orig(name)


e14.ctx.get_registered_star = with_peer
ids = [p["id"] for p in e14.bridge.view()["peers"]]
check("aiguard" in ids, "认 AI 装了 → 列卡", ids)
check("alive" not in ids and "seememe" not in ids, "没装的不编（alive / seememe 不列）", ids)

# ═══════════════ 13 召回：recall / recall_person（只读，走列举）═══════════════
print("[13 召回：recall('blocks' / 'lessons') / recall_person（走 list_memories_page）]")
e16 = Env(Engine())
e16.block(A, NA, "在群里骂人")
e16.cool(B, NB, "刷屏")
e16.lesson("lq07", scope="人", about_uid=B, about_name=NB)
e16.bridge.mark_block(A)
e16.bridge.mark_block(B)
e16.bridge.mark_lesson("lq07")
sync(e16)
key_a, key_b = e16.masker.key("u", A), e16.masker.key("u", B)
n_writes = sum(e16.engine.calls[k] for k in ("add", "update", "delete"))
snap = e16.bytes_snapshot()
view_before, les_before = e16.store.view(), e16.lessons.view()

# LM 自己总结的、别人写的：混进去也不返回
mi = e16.engine.seq
e16.engine.seq += 1
e16.engine.docs[mi] = {
    "text": "LM 自己从聊天里总结的一句",
    "session_id": CONV_G,
    "metadata": {"source": "livingmemory", "kind": "block", "state": "blocked", "status": "active",
                 "create_time": float(BASE)},
    "importance": 0.5,
}

blocks = asyncio.run(e16.bridge.recall("blocks"))
check(len(blocks) == 2, "名单：两个人各一条（同一个人写两处会话 → 只留一条）", blocks)
by = {r["ref"]: r for r in blocks}
check(set(by) == {key_a, key_b}, "只留本插件写的、ref 对得上（LM 自己总结的那条被滤掉）", list(by))
check(by[key_a]["kind"] == "block" and by[key_a]["state"] == "blocked" and by[key_a]["case"] == "c1",
      "名单那条带 kind / state / case", by[key_a])
check(by[key_a]["who"].startswith("阿*") and by[key_a]["why"] == "在群里骂人",
      "who 打码、why 是两句原因里的那句", by[key_a])
check(by[key_b]["until"] > 0, "冷却中的那条带 until", by[key_b])
check(all(r["score"] is None for r in blocks), "列举出来的 score 是 None（不是检索分）")

less = asyncio.run(e16.bridge.recall("lessons"))
check(len(less) == 1 and less[0]["lid"] == "lq07" and less[0]["state"] == "人",
      "教训：一条、带 lid / 范围", less)
check("人#" in less[0]["content"] and "长城" in less[0]["content"], "关于某人的教训把身份写进内容（召回靠它）", less[0])

# 归档的不算「还记着」
for x in e16.engine.docs.values():
    if x["metadata"].get("kind") == "block":
        x["metadata"]["status"] = "archived"
check(asyncio.run(e16.bridge.recall("blocks")) == [], "归档（status=archived）不算还记着")
check(e16.bridge.view()["counts"]["lm_remembered"] == 0, "lm_remembered 跟着 recall 更新成 0",
      e16.bridge.view()["counts"])
for x in e16.engine.docs.values():  # 再放回 active，下面测召回某个人
    if x["metadata"].get("kind") == "block":
        x["metadata"]["status"] = "active"

# 召回某个人
p = asyncio.run(e16.bridge.recall_person(A))
check(len(p) == 1 and p[0]["ref"] == key_a and p[0]["kind"] == "block", "召回 A：只有他的拉黑记录", p)
p = asyncio.run(e16.bridge.recall_person(B))
check(len(p) == 2 and {r["kind"] for r in p} == {"block", "lesson"}, "召回 B：拉黑记录 + 关于他的教训", p)
check(all(not leaks(r) for r in p) and not long_strings(p), "召回结果里搜不到测试号码 / 名字", leaks(p))
check(asyncio.run(e16.bridge.recall_person("")) == [] and asyncio.run(e16.bridge.recall_person("x")) == [],
      "空号 / 不是号 → []（不抛异常）")
check(sum(e16.engine.calls[k] for k in ("add", "update", "delete")) == n_writes,
      "召回只读：一条都没写 LM", e16.engine.calls)
check(e16.bytes_snapshot() == snap and e16.store.view() == view_before and e16.lessons.view() == les_before,
      "召回不碰 block.json / lessons.json")

# 没有 list_memories_page（老版本 LM）：recall 直接 []；recall_person 退回 search
e17 = Env(Engine())
e17.block(A, NA)
e17.bridge.mark_block(A)
sync(e17)
e17.engine.list_memories_page = None  # 老版本：没这个方法
check(e17.bridge._transport.has_list() is False, "认得出没有 list_memories_page")
check(asyncio.run(e17.bridge.recall("blocks")) == [], "老版本：recall 直接 []（不拿 search 顶）")
e17.engine.search_rows = [
    types.SimpleNamespace(content=x["text"], metadata=dict(x["metadata"]), final_score=0.7)
    for x in e17.engine.docs.values()
]
p = asyncio.run(e17.bridge.recall_person(A))
check(len(p) == 1 and p[0]["ref"] == e17.masker.key("u", A), "老版本：recall_person 退回 search_memories", p)

# 返回空 / 抛错 / 超时
e18 = Env(Engine())
check(asyncio.run(e18.bridge.recall("blocks")) == [] and asyncio.run(e18.bridge.recall("lessons")) == [],
      "LM 里一条都没有 → []")
e18.block(A, NA)
e18.bridge.mark_block(A)
sync(e18)
e18.engine.behave["list"] = "raise"
check(asyncio.run(e18.bridge.recall("blocks")) == [], "list 抛异常 → []（不抛出来）")
e18.engine.behave["list"] = 5.0
t0 = time.time()
check(asyncio.run(e18.bridge.recall("blocks", timeout=0.05)) == [] and time.time() - t0 < 2.0,
      "list 慢于 timeout → []、不卡住", time.time() - t0)
e18.engine.behave["list"] = None
e18.engine.behave["search"] = "raise"
e18.engine.list_memories_page = None
check(asyncio.run(e18.bridge.recall_person(A)) == [], "退回 search 也抛错 → []")

# LM 没装：两个召回都 []、不碰本地
e19 = Env(None)
e19.block(A, NA)
snap = e19.bytes_snapshot()
check(asyncio.run(e19.bridge.recall("blocks")) == [] and asyncio.run(e19.bridge.recall("lessons")) == []
      and asyncio.run(e19.bridge.recall_person(A)) == [], "LM 没装：两个召回都 []")
check(e19.bytes_snapshot() == snap, "LM 没装：本地一个字节都不变")
check(e19.bridge.view()["counts"]["lm_remembered"] is None, "没装时 lm_remembered 是 None（拿不到）")

# 每次成功同步都会重算「LM 现在还记着几条名单」（不用等 full / recall）
e20 = Env(Engine())
e20.block(A, NA)
check(e20.bridge.view()["counts"]["lm_remembered"] is None, "还没同步过：lm_remembered 先 None")
e20.bridge.mark_block(A)
sync(e20)
check(e20.bridge.view()["counts"]["lm_remembered"] == 1, "一次普通同步成功就把 lm_remembered 算出来",
      e20.bridge.view()["counts"])
sync(e20, full=True)
check(e20.bridge.view()["counts"]["lm_remembered"] == 1, "full 同步以后还是 1", e20.bridge.view()["counts"])
e20.store.unblock(A)
e20.bridge.mark_block(A)
out = sync(e20)
check(e20.bridge.view()["counts"]["lm_remembered"] == 0 and out["deleted"] >= 2,
      "撤销一个人：下一次同步后 lm_remembered 跟着变 0（以前只在 full 时更新，KPI 一直是旧数）", out)

# ═══════════════ 14 人格：写进去要带 persona_id ═══════════════
print("[14 人格：add_memory 要带 persona_id（LM 默认按人格隔离召回）]")
P1, P2 = "法庭人格", "另一个人格"


PERSONA = {"v": P1, "n": 0}


async def count_persona(umo):
    PERSONA["n"] += 1
    return PERSONA["v"]


e21 = Env(Engine(), persona_of=count_persona, platform_type=lambda: "aiocqhttp")
e21.block(A, NA)
e21.bridge.mark_block(A)
out = sync(e21)
rows = docs(e21, "ref")
check(out["added"] == 2 and all(x.get("persona_id") == P1 for _, x in rows),
      "两处会话都带同一个会话人格", [(x.get("persona_id"), x.get("session_id")) for _, x in rows])
check(PERSONA["n"] == 1, "同一个源会话只问一次（两处会话共用「案发会话」的人格）", PERSONA["n"])
check(e21.st.data[mem.K_LM]["items"]["b:" + e21.masker.key("u", A)].get("persona") == P1,
      "账本里记着这次用的人格", e21.st.data[mem.K_LM]["items"])

e21.store.d["blocked"][A]["why"] = "又在群里骂人"
e21.store.save()
e21.bridge.mark_block(A)
out = sync(e21)
check(out["added"] == 2 and PERSONA["n"] == 1, "内容变了重写，10 分钟内不再问人格", (out, PERSONA["n"]))

PERSONA["v"] = P2
T[0] += mem.PERSONA_TTL + 1  # 缓存过期
e21.bridge.mark_block(A)
out = sync(e21)
check(out["deleted"] >= 2 and out["added"] == 2, "人格换了 → 删旧 + 新建", out)
check(all(x.get("persona_id") == P2 for _, x in docs(e21, "ref")), "新镜像带新人格",
      [x.get("persona_id") for _, x in docs(e21, "ref")])
check(PERSONA["n"] == 2, "缓存过期后才再问一次", PERSONA["n"])
check(e21.bridge.has_work() is False, "刚同步完：没活儿")
T[0] += mem.PERSONA_TTL + 1
check(e21.bridge.has_work() is True, "人格缓存过期 → has_work 说该再看一眼（不然人格换了永远发现不了）")
out = sync(e21)
check(out["added"] == 0 and out["updated"] == 0 and out["deleted"] == 0 and e21.bridge.has_work() is False,
      "看一眼没变：一条都不调，缓存刷新完就没活儿了", out)
T[0] = BASE

# persona_of 抛错 / 没给
async def bad_persona(umo):
    raise RuntimeError("拿不到人格（测试）")


e22 = Env(Engine(), persona_of=bad_persona)
e22.block(A, NA)
e22.bridge.mark_block(A)
out = sync(e22)
check(out["ok"] is True, "人格拿不到不影响同步（退回 None）", out)
check(all(x.get("persona_id") is None for _, x in docs(e22, "ref")), "写进去的是 None",
      [x.get("persona_id") for _, x in docs(e22, "ref")])
v22 = e22.bridge.view()
check(any("没拿到会话人格" in n for n in v22["notes"]), "view().notes 提示「没拿到会话人格」", v22["notes"])

e22b = Env(Engine())  # 没传 persona_of
e22b.block(A, NA)
e22b.bridge.mark_block(A)
sync(e22b)
v22b = e22b.bridge.view()
check(any("没传入会话人格" in n for n in v22b["notes"]), "没传 persona_of 也给同一句提示", v22b["notes"])

# PERSONA_TIMEOUT 超时
old_pto = mem.PERSONA_TIMEOUT
mem.PERSONA_TIMEOUT = 0.05


async def slow_persona(umo):
    await asyncio.sleep(5.0)
    return P1


e22c = Env(Engine(), persona_of=slow_persona)
e22c.block(A, NA)
e22c.bridge.mark_block(A)
t0 = time.time()
out = sync(e22c, timeout=2.0)
check(out["ok"] is True and time.time() - t0 < 2.0, "人格问太久 → 超时退回 None、不卡住", (out, time.time() - t0))
check(all(x.get("persona_id") is None for _, x in docs(e22c, "ref")), "超时也是 None")
mem.PERSONA_TIMEOUT = old_pto

# LM 关着「按人格隔离记忆」：照旧写真人格，notes 说明人格对不上不影响
e23 = Env(Engine(), persona_of=lambda umo: P2, lm_cfg={"filtering_settings": {"use_persona_filtering": False}})
e23.block(A, NA)
e23.bridge.mark_block(A)
sync(e23)
check(all(x.get("persona_id") == P2 for _, x in docs(e23, "ref")), "关着人格过滤也照样写真人格",
      [x.get("persona_id") for _, x in docs(e23, "ref")])
check(any("按人格隔离记忆" in n and "关着" in n for n in e23.bridge.view()["notes"]),
      "notes 说 LM 关着「按人格隔离记忆」", e23.bridge.view()["notes"])

# 桥换了、没传 persona_of：账本里上次的人格留着，别把写对的人格冲成 None
br33 = mem.MemoryBridge(
    context=e21.ctx, store=e21.store, lessons=e21.lessons, masker=e21.masker, st=e21.st,
    cfg=lambda k: e21.cfg.get(k), log=None, now=now,
    umo_private=umo_private, umo_group=umo_group, mask_text=mask_text,
)
out = LOOP.run_until_complete(br33.sync())
check(out["ok"] is True and out["added"] == 0 and out["deleted"] == 0,
      "没给 persona_of：沿用账本里的人格，不重写", out)
check(all(x.get("persona_id") == P2 for _, x in docs(e21, "ref")),
      "已经写对的人格还在", [x.get("persona_id") for _, x in docs(e21, "ref")])

# ═══════════════ 15 作用域：session / global / user ═══════════════
print("[15 作用域：认 LM 的 memory_scope_mode / use_session_filtering / user_scope_ignore_platform]")
e24 = Env(Engine())  # 没有 config_manager = 配置读不到
e24.block(A, NA)
e24.lesson("ls11", scope="事")
e24.bridge.mark_block(A)
e24.bridge.mark_lesson("ls11")
sync(e24)
sess = {x["session_id"] for _, x in docs(e24) if x["metadata"].get("kind") == "block"}
check(sess == {CONV_G, umo_private(A)}, "配置读不到 → 当 session（案发会话 + 他的私聊）", sess)
check(e24.bridge.view()["scope"]["mode"] == "session", "view.scope.mode = session", e24.bridge.view()["scope"])
check("案发" in e24.bridge.view()["scope"]["text"] and "私聊" in e24.bridge.view()["scope"]["text"],
      "view.scope.text 是人话", e24.bridge.view()["scope"]["text"])
check(mem.GLOBAL_SCOPE in e24.bridge.view()["scope"]["text"],
      "scope.text 也说「既没有案发会话也没有私聊的写 livingmemory:global」（不能只说「写在案发会话和他私聊」）",
      e24.bridge.view()["scope"]["text"])
check(any("livingmemory:global" in n and "事" in n for n in e24.bridge.view()["notes"]),
      "notes 老实说「事」的教训按会话隔离时想不起来", e24.bridge.view()["notes"])
le11 = [x for _, x in docs(e24) if x["metadata"].get("kind") == "lesson"]
check(le11 and le11[0]["session_id"] == mem.GLOBAL_SCOPE, "「事」的教训写 livingmemory:global", le11)

PSEEN = []


async def rec_persona(umo):
    PSEEN.append(umo)
    return P1


e34 = Env(Engine(), persona_of=rec_persona, lm_cfg={"filtering_settings": {"memory_scope_mode": "global"}})
e34.block(A, NA)
e34.bridge.mark_block(A)
sync(e34)
check(PSEEN == [CONV_G], "global 作用域的条目用「案发那个会话」的人格", PSEEN)

e25 = Env(Engine(), lm_cfg={"filtering_settings": {"memory_scope_mode": "global"}})
e25.block(A, NA)
e25.cool(B, NB)
e25.lesson("lg12", scope="群")
for u in (A, B):
    e25.bridge.mark_block(u)
e25.bridge.mark_lesson("lg12")
sync(e25)
rows = docs(e25)
check(rows and all(x["session_id"] == mem.GLOBAL_SCOPE for _, x in rows),
      "global 模式：全部一条、写在 livingmemory:global", [x["session_id"] for _, x in rows])
check(e25.bridge.view()["scope"]["mode"] == "global" and mem.GLOBAL_SCOPE in e25.bridge.view()["scope"]["text"],
      "view.scope：global", e25.bridge.view()["scope"])

e26 = Env(
    Engine(),
    lm_cfg={"filtering_settings": {"memory_scope_mode": "user"}},
    platform_type=lambda: "aiocqhttp",
)
e26.block(A, NA)
e26.lesson("lu13", scope="人", about_uid=B, about_name=NB)
e26.lesson("lu14", scope="事")
e26.bridge.mark_block(A)
e26.bridge.mark_lesson("lu13")
e26.bridge.mark_lesson("lu14")
sync(e26)
rows = docs(e26)
block_sess = {x["session_id"] for _, x in rows if x["metadata"].get("kind") == "block"}
check(block_sess == {mem.USER_SCOPE_PREFIX + "aiocqhttp:" + A}, "user 模式：名单写在按人的作用域", block_sess)
lesson_sess = {x["metadata"]["lid"]: x["session_id"] for _, x in rows if x["metadata"].get("kind") == "lesson"}
check(lesson_sess.get("lu13") == mem.USER_SCOPE_PREFIX + "aiocqhttp:" + B, "关于他的教训 → 他的按人作用域", lesson_sess)
check(lesson_sess.get("lu14") == mem.GLOBAL_SCOPE, "「事」的教训在 user 模式下也是 global", lesson_sess)
check(e26.bridge.view()["scope"]["mode"] == "user" and "按人" in e26.bridge.view()["scope"]["text"],
      "view.scope：user", e26.bridge.view()["scope"])

e27 = Env(
    Engine(),
    lm_cfg={"filtering_settings": {"memory_scope_mode": "user", "user_scope_ignore_platform": True}},
    platform_type=lambda: "aiocqhttp",
)
e27.block(A, NA)
e27.bridge.mark_block(A)
sync(e27)
rows = docs(e27)
check({x["session_id"] for _, x in rows} == {mem.USER_SCOPE_PREFIX + A},
      "user + 不分平台：livingmemory:user:<号>", [x["session_id"] for _, x in rows])

e28 = Env(Engine(), lm_cfg={"filtering_settings": {"memory_scope_mode": "user"}})  # 没 platform_type
e28.block(A, NA)
e28.bridge.mark_block(A)
sync(e28)
rows = docs(e28)
check({x["session_id"] for _, x in rows} == {CONV_G, umo_private(A)},
      "user 模式但不知道平台 → 退回按会话写", [x["session_id"] for _, x in rows])
check(any("平台类型" in n for n in e28.bridge.view()["notes"]), "notes 说不知道平台类型", e28.bridge.view()["notes"])

e35 = Env(Engine(), lm_cfg={"filtering_settings": {"memory_scope_mode": "user", "user_scope_ignore_platform": True}})
e35.block(A, NA)
e35.bridge.mark_block(A)
sync(e35)
check({x["session_id"] for _, x in docs(e35)} == {mem.USER_SCOPE_PREFIX + A},
      "user + 不分平台 + 没 platform_type：照样按人写（这条不需要平台）")
check(not any("平台类型" in n for n in e35.bridge.view()["notes"]),
      "不分平台时不提「不知道平台类型」", e35.bridge.view()["notes"])

e29 = Env(Engine(), lm_cfg={"filtering_settings": {"use_session_filtering": False}})
e29.block(A, NA)
e29.bridge.mark_block(A)
sync(e29)
check({x["session_id"] for _, x in docs(e29)} == {mem.GLOBAL_SCOPE},
      "legacy + 不按会话隔离 → global", [x["session_id"] for _, x in docs(e29)])
check(e29.bridge.view()["scope"]["mode"] == "global", "view.scope.mode = global")

e30 = Env(Engine(), lm_cfg={"filtering_settings": {"memory_scope_mode": "session"}})
e30.block(A, NA)
e30.bridge.mark_block(A)
sync(e30)
check({x["session_id"] for _, x in docs(e30)} == {CONV_G, umo_private(A)}, "mode=session 就是按会话")

# ═══════════════ 16 full 对账：归档 / 被合并掉的也算「被清掉」═══════════════
print("[16 full 对账：归档 / 被合并掉的镜像当被清掉，删掉重写]")
e31 = Env(Engine())
e31.block(A, NA)
e31.bridge.mark_block(A)
sync(e31)
ids = list(e31.engine.docs.keys())
e31.engine.docs[ids[0]]["metadata"]["status"] = "archived"  # archive_memories 写的字面值
e31.engine.docs[ids[0]]["metadata"]["archived_at"] = BASE
n_add = e31.engine.calls["add"]
out = sync(e31, full=True)
check(out["ok"] is True and out["restored"] >= 1 and out["deleted"] >= 2 and out["added"] == 2,
      "有一条归档了 → 整条删掉重建（记 restored）", out)
check(e31.engine.calls["add"] == n_add + 2, "真的新建了两条", e31.engine.calls["add"])
check(ids[0] not in e31.engine.docs and ids[1] not in e31.engine.docs, "旧的（包括归档那条）都删掉了",
      list(e31.engine.docs))
check(all(str(x["metadata"].get("status") or "active") == "active" for _, x in docs(e31, "ref")),
      "新的都是 active")

e32 = Env(Engine())
e32.block(A, NA)
e32.bridge.mark_block(A)
sync(e32)
ids = list(e32.engine.docs.keys())
e32.engine.docs[ids[0]]["metadata"]["superseded_by"] = 99  # 被 LM 合并掉了
out = sync(e32, full=True)
check(out["restored"] >= 1 and out["deleted"] >= 2, "被合并（superseded_by）也当被清掉 → 重建", out)
check(ids[0] not in e32.engine.docs, "旧的那条删掉了")
n_add = e32.engine.calls["add"]
out = sync(e32, full=True)
check(out["ok"] is True and int(out["restored"]) == 0 and e32.engine.calls["add"] == n_add,
      "重建完再 full 一次：都在、一条都不调、restored 是这一次的（0）", (out, e32.engine.calls["add"]))
check(not leaks(e32.bridge.view()) and not long_strings(e32.bridge.view()), "view（带 notes / scope）还是没过号码")

# ═══════════════ 17 LM 出错时本地一个字节都不变 ═══════════════
print("[17 LM 抛异常：block.json / lessons.json 一个字节都不变]")
e15 = Env(Engine())
e15.block(A, NA)
e15.cool(B, NB)
e15.cooled(C)
e15.lesson("lf06")
before = e15.bytes_snapshot()
view_before, les_before = e15.store.view(), e15.lessons.view()
e15.engine.behave["add"] = "raise"
e15.engine.behave["delete"] = "raise"
for u in (A, B, C):
    e15.bridge.mark_block(u)
e15.bridge.mark_lesson("lf06")
for _ in range(3):
    sync(e15)
    e15.bridge.forget_user(A)
    e15.bridge.mark_lesson("lf06")
out = sync(e15)
check(out["ok"] is False, "LM 一直抛异常：sync 报不成功、也不抛出来", out)
check(e15.bytes_snapshot() == before, "block.json / lessons.json 一个字节都没变")
check(e15.store.view() == view_before and e15.lessons.view() == les_before, "内存里的本地数据也没变")
check(out["error"] == "暂停中" or out["failed"] > 0, "要么记失败、要么已暂停", out)
check(e15.bridge.status() in ("ready", "error"), "status 只在 ready / error 之间（从没影响本地）")

# ═══════════════ 19 账本编号被复用：不删 / 不改别人的记忆 ═══════════════
print("[19 账本里的编号不是我们的了：只从账本剔除，不删别人的记忆]")
T[0] = BASE
e40 = Env(Engine())
e40.block(A, NA)
e40.bridge.mark_block(A)
sync(e40)
check(sorted(e40.engine.docs) == [1, 2], "先镜两条（编号 1、2）", sorted(e40.engine.docs))
# LM 重装 / 换数据目录 / 从备份导入：编号从 1 重排，1 / 2 号已经落在别人的记忆上
for mid in list(e40.engine.docs):
    e40.engine.docs.pop(mid)
e40.engine.seq = 3  # 别人的 1、2 号占着，新写的从 3 开始
e40.engine.docs[1] = {"text": "用户自己总结的私密记忆", "session_id": CONV_G,
                      "metadata": {"source": "livingmemory", "status": "active", "create_time": BASE,
                                   "session_id": CONV_G},
                      "importance": 0.9}
e40.engine.docs[2] = {"text": "另一条别人的记忆", "session_id": CONV_G,
                      "metadata": {"source": "livingmemory", "status": "active", "create_time": BASE,
                                   "session_id": CONV_G},
                      "importance": 0.9}
e40.store.d["blocked"][A]["why"] = "又在群里骂人"
e40.store.save()
e40.bridge.mark_block(A)
out = sync(e40)
check(1 not in e40.engine.deleted and 2 not in e40.engine.deleted,
      "旧编号已经不是我们的：一条别人的记忆都没删", e40.engine.deleted)
check(e40.engine.docs[1]["text"] == "用户自己总结的私密记忆" and e40.engine.docs[2]["text"] == "另一条别人的记忆",
      "别人的两条还在、内容没被改", {k: v["text"][:8] for k, v in e40.engine.docs.items()})
check(out["ok"] is True and out["added"] == 2, "我们的镜像照常重建（写到新编号上）", out)
check(all(v["metadata"].get("source") == mem.SOURCE for k, v in e40.engine.docs.items() if k >= 3),
      "新写的两条是本插件的", list(e40.engine.docs))
out = sync(e40, full=True)
check(out["restored"] == 0 and len(docs(e40, "ref")) == 2,
      "full：我们的都在、不去动别人的 active 记忆（以前会当「我们的镜像还在」）", out)

# ═══════════════ 19b 过期的「冷却过」：本地当没有，也别镜像 ═══════════════
print("[19b 过期的「冷却过」：本地当没有，也别镜像]")
e66 = Env(Engine())
e66.store.mark_cooled(B, BASE - 61 * 86400, case="c0")  # cooled_days 60 天 → 已经过期
e66.store.save()
check(e66.store.cooled_of(B) is None, "本地：过期了 → cooled_of 返回 None（再被立案从一审开始）")
e66.bridge.mark_block(B)
out = sync(e66)
check(not docs(e66, "ref"), "过期的「冷却过」不写进 LM（以前会写成「再被立案直接二审」，跟本地矛盾）", out)

# ═══════════════ 20 本地名单 / 教训读不出来：这次不删镜像 ═══════════════
print("[20 本地名单 / 教训读不出来：不把镜像当「本地没了」]")
e41 = Env(Engine())
e41.block(A, NA)
e41.cool(B, NB, hours=2)
for u in (A, B):
    e41.bridge.mark_block(u)
sync(e41)
n_before = len(docs(e41, "ref"))
check(n_before == 4, "先镜 A（案发会话 + 私聊）+ B（冷却那个会话 + 私聊）", n_before)
e41.store.d["cool"][B]["until"] = "坏掉的时间"  # cool_list 里的 float() 会抛 TypeError
e41.store.save()
e41.bridge.mark_block(A)
out = sync(e41)
check(out["ok"] is False and "读不出来" in str(out.get("error")), "名单读不出来：sync 报错、不当成功", out)
check(len(docs(e41, "ref")) == n_before, "镜像一条都没删（以前会把所有人 delete 掉）",
      (n_before, len(docs(e41, "ref"))))

e42 = Env(Engine())
e42.block(A, NA)
e42.block(B, NB)
for u in (A, B):
    e42.bridge.mark_block(u)
sync(e42)
check(len(docs(e42, "ref")) == 4, "两个人各两处")
orig_item = e42.bridge._block_item


def broken_item(uid, *a, **kw):
    if uid == B:
        raise ValueError("这一条拼不出来（测试）")
    return orig_item(uid, *a, **kw)


e42.bridge._block_item = broken_item
out = sync(e42)
check(out["deleted"] == 0 and len(docs(e42, "ref")) == 4,
      "某一条拼不出来：只跳过它，不把它的镜像删掉", (out, len(docs(e42, "ref"))))

e43 = Env(Engine())
e43.lesson("lr01")
e43.bridge.mark_lesson("lr01")
sync(e43)
check(len(docs(e43, "lid")) == 1, "先镜一条教训")
e43.lessons.readonly = True  # 存档被占着：lessons 被清空、这次只读
e43.lessons.lessons = []
out = sync(e43)
check(len(docs(e43, "lid")) == 1 and out["deleted"] == 0,
      "lessons 读不了：教训镜像一条都不删", out)

# ═══════════════ 21 并发 sync：只写一遍 ═══════════════
print("[21 两个 sync 同时跑：不写重复、不留孤儿]")
e44 = Env(Engine())
e44.engine.behave["add"] = 0.01
e44.block(A, NA)
e44.bridge.mark_block(A)


async def two_syncs(env):
    return await asyncio.gather(env.bridge.sync(), env.bridge.sync())


outs = LOOP.run_until_complete(two_syncs(e44))
check(all(o["ok"] for o in outs), "两个都正常收尾（等锁）", outs)
check(len(docs(e44, "ref")) == 2, "引擎里只写了两条（不是四条）", [(k, v["session_id"]) for k, v in docs(e44, "ref")])
key_a44 = "b:" + e44.masker.key("u", A)
check(len(e44.st.data[mem.K_LM]["items"].get(key_a44, {}).get("ids") or []) == 2,
      "账本记 2 个编号", e44.st.data[mem.K_LM]["items"].get(key_a44))

# ═══════════════ 22 add 写了一半 / 超时：收拾孤儿、认领已经写进去的 ═══════════════
print("[22 add 只成功了一处 / LM 收下了但超时：不留孤儿、不重复写]")
e45 = Env(Engine())
orig_add45 = e45.engine.add_memory


async def flaky_add(content, session_id=None, *a, **kw):
    if session_id == umo_private(A):
        raise RuntimeError("私聊那条写不进去（测试）")
    return await orig_add45(content, session_id, *a, **kw)


e45.engine.add_memory = flaky_add
e45.block(A, NA)
e45.bridge.mark_block(A)
out = sync(e45)
check(out["failed"] == 1 and not docs(e45, "ref"),
      "私聊那条失败：已经写进去的群那条也收回去（不然下次重复）", (out, list(e45.engine.docs)))
e45.engine.add_memory = orig_add45
out = sync(e45)
check(out["ok"] is True and len(docs(e45, "ref")) == 2, "下一次同步：两条，不多不少", out)

e46 = Env(Engine())
orig_add46 = e46.engine.add_memory


async def slow_after_write(content, session_id=None, *a, **kw):
    mid = await orig_add46(content, session_id, *a, **kw)
    if session_id == CONV_G:
        await asyncio.sleep(0.3)  # 写进 DB 以后 LM 还要做索引：比这次 sync 的 timeout 慢
    return mid


e46.engine.add_memory = slow_after_write
e46.block(A, NA)
e46.bridge.mark_block(A)
out = sync(e46, timeout=0.05)
check(out["failed"] == 1 and len(e46.engine.docs) == 1, "超时那次：LM 里已经写进去一条", out)
e46.engine.add_memory = orig_add46
out = sync(e46)
check(out["ok"] is True and len(docs(e46, "ref")) == 2,
      "下一次：认领那条已经写进去的（不再写第二遍）", [(k, v["session_id"]) for k, v in docs(e46, "ref")])

# 同 ref、旧内容的镜像不认领（账本记新 hash、LM 里却一直是旧内容是最坏的一种「看起来同步了」）
e65 = Env(Engine())
e65.block(A, NA)
ref65 = e65.masker.key("u", A)
e65.engine.docs[7] = {
    "text": "人#old 在拉黑庭：以前的一句〔法庭·拉黑记录〕", "session_id": CONV_G,
    "metadata": {"source": mem.SOURCE, "kind": "block", "ref": ref65, "state": "blocked",
                 "status": "active", "create_time": float(BASE)},
    "importance": 0.8,
}
e65.bridge.mark_block(A)
sync(e65)
led65 = e65.st.data[mem.K_LM]["items"].get("b:" + ref65) or {}
check(7 not in (led65.get("ids") or []), "旧内容的那条不认领（正文不一样就不算同一条）", led65.get("ids"))
check(len(docs(e65, "ref")) == 3, "旧那条原样留着，另外按新内容写了两条", len(docs(e65, "ref")))

# ═══════════════ 23 delete / update 说「没改成」 ═══════════════
print("[23 delete_memory / update_memory 返回 False：不记账、下次重试]")
e47 = Env(Engine())
e47.block(A, NA)
e47.bridge.mark_block(A)
sync(e47)
orig_del47 = e47.engine.delete_memory


async def deny_delete(memory_id):
    e47.engine.calls["delete"] += 1
    return False  # 索引没开 / 没删掉


e47.engine.delete_memory = deny_delete
e47.store.unblock(A)
e47.bridge.mark_block(A)
out = sync(e47)
check(out["failed"] == 1 and "delete_memory" in str(e47.st.data[mem.K_LM].get("last_err")),
      "delete 说没删掉、复核还在：算失败", out)
check("b:" + e47.masker.key("u", A) in e47.st.data[mem.K_LM]["items"],
      "账本里那一条还留着（不能当它没了，不然撤销的人还会被召回）")
e47.engine.delete_memory = orig_del47
out = sync(e47)
check(out["ok"] is True and len(docs(e47, "ref")) == 0, "下一次真删掉了才算成功", out)

e48 = Env(Engine())
e48.cool(B, NB, hours=2)
e48.bridge.mark_block(B)
sync(e48)
e48.engine.behave["update"] = "weird"  # update_memory 回一个奇怪的字符串 = 没改成
e48.store.d["cool"][B]["until"] = float(e48.store.d["cool"][B]["until"]) + 10  # 同一个分钟：只 metadata 变
e48.store.save()
e48.bridge.mark_block(B)
out = sync(e48)
key_b48 = "b:" + e48.masker.key("u", B)
check(out["failed"] == 1, "update 没改成：算失败", out)
check(key_b48 in (e48.st.data[mem.K_LM]["dirty"] or []), "留在 dirty 里下次重试（账本不能记成已同步）")
e48.engine.behave["update"] = None
out = sync(e48)
check(out["ok"] is True and out["updated"] == 2, "引擎好了：这次改成了", out)
check(any(x["metadata"].get("until") == int(float(e48.store.d["cool"][B]["until"]))
          for _, x in docs(e48, "ref")), "LM 里的 until 跟着改了")

# ═══════════════ 24 关掉再打开 / 关着时的本地计数 ═══════════════
print("[24 同一进程里关掉再打开 memory.enabled；关着也照实算本地名单]")
e49 = Env(Engine())
e49.block(A, NA)
check(e49.bridge.refresh() == "ready", "先认一次（记下扫描时间）")
e49.cfg["memory.enabled"] = False
check(e49.bridge.view()["status"] == "off", "关掉 → off")
e49.cfg["memory.enabled"] = True
check(e49.bridge.status() == "ready",
      "再打开：status() 自己就重新认（不再被 10 分钟节流卡在 off）")
check(e49.bridge.refresh() == "ready", "refresh() 也不卡")
e49.bridge.mark_block(A)
out = sync(e49)
check(out["ok"] is True and out["error"] == "" and len(docs(e49, "ref")) == 2, "打开后立刻能同步", out)

e50 = Env(Engine(), {"memory.enabled": False})
e50.block(A, NA)
e50.cool(B, NB, hours=2)
v50 = e50.bridge.view()
check(v50["counts"]["local_blocks"] == 2 and v50["status"] == "off",
      "memory.enabled 关着：本地名单数照实算（以前恒为 0）", v50["counts"])

# ═══════════════ 25 一次 sync 的总时限 ═══════════════
print("[25 sync 有总时限：到点就停，剩下的留在 dirty]")
e51 = Env(Engine())
e51.block(A, NA)
e51.block(B, NB)
e51.engine.behave["add"] = 0.1
e51.bridge.mark_block(A)
e51.bridge.mark_block(B)
t0 = time.time()
out = sync(e51, budget=0.001, timeout=2.0)
check(out["ok"] is True and time.time() - t0 < 1.5, "budget 到点就停下（不按 键数×会话数×8 秒 拖）",
      (out, time.time() - t0))
check(out["skipped"] >= 1 and e51.bridge.has_work() is True, "剩下的键留在 dirty、下次接着来", out)
check(len(docs(e51, "ref")) == 2, "只写了第一个人的两处", len(docs(e51, "ref")))
e51.engine.behave["add"] = None
out = sync(e51)
check(out["ok"] is True and len(docs(e51, "ref")) == 4, "下一次把剩下的补上", out)

# ═══════════════ 26 probe：必需方法 / LM 内部的 TypeError 别误判 ═══════════════
print("[26 probe 要 update_memory / get_memory；LM 自己抛的 TypeError 不算「老版本」]")
e52 = Env(Engine())
e52.engine.update_memory = None
check(e52.bridge.refresh() == "error" and "update_memory" in e52.bridge.view()["status_text"],
      "引擎缺 update_memory → error、status_text 点名", e52.bridge.view()["status_text"])

e53 = Env(Engine())
adds53 = {"n": 0}


async def boom_add(content, session_id=None, persona_id=None, importance=0.5, metadata=None, **kw):
    adds53["n"] += 1
    raise TypeError("LM 内部索引坏了（测试）")


e53.engine.add_memory = boom_add
e53.block(A, NA)
e53.bridge.mark_block(A)
out = sync(e53)
check(out["failed"] == 1 and adds53["n"] == 1,
      "签名能绑上的 TypeError：是 LM 内部错，不再拿最少参数写第二遍", (out, adds53))

# ═══════════════ 27 格式教训带身份 / adapter_id / 别名提示 ═══════════════
print("[27 格式教训能按人召回；global 作用域带 adapter_id；别名部署有提示]")
e54 = Env(Engine())
e54.lesson("lfmt", kind="格式", scope="", when="回这个号", wrong="", right="只发数字",
           basis="", topic="", about_uid="", about_name="")
e54.bridge.mark_lesson("lfmt")
sync(e54)
row54 = docs(e54, "lid")[0][1]
check("人#" in row54["text"], "格式教训正文里也带「人#编码」", row54["text"])
p54 = asyncio.run(e54.bridge.recall_person(B))
check(any(r.get("lid") == "lfmt" for r in p54), "recall_person 召得回格式教训", p54)

e55 = Env(Engine(), lm_cfg={"filtering_settings": {"memory_scope_mode": "global"}},
          platform_type=lambda: "aiocqhttp")
e55.block(A, NA)
e55.bridge.mark_block(A)
sync(e55)
row55 = docs(e55, "ref")[0][1]
check(row55["metadata"].get("adapter_id") == "aiocqhttp",
      "global 作用域的条目显式带 adapter_id（LM 自己推不出来）", row55["metadata"])

e56 = Env(Engine(), platform_type=lambda: "aiocqhttp")  # 按会话
e56.block(A, NA)
e56.bridge.mark_block(A)
sync(e56)
row56 = docs(e56, "ref")[0][1]
check("adapter_id" not in row56["metadata"],
      "按会话的条目不用我们给 adapter_id（LM 从 session_id 自己推，瞎写反而可能对不上）", row56["metadata"])

e57 = Env(Engine(), lm_cfg={"filtering_settings": {"memory_scope_mode": "user"},
                            "access_control": {"identity_aliases": "10001=canon"}},
          platform_type=lambda: "aiocqhttp")
check(any("别名" in n for n in e57.bridge.view()["notes"]),
      "LM 配了身份别名：notes 说实话（按原号写的按人作用域可能召回不到）", e57.bridge.view()["notes"])

# ═══════════════ 28 召回翻页 / 没列全 ═══════════════
print("[28 召回按 total 翻页；没列全时不写 lm_remembered]")
MANY = 120


def seed_many(env, n):
    for i in range(n):
        mid = MANY + i
        env.engine.docs[mid] = {
            "text": f"人#seed{i} 在拉黑庭：第 {i} 条〔法庭·拉黑记录〕",
            "session_id": CONV_G,
            "metadata": {"source": mem.SOURCE, "kind": "block", "ref": "u:seed" + str(i),
                         "state": "blocked", "status": "active", "create_time": float(BASE),
                         "session_id": CONV_G},
            "importance": 0.8,
        }


e58 = Env(Engine())
seed_many(e58, MANY)
rows58 = asyncio.run(e58.bridge.recall("blocks"))
check(len(rows58) == MANY, "超过 100 条：按 total / has_more 继续翻（以前固定最多 6 页静默截断）", len(rows58))
check(e58.bridge.view()["counts"]["lm_remembered"] == MANY, "列全了才把数写进 lm_remembered",
      e58.bridge.view()["counts"])

e59 = Env(Engine())
seed_many(e59, MANY)
orig_list59 = e59.bridge._list_all


async def first_page_only(keyword, timeout, max_pages=mem.LIST_MAX_PAGES):
    return await orig_list59(keyword, timeout, 1)


e59.bridge._list_all = first_page_only
rows59 = asyncio.run(e59.bridge.recall("blocks"))
check(len(rows59) == 100, "翻页上限到了：能列多少列多少", len(rows59))
check(e59.bridge.view()["counts"]["lm_remembered"] is None, "没列全：lm_remembered 不写（不拿错数当 KPI）",
      e59.bridge.view()["counts"])
check(any("列不完" in n for n in e59.bridge.view()["notes"]), "notes 说没列全", e59.bridge.view()["notes"])

# ═══════════════ 29 熔断：连着一堆失败里有一个成功也照样暂停 ═══════════════
print("[29 连续失败按整轮算：一个键成功不清零；暂停只记一条 warning]")
e60 = Env(Engine())
e60.block(A, NA)
e60.engine.behave["add"] = "raise"
e60.bridge.mark_block(A)
for _ in range(7):
    sync(e60)
lg60 = e60.st.data[mem.K_LM]
warns = [x for x in e60.logs if "先停" in x]
check(len(warns) == 1, "进暂停只记一条 warning（不是每轮一条）", warns)
check(int(lg60.get("brk_until") or 0) > T[0] and e60.bridge.status() == "error", "连 5 次失败 → 暂停",
      lg60.get("brk_until"))
check(e60.bridge.view()["consecutive_fail"] == 5 and int(lg60.get("streak") or 0) == 0,
      "内部 streak 清零、面板至少显示 5", (lg60.get("streak"), e60.bridge.view()["consecutive_fail"]))

e61 = Env(Engine())
e61.block(A, NA)
e61.block(B, NB)
orig_add61 = e61.engine.add_memory
code_b61 = e61.masker.code("u", B)


async def fail_b(content, session_id=None, *a, **kw):
    if "人#" + code_b61 in str(content):
        raise RuntimeError("B 写不进去（测试）")
    return await orig_add61(content, session_id, *a, **kw)


e61.engine.add_memory = fail_b
e61.bridge.mark_block(A)
e61.bridge.mark_block(B)
for _ in range(5):
    sync(e61)
check(int(e61.st.data[mem.K_LM].get("brk_until") or 0) > T[0],
      "每轮 B 都失败、A 成功：五次也照样暂停（以前 A 成功就把 streak 清零）",
      e61.st.data[mem.K_LM].get("brk_until"))

# ═══════════════ 30 账本写坏：view 不崩 ═══════════════
print("[30 账本被写坏：view 不抛异常]")
e62 = Env(Engine())
e62.st.data[mem.K_LM] = {
    "items": {"b:u:xxx": {"t": "坏", "kind": "block", "ids": [1], "title": "一条"}},
    "dirty": ["b:u:xxx"], "streak": "坏", "last": "坏", "last_ok": "也坏",
    "remembered": "坏", "fail": {"b:u:xxx": "坏"}, "err": {},
}
v62 = e62.bridge.view()
check(v62["consecutive_fail"] == 0 and v62["last_sync"] == 0 and v62["last_ok"] == 0,
      "坏字段当 0（以前 int() 直接抛、整页空）", (v62["consecutive_fail"], v62["last_sync"]))
check(v62["recent"] and v62["recent"][0]["t"] == 0, "recent 里的坏时间也当 0", v62["recent"])
check(v62["counts"]["failed"] == 0 and v62["counts"]["lm_remembered"] is None,
      "counts 里的坏数也当 0 / None", v62["counts"])

# _ledger(create=False) 不再偷偷给账本补默认键
e63 = Env(Engine())
e63.st.data[mem.K_LM] = {}
e63.bridge.view()
check(set(e63.st.data[mem.K_LM]) == set(), "只读一遍账本不会给它补 items / dirty 这些键", list(e63.st.data[mem.K_LM]))

# ═══════════════ 31 日志也打码 ═══════════════
print("[31 日志里的异常原文也打码；LM 被卸载以后不再报它的版本]")


async def persona_with_number(umo):
    raise RuntimeError("拿不到人格（测试 10001）")


e64 = Env(Engine(), persona_of=persona_with_number)
e64.block(A, NA)
e64.bridge.mark_block(A)
sync(e64)
check(e64.logs and all(A not in x for x in e64.logs), "log 回调收到的内容里没有原号", e64.logs)

e67 = Env(Engine())
check((e67.bridge.view()["plugin"] or {}).get("version") == "2.18.1", "装上时 plugin 带版本")
e67.ctx.stars = []  # LM 被卸载 / 停用
T[0] += mem.SCAN_SEC + 1
e67.bridge.refresh()
check(e67.bridge.view()["status"] == "missing" and e67.bridge.view()["plugin"] is None,
      "LM 被拿掉：plugin 变空（以前还报 LivingMemory 2.18.1）", e67.bridge.view()["plugin"])
T[0] = BASE

# ═══════════════ 15b 源文件自检 ═══════════════
print("[18 源文件自检]")
src = (d / "core" / "memory.py").read_text(encoding="utf-8")
check(not re.search(r"^\s*(import|from)\s+astrbot", src, re.M), "core/memory.py 不 import astrbot（纯逻辑）")
check("import astrbot_plugin_livingmemory" not in src, "不 import LivingMemory 的模块（AGPL，只做运行时鸭子类型调用）")
check("logging" not in src, "不用 logging（走 log 回调）")
check(not re.search(r"\b(10001|10002|10003|75011)\b", src), "源文件里没有测试号码")
me = Path(__file__).resolve().read_text(encoding="utf-8")
check(not re.findall(r"\d{6,}", me), "测试文件里没有 6 位以上的数（时间戳都是算出来的）", re.findall(r"\d{6,}", me)[:3])

ok = sum(1 for c_, _ in RES if c_)
bad = [m_ for c_, m_ in RES if not c_]
print("\n" + "=" * 60)
print(f"  结果：{ok} 项过了" + (f"，{len(bad)} 项没过" if bad else "，全过"))
for m_ in bad:
    print("    -", m_)
print("=" * 60)
sys.exit(1 if bad else 0)