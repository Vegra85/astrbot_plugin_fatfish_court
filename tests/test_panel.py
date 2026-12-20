#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v0.4.0 批 9（面板：统一骨架 + 体检页 + 花费页 + 哪里不对 + 案子全貌 + 默认打码；court-03 按复核缩过 / court-12 ② / court-09 ④，
统一做法四、一.2、一.4）的单测（不用装 AstrBot、不连外网，几秒钟）：python tests/test_panel.py [插件目录 默认上一层]
测：① 接口：有 astrbot.api.web 才注册，六个：state / doctor / spend / cases / export（GET）、action（POST）
   ② state 默认打码：整份 JSON 里搜不到任何测试号码、名字、群号；名单的键是 ref、uid 写成 人#、群写成 群#、名字只留首字、原话截到 60 字；
      打了码的教训标 mask_edit（不能拿打码的字去改）；带着面板要的：AstrBot 版本、今天的卡片（至少「今天调模型 n / 上限」）、面板操作记录；
      v0.5.0 起不再带「哪里不对」那张表（页签没了，在 README「常见问题」）
   ③ state?full=1：跟原来一样的结构（原号作键、uid 原样），多一个 ref；记一行「面板打开了完整号码显示」（不带号码；5 分钟里只记一行，
      open=1 / fresh=1（共用面板外壳发的）再记）
   ④ doctor：三.2 的结构 + 十.1 的五级 summary、headline、peers、要处理 / 建议带 faq；60 秒缓存；refresh=1（老写法 force=1）重查（10 秒以内的照用）
   ⑤ spend：每个用途一行（次数 / 上限、token、估算花费、7 天 / 30 天、失败 / 连续失败先停、到上限以后做什么、上限去哪改）；
      面板外壳要的 brief / rows（四列）/ money（约 ¥x）/ notes
   ⑥ action 新接口（op）：白名单；参数用 ref；删教训 / 删某人数据 / 撤销 先回预览 + 60 秒确认码（预览什么都不改），带码再调才执行，
      码对不上 / 过期 / 用过 → 不执行；执行后记一条打码审计；撤销的预览写清会不会私聊告诉他（真的会就真的发了）；清掉只清冷却过
   ⑦ action 老接口：m=edit / clear / clear_cooled 照旧立即生效；m=del / forget / unblock 跟新接口一样先回预览 + 确认码、带码再调才执行
      （11-27 复查第 17 条，统一做法一.4）；回执回显管理员自己填的号；ref 也认
   ⑧ 案子全貌：quotes（每句 ≤60 字）、model、ms、每次再审的 result / why / verdict / friend / wipe；立案记录（tries）带没立成的原因
      （管理员 / 认 AI / 到上限 / 对不上是谁 / 每小时上限；后两种是这一批外壳新记的）
   ⑨ 页面（v0.5.0 起用共用的面板外壳 fishkit_panel.js，统一做法十.2）：index.html 只引同目录的 fishkit_panel.js、调 FishPanel.mount；
      不引外网资源、不用 localStorage / sessionStorage、不用 window.confirm（插件页 sandbox 没有 allow-modals）、内联脚本过语法检查
      （有 node 用 node --check，有 deno 用 deno 解析一遍，都没有就跳过）；页签只剩 总览 / 拉黑庭 / 纠错庭（没有体检、花费、哪里不对）；
      「最有用的那一块」= 现在不理的人（冷却中 + 永久不理，带「撤销」）；「这一阵」（先不立案 / 先别核对）；今天、跟默认不一样的设置是折叠块
v0.6.0 加的（十二.4、十二.5）：
   ②b state 多带的 kpi（19～20 个数）、trend（14 天）、health（系统健康，四个状态）、conf_panel（「快捷设置」清单：每个键都在
      CONF_PANEL 里、type 合法、hint ≤80 字、记忆联动两项在）；整份打码 state 搜不到测试号码 / 名字
   ⑤b set_conf 能改 memory.enabled / memory.lessons（白名单；memory.plugin_name 不在，要改去插件配置）
   ⑦b GET cases：不带参数第 1 页 20 条 + total 是全部的（25）；q 按原因 / 案号 / 人#编码搜得到、原号搜不到；
      stage / result 各筛一遍（认不得的当全部）；页码越界回空 rows；筛出来的整份过 leaks()；读不出来回一句人话
   ⑦c GET export：回的是整份排障包（桥的 download 原样取字节，不拆 {status:ok,data}），带 Content-Disposition；
      里面搜不到测试号码 / 名字、案号 / ref 没被打掉；能 json.loads
   ⑦d op unblock_many：第一次回确认预览（列了能撤的、写了跳过的）、预览什么都不改；带码执行后名单真变了、审计每人一条；
      码过期 / 用过 / 换了人 → 不执行；一个能撤的都没有 / 没选人 / 超过 50 个 → 报错；超过 20 人只列 20 行
