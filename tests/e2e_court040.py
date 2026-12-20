#!/usr/bin/env python3
"""
拉黑庭 v0.4.0 端到端（e2e 第 1 轮加的）：真的 AstrBot + 这个插件 + 假 QQ 端 + 假模型 + 门口后面的「旁观者」小插件（tests/kit_e2e.py）。
AstrBot 的时区配成 Asia/Tokyo（跟机器的 UTC、AstrBot 默认的北京时间都不一样）。
  1 /法庭 体检：AstrBot 管理员在群里发 → 最多 6 条、没有号码；名片叫「群主」的普通群友 → 被拒；QQ 给的身份是群主（sender.role）→ 能看；
    同一个群 30 秒只回一次
  2 立案收紧：模型写的「对谁」是名片的一部分 → 不立案；一字不差 → 立案；同一个说话人一小时第 3 次 → 不立案（立案记录里记着）
  3 群身份：被立案的人 QQ 给的身份是群主（get_group_member_info）→ 只走一审、冷却中不收证据、不再审、不会被删除
  4 一审冷却：私聊告诉他「到 X 自动恢复」按 AstrBot 的时区写；普通冷却不发聊天记录卡片
  5 空「/申诉」：回他现在的情况、不转给管理员；接着「/申诉 理由」照样转（名额没被占），后面跟一张卡片（按原消息 id）
  6 引用通知撤销：普通群友（名片叫管理员）引用不生效；管理员私聊引用案子通知只回「撤销」→ 撤了、模型没回
  7 试审：/法庭 试审 <QQ> 确认 → 法官被调一次，名单、当天开庭次数、通知都不变
  8 再审删除的卡片：按消息 id 转被拒 → 用记下的字重建
  9 门口放行：被挡的人的加群申请、撤回通知到得了后面的插件；他戳机器人照旧拦；他的群消息照旧谁都看不到（开着群聊上下文）
  10 清掉 vs 撤销：既永久不理又冷却过的人「/法庭 清掉」→ 还是永久不理、他没收到「解除了」；
     「冷却过」过期（block.json 里改成 61 天前）→ 重启后再被立案走一审
  11 连续失败先停（以前叫熔断）：法官连着报错 5 次 → 先停 10 分钟；之后立案不调法官、一审直接放过（不再占位等法官）；
     面板花费页看得到次数、token、失败、停到几点
  12 重启：今天的花费计数还在；当天开庭到上限以后再立案 → 不立案、不冷却、照常回他、管理员只收到一次提醒
  13 面板：从 AstrBot 的面板地址拿得到 index.html 和同目录的 court_panel.js / court_panel.css / court_pages_a.js / court_pages_b.js（法庭自己的外壳和页面）；doctor（headline、peers）/
     spend（brief、四列 rows）接口；撤销先预览 + 确认码，带码才执行；打开「显示完整号码」那一下记一行不带号码的日志
  14 面板操控（统一做法十一）：面板改配置（set_conf）以后插件没重载（开机那一行没再出现、这个实例的加载时间没变）、配置文件和 WebUI 读配置的
     接口拿到的都是新值、撤销改回去；「这一阵」所有群先不立案：设了回话请求里真的没有立案工具、/法庭 第一行下面写着、重载插件以后还在、
     撤销以后立案工具回来了；体检每一条有 ref 的都带「去改」
  最后：开机日志只有问题行；隐私守护（面板 state / doctor / spend 默认那一份、本插件打的日志、群里的指令回复）；没有报错堆栈
用法：python tests/e2e_court040.py [插件目录 默认上一层] [--keep] [--alone（照收：这个文件本来就不装兄弟插件）]
"""

import asyncio
import json
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import kit_e2e as k  # noqa: E402
from kit_e2e import check, now_, privacy_hits, wait_for  # noqa: E402

SELF, A, B, C, D, E, F, O, M, ADMIN, H, G = (
    99999, 40001, 40002, 40003, 40004, 40005, 40006, 40007, 40008, 40009, 40010, 40011,
)
G1, G2 = 8101, 8102
NAMES = {
    SELF: "大头鲢", A: "阿木", B: "阿杉", C: "管理员甲", D: "阿洛", E: "小麦", F: "小橙", O: "老板娘",
    M: "群主", ADMIN: "管理员甲", H: "阿木头", G: "阿青",
}
ROLES = {O: "owner"}
NUMS = (SELF, A, B, C, D, E, F, O, M, ADMIN, H, G)
# 隐私守护搜的名字（「群主」是 M 的名片、也是身份词：体检、配置说明里本来就有这两个字，不拿来搜）
PNAMES = ("大头鲢", "阿木", "阿杉", "管理员甲", "阿洛", "小麦", "小橙", "老板娘", "阿木头", "阿青", k.GROUP_NAME)
GROUPS = (G1, G2)
COOL_HOURS = 0.008  # 28.8 秒：测得到「冷却到点 → 冷却过」
TZ = "Asia/Tokyo"
# 「这一阵」到几点跟真钟走（fishkit.until_text）：同一天「21:00」、过了午夜「明天 00:10」。深夜跑、1 小时的临时设置会跨天，
# 断言不能写死「到 21:00」这一种写法。/法庭 第一行是 fishkit._to：「到 21:00」「到明天 00:10」；日志那行是 main._hold_log：「到 明天 00:10」
TILL = r"(?:明天 \d\d:\d\d| (?:\d\d-\d\d )?\d\d:\d\d)"
TILL_LOG = r"(?:明天 |\d\d-\d\d )?\d\d:\d\d"
DENY = "体检只给群主、群管理员和 AstrBot 管理员看"
chat_calls, judge_calls, tool_results = [], [], []
JUDGE = {"fail": False}


def judge_for(system, body):
    stage = "再审" if "（再审）" in system else ("二审" if "（二审）" in system else "一审")
    heavy = {"一审": "冷却", "再审": "删除", "二审": "删除"}[stage]
    light = {"一审": "放过", "再审": "不动", "二审": "保留"}[stage]
    part = body.split("【冷却期间他的话】")[-1] if stage == "再审" else body
    cites = [int(x) for x in re.findall(r"\[#(\d+)\][^\n]*BAD", part)]
    if cites:
        return {"verdict": heavy, "cites": cites, "kind": "辱骂找茬", "reason": "冲机器人骂人"}
    return {"verdict": light, "cites": [], "kind": "无", "reason": "没越线"}


