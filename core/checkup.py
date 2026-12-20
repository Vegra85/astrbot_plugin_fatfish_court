# -*- coding: utf-8 -*-
"""
体检（统一做法三；court-01、court-C8；v0.5.0 起照十.1 分四级）+ 常见问题表 TROUBLES。纯函数，不依赖 AstrBot
（fishkit 只用它的打掉长数字 / 截短，和 1.2.0 的体检分级那几个函数）。
调接口、收集输入、发消息、写日志都在 main.py（_ck_input / checkup_report / _boot_checkup / court_checkup）。
v0.6.0：每天上限 -1 = 不限（facts 里给 None）。体检按「None / 负数 = 不限」处理：不报「今天次数用完了」、
文案写「不限」，不会出现 None / -1 这种字样（见 r_cost / r_web / _model_item）。

一 统一结构（三.2：面板接口、指令、日志、/法庭 第一行用同一份）
  report(inp) → {"plugin", "name", "version", "astrbot", "at", "summary": {error, warn, info, ok, skip}, "items": [项], "panel",
                 "headline": 一句话状态, "peers": {"known": [认得的同类插件], "installed": [装了的]}}
  项 = {"id", "group", "status", "title", "now", "why", "fix", "where", "ref", "scope"}，可选 "short"（一句话状态里「→」后面那截）、
       "faq"（error / warn 能对上 README「常见问题」那一条的：{"q": 症状（一字不差）, "a": 一两句怎么办}）、
       "refs"（这一条提到的别的项）、"first"（「新手先做」：全新安装最该做的 1～2 条提示，群里的体检多列的提示先挑它，面板标一下）
    status（十.1）：error 要处理（功能不工作：一案都立不了、存档读坏了…；红）· warn 建议（能用，但会多花钱、会被别的插件绕过、
            不可逆、开着却用不上，而且是用户自己改出来的；黄）· info 提示（AstrBot 的出厂设置、没另选模型退到对话模型、
            已经自动停用了重叠的那块、AstrBot 太老缺接口、今天的次数用完了 —— 知道一下就行，不亮状态条；灰）
            · ok 正常（绿）· skip 查不了（这一版拿不到、开机时还没加载、本插件用不上；灰，不算问题）
    ref（v0.5.0 十一.1）：plugin:组.键（本插件配置）/ astrbot:键或地方（AstrBot 的设置、页面）/ card:reload（本插件卡片上的按钮）/
           panel:（本插件面板）/ peer:<别的插件目录名>/项名 —— where 那句话、面板「体检」页的「去改」（go）都从它推，
           用 fishkit 1.3.0 的位置表（fk.where_text：两版 WebUI 上真有的叫法、一字不差；体检里只写这一版 AstrBot 的点法）；
           本插件不再自己抄一份 AstrBot 位置表（以前的 ASTR 表照的是后端配置大纲，WebUI 上照着找不到）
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
  unreached {notify 几条通知没人收到, deny 私聊发「/法庭 体检」被拒了几次}（v0.5.0：存在 state.json，填好以后清零；有数才变建议）
  modes     {friend, wipe}（off / shadow / auto）
  web       {ready, prov, why, tool, how, today, limit（None = 不限）}
  stream    {on, strategy}
  tz        {label, doctor, name AstrBot 配的时区名}
  store     {block {broken, mtime}, files [{name, readonly, health, mtime}], broken_files}
  spend     {uses [{use, key, calls, fail, limit 每天上限（None / 负数 = 不限）, brk 连续失败停到几点, on 这个用途开着吗,
            need 上限 0 = 功能停了吗}], line}
  clamped   [{key, name, value, used, lo, hi}]（main.cfg_clamped）
  stars     {names 装了并启用的插件名, peers {行 id: {ver, api}}, known 拿得到插件列表吗}
  tools_on  模型手里开着的、会直接拉黑的工具名；tools_known 拿得到工具表吗
  sessions  [{where, scope, ok, why, how}]（最近见过的会话：fishkit session_allows 读的会话开关）
  today     {tool_given, tool_called, cases, judge_nf, judge_fail, screened}
  holds     {n 现在有几条临时设置, text「临时 1 条：所有群先不立案（到 16:00）」}（面板「这一阵」设的；有才写一条提示）
  memory    {enabled memory.enabled 开着吗, installed LivingMemory 装了并开着吗, status: off / missing / ready / error,
             text 打码过的一句话（连上 / 出错的原因）, n 已同步几条}（记忆联动；没收到这一块 → 那项查不了）

三 给人看的字（十.1）：一句话状态 headline、/法庭 第一行 status_line、聊天里的体检 chat_text、开机日志 log_lines 都交给 fishkit 1.2.0 的
  check_headline / check_status_line / check_chat / check_log（9 个插件同一套写法），这里只按谁在看（scope）先过滤一遍。

四 常见问题表 TROUBLES（症状 → 先看什么 → 改哪项 → 一两句怎么办）：README「常见问题」（faq_markdown(FAQ_IDS)）、
  docs/详细说明.md 里另外几条、体检里每个 error / warn 项下面带的那一条（FAQ_OF）用同一份。
  「改哪项」那一格是 (ref, 怎么改) 的几对，去哪改用 fk.where_text 现拼（README 不知道用户是哪版 AstrBot：两版不一样的两版都写）。
"""

import json
import re
import time
from pathlib import Path

try:  # 插件里：core 是插件包的子包；单测把 core 当顶层包导入（from core import checkup），相对导入走不通 → 直接导入
    from .. import fishkit as fk
except ImportError:
    import fishkit as fk

from . import clock as ck
from . import yields as yl

PLUGIN = "astrbot_plugin_fatfish_court"
NAME = "鱼力max · 法庭"
TOOL = "fatfish_court_file"
STATUSES = ("error", "warn", "info", "ok", "skip")  # 跟 fishkit.CHECK_LEVELS 一样（十.1）
ORDER = {s: n for n, s in enumerate(STATUSES)}  # 要处理 → 建议 → 提示 → 正常 → 查不了（跟 fishkit.check_sort 一样）
LABEL = {"error": "要处理", "warn": "建议", "info": "提示", "ok": "正常", "skip": "查不了"}
TESTED = ("4.29.4", "4.30.0b2")  # 测过的 AstrBot 版本（别的只提示一句）
TESTED_TEXT = "4.29.4、4.30.0b2"
CHAT_MAX = fk.CHECK_CHAT_MAX  # 群里最多列几条（要处理在前；6）
PRIVATE_MAX = 12  # 私聊里（AstrBot 管理员看全部）最多列几条
CACHE_SEC = 60  # 体检结果缓存这么久（/法庭 第一行、面板）
CMD_AGE = 10  # 「/法庭 体检」用这么多秒以内的结果（刚改完设置再发一次就能看到新的）
CMD_EVERY = 30  # 同一个群（私聊：同一个人）这么久只回一次「/法庭 体检」
SESSIONS_MAX = 5  # 最近几个给过立案工具的会话：各查一次它的对话模型
SEEN_MAX = 8  # 会话开关最多看最近见过的几个会话
DENY_TEXT = "体检只给群主、群管理员和 AstrBot 管理员看"
CMD = "/法庭 体检"
CMD_HINT = "发 /法庭 体检 看"
TAG = "体检"
# 本插件的配置表（_conf_schema.json，跟 core/ 同一层的上一级）：配置项的中文名、去哪改都从它现读（读一次）
SCHEMA_PATH = Path(__file__).resolve().parent.parent / "_conf_schema.json"
_SCHEMA = None


def schema() -> dict:
    """_conf_schema.json（读一次；读不到 → {}：去哪改退回只写键名）"""
    global _SCHEMA
    if _SCHEMA is None:
        try:
            _SCHEMA = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            _SCHEMA = {}
    return _SCHEMA


def _names() -> dict:
    """{「组.键」: 配置表里的中文名（description，一字不差）}"""
    out = {}
    for g, sec in schema().items():
        if isinstance(sec, dict) and sec.get("type") == "object":
            for k, v in (sec.get("items") or {}).items():
                if isinstance(v, dict):
                    out[f"{g}.{k}"] = str(v.get("description") or k)
    return out


def _basic() -> frozenset:
    """新手默认看得到的（拉黑庭、纠错庭里没挂 condition 的；总开关组、冒充核对、申诉整组收在「还要调别的」里）—— 单测对"""
    out = set()
    for g, sec in schema().items():
        if isinstance(sec, dict) and sec.get("type") == "object" and not sec.get("condition"):
            out |= {f"{g}.{k}" for k, v in (sec.get("items") or {}).items() if isinstance(v, dict) and not v.get("condition")}
    return frozenset(out)


