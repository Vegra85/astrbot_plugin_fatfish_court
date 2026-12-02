#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v0.4.0 批 9（面板：统一骨架 + 体检页 + 花费页 + 哪里不对 + 案子全貌 + 默认打码；court-03 按复核缩过 / court-12 ② / court-09 ④，
统一做法四、一.2、一.4）的单测（不用装 AstrBot、不连外网，几秒钟）：python tests/test_panel.py [插件目录 默认上一层]
测：① 接口：有 astrbot.api.web 才注册，四个：state / doctor / spend（GET）、action（POST）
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


web = types.ModuleType("astrbot.api.web")
web.request = _Req()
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


async def main_tests():
    # ── ① 接口 ──
    print("\n[① 面板接口：四个（state / doctor / spend：GET；action：POST）]")
    ctx, s = mkstar()
    routes = {r: (m, fn) for r, fn, m, _ in ctx.apis}
    pre = f"/{MAIN.PLUGIN_NAME}/"
    check(set(routes) == {pre + x for x in ("state", "doctor", "spend", "action")} and routes[pre + "action"][0] == ["POST"]
          and all(routes[pre + x][0] == ["GET"] for x in ("state", "doctor", "spend")) and s._panel,
          "有 astrbot.api.web：注册 state / doctor / spend（GET）、action（POST），路由都是 /插件名/xxx", list(routes))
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

    # ── ③ full=1 ──
    print("\n[③ state?full=1：原来那份原号结构；记一行不带号码的日志]")
    n0 = len(fa.LOG.lines)
    r = await get(s.web_state, full=1)
    fd = r.get("data") or {}
    fb = fd.get("block") or {}
    snap = s.snapshot()
    check(fd.get("masked") is False and set(snap) <= set(fd) and set(snap["block"]) <= set(fb),
          "full=1：snapshot() 的每个键都在（结构跟原来一样，只多了骨架的几项）", set(snap) - set(fd))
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
print("\n[⑨ 页面：共用的面板外壳 fishkit_panel.js + 本插件的几块（统一做法十.2）；不引外网、不用浏览器存储、不用 window.confirm、脚本过语法检查]")
html = (d / "views" / "panel" / "index.html").read_text(encoding="utf-8")
shell_p = d / "views" / "panel" / "fishkit_panel.js"
shell = shell_p.read_text(encoding="utf-8") if shell_p.is_file() else ""
both = html + shell
check(not re.search(r"<(?:script|link|img|iframe)\b[^>]*\b(?:src|href)\s*=\s*[\"']?(?:https?:)?//", both, re.I)
      and "http:" not in both and "https:" not in both and "@import" not in both,
      "页面和外壳都不引外网的脚本 / 样式 / 字体 / 图片（离线用不了，还会把管理员的 IP 发出去）")
check("localStorage" not in both and "sessionStorage" not in both and "indexedDB" not in both,
      "不用浏览器存储（插件页在 sandbox iframe 里，一碰就抛 SecurityError）")
srcs = re.findall(r"<script\b[^>]*\bsrc\s*=\s*[\"']([^\"']+)[\"']", html, re.I)
check(srcs == ["fishkit_panel.js"] and shell, "index.html 只引同目录的 fishkit_panel.js（相对路径：两个版本都按带 token 的路径发页面）", srcs)
master = d.parent / "_fishkit" / "panel_shell.js"
if master.is_file():
    check(master.read_bytes() == shell_p.read_bytes(), "fishkit_panel.js 跟 _fishkit/panel_shell.js 逐字节一样（插件里不改它）")
else:
    print("  [没测] 旁边没有 _fishkit 主副本（单独的插件仓库里正常）")
scripts = [b_ for a, b_ in re.findall(r"<script\b([^>]*)>(.*?)</script>", html, re.S | re.I) if "src=" not in a.lower() and b_.strip()]
js = "\n".join(scripts)
check(len(scripts) == 1 and html.count("<script") == 2 and not re.search(r"(?<![\w.$])(?:window\.)?(?:confirm|alert|prompt)\s*\(", js),
      "两段 <script>：一段引外壳、一段内联的本插件部分；不用 window.confirm / alert / prompt（sandbox 没有 allow-modals）—— 确认走外壳的 ask")
check("FishPanel.mount(" in html and 'name: "法庭"' in html and 'repo: "github.com/Vegra85/astrbot_plugin_fatfish_court"' in html
      and 'plugin: "astrbot_plugin_fatfish_court"' in html
      and re.search(r"poll:\s*15\b", html) and 'confirmField: "code"' in html and "isState" in html and "return st.all" in html,
      "index.html 调 FishPanel.mount：中文名、插件目录名（页脚复制直达地址）、仓库地址、15 秒轮询、确认码回传用 code、action 回的是新 state、总开关看 all")
check('main: { title: "现在不理的人"' in html and 'op: "unblock"' in html and "现在没有不理的人" in html and "永久不理" in html
      and re.search(r'stats:.*?"冷却中 ".*?"永久不理 "', html, re.S) and "P.table(" in html and "more:" in html,
      "「最有用的那一块」= 现在不理的人（冷却中 + 永久不理，各带「撤销」；关键几列 + 点开看原因），空的时候一句话；"
      "状态块第二行 = 冷却中几个、永久不理几个")
check(re.search(r'holds:\s*\{', html) and 'kind: "nofile"' in html and 'kind: "nocheck"' in html and "private: true" in html
      and "先不立案" in html and "先别核对" in html and "body.scope !== \"*\"" in html,
      "「这一阵」（十一.4）：选群（所有群 / 见过的群 / 私聊）+ 时长 +「先不立案」「先别核对」；选「所有群」先问一句")