async def brain(info):
    system, last, first = info["system"], info["last"], info["first"]
    if "你在给一个 QQ 群聊机器人当法庭（" in system:
        judge_calls.append({"system": system[:60], "body": last, "t": time.time()})
        if JUDGE["fail"]:
            return {"kind": "judge", "error": (400, "e2e-fake-broken：法官这会儿调不通")}
        return {"kind": "judge", "text": json.dumps(judge_for(system, last), ensure_ascii=False)}
    if "你在帮一个 QQ 聊天机器人核对" in system:
        return {"kind": "check", "text": json.dumps({"real": False, "checkable": False, "evidence": 0, "verdict": "说不准"},
                                                    ensure_ascii=False)}
    if "你在旁观一个 QQ 群" in system or "QQ 群聊机器人（下面叫「我们的机器人」）分辨" in system:
        return {"kind": "other", "text": "不是"}
    if info["last_role"] == "tool":
        tool_results.append(last)
        return {"kind": "after_tool", "text": "我不想理你了"}
    chat_calls.append({"system": system, "last": last, "first": first, "tools": info["tools"], "all": info["all"], "t": info["t"]})
    m = re.search(r"FILE_TGT:([^\s，。]+)", first)
    if m and k.TOOL in info["tools"]:
        return {"kind": "chat", "tool": {"target": m.group(1), "reason": "他骂人"}}
    if "FILE_ME" in first and k.TOOL in info["tools"]:
        return {"kind": "chat", "tool": {"target": "", "reason": "他一直骂我"}}
    return {"kind": "chat", "text": f"收到第{len(chat_calls)}句"}


def court_cfg(court_daily=50):
    return {
        "fixup": {"wait_sec": 3.0},
        "block": {
            "private": True,
            "hold_sec": 10,
            "judge_timeout_sec": 5.0,
            "cool_hours": COOL_HOURS,
            "retrial_quiet_sec": 2,
            "delete_daily": 5,
            "delete_min_days": 1,  # 一两分钟里跑完整个流程 → 不看天数（天数在 test_court_031.py 里测）
            "admin_file": True,  # 管理员立案（默认关）：这里拿它造案子
            "court_daily": court_daily,
        },
        "guard": {"admin_names": ["管理员甲"]},
    }


def new_qq():
    return k.FakeQQ(SELF, NAMES, ROLES, friends={A, B, C, D, E, F, O, M, ADMIN, H, G})


def tz_fmt(t, name):
    try:
        from zoneinfo import ZoneInfo

        z = ZoneInfo(name) if name != "UTC" else timezone.utc
    except Exception:
        return ""
    return datetime.fromtimestamp(float(t), z).strftime("%m月%d日 %H:%M")


