#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v0.4.0 批 8（体检：court-01 / court-C8，统一做法三）的单测（不用装 AstrBot、不连外网，几秒钟）：
python tests/test_checkup.py [插件目录 默认上一层]
测：① 规则（core/checkup.py，纯函数）：每条规则触发 / 不触发各一例；status 只有 error / warn / info / ok / skip（v0.5.0 起照统一做法十.1
      分四级：要处理 / 建议 / 提示 / 正常，另有查不了）；单条规则抛异常 → skip、不影响别的
   ② 立案工具 / 对话模型：modalities 空 = 全支持、含 tool_use 不报、只有 text → 错误；工具表拿不到 → skip「这一项查不了」；
      active=False → 错误；没注册 → skip；某个会话单独用的模型没勾 → 错误（只给那个群看）
   ③ 法官 / 核对模型：填了但找不到 → 要处理；留空 → 提示「在用对话模型」（写明决策模型为什么用不上）；开机时模型还没加载 → skip
   ④ 通知 / AstrBot 管理员 / 真删好友真清数据 / 上网查 / 流式 / 会话开关 / 花费 / 存档 / 时区 / 数字项越界 / 能力
      （v0.6.0：每天上限 -1 = 不限、facts 里给 None —— 花费 / 上网查 / 核对模型那几项不误报「用完」、文案写「不限」）
   ⑤ 同类插件（core/yields.py）：原来的纠错插件 → 提示（纠错庭自动停用、交给它）；增强模式（enhance_ban_user）/ 礼貌性沉默 /
      告状机（complain_to_receivers）→ 建议；只列装了并启用的（「认得几个、装了几个」在 report 的 peers）；只提醒、不碰它们
   ⑥ 引用：每个 plugin: 引用在配置表里真有、中文名一字不差；高级项写了「先打开这一组的「显示高级项」」、整组收着的写「还要调别的」选哪块；
      常见问题表 TROUBLES 同样；要处理 / 建议的项带 faq（q 在 README 第一屏那几行里）
   ⑦ 显示（fishkit 1.2.0 的 check_*）：群里最多 6 条、要处理在前；提示、正常只数个数；输出里没有 5 位以上的数字、没有 emoji；
      问题行不带「出错」；/法庭 第一行「体检：正常 / 有 N 件事要处理」；开机日志提示不写；30 秒只回一次
   ⑧ 外壳（main.py，假的 astrbot 包）：/法庭 体检 的权限（AstrBot 管理员哪里都能用；群主 / 群管理员在本群能用，只给全局和本群的项；
      名片叫「群主」的普通群友被拒；同一个群 30 秒只回一次、不回的那次 stop_event）；开机日志只有问题行 + 一行汇总、同一行不写两遍；
      收集输入只读（不调模型、不发消息、不写文件、不改配置和别的插件）；STATS 的 tool_given / tool_called；60 秒缓存；/法庭 第一行