NAMES = _names()  # 本插件的配置项 → 中文名（配置表的 description，单测对：一字不差）
BASIC = _basic()
GROUP_NAME = {"court": "总开关", "fixup": "纠错庭", "block": "拉黑庭", "guard": "冒充核对", "appeal": "申诉",
              "memory": "记忆联动"}
SWITCH = {"fixup": "显示高级项", "block": "显示高级项"}  # 纠错庭、拉黑庭组里各有一个「显示高级项」（键都叫 show_advanced）
ADV_TIP = "先打开这一组的「显示高级项」"
# 十.3：最外层的「还要调别的」下拉框（show_section）→ 选哪块只显示哪块（选项的值 = 分组键；labels 照这里）
SECTION_DESC = "还要调别的"
SECTION = {"court": "总开关和排障", "guard": "冒充核对", "appeal": "申诉", "memory": "记忆联动"}
# 记忆联动（contract §6）：认得名单里要有 LivingMemory；facts["memory"] 由 main.py 收（见 r_memory）
LM_PEER = "LivingMemory"
MOD_LABEL = {"text": "文本", "image": "图像", "audio": "音频", "tool_use": "工具使用"}  # AstrBot「模型能力」的勾选项（两版一样）
FRIEND = {"off": "不删", "shadow": "只提醒", "auto": "真删"}
WIPE = {"off": "不清", "shadow": "只提醒", "auto": "真清"}
# 花费账本的用途 → (体检 id 的后半段, 上限是哪一项, 用的是哪个模型（连续失败时叫人看它）)
USE_KEYS = {"核对": ("check", "fixup.judge_daily_max"), "重写": ("rewrite", "fixup.rewrite_daily_max"),
            "法官": ("judge", "block.judge_daily_max"), "试判": ("try", "block.selftest_daily"),
            "试审": ("dry", "block.dryrun_daily"), "上网查": ("web", "fixup.web_daily_max")}
USE_MODEL = {"核对": "plugin:fixup.judge_provider_id", "重写": "astrbot:agent_runner.config.model.provider_id",
             "法官": "plugin:block.judge_provider_id", "试判": "plugin:block.judge_provider_id",
             "试审": "plugin:block.judge_provider_id", "上网查": "astrbot:provider_settings.websearch_provider"}
STORE_WHERE = ("AstrBot 的 data 目录下 plugin_data/astrbot_plugin_fatfish_court/"
               "（桌面版在用户目录的 .astrbot/data 里，Docker 在容器里）")
DAY = 24 * 3600
# 跟北京时间一样的时区名：机器上没装 tzdata、认不出时按北京时间算，结果一样 → 只提示一句（跟群管说了算那份一样）
SAME_AS_BEIJING = ("asia/shanghai", "asia/chongqing", "asia/chungking", "asia/harbin", "prc", "asia/hong_kong", "asia/macau",
                   "asia/taipei", "asia/singapore")
TIPS = 2  # 群里的「/法庭 体检」在要处理 / 建议后面多列几条提示（first 的「新手先做」在前，十一.2）

G_VER, G_QQ, G_SW, G_CAPS, G_TOOL, G_MODEL, G_NOTE = "版本", "QQ", "开关", "能力", "立案工具", "模型", "通知"
G_BLOCK, G_FIX, G_ASTR, G_TZ, G_STORE, G_COST, G_CONF, G_YIELD, G_TODAY, G_HOLD = (
    "拉黑庭", "纠错庭", "AstrBot 设置", "时区", "存档", "花费", "本插件设置", "同类插件", "今天", "这一阵")
G_MEM = "记忆联动"


# ───────── 去哪改（十一.1：一律用 fishkit 1.3.0 的位置表）─────────
def where_of(ref, astrbot="") -> str:
    """ref → 去哪改那一句（fk.where_text）：plugin:组.键 →「插件卡片上的齿轮 →「拉黑庭」→「冷却几小时」（先打开这一组的「显示高级项」）」；
    astrbot:键 →「配置文件 → AI → 通用设置 → 消息处理 →「流式输出」」这种两版 WebUI 上真有的点法（astrbot 给了版本就只写那一版的，
    不给（README）两版不一样的两版都写）；card:reload →「左侧「插件」→「鱼力max · 法庭」卡片底部的刷新图标（重载插件）」"""
    return fk.where_text(str(ref or ""), schema=schema(), plugin=PLUGIN, name=NAME, astrbot=str(astrbot or ""))


def where_plugin(key, name=None, astrbot="") -> str:
    """本插件的一项配置在哪（plugin:组.键 的 where_of；name 是老参数，不用了：中文名一律读配置表）"""
    return where_of(f"plugin:{key}", astrbot)


def where_astr(key, astrbot="") -> str:
    """AstrBot 的设置 / 页面在哪（astrbot:键 的 where_of）"""
    return where_of(f"astrbot:{key}", astrbot)


def hidden(key) -> bool:
    """这一项不在配置页显示（invisible：价格三项、老开关）→ 体检别叫人改它"""
    try:
        return bool(fk.plugin_where(schema(), key, plugin=PLUGIN, name=NAME).get("hidden"))
    except Exception:  # noqa: BLE001
        return False


def _ver(i) -> str:
    """体检输入里的 AstrBot 版本（去哪改只写这一版的点法）"""
    return str((i or {}).get("astrbot") or "") if isinstance(i, dict) else ""


def W(i, ref) -> str:
    """规则里用：ref → 这一版 AstrBot 的去哪改"""
    return where_of(ref, _ver(i))


# v0.4.0 复查（court 装上就用）：私聊里不是 AstrBot 管理员 → 说清楚怎么才算（新装时 AstrBot 的管理员 ID 默认是 astrbot，「通知谁」不算身份）
DENY_PRIVATE = ("私聊里只认 AstrBot 管理员：把你的 QQ 号{own}加进「管理员 ID」（{where}；给机器人发 /sid 能看到自己的号），"
                "或者在你当群主 / 群管理员的群里发 /法庭 体检")


def deny_private_text(uid="") -> str:
    """私聊里不是 AstrBot 管理员发「/法庭 体检」的回复（v0.4.0 复查）：怎么才算 AstrBot 管理员；带上他自己的号
    （私聊回给本人：他自己的号不算泄露；不是一串数字的号不写）"""
    u = str(uid or "").strip()
    return DENY_PRIVATE.format(own=f"（{u}）" if u.isdigit() else "", where=where_astr("admins_id"))


def ref_name(ref) -> tuple:
    """plugin:组.键 / astrbot:键 → (中文名, 去哪改)；别的 → ('', '')"""
    r = str(ref or "")
    if r.startswith("plugin:"):
        k = r[len("plugin:"):]
        return NAMES.get(k, k), where_plugin(k)
    if r.startswith("astrbot:"):
        k = r[len("astrbot:"):]
        return str(fk.astr_where(k).get("what") or k), where_astr(k)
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


def item(iid, group, status, title, now="", why="", fix="", where="", ref="", scope="global", short="", refs=None,
         first=False) -> dict:
    """一项体检结果（三.2 的结构）；status 不认识的当 skip。
    short：一句话状态里「→」后面那截（不给 fishkit.check_headline 就取 fix 的第一句）；
    refs：这一条提到的别的项（单测拿去对中文名）；first：「新手先做」（全新安装最该做的 1～2 条提示：群里的体检多列的提示先挑它）"""
    st = status if status in STATUSES else "skip"
    d = {"id": str(iid), "group": str(group), "status": st, "title": str(title), "now": str(now or ""), "why": str(why or ""),
         "fix": str(fix or ""), "where": str(where or ""), "ref": str(ref or ""), "scope": str(scope or "global")}
    if short:
        d["short"] = str(short)
    if refs:
        d["refs"] = [str(r) for r in refs if r]
    if first:
        d["first"] = True
    return d


