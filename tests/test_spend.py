#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""花费账本 + 状态落盘（court-23 / 统一做法一.3、一.5）的单测（不用装 AstrBot、不连外网，几秒钟）：python tests/test_spend.py [插件目录 默认上一层]
查：① core/spend.py：先占名额（take 在调用之前，并发 20 个也不超上限）；失败不扣（超时 / 抛错 / role=err 退回名额、记失败数）；
     同一用途连着失败 5 次熔断 10 分钟、到点恢复、每个用途分开；到上限 / 熔断每天只说一次；每天 0 次 = 不调；
     每天上限 -1 / 负数 / None = 不限（v0.6.0；熔断、每小时上限照旧管）、unlimited=True 照旧；按人每小时；
     按 usage 记 token（TokenUsage / DeepSeek 原始返回），拿不到只记次数；状态那一行没有 5 位以上的数；账本落盘重启不丢
  ② 到上限 / 熔断后的退路：核对 → 只立案不核对；重写 → 不重写（照旧「这条不发」）；法官 → 一审 / 二审按没判成从轻放过、再审不动 —— 只会更轻；
     试判不吃法官的名额
  ③ main.py：账本落进 state.json（新建实例读回来今天的次数和 token 还在）；v0.3.2 老格式的 state.json 原样迁移（stats / cases /
     admin_names / selftest 不丢、迁移前留 .bak）；/法庭、/纠错 状态那行没有 5 位以上的数；_judge_pid 先用异步的 get_using_provider_async
  ④ block.json 读坏了照旧只读不写、原文件一字不变；正常写盘后 backups/ 里有当天的 .bak；msgs.json / lessons.json 读坏了隔离 + 用备份、
     读不了就只读；存档循环「事件循环里序列化、线程里写」写盘期间又改了还算脏
  ⑤ 删数据以后备份里也没有他的话；关插件时在途的庭审最多再等一会儿自然收尾，等不完的照旧取消（不算模型失败）
