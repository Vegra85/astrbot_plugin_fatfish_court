# -*- coding: utf-8 -*-
"""
体检（统一做法三；court-01、court-C8）+「哪里不对」表 TROUBLES。纯函数，不依赖 AstrBot（fishkit 只用它的打掉长数字 / 截短）。
调接口、收集输入、发消息、写日志都在 main.py（_ck_input / checkup_report / _boot_checkup / court_checkup）。
fishkit 1.1.1 没有统一做法第八节说的「体检框架」那一块：先写在这里（结构跟掉线补回那份一样），写进了 fishkit_requests。

一 统一结构（三.2：面板接口、指令、日志、/法庭 第一行用同一份）
  report(inp) → {"plugin", "name", "version", "astrbot", "at", "summary": {error, warn, ok, skip}, "items": [项], "panel"}
  项 = {"id", "group", "status", "title", "now", "why", "fix", "where", "ref", "scope"}
    status：error 错误（功能不工作：一案都立不了、通知全进日志…；红）· warn 警告（能用，但会多花钱、会被别的插件绕过、不可逆…；黄）
            · ok 正常（绿）· skip 查不了（这一版拿不到、开机时还没加载、本插件用不上；灰，不算问题）。
            统一做法里「提示」这一级（流式输出开着但已经照顾到、某个会话在 AstrBot 里关了本插件）→ 带说明的 ok（照掉线补回那份）
    where：WebUI 位置 + 配置键名；本插件的高级项写「先打开「显示这一组的高级项」」，冒充核对 / 申诉两组写「先打开 总开关 →「显示全部分组和高级项」」
    ref：plugin:组.键 / astrbot:键 / ''（单测对每个 plugin: 引用在配置表里真有、中文名一字不差）
    scope：global / group:群#xxxx（群里发指令只给 global 和本群的）
  每一项一个纯函数 rule(inp) → 一项 / 几项 / None（不适用）；run_all 跑全部时单项抛异常 → skip「这一项查不了：原因」，不影响别的项。
  只读：不调模型、不连外网（上网查只看拿不拿得到工具、有没有 key）、不改任何设置。

二 输入（main.py 收好的一份 dict，全是打过码的字和数；缺哪块，用到它的规则就 skip / 不报）
  version, astrbot, now, phase（load 开机时插件刚加载 / boot QQ 连上以后 / cmd 指令和面板）, panel（面板注册上了没有）
  qq        {loaded: [{pid, conn True/False/None, n 连着几个号}], any 平台管理器里有没有平台, booting 还在开机等平台吗}
  switch    {court, fixup, fixup_dup, block, model_file, admin_file, block_group, block_private, guard, appeal, notify,
             court_enable, check, verify, rewrite, web_check}
  caps      {temp_part, web_api, steering same_sender/any_sender/unknown, run_end_reason, agent, web_tool 取搜索工具走哪一路}
  tool      {state: active / inactive / missing / unknown}（立案工具 fatfish_court_file 在 AstrBot 函数工具表里的样子）
  models    {ready 模型加载完了吗, default {id, mods}, sessions [{where, scope, id, mods}]}（最近给过立案工具的会话）
  judge     {block {id, exists}, fixup {id, exists}}（exists：True / False / None 查不了）
  notify    {to「通知谁」里几个 QQ 号, to_bad 几个不是 QQ 号的, admins AstrBot 管理员里几个 QQ 号, admins_astrbot 有没有默认的 astrbot,
             admins_other 别的不是 QQ 号的几个}
  modes     {friend, wipe}（off / shadow / auto）
  web       {ready, prov, why, tool, how, today, limit}
  stream    {on, strategy}
  tz        {label, doctor}
  store     {block {broken, mtime}, files [{name, readonly, health, mtime}], broken_files}
  spend     {uses [{use, key, calls, fail, limit, brk 熔断到几点, on 这个用途开着吗, need 上限 0 = 功能停了吗}], line}
  clamped   [{key, name, value, used, lo, hi}]（main.cfg_clamped）
  stars     {names 装了并启用的插件名, peers {行 id: {ver, api}}, known 拿得到插件列表吗}
  tools_on  模型手里开着的、会直接拉黑的工具名；tools_known 拿得到工具表吗
  sessions  [{where, scope, ok, why, how}]（最近见过的会话：fishkit session_allows 读的会话开关）
  today     {tool_given, tool_called, cases, judge_nf, judge_fail, screened}

三 聊天里怎么显示（三.3）：chat_text 错误在前、群里最多列 CHAT_MAX 条（多的「还有 N 条，去面板看」）、不用 emoji、没有 5 位以上的数字；
  log_lines：只记错误和警告（一条一行）外加一行汇总；status_line：/法庭 第一行「体检：x 项错误、y 项警告（发 /法庭 体检 看）」。

四「哪里不对」表 TROUBLES（症状 → 先看什么 → 改哪项）：批 9 面板「哪里不对」页、文档阶段 README「常见问题」（faq_markdown）用同一份。
"""

import re
import time

try:  # 插件里：core 是插件包的子包；单测把 core 当顶层包导入（from core import checkup），相对导入走不通 → 直接导入
    from .. import fishkit as fk
except ImportError:
    import fishkit as fk

from . import clock as ck
from . import yields as yl

PLUGIN = "astrbot_plugin_fatfish_court"
NAME = "鱼力max · 法庭"
TOOL = "fatfish_court_file"
STATUSES = ("error", "warn", "ok", "skip")
ORDER = {"error": 0, "warn": 1, "skip": 2, "ok": 3}  # 面板体检页的顺序：错误 → 警告 → 查不了 → 正常
LABEL = {"error": "错误", "warn": "警告", "ok": "正常", "skip": "查不了"}
TESTED = ("4.29.4", "4.30.0b2")  # 测过的 AstrBot 版本（别的标黄）
TESTED_TEXT = "4.29.4、4.30.0b2"
CHAT_MAX = 6  # 群里最多列几条（错误在前）
PRIVATE_MAX = 12  # 私聊里（AstrBot 管理员看全部）最多列几条
CACHE_SEC = 60  # 体检结果缓存这么久（/法庭 第一行、面板）
CMD_AGE = 10  # 「/法庭 体检」用这么多秒以内的结果（刚改完设置再发一次就能看到新的）
CMD_EVERY = 30  # 同一个群（私聊：同一个人）这么久只回一次「/法庭 体检」
SESSIONS_MAX = 5  # 最近几个给过立案工具的会话：各查一次它的对话模型
SEEN_MAX = 8  # 会话开关最多看最近见过的几个会话
DENY_TEXT = "体检只给群主、群管理员和 AstrBot 管理员看"
CMD_HINT = "发 /法庭 体检 看"
TAG = "体检"
# v0.4.0 复查（court 装上就用）：私聊里不是 AstrBot 管理员 → 说清楚怎么才算（新装时 AstrBot 的管理员 ID 默认是 astrbot，「通知谁」不算身份）
DENY_PRIVATE = ("私聊里只认 AstrBot 管理员：把你的 QQ 号{own}加进 AstrBot 配置 → 访问控制 → 管理员 →「管理员 ID」"
                "（给机器人发 /sid 能看到自己的号），或者在你当群主 / 群管理员的群里发 /法庭 体检")

# 本插件的配置项 → 中文名（单测对配置表的 description：一字不差）
NAMES = {
    "court.enabled": "开启 鱼力max · 法庭",
    "court.show_advanced": "显示全部分组和高级项",
    "court.debug_raw": "排障：日志里显示原号",
    "fixup.enabled": "开启纠错庭",
    "fixup.judge_provider_id": "核对用哪个模型（选个便宜的）",
    "fixup.show_advanced": "显示这一组的高级项",
    "fixup.court_enable": "有人指出说错了 → 立案",
    "fixup.check": "立案后让判断模型核对",
    "fixup.judge_daily_max": "每天最多核对几次",
    "fixup.web_check": "核对时上网查",
    "fixup.web_daily_max": "每天最多上网查几次",
    "fixup.rewrite_daily_max": "每天最多重写几次",
    "block.enabled": "开启拉黑庭",
    "block.judge_provider_id": "法官用哪个模型",
    "block.notify_to": "通知谁",
    "block.show_advanced": "显示这一组的高级项",
    "block.model_file": "模型能自己立案",
    "block.admin_file": "管理员能用指令立案（/法庭 立案）",
    "block.group": "群聊里能立案",
    "block.private": "私聊里能立案",
    "block.fail_release": "法官没判成就放过",
    "block.judge_daily_max": "法官每天最多调几次模型",
    "block.dryrun_daily": "试审每天最多调几次法官",
    "block.selftest_daily": "试判每天最多调几次法官",
    "block.friend_mode": "判删除以后：删 QQ 好友",
    "block.wipe_mode": "判删除以后：清他的数据",
    "block.notify": "每个案子私聊告诉管理员",
    "guard.enabled": "开启冒充核对",
    "appeal.enabled": "开启申诉",
}
# 收在「显示高级项」下面的（配置表里写了 condition show_advanced；冒充核对、申诉两组整组收着）—— 单测对
BASIC = frozenset({"court.enabled", "court.show_advanced", "fixup.enabled", "fixup.judge_provider_id", "fixup.show_advanced",
                   "block.enabled", "block.judge_provider_id", "block.notify_to", "block.show_advanced"})
