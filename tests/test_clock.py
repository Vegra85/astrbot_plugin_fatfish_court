#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""时区（court-C4 / 统一做法一.5「时区」）的单测（不用装 AstrBot、不连外网，几秒钟）：python tests/test_clock.py [插件目录 默认上一层]
查：core/clock.py 设成 UTC / 北京时间时，md、day_of、案号、通知里的「到 X月X日 HH:MM 自动恢复」、凌晨 3 点切天、夜里不打扰的钟点、
每天开庭几次的「今天」、教训的日期、卷宗里的时间、纠错庭给判断模型的【现在】（带时区名）各算各的；
不设时（单测默认）跟本机时间一模一样（以前的行为）；main.py 开机 / 刷新配置时跟 AstrBot 配的 timezone 走
（Asia/Shanghai → 北京时间、UTC → UTC、写错的 / 没配的 → fishkit 退回北京时间，开机日志说一句）。
号码都是编的 5 位数，名字都是编的。"""

import asyncio
import calendar
import json
import re
import sys
import tempfile
import time
import types
from datetime import timezone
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
from core import court as ct  # noqa: E402
from core import lessons as ls  # noqa: E402

RES = []


def check(c, m, why=""):
    RES.append((bool(c), m))
    print(("  [过]   " if c else "  [没过] ") + m + ("" if c or not why else f"\n           {str(why)[:700]}"))


A, B, ADMIN = "10001", "10002", "10009"
GU1 = "aiocqhttp:GroupMessage:75011"
UTC = timezone.utc
BJ = fk.BEIJING
HOUR = 3600
# 世界时 11-26 20:30 = 北京时间 11-27 04:30（同一个时刻，两个时区差了一天）
T = calendar.timegm((2026, 11, 26, 20, 30, 0))
CASE = {"name": "小李", "his": "你说错了，现在是早上", "her": "现在是晚上八点半", "how": "它刚回过他", "prompt": "现在几点"}


def lt(f, t):
    return time.strftime(f, time.localtime(t))


# ═══════════════ 1 不设（单测默认）= 本机时间，跟以前一样 ═══════════════
print("[1 不设时区（单测默认）：跟本机时间一模一样]")
ck.set_tz(None)
check(ck.tz() is None and ck.label() == "本机时间", "没设：tz 是 None、叫「本机时间」")
check(bs.md(T) == lt("%m-%d %H:%M", T) and bs.day_of(T) == lt("%Y-%m-%d", T) and ck.hour(T) == time.localtime(T).tm_hour,
      "md / day_of / 钟点 = time.localtime（以前就是这样算的）", (bs.md(T), lt("%m-%d %H:%M", T)))
check(bj._md(T) == lt("%m-%d %H:%M", T) and ls._day(T) == lt("%Y-%m-%d", T) and ls._md(T) == lt("%m-%d", T),
      "卷宗里的时间、教训的日期：也一样")
inp = ct.screen_input(CASE, [], now=T)
check(f"【现在】{lt('%Y-%m-%d %H:%M %A', T)}（本机时间；判跟日期、钟点有关的对错以这个为准）" in inp,
      "【现在】那一行跟以前一字不差", inp.splitlines()[0])
check(bs.md(0) == "" and bs.md(None) == "" and bs.md(float("inf")) == "" and bs.md("x") == "", "md：空的 / 离谱的时间 → 空串（不抛异常）")

# ═══════════════ 2 UTC / 北京时间各算各的 ═══════════════
print("\n[2 设成 UTC / 北京时间：同一个时刻各算各的]")
ck.set_tz(UTC, "UTC")
u = {"md": bs.md(T), "day": bs.day_of(T), "hour": ck.hour(T), "cid": bs.BlockStore(Path(tempfile.mkdtemp()) / "b.json").new_cid(T),
     "till": bf.verdict_text("冷却", T, "一审", "辱骂找茬"), "bj": bj._md(T), "lday": ls._day(T), "lmd": ls._md(T),
     "inp": ct.screen_input(CASE, [], now=T)}
ck.set_tz(BJ, "北京时间")
b = {"md": bs.md(T), "day": bs.day_of(T), "hour": ck.hour(T), "cid": bs.BlockStore(Path(tempfile.mkdtemp()) / "b.json").new_cid(T),
     "till": bf.verdict_text("冷却", T, "一审", "辱骂找茬"), "bj": bj._md(T), "lday": ls._day(T), "lmd": ls._md(T),
     "inp": ct.screen_input(CASE, [], now=T)}
check(u["md"] == "11-26 20:30" and b["md"] == "11-27 04:30", "md：UTC 11-26 20:30 / 北京 11-27 04:30", (u["md"], b["md"]))
check(u["day"] == "2026-11-26" and b["day"] == "2026-11-27", "day_of（每日计数的「今天」）：差了一天", (u["day"], b["day"]))
check(u["hour"] == 20 and b["hour"] == 4, "钟点：20 点 / 4 点", (u["hour"], b["hour"]))
check(u["cid"].startswith("1126-2030-") and b["cid"].startswith("1127-0430-"), "案号里的时间也跟着时区", (u["cid"], b["cid"]))
check("到 11月26日 20:30 自动恢复" in u["till"] and "到 11月27日 04:30 自动恢复" in b["till"],
      "给他的系统消息「到 X月X日 HH:MM 自动恢复」按配的时区写（以前按机器本地时区，机器是 UTC 时差 8 小时）", (u["till"], b["till"]))
check(u["bj"] == "11-26 20:30" and b["bj"] == "11-27 04:30", "卷宗里的时间（法官看的）跟着时区", (u["bj"], b["bj"]))
check(u["lday"] == "2026-11-26" and b["lday"] == "2026-11-27" and u["lmd"] == "11-26" and b["lmd"] == "11-27",
      "教训的日期（每人每天几条、给模型看的「哪天」）跟着时区")
check("【现在】2026-11-26 20:30" in u["inp"] and "（UTC 时间；判跟日期、钟点有关的对错以这个为准）" in u["inp"],
      "纠错庭的【现在】：UTC 时写「UTC 时间」", u["inp"].splitlines()[0])
check("【现在】2026-11-27 04:30" in b["inp"] and "（北京时间；判跟日期、钟点有关的对错以这个为准）" in b["inp"],
      "纠错庭的【现在】：北京时间（跟对话模型拿到的「现在」一个时区，不会把说对的钟点判成错的）", b["inp"].splitlines()[0])
check(ck.FK.now(T).strftime("%Y-%m-%d %H") == "2026-11-27 04" and ck.FK.day(T) == "2026-11-27" and ck.FK.label() == "北京时间",
      "交给 fishkit 的钟（每日备份的文件名、花费账本的「今天」）也跟着时区")

# ── 凌晨 3 点切天（判删除数「分布在几天」）──
t1 = calendar.timegm((2026, 11, 26, 18, 50, 0))  # 北京 11-27 02:50 / UTC 11-26 18:50
t2 = calendar.timegm((2026, 11, 26, 19, 10, 0))  # 北京 11-27 03:10 / UTC 11-26 19:10
ok2 = [{"t": t1, "text": "x"}, {"t": t2, "text": "y"}]
S = bs.BlockStore(Path(tempfile.mkdtemp()) / "b.json", cfg={"delete_min_total": 2, "delete_min_days": 2})
ck.set_tz(BJ, "北京时间")
lack_b = S.delete_lack(ok2, told=True)
ck.set_tz(UTC, "UTC")
lack_u = S.delete_lack(ok2, told=True)
check(not lack_b and any("分布在 1 天" in x for x in lack_u),
      "凌晨 3 点切天：北京 02:50 和 03:10 算两天（够门槛）；同一刻在 UTC 是 18:50 和 19:10，算一天（不够）", (lack_b, lack_u))
t3 = calendar.timegm((2026, 11, 26, 15, 58, 0))  # 北京 23:58
t4 = calendar.timegm((2026, 11, 26, 16, 3, 0))  # 北京 00:03（第二天）
ck.set_tz(BJ, "北京时间")
check(any("分布在 1 天" in x for x in S.delete_lack([{"t": t3}, {"t": t4}], told=True)),
      "北京时间半夜 23:58 一句、00:03 一句：照旧算同一天（不算跨了天）")

# ── 夜里不打扰（bridge_night「0-8」）──
fl = bf.BlockCourt(S, bl.MsgLog(Path(tempfile.mkdtemp()) / "m.json"), types.SimpleNamespace(), cfg={"bridge_night": "0-8"})
n1 = calendar.timegm((2026, 11, 26, 23, 30, 0))  # 北京 11-27 07:30 / UTC 23:30
n2 = calendar.timegm((2026, 11, 26, 3, 0, 0))  # 北京 11:00 / UTC 03:00
ck.set_tz(BJ, "北京时间")
nb = (fl._night(n1), fl._night(n2))
ck.set_tz(UTC, "UTC")
nu = (fl._night(n1), fl._night(n2))
check(nb == (True, False) and nu == (False, True),
      "夜里不打扰按配的时区：北京早上 7:30 算夜里、上午 11 点不算；同样两个时刻在 UTC 正好反过来（以前机器是 UTC 时北京白天憋着不发）", (nb, nu))

# ── 每天开庭几次的「今天」──
S2 = bs.BlockStore(Path(tempfile.mkdtemp()) / "b.json")
ck.set_tz(BJ, "北京时间")
S2.open_case(A, "阿木", "x", GU1, now=T)
cb = (S2.cases_on("2026-11-27"), S2.cases_on("2026-11-26"))
ck.set_tz(UTC, "UTC")
cu = (S2.cases_on("2026-11-27"), S2.cases_on("2026-11-26"))
check(cb == (1, 0) and cu == (0, 1), "每天最多开庭几次：这个案子在北京算 11-27 的、在 UTC 算 11-26 的", (cb, cu))
ck.set_tz(BJ, "北京时间")
L = ls.LessonStore(Path(tempfile.mkdtemp()) / "l.json", cfg={"lesson_daily_per_user": 1})
L._count(A, T)
q_b = (L._quota(A, T), L._quota(A, T + 4 * HOUR))  # 北京 04:30 → 08:30 同一天
ck.set_tz(UTC, "UTC")
L2 = ls.LessonStore(Path(tempfile.mkdtemp()) / "l.json", cfg={"lesson_daily_per_user": 1})
L2._count(A, T)
q_u = L2._quota(A, T + 4 * HOUR)  # UTC 20:30 → 00:30 第二天
check(q_b == (False, False) and q_u is True, "同一个人每天几条新教训：北京 04:30 和 08:30 是同一天（满了）；UTC 下 4 小时后已经是第二天（又能记了）", (q_b, q_u))
ck.set_tz(None)
check(ck.tz() is None and bs.md(T) == lt("%m-%d %H:%M", T), "set_tz(None)：回到本机时间")

# ═══════════════ 3 main.py：跟 AstrBot 配的 timezone 走 ═══════════════
print("\n[3 main.py：开机 / 刷新配置时跟 AstrBot 配的 timezone 走]")
try:
    MAIN = fa.load_main(d)
    err = ""
except Exception as e:  # noqa: BLE001
    MAIN, err = None, repr(e)
check(MAIN is not None, "main.py 在假的 astrbot 包上能导入", err)


class TzCtx(fa.Ctx):
    """假 Context：get_config 带 AstrBot 的 timezone；llm_generate 记下给模型的输入"""

    def __init__(self, tz=None):
        super().__init__(admins=(ADMIN,))
        self.tz = tz
        self.prompts = []
        self.reply = json.dumps({"real": True, "checkable": True, "evidence": 1, "verdict": "机器人没错"}, ensure_ascii=False)

    def get_config(self, umo=None):
        c = {"admins_id": list(self.admins)}
        if self.tz is not None:
            c["timezone"] = self.tz
        return c

    async def llm_generate(self, chat_provider_id=None, prompt=None, system_prompt=None):
        self.prompts.append(str(prompt or ""))
        return types.SimpleNamespace(completion_text=self.reply, role="assistant")


async def main_tests():
    STARS = []

    def mk(tz):
        ctx = TzCtx(tz)
        s = MAIN.FatfishCourt(ctx, {})
        STARS.append(s)
        return ctx, s

    ctx, s = mk("UTC")
    check(MAIN.clock.label() == "UTC" and MAIN.clock.tz().utcoffset(None).total_seconds() == 0,
          "AstrBot 配 UTC → 插件按 UTC 算", MAIN.clock.label())
    check(s._today()["day"] == MAIN.clock.day_of() and MAIN.clock.day_of(T) == "2026-11-26",
          "每天的数（/纠错 状态的「今天」）按 UTC 切天")
    case = dict(CASE, id="t1", conv=GU1, uid=A, private=False)
    await s._screen(case, [], GU1)
    check(ctx.prompts and "【现在】" in ctx.prompts[-1] and "（UTC 时间；" in ctx.prompts[-1],
          "核对时判断模型的输入：【现在】写的是 UTC 时间", ctx.prompts[-1][:120] if ctx.prompts else "")
    ctx.tz = "Asia/Shanghai"
    s._refresh_cfg()
    check(MAIN.clock.label() == "北京时间" and MAIN.clock.day_of(T) == "2026-11-27",
          "AstrBot 里把时区改成 Asia/Shanghai：下一条消息（刷新配置）就换成北京时间，不用重启")
    _, s2 = mk("Asia/Beijing")  # 写错了（没有这个时区名）
    doc = s2.tzc.doctor()
    check(MAIN.clock.label() == "北京时间" and "认不出" in doc and not re.search(r"\d{5,}", doc),
          "时区写错了：fishkit 退回北京时间；体检 / 开机日志说「认不出」", doc)
    n0 = len(fa.LOG.lines)
    await s2.initialize()
    lines = fa.LOG.lines[n0:]
    check(any("时区：北京时间" in x for x in lines) and any("认不出" in x for x in lines)
          and not any("出错" in x for x in lines if "时区" in x),
          "开机日志：写着按哪个时区算；时区写错的说一句（不带「出错」）", [x for x in lines if "时区" in x][:3])
    _, s3 = mk(None)
    check(MAIN.clock.label() == "北京时间", "AstrBot 没配时区（读不到）：按北京时间（fishkit 的默认，不用机器本地时区）")
    snap = s3.snapshot()
    check(snap.get("tz") == "北京时间" and (snap.get("spend") or {}).get("tz") == "北京时间", "面板 state 里写着按哪个时区算", snap.get("tz"))
    for x in STARS:
        await x.terminate()


if MAIN is not None:
    asyncio.run(main_tests())

# ═══════════════ 文件 ═══════════════
me = Path(__file__).resolve()
txt = me.read_text(encoding="utf-8")
check(not re.findall(r"\d{6,}", txt), "这个测试文件里没有 6 位以上的数", re.findall(r"\d{6,}", txt)[:3])
src = (d / "core" / "clock.py").read_text(encoding="utf-8")
check(not re.search(r"^\s*import logging|getLogger|import astrbot|from astrbot", src, re.M) and not re.findall(r"\d{5,}", src),
      "core/clock.py：纯逻辑（不碰 AstrBot、不用 logging）、没有 5 位以上的数")

ok = sum(1 for c_, _ in RES if c_)
bad = [m_ for c_, m_ in RES if not c_]
print("\n" + "=" * 60)
print(f"  结果：{ok} 项过了" + (f"，{len(bad)} 项没过" if bad else "，全过"))
for m_ in bad:
    print("    -", m_)
print("=" * 60)
sys.exit(1 if bad else 0)
