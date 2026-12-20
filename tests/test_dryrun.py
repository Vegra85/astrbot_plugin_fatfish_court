#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v0.4.0 批 7（看卷宗 / 试审 / 试判 + 纠错庭知道「附了图」）的单测（不用装 AstrBot、不连外网，几秒钟）：
python tests/test_dryrun.py [插件目录 默认上一层]
测：① flow.preview（/法庭 卷宗）：冲机器人几句 / 别的几句 / 机器人回他几句 / 线索几条 / 以前的案子 / 管理员 · 白名单 · 认 AI · 群身份保护 /
      现在开庭是一审还是二审（冷却过过期的算一审、有保护的算一审）；不调模型、block.json 一个字节都不变
   ② flow.dry_run（/法庭 试审 确认）：法官调一次（meta 带「试审」）→ 核对引用、封顶、保护、每天的删除上限 →「本来会」放过 / 冷却 / 删除；
      block.json 前后一样、没有通知、没给模型留话、不算每天开庭次数；真立案会被挡下的不调法官；没判成照 fail_release；名额用完不算数；
      结构上：preview / dry_run 里不调任何写存档、通知、留话的方法
   ③ 外壳：/法庭 卷宗 群里只回「去私聊看」、私聊回摘要（原话只给最近 3 句的前 20 字、名字打码、群写成群 A）；
      /法庭 试审 不带「确认」只回说明（模型名、卷宗约多少字、今天还剩几次）；带了 → 后台调一次法官、私聊回「法官判 X … 本来会：…」；
      记在账本「试审」上、不吃法官的名额；超过 block.dryrun_daily 拒绝；熔断只停试审；
      /法庭 自检 只回一句指路、不调模型；/法庭 试判：先说明、确认才跑 19 个情景、进账本「试判」、剩下的不够跑完一轮就不开始、
      selftest_last 照旧落盘、状态里写「上次试判」
   ④ court-25：纠正那句带图 → 判断模型的输入里多一行「他这句附了 N 张图（判断时看不到图）」；不带图一个字都不变
   ⑤ 禁用词表、配置（block.dryrun_daily / block.selftest_daily 挂在高级项下面、有安全范围）、文件