GROUP_NAME = {"court": "总开关", "fixup": "纠错庭", "block": "拉黑庭", "guard": "冒充核对", "appeal": "申诉"}
SWITCH = {"court": "显示全部分组和高级项", "fixup": "显示这一组的高级项", "block": "显示这一组的高级项"}
FOLDED = ("guard", "appeal")  # 整组收在 总开关 →「显示全部分组和高级项」下面
FOLDED_TIP = "先打开 总开关 →「显示全部分组和高级项」"
# AstrBot 的设置 → (WebUI 位置, 中文名)。两版这几项的菜单名一样（4.29.4 / 4.30 config/default.py 的 CONFIG_METADATA_3、dashboard 的 i18n 核过）
ASTR = {
    "admins_id": ("AstrBot 配置 → 访问控制 → 管理员", "管理员 ID"),
    "timezone": ("AstrBot 配置 → 系统配置", "时区"),
    "provider_settings.streaming_response": ("AstrBot 配置 → AI → 其他配置", "流式输出"),
    "provider_settings.unsupported_streaming_strategy": ("AstrBot 配置 → AI → 其他配置", "不支持流式回复的平台"),
    "provider_settings.websearch_provider": ("AstrBot 配置 → AI → 网页搜索", "网页搜索提供商"),
    "modalities": ("AstrBot WebUI → 模型提供商 → 那个模型", "模型能力"),
    "func_tools": ("AstrBot WebUI → 插件 →「管理行为」", "函数工具"),
    "platform": ("AstrBot WebUI → 机器人", "aiocqhttp（OneBot v11）"),
    "session": ("AstrBot WebUI → 自定义规则", "这个会话的开关"),
}
MOD_LABEL = {"text": "文本", "image": "图像", "audio": "音频", "tool_use": "工具使用"}  # AstrBot「模型能力」的勾选项（两版一样）
FRIEND = {"off": "不删", "shadow": "只提醒", "auto": "真删"}
WIPE = {"off": "不清", "shadow": "只提醒", "auto": "真清"}
# 花费账本的用途 → (体检 id 的后半段, 上限是哪一项)
USE_KEYS = {"核对": ("check", "fixup.judge_daily_max"), "重写": ("rewrite", "fixup.rewrite_daily_max"),
            "法官": ("judge", "block.judge_daily_max"), "试判": ("try", "block.selftest_daily"),
            "试审": ("dry", "block.dryrun_daily"), "上网查": ("web", "fixup.web_daily_max")}
STORE_WHERE = "插件数据目录 data/plugin_data/astrbot_plugin_fatfish_court/"
DAY = 24 * 3600

G_VER, G_QQ, G_SW, G_CAPS, G_TOOL, G_MODEL, G_NOTE = "版本", "QQ", "开关", "能力", "立案工具", "模型", "通知"
G_BLOCK, G_FIX, G_ASTR, G_TZ, G_STORE, G_COST, G_CONF, G_YIELD, G_TODAY = (
    "拉黑庭", "纠错庭", "AstrBot 设置", "时区", "存档", "花费", "本插件设置", "让路", "今天")


# ───────── 小工具 ─────────
def where_plugin(key, name=None) -> str:
    """本插件配置项 → 「本插件配置 → 拉黑庭 →「通知谁」（block.notify_to）」；
    高级项「（block.model_file；先打开「显示这一组的高级项」）」；冒充核对 / 申诉「（…；先打开 总开关 →「显示全部分组和高级项」）」。
    name：中文名（NAMES 里没有的项由 main.py 从配置表里读好交进来，比如数字项越界那一条）"""
    k = str(key or "")
    grp = k.partition(".")[0]
    if grp in FOLDED:
        tail = f"{k}；{FOLDED_TIP}"
    elif k not in BASIC and grp in SWITCH:
        tail = f"{k}；先打开「{SWITCH[grp]}」"
    else:
        tail = k
    return f"本插件配置 → {GROUP_NAME.get(grp, grp)} →「{NAMES.get(k) or name or k}」（{tail}）"


def where_astr(key) -> str:
    """AstrBot 的设置 → 「AstrBot 配置 → 访问控制 → 管理员 →「管理员 ID」（admins_id）」"""
    k = str(key or "")
    path, name = ASTR.get(k, ("AstrBot 配置", k))
    return f"{path} →「{name}」（{k}）"


def deny_private_text(uid="") -> str:
    """私聊里不是 AstrBot 管理员发「/法庭 体检」的回复（v0.4.0 复查）：怎么才算 AstrBot 管理员；带上他自己的号
    （私聊回给本人：他自己的号不算泄露；不是一串数字的号不写）"""
    u = str(uid or "").strip()
    return DENY_PRIVATE.format(own=f"（{u}）" if u.isdigit() else "")


def ref_name(ref) -> tuple:
    """plugin:组.键 / astrbot:键 → (中文名, 去哪改)；别的 → ('', '')"""
    r = str(ref or "")
    if r.startswith("plugin:"):
        k = r[len("plugin:"):]
        return NAMES.get(k, k), where_plugin(k)
    if r.startswith("astrbot:"):
        k = r[len("astrbot:"):]
        return ASTR.get(k, ("", k))[1], where_astr(k)
    return "", ""


def _s(v, n=0) -> str:
    """给人看的一段：压成一行、5 位以上的数字打掉（n 给了再截短）"""
    return fk.clip(v, n)


def _f(v, d=0.0):
    try:
        return float(v)
    except (TypeError, ValueError):
        return d


def _i(v, d=0):
    try:
        return int(float(v))
    except (TypeError, ValueError, OverflowError):
        return d


def _num(x) -> str:
    """配置里填的数写给人看：不出现 5 位以上的连续数字（大的写成「1.2万」）"""
    f = _f(x, None)
    if f is None or f != f:  # 不是数 / nan
        return _s(repr(x), 16)
    if f in (float("inf"), float("-inf")):
        return "无穷大" if f > 0 else "负无穷"
    if abs(f) >= 1e4:
        return fk.fmt_count(f)
    return str(int(f)) if f.is_integer() else f"{f:g}"


def norm_ver(v) -> str:
    """「4.30.0-beta.2」「v4.30.0b2」→「4.30.0b2」（跟 PyPI 的写法一样，好跟 TESTED 比）"""
    s = str(v or "").strip().lower().lstrip("v").replace(" ", "")
    s = re.sub(r"-?beta\.?", "b", s)
    s = re.sub(r"-?alpha\.?", "a", s)
    s = re.sub(r"-?rc\.?", "rc", s)
    return s


def item(iid, group, status, title, now="", why="", fix="", where="", ref="", scope="global") -> dict:
    """一项体检结果（三.2 的结构）；status 不认识的当 skip"""
    st = status if status in STATUSES else "skip"
    return {"id": str(iid), "group": str(group), "status": st, "title": str(title), "now": str(now or ""), "why": str(why or ""),
            "fix": str(fix or ""), "where": str(where or ""), "ref": str(ref or ""), "scope": str(scope or "global")}


def _clean(x) -> dict:
    """规则给的一项 → 字段齐全、字符串里 5 位以上的数字打掉（兜底：模型名、平台名、插件版本号这类外来的字）"""
    out = item(x.get("id"), x.get("group"), x.get("status"), x.get("title"), x.get("now"), x.get("why"), x.get("fix"),
               x.get("where"), x.get("ref"), x.get("scope"))
    for k in ("id", "group", "title", "now", "why", "fix", "where", "ref", "scope"):
        out[k] = fk.scrub_digits(out[k], "#")
    return out


def lacks_tool(mods) -> bool:
    """模型能力写了、但没勾「工具使用」→ AstrBot 会把这一轮的工具全摘掉（两版 tool_loop_agent_runner：modalities 是非空列表、
    又不含 tool_use 才摘）。没写 / 空列表 = 老配置，当全都支持"""
    return isinstance(mods, (list, tuple)) and len(mods) > 0 and "tool_use" not in [str(m) for m in mods]


def mods_text(mods) -> str:
    if not isinstance(mods, (list, tuple)) or not mods:
        return "没写模型能力（当全都支持）"
    return "、".join(MOD_LABEL.get(str(m), _s(m, 12)) for m in list(mods)[:6])


def _hm(t) -> str:
    """Unix 秒 →「13:40」（按 AstrBot 的时区）；时间离谱 →「?」"""
    try:
        return ck.fmt("%H:%M", _f(t, 0.0))
    except Exception:  # noqa: BLE001
        return "?"


def ago_text(t, now=None) -> str:
    """Unix 秒 → 「11-27 13:40（20 分钟前）」；没有 →「还没有」（钟点按 AstrBot 的时区：core/clock）"""
    t = _f(t, 0.0)
    if t <= 0:
        return "还没有"
    now = time.time() if now is None else _f(now, time.time())
    d = max(0.0, now - t)
    if d < 60:
        rel = "刚才"
    elif d < 3600:
        rel = f"{int(d // 60)} 分钟前"
    elif d < DAY:
        rel = f"{int(d // 3600)} 小时前"
    else:
        rel = f"{int(d // DAY)} 天前"
    try:
        return f"{ck.fmt('%m-%d %H:%M', t)}（{rel}）"
    except Exception:  # noqa: BLE001  时间离谱：只写相对的
        return rel


def _sw(i):
    return i.get("switch") if isinstance(i.get("switch"), dict) else {}


def _block_live(i) -> bool:
    s = _sw(i)
    return bool(s.get("court") and s.get("block"))


def _fixup_live(i) -> bool:
    s = _sw(i)
    return bool(s.get("court") and s.get("fixup") and not s.get("fixup_dup"))


