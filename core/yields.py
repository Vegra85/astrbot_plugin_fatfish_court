# -*- coding: utf-8 -*-
"""
同类插件表（统一做法一.6；court-C8；v0.5.0 起给人看的字不再叫「让路」）：装了这些插件时，法庭停用哪一块、交给谁、为什么、去对方哪项关。纯数据 + 几个小函数，不依赖 AstrBot。
体检（core/checkup.py 的 r_yields：每认出一行就是一项，只列装了的；peers_of 数「认得几个、装了几个」）、
docs/详细说明.md「和别的插件一起装」、单测用同一份。

规矩：只认「装了并启用」的插件（main.py 从 context.get_all_stars() 里挑 activated 的交进来；拿不到就按 get_registered_star 查自家的几个）；
停用这一块 = 我们重叠的那部分不做，账照记；绝不去关、去改别的插件和 AstrBot 的设置，只告诉用户去哪儿改。
兄弟插件之间只用公开方法（duck typing），对方没装 / 改了接口：我们这边退回旧做法，不报错。

court-C8：有几种插件会让模型「不经过法庭直接拉黑」—— 它拉黑的人不进法庭的名单，从轻、通知、申诉都管不到。
  按插件名认（kind="block"），也按模型手里的工具名认（BLOCK_TOOLS：AstrBot 函数工具表里开着的；不知道是哪个插件给的也提醒）。
  名单只放在这里（不加配置项）；别人改了名就跟着改这张表。误报只是多一条提醒，不改任何行为。

每一行：
  id     这一行的名字（体检的 id、单测用）
  name   给人看的插件名
  kind   family = 鱼力max 自家的（含原来的「大肥鱼 · 纠错」）；plugin = 别人家的、要配合的；block = 会让模型直接拉黑的（court-C8）
  keys   插件关键字（插件名 / 目录名 / 显示名里有这几个就算装了；比的时候忽略大小写、下划线、横线、空格）
  tools  这个插件给模型的工具里，会直接拉黑人的那几个（工具表里开着就算「在用」）
  level  体检里标什么（十.1）：ok（两边各管各的）/ info（已经自动停用了重叠的那块，知道一下就行）/ warn（要你去处理）
  what   法庭这边怎么做
  why    为什么
  fix    去对方哪项关 / 改（不用改的写「不用改」）
  item   （block 这一种）对方配置里那一项的名字：体检的「去改」写 peer:<它的插件目录名>/项名（认得出目录名时给直达地址，直接弹出它的配置）
AstrBot 自带的那几行（ASTRBOT，只给 docs 那张表看）的「去哪改」写成 refs：[(ref, 怎么改)]，markdown() 用 fishkit 的位置表现拼（两版都写）。
"""

import re

try:  # 插件里：core 是插件包的子包；单测把 core 当顶层包导入，相对导入走不通 → 直接导入
    from .. import fishkit as fk
except ImportError:
    import fishkit as fk

FIELDS = ("id", "name", "kind", "keys", "tools", "level", "what", "why", "fix")
KINDS = ("family", "plugin", "block")
LEVELS = ("ok", "info", "warn")
_HAN = chr(0x4E00) + "-" + chr(0x9FFF)  # 汉字区间（用 chr 拼，源码里不放生僻字符）

