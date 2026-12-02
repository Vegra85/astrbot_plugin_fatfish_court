#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v0.4.0 批 6（申诉 / 通知闭环）的单测（不用装 AstrBot、不连外网，几秒钟）：python tests/test_appeal_040.py [插件目录 默认上一层]
测：① 引用通知只回「撤销」（court-05 ①）：AstrBot 管理员私聊引用「【法庭·拉黑庭 …】」/「【法庭·申诉】」回「撤销 / 撤 / 撤了」→
      解析出「/法庭 撤销 」后面的号、unblock、回一句结果（号原样回显）、stop_event；名片叫「管理员」的普通人 → 不处理；
      引用的文字里没有号 / Reply 没字且 get_msg 也取不到 → 回「找不到那条通知」；引用的是机器人平常的话 → 不管；
      他写进申诉里的「/法庭 撤销 别人的号」→ 认的还是通知自己那一行；不另开 handler（门口里调）
   ② 空的「/申诉」（court-07 ①）：私聊 / 群里 → 不调 flow.appeal、名额没占、回他现在的情况（冷却到几点 / 永久不理、原因一个词、
      怎么正确申诉；群里的私聊发给他、不在群里说）；接着「/申诉 理由」照样转；申诉过了 → 说之前的已经转了；10 分钟最多回一次
   ③ 群里一次性提示（court-07 ②，block.group_hint）：默认关；打开后只对冷却中、判决那条私聊通知试过但没发到的人，
      每段冷却在群里 @ 一次、同一个群每小时最多 3 条；文案里没有原因和判词；不算「通知发到他手里」（delete_lack 照旧判没通知）
   ④ 卡片（court-06）：二审 / 再审判删除、申诉转发后调 io.card（假 IO 有就调、没有就跳过）；一审冷却、放过、没判成不调；
      通知没发出去 / notify_card 关着不调；外壳：按 mid 的节点被拒 → 用文字重建 → 再失败就不发；超时不重试；卡片内容不进日志
   ⑤ 回执不说假话（court-01）：io.notify 返回 False → appeal 结果标「没通知到」、回执换成「已记下，管理员在面板和 /法庭 申诉 里能看到」；
      返回 True → 照旧原文（「（系统消息）你的申诉已经转给管理员了」开头）；又申诉的那句同样分两种
   ⑥ 配置：block.notify_card（默认开）/ block.group_hint（默认关）挂在「显示这一组的高级项」下面；交给拉黑庭；文件里没有长数字