def _onoff(v) -> str:
    return "开" if v else "关"


def _missing(i, key, iid, group, title):
    """输入里这一块没收到（main.py 那一块没拿到）→ 一项 skip「这一项查不了」；收到了 → None"""
    if isinstance(i.get(key), (dict, list)):
        return None
    return item(iid, group, "skip", title, now="这一项查不了：这一版拿不到要看的东西")


# ───────── 规则（一项一个纯函数）─────────
def r_version(i):
    raw = str(i.get("astrbot") or "")
    v = norm_ver(raw)
    pv = _s(i.get("version") or "?", 16)
    if not v:
        return item("core.version", G_VER, "skip", "认不出 AstrBot 的版本", now=f"插件 v{pv}；拿不到 AstrBot 的版本号",
                    why="照样按能力检测跑：拿不到的接口退回旧做法")
    if v in TESTED:
        return item("core.version", G_VER, "ok", "版本", now=f"插件 v{pv} · AstrBot {_s(raw, 24)}（测过）")
    return item("core.version", G_VER, "warn", "没测过的 AstrBot 版本", now=f"插件 v{pv} · AstrBot {_s(raw, 24)}（测过的是 {TESTED_TEXT}）",
                why="照样按能力检测跑，拿不到的接口退回旧做法；立案、通知不对劲的话先看这一页「能力」那几行",
                fix=f"换成 {TESTED_TEXT}，或者等本插件更新")


def r_platform(i):
    gone = _missing(i, "qq", "qq.platform", G_QQ, "QQ（aiocqhttp）平台")
    if gone:
        return gone
    q = i.get("qq") if isinstance(i.get("qq"), dict) else {}
    loaded = [p for p in q.get("loaded") or [] if isinstance(p, dict)]
    if loaded:
        names = "、".join(_s(p.get("pid"), 24) for p in loaded[:4])
        return item("qq.platform", G_QQ, "ok", "QQ（aiocqhttp）平台", now=f"{len(loaded)} 个：{names}")
    if q.get("booting"):
        return item("qq.platform", G_QQ, "skip", "QQ 平台还没加载", now="开机时插件比平台先加载：QQ 连上以后再查一次")
    return item("qq.platform", G_QQ, "error", "没有 QQ（aiocqhttp）平台",
                now="AstrBot 里没有开着的 aiocqhttp 平台" + ("（有别的平台）" if q.get("any") else ""),
                why="拉黑庭私聊通知管理员、私聊告诉他判了什么、删好友、查群身份都只走 QQ（OneBot v11）：没有 QQ 平台这些都做不了",
                fix="在「机器人」里加一个 aiocqhttp（OneBot v11）平台，用反向 WebSocket 连上 NapCat 这类协议端",
                where=ASTR["platform"][0], ref="astrbot:platform")


def r_connected(i):
    q = i.get("qq") if isinstance(i.get("qq"), dict) else {}
    loaded = [p for p in q.get("loaded") or [] if isinstance(p, dict)]
    if not loaded:
        return None  # 平台那一项已经说了
    up = [p for p in loaded if p.get("conn") is True]
    down = [p for p in loaded if p.get("conn") is False]
    if up and not down:
        n = sum(max(1, _i(p.get("n"), 1)) for p in up)
        return item("qq.connected", G_QQ, "ok", "QQ 已连上", now=f"连着 {n} 个 QQ 号")
    if down:
        names = "、".join(_s(p.get("pid"), 24) for p in down[:4])
        if q.get("booting") and not up:
            return item("qq.connected", G_QQ, "skip", "QQ 还没连上", now=f"{names}：开机时还在等协议端连过来，连上以后再查一次")
        return item("qq.connected", G_QQ, "error" if not up else "warn", "QQ 没连上" if not up else "有 QQ 平台没连上",
                    now=f"{names}：协议端（NapCat 这类）没连上" + (f"（另有 {len(up)} 个连着）" if up else ""),
                    why="机器人收不到这个号的消息；私聊通知、告诉他判了什么、删好友、查群身份都调不了",
                    fix="看协议端的反向 WebSocket 地址、端口、token 跟 AstrBot 里这个 aiocqhttp 平台的配置对不对得上；协议端的号登录着没有",
                    where=ASTR["platform"][0], ref="astrbot:platform")
    return item("qq.connected", G_QQ, "skip", "QQ 连没连上", now="这一版拿不到 aiocqhttp 的连接表：这一项查不了")


def r_enabled(i):
    gone = _missing(i, "switch", "core.enabled", G_SW, "总开关")
    if gone:
        return gone
    s = _sw(i)
    if s.get("court"):
        return item("core.enabled", G_SW, "ok", "总开关", now="开")
    return item("core.enabled", G_SW, "warn", "总开关关着", now="关：两个庭都不做事（门口不挡人、不立案、不核对、不给模型状态）",
                why="装了等于没装；教训、名单都还留着", fix="要用就打开", where=where_plugin("court.enabled"), ref="plugin:court.enabled")


def r_courts(i):
    s = _sw(i)
    if not s.get("court"):
        return None
    fx = "让路（原来的纠错插件开着）" if s.get("fixup") and s.get("fixup_dup") else _onoff(s.get("fixup"))
    if not s.get("fixup") and not s.get("block"):
        return item("core.courts", G_SW, "warn", "两个庭都关着", now="纠错庭：关 · 拉黑庭：关（只剩冒充核对）",
                    why="有人说它错了不核对、有人越线也不立案", fix="至少打开一个",
                    where=where_plugin("block.enabled"), ref="plugin:block.enabled")
    if s.get("block"):
        if not s.get("model_file") and not s.get("admin_file"):
            return item("core.courts", G_SW, "warn", "拉黑庭开着，但谁都立不了案",
                        now=f"「{NAMES['block.model_file']}」「{NAMES['block.admin_file']}」都关着",
                        why="拉黑庭只会照旧挡已经在名单上的人，新案子一个都开不了",
                        fix="打开「模型能自己立案」", where=where_plugin("block.model_file"), ref="plugin:block.model_file")
        if s.get("model_file") and not s.get("block_group") and not s.get("block_private") and not s.get("admin_file"):
            return item("core.courts", G_SW, "warn", "模型在哪里都不能立案",
                        now=f"「{NAMES['block.group']}」「{NAMES['block.private']}」都关着",
                        why="回话请求里的立案工具在群聊、私聊都会被拿掉：新案子一个都开不了",
                        fix="至少打开一个", where=where_plugin("block.group"), ref="plugin:block.group")
    bl = "关"
    if s.get("block"):
        bits = []
        if s.get("model_file"):
            bits.append("模型能自己立案（" + "、".join(x for x, on in (("群聊", s.get("block_group")), ("私聊", s.get("block_private")))
                                            if on) + "）")
        if s.get("admin_file"):
            bits.append("管理员能用指令立案")
        bl = "开（" + "；".join(bits) + "）" if bits else "开"
    return item("core.courts", G_SW, "ok", "两个庭的开关", now=f"纠错庭：{fx} · 拉黑庭：{bl} · 冒充核对：{_onoff(s.get('guard'))}"
                                                     f" · 申诉：{_onoff(s.get('appeal'))}")


def r_tool(i):
    s = _sw(i)
    if not (_block_live(i) and s.get("model_file")):
        return None
    st = str((i.get("tool") or {}).get("state") or "unknown")
    if st == "active":
        return item("tool.active", G_TOOL, "ok", "立案工具", now=f"{TOOL} 开着（模型能调）")
    if st == "inactive":
        return item("tool.active", G_TOOL, "error", "立案工具被停用了", now=f"{TOOL} 在 AstrBot 的函数工具里是停用的",
                    why="AstrBot 不会把停用的工具交给模型：模型一案都立不了，拉黑庭等于只剩管理员立案",
                    fix="打开它（停用是 AstrBot 记着的，重启、重载插件都不会自己打开）",
                    where=f"{ASTR['func_tools'][0]}（或本插件详情页的「函数工具」）→ {TOOL}", ref="astrbot:func_tools")
    if st == "missing":
        return item("tool.active", G_TOOL, "skip", "立案工具", now=f"AstrBot 的函数工具表里没找到 {TOOL}：这一项查不了")
    return item("tool.active", G_TOOL, "skip", "立案工具", now="这一项查不了：拿不到 AstrBot 的函数工具表")