号码都是编的 5 位数，名字都是编的（阿木、小橙子、老王、大刘、小雨、阿青、管理员甲）。"""

import asyncio
import importlib.machinery
import json
import re
import shutil
import subprocess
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
from core import block_judge as bj  # noqa: E402
from core import checkup as cu  # noqa: E402
from core.spend import AFTER  # noqa: E402

RES = []


def check(c, m, why=""):
    RES.append((bool(c), m))
    print(("  [过]   " if c else "  [没过] ") + m + ("" if c or not why else f"\n           {str(why)[:700]}"))


A, B, C, D, E, F, ADMIN, BOT = "10001", "10002", "10003", "10004", "10005", "10006", "10009", "20000"
NA, NB, NC, ND, NE, NF, NADM = "阿木", "小橙子", "老王", "大刘", "小雨", "阿青", "管理员甲"
G1, G2 = "75011", "75022"
GU1, GU2 = f"aiocqhttp:GroupMessage:{G1}", f"aiocqhttp:GroupMessage:{G2}"
NUMS = (A, B, C, D, E, F, ADMIN, G1, G2)
NAMES = (NA, NB, NC, ND, NE, NF, NADM)
DAY = 86400
LONG = re.compile(r"\d{5,}")


def leaks(obj):
    """JSON / 字里还剩哪些测试号码、名字（号码按整段数字认：时间戳里碰巧有这几位不算）"""
    s = obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False)
    out = [n for n in NUMS if re.search(r"(?<![\d.])" + n + r"(?!\d)", s)]
    return out + [n for n in NAMES if n in s]


# ═══════════════ 假的 astrbot.api.web（request.query / request.json / request.username）═══════════════
WEBQ = {"q": {}, "body": {}, "user": "astrbot"}


class _Q:
    def get(self, k, default=None):
        return WEBQ["q"].get(k, default)


class _Req:
    @property
    def query(self):
        return _Q()

    async def json(self, default=None):
        return WEBQ["body"]

    @property
    def username(self):
        return WEBQ["user"]


class _Resp:
    """假的 JSONResponse（astrbot.api.web.json_response 的返回值）：.body 是 JSON 字节、.headers 是响应头"""

    def __init__(self, data=None, *, status_code=200, headers=None):
        self.body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.status_code = status_code
        self.headers = dict(headers or {})
        self.media_type = "application/json"


def _json_response(data=None, *, status_code=200, headers=None):
    return _Resp(data, status_code=status_code, headers=headers)


web = types.ModuleType("astrbot.api.web")
web.request = _Req()
web.json_response = _json_response  # v0.6.0：GET export 用它把整份 JSON 当文件发出去（AstrBot 4.30 起有）
web.__spec__ = importlib.machinery.ModuleSpec("astrbot.api.web", None)  # find_spec 认得出（_register_web 才注册）
sys.modules["astrbot.api.web"] = web

try:
    MAIN = fa.load_main(d)
    err = ""
except Exception as e:  # noqa: BLE001
    MAIN, err = None, repr(e)
check(MAIN is not None, "main.py 在假的 astrbot 包上能导入", err)
STARS = []


class WCtx(fa.Ctx):
    """假 Context：记下注册的面板接口"""

    def __init__(self, admins=(ADMIN,)):
        super().__init__(admins=admins)
        self.apis = []

    def register_web_api(self, route, fn, methods, desc=""):
        self.apis.append((route, fn, list(methods), desc))


def mkstar(cfg=None, ctx=None):
    ctx = ctx or WCtx()
    s = MAIN.FatfishCourt(ctx, cfg if cfg is not None else {})
    STARS.append(s)
    return ctx, s


def ev(uid, text="", gid=G1, name="", comps=(), role="member"):
    return fa.Event(uid, name=name, gid=gid, admin=(uid == ADMIN), text=text, comps=comps, self_id=BOT, role=role)


def note(s, uid, name, text="你好呀机器人", conv=GU1, ago=60, tag=bj.TAG_OWN):
    s.msglog.note(uid, name, conv, text, tag, mid=f"{uid}-{conv[-2:]}-{ago}-{len(text)}", now=time.time() - ago)


async def settle(tasks, sec=5.0):
    end = time.time() + sec
    while time.time() < end:
        live = [t for t in list(tasks) if not t.done()]
        if not live:
            return True
        await asyncio.wait(live, timeout=max(0.05, end - time.time()))
    return False


async def drain(s, sec=5.0):
    await settle([t for t in list(s._tasks)], sec)


async def get(fn, **q):
    WEBQ["q"] = {k: str(v) for k, v in q.items()}
    try:
        return await fn()
    finally:
        WEBQ["q"] = {}


async def post(s, body):
    WEBQ["body"] = body
    return await s.web_action()


def logs_since(n0):
    return fa.LOG.lines[n0:]


def fill(s):
    """一份什么都有的数据：冷却中（审理中）/ 永久不理（判删除、再审、影子删好友）/ 冷却过 / 申诉 / 删除记录 / 立案记录 / 教训 / 核对 / 纠错状态"""
    st, now = s.store, time.time()
    for u, nm in ((A, NA), (B, NB), (C, NC), (D, ND), (E, NE)):
        note(s, u, nm, text=f"{nm} 冲机器人说话", ago=120)
        s._remember_name(u, nm)
    cid_a = st.open_case(A, NA, "阿木 骂人", GU1, now=now - 30, stage=bj.STAGE1)
    st.start_cool(A, NA, "阿木 骂人", GU1, now=now - 30, hours=1, case=cid_a)
    cid_b = st.open_case(B, NB, "小橙子一直骂，还报了 10001 的号", GU2, now=now - 2 * DAY, stage=bj.STAGE2)
    long_quote = ("你这个破机器人 小橙子 我的号是 10002 " + "骂" * 80)[:60]  # 存档里的原话 core 已经截到 60 字（block_flow 记 quotes 时截）
    st.close_case(
        cid_b, result="删除", verdict="删除", kind="辱骂找茬", reason="他一直骂老王和阿木（引用 1、2）", n_ok=3, days=2,
        result_why="", model="法官模型", ms=2345, friend="本来会删（只提醒，没真删）", wipe="本来会清（只提醒，没真清）",
        quotes=[{"n": 1, "t": now - 2 * DAY, "text": long_quote}, {"n": 2, "t": now - DAY, "text": "又来了 阿木 你也是"}],
        retrials=[
            {"t": now - DAY, "k": 1, "verdict": "删除", "kind": "辱骂找茬", "reason": "冷却中还在骂小橙子自己说的", "cites": [3],
             "n_ok": 1, "result": "删除", "why": "", "model": "法官模型", "ms": 1500, "friend": "本来会删（只提醒，没真删）",
             "wipe": "本来会清（只提醒，没真清）"},
            {"t": now - DAY + 60, "k": 2, "verdict": "", "kind": "", "reason": "", "cites": [], "n_ok": 0, "result": "不动",
             "why": "法官没判成（超时）：不动", "model": "", "ms": 0},
        ],
    )
    st.add_block(B, st.entry(B, NB, "一直骂（10002）", GU2, cites=[{"t": now - DAY, "text": "小橙子 说的 10002"}], now=now - DAY, case=cid_b))
    st.mark_cooled(B, int(now - 3 * DAY), cid_b, now=now - 4 * DAY)
    st.mark_cooled(C, int(now - 5 * DAY), now=now - 6 * DAY)
    st.judged_add(B, "删除", now)
    st.add_appeal(B, cid_b, "我错了，我是小橙子，号 10002", "私聊「/申诉」", now=now - 600, name=NB, state="永久不理（阿木 也在）")
    st.note_delete(B, NB, "骂人", now=now - DAY, case=cid_b, friend="本来会删（只提醒，没真删）", wipe="本来会清（只提醒，没真清）",
                   ms=[{"t": now - DAY, "text": "小橙子 说 10001"}])
    st.note_try(D, ND, "冒犯", "认 AI 认出是机器人：不立案", now - 50, "机器人")
    s.flow.file(ADMIN, NADM, "管理员也骂人", GU1)  # 真的那条路：是管理员 → 不立案（tries 记一笔）
    lid1 = s.lessons.add_fact({"uid": A, "name": NA, "conv": GU1, "prompt": "二战哪年结束的", "her": "二战是 1944 年结束的", "id": "1-1"},
                              {"wrong": "二战是 1944 年结束的", "right": "1945 年", "basis": "史书", "topic": "二战"})
    lid2 = s.lessons.add_format(GU1, B, NB, {"kind": "digits", "desc": "只发数字"}, "pass")
    lid3 = s.lessons.add_fact({"uid": C, "name": NC, "conv": GU1, "prompt": "客服电话多少", "her": "是 12312", "id": "1-2"},
                              {"wrong": "是 12312", "right": "拨 12345 转人工", "basis": "官网", "topic": "客服"})
    s.court.log.append({"id": "1-3", "t": now - 100, "conv": GU1, "uid": C, "name": NC, "admin": False, "kind": "纠正", "inst": "一审",
                        "her": "你好 小橙子", "his": "不对，是 10002 说的", "evidence": 1, "crowd": 1,
                        "check": {"real": True, "verdict": "错了", "right": "老王说的", "basis": "聊天记录", "why": "x"},
                        "web": {"q": "大刘 10004", "used": True, "n": 1, "judge": "用了", "top": ["大刘 的主页 10005"], "ms": 300}})
    s.verify._fail(GU1, D, ND, "机器人说的", "格式不对：要只发数字 10004", "格式", False, now)
    s.verify.events.append({"t": now, "conv": GU2, "uid": E, "name": NE, "kind": "没过", "text": "小雨 发了 10005"})
    return {"a": cid_a, "b": cid_b, "lid1": lid1, "lid2": lid2, "lid3": lid3}


# ═══════════════ 假的 LivingMemory（记忆联动那几个 op 用）═══════════════
class FakeEngine:
    """假的 LM 记忆引擎（照 tests/test_memory.py 缩一个小的：只做这边用到的几个 async 方法）"""

    def __init__(self):
        self.docs = {}
        self.seq = 1

    async def add_memory(self, content, session_id=None, persona_id=None, importance=0.5, metadata=None, **kw):
        mid = self.seq
        self.seq += 1
        meta = dict(metadata or {})
        meta.setdefault("create_time", time.time())
        meta.setdefault("status", "active")
        self.docs[mid] = {"text": str(content), "session_id": session_id, "persona_id": persona_id, "metadata": meta}
        return mid

    async def update_memory(self, memory_id, updates):
        d = self.docs.get(int(memory_id))
        if d is None:
            return False
        if isinstance((updates or {}).get("metadata"), dict):
            d["metadata"].update(updates["metadata"])
        return True

    async def delete_memory(self, memory_id):
        return self.docs.pop(int(memory_id), None) is not None

    async def get_memory(self, memory_id):
        d = self.docs.get(int(memory_id))
        return None if d is None else {"id": int(memory_id), "text": d["text"], "metadata": dict(d["metadata"])}

    async def search_memories(self, query, k=5, session_id=None, persona_id=None, **kw):
        out = []
        for mid, d in self.docs.items():
            if str(query) in d["text"]:
                out.append({"id": mid, "content": d["text"], "metadata": dict(d["metadata"]), "final_score": 0.9})
        return out[: int(k or 5)]

    async def get_statistics(self):
        return {"total_memories": len(self.docs)}

    async def list_memories_page(self, *, session_id=None, persona_id=None, keyword="", status="all", page=1, page_size=20, **kw):
        rows = []
        for mid, d in self.docs.items():
            m = d["metadata"]
            if status and status != "all" and str(m.get("status") or "active") != status:
                continue
            if keyword and str(keyword) not in d["text"]:
                continue
            rows.append({"id": mid, "text": d["text"], "metadata": json.dumps(m, ensure_ascii=False)})
        p, size = max(1, int(page)), max(1, int(page_size))
        return {"items": rows[(p - 1) * size:p * size], "total": len(rows), "page": p, "page_size": size,
                "has_more": p * size < len(rows)}


def lm_md(engine, version="2.18.1"):
    """假的 StarMetadata（LM 的：metadata.yaml 的 name / display_name，没有 @register）+ 假的 star_cls / initializer"""
    ini = types.SimpleNamespace(memory_engine=engine, is_initialized=True, is_failed=False)
    cls = types.SimpleNamespace(initializer=ini, memory_engine=None, config_manager=None)
    return types.SimpleNamespace(name="astrbot_plugin_livingmemory", display_name="LivingMemory",
                                 root_dir_name="astrbot_plugin_livingmemory", module_path="data.plugins.astrbot_plugin_livingmemory",
                                 version=version, activated=True, star_cls=cls,
                                 plugin_id="lxfight/astrbot_plugin_livingmemory")


def bytes_of(s):
    """block.json / lessons.json 的字节（这些 op 一个字节都不许改本地存档）"""
    out = []
    for nm in ("block.json", "lessons.json"):
        p = s.data_dir / nm
        out.append(p.read_bytes() if p.is_file() else b"")
    return tuple(out)


async def main_tests():
    # ── ① 接口 ──
    print("\n[① 面板接口：四个（state / doctor / spend：GET；action：POST）]")
    ctx, s = mkstar()
    routes = {r: (m, fn) for r, fn, m, _ in ctx.apis}
    pre = f"/{MAIN.PLUGIN_NAME}/"
    check(set(routes) == {pre + x for x in ("state", "doctor", "spend", "memory", "cases", "export", "action")}
          and routes[pre + "action"][0] == ["POST"]
          and all(routes[pre + x][0] == ["GET"] for x in ("state", "doctor", "spend", "memory", "cases", "export")) and s._panel,
          "有 astrbot.api.web：注册 state / doctor / spend / memory / cases / export（GET）、action（POST），路由都是 /插件名/xxx", list(routes))
    ids = fill(s)

    # ── ② 默认打码 ──
    print("\n[② state 默认打码：搜不到测试号码、名字、群号]")
    n0 = len(fa.LOG.lines)
    r = await get(s.web_state)
    dd = r.get("data") or {}
    check(r.get("status") == "ok" and dd.get("masked") is True, "state 默认：status ok、masked=true", r.get("status"))
    check(not leaks(dd), "整份 JSON 里搜不到测试用的号码、名字、群号", leaks(dd))
    b = dd.get("block") or {}
    keys = list(b.get("blocked") or {}) + list(b.get("cooling") or {}) + list(b.get("cooled") or {}) + list(b.get("judged") or {})
    check(keys and all(re.fullmatch(r"u:[a-z]{12}", k) for k in keys), "名单（永久不理 / 冷却中 / 冷却过 / 被判过几次）的键都是 ref（u: + 12 个字母）", keys)
    ents = [e for k in ("blocked", "cooling", "cooled") for e in (b.get(k) or {}).values()]
    check(all(re.fullmatch(r"人#[a-z2-7]{4}", e.get("uid") or "") for e in ents) and all(e.get("ref") for e in ents),
          "每一项的 uid 写成 人#编码、带 ref", [e.get("uid") for e in ents])
    eb = next(iter((b.get("blocked") or {}).values()), {})
    check(eb.get("name") == "小*" and str(eb.get("where", "")).startswith("群#") and "#" in eb.get("why", ""),
          "名字只留首字（小*）、群写成 群#编码、原因里的长数字换成 #", eb)
    cb = next((c for c in b.get("cases") or [] if c.get("id") == ids["b"]), {})
    qs = cb.get("quotes") or []
    check(qs and all(len(q.get("text") or "") <= 61 for q in qs) and "小*" in qs[0]["text"] and "#" in qs[0]["text"],
          "被引用的原话每句 ≤60 字（截了加…）、里面的人名换成首字、号码换成 #", [q.get("text") for q in qs])
    lv = {x["id"]: x for x in (dd.get("lessons") or {}).get("lessons") or []}
    check(lv[ids["lid1"]].get("src") == "阿*指出、核对过" and not lv[ids["lid1"]].get("mask_edit")
          and lv[ids["lid2"]].get("mask_edit") and "小*" in lv[ids["lid2"]].get("when", "")
          and lv[ids["lid3"]].get("mask_edit") and "#" in lv[ids["lid3"]].get("right", ""),
          "教训：谁指出的打码；内容里有打了码的字（名字 / 长数字）的标 mask_edit（页面上要先打开完整号码再改）",
          {k: (v.get("src"), v.get("when"), v.get("right"), v.get("mask_edit")) for k, v in lv.items()})
    lc = (dd.get("cases") or [{}])[0]
    check(lc.get("uid", "").startswith("人#") and lc.get("name") == "老*" and "#" in lc.get("his", "") and lc.get("where", "").startswith("群#")
          and (lc.get("check") or {}).get("right") == "老*说的" and "#" in (lc.get("web") or {}).get("q", ""),
          "最近的核对：人 / 群 / 他说的 / 核对结果 / 上网查的搜索词都打码", lc)
    lvv = (dd.get("live") or [{}])[0]
    check("conv" not in lvv and re.fullmatch(r"c:[a-z]{12}", lvv.get("cref") or "") and lvv.get("ref") and lvv.get("uid", "").startswith("人#"),
          "纠错状态：不给对话原文（只给 cref）、人打码", lvv)
    check(all(not re.search(r"(?<![\d.])\d{5,}(?![\d.])", str(v)) for x in (dd.get("events") or []) for v in x.values() if isinstance(v, str)),
          "格式事件里的长数字换掉", dd.get("events"))
    cards = dd.get("cards") or {}
    check(isinstance((cards.get("llm") or {}).get("calls"), int) and int((cards.get("llm") or {}).get("limit") or 0) > 0
          and (cards.get("cases") or {}).get("limit") == 10 and cards.get("blocked") == 1 and cards.get("cooling") == 1,
          "今天的卡片：今天调模型 n / 上限、今天开庭 n / 上限、永久不理 / 冷却中几个", cards)
    check(isinstance(dd.get("tz_off"), int) and dd.get("tz") == MAIN.clock.label(), "钟点按 AstrBot 的时区写：带时区名和偏移（秒）",
          (dd.get("tz"), dd.get("tz_off")))
    check(dd.get("version") == MAIN.VERSION and "astrbot" in dd and isinstance(dd.get("now"), float) and "troubles" not in dd
          and isinstance(dd.get("audit"), list) and dd.get("conf_where") == MAIN.CONF_WHERE and dd.get("full_sec") == 300
          and dd.get("all") is True and isinstance(dd.get("cards"), dict),
          "面板要的：版本、AstrBot 版本、总开关（all：外壳顶栏「已停用」看它）、服务器时间、面板操作记录、去哪改配置、完整号码几秒自动关；"
          "不再带「哪里不对」那张表", {k: dd.get(k) for k in ("version", "astrbot", "conf_where", "full_sec", "all")})
    check(not [x for x in logs_since(n0) if "完整号码" in x], "默认的 state 不记「打开了完整号码」")

    # ── ②b v0.6.0：kpi / trend / health / conf_panel ──
    print("\n[②b state 多带的 kpi（20 个数）/ trend（14 天）/ health（系统健康）/ conf_panel（快捷设置清单）]")
    KPI19 = ("cooling", "blocked", "cooled", "cases_total", "cases_open", "cases_today", "deletes_today",
             "passed_total", "lessons_live", "lessons_faded", "lessons_today", "fix_cases_today", "fix_wrong_today",
             "lm_local", "lm_mirrored", "lm_pending", "lm_failed", "llm_calls_today", "llm_limit_today")
    kp = dd.get("kpi") or {}
    check(isinstance(kp, dict) and len(kp) in (20, 21) and set(KPI19) <= set(kp)
          and all(isinstance(kp[k], int) and not isinstance(kp[k], bool) for k in KPI19)
          and "lm_remembered" in kp and kp.get("lm_remembered") is None
          and kp.get("cooling") == 1 and kp.get("blocked") == 1 and kp.get("cooled") == 2
          and kp.get("cases_total") == len((dd.get("block") or {}).get("cases") or [])
          and kp.get("cases_open") == 1 and kp.get("cases_today") == 1
          and kp.get("lm_mirrored") == 0 and kp.get("lm_pending") == 0,
          "kpi：19～20 个数都是 int，另加一个新的 lm_remembered（没连上 LivingMemory → None）；"
          "冷却中 / 永久不理 / 冷却过 / 案子 / 教训 / 记忆联动 / 今天调模型的数都对", (sorted(set(KPI19) - set(kp)), kp))
    tr = dd.get("trend") or {}
    tday = time.strftime("%m-%d", time.gmtime(time.time() + int(dd.get("tz_off") or 0))
                         if dd.get("tz_off") is not None else time.localtime())
    trok = (isinstance(tr.get("rows"), list) and tr.get("days") == 14 and len(tr["rows"]) == 14
            and tr["rows"][-1].get("d") == tday
            and all(set(r) == {"d", "filed", "cool", "del", "pass", "undo", "fix", "wrong", "lesson"}
                    and all(isinstance(r.get(k), int) for k in ("filed", "cool", "del", "pass", "undo", "fix", "wrong", "lesson"))
                    for r in tr["rows"])
            and isinstance(tr.get("note"), str) and tr["note"] and sum(r["filed"] for r in tr["rows"]) >= 2)
    check(trok, "trend：rows 14 行、每行 8 个数、今天那行在（按 tz_off 切天）、note 一句实话", (tr.get("days"), tr.get("rows")[-1:]))
    hl = dd.get("health") or []
    check(isinstance(hl, list) and hl and all(set(("id", "name", "status", "detail")) <= set(x) for x in hl)
          and all(x.get("status") in ("healthy", "warn", "unhealthy", "off") for x in hl)
          and {"block_store", "memory", "panel"} <= {x.get("id") for x in hl},
          "health：每项都有 id / 名字 / 状态 / 明细，status 只在 healthy / warn / unhealthy / off 里",
          [(x.get("id"), x.get("status")) for x in hl])
    cp = dd.get("conf_panel") or []
    memrow = next((x for x in cp if x.get("key") == "memory.enabled"), {})
    jrow = next((x for x in cp if x.get("key") == "block.judge_provider_id"), {})
    drow = next((x for x in cp if x.get("key") == "block.judge_daily_max"), {})
    check(isinstance(cp, list) and {x.get("key") for x in cp} == set(MAIN.CONF_PANEL)
          and all(x.get("type") in ("bool", "int", "float", "string", "select", "provider")
                  and x.get("group") in ("模型", "开关", "每天上限", "记忆联动")
                  and x.get("label") and isinstance(x.get("value"), (bool, int, float, str)) and x.get("where")
                  and isinstance(x.get("hint"), str) and len(x["hint"]) <= 81 for x in cp)
          and memrow.get("type") == "bool" and memrow.get("value") is True and memrow.get("group") == "记忆联动"
          and jrow.get("type") == "provider" and drow.get("type") == "int"
          and drow.get("min") == -1 and drow.get("max") == 9999,
          "conf_panel：CONF_PANEL 里每个键一行（label / group / type / 现在的值 / hint ≤80 字 / 去哪改）；"
          "记忆联动两项在（bool、自己一组「记忆联动」）；选模型的给 provider、每天上限给 int + min -1 / max（v0.6.0：-1 = 不限，面板输入框要填得进）",
          cp[:2])

    # ── ②c v0.6.0：state.memory / GET memory ──
    print("\n[②c 记忆联动：state.memory 的结构、整份打码；GET memory 跟 state 里的一致]")
    mm = dd.get("memory") or {}
    ck_ = mm.get("counts") or {}
    check(isinstance(mm, dict) and {"cfg", "status", "counts", "scope", "notes", "recent", "peers"} <= set(mm)
          and mm.get("status") in ("off", "missing", "ready", "error")
          and isinstance(mm.get("status_text"), str)
          and mm.get("plugin") is None
          and set(("local_blocks", "mirrored_blocks", "local_lessons", "mirrored_lessons", "pending", "failed", "lm_remembered")) <= set(ck_)
          and isinstance(mm.get("recent"), list) and isinstance(mm.get("notes"), list)
          and isinstance(mm.get("peers"), list) and mm["peers"] and mm["peers"][0].get("id") == "livingmemory"
          and isinstance(mm.get("cfg"), dict) and mm["cfg"].get("enabled") is True and mm["cfg"].get("where"),
          "state.memory：cfg / status / status_text / plugin / counts / scope / notes / recent / peers 都在；"
          "这台机器没装 LivingMemory → status=missing、plugin=None、peers 里有 LivingMemory 自己那张卡",
          {k: mm.get(k) for k in ("status", "plugin", "counts")})
    check(mm.get("status") == "missing" and mm["cfg"]["enabled"] is True and mm.get("last_error") == ""
          and mm.get("last_sync") == 0 and mm.get("paused_until") is None and ck_.get("pending") == 0 and ck_.get("failed") == 0
          and ck_.get("lm_remembered") is None,
          "没装 LM：没待同步、没失败、lm_remembered 是 None（面板显示「—」）", mm.get("counts"))
    check(not leaks(mm), "state.memory 整份搜不到测试号码、名字、群号", leaks(mm))
    rmem = await get(s.web_memory)
    check(rmem.get("status") == "ok" and rmem.get("data") == mm, "GET memory 回的就是 state 里那一份（跟 state.memory 一致）",
          rmem.get("data"))
    check(not leaks(rmem.get("data") or {}), "GET memory 也打码（没有号码、名字）", leaks(rmem.get("data") or {}))

    # ── ③ full=1 ──
    print("\n[③ state?full=1：原来那份原号结构；记一行不带号码的日志]")
    n0 = len(fa.LOG.lines)
    r = await get(s.web_state, full=1)
    fd = r.get("data") or {}
    fb = fd.get("block") or {}
    snap = s.snapshot()
    check(fd.get("masked") is False and set(snap) <= set(fd) and set(snap["block"]) <= set(fb),
          "full=1：snapshot() 的每个键都在（结构跟原来一样，只多了骨架的几项）", set(snap) - set(fd))
    check({"kpi", "trend", "health", "conf_panel"} <= set(fd) and not leaks(fd.get("conf_panel")),
          "full=1 也带 v0.6.0 那四块（kpi / trend / health / conf_panel）")
    check(B in (fb.get("blocked") or {}) and A in (fb.get("cooling") or {}) and C in (fb.get("cooled") or {})
          and fb["blocked"][B]["name"] == NB and fb["blocked"][B]["why"] == snap["block"]["blocked"][B]["why"],
          "full=1：原号作键、名字原样（e2e 的 case_of / block() 照旧按原号读）", list(fb.get("blocked") or {}))
    cfull = next((c for c in fb.get("cases") or [] if c.get("id") == ids["b"]), {})
    check(cfull.get("uid") == B and cfull.get("ref") == s.masker.key("u", B) and fb["blocked"][B]["ref"] == s.masker.key("u", B),
          "full=1：uid 原样，另带 ref（页面按钮只传 ref）", (cfull.get("uid"), cfull.get("ref")))
    ln = [x for x in logs_since(n0) if "面板打开了完整号码显示" in x]
    check(len(ln) == 1 and not leaks(ln[0]) and not LONG.search(ln[0]), "打开完整号码那一下记一行日志（不带号码）", ln)
    n1 = len(fa.LOG.lines)
    await get(s.web_state, full=1)
    await get(s.web_state, full=1)
    check(not [x for x in logs_since(n1) if "完整号码" in x], "轮询（5 分钟里又要原号）不重复记", logs_since(n1))
    await get(s.web_state, full=1, open=1)
    check(len([x for x in logs_since(n1) if "面板打开了完整号码显示" in x]) == 1, "页面刚打开开关（open=1）：再记一行")
    n1b = len(fa.LOG.lines)
    await get(s.web_state, full=1, fresh=1)
    check(len([x for x in logs_since(n1b) if "面板打开了完整号码显示" in x]) == 1, "共用面板外壳打开开关那一下发的是 fresh=1：一样再记一行")
    s._full_at -= MAIN.FULL_SEC + 1
    n2 = len(fa.LOG.lines)
    await get(s.web_state, full=1)
    check(len([x for x in logs_since(n2) if "面板打开了完整号码显示" in x]) == 1, "5 分钟没人要过原号以后再要：再记一行")
    aud = s.st.data.get(MAIN.AUDIT_KEY) or []
    check(aud and aud[-1].get("where") == "面板" and "完整号码" in aud[-1].get("what", "") and aud[-1].get("who") == "WebUI 账号 a*",
          "面板操作记录里也有一条（谁：WebUI 账号只留首字）", aud[-1:])

    # ── ④ doctor ──
    print("\n[④ doctor：三.2 的结构 + headline / peers / faq，缓存 60 秒，refresh 重查]")
    r1 = await get(s.web_doctor)
    rep = r1.get("data") or {}
    base_keys = {"id", "group", "status", "title", "now", "why", "fix", "where", "ref", "scope"}
    check(r1.get("status") == "ok" and set(rep) >= {"plugin", "name", "version", "astrbot", "at", "summary", "items", "panel", "headline", "peers"}
          and rep["plugin"] == MAIN.PLUGIN_NAME and set(rep["summary"]) == {"error", "warn", "info", "ok", "skip"}
          and all(base_keys <= set(x) <= base_keys | {"short", "faq", "refs", "first", "go"} for x in rep["items"])
          and all(x.get("go") for x in rep["items"] if x.get("ref"))
          and isinstance(rep["headline"], str) and rep["headline"] and "faq" not in rep and "yields" not in rep and "troubles" not in rep
          and isinstance(rep["peers"].get("known"), list) and isinstance(rep["peers"].get("installed"), list),
          "doctor（十.2）：三.2 的结构 + 五级 summary + headline（一句话状态）+ peers（认得 / 装了的同类插件）；不带整张常见问题表；"
          "十一.2：每一条有 ref 的都带「去改」（go）", sorted(rep))
    fq = [x for x in rep["items"] if x.get("faq")]
    check(all(x["status"] in ("error", "warn") and set(x["faq"]) == {"q", "a"} and x["faq"]["q"] in [e["symptom"] for e in cu.TROUBLES]
              for x in fq), "要处理 / 建议的项带 faq（q 是 README「常见问题」里那一条的症状）", fq[:2])
    check(not leaks(rep), "体检里没有测试号码、名字", leaks(rep))
    memitem = next((x for x in rep["items"] if x.get("id") == "memory.link"), {})
    check(memitem.get("status") == "info" and "LivingMemory" in (memitem.get("title") or "")
          and "法庭照常工作" in (memitem.get("now") or "") and memitem.get("ref") == "astrbot:plugins",
          "体检 facts 里接上了记忆联动（memory.link）：没装 LivingMemory → 提示「没装 LivingMemory」+「法庭照常工作」，"
          "去装指到插件市场（不是要处理 / 建议，全新安装不会变黄）", memitem)
    cached = s._ck_cache[1]
    check("go" not in json.dumps(cached["items"], ensure_ascii=False) or not [x for x in cached["items"] if "go" in x],
          "缓存着的那份体检结果里没有 go（go 里有现在的值：每次出去前现算，十一.2）")
    r2 = await get(s.web_doctor)
    check(s._ck_cache[1] is cached and r2["data"]["at"] == rep["at"], "60 秒里再要：同一份（缓存）")
    r3 = await get(s.web_doctor, refresh=1)
    check(s._ck_cache[1] is cached and r3["data"]["at"] == rep["at"], "refresh=1（「重新检查」）但 10 秒以内刚查过：照用")
    s._ck_cache = (time.time() - 30, cached)
    r4 = await get(s.web_doctor)
    check(s._ck_cache[1] is cached and r4["data"]["at"] == rep["at"], "查过 30 秒：不带 refresh 照用")
    r5 = await get(s.web_doctor, refresh=1)
    check(s._ck_cache[1] is not cached and r5["data"]["at"] >= rep["at"], "查过 30 秒：refresh=1 重查")
    s._ck_cache = (time.time() - 30, r5["data"])
    r6 = await get(s.web_doctor, force=1)
    check(r6["data"] is not r5["data"], "老写法 force=1 也认")

    # ── ⑤ spend ──
    print("\n[⑤ spend：每个用途一行]")
    tk, _, _ = s.spend.take("法官", daily_max=60)
    s.spend.ok(tk, model="法官模型", usage={"prompt_tokens": 1200, "completion_tokens": 300})
    tk2, _, _ = s.spend.take("核对", daily_max=200)
    s.spend.fail(tk2, why="超时")
    tk3, _, _ = s.spend.take("试判", daily_max=60)
    s.spend.ok(tk3, model="法官模型")  # 拿不到 token 数
    r = await get(s.web_spend)
    sp = r.get("data") or {}
    rows = {x["use"]: x for x in sp.get("uses") or []}
    check(r.get("status") == "ok" and list(rows) == ["法官", "核对", "重写", "上网查", "试判", "试审"],
          "每个用途一行：法官、核对、重写、上网查、试判、试审", list(rows))
    need = {"use", "model", "model_text", "chat_model", "limit", "today", "d7", "d30", "usd", "breaker_until", "fails_in_row", "after", "where", "on", "tokens", "note"}
    check(all(need <= set(x) for x in rows.values()) and all(x["after"] == AFTER[u] for u, x in rows.items())
          and all(set(x["usd"]) == {"today", "d7", "d30"} for x in rows.values()),
          "每一行：模型、次数 / 上限、今天 / 7 天 / 30 天、估算花费、失败 / 熔断、到上限以后做什么", [sorted(need - set(x)) for x in rows.values()])
    j = rows["法官"]
    check(j["today"]["calls"] == 1 and j["today"]["in"] == 1200 and j["today"]["out"] == 300 and j["limit"] == 60
          and j["d7"]["calls"] == 1 and j["d30"]["calls"] == 1 and (j["usd"]["today"] or 0) > 0 and j["model"] == "法官模型",
          "法官：今天 1 次 / 上限 60、token、7 天 / 30 天、估算花费", j)
    check(rows["核对"]["today"]["fail"] == 1 and rows["核对"]["today"]["calls"] == 0 and rows["核对"]["fails_in_row"] == 1,
          "核对：失败不扣次数、记连着失败几次", rows["核对"]["today"])
    check(rows["试判"]["today"]["nou"] == 1 and "拿不到 token" in rows["试判"]["note"] and rows["上网查"]["tokens"] is False,
          "拿不到 token 数的只记次数（写明）；上网查按次收费、没有 token", (rows["试判"]["note"], rows["上网查"]["note"]))
    check(all(x["where"].startswith("插件卡片上的齿轮 →「") and "先打开这一组的「显示高级项」" in x["where"] for x in rows.values()),
          "每一行写上限去哪改（fishkit 的写法：插件卡片上的齿轮 →「组」→「中文名」（先打开这一组的「显示高级项」））", [x["where"] for x in rows.values()])
    check(sp.get("line", "").startswith("今天额外花了约 ¥") and "不含正常回话" in sp["line"] and "price_miss" in sp.get("price_where", "")
          and "不在配置页显示" in sp["price_where"],
          "今天额外花了约 ¥x（只算本插件自己调的模型）；价格三项不在配置页显示了（照样生效）", (sp.get("line"), sp.get("price_where")))
    br, rws = sp.get("brief") or {}, sp.get("rows") or []
    jr = next((x for x in rws if x["use"] == "法官"), {})
    llm = ((await get(s.web_state))["data"].get("cards") or {}).get("llm") or {}
    check(set(br) == {"calls", "cap", "money", "off"} and br["calls"] == 2 == llm.get("calls") and br["cap"] == llm.get("limit") and br["cap"] >= 60
          and br["off"] is False and br["money"].startswith("¥") and sp.get("money") == "约 " + br["money"],
          "brief（状态块第二行最后那一项）：今天额外调模型几次 / 上限（法官 1 次 + 用过的试判 1 次，跟「今天」的卡片同一个数）、约 ¥x；"
          "法官默认开着 → 不是「默认不额外调模型」", (br, llm, sp.get("money")))
    check(len(rws) == 6 and all(set(x) == {"use", "model", "today_text", "paused", "tokens_text", "d7_text", "after_cap"} for x in rws)
          and jr.get("today_text") == "1 / 60" and jr.get("tokens_text") == "1.5千" and jr.get("d7_text") == "1 次"
          and jr.get("after_cap") == "到上限以后：" + AFTER["法官"] and jr.get("paused") == ""
          and next(x for x in rws if x["use"].startswith("上网查"))["tokens_text"] == "—（按次收费）"
          and next(x for x in rws if x["use"].startswith("试判"))["tokens_text"] == "—（只记次数）",
          "rows（花了多少的四列）：用途、今天 次数 / 上限、今天 token、近 7 天次数，每行写到上限以后；上网查按次收费、拿不到 token 的写只记次数", rws[:2])
    check(len(sp.get("notes") or []) == 3 and "连着失败 5 次先停 10 分钟" in sp["notes"][0] and not sp.get("note")
          and "熔断" not in json.dumps({k: sp[k] for k in ("rows", "notes", "brief", "line")}, ensure_ascii=False),
          "notes（表下面的小字）：失败不扣、连续失败先停；表上面那句交给外壳；面板上不出现「熔断」", sp.get("notes"))
    check(not leaks(sp), "花费页里没有测试号码、名字", leaks(sp))
    _, s_off = mkstar({"court": {"price_miss": 0, "price_hit": 0, "price_out": 0}})
    spo = (await get(s_off.web_spend))["data"]
    check(spo["line"].startswith("没填价格") and spo["brief"]["money"] == "" and spo["money"] == "", "价格都填 0：只显示 token（不写钱）")
    _, s_no = mkstar({"block": {"enabled": False}, "fixup": {"enabled": False}})
    check((await get(s_no.web_spend))["data"]["brief"] == {"calls": 0, "cap": 0, "money": "", "off": True},
          "两个庭都关着：brief.off（状态块写「默认不额外调模型」）")

    # ── ⑤b v0.6.0：面板改记忆联动的两项（set_conf 的白名单）──
    print("\n[⑤b set_conf：memory.enabled / memory.lessons 在白名单里（改了马上生效、记审计）]")
    _, s9 = mkstar()
    r = await post(s9, {"op": "set_conf", "key": "memory.enabled", "value": False})
    cp9 = next((x for x in (r.get("data") or {}).get("conf_panel") or [] if x.get("key") == "memory.enabled"), {})
    check(r.get("status") == "ok" and s9._mcfg("enabled") is False and s9.mc.get("enabled") is False
          and cp9.get("value") is False,
          "set_conf memory.enabled=false：配置真改了、_mcfg 现读是 False、回执里的 conf_panel 跟着变", r.get("message"))
    r = await post(s9, {"op": "set_conf", "key": "memory.lessons", "value": False})
    check(r.get("status") == "ok" and s9._mcfg("lessons") is False, "set_conf memory.lessons=false：也认", r.get("message"))
    r = await post(s9, {"op": "set_conf", "key": "memory.plugin_name", "value": "x"})
    check(r.get("status") == "error" and "不能在面板里改" in r.get("message", ""),
          "memory.plugin_name 不在白名单（改插件名去插件配置里改）", r.get("message"))
    aud9 = s9.st.data.get(MAIN.AUDIT_KEY) or []
    check(len(aud9) >= 2 and "改了配置" in aud9[-1].get("what", "") and not leaks(aud9), "改配置记一条审计（打码）", aud9[-2:])

    # ── ⑤c v0.6.0：每天上限填 -1 = 不限（面板这一路）──
    print("\n[⑤c 每天上限 -1 = 不限：面板的 set_conf 存得进、回显「不限」；state / 花费页里上限是 None（不是 0、也不是 -1）]")
    _, s10 = mkstar()
    K10 = "block.judge_daily_max"
    r = await post(s10, {"op": "set_conf", "key": K10, "value": -1})
    row10 = next((x for x in (r.get("data") or {}).get("conf_panel") or [] if x.get("key") == K10), {})
    check(r.get("status") == "ok" and s10._bf("judge_daily_max", 60) == -1 and row10.get("value") == -1
          and "不限" in str(row10.get("text") or "") and "不限" in str((r.get("data") or {}).get("msg") or ""),
          "set_conf 把「法官每天最多调几次」改成 -1：配置里存的是 -1，回执的 conf_panel 那行 value = -1、text 写「不限」，回执的话也写「不限」",
          ((r.get("data") or {}).get("msg"), row10))
    d10 = (await get(s10.web_state))["data"]
    c10 = (d10.get("cards") or {}).get("llm") or {}
    jpart = next((x for x in (c10.get("parts") or []) if x.get("use") == "法官"), {})
    check(c10.get("limit") is None and jpart.get("limit") is None and (d10.get("kpi") or {}).get("llm_limit_today") is None
          and '"limit": null' in json.dumps(c10, ensure_ascii=False),
          "state 里：今天调模型的合计上限、法官那一行的上限、kpi.llm_limit_today 都是 null（前端按 null 画「不限」；不是 0、不是 -1）", (c10, (d10.get("kpi") or {}).get("llm_limit_today")))
    sp10 = (await get(s10.web_spend))["data"]
    jrow10 = next((x for x in (sp10.get("rows") or []) if x.get("use") == "法官"), {})
    check((sp10.get("brief") or {}).get("cap") is None and "不限" in str(jrow10.get("today_text") or "")
          and "-1" not in json.dumps(sp10.get("rows") or [], ensure_ascii=False),
          "花费页：brief.cap 是 null（不再把不限算成 0）、法官那一行写着「0 / 不限」、行里不出现 -1 这种数", (sp10.get("brief"), jrow10))
    check("block.court_daily" not in MAIN.CONF_PANEL and "block.court_daily" not in MAIN.UNLIM_KEYS and "block.delete_daily" not in MAIN.UNLIM_KEYS
          and MAIN.CLAMP["block"][0] if False else MAIN.CLAMP["block"]["court_daily"][0] == 0,
          "「每天开庭」「每天判删除」是保护性的上限：不在面板快捷设置里、也不在「-1 = 不限」的六项里（下限还是 0）")
    r = await post(s10, {"op": "set_conf", "key": K10, "value": -5})
    r5 = await post(s10, {"op": "set_conf", "key": K10, "value": -5})
    check(r5.get("status") == "ok" and s10._bf("judge_daily_max", 60) == -1 and "-5" not in str((r5.get("data") or {}).get("msg") or ""),
          "填 -5：按 -1 算（夹到下限，回执写「不限」而不是「→ -5」）", (r5.get("status"), (r5.get("data") or {}).get("msg")))
    r6 = await post(s10, {"op": "set_conf", "key": K10, "value": 10 ** 5})
    check(r6.get("status") == "error" and "9999" in str(r6.get("message") or "") and s10._bf("judge_daily_max", 60) == -1,
          "填 10000：超上限，报错、配置没动", (r6.get("status"), r6.get("message")))
    r = await post(s10, {"op": "set_conf", "key": K10, "value": 0})
    d10 = (await get(s10.web_state))["data"]
    row0 = next((x for x in (d10.get("conf_panel") or []) if x.get("key") == K10), {})
    check(r.get("status") == "ok" and ((d10.get("cards") or {}).get("llm") or {}).get("limit") is not None
          and row0.get("value") == 0 and "不限" not in str(row0.get("text") or ""),
          "填 0：还是「不调」—— 上限是数字（合计里别的用途照算）、那一行不写「不限」", (row0, (d10.get("cards") or {}).get("llm")))
    r = await post(s10, {"op": "set_conf", "key": K10, "value": 60})
    d10 = (await get(s10.web_state))["data"]
    c10 = (d10.get("cards") or {}).get("llm") or {}
    check(r.get("status") == "ok" and isinstance(c10.get("limit"), int) and c10["limit"] > 0 and isinstance((d10.get("kpi") or {}).get("llm_limit_today"), int),
          "改回 60：上限又是数字了（kpi.llm_limit_today 也是 int）", (c10, (d10.get("kpi") or {}).get("llm_limit_today")))

    # ── ⑥ action 新接口 ──
    print("\n[⑥ action 新接口（op）：白名单、ref、先预览 + 60 秒确认码、带码才执行、审计打码]")
    r = await post(s, {"op": "drop_all"})
    check(r.get("status") == "error" and "不认识" in r.get("message", ""), "不在白名单里的 op → 报错", r)
    # 删教训
    before = s.lessons.get(ids["lid1"]) is not None
    r = await post(s, {"op": "del", "id": ids["lid1"]})
    cf = (r.get("data") or {}).get("confirm") or {}
    check(before and r.get("status") == "ok" and re.fullmatch(r"[a-z]{8}", cf.get("code") or "") and cf.get("sec") == 60
          and cf.get("title") and cf.get("lines") and s.lessons.get(ids["lid1"]) is not None and not leaks(cf),
          "删教训：第一次只回预览 + 60 秒确认码（8 个字母），教训还在；预览里没有号码、名字", cf)
    r = await post(s, {"op": "del", "id": ids["lid1"], "code": "zzzzzzzz"})
    check(r.get("status") == "error" and s.lessons.get(ids["lid1"]) is not None, "确认码不对 → 不删", r)
    r = await post(s, {"op": "del", "id": ids["lid1"]})
    code = r["data"]["confirm"]["code"]
    s._confirms[code]["t"] -= 61
    r = await post(s, {"op": "del", "id": ids["lid1"], "code": code})
    check(r.get("status") == "error" and "过期" in r.get("message", "") and s.lessons.get(ids["lid1"]) is not None, "60 秒过了 → 不删（过期）", r)
    r = await post(s, {"op": "del", "id": ids["lid1"]})
    code = r["data"]["confirm"]["code"]
    r = await post(s, {"op": "del", "id": ids["lid3"], "code": code})
    check(r.get("status") == "error" and "对不上" in r.get("message", "") and s.lessons.get(ids["lid3"]) is not None,
          "确认码是给别的那条开的 → 不删（对不上）", r)
    r = await post(s, {"op": "del", "id": ids["lid1"]})
    code = r["data"]["confirm"]["code"]
    n0 = len(fa.LOG.lines)
    r = await post(s, {"op": "del", "id": ids["lid1"], "code": code})
    check(r.get("status") == "ok" and s.lessons.get(ids["lid1"]) is None and "删了教训" in r["data"].get("msg", "")
          and r["data"].get("masked") is True and not leaks({k: v for k, v in r["data"].items() if k != "msg"}),
          "带对的确认码 → 删了；回执带最新的 state（默认打码）", r.get("message"))
    r = await post(s, {"op": "del", "id": ids["lid1"], "code": code})
    check(r.get("status") == "error", "同一个确认码再用 → 不认（只能用一次）", r)
    ln = [x for x in logs_since(n0) if "面板操作" in x]
    check(len(ln) == 1 and "[纠错]" in ln[0] and "删了教训" in ln[0] and not leaks(ln[0]) and "出错" not in ln[0],
          "执行后记一条审计日志（打码；不带「出错」）", ln)
    # 删某人数据（ref）
    ref_e = s.masker.ref("u", E)
    r = await post(s, {"op": "forget", "ref": ref_e})
    cf = (r.get("data") or {}).get("confirm") or {}
    check(cf.get("code") and any("纠错庭：教训" in x for x in cf.get("lines", [])) and any("拉黑庭：记着的他的话" in x for x in cf.get("lines", []))
          and s.msglog.names_of(E) and not leaks(cf),
          "删某人数据（按钮传 ref）：先预览两个庭各会动几条，什么都没删；预览打码", cf)
    r = await post(s, {"op": "forget", "ref": ref_e, "code": cf["code"]})
    msg = (r.get("data") or {}).get("msg", "")
    check(r.get("status") == "ok" and not s.msglog.names_of(E) and "删了" in msg and "小*" in msg and E not in msg and not leaks(msg),
          "带码再调 → 删了；回执里按钮指的人打码（不回显原号）", msg)
    aud = (s.st.data.get(MAIN.AUDIT_KEY) or [])[-1]
    check(aud.get("what", "").startswith("删了 人#") and aud.get("where") == "面板" and not leaks(aud), "审计：删了 人#编码 的数据（打码）", aud)
    # 删某人数据（手填的号）
    r = await post(s, {"op": "forget", "uid": D})
    cf = r["data"]["confirm"]
    check(D in cf.get("title", "") and s.msglog.names_of(D), "手填 QQ 号：预览里回显他自己填的号", cf.get("title"))
    r = await post(s, {"op": "forget", "uid": C, "code": cf["code"]})
    check(r.get("status") == "error" and "对不上" in r.get("message", "") and s.msglog.names_of(C), "确认码换了人用 → 不删", r)
    r = await post(s, {"op": "forget", "uid": D})
    r = await post(s, {"op": "forget", "uid": D, "code": r["data"]["confirm"]["code"]})
    check(r.get("status") == "ok" and f"删了 {D} 的数据" in r["data"].get("msg", "") and not s.msglog.names_of(D),
          "手填 QQ 号的回执：回显管理员自己填的号", r["data"].get("msg"))
    code_c = s.masker.uid(C).split("#", 1)[1]
    r = await post(s, {"op": "forget", "uid": f"人#{code_c}"})
    check(r.get("status") == "ok" and f"人#{code_c}" in r["data"]["confirm"]["title"], "手填 人#编码 也认", r)
    r = await post(s, {"op": "forget", "uid": "阿木"})
    check(r.get("status") == "error", "填的不是号码也不是编码 → 报错", r)
    # 撤销（永久不理、通知过他 → 预览写「会私聊告诉他」，执行以后真的发了）
    s.store.mark_told(f"case:{ids['b']}:删除")
    ref_b = s.masker.ref("u", B)
    n_sent = len(ctx.sent)
    r = await post(s, {"op": "unblock", "ref": ref_b})
    cf = r["data"]["confirm"]
    check(s.store.is_blocked_forever(B) and any("会私聊告诉他" in x for x in cf["lines"]) and any("重新加" in x for x in cf["lines"])
          and "永久不理" in cf["title"] and not leaks(cf) and len(ctx.sent) == n_sent,
          "撤销：先预览（会私聊告诉他、删掉的好友要他重新加），还是永久不理、什么都没发", cf)
    r = await post(s, {"op": "unblock", "ref": ref_b, "code": cf["code"]})
    await drain(s)
    told = [x for x in ctx.sent[n_sent:] if x[0].endswith(":FriendMessage:" + B)]
    check(r.get("status") == "ok" and not s.store.is_blocked_forever(B) and "撤销了" in r["data"]["msg"] and told,
          "带码再调 → 撤销了，预览说会告诉他、真的私聊告诉了他", (r["data"].get("msg"), told))
    check(not leaks(r["data"]["msg"]) and (s.st.data.get(MAIN.AUDIT_KEY) or [])[-1]["what"].startswith("撤销了 人#"),
          "撤销的回执、审计都打码", r["data"]["msg"])
    r = await post(s, {"op": "unblock", "ref": s.masker.ref("u", C)})
    cf = r["data"]["confirm"]
    check(any("不会私聊告诉他" in x for x in cf["lines"]) and any("清掉" in x for x in cf["lines"]) and "冷却过" in cf["title"],
          "只剩冷却过的人：预览写「不会私聊告诉他」、提示只想重来用「清掉」", cf["lines"])
    r = await post(s, {"op": "unblock", "ref": s.masker.ref("u", F)})
    check(r.get("status") == "error" and "不在冷却" in r.get("message", ""), "不在任何名单上 → 报错（不开确认码）", r)
    r = await post(s, {"op": "unblock", "ref": "u:abcdefghijkl"})
    check(r.get("status") == "error" and "认不出" in r.get("message", ""), "认不出的 ref → 报错", r)
    # 清掉（只清冷却过，不用确认码）
    st = s.store
    st.add_block(A, st.entry(A, NA, "又骂", GU1, now=time.time()))
    st.mark_cooled(A, int(time.time() - DAY), now=time.time() - 2 * DAY)
    n_sent = len(ctx.sent)
    r = await post(s, {"op": "clear_cooled", "ref": s.masker.ref("u", A)})
    check(r.get("status") == "error" and "永久不理" in r.get("message", "") and st.is_blocked_forever(A) and A in st.d["cooled"],
          "清掉：他也在永久不理 → 不清、说原因（要解除用撤销）", r)
    r = await post(s, {"op": "clear_cooled", "ref": s.masker.ref("u", C)})
    await drain(s)
    check(r.get("status") == "ok" and C not in st.d["cooled"] and len(ctx.sent) == n_sent and st.pardoned_at(C) == 0,
          "清掉只冷却过的人 → 清了、没通知他、不记撤销", r.get("message") or r["data"].get("msg"))
    # 改教训、解除纠错状态（立即生效）
    r = await post(s, {"op": "edit", "id": ids["lid2"], "fields": {"basis": "面板改的", "uid": "x"}})
    check(r.get("status") == "ok" and s.lessons.get(ids["lid2"])["basis"] == "面板改的", "改教训：立即生效（只认能改的字段）", r.get("message"))
    s.verify._fail(GU1, A, NA, "机器人说的", "格式不对", "格式", False, time.time())
    lv0 = [x for x in s.verify.live() if x.get("uid") == A]
    r = await post(s, {"op": "clear", "ref": s.masker.ref("u", A), "cref": s.masker.ref("c", GU1)})
    check(lv0 and r.get("status") == "ok" and not [x for x in s.verify.live() if x.get("uid") == A],
          "解除纠错状态：按 ref + cref 找回对话和人", r.get("message"))
    r = await post(s, {"op": "clear", "ref": s.masker.ref("u", A), "cref": "c:abcdefghijkl"})
    check(r.get("status") == "error", "cref 认不出 → 报错", r)
    # 插件重载过（masker 忘了 ref）也认得出
    s.masker._refs.clear()
    check(s._ref_uid(s.masker.key("u", A)) == A, "masker 记着的 ref 清空了（重载）：拿认识的人一个个比，照样认得出")

    # ── ⑦ 老接口 ──
    # 11-27 复查（统一做法一.4）：老接口的删教训 / 删数据 / 撤销跟新接口一样先预览、带 60 秒确认码再调才执行（以前不确认就删）；
    # 改 / 清掉冷却过 / 放开纠错状态照旧立即生效
    print("\n[⑦ action 老接口（m）：改 / 清掉 / 放开照旧立即生效；删教训 / 删数据 / 撤销先预览、带确认码才执行]")
    _, s2 = mkstar()
    ids2 = fill(s2)
    r = await post(s2, {"m": "edit", "id": ids2["lid1"], "fields": {"basis": "面板里改的依据", "bad": "x"}})
    check(r.get("status") == "ok" and any(x["basis"] == "面板里改的依据" for x in r["data"]["lessons"]["lessons"]), "m=edit：立即改了", r.get("message"))
    r = await post(s2, {"m": "del", "id": ids2["lid1"]})
    cf = (r.get("data") or {}).get("confirm") or {}
    check(r.get("status") == "ok" and cf.get("code") and cf.get("op") == "del" and s2.lessons.get(ids2["lid1"]) is not None,
          "m=del 不带确认码：只回预览 + 确认码，什么都没删", r)
    r = await post(s2, {"m": "del", "id": ids2["lid1"], "code": cf.get("code")})
    check(r.get("status") == "ok" and not any(x["id"] == ids2["lid1"] for x in r["data"]["lessons"]["lessons"]), "m=del 带确认码再调：删了")
    r = await post(s2, {"m": "forget", "uid": E})
    cf = (r.get("data") or {}).get("confirm") or {}
    check(cf.get("code") and s2.msglog.names_of(E) and E in cf.get("title", ""), "m=forget 不带确认码：只预览（预览回显他填的号），什么都没删", cf)
    r = await post(s2, {"m": "forget", "uid": E, "code": cf.get("code")})
    check(r.get("status") == "ok" and f"删了 {E} 的数据" in r["data"].get("msg", "") and not s2.msglog.names_of(E),
          "m=forget 带确认码：删了；回执回显管理员自己填的号", r["data"].get("msg"))
    rest = {k: v for k, v in r["data"].items() if k != "msg"}
    check(not leaks(rest), "老接口的回执带的 state 默认也打码（只有回执那句回显他填的号）",
          [(n, re.findall(r".{0,60}" + n + r".{0,20}", json.dumps(rest, ensure_ascii=False))[:2]) for n in leaks(rest)])
    r = await post(s2, {"m": "forget", "uid": ""})
    check(r.get("status") == "error", "m=forget 没填号 → 报错", r)
    r = await post(s2, {"m": "unblock", "uid": B})
    cf = (r.get("data") or {}).get("confirm") or {}
    check(cf.get("code") and s2.store.is_blocked_forever(B), "m=unblock 不带确认码：只预览，他还在永久不理", cf)
    r = await post(s2, {"m": "unblock", "uid": B, "code": cf.get("code")})
    await drain(s2)
    check(r.get("status") == "ok" and f"撤销了 {B} 的永久不理" in r["data"].get("msg", "") and not s2.store.is_blocked_forever(B),
          "m=unblock 带确认码：撤销了", r["data"].get("msg"))
    r = await post(s2, {"m": "unblock", "uid": C, "code": "abcdefgh"})
    check(r.get("status") == "error" and C in s2.store.d["cooled"], "m=unblock 带了对不上的确认码 → 不执行", r)
    r = await post(s2, {"m": "clear_cooled", "ref": s2.masker.ref("u", C)})
    check(r.get("status") == "ok" and C not in s2.store.d["cooled"] and C not in r["data"]["msg"] and "清掉了" in r["data"]["msg"],
          "m=clear_cooled 带 ref（新页面「清掉」发的就是这个）：清了、回执打码", r["data"].get("msg"))
    r = await post(s2, {"m": "clear", "conv": GU1, "uid": D})
    check(r.get("status") == "ok" and r["data"]["msg"] == "放开了" and not s2.verify.live(), "m=clear：立即放开")
    r = await post(s2, {"m": "edit", "id": "nope", "fields": {"basis": "x"}, "full": 1})
    check(r.get("status") == "error", "改不存在的 → 报错")
    r = await post(s2, {"m": "clear_cooled", "uid": A, "full": 1})
    check(r.get("status") == "error" and A in r.get("message", ""), "m=clear_cooled：不在冷却过 → 报错（回显他填的号）", r)
    r = await post(s2, {"m": "del", "id": ids2["lid2"], "full": 1})
    r = await post(s2, {"m": "del", "id": ids2["lid2"], "full": 1, "code": ((r.get("data") or {}).get("confirm") or {}).get("code")})
    check(r.get("status") == "ok" and r["data"].get("masked") is False and A in (r["data"]["block"].get("cooling") or {}),
          "带 full=1 的写操作：回执里是原号结构", list((r["data"].get("block") or {}).get("cooling") or {}))
    r = await post(s2, {"m": "zap"})
    check(r.get("status") == "error" and "不认识" in r.get("message", ""), "不认识的 m → 报错")
    r = await post(s2, {"m": "forget", "uid": D})
    code_d = ((r.get("data") or {}).get("confirm") or {}).get("code")
    keep = s2._forget
    s2._forget = lambda *a, **k: 1 / 0
    try:
        r = await post(s2, {"m": "forget", "uid": D, "code": code_d})
    finally:
        s2._forget = keep
    check(r.get("status") == "error" and "没做成" in r.get("message", ""), "写操作里出了异常：回一句人话（不把异常抛给 AstrBot）", r)
    aud2 = s2.st.data.get(MAIN.AUDIT_KEY) or []
    check(len(aud2) >= 5 and not leaks(aud2), "老接口做的也进面板操作记录（打码）", aud2[-2:])

    # ── ⑦b v0.6.0：GET cases（案件队列）──
    print("\n[⑦b GET cases：服务端搜索 / 阶段 / 结果 / 翻页；打码跟 state 一样]")
    _, s6 = mkstar()
    ids6 = fill(s6)
    now6 = time.time()
    for i in range(23):
        s6.store.open_case(D, ND, f"骂人 第{i}次", GU1, now=now6 - 60 * (i + 1))
    t0 = await get(s6.web_cases)
    d0 = t0.get("data") or {}
    check(t0.get("status") == "ok" and d0.get("size") == 20 and d0.get("page") == 1 and d0.get("total") == 25
          and d0.get("pages") == 2 and len(d0.get("rows") or []) == 20,
          "不带参数：第 1 页 20 条、total 25（全的：store.view() 只给最近 30 条）、pages 2",
          {k: d0.get(k) for k in ("total", "page", "pages", "size")})
    rows0 = d0.get("rows") or []
    check(rows0 and all(re.fullmatch(r"u:[a-z]{12}", r.get("ref") or "") and (r.get("uid") or "").startswith("人#")
                        and (r.get("where") or "").startswith("群#") and isinstance(r.get("n_ev"), int) for r in rows0),
          "每条跟 state 里 block.cases 同构：ref、人#编码、群#编码、证据条数", rows0[:1])
    check(not leaks(d0), "整份（20 条）里搜不到测试号码、名字、群号", leaks(d0))
    d1 = (await get(s6.web_cases, page=2)).get("data") or {}
    check(len(d1.get("rows") or []) == 5 and d1.get("page") == 2, "第 2 页：剩下 5 条", len(d1.get("rows") or []))
    d9 = (await get(s6.web_cases, page=9)).get("data") or {}
    check(d9.get("rows") == [] and d9.get("total") == 25, "页码越界（9 页）：rows 空、total 照旧", d9.get("rows"))
    dc = s6.masker.uid(D)
    q1 = (await get(s6.web_cases, q="一直骂")).get("data") or {}
    q2 = (await get(s6.web_cases, q=ids6["b"])).get("data") or {}
    q3 = (await get(s6.web_cases, q=dc)).get("data") or {}
    q4 = (await get(s6.web_cases, q=D)).get("data") or {}
    check(q1.get("total") == 1 and q2.get("total") == 1 and q3.get("total") >= 1 and q4.get("total") == 0,
          "q：按原因 / 案号 / 人#编码搜得到；原号（QQ）搜不到", (q1.get("total"), q2.get("total"), q3.get("total"), q4.get("total")))
    df = (await get(s6.web_cases, full=1, q=D)).get("data") or {}
    rf = df.get("rows") or []
    check(df.get("total") >= 1 and rf and all(r.get("uid") == D and re.fullmatch(r"u:[a-z]{12}", r.get("ref") or "") for r in rf),
          "full=1（页面开着「显示完整号码」）：给原号 + ref（跟 state?full=1 一个规矩），按原号也搜得到", rf[:1])
    st1 = (await get(s6.web_cases, stage="审理中")).get("data") or {}
    st2 = (await get(s6.web_cases, stage="一审")).get("data") or {}
    st3 = (await get(s6.web_cases, stage="二审")).get("data") or {}
    st4 = (await get(s6.web_cases, stage="已结案")).get("data") or {}
    st5 = (await get(s6.web_cases, stage="再审")).get("data") or {}
    st6 = (await get(s6.web_cases, stage="乱写的")).get("data") or {}
    check(st1.get("total") == 24 and st2.get("total") == 24 and st3.get("total") == 1 and st4.get("total") == 1
          and st5.get("total") == 0 and st6.get("total") == 25,
          "stage：审理中 24（那个判删除的已结案）、一审 24、二审 1、已结案 1、再审 0、认不得的当全部",
          (st1.get("total"), st2.get("total"), st3.get("total"), st4.get("total"), st5.get("total"), st6.get("total")))
    rs1 = (await get(s6.web_cases, result="删除")).get("data") or {}
    rs2 = (await get(s6.web_cases, result="放过")).get("data") or {}
    rs3 = (await get(s6.web_cases, result="乱写的")).get("data") or {}
    check(rs1.get("total") == 1 and rs2.get("total") == 0 and rs3.get("total") == 25,
          "result：删除 1、放过 0、认不得的当全部", (rs1.get("total"), rs2.get("total"), rs3.get("total")))
    cmb = (await get(s6.web_cases, stage="已结案", result="删除")).get("data") or {}
    check(cmb.get("total") == 1 and not leaks(cmb), "阶段 + 结果一起筛；筛出来的也打码", cmb.get("rows"))
    keep_snap = s6.snapshot
    s6.snapshot = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x"))
    try:
        rbad = await get(s6.web_cases)
    finally:
        s6.snapshot = keep_snap
    check(rbad.get("status") == "error" and "读不出案子" in rbad.get("message", ""),
          "读案子出错：回一句人话（不把异常抛给 AstrBot）", rbad)

    # ── ⑦c v0.6.0：GET export（桥的 download 原样取字节）──
    print("\n[⑦c GET export：整份打了码的 JSON 直接当文件发（不是 {status:ok,data} 那一层）]")
    r = await get(s6.web_export)
    if isinstance(r, dict):
        pack, ctype = r, ""
    else:  # json_response 那条路（真 AstrBot / 这里假的 json_response）
        pack, ctype = json.loads(bytes(r.body).decode("utf-8")), (getattr(r, "headers", {}) or {}).get("Content-Disposition", "")
    check(isinstance(pack, dict) and pack.get("name") == MAIN.DISPLAY and pack.get("version") == MAIN.VERSION
          and isinstance(pack.get("exported_at"), int) and isinstance(pack.get("state"), dict)
          and isinstance(pack.get("doctor"), dict) and isinstance(pack.get("spend"), dict)
          and isinstance(pack.get("memory"), dict) and pack["memory"].get("status") in ("off", "missing", "ready", "error")
          and "打了码" in (pack.get("note") or ""),
          "回的是整份排障包（name / exported_at / version / state / doctor / spend / memory / note）；memory 这块接上了（不再给 None）",
          sorted(pack))
    check(pack["memory"].get("counts") == (pack["state"].get("memory") or {}).get("counts"),
          "排障包里的 memory 跟 state.memory 是同一份（数一样）", (pack["memory"].get("counts"), (pack["state"].get("memory") or {}).get("counts")))
    check(ctype.startswith("attachment") and "fatfish_court_export.json" in ctype,
          "Content-Disposition 给文件名（桥没传 filename 时才看它；面板自己传的是中文名）", ctype)
    txt = json.dumps(pack, ensure_ascii=False)
    check(not leaks(pack) and json.loads(txt) == pack, "整份里搜不到测试号码、名字、群号；能原样 json.loads 回来", leaks(pack)[:3])
    check(pack["state"].get("masked") is True, "包里是打码那份 state")
    cids = [c.get("id") for c in (pack["state"].get("block") or {}).get("cases") or []]
    cref = [c.get("ref") for c in (pack["state"].get("block") or {}).get("cases") or []]
    check(cids and all(cids) and cref and all(re.fullmatch(r"u:[a-z]{12}", x or "") for x in cref),
          "案号和 ref 没被兜底打码打掉（面板拿它找案子、按钮只传 ref）", (cids[:2], cref[:2]))

    # ── ⑦d v0.6.0：op unblock_many（案件队列的批量撤销）──
    print("\n[⑦d op unblock_many：第一次只预览 + 确认码、什么都不改；带码才执行、每人一条审计]")
    ctx7, s7 = mkstar()
    ids7 = fill(s7)
    now7 = time.time()
    cid7 = s7.store.open_case(D, ND, "骂人", GU1, now=now7 - 100)
    s7.store.close_case(cid7, result="冷却", verdict="冷却", why="骂人", cool_until=int(now7 + 3600), ev=[])
    s7.store.start_cool(D, ND, "骂人", GU1, now=now7 - 100, hours=1, case=cid7)
    s7.store.mark_told(f"case:{cid7}:冷却")
    ra = {u: s7.masker.ref("u", u) for u in (A, B, C, D, F)}
    refs = [ra[k] for k in (A, B, C, D, F)] + ["u:abcdefghijkl"]
    before7 = (s7.store.is_blocked_forever(B), C in s7.store.d["cooled"], D in s7.store.d["cool"], s7.store.pardoned_at(D))
    r = await post(s7, {"op": "unblock_many", "refs": refs})
    cf = (r.get("data") or {}).get("confirm") or {}
    check(r.get("status") == "ok" and cf.get("op") == "unblock_many" and re.fullmatch(r"[a-z]{8}", cf.get("code") or "")
          and cf.get("sec") == 60 and cf.get("ok") == "确认撤销" and "3 个人" in (cf.get("title") or "")
          and len([x for x in cf.get("lines") or [] if "：" in x]) == 3
          and any("跳过" in x for x in cf.get("lines") or []) and not leaks(cf),
          "第一次：预览列了能撤的 3 个人（永久不理 / 冷却过 / 冷却中）、写了跳过 3 个（占位中 / 不在名单 / 认不出）；"
          "给 60 秒确认码；预览打码", cf)
    check(any("会私聊告诉他" in x for x in cf.get("lines") or []), "有人告诉过他（冷却中的那个）：预览写「会私聊告诉他撤销了」",
          cf.get("lines"))
    check(before7 == (s7.store.is_blocked_forever(B), C in s7.store.d["cooled"], D in s7.store.d["cool"],
                      s7.store.pardoned_at(D)),
          "预览什么都不改（还在永久不理 / 冷却过 / 冷却中）")
    code7 = cf.get("code")
    n_sent = len(ctx7.sent)
    r = await post(s7, {"op": "unblock_many", "refs": refs, "code": code7})
    await drain(s7)
    msg7 = (r.get("data") or {}).get("msg", "")
    check(r.get("status") == "ok" and msg7 == "撤销了 3 个人的处理（冷却中 1 · 永久不理 1 · 冷却过 1）"
          and not s7.store.is_blocked_forever(B) and C not in s7.store.d["cooled"] and D not in s7.store.d["cool"]
          and A in s7.store.d["cool"],
          "带码：真撤了 3 个；预览说「跳过」的那个（只是审理中的占位）没动", msg7)
    check((r.get("data") or {}).get("masked") is True and isinstance((r.get("data") or {}).get("kpi"), dict)
          and not leaks({k: v for k, v in (r.get("data") or {}).items() if k != "msg"}),
          "回执带最新的 state（默认打码，kpi 在）")
    told = [x for x in ctx7.sent[n_sent:] if x[0].endswith(":FriendMessage:" + D)]
    check(told, "预览说会私聊告诉他：真的发了（冷却中的那个人）", ctx7.sent[n_sent:])
    aud7 = [x for x in (s7.st.data.get(MAIN.AUDIT_KEY) or [])[-3:] if x.get("what", "").startswith("撤销了 人#")]
    check(len(aud7) == 3 and not leaks(aud7), "审计：每人一条（撤销了 人#xxxx 的冷却 / 永久不理 / 冷却过）", aud7)
    r = await post(s7, {"op": "unblock_many", "refs": refs, "code": code7})
    check(r.get("status") == "error" and "用过了" in r.get("message", ""), "同一个确认码再用 → 不认（只能用一次）", r.get("message"))
    s7.store.add_block(F, s7.store.entry(F, NF, "又骂", GU1, now=now7))
    r = await post(s7, {"op": "unblock_many", "refs": [ra[F]]})
    code_f = ((r.get("data") or {}).get("confirm") or {}).get("code")
    s7._confirms[code_f]["t"] -= 61
    r = await post(s7, {"op": "unblock_many", "refs": [ra[F]], "code": code_f})
    check(r.get("status") == "error" and "过期" in r.get("message", "") and s7.store.is_blocked_forever(F),
          "确认码过期 → 不执行", r.get("message"))
    s7.store.add_block(B, s7.store.entry(B, NB, "又骂", GU2, now=now7))
    s7.store.mark_cooled(C, int(now7 - 10), now=now7)
    r = await post(s7, {"op": "unblock_many", "refs": [ra[B]]})
    code_b = ((r.get("data") or {}).get("confirm") or {}).get("code")
    r = await post(s7, {"op": "unblock_many", "refs": [ra[B], ra[C]], "code": code_b})
    check(r.get("status") == "error" and "对不上" in r.get("message", "") and s7.store.is_blocked_forever(B),
          "确认码是给一个人开的、带两个人来 → 不执行（换了人）", r.get("message"))
    r = await post(s7, {"op": "unblock_many", "refs": [ra[A], "u:abcdefghijkl"]})
    check(r.get("status") == "error" and "没有在冷却中" in r.get("message", ""),
          "一个能撤的都没有（只有占位中的和认不出的）→ 报错（不开确认码）", r.get("message"))
    r = await post(s7, {"op": "unblock_many", "refs": []})
    check(r.get("status") == "error" and "没选人" in r.get("message", ""), "没选人 → 报错", r.get("message"))
    r = await post(s7, {"op": "unblock_many", "refs": [f"r{i}" for i in range(51)]})
    check(r.get("status") == "error" and "最多" in r.get("message", ""), "一次超过 50 个 → 报错", r.get("message"))
    _, s8 = mkstar()
    now8 = time.time()
    many = [str(30000 + i) for i in range(22)]
    for u in many:
        s8.store.start_cool(u, "甲", "骂人", GU1, now=now8, hours=1)
    mrefs = [s8.masker.ref("u", u) for u in many]
    r = await post(s8, {"op": "unblock_many", "refs": mrefs})
    cf8 = ((r.get("data") or {}).get("confirm") or {})
    check(len([x for x in cf8.get("lines") or [] if "：" in x]) == 20
          and any("还有 2 人" in x for x in cf8.get("lines") or []),
          "超过 20 个人：只列 20 行，多的写「…还有 n 人」", cf8.get("lines")[-3:])

    # ── ⑦e v0.6.0：记忆联动的手动 op（没装 LM）──
    print("\n[⑦e lm_sync / lm_search / lm_recall：没装 LivingMemory → 回 error、本地数据一个字节都不动]")
    _, s11 = mkstar()
    fill(s11)
    b0 = bytes_of(s11)
    for body, why in (({"op": "lm_sync"}, "手动同步"), ({"op": "lm_search", "q": "永久不理"}, "按意思找"),
                      ({"op": "lm_recall", "kind": "blocks"}, "召回名单"), ({"op": "lm_recall", "kind": "lessons"}, "召回教训"),
                      ({"op": "lm_recall", "ref": s11.masker.ref("u", B)}, "召回某个人")):
        r = await post(s11, body)
        check(r.get("status") == "error" and str(r.get("message") or "").startswith("没连上 LivingMemory"),
              f"没装 LM：{why}（{body['op']}）回 error + 一句人话，不抛异常", r)
    check(bytes_of(s11) == b0, "这几下 block.json / lessons.json 一个字节都没变")
    check("lm_sync" in MAIN.MEM_OPS and "lm_search" in MAIN.MEM_OPS and "lm_recall" in MAIN.MEM_OPS,
          "三个 op 在白名单 MEM_OPS 里（不混进 WEB_OPS / 老接口 m）", MAIN.MEM_OPS)

    # ── ⑦f v0.6.0：装了 LivingMemory（假的）──
    print("\n[⑦f 装了 LivingMemory：lm_sync 真镜像 / lm_search 搜得到 / lm_recall 召回；结果全打码]")
    eng = FakeEngine()
    md = lm_md(eng)
    _, s12 = mkstar()
    ids12 = fill(s12)
    s12.context.get_registered_star = lambda name, _m=md: _m
    s12.context.get_all_stars = lambda: [md]
    check(s12.memory.refresh() == "ready" and s12.memory.view()["status"] == "ready",
          "认得出 LivingMemory（装上并开着、引擎好了）→ ready", s12.memory.view().get("status_text"))
    b1 = bytes_of(s12)
    r = await post(s12, {"op": "lm_sync"})
    d12 = r.get("data") or {}
    mv12 = d12.get("memory") or {}
    check(r.get("status") == "ok" and str(d12.get("msg") or "").startswith("同步好了：新增 ")
          and "更新 " in d12.get("msg", "") and "删除 " in d12.get("msg", "")
          and (mv12.get("counts") or {}).get("mirrored_blocks", 0) >= 1
          and (mv12.get("counts") or {}).get("mirrored_lessons", 0) >= 1
          and (mv12.get("counts") or {}).get("pending") == 0
          and d12.get("masked") is True and not leaks(d12),
          "lm_sync：同步好了（新增 a 条 · 更新 b 条 · 删除 c 条）、回执带新的 state、已镜像名单 / 教训都 > 0、待同步归零",
          (d12.get("msg"), mv12.get("counts")))
    check(any(d.get("metadata", {}).get("source") == MAIN.PLUGIN_NAME for d in eng.docs.values())
          and all(not leaks(d["text"]) for d in eng.docs.values()),
          "真写进 LivingMemory 了，写进去的内容全是打码的（没有号码、名字）", [d["text"][:40] for d in eng.docs.values()][:2])
    aud12 = s12.st.data.get(MAIN.AUDIT_KEY) or []
    check(aud12 and aud12[-1].get("what", "").startswith("手动同步记忆到 LivingMemory"), "手动同步记一条打码审计", aud12[-1:])
    r = await post(s12, {"op": "lm_sync", "full": True})
    check(r.get("status") == "ok" and (s12.st.data.get(MAIN.AUDIT_KEY) or [])[-1].get("what", "").startswith("全量重新对账"),
          "lm_sync full=true：写「全量重新对账」", ((s12.st.data.get(MAIN.AUDIT_KEY) or [])[-1:]))
    r = await post(s12, {"op": "lm_search", "q": "永久不理"})
    sr = (r.get("data") or {}).get("results") or []
    check(r.get("status") == "ok" and sr and str(r["data"].get("msg") or "").startswith("在 LivingMemory 里找到 ")
          and all({"content", "kind"} <= set(x) for x in sr) and not leaks(r.get("data") or {}),
          "lm_search：按意思找得到（回 results，内容打码）", (r.get("data", {}).get("msg"), sr[:1]))
    r = await post(s12, {"op": "lm_search", "q": "  "})
    check(r.get("status") == "error" and "要填搜什么" in r.get("message", ""), "lm_search 不填词 → 报错", r)
    r = await post(s12, {"op": "lm_recall", "kind": "blocks"})
    rb = (r.get("data") or {}).get("results") or []
    check(r.get("status") == "ok" and rb and (r["data"].get("msg") or "").startswith("LivingMemory 现在还记着 ")
          and all(x.get("kind") == "block" for x in rb) and not leaks(r.get("data") or {}),
          "lm_recall kind=blocks：召回 LM 现在还记着的名单（只有本插件写的）", (r.get("data", {}).get("msg"), rb[:1]))
    check(isinstance((r["data"].get("kpi") or {}).get("lm_remembered"), int)
          and r["data"]["kpi"]["lm_remembered"] == len(rb),
          "召回以后 kpi.lm_remembered = LM 现在还记着几条名单", (r["data"].get("kpi") or {}).get("lm_remembered"))
    r = await post(s12, {"op": "lm_recall", "kind": "lessons"})
    rl = (r.get("data") or {}).get("results") or []
    check(r.get("status") == "ok" and rl and all(x.get("kind") == "lesson" for x in rl) and not leaks(r.get("data") or {}),
          "lm_recall kind=lessons：召回教训（内容打码）", (r.get("data", {}).get("msg"), rl[:1]))
    r = await post(s12, {"op": "lm_recall", "ref": s12.masker.ref("u", B)})
    check(r.get("status") == "ok" and str(r.get("data", {}).get("msg") or "").startswith("他以前的 ")
          and not leaks(r.get("data") or {}),
          "lm_recall 带 ref：召回某个人的档案（他以前的 n 条）", r.get("data", {}).get("msg"))
    r = await post(s12, {"op": "lm_recall", "ref": "u:abcdefghijkl"})
    check(r.get("status") == "error" and "认不出这个人" in r.get("message", ""), "lm_recall 认不出的 ref → 报错", r)
    check(bytes_of(s12) == b1, "lm_sync / lm_search / lm_recall 这几下 block.json / lessons.json 一个字节都没变")
    s12._ck_cache = None
    rep2 = (await get(s12.web_doctor))["data"]
    it2 = next((x for x in rep2["items"] if x.get("id") == "memory.link"), {})
    check(it2.get("status") == "ok" and "已连上 LivingMemory" in (it2.get("now") or "") and not leaks(it2),
          "体检 memory.link 那一项跟着桥的状态变：连上 → 正常（「已连上 LivingMemory（已同步 n 条）」）", it2)

    # ── ⑦g v0.6.0：名单 / 教训变了 → 桥记一笔待同步 ──
    print("\n[⑦g 落名单 / 教训变化 → 记忆联动记一笔（core/block_flow.py 的三处回调 + main.py 的几处）]")
    _, s13 = mkstar()
    note(s13, A, NA, text="你这个破机器人", ago=60)
    seen = []
    keep_mem = s13._mem_block
    s13._mem_block = lambda uid: (seen.append(str(uid)), keep_mem(uid))

    async def judge(system, text, timeout, meta):
        return '{"verdict": "冷却", "cites": [1], "kind": "辱骂找茬", "reason": "冲机器人骂人"}'

    s13._judge_llm = judge
    out13 = await s13.court_file_tool(ev(D, "他们一直骂你", name=ND), NA, "他骂人")
    await drain(s13)
    lg13 = s13.st.data.get("lm") or {}
    check("已立案" in out13 and seen and A in seen and A in s13.store.d.get("cool", {}),
          "真立一次案（法官打桩判冷却）：名单上多了他，main.py 那边调到了记忆联动的 mark",
          (out13, seen, list(s13.store.d.get("cool") or {})))
    check(any(str(k).startswith("b:") for k in (lg13.get("dirty") or []))
          and all(not re.search(r"\d", str(k)) for k in (lg13.get("dirty") or [])),
          "桥的待同步里记了他（键是 b: 加打码的 ref，没有原号）", lg13.get("dirty"))
    n0 = len(seen)
    s13.flow.io.memory_changed(B)  # _IO.memory_changed → s._mem_block（core/block_flow.py 落名单时走的就是这条路）
    check(len(seen) == n0 + 1 and seen[-1] == B, "_IO.memory_changed → self.memory.mark_block", seen[-1:])
    s13.flow._memory_changed("10003")  # BlockCourt 里那六处调的就是它
    check(seen[-1] == "10003", "BlockCourt._memory_changed → io.memory_changed（判案落名单时调的就是这个）", seen[-1:])
    src_bf = (d / "core" / "block_flow.py").read_text(encoding="utf-8")
    check(src_bf.count("self._memory_changed(uid)") == 6,
          "core/block_flow.py 里六处落冷却名单的后面各加了一行回调（判了冷却 / 进了永久不理 / 到上限只冷却 / 案子没记上只冷却 / "
          "执行到一半出错照旧冷却 / 存档写不进照旧冷却）—— 判完几秒内就镜过去，不用等下一轮对账",
          src_bf.count("self._memory_changed(uid)"))
    s13._mem_lesson("lx01")
    lg13 = s13.st.data.get("lm") or {}
    check("l:lx01" in (lg13.get("dirty") or []), "教训变了 → 待同步里有 l:<编号>", lg13.get("dirty"))
    s13._mem_forget(A)
    lg13 = s13.st.data.get("lm") or {}
    check(any((v or {}).get("drop") for v in (lg13.get("items") or {}).values())
          or any(str(k).startswith("b:") for k in (lg13.get("dirty") or [])),
          "删某个人的数据 → LM 里那条镜像标成要删（drop）", lg13.get("dirty"))
    check(not leaks(lg13), "账本里没有原号、名字（只有打码的 ref）", leaks(lg13))

    # ── ⑧ 案子全貌 / 立案记录 ──
    print("\n[⑧ 案子全貌：原话、法官模型和耗时、每次再审；立案记录带没立成的原因]")
    _, s3 = mkstar({"block": {"file_per_hour": 2}})
    ids3 = fill(s3)
    note(s3, B, "小橙", ago=900)
    note(s3, B, NB, ago=100)
    note(s3, D, ND, ago=50)
    note(s3, F, NF, ago=40)
    out1 = await s3.court_file_tool(ev(D, "他们一直骂你", name=ND), "小橙", "他骂人")
    o_a = await s3.court_file_tool(ev(D, "x", name=ND), NF, "他骂人")
    o_b = await s3.court_file_tool(ev(D, "y", name=ND), "", "我自己也骂了")
    o_c = await s3.court_file_tool(ev(D, "z", name=ND), NF, "又骂")
    await drain(s3)
    _, s4 = mkstar({"block": {"court_daily": 0}})
    note(s4, C, NC, ago=60)
    s4.flow.file(C, NC, "骂人", GU1, cap="release")
    tries3 = s3.store.d["tries"]
    check("对不上" in out1 and any(t.get("res", "").startswith(MAIN.TRY_NOMATCH) and not t.get("uid") for t in tries3),
          "模型立案对不上是谁 → 立案记录里记一笔（没有号，res 写原因）", [t.get("res") for t in tries3][-4:])
    check("没立案" in o_c and "这一小时" in o_c and any(t.get("res", "").startswith(MAIN.TRY_HOURLY) and t.get("uid") == F for t in tries3),
          "这一小时立案到上限 → 立案记录里记一笔", (o_a, o_b, o_c))
    r = await get(s3.web_state)
    tb = (r["data"]["block"].get("tries") or [])
    kinds = {t.get("why_not") for t in tb if t.get("kind") == "没立成"}
    check({"是管理员", "认 AI 认出是机器人", "对不上是谁", "这一小时立案到上限"} <= kinds and any(t.get("kind") == "立案" for t in tb),
          "state 的立案记录：每条标 kind（立案 / 没立成…）和没立成的原因", sorted(x for x in kinds if x))
    tb4 = (await get(s4.web_state))["data"]["block"]["tries"]
    check(any(t.get("why_not") == "今天开庭到上限" and t.get("kind") == "没立成" for t in tb4), "今天开庭到上限 → 没立成（原因写清）", tb4)
    _, s5 = mkstar({"block": {"court_daily": 0, "cap_action": "cool"}})
    s5.flow.file(C, NC, "骂人", GU1, cap="cool")
    tb5 = (await get(s5.web_state))["data"]["block"]["tries"]
    check(any(t.get("kind") == "只冷却" and t.get("why_not") == "今天开庭到上限" for t in tb5), "到上限、配置成只冷却 → 标「只冷却」（不是没立成）", tb5)
    check(MAIN.FatfishCourt._try_kind("立案 1127-0101-ab12（一审）：先不回他") == ("立案", "")
          and MAIN.FatfishCourt._try_kind("撤销")[0] == "撤销" and MAIN.FatfishCourt._try_kind("别的")[0] == "其他",
          "立案记录的分类：立案 / 撤销 / 认不出的算「其他」")
    check(not leaks(r["data"]), "立案记录、案子全貌打码以后也搜不到测试号码、名字", leaks(r["data"]))
    for full in (False, True):
        rr = await get(s3.web_state, **({"full": 1} if full else {}))
        cs = [c for c in rr["data"]["block"]["cases"] if c.get("id") == ids3["b"]]
        c = cs[0] if cs else {}
        rts = c.get("retrials") or []
        check(c.get("model") == "法官模型" and c.get("ms") == 2345 and len(c.get("quotes") or []) == 2
              and all(len(q["text"]) <= 61 for q in c["quotes"]) and c.get("friend", "").startswith("本来会删")
              and len(rts) == 2 and rts[0].get("verdict") == "删除" and rts[0].get("result") == "删除"
              and rts[0].get("friend", "").startswith("本来会删") and rts[0].get("wipe", "").startswith("本来会清")
              and rts[1].get("result") == "不动" and "没判成" in rts[1].get("why", ""),
              f"{'full=1' if full else '默认'}：案子里有 quotes（每句 ≤60 字）、法官模型和耗时、每次再审的 verdict / result / why / friend / wipe",
              {k: c.get(k) for k in ("model", "ms", "friend")})

    # ── 隐私：面板这一路的日志 ──
    pl = [x for x in fa.LOG.lines if "面板" in x]
    check(pl and not [x for x in pl if leaks(x)], "面板这一路写的日志里没有测试号码、名字", [x for x in pl if leaks(x)][:3])
    for x in STARS:
        await x.terminate()


if MAIN is not None:
    asyncio.run(main_tests())

# ═══════════════ ⑨ 页面 ═══════════════
print("\n[⑨ 页面：法庭自己的外壳 court_panel.js + court_pages_a.js / court_pages_b.js（v0.6.0）；不引外网、不用浏览器存储、不用 window.confirm、脚本过语法检查]")
PANEL = d / "views" / "panel"
html = (PANEL / "index.html").read_text(encoding="utf-8")
shell = (PANEL / "court_panel.js").read_text(encoding="utf-8")
pa = (PANEL / "court_pages_a.js").read_text(encoding="utf-8")
pb = (PANEL / "court_pages_b.js").read_text(encoding="utf-8")
css = (PANEL / "court_panel.css").read_text(encoding="utf-8")
page_js = pa + "\n" + pb
both = html + shell + page_js          # 「页面全文」：页面上的字现在都在外壳和两个页面文件里
check(not re.search(r"<(?:script|link|img|iframe)\b[^>]*\b(?:src|href)\s*=\s*[\"']?(?:https?:)?//", both, re.I)
      and "http:" not in both and "https:" not in both and "@import" not in css,
      "页面、外壳、样式都不引外网的脚本 / 样式 / 字体 / 图片（离线用不了，还会把管理员的 IP 发出去）")
check(not re.search(r"localStorage|sessionStorage|indexedDB|document\.cookie", both),
      "不用浏览器存储（插件页在 sandbox iframe 里，一碰就抛 SecurityError）")
srcs = re.findall(r"<script\b[^>]*\bsrc\s*=\s*[\"']([^\"']+)[\"']", html, re.I)
links = re.findall(r"<link\b[^>]*\bhref\s*=\s*[\"']([^\"']+)[\"']", html, re.I)
check(srcs == ["court_panel.js", "court_pages_a.js", "court_pages_b.js"] and links == ["court_panel.css"]
      and "fishkit_panel.js" not in html and "FishPanel" not in html,
      "index.html 按顺序引同目录的 court_panel.js / court_pages_a.js / court_pages_b.js 和 court_panel.css（相对路径：两个版本都按带 token 的路径发页面）；"
      "不再引用旧外壳 fishkit_panel.js", (srcs, links))
# 真 AstrBot 里实测出来的坑：它往页面里**第一个** body 结束标签前面插桥（bridge-sdk.js）—— 注释里再写一个，桥就被注进注释里、永远不执行，
# 面板在真环境里读不到任何数据（本地预览有自己的假桥，看不出来）
check(html.count("</body>") == 1 and html.count("<body") == 1 and html.rstrip().endswith("</html>")
      and html.rindex("</body>") > html.rindex("<script") and not re.search(r"<script[^>]*bridge-sdk", html, re.I),
      "index.html 里 body 的开始 / 结束标签各只有一个、结束标签在最后一段脚本之后（AstrBot 往第一个结束标签前插桥；注释里不能再写这个标签）；"
      "页面自己不引桥", (html.count("</body>"), html.count("<body")))
def nocomment(src):   # 去掉 /* … */ 和整行的 // …：外壳的文件头注释里提到旧外壳是「从它 fork 的」，那不算依赖
    return re.sub(r"(?m)^\s*//.*$", "", re.sub(r"/\*.*?\*/", "", src, flags=re.S))


check("FishPanel" not in nocomment(page_js + shell) and "fishkit_panel" not in nocomment(page_js + shell)
      and (PANEL / "fishkit_panel.js").is_file(),
      "外壳和页面文件的代码里没有 FishPanel / fishkit_panel（旧外壳留在原地给别的版本 / test_fishkit 用，新面板不依赖它）")
scripts = [b_ for a, b_ in re.findall(r"<script\b([^>]*)>(.*?)</script>", html, re.S | re.I) if "src=" not in a.lower() and b_.strip()]
js = "\n".join(scripts)
check(len(scripts) == 1 and html.count("<script") == 4 and not re.search(r"(?<![\w.$])(?:window\.)?(?:confirm|alert|prompt)\s*\(", both),
      "四段 <script>：三段引外壳和两个页面文件、一段内联的本插件配置；哪里都不用 window.confirm / alert / prompt（sandbox 没有 allow-modals）—— 确认走外壳的 ask")
check("window.CourtPanel" in html and re.search(r"(?:CP|CourtPanel)\.mount\(\{", html)
      and 'name: "法庭"' in html and 'repo: "github.com/Vegra85/astrbot_plugin_fatfish_court"' in html
      and 'plugin: "astrbot_plugin_fatfish_court"' in html
      and re.search(r"poll:\s*15\b", html) and 'confirmField: "code"' in html and "isState" in html and "return st.all" in html
      and "AstrBotPluginView" in html,
      "index.html 调 CourtPanel.mount：中文名、插件目录名（复制直达地址）、仓库地址、15 秒轮询、确认码回传用 code、action 回的是新 state、总开关看 all；"
      "页面等的是 AstrBot 的桥 AstrBotPluginView")
check(re.search(r'holds:\s*\{', html) and 'kind: "nofile"' in html and 'kind: "nocheck"' in html and "private: true" in html
      and "先不立案" in html and "先别核对" in html and "body.scope !== \"*\"" in html,
      "「这一阵」：选群（所有群 / 见过的群 / 私聊）+ 时长 +「先不立案」「先别核对」；选「所有群」先问一句")
check('endpoint: "export"' in html and "导出排障信息" in html, "设置页「数据管理」的导出按钮走 GET export（打了码的排障信息）")
# 十个页面：两个页面文件登记 8 个（登记项是 { key, title, … } 开头的对象），外壳内置 doctor / spend 两个 → 一共十个
reg = re.findall(r'\{\s*key:\s*"([a-z]+)",\s*title:\s*"([^"]+)"', pa) + re.findall(r'\{\s*key:\s*"([a-z]+)",\s*title:\s*"([^"]+)"', pb)
check([k for k, _ in reg] == ["home", "overview", "doctor", "monitor", "cases", "block", "lessons", "memory", "spend", "settings"]
      and [t for _, t in reg] == ["控制台", "总览", "体检", "运行监控", "案件队列", "拉黑庭", "教训库", "记忆联动", "花费", "设置"],
      "十个页面、顺序固定：01 控制台 02 总览 03 体检 04 运行监控 05 案件队列（court_pages_a.js）06 拉黑庭 07 教训库 08 记忆联动 09 花费 10 设置（court_pages_b.js）", reg)
check(all(re.search(r"(?:CourtPanel|F\(\))\.registerPages\(", x) for x in (pa, pb))
      and all(re.search(r"(?:CourtPanel|F\(\))\.addOnClick\(", x) for x in (pa, pb)),
      "两个页面文件都经 CourtPanel.registerPages 登记页面、经 CourtPanel.addOnClick 接自己的点击（不碰外壳内部）")
check("var BUILTINS = { doctor: builtinDoctor, spend: builtinSpend" in shell and "window.CourtPanel = CourtPanel" in shell
      and "CourtPanel.mount" in shell,
      "外壳把体检、花费两页内置、挂到 window.CourtPanel（页面文件才能登记）")
for w in ("拉黑庭", "冷却中", "永久不理", "冷却过", "申诉", "撤销", "清掉", "纠错庭", "教训", "最近的核对", "忘记他（删他的数据）", "立案记录",
          "被引用、代码核实过的原话", "法官模型", "每次再审", "不解除永久不理", "这些词什么意思", "忘记某个人", "「/法庭 忘记」", "/纠错 忘记我",
          "控制台", "总览", "运行监控", "案件队列", "批量撤销", "教训库", "记忆联动", "花费", "LivingMemory", "召回", "立案与判案趋势",
          "系统健康", "面板操作记录", "显示完整号码", "这一阵", "导出排障信息", "去哪改", "快捷设置", "-1 = 不限"):
    check(w in both, f"页面上有「{w}」")
check('P.btn("改", null, { why: LOCKED })' in pb and "P.menu(" in pb,
      "打了码的教训的「改」：灰按钮点了说原因（手机上看不到悬停提示）；一行按钮多的收进「更多 ▾」")
check('op: "unblock_many"' in page_js and 'go: "cases"' in page_js and 'apiGet("cases"' in page_js and "data-cp-go" in shell
      and "全选本页" in page_js and "批量撤销" in page_js,
      "案件队列：数据走 GET cases（服务端搜索 / 筛选 / 翻页），KPI 卡能点过去（外壳的 data-cp-go），勾选后「批量撤销」发 op=unblock_many")
ops = set(re.findall(r'op:\s*"([a-z_]+)"', both))
ALLOWED = set(MAIN.WEB_OPS + MAIN.LESSON_OPS + MAIN.CTL_OPS + MAIN.BATCH_OPS + MAIN.MEM_OPS)
check({"unblock", "clear_cooled", "forget", "del", "about_clear", "scope", "edit", "clear", "unblock_many", "lm_sync", "lm_search", "lm_recall",
       "set_conf", "conf_ack", "unhold"} <= ops and ops <= ALLOWED,
      "页面用到的 op 都在后端的白名单里（撤销、清掉、删数据、删教训、清掉附属人、改范围、改教训、批量撤销、记忆联动的同步 / 召回、改配置、撤销临时设置）",
      (sorted(ops), sorted(ops - ALLOWED)))
check(re.search(r'P\.btn\("清掉", \{ op: "clear_cooled", ref: refOf\(e, k\) \}, \{[^}]*ask:', pb)
      and re.search(r'P\.btn\("清掉", null, \{ why: also', pb)
      and not re.search(r"\b(uid|qq):\s*(e|k|c)\b", page_js),
      "「清掉」先在页面里问一句（外壳的 ask）；按钮只带 ref，不带号码")
side = shell[shell.index("cp-side-foot"):shell.index("</aside>")]
check('id="cp-full"' in shell and 'id="cp-full"' not in side and "cp-full-toggle" in shell,
      "「显示完整号码」的开关在页头右上的那一排里（窄屏时侧栏底部整块不显示，放那儿就够不着了）")
check("正在显示完整号码和群名，截图前记得关" in shell and "显示完整号码" in shell and "秒前更新" in shell and "配置：" in shell
      and "AstrBotPluginView" in shell and all(f'apiGet("{e}"' in shell for e in ("state", "doctor", "spend"))
      and 'apiPost("action"' in shell and ".download(" in shell and "fetch(" not in both and "eval(" not in both and "new Function(" not in both,
      "外壳：黄条那句、显示完整号码、x 秒前更新；只用桥 AstrBotPluginView 的 apiGet / apiPost / download（state / doctor / spend / action / export），不自己发请求、不 eval")
check('data-theme", dark ? "dark" : "light"' in shell and "overflow-x: auto" in css and "visibilityState" in shell
      and re.search(r"i\s*<\s*50\s*&&\s*!window\.AstrBotPluginView", shell) and re.search(r"Math\.min\(20,\s*Math\.max\(10,", shell)
      and re.search(r"\{\s*full:\s*1\s*\}", shell) and re.search(r"\{\s*fresh:\s*1\s*\}", shell) and re.search(r"\{\s*refresh:\s*1\s*\}", shell),
      "外壳：跟 AstrBot 的暗色 / 浅色主题、表格横向滚动、页面不在前台不刷、等桥最多 5 秒（50 × 100ms）、轮询夹在 10～20 秒；"
      "开关打开那一下带 full=1 + fresh=1；重新检查带 refresh=1")
check(not re.findall(r"\d{6,}", both), "页面里没有 6 位以上的数")
node, deno = shutil.which("node"), shutil.which("deno") or shutil.which("deno.exe")
if node:
    for name, body in (("index.html 的内联脚本", js), ("court_panel.js", shell), ("court_pages_a.js", pa), ("court_pages_b.js", pb)):
        if not body.strip():
            continue
        with tempfile.TemporaryDirectory() as td:
            fp = Path(td) / "panel.js"
            fp.write_text(body, encoding="utf-8")
            rr = subprocess.run([node, "--check", str(fp)], capture_output=True, text=True, timeout=60)
        check(rr.returncode == 0, f"{name} 过 node --check", (rr.stderr or "")[:400])
elif deno:
    rr = subprocess.run([deno, "eval", "--quiet", "new Function(await new Response(Deno.stdin.readable).text())"],
                        input=js, capture_output=True, text=True, timeout=120, encoding="utf-8")
    check(rr.returncode == 0, "内联脚本过 deno 的解析（没装 node）", (rr.stderr or "")[:400])
else:
    print("  [跳过] 没装 node / deno：脚本的语法这次没查（契约检查在装了 node 的地方会查）")

# ═══════════════ ⑨b 手机端 ═══════════════
print("\n[⑨b 手机端：窄屏表格拆成「一条一块、每格带字段名」；点按目标 ≥32；整页不横向拖]")
_ph = css[css.index("@media (max-width: 560px)"):]
PHONE560 = _ph[:_ph.index("@media (max-width: 360px)")]
PHONE360 = _ph[_ph.index("@media (max-width: 360px)"):]
TAB860 = css[css.index("@media (max-width: 860px)"):css.index("@media (max-width: 560px)")]
check("' data-label=\"' + esc(lab)" in shell and 'data-label=""' in shell and 'content: attr(data-label)' in PHONE560,
      "每个格子都带 data-label（表头文字；「详情」那一列留空、不重复写「操作」），窄屏用 ::before 把字段名写在值前面")
check(".cp-table thead { display: none; }" in PHONE560 and ".cp-table tbody tr {" in PHONE560
      and ".cp-table td {" in PHONE560 and "grid-template-columns: 5.2em minmax(0, 1fr)" in PHONE560
      and "min-width: 320px" not in PHONE560,
      "窄屏不再把表格硬塞进 320px（那会把每列压成一字宽、行高 400+、操作列整列挤出屏幕）：表头收起来、每行一块、每格带标签")
check(".cp-table {" in css and css[css.index(".cp-table {"):css.index(".cp-table {") + 260].count("position: relative") == 1,
      "表格容器有 position: relative —— 表头里给读屏的 .cp-sr 是绝对定位的，没有定位祖先时会跑出 overflow、把整页顶宽（手机上能左右拖）")
check("'<div class=\"cp-cellv\">'" in shell and ".cp-table td > .cp-cellv { grid-column: 2" in PHONE560,
      "每格内容包一层 .cp-cellv：一格里有几段（谁 + 编号 + 「管理员」、两个 chip）时不会被网格拆成每段一行")
check(".cp-table td .cp-chip { white-space: normal; max-width: 100%; }" in PHONE560,
      "窄屏表格里的 chip 不许撑破格子（320 下「冷却过 1 次」这种会长出屏幕）")
check("button.mini { min-height: 32px" in TAB860 and "button.link { min-height: 32px" in TAB860
      and ".cp-summary { min-height: 32px" in TAB860,
      "触摸屏上小按钮 / 表里的「详情」/ 折叠头都不低于 32px（原来 16～26px，手指按不准）")
check("min-width: 40px;" in css and "min-height: 40px;" in css and ".cp-item-h > .cp-check {" in css,
      "案子卡上的勾选框：方块还是 16px，热区 40px（原来只有 16×16，手机上点不中）")
check(".cp-kpis, .cp-kpis-2, .cp-kpis-3, .cp-kpis-4 { grid-template-columns: repeat(2, minmax(0, 1fr)); }" in PHONE560
      and "grid-template-columns: minmax(0, 1fr); }" in PHONE360,
      "手机 KPI 两列（一列时 4～6 张卡要 470～700px 才见到正文）；只有 ≤360 才落成一列")
check("min-height:292px" not in pa and ".cp-stage { min-height: 160px; }" in PHONE560,
      "首页装饰图窄屏 160px（以前行内 min-height 把 CSS 的断点打死，占掉首屏三分之一）")
check("flex: 1 1 auto; min-width: 0; text-wrap: pretty" in css and "flex: 1 1 0" not in css,
      "条目标题 flex: 1 1 auto（写成 flex-basis 0 会把标题挤成一字一行）")
check(".cp-item-title { flex: 1 1 8em; }" in PHONE560 and "order: -1;" in PHONE560
      and ".cp-holds-list .cp-list li::after" in PHONE560,
      "窄屏：勾选框和标题同一行（flex-basis 用 em，不用 auto / 0）；标签回到标题上面；浮动的「撤销」给 li 清浮动（不然压到下一条）")
check(css.count("--cp-trend-filed") == 2 and "--cp-trend-fix" in css and "var(--cp-trend-filed)" in pa
      and "--cp-signal,#fffa00" not in pa,
      "趋势图三条序列走 --cp-trend-* 令牌：浅色主题下亮黄 / 亮绿压白底只有 1.1:1（几乎看不见），浅色那套给的是深一档")
check("这是什么 ▸" not in shell and "这些词什么意思 ▸" not in both and "cp-summary::after" in css,
      "折叠标题不再自带「▸」（CSS 的 ::after 已经加了一个，原来是「这是什么 ▸ ▸」）")
check('class="cp-input cp-textarea"' in pb and ".cp-textarea { min-height: 84px;" in PHONE560
      and 'textarea[data-f]' in pb,
      "教训的「错的说法 / 对的说法」用 3 行文本框（单行 input 在手机上只能看到前半截），保存时一起读")
check("勾了这一页的" in pa and "条案子" in pa, "「全选本页」勾了 20 条、其实只有 6 个人：文案把两个数都写出来，别和「批量撤销（6）」打架")
check("overflow-wrap: anywhere;" in css[css.index(".cp-note {"):css.index(".cp-note {") + 200],
      "说明文字能断长串（320 下一条 data/config/…json 会把整页顶宽 23px）")

# ═══════════════ ⑩ 源码 / 文件 ═══════════════
print("\n[⑩ 源码 / 文件]")
MAIN_SRC = (d / "main.py").read_text(encoding="utf-8")
check('WEB_OPS = ("del", "edit", "forget", "unblock", "clear_cooled", "clear")' in MAIN_SRC
      and 'CONFIRM_OPS = ("del", "forget", "unblock")' in MAIN_SRC and "CONFIRM_SEC = 60" in MAIN_SRC and "FULL_SEC = 300" in MAIN_SRC,
      "op 白名单六个；要确认码的三个（删教训、删某人数据、撤销）；确认码 60 秒；完整号码 5 分钟")
check('BATCH_OPS = ("unblock_many",)' in MAIN_SRC and "CASE_PAGE = 20" in MAIN_SRC
      and "def _unblock_many(self, body, full, who)" in MAIN_SRC,
      "v0.6.0：批量撤销走自己的白名单（BATCH_OPS，不混进 WEB_OPS / 老接口 m）、案件队列每页 20 条")
for f in ("e2e_court.py", "e2e_fixup.py"):
    src = (d / "tests" / f).read_text(encoding="utf-8")
    m = re.search(r"async def api_get\(s, hdr\):(.*?)\n\n", src, re.S)
    check(m and 'params={"full": "1"}' in m.group(1), f"{f} 的 api_get 带 full=1（按原号找案子、读名单的键；断言没改）")
me = Path(__file__).resolve().read_text(encoding="utf-8")
check(not re.findall(r"\d{6,}", me), "这个测试文件里没有 6 位以上的数")
sys.modules.pop("astrbot.api.web", None)

ok = sum(1 for c_, _ in RES if c_)
bad = [m_ for c_, m_ in RES if not c_]
print("\n" + "=" * 60)
print(f"  结果：{ok} 项过了" + (f"，{len(bad)} 项没过" if bad else "，全过"))
for m_ in bad:
    print("    -", m_)
print("=" * 60)
sys.exit(1 if bad else 0)