def _clean(x) -> dict:
    """规则给的一项 → 字段齐全、字符串里 5 位以上的数字打掉（兜底：模型名、平台名、插件版本号这类外来的字）"""
    out = item(x.get("id"), x.get("group"), x.get("status"), x.get("title"), x.get("now"), x.get("why"), x.get("fix"),
               x.get("where"), x.get("ref"), x.get("scope"), x.get("short"), x.get("refs"), x.get("first"))
    for k in ("id", "group", "title", "now", "why", "fix", "where", "ref", "scope", "short"):
        if k in out:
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
    # 没测过的版本只提示（十.1：装的是哪版 AstrBot 不是用户配错了；4.30 正式版一出来新装的人都会是这样）
    return item("core.version", G_VER, "info", "没测过的 AstrBot 版本", now=f"插件 v{pv} · AstrBot {_s(raw, 24)}（测过的是 {TESTED_TEXT}）",
                why="照样按能力检测跑，拿不到的接口退回旧做法；立案、通知不对劲的话先看面板「体检」页里「能力」那几行",
                fix=f"遇到问题时换成 {TESTED_TEXT}，或者等本插件更新", where=W(i, "astrbot:update"), ref="astrbot:update")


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
                fix="点「创建机器人」，加一个 OneBot v11（aiocqhttp）平台，再让 NapCat 这类协议端用反向 WebSocket 连上来",
                where=W(i, "astrbot:platforms"), ref="astrbot:platforms")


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
                    fix="看协议端（NapCat 这类，在 WebUI 外面）的反向 WebSocket 地址、端口、token 跟这个 aiocqhttp 机器人的配置对不对得上；"
                        "协议端的号登录着没有",
                    where=W(i, "astrbot:platforms"), ref="astrbot:platforms")
    return item("qq.connected", G_QQ, "skip", "QQ 连没连上", now="这一版拿不到 aiocqhttp 的连接表：这一项查不了")


def r_enabled(i):
    gone = _missing(i, "switch", "core.enabled", G_SW, "总开关")
    if gone:
        return gone
    s = _sw(i)
    if s.get("court"):
        return item("core.enabled", G_SW, "ok", "总开关", now="开")
    return item("core.enabled", G_SW, "warn", "总开关关着", now="关：两个庭都不做事（门口不挡人、不立案、不核对、不给模型状态）",
                why="装了等于没装；教训、名单都还留着", fix="要用就打开（面板「体检」页里点「去改」就能打开）", where=W(i, "plugin:court.enabled"),
                ref="plugin:court.enabled")


def r_courts(i):
    s = _sw(i)
    if not s.get("court"):
        return None
    fx = "停用了（交给还开着的原来那个纠错插件）" if s.get("fixup") and s.get("fixup_dup") else _onoff(s.get("fixup"))
    if not s.get("fixup") and not s.get("block"):
        return item("core.courts", G_SW, "warn", "两个庭都关着", now="纠错庭：关 · 拉黑庭：关（只剩冒充核对）",
                    why="有人说它错了不核对、有人越线也不立案", fix="至少打开一个",
                    where=W(i, "plugin:block.enabled"), ref="plugin:block.enabled", refs=("plugin:fixup.enabled",))
    if s.get("block"):
        if not s.get("model_file") and not s.get("admin_file"):
            return item("core.courts", G_SW, "warn", "拉黑庭开着，但谁都立不了案",
                        now=f"「{NAMES['block.model_file']}」「{NAMES['block.admin_file']}」都关着",
                        why="拉黑庭只会照旧挡已经在名单上的人，新案子一个都开不了",
                        fix="打开它", where=W(i, "plugin:block.model_file"), ref="plugin:block.model_file",
                        refs=("plugin:block.admin_file",))
        if s.get("model_file") and not s.get("block_group") and not s.get("block_private") and not s.get("admin_file"):
            return item("core.courts", G_SW, "warn", "模型在哪里都不能立案",
                        now=f"「{NAMES['block.group']}」「{NAMES['block.private']}」都关着",
                        why="回话请求里的立案工具在群聊、私聊都会被拿掉：新案子一个都开不了",
                        fix="至少打开一个", where=W(i, "plugin:block.group"), ref="plugin:block.group", refs=("plugin:block.private",))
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
                    fix=f"搜 {TOOL}，打开它那一行的开关（停用是 AstrBot 记着的，重启、重载插件都不会自己打开）",
                    where=W(i, "astrbot:tools"), ref="astrbot:tools")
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
    chat = "astrbot:agent_runner.config.model.provider_id"
    fix = f"这个模型真能调工具：勾上「工具使用」；不能：换一个能调工具的对话模型（{W(i, chat)}）"
    if d is None or not d.get("id"):
        out.append(item("tool.model", G_TOOL, "skip", "对话模型能不能用工具", now="拿不到默认的对话模型（AstrBot 里还没配对话模型？）"))
    elif lacks_tool(d.get("mods")):
        out.append(item("tool.model", G_TOOL, "error", "对话模型没勾「工具使用」",
                        now=f"默认对话模型「{_s(d.get('id'), 40)}」的模型能力：{mods_text(d.get('mods'))}", why=why, fix=fix,
                        where=W(i, "astrbot:provider.modalities"), ref="astrbot:provider.modalities", refs=(chat,)))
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
                        where=W(i, "astrbot:provider.modalities"), ref="astrbot:provider.modalities", refs=(chat,),
                        scope=str(x.get("scope") or "global")))
    return out


DECISION_WHY = "AstrBot 的决策模型只回是 / 否和选项，写不了这种 JSON，用不上，所以留空时用对话模型"


def _model_item(i, grp, rid, label, use_json, gone_why, empty_fix, first=False, refs=None):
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
                        why=gone_why, fix="重新选一个（面板「体检」页里就能选；下拉里没有就先去「模型提供商」加）",
                        where=W(i, f"plugin:{key}"), ref=f"plugin:{key}")
        return item(rid, G_MODEL, "skip", label, now=f"填的是「{_s(pid, 40)}」；这一版查不了它在不在")
    now = f"「{NAMES[key]}」留空 = 用这个会话的对话模型（往往最贵）"
    cap, full = _i(j.get("chat_cap")), _i(j.get("cap"))
    if cap > 0:  # v0.6.0：上限 -1 = 不限（facts 里给 None / 负数都按不限算，不写「按 -1 次算」）
        now += f"；在用对话模型：每天上限按 {cap} 次算，选个便宜的模型就恢复成 {full if full > 0 else cap} 次"
    # 没另选模型、退到对话模型：提示（十.1），不亮状态条（谁新装都是这样；上限已经按更低的算）
    return item(rid, G_MODEL, "info", f"{label}在用对话模型", now=now,
                why=f"{use_json}；{DECISION_WHY}",
                fix=empty_fix + (f"。开不开思考在 {W(i, refs[0])}" if refs else ""), where=W(i, f"plugin:{key}"), ref=f"plugin:{key}",
                refs=refs, first=first)


def r_judge(i):
    if not _block_live(i):
        return None
    return _model_item(
        i, "block", "model.judge", "法官模型",
        "法官要写带引用的 JSON（cites、判词），对话模型不一定能稳定照格式写，判不成的从轻放过",
        "每个案子都调不通 → 按没判成算：一审 / 二审从轻放过（关了「法官没判成就放过」= 只冷却、不升级）；日志里一案一行「没判成」",
        "选一个能稳定照格式写 JSON 的模型（推荐 DeepSeek V4 Pro 开思考；面板「体检」页里就能选）", first=True,
        refs=("astrbot:provider.custom_body",))


def r_check(i):
    s = _sw(i)
    if not (_fixup_live(i) and s.get("court_enable") and s.get("check")):
        return None
    return _model_item(
        i, "fixup", "model.check", "核对模型",
        "核对要写多个字段的 JSON（真在纠正吗、错没错、对的是什么），每次核对都按对话模型的价钱算",
        "每次核对都调不通（不扣次数）：只立案、不核对（不认错、不记教训）；连着失败 5 次先停 10 分钟",
        "选一个便宜、快、不开思考的模型（面板「体检」页里就能选）")


# v0.5.0（12-01 Mario 定）：「通知谁」没填、AstrBot 的管理员 ID 里没有 QQ 号 —— 两件都是出厂设置，改的是同一处（把自己的 QQ 号加进
# 管理员 ID，通知没填「通知谁」时就发给管理员）：平时并成一条提示（astr.admins）；真出了事才变建议 ——
#   有通知没人收到（unreached.notify > 0）→ 那一条换成「通知发不出去」（notify.to，建议，带「案子、申诉没人收到私聊通知」那条常见问题）；
#   有人私聊发「/法庭 体检」被拒（unreached.deny > 0；别的管理指令被拒在 AstrBot 那一步就挡了，插件看不到）→ 建议。
#   填好以后这一项就是正常；计数在 main.py 收输入时清零
ADMIN_FIX = "把你的 QQ 号加进去（给机器人发 /sid 能看到自己的号）"
ADMIN_SHORT = "把你的 QQ 号加进 AstrBot 的管理员 ID"
NO_CMD = "/法庭、/纠错 这些管理员指令在 QQ 里谁都用不了（WebUI 的聊天页能用）"
NO_NOTE = "案子、申诉没人收到私聊通知：只在面板和 /法庭 案子、/法庭 申诉 里看得到（日志里只记一行是哪一条，不带内容）"


