#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""配置契约（court-11 配置分层 / court-13 契约检查）的单测（不用装 AstrBot，几秒钟）：python tests/test_contract.py [插件目录 默认上一层]
查：① 键只增不减：冻结的 v0.3.2 键表（76 项）+ v0.4.0 加的（court.debug_raw、价格三项、重写 / 法官的每日上限、
   批 5 的冷却过几天 / 每人每小时 / 到上限以后 / 群主群管理员 / 不立案的群 / 门口全拦 / 自称的称呼、批 6 的卡片 / 群里提示、
   批 7 的试审 / 试判每天最多调几次法官）一个不少、组和类型都没变，
   最外层还是那 5 组，v0.5.0 只多了一个「还要调别的」下拉框 show_section（统一做法十.3），v0.6.0 又多一组 memory（记忆联动，
   收在「还要调别的」里）；
② 每一项都归了「常用 / 高级 / 不在配置页显示」（以后新加的键：放进已有的组、挂上那一组的 show_advanced、让代码读到，再补进下面的分类表）；
③ 新手默认能看到的正好是那 5 项（≤ 8，跟 _fishkit/contract_check.py 同一套算法；v0.5.0 起「开启 鱼力max · 法庭」收进「还要调别的」）、
   ‼️ 两处（≤ 3）、obvious_hint 都配了 hint、每个 condition 的键在同一层（或「同组键.子键」往下）找得到；
   纠错庭、拉黑庭打开组里的「显示高级项」、「还要调别的」选哪块，对应的高级项都看得到；价格三项和老的「显示全部分组」invisible；
④ 写法：10 种 type、default 类型对得上、options / labels / subtitles、不叫 hint、hint ≤ 120 字、描述和 hint 里不写版本号；
⑤ 代码读的键 ↔ schema：schema 里除 show_advanced 以外的每个键 main.py 都读到（_c / _on / _bf / _bon / _blist / _list / .get(键)），
   反过来代码读的键 schema 里都有；show_advanced、show_section 只管显示、代码不读；
⑥ 默认值：schema == 代码兜底（main.py 里 _c / _bf / .get 的第二个参数、truthy / mode 的默认；FLOW_DEFAULTS、block_store / block_log /
   court / lessons / verify 的 DEFAULTS），空配置和填满默认值的配置跑出来一样；
⑦ 安全范围（main.CLAMP）：每个数值项都有、默认值在里面、e2e 用的小值在里面；core / main 里 max(N, …) 的下限、min(N, …) 的上限
   都收进了范围，下限 > 0 的写进了 hint（比如 retrial_min_total、second_min 的「最少 2」）；
⑧ 夹值：负数 / 0 / 离谱大 / inf / nan / 不是数 → 夹到边上或用默认，日志同一个填法只说一次（不带「出错」）、cfg_clamped() 列给体检；
   范围里的原样用（e2e 的小值、test_court_031 的 4 / 3）。