def r_tool_model(i):
    s = _sw(i)
    if not (_block_live(i) and s.get("model_file")):
        return None
    m = i.get("models") if isinstance(i.get("models"), dict) else {}
    if m.get("ready") is False:
        return item("tool.model", G_TOOL, "skip", "对话模型能不能用工具", now="开机时插件比模型先加载：QQ 连上以后再查一次")
    d = m.get("default") if isinstance(m.get("default"), dict) else None
    sess = [x for x in m.get("sessions") or [] if isinstance(x, dict)]
    out = []
    why = ("AstrBot 发现模型没勾「工具使用」就把这一轮的工具全摘掉（不报错、只打一行 debug 日志）："
           "模型拿不到立案工具，拉黑庭一案都立不了")
    fix = "这个模型真能调工具：勾上「工具使用」；不能：换一个能调工具的对话模型"
    if d is None or not d.get("id"):
        out.append(item("tool.model", G_TOOL, "skip", "对话模型能不能用工具", now="拿不到默认的对话模型（AstrBot 里还没配对话模型？）"))
    elif lacks_tool(d.get("mods")):
        out.append(item("tool.model", G_TOOL, "error", "对话模型没勾「工具使用」",
                        now=f"默认对话模型「{_s(d.get('id'), 40)}」的模型能力：{mods_text(d.get('mods'))}", why=why, fix=fix,
                        where=_where_model(d.get("id")), ref="astrbot:modalities"))
    else:
        bad = [x for x in sess if lacks_tool(x.get("mods"))]
        tail = ""
        if sess:
            tail = f"；最近 {len(sess)} 个给过立案工具的会话" + ("都能用" if not bad else f"里有 {len(bad)} 个用的模型没勾（单独列了）")
        out.append(item("tool.model", G_TOOL, "ok", "对话模型能用工具",
                        now=f"默认对话模型「{_s(d.get('id'), 40)}」：{mods_text(d.get('mods'))}{tail}"))
    did = str((d or {}).get("id") or "")
    seen = set()
    for x in sess:
        pid = str(x.get("id") or "")
        if not pid or pid == did or not lacks_tool(x.get("mods")):  # 跟默认的是同一个模型：上面那一项已经说了
            continue
        key = (pid, str(x.get("scope") or "global"))
        if key in seen:
            continue
        seen.add(key)
        wh = _s(x.get("where") or "一个会话", 16)
        out.append(item(f"tool.model.{len(seen)}", G_TOOL, "error", f"{wh}的对话模型没勾「工具使用」",
                        now=f"这个会话用的是「{_s(pid, 40)}」，模型能力：{mods_text(x.get('mods'))}", why=why, fix=fix,
                        where=_where_model(pid), ref="astrbot:modalities", scope=str(x.get("scope") or "global")))
    return out


def _where_model(pid) -> str:
    return f"AstrBot WebUI → 模型提供商 →「{_s(pid, 40)}」→「{ASTR['modalities'][1]}」（modalities）"


DECISION_WHY = "AstrBot 的决策模型只回是 / 否和选项，写不了这种 JSON，用不上，所以留空时用对话模型"


def _model_item(i, grp, rid, label, use_json, gone_why, empty_fix):
    j = ((i.get("judge") or {}).get(grp)) or {}
    pid, ex = str(j.get("id") or "").strip(), j.get("exists")
    key = f"{grp}.judge_provider_id"
    ready = (i.get("models") or {}).get("ready")
    if pid:
        if ex is True:
            return item(rid, G_MODEL, "ok", label, now=f"「{_s(pid, 40)}」")
        if ready is False:
            return item(rid, G_MODEL, "skip", label, now=f"填的是「{_s(pid, 40)}」；开机时插件比模型先加载：QQ 连上以后再查一次")
        if ex is False:
            return item(rid, G_MODEL, "error", f"{label}找不到",
                        now=f"填的是「{_s(pid, 40)}」，AstrBot 里没有这个模型（删了、改了名，或者没启用）",
                        why=gone_why, fix="重新选一个（下拉框里选）", where=where_plugin(key), ref=f"plugin:{key}")
        return item(rid, G_MODEL, "skip", label, now=f"填的是「{_s(pid, 40)}」；这一版查不了它在不在")
    now = f"「{NAMES[key]}」留空 = 用这个会话的对话模型（往往最贵）"
    cap, full = _i(j.get("chat_cap")), _i(j.get("cap"))
    if cap:  # v0.4.0 复查（统一做法一.3）：退到对话模型、每天的上限还是默认的 → 按更低的算
        now += f"；在用对话模型：每天上限按 {cap} 次算，选个便宜的模型就恢复成 {full or cap} 次"
    return item(rid, G_MODEL, "warn", f"{label}在用对话模型", now=now,
                why=f"{use_json}；{DECISION_WHY}", fix=empty_fix, where=where_plugin(key), ref=f"plugin:{key}")


def r_judge(i):
    if not _block_live(i):
        return None
    return _model_item(
        i, "block", "model.judge", "法官模型",
        "法官要写带引用的 JSON（cites、判词），对话模型不一定能稳定照格式写，判不成的从轻放过",
        "每个案子都调不通 → 按没判成算：一审 / 二审从轻放过（关了「法官没判成就放过」= 只冷却、不升级）；日志里一案一行「没判成」",
        "选一个能稳定照格式写 JSON 的模型（推荐 DeepSeek V4 Pro 开思考）")


def r_check(i):
    s = _sw(i)
    if not (_fixup_live(i) and s.get("court_enable") and s.get("check")):
        return None
    return _model_item(
        i, "fixup", "model.check", "核对模型",
        "核对要写多个字段的 JSON（真在纠正吗、错没错、对的是什么），每次核对都按对话模型的价钱算",
        "每次核对都调不通（不扣次数）：只立案、不核对（不认错、不记教训）；连着失败 5 次熔断 10 分钟",
        "选一个便宜、快、不开思考的模型")


def r_admins(i):
    gone = _missing(i, "notify", "astr.admins", G_ASTR, "AstrBot 管理员")
    if gone:
        return gone
    n = i.get("notify") if isinstance(i.get("notify"), dict) else {}
    k = _i(n.get("admins"))
    if k:
        return item("astr.admins", G_ASTR, "ok", "AstrBot 管理员", now=f"管理员 ID 里有 {k} 个 QQ 号")
    if n.get("admins_astrbot") and not _i(n.get("admins_other")):
        now = "管理员 ID 里只有 astrbot（AstrBot 的默认值，不是 QQ 号）"
    elif n.get("admins_astrbot") or _i(n.get("admins_other")):
        now = f"管理员 ID 里有 {int(bool(n.get('admins_astrbot'))) + _i(n.get('admins_other'))} 个，都不是 QQ 号"
    else:
        now = "管理员 ID 是空的"
    return item("astr.admins", G_ASTR, "warn", "AstrBot 的管理员 ID 里没有 QQ 号", now=now,
                why="/法庭、/纠错 这些管理员指令在 QQ 里谁都用不了（WebUI 的聊天页能用）；「通知谁」没填时，案子、申诉也没人收",
                fix="把你的 QQ 号加进去（给机器人发 /sid 能看到自己的号）", where=where_astr("admins_id"), ref="astrbot:admins_id")


def r_notify(i):
    if not _block_live(i):
        return None
    s = _sw(i)
    n = i.get("notify") if isinstance(i.get("notify"), dict) else {}
    if not s.get("notify"):
        return item("notify.to", G_NOTE, "ok", "通知管理员", now=f"「{NAMES['block.notify']}」关着：案子、申诉只在面板和 /法庭 里看")
    to, adm, bad = _i(n.get("to")), _i(n.get("admins")), _i(n.get("to_bad"))
    if to or adm:
        k = to or adm
        who = f"「通知谁」里的 {min(k, 5)} 个 QQ 号" if to else f" AstrBot 的管理员（{min(k, 5)} 个 QQ 号）"
        now = f"私聊发给{who}" + ("（只发前 5 个）" if k > 5 else "")  # 「私聊发给 AstrBot 的管理员」：中英文之间留空格
        if bad:
            now += f"；「通知谁」里有 {bad} 个不是 QQ 号的（不用）"
        return item("notify.to", G_NOTE, "ok", "通知管理员", now=now)
    return item("notify.to", G_NOTE, "warn", "通知发不出去：没有能私聊的 QQ 号",
                now="「通知谁」没填 QQ 号，AstrBot 的管理员 ID 里也没有（默认是 astrbot）"
                    + (f"；「通知谁」里的 {bad} 个都不是 QQ 号" if bad else ""),
                why="案子、申诉没人收到：只在面板和 /法庭 案子、/法庭 申诉 里看得到（日志里只记一行是哪一条，不带内容）；"
                    "申诉的人收到的回执是「已记下，管理员在面板和 /法庭 申诉 里能看到」",
                fix="填你的 QQ 号", where=where_plugin("block.notify_to"), ref="plugin:block.notify_to")


def r_modes(i):
    if not _block_live(i):
        return None
    m = i.get("modes") if isinstance(i.get("modes"), dict) else {}
    fm, wm = str(m.get("friend") or "shadow"), str(m.get("wipe") or "shadow")
    out = []
    if fm == "auto":
        out.append(item("block.friend_mode", G_BLOCK, "warn", "判删除以后会真删 QQ 好友", now=f"「{NAMES['block.friend_mode']}」是「真删」",
                        why="不可逆：删了的好友回不来，判错了只能事后撤销名单、再请他加回来",
                        fix="先选「只提醒」看几天（私聊告诉你本来会删谁），确认没误判再打开",
                        where=where_plugin("block.friend_mode"), ref="plugin:block.friend_mode"))
    if wm == "auto":
        out.append(item("block.wipe_mode", G_BLOCK, "warn", "判删除以后会真清他的数据", now=f"「{NAMES['block.wipe_mode']}」是「真清」",
                        why="不可逆：本插件里他的教训、记录，还有装了的兄弟插件里他的数据一起清掉，清了回不来",
                        fix="先选「只提醒」看几天（私聊告诉你本来会清谁），确认没误判再打开",
                        where=where_plugin("block.wipe_mode"), ref="plugin:block.wipe_mode"))
    if out:
        return out
    return item("block.irreversible", G_BLOCK, "ok", "删好友 / 清数据",
                now=f"删好友：{FRIEND.get(fm, fm)} · 清数据：{WIPE.get(wm, wm)}（判删除以后的永久不理照做）")