def _unreached(i) -> tuple:
    """(几条通知没人收到, 私聊发「/法庭 体检」被拒了几次)：main.py 存在 state.json 里的数，填好以后清零"""
    u = i.get("unreached") if isinstance(i.get("unreached"), dict) else {}
    return max(0, _i(u.get("notify"))), max(0, _i(u.get("deny")))


def _no_receiver(i) -> bool:
    """拉黑庭开着、「每个案子私聊告诉管理员」开着，「通知谁」和 AstrBot 的管理员 ID 里都没有 QQ 号 → 通知发不出去"""
    n = i.get("notify")
    if not isinstance(n, dict) or not _block_live(i) or not _sw(i).get("notify"):
        return False
    return not _i(n.get("to")) and not _i(n.get("admins"))


def _bad_to(n) -> str:
    bad = _i((n or {}).get("to_bad"))
    return f"「通知谁」里的 {bad} 个都不是 QQ 号（要写纯数字的 QQ 号）" if bad else "「通知谁」也没填 QQ 号"


def r_admins(i):
    gone = _missing(i, "notify", "astr.admins", G_ASTR, "AstrBot 管理员")
    if gone:
        return gone
    n = i.get("notify") if isinstance(i.get("notify"), dict) else {}
    k = _i(n.get("admins"))
    if k:
        return item("astr.admins", G_ASTR, "ok", "AstrBot 管理员", now=f"管理员 ID 里有 {k} 个 QQ 号")
    lost, deny = _unreached(i)
    both = _no_receiver(i)
    if both and lost:  # 通知那一条变成建议、把这件事一起写了（r_notify）
        return None
    if n.get("admins_astrbot") and not _i(n.get("admins_other")):
        now = "管理员 ID 里只有 astrbot（AstrBot 的默认值，不是 QQ 号）"
    elif n.get("admins_astrbot") or _i(n.get("admins_other")):
        now = f"管理员 ID 里有 {int(bool(n.get('admins_astrbot'))) + _i(n.get('admins_other'))} 个，都不是 QQ 号"
    else:
        now = "管理员 ID 是空的"
    why, fix = NO_CMD, ADMIN_FIX
    if both:
        now += f"；{_bad_to(n)}"
        why += f"；{NO_NOTE}"
        fix += "：管理指令和通知就都好了"
    if deny:
        now = f"有人私聊发「/法庭 体检」被拒了 {deny} 次；{now}"
    # AstrBot 的出厂设置（管理员 ID 只有 astrbot）引起的：提示（十.1）；3 步上手第 2 步就是让人把自己的 QQ 号加进去。有人被拒过 → 建议
    # 全新安装最该做的一条（「新手先做」：群里的体检多列的提示先挑它）
    return item("astr.admins", G_ASTR, "warn" if deny else "info", "AstrBot 的管理员 ID 里没有 QQ 号", now=now, why=why, fix=fix,
                where=W(i, "astrbot:admins_id"), ref="astrbot:admins_id", refs=("plugin:block.notify_to",) if both else None,
                short=ADMIN_SHORT if deny else "", first=True)


def r_notify(i):
    if not _block_live(i):
        return None
    gone = _missing(i, "notify", "notify.to", G_NOTE, "通知管理员")
    if gone:
        return gone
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
            now += f"；「通知谁」里有 {bad} 个不是 QQ 号的（不用：要写纯数字的 QQ 号）"
        return item("notify.to", G_NOTE, "ok", "通知管理员", now=now)
    lost, deny = _unreached(i)
    if not lost:  # 出厂设置、还没有通知落空过：跟「AstrBot 的管理员 ID 里没有 QQ 号」并成一条提示（r_admins）
        return None
    now = f"有 {lost} 条通知（案子、申诉这些）没人收到；AstrBot 的管理员 ID 里没有 QQ 号（默认是 astrbot），{_bad_to(n)}"
    if deny:
        now += f"；有人私聊发「/法庭 体检」被拒了 {deny} 次"
    return item("notify.to", G_NOTE, "warn", "通知发不出去：没有能私聊的 QQ 号", now=now,
                why=f"{NO_NOTE}；申诉的人收到的回执是「已记下，管理员在面板和 /法庭 申诉 里能看到」；{NO_CMD}",
                fix="把你的 QQ 号加进去（给机器人发 /sid 能看到自己的号）：通知和管理指令就都好了；"
                    f"只想收通知、不给管理权限 → 填「通知谁」（{W(i, 'plugin:block.notify_to')}）",
                where=W(i, "astrbot:admins_id"), ref="astrbot:admins_id", refs=("plugin:block.notify_to",), short=ADMIN_SHORT)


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
                        where=W(i, "plugin:block.friend_mode"), ref="plugin:block.friend_mode"))
    if wm == "auto":
        out.append(item("block.wipe_mode", G_BLOCK, "warn", "判删除以后会真清他的数据", now=f"「{NAMES['block.wipe_mode']}」是「真清」",
                        why="不可逆：本插件里他的教训、记录，还有装了的兄弟插件里他的数据一起清掉，清了回不来",
                        fix="先选「只提醒」看几天（私聊告诉你本来会清谁），确认没误判再打开",
                        where=W(i, "plugin:block.wipe_mode"), ref="plugin:block.wipe_mode"))
    if out:
        return out
    return item("block.irreversible", G_BLOCK, "ok", "删好友 / 清数据",
                now=f"删好友：{FRIEND.get(fm, fm)} · 清数据：{WIPE.get(wm, wm)}（判删除以后的永久不理照做）")


WEB_HOW = {"get_builtin_tool": "4.29.4 的 get_builtin_tool", "class:4.30": "4.30 的内置搜索工具类",
           "class:4.29": "4.29.4 老位置的内置搜索工具类"}


def _lim_text(lim) -> str:
    """每天上限 → 给人看的字（v0.6.0）：None / 负数 = 不限（面板填 -1，main.py 的 facts 里换成 None）；
    0 写「上限 0」；正数照写。体检的文案里绝不出现 None / -1"""
    if lim is None or _i(lim) < 0:
        return "不限"
    return f"上限 {_i(lim)}"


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
                    fix="选一家服务商、填 key（要先打开「启用网页搜索」才看得到；填好以后可以再关掉：本插件不看它，开着对话模型自己也会去搜）",
                    where=W(i, "astrbot:provider_settings.websearch_provider"), ref="astrbot:provider_settings.websearch_provider")
    if not w.get("tool"):
        return item("fixup.web", G_FIX, "warn", "这一版 AstrBot 拿不到内置搜索工具",
                    now=f"选的是 {_s(w.get('prov'), 20)}；{_s(w.get('how') or '找不到内置搜索工具', 40)}",
                    why="核对照常，只是不上网查（不计次、不花搜索的钱）",
                    fix=f"换成测过的 AstrBot（{TESTED_TEXT}），或者先关掉这一项",
                    where=W(i, "plugin:fixup.web_check"), ref="plugin:fixup.web_check")
    return item("fixup.web", G_FIX, "ok", "核对时上网查",
                now=f"开着：用 {_s(w.get('prov'), 20)}（取工具走 {how}）· 今天查了 {_i(w.get('today'))} 次（{_lim_text(w.get('limit'))}）")


def r_streaming(i):
    gone = _missing(i, "stream", "astr.streaming", G_ASTR, "「流式输出」")
    if gone:
        return gone
    st = i.get("stream") if isinstance(i.get("stream"), dict) else {}
    if not st.get("on"):
        return item("astr.streaming", G_ASTR, "ok", "「流式输出」",
                    now="开着，但「不支持流式回复的平台」选了「关闭流式回复」：QQ 上按普通的一次发" if st.get("raw") else "关着")
    # 已经照顾到了、不用改：提示（十.1），不亮状态条
    return item("astr.streaming", G_ASTR, "info", "「流式输出」开着（已照顾到）", now="开（QQ 上按「实时分段回复」边生成边发）",
                why="已经照顾到了：「它说了什么」改在一轮结束时按模型的原文记（可能跟分段发出去的不完全一样，卷宗里那一行标着"
                    "「流式，可能没全发出去」）；要只发数字的那一轮自动关掉流式",
                fix="不用改；想记得一字不差就关掉，或者把「不支持流式回复的平台」选成「关闭流式回复」",
                where=W(i, "astrbot:provider_settings.streaming_response"), ref="astrbot:provider_settings.streaming_response",
                refs=("astrbot:provider_settings.unsupported_streaming_strategy",))