号码都是编的 5 位数，名字都是编的（阿木、小橙子、老王、管理员甲）。"""

import ast
import asyncio
import copy
import json
import re
import sys
import time
import types
from pathlib import Path

d = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent)
sys.path.insert(0, str(d))
sys.path.insert(0, str(d / "tests"))
import fake_astr as fa  # noqa: E402

fa.install()
from core import checkup as cu  # noqa: E402
from core import yields as yl  # noqa: E402

RES = []


def check(c, m, why=""):
    RES.append((bool(c), m))
    print(("  [过]   " if c else "  [没过] ") + m + ("" if c or not why else f"\n           {str(why)[:700]}"))


A, B, C, ADMIN, BOT = "10001", "10002", "10003", "10009", "20000"
NA, NB, NC, NADM = "阿木", "小橙子", "老王", "管理员甲"
G1, G2 = "75011", "75022"
GU1, GU2 = f"aiocqhttp:GroupMessage:{G1}", f"aiocqhttp:GroupMessage:{G2}"
PU_A = f"aiocqhttp:FriendMessage:{A}"
LONG = re.compile(r"\d{5,}")
NAMES = (NA, NB, NC, NADM)
BIG = str(12345 * 1000 + 678)  # 8 位数（算出来的：文件里不写 6 位以上的数）
NOW = time.time()
SCHEMA = json.loads((d / "_conf_schema.json").read_text(encoding="utf-8"))
# 插件版本号从 metadata.yaml 读（统一做法六.5：单测里不写死版本号；写法 vX.Y.Z，这里取不带 v 的那段）
PVER = (re.search(r"(?m)^version:\s*[\"']?v(\d+\.\d+\.\d+)", (d / "metadata.yaml").read_text(encoding="utf-8")) or [None, "?"])[1]
ITEMS = {f"{g}.{k}": v for g, sec in SCHEMA.items() if sec.get("type") == "object" for k, v in sec["items"].items()}
GROUPS_IN = {g for g, sec in SCHEMA.items() if sec.get("type") == "object"}
EMOJI = re.compile("[" + chr(0x2600) + "-" + chr(0x27BF) + chr(0x1F000) + "-" + chr(0x1FAFF) + "]")


def leaks(s):
    s = str(s)
    return LONG.findall(s) + [n for n in NAMES if n in s]


def texts(items):
    return "\n".join(" ".join(str(x.get(k) or "") for k in ("id", "title", "now", "why", "fix", "where", "ref", "scope"))
                     for x in items)


def deep(dst, src):
    for k, v in src.items():
        if isinstance(v, dict) and isinstance(dst.get(k), dict):
            deep(dst[k], v)
        else:
            dst[k] = v
    return dst


def base(**over):
    """一份「全都正常」的输入：所有规则都给 ok / skip（单测在它上面一处一处改坏）"""
    i = {
        "version": PVER, "astrbot": "4.29.4", "now": NOW, "phase": "cmd", "panel": True,
        "qq": {"loaded": [{"pid": "aiocqhttp", "conn": True, "n": 1}], "any": True, "booting": False},
        "switch": {"court": True, "fixup": True, "fixup_dup": False, "block": True, "model_file": True, "admin_file": False,
                   "block_group": True, "block_private": True, "guard": True, "appeal": True, "notify": True,
                   "court_enable": True, "check": True, "verify": True, "rewrite": True, "web_check": False},
        "caps": {"temp_part": True, "web_api": True, "steering": "same_sender", "run_end_reason": False, "agent": False,
                 "web_tool": "get_builtin_tool"},
        "tool": {"state": "active"}, "tools_on": [], "tools_known": True,
        "models": {"ready": True, "default": {"id": "便宜模型", "mods": ["text", "tool_use"]}, "sessions": []},
        "judge": {"block": {"id": "法官模型", "exists": True}, "fixup": {"id": "核对模型", "exists": True}},
        "notify": {"to": 1, "to_bad": 0, "admins": 1, "admins_astrbot": False, "admins_other": 0},
        "modes": {"friend": "shadow", "wipe": "shadow"},
        "web": {"ready": False, "prov": "", "why": "没填 key", "tool": False, "how": "", "today": 0, "limit": 30},
        "stream": {"on": False, "raw": False, "strategy": ""},
        "tz": {"label": "北京时间", "doctor": ""},
        "store": {"block": {"broken": "", "mtime": NOW - 60},
                  "files": [{"name": "state.json", "readonly": False, "health": "", "mtime": NOW - 30}], "broken_files": 0},
        "spend": {"uses": [{"use": "法官", "calls": 1, "fail": 0, "limit": 60, "brk": 0, "on": True, "need": True, "after": "从轻放过"}],
                  "line": "花费（今天，只算法庭自己调的模型）：法官 1 次（上限 60）"},
        "clamped": [],
        "stars": {"names": [], "peers": {}, "known": True},
        "sessions": [],
        "today": {"tool_given": 3, "tool_called": 1, "cases": 1, "judge_nf": 0, "judge_fail": 0, "screened": 2},
    }
    return deep(i, copy.deepcopy(over))


def run(i):
    return cu.run_all(i)


def by(items, iid):
    return [x for x in items if x["id"] == iid]


def one(items, iid):
    xs = by(items, iid)
    return xs[0] if len(xs) == 1 else None


def st(items, iid):
    x = one(items, iid)
    return x["status"] if x else None


ALL = []  # 各种输入跑出来的全部项（下面统一查：status、号码、emoji、「出错」、引用）


def keep(items):
    ALL.extend(items)
    return items


# ═══════════════ ① 基线：全都正常 ═══════════════
print("[① 基线：全都正常 → 没有要处理、建议；status 只有五种]")
b0 = keep(run(base()))
check(b0 and not [x for x in b0 if x["status"] in ("error", "warn", "info")], "全都正常的输入：一项要处理、建议、提示都没有",
      [(x["id"], x["status"], x["title"]) for x in b0 if x["status"] in ("error", "warn")])
check({x["status"] for x in b0} <= set(cu.STATUSES) and cu.STATUSES == ("error", "warn", "info", "ok", "skip")
      and cu.STATUSES == cu.fk.CHECK_LEVELS and cu.LABEL == cu.fk.CHECK_NAMES,
      "status 只有 error / warn / info / ok / skip（跟 fishkit.CHECK_LEVELS 一样：要处理 / 建议 / 提示 / 正常 / 查不了）")
need = {"core.version", "qq.platform", "qq.connected", "core.enabled", "core.courts", "tool.active", "tool.model", "model.judge",
        "model.check", "notify.to", "astr.admins", "block.irreversible", "fixup.web", "astr.streaming", "cost.today", "store.block",
        "store.files", "tz.clock", "conf.clamp", "caps.temp_part", "caps.web_api", "caps.steering", "caps.errors", "caps.hooks",
        "caps.busy", "today.counts"}
check(need <= {x["id"] for x in b0} and not [x for x in b0 if x["id"].startswith("yield.")],
      "统一做法三.4 / 三.6 的每一项都查了（版本、平台、开关、能力、立案工具、模型、通知、花费、存档、时区、今天）；"
      "同类插件一个都没装 → 不写那一行（十.1：只列装了的）", sorted(need - {x["id"] for x in b0}))
check(all(set(x) == {"id", "group", "status", "title", "now", "why", "fix", "where", "ref", "scope"} for x in b0),
      "每一项的结构照三.2（id / group / status / title / now / why / fix / where / ref / scope）")
check(st(b0, "caps.busy") == "skip" and "不自己发起一轮" in one(b0, "caps.busy")["now"], "本插件不自己发起一轮 →「正在回」那项写 skip")


def boom(_i):
    raise RuntimeError("坏了")


rules = (("x.boom", "测试", "会抛异常的一项", boom),) + cu.RULES
r2 = cu.run_all(base(), rules)
check(st(r2, "x.boom") == "skip" and "这一项查不了" in one(r2, "x.boom")["now"] and len(r2) == len(b0) + 1,
      "单条规则抛异常 → 这一项 skip「这一项查不了」，别的项照常", one(r2, "x.boom"))
rp = cu.report(base(), rules)
rk = [cu.STATUSES.index(x["status"]) for x in rp["items"]]
check(rk == sorted(rk) and rp["items"][-1]["status"] == "skip" and rp["summary"]["skip"] >= 2 and rp["plugin"] == "astrbot_plugin_fatfish_court"
      and rp["version"] == f"v{PVER}" and isinstance(rp["at"], int) and set(rp["summary"]) == set(cu.STATUSES)
      and rp["headline"] == "正常" and rp["peers"]["installed"] == [] and len(rp["peers"]["known"]) == len(yl.YIELDS) + 1,
      "report：三.2 的外壳（plugin / version / at / summary 五级 / items 按 要处理 → 建议 → 提示 → 正常 → 查不了 排）+ headline + peers"
      "（认得的名单里另有 LivingMemory）")
check(cu.run_all("不是 dict") is not None and cu.report(None)["items"], "输入不是 dict：照样跑（缺的块 → 那几项查不了 / 不报）")
odd = keep(cu.run_all({}))
check(odd and {x["status"] for x in odd} == {"skip"},
      "什么都拿不到（空输入：main.py 那几块都没收到）：一项都不乱报，全写「查不了」",
      [(x["id"], x["status"]) for x in odd if x["status"] != "skip"])

# ═══════════════ ② 版本 / 平台 / 开关 ═══════════════
print("\n[② 版本 / QQ 平台 / 开关]")
r = keep(run(base(astrbot="4.30.0-beta.2")))
check(st(r, "core.version") == "ok" and "测过" in one(r, "core.version")["now"], "AstrBot 4.30.0-beta.2 → 测过的（写法换成 4.30.0b2 比）")
r = keep(run(base(astrbot="4.31.0")))
check(st(r, "core.version") == "info" and "没测过" in one(r, "core.version")["title"], "没测过的 AstrBot 版本 → 提示（不是用户配错了）")
check(st(keep(run(base(astrbot=""))), "core.version") == "skip", "拿不到 AstrBot 的版本 → skip")
r = keep(run(base(qq={"loaded": [], "any": True, "booting": False})))
check(st(r, "qq.platform") == "error" and one(r, "qq.platform")["ref"] == "astrbot:platforms" and not by(r, "qq.connected"),
      "没有 aiocqhttp 平台 → 错误（连没连上那一项不再重复报）", one(r, "qq.platform"))
r = keep(run(base(qq={"loaded": [], "any": False, "booting": True})))
check(st(r, "qq.platform") == "skip", "开机时插件比平台先加载 → skip（不当成错误）")
r = keep(run(base(qq={"loaded": [{"pid": "aiocqhttp", "conn": False, "n": 0}], "booting": False})))
check(st(r, "qq.connected") == "error" and "没连上" in one(r, "qq.connected")["title"] and one(r, "qq.connected")["fix"],
      "有 QQ 平台、协议端没连上 → 错误（写了去哪对配置）", one(r, "qq.connected"))
r = keep(run(base(qq={"loaded": [{"pid": "aiocqhttp", "conn": False, "n": 0}], "booting": True})))
check(st(r, "qq.connected") == "skip", "开机时还在等协议端连上 → skip")
r = keep(run(base(qq={"loaded": [{"pid": "aiocqhttp", "conn": None, "n": 0}]})))
check(st(r, "qq.connected") == "skip" and "查不了" in one(r, "qq.connected")["now"], "拿不到连接表 → skip「查不了」")
r = keep(run(base(qq={"loaded": [{"pid": "qq1", "conn": True, "n": 1}, {"pid": "qq2", "conn": False, "n": 0}]})))
check(st(r, "qq.connected") == "warn", "两个 QQ 平台一个没连上 → 警告")
r = keep(run(base(switch={"court": False})))
check(st(r, "core.enabled") == "warn" and one(r, "core.enabled")["ref"] == "plugin:court.enabled"
      and not by(r, "tool.active") and not by(r, "model.judge") and not by(r, "notify.to"),
      "总开关关着 → 警告；拉黑庭的那几项不再查（不适用）", [x["id"] for x in r])
r = keep(run(base(switch={"model_file": False, "admin_file": False})))
check(st(r, "core.courts") == "warn" and "谁都立不了案" in one(r, "core.courts")["title"] and not by(r, "tool.active"),
      "拉黑庭开着、模型和管理员都不能立案 → 警告", one(r, "core.courts"))
r = keep(run(base(switch={"block_group": False, "block_private": False})))
check(st(r, "core.courts") == "warn" and "哪里都不能立案" in one(r, "core.courts")["title"], "群聊、私聊立案都关着 → 警告")
r = keep(run(base(switch={"block": False, "fixup": False})))
check(st(r, "core.courts") == "warn" and "两个庭都关着" in one(r, "core.courts")["title"], "两个庭都关着 → 警告")
check(st(b0, "core.courts") == "ok" and "纠错庭：开" in one(b0, "core.courts")["now"], "正常：两个庭的开关一行写清")

# ═══════════════ ③ 立案工具 / 对话模型 ═══════════════
print("\n[③ 立案工具 / 对话模型能不能用工具]")
r = keep(run(base(tool={"state": "inactive"})))
x = one(r, "tool.active")
check(x and x["status"] == "error" and "停用" in x["title"] and "fatfish_court_file" in x["fix"] and "管理行为" in x["where"]
      and "「函数工具」" in x["where"] and x["ref"] == "astrbot:tools",
      "立案工具在 func_list 里 active=False → 错误（写了去 AstrBot 的哪里打开：插件 → 管理行为 →「函数工具」，搜工具名）", x)
r = keep(run(base(tool={"state": "missing"})))
check(st(r, "tool.active") == "skip" and "没找到" in one(r, "tool.active")["now"], "工具表里没注册 → skip")
r = keep(run(base(tool={"state": "unknown"})))
check(st(r, "tool.active") == "skip" and "这一项查不了" in one(r, "tool.active")["now"], "拿不到工具表（get_func / func_list / active）→ skip「这一项查不了」")
for mods, label in (([], "空列表"), (None, "没写"), (["text", "tool_use"], "含 tool_use"), (["text", "image", "tool_use"], "三样都勾")):
    r = keep(run(base(models={"default": {"id": "便宜模型", "mods": mods}})))
    check(st(r, "tool.model") == "ok", f"对话模型的 modalities {label} → 不报（空 = 全都支持）", one(r, "tool.model"))
r = keep(run(base(models={"default": {"id": "便宜模型", "mods": ["text"]}})))
x = one(r, "tool.model")
check(x and x["status"] == "error" and "工具使用" in x["title"] and "文本" in x["now"] and x["ref"] == "astrbot:provider.modalities"
      and "摘掉" in x["why"] and "「模型能力」" in x["where"] and "「对话模型」" in x["fix"],
      "modalities 只有 text → 错误（AstrBot 会把工具整批摘掉；去哪勾、换模型去哪换都写了）", x)
check(cu.lacks_tool(["text"]) and not cu.lacks_tool([]) and not cu.lacks_tool(None) and not cu.lacks_tool(["tool_use"]),
      "lacks_tool：只有非空、又不含 tool_use 的才算没勾")
r = keep(run(base(models={"ready": False})))
check(st(r, "tool.model") == "skip" and "先加载" in one(r, "tool.model")["now"], "开机时插件比模型先加载 → skip")
r = keep(run(base(models={"default": None})))
check(st(r, "tool.model") == "skip", "拿不到默认的对话模型 → skip")
sess = [{"where": "群#aaaa", "scope": "group:群#aaaa", "id": "群里单独的模型", "mods": ["text"]},
        {"where": "群#bbbb", "scope": "group:群#bbbb", "id": "便宜模型", "mods": ["text", "tool_use"]},
        {"where": "一个私聊", "scope": "global", "id": "私聊的模型", "mods": ["text", "image"]}]
r = keep(run(base(models={"sessions": sess})))
bad = [x for x in r if x["id"].startswith("tool.model.")]
check(len(bad) == 2 and {x["scope"] for x in bad} == {"group:群#aaaa", "global"} and all(x["status"] == "error" for x in bad)
      and st(r, "tool.model") == "ok" and "2 个" in one(r, "tool.model")["now"],
      "最近给过立案工具的会话：单独用的模型没勾 → 每个一条错误（群的只给那个群看）；跟默认一样的不重复报", [(x["id"], x["scope"]) for x in bad])
r = keep(run(base(models={"default": {"id": "便宜模型", "mods": ["text"]},
                          "sessions": [{"where": "群#aaaa", "scope": "group:群#aaaa", "id": "便宜模型", "mods": ["text"]}]})))
check(len([x for x in r if x["id"].startswith("tool.model")]) == 1, "会话用的就是默认那个模型：只报一条（默认那条）")
r = keep(run(base(switch={"model_file": False, "admin_file": True})))
check(not by(r, "tool.active") and not by(r, "tool.model"), "「模型能自己立案」关着：立案工具那两项不查（不适用）")

# ═══════════════ ④ 法官 / 核对模型 ═══════════════
print("\n[④ 法官 / 核对模型]")
r = keep(run(base(judge={"block": {"id": "已经删掉的模型", "exists": False}})))
x = one(r, "model.judge")
check(x and x["status"] == "error" and "找不到" in x["title"] and x["ref"] == "plugin:block.judge_provider_id" and "没判成" in x["why"],
      "法官模型 ID 填了、provider_exists 为假 → 错误（写明每个案子都会没判成）", x)
r = keep(run(base(judge={"block": {"id": "", "exists": None}})))
x = one(r, "model.judge")
check(x and x["status"] == "info" and "在用对话模型" in x["title"] and "决策模型" in x["why"] and "JSON" in x["why"] and "faq" not in x,
      "法官留空 → 提示「在用对话模型」（十.1：没另选模型不亮状态条），写明决策模型为什么用不上", x)
r = keep(run(base(judge={"block": {"id": "法官模型", "exists": False}}, models={"ready": False})))
check(st(r, "model.judge") == "skip", "开机时模型还没加载：填了的法官先不报找不到（skip）")
r = keep(run(base(judge={"block": {"id": "法官模型", "exists": None}})))
check(st(r, "model.judge") == "skip", "这一版查不了模型在不在（没有 get_provider_by_id）→ skip")
r = keep(run(base(judge={"fixup": {"id": "核对用的", "exists": False}})))
x = one(r, "model.check")
check(x and x["status"] == "error" and x["ref"] == "plugin:fixup.judge_provider_id" and "不核对" in x["why"], "核对模型填了却找不到 → 错误", x)
r = keep(run(base(judge={"fixup": {"id": "", "exists": None}})))
x = one(r, "model.check")
check(x and x["status"] == "info" and "在用对话模型" in x["title"] and "决策模型" in x["why"], "核对模型留空 → 提示「在用对话模型」", x)
r = keep(run(base(switch={"check": False})))
check(not by(r, "model.check"), "「立案后让判断模型核对」关着：核对模型不查")
r = keep(run(base(switch={"fixup_dup": True})))
check(not by(r, "model.check") and not by(r, "fixup.web"), "原来的纠错插件开着（纠错庭停用、交给它）：纠错庭那几项不查")

# ═══════════════ ⑤ 通知 / 管理员 / 不可逆 / 上网查 / 流式 ═══════════════
print("\n[⑤ 通知 / AstrBot 管理员 / 真删好友真清数据 / 上网查 / 流式]")
FRESH_N = {"to": 0, "admins": 0, "admins_astrbot": True}  # 出厂设置：「通知谁」空、AstrBot 的管理员 ID 只有 astrbot
r = keep(run(base(notify=FRESH_N)))
y = one(r, "astr.admins")
# v0.5.0（12-01 Mario 定）：两件改的是同一处（把 QQ 号加进管理员 ID，通知没填「通知谁」时就发给管理员）→ 平时并成一条提示
check(not by(r, "notify.to") and y and y["status"] == "info" and "astrbot" in y["now"] and "「通知谁」也没填 QQ 号" in y["now"]
      and y["ref"] == "astrbot:admins_id" and "/法庭" in y["why"] and "没人收到私聊通知" in y["why"]
      and "只在面板和 /法庭 案子、/法庭 申诉 里看得到" in y["why"] and "不带内容" in y["why"] and "管理指令和通知就都好了" in y["fix"]
      and cu.faq_for(y) is None,
      "出厂设置（「通知谁」空、管理员 ID 只有 astrbot）→ 一条提示「AstrBot 的管理员 ID 里没有 QQ 号」，写清通知也发不出去（不再单列「通知发不出去」）",
      [(x["id"], x["status"], x["now"]) for x in r if x["id"] in ("notify.to", "astr.admins")])
r = keep(run(base(notify=dict(FRESH_N, to_bad=2))))
check(not by(r, "notify.to") and "「通知谁」里的 2 个都不是 QQ 号" in one(r, "astr.admins")["now"], "「通知谁」填的都不是 QQ 号：并成的那一条照实写")
r = keep(run(base(notify=FRESH_N, unreached={"notify": 3, "deny": 0})))
x = one(r, "notify.to")
check(x and x["status"] == "warn" and x["now"].startswith("有 3 条通知（案子、申诉这些）没人收到") and not by(r, "astr.admins")
      and x["ref"] == "astrbot:admins_id" and "/法庭、/纠错" in x["why"] and "填「通知谁」（插件卡片上的齿轮 →「拉黑庭」→「通知谁」）" in x["fix"]
      and (cu.faq_for(x) or {}).get("q") == "案子、申诉没人收到私聊通知",
      "有通知没人收到（unreached.notify > 0）→ 那一条变成建议「通知发不出去」（带「没人收到私聊通知」那条常见问题；管理员那件一起写）", x)
rep_n = cu.report(base(notify=FRESH_N, unreached={"notify": 3}))
check(rep_n["headline"].endswith("通知发不出去：没有能私聊的 QQ 号 → 把你的 QQ 号加进 AstrBot 的管理员 ID"),
      "一句话状态：「→」后面写改哪（short）", rep_n["headline"])
r = keep(run(base(notify=FRESH_N, unreached={"notify": 0, "deny": 2})))
y = one(r, "astr.admins")
check(y and y["status"] == "warn" and y["now"].startswith("有人私聊发「/法庭 体检」被拒了 2 次；管理员 ID 里只有 astrbot") and not by(r, "notify.to")
      and (cu.faq_for(y) or {}).get("q") == "发 /法庭、/纠错 没反应，或者说权限不够",
      "有人私聊发「/法庭 体检」被拒（unreached.deny > 0）→ 建议（带「权限不够」那条常见问题）", y)
r = keep(run(base(notify=FRESH_N, unreached={"notify": 1, "deny": 4})))
check(st(r, "notify.to") == "warn" and "被拒了 4 次" in one(r, "notify.to")["now"] and not by(r, "astr.admins"),
      "两件都出了事：还是一条（通知那条，带上被拒几次）")
r = keep(run(base(notify={"to": 0, "admins": 2}, unreached={"notify": 5, "deny": 4})))
check(st(r, "notify.to") == "ok" and "AstrBot 的管理员" in one(r, "notify.to")["now"] and st(r, "astr.admins") == "ok",
      "「通知谁」没填、管理员里有 QQ 号 → 正常（发给管理员）；以前记的数不算（填好了）")
r = keep(run(base(notify={"to": 1, "admins": 0, "to_bad": 2}, unreached={"notify": 5})))
y = one(r, "astr.admins")
check(st(r, "notify.to") == "ok" and "不是 QQ 号" in one(r, "notify.to")["now"] and y["status"] == "info" and "通知谁" not in y["now"]
      and "没人收到" not in y["why"],
      "「通知谁」有 QQ 号：通知正常（不是号的另外写一句）；管理员 ID 没号照样单独提示一句（只说管理指令，通知的数不算）", y)
r = keep(run(base(switch={"notify": False}, notify={"to": 0, "admins": 0}, unreached={"notify": 2})))
check(st(r, "notify.to") == "ok" and "关着" in one(r, "notify.to")["now"] and st(r, "astr.admins") == "info"
      and "没人收到" not in one(r, "astr.admins")["why"], "「每个案子私聊告诉管理员」关着：不算问题（写明在哪看）；管理员那条只说管理指令")
r = keep(run({k: v for k, v in base().items() if k != "notify"}))
check(st(r, "notify.to") == "skip" and st(r, "astr.admins") == "skip", "收不到通知 / 管理员那一块 → 两项都写「查不了」")
r = keep(run(base(modes={"friend": "auto", "wipe": "shadow"})))
x = one(r, "block.friend_mode")
check(x and x["status"] == "warn" and "不可逆" in x["why"] and x["ref"] == "plugin:block.friend_mode" and not by(r, "block.wipe_mode"),
      "删好友是 auto → 警告（不可逆）", x)
r = keep(run(base(modes={"friend": "auto", "wipe": "auto"})))
check(st(r, "block.friend_mode") == "warn" and st(r, "block.wipe_mode") == "warn" and not by(r, "block.irreversible"), "删好友、清数据都是 auto → 各一条警告")
check(st(b0, "block.irreversible") == "ok" and "只提醒" in one(b0, "block.irreversible")["now"], "默认 shadow：正常")
r = keep(run(base(switch={"web_check": True}, web={"ready": False, "why": "AstrBot 的网页搜索（tavily）没填 key"})))
x = one(r, "fixup.web")
check(x and x["status"] == "warn" and "没填 key" in x["now"] and "网页搜索" in x["where"], "开了上网查、没 key → 警告", x)
r = keep(run(base(switch={"web_check": True}, web={"ready": True, "prov": "tavily", "tool": False, "how": "这个版本的 AstrBot 找不到内置搜索工具"})))
check(st(r, "fixup.web") == "warn" and "拿不到内置搜索工具" in one(r, "fixup.web")["title"], "开了上网查、拿不到搜索工具 → 警告")
r = keep(run(base(switch={"web_check": True}, web={"ready": True, "prov": "tavily", "tool": True, "how": "class:4.30", "today": 2})))
check(st(r, "fixup.web") == "ok" and "4.30" in one(r, "fixup.web")["now"] and "2 次" in one(r, "fixup.web")["now"],
      "开了上网查、工具拿得到 → 正常（写取工具走的哪一路）")
check(st(b0, "fixup.web") == "ok" and "get_builtin_tool" in one(b0, "fixup.web")["now"], "上网查关着：正常（照样写这一版取搜索工具走哪一路）")
r = keep(run(base(stream={"on": True, "raw": True})))
x = one(r, "astr.streaming")
check(x and x["status"] == "info" and "照顾到" in x["why"] and x["ref"] == "astrbot:provider_settings.streaming_response",
      "流式输出开着 → 提示（批 4 已经照顾到：不亮状态条）", x)
r = keep(run(base(stream={"on": False, "raw": True, "strategy": "turn_off"})))
check(st(r, "astr.streaming") == "ok" and "关闭流式回复" in one(r, "astr.streaming")["now"], "开着但选了「关闭流式回复」：照普通的发")

# ═══════════════ ⑥ 会话开关 / 花费 / 存档 / 时区 / 越界 / 能力 ═══════════════
print("\n[⑥ 会话开关 / 花费 / 存档 / 时区 / 数字项 / 能力]")
ss = [{"where": "群#aaaa", "scope": "group:群#aaaa", "ok": False, "why": "这个会话里关了本插件", "how": "disabled_plugins"},
      {"where": "一个私聊", "scope": "global", "ok": True, "why": "", "how": "config"}]
r = keep(run(base(sessions=ss)))
x = one(r, "core.sessions.1")
check(x and x["status"] == "info" and x["scope"] == "group:群#aaaa" and "关了本插件" in x["title"] and st(r, "core.sessions") == "ok",
      "4.30 会话覆盖关了本插件 → 提示（只给那个群看）", x)
check(not by(keep(run(base(sessions=[]))), "core.sessions"), "没见过会话：会话开关不报")
r = keep(run(base(spend={"uses": [{"use": "法官", "calls": 3, "fail": 5, "limit": 60, "brk": NOW + 300, "on": True, "need": True,
                                   "after": "开庭按没判成"}]})))
x = one(cu.report(base(spend={"uses": [{"use": "法官", "calls": 3, "fail": 5, "limit": 60, "brk": NOW + 300, "on": True, "need": True,
                                        "after": "开庭按没判成"}]}))["items"], "cost.judge")
check(x and x["status"] == "warn" and "先停到" in x["now"] and "连续失败" in x["title"] and "熔断" not in str(x) and "开庭按没判成" in x["why"]
      and x["ref"] == "plugin:block.judge_provider_id" and x.get("refs") == ["plugin:block.judge_daily_max"]
      and (x.get("faq") or {}).get("q") == "案子全是「法官没判成 → 放过」",
      "法官连续失败先停着 → 建议（写到几点、这段时间怎样；「去改」指到法官用哪个模型（不指每天上限）；下面带常见问题那一条；不用「熔断」这个词）", x)
r = keep(run(base(spend={"uses": [{"use": "核对", "calls": 200, "fail": 0, "limit": 200, "brk": 0, "on": True, "need": True, "after": "只立案"}]})))
check(st(r, "cost.check") == "info" and "用完" in one(r, "cost.check")["title"], "今天核对的次数用完 → 提示（照设定在走、第二天自己清零）")
r = keep(run(base(spend={"uses": [{"use": "法官", "calls": 0, "fail": 0, "limit": 0, "brk": 0, "on": True, "need": True, "after": "x"}]})))
check(st(r, "cost.judge") == "warn" and "0 次" in one(r, "cost.judge")["title"], "法官每天最多 0 次 → 警告（开庭全按没判成）")
r = keep(run(base(spend={"uses": [{"use": "试判", "calls": 0, "fail": 0, "limit": 0, "brk": 0, "on": True, "need": False, "after": "x"}]})))
check(st(r, "cost.today") == "ok", "试判每天 0 次（不能试判）：不算问题")
r = keep(run(base(spend={"uses": [{"use": "核对", "calls": 200, "fail": 0, "limit": 200, "brk": 0, "on": False, "need": True}]})))
check(st(r, "cost.today") == "ok", "关着的用途（核对关了）：额度满了也不报")
check(st(b0, "cost.today") == "ok" and "法官 1 次" in one(b0, "cost.today")["now"], "正常：花费那一行（今天各用途 次数 / 上限）")
# v0.6.0：每天上限 -1 = 不限（main.py 的 facts 里给 None）；体检不报「用完 / 0 次」，文案写「不限」
r = keep(run(base(spend={"uses": [{"use": "核对", "calls": 9999, "fail": 0, "limit": None, "brk": 0, "on": True, "need": True,
                                   "after": "只立案"}],
                   "line": "花费（今天，只算法庭自己调的模型）：核对 1千 次（不限）"})))
check(st(r, "cost.today") == "ok" and not by(r, "cost.check") and "（不限）" in one(r, "cost.today")["now"],
      "核对的上限是不限（None）：今天调了 9999 次也不报「用完」，花费那行写「不限」", one(r, "cost.today"))
r = keep(run(base(spend={"uses": [{"use": "法官", "calls": 9999, "fail": 0, "limit": None, "brk": 0, "on": True, "need": True,
                                   "after": "从轻放过"}]})))
bad_txt = [(x["id"], x["now"]) for x in r if x["id"].startswith("cost.")
           and ("None" in str(x.get("now")) or "-1" in str(x.get("now")))]

check(st(r, "cost.today") == "ok" and not by(r, "cost.judge") and not bad_txt,
      "法官的上限是不限（None）：不报「每天最多 0 次」、文案里没有 None / -1", bad_txt)
r = keep(run(base(spend={"uses": [{"use": "法官", "calls": 5, "fail": 0, "limit": -1, "brk": 0, "on": True, "need": True,
                                   "after": "从轻放过"}]})))
check(st(r, "cost.today") == "ok" and not by(r, "cost.judge"), "上限是 -1（没换成 None 的旧 facts）也按不限算，不误报 0 次")
r = keep(run(base(switch={"web_check": True}, web={"ready": True, "prov": "tavily", "tool": True, "how": "class:4.30", "today": 5,
                          "limit": None})))
x = one(r, "fixup.web")
check(x and x["status"] == "ok" and "（不限）" in x["now"] and "上限 0" not in x["now"] and "None" not in x["now"],
      "上网查的上限是不限（None）：写「（不限）」，不写「上限 0」", x)
r = keep(run(base(judge={"block": {"id": "法官模型", "exists": True},
                          "fixup": {"id": "", "exists": None, "chat_cap": -1, "cap": -1}})))
x = one(r, "model.check")
check(x and "每天上限按" not in x["now"] and "-1" not in x["now"],
      "核对退到对话模型、上限是不限（chat_cap 给的 -1）：不写「每天上限按 -1 次算」", x)
r = keep(run(base(store={"block": {"broken": "读坏了（不是能用的 JSON）", "mtime": 0}})))
x = one(r, "store.block")
check(x and x["status"] == "error" and "只读" in x["why"] and "不立案" in x["why"], "block.json 坏了 → 错误「拉黑庭只读、不立案」", x)
check(st(b0, "store.block") == "ok" and "分钟前" in one(b0, "store.block")["now"], "正常：写最近一次写盘（几分钟前）")
r = keep(run(base(store={"files": [{"name": "msgs.json", "readonly": True, "health": "", "mtime": 0}]})))
check(st(r, "store.files") == "warn" and "只读" in one(r, "store.files")["now"], "msgs.json 读不了（被占着）→ 警告")
r = keep(run(base(store={"files": [{"name": "state.json", "readonly": False, "health": "存档坏了，已用备份恢复", "mtime": NOW}]})))
check(st(r, "store.files") == "warn" and "备份" in one(r, "store.files")["now"], "state.json 用了备份 → 警告")
r = keep(run(base(store={"broken_files": 2})))
check(st(r, "store.files") == "ok" and ".broken" in one(r, "store.files")["now"], "以前读坏的存档留着：正常（写一句有几份）")
r = keep(run(base(tz={"label": "北京时间", "name": "Asia/Beijing", "doctor": "时区「Asia/Beijing」认不出（多半是写错或没装 tzdata）：本插件按北京时间算"})))
check(st(r, "tz.clock") == "warn" and one(r, "tz.clock")["ref"] == "astrbot:timezone", "时区认不出（fk.Clock.doctor 有话）→ 建议")
r = keep(run(base(tz={"label": "北京时间", "name": "Asia/Shanghai", "doctor": "时区「Asia/Shanghai」认不出（多半是写错或没装 tzdata）：本插件按北京时间算"})))
check(st(r, "tz.clock") == "info" and "北京时间" in one(r, "tz.clock")["title"] and "tzdata" in one(r, "tz.clock")["fix"],
      "时区就是 Asia/Shanghai、只是机器上没装时区数据 → 提示（按北京时间算，结果一样）", one(r, "tz.clock"))
check(st(b0, "tz.clock") == "ok" and "北京时间" in one(b0, "tz.clock")["now"], "时区正常：写按哪个时区算")
r = keep(run(base(clamped=[{"key": "block.cool_hours", "name": "拉黑庭 · 冷却几小时", "desc": "冷却几小时", "value": int(BIG),
                            "used": 8760.0, "lo": 0.0, "hi": 8760.0}])))
x = one(r, "conf.clamp")
check(x and x["status"] == "warn" and "冷却几小时" in x["now"] and not LONG.search(texts([x])) and x["ref"] == "plugin:block.cool_hours"
      and x["where"] == "插件卡片上的齿轮 →「拉黑庭」→「冷却几小时」（先打开这一组的「显示高级项」）",
      "数字项越界 → 警告（填的大数写成「万」，没有 5 位以上的数；去哪改 = fishkit 的写法：中文名一字不差、先打开高级项）", x)
r = keep(run(base(clamped=[{"key": "court.price_miss", "name": "价格", "desc": "价格", "value": -1, "used": 0.0, "lo": 0.0, "hi": 1000.0}])))
check(st(r, "conf.clamp") == "ok", "价格这种不在配置页显示的项越界：照样按边上的数算，体检不叫人去改（配置页上没有，十一.1）", one(r, "conf.clamp"))
r = keep(run(base(caps={"temp_part": False})))
check(st(r, "caps.temp_part") == "info", "找不到 TextPart → 提示（十.1：AstrBot 太老缺接口，不是用户配错了）")
r = keep(run(base(caps={"web_api": False})))
check(st(r, "caps.web_api") == "info", "没有 astrbot.api.web → 提示（AstrBot 太老：面板打不开）")
r = keep(run(base(panel=False)))
check(st(r, "caps.web_api") == "warn" and "没注册上" in one(r, "caps.web_api")["title"], "有 astrbot.api.web 但面板没注册上 → 建议")
r = keep(run(base(caps={"steering": "any_sender", "run_end_reason": True, "agent": True})))
check("4.30" in one(r, "caps.steering")["now"] and "4.30" in one(r, "caps.errors")["now"] and "4.30" in one(r, "caps.hooks")["now"],
      "4.30：追加输入 / 报错识别 / 会话开关各写这一版走的哪一路")
check("4.29.4" in one(b0, "caps.steering")["now"] and "4.29.4" in one(b0, "caps.errors")["now"] and "4.29.4" in one(b0, "caps.hooks")["now"],
      "4.29.4：同上")
check(st(keep(run(base(caps={"steering": ""}))), "caps.steering") == "skip", "认不出追加输入规则 → skip")
r = keep(run(base(today={"tool_given": 12, "tool_called": 2, "cases": 2, "judge_nf": 1, "judge_fail": 3, "screened": 4})))
x = one(r, "today.counts")
check(x and x["status"] == "ok" and "给了 12 轮" in x["now"] and "调了 2 次" in x["now"] and "没判成 1 个" in x["now"] and "失败 3 次" in x["now"],
      "今天：立案工具给了几轮、模型调了几次、法官没判成几个、调用失败几次", x)

# ═══════════════ ⑦ 让路（core/yields.py）═══════════════
print("\n[⑦ 同类插件：原来的纠错插件、兄弟插件、会让模型直接拉黑的插件（court-C8）]")
r = keep(run(base(stars={"names": ["astrbot_plugin_fatfish_fixup"]})))
x = one(r, "yield.old_fixup")
check(x and x["status"] == "info" and "纠错庭停用" in x["now"] and "停用" in x["fix"] and "让路" not in str(x),
      "原来的纠错插件也开着 → 提示（十.1：纠错庭已经自动停用、交给它；不用「让路」这个词）", x)
pe = cu.report(base(stars={"names": ["astrbot_plugin_fatfish_fixup", "astrbot_plugin_tattle"]}))["peers"]
check(pe["installed"] == ["大肥鱼 · 纠错（原来的纠错插件）", "LLM 告状机 tattle"] and len(pe["known"]) == len(yl.YIELDS) + 1
      and "peers" not in cu.report(base(stars=None)),
      "report 的 peers：认得几个（同类插件表里的全部 + LivingMemory）、装了哪几个（面板体检明细最后一行）；拿不到插件列表 → 不给", pe)
for name, tool, rid in (("astrbot_plugin_astrbot_enhance_mode", "enhance_ban_user", "enhance_mode"),
                        ("astrbot_plugin_polite_silence", "", "polite_silence"),
                        ("astrbot_plugin_tattle", "complain_to_receivers", "tattle")):
    r = keep(run(base(stars={"names": [name]}, tools_on=[tool] if tool else [])))
    x = one(r, f"yield.{rid}")
    check(x and x["status"] == "warn" and "不经过法庭" in x["why"] and "从轻、通知、申诉都管不到" in x["why"]
          and "法庭这边不用改" in x["fix"] and (not tool or tool in x["now"]),
          f"同装 {rid}{'（工具 ' + tool + '）' if tool else ''} → 建议「让模型不经过法庭直接拉黑」，只提醒（去它那边关）", x)
r = keep(run(base(tools_on=["enhance_ban_user"])))
check(st(r, "yield.enhance_mode") == "warn" and "名没认出来" in one(r, "yield.enhance_mode")["now"],
      "插件名没认出来（改了名）、但它的工具 enhance_ban_user 开着 → 照样建议")
r = keep(run(base(tools_on=["ban_user"])))
check(st(r, "yield.tool.ban_user") == "warn", "模型手里有个叫 ban_user 的工具（不知道是谁给的）→ 建议")
r = keep(run(base(stars={"names": ["鱼力max · 认 AI", "astrbot_plugin_fatfish_aiguard", "astrbot_plugin_angel_heart"],
                         "peers": {"aiguard": {"ver": "v1.4.0", "api": True}}})))
check(st(r, "yield.aiguard") == "ok" and "1.4.0" in one(r, "yield.aiguard")["now"] and st(r, "yield.angel_heart") == "ok"
      and not by(r, "yield.none"), "认 AI、天使之心装着 → 正常（写版本、让了什么）")
r = keep(run(base(stars={"names": ["astrbot_plugin_fatfish_alive"], "peers": {"alive": {"ver": "", "api": False}}})))
check(st(r, "yield.alive") == "ok" and "公开方法" in one(r, "yield.alive")["now"], "兄弟插件太老、没有法庭要用的公开方法：写一句（退回旧做法）")
check(not by(b0, "yield.none"), "什么都没装：不写这一行（只列装了的；面板体检明细最后一行写「认得 N 个，现在装了 0 个」）")
r = keep(run(base(tools_known=False)))
check(st(r, "yield.tools") == "skip", "拿不到工具表：只按插件名查（写一项「查不了」，不报错）")
stars = [types.SimpleNamespace(name="astrbot_plugin_tattle", activated=False),
         types.SimpleNamespace(name="astrbot_plugin_polite_silence", activated=True, display_name="礼貌性沉默"),
         types.SimpleNamespace(name="astrbot_plugin_fatfish_court", activated=True)]
nm = yl.installed_names(stars, exclude=("astrbot_plugin_fatfish_court",))
check("astrbot_plugin_tattle" not in nm and "astrbot_plugin_polite_silence" in nm and "astrbot_plugin_fatfish_court" not in nm,
      "只认装了并启用的（activated=False 的不算）、本插件自己不算", nm)
m = yl.match(["Astrbot-Plugin-Polite-Silence"])
check([x["id"] for x in m] == ["polite_silence"] and m[0]["installed"], "比关键字忽略大小写、下划线、横线")
check(yl.stray_tools(["enhance_ban_user", "ban_user"], yl.match([], ["enhance_ban_user"])) == ["ban_user"],
      "stray_tools：已经认到那一行的工具不再单独报")
check(all(set(r_) >= set(yl.FIELDS) and r_["kind"] in yl.KINDS and r_["level"] in yl.LEVELS for r_ in yl.YIELDS)
      and len({r_["id"] for r_ in yl.YIELDS}) == len(yl.YIELDS), "同类插件表每一行字段齐全、id 不重复")
check({r_["id"] for r_ in yl.rows("block")} == {"enhance_mode", "polite_silence", "tattle"}
      and {"enhance_ban_user", "complain_to_receivers"} <= set(yl.BLOCK_TOOLS), "court-C8 的名单放在数据里（不加配置项）")
check(not [k for k in ITEMS if re.search(r"ban|tattle|polite|enhance|yield", k)], "配置表里没有为同类插件表加的项")
src_y = (d / "core" / "yields.py").read_text(encoding="utf-8")
check(not re.search(r"turn_off|deactivate|terminate\(|set_config|save_config|\.config\[", src_y), "同类插件表只读：不去关、去改别的插件")

# ═══════════════ ⑧ 引用 / 配置的中文名 / 高级项 ═══════════════
print("\n[⑧ 引用：plugin: 在配置表里真有、中文名一字不差；高级项写了「先打开…」 / 「还要调别的」选哪块]")
bad_name = [(k, v, (ITEMS.get(k) or {}).get("description")) for k, v in cu.NAMES.items() if (ITEMS.get(k) or {}).get("description") != v]
check(not bad_name, "NAMES 的每一个都跟配置表的 description 一字不差", bad_name)
basic = {k for k, v in ITEMS.items() if "condition" not in v and "condition" not in SCHEMA[k.split(".")[0]]}
check(set(cu.BASIC) == basic, "BASIC（新手默认看得到的）跟配置表一致：其余都是高级项", (set(cu.BASIC) ^ basic))
SEC = SCHEMA.get("show_section") or {}
sec_lab = dict(zip(SEC.get("options") or [], SEC.get("labels") or []))
check(SEC.get("description") == cu.SECTION_DESC and (SEC.get("options") or [None])[0] == "none"
      and set(cu.SECTION) == set((SEC.get("options") or [])[1:]) and all(sec_lab.get(g) == lab for g, lab in cu.SECTION.items()),
      "SECTION（「还要调别的」下拉框选哪块）跟配置表的 options / labels 一字不差", (sec_lab, cu.SECTION))
for k in ITEMS:
    w = cu.where_plugin(k)
    g = k.split(".")[0]
    lab = ITEMS[k]["description"]
    if ITEMS[k].get("invisible"):
        ok = "不在配置页显示" in w
    elif g in cu.SECTION:
        ok = w == f"插件卡片上的齿轮 →「还要调别的」选「{cu.SECTION[g]}」→「{lab}」"
    elif k in basic:
        ok = w == f"插件卡片上的齿轮 →「{cu.GROUP_NAME[g]}」→「{lab}」"
    else:
        ok = (w == f"插件卡片上的齿轮 →「{cu.GROUP_NAME[g]}」→「{lab}」（{cu.ADV_TIP}）"
              and ITEMS[f"{g}.show_advanced"]["description"] == cu.SWITCH[g] == "显示高级项")
    if not ok:
        check(False, f"where_plugin({k}) 的去哪改不对", w)
        break
else:
    check(True, "where_plugin（十一.1，fishkit.plugin_where）：「插件卡片上的齿轮 →「拉黑庭」→「中文名」」；细项写「先打开这一组的「显示高级项」」；"
                "总开关组、冒充核对、申诉写「还要调别的」选哪块；不在配置页显示的写明只能手改")
check(cu.where_plugin("block.cool_hours") == cu.fk.where_text("plugin:block.cool_hours", schema=SCHEMA, plugin=cu.PLUGIN, name=cu.NAME)
      and cu.where_astr("timezone", "4.29.4") == "系统设置（左侧栏最底下）→ 常规 → 基础运行 →「时区」"
      and cu.where_astr("provider_settings.streaming_response", "4.30.0b2") == "配置文件 → AI → 通用设置 → 消息处理 →「流式输出」"
      and cu.where_of("card:reload") == "左侧「插件」→「鱼力max · 法庭」卡片底部的刷新图标（重载插件）"
      and cu.where_of("panel:") == "WebUI 左侧「扩展功能」→「法庭面板」" and "4.29：" in cu.where_astr("session") and "4.30：" in cu.where_astr("session"),
      "去哪改都是 fishkit 1.3.0 的位置表出的（体检只写这一版的点法；不知道版本时两版不一样的两版都写）")
src_ck = (d / "core" / "checkup.py").read_text(encoding="utf-8")
check(not re.search(r"^ASTR\s*=|AstrBot 配置 →|本插件配置 →|AI → 其他配置|系统配置 →|AstrBot WebUI →", src_ck, re.M),
      "core/checkup.py 不再自己抄一份 AstrBot 位置表、不写 WebUI 上没有的老叫法（十一.1）")
refs = [(x["id"], x["ref"], x["where"]) for x in ALL if str(x.get("ref")).startswith("plugin:")]
bad_ref = [(i_, r_) for i_, r_, _ in refs if r_[7:] not in ITEMS]
check(refs and not bad_ref, f"体检里出现的每个 plugin: 引用（{len({r_ for _, r_, _ in refs})} 个）在配置表里都有", bad_ref)
bad_where = [(i_, r_, w_) for i_, r_, w_ in refs if f"「{ITEMS[r_[7:]]['description']}」" not in w_ and r_[7:] in ITEMS]
check(not bad_where, "引用了 plugin: 的那一项，where 里写的中文名跟配置表一字不差", bad_where[:3])
for x in cu.TROUBLES:
    body = x["symptom"] + x["look"] + cu.faq_fix(x)
    probs = []
    for r_ in x["refs"]:
        if not r_.startswith("plugin:"):
            continue
        k = r_[7:]
        if k not in ITEMS:
            probs.append(f"{k} 不在配置表里")
            continue
        if f"「{ITEMS[k]['description']}」" not in body:
            probs.append(f"没写「{ITEMS[k]['description']}」")
        g = k.split(".")[0]
        if k not in basic and g in cu.SWITCH and cu.ADV_TIP not in body:
            probs.append(f"{k} 是高级项，没写先打开")
        if g in cu.SECTION and f"「还要调别的」选「{cu.SECTION[g]}」" not in body:
            probs.append(f"{k} 收在「还要调别的」里，没写选哪块")
    if probs:
        check(False, f"「哪里不对」{x['id']}", probs)
        break
else:
    check(True, f"常见问题表 {len(cu.TROUBLES)} 行：每个 plugin: 引用都在、中文名一字不差、高级项写了「先打开…」 / 「还要调别的」选哪块")
check(cu.TROUBLES[0]["symptom"].startswith("装了没反应") and cu.TROUBLES[-1]["id"] == "other" and "体检" in cu.TROUBLES[-1]["look"]
      and len({x["id"] for x in cu.TROUBLES}) == len(cu.TROUBLES) and all(set(x) == {"id", "symptom", "look", "fix", "a", "refs"} and x["a"]
                                                                         for x in cu.TROUBLES),
      "常见问题第一行是「装了没反应」、最后一行指向体检；字段齐全（a = 体检里那一项下面跟的一两句）、id 不重复")
bad_words = [(x["id"], w) for x in cu.TROUBLES for w in ("让路", "熔断", "兜底", "哪里不对") if w in x["symptom"] + x["look"] + cu.faq_fix(x) + x["a"]]
check(not bad_words, "常见问题表里没有词表里要换掉的词（让路、熔断、兜底）、不再说「哪里不对」页", bad_words)
mapped = {fid for _, fid in cu.FAQ_OF}
check(mapped <= set(cu.FAQ_IDS), "体检里带的常见问题（FAQ_OF）只配 README 第一屏那几行（faq.q 在 README 里一字不差）", mapped - set(cu.FAQ_IDS))
FQ_ALL = cu.report(base(tool={"state": "inactive"}, judge={"block": {"id": "x", "exists": False}, "fixup": {"id": "", "exists": None}},
                         notify={"to": 0, "admins": 0}, switch={"web_check": True}, web={"ready": False},
                         qq={"loaded": [{"pid": "q", "conn": False, "n": 0}], "booting": False}))["items"]
fq_items = [x for x in FQ_ALL if x.get("faq")]
check(fq_items and all(x["status"] in ("error", "warn") for x in fq_items)
      and all(x["faq"]["q"] in [e["symptom"] for e in cu.TROUBLES if e["id"] in cu.FAQ_IDS] and x["faq"]["a"] for x in fq_items)
      and not [x for x in FQ_ALL if x["status"] not in ("error", "warn") and x.get("faq")] and not [x for x in ALL if x.get("faq")]
      and {x["id"] for x in fq_items} >= {"tool.active", "model.judge", "qq.connected"},
      f"faq 只给要处理 / 建议的项带（{len(fq_items)} 项带了），q 是 README 那几行的症状、a 有字", [(x["id"], x["status"]) for x in fq_items][:5])
fq = cu.faq_markdown()
check(len(fq.splitlines()) == len(cu.TROUBLES) + 2 and not leaks(fq) and cu.troubles() == [dict(x) for x in cu.TROUBLES],
      "README「常见问题」用同一份（faq_markdown 一行一个症状）")
check(cu.ref_name("plugin:block.notify_to")[0] == "通知谁" and cu.ref_name("astrbot:admins_id")[1] == "配置文件 → 访问控制 → 管理员 →「管理员 ID」"
      and cu.ref_name("x") == ("", ""), "ref_name：plugin: / astrbot: → 中文名和去哪改")
check(all(isinstance(x["fix"], tuple) and x["fix"] for x in cu.TROUBLES) and "插件卡片上的齿轮 →「拉黑庭」→「通知谁」→ 只想收通知、不给管理权限：填你的 QQ 号" in fq
      and "配置文件 → 访问控制 → 管理员 →「管理员 ID」→" in fq and "AstrBot 配置" not in fq and "本插件配置" not in fq,
      "常见问题的「改哪项」是 (ref, 怎么改) 拼的：去哪改用 fishkit 的位置表（README 两版都写）", fq[:300])

# ═══════════════ ⑨ 所有输出：status、号码、emoji、「出错」═══════════════
print("\n[⑨ 所有输出：status 只有五种、没有 5 位以上的数字、没有 emoji、问题行不带「出错」]")
check({x["status"] for x in ALL} == set(cu.STATUSES), "跑过的各种输入里五种 status 都出现过、没有别的", {x["status"] for x in ALL})
check(not [x for x in ALL if re.search("让路|熔断|兜底", texts([x]))], "体检的字里没有词表里要换掉的词（十.4：让路、熔断、兜底）",
      [x["id"] for x in ALL if re.search("让路|熔断|兜底", texts([x]))][:3])
long_in = base(qq={"loaded": [{"pid": "qq" + BIG, "conn": False, "n": 0}], "booting": False},
               models={"default": {"id": "模型" + BIG, "mods": ["text"]},
                       "sessions": [{"where": "群#" + BIG, "scope": "group:" + BIG, "id": "另一个" + BIG, "mods": ["text"]}]},
               judge={"block": {"id": "法官" + BIG, "exists": False}},
               sessions=[{"where": "群#k3fa", "scope": "group:群#k3fa", "ok": False, "why": "关了" + BIG, "how": "x"}],
               spend={"uses": [{"use": "核对" + BIG, "calls": 1, "fail": 5, "limit": 9, "brk": NOW + 60, "on": True, "need": True}]},
               stars={"names": [], "peers": {}, "known": True}, tools_on=["ban_user"])
lr = keep(run(long_in))
check(not LONG.search(texts(lr)), "外来的字（平台名、模型名、用途名、scope）里带长数字：输出里一律打掉（规则漏了也有 _clean 兜底）",
      LONG.findall(texts(lr))[:3])
check(not LONG.search(texts(ALL)), "所有项的字里都没有 5 位以上的数字", LONG.findall(texts(ALL))[:3])
check(not EMOJI.search(texts(ALL)), "不用 emoji（QQ 上显示不一致）", EMOJI.findall(texts(ALL))[:3])
check(not [x for x in ALL if "出错" in texts([x])], "没有一项带「出错」两个字（e2e 拿它认兜住的异常）", [x["id"] for x in ALL if "出错" in texts([x])][:3])

# ═══════════════ ⑩ 聊天里怎么显示 / 日志 / 第一行 ═══════════════
print("\n[⑩ 聊天文字（fishkit.check_chat）：群里最多 6 条、要处理在前；日志只有问题行 + 一行汇总；/法庭 第一行]")
many = base(tool={"state": "inactive"}, models={"default": {"id": "便宜模型", "mods": ["text"]},
                                                 "sessions": [{"where": "群#aaaa", "scope": "group:群#aaaa", "id": "另一个", "mods": ["text"]}]},
            judge={"block": {"id": "已经删掉的", "exists": False}, "fixup": {"id": "", "exists": None}}, notify={"to": 0, "admins": 0},
            modes={"friend": "auto", "wipe": "auto"}, tz={"name": "Mars/Base", "doctor": "时区认不出"}, stars={"names": ["astrbot_plugin_tattle"]},
            store={"block": {"broken": "读坏了"}, "files": [{"name": "msgs.json", "readonly": True, "health": "", "mtime": 0}]},
            caps={"web_api": False}, panel=True, switch={"web_check": True}, web={"ready": False, "why": "没填 key"},
            clamped=[{"key": "block.cool_hours", "name": "冷却几小时", "desc": "冷却几小时", "value": -5, "used": 0.1, "lo": 0.1, "hi": 99}])
rep = cu.report(many)
items = rep["items"]
probs = cu.problems(items)
check(len(probs) >= 10 and [x["status"] for x in items[: len(probs)]] == [x["status"] for x in probs]
      and items[0]["status"] == "error", "report 的项按 要处理 → 建议 → 提示 → 正常 → 查不了 排", [x["status"] for x in items][:12])
check(rep["headline"].startswith(f"有 {rep['summary']['error']} 件事要处理：") and " → " in rep["headline"]
      and rep["headline"] == cu.fk.check_headline(rep["summary"], items),
      "一句话状态（fishkit.check_headline）：「有 N 件事要处理：第一件的标题 → 怎么改」", rep["headline"])
g = cu.chat_text(rep, "group:群#aaaa")
heads = [ln for ln in g.splitlines() if ln.startswith(("【要处理】", "【建议】"))]
check(len(heads) == cu.CHAT_MAX == 6 and all(h.startswith("【要处理】") for h in heads[:4]) and "还有" in g and "面板「体检明细」" in g,
      "群里要处理 / 建议最多列 6 条（要处理在前），多的写「还有 N 条，去面板「体检明细」看」", heads)
order = [h.startswith("【要处理】") for h in heads]
check(order == sorted(order, reverse=True), "要处理都排在建议前面", heads)
gl = g.splitlines()
check(gl[0].startswith(f"鱼力max · 法庭 v{PVER} 体检（AstrBot 4.29.4）：有 ") and "件事要处理" in gl[0]
      and gl[-2] == "只读，没改任何设置；要改的请 AstrBot 管理员在 WebUI 里改。"
      and gl[-1] == "面板：WebUI 左侧「扩展功能」→「法庭面板」（最上面点开「体检明细」）"
      and "影响：" in g and "改：" in g and len([ln for ln in gl if ln.startswith("【提示】")]) == cu.TIPS == 2,
      "第一行写版本和汇总，每条写影响和改哪里；再列最要紧的 2 条提示；倒数第二行写只读、要改请管理员在 WebUI 里改，最后一行写面板在哪（十一.2）", g[-400:])
check(g == cu.fk.check_chat(dict(rep, items=cu.visible(items, "group:群#aaaa")), limit=6, name="鱼力max · 法庭", panel=True, tips=2,
                            panel_at="WebUI 左侧「扩展功能」→「法庭面板」"),
      "聊天里的体检就是 fishkit.check_chat 出的（9 个插件同一套写法）")
check("面板：" not in cu.chat_text(dict(rep, panel=False), "group:群#aaaa"), "这一版没有面板（接口没注册上）：最后不写面板在哪")
gb = cu.chat_text(rep, "group:群#bbbb")
check("群#aaaa的对话模型没勾" in g and "群#aaaa" not in gb, "只给本群的那一项：别的群看不到（scope 过滤）")
pv = cu.chat_text(rep)
check(len([ln for ln in pv.splitlines() if ln.startswith(("【要处理】", "【建议】"))]) == min(len(probs), cu.PRIVATE_MAX),
      "私聊（AstrBot 管理员看全部）要处理 / 建议最多列 12 条")
check(not [x for x in probs if x["status"] not in ("error", "warn")], "problems：只有要处理和建议")
check(not LONG.search(g + pv) and not EMOJI.search(g + pv) and "出错" not in g + pv, "聊天文字里没有 5 位以上的数字、没有 emoji、没有「出错」")
ok_rep = cu.report(base())
check(cu.status_line(ok_rep) == "体检：正常" and cu.status_line(rep).startswith("体检：有 ")
      and "件事要处理" in cu.status_line(rep) and "条建议" in cu.status_line(rep) and cu.status_line(rep).endswith("（发 /法庭 体检 看）"),
      "/法庭 第一行（fishkit.check_status_line）：「体检：正常」/「体检：有 x 件事要处理、y 条建议（发 /法庭 体检 看）」", cu.status_line(rep))
fresh = cu.report(base(judge={"block": {"id": "", "exists": None}, "fixup": {"id": "", "exists": None}},
                       notify={"to": 0, "admins": 0, "admins_astrbot": True}, stream={"on": True, "raw": True}))
check(cu.status_line(fresh) == "体检：正常" and fresh["headline"] == "正常" and fresh["summary"]["info"] >= 4,
      "全新安装的样子（法官、核对都没选模型、「通知谁」没填、管理员 ID 只有 astrbot、流式开着）：只有提示，状态是「正常」",
      (fresh["summary"], [x["title"] for x in fresh["items"] if x["status"] in ("error", "warn")]))
firsts = [x["id"] for x in fresh["items"] if x.get("first")]
fg = cu.chat_text(fresh, "group:群#aaaa")
tips = [ln for ln in fg.splitlines() if ln.startswith("【提示】")]
check(firsts == ["model.judge", "astr.admins"] or sorted(firsts) == ["astr.admins", "model.judge"],
      "全新安装最该做的 2 条提示标「新手先做」（first）：管理员 ID 里加上自己的 QQ 号、给法官另选模型", firsts)
check(len(tips) == 2 and all("（新手先做）" in ln for ln in tips) and any("管理员 ID" in ln for ln in tips) and any("法官模型" in ln for ln in tips),
      "群里的「/法庭 体检」：全新安装没有要处理 / 建议，照样列出那 2 条「新手先做」的提示（十一.2）", fg)
check(all(x.get("ref") for x in fresh["items"] if x["status"] in ("error", "warn", "info")),
      "体检里每一条要处理 / 建议 / 提示都有 ref（面板「去改」从它推）", [x["id"] for x in fresh["items"] if x["status"] in ("error", "warn", "info")
                                                               and not x.get("ref")])
allref = [x for x in ALL if x["status"] in ("error", "warn", "info") and not x.get("ref")
          and not x["id"].startswith("cost.核对")]  # 「核对 + 长数字」这种认不出的用途名是测打码用的，不知道去哪改
check(not allref, "跑过的各种输入里，要处理 / 建议 / 提示的每一条都带 ref", [(x["id"], x["title"]) for x in allref][:5])
held = cu.report(base(holds={"n": 1, "text": "临时 1 条：所有群先不立案（到 16:00）"}))
hx = one(held["items"], "holds.now")
check(hx and hx["status"] == "info" and "先不立案" in hx["now"] and hx["ref"] == "panel:" and held["headline"] == "正常"
      and not by(cu.report(base())["items"], "holds.now"),
      "面板「这一阵」有临时设置 → 一条提示（不亮状态条，写着去面板撤销）；没有就不写（全新安装体检不变）", hx)
only_g = cu.report(base(models={"sessions": [{"where": "群#aaaa", "scope": "group:群#aaaa", "id": "另一个", "mods": ["text"]}]}))
check(cu.status_line(only_g, "group:群#aaaa") != cu.status_line(only_g, "group:群#bbbb") and cu.status_line(only_g, "group:群#bbbb") == "体检：正常",
      "第一行也按谁在看算（别的群的问题不算进来）")
lines = cu.log_lines(rep)
check(len(lines) == len(probs) + 1 and lines[-1][0] == "info" and lines[-1][1].startswith("体检：")
      and all(t.startswith("体检【") for _, t in lines[:-1]), "日志：只有问题行（一条一行）+ 一行汇总", [t[:30] for _, t in lines])
check(all(lv == "warning" for lv, t in lines[:-1]) and not [t for _, t in lines if "【提示】" in t],
      "问题行（要处理、建议）打 warning；提示不写进日志（fishkit.check_log）")
check(cu.log_lines(rep, why="开机")[-1][1].startswith("体检（开机）："), "汇总那一行写是哪一次（「体检（开机）：…」）")
check(not [t for _, t in lines if "出错" in t] and not LONG.search("".join(t for _, t in lines)), "问题行不带「出错」、没有 5 位以上的数字")
check(len(cu.log_lines(ok_rep)) == 1, "全都正常：日志只有一行汇总")
th = cu.Throttle(30)
check(th.allow("g:1", 100.0) and not th.allow("g:1", 129.0) and th.allow("g:1", 130.5) and th.allow("g:2", 129.0),
      "Throttle：同一个 key 30 秒只放行一次（别的 key 不受影响）")
check(cu.summarize(items) == cu.fk.check_counts(items) and set(cu.summarize(items)) == set(cu.STATUSES), "汇总五级（fishkit.check_counts）")
check(cu.norm_ver("4.30.0-beta.2") == "4.30.0b2" and cu.norm_ver("v4.29.4") == "4.29.4", "版本号的写法：4.30.0-beta.2 → 4.30.0b2")

# ═══════════════ ⑪ 外壳（main.py，假的 astrbot 包）═══════════════
print("\n[⑪ 外壳：收集输入、/法庭 体检的权限、开机日志、计数、缓存]")
try:
    MAIN = fa.load_main(d)
    err = ""
except Exception as e:  # noqa: BLE001
    MAIN, err = None, repr(e)
check(MAIN is not None, "main.py 在假的 astrbot 包上能导入", err)


class Prov:
    def __init__(self, pid, mods):
        self.provider_config = {"id": pid, "modalities": mods}
        self._id = pid

    def meta(self):
        return types.SimpleNamespace(id=self._id)

    async def text_chat(self, *a, **k):
        raise AssertionError("体检不该调模型")


class Tool:
    def __init__(self, name, active=True):
        self.name, self.active = name, active


class Bot:
    def __init__(self, n=1):
        self._wsr_api_clients = {str(20000 + i): object() for i in range(n)}


class Plat:
    def __init__(self, n=1):
        self.bot = Bot(n)

    def meta(self):
        return types.SimpleNamespace(id="aiocqhttp", name="aiocqhttp")

    def get_client(self):
        return self.bot


class PeerStar:
    def __init__(self, name, activated=True, version="v1.0.0"):
        self.name, self.activated, self.version = name, activated, version
        self.root_dir_name, self.display_name = name, ""
        self.star_cls = types.SimpleNamespace(is_bot=lambda uid: False)
        self.touched = []

    def __setattr__(self, k, v):
        if getattr(self, "touched", None) is not None and k != "touched":
            self.touched.append(k)
        object.__setattr__(self, k, v)


class CkCtx(fa.Ctx):
    """假 Context：模型（带 modalities）、函数工具表、插件列表、QQ 平台（连着几个号）、按会话的配置（4.30 会话覆盖）"""

    def __init__(self, admins=(ADMIN,), mods=("text", "tool_use"), tools="active", stars=(), qq=1, providers=True):
        super().__init__(admins=admins)
        self.provs = {"便宜模型": Prov("便宜模型", list(mods)), "另一个": Prov("另一个", ["text"])} if providers else {}
        self.by_umo = {}
        self.tools = [] if tools == "missing" else [Tool(MAIN.TOOL_NAME, tools == "active"), Tool("web_search_tavily")]
        self.no_tools = tools == "unknown"
        self.stars = list(stars)
        self.platform_manager = types.SimpleNamespace(platform_insts=[Plat(qq)] if qq is not None else [])
        self.over = {}  # umo → 会话覆盖后的配置（4.30）
        self.calls = []

    def get_config(self, umo=None):
        c = {"admins_id": list(self.admins), "timezone": "Asia/Shanghai", "provider_settings": {"streaming_response": False}}
        if umo and umo in self.over:
            c.update(self.over[umo])
        return c

    def get_all_providers(self):
        return list(self.provs.values())

    async def get_using_provider_async(self, umo=None):
        pid = self.by_umo.get(umo, "便宜模型")
        return self.provs.get(pid)

    def get_provider_by_id(self, pid):
        return self.provs.get(pid)

    def get_llm_tool_manager(self):
        if self.no_tools:
            raise AttributeError("没有工具管理器")
        return types.SimpleNamespace(func_list=self.tools)

    def get_all_stars(self):
        return list(self.stars)

    def get_registered_star(self, name):
        return next((s for s in self.stars if s.name == name), None)

    async def llm_generate(self, chat_provider_id=None, prompt=None, system_prompt=None):
        self.calls.append(chat_provider_id)
        return types.SimpleNamespace(completion_text="", role="assistant")


STARS = []


def mkstar(cfg=None, ctx=None):
    base_cfg = {"block": {"judge_provider_id": "便宜模型", "notify_to": [ADMIN]}, "fixup": {"judge_provider_id": "便宜模型"}}
    for g_, v in (cfg or {}).items():
        base_cfg.setdefault(g_, {}).update(v)
    ctx = ctx or CkCtx()
    s = MAIN.FatfishCourt(ctx, base_cfg)
    STARS.append(s)
    return ctx, s


def ev(uid, text="法庭 体检", gid="", name="", admin=None, role="member"):
    return fa.Event(uid, name=name, gid=gid, admin=(uid == ADMIN) if admin is None else admin, text=text, self_id=BOT, role=role)


class FT:
    def __init__(self, names):
        self.names = list(names)

    def get_tool(self, n):
        return n if n in self.names else None

    def remove_tool(self, n):
        self.names.remove(n)


def mkreq(tools):
    return types.SimpleNamespace(prompt="你好", system_prompt="", func_tool=FT(tools), extra_user_content_parts=[], contexts=[])


def snap_files(s):
    out = {}
    for p in sorted(s.data_dir.rglob("*")):
        if p.is_file():
            out[str(p.relative_to(s.data_dir))] = (p.stat().st_mtime_ns, p.read_bytes())
    return out


async def main_tests():
    # ── 收集输入 ──
    ctx, s = mkstar()
    s.store.save()  # 先落一份 block.json（看体检前后一个字节都不变）
    s._save(force=True)
    cfg0 = copy.deepcopy(dict(s.config))
    f0 = snap_files(s)
    inp = await s._ck_input("cmd")
    check(inp["tool"]["state"] == "active" and inp["models"]["default"]["mods"] == ["text", "tool_use"] and inp["qq"]["loaded"][0]["conn"] is True
          and inp["judge"]["block"]["exists"] is True and inp["notify"]["to"] == 1 and inp["switch"]["block"] is True,
          "收集输入：立案工具、默认对话模型、QQ 连着、法官找得到、通知谁有 QQ 号", {k: inp.get(k) for k in ("tool", "qq", "judge")})
    rep = await s.checkup_report()
    check(not [x for x in rep["items"] if x["status"] == "error"], "配好的假 AstrBot：没有错误",
          [(x["id"], x["title"]) for x in rep["items"] if x["status"] == "error"])
    check(not ctx.calls and not ctx.sent and snap_files(s) == f0 and dict(s.config) == cfg0
          and all(t.active == (t.name != "x") for t in ctx.tools), "体检只读：没调模型、没发消息、没写任何文件、没改配置、没碰工具表")
    check(await s.checkup_report() is rep and (await s.checkup_report(force=True)) is not rep, "结果缓存 60 秒（force 才重查）")
    check(s.snapshot().get("checkup") is s._ck_cache[1], "面板 state 里带最近一次体检（同一份，批 9 画）")
    for tools, want in (("inactive", "inactive"), ("missing", "missing"), ("unknown", "unknown")):
        c2, s2 = mkstar(ctx=CkCtx(tools=tools))
        i2 = await s2._ck_input("cmd")
        r2_ = await s2.checkup_report()
        check(i2["tool"]["state"] == want and {"inactive": "error", "missing": "skip", "unknown": "skip"}[want] ==
              next(x["status"] for x in r2_["items"] if x["id"] == "tool.active"),
              f"外壳：立案工具 {want} → {'错误' if want == 'inactive' else 'skip'}")
    c3, s3 = mkstar(ctx=CkCtx(mods=("text",)))
    r3 = await s3.checkup_report()
    check(any(x["id"] == "tool.model" and x["status"] == "error" for x in r3["items"]), "外壳：默认对话模型只勾了文本 → 错误")
    c4, s4 = mkstar({"block": {"judge_provider_id": "不存在的模型"}, "fixup": {"judge_provider_id": ""}})
    r4 = await s4.checkup_report()
    st4 = {x["id"]: x["status"] for x in r4["items"]}
    check(st4.get("model.judge") == "error" and st4.get("model.check") == "info", "外壳：法官填了找不到 → 要处理；核对留空 → 提示", st4)
    c5, s5 = mkstar({"block": {"notify_to": [], "cool_hours": -5}}, ctx=CkCtx(admins=("astrbot",)))
    r5 = await s5.checkup_report()
    st5 = {x["id"]: x["status"] for x in r5["items"]}
    check("notify.to" not in st5 and st5.get("astr.admins") == "info", "外壳：通知谁没填、admins_id 只有 astrbot → 并成一条提示（出厂设置）", st5)
    # v0.5.0：真出了事才变建议 —— 通知没人收到、私聊发「/法庭 体检」被拒，各记一笔（存 state.json）；填好以后清零
    check(await s5._notify("【法庭·拉黑庭】测试") is False and s5.unreached == {"notify": 1, "deny": 0} and s5._ck_cache is None,
          "外壳：没有能私聊的 QQ 号、一条通知没发出去 → 记一笔（体检缓存作废）", s5.unreached)
    r5b = await s5.checkup_report()
    x5 = next((x for x in r5b["items"] if x["id"] == "notify.to"), {})
    check(x5.get("status") == "warn" and "有 1 条通知" in x5.get("now", "") and r5b["summary"]["warn"] >= 1
          and not any(x["id"] == "astr.admins" for x in r5b["items"]), "外壳：记过一笔 → 体检那一条变成建议", x5)
    s5._ck_gate.at.clear()
    out_g = await fa.run(s5.court_checkup(ev("10004", gid="75044", name="群友", role="member")))
    check(out_g == [cu.DENY_TEXT] and s5.unreached["deny"] == 0, "外壳：群里普通群友被拒 → 不记（群主、群管理员在本群能看）", s5.unreached)
    out_p = await fa.run(s5.court_checkup(ev("10005", gid="", name="装插件的人")))
    check(out_p == [cu.deny_private_text("10005")] and s5.unreached["deny"] == 1, "外壳：私聊被拒（不是 AstrBot 管理员）→ 记一笔", s5.unreached)
    check(await fa.run(s5.court_checkup(ev("10005", gid="", name="装插件的人")))== [] and s5.unreached["deny"] == 1,
          "外壳：30 秒里再发、这次不回 → 不另记")
    s5._save(force=True)
    saved5 = json.loads(s5.state_file.read_text(encoding="utf-8")).get(MAIN.UNREACHED_KEY)
    check(saved5 == {"notify": 1, "deny": 1}, "外壳：这两个数写进 state.json（重启不丢）", saved5)
    check(MAIN.FatfishCourt._unreached_of({"notify": "x", "deny": -3}) == {"notify": 0, "deny": 0}
          and MAIN.FatfishCourt._unreached_of(None) == {"notify": 0, "deny": 0}
          and MAIN.FatfishCourt._unreached_of({"notify": 10 ** 9}) == {"notify": MAIN.UNREACHED_MAX, "deny": 0}, "外壳：存档里的数读坏了 → 当 0；太大的截到上限")
    c5.admins = ("astrbot", ADMIN)
    i5 = await s5._ck_input("cmd")
    check(i5["unreached"] == {"notify": 0, "deny": 0} and s5.unreached == {"notify": 0, "deny": 0},
          "外壳：管理员 ID 里加上 QQ 号以后 → 两个数都清零", i5.get("unreached"))
    s5.unreached.update(notify=2, deny=3)
    c5.admins = ("astrbot",)
    s5.config["block"]["notify_to"] = [ADMIN]
    s5._refresh_cfg()
    i5 = await s5._ck_input("cmd")
    check(i5["unreached"] == {"notify": 0, "deny": 3}, "外壳：只填了「通知谁」→ 只清通知那个数（管理指令还是用不了）", i5.get("unreached"))
    xc = next((x for x in r5["items"] if x["id"] == "conf.clamp"), {})
    check(xc.get("status") == "warn" and xc.get("ref") == "plugin:block.cool_hours" and "「冷却几小时」" in xc.get("where", ""),
          "外壳：冷却几小时填了 -5 → 数字项越界警告（中文名从配置表读、一字不差）", xc)
    pr5 = [(x["id"], x["ref"]) for x in r5["items"] if x["ref"].startswith("plugin:")
           and (x["ref"][7:] not in ITEMS or f"「{ITEMS[x['ref'][7:]]['description']}」" not in x["where"])]
    check(not pr5 and not leaks(texts(r5["items"])) and "出错" not in texts(r5["items"]),
          "外壳跑出来的体检：plugin: 引用都对得上、没有号码和名字、没有「出错」", pr5)
    stars = [PeerStar("astrbot_plugin_astrbot_enhance_mode"), PeerStar("astrbot_plugin_tattle", activated=False),
             PeerStar("astrbot_plugin_fatfish_fixup")]
    c6 = CkCtx(stars=stars)
    c6.tools.append(Tool("enhance_ban_user"))
    c6.tools.append(Tool("complain_to_receivers", active=False))
    _, s6 = mkstar(ctx=c6)
    r6 = await s6.checkup_report()
    st6 = {x["id"]: x["status"] for x in r6["items"]}
    check(st6.get("yield.enhance_mode") == "warn" and "yield.tattle" not in st6 and st6.get("yield.old_fixup") == "info",
          "外壳：增强模式（工具开着）→ 建议；告状机没启用（工具也停着）→ 不报；原来的纠错插件 → 提示（纠错庭自动停用）", st6)
    check(r6.get("peers", {}).get("installed") == ["大肥鱼 · 纠错（原来的纠错插件）", "增强模式 astrbot_enhance_mode"],
          "外壳：peers 只列装了并启用的（告状机没启用不算）", r6.get("peers"))
    check(all(not p.touched for p in stars) and [t.active for t in c6.tools][-2:] == [True, False],
          "只提醒、不碰：别的插件的启用状态、工具的开关一个都没动")
    # 开机时（全新启动：插件比模型、平台先加载）：那几项写「查不了」，不乱报错误
    c7 = CkCtx(qq=None, providers=False)
    _, s7 = mkstar({"block": {"judge_provider_id": "便宜模型"}}, ctx=c7)
    r7 = await s7.checkup_report(phase="load", force=True)
    st7 = {x["id"]: x["status"] for x in r7["items"]}
    check(st7.get("qq.platform") == "skip" and st7.get("tool.model") == "skip" and st7.get("model.judge") == "skip"
          and not [k for k, v in st7.items() if v == "error"], "开机第一次（模型、平台还没加载）：那几项 skip，没有错误", st7)
    # 4.30 会话覆盖：这个会话关了本插件
    c8 = CkCtx()
    c8.agent = object()
    c8.over[GU2] = {"disabled_plugins": [MAIN.PLUGIN_NAME]}
    _, s8 = mkstar(ctx=c8)
    s8._note_seen(ev(A, gid=G1))
    s8._note_seen(ev(B, gid=G2))
    r8 = await s8.checkup_report()
    off = [x for x in r8["items"] if x["id"].startswith("core.sessions.")]
    g2 = s8.masker.gid(G2)
    check(off and off[0]["scope"] == f"group:{g2}" and off[0]["status"] == "info" and "关了本插件" in off[0]["title"] and G2 not in texts(off),
          "4.30 会话覆盖关了本插件 → 提示（只给那个群看、群号打码）", off)
    check(any(x["id"] == "caps.hooks" and "4.30" in x["now"] for x in r8["items"]), "4.30：会话开关那一项写 AstrBot 自己过滤钩子")

    # ── STATS：给了几轮工具、模型调了几次；最近给过工具的会话 ──
    ctx, s = mkstar()
    req = mkreq([MAIN.TOOL_NAME])
    s._dirty = False
    await s.on_llm_req(ev(A, "你好", gid=G1, name=NA), req)
    check(s._today()["tool_given"] == 1 and GU1 in s._tool_umos and req.func_tool.names == [MAIN.TOOL_NAME],
          "回话请求里给了立案工具 → STATS tool_given +1、记下这个会话（工具照旧留着）")
    check(s._dirty is False, "tool_given 只记在内存里、跟着下一次存档写（不为它每轮写一次盘）")
    req2 = mkreq(["web_search_tavily"])
    await s.on_llm_req(ev(B, "你好", gid=G2, name=NB), req2)
    check(s._today()["tool_given"] == 1 and GU2 not in s._tool_umos and GU2 in s._seen_umos, "这一轮请求里没有立案工具：不算给了（会话照样记成见过）")
    _, sb = mkstar({"block": {"enabled": False}})
    req3 = mkreq([MAIN.TOOL_NAME])
    await sb.on_llm_req(ev(A, "你好", gid=G1, name=NA), req3)
    check(sb._today()["tool_given"] == 0 and not req3.func_tool.names, "拉黑庭关着：工具拿掉、不算给了")
    for i_ in range(7):
        s._note_tool_given(ev(A, gid=str(70000 + i_)), FT([MAIN.TOOL_NAME]))
    check(len(s._tool_umos) == cu.SESSIONS_MAX and "aiocqhttp:GroupMessage:70006" in s._tool_umos, "最近给过工具的会话只留最近 5 个")
    _, sc = mkstar({"block": {"private": False}})  # 私聊不能立案：工具那一步马上回（不开庭，不留后台的庭审）
    out_c = await sc.court_file_tool(ev(A, "x", name=NA), "", "他骂人")
    check(sc._today()["tool_called"] == 1 and "不能立案" in str(out_c), "模型调了立案工具（这次没立成也算）→ STATS tool_called +1", out_c)
    ctx.by_umo[GU1] = "另一个"
    s._tool_umos.clear()
    s._note_tool_given(ev(A, gid=G1), FT([MAIN.TOOL_NAME]))
    rr = await s.checkup_report(force=True)
    g1 = s.masker.gid(G1)
    sx = [x for x in rr["items"] if x["id"].startswith("tool.model.")]
    check(sx and sx[0]["scope"] == f"group:{g1}" and sx[0]["status"] == "error" and "另一个" in sx[0]["now"],
          "最近给过工具的群单独用了没勾「工具使用」的模型 → 错误，只给那个群看", sx)
    tg = s._today()["tool_given"]
    check(tg == 9 and any(x["id"] == "today.counts" and f"给了 {tg} 轮" in x["now"] for x in rr["items"]),
          "体检「今天」写着立案工具给了几轮", tg)
    rc = await sc.checkup_report()
    check(any(x["id"] == "today.counts" and "调了 1 次" in x["now"] for x in rc["items"]), "体检「今天」写着模型调了几次")

    # ── /法庭 体检：权限、范围、30 秒 ──
    s._ck_gate.at.clear()
    out = await fa.run(s.court_checkup(ev(ADMIN, gid=G1, name=NADM)))
    check(out and out[0].startswith(f"鱼力max · 法庭 v{PVER} 体检") and f"{g1}的对话模型没勾" in out[0] and not leaks(out[0]),
          "AstrBot 管理员在群里发 → 回体检（含本群的那一项；没有号码、名字）", out[:1])
    out2 = await fa.run(s.court_checkup(ev(B, gid=G2, name=NB, role="owner")))
    check(out2 and g1 not in out2[0] and "体检" in out2[0] and not leaks(out2[0]),
          "QQ 群主（sender.role=owner）在本群能用：只给全局的和本群的项（别的群那一条看不到）", out2[:1])
    out3 = await fa.run(s.court_checkup(ev(C, gid="75033", name=NC, role="admin")))
    check(out3 and "体检" in out3[0], "QQ 群管理员（sender.role=admin）在本群能用")
    e4 = ev("10004", gid="75044", name="群主", role="member")
    out4 = await fa.run(s.court_checkup(e4))
    check(out4 == [cu.DENY_TEXT], "名片叫「群主」的普通群友 → 被拒（只认 QQ 给的群身份）", out4)
    e5 = ev("10005", gid="", name="管理员")
    out5 = await fa.run(s.court_checkup(e5))
    # 11-27 复查（装上就用）：私聊里被拒 → 说清楚怎么才算 AstrBot 管理员（加进「管理员 ID」/ 发 /sid / 去当群主的群里发），带上他自己的号
    check(out5 == [cu.deny_private_text("10005")] and out5[0] != cu.DENY_TEXT and "管理员 ID" in out5[0] and "/sid" in out5[0]
          and "（10005）" in out5[0] and "群主 / 群管理员的群里发 /法庭 体检" in out5[0],
          "私聊里不是 AstrBot 管理员（名片叫「管理员」）→ 被拒，并说清楚怎么才算 AstrBot 管理员", out5)
    e6 = ev(ADMIN, gid=G1, name=NADM)
    out6 = await fa.run(s.court_checkup(e6))
    check(out6 == [] and e6.stopped, "同一个群 30 秒内只回一次（这次不回，stop_event：别让模型接这一句）", out6)
    out7 = await fa.run(s.court_checkup(ev(ADMIN, gid="", name=NADM)))
    check(out7 and f"{g1}的对话模型没勾" in out7[0], "AstrBot 管理员私聊：看全部")
    e8 = ev("10004", gid="75044", name="群主", role="member")
    check(await fa.run(s.court_checkup(e8)) == [] and e8.stopped, "被拒的那一句也 30 秒只回一次（不刷屏）")
    g = [ln for ln in out[0].splitlines() if ln.startswith("【")]
    check(len(g) <= cu.CHAT_MAX, "群里最多列 6 条", len(g))
    src = (d / "main.py").read_text(encoding="utf-8")
    fns = {n.name: n for n in ast.walk(ast.parse(src)) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    decs = [ast.unparse(x) for x in fns["court_checkup"].decorator_list] if "court_checkup" in fns else []
    check(decs == ["court_cmd.command('体检')"] and "fk.authority(event, self.context)" in ast.get_source_segment(src, fns["_ck_who"]),
          "/法庭 体检 不挂 ADMIN 权限装饰器（只挂在 /法庭 指令组下），在函数里用 fk.authority 判", decs)

    # ── /法庭 第一行 ──
    ctx9, s9 = mkstar({"block": {"judge_provider_id": "不存在的模型"}})
    o9 = await fa.run(s9.court_bare(ev(ADMIN, "法庭")))
    first = o9[0].splitlines()[0] if o9 else ""
    check(re.match(r"^体检：有 \d+ 件事要处理(、\d+ 条建议)?（发 /法庭 体检 看）$", first) and "鱼力max · 法庭 v" in o9[0].splitlines()[1],
          "光发 /法庭：第一行「体检：有 N 件事要处理、M 条建议（发 /法庭 体检 看）」", o9[:1])
    o10 = await fa.run(s9.court_status(ev(ADMIN, "法庭 状态")))
    check(o10 and o10[0].splitlines()[0] == first, "/法庭 状态：第一行同样（60 秒的缓存）")
    check(s9.court_status_text().splitlines()[0].startswith("鱼力max · 法庭 v"), "court_status_text() 不给 head：照旧（第一行是标题）")
    check("体检（只读" in s9.court_status_text() and "立案工具给了模型" in s9.court_status_text(), "状态里的指令那一行有「体检」、今天那一行有给了几轮工具")

    # ── 开机日志：只有问题行 + 一行汇总；同一行不写两遍 ──
    c10 = CkCtx(admins=("astrbot",), mods=("text",))
    _, s10 = mkstar({"block": {"notify_to": [], "judge_provider_id": "不存在的模型"}}, ctx=c10)
    n0 = len(fa.LOG.lines)
    await s10.initialize()
    for t_, k_ in list(s10._kinds.items()):  # 开机第二次体检（_boot_later，5 秒以后）下面手动调：先停掉后台那个，免得它插进来写日志
        if k_ == "FatfishCourt._boot_later":
            t_.cancel()
    lines = [x for x in fa.LOG.lines[n0:] if "体检" in x]
    probs_ = [x for x in lines if "体检【" in x]
    summ = [x for x in lines if x.startswith("[法庭] 体检（开机）：")]
    check(probs_ and len(summ) == 1 and all(x.startswith("[法庭] 体检【") for x in probs_)
          and any("【要处理】" in x and "工具使用" in x for x in probs_) and not [x for x in lines if "通知发不出去" in x or "【提示】" in x],
          "开机日志：问题行（「[法庭] 体检【要处理】…」）+ 一行汇总「体检（开机）：…」；提示（通知发不出去）不写", [x[:50] for x in lines])
    check(not [x for x in fa.LOG.lines[n0:] if ("[法庭]" in x or "[纠错]" in x) and "出错" in x], "开机日志里没有带「出错」的行")
    check(not [x for x in fa.LOG.lines[n0:] if "体检" in x and ("【正常】" in x or "【查不了】" in x)], "正常 / 查不了的不进日志")
    check(not leaks("".join(lines)), "开机日志里没有号码、名字")
    n1 = len(fa.LOG.lines)
    await s10._boot_checkup("boot")
    check(not [x for x in fa.LOG.lines[n1:] if "体检" in x], "第二次开机体检：没有新问题 → 一行都不写（不刷屏）", fa.LOG.lines[n1:])
    c10.tools[0].active = False
    n2 = len(fa.LOG.lines)
    await s10._boot_checkup("boot")
    new = [x for x in fa.LOG.lines[n2:] if "体检" in x]
    check(len(new) == 2 and "立案工具被停用了" in new[0] and new[1].startswith("[法庭] 体检（QQ 连上以后）："),
          "第二次有新问题：只写新的那一行 + 汇总", new)
    # 每天再体检一次（court-C8）：开着的时候才装上的、会让模型直接拉黑的插件也提醒得到；只写新的问题行
    s10._ck_boot_done = False
    check(s10._ck_tick(now=time.time() + 2 * MAIN.CK_DAILY_SEC) is None, "开机第二次体检没跑完之前：不起每天的那一次")
    s10._ck_boot_done, s10._ck_daily = True, time.time()
    check(s10._ck_tick() is None, "离上一次不到一天：不查")
    c10.stars.append(PeerStar("astrbot_plugin_polite_silence"))
    n3 = len(fa.LOG.lines)
    t = s10._ck_tick(now=time.time() + MAIN.CK_DAILY_SEC + 1)
    if t is not None:
        await t
    day = [x for x in fa.LOG.lines[n3:] if "体检" in x]
    check(t is not None and len(day) == 2 and "礼貌性沉默" in day[0] and "直接拉黑" in day[0] and day[1].startswith("[法庭] 体检（每天一次）："),
          "过了一天：后台再查一次，只写新冒出来的那一条（新装的直接拉黑类插件）+ 汇总", day)
    check(s10._ck_tick(now=time.time() + MAIN.CK_DAILY_SEC + 2) is None, "查过了：再过一天才查下一次")
    src_loop = ast.get_source_segment(src, fns["_save_loop"]) or ""
    check("self._ck_tick()" in src_loop and "except Exception" in src_loop.split("self._ck_tick()")[1][:80],
          "存档循环每一轮问一次 _ck_tick（包着 try：体检出了问题也不停存档循环）")
    for x in STARS:
        await x.terminate()
    saved = json.loads(s.state_file.read_text(encoding="utf-8")).get("stats") or {}
    check(saved.get("tool_given") == 9 and saved.get("tool_called") == 0, "关插件时 tool_given / tool_called 照样写进 state.json（重启不丢）", saved)


if MAIN is not None:
    asyncio.run(main_tests())

# ═══════════════ ⑫ 文件 ═══════════════
print("\n[⑫ 文件]")
for f in ("core/checkup.py", "core/yields.py"):
    src = (d / f).read_text(encoding="utf-8")
    check(not re.search(r"^\s*import logging|getLogger|^\s*import astrbot|^\s*from astrbot", src, re.M) and not re.findall(r"\d{5,}", src)
          and not re.search(r"self\.config\b|\bSub\(", src) and src.count("_conf_schema") <= (3 if f.endswith("checkup.py") else 0),
          f"{f}：纯逻辑（不碰 AstrBot、不用 logging、不读插件配的值；checkup 只读配置表拿中文名、去哪改）、没有 5 位以上的数")
me = Path(__file__).resolve()
check(not re.findall(r"\d{6,}", me.read_text(encoding="utf-8")), "这个测试文件里没有 6 位以上的数")

# ═══════════════ ⑬ 记忆联动（contract §6） ═══════════════
print("\n[⑬ 记忆联动：配置关着 / 没装 LM / 已连上 / 出错暂停；peers 里有 LivingMemory]")
MEM_OFF = {"enabled": False, "installed": False, "status": "off", "text": "", "n": 0}
MEM_MISS = {"enabled": True, "installed": False, "status": "missing", "text": "", "n": 0}
MEM_OK = {"enabled": True, "installed": True, "status": "ready", "text": "已连上 LivingMemory", "n": 12}
MEM_ERR = {"enabled": True, "installed": True, "status": "error", "text": "LivingMemory 那边没回话"}
MEM_WHERE = "插件卡片上的齿轮 →「还要调别的」选「记忆联动」→「跟 LivingMemory 联动」"
r = keep(run(base(memory=MEM_OFF)))
x = one(r, "memory.link")
check(x and x["status"] == "info" and x["group"] == cu.G_MEM and "关着" in x["title"]
      and "照常判案、拦人" in x["now"] and x["ref"] == "plugin:memory.enabled" and x["where"] == MEM_WHERE,
      "配置关着 → 提示：法庭不往外同步记忆（照常判案、拦人）；去哪改指到「跟 LivingMemory 联动」", x)
r = keep(run(base(memory=MEM_MISS)))
x = one(r, "memory.link")
check(x and x["status"] == "info" and "没装 LivingMemory" in x["title"] and "照常工作" in x["now"]
      and "插件市场" in x["fix"] and "面板「记忆联动」页" in x["fix"] and x["ref"] == "astrbot:plugins",
      "开着、没装 LM → 提示：法庭照常工作，只是不往外同步记忆；怎么写清楚装哪、装好以后怎样", x)
check(st(r, "memory.link") == "info" and cu.report(base(memory=MEM_MISS))["headline"] == "正常"
      and not [y for y in run(base(memory=MEM_MISS)) if y["status"] in ("error", "warn")],
      "全新安装（没装 LM）：这一项是提示，不让体检变黄、不亮状态条")
r = keep(run(base(memory=MEM_OK)))
x = one(r, "memory.link")
check(x and x["status"] == "ok" and "已连上 LivingMemory" in x["now"] and "已同步 12 条" in x["now"] and not x["ref"],
      "开着、已连上 → 正常：已连上 LivingMemory（已同步几条）", x)
r = keep(run(base(memory=MEM_ERR)))
x = one(r, "memory.link")
check(x and x["status"] == "warn" and "LivingMemory 那边没回话" in x["now"] and "面板「记忆联动」页" in x["fix"]
      and "自动再试" in x["fix"] and x["ref"] == "plugin:memory.enabled" and x["where"] == MEM_WHERE,
      "LM 在但出错 / 暂停中 → 建议（写原因；去面板那一页看、到点自动再试、也能关掉；去哪改指到「跟 LivingMemory 联动」）", x)
check(st(keep(run(base(memory={"enabled": True, "installed": True, "status": "error", "text": "QQ" + BIG}))), "memory.link") == "warn"
      and not LONG.search(texts([one(run(base(memory={"enabled": True, "installed": True, "status": "error",
                                                  "text": "QQ" + BIG})), "memory.link")])),
      "出错原因里带长数字（号）：写出来也是打掉码的")
check(st(keep(run(base(memory=None))), "memory.link") == "skip" and st(keep(run({})), "memory.link") == "skip",
      "拿不到记忆联动的事实（main.py 没给这一块）→ 这一项查不了，不乱报")
pe = cu.report(base(memory=MEM_OK))["peers"]
check(pe and cu.LM_PEER in pe["known"] and cu.LM_PEER in pe["installed"] and len(pe["known"]) == len(yl.YIELDS) + 1,
      "peers 的认得名单里有 LivingMemory；装了并开着 → 也算「现在装了」", pe)
pe2 = cu.report(base(memory=MEM_MISS))["peers"]
check(pe2 and cu.LM_PEER in pe2["known"] and cu.LM_PEER not in pe2["installed"], "没装 LM：认得出它、但不算装了", pe2)
check(cu.peers_of(base())["known"] == [r["name"] for r in yl.YIELDS] + [cu.LM_PEER],
      "认得的名单里一直有 LivingMemory（跟有没有收到记忆联动那块无关）")
check(cu.SECTION.get("memory") == "记忆联动" and "记忆联动" in cu.GROUP_NAME.values(),
      "「还要调别的」选「记忆联动」：SECTION / 分组名跟配置表一致（「去改」那句才对）")

ok = sum(1 for c_, _ in RES if c_)
bad = [m_ for c_, m_ in RES if not c_]
print("\n" + "=" * 60)
print(f"  结果：{ok} 项过了" + (f"，{len(bad)} 项没过" if bad else "，全过"))
for m_ in bad:
    print("    -", m_)
print("=" * 60)
sys.exit(1 if bad else 0)