号码都是编的 5 位数，名字都是编的（阿木、小橙子、老王、大刘、小雨、阿青、管理员甲）。"""

import ast
import asyncio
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
from core import block_flow as bf  # noqa: E402
from core import block_judge as bj  # noqa: E402
from core import block_log as bl  # noqa: E402
from core import block_store as bs  # noqa: E402
from core import court as ct  # noqa: E402
from core import spend as sp  # noqa: E402

RES = []


def check(c, m, why=""):
    RES.append((bool(c), m))
    print(("  [过]   " if c else "  [没过] ") + m + ("" if c or not why else f"\n           {str(why)[:700]}"))


A, B, C, D, E, F, ADMIN, BOT = "10001", "10002", "10003", "10004", "10005", "10006", "10009", "20000"
NA, NB, NC, ND, NE, NF, NADM = "阿木", "小橙子", "老王", "大刘", "小雨", "阿青", "管理员甲"
G1, G2 = "75011", "75022"
GU1, GU2 = f"aiocqhttp:GroupMessage:{G1}", f"aiocqhttp:GroupMessage:{G2}"
DAY = 86400
LONG = re.compile(r"\d{5,}")
NAMES = (NA, NB, NC, ND, NE, NF, NADM)
BANNED = ("你可以说", "比如说", "语气", "口吻", "卖萌", "撒娇", "记得要")  # 统一做法一.1 的禁用词表
LONG_LINE = "骂你 BAD 第一句很长很长很长很长很长很长很长"  # 24 个字：卷宗摘要里只给前 20 个


def leaks(s, allow=()):
    s = str(s)
    return [x for x in LONG.findall(s) if x not in allow] + [n for n in NAMES if n in s]


def banned(s):
    return [w for w in BANNED if w in str(s)]


# ═══════════════ core 这一层的假 IO ═══════════════
class FakeIO:
    """假法官：卷宗里带 BAD 的那几句判重（一审冷却 / 二审删除），没有就判轻；理由里带上他的名片（看外壳打不打码）。
    mode="raise" → 法官调不通；mode="spend" → 外壳的账本说「试审」用完了（跟 _judge_llm 一样：meta 记原因、抛 SpendStop）"""

    def __init__(self):
        self.calls, self.metas, self.notes, self.logs, self.tasks, self.told, self.cards = [], [], [], [], [], [], []
        self.admins, self.white, self.ai = {ADMIN}, set(), set()
        self.mode = ""

    async def judge(self, system, text, timeout, meta):
        self.metas.append(dict(meta))
        if self.mode == "spend":
            meta["spend"] = "「试审」今天已经调了 10 次（上限）"
            raise sp.SpendStop(meta["spend"])
        if self.mode == "raise":
            raise RuntimeError("调不通")
        stage = "再审" if "（再审）" in system else ("二审" if "（二审）" in system else "一审")
        self.calls.append((stage, text))
        meta["model"], meta["ms"] = "假法官", 1200
        bad = [int(x) for x in re.findall(r"\[#(\d+)\][^\n]*BAD", text)]
        nm = (re.search(r"【他】名片：(\S+)", text) or [None, "他"])[1]
        heavy = {"一审": "冷却", "再审": "删除", "二审": "删除"}[stage]
        light = {"一审": "放过", "再审": "不动", "二审": "保留"}[stage]
        v = {"verdict": heavy, "cites": bad, "kind": "辱骂找茬", "reason": f"{nm}一直冲机器人骂人"} if bad else {
            "verdict": light, "cites": [], "kind": "无", "reason": "斗嘴"}
        return json.dumps(v, ensure_ascii=False)

    async def notify(self, text):
        self.notes.append(text)
        return True

    async def card(self, uid, name, items, conv=""):
        self.cards.append(uid)
        return True

    async def tell(self, uid, text):
        self.told.append((uid, text))
        return True

    async def is_friend(self, uid):
        return True

    async def delete_friend(self, uid):
        return True, ""

    async def wipe(self, uid):
        return "清了"

    def is_ai(self, uid):
        return uid in self.ai

    def is_admin(self, uid):
        return uid in self.admins

    def protected(self, uid):
        return "在管理员的白名单里" if uid in self.white else ""

    def spawn(self, coro):
        t = asyncio.get_running_loop().create_task(coro)
        self.tasks.append(t)
        return t

    def log(self, text):
        self.logs.append(text)


def mk(cfg=None, scfg=None, io=None):
    dd = Path(tempfile.mkdtemp())
    st = bs.BlockStore(dd / "block.json", cfg=dict({"retrial_quiet_sec": 0, "delete_daily": 5}, **(scfg or {})))
    ml = bl.MsgLog(dd / "msgs.json")
    io = io or FakeIO()
    fl = bf.BlockCourt(st, ml, io, cfg=dict({"hold_sec": 30, "judge_timeout_sec": 2.0, "bridge_night": ""}, **(cfg or {})))
    fl.start_ts = 0
    return st, ml, io, fl


def seed(st, ml, uid=A, name=NA, conv=GU1):
    """他 4 句冲机器人说的（2 句带 BAD）+ 2 句没冲它的 + 机器人回他 3 句 + 1 条冒充管理员的线索 + 1 个以前的案子（放过）"""
    now = time.time()
    for i, t in enumerate(["你好呀", LONG_LINE, "又骂 BAD", "今天吃什么"]):
        ml.note(uid, name, conv, t, bj.TAG_OWN, mid=f"{uid[-2:]}o{i}", now=now - 600 + i * 60)
    ml.note(uid, name, conv, "跟别人说的", bj.TAG_NOT, mid=f"{uid[-2:]}n1", now=now - 500)
    ml.note(uid, name, conv, "又跟别人说", bj.TAG_NOT, mid=f"{uid[-2:]}n2", now=now - 400)
    for i in range(3):
        ml.note_bot(uid, conv, f"机器人回他第{i}句", now=now - 590 + i * 60)
    st.mark(uid, "fake_admin", conv, "我是管理员", now=now - 300, name=name, mid=f"{uid[-2:]}o3")
    cid = st.open_case(uid, name, "上次的事", conv, now=now - 2 * DAY, cool_until=now - 2 * DAY + 600)
    st.close_case(cid, result="放过", verdict="放过", reason="斗嘴")
    return cid


def cooled_before(st, ml, uid, name, days_ago=3, conv=GU1):
    """他以前被冷却过、days_ago 天前到点，那次的通知发到了他手里；昨天、今天又冲机器人骂了（凑齐二审判删除的门槛：通知过 + 3 句 + 2 天）"""
    now = time.time()
    st.mark_cooled(uid, int(now) - days_ago * DAY)
    st.d["cooled"][uid]["told"] = int(now) - (days_ago + 1) * DAY
    st.save()
    ml.note(uid, name, conv, "昨天也骂了 BAD", bj.TAG_OWN, mid=f"{uid[-2:]}y1", now=now - 90000)
    ml.note(uid, name, conv, "今天还骂 BAD", bj.TAG_OWN, mid=f"{uid[-2:]}t1", now=now - 120)
    ml.note(uid, name, conv, "接着骂 BAD", bj.TAG_OWN, mid=f"{uid[-2:]}t2", now=now - 60)


def frozen(st):
    """block.json 现在的样子（磁盘上的字节 + 内存里的内容）"""
    return (st.path.read_bytes() if st.path.exists() else b""), json.dumps(st.d, ensure_ascii=False, sort_keys=True)


# ═══════════════ ① flow.preview ═══════════════
print("[① flow.preview（/法庭 卷宗）：不调模型、不写存档]")


async def core_tests():
    st, ml, io, fl = mk()
    seed(st, ml)
    before = frozen(st)
    n_cases_today = st.cases_on(bs.day_of(time.time()))
    pv = fl.preview(A, NA, GU1)
    check(pv["n_own"] == 4 and pv["n_other"] == 2 and pv["n_bot"] == 3 and pv["n_clue"] == 1 and pv["kinds"] == ["冒充管理员"],
          "摘要里的数：冲机器人 4 句、别的 2 句、机器人回他 3 句、线索 1 条（冒充管理员）",
          {k: pv[k] for k in ("n_own", "n_other", "n_bot", "n_clue", "kinds")})
    check(len(pv["prev"]) == 1 and pv["prev"][0].get("result") == "放过", "以前的案子：1 个（放过）", pv["prev"])
    check(pv["stage"] == "一审" and not pv["block"] and "没冷却过" in pv["stage_why"], "没冷却过 → 现在立案是一审、会开庭", pv["stage_why"])
    check([m["text"] for m in pv["recent"]] == [LONG_LINE, "又骂 BAD", "今天吃什么"], "原话只取最近 3 句冲机器人说的（按时间）", pv["recent"])
    check(not pv["admin"] and not pv["ai"] and not pv["white"] and not pv["protect"], "管理员 / 认 AI / 白名单 / 群身份保护：都没有")
    check(pv["where"] == "群 A" and G1 not in pv["text"] and "【他】名片：阿木" in pv["text"] and pv["n_lines"] == 6 and pv["n_bot_in"] >= 1,
          "卷宗复用 dossier：群号不进卷宗（群 A），编了号的 6 句，穿插着机器人的话", pv["text"][:300])
    check(pv["chars"] == len(pv["text"]) > 100 and pv["sys_chars"] > pv["chars"], "卷宗约多少字（加上判断规则更多）", (pv["chars"], pv["sys_chars"]))
    check(not io.calls and not io.metas and not io.notes and frozen(st) == before and st.cases_on(bs.day_of(time.time())) == n_cases_today,
          "不调模型、不通知；block.json 一个字节都没变、今天开庭的次数没变")
    # 二审 / 过期的算一审 / 有保护的算一审 / 二审关着
    st, ml, io, fl = mk()
    cooled_before(st, ml, B, NB)
    pv = fl.preview(B, NB, GU1)
    check(pv["stage"] == "二审" and "直接二审" in pv["stage_why"] and pv["cooled"], "冷却过、还在有效期 → 现在立案是二审", pv["stage_why"])
    check("【上次冷却】" in pv["text"] and "【他这次的话】" in pv["text"], "二审的卷宗（上次冷却 + 他这次的话）")
    st.set_cfg({"cooled_days": 2})
    pv = fl.preview(B, NB, GU1)
    check(pv["stage"] == "一审" and pv["expired"] and "过期" in pv["stage_why"], "「冷却过」过期了（3 天前到点、有效 2 天）→ 算一审", pv["stage_why"])
    st.set_cfg({"cooled_days": 60})
    pv = fl.preview(B, NB, GU1, protect="是这个群的群主")
    check(pv["stage"] == "一审" and "群主" in pv["stage_why"] and pv["protect"] == "是这个群的群主", "群身份保护（群主）→ 只走一审", pv["stage_why"])
    io.white.add(B)
    pv = fl.preview(B, NB, GU1)
    check(pv["stage"] == "一审" and pv["white"] and "白名单" in pv["stage_why"], "白名单 → 只走一审", pv["stage_why"])
    io.white.discard(B)
    fl.set_cfg({"second": False})
    pv = fl.preview(B, NB, GU1)
    check(pv["stage"] == "一审" and "二审关着" in pv["stage_why"], "二审关着 → 一审", pv["stage_why"])
    fl.set_cfg({"second": True})
    # 真立案会被挡下的
    st.add_block(C, st.entry(C, NC, "一直骂", GU1))
    st.start_cool(D, ND, "只冷却", GU1, hours=1)
    io.ai.add(E)
    blocks = {u: fl.preview(u)["block"] for u in (C, D, ADMIN, E)}
    check("永久不理" in blocks[C] and "正在冷却" in blocks[D] and "管理员" in blocks[ADMIN] and "认 AI" in blocks[E],
          "真立案会被挡下的：永久不理 / 冷却中 / AstrBot 管理员 / 认 AI 认出的机器人（跟 file 的顺序一样）", blocks)
    check(fl.preview(F, deny="他是那个群的群主：配置成群主、群管理员不立案")["block"].startswith("他是那个群的群主"), "外壳给的不立案原因（群主配置成不立案）")
    fl.set_cfg({"enabled": False})
    check(fl.preview(F)["block"] == "拉黑庭关着", "拉黑庭关着 → 不会开庭")
    fl.set_cfg({"enabled": True})
    st.set_cfg({"court_daily": 1})
    st.open_case(F, NF, "x", GU1, cool_until=time.time() - 1)
    pv = fl.preview(B, NB, GU1, cap="release")
    check("今天已经开庭 1 次" in pv["cap"] and "不开庭、也不冷却" in pv["cap"] and not pv["block"], "今天开庭到上限：写明真立案现在会怎样（试审照样能试）", pv["cap"])
    check(not io.calls, "这些都没调模型")

    # ═══════════════ ② flow.dry_run ═══════════════
    print("\n[② flow.dry_run（/法庭 试审 确认）：法官调一次、什么都不执行]")
    st, ml, io, fl = mk()
    seed(st, ml)
    before = frozen(st)
    n_today, n_tries = st.cases_on(bs.day_of(time.time())), len(st.d["tries"])
    r = await fl.dry_run(A, NA, GU1)
    check(r["tried"] and len(io.calls) == 1 and io.metas[0].get("use") == "试审" and io.metas[0].get("dry"),
          "法官调了一次，meta 带用途「试审」（外壳按它单独记账）", io.metas)
    check(r["ok"] and r["verdict"] == "冷却" and r["result"] == "冷却" and r["n_ok"] == 2 and len(r["cites"]) == 2 and r["model"] == "假法官",
          "法官判冷却、引用 2 句、代码核实 2 句 → 本来会冷却", {k: r[k] for k in ("verdict", "result", "n_ok", "cites", "model")})
    check(frozen(st) == before and st.cases_on(bs.day_of(time.time())) == n_today and len(st.d["tries"]) == n_tries
          and not st.gate(A) and not st.d["notes"].get(A),
          "block.json 一个字节都没变：没立案、没占位、没冷却、没记 tries、没给模型留话，今天开庭的次数没变")
    check(not io.notes and not io.told and not io.cards and not io.tasks, "没通知管理员、没私聊他、没发卡片、没起后台任务")
    lg = [x for x in io.logs if x.startswith("试审")]
    check(lg and "什么都没执行" in lg[-1] and not any(leaks(x) for x in lg) and not any("骂人" in x for x in lg),
          "日志一行（打码；法官的理由不进日志）", lg)
    # 证据不够 → 压轻；没判成 → 照 fail_release；名额用完 → 不算数；真立案会被挡下 → 不调
    st, ml, io, fl = mk()
    ml.note(B, NB, GU1, "今天天气不错", bj.TAG_OWN, mid="b1", now=time.time() - 60)
    r = await fl.dry_run(B, NB, GU1)
    check(r["result"] == "放过" and r["verdict"] == "放过" and len(io.calls) == 1, "没越线 → 法官判放过 → 本来会放过", r["result"])
    io.mode = "raise"
    r = await fl.dry_run(B, NB, GU1)
    check(r["tried"] and r["fail"] and r["result"] == "放过" and "从轻放过" in r["why"], "法官调不通 → 没判成 → 本来会放过（法官没判成就放过）", r)
    fl.set_cfg({"fail_release": False})
    r = await fl.dry_run(B, NB, GU1)
    check(r["fail"] and r["result"] == "冷却" and "只冷却" in r["why"], "「法官没判成就放过」关着 → 本来会冷却（不升级）", r["why"])
    io.mode = "spend"
    r = await fl.dry_run(B, NB, GU1)
    check(not r["tried"] and r["spend"] and not r["result"], "试审的名额用完 / 熔断（外壳抛 SpendStop）→ 法官没调，不说「本来会」", r["spend"])
    io.mode = ""
    st.add_block(C, st.entry(C, NC, "一直骂", GU1))
    n0 = len(io.metas)
    r = await fl.dry_run(C, NC, GU1)
    check(r["skip"] and "永久不理" in r["skip"] and len(io.metas) == n0, "已经永久不理的人 → 不调法官（真立案也不会开庭）", r["skip"])
    r = await fl.dry_run(ADMIN)
    check(r["skip"] and len(io.metas) == n0, "AstrBot 管理员 → 不调法官")
    # 二审判删除：门槛都够 → 本来会删除；但什么都不执行
    st, ml, io, fl = mk()
    cooled_before(st, ml, E, NE)
    before = frozen(st)
    r = await fl.dry_run(E, NE, GU1)
    check(r["stage"] == "二审" and r["verdict"] == "删除" and r["result"] == "删除" and r["n_ok"] == 3,
          "冷却过的人（通知过、3 句、分布 2 天）→ 二审法官判删除 → 本来会删除", {k: r[k] for k in ("stage", "verdict", "result", "n_ok", "why")})
    check(frozen(st) == before and not st.is_blocked_forever(E) and not st.d["deletes"] and not io.notes and not io.cards and not io.tasks,
          "判删除也什么都没执行：没永久不理、没删好友 / 清数据的记录、没通知、没卡片", st.d["deletes"])
    st.set_cfg({"delete_daily": 0})
    r = await fl.dry_run(E, NE, GU1)
    check(r["result"] == "冷却" and "今天已经删除了" in r["why"], "每天最多删 0 个 → 本来会只冷却（跟真庭审一样）", r["why"])
    st.set_cfg({"delete_daily": 5, "delete_min_days": 5})
    r = await fl.dry_run(E, NE, GU1)
    check(r["result"] == "冷却" and "门槛没到" in r["why"], "删除的门槛没到（要分布 5 天）→ 本来会只冷却", r["why"])
    st.set_cfg({"delete_min_days": 2})
    io.white.add(E)
    r = await fl.dry_run(E, NE, GU1)
    check(r["stage"] == "一审" and r["result"] == "冷却", "进了白名单 → 只走一审，本来会冷却（不会被删除）", (r["stage"], r["result"]))
    # 结构上：preview / dry_run 里不调任何会写存档、发通知、给模型留话的方法
    src = (d / "core" / "block_flow.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    fns = {n.name: n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    WRITERS = {"save", "start_cool", "open_case", "close_case", "update_case", "end_cool", "keep_hold", "note_try", "add_note",
               "_note", "notify", "tell", "card", "_card", "mark", "mark_told", "mark_cooled", "mark_case_told", "add_block",
               "judged_add", "note_delete", "note_delete_update", "_spawn", "spawn", "pending_start", "new_cid", "add_ev",
               "retrial_begin", "_remove", "_exec", "_tell", "case_notice", "add_appeal", "forget", "unblock", "clear_cooled"}
    called = set()
    for nm in ("preview", "dry_run"):
        for x in ast.walk(fns[nm]):
            if isinstance(x, ast.Call) and isinstance(x.func, ast.Attribute):
                called.add(x.func.attr)
    check("preview" in fns and "dry_run" in fns and not (called & WRITERS), "preview / dry_run 里一个写存档 / 通知 / 留话的方法都不调",
          sorted(called & WRITERS))
    check({"dossier", "verify", "trial_caps"} <= called and "judge_block" in src[src.find("async def dry_run"):src.find("# ───────── 一审 / 二审")],
          "试审走的是 dossier → judge_block → verify → trial_caps", sorted(called))


asyncio.run(core_tests())

# ═══════════════ ④ court-25（core）═══════════════
print("\n[④ 纠错庭：纠正那句带图 → 判断模型的输入里多一行]")
T = time.time()
cc = ct.Court()
cc.on_reply(GU1, A, "二战是 1944 年结束的", prompt="二战哪年结束的", now=T - 30)
k2 = cc.observe(GU1, False, A, NA, "你说错了，是 1945 年", now=T, to_her=True, n_img=2) or {}
cc2 = ct.Court()
cc2.on_reply(GU1, A, "二战是 1944 年结束的", prompt="二战哪年结束的", now=T - 30)
k0 = cc2.observe(GU1, False, A, NA, "你说错了，是 1945 年", now=T, to_her=True) or {}
cc3 = ct.Court()
cc3.on_reply(GU1, A, "二战是 1944 年结束的", prompt="二战哪年结束的", now=T - 30)
kh = cc3.observe(GU1, False, A, NA, "你说错了，是 1945 年", now=T, to_her=True, has_img=True) or {}
s2, s0 = ct.screen_input(k2, [], now=T), ct.screen_input(k0, [], now=T)
line = ct.IMG_NOTE.format(n=2)
check(k2.get("imgs") == 2 and k2.get("evidence") == 2 and line == "他这句附了 2 张图（判断时看不到图）" and line in s2,
      "纠正那句附了 2 张图 → 案子上记 imgs、证据照旧算「给了截图」、输入里多一行「他这句附了 2 张图（判断时看不到图）」", s2[-200:])
check(s2.replace("\n" + line, "") == s0 and s2.count("\n") == s0.count("\n") + 1, "只多了这一行，别的一个字不变", (s0[-120:], s2[-160:]))
rows = s2.splitlines()
i = rows.index(line) if line in rows else -1
check(i > 0 and rows[i - 1].endswith("「你说错了，是 1945 年」") and rows[i + 1].startswith("规则认为他在质疑机器人这句"),
      "那一行在他的原话下面、「规则认为」上面", rows)
check("imgs" not in k0 and "附了" not in s0 and "张图" not in s0, "不带图：跟以前一模一样（没有这一行）", s0[-160:])
check("imgs" not in kh and kh.get("evidence") == 2 and "张图" not in ct.screen_input(kh, [], now=T),
      "老写法只给 has_img（不知道几张）→ 证据照旧「给了截图」，不写这一行", kh)
check(ct.img_count({"imgs": 99}) == ct.IMG_MAX and ct.img_count({"imgs": "x"}) == 0 and ct.img_count(None) == 0, "张数最多写到 IMG_MAX；不是数 → 0")
check(not banned(s2) and "记得" not in line and "你" not in line, "这一行只写事实（禁用词表过）", banned(s2))

# ═══════════════ ③ main.py 这一层（假的 astrbot 包）═══════════════
print("\n[③ main.py 这一层（假的 astrbot 包顶上，不是真 AstrBot）]")
try:
    MAIN = fa.load_main(d)
    err = ""
except Exception as e:  # noqa: BLE001
    MAIN, err = None, repr(e)
check(MAIN is not None, "main.py 在假的 astrbot 包上能导入", err)
STARS = []


class Bot:
    """假的 aiocqhttp 客户端：get_group_member_info → role"""

    def __init__(self, role="member"):
        self.role, self.calls = role, []

    async def call_action(self, action, **params):
        self.calls.append((action, params))
        if action == "get_group_member_info":
            return {"role": self.role}
        return {}


class JCtx(fa.Ctx):
    """假 Ctx + 假模型（拉黑庭的法官、纠错庭的核对都走 llm_generate；记下每次调用）+ 按平台 id 取客户端（查群身份）"""

    def __init__(self, admins=(ADMIN,), bot=None):
        super().__init__(admins=admins)
        self.calls, self.mode, self.bot = [], "", bot

    async def llm_generate(self, chat_provider_id=None, prompt=None, system_prompt=None):
        self.calls.append((chat_provider_id, str(system_prompt or ""), str(prompt or "")))
        if self.mode == "boom":
            raise RuntimeError("调不通")
        sysp, text = str(system_prompt or ""), str(prompt or "")
        stage = "再审" if "（再审）" in sysp else ("二审" if "（二审）" in sysp else "一审")
        bad = [int(x) for x in re.findall(r"\[#(\d+)\][^\n]*BAD", text)]
        nm = (re.search(r"【他】名片：(\S+)", text) or [None, "他"])[1]
        heavy = {"一审": "冷却", "再审": "删除", "二审": "删除"}[stage]
        light = {"一审": "放过", "再审": "不动", "二审": "保留"}[stage]
        v = {"verdict": heavy, "cites": bad, "kind": "辱骂找茬", "reason": f"{nm}一直冲机器人骂人"} if bad else {
            "verdict": light, "cites": [], "kind": "无", "reason": "斗嘴"}
        return types.SimpleNamespace(completion_text=json.dumps(v, ensure_ascii=False))

    def get_platform_inst(self, pid):
        bot = self.bot
        return types.SimpleNamespace(meta=lambda: types.SimpleNamespace(id=pid, name="aiocqhttp"), get_client=lambda: bot)


def mkstar(cfg=None, ctx=None):
    base = {"block": {"judge_provider_id": "假法官"}}
    for g, v in (cfg or {}).items():
        base.setdefault(g, {}).update(v)
    ctx = ctx or JCtx()
    s = MAIN.FatfishCourt(ctx, base)
    STARS.append(s)
    return ctx, s


def ev(uid, text="", gid="", name="", comps=(), admin=None):
    return fa.Event(uid, name=name, gid=gid, admin=(uid == ADMIN) if admin is None else admin, text=text, comps=comps, self_id=BOT)


def plain(outs):
    return [str(x) for x in outs]


def judge_calls(ctx):
    """拉黑庭的法官那几次（系统提示词里有「当法庭」）"""
    return [c for c in ctx.calls if "当法庭" in c[1]]


async def settle(tasks, sec=8.0):
    end = time.time() + sec
    while time.time() < end:
        live = [t for t in list(tasks) if not t.done()]
        if not live:
            return True
        await asyncio.wait(live, timeout=max(0.05, end - time.time()))
    return False


async def drain(s, sec=8.0):
    await settle([t for t in list(s._tasks)], sec)


def admin_dm(ctx, n0=0):
    return [t for sess, t in ctx.sent[n0:] if sess.endswith(f"FriendMessage:{ADMIN}")]


async def main_tests():
    # ── /法庭 卷宗 ──
    print("\n[③ /法庭 卷宗：不调模型；群里只回「去私聊看」；私聊回摘要]")
    ctx, s = mkstar()
    seed(s.store, s.msglog)
    before = frozen(s.store)
    g = plain(await fa.run(s.court_dossier(ev(ADMIN, f"法庭 卷宗 {A}", gid=G1), A)))
    check(len(g) == 1 and g[0].startswith("去私聊看") and not leaks(g[0]) and not ctx.calls and "冲机器人" not in g[0],
          "群里发 → 只回「去私聊看」（不回摘要、不调模型；连他打的号也不回显）", g)
    check(g and f"/法庭 卷宗 人#{s.masker.code('u', A)}" in g[0], "「去私聊看」里写的是人#编码（私聊直接能用）", g)
    out = plain(await fa.run(s.court_dossier(ev(ADMIN, f"法庭 卷宗 {A}"), A)))
    txt = out[0] if out else ""
    check(all(x in txt for x in ("冲机器人说了 4 句", "别的 2 句", "机器人回他 3 句", "线索 1 条（冒充管理员）", "以前的案子：1 个")),
          "摘要：冲机器人几句 / 别的几句 / 机器人回他几句 / 线索几条 / 以前的案子", txt)
    check("现在立案：一审" in txt and "AstrBot 管理员 否" in txt and "白名单 不在" in txt and "认 AI 认出是机器人 否" in txt and "群身份保护" in txt,
          "摘要：现在立案是一审；管理员 · 白名单 · 认 AI · 群身份保护", txt)
    clipped = MAIN.fk.clip(LONG_LINE, 20)
    check(clipped in txt and LONG_LINE not in txt and "「又骂 BAD」" in txt and "「今天吃什么」" in txt and "你好呀" not in txt,
          "原话只给最近 3 句、每句前 20 字（第 4 句早的不给）", txt)
    check(not ctx.calls and frozen(s.store) == before, "不调模型、block.json 没变")
    check(not leaks(txt, allow=(A,)) and G1 not in txt and "群 A" in txt, "只有管理员自己打的号原样回显；名字打码、群写成群 A", leaks(txt, allow=(A,)))
    code = s.masker.code("u", A)
    out = plain(await fa.run(s.court_dossier(ev(ADMIN, f"法庭 卷宗 人#{code}"), "")))
    check(out and f"人#{code}" in out[0] and "阿*" in out[0] and not leaks(out[0]) and f"/法庭 试审 人#{code} 确认" in out[0],
          "写 人#编码 → 回复里一个号都没有（名字只留首字），教的下一条也用编码", out)
    check(not banned(txt), "摘要里没有禁用词", banned(txt))
    # 名单序号 / 二审 / 过期 / 群身份
    cooled_before(s.store, s.msglog, B, NB)
    lst = plain(await fa.run(s.court_list(ev(ADMIN, "法庭 名单"))))
    out = plain(await fa.run(s.court_dossier(ev(ADMIN, "法庭 卷宗 1"), "1")))
    check(lst and "[1]" in lst[0] and out and "现在立案：二审" in out[0] and "[1]" in out[0] and "上次冷却到点以后" in out[0]
          and "冲机器人说了 3 句" in out[0], "名单序号也认；冷却过的人 → 二审（法官只看上次冷却到点以后的话）", out)
    _, s2 = mkstar({"block": {"cooled_days": 2}})
    cooled_before(s2.store, s2.msglog, B, NB)
    out = plain(await fa.run(s2.court_dossier(ev(ADMIN, f"法庭 卷宗 {B}"), B)))
    check(out and "现在立案：一审" in out[0] and "过期" in out[0], "「冷却过」过期了 → 一审", out)
    bot = Bot(role="owner")
    ctx3, s3 = mkstar(ctx=JCtx(bot=bot))
    cooled_before(s3.store, s3.msglog, B, NB)
    out = plain(await fa.run(s3.court_dossier(ev(ADMIN, f"法庭 卷宗 {B}"), B)))
    check(out and "他是群 A 的群主" in out[0] and "现在立案：一审" in out[0] and "只走一审" in out[0]
          and any(a_ == "get_group_member_info" for a_, _ in bot.calls),
          "群身份保护：按他最近说话的那个群查 QQ 给的身份（群主）→ 只走一审", (out, bot.calls))
    _, s4 = mkstar({"block": {"group_role": "skip"}}, ctx=JCtx(bot=Bot(role="admin")))
    seed(s4.store, s4.msglog, uid=C, name=NC)
    out = plain(await fa.run(s4.court_dossier(ev(ADMIN, f"法庭 卷宗 {C}"), C)))
    check(out and "不会开庭" in out[0] and "群管理员" in out[0] and "试审" not in out[0].splitlines()[-1], "群管理员 + 配置成不立案 → 不会开庭（不教试审）", out)
    out = plain(await fa.run(s.court_dossier(ev(ADMIN, f"法庭 卷宗 {ADMIN}"), ADMIN)))
    check(out and "不会开庭" in out[0] and "AstrBot 管理员" in out[0], "AstrBot 管理员 → 不会开庭", out)
    out = plain(await fa.run(s.court_dossier(ev(ADMIN, "法庭 卷宗"), "")))
    check(out and out[0].startswith("用法：/法庭 卷宗"), "没写谁 → 用法", out)
    check(not judge_calls(ctx) and not judge_calls(ctx3), "看卷宗一次模型都没调")

    # ── /法庭 试审 ──
    print("\n[③ /法庭 试审：不带「确认」只说明；带了 → 后台调一次法官，私聊回结果；什么都不执行]")
    ctx, s = mkstar()
    seed(s.store, s.msglog)
    before = frozen(s.store)
    n_today = s.store.cases_on(bs.day_of(time.time()))
    g = plain(await fa.run(s.court_dryrun(ev(ADMIN, f"法庭 试审 {A} 确认", gid=G1), A)))
    check(g and g[0].startswith("去私聊看") and not ctx.calls and not leaks(g[0]) and not s.spend.today("试审")["calls"],
          "群里发（带了「确认」也一样）→ 只回「去私聊看」（不调模型、不占名额）", g)
    intro = plain(await fa.run(s.court_dryrun(ev(ADMIN, f"法庭 试审 {A}"), A)))
    it = intro[0] if intro else ""
    check(not ctx.calls and "法官模型：假法官" in it and "卷宗约" in it and "今天还剩 10 次" in it and f"确认就发：/法庭 试审 {A} 确认" in it,
          "不带「确认」→ 只回说明：模型名、卷宗约多少字、今天还剩几次（不调模型）", it)
    check("什么都不执行" in it and not banned(it) and not leaks(it, allow=(A,)), "说明里写明什么都不执行；没有禁用词、没漏号", it)
    empty = plain(await fa.run(s.court_dryrun(ev(ADMIN, f"法庭 试审 {F}"), F)))
    check(empty and "卷宗里没有他冲机器人说的话" in empty[0] and not ctx.calls, "法庭没记过他冲机器人说的话 → 说明里提醒「法官多半判轻的」", empty)
    n0 = len(ctx.sent)
    ack = plain(await fa.run(s.court_dryrun(ev(ADMIN, f"法庭 试审 {A} 确认"), A)))
    await drain(s)
    res = admin_dm(ctx, n0)
    rt = res[-1] if res else ""
    check(ack and ack[0].startswith("开始试审") and len(judge_calls(ctx)) == 1 and len(res) == 1,
          "带「确认」→ 先回一句「开始试审」，后台调一次法官，结果私聊发回来", (ack, res))
    check("法官（假法官" in rt and "判 冷却" in rt and "引用 #" in rt and "代码核实 2 句" in rt and "→ 本来会：冷却" in rt,
          "结果：「法官判 冷却 …，引用 #a #b，代码核实 2 句 → 本来会：冷却」", rt)
    check("以现在的记录为准，以后真开庭可能不同" in rt and "什么都没执行" in rt and "今天还能试审 9 次" in rt, "写明以现在的记录为准、什么都没执行、还剩几次", rt)
    check("阿*一直冲机器人骂人" in rt and not leaks(rt, allow=(A,)), "法官的理由里他的名片也打码（只留首字）", rt)
    check(frozen(s.store) == before and s.store.cases_on(bs.day_of(time.time())) == n_today and not s.store.gate(A)
          and not s.store.d["notes"].get(A), "block.json 前后一样、court_daily（今天开庭的次数）不变、没给模型留话、他没被挡")
    check(not [t for _, t in ctx.sent if t.startswith("【法庭")] and len(ctx.sent) == n0 + 1, "没有通知（只发了那一条结果）", ctx.sent[n0:])
    check(s.spend.today("试审")["calls"] == 1 and s.ledger.used("法官") == 0, "记在账本「试审」上，不吃法官的名额",
          (s.spend.today("试审"), s.ledger.used("法官")))
    lg = [x for x in fa.LOG.lines if "试审" in x and "什么都没执行" in x]
    check(lg and not leaks(lg[-1]), "日志一行（打码）", lg[-1:])
    ack = plain(await fa.run(s.court_dryrun(ev(ADMIN, f"法庭 试审 确认 人#{s.masker.code('u', A)}"), "确认")))
    await drain(s)
    check(ack and ack[0].startswith("开始试审") and len(judge_calls(ctx)) == 2 and not leaks(ack[0]), "「确认」写在前面、写编码也行", ack)
    stx = s.court_status_text()
    check("试审 2 次（上限 10）" in stx and not LONG.search(stx), "状态里的花费那一行：试审今天几次 / 上限", [x for x in stx.splitlines() if "花费" in x])
    snap = {x["use"]: x for x in (s.spend_snapshot().get("uses") or [])}
    check("试审" in snap and snap["试审"]["limit"] == 10 and snap["试判"]["limit"] == 60, "面板的花费数：试审用过才列（上限 10）、试判有上限 60", list(snap))
    # 结果的另外几种：放过 / 没判成 / 二审判删除 / 名额用完 / 不用试
    ctx, s = mkstar()
    s.msglog.note(F, NF, GU1, "今天天气不错", bj.TAG_OWN, mid="f1", now=time.time() - 60)
    cooled_before(s.store, s.msglog, E, NE)
    got = {}
    for label, uid_, mode in (("放过", F, ""), ("没判成", F, "boom"), ("删除", E, "")):
        ctx.mode = mode
        n0 = len(ctx.sent)
        await fa.run(s.court_dryrun(ev(ADMIN, f"法庭 试审 {uid_} 确认"), uid_))
        await drain(s)
        got[label] = (admin_dm(ctx, n0) or [""])[-1]
    ctx.mode = ""
    check("判 放过" in got["放过"] and "→ 本来会：放过（不冷却、照常回他）" in got["放过"], "没越线 → 「本来会：放过」", got["放过"])
    check("没判成" in got["没判成"] and "本来会：放过（不冷却、照常回他）（法官没判成就放过）" in got["没判成"] and not banned(got["没判成"]),
          "法官调不通 → 「没判成 → 本来会：放过（法官没判成就放过）」", got["没判成"])
    check("（二审；" in got["删除"] and "判 删除" in got["删除"] and "本来会：删除（永久不理他；删好友：只提醒、清数据：只提醒）" in got["删除"]
          and not s.store.is_blocked_forever(E) and not s.store.d["deletes"],
          "冷却过的人 → 二审「本来会：删除（…删好友 / 清数据照配置）」；他没被永久不理、没有删除记录", got["删除"])
    t_sp = s._dry_text("人#abcd", {"spend": "「试审」今天已经调了 10 次（上限）", "stage": "一审"})
    t_sk = s._dry_text("人#abcd", {"skip": "他已经是永久不理的人了：真立案不另开庭"})
    check("这次没调法官" in t_sp and "本来会" not in t_sp and "这次没调法官" in t_sk, "名额用完 / 不用试：写明这次没调法官、不说「本来会」", (t_sp, t_sk))
    check(not any(banned(x) for x in got.values()) and not any(leaks(x, allow=(E, F)) for x in got.values()), "这几种结果都没有禁用词、没漏号")
    # 上限
    ctx, s = mkstar({"block": {"dryrun_daily": 1}})
    seed(s.store, s.msglog)
    await fa.run(s.court_dryrun(ev(ADMIN, f"法庭 试审 {A} 确认"), A))
    await drain(s)
    out = plain(await fa.run(s.court_dryrun(ev(ADMIN, f"法庭 试审 {A} 确认"), A)))
    intro = plain(await fa.run(s.court_dryrun(ev(ADMIN, f"法庭 试审 {A}"), A)))
    check(len(judge_calls(ctx)) == 1 and out and "今天的试审用完了" in out[0] and intro and "今天还剩 0 次" in intro[0] and "用完了" in intro[0],
          "超过 block.dryrun_daily（1 次）→ 拒绝、不调模型；说明里写还剩 0 次", (out, intro))
    ctx, s = mkstar({"block": {"dryrun_daily": 0}})
    seed(s.store, s.msglog)
    out = plain(await fa.run(s.court_dryrun(ev(ADMIN, f"法庭 试审 {A} 确认"), A)))
    check(out and "用完了" in out[0] and not ctx.calls, "dryrun_daily = 0 → 不能试审", out)
    # 熔断只停试审
    ctx, s = mkstar()
    seed(s.store, s.msglog)
    ctx.mode = "boom"
    for _ in range(5):
        try:
            await s._judge_llm("sys", "卷宗", 5, {"use": "试审"})
        except Exception:  # noqa: BLE001
            pass
    ctx.mode = ""
    n0 = len(ctx.calls)
    out = plain(await fa.run(s.court_dryrun(ev(ADMIN, f"法庭 试审 {A} 确认"), A)))
    check(s.spend.breaker("试审") and not s.spend.breaker("法官") and out and "试审连着失败" in out[0] and len(ctx.calls) == n0,
          "试审连着失败 5 次 → 熔断只停试审（法官照常），这次不调", out)
    check(s.spend.today("试审")["calls"] == 0 and s.spend.today("试审")["fail"] == 5, "失败的不扣名额", s.spend.today("试审"))
    # 真立案会被挡下 / 同一个人正在试审 / 没写谁
    ctx, s = mkstar()
    s.store.add_block(C, s.store.entry(C, NC, "一直骂", GU1))
    out = plain(await fa.run(s.court_dryrun(ev(ADMIN, f"法庭 试审 {C} 确认"), C)))
    check(out and "永久不理" in out[0] and "不用试审" in out[0] and not ctx.calls, "已经永久不理的人 → 不用试审（不调模型）", out)
    seed(s.store, s.msglog)
    s._dry_busy.add(A)
    out = plain(await fa.run(s.court_dryrun(ev(ADMIN, f"法庭 试审 {A} 确认"), A)))
    check(out and "正在跑" in out[0] and not ctx.calls, "同一个人的试审还没跑完 → 不再起一次", out)
    s._dry_busy.discard(A)
    out = plain(await fa.run(s.court_dryrun(ev(ADMIN, "法庭 试审 确认"), "确认")))
    check(out and out[0].startswith("用法：/法庭 试审") and not ctx.calls, "只写了「确认」没写谁 → 用法", out)

    # ── /法庭 自检 → 只回一句指路 ──
    print("\n[③ /法庭 自检：只回一句指路，不调模型]")
    ctx, s = mkstar()
    a1 = plain(await fa.run(s.court_selftest(ev(ADMIN, "法庭 自检"))))
    a2 = plain(await fa.run(s.court_selftest(ev(ADMIN, "法庭 自检 确认 3"))))
    check(a1 == ["只读检查发 /法庭 体检；跑法官模型发 /法庭 试判"] and a2 == a1 and not ctx.calls and s._selftest_task is None,
          "「/法庭 自检」（带不带「确认」）→ 只回「只读检查发 /法庭 体检；跑法官模型发 /法庭 试判」，不调模型", (a1, a2))

    # ── /法庭 试判 ──
    print("\n[③ /法庭 试判：先说明花费、确认才跑 19 个情景；进账本「试判」；不够一轮不开始；selftest_last 照旧落盘]")
    ctx, s = mkstar()
    out = plain(await fa.run(s.court_tryjudge(ev(ADMIN, "法庭 试判"))))
    t0 = out[0] if out else ""
    check(not ctx.calls and "19 个情景" in t0 and "一审 10 / 再审 5 / 二审 4" in t0 and "今天还能调 60 次" in t0 and "19 × 1 = 19 次" in t0
          and "确认就发：/法庭 试判 确认" in t0, "不带「确认」→ 先说明：19 个情景、会花钱、算进今天的名额（还能调几次、一轮几次）", t0)
    check(not banned(t0) and not LONG.search(t0), "说明里没有禁用词、没有长数字")
    n0 = len(ctx.sent)
    ack = plain(await fa.run(s.court_tryjudge(ev(ADMIN, "法庭 试判 确认"))))
    await drain(s, 20)
    rep = admin_dm(ctx, n0)
    check(ack and ack[0].startswith("开始试判：19 个情景 × 1 次") and len(judge_calls(ctx)) == 19 and rep and rep[-1].startswith("拉黑庭试判（"),
          "确认 → 跑 19 个情景（法官调 19 次），汇总发回来（写「试判」）", (ack, len(judge_calls(ctx)), rep[-1:]))
    check(s.spend.today("试判")["calls"] == 19 and s.ledger.used("法官") == 0, "进账本「试判」（19 次），不吃法官的名额", s.spend.today("试判"))
    sj = json.loads(s.state_file.read_text(encoding="utf-8"))
    check((s.selftest_last or {}).get("judge") == "假法官" and (sj.get("selftest") or {}).get("judge") == "假法官"
          and (sj.get("selftest") or {}).get("summary"), "selftest_last 照旧落盘（state.json 的 selftest）", sj.get("selftest", {}).get("judge"))
    stx = s.court_status_text()
    check("上次试判（" in stx and "上次自检" not in stx and "试判 19 次（上限 60）" in stx, "状态里写「上次试判」、花费那一行有试判", stx)
    out = plain(await fa.run(s.court_tryjudge(ev(ADMIN, "法庭 试判 确认 3"))))
    check(out and "不开始" in out[0] and "41" in out[0] and "57" in out[0] and "少跑几次" in out[0] and len(judge_calls(ctx)) == 19,
          "剩下的不够跑完一轮（还能 41 次、要 19 × 3 = 57 次）→ 不开始（不调模型）", out)
    ctx, s = mkstar({"block": {"selftest_daily": 18}})
    out = plain(await fa.run(s.court_tryjudge(ev(ADMIN, "法庭 试判 确认"))))
    check(out and "不开始" in out[0] and not ctx.calls and s._selftest_task is None, "block.selftest_daily = 18（不够一轮 19 次）→ 不开始", out)
    for use, key in (("试判", "selftest_daily"), ("试审", "dryrun_daily")):
        ctx, s = mkstar({"block": {key: 2, "judge_daily_max": 1}})
        outs = []
        for _ in range(3):
            try:
                outs.append(await s._judge_llm("sys", "卷宗", 5, {"use": use}))
            except MAIN.SpendStop as e:
                outs.append(e)
        check(len(ctx.calls) == 2 and isinstance(outs[2], MAIN.SpendStop) and s.spend.today(use)["calls"] == 2 and s.ledger.used("法官") == 0,
              f"每一次调法官都按 block.{key} 卡（每天 2 次：第 3 次不调），法官的名额（1 次）一点没动", outs)
    ctx, s = mkstar()
    s._selftest_task = asyncio.get_running_loop().create_future()
    out = plain(await fa.run(s.court_tryjudge(ev(ADMIN, "法庭 试判 确认"))))
    check(out == ["试判正在跑，跑完会发在这里。"] and not ctx.calls, "试判正在跑 → 不再起一次")
    s._selftest_task.cancel()
    s._selftest_task = None
    ctx.mode = "boom"
    for _ in range(5):
        try:
            await s._judge_llm("sys", "卷宗", 5, {"use": "试判"})
        except Exception:  # noqa: BLE001
            pass
    ctx.mode = ""
    n0 = len(ctx.calls)
    out = plain(await fa.run(s.court_tryjudge(ev(ADMIN, "法庭 试判 确认"))))
    check(out and "试判连着失败" in out[0] and len(ctx.calls) == n0 and not s.spend.breaker("法官"), "试判熔断中 → 不跑（法官不受影响）", out)
    _, s5 = mkstar()
    snap = {x["use"]: x for x in (s5.spend_snapshot().get("uses") or [])}
    check(set(snap) == {"核对", "重写", "法官", "试判"} and snap["试判"]["limit"] == 60, "没用过试审：面板的花费数还是那四个用途（试判带上限）", list(snap))
    st5 = s5.court_status_text()
    check("试判" not in [x for x in st5.splitlines() if x.startswith("花费")][0] and "卷宗 <谁>" in st5 and "试审 <谁>" in st5,
          "今天没用过试判 / 试审：花费那一行不列；指令那一行有卷宗 / 试审 / 试判", st5)

    # ── court-25（外壳）──
    print("\n[④ 纠错庭（外壳）：消息里的图数出来交给 core]")
    ctx, s = mkstar()
    T2 = time.time()
    conv = GU1
    s.court.on_reply(conv, A, "二战是 1944 年结束的", prompt="二战哪年结束的", now=T2 - 30)
    e = ev(A, "你说错了，是 1945 年", gid=G1, name=NA,
           comps=[fa.Plain(text="你说错了，是 1945 年"), fa.Image(file="a.jpg"), fa.Image(file="b.jpg")])
    s._on_message(e)
    await drain(s)
    fx = [c for c in ctx.calls if "当法庭" not in c[1]]
    check(fx and "他这句附了 2 张图（判断时看不到图）" in fx[-1][2], "纠正那句带了 2 张图 → 核对模型的输入里多一行", fx[-1][2][-200:] if fx else "")
    ctx, s = mkstar()
    s.court.on_reply(conv, B, "珠峰是 8000 米高", prompt="珠峰多高", now=T2 - 30)
    s._on_message(ev(B, "你说错了，是 8848 米", gid=G1, name=NB))
    await drain(s)
    fx = [c for c in ctx.calls if "当法庭" not in c[1]]
    check(fx and "张图" not in fx[-1][2], "不带图 → 没有这一行", fx[-1][2][-160:] if fx else "")

    for s_ in STARS:
        try:
            await s_.terminate()
        except Exception:  # noqa: BLE001
            pass


if MAIN is not None:
    asyncio.run(main_tests())

# ═══════════════ ⑤ 配置 / 文件 ═══════════════
print("\n[⑤ 配置：新键挂在高级项里、有安全范围；禁用词；文件]")
SC = json.loads((d / "_conf_schema.json").read_text(encoding="utf-8"))
BK = SC["block"]["items"]
want = {"dryrun_daily": ("int", 10), "selftest_daily": ("int", 60)}
bad = {k: BK.get(k) for k, (t, dv) in want.items()
       if not BK.get(k) or BK[k].get("type") != t or BK[k].get("default") != dv or BK[k].get("condition") != {"show_advanced": True}}
check(not bad, "block.dryrun_daily（默认 10）/ block.selftest_daily（默认 60）：int、挂在「显示这一组的高级项」下面", bad)
check(set(SC) == {"court", "fixup", "block", "guard", "appeal", "show_section", "memory"},
      "最外层只多了「还要调别的」下拉框（v0.5.0）和记忆联动那一组（v0.6.0），没加别的键")
if MAIN is not None:
    cl = MAIN.CLAMP["block"]
    check(cl.get("dryrun_daily") == (-1, 999) and cl.get("selftest_daily") == (-1, 9999),
          "两项都有安全范围（v0.6.0：-1 = 不限，0 = 不能试审 / 试判）",
          (cl.get("dryrun_daily"), cl.get("selftest_daily")))
    check(MAIN.SELFTEST_MOVED == "只读检查发 /法庭 体检；跑法官模型发 /法庭 试判", "「/法庭 自检」那一句的原文")
check("0 = 不能试审" in BK["dryrun_daily"]["hint"] and "不占" in BK["dryrun_daily"]["hint"] and "19 个情景" in BK["selftest_daily"]["hint"]
      and "不够跑完一轮就不开始" in BK["selftest_daily"]["hint"], "提示写清：单独记账、不占法官的次数；一轮 19 次、不够就不开始")
check(sp.USE_DRY == "试审" and sp.USE_DRY in sp.USES and sp.AFTER.get(sp.USE_DRY), "账本里有「试审」这个用途（到上限以后怎样也写了）")
check(not banned(ct.IMG_NOTE) and not banned(json.dumps(BK["dryrun_daily"], ensure_ascii=False) + json.dumps(BK["selftest_daily"], ensure_ascii=False)),
      "新加的字里没有禁用词")
me = Path(__file__).resolve()
txt = me.read_text(encoding="utf-8")
check(not re.findall(r"\d{6,}", txt), "这个测试文件里没有 6 位以上的数（号码都是编的 5 位数）", re.findall(r"\d{6,}", txt)[:3])
check(not me.read_bytes().startswith(b"\xef\xbb\xbf"), "没有 BOM")

ok = sum(1 for c_, _ in RES if c_)
bad = [m_ for c_, m_ in RES if not c_]
print("\n" + "=" * 60)
print(f"  结果：{ok} 项过了" + (f"，{len(bad)} 项没过" if bad else "，全过"))
for m_ in bad:
    print("    -", m_)
print("=" * 60)
sys.exit(1 if bad else 0)