SESSION_HOW = {
    "blacklist": "4.30 会话覆盖：这个会话被拉黑了", "disabled_plugins": "这个会话的配置里关了本插件",
    "plugin_set": "这个会话的配置没启用本插件", "provider_settings.enable": "这个会话关了 AI（不叫模型）",
    "session_service_config": "4.29.4「自定义规则」", "session_plugin_config": "4.29.4「自定义规则」：这个会话里关了本插件",
    "whitelist": "这个会话不在 AstrBot 的白名单里",
}
# fishkit session_allows 给的依据 → 去哪改回来（ref）：拉黑 / 白名单在「访问控制」，按会话关的在 4.29.4「自定义规则」/ 4.30 会话映射
SESSION_REF = {
    "blacklist": "astrbot:platform_settings.id_blacklist", "whitelist": "astrbot:platform_settings.id_whitelist",
    "disabled_plugins": "astrbot:session.plugins", "session_plugin_config": "astrbot:session.plugins",
    "plugin_set": "astrbot:plugin_set", "provider_settings.enable": "astrbot:session.llm",
    "session_service_config": "astrbot:session",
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
        ref = SESSION_REF.get(str(x.get("how") or ""), "astrbot:session")
        # 是用户自己在 AstrBot 里关的、本插件也照着不管了：提示（十.1）
        out.append(item(f"core.sessions.{n}", G_SW, "info", f"{wh}：{_s(x.get('why') or '这个会话关了', 24)}",
                        now=(how + "；" if how else "") + _s(x.get("why") or "", 40),
                        why="这个会话里法庭不管（不立案、不核对、不给模型状态；已经在名单上的人照旧挡）；是你在 AstrBot 里关的就不用管",
                        fix="要它管就改回来", where=W(i, ref), ref=ref, scope=str(x.get("scope") or "global")))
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
        # v0.6.0：limit 明确给 None（或者负数）= 不限 → 不报「用完」，也不报「每天最多 0 次」；
        # facts 里没这个键的（老版本）照旧当 0（有事还是报得出来）
        unlim = (u.get("limit") is None and "limit" in u) or lim < 0
        brk = _f(u.get("brk"), 0.0)
        cap = f"plugin:{key}" if key else ""
        after = _s(u.get("after") or "", 80)
        if brk > now:
            # 连续失败：叫人看那个模型（「去改」指到模型那一项，不指每天上限：上限调大了也是失败）
            mref = USE_MODEL.get(use, cap)
            out.append(item(f"cost.{suf}", G_COST, "warn", f"「{use}」连续失败，先停一会儿", now=f"先停到 {_hm(brk)}（10 分钟，到点自动恢复）",
                            why=f"这段时间{after or '不调模型'}", fix="到点自动恢复；一直这样就看那个模型能不能调通（面板「体检」页「模型」那几项）",
                            where=W(i, mref) if mref else "", ref=mref, refs=(cap,) if cap and cap != mref else None,
                            short="看那个模型能不能调通"))
        elif not unlim and lim <= 0 and u.get("need"):
            out.append(item(f"cost.{suf}", G_COST, "warn", f"「{use}」每天最多 0 次", now=f"「{NAMES.get(key, key)}」填的 0",
                            why=after, fix="填一个大于 0 的数（不想限次数就填 -1；面板「体检」页里就能改）",
                            where=W(i, cap) if cap else "", ref=cap))
        elif not unlim and lim > 0 and calls >= lim:  # 照设定在走、第二天自己清零：提示（十.1）
            out.append(item(f"cost.{suf}", G_COST, "info", f"今天「{use}」的次数用完了", now=f"今天 {calls} 次（上限 {lim}）",
                            why=after, fix="明天自动恢复；常常不够就调大，不想限次数就填 -1", where=W(i, cap) if cap else "", ref=cap))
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
                    fix=f"修好 block.json、删掉它，或者换成 backups/ 里前几天的备份，再重载插件（{W(i, 'card:reload')}）",
                    where=STORE_WHERE.replace("/（", "/block.json（"), ref="card:reload")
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
                    fix=f"多半被杀毒 / 同步盘 / 备份软件占着：把插件数据目录加进它们的白名单，再重载插件（{W(i, 'card:reload')}）",
                    where=STORE_WHERE, ref="card:reload")
    return item("store.files", G_STORE, "ok", "别的存档", now=f"{'、'.join(_s(f.get('name'), 30) for f in fs)} 能读能写"
                + f" · 最近一次写盘 {ago_text(last, i.get('now'))}"
                + (f" · 有 {nb} 份以前读坏的存档改名成 .broken 留着" if nb else ""))


def r_tz(i):
    gone = _missing(i, "tz", "tz.clock", G_TZ, "时区")
    if gone:
        return gone
    t = i.get("tz") if isinstance(i.get("tz"), dict) else {}
    doc = _s(t.get("doctor") or "", 120)
    name = str(t.get("name") or "").strip()
    if doc and (not name or name.lower() in SAME_AS_BEIJING):
        # 时区就是北京时间那几个（或者 AstrBot 没配）、只是机器上没装时区数据：按北京时间算，结果一样 → 提示（十.1）
        return item("tz.clock", G_TZ, "info", "时区按北京时间算", now=doc,
                    why="按北京时间算跟这个时区一样，「到几点自动恢复」、每日计数切天不会错；只是换别的时区之前得先装上时区数据",
                    fix=f"不用改；要换时区先给 AstrBot 装上 tzdata（{W(i, 'astrbot:pip')}）", where=W(i, "astrbot:timezone"),
                    ref="astrbot:timezone", refs=("astrbot:pip",))
    if doc:
        return item("tz.clock", G_TZ, "warn", "时区", now=doc, why="私聊通知里「到几点自动恢复」、每日计数切天、夜里不打扰按这个算",
                    fix=f"填 IANA 时区名（比如 Asia/Shanghai）；Windows 上认不出就装 tzdata（{W(i, 'astrbot:pip')}）",
                    where=W(i, "astrbot:timezone"), ref="astrbot:timezone", refs=("astrbot:pip",))
    return item("tz.clock", G_TZ, "ok", "时区", now=f"按{_s(t.get('label') or '?', 24)}算（跟 AstrBot 的「时区」）")


def r_clamp(i):
    gone = _missing(i, "clamped", "conf.clamp", G_CONF, "数字项")
    if gone:
        return gone
    # 十一.1：不在配置页显示的（价格三项）不叫人改 —— 越界的照样按边上的数算，只是不报
    xs = [x for x in i.get("clamped") or [] if isinstance(x, dict) and not hidden(str(x.get("key") or ""))]
    if not xs:
        return item("conf.clamp", G_CONF, "ok", "数字项", now="都在能用的范围里")
    parts = [f"「{_s(x.get('desc') or x.get('name') or x.get('key'), 30)}」填的 {_num(x.get('value'))} → 按 {_num(x.get('used'))} 算"
             f"（能用的是 {_num(x.get('lo'))}～{_num(x.get('hi'))}）" for x in xs[:4]]
    k = str(xs[0].get("key") or "")
    known = k in NAMES
    refs = [f"plugin:{str(x.get('key'))}" for x in xs[1:4] if str(x.get("key") or "") in NAMES]
    return item("conf.clamp", G_CONF, "warn", f"有 {len(xs)} 个数字项不能原样用", now="；".join(parts) + ("……" if len(xs) > 4 else ""),
                why="AstrBot 保存配置时不查范围：越界的按边上的数算（日志里也说过一次）", fix="改成范围里的数",
                where=W(i, f"plugin:{k}") if known else "", ref=f"plugin:{k}" if known else "", refs=refs)


def _caps_missing(i, key, iid, title):
    c = i.get("caps") if isinstance(i.get("caps"), dict) else {}
    if key in c:
        return None
    return item(iid, G_CAPS, "skip", title, now="这一项查不了：这一版拿不到要看的东西")