WEB_HOW = {"get_builtin_tool": "4.29.4 的 get_builtin_tool", "class:4.30": "4.30 的内置搜索工具类",
           "class:4.29": "4.29.4 老位置的内置搜索工具类"}


def r_web(i):
    if not _fixup_live(i):
        return None
    s = _sw(i)
    w = i.get("web") if isinstance(i.get("web"), dict) else {}
    raw = str(w.get("how") or (i.get("caps") or {}).get("web_tool") or "")
    how = WEB_HOW.get(raw, _s(raw, 30))
    if not s.get("web_check"):
        return item("fixup.web", G_FIX, "ok", "核对时上网查",
                    now="关着（默认）；" + (f"这一版取搜索工具走 {how}" if how else "这一版拿不到内置搜索工具（开了也查不了）"))
    if not w.get("ready"):
        return item("fixup.web", G_FIX, "warn", "开了上网查，但用不了", now=_s(w.get("why") or "没配搜索的 key", 80),
                    why="核对照常，只是不上网查（判断模型只凭自己知道的核对）；没真发出去的不计次、不花搜索的钱",
                    fix="在网页搜索里选一家服务商、填 key（不用打开「网页搜索」总开关）",
                    where=where_astr("provider_settings.websearch_provider"), ref="astrbot:provider_settings.websearch_provider")
    if not w.get("tool"):
        return item("fixup.web", G_FIX, "warn", "这一版 AstrBot 拿不到内置搜索工具",
                    now=f"选的是 {_s(w.get('prov'), 20)}；{_s(w.get('how') or '找不到内置搜索工具', 40)}",
                    why="核对照常，只是不上网查（不计次、不花搜索的钱）",
                    fix=f"换成测过的 AstrBot（{TESTED_TEXT}），或者先关掉「核对时上网查」",
                    where=where_plugin("fixup.web_check"), ref="plugin:fixup.web_check")
    return item("fixup.web", G_FIX, "ok", "核对时上网查",
                now=f"开着：用 {_s(w.get('prov'), 20)}（取工具走 {how}）· 今天查了 {_i(w.get('today'))} 次（上限 {_i(w.get('limit'))}）")


def r_streaming(i):
    gone = _missing(i, "stream", "astr.streaming", G_ASTR, "「流式输出」")
    if gone:
        return gone
    st = i.get("stream") if isinstance(i.get("stream"), dict) else {}
    if not st.get("on"):
        return item("astr.streaming", G_ASTR, "ok", "「流式输出」",
                    now="开着，但「不支持流式回复的平台」选了「关闭流式回复」：QQ 上按普通的一次发" if st.get("raw") else "关着")
    return item("astr.streaming", G_ASTR, "ok", "「流式输出」开着（已照顾到）", now="开（QQ 上按「实时分段回复」边生成边发）",
                why="已经照顾到了：「它说了什么」改在一轮结束时按模型的原文记（可能跟分段发出去的不完全一样，卷宗里那一行标着"
                    "「流式，可能没全发出去」）；要只发数字的那一轮自动关掉流式",
                fix="不用改；想记得一字不差就关掉，或者把「不支持流式回复的平台」选成「关闭流式回复」",
                where=where_astr("provider_settings.streaming_response"), ref="astrbot:provider_settings.streaming_response")


SESSION_HOW = {
    "blacklist": "4.30 会话覆盖：这个会话被拉黑了", "disabled_plugins": "这个会话的配置里关了本插件",
    "plugin_set": "这个会话的配置没启用本插件", "provider_settings.enable": "这个会话关了 AI（不叫模型）",
    "session_service_config": "4.29.4 会话管理", "session_plugin_config": "4.29.4 会话管理：这个会话里关了本插件",
    "whitelist": "这个会话不在 AstrBot 的白名单里",
}


def r_sessions(i):
    ss = [x for x in i.get("sessions") or [] if isinstance(x, dict)]
    if not ss or not _sw(i).get("court"):
        return None
    off = [x for x in ss if x.get("ok") is False]
    out = []
    for n, x in enumerate(off, 1):
        wh = _s(x.get("where") or "一个会话", 16)
        how = SESSION_HOW.get(str(x.get("how") or ""), "")
        out.append(item(f"core.sessions.{n}", G_SW, "ok", f"{wh}：{_s(x.get('why') or '这个会话关了', 24)}",
                        now=(how + "；" if how else "") + _s(x.get("why") or "", 40),
                        why="这个会话里法庭不管（不立案、不核对、不给模型状态；已经在名单上的人照旧挡）；是你在 AstrBot 里关的就不用管",
                        fix="要它管就改回来", where=ASTR["session"][0], ref="astrbot:session", scope=str(x.get("scope") or "global")))
    if len(off) < len(ss):
        out.append(item("core.sessions", G_SW, "ok", "会话开关", now=f"最近见过的 {len(ss)} 个会话里有 {len(ss) - len(off)} 个开着本插件"))
    return out


def r_cost(i):
    gone = _missing(i, "spend", "cost.today", G_COST, "花费")
    if gone:
        return gone
    sp = i.get("spend") if isinstance(i.get("spend"), dict) else {}
    uses = [u for u in sp.get("uses") or [] if isinstance(u, dict) and u.get("on")]
    out = []
    now = _f(i.get("now"), time.time())
    for u in uses:
        use = str(u.get("use") or "")
        suf, key = USE_KEYS.get(use, (re.sub(r"\W", "", use) or "x", ""))
        lim, calls = _i(u.get("limit")), _i(u.get("calls"))
        brk = _f(u.get("brk"), 0.0)
        where = where_plugin(key) if key else ""
        after = _s(u.get("after") or "", 80)
        if brk > now:
            out.append(item(f"cost.{suf}", G_COST, "warn", f"「{use}」连着失败，熔断中", now=f"熔断到 {_hm(brk)}（10 分钟，到点自动恢复）",
                            why=f"这段时间{after or '不调模型'}", fix="到点自动恢复；一直这样就看那个模型能不能调通（本页「模型」那几项）",
                            where=where, ref=f"plugin:{key}" if key else ""))
        elif lim <= 0 and u.get("need"):
            out.append(item(f"cost.{suf}", G_COST, "warn", f"「{use}」每天最多 0 次", now=f"「{NAMES.get(key, key)}」填的 0",
                            why=after, fix="填一个大于 0 的数", where=where, ref=f"plugin:{key}" if key else ""))
        elif lim > 0 and calls >= lim:
            out.append(item(f"cost.{suf}", G_COST, "warn", f"今天「{use}」的额度用完了", now=f"今天 {calls} 次（上限 {lim}）",
                            why=after, fix="明天自动恢复；常常不够就调大", where=where, ref=f"plugin:{key}" if key else ""))
    line = _s(sp.get("line") or "", 160)
    if out:
        return out
    return item("cost.today", G_COST, "ok", "花费", now=line or "今天还没额外调模型")


def r_store_block(i):
    gone = _missing(i, "store", "store.block", G_STORE, "拉黑庭的存档")
    if gone:
        return gone
    b = ((i.get("store") or {}).get("block")) or {}
    if b.get("broken"):
        return item("store.block", G_STORE, "error", "拉黑庭的存档读坏了", now=f"block.json {_s(b.get('broken'), 40)}",
                    why="拉黑庭只读：不立案、名单不改（原文件一个字都没动）；已经在名单上的人照旧挡",
                    fix="修好 block.json、删掉它，或者换成 backups/ 里前几天的备份，再重载插件", where=STORE_WHERE + "block.json")
    return item("store.block", G_STORE, "ok", "拉黑庭的存档", now=f"能读能写 · 最近一次写盘 {ago_text(b.get('mtime'), i.get('now'))}")


def r_store_files(i):
    s = i.get("store") if isinstance(i.get("store"), dict) else {}
    fs = [f for f in s.get("files") or [] if isinstance(f, dict)]
    if not fs:
        return None
    bad = []
    for f in fs:
        nm = _s(f.get("name"), 30)
        if f.get("readonly"):
            bad.append(f"{nm}读不了，这次只读不写（重启以后丢改动）")
        elif f.get("health"):
            bad.append(f"{nm}：{_s(f.get('health'), 60)}")
    nb = _i(s.get("broken_files"))
    last = max((_f(f.get("mtime"), 0.0) for f in fs), default=0.0)
    if bad:
        return item("store.files", G_STORE, "warn", "有存档读不了 / 用了备份", now="；".join(bad[:3]),
                    why="读不了的这次运行不写盘；用了备份的，从那份备份到读坏之间的改动没了",
                    fix="多半被杀毒 / 同步盘 / 备份软件占着：把插件数据目录加进它们的白名单，再重载插件", where=STORE_WHERE)
    return item("store.files", G_STORE, "ok", "别的存档", now=f"{'、'.join(_s(f.get('name'), 30) for f in fs)} 能读能写"
                + f" · 最近一次写盘 {ago_text(last, i.get('now'))}"
                + (f" · 有 {nb} 份以前读坏的存档改名成 .broken 留着" if nb else ""))


def r_tz(i):
    gone = _missing(i, "tz", "tz.clock", G_TZ, "时区")
    if gone:
        return gone
    t = i.get("tz") if isinstance(i.get("tz"), dict) else {}
    doc = _s(t.get("doctor") or "", 120)
    if doc:
        return item("tz.clock", G_TZ, "warn", "时区", now=doc, why="私聊通知里「到几点自动恢复」、每日计数切天、夜里不打扰按这个算",
                    fix="填 IANA 时区名（比如 Asia/Shanghai）；Windows 上认不出就装 tzdata", where=where_astr("timezone"), ref="astrbot:timezone")
    return item("tz.clock", G_TZ, "ok", "时区", now=f"按{_s(t.get('label') or '?', 24)}算（跟 AstrBot 的「时区」）")