YIELDS = (
    {
        "id": "old_fixup", "name": "大肥鱼 · 纠错（原来的纠错插件）", "kind": "family",
        "keys": ("astrbot_plugin_fatfish_fixup",), "tools": (), "level": "info",
        "what": "纠错庭停用、交给它：有人说它错了不立案、不核对、不记教训、不给模型状态（拉黑庭、冒充核对照常）",
        "why": "纠错已经并进法庭了：两个都开着，同一句会核对两次、记两份教训",
        "fix": "停用或卸载原来的「大肥鱼 · 纠错」，再重载法庭（原来的教训不会自动搬过来）",
    },
    {
        "id": "aiguard", "name": "鱼力max · 认 AI", "kind": "family",
        "keys": ("astrbot_plugin_fatfish_aiguard",), "tools": (), "level": "ok",
        "what": "它认出来的别家机器人：拉黑庭不立案、不收证据；纠错庭里它说「你错了」不立案（问它的公开方法 is_bot；它没装 / 没开时法庭认不出别家机器人，按人算）",
        "why": "跟别家机器人对吵不算有人越线，也不算有人纠正它",
        "fix": "不用改；认错了去认 AI 那边改名单",
    },
    {
        "id": "alive", "name": "鱼力max · 活人感", "kind": "family",
        "keys": ("astrbot_plugin_fatfish_alive",), "tools": (), "level": "ok",
        "what": "它决定接的话（没 @ 但在接它的话）也算冲机器人说的；核对、法官用掉的 token 记进它的省 token；"
                "判删除清数据时也清它那份；被冷却 / 永久不理的人的话在它之前就拦下",
        "why": "两边各管各的：法庭只管越线和说错，接不接话、花多少钱归它",
        "fix": "不用改",
    },
    {
        "id": "seememe", "name": "鱼力max · 看图懂梗", "kind": "family",
        "keys": ("astrbot_plugin_fatfish_seememe",), "tools": (), "level": "ok",
        "what": "判删除、清数据开着「真清」时也清它那份（它的 forget_user）",
        "why": "被永久不理的人的数据一起清掉，别处不留",
        "fix": "不用改",
    },
    {
        "id": "angel_heart", "name": "天使之心 angel_heart", "kind": "plugin",
        "keys": ("angel_heart", "angelheart"), "tools": (), "level": "ok",
        "what": "法庭拦下的那一轮（只发数字取不出来、止损不回）替它把这一轮记成结束",
        "why": "不收口的话它要等 5 分钟当超时，这期间那个群谁 @ 都不回",
        "fix": "不用改",
    },
    # ───────── court-C8：会让模型不经过法庭直接拉黑的 ─────────
    {
        "id": "enhance_mode", "name": "增强模式 astrbot_enhance_mode", "kind": "block",
        "keys": ("astrbot_enhance_mode",), "tools": ("enhance_ban_user",), "level": "warn",
        "what": "法庭不碰它：它拉黑的人不进法庭的名单",
        "why": "它的「封禁控制」（默认开）给模型一个 enhance_ban_user 工具：模型调一下就拉黑，单次最长 30 天，没有核对、通知和申诉",
        "fix": "增强模式的配置里关掉「封禁控制」（ban_control_enable）；法庭这边不用改", "item": "封禁控制",
    },
    {
        "id": "polite_silence", "name": "礼貌性沉默 polite_silence", "kind": "block",
        "keys": ("polite_silence", "礼貌性沉默"), "tools": (), "level": "warn",
        "what": "法庭不碰它：它拉黑的人不进法庭的名单",
        "why": "它按概率往系统提示里加一段话，模型在回复里写一个 ignore 标签就把人拉黑（名单只在内存里）",
        "fix": "停用它，或者把它的「触发审查概率 (%)」（trigger_percent）和私聊那一项都调成 0；法庭这边不用改",
        "item": "触发审查概率 (%)",
    },
    {
        "id": "tattle", "name": "LLM 告状机 tattle", "kind": "block",
        "keys": ("astrbot_plugin_tattle", "告状机"), "tools": ("complain_to_receivers",), "level": "warn",
        "what": "法庭不碰它：它封的人不进法庭的名单",
        "why": "模型调它的 complain_to_receivers 时标了「是他的错」就记一次违规，满次数自动封 12 小时",
        "fix": "它的「窗口内违规次数上限 y」（ban_max_violations）填 0 = 关掉自动封禁（告状照常）；法庭这边不用改",
        "item": "窗口内违规次数上限 y",
    },
)