def r_temp(i):
    gone = _caps_missing(i, "temp_part", "caps.temp_part", "给模型的状态只放这一轮")
    if gone:
        return gone
    c = i.get("caps") if isinstance(i.get("caps"), dict) else {}
    if c.get("temp_part"):
        return item("caps.temp_part", G_CAPS, "ok", "给模型的状态只放这一轮", now="有「本轮临时段」：给模型的状态不进对话记录")
    # AstrBot 太老缺接口（不是用户配错了）：提示（十.1）
    return item("caps.temp_part", G_CAPS, "info", "这个 AstrBot 不能把核对结果、教训告诉模型",
                now="这一版 AstrBot 没有「本轮临时段」（TextPart）",
                why="核对结果、教训、冒充核对、拉黑庭判完给模型的那一行都加不进请求（只放本轮临时段，拿不到就不加）；立案、门口挡人照常",
                fix=f"换成测过的 AstrBot（{TESTED_TEXT}）", where=W(i, "astrbot:update"), ref="astrbot:update")


def r_web_api(i):
    gone = _caps_missing(i, "web_api", "caps.web_api", "面板")
    if gone:
        return gone
    c = i.get("caps") if isinstance(i.get("caps"), dict) else {}
    if c.get("web_api") and i.get("panel") is not False:
        return item("caps.web_api", G_CAPS, "ok", "面板能用", now=fk.panel_where(NAME, plugin=PLUGIN)["text"])
    if c.get("web_api"):
        return item("caps.web_api", G_CAPS, "warn", "面板没注册上", now="这一版 AstrBot 有插件页面的接口，但注册面板接口没成",
                    why="面板打不开（指令照常）",
                    fix=f"重载插件（{W(i, 'card:reload')}）；还不行看日志（{W(i, 'astrbot:logs')}）里注册接口那几行",
                    where=W(i, "card:reload"), ref="card:reload", refs=("astrbot:logs",))
    # AstrBot 太老缺接口：提示（十.1）
    return item("caps.web_api", G_CAPS, "info", "这个 AstrBot 上面板用不了", now="这一版 AstrBot 没有插件页面的接口（astrbot.api.web）",
                why="面板打不开（指令照常）", fix=f"换成测过的 AstrBot（{TESTED_TEXT}）", where=W(i, "astrbot:update"), ref="astrbot:update")


def r_steering(i):
    c = i.get("caps") if isinstance(i.get("caps"), dict) else {}
    m = str(c.get("steering") or "")
    if m == "same_sender":
        return item("caps.steering", G_CAPS, "ok", "正在回时插进来的话", now="4.29.4：只并同一个人的话 → 止损中的人在叫模型之前挡")
    if m == "any_sender":
        return item("caps.steering", G_CAPS, "ok", "正在回时插进来的话",
                    now="4.30：同一个会话里谁的话都可能并进正在回的那一轮 → 止损中的人在消息一进来时就挡（只挡叫模型）")
    return item("caps.steering", G_CAPS, "skip", "正在回时插进来的话", now="认不出这一版的规则：照两版都挡（一进来 + 叫模型之前）")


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


def r_memory(i):
    """记忆联动（跟 LivingMemory 联动，contract §6）：配置关着 → 提示；没装 LM → 提示（全新安装不能让体检变黄）；
    连上 → 正常；LM 在但出错 / 暂停中 → 建议（now 写打码过的原因，去哪改指到 plugin:memory.enabled）。
    facts["memory"] 由 main.py 收：{enabled, installed, status: off/missing/ready/error, text: 打码的一句话, n: 已同步条数}"""
    m = i.get("memory")
    if not isinstance(m, dict):
        return _missing(i, "memory", "memory.link", G_MEM, "记忆联动")
    status = str(m.get("status") or "").strip().lower()
    if m.get("enabled") is False or status == "off":
        return item("memory.link", G_MEM, "info", "记忆联动关着", now="法庭不往外同步记忆（照常判案、拦人）",
                    fix="想跟 LivingMemory 联动就打开", where=W(i, "plugin:memory.enabled"), ref="plugin:memory.enabled")
    if status == "ready":
        return item("memory.link", G_MEM, "ok", "记忆联动",
                    now=f"已连上 LivingMemory（已同步 {fk.fmt_count(_i(m.get('n')))} 条）")
    if status == "error":
        return item("memory.link", G_MEM, "warn", "记忆联动没同步成",
                    now=_s(m.get("text") or "", 120) or "LivingMemory 那边没同步成",
                    why="名单、教训还在法庭里（判案、拦人照常），只是还没同步到它的记忆",
                    fix="看面板「记忆联动」页；连续失败先停一会儿，到点自动再试；也可以关掉这一项",
                    where=W(i, "plugin:memory.enabled"), ref="plugin:memory.enabled")
    # missing：没装 LM（或者还没认出来）
    return item("memory.link", G_MEM, "info", "没装 LivingMemory", now="法庭照常工作，只是不往外同步记忆",
                why="它是另装的一个插件，联动的记忆归它管；法庭这边不装也能判案、拦人",
                fix="想用就在插件市场装 LivingMemory，并在它那边配好模型；装好后面板「记忆联动」页会变成已连上",
                where=W(i, "astrbot:plugins"), ref="astrbot:plugins")


def _peer_now(r, peers):
    p = peers.get(r.get("id")) if isinstance(peers, dict) else None
    ver = _s((p or {}).get("ver") or "", 16)
    head = f"装了并开着{'（v' + ver.lstrip('vV') + '）' if ver else ''}"
    api = (p or {}).get("api")
    if api is False:
        head += "；它没有法庭要用的公开方法（版本太老？）→ 这一块退回旧做法"
    return head


def r_yields(i):
    """同类插件（core/yields.py）：只列装了并启用的（十.1）；「认得 N 个、装了 M 个」由 report 放进 report["peers"]"""
    tools = [str(t) for t in i.get("tools_on") or []]
    if not isinstance(i.get("stars"), dict) and not tools:
        return item("yield.none", G_YIELD, "skip", "同类插件", now="这一项查不了：拿不到装了哪些插件")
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
            # 去它的配置弹窗关（认得出它的插件目录名就给直达地址：peer:<目录名>/项名；认不出 → 插件页）
            dname = str(r.get("hit_name") or "")
            ref = f"peer:{dname}/{r.get('item')}" if dname.startswith("astrbot_plugin_") and r.get("item") else "astrbot:plugins"
            out.append(item(f"yield.{rid}", G_YIELD, "warn", f"「{r.get('name')}」能让模型直接拉黑", now=now,
                            why=f"{r.get('why')}；它{yl.BYPASS}", fix=r.get("fix"), where=W(i, ref), ref=ref))
            continue
        lv = r.get("level") if r.get("level") in ("warn", "info") else "ok"  # info：已经自动停用了重叠的那块（十.1）
        out.append(item(f"yield.{rid}", G_YIELD, lv, str(r.get("name")),
                        now=f"{_peer_now(r, peers)}：{r.get('what')}", why=r.get("why") if lv != "ok" else "",
                        fix=r.get("fix") if lv != "ok" else "", where=W(i, "astrbot:plugins") if lv != "ok" else "",
                        ref="astrbot:plugins" if lv != "ok" else ""))
    for t in yl.stray_tools(tools, rows):
        out.append(item(f"yield.tool.{t}", G_YIELD, "warn", f"模型手里有直接拉黑的工具 {t}",
                        now=f"AstrBot 函数工具表里 {t} 开着（不知道是哪个插件给的）", why=f"这个工具{yl.BYPASS}",
                        fix=f"找到给这个工具的插件，关掉它的拉黑功能；或者搜 {t}、关掉它那一行的开关。法庭这边不用改",
                        where=W(i, "astrbot:tools"), ref="astrbot:tools"))
    # 一个都没装：不写「没装…」那一行（面板「体检」页最后一行「同类插件：认得 N 个，现在装了 0 个」就是它）
    if not i.get("tools_known", True):
        out.append(item("yield.tools", G_YIELD, "skip", "模型手里的工具", now="拿不到 AstrBot 的函数工具表：只按插件名查了"))
    return out


def peers_of(i):
    """面板「体检」页最后那行「同类插件：认得 N 个，现在装了 M 个」→ {"known": [名字], "installed": [名字]}；拿不到插件列表 → None。
    contract §6：认得的名单里也有 LivingMemory（装了并开着 → 也计进「现在装了」，看 facts["memory"] 的 installed）"""
    i = i if isinstance(i, dict) else {}
    st = i.get("stars")
    if not isinstance(st, dict):
        return None
    hit = {str(r.get("id")) for r in yl.match(st.get("names") or [], [str(t) for t in i.get("tools_on") or []])}
    known = [str(r["name"]) for r in yl.YIELDS] + [LM_PEER]
    installed = [str(r["name"]) for r in yl.YIELDS if r["id"] in hit]
    mem = i.get("memory")
    if isinstance(mem, dict) and mem.get("installed"):
        installed.append(LM_PEER)
    return {"known": known, "installed": installed}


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