def r_clamp(i):
    gone = _missing(i, "clamped", "conf.clamp", G_CONF, "数字项")
    if gone:
        return gone
    xs = [x for x in i.get("clamped") or [] if isinstance(x, dict)]
    if not xs:
        return item("conf.clamp", G_CONF, "ok", "数字项", now="都在能用的范围里")
    parts = [f"「{_s(x.get('name') or x.get('key'), 30)}」填的 {_num(x.get('value'))} → 按 {_num(x.get('used'))} 算"
             f"（能用的是 {_num(x.get('lo'))}～{_num(x.get('hi'))}）" for x in xs[:4]]
    k, desc = str(xs[0].get("key") or ""), str(xs[0].get("desc") or "")
    known = k in NAMES or bool(desc)
    return item("conf.clamp", G_CONF, "warn", f"有 {len(xs)} 个数字项不能原样用", now="；".join(parts) + ("……" if len(xs) > 4 else ""),
                why="AstrBot 保存配置时不查范围：越界的按边上的数算（日志里也说过一次）", fix="改成范围里的数",
                where=where_plugin(k, desc) if known else (f"本插件配置 →（{k}）" if k else ""),
                ref=f"plugin:{k}" if known else "")


def _caps_missing(i, key, iid, title):
    c = i.get("caps") if isinstance(i.get("caps"), dict) else {}
    if key in c:
        return None
    return item(iid, G_CAPS, "skip", title, now="这一项查不了：这一版拿不到要看的东西")


def r_temp(i):
    gone = _caps_missing(i, "temp_part", "caps.temp_part", "本轮临时段（TextPart）")
    if gone:
        return gone
    c = i.get("caps") if isinstance(i.get("caps"), dict) else {}
    if c.get("temp_part"):
        return item("caps.temp_part", G_CAPS, "ok", "本轮临时段（TextPart）", now="有：给模型的状态只放这一轮，不进对话记录")
    return item("caps.temp_part", G_CAPS, "error", "这一版 AstrBot 找不到 TextPart",
                now="astrbot.core.agent.message.TextPart 导入不了",
                why="核对结果、教训、冒充核对、拉黑庭判完给模型的那一行都加不进请求（只放本轮临时段，拿不到就不加）；立案、门口挡人照常",
                fix=f"换成测过的 AstrBot（{TESTED_TEXT}）")


def r_web_api(i):
    gone = _caps_missing(i, "web_api", "caps.web_api", "面板接口（astrbot.api.web）")
    if gone:
        return gone
    c = i.get("caps") if isinstance(i.get("caps"), dict) else {}
    if c.get("web_api") and i.get("panel") is not False:
        return item("caps.web_api", G_CAPS, "ok", "面板接口（astrbot.api.web）", now="有：WebUI → 插件 → 法庭 → 打开页面")
    if c.get("web_api"):
        return item("caps.web_api", G_CAPS, "warn", "面板没注册上", now="有 astrbot.api.web，但注册面板接口没成",
                    why="面板打不开（指令照常）", fix="重载插件；还不行看 AstrBot 日志里注册接口那几行")
    return item("caps.web_api", G_CAPS, "warn", "没有面板接口（astrbot.api.web）", now="这一版 AstrBot 没有：不开面板",
                why="面板打不开（指令照常）", fix=f"换成测过的 AstrBot（{TESTED_TEXT}）")


def r_steering(i):
    c = i.get("caps") if isinstance(i.get("caps"), dict) else {}
    m = str(c.get("steering") or "")
    if m == "same_sender":
        return item("caps.steering", G_CAPS, "ok", "追加输入", now="4.29.4：只并同一个人的话 → 止损中的人在等待钩子里挡")
    if m == "any_sender":
        return item("caps.steering", G_CAPS, "ok", "追加输入",
                    now="4.30：同一个会话里谁的话都可能并进正在回的那一轮 → 止损中的人在消息入口就挡（只挡叫模型，不 stop_event）")
    return item("caps.steering", G_CAPS, "skip", "追加输入", now="认不出这一版的追加输入规则：照两版都挡（入口 + 等待钩子）")


def r_errors(i):
    gone = _caps_missing(i, "run_end_reason", "caps.errors", "认 AstrBot 的报错")
    if gone:
        return gone
    c = i.get("caps") if isinstance(i.get("caps"), dict) else {}
    if c.get("run_end_reason"):
        return item("caps.errors", G_CAPS, "ok", "认 AstrBot 的报错",
                    now="4.30：看一轮结束时的 run_end_reason；报错的那条不当成它说的话、不进卷宗")
    return item("caps.errors", G_CAPS, "ok", "认 AstrBot 的报错",
                now="4.29.4：发送前 / 发完那一步认 AstrBot 的报错文案（人格自定义的、「LLM 响应错误: 」开头的）；报错的那条不当成它说的话、不进卷宗")


def r_hooks(i):
    gone = _caps_missing(i, "agent", "caps.hooks", "会话里关了本插件")
    if gone:
        return gone
    c = i.get("caps") if isinstance(i.get("caps"), dict) else {}
    if c.get("agent"):
        return item("caps.hooks", G_CAPS, "ok", "会话里关了本插件", now="4.30：AstrBot 自己按会话过滤钩子（关了的会话本插件收不到）")
    return item("caps.hooks", G_CAPS, "ok", "会话里关了本插件",
                now="4.29.4：每个钩子开头查一次「自定义规则」里这个会话关没关本插件（session_plugin_config，缓存 10 秒）")


def r_busy(i):
    return item("caps.busy", G_CAPS, "skip", "这个会话是不是正在回", now="本插件不自己发起一轮（不往流水线里塞请求），用不上")


def _peer_now(r, peers):
    p = peers.get(r.get("id")) if isinstance(peers, dict) else None
    ver = _s((p or {}).get("ver") or "", 16)
    head = f"装了并开着{'（v' + ver.lstrip('vV') + '）' if ver else ''}"
    api = (p or {}).get("api")
    if api is False:
        head += "；它没有法庭要用的公开方法（版本太老？）→ 这一块退回旧做法"
    return head


def r_yields(i):
    tools = [str(t) for t in i.get("tools_on") or []]
    if not isinstance(i.get("stars"), dict) and not tools:
        return item("yield.none", G_YIELD, "skip", "让路", now="这一项查不了：拿不到装了哪些插件")
    st = i.get("stars") if isinstance(i.get("stars"), dict) else {}
    rows = yl.match(st.get("names") or [], tools)
    out = []
    peers = st.get("peers") or {}
    for r in rows:
        rid = str(r.get("id"))
        if r.get("kind") == "block":
            hit = list(r.get("hit_tools") or [])
            now = ("装了并开着" if r.get("installed") else "插件名没认出来") + (
                f"；模型手里有它的工具 {'、'.join(hit)}" if hit else "")
            out.append(item(f"yield.{rid}", G_YIELD, "warn", f"「{r.get('name')}」能让模型直接拉黑", now=now,
                            why=f"{r.get('why')}；它{yl.BYPASS}", fix=r.get("fix"),
                            where=f"AstrBot WebUI → 插件 →「{r.get('name')}」→ 配置"))
            continue
        lv = "warn" if r.get("level") == "warn" else "ok"
        out.append(item(f"yield.{rid}", G_YIELD, lv, str(r.get("name")),
                        now=f"{_peer_now(r, peers)}：{r.get('what')}", why=r.get("why") if lv == "warn" else "",
                        fix=r.get("fix") if lv == "warn" else "", where="AstrBot WebUI → 插件" if lv == "warn" else ""))
    for t in yl.stray_tools(tools, rows):
        out.append(item(f"yield.tool.{t}", G_YIELD, "warn", f"模型手里有直接拉黑的工具 {t}",
                        now=f"AstrBot 函数工具表里 {t} 开着（不知道是哪个插件给的）", why=f"这个工具{yl.BYPASS}",
                        fix="找到给这个工具的插件，关掉它的拉黑功能，或者在函数工具里停用这个工具；法庭这边不用改",
                        where=f"{ASTR['func_tools'][0]} → {t}", ref="astrbot:func_tools"))
    if not out:
        tail = "" if st.get("known", True) else "（这一版拿不到插件列表，只按名字查了鱼力max 自家的几个）"
        out.append(item("yield.none", G_YIELD, "ok", "让路", now="没装会打架的插件、也没装别的鱼力max 插件：单独装照常用" + tail))
    elif not i.get("tools_known", True):
        out.append(item("yield.tools", G_YIELD, "skip", "模型手里的工具", now="拿不到 AstrBot 的函数工具表：只按插件名查了"))
    return out


def r_today(i):
    if not _sw(i).get("court"):
        return None
    t = i.get("today") if isinstance(i.get("today"), dict) else {}
    s = _sw(i)
    bits = []
    c = lambda k: fk.fmt_count(_i(t.get(k)))  # noqa: E731  次数写成「1.2万」：不出现 5 位以上的数
    if s.get("block"):
        bits.append(f"立案工具给了 {c('tool_given')} 轮、模型调了 {c('tool_called')} 次")
        bits.append(f"开庭 {c('cases')} 次（法官没判成 {c('judge_nf')} 个）")
        if _i(t.get("judge_fail")):
            bits.append(f"法官调用失败 {c('judge_fail')} 次（不扣次数）")
    if _fixup_live(i):
        bits.append(f"纠错庭核对 {c('screened')} 次")
    return item("today.counts", G_TODAY, "ok", "今天", now=" · ".join(bits) or "两个庭都关着")


