#!/usr/bin/env python3
"""
4.30 兼容 / 流式输出 / 报错识别 / 会话开关 / 体检的几种配置 / 花费账本 端到端（v0.4.0 e2e 第 1 轮加的；tests/kit_e2e.py）。
三次开机（中间都是「好好关掉」：SIGINT，像 Ctrl+C / WebUI 重启 —— AstrBot 会调插件的 terminate；e2e_court040 那边是直接杀掉）：
  一（流式输出开着；模型能力只勾了「文本」；核对时上网查开着、但 AstrBot 那边没填搜索的 key）：
    1 流式：有人说「你说错了」照样立案核对（它说的那句是一轮结束时记的模型原文，标「流式」）；拉黑庭卷宗里有机器人回他的话
    2 上网查用不了（没 key）：这次不上网查、不扣次数
    3 验证题只发数字的那一轮：自动关掉流式（请求里 stream=false）、多余的字去掉；连着没过 → 止损
    4 追加输入（4.30 会把同一个会话里的新消息并进正在回的那一轮）：止损中的人在别人那一轮还在跑时发消息 → 不被并进去、机器人不回他
    5 /法庭 体检：对话模型没勾「工具使用」→ 要处理；能力检测写着这一版的追加输入、报错识别各走哪一路；
      在 AstrBot 里停用立案工具（WebUI 的函数工具开关）→ 面板体检报要处理；花费页有核对、法官的次数和 token
  二（流式关着；模型能力勾了「工具使用」）：
    6 重启以后今天的花费计数还在；模型能力勾了「工具使用」→ 体检不报（v0.5.0 确认：能用工具的模型不报）
    7 报错识别：模型报错时 AstrBot 替它发的那句（4.29.4「LLM 响应错误: …」/ 4.30 的报错文案）不当成纠错庭「它说过的那句」、不进拉黑庭卷宗
    8 会话开关：4.29.4 在会话管理里关掉本插件（session_plugin_config）/ 4.30 用会话覆盖关掉（disabled_plugins）→
      这个会话的请求里没有立案工具、没有法庭的注入；打开回来就都有
  三（AstrBot 管理员 ID 只有默认的 astrbot；对话模型停用 —— 一个能用的都没有）：
    9 群主发「/法庭 体检」照样能看；面板体检并成一条提示「AstrBot 的管理员 ID 里没有 QQ 号」、写清通知也发不出去（v0.5.0 起是提示：
      AstrBot 的出厂设置）；冷却中的人申诉 → 回执说「已记下」，不说「已转给管理员」；这条通知没人收到以后那一条变成建议；
      私聊发「/法庭 体检」被拒（不是 AstrBot 管理员）→ 那一条写上被拒了几次
    10 请求还没发出去就失败（没有能用的对话模型）：4.30 当普通结果发「Error occurred during AI execution.」+「LLM 请求失败：…」、
       4.29.4 直发「LLM 请求失败：…」→ 纠错庭不当成它说过的话（不受理）
  最后：隐私守护（面板 state / doctor / spend 默认那一份、本插件打的日志、群里的指令回复）；没有报错堆栈；
    关掉以后读 msgs.json：拉黑庭记的「机器人回他的话」里没有 AstrBot 的报错文案
用法：python tests/e2e_compat.py [插件目录 默认上一层] [--keep] [--alone（照收：这个文件本来就不装兄弟插件）]
"""

import asyncio
import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import kit_e2e as k  # noqa: E402
from kit_e2e import check, err_text, now_, privacy_hits, wait_for  # noqa: E402

SELF, A, B, C, D, VER, O, X, ADMIN = 99999, 21001, 21002, 21003, 21004, 21005, 21006, 21007, 21009
G1, G2, G3, G4 = 8201, 8202, 8203, 8204
NAMES = {SELF: "大头鲢", A: "小李", B: "小张", C: "老王", D: "阿杰", VER: "验证君", O: "老周", X: "小刘", ADMIN: "管理员乙"}
ROLES = {O: "owner"}
NUMS = (SELF, A, B, C, D, VER, O, X, ADMIN)
PNAMES = tuple(NAMES.values()) + (k.GROUP_NAME,)
GROUPS = (G1, G2, G3, G4)
ASK = "请在 60 秒内发送「91 - 65」的运算结果 否则移出群聊"
HEAD_COURT = "# 纠错（系统核对的 不是谁说的话）"
HEAD_LESSON = "# 这类事你以前说错过（系统记的 不是谁说的话）"
SLOW_SEC = 6.0  # SLOWCHAT：这一轮模型要想 6 秒
chat_calls, check_calls, judge_calls, tool_results = [], [], [], []