def r_holds(i):
    """面板「这一阵」设的临时设置（先不立案 / 先别核对，到点自己恢复）：有才写一条提示（全新安装没有，体检不变）"""
    h = i.get("holds") if isinstance(i.get("holds"), dict) else {}
    n = _i(h.get("n"))
    if n <= 0:
        return None
    return item("holds.now", G_HOLD, "info", "这一阵有临时设置（到点自己恢复）", now=_s(h.get("text") or f"临时 {n} 条", 120),
                why="面板「这一阵」设的：到点自己恢复、重启照算；这段时间不立案 / 不核对的那几处照这个来",
                fix="不用改；要提前撤销点面板「这一阵」里的「撤销」", where=W(i, "panel:"), ref="panel:")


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
    ("yield.rows", G_YIELD, "同类插件", r_yields),
    ("memory.link", G_MEM, "记忆联动", r_memory),
    ("today.counts", G_TODAY, "今天", r_today),
    ("holds.now", G_HOLD, "这一阵", r_holds),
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
    """{"error", "warn", "info", "ok", "skip"} 各几项（跟 fishkit.check_counts 一样）"""
    return fk.check_counts(items)


def report(inp, rules=None, now=None) -> dict:
    """体检结果（三.2 的结构，加十.1 的 info、faq、peers）：项按 要处理 → 建议 → 提示 → 正常 → 查不了 排（同一级按规则的顺序）；
    要处理 / 建议的项能对上 README「常见问题」那一条的，带上 faq"""
    inp = inp if isinstance(inp, dict) else {}
    now = time.time() if now is None else float(now)
    items = run_all(inp, rules)
    items.sort(key=lambda x: ORDER.get(x["status"], 9))
    for x in items:
        q = faq_for(x)
        if q:
            x["faq"] = q
    rep = {
        "plugin": PLUGIN, "name": NAME, "version": f"v{_s(inp.get('version') or '?', 16)}",
        "astrbot": _s(inp.get("astrbot") or "", 24), "at": int(now), "summary": summarize(items), "items": items,
        "panel": bool(inp.get("panel")),
    }
    rep["headline"] = headline(rep)  # 一句话状态（面板最上面那句，跟 /法庭 体检第一行同一个规则）
    try:
        pe = peers_of(inp)
    except Exception:  # noqa: BLE001  同类插件表读不出：不写这一行
        pe = None
    if pe is not None:
        rep["peers"] = pe
    return rep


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


def headline(rep, scope=None) -> str:
    """一句话状态（面板最上面、/法庭 体检第一行同一句；fishkit.check_headline）：「正常」/「有 1 件事要处理：… → …」"""
    items = visible((rep or {}).get("items") or [], scope)
    return fk.check_headline(fk.check_counts(items), items)


def status_line(rep, scope=None) -> str:
    """/法庭（看状态）第一行（fishkit.check_status_line）：「体检：正常」/「体检：有 1 件事要处理、2 条建议（发 /法庭 体检 看）」。
    按谁在看算：群里 = 全局项 + 本群的"""
    return fk.check_status_line(fk.check_counts(visible((rep or {}).get("items") or [], scope)), CMD)


def fix_text(x) -> str:
    """「改：」那一句：去哪改 → 怎么改（跟 fishkit.check_fix_text 一样）"""
    return fk.check_fix_text(x)


def problems(items) -> list:
    """要处理和建议（要处理在前，同一级按原来的顺序）：聊天、状态条只列这两级"""
    return [x for x in fk.check_sort(items) if fk.check_level(x) in ("error", "warn")]


def chat_text(rep, scope=None, limit=None) -> str:
    """聊天里回的那段（十.1、十一.2，fishkit.check_chat）：要处理 / 建议照列（要处理在前），群里（scope 是 group:…）最多 CHAT_MAX 条、
    私聊（AstrBot 管理员看全部）PRIVATE_MAX 条，多的「还有 N 条，去面板「体检」页看」；再加最要紧的 TIPS 条提示（first 的「新手先做」在前）；
    倒数第二行「只读，没改任何设置；要改的请 AstrBot 管理员在 WebUI 里改。」，最后一行写面板在哪（这一版没有面板时不写）"""
    rep = rep or {}
    if limit is None:
        limit = PRIVATE_MAX if scope is None else CHAT_MAX
    items = visible(rep.get("items") or [], scope)
    return fk.check_chat(dict(rep, items=items), limit=limit, name=str(rep.get("name") or NAME), panel=bool(rep.get("panel")),
                         tips=TIPS, panel_at=fk.panel_where(NAME, plugin=PLUGIN)["text"])


def log_lines(rep, why="") -> list:
    """日志（开机那两次、每天那一次）：fishkit.check_log —— 只写要处理和建议（一条一行，提示不写成警告），外加一行汇总 →
    [(级别, 字)]：问题行打 warning、汇总打 info。不带「出错」两个字（e2e 把带「[法庭]」又带「出错了」的行当成兜住的异常）"""
    lines = fk.check_log(rep or {}, cmd=CMD, why=why)
    return [("warning", x) for x in lines[:-1]] + [("info", lines[-1])]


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