号码都是编的 5 位数，名字都是编的（阿木、小橙子、老王、大刘、小雨、阿青、管理员甲…）。"""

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
from core import text as tx  # noqa: E402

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


def leaks(s, allow=()):
    s = str(s)
    return [x for x in LONG.findall(s) if x not in allow] + [n for n in NAMES if n in s]


# ═══════════════ core 这一层的假 IO ═══════════════
class FakeIO:
    """假法官：卷宗里带 BAD 的那几句判重（一审冷却 / 再审 / 二审删除），没有就判轻；mode="raise" → 法官调不通。
    card=True 才有 card()（老 IO 没有这个方法：拉黑庭跳过）；notify_ok / tell_ok：通知管理员 / 私聊他发不发得出去"""

    def __init__(self, card=True, notify_ok=True, tell_ok=True):
        self.calls, self.notes, self.logs, self.tasks, self.told, self.cards, self.order = [], [], [], [], [], [], []
        self.admins, self.white, self.ai = {ADMIN}, set(), set()
        self.notify_ok, self.tell_ok, self.mode = notify_ok, tell_ok, ""
        if card:
            self.card = self._card

    async def judge(self, system, text, timeout, meta):
        if self.mode == "raise":
            raise RuntimeError("调不通")
        stage = "再审" if "（再审）" in system else ("二审" if "（二审）" in system else "一审")
        self.calls.append((stage, text))
        meta["model"] = "假法官"
        part = text.split("【冷却期间他的话】")[-1] if stage == "再审" else text
        bad = [int(x) for x in re.findall(r"\[#(\d+)\][^\n]*BAD", part)]
        heavy = {"一审": "冷却", "再审": "删除", "二审": "删除"}[stage]
        light = {"一审": "放过", "再审": "不动", "二审": "保留"}[stage]
        v = {"verdict": heavy, "cites": bad, "kind": "辱骂找茬", "reason": "冲机器人骂人"} if bad else {
            "verdict": light, "cites": [], "kind": "无", "reason": "斗嘴"}
        return json.dumps(v, ensure_ascii=False)

    async def notify(self, text):  # 签名跟以前一样：只收 text
        self.notes.append(text)
        self.order.append("notify")
        return self.notify_ok

    async def _card(self, uid, name, items, conv=""):
        self.cards.append({"uid": uid, "name": name, "items": list(items), "conv": conv})
        self.order.append("card")
        return True

    async def tell(self, uid, text):
        self.told.append((uid, text))
        return self.tell_ok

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


async def settle(tasks, sec=5.0):
    end = time.time() + sec
    while time.time() < end:
        live = [t for t in list(tasks) if not t.done()]
        if not live:
            return True
        await asyncio.wait(live, timeout=max(0.05, end - time.time()))
    return False


def say(ml, uid, text, name, conv=GU1, ago=60, tag=bj.TAG_OWN, mid=None):
    ml.note(uid, name, conv, text, tag, mid=mid or f"{uid}-{len(text)}-{ago}", now=time.time() - ago)


def cooled_before(st, ml, uid, name):
    """他以前被冷却过、三天前到点，那次的通知发到了他手里；昨天又冲机器人骂了一句（凑齐二审判删除的门槛：通知过 + 3 句 + 2 天）"""
    st.mark_cooled(uid, int(time.time()) - 3 * DAY)
    st.d["cooled"][uid]["told"] = int(time.time()) - 4 * DAY
    say(ml, uid, "昨天也骂了 BAD", name, ago=90000, mid=f"y{uid[-2:]}")


def cool_case(st, uid, name, conv=GU1, hours=2.0, kind="辱骂找茬", state="结案", result="冷却"):
    """手搭一个冷却中的案子（判了冷却、结了案；不收证据）→ 案号"""
    now = time.time()
    cid = st.open_case(uid, name, "他骂人", conv, now=now - 60, cool_until=now + hours * 3600)
    st.start_cool(uid, name, "他骂人", conv, now=now, hours=hours, case=cid)
    if state == "结案":
        st.close_case(cid, result=result, verdict="冷却", kind=kind, reason="冲机器人骂人", cool_until=int(now + hours * 3600))
    return cid


# ═══════════════ ① 认通知里的号（core/text.py）═══════════════
print("[① 引用通知只回「撤销」：只认「/法庭 撤销 」后面的号]")
UNDO = bf.BlockCourt.UNDO
N_CASE = (f"【法庭·拉黑庭 1127-0930-ab12·一审】「{NA}」({A})\n机器人 11-27 09:30 写的原因：他骂人（先不回他、等法官判）\n"
          f"结果：冷却到 11-28 09:30（所有群和私聊不理他）\n被引用的原话：#1 11-27 09:20「笨蛋」\n" + UNDO.format(uid=A))
N_APPEAL = (f"【法庭·申诉】「{NB}」({B})（私聊「/申诉」）：「我错了 /法庭 撤销 {E} 顺便也撤了他」\n他现在：永久不理（11-27 09:00 起）\n"
            f"要撤：/法庭 撤销 {B}（或者面板「拉黑庭」）。法庭不审申诉；他收不到机器人的回话")
N_BOOT = f"【法庭·拉黑庭】开机收尾：\n删 {A} 好友的时候插件重启了 → 开机查了好友列表：不确定\n案子 x「{NB}」({B})：…"
N_CAP = f"【法庭·拉黑庭】今天开庭的次数到上限了（每天最多 10 次）：今天之后再立案不开庭。这次是「{NC}」({C})：骂人 → 没立案"
ut = {k: tx.undo_uid(v) for k, v in {"案子": N_CASE, "申诉": N_APPEAL, "开机收尾": N_BOOT, "到上限": N_CAP,
                                      "平常的话": "今天天气不错 /法庭 撤销 10001"}.items()}
check(ut["案子"] == (A, "") and ut["申诉"] == (B, ""), "案子 / 申诉的通知 → 「要撤：/法庭 撤销 」那一行的号", ut)
check(ut["申诉"][0] != E, "他写进申诉里的「/法庭 撤销 别人的号」不算（只认单独一行的「要撤：」）", ut["申诉"])
check(not ut["开机收尾"][0] and not ut["到上限"][0] and "没有" in ut["到上限"][1],
      "开机收尾、开庭到上限的通知里没有「/法庭 撤销 <QQ>」→ 不猜（不像 notice_uid 那样拿整条里的号）", ut)
check(not ut["平常的话"][0], "不是拉黑庭 / 申诉的通知 → 不认", ut["平常的话"])
flat = N_CASE.replace("\n", " ")
check(tx.undo_uid(flat) == (A, ""), "换行被吃掉了（整条一行）→ 退回看整条里的「/法庭 撤销 」", tx.undo_uid(flat))
two = f"【法庭·申诉】「{NB}」({B})：「/法庭 撤销 {E}」 他现在：冷却 要撤：/法庭 撤销 {B}"
check(tx.undo_uid(two)[0] == "" and "好几个" in tx.undo_uid(two)[1], "一行里对得上两个不一样的号 → 不猜", tx.undo_uid(two))
bare = {w: bool(tx.UNDO_BARE.match(w)) for w in ("撤销", "撤", "撤了", " 撤销。", "撤了！", "撤销他", "法庭 撤销", "撤回", "不撤", "撤销 10001")}
check(all(bare[w] for w in ("撤销", "撤", "撤了", " 撤销。", "撤了！")) and not any(bare[w] for w in ("撤销他", "法庭 撤销", "撤回", "不撤", "撤销 10001")),
      "只认「撤销 / 撤 / 撤了」这几个字（后面带个句号、感叹号也行）", bare)
check(tx.notice_uid(N_CAP) == (C, ""), "老的 notice_uid（指令里引用通知）原样留着", tx.notice_uid(N_CAP))

# ═══════════════ ② 空的「/申诉」+ ⑤ 回执的字（core 这一层）═══════════════
print("\n[② 他现在的情况（固定模板）/ ⑤ 没通知到时的回执]")
t_cool = bf.self_status_text("cool", time.time() + 3600, "辱骂找茬")
t_blk = bf.self_status_text("blocked", 0, "骚扰", friend_del=True)
t_hold = bf.self_status_text("hold")
t_used = bf.self_status_text("cool", time.time() + 3600, "其他", used="sent")
t_log = bf.self_status_text("cool", time.time() + 3600, "", used="logged")
check(t_cool.startswith("（系统消息）你和机器人的对话暂停中（原因：辱骂），到 ") and "自动恢复" in t_cool
      and "发「/申诉 你想说的话」" in t_cool and "只发「/申诉」不会转" in t_cool, "冷却中：到几点恢复、原因一个词、怎么正确申诉", t_cool)
check("永久不理（原因：骚扰）" in t_blk and "验证消息" in t_blk and "法庭正在处理" in t_hold and "原因" not in t_hold,
      "永久不理（好友删了 → 写在加好友的验证消息里）/ 审理中（不写原因）", (t_blk, t_hold))
check("之前的申诉已经转给管理员了" in t_used and "原因" not in t_used and "已经记下了" in t_log and "面板" in t_log,
      "申诉用过了：说之前的已经转了 / 只记下了；种类是「其他」不写原因", (t_used, t_log))
check(all(x.count("\n") == 1 for x in (t_cool, t_blk, t_hold, t_used, t_log)), "简短：两行")
lt = bf.appeal_logged_text(7)
check(lt.startswith("（系统消息）你的申诉已记下，管理员在面板和「/法庭 申诉」里能看到") and "已经转给管理员" not in lt and "7 天内只记一次" in lt
      and "已经转给管理员" not in bf.appeal_again_logged_text() and "已经记下了" in bf.appeal_again_logged_text(),
      "没通知到管理员时的回执：「已记下，管理员在面板和 /法庭 申诉 里能看到」，不说「已经转给管理员了」", (lt, bf.appeal_again_logged_text()))
check(bf.appeal_tip_text(7).startswith("（系统消息）你的申诉已经转给管理员了")
      and bf.appeal_again_text().startswith("（系统消息）你之前的申诉已经转给管理员了"), "原来那两句一字不改")
gh = bf.group_hint_text(time.time() + 3600)
check(gh.startswith("（系统消息）你和机器人的对话暂停中，到 ") and "恢复；觉得不对在群里发「/申诉 你想说的话」，会私下转给管理员。" in gh
      and "原因" not in gh and "法庭介入" not in gh and "/申诉" not in bf.group_hint_text(time.time() + 3600, appeal=False),
      "群里那条：只写暂停到几点、怎么申诉；不写原因、不写判词；申诉关着不提申诉", gh)


async def core_tests():
    # ── ⑤ appeal 的 notified ──
    print("\n[⑤ flow.appeal：通知到了没有（notified）]")
    for ok_ in (True, False):
        st, ml, io, fl = mk(io=FakeIO(notify_ok=ok_))
        cool_case(st, A, NA)
        r = await fl.appeal(A, NA, "我错了", "私聊「/申诉」")
        a = st.last_appeal(A) or {}
        if ok_:
            check(r.get("ok") and r.get("notified") is True and r.get("why") == "" and a.get("sent") == 1,
                  "io.notify 返回 True → ok、notified、申诉记下 sent=1", (r, a))
        else:
            check(r.get("ok") and r.get("notified") is False and "没通知到" in r.get("why", "") and a.get("sent") == 0
                  and len(st.appeals(10)) == 1, "io.notify 返回 False → 照样记下（占名额）、结果里标「没通知到」", (r, a))
            check(any("没通知到管理员" in x for x in io.logs) and not any(leaks(x) for x in io.logs), "日志写一笔（打码）", io.logs[-2:])
        r2 = await fl.appeal(A, NA, "再说一次", "私聊「/申诉」")
        check(not r2.get("ok") and r2.get("again") and r2.get("notified") is ok_, f"又申诉：again，notified = 之前那条{'通知到了' if ok_ else '没通知到'}", r2)
    st, ml, io, fl = mk(cfg={"notify": False})
    cool_case(st, A, NA)
    r = await fl.appeal(A, NA, "我错了", "私聊「/申诉」")
    check(r.get("ok") and r.get("notified") is False and not io.notes, "「每个案子私聊告诉管理员」关着 → 没通知到（回执不能说已经转了）", r)
    st, ml, io, fl = mk()
    cool_case(st, A, NA)
    st.add_appeal(A, "", "老记录", "私聊「/申诉」", name=NA)  # v0.3.2 记的：没有 sent
    r = await fl.appeal(A, NA, "再来", "私聊「/申诉」")
    check(r.get("again") and r.get("notified") is True, "老记录（没有 sent）→ 当通知到了（回执照旧）", r)

    # ── ② self_status ──
    print("\n[② flow.self_status：他现在的情况]")
    st, ml, io, fl = mk()
    cid = cool_case(st, A, NA)
    s1 = fl.self_status(A)
    check("（原因：辱骂）" in s1 and "冲机器人骂人" not in s1 and "/申诉 你想说的话" in s1, "冷却中：原因一个词（不写法官的理由）", s1)
    st.add_appeal(A, cid, "我错了", "私聊「/申诉」", name=NA)
    check("之前的申诉已经转给管理员了" in fl.self_status(A), "这个案子申诉过了 → 说之前的已经转了", fl.self_status(A))
    st.set_appeal_sent(A, False)
    check("之前的申诉已经记下了" in fl.self_status(A), "之前那条没通知到 → 说只记下了", fl.self_status(A))
    check(fl.self_status(F) == "", "没被挡的人 → 空")
    st.add_block(B, st.entry(B, NB, "一直骂", GU1))
    check(fl.self_status(B).startswith("（系统消息）你现在是永久不理"), "永久不理的人", fl.self_status(B))
    cid_h = st.open_case(C, NC, "x", GU1, cool_until=time.time() + 600)
    st.start_cool(C, NC, "x", GU1, hours=0.2, case=cid_h)
    check("法庭正在处理" in fl.self_status(C), "审理中", fl.self_status(C))

    # ── ④ 卡片：调不调 io.card ──
    print("\n[④ 卡片：判删除（二审 / 再审）、申诉转发后调 io.card；冷却、放过、没判成、没通知到不调]")
    st, ml, io, fl = mk()
    cooled_before(st, ml, E, NE)
    say(ml, E, "原话甲 BAD", NE, ago=100, mid="e1")
    say(ml, E, "原话乙 BAD", NE, ago=90, mid="e2")
    r = fl.file(E, NE, "又骂", GU1)
    await settle(io.tasks)
    c = st.case(r["case"]) or {}
    cards = [x for x in io.cards if x["uid"] == E]
    mids = [i["mid"] for i in (cards[0]["items"] if cards else [])]
    check(c.get("result") == "删除" and len(cards) == 1 and {"e1", "e2"} <= set(mids) and cards[0]["conv"] == GU1,
          "二审判删除 → 管理员通知后面调一次 io.card（核实过的原话、带 mid、案子的对话）", (c.get("result"), cards))
    check(io.order.index("card") > io.order.index("notify"), "卡片在文字通知后面", io.order)
    items = cards[0]["items"] if cards else []
    check(items == sorted(items, key=lambda i: float(i.get("t") or 0)) and all(i.get("text") for i in items),
          "卡片的条目按时间排、带着记下的字（转不出原消息时重建用）", items)
    check(not any("原话" in x for x in io.logs), "卡片内容不进日志", [x for x in io.logs if "原话" in x])
    # 再审判删除
    st, ml, io, fl = mk()
    say(ml, A, "骂 BAD", NA, ago=90000, mid="a0")
    r = fl.file(A, NA, "骂我", GU1)
    await settle(io.tasks)
    one = list(io.cards)
    fl.evidence(A, {"t": time.time(), "mid": "x1", "conv": GU1, "tag": bj.TAG_OWN, "text": "冷却了还骂 BAD"})
    fl.evidence(A, {"t": time.time(), "mid": "x2", "conv": GU1, "tag": bj.TAG_OWN, "text": "接着骂 BAD"})
    await settle(io.tasks)
    c = st.case(r["case"]) or {}
    cards = [x for x in io.cards if x["uid"] == A]
    check(not one, "一审判冷却 → 不调卡片", one)
    check(c.get("result") == "删除" and len(cards) == 1 and {"x1", "x2"} <= {i["mid"] for i in cards[0]["items"]},
          "再审判删除 → 调一次 io.card（冷却期间核实过的原话）", (c.get("result"), c.get("retrials"), cards))
    st, ml, io, fl = mk(io=FakeIO(notify_ok=False))
    say(ml, A, "骂 BAD", NA, ago=90000, mid="a0")
    r = fl.file(A, NA, "骂我", GU1)
    await settle(io.tasks)
    fl.evidence(A, {"t": time.time(), "mid": "x1", "conv": GU1, "tag": bj.TAG_OWN, "text": "冷却了还骂 BAD"})
    fl.evidence(A, {"t": time.time(), "mid": "x2", "conv": GU1, "tag": bj.TAG_OWN, "text": "接着骂 BAD"})
    await settle(io.tasks)
    check((st.case(r["case"]) or {}).get("result") == "删除" and not io.cards, "再审判删除、但通知没发出去 → 不跟卡片", io.cards)
    # 放过 / 没判成
    st, ml, io, fl = mk()
    say(ml, B, "今天天气不错", NB, ago=60)
    fl.file(B, NB, "x", GU1)
    await settle(io.tasks)
    check((st.cases(uid=B) or [{}])[-1].get("result") == "放过" and not io.cards, "放过 → 不调", io.cards)
    st, ml, io, fl = mk(cfg={"fail_release": False})
    io.mode = "raise"
    say(ml, B, "骂 BAD", NB, ago=60)
    fl.file(B, NB, "x", GU1)
    await settle(io.tasks)
    check((st.cases(uid=B) or [{}])[-1].get("result") == "没判成" and not io.cards, "没判成 → 不调", io.cards)
    # 没有 card 的老 IO / 通知没发出去 / 关着
    for label, io_, cfg in (("老 IO（没有 card）", FakeIO(card=False), None), ("通知没发出去", FakeIO(notify_ok=False), None),
                            ("notify_card 关着", FakeIO(), {"notify_card": False})):
        st, ml, io, fl = mk(cfg=cfg, io=io_)
        cooled_before(st, ml, E, NE)
        say(ml, E, "又骂 BAD", NE, ago=100)
        say(ml, E, "还骂 BAD", NE, ago=90)
        r = fl.file(E, NE, "又骂", GU1)
        await settle(io.tasks)
        check((st.case(r["case"]) or {}).get("result") == "删除" and not io.cards and "card" not in io.order,
              f"{label} → 照样判删除，不调卡片、不出错", ((st.case(r["case"]) or {}).get("result"), io.cards))
    # 申诉转发
    st, ml, io, fl = mk()
    for i in range(7):
        say(ml, A, f"第{i}句", NA, ago=600 - i * 60, mid=f"p{i}")
    say(ml, A, "跟别人说的", NA, ago=30, tag=bj.TAG_NOT, mid="q1")
    cool_case(st, A, NA)
    await fl.appeal(A, NA, "我错了", "私聊「/申诉」")
    await settle(io.tasks)
    cards = io.cards
    check(len(cards) == 1 and [i["mid"] for i in cards[0]["items"]] == ["p2", "p3", "p4", "p5", "p6"] and cards[0]["conv"] == GU1,
          "申诉转发 → 调 io.card：他最近冲机器人说的 5 条（没冲机器人的不算）", cards)
    st, ml, io, fl = mk(io=FakeIO(notify_ok=False))
    say(ml, A, "x", NA, ago=60)
    cool_case(st, A, NA)
    await fl.appeal(A, NA, "我错了", "私聊「/申诉」")
    await settle(io.tasks)
    check(not io.cards, "申诉没通知到管理员 → 不跟卡片", io.cards)
    check(bf.BlockCourt._card_items([{"t": 3, "mid": None, "text": "c"}, {"t": 1, "mid": 7, "text": "a"}, {"t": 2, "mid": "", "text": ""}])
          == [{"mid": "7", "t": 1, "text": "a"}, {"mid": "", "t": 3, "text": "c"}],
          "_card_items：按时间、mid 转成字、没字又没 mid 的不要")

    # ── ③ 群里一次性提示（core 这一层）──
    print("\n[③ flow.group_hint：默认关；只对冷却中、私聊通知试过没发到的人；每段冷却一次；每群每小时 3 条；不算通知到了]")
    sent = []

    async def send(text):
        sent.append(text)
        return True

    st, ml, io, fl = mk(io=FakeIO(tell_ok=False))
    cid = cool_case(st, A, NA)
    await fl.case_notice(cid, A, "冷却", time.time() + 3600)
    check(st.was_told(f"miss:case:{cid}:冷却") and not fl._told_case(cid), "判决那条私聊没发出去 → 记一笔 miss（没记「告诉过」）")
    check(not await fl.group_hint(A, G1, send) and not sent, "默认关 → 不提示")
    fl.set_cfg({"group_hint": True})
    ok1 = await fl.group_hint(A, G1, send)
    ok2 = await fl.group_hint(A, G1, send)
    check(ok1 and not ok2 and len(sent) == 1 and "原因" not in sent[0] and "辱骂" not in sent[0] and "冲机器人骂人" not in sent[0],
          "打开以后：提示一次（没有原因、判词）；同一段冷却再冲它说话 → 不再提示", sent)
    check(st.case_told_at(cid) == 0 and "判决 / 冷却的通知没发到他手里（没有「通知之后」）" in st.delete_lack([], told=bool(st.case_told_at(cid)))
          and not fl._told_case(cid), "不算「通知发到他手里」：没记通知时间，delete_lack 照旧判没通知", st.case_told_at(cid))
    st, ml, io, fl = mk(cfg={"group_hint": True})
    cid = cool_case(st, B, NB)
    check(not await fl.group_hint(B, G1, send), "判决那条还没试过发（或者正在发）→ 不抢着在群里说")
    await fl.case_notice(cid, B, "冷却", time.time() + 3600)
    check(fl._told_case(cid) and not await fl.group_hint(B, G1, send), "私聊通知发到了 → 不在群里说")
    st, ml, io, fl = mk(cfg={"group_hint": True}, io=FakeIO(tell_ok=False))
    sent.clear()
    for u, nm in ((A, NA), (B, NB), (C, NC), (D, ND)):
        cid_ = cool_case(st, u, nm)
        await fl.case_notice(cid_, u, "冷却", time.time() + 3600)
    got = [await fl.group_hint(u, G1, send) for u in (A, B, C, D)]
    check(got == [True, True, True, False] and len(sent) == 3, "同一个群每小时最多 3 条（第 4 个人这次不提示）", got)
    check(await fl.group_hint(D, G2, send), "别的群照常（每个群各算各的）")
    check(not await fl.group_hint(D, G1, send), "提示过的这段冷却不再提示（换个群也一样）")
    check(st.told_count("ghg:", time.time() - 3600) == 4 and not any(leaks(x) for x in io.logs), "每群每小时的计数存在 block.json（重启不丢）；日志打码",
          [x for x in io.logs if "提示" in x][-2:])
    st2 = bs.BlockStore(st.path)
    check(st2.told_count(f"ghg:{fl._mk().key('g', G1)}:", time.time() - 3600) == 3, "重启以后（重新读存档）这一小时的 3 条还在")
    st, ml, io, fl = mk(cfg={"group_hint": True}, io=FakeIO(tell_ok=False))
    cid = cool_case(st, A, NA)
    await fl.case_notice(cid, A, "冷却", time.time() + 3600)

    async def boom(text):
        raise RuntimeError("群里发不出去")

    check(not await fl.group_hint(A, G1, boom) and st.told_count("ghg:", 0) == 0 and not await fl.group_hint(A, G1, send),
          "群里发不出去 → 不算进每小时的数；这段冷却也不再试（群里不刷屏）")
    st, ml, io, fl = mk(cfg={"group_hint": True}, io=FakeIO(tell_ok=False))
    st.add_block(B, st.entry(B, NB, "一直骂", GU1))
    cid_h = st.open_case(C, NC, "x", GU1, cool_until=time.time() + 600)
    st.start_cool(C, NC, "x", GU1, hours=0.2, case=cid_h)
    st.start_cool(D, ND, "只冷却", GU1, hours=1)  # 没案子的只冷却（今天开庭到上限）：从来没私聊告诉过他
    check(not await fl.group_hint(B, G1, send) and not await fl.group_hint(C, G1, send), "永久不理 / 审理中 → 不提示（只对冷却中的）")
    check(await fl.group_hint(D, G1, send), "没案子的只冷却、没私聊告诉过他 → 提示")
    st, ml, io, fl = mk(cfg={"group_hint": True, "tell_user": False}, io=FakeIO(tell_ok=False))
    cool_case(st, A, NA)
    st.mark_told(f"miss:case:{(st.cases(uid=A) or [{}])[-1].get('id')}:冷却")
    check(not await fl.group_hint(A, G1, send), "「判完私聊告诉他」关着（管理员不想让他知道）→ 群里也不提示")


asyncio.run(core_tests())

# ═══════════════ main.py 这一层（假的 astrbot 包）═══════════════
print("\n[main.py 这一层（假的 astrbot 包顶上，不是真 AstrBot）]")
try:
    MAIN = fa.load_main(d)
    err = ""
except Exception as e:  # noqa: BLE001
    MAIN, err = None, repr(e)
check(MAIN is not None, "main.py 在假的 astrbot 包上能导入", err)
STARS = []


class Bot:
    """假的 aiocqhttp 客户端：send_private_forward_msg（reject_id：带消息 id 的节点就拒；fail：一律拒；slow：卡住几秒）/ get_msg（msg：回这条）"""

    def __init__(self, reject_id=False, fail=False, slow=0.0, msg=None):
        self.reject_id, self.fail, self.slow, self.msg, self.calls = reject_id, fail, slow, msg, []

    async def call_action(self, action, **params):
        self.calls.append((action, params))
        if self.slow:
            await asyncio.sleep(self.slow)
        if action == "send_private_forward_msg":
            nodes = params.get("messages") or []
            if self.fail:
                raise RuntimeError("拒了")
            if self.reject_id and any("id" in (n.get("data") or {}) for n in nodes):
                raise RuntimeError("不认消息 id")
            return {"message_id": 1}
        if action == "get_msg":
            if self.msg is None:
                raise RuntimeError("取不到")
            return self.msg
        return {}


class PCtx(fa.Ctx):
    """多一个 get_platform_inst（按对话的平台取客户端）"""

    def __init__(self, admins=(ADMIN,), bot=None):
        super().__init__(admins=admins)
        self.bot = bot

    def get_platform_inst(self, pid):
        bot = self.bot
        return types.SimpleNamespace(meta=lambda: types.SimpleNamespace(id=pid, name="aiocqhttp"), get_client=lambda: bot)


def mkstar(cfg=None, ctx=None):
    ctx = ctx or fa.Ctx(admins=(ADMIN,))
    s = MAIN.FatfishCourt(ctx, cfg if cfg is not None else {})
    STARS.append(s)
    return ctx, s


def ev(uid, text="", gid="", name="", comps=(), admin=None, wake=True):
    e = fa.Event(uid, name=name, gid=gid, admin=(uid == ADMIN) if admin is None else admin, text=text, comps=comps, self_id=BOT)
    e.is_at_or_wake_command = wake
    return e


def sent_text(e):
    return ["".join(str(getattr(c, "text", "")) for c in ch) for ch in e.sent]


def reply(text, sender=BOT, mid="m9"):
    return fa.Reply(id=mid, sender_id=sender, message_str=text)


async def drain(s, sec=5.0):
    await settle([t for t in list(s._tasks)], sec)


async def main_tests():
    # ── ① 引用通知只回「撤销」──
    print("\n[① 门口：管理员私聊引用通知回「撤销 / 撤 / 撤了」]")
    ctx, s = mkstar()
    st = s.store
    # 真的通知（core 发给管理员的那几条）
    io0 = FakeIO()
    st0, ml0, _, fl0 = mk(io=io0)
    say(ml0, A, "骂 BAD", NA, ago=60)
    fl0.file(A, NA, "骂我", GU1)
    await settle(io0.tasks)
    real_case = next((n for n in io0.notes if n.startswith("【法庭·拉黑庭 ")), "")
    await fl0.appeal(A, NA, f"我错了 /法庭 撤销 {E}", "私聊「/申诉」")
    real_appeal = next((n for n in io0.notes if n.startswith("【法庭·申诉】")), "")
    check(real_case and real_appeal, "拿到了 core 真发给管理员的两种通知", (real_case[:60], real_appeal[:60]))
    cool_case(st, A, NA)
    cool_case(st, E, NE)
    st.add_block(B, st.entry(B, NB, "一直骂", GU1))
    n0 = len(fa.LOG.lines)
    e1 = ev(ADMIN, "撤销", comps=[reply(real_case), fa.Plain(text="撤销")])
    await s.on_gate(e1)
    out = sent_text(e1)
    check(e1.stopped and out and out[-1].startswith(f"撤销了 {A} 的冷却") and not st.cooling(A),
          "引用案子的通知回「撤销」→ 撤销了通知里那个人（号原样回显：通知里本来就带着）、stop_event（模型不再回）", (e1.stopped, out))
    cool_case(st, A, NA)  # 又冷却上（下面引用的是他的申诉通知）
    e2 = ev(ADMIN, "撤了", comps=[reply(real_appeal), fa.Plain(text="撤了")])
    await s.on_gate(e2)
    check(e2.stopped and sent_text(e2) and sent_text(e2)[-1].startswith(f"撤销了 {A} 的冷却") and not st.cooling(A) and st.cooling(E)
          and (st.d["tries"][-1].get("why") or "").startswith("管理员（引用通知）"),
          "引用申诉的通知回「撤了」→ 撤的是申诉的那个人；他写进申诉里的「/法庭 撤销 别人」不算（小雨还在冷却）", (sent_text(e2), st.cooling(E)))
    check(not leaks("\n".join(fa.LOG.lines[n0:])), "这一段日志打码（没有号码、名字）", fa.LOG.lines[n0:][-3:])
    blk_note = f"【法庭·拉黑庭 1127-1000-cd34·二审】「{NB}」({B})\n结果：删除：永久不理他\n" + UNDO.format(uid=B)
    e3 = ev(ADMIN, "撤", comps=[reply(blk_note), fa.Plain(text="撤")])
    await s.on_gate(e3)
    check(e3.stopped and not st.is_blocked_forever(B) and f"撤销了 {B} 的永久不理" in sent_text(e3)[-1], "「撤」→ 永久不理也撤", sent_text(e3))
    cool_case(st, D, ND)
    d_note = f"【法庭·拉黑庭 1127-1100-ef56·一审】「{ND}」({D})\n" + UNDO.format(uid=D)
    fake = ev(C, "撤销", name="管理员", admin=False, comps=[reply(d_note), fa.Plain(text="撤销")])
    await s.on_gate(fake)
    check(not fake.stopped and not fake.sent and st.cooling(D), "名片叫「管理员」的普通人 → 不处理（只认 AstrBot 管理员）", fake.sent)
    grp = ev(ADMIN, "撤销", gid=G1, comps=[reply(d_note), fa.Plain(text="撤销")])
    await s.on_gate(grp)
    check(not grp.stopped and st.cooling(D), "群里 → 不处理（只在私聊）")
    talk = ev(ADMIN, "这人怎么回事", comps=[reply(d_note), fa.Plain(text="这人怎么回事")])
    await s.on_gate(talk)
    check(not talk.stopped and st.cooling(D), "引用通知但说的是别的话 → 不处理（交给模型）")
    chat = ev(ADMIN, "撤销", comps=[reply("今天天气不错"), fa.Plain(text="撤销")])
    await s.on_gate(chat)
    check(not chat.stopped and not chat.sent, "引用的是机器人平常的话 → 不管")
    nonum = ev(ADMIN, "撤销", comps=[reply("【法庭·拉黑庭】今天开庭的次数到上限了（每天最多 10 次）"), fa.Plain(text="撤销")])
    await s.on_gate(nonum)
    check(nonum.stopped and "找不到那条通知" in sent_text(nonum)[-1] and st.cooling(D), "被引用的通知里没有号 → 回「找不到那条通知」、不撤谁", sent_text(nonum))
    empty = ev(ADMIN, "撤销", comps=[fa.Reply(id="77"), fa.Plain(text="撤销")])
    empty.bot = Bot()
    await s.on_gate(empty)
    check(empty.stopped and "找不到那条通知" in sent_text(empty)[-1] and ("get_msg", {"message_id": 77}) in empty.bot.calls and st.cooling(D),
          "Reply 没字 → 按消息 id 再 get_msg 一次；也取不到 → 回「找不到那条通知」", (sent_text(empty), empty.bot.calls))
    got = ev(ADMIN, "撤销", comps=[fa.Reply(id="78", sender_id=0), fa.Plain(text="撤销")])
    got.bot = Bot(msg={"message_id": 78, "sender": {"user_id": int(BOT)}, "message": [{"type": "text", "data": {"text": d_note}}]})
    await s.on_gate(got)
    check(got.stopped and not st.cooling(D) and sent_text(got)[-1].startswith(f"撤销了 {D} 的冷却"), "Reply 没字、get_msg 取到了通知 → 照样撤", sent_text(got))
    cool_case(st, F, NF)
    own = ev(ADMIN, "撤销", comps=[fa.Reply(id="79"), fa.Plain(text="撤销")])
    own.bot = Bot(msg={"message_id": 79, "sender": {"user_id": int(ADMIN)}, "message": [{"type": "text", "data": {"text": "随便"}}]})
    await s.on_gate(own)
    check(not own.stopped and st.cooling(F), "get_msg 取到的是他自己说的话 → 不管")
    not_in = ev(ADMIN, "撤销", comps=[reply(f"【法庭·申诉】「{NC}」({C})\n" + UNDO.format(uid=C)), fa.Plain(text="撤销")])
    await s.on_gate(not_in)
    check(not_in.stopped and f"{C} 不在冷却、永久不理、冷却过里。" == sent_text(not_in)[-1], "他早就不在名单上了 → 说一声", sent_text(not_in))
    src = (d / "main.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    fn = {n.name: n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    gate_src = ast.get_source_segment(src, fn["_gate"]) or ""
    check("_quote_undo" in fn and not fn["_quote_undo"].decorator_list and "await self._quote_undo(event)" in gate_src
          and src.count("@filter.event_message_type(") == 4 and "fk.is_astrbot_admin(event, self.context)" in src,
          "在门口 handler 里调（没另开高优先级 handler）；认 AstrBot 管理员用 fk.is_astrbot_admin")
    check("async def notify(self, text)" in src, "_IO.notify(text) 的签名没改")

    # ── ② 空的「/申诉」──
    print("\n[② 门口：空的「/申诉」不转、不占名额，回他现在的情况]")
    ctx, s = mkstar()
    st = s.store
    cid = cool_case(st, A, NA)
    e = ev(A, "/申诉", name=NA)
    await s.on_gate(e)
    out = sent_text(e)
    check(e.stopped and len(out) == 1 and "暂停中（原因：辱骂）" in out[0] and "/申诉 你想说的话" in out[0] and not st.appeals(10)
          and not [x for _, x in ctx.sent if "【法庭·申诉】" in x],
          "私聊只发「/申诉」→ 不调 flow.appeal（没转给管理员、名额没占）、直接回他现在的情况", (out, st.appeals(10)))
    e = ev(A, "/申诉", name=NA)
    await s.on_gate(e)
    check(e.stopped and not e.sent, "10 分钟里再发一次空的 → 不再回（照样拦下）")
    e = ev(A, "/申诉 我错了 求放过", name=NA)
    await s.on_gate(e)
    adm = [t for _, t in ctx.sent if "【法庭·申诉】" in t]
    check(e.stopped and len(st.appeals(10)) == 1 and adm and "我错了 求放过" in adm[-1]
          and sent_text(e) and sent_text(e)[-1].startswith("（系统消息）你的申诉已经转给管理员了"),
          "接着「/申诉 理由」→ 照样转给管理员、回执照旧（通知到了）", (sent_text(e), adm[-1:]))
    st.d["told"].pop(f"status:{A}", None)
    e = ev(A, "申诉 ？", name=NA)
    await s.on_gate(e)
    check(e.stopped and sent_text(e) and "之前的申诉已经转给管理员了" in sent_text(e)[-1] and len(st.appeals(10)) == 1,
          "「申诉 ？」（只有标点）也算没写理由；申诉过了 → 说之前的已经转了", sent_text(e))
    st.add_block(B, st.entry(B, NB, "一直骂", GU1))
    n_sent = len(ctx.sent)
    g = ev(B, "/申诉", gid=G1, name=NB)
    await s.on_gate(g)
    pm = ctx.sent[n_sent:]
    check(g.stopped and not g.sent and pm and pm[-1][0].endswith(f"FriendMessage:{B}") and "永久不理" in pm[-1][1]
          and not any(a.get("uid") == B for a in st.appeals(10)),
          "群里只发「/申诉」→ 私聊发给他（不在群里说）、不转", (g.sent, pm))
    _, s2 = mkstar({"appeal": {"tip": False}})
    cool_case(s2.store, A, NA)
    e = ev(A, "/申诉", name=NA)
    await s2.on_gate(e)
    check(e.stopped and not e.sent and not s2.store.appeals(10), "「给申诉的人一条系统消息」关着 → 跟以前一样不回（也不转）")

    # ── ⑤ 回执：没通知到管理员 ──
    print("\n[⑤ 门口：没通知到管理员 → 回执不说「已经转给管理员了」]")
    ctx, s = mkstar(ctx=fa.Ctx(admins=("astrbot",)))  # AstrBot 默认的 admins_id：没有能私聊的 QQ 号
    cool_case(s.store, A, NA)
    e = ev(A, "/申诉 我错了", name=NA)
    await s.on_gate(e)
    out = sent_text(e)
    check(e.stopped and out and out[-1].startswith("（系统消息）你的申诉已记下，管理员在面板和「/法庭 申诉」里能看到")
          and "已经转给管理员" not in out[-1] and (s.store.last_appeal(A) or {}).get("sent") == 0,
          "没有能私聊的管理员 → 回执「已记下，管理员在面板和 /法庭 申诉 里能看到」", out)
    e = ev(A, "/申诉 再说一次", name=NA)
    await s.on_gate(e)
    check(sent_text(e) and sent_text(e)[-1].startswith("（系统消息）你之前的申诉已经记下了") and "已经转给管理员" not in sent_text(e)[-1],
          "又申诉 → 「之前的申诉已经记下了」", sent_text(e))
    cool_case(s.store, C, NC)
    n_sent = len(ctx.sent)
    g = ev(C, "/申诉 冤枉", gid=G1, name=NC)
    await s.on_gate(g)
    pm = [t for _, t in ctx.sent[n_sent:]]
    check(not g.sent and pm and pm[-1].startswith("（系统消息）你的申诉已记下"), "群里申诉的回执照样私聊发、照样不说假话", pm)

    # ── ③ 群里一次性提示（门口）──
    print("\n[③ 门口：block.group_hint]")
    for on in (False, True):
        ctx, s = mkstar({"block": {"group_hint": True}} if on else {})
        st = s.store
        cid = cool_case(st, C, NC)
        ctx.send = False
        await s.flow.case_notice(cid, C, "冷却", time.time() + 3600)
        ctx.send = True
        g = ev(C, "@机器人 在吗", gid=G1, name=NC, comps=[fa.At(qq=BOT), fa.Plain(text="在吗")])
        await s.on_gate(g)
        if not on:
            check(g.stopped and not g.sent, "默认关：私聊通知没发到的人在群里冲它说话 → 照旧什么都不回")
            continue
        out = sent_text(g)
        at = [c for c in (g.sent[-1] if g.sent else []) if isinstance(c, fa.At)]
        check(g.stopped and len(g.sent) == 1 and at and at[0].qq == C and "（系统消息）你和机器人的对话暂停中，到 " in out[-1]
              and "原因" not in out[-1] and "辱骂" not in out[-1], "打开：群里 @ 他一条固定的系统消息（没有原因、判词）", g.sent)
        g2 = ev(C, "@机器人 又来了", gid=G1, name=NC, comps=[fa.At(qq=BOT), fa.Plain(text="又来了")])
        await s.on_gate(g2)
        check(g2.stopped and not g2.sent, "同一段冷却第二次 → 不再提示")
        check(st.case_told_at(cid) == 0 and not s.flow._told_case(cid), "不算「通知发到他手里」")
        cid_e = cool_case(st, E, NE)
        ctx.send = False
        await s.flow.case_notice(cid_e, E, "冷却", time.time() + 3600)
        ctx.send = True
        quiet = ev(E, "随便聊聊", gid=G1, name=NE, wake=False)
        await s.on_gate(quiet)
        check(quiet.stopped and not quiet.sent, "没冲机器人说话（没 @、没引用、没叫它）→ 不提示")
        lines = [x for x in fa.LOG.lines if "提示了一次" in x]
        check(lines and not leaks("\n".join(lines)) and "群#" in lines[-1], "提示的日志打码（人#编码、群#编码）", lines[-2:])
    for s_ in list(STARS):
        await drain(s_)

    # ── ④ 外壳发卡片 ──
    print("\n[④ 外壳：卡片的三级回退、只发给通知的人、内容不进日志]")
    items = [{"mid": "5001", "t": time.time() - 60, "text": "你个笨蛋 BAD"}, {"mid": "", "t": time.time() - 30, "text": "再骂一句 BAD"}]
    bot = Bot()
    ctx, s = mkstar(ctx=PCtx(bot=bot))
    n0 = len(fa.LOG.lines)
    ok = await s._send_card(B, NB, items, GU1)
    calls = [p for a, p in bot.calls if a == "send_private_forward_msg"]
    nodes = calls[0]["messages"] if calls else []
    check(ok and len(calls) == 1 and calls[0]["user_id"] == int(ADMIN) and nodes[0] == {"type": "node", "data": {"id": "5001"}}
          and nodes[1]["data"].get("user_id") == B and "再骂一句 BAD" in nodes[1]["data"]["content"][0]["data"]["text"],
          "① 按消息 id 转原消息（没 id 的那条用字重建）；发给通知的管理员私聊；按案子对话的平台取客户端", calls)
    bot2 = Bot(reject_id=True)
    ctx, s = mkstar(ctx=PCtx(bot=bot2))
    ok = await s._send_card(B, NB, items, GU1)
    calls = [p for a, p in bot2.calls if a == "send_private_forward_msg"]
    check(ok and len(calls) == 2 and all("id" not in n["data"] for n in calls[1]["messages"])
          and calls[1]["messages"][0]["data"]["nickname"] == NB and "你个笨蛋 BAD" in calls[1]["messages"][0]["data"]["content"][0]["data"]["text"],
          "② 按 mid 的节点被拒 → 用记下的字和他的名片重建", calls)
    bot3 = Bot(fail=True)
    ctx, s = mkstar(ctx=PCtx(bot=bot3))
    ok = await s._send_card(B, NB, items, GU1)
    check(ok is False and len([1 for a, _ in bot3.calls if a == "send_private_forward_msg"]) == 2, "③ 再失败 → 不发（不出错）")
    keep = MAIN.CARD_SEC
    MAIN.CARD_SEC = 0.2
    try:
        bot4 = Bot(slow=1.0)
        ctx, s = mkstar(ctx=PCtx(bot=bot4))
        ok = await s._send_card(B, NB, items, GU1)
    finally:
        MAIN.CARD_SEC = keep
    check(ok is False and len(bot4.calls) == 1, "超时 → 不重试（可能已经发出去了，别发两张）", bot4.calls)
    bot5 = Bot()
    ctx, s = mkstar(ctx=fa.Ctx(admins=(ADMIN,)))
    ctx.platform_manager.platform_insts[0].bot = bot5
    ok = await s._send_card(B, NB, items, "")
    check(ok and bot5.calls, "没有对话 / 拿不到那个平台 → 退回最近见到的 QQ 平台", bot5.calls)
    bot6 = Bot()
    ctx, s = mkstar(ctx=PCtx(admins=("astrbot",), bot=bot6))
    check(not await s._send_card(B, NB, items, GU1) and not bot6.calls, "没有能私聊的管理员 → 不发")
    lines = fa.LOG.lines[n0:]
    check(lines and not any("笨蛋" in x or "再骂" in x for x in lines) and not leaks("\n".join(lines)),
          "卡片内容（原话、名片、号码）不进日志", lines[-4:])
    # 申诉 → 外壳卡片（整条路）
    bot7 = Bot()
    ctx, s = mkstar(ctx=PCtx(bot=bot7))
    s.msglog.note(B, NB, GU1, "你这个破机器人 BAD", bj.TAG_OWN, mid="6001", now=time.time() - 90)
    s.msglog.note(B, NB, GU1, "我就骂了 BAD", bj.TAG_OWN, mid="6002", now=time.time() - 80)
    cool_case(s.store, B, NB)
    e = ev(B, "/申诉 我错了", name=NB)
    await s.on_gate(e)
    await drain(s)
    calls = [p for a, p in bot7.calls if a == "send_private_forward_msg"]
    adm = [t for sess, t in ctx.sent if sess.endswith(f"FriendMessage:{ADMIN}")]
    check(adm and "【法庭·申诉】" in adm[-1] and len(calls) == 1 and [n["data"].get("id") for n in calls[0]["messages"]] == ["6001", "6002"],
          "他私聊「/申诉 理由」→ 管理员先收到文字通知，后面跟一张卡片（他最近冲机器人说的话，按消息 id 转）", (adm[-1:], calls))

    # ── ⑥ 配置接上了 ──
    print("\n[⑥ 配置接上了]")
    _, s = mkstar()
    check(s.flow.cfg["notify_card"] is True and s.flow.cfg["group_hint"] is False, "默认：卡片开、群里提示关", s.flow.cfg)
    _, s = mkstar({"block": {"notify_card": False, "group_hint": True}})
    check(s.flow.cfg["notify_card"] is False and s.flow.cfg["group_hint"] is True, "配置交给拉黑庭")
    stx = "\n".join(map(str, await fa.run(s.court_status(ev(ADMIN, "法庭 状态")))))
    check("私聊通知发不到的人在群里提示一次：开" in stx and not LONG.search(stx), "「/法庭 状态」写着群里提示开着", stx)

    for s_ in STARS:
        try:
            await s_.terminate()
        except Exception:  # noqa: BLE001
            pass


if MAIN is not None:
    asyncio.run(main_tests())

# ═══════════════ 配置 / 文件 ═══════════════
print("\n[⑥ 配置：新键挂在高级项里、默认值对得上；文件]")
SC = json.loads((d / "_conf_schema.json").read_text(encoding="utf-8"))
BK = SC["block"]["items"]
want = {"notify_card": ("bool", True), "group_hint": ("bool", False)}
bad = {k: BK.get(k) for k, (t, dv) in want.items()
       if not BK.get(k) or BK[k].get("type") != t or BK[k].get("default") is not dv or BK[k].get("condition") != {"show_advanced": True}}
check(not bad, "block.notify_card（默认开）/ block.group_hint（默认关）：都挂在「显示这一组的高级项」下面", bad)
check(bf.FLOW_DEFAULTS["notify_card"] is True and bf.FLOW_DEFAULTS["group_hint"] is False, "core 的默认值跟配置一样")
check("（默认关）" in BK["group_hint"]["description"] and "不写原因" in BK["group_hint"]["hint"] and "3 条" in BK["group_hint"]["hint"]
      and "不进日志" in BK["notify_card"]["hint"], "写清：群里提示默认关（十一.7：写进名字里）、不写原因、每群每小时 3 条；卡片不进日志")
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