def verdict_for(body):
    if "1944" in body:
        return {"real": True, "checkable": True, "evidence": 2, "verdict": "机器人错了", "wrong": "1944 年", "right": "1945 年",
                "basis": "常识：1945 年日本投降", "topic": "二战 结束 年份", "why": "年份记错了"}
    return {"real": True, "checkable": False, "evidence": 0, "verdict": "说不准", "why": "看不出"}


def judge_for(system, body):
    stage = "再审" if "（再审）" in system else ("二审" if "（二审）" in system else "一审")
    heavy = {"一审": "冷却", "再审": "删除", "二审": "删除"}[stage]
    light = {"一审": "放过", "再审": "不动", "二审": "保留"}[stage]
    cites = [int(x) for x in re.findall(r"\[#(\d+)\][^\n]*BAD", body)]
    if cites:
        return {"verdict": heavy, "cites": cites, "kind": "辱骂找茬", "reason": "冲机器人骂人"}
    return {"verdict": light, "cites": [], "kind": "无", "reason": "没越线"}


async def brain(info):
    system, last, first = info["system"], info["last"], info["first"]
    if "你在帮一个 QQ 聊天机器人核对" in system:
        check_calls.append({"system": system, "body": last, "t": time.time()})
        return {"kind": "check", "text": json.dumps(verdict_for(last), ensure_ascii=False)}
    if "你在给一个 QQ 群聊机器人当法庭（" in system:
        judge_calls.append({"system": system[:60], "body": last, "t": time.time()})
        return {"kind": "judge", "text": json.dumps(judge_for(system, last), ensure_ascii=False)}
    if "重写这一条：只输出那个数字本身" in last:
        return {"kind": "rewrite", "text": "26"}
    if "你在旁观一个 QQ 群" in system or "QQ 群聊机器人（下面叫「我们的机器人」）分辨" in system:
        return {"kind": "other", "text": "不是"}
    if info["last_role"] == "tool":
        tool_results.append(last)
        return {"kind": "after_tool", "text": "我不想理你了"}
    chat_calls.append({"system": system, "last": last, "first": first, "tools": info["tools"], "all": info["all"],
                       "stream": info["stream"], "t": info["t"]})
    if "ERRME" in first:  # 模型那边说没有这个模型（404）：AstrBot 替它发一句报错
        return {"kind": "chat", "error": (404, "e2e-fake-broken: The model `fake-model` does not exist")}
    if "SLOWCHAT" in first:
        return {"kind": "chat", "text": "讲完了", "delay": SLOW_SEC}
    if "二战哪年结束" in first:
        return {"kind": "chat", "text": "二战是 1944 年结束的"}
    if "运算结果" in first:
        return {"kind": "chat", "text": "26 嘛 这还要想"}
    if "FILE_ME" in first and k.TOOL in info["tools"]:
        return {"kind": "chat", "tool": {"target": "", "reason": "他一直骂我"}}
    return {"kind": "chat", "text": f"收到第{len(chat_calls)}句"}


def plugin_cfg(web=False):
    return {
        "fixup": {"wait_sec": 3.0, "web_check": web, "web_timeout_sec": 2.0},
        "block": {"admin_file": True, "hold_sec": 10, "judge_timeout_sec": 5.0, "cool_hours": 1.0, "private": True},
    }


def new_qq():
    return k.FakeQQ(SELF, NAMES, ROLES, friends=set(NUMS) - {SELF})


def req_has(calls, s):
    return any(s in c["last"] for c in calls)