# ───────── 四 常见问题表（症状 → 先看什么 → 改哪项 → 一两句怎么办）─────────
# fix：(ref, 怎么改) 的几对 —— 去哪改用 fk.where_text 现拼（README 不知道用户是哪版 AstrBot：astrbot=""，两版不一样的两版都写；
#   ref 空 = 只有一句话）；refs 从 fix 里收（单测对：plugin: 引用在配置表里真有）
# a：体检里那一项（要处理 / 建议）下面跟的那条常见问题后面那一两句（十.1 的 faq.a）
TROUBLES = (
    {"id": "no_case", "symptom": "装了没反应：一个案子都没有（有人越线了也没立案）",
     "look": "发 /法庭 体检，看「立案工具」「对话模型能不能用工具」「两个庭的开关」这几项；面板「拉黑庭」页「立案记录」里没立成的写着原因；"
             "拿 AstrBot 管理员的号测不会立案（管理员不会被立案），换个小号试",
     "fix": (("astrbot:tools", f"立案工具被停用了：搜 {TOOL}，打开它那一行的开关"),
             ("astrbot:provider.modalities", "对话模型没勾：勾上「工具使用」"),
             ("plugin:block.model_file", "关了 → 打开")),
     "a": "多半是立案工具被停用了、对话模型没勾「工具使用」或者拉黑庭的立案开关关了：照这一条改；自己测立案要用小号。"},
    {"id": "no_notice", "symptom": "案子、申诉没人收到私聊通知",
     "look": "体检「通知管理员」「AstrBot 管理员」「QQ 已连上」这几项",
     "fix": (("astrbot:admins_id", "把你的 QQ 号加进去（AstrBot 默认是 astrbot，不是 QQ 号；管理指令也靠它）"),
             ("plugin:block.notify_to", "只想收通知、不给管理权限：填你的 QQ 号")),
     "a": "「通知谁」填你的 QQ 号，或者把你的 QQ 号加进 AstrBot 的「管理员 ID」；QQ 没连上的话先把 QQ 连上。"},
    # 文档阶段加的（court-14 复核列的「他为什么没收到通知」）：判决那条私聊多半只有好友收得到
    {"id": "told_none", "symptom": "被罚的人说没收到法庭的私聊通知",
     "look": "日志里那个案子有没有「结果没发出去（可能不是好友…）」：不是机器人好友的人，私聊多半发不出去",
     "fix": (("", "不用改：他下次私聊机器人时会补发"),
             ("plugin:block.group_hint", "想在群里提示他一次 → 打开（群里的人会知道他被暂停了）"),
             ("plugin:block.tell_user", "关了 → 打开")),
     "a": "不是机器人好友的人私聊多半发不出去：他下次私聊机器人时会补发。"},
    {"id": "all_released", "symptom": "案子全是「法官没判成 → 放过」",
     "look": "体检「法官模型」「花费」两项；日志里「没判成」那几行写着原因",
     "fix": (("plugin:block.judge_provider_id", "法官模型找不到 → 重新选（面板「体检」页里就能选）"),
             ("plugin:block.judge_daily_max", "今天的次数用完 / 连续失败先停了 → 调大，或者先看那个模型能不能调通")),
     "a": "法官模型找不到、调不通，或者今天的次数用完了：重新选法官模型，或者调大「法官每天最多调几次模型」。"},
    {"id": "no_admin_cmd", "symptom": "发 /法庭、/纠错 没反应，或者说权限不够",
     "look": "体检「AstrBot 管理员」那一项（群主、群管理员在本群也能发 /法庭 体检）",
     "fix": (("astrbot:admins_id", "把你的 QQ 号加进去（给机器人发 /sid 能看到自己的号）"),),
     "a": "把你的 QQ 号加进 AstrBot 的「管理员 ID」（给机器人发 /sid 能看到自己的号）。"},
    {"id": "no_check", "symptom": "有人说它说错了，它不认、也没核对",
     "look": "发 /纠错 看今天立了几案、核对了几次；体检「核对模型」「花费」两项；面板「这一阵」里有没有设「先别核对」",
     "fix": (("plugin:fixup.judge_provider_id", "选一个能用的模型（面板「体检」页里就能选）"),
             ("plugin:fixup.check", "关了 → 打开")),
     "a": "「核对用哪个模型」选一个能用的模型；今天核对的次数用完或者连续失败先停了的，明天 / 到点自己恢复。"},
    {"id": "fixup_idle", "symptom": "纠错庭什么都不做",
     "look": "体检「两个庭的开关」「同类插件」：原来的「大肥鱼 · 纠错」是不是也开着",
     "fix": (("astrbot:plugins", "原来的纠错插件：关掉它卡片右上的开关或者卸载，再重载法庭"),
             ("plugin:fixup.enabled", "被关了 → 打开")),
     "a": "原来的「大肥鱼 · 纠错」还开着时纠错庭自动停用：停用它再重载法庭。"},
    {"id": "bypassed", "symptom": "有人被拉黑了，法庭的名单里却没有他",
     "look": "体检「同类插件」里有没有黄的：增强模式、礼貌性沉默、告状机这类插件会让模型不经过法庭直接拉黑",
     "fix": (("", "去那个插件里关掉它的拉黑功能（体检那一项写着去哪关）；法庭这边不用改"),),
     "a": "去那个插件里关掉它的拉黑功能；法庭这边不用改。"},
    {"id": "web_off", "symptom": "开了「核对时上网查」，核对时没上网查",
     "look": "体检「核对时上网查」那一项；/纠错 状态里那一行",
     "fix": (("astrbot:provider_settings.websearch_provider", "选一家、填 key（要先打开「启用网页搜索」才看得到；填好可以再关掉，本插件不看它）"),
             ("plugin:fixup.web_check", "确认开着")),
     "a": "在 AstrBot 的网页搜索里选一家服务商、填 key（本插件不看网页搜索总开关）。"},
    {"id": "wrong_time", "symptom": "通知里「到几点自动恢复」的时间不对",
     "look": "体检「时区」那一项",
     "fix": (("astrbot:timezone", "填 IANA 时区名（比如 Asia/Shanghai）"), ("astrbot:pip", "认不出就装 tzdata")),
     "a": "AstrBot「系统设置」里的「时区」写 IANA 时区名（比如 Asia/Shanghai）；认不出就装 tzdata。"},
    {"id": "read_only", "symptom": "拉黑庭不立案，状态里写着「存档读坏了」",
     "look": "体检「拉黑庭的存档」那一项",
     "fix": (("", "修好 block.json、删掉它，或者换成 backups/ 里前几天的备份（原文件法庭一个字都没动）"),
             ("card:reload", "再重载插件")),
     "a": "修好或删掉 block.json（或换成 backups/ 里的备份），再重载插件。"},
    {"id": "masked_log", "symptom": "日志里的人写成「人#xxxx」，看不出是谁",
     "look": "这是故意的：日志、群里的回复都打码",
     "fix": (("plugin:court.debug_raw", "排障时打开（30 分钟后自动回到打码）"),),
     "a": "故意打的码；排障时打开「排障：日志里显示原号」，30 分钟后自动回到打码。"},
    {"id": "other", "symptom": "别的问题",
     "look": "发 /法庭 体检（只读、不花钱、不改设置）；群主、群管理员在本群也能发；面板「体检」页能看全部（每条带「去改」）",
     "fix": (("", "照体检每一条写的「改」去改；还不行，带上 /法庭 体检 的回复去反馈"),),
     "a": "发 /法庭 体检，按它说的改。"},
)
for _e in TROUBLES:  # refs：这一行提到的配置项（单测对）
    _e["refs"] = tuple(r for r, _ in _e["fix"] if r)


# README「常见问题」放哪几行（统一做法六.1：4～8 行，第一行「装了没反应」、最后一行指向体检）；
# 别的几行（不常见的）在 docs/详细说明.md「已知限制」后面那张表里（tests/test_docs.py 对一字不差）
FAQ_IDS = ("no_case", "no_notice", "told_none", "all_released", "no_admin_cmd", "no_check", "masked_log", "other")
# 体检哪一项（id，或者「id.」开头的一串）下面带哪条常见问题：只给 error / warn 配（十.1），只配 README 里有的那几行（单测核）
FAQ_OF = (
    ("core.enabled", "no_case"), ("core.courts", "no_case"), ("tool.active", "no_case"), ("tool.model", "no_case"),
    ("qq.platform", "no_notice"), ("qq.connected", "no_notice"), ("notify.to", "no_notice"),
    ("astr.admins", "no_admin_cmd"),
    ("model.judge", "all_released"), ("cost.judge", "all_released"),
    ("model.check", "no_check"), ("cost.check", "no_check"),
)


def faq_for(x):
    """这一项（要处理 / 建议）下面跟的那条常见问题 → {"q": 症状（README 里一字不差）, "a": 一两句怎么办}；没有 → None"""
    if fk.check_level(x) not in ("error", "warn"):
        return None
    iid = str((x or {}).get("id") or "")
    for pre, fid in FAQ_OF:
        if iid == pre or iid.startswith(pre + "."):
            e = next((e for e in TROUBLES if e["id"] == fid), None)
            if e:
                return {"q": e["symptom"], "a": e["a"]}
    return None


def troubles() -> list:
    """常见问题表（拷贝）：README、docs 用"""
    return [dict(x) for x in TROUBLES]


def faq_more_ids() -> tuple:
    """常见问题里不在 README 的那几行（按表的顺序；放在 docs/详细说明.md）"""
    return tuple(x["id"] for x in TROUBLES if x["id"] not in FAQ_IDS)


def faq_markdown(ids=None) -> str:
    """README「常见问题」：一行一个症状（跟体检里每一项下面那条同一份）。ids 不给 = 整张表；给了 = 只要这几行（按给的顺序，认不出的跳过）"""
    rows = ["| 症状 | 先看什么 | 改哪项 |", "|---|---|---|"]
    if ids is None:
        pick = list(TROUBLES)
    else:
        by = {x["id"]: x for x in TROUBLES}
        pick = [by[i] for i in ids if i in by]
    for x in pick:
        cells = [str(c).replace("|", "\\|") for c in (x["symptom"], x["look"], faq_fix(x))]
        rows.append("| " + " | ".join(cells) + " |")
    return "\n".join(rows)


def faq_fix(x, astrbot="") -> str:
    """常见问题一行的「改哪项」：每一对 (ref, 怎么改) →「去哪改 → 怎么改」，用「；」连起来（去哪改 = fk.where_text；
    astrbot 不给（README）= 两版不一样的两版都写）"""
    out = []
    for ref, how in (x or {}).get("fix") or ():
        w = where_of(ref, astrbot) if ref else ""
        out.append(fk.check_fix_text({"where": w, "fix": how}))
    return "；".join(s for s in out if s) or "按体检说的改"


__all__ = ["report", "run_all", "summarize", "visible", "headline", "status_line", "chat_text", "log_lines", "problems",
           "Throttle", "TROUBLES", "FAQ_IDS", "FAQ_OF", "faq_for", "troubles", "faq_more_ids", "faq_markdown", "faq_fix", "peers_of",
           "where_of", "where_plugin", "where_astr", "ref_name", "hidden", "schema", "item", "lacks_tool", "TIPS",
           "mods_text", "norm_ver", "RULES", "NAMES", "BASIC", "STATUSES", "LABEL", "TESTED", "CHAT_MAX", "PRIVATE_MAX", "CACHE_SEC",
           "CMD_AGE", "CMD_EVERY", "SESSIONS_MAX", "SEEN_MAX", "DENY_TEXT", "DENY_PRIVATE", "deny_private_text", "CMD", "CMD_HINT", "TAG",
           "SECTION", "SECTION_DESC", "SWITCH", "ADV_TIP", "LM_PEER", "G_MEM"]