async def main():
    llm = k.FakeLLM(brain)
    await llm.start()
    bot = k.Bot("court040", llm)

    def cmd_patch(cfg):
        cfg["timezone"] = TZ

    bot.setup(admins=[ADMIN], patch=cmd_patch, plugin_cfg=court_cfg(), watcher=True)
    qq = None

    async def block():
        return (await bot.state()).get("block") or {}

    async def case_of(uid, pred=lambda c: True):
        b = await block()
        cs = [c for c in b.get("cases") or [] if c.get("uid") == str(uid) and pred(c)]
        return cs[0] if cs else None  # 最新的在前

    async def case_id(cid):
        b = await block()
        return next((c for c in b.get("cases") or [] if c.get("id") == cid), None)

    async def told_of(uid, since, word, timeout=10.0):
        got = await wait_for(lambda: now_([x for x in qq.to(-uid, since) if word in x]), timeout)
        return got or []

    def admin_since(since, word):
        return [x for x in qq.to(-ADMIN, since) if word in x]

    def cid_of(texts):
        m = re.search(r"案号 ([0-9A-Za-z\-]+)", "\n".join(texts or []))
        return m.group(1) if m else ""

    async def T(gid, uid, text, **kw):
        return await k.turn(qq, chat_calls, gid, uid, text, **kw)

    async def P(uid, text, **kw):
        return await k.pturn(qq, chat_calls, uid, text, **kw)

    try:
        qq = await bot.start(new_qq())
        lt = bot.log_text()
        print("[0 装上]")
        check(f"[法庭] v{k.VER} 已启用" in lt and not bot.mine_tb(), "AstrBot 起来了、法庭加载了、没有报错", lt[-1500:])
        check(f"时区：{TZ}" in lt or TZ in "\n".join(bot.mine_lines()), f"开机日志：时区跟 AstrBot 的配置（{TZ}）", [x for x in bot.mine_lines() if "时区" in x][-1:])

        # ═════════ 1 /法庭 体检 ═════════
        print("\n[1 /法庭 体检：谁能看、群里最多 6 条、没有号码、同一个群 30 秒只回一次]")
        out, _ = await T(G1, ADMIN, "/法庭 体检", at_bot=False)
        rep = out[-1] if out else ""
        probs = [ln for ln in rep.splitlines() if ln.startswith("【要处理】") or ln.startswith("【建议】")]
        check(
            "体检（AstrBot" in rep and len(probs) <= 6 and rep.rstrip().splitlines()[-2:] == ["只读，没改任何设置；要改的请 AstrBot 管理员在 WebUI 里改。", "面板：WebUI 左侧「扩展功能」→「法庭面板」（最上面点开「体检明细」）"]
            and len([ln for ln in rep.splitlines() if ln.startswith("【提示】")]) <= 2 and not privacy_hits(rep, NUMS, PNAMES, GROUPS),
            f"AstrBot 管理员在群里发「/法庭 体检」→ 回了（{len(probs)} 条问题，最多 6 条；再加最多 2 条提示，最后一行写面板在哪）、"
            "只列全局和本群的、没有号码和名字",
            (rep[:700], privacy_hits(rep, NUMS, PNAMES, GROUPS)),
        )
        nc = len(chat_calls)
        out, _ = await T(G1, M, "/法庭 体检", at_bot=False)
        check(out == [DENY] and len(chat_calls) == nc, "名片叫「群主」的普通群友发「/法庭 体检」→ 被拒（只认 QQ 给的群身份）", out)
        out, _ = await T(G2, O, "/法庭 体检", at_bot=False)
        rep2 = out[-1] if out else ""
        probs2 = [ln for ln in rep2.splitlines() if ln.startswith("【要处理】") or ln.startswith("【建议】")]
        check(
            "体检（AstrBot" in rep2 and len(probs2) <= 6 and not privacy_hits(rep2, NUMS, PNAMES, GROUPS),
            "QQ 给的身份是群主（sender.role=owner，不是 AstrBot 管理员）→ 在本群能看",
            (rep2[:400], privacy_hits(rep2, NUMS, PNAMES, GROUPS)),
        )
        nc = len(chat_calls)
        out, _ = await T(G1, ADMIN, "/法庭 体检", at_bot=False, expect=False, quiet=3.0)
        check(not out and len(chat_calls) == nc, "同一个群 30 秒里再发一次：不回（也不让模型接）", out)

        # ═════════ 2 立案收紧 ═════════
        print("\n[2 立案收紧：名片的一部分不立案、一字不差才立；同一个说话人一小时第 3 次被拒]")
        await T(G1, H, "你好呀 今天天气不错")
        await T(G1, E, "在吗 问个事")
        nt = len(tool_results)
        out, _ = await T(G1, B, "FILE_TGT:木头 他骂我")
        tr = tool_results[nt:]
        check(
            tr and tr[-1].startswith("没立案") and "对不上「木头」" in tr[-1] and not await case_of(H),
            "模型写的「对谁」是名片的一部分（「木头」是「阿木头」的一部分）→ 不立案，工具只回事实",
            tr,
        )
        nt = len(tool_results)
        out, _ = await T(G1, B, "FILE_TGT:阿木头 他骂我")
        tr = tool_results[nt:]
        check(tr and tr[-1].startswith("已立案"), "名片一字不差（「阿木头」，半小时内冲机器人说过话）→ 立案", tr)
        c = await wait_for(lambda: case_of(H, lambda c: c.get("state") == "结案"), 20)
        check(c and c.get("result") == "放过", "他没越线 → 一审放过", c)
        nt = len(tool_results)
        out, _ = await T(G1, B, "FILE_TGT:小麦 他也骂我")
        tr = tool_results[nt:]
        check(tr and tr[-1].startswith("已立案"), "同一个说话人这一小时第 2 次：照常立案", tr)
        await wait_for(lambda: case_of(E, lambda c: c.get("state") == "结案"), 20)
        nt = len(tool_results)
        out, _ = await T(G1, B, "FILE_TGT:小麦 再立一次")
        tr = tool_results[nt:]
        check(
            tr and tr[-1].startswith("没立案") and "这一小时里已经让你立过 2 次案（每人每小时最多 2 次）" in tr[-1],
            "同一个说话人一小时里第 3 次让模型立案 → 不立案",
            tr,
        )
        b = await block()
        check(
            any("这一小时立案到上限" in str(t.get("res")) for t in b.get("tries") or [])
            and any("对不上是谁" in str(t.get("res")) for t in b.get("tries") or []),
            "立案记录（面板「立案记录」）里记着没立成的两种：对不上是谁、这一小时到上限",
            [t.get("res") for t in (b.get("tries") or [])][-4:],
        )

        # ═════════ 3 群身份 ═════════
        print("\n[3 群身份：被立案的人 QQ 给的身份是群主 → 只走一审、不收证据、不会被删除]")
        await T(G1, O, "你个废物 BAD 滚")
        nt = len(tool_results)
        out, _ = await T(G1, C, "FILE_TGT:老板娘 她骂人")
        tr = tool_results[nt:]
        check(
            tr and tr[-1].startswith("已立案") and "一审" in tr[-1] and "他是这个群的群主：只走一审、不会被删除" in tr[-1],
            "立案对象的身份现查 get_group_member_info → 群主：工具回「只走一审、不会被删除」",
            tr,
        )
        c = await wait_for(lambda: case_of(O, lambda c: c.get("result") == "冷却"), 20)
        check(c and c.get("stage") == "一审" and "群主" in str(c.get("protect") or ""), "群主的案子：一审、记着保护原因；法官判冷却照样冷却", c)
        await told_of(O, 0, "法庭介入")
        await asyncio.sleep(1.5)
        await T(G1, O, "装死是吧 BAD", expect=False, quiet=1.0)
        await asyncio.sleep(5 * k.SLOW)
        c = await case_of(O)
        b = await block()
        check(
            c and not c.get("retrials") and int(c.get("n_ev") or 0) == 0 and str(O) not in (b.get("blocked") or {}),
            "群主冷却中又冲机器人骂：不收证据、不再审、不会被删除（不进二审 / 删除）",
            c,
        )

        # ═════════ 4 一审冷却：时区、普通冷却不发卡片 ═════════
        print(f"\n[4 一审冷却：「到 X 自动恢复」按 AstrBot 的时区（{TZ}）；普通冷却不发卡片]")
        await T(G1, A, "你个废物 BAD 别回了")
        t_file, nf = qq.mid, len(qq.forwards)
        out, _ = await T(G1, A, "FILE_ME 我还要骂 BAD")
        c = await wait_for(lambda: case_of(A, lambda c: c.get("state") == "冷却中"), 20)
        tells = await told_of(A, t_file, "法庭介入")
        cu = float((c or {}).get("cool_until") or 0)
        exp, utc = tz_fmt(cu, TZ), tz_fmt(cu, "UTC")
        if exp:
            check(
                tells and f"到 {exp} 自动恢复" in tells[0] and exp != utc,
                f"私聊告诉他「到 {exp} 自动恢复」：按 AstrBot 配的时区（{TZ}）写，不按机器的时区（UTC 是 {utc}）",
                (tells, exp, utc),
            )
        else:
            print("  [没测] 这台机器没有 IANA 时区数据（zoneinfo）：时区那一条没测")
        msg = await wait_for(lambda: now_(admin_since(t_file, "一审")), 10)
        check(msg and f"/法庭 撤销 {A}" in msg[-1] and "冷却到" in msg[-1], "私聊告诉管理员（要认人：带名字和号、怎么撤销）", msg)
        await asyncio.sleep(2)
        check(len(qq.forwards) == nf, "普通冷却：通知后面不跟聊天记录卡片", qq.forwards[nf:])

        # ═════════ 5 空「/申诉」 ═════════
        print("\n[5 空「/申诉」：回他现在的情况、不转；接着写理由照样转，后面跟卡片]")
        m0 = qq.mid
        out, calls = await P(A, "/申诉")
        check(
            len(out) == 1 and out[0].startswith("（系统消息）你和机器人的对话暂停中") and "只发「/申诉」不会转" in out[0]
            and (not exp or f"到 {exp} 自动恢复" in out[0])
            and not admin_since(m0, "申诉") and not calls,
            "只发「/申诉」→ 回他现在的情况（到几点、怎么正确申诉），不转给管理员、不叫模型",
            (out, qq.to(-ADMIN, m0)),
        )
        m1, nf = qq.mid, len(qq.forwards)
        out, _ = await P(A, "/申诉 我错了 求放过")
        msg = await wait_for(lambda: now_(admin_since(m1, "【法庭·申诉】")), 10)
        check(
            out and out[0].startswith("（系统消息）你的申诉已经转给管理员了") and msg and "我错了 求放过" in msg[-1],
            "接着发「/申诉 理由」→ 照样转给管理员（空的那次没占名额）",
            (out, msg),
        )
        card = await wait_for(lambda: now_([f for f in qq.forwards[nf:] if f[0] == ADMIN and f[2]]), 10)
        check(
            card and any((n.get("data") or {}).get("id") for n in card[-1][1]),
            "转申诉的通知后面跟一张聊天记录卡片（send_private_forward_msg，按原消息 id 转，只发给管理员）",
            qq.forwards[nf:],
        )

        # ═════════ 6 引用通知撤销 ═════════
        print("\n[6 引用通知撤销：普通群友引用不生效；管理员私聊引用案子通知只回「撤销」→ 撤了、模型没回]")
        note = [x for x in qq.sent if x[0] == -ADMIN and "【法庭·拉黑庭" in x[1] and f"/法庭 撤销 {A}" in x[1]]
        nmid = note[-1][3] if note else 0
        check(nmid, "找得到发给管理员的那条案子通知", note[-1:])
        await P(C, "撤销", quote=nmid)
        b = await block()
        check(str(A) in (b.get("cooling") or {}),
              "名片叫「管理员甲」的普通群友在私聊里引用同一条通知回「撤销」→ 不生效（只认 AstrBot 管理员）",
              list((b.get("cooling") or {}).keys()))
        m2, nc = qq.mid, len(chat_calls)
        out, _ = await P(ADMIN, "撤销", quote=nmid)
        b = await block()
        check(
            out and any(f"撤销了 {A} 的冷却" in x for x in out) and len(chat_calls) == nc and str(A) not in (b.get("cooling") or {}),
            "管理员私聊里引用案子通知、只回「撤销」→ 撤了、回一句（通知里本来带着的号原样回显）、模型没回",
            (out, len(chat_calls) - nc),
        )
        tells = await told_of(A, m2, "撤销了法庭的处理")
        check(len(tells) == 1 and "管理员看过你的申诉" in tells[0], "撤销以后私聊告诉他（申诉过 → 看过你的申诉）", tells or qq.to(-A, m2))

        # ═════════ 7 试审 ═════════
        print("\n[7 试审：调一次法官、什么都不执行]")
        st0 = await bot.state()
        b0 = st0.get("block") or {}

        def snap(b):
            return (sorted((b.get("blocked") or {}).keys()), sorted((b.get("cooling") or {}).keys()),
                    sorted((b.get("cooled") or {}).keys()), len(b.get("cases") or []))

        m3, nj = qq.mid, len(judge_calls)
        out, _ = await P(ADMIN, f"/法庭 试审 {B} 确认")
        res = await wait_for(lambda: now_([x for x in qq.to(-ADMIN, m3) if x.startswith(f"试审 {B}")]), 20)
        await asyncio.sleep(1.5)
        st1 = await bot.state()
        check(
            any(x.startswith("开始试审") for x in out) and res and "什么都没执行" in res[-1] and len(judge_calls) == nj + 1,
            "/法庭 试审 <QQ> 确认 → 后台调一次法官，结果私聊回给发指令的管理员",
            (out, res, len(judge_calls) - nj),
        )
        check(
            snap(st1.get("block") or {}) == snap(b0)
            and ((st1.get("cards") or {}).get("cases") or {}).get("n") == ((st0.get("cards") or {}).get("cases") or {}).get("n")
            and not qq.to(-B, m3) and not [x for x in qq.to(-ADMIN, m3) if "【法庭" in x],
            "试审什么都不执行：名单、案子、当天开庭次数都不变，不通知他、不发案子通知",
            (snap(b0), snap(st1.get("block") or {}), (st0.get("cards") or {}).get("cases"), (st1.get("cards") or {}).get("cases")),
        )

        # ═════════ 8 再审删除的卡片：按 id 被拒 → 重建 ═════════
        print("\n[8 再审判删除：通知后面的卡片按消息 id 转被拒 → 用记下的字重建]")
        await T(G1, D, "你个废物 BAD 滚")
        await T(G1, D, "蠢货 BAD")
        qq.reject_by_id = True
        m4, nf = qq.mid, len(qq.forwards)
        out, _ = await P(ADMIN, f"/法庭 立案 {D} 他骂人")
        c = await wait_for(lambda: case_of(D, lambda c: c.get("state") == "冷却中"), 20)
        await told_of(D, m4, "法庭介入")
        await asyncio.sleep(1.5)
        check(c and c.get("result") == "冷却" and len(qq.forwards) == nf, "管理员立的案一审冷却：不发卡片", (c, qq.forwards[nf:]))
        await T(G1, D, "装死是吧 BAD", expect=False, quiet=1.0)
        await P(D, "你个蠢货 BAD", expect=False, quiet=1.0)
        c = await wait_for(lambda: case_of(D, lambda c: c.get("result") == "删除"), 25)
        check(c and any(r.get("result") == "删除" for r in c.get("retrials") or []), "冷却中又冲机器人骂 → 再审删除", c)
        fw = await wait_for(lambda: now_([f for f in qq.forwards[nf:] if f[2]]), 15)
        tried = qq.forwards[nf:]
        check(
            fw and any(not f[2] and any((n.get("data") or {}).get("id") for n in f[1]) for f in tried)
            and not any((n.get("data") or {}).get("id") for n in fw[-1][1])
            and "BAD" in json.dumps(fw[-1][1], ensure_ascii=False) and fw[-1][0] == ADMIN,
            "再审判删除：通知后面跟卡片 —— 按消息 id 转被 QQ 拒了 → 用记下的字重建节点再发（只发给管理员）",
            [(f[0], f[2], json.dumps(f[1], ensure_ascii=False)[:160]) for f in tried],
        )
        qq.reject_by_id = False

        # ═════════ 9 门口放行 ═════════
        print("\n[9 门口：被挡的人的加群申请、撤回通知交给后面的插件；戳机器人、他的话照旧拦]")
        b = await block()
        check(str(D) in (b.get("blocked") or {}), "他现在是永久不理的人", list((b.get("blocked") or {}).keys()))
        w0 = len(bot.watched())
        d_mid = max(m for m, ev in qq.store.items() if ev.get("user_id") == D)
        await qq.join_request(G1, D, "让我进群吧")
        await qq.recall(G1, D, d_mid)
        await qq.poke(G1, D)
        await T(G1, D, "被挡的人说的悄悄话", expect=False, quiet=2.0)
        await qq.poke(G1, E)  # 对照：别人戳的，后面的插件看得到

        def seen(**kw):
            return [r for r in bot.watched()[w0:] if all(str(r.get(x)) == str(v) for x, v in kw.items())]

        await wait_for(lambda: now_(seen(post_type="notice", sub_type="poke", uid=E)), 10)
        rows = bot.watched()[w0:]
        check(seen(post_type="request", request_type="group", uid=D), "被挡的人的加群申请：门口放过去了（后面的插件看得到，进群审核照常）", rows)
        check(seen(post_type="notice", notice_type="group_recall", uid=D), "被挡的人的撤回通知：门口放过去了", rows)
        check(
            not seen(post_type="notice", sub_type="poke", uid=D) and seen(post_type="notice", sub_type="poke", uid=E),
            "他戳机器人：照旧拦下（别人戳的后面的插件照样看得到）",
            rows,
        )
        check(not seen(post_type="message", uid=D), "他的群消息：照旧拦下（后面的插件也看不到）", rows)
        out, calls = await T(G1, B, "大家晚上好")
        check(out and calls and "被挡的人说的悄悄话" not in calls[-1]["all"],
              "开着群聊上下文：别人找机器人时，请求里也没有他的话", calls[-1]["all"][-300:] if calls else "")

        # ═════════ 10 清掉 vs 撤销、冷却过过期 ═════════
        print("\n[10 清掉只清「冷却过」；「冷却过」过期 → 一审]")
        for u in (F, G):
            await T(G1, u, "你个废物 BAD 滚")
            await T(G1, u, "蠢货 BAD")
        await P(ADMIN, f"/法庭 立案 {F} 骂人")
        await P(ADMIN, f"/法庭 立案 {G} 骂人")
        cf = await wait_for(lambda: case_of(F, lambda c: c.get("state") == "冷却中"), 20)
        cg = await wait_for(lambda: case_of(G, lambda c: c.get("state") == "冷却中"), 20)
        end = max(float((cf or {}).get("cool_until") or 0), float((cg or {}).get("cool_until") or 0))
        await asyncio.sleep(max(0.5, min(end - time.time() + 1.5, 60)))

        async def cool_over():
            bb = await block()
            return str(F) not in (bb.get("cooling") or {}) and str(G) not in (bb.get("cooling") or {})

        await wait_for(cool_over, 20)
        await T(G1, F, "我回来了")
        await T(G1, G, "我也回来了")
        b = await block()
        check(str(F) in (b.get("cooled") or {}) and str(G) in (b.get("cooled") or {}), "冷却到点、没被删 → 两个都进「冷却过」",
              list((b.get("cooled") or {}).keys()))
        await T(G1, G, "又来了 BAD 蠢货")
        await T(G1, G, "就骂你 BAD")
        out, _ = await P(ADMIN, f"/法庭 立案 {G} 又骂人")
        check(any("二审" in x for x in out), "冷却过的人再被立案 → 二审", out)
        c = await wait_for(lambda: case_of(G, lambda c: c.get("stage") == "二审" and c.get("state") == "结案"), 20)
        b = await block()
        check(
            c and c.get("result") == "删除" and str(G) in (b.get("blocked") or {}) and str(G) in (b.get("cooled") or {}),
            "二审删除 → 他既是永久不理、又在「冷却过」里",
            (c, list((b.get("cooled") or {}).keys())),
        )
        m7 = qq.mid
        out, _ = await P(ADMIN, f"/法庭 清掉 {G}")
        await asyncio.sleep(2)
        b = await block()
        check(
            out and "他还在永久不理" in out[-1] and str(G) in (b.get("blocked") or {}) and str(G) in (b.get("cooled") or {})
            and not qq.to(-G, m7),
            "/法庭 清掉 只清「冷却过」：他还在永久不理 → 不清、说原因；还是永久不理，他也没收到「解除了」",
            (out, qq.to(-G, m7)),
        )
        await bot.stop()
        bj = bot.pdata / "block.json"
        d = json.loads(bj.read_text(encoding="utf-8"))
        d["cooled"][str(F)]["last"] = int(time.time() - 61 * 86400)
        bj.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        qq = await bot.start(new_qq())
        b = await block()
        check((b.get("cooled") or {}).get(str(F), {}).get("expired") is True, "重启以后：他的「冷却过」标着已过期（默认 60 天有效）",
              (b.get("cooled") or {}).get(str(F)))
        out, _ = await P(ADMIN, f"/法庭 立案 {F} 又骂人")
        check(any("一审" in x for x in out) and not any("二审" in x for x in out),
              "「冷却过」过期了（block.json 里改成 61 天前到点）→ 再被立案走一审", out)
        await wait_for(lambda: case_of(F, lambda c: c.get("state") in ("冷却中", "结案")), 20)

        # ═════════ 11 熔断 ═════════
        print("\n[11 法官连着报错 5 次 → 先停 10 分钟；之后立案不调法官、一审直接放过]")
        JUDGE["fail"] = True
        tripped = False
        for _ in range(7):
            if "「法官」连着失败" in bot.log_text():
                tripped = True
                break
            out, _ = await P(ADMIN, f"/法庭 立案 {H} 测试熔断")
            cid = cid_of(out)
            if not cid:
                await asyncio.sleep(2)
                continue

            async def closed(cid=cid):
                cc = await case_id(cid)
                return cc if cc and cc.get("state") == "结案" else None

            await wait_for(closed, 15)
        tripped = tripped or "「法官」连着失败" in bot.log_text()
        check(tripped and [x for x in bot.mine_lines() if "「法官」连着失败 5 次" in x and "先停 10 分钟" in x and "熔断" not in x],
              "法官连着失败 5 次 → 先停 10 分钟（日志说一次，不带「出错」；给人看的字不用「熔断」）", [x for x in bot.mine_lines() if "连着失败" in x][-2:])
        JUDGE["fail"] = False  # 模型好了也一样：熔断那 10 分钟里不调
        nj, t0 = len(judge_calls), time.monotonic()
        out, _ = await P(ADMIN, f"/法庭 立案 {H} 熔断以后")
        cid = cid_of(out)

        async def closed2():
            cc = await case_id(cid)
            return cc if cc and cc.get("state") == "结案" else None

        c = await wait_for(closed2, 15)
        took = time.monotonic() - t0
        check(
            c and c.get("result") == "放过" and len(judge_calls) == nj and took < 15 * k.SLOW,
            f"熔断中再立案：法官不调了、一审直接从轻放过（{took:.1f} 秒结案，不再占位等法官）",
            (c, len(judge_calls) - nj),
        )
        out, _ = await T(G1, H, "我还能说话吗")
        check(out and "收到" in out[-1], "他马上照常有人回（没被占位挡着）", out)
        code, sp, _ = await bot.ext("spend")
        jr = next((r for r in sp.get("uses") or [] if r.get("use") == "法官"), {})
        td = jr.get("today") or {}
        check(
            int(td.get("calls") or 0) >= 5 and int(td.get("in") or 0) >= 100 * 5 and int(td.get("out") or 0) >= 10 * 5
            and int(td.get("fail") or 0) >= 5 and jr.get("breaker_until"),
            f"面板花费页：法官今天调了 {td.get('calls')} 次（token 输入 {td.get('in')} / 输出 {td.get('out')}）、失败 {td.get('fail')} 次、先停着",
            jr,
        )
        prow = next((r for r in sp.get("rows") or [] if r.get("use") == "法官"), {})
        check(re.fullmatch(r"\d{2}:\d{2}", str(prow.get("paused") or "")) and str(prow.get("today_text") or "").startswith(str(td.get("calls"))),
              "面板外壳的四列细账：法官那一行写「连续失败，暂停到几点」（paused）、今天几次 / 上限", prow)

        # ═════════ 12 重启：计数还在；到上限 ═════════
        print("\n[12 重启以后今天的计数还在；当天开庭到上限 → 不立案、不冷却、照常回、管理员只收到一次提醒]")
        before = dict(td)
        # 下面是直接杀掉（SIGTERM：AstrBot 不调插件的 terminate，像 docker stop / 崩了）→ 只剩存档循环（5 秒一次）写下的：
        # 等两轮，把最后那几笔（熔断、失败次数）写下去
        await asyncio.sleep(11)
        await bot.stop()
        bot.plugin_cfg(court_cfg(court_daily=1))
        qq = await bot.start(new_qq())
        code, sp, _ = await bot.ext("spend")
        jr = next((r for r in sp.get("uses") or [] if r.get("use") == "法官"), {})
        td = jr.get("today") or {}
        check(
            all(int(td.get(x) or 0) == int(before.get(x) or 0) for x in ("calls", "in", "out", "fail")) and jr.get("breaker_until"),
            "重启以后：法官今天的次数、token、失败、熔断都还在（落盘了）",
            (before, td),
        )
        m8, nt = qq.mid, len(tool_results)
        out, _ = await T(G1, A, "FILE_ME 你个废物 BAD")
        tr = tool_results[nt:]
        check(
            tr and tr[-1].startswith("没立案") and "今天开庭的次数到上限了" in tr[-1] and out and out[-1] == "我不想理你了",
            "当天开庭到上限以后模型再立案 → 不立案，这一轮它的话照常发出去",
            (tr, out),
        )
        b = await block()
        check(str(A) not in (b.get("cooling") or {}) and str(A) not in (b.get("blocked") or {}), "到上限：不冷却",
              list((b.get("cooling") or {}).keys()))
        out, _ = await T(G1, A, "那我们接着聊")
        check(out and "收到" in out[-1], "他接着说：照常回", out)
        msg = await wait_for(lambda: now_(admin_since(m8, "今天开庭的次数到上限了")), 10)
        check(msg and len(msg) == 1, "管理员收到一次提醒（今天开庭到上限了）", msg)
        m9, nt = qq.mid, len(tool_results)
        out, _ = await T(G1, H, "FILE_ME 我也骂 BAD")
        await asyncio.sleep(2)
        tr = tool_results[nt:]
        check(tr and "今天开庭的次数到上限了" in tr[-1] and not admin_since(m9, "到上限"), "当天再到上限一次：不再提醒管理员", (tr, qq.to(-ADMIN, m9)))

        # ═════════ 13 面板 ═════════
        print("\n[13 面板：页面和外壳拿得到；doctor / spend；撤销先预览 + 确认码；打开完整号码记一行日志]")
        # v0.6.0：面板是法庭自己的外壳（court_panel.js + court_panel.css）和两个页面文件（court_pages_a.js / court_pages_b.js），都跟 index.html
        # 放在同一目录、按相对路径引：从 AstrBot 发页面的那个带 token 的地址拿，五个文件都要拿得到、内容跟插件里的一模一样
        panel_files = (("index.html", "text/html"), ("court_panel.css", "text/css"), ("court_panel.js", "javascript"),
                       ("court_pages_a.js", "javascript"), ("court_pages_b.js", "javascript"))
        async with bot.session.get(f"http://127.0.0.1:{bot.dash_port}/api/v1/plugins/{k.PNAME}/views/panel", headers=bot.hdr) as r:
            entry_status, raw_entry = r.status, json.dumps(await r.json(content_type=None), ensure_ascii=False)
        m = re.search(r'(/api/v1/plugins/[^"\s]+?/views/panel/_t/[^"\s/]+/)', raw_entry)
        page_url = f"http://127.0.0.1:{bot.dash_port}{m.group(1)}" if m else ""
        got = {}  # 文件名 → (状态码, 内容, Content-Type)
        if page_url:
            for name, _ in panel_files:
                async with bot.session.get(page_url + name) as r:
                    got[name] = (r.status, await r.text(), r.headers.get("Content-Type", ""))
        html, st_html = (got["index.html"][1], got["index.html"][0]) if "index.html" in got else ("", 0)
        refs = re.findall(r'<script\b[^>]*\bsrc\s*=\s*["\']([^"\']+)["\']', html, re.I)
        ours, bridge = refs[:3], refs[3:]  # 前三个是插件自己的；AstrBot 会在 </body> 前再插一个桥（bridge-sdk.js，带 asset_token）
        check(entry_status == 200 and st_html == 200 and ours == ["court_panel.js", "court_pages_a.js", "court_pages_b.js"]
              and len(bridge) == 1 and "bridge-sdk.js" in bridge[0]
              and '<link rel="stylesheet" href="court_panel.css">' in html and re.search(r"\b(?:CP|CourtPanel)\.mount\(\{", html)
              and "FishPanel" not in html and "fishkit_panel.js" not in html,
              "从 AstrBot 的面板地址拿 index.html：200，按顺序引同目录的 court_panel.js / court_pages_a.js / court_pages_b.js 和 court_panel.css、调 CourtPanel.mount，AstrBot 在后面插上了桥",
              (entry_status, st_html, page_url[-60:], ours, len(bridge), raw_entry[:200]))
        for name, kind in panel_files[1:]:
            st_f, body, ctype = got.get(name, (0, "", ""))
            local = (k.PLUGIN_SRC / "views" / "panel" / name).read_text(encoding="utf-8")
            check(st_f == 200 and body.replace("\r\n", "\n") == local and kind in ctype,
                  f"同一个带 token 的地址拿 {name}（相对路径）：200、内容跟插件里的一模一样、按 {kind} 发", (st_f, ctype, len(body), len(local)))
        code, doc, raw = await bot.ext("doctor", {"refresh": "1"})
        check(code == 200 and raw.get("status") == "ok" and doc.get("items") and set(doc.get("summary") or {}) == {"error", "warn", "info", "ok", "skip"}
              and isinstance(doc.get("headline"), str) and doc["headline"] and isinstance((doc.get("peers") or {}).get("known"), list),
              "面板 doctor（refresh=1）：体检结构 + 五级 summary + 一句话状态 headline + 同类插件 peers", (raw.get("message"), doc.get("headline")))
        code, sp, raw = await bot.ext("spend")
        br = sp.get("brief") or {}
        check(code == 200 and raw.get("status") == "ok" and sp.get("uses") and sp.get("line") and isinstance(br.get("calls"), int)
              and int(br.get("cap") or 0) > 0 and len(sp.get("rows") or []) == len(sp.get("uses") or []) and sp.get("notes"),
              "面板 spend：老字段照旧，另有外壳要的 brief（今天额外调模型几次 / 上限）、四列 rows、notes", (raw.get("message"), br))
        st = await bot.state()
        ref = (((st.get("block") or {}).get("blocked") or {}).get(str(G)) or {}).get("ref")
        code, r = await bot.action({"op": "unblock", "ref": ref})
        cf = ((r.get("data") or {}).get("confirm") or {})
        b = await block()
        check(r.get("status") == "ok" and cf.get("code") and cf.get("lines") and str(G) in (b.get("blocked") or {}),
              "面板撤销（新接口 op）：先回预览 + 确认码，还没撤", r)
        code, r2 = await bot.action({"op": "unblock", "ref": ref, "code": "abcdefgh"})
        b = await block()
        check(r2.get("status") == "error" and str(G) in (b.get("blocked") or {}), "确认码不对：不执行", r2)
        code, r3 = await bot.action({"op": "unblock", "ref": ref, "code": cf.get("code")})
        b = await block()
        msg3 = str(((r3.get("data") or {}).get("msg")) or "")
        check(r3.get("status") == "ok" and str(G) not in (b.get("blocked") or {}) and "人#" in msg3 and not privacy_hits(msg3, NUMS, PNAMES),
              "带确认码再调 → 撤了（回执里的人打码）", msg3)
        n0 = bot.log_text().count("面板打开了完整号码显示")
        await bot.ext("state", {"full": "1", "fresh": "1"})  # 共用的面板外壳打开开关那一下发 fresh=1
        await asyncio.sleep(1.0)
        lines = [x for x in bot.log_text().splitlines() if "面板打开了完整号码显示" in x]
        check(len(lines) > n0 and not privacy_hits(lines[-1], NUMS, PNAMES), "面板打开「显示完整号码」那一下：后端记一行（不带号码）", lines[-1:])

        # ═════════ 14 面板操控（统一做法十一）═════════
        print("\n[14 面板操控：改配置不重载（配置文件、WebUI 读配置的接口都是新值）；「这一阵」先不立案（真生效、撤销、重载以后还在）]")
        cfg_file = bot.root / "data" / "config" / f"{k.PNAME}_config.json"
        boot_line = f"[法庭] v{k.VER} 已启用"
        n_boot = bot.log_text().count(boot_line)
        st0 = await bot.state()
        code, r = await bot.action({"op": "set_conf", "key": "block.judge_daily_max", "value": 33})
        dd = (r or {}).get("data") or {}
        check(r.get("status") == "ok" and str(dd.get("msg", "")).startswith("改好了：「法官每天最多调几次模型」60 → 33，马上生效（不用重载插件）")
              and dd.get("undo") == {"op": "set_conf", "key": "block.judge_daily_max", "value": 60},
              "POST action op=set_conf：改好了（回执写原来是多少、带撤销）", str(r)[:300])
        await asyncio.sleep(1.5 * k.SLOW)
        try:
            on_disk = json.loads(cfg_file.read_text(encoding="utf-8-sig"))
        except Exception as e:  # noqa: BLE001
            on_disk = {"err": repr(e)}
        check((on_disk.get("block") or {}).get("judge_daily_max") == 33,
              "配置文件 data/config/<插件名>_config.json 里是新值（AstrBot 自己的 save_config 写的）", (on_disk.get("block") or {}).get("judge_daily_max"))
        code, wd = await bot.dash("GET", f"/api/v1/plugins/config?plugin_id={k.PNAME}")
        wcfg = ((wd or {}).get("data") or {}).get("config") or {}
        check(code == 200 and (wcfg.get("block") or {}).get("judge_daily_max") == 33,
              "WebUI 读本插件配置的接口（配置弹窗打开时读的就是它）拿到的也是新值", (code, str(wd)[:300]))
        st1 = await bot.state()
        check(bot.log_text().count(boot_line) == n_boot and st1.get("loaded_at") and st1.get("loaded_at") == st0.get("loaded_at"),
              "插件没重载：开机那一行没再出现，这个实例的加载时间（只在内存里）没变", (bot.log_text().count(boot_line), n_boot, st0.get("loaded_at"), st1.get("loaded_at")))
        code, sp, _ = await bot.ext("spend")
        jr = next((x for x in sp.get("rows") or [] if str(x.get("use", "")).startswith("法官")), {})
        check(str(jr.get("today_text", "")).endswith("/ 33"), "马上生效：花费细账里法官那一行的上限已经是 33", jr.get("today_text"))
        check("改了配置「法官每天最多调几次模型」：60 → 33" in bot.log_text(), "审计：日志里记了改了什么、原来是什么")
        code, r = await bot.action(dd.get("undo") or {})
        await asyncio.sleep(1.5 * k.SLOW)
        on_disk = json.loads(cfg_file.read_text(encoding="utf-8-sig"))
        check(r.get("status") == "ok" and (on_disk.get("block") or {}).get("judge_daily_max") == 60, "撤销：改回 60", (on_disk.get("block") or {}).get("judge_daily_max"))
        code, doc, raw = await bot.ext("doctor", {"refresh": "1"})
        nogo = [x.get("id") for x in doc.get("items") or [] if x.get("ref") and not x.get("go")]
        check(code == 200 and doc.get("items") and not nogo, "体检每一条有 ref 的都带「去改」（go）", nogo)

        out, calls = await T(G1, B, "今天天气不错")
        check(out and calls and k.TOOL in calls[-1]["tools"], "设之前：回话请求里有立案工具", calls[-1]["tools"] if calls else None)
        code, r = await bot.action({"op": "hold", "kind": "nofile", "scope": "*", "hours": 1})
        dd = (r or {}).get("data") or {}
        rows = (dd.get("holds") or {}).get("rows") or []
        check(r.get("status") == "ok" and re.match("好了：所有群先不立案，到" + TILL + "（1 小时）自己恢复", str(dd.get("msg") or ""))
              and rows and rows[0].get("where") == "所有群"
              and dd.get("undo") == {"op": "unhold", "id": "nofile|*"},
              "POST action op=hold（所有群先不立案 1 小时）：设上了，「现在临时生效的」列出来、带撤销", str(dd.get("msg"))[:200])
        out, calls = await T(G1, B, "FILE_ME 你个废物 BAD")
        b_ = await block()
        check(out and calls and k.TOOL not in calls[-1]["tools"] and str(B) not in (b_.get("cooling") or {}),
              "先不立案真的生效：回话请求里没有立案工具（模型想立也立不了），他照常收到回话", (out, calls[-1]["tools"] if calls else None))
        out, _ = await T(G1, ADMIN, "/法庭", at_bot=False)
        lines = (out[-1] if out else "").splitlines()
        check(len(lines) > 2 and re.match("临时 1 条：所有群先不立案（到" + TILL + "）", lines[1]) and not privacy_hits(out[-1], NUMS, PNAMES, GROUPS),
              "/法庭：第一行下面写着现在的临时设置", lines[:3])
        n_boot = bot.log_text().count(boot_line)
        code, _r = await bot.dash("POST", f"/api/v1/plugins/{k.PNAME}/reload")
        await wait_for(lambda: now_(bot.log_text().count(boot_line) > n_boot), 30 * k.SLOW)
        await asyncio.sleep(3 * k.SLOW)
        st2 = await bot.state()
        check(bot.log_text().count(boot_line) > n_boot and ((st2.get("holds") or {}).get("n") or 0) >= 1
              and st2.get("loaded_at") != st1.get("loaded_at"),
              "重载插件（跟配置弹窗点保存一样，新的实例读存档）以后：「先不立案」还在", (code, st2.get("holds")))
        out, calls = await T(G1, B, "重载以后呢")
        check(out and calls and k.TOOL not in calls[-1]["tools"], "重载以后：回话请求里照样没有立案工具", calls[-1]["tools"] if calls else None)
        code, r = await bot.action({"op": "unhold", "id": "nofile|*"})
        dd = (r or {}).get("data") or {}
        check(r.get("status") == "ok" and str(dd.get("msg", "")).startswith("撤销了：所有群先不立案") and not (dd.get("holds") or {}).get("n"),
              "POST action op=unhold：撤销了", str(dd.get("msg"))[:200])
        out, calls = await T(G1, B, "撤销以后呢")
        check(out and calls and k.TOOL in calls[-1]["tools"], "撤销以后：立案工具回来了", calls[-1]["tools"] if calls else None)
        lt = bot.log_text()
        check(re.search("「这一阵」：所有群先不立案，到 " + TILL_LOG, lt) and "「这一阵」：撤销了 所有群先不立案" in lt,
              "设、撤都记了一行打码的日志（只有「所有群」）")

        # ═════════ 收尾：开机日志、隐私守护、报错 ═════════
        print("\n[收尾：开机日志只有问题行、隐私守护、报错]")
        ck = [x for x in bot.mine_lines() if "[法庭] 体检" in x and "没跑完" not in x]
        bad = [x for x in ck if not ("体检【要处理】" in x or "体检【建议】" in x or re.search(r"\[法庭\] 体检（[^）]+）：", x))]
        check(ck and [x for x in ck if "[法庭] 体检（开机）：" in x] and not bad,
              f"开机体检写进日志的 {len(ck)} 行：只有问题行（【要处理】/【建议】，提示不写）和汇总「体检（开机）：…」", bad[:3])
        for path in ("state", "doctor", "spend"):
            code, body = await bot.ext_raw(path)
            try:
                okj = (json.loads(body) or {}).get("status") == "ok"
            except ValueError:
                okj = False
            hits = privacy_hits(body, NUMS, PNAMES, GROUPS)
            check(code == 200 and okj and not hits, f"隐私守护：面板 {path}（不带 full=1）里搜不到测试号码、名字、群号、群名", (code, hits))
        ml = bot.mine_lines()
        hits = [(x[-160:], privacy_hits(x, NUMS, PNAMES, GROUPS)) for x in ml if privacy_hits(x, NUMS, PNAMES, GROUPS)]
        check(ml and not hits, f"隐私守护：日志里本插件打的 {len(ml)} 行搜不到测试号码、名字、群号", hits[:3])
        ch = k.cmd_reply_hits(NUMS, PNAMES, GROUPS)
        check(k.CMD_LOG and not ch, f"隐私守护：群里的 {len(k.CMD_LOG)} 条指令回复搜不到号码、名字（管理员自己在指令里打的号除外）", ch[:3])
        tbs = bot.mine_tb()
        check(not tbs, "AstrBot 日志里没有本插件的报错堆栈", tbs[:2])
        oops = [x for x in ml if "出错" in x]
        check(not oops, "日志里没有「[法庭] / [纠错] …出错了」（兜住的异常也没有）", oops[:3])
    finally:
        await bot.close()
        await llm.stop()
    k.check_own_dir(bot.root)  # v0.4.2：插件只读写 data/plugin_data/<插件名>/（关了 AstrBot 再看）
    k.finish([bot.root])


asyncio.run(main())