check(re.search(r'tabs:\s*\[\s*\{ key: "block", title: "拉黑庭"', html) and '{ key: "fix", title: "纠错庭"' in html
      and not re.search(r"data-tab=|哪里不对|>体检<|>花费<|POLL_MS", html),
      "页签：总览（外壳画）+ 拉黑庭 + 纠错庭；没有「体检 / 花费 / 哪里不对」页签")
check(all(f'key: "{k}"' in html for k in ("today", "changed")) and 'key: "switches"' not in html and 'key: "forget"' not in html
      and "debug:" in html and "面板操作记录" in html and "今天还什么都没发生" in html and "全是默认设置" in html,
      "总览的折叠块：今天（只列不是 0 的）、跟默认不一样的设置；「忘记某个人」挪到拉黑庭页签底下；面板操作记录放排查用")
for w in ("拉黑庭", "冷却中", "永久不理", "冷却过", "申诉", "撤销", "清掉", "纠错庭", "教训", "最近的核对", "忘记他（删他的数据）", "立案记录",
          "被引用、代码核实过的原话", "法官模型", "每次再审", "不解除永久不理", "这些词什么意思", "忘记某个人", "/法庭 忘记"):
    check(w in html, f"页面上有「{w}」")
check("F().btn(\"改\", null, { why: LOCKED })" in html and ("P.menu(" in html or "F().menu(" in html),
      "打了码的教训的「改」：灰按钮点了说原因（手机上看不到悬停提示）；一行按钮多的收进「更多 ▾」")
ops = set(re.findall(r'op:\s*"([a-z_]+)"', html))
check({"unblock", "clear_cooled", "forget", "del", "about_clear", "scope", "edit", "clear"} <= ops
      and ops <= set(MAIN.WEB_OPS + MAIN.LESSON_OPS + MAIN.CTL_OPS),
      "页面用到的 op 都在后端的白名单里（撤销、清掉、删数据、删教训、清掉附属人、改范围、改教训、解除纠错状态）", sorted(ops))
check(re.search(r'P\.btn\("清掉", \{ op: "clear_cooled", ref: refOf\(e, k\) \}, \{ disabled: !!e\.also, ask:', html)
      and 'P.btn("清掉", null, { why: also })' in html
      and not re.search(r"\b(uid|qq):\s*(e|k|c)\b", html),
      "「清掉」先在页面里问一句（外壳的 ask）；按钮只带 ref，不带号码")
check("号码和群名默认打码；面板只给 AstrBot 管理员看" in shell and "正在显示完整号码和群名，截图前记得关" in shell and "显示完整号码" in shell
      and "秒前更新" in shell and "配置：左侧「插件」→「鱼力max · " in shell and "卡片底部的齿轮（插件配置）" in shell and "常见问题：README「常见问题」" in shell
      and "AstrBotPluginView" in shell and all(f'apiGet("{e}"' in shell for e in ("state", "doctor", "spend")) and 'apiPost("action"' in shell,
      "外壳：页脚那几句、黄条那句、显示完整号码、x 秒前更新；只用桥 AstrBotPluginView 的 apiGet / apiPost（state / doctor / spend / action）")
check('html[data-theme=\\"dark\\"]' in shell and "overflow-x:auto" in shell.replace(" ", "") and "visibilityState" in shell
      and re.search(r"i\s*<\s*50", shell) and re.search(r"Math\.min\(20,\s*Math\.max\(10,", shell)
      and re.search(r"\{\s*full:\s*1\s*\}", shell) and re.search(r"\{\s*fresh:\s*1\s*\}", shell) and re.search(r"\{\s*refresh:\s*1\s*\}", shell),
      "外壳：跟 AstrBot 的暗色主题、表格横向滚动、轮询 10～20 秒、页面不在前台不刷、等桥最多 5 秒；开关打开那一下带 full=1 + fresh=1；重新检查带 refresh=1")
check(not re.findall(r"\d{6,}", both), "页面里没有 6 位以上的数")
node, deno = shutil.which("node"), shutil.which("deno") or shutil.which("deno.exe")
if node:
    with tempfile.TemporaryDirectory() as td:
        fp = Path(td) / "panel.js"
        fp.write_text(js, encoding="utf-8")
        rr = subprocess.run([node, "--check", str(fp)], capture_output=True, text=True, timeout=60)
    check(rr.returncode == 0, "内联脚本过 node --check", (rr.stderr or "")[:400])
elif deno:
    rr = subprocess.run([deno, "eval", "--quiet", "new Function(await new Response(Deno.stdin.readable).text())"],
                        input=js, capture_output=True, text=True, timeout=120, encoding="utf-8")
    check(rr.returncode == 0, "内联脚本过 deno 的解析（没装 node）", (rr.stderr or "")[:400])
else:
    print("  [跳过] 没装 node / deno：内联脚本的语法这次没查（契约检查在装了 node 的地方会查）")

# ═══════════════ ⑩ 源码 / 文件 ═══════════════
print("\n[⑩ 源码 / 文件]")
MAIN_SRC = (d / "main.py").read_text(encoding="utf-8")
check('WEB_OPS = ("del", "edit", "forget", "unblock", "clear_cooled", "clear")' in MAIN_SRC
      and 'CONFIRM_OPS = ("del", "forget", "unblock")' in MAIN_SRC and "CONFIRM_SEC = 60" in MAIN_SRC and "FULL_SEC = 300" in MAIN_SRC,
      "op 白名单六个；要确认码的三个（删教训、删某人数据、撤销）；确认码 60 秒；完整号码 5 分钟")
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