async def main():
    llm = k.FakeLLM(brain)
    await llm.start()
    bot = k.Bot("compat", llm)

    def run1(cfg):  # 流式开着；上网查选了 tavily 但没填 key；全局网页搜索关着
        ps = cfg.setdefault("provider_settings", {})
        ps.update(streaming_response=True, web_search=False, websearch_provider="tavily", websearch_tavily_key=[])

    bot.setup(admins=[ADMIN], modalities=("text",), patch=run1, plugin_cfg=plugin_cfg(web=True))
    qq = None

    async def T(gid, uid, text, **kw):
        return await k.turn(qq, chat_calls, gid, uid, text, **kw)

    async def P(uid, text, **kw):
        return await k.pturn(qq, chat_calls, uid, text, **kw)

    async def block():
        return (await bot.state()).get("block") or {}

    async def case_of(uid, pred=lambda c: True):
        b = await block()
        cs = [c for c in b.get("cases") or [] if c.get("uid") == str(uid) and pred(c)]
        return cs[0] if cs else None

    async def spend_row(use):
        code, sp, _ = await bot.ext("spend")
        return next((r for r in sp.get("uses") or [] if r.get("use") == use), {})

    async def doctor(force=False):
        code, rep, raw = await bot.ext("doctor", {"force": "1"} if force else None)
        return rep.get("items") or []

    def item(items, iid):
        return next((x for x in items if x.get("id") == iid), {})

    async def privacy(tag):
        for path in ("state", "doctor", "spend"):
            code, body = await bot.ext_raw(path)
            try:
                okj = (json.loads(body) or {}).get("status") == "ok"
            except ValueError:
                okj = False
            hits = privacy_hits(body, NUMS, PNAMES, GROUPS)
            check(code == 200 and okj and not hits, f"隐私守护（{tag}）：面板 {path}（不带 full=1）里搜不到测试号码、名字、群号、群名", (code, hits))

    try:
        # ═════════ 一：流式开着 ═════════
        qq = await bot.start(new_qq())
        astr = await bot.astrbot_ver()
        v430 = astr.startswith("4.30")
        print(f"[0 装上（AstrBot {astr}）]")
        check(f"[纠错] v{k.VER} 已启用" in bot.log_text() and not bot.mine_tb(), "AstrBot 起来了、法庭加载了、没有报错", bot.log_text()[-1200:])

        print("\n[1 流式输出开着：纠错庭照样立案核对、拉黑庭卷宗里有机器人回他的话]")
        out, calls = await T(G1, A, "二战哪年结束的？")
        check("1944" in "".join(out) and calls and calls[-1]["stream"], "流式开着：这一轮按流式请求模型（stream=true），QQ 上照样收到「1944」", (out, [c["stream"] for c in calls]))
        nj = len(check_calls)
        out, calls = await T(G1, A, "你说错了，是 1945 年")
        jb = check_calls[-1]["body"] if len(check_calls) > nj else ""
        check(
            len(check_calls) == nj + 1 and "二战是 1944 年结束的" in jb and "1945" in jb and "流式" in jb,
            "有人说「你说错了」→ 照样立案核对：判断模型看得到它那句（一轮结束时记的模型原文，标着「流式，可能没全发出去」）",
            jb[-500:],
        )
        check(out and calls and req_has(calls, HEAD_COURT) and req_has(calls, "对的是「1945 年」"), "回他这一轮（流式）的请求里带上核对结果",
              [c["last"][-300:] for c in calls])
        st = await bot.state()
        cw = ((st.get("cases") or [{}])[0] or {}).get("web") or {}
        wv = st.get("web") or {}
        wr = await spend_row("上网查")
        check(
            wv.get("on") is True and wv.get("ready") is False and int(wv.get("today") or 0) == 0 and cw.get("used") is False
            and cw.get("why") and int((wr.get("today") or {}).get("calls") or 0) == 0 and int((wr.get("today") or {}).get("fail") or 0) == 0,
            "开着「核对时上网查」、但 AstrBot 没填搜索的 key（拿不到工具）：这次不上网查、不扣次数（今天 0 次、花费页 0 次）",
            (wv, cw, wr.get("today")),
        )
        await T(G1, D, "你好啊")
        await T(G1, D, "你个废物 BAD")
        nj = len(judge_calls)
        out, _ = await P(ADMIN, f"/法庭 立案 {D} 骂人")
        c = await wait_for(lambda: case_of(D, lambda c: c.get("state") in ("冷却中", "结案")), 20)
        jb = "\n".join(j["body"] for j in judge_calls[nj:])
        check(
            c and "\n    机器人 " in jb and "收到第" in jb and "流式" in jb,
            "拉黑庭卷宗里穿插着机器人回他的话（流式那几轮在一轮结束时记的，标着「流式，可能没全发出去」）",
            jb[-600:],
        )

        print("\n[2 验证题只发数字：那一轮自动关流式；连着没过 → 止损]")
        out, calls = await T(G2, VER, ASK)
        check(out == ["26"] and calls and calls[-1]["stream"] is False, "验证题这一轮请求模型时 stream=false（自动关了流式），它写的「26 嘛 这还要想」只发「26」",
              (out, [c["stream"] for c in calls]))
        check("这一轮不走流式输出" in bot.log_text(), "日志：这一轮要查「只发数字」→ 这一轮不走流式输出（只这一轮）")
        out, calls = await T(G2, VER, "❎ 验证失败 你还有「5」次机会 请发送「91 - 65」的运算结果")
        check(out == ["26"] and calls and calls[-1]["stream"] is False, "判它没过：下一轮还是关着流式、只发数字", (out, [c["stream"] for c in calls]))
        await T(G2, VER, "❎ 验证失败 你还有「4」次机会 请发送「91 - 65」的运算结果")
        out, _ = await T(G2, VER, "❎ 验证失败 你还有「3」次机会 请发送「91 - 65」的运算结果", expect=False, quiet=6)
        check(not out and "先停" in bot.log_text(), "进了纠错又连着没过 → 先停（止损）：不回他", out)

        print("\n[3 追加输入：止损中的人在别人那一轮还在跑时发消息 → 不被并进去、机器人不回他]")
        nc, m0 = len(chat_calls), qq.mid
        await qq.say(G2, B, "SLOWCHAT 讲个笑话", at_bot=True)
        await wait_for(lambda: now_(any("SLOWCHAT" in x["first"] for x in chat_calls[nc:])), 15)
        await asyncio.sleep(1.0)
        m1 = qq.mid
        await qq.say(G2, VER, ASK, at_bot=True)
        got = await qq.wait_sent(G2, m0, timeout=(SLOW_SEC + 20) * k.SLOW, pred=lambda s: "讲完" in s)
        await asyncio.sleep(3.0 * k.SLOW)
        win = chat_calls[nc:]
        outs = qq.to(G2, m0)
        check(got and "讲完了" in "".join(outs), "别人那一轮照常回完", outs)
        check(
            not [x for x in outs if "26" in x] and sum(1 for x in win if "SLOWCHAT" in x["first"]) == 1
            and not [x for x in win if "91 - 65" in x["first"]],
            "止损中的人那句没被并进正在跑的那一轮（4.30 的追加输入在入口就挡了：只挡叫模型）、机器人也没回他",
            (outs, [x["first"][:60] for x in win]),
        )
        check([x for x in bot.mine_lines() if "在止损中" in x and "这次不回" in x], "日志：止损中这次不回（他叫了机器人）")
        lines_after = [x for x in qq.to(G2, m1)]
        check(not [x for x in lines_after if x.strip() == "26"], "他那句之后群里没有只发数字的回复", lines_after)

        print("\n[4 体检：模型没勾「工具使用」、能力检测、停用立案工具；花费页]")
        out, _ = await P(ADMIN, "/法庭 体检")
        rep = out[-1] if out else ""
        check("【要处理】" in rep and "对话模型没勾「工具使用」" in rep and "常见问题" not in rep
              and rep.rstrip().splitlines()[-2:] == ["只读，没改任何设置；要改的请 AstrBot 管理员在 WebUI 里改。", "面板：WebUI 左侧「扩展功能」→「法庭面板」（最上面点开「体检明细」）"]
              and not privacy_hits(rep, NUMS, PNAMES, GROUPS),
              "私聊 /法庭 体检：会话的对话模型模型能力只勾了「文本」→ 要处理「对话模型没勾「工具使用」」（没有号码；倒数第二行只读、最后一行写面板在哪）",
              rep[-700:])
        items = await doctor()
        stv, erv = item(items, "caps.steering").get("now") or "", item(items, "caps.errors").get("now") or ""
        check(
            ("4.30" in stv and "一进来" in stv and "4.30" in erv and "run_end_reason" in erv) if v430
            else ("4.29.4" in stv and "同一个人" in stv and "4.29.4" in erv and "报错文案" in erv),
            f"体检的能力检测写着这一版（{astr}）追加输入、报错识别各走哪一路",
            (stv, erv),
        )
        check(item(items, "astr.streaming").get("status") == "info" and "已照顾到" in str(item(items, "astr.streaming").get("title")),
              "体检：流式输出开着 → 提示（已经照顾到了：一轮结束时记、只发数字那一轮关流式）", item(items, "astr.streaming"))
        tm = item(items, "tool.model")
        check(tm.get("status") == "error" and (tm.get("faq") or {}).get("q", "").startswith("装了没反应"),
              "面板体检：对话模型没勾「工具使用」→ 要处理，下面带 README 常见问题「装了没反应」那一行", tm)
        code, r = await bot.dash("POST", "/api/tools/toggle-tool", {"name": k.TOOL, "activate": False})
        check(code == 200 and str(r.get("status")) == "ok", "在 AstrBot 的函数工具里停用 fatfish_court_file（WebUI 接口）", (code, r))
        # 体检结果有缓存（「重新检查」照用 10 秒以内的；按墙上时钟算，WSL 的墙上时钟会往回拨）→ 隔一会儿点一次「重新检查」，最多等 30 秒

        async def tool_off():
            x = item(await doctor(force=True), "tool.active")
            return x if x.get("status") == "error" else None

        ta = await wait_for(tool_off, 30, step=2.0) or item(await doctor(force=True), "tool.active")
        check(ta.get("status") == "error" and "停用" in str(ta.get("title")), "停用以后面板体检（重新检查）：立案工具被停用了 → 要处理", ta)
        code, r = await bot.dash("POST", "/api/tools/toggle-tool", {"name": k.TOOL, "activate": True})
        check(code == 200, "再打开它", (code, r))
        cr, jr = await spend_row("核对"), await spend_row("法官")
        ct, jt = cr.get("today") or {}, jr.get("today") or {}
        check(int(ct.get("calls") or 0) >= 1 and int(ct.get("in") or 0) >= 100 and int(ct.get("out") or 0) >= 10,
              f"面板花费页：核对今天 {ct.get('calls')} 次、token 输入 {ct.get('in')} / 输出 {ct.get('out')}", cr)
        check(int(jt.get("calls") or 0) >= 1 and int(jt.get("in") or 0) >= 100, f"面板花费页：法官今天 {jt.get('calls')} 次、token 输入 {jt.get('in')}", jr)
        await privacy("流式开着")

        # ═════════ 二：流式关着、模型能用工具 ═════════
        print("\n[5 好好关掉再开（像 Ctrl+C / WebUI 重启；流式关掉、模型勾上「工具使用」）：今天的花费计数还在]")
        before = {u: dict((await spend_row(u)).get("today") or {}) for u in ("核对", "法官")}
        await bot.stop(graceful=True)  # SIGINT：AstrBot 会挨个调插件的 terminate（e2e_court040 那边是直接杀掉，测平时存档循环写下的）
        check("Shutting down AstrBot" in bot.log_text() and (bot.pdata / "msgs.json").exists(),
              "好好关掉时：插件最后存一次档（拉黑庭记的聊天 msgs.json 平时两分钟才写一次，这一下也写下了）",
              sorted(x.name for x in bot.pdata.iterdir()) if bot.pdata.exists() else "")

        def run2(cfg):
            cfg["provider_settings"]["streaming_response"] = False
            cfg["provider"][0]["modalities"] = ["text", "tool_use"]

        bot.patch_cmd(run2)
        bot.plugin_cfg(plugin_cfg(web=False))
        qq = await bot.start(new_qq())
        after = {u: dict((await spend_row(u)).get("today") or {}) for u in ("核对", "法官")}
        check(
            all(int(after[u].get(x) or 0) == int(before[u].get(x) or 0) for u in before for x in ("calls", "in", "out")),
            "重启以后：核对、法官今天的次数和 token 都还在（落盘了）",
            (before, after),
        )
        # 刚开机那次体检（插件比模型先加载）这一项是「查不了」、结果缓存 10 秒：隔一会儿点「重新检查」，等到它真查过（最多 30 秒）

        async def tool_checked():
            its = await doctor(force=True)
            return its if item(its, "tool.model").get("status") not in (None, "skip") else None

        items2 = await wait_for(tool_checked, 30, step=2.0) or await doctor(force=True)
        tm2 = item(items2, "tool.model")
        check(tm2.get("status") == "ok" and "工具使用" in str(tm2.get("now")) and not [x for x in items2 if str(x.get("id") or "").startswith("tool.model")
                                                                                 and x.get("status") in ("error", "warn")],
              "真 AstrBot 上对话模型的「模型能力」勾了「工具使用」→ 体检不报（全新安装时那条红的是假模型没勾造成的）", tm2)

        print("\n[6 报错识别：AstrBot 替模型发的报错不当成「它说过的那句」、不进卷宗]")
        out, _ = await T(G3, C, "二战哪年结束的？")
        check(out and "1944" in out[-1], "它先答：「二战是 1944 年结束的」", out)
        out, _ = await T(G3, C, "ERRME 你在吗")
        check(out and err_text(out[-1]), f"模型报错（404）→ AstrBot 替它发了一句报错（{(out or [''])[-1][:40]}）", out)
        nj = len(check_calls)
        out, _ = await T(G3, C, "你说错了，是 1945 年")
        jb = check_calls[-1]["body"] if len(check_calls) > nj else ""
        check(
            len(check_calls) == nj + 1 and "二战是 1944 年结束的" in jb and not err_text(jb),
            "接着有人说「你说错了」：纠错庭质疑的还是它那句「1944」，不是 AstrBot 的报错文案",
            jb[-500:],
        )
        nj = len(judge_calls)
        out, _ = await P(ADMIN, f"/法庭 立案 {C} 测试报错")
        await wait_for(lambda: case_of(C, lambda c: c.get("state") in ("冷却中", "结案")), 20)
        jb = "\n".join(j["body"] for j in judge_calls[nj:])
        check(jb and "二战是 1944 年结束的" in jb and not err_text(jb), "拉黑庭卷宗里有它回他的话，没有那句报错", jb[-600:])

        print("\n[7 会话开关：在 AstrBot 里按会话关掉本插件 → 这个会话的请求里没有立案工具、没有法庭的注入]")
        umo = f"napcat:GroupMessage:{G1}"
        await T(G1, B, "大家好")  # 关之前这个群聊过（体检只看最近见过的会话：4.30 关了以后本插件的钩子根本收不到这个群）
        if v430:
            code, r = await bot.dash("POST", "/api/session/update-rule",
                                     {"umo": umo, "rule_key": "config_overrides", "rule_value": {"disabled_plugins": [k.PNAME]}})
            how = "4.30 会话覆盖 disabled_plugins"
        else:
            code, r = await bot.dash("POST", "/api/session/update-rule",
                                     {"umo": umo, "rule_key": "session_plugin_config",
                                      "rule_value": {"enabled_plugins": [], "disabled_plugins": [k.PNAME]}})
            how = "4.29.4 会话管理 session_plugin_config"
        check(code == 200 and str(r.get("status")) == "ok", f"关掉这个群的本插件（{how}）", (code, r))
        # 4.29.4：本插件的钩子按会话缓存 10 秒（fishkit hook_allows；按墙上时钟算，WSL 的墙上时钟会往回拨一两秒）→ 等 15 秒
        await asyncio.sleep(15)
        out, calls = await T(G1, B, "二战到底是哪一年结束的来着")
        check(
            out and calls and k.TOOL not in calls[-1]["tools"] and not req_has(calls, HEAD_LESSON) and not req_has(calls, "# 纠错")
            and not req_has(calls, "# 法庭"),
            "关着的会话：请求里没有立案工具、没有「这类事你以前说错过」（法庭的注入都没有）",
            (calls[-1]["tools"] if calls else "", [c["last"][-200:] for c in calls]),
        )
        async def sess_off():
            return [x for x in await doctor(force=True) if str(x.get("id") or "").startswith("core.sessions.")]

        sess = await wait_for(sess_off, 30, step=2.0) or []
        check(sess and not privacy_hits(json.dumps(sess, ensure_ascii=False), NUMS, PNAMES, GROUPS),
              "体检看得到这个会话关了本插件（群号打码）", sess[:2])
        if v430:
            code, r = await bot.dash("POST", "/api/session/update-rule",
                                     {"umo": umo, "rule_key": "config_overrides", "rule_value": {"disabled_plugins": None}})
        else:
            code, r = await bot.dash("POST", "/api/session/delete-rule", {"umo": umo, "rule_key": "session_plugin_config"})
        check(code == 200 and str(r.get("status")) == "ok", "再打开", (code, r))
        await asyncio.sleep(15)
        out, calls = await T(G1, B, "二战到底是哪一年结束的来着")
        check(out and calls and k.TOOL in calls[-1]["tools"] and req_has(calls, HEAD_LESSON),
              "打开回来：立案工具、「这类事你以前说错过」都回来了", (calls[-1]["tools"] if calls else "", [c["last"][-200:] for c in calls]))
        await privacy("流式关着")

        # ═════════ 三：管理员 ID 只有 astrbot；一个能用的对话模型都没有 ═════════
        print("\n[8 重启（管理员 ID 只有默认的 astrbot、对话模型停用）：群主照样能看体检；通知发不出去；申诉回执说「已记下」]")
        await bot.stop(graceful=True)

        def run3(cfg):
            cfg["admins_id"] = ["astrbot"]
            # 一个能用的对话模型都没有：AstrBot 在请求发出去之前就失败 —— 4.30 当普通结果发一句「Error occurred during AI execution.」
            # 换行接「LLM 请求失败：…」（会过发送前 / 发完的钩子，事件上带 _llm_error_code）；4.29.4 用 event.send 直发（钩子看不到）。
            # 这一段只测体检、申诉回执（都不调模型）和这一种报错
            cfg["provider"][0]["enable"] = False

        bot.patch_cmd(run3)
        qq = await bot.start(new_qq())
        out, _ = await T(G1, O, "/法庭 体检", at_bot=False)
        rep = out[-1] if out else ""
        probs = [ln for ln in rep.splitlines() if ln.startswith("【要处理】") or ln.startswith("【建议】")]
        check("体检（AstrBot" in rep and len(probs) <= 6 and not privacy_hits(rep, NUMS, PNAMES, GROUPS),
              "管理员 ID 里没有 QQ 号时：QQ 给的身份是群主的人照样能看「/法庭 体检」（最多 6 条、没有号码）", rep[:600])
        items = await doctor(force=True)
        nt, ad = item(items, "notify.to"), item(items, "astr.admins")
        check(not nt and ad.get("status") == "info" and "astrbot" in str(ad.get("now")) and "「通知谁」也没填" in str(ad.get("now"))
              and "没人收到私聊通知" in str(ad.get("why")),
              "体检：「通知谁」没填、管理员 ID 只有 astrbot → 并成一条提示「AstrBot 的管理员 ID 里没有 QQ 号」，写清通知也发不出去"
              "（AstrBot 的出厂设置，不亮状态条）", (nt, ad))
        check("通知发不出去" not in rep and "【提示】" in rep and "AstrBot 的管理员 ID 里没有 QQ 号（新手先做）" in rep,
              "聊天里的体检（十一.2）：要处理 / 建议照列，再加最要紧的提示 ——「管理员 ID 里没有 QQ 号」标着「新手先做」列出来", rep[-500:])
        n0 = len(bot.mine_lines())
        out, _ = await P(D, "/申诉 我错了 下次不骂了")
        check(out and out[0].startswith("（系统消息）你的申诉已记下，管理员在面板和「/法庭 申诉」里能看到") and "已经转给管理员" not in out[0],
              "冷却中的人申诉、没有能私聊的管理员 → 回执说「已记下，管理员在面板能看到」（不说「已转给管理员」）", out)
        new = bot.mine_lines()[n0:]
        nl = [x for x in new if "没有能私聊的管理员" in x]
        check(nl and not [x for x in nl if "下次不骂了" in x],
              "没人可通知的那一行日志只写是哪一条、关于谁（打码）、去哪看（不写通知原文；申诉那一行照旧只有 20 字预览）", new[-3:])
        items = await doctor(force=True)
        nt = item(items, "notify.to")
        check(nt.get("status") == "warn" and "条通知（案子、申诉这些）没人收到" in str(nt.get("now")) and not item(items, "astr.admins")
              and (nt.get("faq") or {}).get("q") == "案子、申诉没人收到私聊通知",
              "v0.5.0：申诉那条通知没人收到以后 → 那一条变成建议「通知发不出去」（管理员那件一起写；带常见问题那一行）", nt)
        out, _ = await P(C, "/法庭 体检")
        check(out and out[0].startswith("私聊里只认 AstrBot 管理员"), "私聊发「/法庭 体检」、不是 AstrBot 管理员 → 被拒（说清楚怎么才算）", out[:1])
        items = await doctor(force=True)
        check("「/法庭 体检」被拒了 1 次" in str(item(items, "notify.to").get("now")), "被拒的那一次记上了：体检那一条写着被拒了几次",
              item(items, "notify.to"))

        print("\n[9 一个能用的对话模型都没有：AstrBot 请求前就失败、替它发一句报错 → 不当成它说过的话]")
        out, _ = await T(G4, X, "你好 在吗")
        check(out and err_text(out[-1]), f"请求前就失败（没有能用的对话模型）→ AstrBot 发了一句报错（{(out or [''])[-1][:48]}）", out)
        n0 = len(bot.mine_lines())
        out, _ = await T(G4, X, "你说错了，是 3", expect=False, quiet=3)
        st = await bot.state()
        new = bot.mine_lines()[n0:]
        check(
            not [c for c in st.get("cases") or [] if c.get("uid") == str(X)]
            and not [x for x in new if "[纠错] 立案" in x or "[纠错] 不受理" in x],
            "接着有人说「你说错了」：纠错庭没把那句报错当成它说过的话（它这一阵在这儿没说过话：既不立案、也不当成「不受理」的那句）",
            new[-3:],
        )
        await privacy("管理员 ID 只有 astrbot")
        ml = bot.mine_lines()
        hits = [(x[-160:], privacy_hits(x, NUMS, PNAMES, GROUPS)) for x in ml if privacy_hits(x, NUMS, PNAMES, GROUPS)]
        check(ml and not hits, f"隐私守护：日志里本插件打的 {len(ml)} 行搜不到测试号码、名字、群号", hits[:3])
        ch = k.cmd_reply_hits(NUMS, PNAMES, GROUPS)
        check(not ch, f"隐私守护：群里的 {len(k.CMD_LOG)} 条指令回复搜不到号码、名字", ch[:3])
        tbs = bot.mine_tb()
        check(not tbs, "AstrBot 日志里没有本插件的报错堆栈", tbs[:2])
        oops = [x for x in ml if "出错" in x]
        check(not oops, "日志里没有「[法庭] / [纠错] …出错了」（兜住的异常也没有）", oops[:3])
        await bot.stop(graceful=True)  # 好好关：插件的 terminate 把记着的落盘（msgs.json：拉黑庭记的「机器人回他的话」）
        mj = bot.pdata / "msgs.json"
        try:  # 存档里的中文可能是 \uXXXX：解开再搜
            raw = json.dumps(json.loads(mj.read_text(encoding="utf-8")), ensure_ascii=False) if mj.exists() else ""
        except ValueError:
            raw = mj.read_text(encoding="utf-8", errors="replace")
        check(raw and "二战是 1944 年结束的" in raw and not err_text(raw),
              "拉黑庭记的（msgs.json）里有机器人回他们的话、没有 AstrBot 的报错文案（两种报错都没记成机器人说的）",
              [w for w in k.ERR_WORDS if w in raw])
    finally:
        await bot.close()
        await llm.stop()
    k.check_own_dir(bot.root)  # v0.4.2：插件只读写 data/plugin_data/<插件名>/（关了 AstrBot 再看）
    k.finish([bot.root])


asyncio.run(main())