RULES = (
    ("core.version", G_VER, "版本", r_version),
    ("qq.platform", G_QQ, "QQ（aiocqhttp）平台", r_platform),
    ("qq.connected", G_QQ, "QQ 连没连上", r_connected),
    ("core.enabled", G_SW, "总开关", r_enabled),
    ("core.courts", G_SW, "两个庭的开关", r_courts),
    ("tool.active", G_TOOL, "立案工具", r_tool),
    ("tool.model", G_TOOL, "对话模型能不能用工具", r_tool_model),
    ("model.judge", G_MODEL, "法官模型", r_judge),
    ("model.check", G_MODEL, "核对模型", r_check),
    ("notify.to", G_NOTE, "通知管理员", r_notify),
    ("astr.admins", G_ASTR, "AstrBot 管理员", r_admins),
    ("block.modes", G_BLOCK, "删好友 / 清数据", r_modes),
    ("fixup.web", G_FIX, "核对时上网查", r_web),
    ("astr.streaming", G_ASTR, "「流式输出」", r_streaming),
    ("core.sessions", G_SW, "会话开关", r_sessions),
    ("cost.today", G_COST, "花费", r_cost),
    ("store.block", G_STORE, "拉黑庭的存档", r_store_block),
    ("store.files", G_STORE, "别的存档", r_store_files),
    ("tz.clock", G_TZ, "时区", r_tz),
    ("conf.clamp", G_CONF, "数字项", r_clamp),
    ("caps.temp_part", G_CAPS, "本轮临时段", r_temp),
    ("caps.web_api", G_CAPS, "面板接口", r_web_api),
    ("caps.steering", G_CAPS, "追加输入", r_steering),
    ("caps.errors", G_CAPS, "认 AstrBot 的报错", r_errors),
    ("caps.hooks", G_CAPS, "会话里关了本插件", r_hooks),
    ("caps.busy", G_CAPS, "这个会话是不是正在回", r_busy),
    ("yield.rows", G_YIELD, "让路", r_yields),
    ("today.counts", G_TODAY, "今天", r_today),
)


# ───────── 跑、汇总、给人看 ─────────
def run_all(inp, rules=None) -> list:
    """跑全部规则 → [项]（规则的顺序）。单项抛异常 → 这一项 skip「这一项查不了：原因」，别的照跑"""
    inp = inp if isinstance(inp, dict) else {}
    out = []
    for rid, group, title, fn in (RULES if rules is None else rules):
        try:
            got = fn(inp)
        except Exception as e:  # noqa: BLE001  一项查不了不连累别的
            out.append(_clean(item(rid, group, "skip", title, now=f"这一项查不了：{_s(type(e).__name__, 40)}")))
            continue
        if got is None:
            continue
        for x in (got if isinstance(got, list) else [got]):
            if isinstance(x, dict):
                out.append(_clean(x))
    return out


def summarize(items) -> dict:
    s = {k: 0 for k in STATUSES}
    for x in items or ():
        st = x.get("status") if isinstance(x, dict) else ""
        if st in s:
            s[st] += 1
    return s


def report(inp, rules=None, now=None) -> dict:
    """体检结果（三.2 的结构）：项按 错误 → 警告 → 查不了 → 正常 排（同一种按规则的顺序）"""
    inp = inp if isinstance(inp, dict) else {}
    now = time.time() if now is None else float(now)
    items = run_all(inp, rules)
    items.sort(key=lambda x: ORDER.get(x["status"], 9))
    return {
        "plugin": PLUGIN, "name": NAME, "version": f"v{_s(inp.get('version') or '?', 16)}",
        "astrbot": _s(inp.get("astrbot") or "", 24), "at": int(now), "summary": summarize(items), "items": items,
        "panel": bool(inp.get("panel")),
    }


def visible(items, scope=None) -> list:
    """按谁在看过滤：scope=None 全部（私聊里的 AstrBot 管理员、面板、日志）；"global" 只要全局项；"group:群#x" 全局项 + 本群的"""
    if scope is None:
        return list(items or [])
    out = []
    for x in items or ():
        sc = str(x.get("scope") or "global")
        if sc == "global" or (str(scope).startswith("group:") and sc == str(scope)):
            out.append(x)
    return out


def summary_text(s) -> str:
    """{error, warn, ok, skip} →「1 项错误、2 项警告、9 项正常」/「全过（9 项正常、2 项查不了）」"""
    e, w, o, k = (_i((s or {}).get(x)) for x in ("error", "warn", "ok", "skip"))
    if not e and not w:
        return "全过（" + "、".join(x for x in (f"{o} 项正常", f"{k} 项查不了" if k else "") if x) + "）"
    parts = [f"{e} 项错误" if e else "", f"{w} 项警告" if w else "", f"{o} 项正常"]
    return "、".join(x for x in parts if x)


def status_line(rep, scope=None) -> str:
    """/法庭（看状态）第一行：「体检：1 项错误、2 项警告（发 /法庭 体检 看）」/「体检：全过（发 /法庭 体检 看）」"""
    s = summarize(visible((rep or {}).get("items") or [], scope))
    if not s["error"] and not s["warn"]:
        return f"体检：全过（{CMD_HINT}）"
    parts = [f"{s['error']} 项错误" if s["error"] else "", f"{s['warn']} 项警告" if s["warn"] else ""]
    return "体检：" + "、".join(x for x in parts if x) + f"（{CMD_HINT}）"


def fix_text(x) -> str:
    where, fix = str(x.get("where") or ""), str(x.get("fix") or "")
    if where and fix:
        return f"{where} → {fix}"
    return where or fix


def _short(x) -> str:
    t = str(x.get("title") or "")
    return t if len(t) <= 16 else t[:16] + "…"


def problems(items) -> list:
    """错误和警告（错误在前，同一种按原来的顺序）"""
    ps = [x for x in items or () if x.get("status") in ("error", "warn")]
    ps.sort(key=lambda x: 0 if x.get("status") == "error" else 1)
    return ps


def chat_text(rep, scope=None, limit=None) -> str:
    """聊天里回的那段（三.3）：错误在前；群里（scope 是 group:…）最多列 CHAT_MAX 条、私聊 PRIVATE_MAX 条，多的「还有 N 条，去面板看」；
    正常 / 查不了的各一行；不用 emoji、没有 5 位以上的数字"""
    rep = rep or {}
    if limit is None:
        limit = PRIVATE_MAX if scope is None else CHAT_MAX
    items = visible(rep.get("items") or [], scope)
    s = summarize(items)
    head = f"{rep.get('name') or NAME} {rep.get('version') or ''} 体检（AstrBot {rep.get('astrbot') or '?'}）：{summary_text(s)}"
    probs = problems(items)
    lines = [head]
    for n, x in enumerate(probs[: max(0, int(limit))], 1):
        lines.append(f"【{LABEL[x['status']]}】{n}. {x.get('title')}")
        if x.get("now"):
            lines.append(f"  现在：{x['now']}")
        if x.get("why"):
            lines.append(f"  影响：{x['why']}")
        fx = fix_text(x)
        if fx:
            lines.append(f"  改：{fx}")
    if len(probs) > limit:
        more = len(probs) - limit
        lines.append(f"还有 {more} 条，去面板「体检」页看" if rep.get("panel") else
                     f"还有 {more} 条（AstrBot 管理员私聊机器人发 /法庭 体检 看全部）")
    oks = [x for x in items if x.get("status") == "ok"]
    if oks:
        lines.append("正常：" + "、".join(_short(x) for x in oks[:6]) + ("……" if len(oks) > 6 else "") + f"（共 {len(oks)} 项）")
    skips = [x for x in items if x.get("status") == "skip"]
    if skips:
        lines.append("查不了 / 用不上：" + "、".join(_short(x) for x in skips[:4]) + ("……" if len(skips) > 4 else "")
                     + f"（共 {len(skips)} 项，不算问题）")
    if scope is not None:
        lines.append("群里只列全局的和这个群的；全部的：AstrBot 管理员私聊机器人发 /法庭 体检。")
    lines.append("只读，没改任何设置、没调模型。" + ("全部明细：面板「体检」页。" if rep.get("panel") else ""))
    return "\n".join(fk.scrub_digits(x, "#") for x in lines)


def log_lines(rep) -> list:
    """日志（开机那两次）：只记错误和警告（一条一行），外加一行汇总 → [(级别, 字)]。错误打 warning、警告打 info；
    不带「出错」两个字（e2e 把带「[法庭]」又带「出错了」的行当成兜住的异常）"""
    rep = rep or {}
    out = []
    for x in problems(rep.get("items") or []):
        st = x.get("status")
        s = f"{TAG}【{LABEL[st]}】{x.get('title')}"
        if x.get("now"):
            s += f"（现在：{x['now']}）"
        if x.get("why"):
            s += f" —— {x['why']}"
        fx = fix_text(x)
        if fx:
            s += f" 改：{fx}"
        out.append(("warning" if st == "error" else "info", fk.scrub_digits(s, "#")))
    s = summarize(rep.get("items") or [])
    out.append(("info", f"{TAG}：{summary_text(s)}（只读；{CMD_HINT}明细）"))
    return out