# AstrBot 自带的、跟法庭有关的设置（文档阶段加的：README「和别的插件一起装」那张表的最后几行，markdown() 拼进去）。
# 只是给人看的说明，不参与 match()；体检里各有一项自己的规则（core/checkup.py 的 r_streaming / r_web / r_admins / r_tool / r_sessions）
ASTRBOT = (
    {
        "id": "astr_streaming", "name": "AstrBot「流式输出」", "kind": "astrbot",
        "what": "照常用：「它说了什么」改在一轮结束时按模型的原文记（卷宗里那一行标着「流式，可能没全发出去」）；要只发数字的那一轮自动关掉这一轮的流式",
        "why": "流式时发送前 / 发完的钩子拿不到完整的话，发完那个钩子还可能不来",
        "fix": "不用改；想记得一字不差就关掉，或者把「不支持流式回复的平台」选成「关闭流式回复」",
    },
    {
        "id": "astr_websearch", "name": "AstrBot「网页搜索」", "kind": "astrbot",
        "what": "「核对时上网查」直接调 AstrBot 内置的搜索工具：服务商、key、计费都跟着 AstrBot",
        "why": "打开「网页搜索」总开关以后，对话模型自己也会去搜，多花一份钱",
        "refs": (("astrbot:provider_settings.websearch_provider",
                  "选一家、填 key（要先打开「启用网页搜索」才看得到；填好可以再关掉，本插件不看它）"),),
    },
    {
        "id": "astr_admins", "name": "AstrBot「管理员 ID」", "kind": "astrbot",
        "what": "管理指令、私聊里的「/法庭 体检」、通知管理员（「通知谁」没填时）都只认这里的 QQ 号",
        "why": "AstrBot 默认是 astrbot，不是 QQ 号：/法庭、/纠错 在 QQ 里谁都用不了，案子、申诉也没人收",
        "refs": (("astrbot:admins_id", "加上你的 QQ 号（给机器人发 /sid 能看到自己的号）"),),
    },
    {
        "id": "astr_tools", "name": "AstrBot「函数工具」和「模型能力」", "kind": "astrbot",
        "what": "立案靠模型调 fatfish_court_file：在函数工具里被停用、或者对话模型的「模型能力」没勾「工具使用」，模型就拿不到它",
        "why": "拿不到立案工具 = 一个案子都立不了（体检里算「要处理」，标红）",
        "refs": (("astrbot:tools", "搜 fatfish_court_file，打开它那一行的开关"), ("astrbot:provider.modalities", "勾上「工具使用」")),
    },
    {
        "id": "astr_icl", "name": "AstrBot 自己记的群聊上下文", "kind": "astrbot",
        "what": "被冷却 / 永久不理的人的话在它记下之前就拦下",
        "why": "他的话谁都看不到：不进对话记录、不给模型看",
        "fix": "不用改",
    },
    {
        "id": "astr_session", "name": "AstrBot 按会话关掉本插件", "kind": "astrbot",
        "what": "那个会话里法庭不管：不立案、不核对、不给模型状态（已经在名单上的人照旧挡）；4.29.4 上也照样停",
        "why": "是你在 AstrBot 里关的",
        "refs": (("astrbot:session", "要它管就改回来"),),
    },
)

# 模型手里有这些工具（AstrBot 函数工具表里开着的）→ 同样提醒：表里那几行的工具，加上两个常见的名字（不知道是哪个插件给的也提醒）
BLOCK_TOOLS = ("enhance_ban_user", "complain_to_receivers", "ban_user", "block_user")
# 模型直接拉黑的人法庭管不到的那一句（体检的「影响」：court-C8；前面接「它」/「这个工具」）
BYPASS = "让模型不经过法庭直接拉黑，法庭的从轻、通知、申诉都管不到它拉黑的人"


def norm(s) -> str:
    """比关键字用：小写、只留字母数字和汉字（忽略下划线、横线、空格）"""
    return re.sub("[^a-z0-9" + _HAN + "]", "", str(s or "").lower())


def installed_names(stars, exclude=()) -> list:
    """context.get_all_stars() 给的插件元数据 → 装了并启用的那些的名字（name / root_dir_name / display_name 都放进去，给 match 认）。
    activated 是 False 的不算；exclude 里的插件名不算（本插件自己）"""
    out = []
    skip = {str(x) for x in exclude or () if x}
    for st in stars or ():
        try:
            if getattr(st, "activated", True) is False:
                continue
            names = [str(x) for x in (getattr(st, "name", ""), getattr(st, "root_dir_name", ""),
                                      getattr(st, "display_name", "")) if x]
        except Exception:  # noqa: BLE001
            continue
        if not names or any(n in skip for n in names):
            continue
        out.extend(n for n in names if n not in out)
    return out


def rows(kind=None) -> list:
    """同类插件表（kind 给了就只要这一种）→ 每行一份 dict（拷贝，改了不影响表）"""
    return [dict(r) for r in YIELDS if kind is None or r.get("kind") == kind]