号码都是编的 5 位数，名字都是编的（阿木、小橙）。"""

import asyncio
import json
import os
import re
import sys
import tempfile
import threading
import time
import types
from pathlib import Path

d = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent)
sys.path.insert(0, str(d))
sys.path.insert(0, str(d / "tests"))
import fake_astr as fa  # noqa: E402

fa.install()
import fishkit as fk  # noqa: E402
from core import block_flow as bf  # noqa: E402
from core import block_judge as bj  # noqa: E402
from core import block_log as bl  # noqa: E402
from core import block_store as bs  # noqa: E402
from core import clock as ck  # noqa: E402
from core import files as fs  # noqa: E402
from core import lessons as ls  # noqa: E402
from core import spend as sp  # noqa: E402

RES = []


def check(c, m, why=""):
    RES.append((bool(c), m))
    print(("  [过]   " if c else "  [没过] ") + m + ("" if c or not why else f"\n           {str(why)[:700]}"))


A, B, ADMIN, BOT = "10001", "10002", "10009", "20000"
G1 = "75011"
GU1 = f"aiocqhttp:GroupMessage:{G1}"
LONG = re.compile(r"\d{5,}")
K = 1000
_lt = time.localtime()
T = time.mktime((_lt.tm_year, _lt.tm_mon, _lt.tm_mday, 12, 0, 0, 0, 0, -1))  # 今天中午（测试里的「现在」，不跨午夜）
USAGE = types.SimpleNamespace(input_other=1200, input_cached=800, output=300)


def resp_with(usage=USAGE, text="{}"):
    return types.SimpleNamespace(completion_text=text, role="assistant", usage=usage)


# ═══════════════ 1 core/spend.py ═══════════════
print("[1 先占名额、失败不扣、熔断（core/spend.py）]")
S = sp.Spend(None)
tk, why, say = S.take("法官", daily_max=3, now=T)
check(isinstance(tk, sp.Ticket) and tk.open and S.ledger.used("法官", now=T) == 1 and not why and not say,
      "take 是同步的：拿到票那一刻就记上了（在调模型之前）")


async def conc():
    S2 = sp.Spend(None)

    async def one():
        t_, _, _ = S2.take("法官", daily_max=5, now=T)
        if t_ is None:
            return False
        await asyncio.sleep(0.01)  # 「调模型」
        S2.ok(t_, model="m", resp=None)
        return True

    r = await asyncio.gather(*[one() for _ in range(20)])
    return S2, r


S2, r = asyncio.run(conc())
check(sum(r) == 5 and S2.ledger.used("法官", now=T) == 5, "并发 20 个、每天最多 5 次：只放 5 个（先占名额、中间没有 await）", sum(r))

S3 = sp.Spend(None)
t1, _, _ = S3.take("核对", daily_max=2, now=T)
S3.fail(t1, why="TimeoutError", now=T)
td = S3.today("核对", now=T)
check(td["calls"] == 0 and td["fail"] == 1, "失败（超时 / 抛错 / role=err）：退回名额（今天的次数不扣），记一次失败", td)
t2, t3 = S3.take("核对", daily_max=2, now=T)[0], S3.take("核对", daily_max=2, now=T)[0]
t4, why4, say4 = S3.take("核对", daily_max=2, now=T)
check(t2 and t3 and t4 is None and "上限" in why4 and say4, "失败退回的名额还能用：每天 2 次照样能调满 2 次，第 3 次到上限（今天第一次说）", why4)
check(S3.take("核对", daily_max=2, now=T)[2] is False, "到上限再问：照样不给，但这天不再说（日志每天只说一次）")
check(S3.take("核对", daily_max=2, now=T + 86400)[0] is not None, "第二天：名额重新算")
check(not S3.ok(t1) and not S3.fail(t1, now=T) and not S3.cancel(t1), "交过的票再交什么都不做（不会退两次）")

S4 = sp.Spend(None)
for i in range(4):
    S4.fail(S4.take("法官", daily_max=100, now=T + i)[0], why="RuntimeError", now=T + i)
t5 = S4.take("法官", daily_max=100, now=T + 4)[0]
check(t5 is not None, "连着失败 4 次还不熔断")
tripped = S4.fail(t5, why="RuntimeError", now=T + 4)
t6, w6, s6 = S4.take("法官", daily_max=100, now=T + 5)
check(tripped and t6 is None and "先停 10 分钟" in w6 and "熔断" not in w6 and s6,
      "同一个用途连着失败 5 次 → 先停 10 分钟（不给票、原因写清楚；今天第一次说；给人看的字不用「熔断」）", w6)
check(S4.take("法官", daily_max=100, now=T + 6)[2] is False, "熔断中再问：照样不给，不再说")
tc = S4.take("核对", daily_max=100, now=T + 6)[0]
check(tc is not None, "每个用途分开熔断：法官熔断了，核对照常")
S4.cancel(tc)
check(S4.breaker("法官", now=T + 4 + 599) > 0 and S4.breaker("法官", now=T + 4 + 601) == 0, "熔断 10 分钟、到点自动恢复")
t7 = S4.take("法官", daily_max=100, now=T + 4 + 601)[0]
check(t7 is not None, "到点以后：照常给票")
check(S4.fail(t7, why="RuntimeError", now=T + 606), "恢复以后头一次又失败 → 接着熔断（不再白烧 5 次）")
t8 = S4.take("法官", daily_max=100, now=T + 1300)[0]
S4.ok(t8, model="m")
check(not S4.d["brk"].get("法官") and S4.breaker("法官", now=T + 1301) == 0, "调成一次：连着失败清零、熔断解除")
tdf = S4.today("法官", now=T)
check(tdf["calls"] == 1 and tdf["fail"] == 6, "账上：调成 1 次（占名额）、失败 6 次（不占名额）", tdf)

S5 = sp.Spend(None)
t9 = S5.take("核对", daily_max=1, hourly_max=5, scope="u:abc", now=T)[0]
S5.cancel(t9)
check(S5.today("核对", now=T)["calls"] == 0 and S5.today("核对", now=T)["fail"] == 0 and S5._win("核对", "u:abc", T) == 0,
      "请求没真发出去 / 被取消：只退名额（这一小时的窗口也退），不算失败")

S6 = sp.Spend(None)
tz0, wz0, sz0 = S6.take("重写", daily_max=0, now=T)
check(tz0 is None and "0 次" in wz0 and sz0, "每天最多 0 次 = 不调（要不限得给 -1 / None / unlimited=True）", wz0)
check(S6.take("试判", unlimited=True, now=T)[0] is not None, "unlimited=True：不限次数（试判；开关和上限批 7 接）")
th = [S6.take("核对", daily_max=100, hourly_max=2, scope="u:aaa", now=T + i)[0] for i in range(3)]
tb = S6.take("核对", daily_max=100, hourly_max=2, scope="u:bbb", now=T + 3)[0]
check(th[0] and th[1] and th[2] is None and tb, "每小时上限按人分开（scope = masker.key）：同一个人第 3 次不给、别人照常")
S6.fail(th[1], now=T + 4)
check(S6.take("核对", daily_max=100, hourly_max=2, scope="u:aaa", now=T + 5)[0] is not None,
      "失败退回的也包括这个人这一小时的窗口（失败不扣）")
check(S6.take("核对", daily_max=100, hourly_max=0, scope="u:ccc", now=T)[0] is None, "每人每小时最多 0 次 = 不调（跟以前一样）")
check(S6.take("核对", daily_max=100, hourly_max=2, scope="u:aaa", now=T + 3700)[0] is not None, "过了一小时：这个人又能核对了")

# ── v0.6.0：面板「每天上限」-1 = 不限（None / 负数都按不限算；0 照旧不调；不限时熔断 / 每小时上限照旧管）──
S9 = sp.Spend(None)
many = [S9.take("法官", daily_max=-1, now=T)[0] for _ in range(1000)]
check(all(x is not None for x in many) and S9.ledger.used("法官", now=T) == 1000,
      "每天上限 -1 = 不限：调 1000 次都不拦（面板「每天上限」填 -1）", S9.ledger.used("法官", now=T))
check(all(S9.take("核对", daily_max=v, now=T)[0] is not None for v in (-5, -99)),
      "小于 -1 的数按不限算（夹到边上：负的只当不限，不会变成不调）")
check(S9.take("重写", daily_max=None, now=T)[0] is not None, "每天上限 None（main.py 那边把负数换成 None）也是不限")
t0_ = S9.take("重写", daily_max=0, now=T)
check(t0_[0] is None and "0 次" in t0_[1], "0 照旧 = 不调（每天最多 0 次）", t0_)
check(S9.take("试判", unlimited=True, now=T)[0] is not None, "unlimited=True 照旧（老参数留着）")
S9b = sp.Spend(None)
for i in range(5):
    S9b.fail(S9b.take("法官", daily_max=None, now=T + i)[0], why="RuntimeError", now=T + i)
t9, w9, s9 = S9b.take("法官", daily_max=None, now=T + 6)
check(t9 is None and "先停 10 分钟" in w9 and s9, "不限的时候熔断照旧管：连着失败 5 次 → 先停 10 分钟（不给票）", w9)
S9c = sp.Spend(None)
h9 = [S9c.take("核对", daily_max=-1, hourly_max=2, scope="u:aaa", now=T + i)[0] for i in range(3)]
check(h9[0] and h9[1] and h9[2] is None, "不限的时候每小时上限照旧管：同一个人一小时 2 次，第 3 次不给")
S9.ok(S9.take("法官", daily_max=-1, now=T)[0], model="m")
ln9 = S9.line(("法官",), {"法官": None}, now=T)
check("（不限）" in ln9 and "上限 0" not in ln9, "状态那一行：上限是不限 → 写「（不限）」，不写「上限 0：不调」", ln9)
check("（不限）" in S9.line(("法官",), {"法官": -1}, now=T), "状态那一行：上限填 -1 也写「（不限）」")

S7 = sp.Spend(None)
S7.ok(S7.take("法官", daily_max=10, now=T)[0], model="deepseek-pro", resp=resp_with())
td7 = S7.today("法官", now=T)
check(td7["in"] == 1200 and td7["hit"] == 800 and td7["out"] == 300 and td7["nou"] == 0,
      "按 usage 记 token（AstrBot 的 TokenUsage：input_other / input_cached / output）", td7)
check((S7.ledger.stats(now=T)["models"].get("deepseek-pro") or {}).get("calls") == 1 and S7.d["model"]["法官"] == "deepseek-pro",
      "按模型也记一笔；记下这个用途最近用的模型")
S7.ok(S7.take("法官", daily_max=10, now=T)[0], model="m2", resp=types.SimpleNamespace(completion_text="一大段回复" * 50))
td7 = S7.today("法官", now=T)
check(td7["calls"] == 2 and td7["in"] == 1200 and td7["out"] == 300 and td7["nou"] == 1,
      "拿不到 usage：只记次数（不按字数估），记一笔「拿不到 token 数」", td7)
raw = types.SimpleNamespace(usage={"prompt_cache_hit_tokens": 40, "prompt_cache_miss_tokens": 60, "completion_tokens": 5})
S7.ok(S7.take("核对", daily_max=10, now=T)[0], model="m3", resp=types.SimpleNamespace(raw_completion=raw))
check(S7.today("核对", now=T)["hit"] == 40 and S7.today("核对", now=T)["in"] == 60, "DeepSeek 原始返回里的命中 / 没命中缓存也认")
check("拿不到 token 数" in S7.line(("法官",), {"法官": 10}, now=T), "状态那一行写着「拿不到 token 数」")

big = sp.Spend(None)
big.ok(big.take("法官", daily_max=60, now=T)[0], model="m",
       resp=resp_with(types.SimpleNamespace(input_other=123 * K, input_cached=98 * K, output=54 * K)))
big.fail(big.take("法官", daily_max=60, now=T)[0], why="TimeoutError", now=T)
for i in range(4):
    big.fail(big.take("法官", daily_max=60, now=T + 1 + i)[0], why="TimeoutError", now=T + 1 + i)
ln = big.line(("法官", "试判"), {"法官": 60}, now=T + 10)
check("法官 1 次（上限 60）" in ln and "token" in ln and "缓存" in ln and "失败 5 次" in ln and "连续失败先停着：法官" in ln and not LONG.search(ln),
      "状态那一行：次数 / 上限、约多少 token（缓存几成）、失败几次（不扣次数）、连续失败停到几点 —— 没有 5 位以上的数", ln)
check(sp.Spend(None).line(("试判",), {}, now=T) == "花费（今天）：还没额外调模型", "没调过：「还没额外调模型」")
v = big.view({"法官": {"limit": 60, "model": "", "chat_model": True}}, prices={"miss": 0.15, "hit": 0.003, "out": 0.6}, now=T + 10)
row = (v.get("uses") or [{}])[0]
check(row.get("today", {}).get("calls") == 1 and row.get("d7", {}).get("calls") == 1 and row.get("d30", {}).get("in") == 123 * K
      and (row.get("usd") or {}).get("today") and row.get("after") and row.get("model") == "m" and row.get("chat_model") is True
      and row.get("fails_in_row") == 5 and row.get("breaker_until") and v.get("today", {}).get("usd"),
      "花费页的数（批 9）：今天 / 7 天 / 30 天、估算花费、熔断到几点、到上限以后怎样、用的哪个模型", row)
check(sp.Spend.usd({"in": 1, "hit": 0, "out": 0}, {"miss": 0, "hit": 0, "out": 0}) is None, "没填价格：不估钱（只显示 token）")
S8 = sp.Spend(None)
S8.ok(S8.take("核对", daily_max=9, hourly_max=5, scope="u:zzz", now=T)[0], model="m")
n8 = S8.forget_scope("u:zzz")
check(n8 >= 2 and S8._win("核对", "u:zzz", T) == 0 and "u:zzz" not in S8.ledger.stats(now=T)["scopes"],
      "删数据：这个人的每小时窗口、按人记的次数都删掉", n8)
tmp = Path(tempfile.mkdtemp())
st1 = fk.JsonStore(tmp / "state.json", clock=ck.FK)
s1 = sp.Spend(st1)
s1.ok(s1.take("法官", daily_max=9, now=T)[0], model="m", resp=resp_with())
for i in range(5):
    s1.fail(s1.take("核对", daily_max=9, now=T + i)[0], why="RuntimeError", now=T + i)
st1.save(force=True)
s1b = sp.Spend(fk.JsonStore(tmp / "state.json", clock=ck.FK))
tdb = s1b.today("法官", now=T)
check(tdb["calls"] == 1 and tdb["in"] == 1200 and tdb["out"] == 300 and s1b.breaker("核对", now=T + 10) > 0
      and s1b.today("核对", now=T)["fail"] == 5,
      "落盘（state.json 的 ledger / spend 两节）：新建实例读回来今天的次数、token、失败数、熔断都还在", tdb)


# ═══════════════ 2 法官到上限 / 熔断：只会更轻（core 的拉黑庭）═══════════════
class FakeIO:
    """假法官：stop 里的那几审抛 SpendStop（到上限 / 熔断）；别的一律往重里判、把编了号的 [本人→机器人] 全引用上"""

    def __init__(self, stop=()):
        self.stop = set(stop)
        self.notes, self.logs, self.tasks, self.told, self.calls = [], [], [], [], []

    async def judge(self, system, text, timeout, meta):
        stage = "再审" if "（再审）" in system else ("二审" if "（二审）" in system else "一审")
        self.calls.append(stage)
        if stage in self.stop:
            raise sp.SpendStop("「法官」今天已经调了 60 次（上限）")
        part = text.split("【冷却期间他的话】")[-1] if stage == "再审" else text
        ids = [int(x) for x in re.findall(r"^\[#(\d+)\][^\n]*\[本人→机器人\]", part, re.M)]
        heavy = {"一审": "冷却", "再审": "删除", "二审": "删除"}[stage]
        return json.dumps({"verdict": heavy, "cites": ids, "kind": "辱骂找茬", "reason": "冲机器人骂人"}, ensure_ascii=False)

    async def notify(self, text):
        self.notes.append(text)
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
        return False

    def is_admin(self, uid):
        return uid == ADMIN

    def protected(self, uid):
        return ""

    def spawn(self, coro):
        t = asyncio.get_running_loop().create_task(coro)
        self.tasks.append(t)
        return t

    def log(self, text):
        self.logs.append(text)


def mkflow(io, cfg=None, scfg=None):
    dd = Path(tempfile.mkdtemp())
    st = bs.BlockStore(dd / "block.json", cfg=dict({"retrial_quiet_sec": 0, "delete_daily": 5}, **(scfg or {})))
    ml = bl.MsgLog(dd / "msgs.json")
    fl = bf.BlockCourt(st, ml, io, cfg=dict({"hold_sec": 30, "judge_timeout_sec": 2.0}, **(cfg or {})))
    fl.start_ts = 0
    return st, ml, fl


async def settle(io, sec=5.0):
    end = time.time() + sec
    while time.time() < end:
        live = [t for t in io.tasks if not t.done()]
        if not live:
            return True
        await asyncio.wait(live, timeout=max(0.05, end - time.time()))
    return False


def say(ml, uid, text, ago=300, mid=None):
    ml.note(uid, "阿木" if uid == A else "小橙", GU1, text, bj.TAG_OWN, mid=mid or f"{uid}-{ago}-{len(text)}", now=time.time() - ago)


async def flow_tests():
    print("\n[2 法官到上限 / 熔断：只会更轻（拉黑庭）]")
    io = FakeIO(stop={"一审"})
    st, ml, fl = mkflow(io)
    say(ml, A, "骂你 BAD")
    r = fl.file(A, "阿木", "骂我", GU1)
    await settle(io)
    c = st.case(r["case"])
    check(c["result"] == "放过" and "从轻放过" in str(c.get("result_why")) and "上限" in str(c.get("result_why"))
          and not st.gate(A) and not st.cooled_of(A) and st.judged_of(A) == 0,
          "法官到上限 / 熔断（SpendStop）→ 一审按没判成从轻放过：不冷却、不算被判过；原因写的是上限（不写「调不通」）", c)
    check(any("法官没判成" in x and "上限" in x for x in io.notes), "给管理员的那条写明：法官没判成（到上限了）", io.notes[-1:])
    io = FakeIO(stop={"一审"})
    st, ml, fl = mkflow(io, cfg={"fail_release": False})
    say(ml, A, "骂你 BAD")
    r = fl.file(A, "阿木", "骂我", GU1)
    await settle(io)
    c = st.case(r["case"])
    check(c["result"] == "没判成" and st.gate(A) == "cool" and not st.is_blocked_forever(A),
          "关了「法官没判成就放过」：没判成 → 只冷却、不升级（照旧）", c)
    io = FakeIO(stop={"再审"})
    st, ml, fl = mkflow(io)
    say(ml, A, "骂你 BAD", ago=90000)
    say(ml, A, "还骂 BAD", ago=300)
    r = fl.file(A, "阿木", "骂我", GU1)
    await settle(io)
    c = st.case(r["case"])
    check(c["result"] == "冷却" and c["state"] == "冷却中", "一审照常判冷却（法官没到上限）", c)
    for i, tt in enumerate(("接着骂 BAD", "再骂 BAD")):
        fl.evidence(A, {"t": time.time(), "mid": f"e{i}", "conv": GU1, "tag": bj.TAG_OWN, "text": tt})
        await asyncio.sleep(0.05)
    await settle(io, 4)
    c = st.case(r["case"])
    rt = (c.get("retrials") or [{}])[-1]
    check(io.calls.count("再审") >= 1 and rt.get("result") == "不动" and "上限" in str(rt.get("why")) and not st.is_blocked_forever(A)
          and st.gate(A) == "cool",
          "再审时法官到上限 / 熔断 → 不动（照旧冷却，绝不升级成永久不理）", (rt, io.calls))
    io = FakeIO(stop={"二审"})
    st, ml, fl = mkflow(io)
    st.mark_cooled(A, int(time.time()) - 3 * 86400)
    say(ml, A, "又来骂 BAD")
    r = fl.file(A, "阿木", "又骂", GU1)
    await settle(io)
    c = st.case(r["case"])
    check(r.get("stage") == "二审" and c["result"] == "放过" and not st.is_blocked_forever(A),
          "二审时法官到上限 / 熔断 → 按没判成从轻放过（不会被判永久不理）", c)


asyncio.run(flow_tests())

# ═══════════════ 3 block.json / msgs.json / lessons.json 的存档 ═══════════════
print("\n[3 存档：block.json 读坏了只读；每天一份 .bak；msgs / lessons 读坏了用备份]")
badp = Path(tempfile.mkdtemp()) / "block.json"
badp.write_text("{坏了", encoding="utf-8")
sb = bs.BlockStore(badp)
u_ = sb.start_cool(A, "阿木", "x", GU1, hours=1)
check(sb.broken and not u_ and not sb.save() and badp.read_text(encoding="utf-8") == "{坏了"
      and not (badp.parent / "backups").exists() and not fk.list_broken(badp),
      "block.json 读坏了：照旧只读不写、原文件一字不变（不改名、不备份、不拿备份顶上）")
gp = Path(tempfile.mkdtemp()) / "block.json"
sg = bs.BlockStore(gp)
sg.start_cool(A, "阿木", "x", GU1, hours=1)
first = gp.read_text(encoding="utf-8")
sg.start_cool(B, "小橙", "y", GU1, hours=1)
today = ck.FK.now().strftime("%Y%m%d")
bks = fk.list_backups(gp)
check(bks and bks[0]["day"] == today and (gp.parent / "backups" / bks[0]["name"]).read_text(encoding="utf-8") == first
      and B in json.loads(gp.read_text(encoding="utf-8"))["cool"],
      "block.json 正常写盘：每次改动照旧立刻写；当天第一次写之前把旧的备份成 backups/block.bak-当天.json", bks)
check(not list(gp.parent.glob(".block.json.*.tmp")) and not (gp.parent / "block.tmp").exists(), "写完没有临时文件留下（临时文件 + fsync + os.replace）")
sg.start_cool("10003", "阿三", "z", GU1, hours=1)
check(len(fk.list_backups(gp)) == 1, "同一天只备份一次（第一次写之前的那份）")

mp = Path(tempfile.mkdtemp()) / "msgs.json"
warns = []
m1 = bl.MsgLog(mp, warn=warns.append)
m1.note(A, "阿木", GU1, "第一句", bj.TAG_OWN, mid="m1")
m1.save(force=True)
m1.note(A, "阿木", GU1, "第二句", bj.TAG_OWN, mid="m2")
m1.save(force=True)
mp.write_text("{坏了", encoding="utf-8")
m2 = bl.MsgLog(mp, warn=warns.append)
check((m2.users.get(A) or {}).get("own") and fk.list_broken(mp) and any("读坏了" in w and "备份" in w for w in warns)
      and (json.loads(mp.read_text(encoding="utf-8")).get("users") or {}).get(A),
      "msgs.json 读坏了：坏的改名 .broken 留着、用备份（以前：当成空的，下一次一写全没了），主文件马上写回去", warns)
m2.note(A, "阿木", GU1, "第三句", bj.TAG_OWN, mid="m3")
text, ver = m2.dump()
m2.note(A, "阿木", GU1, "第四句", bj.TAG_OWN, mid="m4")  # 写盘期间又改了
m2.done(fs.write_json_text(mp, text), ver)
check(m2.dirty and "第三句" in mp.read_text(encoding="utf-8"), "存档循环：事件循环里序列化、线程里写；写盘期间又改了 → 还算脏（下一轮再写）")
text, ver = m2.dump()
m2.done(fs.write_json_text(mp, text), ver)
check(not m2.dirty and "第四句" in mp.read_text(encoding="utf-8") and m2.dump() == (None, 0), "下一轮写上了、不脏了；没改过就不写")

lp = Path(tempfile.mkdtemp()) / "lessons.json"
lw = []
L1 = ls.LessonStore(lp, warn=lw.append)
L1.lessons.append({"id": "x1", "kind": "事实", "uid": A, "wrong": "1944 年", "right": "1945 年", "t": T})
L1.save()
L1.lessons.append({"id": "x2", "kind": "事实", "uid": B, "wrong": "8000 米", "right": "8848 米", "t": T})
L1.save()
check("\n " in lp.read_text(encoding="utf-8") and len(json.loads(lp.read_text(encoding="utf-8"))["lessons"]) == 2,
      "lessons.json 照旧 indent=1（每次改动立刻写，fishkit 原子写）")
lp.write_text("{坏了", encoding="utf-8")
L2 = ls.LessonStore(lp, warn=lw.append)
check([x["id"] for x in L2.lessons] == ["x1"] and fk.list_broken(lp) and any("读坏了" in w for w in lw)
      and json.loads(lp.read_text(encoding="utf-8"))["lessons"][0]["id"] == "x1",
      "lessons.json 读坏了：坏的隔离成 .broken、用当天第一次写之前的那份备份，主文件写回去", ([x["id"] for x in L2.lessons], lw))
if hasattr(os, "geteuid") and os.geteuid() != 0:
    before = lp.read_text(encoding="utf-8")
    os.chmod(lp, 0)
    try:
        L3 = ls.LessonStore(lp, warn=lw.append)
        L3.lessons.append({"id": "x9", "kind": "事实", "uid": A})
        saved = L3.save()
    finally:
        os.chmod(lp, 0o644)
    check(L3.readonly and not saved and lp.read_text(encoding="utf-8") == before and any("读不了" in w for w in lw),
          "lessons.json 读不了（被占着）：这次只读不写，不拿空的把好存档盖掉（以前：当成空的、下一次一写全没了）")
else:
    check(True, "（root 跑的：读不了的那一项没法模拟，跳过）")

# ═══════════════ 4 main.py 这一层（假的 astrbot 包）═══════════════
print("\n[4 main.py 这一层（假的 astrbot 包顶上，不是真 AstrBot）]")
try:
    MAIN = fa.load_main(d)
    err = ""
except Exception as e:  # noqa: BLE001
    MAIN, err = None, repr(e)
check(MAIN is not None, "main.py 在假的 astrbot 包上能导入", err)
JUDGE_OK = json.dumps({"real": True, "checkable": True, "evidence": 2, "verdict": "机器人错了", "wrong": "1944 年", "right": "1945 年",
                       "topic": "二战 结束"}, ensure_ascii=False)


class LCtx(fa.Ctx):
    """假 Context：llm_generate 可以慢、抛错、回 role=err、一直不回；带 TokenUsage；记下每一次调用"""

    def __init__(self):
        super().__init__(admins=(ADMIN,))
        self.mode, self.delay, self.calls = "ok", 0.0, []
        self.usage = USAGE
        self.reply = JUDGE_OK

    async def llm_generate(self, chat_provider_id=None, prompt=None, system_prompt=None):
        self.calls.append({"pid": chat_provider_id, "prompt": prompt, "system": system_prompt})
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.mode == "boom":
            raise RuntimeError("接口挂了")
        if self.mode == "hang":
            await asyncio.sleep(1000)
        return types.SimpleNamespace(completion_text=self.reply, role="err" if self.mode == "err" else "assistant",
                                     usage=self.usage)

    async def get_using_provider_async(self, umo=None):
        """拉黑庭开庭时不知道会话（meta 里没有 conv）→ 法官用 AstrBot 默认的对话模型"""
        return types.SimpleNamespace(meta=lambda: types.SimpleNamespace(id="fake-default"))


STARS = []


def mkstar(cfg=None, ctx=None, dd=None):
    ctx = ctx or LCtx()
    dd = Path(dd or tempfile.mkdtemp())
    keep = MAIN.StarTools
    MAIN.StarTools = types.SimpleNamespace(get_data_dir=lambda name: dd / name)
    try:
        s = MAIN.FatfishCourt(ctx, cfg if cfg is not None else {})
    finally:
        MAIN.StarTools = keep
    STARS.append(s)
    return ctx, s


def case_of(i, uid=None):
    return {"id": f"c{i}", "conv": GU1, "uid": uid or str(20001 + i), "name": f"群友{i}", "private": False,
            "her": "二战是 1944 年结束的", "his": "你说错了，是 1945 年", "prompt": "二战哪年结束"}


async def drain(star, sec=5.0):
    end = time.time() + sec
    while time.time() < end:
        live = [t for t in list(star._tasks) if not t.done() and star._kinds.get(t) != "FatfishCourt._boot_later"]
        if not live:
            return True
        await asyncio.wait(live, timeout=max(0.05, end - time.time()))
    return False


class DEvent(fa.Event):
    """发送前的事件：这一轮的结果（模型回的）可以读、可以换"""

    def __init__(self, *a, reply="", **k):
        super().__init__(*a, **k)
        self.res = types.SimpleNamespace(chain=[fa.Plain(text=reply)], is_llm_result=lambda: True)
        self.cleared = False

    def get_result(self):
        return self.res

    def set_result(self, r):
        self.cleared = True
        self.res = None


DIGITS = {"kind": "digits", "desc": "只发一个数字", "nums": []}


async def main_tests():
    # ── 核对：先占名额、并发不超、失败不扣 ──
    ctx, s = mkstar({"fixup": {"judge_daily_max": 3, "judge_hourly_per_user": 50}})
    ctx.delay = 0.05
    res = await asyncio.gather(*[s._screen(case_of(i), [], GU1) for i in range(20)])
    check(len(ctx.calls) == 3 and s.ledger.used("核对") == 3 and sum(1 for x in res if x) == 3,
          "核对：并发 20 个、每天最多 3 次 → 只调了 3 次模型（先占名额再调）", (len(ctx.calls), s.ledger.used("核对")))
    ctx2, s2 = mkstar()
    ctx2.mode = "boom"
    v = await s2._screen(case_of(1), [], GU1)
    td = s2.spend.today("核对")
    check(v is None and td["calls"] == 0 and td["fail"] == 1 and s2._today()["judge_errors"] == 1,
          "核对的模型抛错：这次没核对成、退回名额（失败不扣）、记一次失败", td)
    ctx2.mode = "err"
    v = await s2._screen(case_of(2), [], GU1)
    td = s2.spend.today("核对")
    check(v is None and td["calls"] == 0 and td["fail"] == 2, "模型回 role=err：一样算失败、不扣", td)
    ctx2.mode = "hang"
    try:
        await s2._judge_llm("sys", "卷宗", 0.05, {"conv": GU1})
        to = False
    except asyncio.TimeoutError:
        to = True
    tdj = s2.spend.today("法官")
    check(to and tdj["calls"] == 0 and tdj["fail"] == 1, "法官超时：往外抛超时（judge_block 记「法官超时」）、退回名额、记一次失败", tdj)
    ctx2.mode = "ok"
    v = await s2._screen(case_of(3), [], GU1)
    td = s2.spend.today("核对")
    check(v and td["calls"] == 1 and td["in"] == 1200 and td["hit"] == 800 and td["out"] == 300,
          "调成了：占一次名额、按 usage 记 token（假的 resp 带 TokenUsage）", td)
    ctx2.usage = None
    await s2._screen(case_of(4), [], GU1)
    td = s2.spend.today("核对")
    check(td["calls"] == 2 and td["in"] == 1200 and td["nou"] == 1, "模型拿不到 usage：只记次数", td)
    ctx3, s3 = mkstar({"fixup": {"judge_hourly_per_user": 2}})
    tks = [s3._check_take(A)[0] for _ in range(3)]
    other = s3._check_take(B)[0]
    check(tks[0] and tks[1] and tks[2] is None and other, "同一个人一小时最多核对 2 次（按 masker.key 分开算、窗口落盘）：第 3 次只立案不核对，别人照常")
    lg = s3.st.data.get("ledger", {})
    keys = list(lg.get("win") or {}) + [k for day in (lg.get("days") or {}).values() for k in (day.get("scopes") or {})]
    check(keys and any(s3._uscope(A) in k for k in keys) and not any(re.search(r"\d", k) for k in keys),
          "账本里按人的键是 masker.key（12 个字母），没有 QQ 号", keys)
    for t_ in tks + [other]:
        s3.spend.cancel(t_)

    # ── 核对到上限：只立案不核对（立案那一行写原因，日志每天只说一次）──
    ctx4, s4 = mkstar({"fixup": {"judge_daily_max": 1}})
    n0 = len(fa.LOG.lines)
    T4 = time.time()
    for uid, nm, her in ((A, "阿木", "二战是 1944 年结束的"), (B, "小橙", "珠峰是 8000 米高")):
        e = fa.Event(uid, name=nm, gid=G1, text="你说错了，不是这个数", self_id=BOT)
        s4.court.on_reply(e.unified_msg_origin, uid, her, prompt="问一下", now=T4 - 30)
        s4._on_message(e)
    await drain(s4)
    lines = fa.LOG.lines[n0:]
    filed = [x for x in lines if "[纠错] 立案" in x]
    check(len(filed) == 2 and "→ 判断模型核对" in filed[0] and "只记不核对" in filed[1] and "上限" in filed[1] and len(ctx4.calls) == 1,
          "核对到上限：第二案只立案、不核对（立案那一行写原因），模型只调了一次", filed)
    said = [x for x in lines if "这条今天只说一次" in x]
    check(len(said) == 1 and said[0].startswith("[纠错]") and "只立案、不核对" in said[0] and not any("出错" in x for x in said),
          "到上限那句日志：今天只说一次、写清以后怎样（不带「出错」）", said)

    # ── 法官：每天上限、试判不吃名额、熔断 ──
    ctx5, s5 = mkstar({"block": {"judge_daily_max": 2}})
    n0 = len(fa.LOG.lines)
    outs = []
    for _ in range(4):
        try:
            outs.append(await s5._judge_llm("sys", "卷宗", 5, {"conv": GU1}))
        except MAIN.SpendStop as e:
            outs.append(e)
    check(len(ctx5.calls) == 2 and isinstance(outs[2], MAIN.SpendStop) and "上限" in outs[2].why and s5.ledger.used("法官") == 2,
          "法官每天最多 2 次（block.judge_daily_max）：第 3 次不调模型、抛 SpendStop（拉黑庭按没判成处理）", outs)
    lines = fa.LOG.lines[n0:]
    check(sum("这条今天只说一次" in x for x in lines) == 1 and any(x.startswith("[法庭]") and "从轻放过" in x for x in lines),
          "法官到上限：日志说一次（[法庭]，写清一审 / 二审从轻放过、再审不动）", [x for x in lines if "只说一次" in x])
    await s5._judge_llm("sys", "卷宗", 5, {"conv": GU1, "use": MAIN.USE_TRY})
    check(s5.spend.today("试判")["calls"] == 1 and s5.ledger.used("法官") == 2 and len(ctx5.calls) == 3,
          "试判（/法庭 自检）记在「试判」上，不吃法官的名额")
    ctx6, s6 = mkstar()
    ctx6.mode = "boom"
    n0 = len(fa.LOG.lines)
    for _ in range(5):
        try:
            await s6._judge_llm("sys", "卷宗", 5, {"conv": GU1})
        except Exception:  # noqa: BLE001
            pass
    try:
        await s6._judge_llm("sys", "卷宗", 5, {"conv": GU1})
        stopped = ""
    except MAIN.SpendStop as e:
        stopped = e.why
    brk = [x for x in fa.LOG.lines[n0:] if "连着失败" in x]
    check("先停" in stopped and len(ctx6.calls) == 5 and s6.spend.today("法官")["fail"] == 5 and s6.spend.today("法官")["calls"] == 0,
          "法官连着失败 5 次 → 熔断 10 分钟：第 6 次不调模型、直接没判成；5 次失败都没扣名额", stopped)
    check(len(brk) == 1 and brk[0].startswith("[法庭]") and not any("出错" in x for x in brk) and not LONG.search(brk[0]),
          "熔断那一下：日志说一次（不带「出错」，e2e 把带 [法庭] / [纠错] 又带「出错」的行当报错）", brk)
    ctx7, s7 = mkstar({"block": {"judge_daily_max": 0}})
    s7.msglog.note(A, "阿木", GU1, "骂你 BAD", bj.TAG_OWN, mid="a1", now=time.time() - 300)
    r = s7.flow.file(A, "阿木", "骂人", GU1)
    await drain(s7)
    c = s7.store.case(r.get("case")) or {}
    check(r.get("result") == "立案" and c.get("result") == "放过" and "从轻放过" in str(c.get("result_why"))
          and "0 次" in str(c.get("result_why")) and not s7.store.gate(A) and not ctx7.calls,
          "外壳接上了：法官每天 0 次 → 开庭照旧（占位）、不调模型，一审按没判成从轻放过", c)

    # ── 重写：每天上限，到了不重写（照旧「这条不发」）──
    ctx8, s8 = mkstar({"fixup": {"rewrite_daily_max": 1}})
    ctx8.reply = "8"
    outs = []
    for i in range(2):
        e = DEvent(A, name="阿木", gid=G1, text="请在 60 秒内发送 3+5 的运算结果 否则移出", self_id=BOT, reply="我也不知道呢")
        e.extra["fatfish_fixup_fx"] = {"con": dict(DIGITS), "q": "请在 60 秒内发送 3+5 的运算结果 否则移出"}
        n0 = len(fa.LOG.lines)
        await s8._on_decorate(e)
        outs.append((e.res.chain[0].text if e.res else None, e.cleared, e.stopped, fa.LOG.lines[n0:]))
    check(outs[0][0] == "8" and not outs[0][1] and len(ctx8.calls) == 1, "重写：取不出数字 → 让对话模型重写一次（算一次）", outs[0][:3])
    check(outs[1][1] and outs[1][2] and len(ctx8.calls) == 1 and any("这条不发" in x for x in outs[1][3])
          and any("只说一次" in x for x in outs[1][3]),
          "重写到上限：不重写，照旧走「这条不发」（日志说一次）", outs[1])
    check(s8.spend.today("重写")["calls"] == 1, "重写记在账本的「重写」上")

    # ── 状态那一行 + 面板的数 ──
    ctx9, s9 = mkstar()
    ctx9.usage = types.SimpleNamespace(input_other=123 * K, input_cached=98 * K, output=54 * K)
    await s9._judge_llm("sys", "卷宗", 5, {"conv": GU1})
    await s9._screen(case_of(5), [], GU1)
    stc, stf = s9.court_status_text(), s9.status_text()
    lc = [x for x in stc.splitlines() if x.startswith("花费")]
    lf = [x for x in stf.splitlines() if x.startswith("花费")]
    check(lc and "法官 1 次（上限 60）" in lc[0] and "token" in lc[0] and not LONG.search(stc),
          "「/法庭」状态多一行花费：法官今天几次 / 上限、约多少 token；整段没有 5 位以上的数", lc)
    # 11-27 复查（统一做法一.3）：这里核对没选模型（用对话模型）、上限还是默认的 200 → 按 MAIN.CHECK_CHAT_MAX（50）算
    check(lf and f"核对 1 次（上限 {MAIN.CHECK_CHAT_MAX}）" in lf[0] and "重写 0 次（上限 30）" in lf[0] and not LONG.search(stf),
          "「/纠错」状态多一行花费：核对、重写今天几次 / 上限；整段没有 5 位以上的数", lf)
    snap = s9.snapshot().get("spend") or {}
    uses = {x.get("use"): x for x in snap.get("uses") or []}
    check(set(uses) == {"核对", "重写", "法官", "试判"} and uses["法官"]["today"]["in"] == 123 * K and uses["法官"]["limit"] == 60
          and uses["核对"]["chat_model"] is True and snap.get("price", {}).get("out") == 0.6 and snap.get("today", {}).get("usd"),
          "面板 state 里带花费页的数（四个用途、今天的 token、上限、用的是不是对话模型、价格、估算花费）", snap.get("today"))

    # ── _judge_pid：先用异步的 get_using_provider_async ──
    class PCtx(LCtx):
        async def get_current_chat_provider_id(self, umo):
            raise RuntimeError("没有对话模型")

        async def get_using_provider_async(self, umo=None):
            return types.SimpleNamespace(meta=lambda: types.SimpleNamespace(id="async-prov"))

        def get_using_provider(self, umo=None):
            return types.SimpleNamespace(meta=lambda: types.SimpleNamespace(id="sync-prov"))

    class QCtx(LCtx):
        get_using_provider_async = None  # 老版本：没有异步的

        def get_using_provider(self, umo=None):
            return types.SimpleNamespace(meta=lambda: types.SimpleNamespace(id="sync-prov"))

    _, sp1 = mkstar(ctx=PCtx())
    _, sq1 = mkstar(ctx=QCtx())
    check(await sp1._judge_pid("") == "async-prov" and await sq1._judge_pid("") == "sync-prov",
          "法官没选模型、也不知道会话：先 await get_using_provider_async，没有这个接口才退回同步的（已废弃）")

    # ── 账本落进 state.json：新建实例读回来还在 ──
    dd = Path(tempfile.mkdtemp())
    _, sa = mkstar(dd=dd)
    await sa._judge_llm("sys", "卷宗", 5, {"conv": GU1})
    await sa.terminate()
    _, sb_ = mkstar(dd=dd)
    tdx = sb_.spend.today("法官")
    check(tdx["calls"] == 1 and tdx["in"] == 1200 and tdx["hit"] == 800 and tdx["out"] == 300,
          "账本落进 state.json：新建实例读回来今天的次数和 token 还在（重启不丢）", tdx)
    sj = json.loads((dd / MAIN.PLUGIN_NAME / "state.json").read_text(encoding="utf-8"))
    check(sj.get("schema") == MAIN.STATE_SCHEMA and "ledger" in sj and "spend" in sj and sj.get("version") == MAIN.VERSION
          and isinstance(sj.get("stats"), dict),
          "state.json：带 schema 版本，统计、花费账本（ledger）、熔断（spend）都在里面", list(sj))

    # ── v0.3.2 老格式的 state.json：原样迁移 ──
    dd2 = Path(tempfile.mkdtemp())
    pdir = dd2 / MAIN.PLUGIN_NAME
    pdir.mkdir(parents=True)
    day = MAIN.clock.day_of()
    old = {
        "stats": dict({k: 0 for k in MAIN.STATS}, day=day, cases=3, screened=2),
        "cases": [{"id": "1-1", "conv": GU1, "uid": A, "name": "阿木", "his": "你说错了", "her": "二战是 1944 年结束的", "t": int(time.time())}],
        "admin_names": {ADMIN: ["管理员甲"]},
        "selftest": {"t": int(time.time()), "judge": "假法官", "repeat": 1, "summary": {"line": "全对"}, "text": "x"},
        "version": "0.3.2",
    }
    (pdir / "state.json").write_text(json.dumps(old, ensure_ascii=False), encoding="utf-8")
    _, sm = mkstar(dd=dd2)
    check(sm.stats.get("cases") == 3 and sm._today()["screened"] == 2 and any(c_.get("id") == "1-1" for c_ in sm.court.log)
          and sm.admin_names.get(ADMIN) == ["管理员甲"] and (sm.selftest_last or {}).get("judge") == "假法官",
          "v0.3.2 老格式（没写 schema）：stats / cases / admin_names / selftest 原样读回来")
    sm._save(force=True)
    new = json.loads((pdir / "state.json").read_text(encoding="utf-8"))
    check(new.get("schema") == MAIN.STATE_SCHEMA and new["stats"]["cases"] == 3 and new["admin_names"] == {ADMIN: ["管理员甲"]}
          and new["selftest"]["judge"] == "假法官" and any(c_.get("id") == "1-1" for c_ in new["cases"]) and "ledger" in new,
          "迁移以后写回去：补上 schema、账本，老的几样一样不少", list(new))
    bak = [b["name"] for b in fk.list_backups(pdir / "state.json")]
    vb = next((n for n in bak if n.endswith("-v032.json")), "")
    check(vb and json.loads((pdir / "backups" / vb).read_text(encoding="utf-8")) == old, "迁移之前留了一份 .bak（原样的老文件）", bak)

    # ── 删数据：备份里也没有他的话 ──
    dd3 = Path(tempfile.mkdtemp())
    _, sf = mkstar(dd=dd3)
    sf.msglog.note(A, "阿木", GU1, "秘密的一句 QZX", bj.TAG_OWN, mid="z1")
    sf.msglog.save(force=True)
    sf.msglog.note(A, "阿木", GU1, "又一句 QZX", bj.TAG_OWN, mid="z2")
    sf.msglog.save(force=True)
    had = any("QZX" in p.read_text(encoding="utf-8") for p in (sf.data_dir / "backups").glob("*.json"))
    sf.forget_user(A)
    left = [p.name for p in (sf.data_dir / "backups").glob("*.json") if "QZX" in p.read_text(encoding="utf-8")]
    check(had and not left and "QZX" not in sf.msglog.path.read_text(encoding="utf-8") and fk.list_backups(sf.msglog.path),
          "删数据（忘记我 / 管理员删）以后：每日备份里也没有他的话了（删掉旧的、按删干净的现在备份一份）", left)

    # ── 存档循环在线程里写盘的时候又删了数据（马上写）：线程那份旧的不会晚一步留在盘上 ──
    _, sr = mkstar()
    sr.court.log.append({"id": "9-1", "conv": GU1, "uid": A, "name": "阿木", "his": "QZY 的原话", "her": "x", "t": int(time.time())})
    sr._dirty = True
    orig = MAIN.fk._write_json_text

    def slow_thread(*a, **k):
        if threading.current_thread() is not threading.main_thread():
            time.sleep(0.3)
        return orig(*a, **k)

    MAIN.fk._write_json_text = slow_thread
    try:
        fut = asyncio.ensure_future(sr._flush())
        await asyncio.sleep(0.1)
        sr.forget_user(A)
        await fut
    finally:
        MAIN.fk._write_json_text = orig
    check("QZY" not in (sr.data_dir / "state.json").read_text(encoding="utf-8"),
          "state.json：线程正在写旧的那份时删了他的数据（马上写）→ 线程写完以后再写一次最新的（删掉的不会回来）")
    sr.msglog.note(A, "阿木", GU1, "要删的一句 QZY", bj.TAG_OWN, mid="y1")
    keep_w = MAIN.write_json_text

    def slow_w(p, text):
        time.sleep(0.3)
        return keep_w(p, text)

    MAIN.write_json_text = slow_w
    try:
        fut = asyncio.ensure_future(sr._flush(msgs=True))
        await asyncio.sleep(0.15)
        sr.forget_user(A)
        await fut
    finally:
        MAIN.write_json_text = keep_w
    check("QZY" not in sr.msglog.path.read_text(encoding="utf-8"), "msgs.json：同样（线程那份旧的写完以后，再写一次删干净的）")

    # ── 关插件：在途的庭审最多再等一会儿自然收尾 ──
    ctxd, sd = mkstar()
    ctxd.delay = 0.3
    ctxd.reply = json.dumps({"verdict": "放过", "cites": [], "kind": "无", "reason": "斗嘴"}, ensure_ascii=False)
    sd.msglog.note(A, "阿木", GU1, "你好", bj.TAG_OWN, mid="d1", now=time.time() - 60)
    r = sd.flow.file(A, "阿木", "测试", GU1)
    await asyncio.sleep(0.05)
    t0 = time.time()
    await sd.terminate()
    c = sd.store.case(r.get("case")) or {}
    check(c.get("state") == "结案" and c.get("verdict") == "放过" and c.get("result") == "放过" and len(ctxd.calls) == 1
          and time.time() - t0 < 4 and sd.spend.today("法官")["calls"] == 1,
          "关插件（WebUI 改配置会热重载）时在途的一审：再等一会儿自然收尾（法官判完才走，不留「审理中」）", c)
    ctxh, sh = mkstar()
    ctxh.mode = "hang"
    keep = MAIN.DRAIN_SEC
    MAIN.DRAIN_SEC = 0.3
    try:
        sh.msglog.note(A, "阿木", GU1, "你好", bj.TAG_OWN, mid="h1", now=time.time() - 60)
        r = sh.flow.file(A, "阿木", "测试", GU1)
        await asyncio.sleep(0.05)
        t0 = time.time()
        await sh.terminate()
        el = time.time() - t0
    finally:
        MAIN.DRAIN_SEC = keep
    c = sh.store.case(r.get("case")) or {}
    tdh = sh.spend.today("法官")
    check(c.get("state") == "审理中" and el < 3 and tdh["calls"] == 0 and tdh["fail"] == 0,
          "法官一直不回：等满了照旧取消（卡在「审理中」，开机收尾按没判成冷却那条路不变）；被取消的退回名额、不算失败", (c.get("state"), el, tdh))
    disk = json.loads((sh.data_dir / "state.json").read_text(encoding="utf-8"))
    bys = [(dd_.get("by") or {}).get("法官") or {} for dd_ in ((disk.get("ledger") or {}).get("days") or {}).values()]
    check(bys and all(int(b_.get("calls") or 0) == 0 for b_ in bys), "关插件最后那次存档是退回名额以后的样子（先等取消走完再存）", bys)
    for x in STARS:
        try:
            await x.terminate()
        except Exception:  # noqa: BLE001
            pass


if MAIN is not None:
    asyncio.run(main_tests())

# ═══════════════ 文件 ═══════════════
print("\n[文件]")
me = Path(__file__).resolve()
txt = me.read_text(encoding="utf-8")
check(not re.findall(r"\d{6,}", txt), "这个测试文件里没有 6 位以上的数（号码都是编的 5 位数）", re.findall(r"\d{6,}", txt)[:3])
for name in ("spend.py", "clock.py", "files.py"):
    src = (d / "core" / name).read_text(encoding="utf-8")
    check(not re.search(r"^\s*import logging|getLogger|^\s*import astrbot|^\s*from astrbot|self\.config\b|_conf_schema", src, re.M)
          and not re.findall(r"\d{6,}", src),
          f"core/{name}：纯逻辑（不碰 AstrBot、不读插件配置、不用 logging）、没有 6 位以上的数")
msrc = (d / "main.py").read_text(encoding="utf-8")
check("fk.JsonStore(self.state_file" in msrc and "os.replace(tmp, self.state_file)" not in msrc
      and "self.context.get_using_provider()" in msrc and "get_using_provider_async" in msrc,
      "main.py：state.json 换成 fishkit 的 JsonStore；法官的模型先用异步的 get_using_provider_async（同步的只当退路）")

ok = sum(1 for c_, _ in RES if c_)
bad = [m_ for c_, m_ in RES if not c_]
print("\n" + "=" * 60)
print(f"  结果：{ok} 项过了" + (f"，{len(bad)} 项没过" if bad else "，全过"))
for m_ in bad:
    print("    -", m_)
print("=" * 60)
sys.exit(1 if bad else 0)