class Throttle:
    """key → 上次放行的时间；every 秒里只放行一次（「/法庭 体检」同一个群 30 秒只回一次）。只在内存里、有上限"""

    def __init__(self, every=CMD_EVERY, cap=500):
        self.every, self.cap, self.at = float(every), int(cap), {}

    def allow(self, key, now=None) -> bool:
        now = time.time() if now is None else float(now)
        last = self.at.get(key)
        if last is not None and now - last < self.every:
            return False
        self.at[key] = now
        if len(self.at) > self.cap:
            for k in sorted(self.at, key=self.at.get)[: len(self.at) - self.cap]:
                self.at.pop(k, None)
        return True


# ───────── 四「哪里不对」表（症状 → 先看什么 → 改哪项）─────────
# refs：plugin:组.键（单测对：配置表里真有、行里写的中文名一字不差、高级项写了「先打开…」）/ astrbot:键
TROUBLES = (
    {"id": "no_case", "symptom": "装了没反应：一个案子都没有（有人越线了也没立案）",
     "look": "发 /法庭 体检，看「立案工具」「对话模型能不能用工具」「两个庭的开关」这几项；面板「立案记录」里没立成的写着原因；"
             "拿 AstrBot 管理员的号测不会立案（管理员不会被立案），换个小号试",
     "fix": f"立案工具被停用了 → {ASTR['func_tools'][0]}里打开 {TOOL}；对话模型没勾 → 模型提供商 → 那个模型 →「模型能力」勾上「工具使用」；"
            "本插件配置 → 拉黑庭 →「模型能自己立案」关了 → 打开（先打开「显示这一组的高级项」）",
     "refs": ("plugin:block.model_file", "astrbot:modalities", "astrbot:func_tools")},
    {"id": "no_notice", "symptom": "案子、申诉没人收到私聊通知",
     "look": "体检「通知管理员」「AstrBot 管理员」「QQ 已连上」这几项",
     "fix": "本插件配置 → 拉黑庭 →「通知谁」填你的 QQ 号；或者把你的 QQ 号加进 AstrBot 配置 → 访问控制 → 管理员 →「管理员 ID」"
            "（AstrBot 默认是 astrbot，不是 QQ 号）",
     "refs": ("plugin:block.notify_to", "astrbot:admins_id")},
    # 文档阶段加的（court-14 复核列的「他为什么没收到通知」）：判决那条私聊多半只有好友收得到
    {"id": "told_none", "symptom": "被罚的人说没收到法庭的私聊通知",
     "look": "日志里那个案子有没有「结果没发出去（可能不是好友…）」：不是机器人好友的人，私聊多半发不出去",
     "fix": "不用改：他下次私聊机器人时会补发。想在群里提示他一次 → 本插件配置 → 拉黑庭 →「私聊通知发不到的人：在群里提示一次」打开"
            "（先打开「显示这一组的高级项」；默认关：群里的人会知道他被暂停了）；「判完私聊告诉他」关了 → 打开",
     "refs": ("plugin:block.group_hint", "plugin:block.tell_user")},
    {"id": "all_released", "symptom": "案子全是「法官没判成 → 放过」",
     "look": "体检「法官模型」「花费」两项；日志里「没判成」那几行写着原因",
     "fix": "法官模型找不到 → 本插件配置 → 拉黑庭 →「法官用哪个模型」重新选；今天的额度用完 / 熔断 → 调大「法官每天最多调几次模型」"
            "（先打开「显示这一组的高级项」），或者先看那个模型能不能调通",
     "refs": ("plugin:block.judge_provider_id", "plugin:block.judge_daily_max")},
    {"id": "no_admin_cmd", "symptom": "发 /法庭、/纠错 没反应，或者说权限不够",
     "look": "体检「AstrBot 管理员」那一项（群主、群管理员在本群也能发 /法庭 体检）",
     "fix": "把你的 QQ 号加进 AstrBot 配置 → 访问控制 → 管理员 →「管理员 ID」（给机器人发 /sid 能看到自己的号）",
     "refs": ("astrbot:admins_id",)},
    {"id": "no_check", "symptom": "有人说它说错了，它不认、也没核对",
     "look": "发 /纠错 看今天立了几案、核对了几次；体检「核对模型」「花费」两项",
     "fix": "本插件配置 → 纠错庭 →「核对用哪个模型（选个便宜的）」选一个能用的模型；「立案后让判断模型核对」关了 → 打开"
            "（先打开「显示这一组的高级项」）",
     "refs": ("plugin:fixup.judge_provider_id", "plugin:fixup.check")},
    {"id": "fixup_idle", "symptom": "纠错庭什么都不做",
     "look": "体检「两个庭的开关」「让路」：原来的「大肥鱼 · 纠错」是不是也开着",
     "fix": "停用或卸载原来的纠错插件，再重载法庭；或者本插件配置 → 纠错庭 →「开启纠错庭」被关了",
     "refs": ("plugin:fixup.enabled",)},
    {"id": "bypassed", "symptom": "有人被拉黑了，法庭的名单里却没有他",
     "look": "体检「让路」里有没有黄的：增强模式、礼貌性沉默、告状机这类插件会让模型不经过法庭直接拉黑",
     "fix": "去那个插件里关掉它的拉黑功能（体检那一项写着去哪关）；法庭这边不用改",
     "refs": ()},
    {"id": "web_off", "symptom": "开了「核对时上网查」，核对时没上网查",
     "look": "体检「核对时上网查」那一项；/纠错 状态里那一行",
     "fix": "AstrBot 配置 → AI → 网页搜索 →「网页搜索提供商」选一家、填 key（不用打开「网页搜索」总开关）；"
            "本插件配置 → 纠错庭 →「核对时上网查」（先打开「显示这一组的高级项」）开着",
     "refs": ("plugin:fixup.web_check", "astrbot:provider_settings.websearch_provider")},
    {"id": "wrong_time", "symptom": "通知里「到几点自动恢复」的时间不对",
     "look": "体检「时区」那一项",
     "fix": "AstrBot 配置 → 系统配置 →「时区」填 IANA 时区名（比如 Asia/Shanghai）；Windows 上认不出就装 tzdata",
     "refs": ("astrbot:timezone",)},
    {"id": "read_only", "symptom": "拉黑庭不立案，状态里写着「存档读坏了」",
     "look": "体检「拉黑庭的存档」那一项",
     "fix": "修好 block.json、删掉它，或者换成 backups/ 里前几天的备份，再重载插件（原文件法庭一个字都没动）",
     "refs": ()},
    {"id": "masked_log", "symptom": "日志里的人写成「人#xxxx」，看不出是谁",
     "look": "这是故意的：日志、群里的回复都打码",
     "fix": "排障时打开 本插件配置 → 总开关 →「排障：日志里显示原号」（先打开「显示全部分组和高级项」；30 分钟后自动当关）",
     "refs": ("plugin:court.debug_raw",)},
    {"id": "other", "symptom": "别的问题",
     "look": "发 /法庭 体检（只读、不花钱、不改设置）；群主、群管理员在本群也能发",
     "fix": "照体检每一条写的「改」去改；还不行，带上 /法庭 体检 的回复去反馈",
     "refs": ()},
)


# README 第一屏「常见问题」放哪几行（统一做法六.1：4～8 行，第一行「装了没反应」、最后一行指向体检）；
# 别的几行（不常见的）在 README「面板」一节「哪里不对」下面那张表里 —— 面板「哪里不对」页照旧列全部（tests/test_docs.py 对一字不差）
FAQ_IDS = ("no_case", "no_notice", "told_none", "all_released", "no_admin_cmd", "no_check", "masked_log", "other")


def troubles() -> list:
    """「哪里不对」表（拷贝）：面板、README 用"""
    return [dict(x) for x in TROUBLES]


def faq_more_ids() -> tuple:
    """「哪里不对」里不在 README 第一屏的那几行（按表的顺序）"""
    return tuple(x["id"] for x in TROUBLES if x["id"] not in FAQ_IDS)


def faq_markdown(ids=None) -> str:
    """README「常见问题」：一行一个症状（跟面板「哪里不对」同一份）。ids 不给 = 整张表；给了 = 只要这几行（按给的顺序，认不出的跳过）"""
    rows = ["| 症状 | 先看什么 | 改哪项 |", "|---|---|---|"]
    if ids is None:
        pick = list(TROUBLES)
    else:
        by = {x["id"]: x for x in TROUBLES}
        pick = [by[i] for i in ids if i in by]
    for x in pick:
        rows.append(f"| {x['symptom']} | {x['look']} | {x['fix']} |")
    return "\n".join(rows)


__all__ = ["report", "run_all", "summarize", "visible", "summary_text", "status_line", "chat_text", "log_lines", "problems",
           "Throttle", "TROUBLES", "FAQ_IDS", "troubles", "faq_more_ids", "faq_markdown", "where_plugin", "where_astr", "ref_name",
           "item", "lacks_tool",
           "mods_text", "norm_ver", "RULES", "NAMES", "BASIC", "STATUSES", "TESTED", "CHAT_MAX", "PRIVATE_MAX", "CACHE_SEC",
           "CMD_AGE", "CMD_EVERY", "SESSIONS_MAX", "SEEN_MAX", "DENY_TEXT", "DENY_PRIVATE", "deny_private_text", "CMD_HINT", "TAG"]