号码都是编的 5 位数，名字都是编的。"""

import ast
import asyncio
import json
import re
import shutil
import sys
import tempfile
from pathlib import Path

d = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent)
sys.path.insert(0, str(d))
sys.path.insert(0, str(d / "tests"))
import fake_astr as fa  # noqa: E402

fa.install()
from core import block_flow as bf  # noqa: E402
from core import block_log as bl  # noqa: E402
from core import block_store as bs  # noqa: E402
from core import court as ct  # noqa: E402
from core import lessons as ls  # noqa: E402
from core import verify as vf  # noqa: E402

RES = []


def check(c, m, why=""):
    RES.append((bool(c), m))
    print(("  [过]   " if c else "  [没过] ") + m + ("" if c or not why else f"\n           {str(why)[:700]}"))


SCHEMA = json.loads((d / "_conf_schema.json").read_text(encoding="utf-8"))
MAIN_SRC = (d / "main.py").read_text(encoding="utf-8")
try:
    MAIN = fa.load_main(d)
    err = ""
except Exception as e:  # noqa: BLE001
    MAIN, err = None, repr(e)
check(MAIN is not None, "main.py 在假的 astrbot 包上能导入", err)
CLAMP = getattr(MAIN, "CLAMP", {}) if MAIN is not None else {}

# ═══════════════ 冻结的键表 / 分类表 ═══════════════
# v0.3.2（这一轮改之前的那版）的 76 项：一项都不能少、不能换组、不能换类型（改名 / 挪组 = 老用户这一项的值丢掉，统一做法二.1 第 3 条）
FROZEN_032 = {
    "court.enabled": "bool",
    "fixup.enabled": "bool", "fixup.group": "bool", "fixup.court_enable": "bool", "fixup.check": "bool",
    "fixup.judge_provider_id": "string", "fixup.judge_timeout_sec": "float", "fixup.wait_sec": "float",
    "fixup.status_min": "float", "fixup.judge_daily_max": "int", "fixup.judge_hourly_per_user": "int",
    "fixup.web_check": "bool", "fixup.web_timeout_sec": "float", "fixup.web_daily_max": "int",
    "fixup.web_results": "int", "fixup.window_min": "float", "fixup.near_sec": "float",
    "fixup.lessons": "bool", "fixup.lesson_turn": "int", "fixup.lesson_chars": "int",
    "fixup.lesson_max": "int", "fixup.lesson_days": "float", "fixup.half_days": "float",
    "fixup.lesson_daily_per_user": "int", "fixup.private_stay": "bool", "fixup.verify_enable": "bool",
    "fixup.rewrite": "bool", "fixup.stop_after": "int", "fixup.stop_min": "float",
    "fixup.verify_window_min": "float", "fixup.verify_gap_sec": "float", "fixup.skip_ai": "bool",
    "fixup.private": "bool", "fixup.groups": "list", "fixup.skip_groups": "list",
    "block.enabled": "bool", "block.model_file": "bool", "block.admin_file": "bool", "block.group": "bool",
    "block.private": "bool", "block.retrial": "bool", "block.second": "bool",
    "block.judge_provider_id": "string", "block.judge_timeout_sec": "float", "block.fail_release": "bool",
    "block.hold_sec": "int", "block.cool_hours": "float", "block.cool_min": "int",
    "block.retrial_quiet_sec": "int", "block.retrial_max": "int", "block.retrial_min_total": "int",
    "block.second_min": "int", "block.delete_min_total": "int", "block.delete_min_days": "int",
    "block.window_days": "int", "block.case_msgs": "int", "block.court_daily": "int",
    "block.delete_daily": "int", "block.friend_mode": "string", "block.wipe_mode": "string",
    "block.whitelist": "list", "block.bot_names": "list", "block.notify": "bool", "block.notify_to": "list",
    "block.tell_model": "bool", "block.tell_user": "bool", "block.bridge": "bool",
    "block.bridge_night": "string", "block.delete_notice_wait": "float", "block.notice_name": "string",
    "guard.enabled": "bool", "guard.admin_names": "list",
    "appeal.enabled": "bool", "appeal.request": "bool", "appeal.days": "int", "appeal.tip": "bool",
}
ADDED_040 = {
    "court.debug_raw": "bool",  # v0.4.0 批 1 加的
    # v0.4.0 批 3（花费账本）：价格（只在面板上折算钱）、重写 / 法官的每日上限
    "court.price_miss": "float", "court.price_hit": "float", "court.price_out": "float",
    "fixup.rewrite_daily_max": "int", "block.judge_daily_max": "int",
    # v0.4.0 批 5（拉黑庭稳健性）：冷却过算几天、每人每小时、到上限以后、群主 / 群管理员、不立案的群、门口全拦、自称的称呼
    "block.cooled_days": "int", "block.file_per_hour": "int", "block.cap_action": "string", "block.group_role": "string",
    "block.skip_groups": "list", "block.hide_all": "bool", "guard.claim_titles": "list",
    # v0.4.0 批 6（申诉 / 通知闭环）：判删除 / 转申诉附原消息卡片、私聊通知发不到的人在群里提示一次
    "block.notify_card": "bool", "block.group_hint": "bool",
    # v0.4.0 批 7（看卷宗 / 试审 / 试判）：试审、试判每天最多调几次法官
    "block.dryrun_daily": "int", "block.selftest_daily": "int",
}
GROUPS = ("court", "fixup", "block", "guard", "appeal", "memory")
# v0.5.0：最外层多了「还要调别的」下拉框（十.3）；十一.7（12-02）：拉黑庭排到最前（「第一次用」挂在默认露出的第一项「开启拉黑庭」上，
#   要填的「通知谁」「法官用哪个模型」就在它下面），「还要调别的」紧跟两个默认露出的组，总开关组挪到下拉框后面（选了就出现在下拉框正下方）
#   —— 只调顺序：键没改名、没挪组；v0.6.0（十二.5）：「还要调别的」末尾多一块「记忆联动」（memory）
TOP = ("block", "fixup", "show_section", "court", "guard", "appeal", "memory")
# 新手默认能看到的（统一做法二.4 法庭那一行；十.3 起「开启 鱼力max · 法庭」收进「还要调别的」→「总开关和排障」）
COMMON = (
    "block.enabled",
    "block.judge_provider_id",
    "block.notify_to",
    "fixup.enabled",
    "fixup.judge_provider_id",
)
# 「显示高级项」开关：fixup / block 的各管自己组里的细项（总开关组、冒充核对、申诉整组收在最外层「还要调别的」里）
TOGGLES = ("fixup.show_advanced", "block.show_advanced")
SECTIONS = {"court": "总开关和排障", "guard": "冒充核对", "appeal": "申诉", "memory": "记忆联动"}  # 「还要调别的」的选项 → labels
# 不在配置页显示的（invisible，键留着、值照样生效）：价格三项、老的「显示全部分组和高级项」
HIDDEN = ("court.price_miss", "court.price_hit", "court.price_out", "court.show_advanced")
# 收进「显示高级项」/「还要调别的」的（以后新加的键补在这里）
ADVANCED = (
    "court.enabled", "court.debug_raw",
    # 纠错庭
    "fixup.group", "fixup.court_enable", "fixup.check", "fixup.judge_timeout_sec", "fixup.wait_sec",
    "fixup.status_min", "fixup.judge_daily_max", "fixup.judge_hourly_per_user", "fixup.web_check",
    "fixup.web_timeout_sec", "fixup.web_daily_max", "fixup.web_results", "fixup.window_min", "fixup.near_sec",
    "fixup.lessons", "fixup.lesson_turn", "fixup.lesson_chars", "fixup.lesson_max", "fixup.lesson_days",
    "fixup.half_days", "fixup.lesson_daily_per_user", "fixup.private_stay", "fixup.verify_enable",
    "fixup.rewrite", "fixup.rewrite_daily_max", "fixup.stop_after", "fixup.stop_min", "fixup.verify_window_min",
    "fixup.verify_gap_sec", "fixup.skip_ai", "fixup.private", "fixup.groups", "fixup.skip_groups",
    # 拉黑庭（friend_mode / wipe_mode 不可逆，也在这里：默认 shadow 不动）
    "block.model_file", "block.admin_file", "block.group", "block.private", "block.retrial", "block.second",
    "block.judge_timeout_sec", "block.fail_release", "block.hold_sec", "block.cool_hours", "block.cool_min",
    "block.retrial_quiet_sec", "block.retrial_max", "block.retrial_min_total", "block.second_min",
    "block.delete_min_total", "block.delete_min_days", "block.window_days", "block.case_msgs",
    "block.court_daily", "block.judge_daily_max", "block.delete_daily", "block.friend_mode", "block.wipe_mode", "block.whitelist",
    "block.bot_names", "block.notify", "block.tell_model", "block.tell_user", "block.bridge",
    "block.bridge_night", "block.delete_notice_wait", "block.notice_name",
    # v0.4.0 批 5
    "block.skip_groups", "block.cooled_days", "block.cap_action", "block.file_per_hour", "block.group_role", "block.hide_all",
    # v0.4.0 批 6
    "block.notify_card", "block.group_hint",
    # v0.4.0 批 7
    "block.dryrun_daily", "block.selftest_daily",
    # 整组都是高级项
    "guard.enabled", "guard.admin_names", "guard.claim_titles",
    "appeal.enabled", "appeal.request", "appeal.days", "appeal.tip",
    # v0.6.0（十二.5）：记忆联动（整组在「还要调别的」里）
    "memory.enabled", "memory.lessons", "memory.plugin_name",
)


def toggle_of(path):
    """这个高级项由哪个开关打开：fixup / block →「组.show_advanced」；总开关组、冒充核对、申诉 →「show_section=组」"""
    g = path.split(".")[0]
    return f"{g}.show_advanced" if g in ("fixup", "block") else f"show_section={g}"


def flat(sch):
    """{「组.键」: 项}（不含分组本身）"""
    return {f"{g}.{k}": v for g, sec in sch.items() if isinstance(sec, dict) for k, v in (sec.get("items") or {}).items()}


ITEMS = flat(SCHEMA)

# ═══════════════ 1 键只增不减 ═══════════════
print("[1 键只增不减：冻结的 v0.3.2 键表 + v0.4.0 加的]")
check(len(FROZEN_032) == 76, "冻结的 v0.3.2 键表是 76 项", len(FROZEN_032))
lost = [p for p in {**FROZEN_032, **ADDED_040} if p not in ITEMS]
check(not lost, "v0.3.2 的 76 项 + v0.4.0 加的（debug_raw、价格、重写 / 法官的每日上限）一个不少、都还在原来的组里（改名 / 挪组 = 老用户这一项的值丢掉）",
      lost)
retyped = [(p, t, ITEMS[p].get("type")) for p, t in {**FROZEN_032, **ADDED_040}.items() if p in ITEMS and ITEMS[p].get("type") != t]
check(not retyped, "这些项的类型也没变（要换类型就新加一个键、老键留着）", retyped)
check(tuple(SCHEMA) == TOP, "最外层还是那 5 组（court / fixup / block / guard / appeal），只多了「还要调别的」下拉框 show_section", list(SCHEMA))
check(
    all(isinstance(SCHEMA[g], dict) and SCHEMA[g].get("type") == "object" and isinstance(SCHEMA[g].get("items"), dict) for g in GROUPS),
    "最外层每一项都是带 items 的组",
)
nested = [p for p, v in ITEMS.items() if v.get("type") == "object"]
check(not nested, "组里没有再套组（这个文件按两层查）", nested)

# ═══════════════ 2 分类 ═══════════════
print("\n[2 每一项都归了「常用 / 高级」]")
cls = list(COMMON) + list(TOGGLES) + list(ADVANCED) + list(HIDDEN)
dup = sorted({p for p in cls if cls.count(p) > 1})
check(not dup, "分类表里没有重复的", dup)
unclassified = sorted(set(ITEMS) - set(cls))
check(not unclassified, "schema 里每一项都归了类（新加的键补进 test_contract.py 的 COMMON / ADVANCED）", unclassified)
ghost = sorted(set(cls) - set(ITEMS))
check(not ghost, "分类表里的每一项 schema 里都有", ghost)
check(len(COMMON) == 5 and len(TOGGLES) == 2 and len(HIDDEN) == 4 and len(ITEMS) == len(cls),
      "常用 5 项 + 2 个「显示高级项」+ 4 项不在配置页显示 + 其余都是高级项", (len(COMMON), len(TOGGLES), len(ADVANCED), len(ITEMS)))
check(all(ITEMS[p].get("invisible") is True for p in HIDDEN) and not [p for p, v in ITEMS.items() if v.get("invisible") and p not in HIDDEN],
      "价格三项、老的「显示全部分组和高级项」invisible（十.3：键留着、改过的照样生效），别的项都还看得见")

# ═══════════════ 3 新手默认能看到的 ═══════════════
print("\n[3 新手默认能看到的（跟 _fishkit/contract_check.py 同一套算法）]")
TYPES = {"int", "float", "bool", "string", "text", "list", "file", "object", "template_list", "dict"}
PYT = {"int": (int,), "float": (int, float), "bool": (bool,), "string": (str,), "text": (str,), "list": (list,),
       "file": (list,), "object": (dict,), "template_list": (list,), "dict": (dict,)}
# 没写 default 时 AstrBot 按类型补的值（两版 astrbot/core/config/default.py 的 DEFAULT_VALUE_MAP）
TYPE_DEFAULT = {"int": 0, "float": 0.0, "bool": False, "string": "", "text": "", "list": [], "file": [],
                "object": {}, "template_list": [], "dict": {}}
MISSING = object()


def default_of(items, key):
    """condition 里的键在同一层（可以顺着「同组键.子键」往下）的默认值；没写 default 按类型补（跟 AstrBot 一样）"""
    cur, parts = items, str(key).split(".")
    for i, part in enumerate(parts):
        node = cur.get(part) if isinstance(cur, dict) else None
        if not isinstance(node, dict):
            return MISSING
        if i == len(parts) - 1:
            return node["default"] if "default" in node else TYPE_DEFAULT.get(node.get("type"), MISSING)
        if node.get("type") != "object":
            return MISSING
        cur = node.get("items") or {}
    return MISSING


def same(a, b):
    """照 WebUI 的 !== 比：true 不等于 1，也不等于 "true"；1 等于 1.0"""
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool) and a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a == b
    if isinstance(a, (list, dict)) or isinstance(b, (list, dict)):
        return False
    return type(a) is type(b) and a == b


def contract_walk(schema):
    """照 contract_check.py 的 walk → (新手默认能看到的, 默认能看到的 ‼️, condition 找不到的)"""
    shown, obvious, bad = [], [], []

    def walk(items, path, visible):
        for k, v in items.items():
            p = path + k
            vis = visible and not v.get("invisible")
            cond = v.get("condition")
            if cond is not None:
                if not isinstance(cond, dict) or not cond:
                    bad.append((p, cond))
                    vis = False
                else:
                    for ck, cv in cond.items():
                        dv = default_of(items, ck)
                        if dv is MISSING:
                            bad.append((p, ck))
                            vis = False
                        elif not same(dv, cv):
                            vis = False
            if vis and v.get("obvious_hint") and v.get("hint"):
                obvious.append(p)
            if v.get("type") == "object":
                walk(v.get("items") or {}, p + ".", vis)
            elif vis and k not in ("show_advanced", "show_section"):
                shown.append(p)

    walk(schema, "", True)
    return shown, obvious, bad


def defaults_of(items):
    """schema → 默认配置（跟 AstrBot 的 _config_schema_to_default_config 一样：没写 default 的按类型补）"""
    out = {}
    for k, v in items.items():
        if v.get("type") == "object":
            out[k] = defaults_of(v.get("items") or {})
        else:
            out[k] = v["default"] if "default" in v else TYPE_DEFAULT.get(v.get("type"))
    return out


def selector(obj, key):
    """WebUI 的 getValueBySelector（两版 AstrBotConfig.vue）：按点号往下找，找不到 = undefined"""
    cur = obj
    for part in str(key).split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return MISSING
    return cur


def visible_with(values, toggles=False):
    """照 WebUI 的 shouldShowItem：condition 拿这一层的实际值比（!==）→ 看得到的项（toggles=False 时不算 show_advanced）"""
    shown = set()

    def walk(items, vals, path, vis0):
        for k, v in items.items():
            p = path + k
            vis = vis0 and not v.get("invisible")
            for ck, cv in (v.get("condition") or {}).items():
                if not same(selector(vals, ck), cv):
                    vis = False
            if v.get("type") == "object":
                walk(v.get("items") or {}, (vals or {}).get(k) or {}, p + ".", vis)
            elif vis and (toggles or k not in ("show_advanced", "show_section")):
                shown.add(p)

    walk(SCHEMA, values, "", True)
    return shown


def with_on(*paths):
    """默认值上打开几个开关：「组.show_advanced」= True；「show_section=组」= 下拉框选那一组"""
    vals = json.loads(json.dumps(defaults_of(SCHEMA)))
    for p in paths:
        if p.startswith("show_section="):
            vals["show_section"] = p.split("=", 1)[1]
            continue
        g, k = p.split(".", 1)
        vals[g][k] = True
    return vals


SHOWN, OBVIOUS, BADCOND = contract_walk(SCHEMA)
check(SHOWN == list(COMMON), "新手默认能看到的正好是那 5 项（按 schema 里的顺序）", SHOWN)
check(len(SHOWN) <= 8, "默认能看到的 ≤ 8 项（不算 show_advanced）", len(SHOWN))
check(not BADCOND, "每个 condition 的键都在同一层（或「同组键.子键」往下）找得到（找不到 = 永远不显示）", BADCOND)
check(OBVIOUS == ["block.enabled", "block.notify_to"] and len(OBVIOUS) <= 3,
      "‼️ 只两处：默认露出的第一项「开启拉黑庭」上的「第一次用」+「通知谁」（默认能看到的里合计 ≤ 3；十一.7：第一次用挂在默认露出的第一项上）",
      OBVIOUS)
oh_nohint = [p for p, v in [*((g, SCHEMA[g]) for g in SCHEMA), *ITEMS.items()] if v.get("obvious_hint") and not v.get("hint")]
check(not oh_nohint, "obvious_hint 都配了 hint（没有 hint 就什么都不显示）", oh_nohint)
ch = ITEMS["block.enabled"].get("hint") or ""
check(ch.startswith("拉黑庭的开关") and "第一次用" in ch and "通知谁" in ch and "法官" in ch and "管理员 ID" in ch and "/法庭 体检" in ch
      and not SCHEMA["court"].get("obvious_hint") and not SCHEMA["fixup"].get("obvious_hint") and "第一次用" not in SCHEMA["fixup"].get("hint", ""),
      "默认露出的第一项「开启拉黑庭」的提示：先说这一项管什么，再写第一次用 → 填「通知谁」、选法官模型、管理员 ID 加上自己、发 /法庭 体检"
      "（纠错庭那一组不再挂「第一次用」：那几项都在拉黑庭里）", ch)
check(ITEMS["block.notify_to"].get("hint", "").startswith("最该填的一项：你的 QQ 号"), "「通知谁」：最该填的一项（你的 QQ 号）",
      ITEMS["block.notify_to"].get("hint"))
check(visible_with(defaults_of(SCHEMA)) == set(COMMON), "照 WebUI 按实际值算（全是默认值）：也是那 5 项")
vis_t = visible_with(defaults_of(SCHEMA), toggles=True)
check(set(TOGGLES) <= vis_t and "show_section" in vis_t, "2 个「显示高级项」开关、「还要调别的」下拉框默认就看得到（不然没法打开）",
      sorted(set(TOGGLES) - vis_t))
for tg in list(TOGGLES) + [f"show_section={g}" for g in SECTIONS]:
    want = set(COMMON) | {p for p in ADVANCED if toggle_of(p) == tg}
    got = visible_with(with_on(tg))
    check(got == want, f"只打开「{tg}」：多出来的正好是它管的那些项", (sorted(got - want), sorted(want - got)))
seen = set()
for g in SECTIONS:
    seen |= visible_with(with_on(*TOGGLES, f"show_section={g}"))
check(seen == set(COMMON) | set(ADVANCED), "两个「显示高级项」都打开、「还要调别的」挨个选一遍：每个高级项都看得到（只有 invisible 的几项永远藏着）",
      sorted((set(COMMON) | set(ADVANCED)) - seen))
hidden_adv = [p for p in ADVANCED if p in visible_with(defaults_of(SCHEMA))]
check(not hidden_adv, "高级项默认都收起来了", hidden_adv)
for g in SECTIONS:
    sec = SCHEMA[g]
    check(sec.get("condition") == {"show_section": g} and "collapsed" not in sec,
          f"「{g}」整组是高级项：组上写 condition show_section=「{g}」、不再 collapsed（选了就该直接摊开，十.3）",
          (sec.get("condition"), sec.get("collapsed")))
coll = [p for p, v in [*((g, SCHEMA[g]) for g in SCHEMA), *ITEMS.items()] if v.get("collapsed")]
check(not coll, "不再用 collapsed（4.29.4 上本来就不折；现在靠「还要调别的」一次只摊开一块）", coll)
ss = SCHEMA["show_section"]
check(ss.get("type") == "string" and ss.get("default") == "none" and ss.get("options") == ["none", *SECTIONS]
      and ss.get("labels") == ["不调", *SECTIONS.values()] and ss.get("description") == "还要调别的"
      and ss.get("hint") == "选哪块就只显示哪块；不调 = 收起来，改过的照样生效。" and "condition" not in ss,
      "「还要调别的」（show_section，十.3）：string、默认 none、options 第一个是 none、labels「不调 / 总开关和排障 / 冒充核对 / 申诉」", ss)
check(list(SCHEMA).index("show_section") == max(list(SCHEMA).index("block"), list(SCHEMA).index("fixup")) + 1
      and min(list(SCHEMA).index(g) for g in SECTIONS) > list(SCHEMA).index("show_section"),
      "「还要调别的」排在默认露出的两组（拉黑庭、纠错庭）后面，收起来的三组排在它后面（选了就出现在下拉框正下方）")
check(not ITEMS["court.enabled"].get("condition") and not ITEMS["court.debug_raw"].get("condition")
      and "关掉插件卡片右上的开关" in ITEMS["court.enabled"].get("hint", ""),
      "总开关组整组收进「还要调别的」：里面的项不再挂老的 show_advanced（不然选了也看不到）；「开启」的提示写了也能关掉插件卡片右上的开关")
for tg in TOGGLES:
    v = ITEMS[tg]
    check(v.get("type") == "bool" and v.get("default") is False and "关着只是收起来" in (v.get("hint") or "")
          and "condition" not in v,
          f"{tg}：bool、默认关、提示「关着只是收起来」、自己不挂 condition", v)
check(ITEMS["court.show_advanced"].get("invisible") is True
      and ITEMS["fixup.show_advanced"].get("description") == ITEMS["block.show_advanced"].get("description") == "显示高级项",
      "开关的说明统一叫「显示高级项」（十.3）；老的 court「显示全部分组和高级项」invisible（键留着）")
for g in ("fixup", "block"):
    ks = list(SCHEMA[g]["items"])
    i = ks.index("show_advanced")
    check(all(f"{g}.{k}" in COMMON for k in ks[:i]) and all(f"{g}.{k}" in ADVANCED for k in ks[i + 1:]),
          f"{g}：常用项在开关上面、高级项在开关下面（打开以后新露出来的都在开关下面）", ks[: i + 2])
fm, wm = ITEMS["block.friend_mode"], ITEMS["block.wipe_mode"]
check(fm.get("default") == wm.get("default") == "shadow" and fm.get("options") == wm.get("options") == ["off", "shadow", "auto"]
      and len(fm.get("subtitles") or []) == 3 and len(wm.get("subtitles") or []) == 3
      and "不可逆" in fm.get("hint", "") and "不可逆" in wm.get("hint", "") and "真删" in fm.get("hint", "") and "真清" in wm.get("hint", ""),
      "删好友 / 清数据：默认只提醒（shadow）、选项下面有一句话说明、提示写清「真删 / 真清不可逆」", (fm, wm))

# ═══════════════ 4 写法 ═══════════════
print("\n[4 写法：type / default / options / 提示长度 / 不写版本号]")
nodes = [(g, SCHEMA[g]) for g in SCHEMA] + list(ITEMS.items())
check(all(v.get("type") in TYPES for _, v in nodes), "每一项的 type 都是 AstrBot 认的 10 种之一（写错插件加载失败）",
      [p for p, v in nodes if v.get("type") not in TYPES])
badd = [p for p, v in ITEMS.items() if "default" in v and (
    not isinstance(v["default"], PYT[v["type"]]) or (v["type"] in ("int", "float") and isinstance(v["default"], bool)))]
check(not badd, "default 的类型跟 type 对得上", badd)
nodef = [p for p, v in ITEMS.items() if "default" not in v]
check(not nodef, "每一项都写了 default（不靠 AstrBot 按类型补）", nodef)
bado = []
for p, v in ITEMS.items():
    o = v.get("options")
    if o is None:
        continue
    if not isinstance(o, list) or not o or v.get("default") not in o:
        bado.append(p)
    for fld in ("labels", "subtitles"):
        if fld in v and (not isinstance(v[fld], list) or len(v[fld]) != len(o)):
            bado.append(f"{p}.{fld}")
check(not bado, "options 非空、default 在里面，labels / subtitles 跟 options 一样多", bado)
bads = [p for p, v in ITEMS.items() if "slider" in v and not (
    v["type"] in ("int", "float") and isinstance(v["slider"], dict)
    and all(isinstance(v["slider"].get(x), (int, float)) for x in ("min", "max"))
    and v["slider"]["min"] <= v["default"] <= v["slider"]["max"])]
check(not bads, "slider 只用在数上、写了 min / max、默认值在里面", bads)
check("hint" not in ITEMS and "hint" not in SCHEMA and not any(k == "hint" for g in GROUPS for k in SCHEMA[g]["items"]),
      "没有叫 hint 的配置项（WebUI 会把它当提示藏掉）")
long_h = [(p, len(v.get("hint") or "")) for p, v in nodes if len(v.get("hint") or "") > 120]
check(not long_h, "提示都在 120 字以内（细节写 README）", long_h)
nodesc = [p for p, v in ITEMS.items() if not v.get("description")]
check(not nodesc, "每一项都有中文说明", nodesc)
VER = re.compile(r"(?<![A-Za-z0-9])[vV]\d+\.\d+")
verh = [p for p, v in nodes if VER.search(str(v.get("hint") or "")) or VER.search(str(v.get("description") or ""))]
check(not verh, "说明和提示里不写版本号（版本历史写 CHANGELOG / README）", verh)
sel = [p for p, v in ITEMS.items() if p.endswith("judge_provider_id")]
check(all(ITEMS[p].get("_special") == "select_provider" and "留空 = 用这个会话的对话模型（往往最贵）" in ITEMS[p].get("hint", "") for p in sel)
      and len(sel) == 2,
      "选模型的两项：下拉框（select_provider）、提示「留空 = 用这个会话的对话模型（往往最贵）」", sel)
check("选个便宜的" in ITEMS["fixup.judge_provider_id"].get("description", "")
      and "DeepSeek V4 Pro" in ITEMS["block.judge_provider_id"].get("hint", ""),
      "核对的模型：说明里写「选个便宜的」；法官：照旧推荐 DeepSeek V4 Pro 开思考（判得准比便宜要紧）")

# ═══════════════ 5 代码读的键 ↔ schema ═══════════════
print("\n[5 代码读的键 ↔ schema（main.py：_c / _on / _bf / _bon / _blist / _list / .get(键)）]")
TREE = ast.parse(MAIN_SRC)
NOVAL = object()
METHOD_GROUP = {"_c": "fixup", "_on": "fixup", "_list": "fixup", "_bf": "block", "_bon": "block", "_blist": "block"}
SIG_DEFAULT = {"_on": True, "_bon": True, "_list": [], "_blist": []}
RECV = {"fc": "fixup", "bc": "block", "gc": "guard", "ac": "appeal", "mc": "memory"}
check(all(s in MAIN_SRC for s in ("def _on(self, key, default=True)", "def _bon(self, key, default=True)",
                                   "def _c(self, key, default)", "def _bf(self, key, default)", "def _blist(self, key, sub=None)",
                                   "def _list(self, key)", 'self.fc = Sub(self.config, "fixup")', 'self.bc = Sub(self.config, "block")',
                                   'self.gc = Sub(self.config, "guard")', 'self.ac = Sub(self.config, "appeal")',
                                   'self.mc = Sub(self.config, "memory")')),
      "读配置的几个小函数还是这几种写法（这个测试按它们找）")


def lit(n):
    try:
        return ast.literal_eval(n)
    except Exception:  # noqa: BLE001
        return NOVAL


def recv_group(n):
    """.get 前面那个是哪一组：self.fc / self.bc / self.gc / self.ac / Sub(self.config, "组")"""
    if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == "self" and n.attr in RECV:
        return RECV[n.attr]
    if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "Sub" and len(n.args) >= 2:
        g = lit(n.args[1])
        return g if isinstance(g, str) else None
    return None


def read_of(n):
    """这个调用是不是在读插件配置 → (「组.键」, 写在调用里的默认值 / NOVAL) / None"""
    if not isinstance(n, ast.Call) or not isinstance(n.func, ast.Attribute) or not n.args:
        return None
    f, a = n.func, n.args
    k0 = lit(a[0])
    if f.attr in METHOD_GROUP and isinstance(k0, str):
        grp = METHOD_GROUP[f.attr]
        if f.attr == "_blist":
            sub = a[1] if len(a) > 1 else next((kw.value for kw in n.keywords if kw.arg == "sub"), None)
            if sub is not None:
                grp = recv_group(sub) or f"?{ast.unparse(sub)}"
            return f"{grp}.{k0}", SIG_DEFAULT["_blist"]
        if f.attr in ("_c", "_bf"):
            return f"{grp}.{k0}", (lit(a[1]) if len(a) > 1 else NOVAL)
        return f"{grp}.{k0}", (lit(a[1]) if len(a) > 1 else SIG_DEFAULT[f.attr])
    if f.attr == "_num" and len(a) >= 4 and isinstance(k0, str) and isinstance(lit(a[1]), str):
        return f"{k0}.{lit(a[1])}", lit(a[3])
    if f.attr == "get" and isinstance(k0, str):
        grp = recv_group(f.value)
        if grp:
            return f"{grp}.{k0}", (lit(a[1]) if len(a) > 1 else NOVAL)
    return None


WRAP = {}  # truthy(读, 默认) / mode(读, 默认) / num(读, 默认) / cfg_num(读, 默认)：默认值写在外面那层
for n in ast.walk(TREE):
    if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in ("truthy", "mode", "num", "cfg_num") \
            and len(n.args) >= 2 and read_of(n.args[0]):
        WRAP[id(n.args[0])] = lit(n.args[1])
READS = []  # (「组.键」, 默认值 / NOVAL, 行号)
for n in ast.walk(TREE):
    r = read_of(n)
    if r:
        dv = r[1] if r[1] is not NOVAL else WRAP.get(id(n), NOVAL)
        READS.append((r[0], dv, n.lineno))
RPATHS = {p for p, _, _ in READS}
check(len(READS) >= 50, f"main.py 里找到 {len(READS)} 处读配置（找法没坏）", len(READS))
unread = sorted(p for p in ITEMS if p not in RPATHS and not p.endswith(".show_advanced"))
check(not unread, "schema 里除 show_advanced 以外的每一项 main.py 都读到（没读的 = 填了不生效）", unread)
unknown = sorted({(p, ln) for p, _, ln in READS if p not in ITEMS})
check(not unknown, "main.py 读的每一项 schema 里都有（没有的 = 用户改不了、永远是代码兜底）", unknown)
sa_read = sorted({ln for p, _, ln in READS if p.endswith(".show_advanced")})
check(not sa_read and not re.search(r"[\"']show_section[\"']", MAIN_SRC),  # 代码里不拿它当键读（说明文字里提到它不算）
      "show_advanced、show_section 只管配置页显示什么，代码不读（「关着只是收起来：改过的照样生效」）", sa_read)
def core_reads_config(p, *, schema_ok=True):
    """core/ 里这段**代码**读不读插件配置：self.config / Sub(...) / 源码里写死了 _conf_schema 这个名字。
    v0.6.0：注释和 docstring 里提到配置表不算（core/memory.py 的说明里写了 _conf_schema 的行号，它本身不读配置，
    配置由 main.py 的 cfg(k) 传进来）"""
    try:
        tree = ast.parse(p.read_text(encoding="utf-8"))
    except SyntaxError:
        return False
    docs = set()
    for n in ast.walk(tree):
        if isinstance(n, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            body = getattr(n, "body", None) or []
            if body and isinstance(body[0], ast.Expr) and isinstance(getattr(body[0], "value", None), ast.Constant) \
                    and isinstance(body[0].value.value, str):
                docs.add(id(body[0].value))
    for n in ast.walk(tree):
        if isinstance(n, ast.Attribute) and n.attr == "config" and isinstance(n.value, ast.Name) and n.value.id == "self":
            return True
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "Sub":
            return True
        if schema_ok and isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs and "_conf_schema" in n.value:
            return True
    return False


core_cfg = [p.name for p in sorted((d / "core").glob("*.py"))
            if core_reads_config(p, schema_ok=(p.name != "checkup.py"))]
check(not core_cfg, "core/ 不直接读插件配置（都由 main.py 的 _refresh_cfg 交给它们），这个测试只查 main.py 就够；"
      "core/checkup.py 只读配置表（_conf_schema.json：配置项的中文名、去哪改），不读配的值；说明里提到配置表不算", core_cfg)


# ═══════════════ 6 默认值：schema == 代码兜底 ═══════════════
print("\n[6 默认值：schema == 代码兜底（main.py 的第二个参数 + core 的 DEFAULTS）]")


def same_default(sd, cd, typ):
    if typ == "bool":
        return isinstance(cd, bool) and cd == sd
    if typ in ("int", "float"):
        return isinstance(cd, (int, float)) and not isinstance(cd, bool) and cd == sd
    if typ == "list":
        return isinstance(cd, (list, set, tuple)) and list(cd) == list(sd)
    return cd == sd


mism = []
nd = 0
for p, dv, ln in READS:
    if dv is NOVAL or p not in ITEMS:
        continue
    nd += 1
    it = ITEMS[p]
    if not same_default(it.get("default"), dv, it.get("type")):
        mism.append((p, ln, dv, it.get("default")))
check(nd >= 40, f"main.py 里带默认值的读法 {nd} 处（找法没坏）", nd)
check(not mism, "main.py 里读配置时写的默认值（_c / _bf / _on / _bon / .get 的第二个参数、truthy / mode / num 的默认）跟 schema 一样",
      mism)
# _refresh_cfg：配置 → core 各部分（set_cfg 不认识的键会悄悄丢掉）
RF = next((n for n in ast.walk(TREE) if isinstance(n, ast.FunctionDef) and n.name == "_refresh_cfg"), None)
COMPUTED = {"_block_on": ["court.enabled", "block.enabled"], "_appeal_on": ["court.enabled", "block.enabled", "appeal.enabled"],
            "_court_on": ["court.enabled"]}
FED = {}  # (core 的哪一部分, 它的配置名) → [「组.键」…]
for n in ast.walk(RF) if RF else []:
    if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "set_cfg" and n.args \
            and isinstance(n.args[0], ast.Dict) and isinstance(n.func.value, ast.Attribute):
        obj = n.func.value.attr
        for kn, vn in zip(n.args[0].keys, n.args[0].values):
            paths = [read_of(x)[0] for x in ast.walk(vn) if read_of(x)]
            paths += [q for x in ast.walk(vn) if isinstance(x, ast.Call) and isinstance(x.func, ast.Attribute)
                      and x.func.attr in COMPUTED for q in COMPUTED[x.func.attr]]
            FED[(obj, lit(kn))] = list(dict.fromkeys(paths))
MODDEF = {"court": ct.DEFAULTS, "verify": vf.DEFAULTS, "lessons": ls.DEFAULTS, "store": bs.DEFAULTS, "msglog": bl.DEFAULTS,
          "flow": bf.FLOW_DEFAULTS}
INTERNAL = {("store", "keep_days"), ("msglog", "other_per_user"), ("msglog", "bot_per_user"), ("msglog", "max_users")}
check(RF is not None and set(o for o, _ in FED) == set(MODDEF), "_refresh_cfg 把配置交给 core 的 6 部分（court / verify / lessons / store / msglog / flow）",
      sorted(set(o for o, _ in FED)))
stray = sorted((o, k) for o, k in FED if k not in MODDEF.get(o, {}))
check(not stray, "交过去的每个名字 core 都认（不认识的会被 set_cfg 悄悄丢掉）", stray)
nofeed = sorted(k for k, v in FED.items() if not v)
check(not nofeed, "交过去的每个值都是从配置里读的", nofeed)
notfed = sorted((o, k) for o, dd in MODDEF.items() for k in dd if (o, k) not in FED and (o, k) not in INTERNAL)
check(not notfed, "core 的每个 DEFAULTS 要么从配置来、要么是写死的内部值（keep_days、other_per_user、bot_per_user、max_users）", notfed)
mism2 = []
for (o, k), paths in sorted(FED.items()):
    for p in paths:
        it = ITEMS.get(p) or {}
        if k in MODDEF.get(o, {}) and not same_default(it.get("default"), MODDEF[o][k], it.get("type")):
            mism2.append((o, k, MODDEF[o][k], p, it.get("default")))
check(not mism2, "core 的 DEFAULTS（FLOW_DEFAULTS、block_store / block_log / court / lessons / verify）跟 schema 的默认值一样", mism2)
STARS = []


def mkstar(cfg):
    s = MAIN.FatfishCourt(fa.Ctx(admins=("10009",)), cfg)
    STARS.append(s)
    return s


def cfgs(s):
    return {o: dict(getattr(s, o).cfg) for o in MODDEF}


if MAIN is not None:
    s0, s1 = mkstar({}), mkstar(defaults_of(SCHEMA))
    c0, c1 = cfgs(s0), cfgs(s1)
    check(c0 == c1, "空配置（老用户没有的项）和填满 schema 默认值的配置，交给 core 的完全一样",
          {o: {k: (c0[o][k], c1[o].get(k)) for k in c0[o] if c0[o][k] != c1[o].get(k)} for o in c0})
    diff = {o: {k: (c0[o][k], MODDEF[o].get(k)) for k in c0[o] if c0[o][k] != MODDEF[o].get(k)} for o in c0}
    check(not any(diff.values()), "也跟 core 自己的 DEFAULTS 一样（单测直接用 core 时的行为 = 插件里的行为）", diff)
    check(s0.cfg_clamped() == [] and s1.cfg_clamped() == [], "默认值都能原样用（cfg_clamped 是空的）", (s0.cfg_clamped(), s1.cfg_clamped()))

# ═══════════════ 7 安全范围 + 代码里的下限写进提示 ═══════════════
print("\n[7 安全范围（main.CLAMP）+ 代码里的下限写进提示]")
NUMS = sorted(p for p, v in ITEMS.items() if v.get("type") in ("int", "float"))
CPATHS = sorted(f"{g}.{k}" for g, m in CLAMP.items() for k in m)
check(NUMS and set(CPATHS) == set(NUMS), "每个数值项都有安全范围、范围表里没有多余的（AstrBot 保存时不查范围，代码里要夹）",
      (sorted(set(NUMS) - set(CPATHS)), sorted(set(CPATHS) - set(NUMS))))


def lim_of(p):
    g, k = p.split(".", 1)
    return (CLAMP.get(g) or {}).get(k)


badt = [p for p in CPATHS if p in ITEMS and not (
    isinstance(lim_of(p), tuple) and len(lim_of(p)) == 2
    and all(type(x) is (float if ITEMS[p]["type"] == "float" else int) for x in lim_of(p)))]
check(not badt, "范围的两头跟项的类型一样（int 项写整数、float 项写小数）", [(p, lim_of(p)) for p in badt])
outd = [(p, lim_of(p), ITEMS[p]["default"]) for p in CPATHS if p in ITEMS and not lim_of(p)[0] <= ITEMS[p]["default"] <= lim_of(p)[1]]
check(not outd, "默认值都在范围里", outd)
UNLIM = ("fixup.judge_daily_max", "fixup.rewrite_daily_max", "fixup.web_daily_max",
         "block.judge_daily_max", "block.dryrun_daily", "block.selftest_daily")  # v0.6.0：这六项每天上限下限是 -1（= 不限）
neg = [(p, lim_of(p)) for p in CPATHS if (lim_of(p)[0] < 0 and p not in UNLIM) or (p in UNLIM and lim_of(p)[0] != -1)
       or lim_of(p)[1] >= 10000]
check(not neg, "下限都不是负数 —— 只有六项每天上限例外（下限 -1 = 不限，别的项不许是负的）、上限不超过 4 位数（日志兜底会把 5 位以上的数换成 [号]）", neg)
GATES = ("block.cool_min", "block.retrial_min_total", "block.second_min", "block.delete_min_total", "block.delete_min_days")
check(all(lim_of(p) and lim_of(p)[1] >= 3650 for p in GATES) and (lim_of("block.window_days") or (0, 0))[1] >= 3650,
      "夹值只往安全的方向走：判删除的几道门槛上限放得很宽（不会把更严的门槛调松）；卷宗天数上限 ≥ 10 年（不会因为夹值提前删掉记着的话）",
      {p: lim_of(p) for p in (*GATES, "block.window_days")})


def cfg_names_in(n):
    """core 里一个表达式读到的配置名：self.f("k") / st.f("k") / self._f("k") / self.cfg["k"]"""
    out = set()
    for x in ast.walk(n):
        if isinstance(x, ast.Call) and isinstance(x.func, ast.Attribute) and x.func.attr in ("f", "_f") and x.args \
                and isinstance(lit(x.args[0]), str):
            out.add(lit(x.args[0]))
        elif isinstance(x, ast.Subscript) and isinstance(x.value, ast.Attribute) and x.value.attr == "cfg" \
                and isinstance(lit(x.slice), str):
            out.add(lit(x.slice))
    return out


OBJ_OF_FILE = {"court.py": ["court"], "verify.py": ["verify"], "lessons.py": ["lessons"], "block_store.py": ["store"],
               "block_log.py": ["msglog"], "block_flow.py": ["flow", "store"]}


def bounds_in(tree, fname):
    """max(N, …) / min(N, …)：N 是写死的数、另一头读了配置 → [(「组.键」, "下限" / "上限", N, 文件:行)]"""
    out = []
    for n in ast.walk(tree):
        if not (isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in ("max", "min") and len(n.args) == 2):
            continue
        vals = [lit(a) for a in n.args]
        for i in (0, 1):
            N, other = vals[i], n.args[1 - i]
            if not isinstance(N, (int, float)) or isinstance(N, bool) or isinstance(vals[1 - i], (int, float)):
                continue
            paths = set()
            if fname == "main.py":
                paths = {read_of(x)[0] for x in ast.walk(other) if read_of(x)}
            else:
                for nm in cfg_names_in(other):
                    for obj in OBJ_OF_FILE.get(fname, []):
                        if (obj, nm) in FED:
                            paths |= set(FED[(obj, nm)])
                            break
            for p in paths:
                out.append((p, "下限" if n.func.id == "max" else "上限", N, f"{fname}:{n.lineno}"))
    return out


BOUNDS = bounds_in(TREE, "main.py")
for f in sorted((d / "core").glob("*.py")):
    BOUNDS += bounds_in(ast.parse(f.read_text(encoding="utf-8")), f.name)
floors = {(p, n) for p, kind, n, _ in BOUNDS if kind == "下限"}
for p, n in [("block.retrial_min_total", 2), ("block.second_min", 2), ("block.judge_timeout_sec", 5.0), ("fixup.lesson_chars", 20),
             ("fixup.web_timeout_sec", 1.0), ("fixup.web_results", 1), ("block.delete_min_total", 1), ("block.cool_min", 1)]:
    check((p, n) in floors, f"找得到代码里的下限：{p} 最少 {n}", sorted(x for x in floors if x[0] == p))
loose = [(p, kind, n, w, lim_of(p)) for p, kind, n, w in BOUNDS if lim_of(p) is not None and (
    (kind == "下限" and lim_of(p)[0] < n) or (kind == "上限" and lim_of(p)[1] > n))]
check(not loose, "代码里 max(N, …) 的下限、min(N, …) 的上限都收进了安全范围（越界的体检报得出来，不会悄悄按 N 算）", loose)
nolim = sorted({p for p, _, n, _ in BOUNDS if lim_of(p) is None and n})
check(not nolim, "代码里有下限 / 上限的项都在范围表里", nolim)


def num_s(x):
    return str(int(x)) if float(x).is_integer() else f"{x:g}"


def says_lo(it, lo):
    h, sl, s = it.get("hint") or "", it.get("slider") or {}, re.escape(num_s(lo))
    return bool(re.search(rf"最少\s*{s}(?![\d.])", h) or re.search(rf"(?<![\d.]){s}\s*[～~]\s*\d", h)) or (
        isinstance(sl.get("min"), (int, float)) and sl["min"] >= lo)


def says_hi(it, hi):
    h, sl, s = it.get("hint") or "", it.get("slider") or {}, re.escape(num_s(hi))
    return bool(re.search(rf"(?:最多|[～~])\s*{s}(?![\d.])", h)) or (isinstance(sl.get("max"), (int, float)) and sl["max"] <= hi)


undoc = [(p, lim_of(p)[0], ITEMS[p].get("hint")) for p in CPATHS if p in ITEMS and lim_of(p)[0] > 0 and not says_lo(ITEMS[p], lim_of(p)[0])]
check(not undoc, "下限 > 0 的都写进了提示（「最少 N」/「N～M」，或者 slider.min）—— 不然填小了悄悄按下限算", undoc)
caps = sorted({p for p, kind, _, _ in BOUNDS if kind == "上限"})
undoc_hi = [(p, lim_of(p)[1]) for p in caps if p in ITEMS and lim_of(p) and not says_hi(ITEMS[p], lim_of(p)[1])]
check(caps and not undoc_hi, "代码里本来就有上限的（上网查最多等几秒 30、带几条结果 8）提示里写了上限", (caps, undoc_hi))
for p in ("block.retrial_min_total", "block.second_min"):
    check("最少 2" in (ITEMS[p].get("hint") or ""), f"{p}：提示写明「最少 2」（代码里按 max(2, …) 算）", ITEMS[p].get("hint"))
# e2e 用的小值（等待类都很短）都在范围里：别把 e2e 的配置夹掉
E2E = []
for f in sorted((d / "tests").glob("e2e*.py")):
    s = f.read_text(encoding="utf-8")
    for m in re.finditer(r'"(\w+)"\s*:\s*(-?\d+(?:\.\d+)?)(?![\d.])', s):
        if any(p.endswith("." + m.group(1)) for p in NUMS):
            E2E.append((m.group(1), float(m.group(2)), f"{f.name}:{s[:m.start()].count(chr(10)) + 1}"))
    for m in re.finditer(r"(?m)^COOL_HOURS\s*=\s*([\d.]+)", s):
        E2E.append(("cool_hours", float(m.group(1)), f"{f.name}:{s[:m.start()].count(chr(10)) + 1}"))
got = {k for k, _, _ in E2E}
check({"wait_sec", "hold_sec", "judge_timeout_sec", "cool_hours", "retrial_quiet_sec", "web_timeout_sec"} <= got,
      f"找得到 e2e 配置里的小值（{len(E2E)} 处）", sorted(got))
oute = [(k, v, w) for k, v, w in E2E for p in NUMS if p.endswith("." + k) and not (lim_of(p) and lim_of(p)[0] <= v <= lim_of(p)[1])]
check(not oute, "e2e 用的小值都在安全范围里（冷却 0.008 小时、占位 10 秒、法官 5 秒、安静 2 秒、等核对 3 秒、上网查 2 秒）", oute)

# ═══════════════ 8 夹值 ═══════════════
print("\n[8 夹值：越界的夹到边上 / 用默认，日志说一次，cfg_clamped 列给体检；范围里的原样用]")
if MAIN is not None:
    cn = MAIN.cfg_num
    check(cn(-1, 24.0, (0.0, 8760.0)) == (0.0, True) and isinstance(cn(-1, 24.0, (0.0, 8760.0))[0], float),
          "cfg_num：负数 → 下限（类型跟默认值一样）")
    check(cn(1e999, 3, (1, 99)) == (99, True) and cn(float("-inf"), 3, (1, 99)) == (1, True),
          "cfg_num：inf → 上限、-inf → 下限（以前 int(inf) 会抛 OverflowError，整个插件加载不了）")
    check(cn(float("nan"), 40, (1, 500)) == (40, True) and cn("abc", 180, (0, 3600)) == (180, True) and cn([1], 7, (0, 9)) == (7, True),
          "cfg_num：nan / 不是数 → 默认值")
    check(cn(None, 7, (0, 9)) == (7, False) and cn(2.9, 2, (2, 99)) == (2, False) and cn("12", 180, (0, 3600)) == (12, False)
          and cn(5, 90.0, (5.0, 600.0)) == (5.0, False) and cn(True, 3, (0, 9)) == (1, False),
          "cfg_num：没填 → 默认；范围里的原样用（int 项的小数往下取整，跟以前一样）")
    check(cn(1e999, 3) == (3, True) and cn(5, 3) == (5, False), "cfg_num：没给范围时 inf 也不会抛异常")
    n0 = len(fa.LOG.lines)
    BAD = {
        "fixup": {"judge_timeout_sec": 0, "wait_sec": -3, "web_results": 50, "lesson_chars": 5, "judge_daily_max": 1e999,
                  "near_sec": float("nan")},
        "block": {"cool_hours": -1, "retrial_min_total": 1, "second_min": 0, "hold_sec": "abc", "window_days": 0,
                  "judge_timeout_sec": 2, "case_msgs": float("nan"), "delete_daily": -2},
        "appeal": {"days": -5},
    }
    sb = mkstar({g: dict(v) for g, v in BAD.items()})
    st_, fl_, ml_, cs_, ls_ = sb.store.cfg, sb.flow.cfg, sb.msglog.cfg, sb.court.cfg, sb.lessons.cfg
    check(st_["cool_hours"] == 0.0 and st_["retrial_min_total"] == 2 and st_["second_min"] == 2 and st_["window_days"] == 1
          and ml_["window_days"] == 1 and st_["delete_daily"] == 0 and st_["appeal_days"] == 0,
          "拉黑庭：冷却 -1 小时 → 0；再审 / 二审判删除要 1 句、0 句 → 2；卷宗 0 天 → 1；每天删除 -2 → 0；申诉 -5 天 → 0",
          {k: st_[k] for k in ("cool_hours", "retrial_min_total", "second_min", "window_days", "delete_daily", "appeal_days")})
    check(fl_["judge_timeout_sec"] == 5.0 and fl_["hold_sec"] == 180 and fl_["case_msgs"] == 40 and ml_["per_user"] == 40,
          "拉黑庭：法官 2 秒 → 5 秒（代码本来就按最少 5 秒）；占位填的不是数 → 默认 180；卷宗条数 nan → 默认 40",
          {k: fl_[k] for k in ("judge_timeout_sec", "hold_sec", "case_msgs")})
    check(sb._c("judge_timeout_sec", 30.0) == 1.0 and sb._c("wait_sec", 8.0) == 0.0 and sb._c("web_results", 3) == 8
          and sb._c("judge_daily_max", 200) == 9999 and ls_["lesson_chars"] == 20 and cs_["near_sec"] == 120.0,
          "纠错庭：核对 0 秒 → 1 秒；等核对 -3 秒 → 0；带 50 条 → 8；每天 1e999 次 → 9999；每条教训 5 字 → 20；near_sec nan → 默认 120",
          (sb._c("judge_timeout_sec", 30.0), sb._c("wait_sec", 8.0), sb._c("web_results", 3), sb._c("judge_daily_max", 200),
           ls_["lesson_chars"], cs_["near_sec"]))
    cc = {x["key"]: x for x in sb.cfg_clamped()}
    want = {f"{g}.{k}" for g, m in BAD.items() for k in m}
    check(set(cc) == want, "cfg_clamped()（给体检）列出了每一个不能原样用的数", (sorted(set(cc) - want), sorted(want - set(cc))))
    x = cc.get("block.cool_hours") or {}
    check(x.get("value") == -1 and x.get("used") == 0.0 and x.get("lo") == 0.0 and x.get("hi") == 8760.0
          and x.get("name") == "拉黑庭 · 冷却几小时",
          "cfg_clamped 每一条：填的、实际用的、范围、配置的中文名（「拉黑庭 · 冷却几小时」）", x)
    check((cc.get("block.hold_sec") or {}).get("used") == 180 and (cc.get("fixup.near_sec") or {}).get("used") == 120.0,
          "不是数 / nan 的：实际用的 = 默认值", (cc.get("block.hold_sec"), cc.get("fixup.near_sec")))
    sb._refresh_cfg()
    sb._c("judge_timeout_sec", 30.0)
    w = [ln for ln in fa.LOG.lines[n0:] if "不能原样用" in ln]
    keys_logged = [k for k in sorted(want) if sum(("「" + sb._cfg_name(*k.split(".", 1)) + "」") in ln for ln in w) == 1]
    check(len(keys_logged) == len(want) and len(w) == len(want),
          "日志：每个不能原样用的数说一次（每条消息都刷新配置，也不重复说）", (len(w), len(want), w[:3]))
    check(all(("[纠错]" in ln) == ("纠错庭 ·" in ln) for ln in w) and all(ln.startswith(("[纠错]", "[法庭]")) for ln in w),
          "纠错庭的写 [纠错]、拉黑庭 / 申诉的写 [法庭]", w[:4])
    check(not any("出错" in ln for ln in w), "这几行日志不带「出错」（e2e 把带 [纠错] / [法庭] 又带「出错」的行当报错）", w[:3])
    check(not any(re.search(r"\d{5,}", ln) for ln in w), "日志里没有 5 位以上的数", [ln for ln in w if re.search(r"\d{5,}", ln)][:2])
    w1 = next((ln for ln in w if "冷却几小时" in ln), "")
    check("-1" in w1 and "0～8760" in w1 and "按 0 算" in w1, "日志写清：填的、能用的范围、这次按几算", w1)
    # 范围里的原样用：e2e 的小值 + test_court_031 的 4 / 3
    n1 = len(fa.LOG.lines)
    E2E_CFG = {
        "fixup": {"wait_sec": 3.0, "web_check": True, "web_timeout_sec": 2.0},
        "block": {"private": True, "hold_sec": 10, "judge_timeout_sec": 5.0, "cool_hours": 0.008, "retrial_quiet_sec": 2,
                  "delete_daily": 5, "delete_min_days": 1, "admin_file": True},
        "guard": {"admin_names": ["管理员甲"]},
    }
    se = mkstar(E2E_CFG)
    check(se.store.cfg["cool_hours"] == 0.008 and se.flow.cfg["hold_sec"] == 10 and se.flow.cfg["judge_timeout_sec"] == 5.0
          and se.store.cfg["retrial_quiet_sec"] == 2.0 and se.store.cfg["delete_daily"] == 5 and se.store.cfg["delete_min_days"] == 1
          and se._c("wait_sec", 8.0) == 3.0 and se._web_timeout() == 2.0,
          "e2e 的配置原样用：冷却 0.008 小时、占位 10 秒、法官 5 秒、安静 2 秒、每天删 5 个、不看天数、等核对 3 秒、上网查 2 秒",
          (se.store.cfg, se.flow.cfg))
    check(se.cfg_clamped() == [] and not [ln for ln in fa.LOG.lines[n1:] if "不能原样用" in ln], "e2e 的配置：没有夹、日志也不说")
    s4 = mkstar({"block": {"delete_min_total": 4, "delete_min_days": 3}})
    check(s4.store.cfg["delete_min_total"] == 4 and s4.store.cfg["delete_min_days"] == 3 and s4.cfg_clamped() == [],
          "范围里的数原样用（test_court_031 的 4 句 / 3 天）")
    edge = {g: {k: (lo if i % 2 else hi) for i, (k, (lo, hi)) in enumerate(m.items())} for g, m in CLAMP.items()}
    sx = mkstar(edge)
    check(sx.cfg_clamped() == [], "正好在边上的（下限、上限）不算越界", sx.cfg_clamped())

# ═══════════════ 9 文件 ═══════════════
print("\n[9 文件]")
me = Path(__file__).resolve()
txt = me.read_text(encoding="utf-8")
check(not re.findall(r"\d{6,}", txt), "这个测试文件里没有 6 位以上的数（号码都是编的 5 位数）", re.findall(r"\d{6,}", txt)[:3])
check(not me.read_bytes().startswith(b"\xef\xbb\xbf"), "没有 BOM")
check(not re.findall(r"\d{6,}", MAIN_SRC[MAIN_SRC.find("CLAMP = {"):MAIN_SRC.find("_SCHEMA = None")]),
      "main.py 的范围表里没有 6 位以上的数")
# 版本号一致（court-13 ①；跟 contract_check.py 一样读 metadata.yaml，不写死版本号：升版本时三处一起改就过）
mv = re.search(r"(?m)^version:\s*[\"']?v?(\d+\.\d+\.\d+)", (d / "metadata.yaml").read_text(encoding="utf-8"))
pv = re.search(r"(?m)^VERSION\s*=\s*[\"']v?(\d+\.\d+\.\d+)[\"']", MAIN_SRC)
cv = re.search(r"(?m)^##\s+v?(\d+\.\d+\.\d+)\s*[（(]\d{4}-\d{2}-\d{2}[）)]", (d / "CHANGELOG.md").read_text(encoding="utf-8"))
check(mv and pv and cv and mv.group(1) == pv.group(1) == cv.group(1),
      "版本号一致：metadata.yaml 的 version == main.py 的 VERSION == CHANGELOG 第一节",
      [x.group(1) if x else None for x in (mv, pv, cv)])

for s in STARS:
    try:
        asyncio.run(s.terminate())
    except Exception:  # noqa: BLE001
        pass
    p = Path(getattr(s, "data_dir", "") or "").resolve()
    tmp = Path(tempfile.gettempdir()).resolve()
    if tmp in p.parents and p.parent != tmp:
        shutil.rmtree(p.parent, ignore_errors=True)  # fake_astr 给的是 mkdtemp() / 插件名：连那个临时目录一起删

ok = sum(1 for c_, _ in RES if c_)
bad = [m_ for c_, m_ in RES if not c_]
print("\n" + "=" * 60)
print(f"  结果：{ok} 项过了" + (f"，{len(bad)} 项没过" if bad else "，全过"))
for m_ in bad:
    print("    -", m_)
print("=" * 60)
sys.exit(1 if bad else 0)