def get(rid):
    return next((dict(r) for r in YIELDS if r.get("id") == rid), None)


def exact_names() -> list:
    """表里写的完整插件名（astrbot_plugin_ 开头的）：拿不到 get_all_stars 时，main.py 按这些名字一个个 get_registered_star"""
    out = []
    for r in YIELDS:
        for k in r.get("keys") or ():
            if str(k).startswith("astrbot_plugin_") and k not in out:
                out.append(str(k))
    return out


def match(names, tools=(), kinds=KINDS) -> list:
    """装了并启用的插件名（插件名 / 目录名 / 显示名都可以）+ 模型手里开着的工具名 → 同类插件表里对得上的那几行
    （每行只报一次，按表的顺序；每行多一个 hit_tools = 这一行的工具里正开着的那几个、installed = 插件名对上了没有）。
    插件名没对上、但它的工具开着（比如插件改了名）也算这一行"""
    have = [(norm(n), str(n)) for n in (names or ()) if norm(n)]
    on = {str(t) for t in tools or () if t}
    out = []
    for r in YIELDS:
        if r.get("kind") not in kinds:
            continue
        keys = [norm(k) for k in r.get("keys") or () if len(norm(k)) >= 3]
        names_hit = [raw for h, raw in have if any(k in h for k in keys)]
        inst = bool(names_hit)
        hit = [t for t in r.get("tools") or () if t in on]
        if inst or hit:
            x = dict(r)
            x["installed"], x["hit_tools"] = inst, hit
            # 对上的那个名字里，像插件目录名的（astrbot_plugin_ 开头）优先：体检拿它拼直达地址（open_config）
            x["hit_name"] = next((n for n in names_hit if n.startswith("astrbot_plugin_")), names_hit[0] if names_hit else "")
            out.append(x)
    return out


def stray_tools(tools, matched=()) -> list:
    """模型手里开着的、会直接拉黑的工具里，不属于已经认出来的那几行的 → [工具名]（不知道是哪个插件给的）"""
    taken = set()
    for r in matched or ():
        taken |= set(r.get("tools") or ())
    on = [str(t) for t in tools or () if t]
    return [t for t in BLOCK_TOOLS if t in on and t not in taken]


def markdown() -> str:
    """docs/详细说明.md「和别的插件一起装」那张表（原样放着这张：跟体检的「同类插件」那几项同一份，tests/test_docs.py 对一字不差）。
    一行一个，按表的顺序：鱼力max 自家的 → 别人家要配合的 → 会让模型直接拉黑的 → AstrBot 自带的设置"""
    lines = ["| 插件 / AstrBot 功能 | 一起装会怎样（法庭这边怎么做） | 为什么 | 去哪改 |", "|---|---|---|---|"]
    for r in YIELDS + ASTRBOT:
        cells = [str(r.get(k) or "") for k in ("name", "what", "why")] + [fix_of(r)]
        lines.append("| " + " | ".join(c.replace("|", "\\|").replace("\n", " ") for c in cells) + " |")
    return "\n".join(lines)


def fix_of(r) -> str:
    """一行的「去哪改」：有 refs（AstrBot 自带的那几行）→ fishkit 位置表现拼（README / docs 不知道是哪版：两版不一样的两版都写）；
    没有 → fix 原样"""
    refs = (r or {}).get("refs")
    if not refs:
        return str((r or {}).get("fix") or "")
    out = []
    for ref, how in refs:
        w = fk.where_text(ref, plugin="astrbot_plugin_fatfish_court", name="鱼力max · 法庭") if ref else ""
        out.append(fk.check_fix_text({"where": w, "fix": how}))
    return "；".join(out)


__all__ = ["YIELDS", "ASTRBOT", "BLOCK_TOOLS", "BYPASS", "FIELDS", "KINDS", "LEVELS", "norm", "installed_names", "rows", "get",
           "exact_names", "match", "stray_tools", "markdown", "fix_of"]


for _r in ASTRBOT:  # 老字段 fix 照旧有（给人看的那一句；refs 拼出来的）
    if _r.get("refs") and not _r.get("fix"):
        _r["fix"] = fix_of(_r)
