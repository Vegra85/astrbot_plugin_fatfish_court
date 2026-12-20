# -*- coding: utf-8 -*-
"""
拉黑庭的流程（不依赖 AstrBot，可以单独测；跟外面打交道的都走 io，测试里换成假的）

照作者自己的机器人 v1.17.13 的流程（11-03 作者批的）做的通用版：
  立案 file：模型调工具 / 管理员用指令 → 先不回他（占位：冷却 hold 秒，hold 至少比法官最多等的久）→ 后台开庭
  一审：放过（马上恢复、什么都不留）/ 冷却（从判完起 cool_hours 小时）
  冷却中：他冲机器人说的话只当证据收（evidence；不回、不进对话记录、不给主模型看）；说完安静 retrial_quiet_sec 秒 → 再审
  再审：删除 / 不动（道歉、问为什么不理他、抱怨被冷落都不算越线；一个案子最多 retrial_max 次）
  冷却到点、没被删 → 冷却过；冷却过的人又被立案 → 直接二审：删除 / 保留（保留 + 核实过 ≥1 句 → 冷却；一句都没有 → 放过）
  法官没判成（没配模型 / 调不通 / 超时 / 格式不对）：一审、二审 → 从轻放过（v0.2.0；fail_release 关掉 = 以前的只冷却、绝不升级）；再审 → 不动
  删除 = 永久不理（真做）+ 删好友（off / shadow 只提醒 / auto 真删）+ 清数据（off / shadow 只提醒 / auto 真清）
        先永久不理 → 再删好友 → 最后清数据；每个 await 之后重查撤销、删数据
  每天上限：开庭 court_daily 个（超了只冷却、不开庭）、删除 delete_daily 个（超了只冷却 / 再审不动）
  永远不删：AstrBot 管理员（不立案）、白名单（也走一审，但冷却中不收证据、不再审、不进二审）
  认 AI 插件认出来的机器人：不立案、不收证据
  通知：每个案子私聊告诉管理员（判词、核实几句、结果）；判完以后他下次找机器人时给模型一行（只写事实）
  重启：审到一半 → 没判成（冷却）、庭审期间被撤销的不冷却；冷却中的证据不丢、接着按规矩再审
v0.2.0（照作者自己的机器人 11-07 ~ 11-08 v1.17.26–30）：
  告诉被告（tell_user）：判了冷却 / 没判成 / 删除 → 私聊他一条系统消息（固定格式、不是机器人说话、不过模型）：法庭介入、原因只给一个词、
    法庭独立判 机器人本人不参与、觉得不对怎么申诉；真删好友之前先发、等几秒再删；没告诉过的人来私聊机器人时补上
  衔接（bridge）：冷却到点 → 告诉他恢复了（暂停期间找过机器人的、会进二审的各加一句；夜里到点的等到点以后再说、他先来找就先说）；
    管理员撤销 → 告诉他（申诉过的写「看过你的申诉」）
  卷宗里穿插机器人回他的话（block_log.note_bot）
v0.3.1（11-10 审查 VP1-2 / VP1-5）：
  只有判决 / 冷却的通知真的发到他手里以后他还继续说的话，才能当加重的依据：占位期间、通知发出去之前说的只当背景
    （案子里标 pre；再审卷宗单列【判决前说的】、不编号、不能引用、不为它开再审）；通知没发出去 → 没有「通知之后」→ 判不到删除
  删除（永久不理 / 删好友）另加门槛：核实过的话前后一共 ≥ delete_min_total 句、分布在 ≥ delete_min_days 天（block_store.delete_lack）；
    不够的只冷却（再审不动 / 二审保留 → 冷却），日志、案子记录、给管理员的那条里写清差在哪
  second 关着：再审也不判删除（配置说明写的「永远不会被判删除」）
v0.4.0（court-12 隐私）：日志（io.log）一律打码 —— 人写成「名字首字*」(人#编码)、原话 / 原因预览 20 字、5 位以上的数换掉；
  私聊发给管理员的（io.notify：案子、再审、申诉、开机收尾、开庭到上限）照旧写名字和 QQ 号（管理员要认人）
v0.4.0（court-C4 / court-23）：日期、钟点（通知里的「到几点恢复」、夜里不打扰、每天上限的「今天」）跟 AstrBot 的时区走（core/clock.py）；
  法官（io.judge）每天有上限、连着失败会熔断（外壳的花费账本）：到了就抛 SpendStop → judge_block 记成没判成 →
  一审 / 二审照 fail_release 从轻放过、再审不动 —— 只会更轻
v0.4.0 批 5（拉黑庭稳健性：court-16 / court-09 / court-C1 / court-C6 / court-10）：
  每天开庭到上限以后：file(…, cap=…) —— "release" 不立案、不冷却（照常回他；tries 记「因为上限没立案」、当天第一次告诉管理员）/
    "cool" 只冷却（老行为）；不传 cap（单测直接调 core、老调法）= 老行为「只冷却」
  file(…, protect=原因)：外壳查到的 QQ 群身份（「是这个群的群主」）—— 跟白名单一样只走一审（最重冷却）、冷却中不收证据、不进二审、
    不会被删除；不传 = 照旧只看 io.protected（白名单）。卷宗里的「在管理员的白名单里」只看白名单（不把群主写成白名单）
  「冷却过」过期（store.cooled_days 天）→ 再被立案走一审；冷却到点的通知里那句提醒原样、后面加一句有效期
  clear_cooled：「清掉」只清「冷却过」（不解除永久不理 / 冷却、不记撤销、不发通知）
  forget(uid, names, by_name=False)：只按 QQ 号删（不并他的历史名片、【刚才那段】只按第三列 QQ 删）；by_name=True 时 skip 里的保留名不算
v0.4.0 批 6（申诉 / 通知闭环：court-05 / court-07 / court-06 / court-01 的回执）：
  appeal 返回多一个 notified（私聊通知到管理员了没有：通知关着 / 没有能私聊的管理员 / 发不出去 = False，why 写「没通知到」）；
    申诉那一条记 sent；外壳按它换回执（appeal_logged_text / appeal_again_logged_text：「已记下，管理员在面板和 /法庭 申诉 里能看到」，
    不再说「已经转给管理员了」）；appeal_tip_text / appeal_again_text 原句一字不改
  self_status：被挡的人发了个空的「/申诉」→ 他现在的情况（冷却到几点 / 永久不理 / 审理中、原因一个词、怎么正确申诉；固定模板，不过模型）
  group_hint（block.group_hint，默认关）：冷却中、这段冷却的私聊通知试过但没发到他手里的人在群里冲机器人说话 → 外壳在群里 @ 他一条
    固定的系统消息（不写原因、不写判词；每段冷却一次、每个群每小时最多 GROUP_HINT_MAX 条；不算「通知发到他手里」：删除门槛照旧只认私聊送达）；
    case_notice 没发出去时记一笔 miss（群里提示只认「试过、没发到」，判完到私聊发出去之间那几秒不抢着在群里说）
  卡片（block.notify_card，默认开）：只附在「删除（一审 / 二审、再审判删除）」和「申诉转发」的管理员通知后面、文字通知发出去了才附：
    后台调 io 上可选的 card(uid, name, items, conv)（没有 = 不发）；items = 核实过的原话（带 mid）/ 申诉人最近冲机器人说的 5 条；
    普通冷却、放过、没判成、撤销了不附。卡片怎么发（按 mid 转原消息 → 被拒用记下的字重建 → 再不行不发）在外壳
v0.4.0 批 7（court-04 按复核缩过：只做两个管理员指令，面板不做）：
  preview（/法庭 卷宗、/法庭 试审 的说明）：现在把他交给拉黑庭会怎样（会不会开庭、一审还是二审 —— 「冷却过」过期的算一审）、
    法官会看到什么（复用 dossier：群号已经是群 A / 群 B）；不调模型
  dry_run（/法庭 试审 确认）：dossier → judge_block → verify → trial_caps（再看保护、每天的删除上限）→「本来会」放过 / 冷却 / 删除。
    法官走 io.judge(…, meta["use"] = 试审)：外壳单独记账（不吃法官的名额）。两个都不落盘：不写 block.json（不立案、不占位、不冷却、
    不记 tries）、不通知、不给模型留话、不算每天开庭次数；真立案会被挡下的（永久不理 / 冷却中 / 审理中 / 管理员 / 认 AI …）不调法官
io 要有：judge(system, text, timeout, meta) / notify(text) / is_friend(uid) / delete_friend(uid) / wipe(uid) /
        is_ai(uid) / is_admin(uid) / protected(uid) / spawn(coro) / log(text)；v0.2.0 可选 tell(uid, text)（私聊他；没有 = 不告诉他）
        v0.4.0 可选 masker（fishkit 的 Masker；没有 = 这次运行临时的一个）、show_raw()（排障显示原号；没有 = 关）
        v0.4.0 批 6 可选 card(uid, name, items, conv)（通知后面的聊天记录卡片；没有 = 不发）—— notify(text) 的签名不变
"""

import asyncio
import re
import time

try:  # 插件里：core 是插件包的子包；单测把 core 当顶层包导入（from core import block_flow），相对导入走不通 → 直接导入
    from .. import fishkit as fk
except ImportError:
    import fishkit as fk

from . import clock as ck
from .block_judge import CLUE_NAMES, STAGE1, STAGE2, STAGE_RE, TAG_OWN, block_input, judge_block, sys_prompt
from .block_log import where_map
from .block_store import EV_MAX, day_of, md
from .spend import USE_DRY

PANEL_AT = fk.panel_where("鱼力max · 法庭", plugin="astrbot_plugin_fatfish_court")["text"]  # 「WebUI 左侧「扩展功能」→「法庭面板」」（十一.6：面板在哪只用这一种写法）


def _where(ref):
    """配置项在哪（私聊给管理员的通知里用：fishkit 1.3.0 的位置表，跟体检同一种写法；读不到配置表就只写键名）"""
    try:
        from .checkup import where_of
        return where_of(ref)
    except Exception:  # noqa: BLE001
        return str(ref or "")

FLOW_DEFAULTS = {
    "enabled": True,
    "retrial": True,  # 冷却中收证据、再审
    "second": True,  # 冷却过的人再被立案 → 二审
    "hold_sec": 180,  # 占位至少几秒（至少按 judge_timeout_sec + 60 算）
    "judge_timeout_sec": 90.0,  # 法官最多等几秒
    "case_msgs": 40,  # 卷宗里最多放他几条话
    "friend_mode": "shadow",  # 删除时删好友：off 不删 / shadow 只私聊提醒管理员「本来会删」/ auto 真删
    "wipe_mode": "shadow",  # 删除时清数据：off 不清 / shadow 只提醒「本来会清」/ auto 真清
    "notify": True,  # 每个案子私聊告诉管理员
    "tell_model": True,  # 判完以后，他下次找机器人时给模型一行（只写事实）
    "appeal": True,  # 申诉
    "appeal_tip": True,  # 申诉的人收到一条系统消息「已转给管理员」（不是机器人说话；v0.2.0 起默认开）
    # v0.2.0（照作者自己的机器人 v1.17.26–30）
    "fail_release": True,  # 法官没判成（调不通 / 超时 / 格式不对）→ 从轻放过；关掉 = 以前的只冷却
    "tell_user": True,  # 判完私聊告诉他（法庭口吻）；真删好友之前先告诉他
    "bridge": True,  # 冷却到点 / 管理员撤销 → 私聊告诉他
    "bridge_night": "0-8",  # 这几个钟点（机器人这边的时间）到点的，等到点以后再说；他先来找机器人就先说；空 = 不等
    "delete_notice_wait": 4.0,  # 真删好友之前发完那条等几秒
    "admin_file": False,  # 管理员能用「/法庭 立案」（默认关：法庭是自动的，管理员只管申诉和撤销）
    "notice_name": "",  # 系统消息里怎么称呼机器人（空 = 「机器人」）
    # v0.4.0 批 6
    "notify_card": True,  # 判删除、转申诉的管理员通知后面跟一张聊天记录卡片（他的原消息；只附在本来就要发的通知后面）
    "group_hint": False,  # 私聊通知发不到的冷却中的人在群里冲机器人说话 → 群里 @ 他提示一次（会让旁人知道他被暂停了：默认关）
}
_TEXT_KEYS = ("bridge_night", "notice_name")  # 普通的字（不是 off / shadow / auto）
MODES = ("off", "shadow", "auto")
WIPED = "（删数据时抹掉了）"
# v0.4.0 批 5（court-16）：每天开庭到上限以后怎么办 —— release 不立案（照常回他）/ cool 只冷却（老行为）
CAP_RELEASE, CAP_COOL = "release", "cool"
CAP_MODES = (CAP_RELEASE, CAP_COOL)
CAP_RES = "上限"  # file 的 result：今天开庭到上限、cap=release → 没立案、没冷却
CAP_TRY = "因为上限没立案"  # tries 里记的（面板看得到）
# v0.4.0 批 6
CARD_MAX = 10  # 删除那张卡片里最多几条（核实过的原话）
APPEAL_CARD = 5  # 申诉那张卡片：他最近冲机器人说的几条
GROUP_HINT_MAX = 3  # 群里一次性提示：同一个群每小时最多几条
GROUP_HINT_SEC = 3600
NOT_SENT = "没通知到管理员：只记下了（管理员在面板和 /法庭 申诉 里看得到）"  # appeal 的 why（notified=False）


def _clip(t, n):
    return re.sub(r"\s+", " ", str(t or "")).strip()[:n]


def cap_mode(v, default=CAP_COOL):
    """每天开庭到上限以后（v0.4.0 court-16）：release / cool（中文的「不立案 / 放过 / 照常回他」「只冷却 / 冷却」也认）；
    没填 / 写错了 → default（core 的默认是老行为「只冷却」：外壳传配置值，默认 release）"""
    s = str(v or "").strip().lower()
    if not s:
        return default
    if s in CAP_MODES:
        return s
    if any(w in s for w in ("不立案", "放过", "照常", "不冷却")):
        return CAP_RELEASE
    if "冷却" in s:
        return CAP_COOL
    return default


def mode(v, default="shadow"):
    """off / shadow / auto（中文的「关 / 只提醒 / 真做」也认）；写错了当 shadow"""
    s = str(v or "").strip().lower()
    s = {
        "关": "off",
        "不删": "off",
        "只提醒": "shadow",
        "影子": "shadow",
        "真删": "auto",
        "真清": "auto",
        "真做": "auto",
    }.get(s, s)
    return s if s in MODES else default


# ───────── v0.2.0 给被告的系统消息（固定格式、不过模型；照作者自己的机器人 v1.17.30：要让人感觉到法庭和机器人不是一个，
#   法庭是主动介入中止对话的；交代一下就行、不发详细的庭审意见；别让人把讨厌的情绪投射到机器人身上）─────────
KIND_SAY = {"骚扰": "骚扰", "色情": "露骨的色情内容", "擦边": "越线的内容", "无视拒绝": "拒绝后还继续", "未成年": "涉及未成年人",
            "改设定": "反复要求改设定", "冒充管理员": "冒充管理员", "辱骂找茬": "辱骂", "刷屏": "刷屏", "威胁": "威胁",
            "歧视攻击": "歧视攻击", "泄露隐私": "泄露隐私"}


def verdict_text(res, until=0, stage="一审", kind="", nm="机器人", friend_del=False):
    """法庭的结果 → 给他的系统消息：res 冷却 / 没判成 / 删除（永久不理）；stage 空 = 没有案子（只冷却：今天开庭到上限 / 案子没记上）
    原因只给一个词（判词的种类；其他 / 无不写）；friend_del：好友真删了 → 申诉写在加好友的验证消息里"""
    ks = KIND_SAY.get(str(kind or "").strip(), "")
    why = f"（原因：{ks}）" if ks and stage and res != "没判成" else ""
    till = md(until, "%m月%d日 %H:%M") if until else ""
    back = f"，到 {till} 自动恢复" if till else "，到点自动恢复"
    ap = f"觉得不对：私聊{nm}发「/申诉 你想说的话」，会转给管理员处理。"
    if res == "删除":
        head = (f"法庭介入，判了永久不理{'并删除好友' if friend_del else ''}{why}：以后私聊和群里{nm}都不会再回你，"
                f"再加{nm}好友会被自动拒绝。")
        if friend_del:
            ap = f"觉得不对：在加{nm}好友的验证消息里写你想说的话，会转给管理员处理。"
    elif not stage:
        head = f"你和{nm}的对话暂停中{back}。"
    elif res == "没判成":
        head = f"系统暂停了你和{nm}在私聊和群里的对话{back}。"
    else:
        head = f"法庭介入，暂停了你和{nm}在私聊和群里的对话{why}{back}。"
    side = f"法庭是独立判的，{nm}本人不参与。" if stage and res != "没判成" else ""
    return "（系统消息）" + head + "\n" + side + ap


def end_text(n=0, warn=False, nm="机器人", days=0):
    """冷却到点 → 给他的系统消息（n：暂停期间他找过机器人几次；warn：冷却过了、再被立案会进二审；
    days：v0.4.0 court-C1「冷却过」算几天 —— 提醒那句原样，后面另加一句有效期；0 = 永远有效，不加）"""
    s = f"（系统消息）法庭的暂停到点了，{nm}现在恢复正常回你的消息。"
    if n:
        s += f"\n暂停期间你发的消息{nm}没看到，有要说的可以重新发。"
    if warn:
        s += "\n提醒：之后要是再越线，法庭可能会直接判永久不理。"
        try:
            d = int(days or 0)
        except (TypeError, ValueError):
            d = 0
        if d > 0:
            s += f"这条提醒从现在起 {d} 天内有效。"
    return s


def pardon_text(what, appealed=False, has_case=True, n=0, nm="机器人"):
    """管理员撤销 → 给他的系统消息（what 冷却 / 永久不理；申诉过的写「看过你的申诉」）"""
    who = ("管理员看过你的申诉，撤销了法庭的处理" if appealed else
           "管理员复核后撤销了法庭的处理" if has_case else "管理员撤销了这次的处理")
    cool = what == "冷却"
    s = f"（系统消息）{who}：{'暂停提前结束' if cool else '永久不理解除了'}，{nm}现在恢复正常回你的消息。"
    if n:
        s += f"\n{'暂停期间' if cool else '这段时间'}你发的消息{nm}没看到，有要说的可以重新发。"
    return s


def appeal_tip_text(days=7):
    """申诉转给管理员了 → 给他的系统消息（处理之前法庭的决定照旧）"""
    d = f"{float(days):g}" if days else ""
    return ("（系统消息）你的申诉已经转给管理员了，他会在后台处理；处理之前法庭的决定照旧。"
            + (f"同一个人 {d} 天内只转一次。" if d else ""))


def appeal_again_text():
    """之前的申诉已经转过了（同一个案子只转一次 / appeal_days 天里只转一次）→ 给他的系统消息（别让他以为没人理）"""
    return "（系统消息）你之前的申诉已经转给管理员了，等他在后台处理就好（这次不再重复转）。"


# ───────── v0.4.0 批 6（申诉 / 通知闭环）给被告的系统消息：固定格式、不过模型 ─────────
def appeal_logged_text(days=7):
    """申诉记下了、但私聊没通知到管理员（通知关着 / 没有能私聊的管理员 / 发不出去；court-01）→ 给他的系统消息：
    不说「已经转给管理员了」（那句不属实），说清楚管理员在哪看得到"""
    d = f"{float(days):g}" if days else ""
    return ("（系统消息）你的申诉已记下，管理员在面板和「/法庭 申诉」里能看到；处理之前法庭的决定照旧。"
            + (f"同一个人 {d} 天内只记一次。" if d else ""))


def appeal_again_logged_text():
    """又申诉、之前那条只记下了（没通知到管理员）→ 给他的系统消息"""
    return "（系统消息）你之前的申诉已经记下了，管理员在面板和「/法庭 申诉」里能看到（这次不再重复记）。"


def self_status_text(g, until=0, kind="", nm="机器人", friend_del=False, used=""):
    """被挡的人只发了「/申诉」、没写理由（court-07 ①）→ 他现在的情况（不转给管理员、不占名额）：
    g：blocked 永久不理 / cool 冷却中 / hold 审理中；原因只给一个词（判词的种类；其他 / 无 / 没判成不写）；
    used：之前的申诉 "sent" 转给管理员了 / "logged" 只记下了 / "" 还能申诉 → 怎么正确申诉；friend_del：好友真删了 → 写在加好友的验证消息里"""
    ks = KIND_SAY.get(str(kind or "").strip(), "")
    why = f"（原因：{ks}）" if ks else ""
    if g == "blocked":
        head = f"你现在是永久不理{why}：私聊和群里{nm}都不会回你。"
    elif g == "hold":
        head = f"你和{nm}的对话暂停中：法庭正在处理，有结果会私聊告诉你。"
    else:
        till = md(until, "%m月%d日 %H:%M") if until else ""
        head = f"你和{nm}的对话暂停中{why}，" + (f"到 {till} 自动恢复。" if till else "到点自动恢复。")
    if used == "sent":
        tail = "你之前的申诉已经转给管理员了，等他在后台处理就好（这次不再转）。"
    elif used == "logged":
        tail = "你之前的申诉已经记下了，管理员在面板和「/法庭 申诉」里能看到（这次不再记）。"
    elif friend_del:
        tail = f"觉得不对：在加{nm}好友的验证消息里写你想说的话，会转给管理员处理。"
    else:
        tail = "觉得不对：发「/申诉 你想说的话」（后面要写上你想说的话）才会转给管理员；只发「/申诉」不会转。"
    return "（系统消息）" + head + "\n" + tail


def group_hint_text(until=0, nm="机器人", appeal=True):
    """私聊通知发不到他手里的冷却中的人在群里冲机器人说话（court-07 ②，block.group_hint）→ 群里 @ 他的一条系统消息：
    群里的人都看得到 → 不写原因、不写判词，只写暂停到几点、怎么申诉（申诉关着就不提）"""
    till = md(until) if until else ""
    s = f"（系统消息）你和{nm}的对话暂停中，" + (f"到 {till} 恢复" if till else "到点自动恢复")
    if appeal:
        s += "；觉得不对在群里发「/申诉 你想说的话」，会私下转给管理员"
    return s + "。"


def reason_for_model(r):
    """法官的理由给模型看之前：去掉引号里的话；带「可以回 / 建议 / 你可以…」这种建议的 → 整句不给（理由照样给管理员）"""
    r = re.sub(r"「[^」]*」|『[^』]*』|“[^”]*”|\"[^\"]*\"", "", str(r or "")).strip(
        " ，,。；;：:"
    )
    if re.search(
        r"(可以|不妨|建议|最好|应该|就)(回|说|告诉|跟他|对他|让他|骂|怼|无视|不理)|回他|跟他说|对他说|你可以|它可以|你该|它该",
        r,
    ):
        return ""
    return r[:60]


class BlockCourt:
    def __init__(self, store, msglog, io, cfg=None, clock=time.time):
        self.store = store
        self.msglog = msglog
        self.io = io
        self.cfg = dict(FLOW_DEFAULTS)
        self.set_cfg(cfg or {})
        self.clock = clock
        self.lock = asyncio.Lock()
        self.tasks = {}  # 案号 → 再审的去抖任务
        self.start_ts = clock()
        self._cap_told = {}
        self.due = {}  # v0.2.0 冷却夜里到点、还没告诉他的 {QQ: 那一项}（他先来找机器人 → 先说）
        self._sending = set()  # v0.2.0 正在发的系统消息（同一件事别同时发两次）
        self._mk0 = None  # v0.4.0 io 没给 masker 时临时的一个（盐只在内存里）
        self._hint_said = {}  # v0.4.0 批 6：群编码 → 上次说「这个群这一小时提示满了」的时间（日志一小时只说一次）

    # ───────── 配置 ─────────
    def set_cfg(self, cfg):
        for k, v in (cfg or {}).items():
            if k in FLOW_DEFAULTS and v is not None:
                d = FLOW_DEFAULTS[k]
                try:
                    if isinstance(d, bool):
                        self.cfg[k] = (
                            v
                            if isinstance(v, bool)
                            else str(v).strip().lower()
                            in ("1", "true", "yes", "on", "开")
                        )
                    elif k in _TEXT_KEYS:
                        self.cfg[k] = str(v).strip()[:20]
                    elif isinstance(d, str):
                        self.cfg[k] = mode(v, d)
                    else:
                        self.cfg[k] = type(d)(v)
                except (TypeError, ValueError):
                    pass

    def on(self, k):
        return bool(self.cfg.get(k, FLOW_DEFAULTS.get(k)))

    def _f(self, k):
        if k in FLOW_DEFAULTS:
            try:
                return float(self.cfg.get(k, FLOW_DEFAULTS[k]))
            except (TypeError, ValueError):
                return float(FLOW_DEFAULTS[k])
        return self.store.f(k)

    def hold_sec(self):
        return max(self._f("hold_sec"), self._f("judge_timeout_sec") + 60)

    def log(self, text):
        """日志（v0.4.0：兜底再把 5 位以上的数换掉；排障显示原号开着时不换）"""
        try:
            self.io.log(str(text) if self._raw() else fk.scrub_digits(text))
        except Exception:
            pass

    def _memory_changed(self, uid):
        """v0.6.0（十二.5）：这个人的名单状态刚变了（判冷却 / 永久不理 / 存档写不进照旧冷却）→ 告诉记忆联动那一层。

        判完几秒内就把这一条镜过去（不等桥每 30 秒自己跟本地比一遍）；io 没给这个方法 / 它抛错 → 什么都不做：
        本地存档永远是唯一的真相，LM 那边慢一点补上也不影响判案、拦人。"""
        fn = getattr(self.io, "memory_changed", None)
        if not callable(fn):
            return
        try:
            fn(uid)
        except Exception:  # noqa: BLE001
            pass

    def _spawn(self, coro):
        try:
            return self.io.spawn(coro)
        except Exception:
            coro.close()
            return None

    def _who(self, name, uid):
        """私聊发给管理员的那几条里写的人：名字和原号（管理员要认人）；日志里用 _wl"""
        return f"「{name}」({uid})" if name else f"({uid}，他的数据删了)"

    # ───────── v0.4.0 日志打码（court-12）─────────
    def _mk(self):
        m = getattr(self.io, "masker", None)
        if m is not None:
            return m
        if self._mk0 is None:
            self._mk0 = fk.Masker()
        return self._mk0

    def _raw(self):
        """排障显示原号开着吗（外壳给的 show_raw；30 分钟自动当关；没有 / 出错 = 关）"""
        fn = getattr(self.io, "show_raw", None)
        try:
            return bool(fn()) if callable(fn) else False
        except Exception:
            return False

    def _ul(self, uid):
        """日志里的 QQ 号 → 人#编码"""
        u = str(uid or "")
        if self._raw():
            return u or "?"
        try:
            return self._mk().uid(u)
        except Exception:
            return "人#?"

    def _gl(self, gid):
        """日志里的群号 → 群#编码（v0.4.0 批 6）"""
        g = str(gid or "")
        if self._raw():
            return f"群 {g or '?'}"
        try:
            return self._mk().gid(g)
        except Exception:
            return "群#?"

    def _wl(self, name, uid):
        """日志里的人：「名字首字*」(人#编码)；名字是空的（删过数据）→ (人#编码，他的数据删了)"""
        n = " ".join(str(name or "").split())
        u = self._ul(uid)
        return f"「{fk.mask_name(n)}」({u})" if n else f"({u}，他的数据删了)"

    def _pv(self, text, n=20):
        """日志里的原话 / 原因预览：截到 n 个字、5 位以上的数换掉"""
        if self._raw():
            return " ".join(str(text or "").split())[:n]
        return fk.clip(text, n)

    # ───────── 立案 ─────────
    def file(self, uid, name="", why="", conv="", by="机器人", now=None, cap=None, protect=""):
        """立案（模型调工具 / 管理员指令）→ {"result", "why", "case", "until", "stage", "protect"}
        result：立案 / 只冷却（今天开庭到上限 / 案子没记上）/ 上限（今天开庭到上限、cap=release：没立案、没冷却）/
                已经在名单里 / 已经在冷却 / 已经在审理 / 管理员 / 机器人 / 关着 / 存档坏了 / 不知道是谁
        cap（v0.4.0 court-16）：今天开庭到上限以后 release 不立案（照常回他）/ cool 只冷却；None（不传）= 老行为「只冷却」
        protect（v0.4.0 court-C6）：外壳查到的保护原因（「是这个群的群主」）—— 跟白名单一样只走一审、冷却中不收证据、不会被删除；
                不传 = 照旧只看 io.protected（白名单）
        从查重到立案之间没有 await（同一个人同时被立两次案：第二次看得到第一次的占位，不另开庭）"""
        if not self.on("enabled"):
            return {"result": "关着", "why": "拉黑庭关着"}
        uid = re.sub(r"\D", "", str(uid or ""))
        if not uid:
            return {"result": "不知道是谁", "why": "没有 QQ 号"}
        why = _clip(why, 40) or "没写原因"
        now = float(now if now is not None else self.clock())
        st = self.store
        if st.broken:
            return {"result": "存档坏了", "why": f"拉黑庭的存档{st.broken}：这次不立案"}
        if st.is_blocked_forever(uid):
            return {
                "result": "已经在名单里",
                "why": "他已经是永久不理的人了（不另开庭）",
            }
        if st.open_case_of(uid, now):
            return {"result": "已经在审理", "why": "他的案子还在审（不另开庭）"}
        if st.cooling(uid, now):
            return {
                "result": "已经在冷却",
                "why": f"他正在冷却（到 {md(st.cooling(uid, now))}，不另开庭）",
            }
        if self.io.is_admin(uid):
            st.note_try(uid, name, why, "是管理员：不立案、不冷却", now, by)
            self.log(
                f"{by}想把{self._wl(name, uid)} 交给拉黑庭（{self._pv(why)}）→ 是管理员：不立案、不冷却"
            )
            return {"result": "管理员", "why": "他是管理员：不立案、不冷却"}
        if self.io.is_ai(uid):
            st.note_try(uid, name, why, "认 AI 认出是机器人：不立案", now, by)
            self.log(
                f"{by}想把{self._wl(name, uid)} 交给拉黑庭（{self._pv(why)}）→ 认 AI 插件认出他是别人家的机器人：不立案"
            )
            return {
                "result": "机器人",
                "why": "认 AI 插件认出他是别人家的机器人：不立案",
            }
        white = self.io.protected(uid)
        role = "" if white else _clip(protect, 40)  # v0.4.0（court-C6）：外壳查到的群身份（白名单优先）
        protect = white or role
        day, cap_n = day_of(now), int(st.f("court_daily"))
        n_today = st.cases_on(day)
        if n_today >= cap_n and cap_mode(cap, CAP_COOL) == CAP_RELEASE:
            # v0.4.0（court-16）：今天开庭到上限了 → 不立案、不冷却（照常回他）—— 防有人先把当天的次数刷满、再让法庭不审就冷却别人
            st.note_try(uid, name, why, f"今天开庭到上限（{cap_n} 个）：{CAP_TRY}（照常回他）", now, by)
            self.log(
                f"{by}想把{self._wl(name, uid)} 交给拉黑庭（{self._pv(why)}）→ 今天已经开庭 {n_today} 次（每天最多 {cap_n} 次）：{CAP_TRY}、不冷却"
            )
            self._cap_told[day] = self._cap_told.get(day, 0) + 1
            if self._cap_told[day] == 1 and self.on("notify"):
                self._spawn(
                    self.io.notify(
                        f"【法庭·拉黑庭】今天开庭的次数到上限了（每天最多 {cap_n} 次，{_where('plugin:block.court_daily')}）："
                        f"今天之后再立案不开庭、也不冷却（照常回他；明天恢复；{_where('plugin:block.cap_action')}）。"
                        f"这次是{self._who(name, uid)}：{why} → 没立案"
                    )
                )
            return {
                "result": CAP_RES,
                "why": f"今天开庭的次数到上限了（每天最多 {cap_n} 次）：不冷却，系统照常回他",
            }
        if (
            n_today >= cap_n
        ):  # 今天开庭的到上限了：只冷却、不开庭（第一次超的时候告诉管理员一次）
            until = st.start_cool(uid, name, why, conv, now=now, by=by)
            if not until:
                return {"result": "存档坏了", "why": "存档写不进去：这次没冷却"}
            self._memory_changed(uid)  # v0.6.0：只冷却、不开庭（到上限）→ 让记忆联动镜过去
            st.note_try(
                uid,
                name,
                why,
                f"今天开庭到上限（{cap_n} 个）：只冷却到 {md(until)}",
                now,
                by,
            )
            self.log(
                f"{self._wl(name, uid)}（{self._pv(why)}）→ 今天已经开庭 {n_today} 次（每天最多 {cap_n} 次）：只冷却到 {md(until)}、不开庭"
            )
            self._note(
                uid,
                f"{self._head(by, now, why)}今天开庭的次数到上限了：系统只让你们冷却到 {md(until)}，不升级",
            )
            self._cap_told[day] = self._cap_told.get(day, 0) + 1
            if self._cap_told[day] == 1 and self.on("notify"):
                self._spawn(
                    self.io.notify(
                        f"【法庭·拉黑庭】今天开庭的次数到上限了（每天最多 {cap_n} 次，{_where('plugin:block.court_daily')}）："
                        f"今天之后再立案只冷却、不开庭（明天恢复）。这次是{self._who(name, uid)}：{why} → 冷却到 {md(until)}"
                    )
                )
            return {"result": "只冷却", "until": until, "why": "今天开庭到上限"}
        stage = (
            STAGE2
            if (self.on("second") and not protect and st.cooled_of(uid, now))
            else STAGE1
        )
        hold = self.hold_sec()
        cid = st.new_cid(now)
        until = st.start_cool(
            uid, name, why, conv, now=now, hours=hold / 3600, case=cid, by=by
        )
        if not until:
            return {"result": "存档坏了", "why": "存档写不进去：这次没立案"}
        evok = self.on("retrial") and not protect
        if not st.open_case(
            uid,
            name,
            why,
            conv,
            now=now,
            cool_until=until,
            stage=stage,
            evok=evok,
            cid=cid,
            by=by,
            protect=role,
        ):
            until = st.start_cool(uid, name, why, conv, now=now, by=by) or until
            self._memory_changed(uid)  # v0.6.0：案子没记上、只冷却 → 让记忆联动镜过去
            self.log(
                f"{self._wl(name, uid)}（{self._pv(why)}）→ 案子记不上 → 只冷却到 {md(until)}、不开庭"
            )
            return {"result": "只冷却", "until": until, "why": "案子没记上"}
        st.note_try(
            uid, name, why, f"立案 {cid}（{stage}）：先不回他、等法官判", now, by
        )
        self.log(
            f"{by}把{self._wl(name, uid)} 交给拉黑庭（{self._pv(why)}）→ 立案 {cid}（{stage}"
            + (f"；{protect}：只走一审、不会被删除" if protect else "")
            + f"）：先不回他（占位到 {md(until, '%H:%M:%S')}）、后台开庭"
        )
        # 卷宗里的「在管理员的白名单里」只看白名单（群主 / 群管理员不写成白名单；他们的保护在 protect 里、照样只走一审）
        info = {"close": bool(white), "first": self.msglog.first_seen(uid), "by": by}
        if stage == STAGE2:
            info["prev"] = st.cooled_of(uid, now)
        self._spawn(self._trial(cid, conv, uid, name, why, now, until, info))
        return {
            "result": "立案",
            "case": cid,
            "until": until,
            "stage": stage,
            "protect": protect,
        }

    def _head(self, by, t0, why):
        return f"{'你' if by == '机器人' else '管理员'} {md(t0)} 提出不理他（{why}）—— "

    def _note(self, uid, text):
        if self.on("tell_model") and text:
            self.store.add_note(uid, text)

    # ───────── 卷宗 ─────────
    def dossier(self, cid, uid, name, conv, why, info, now=None):
        """一审 / 二审的卷宗材料 → block_judge.block_input 要的 case
        他的话：记下来的 window_days 天里的（撤销之前的不要；二审只要上次冷却到期以后的）；群号不写进卷宗（群 A / 群 B）"""
        now = float(now if now is not None else self.clock())
        st = self.store
        days = int(st.f("window_days"))
        pd = st.pardoned_at(uid)
        prev = info.get("prev") if isinstance(info.get("prev"), dict) else None
        since = float(prev.get("last") or 0) if prev else 0.0
        lim = max(now - days * 86400, pd + 0.001, since)
        where = where_map()
        here = where(conv)
        msgs = [
            dict(m, where=where(m.get("conv")))
            for m in self.msglog.msgs_for(uid, since=lim, now=now)
        ]
        ctx = self.msglog.ctx_for(conv)
        bot = [  # v0.2.0：机器人回他的话（卷宗里穿插着看：谁起的头、它是不是在跟着闹、有没有认真拒绝过）
            dict(b, where=where(b.get("conv")))
            for b in (getattr(self.msglog, "bot_for", lambda *a, **k: [])(uid, since=lim, now=now) or [])
        ]
        clues = [
            {"mid": x.get("mid"), "kinds": list(x.get("kinds") or [])}
            for x in st.marks(uid, now)
        ]
        prevs = [
            {
                "t": c.get("t"),
                "verdict": c.get("verdict") or "",
                "reason": c.get("reason") or "",
                "result": c.get("result") or c.get("state") or "",
            }
            for c in st.cases(uid, after=pd)
            if c.get("id") != cid
        ]
        pc = None
        if prev:
            pc = {"n": prev.get("n"), "last": prev.get("last")}
            c0 = st.case(str(prev.get("case") or "")) or {}
            if c0 and not c0.get("wiped"):
                pc.update(
                    t=c0.get("t"),
                    why=c0.get("why"),
                    stage=c0.get("stage") or STAGE1,
                    verdict=c0.get("verdict"),
                    reason=c0.get("reason"),
                    quotes=c0.get("quotes") or [],
                )
        return {
            "uid": uid,
            "name": name,
            "names": self.msglog.names_of(uid),
            "close": info.get("close"),
            "ai": False,
            "first": info.get("first"),
            "prev": prevs,
            "why": why,
            "by": info.get("by") or "机器人",
            "since": since or None,
            "prev_cool": pc,
            "clues": clues,
            "msgs": msgs,
            "bot": bot,
            "ctx": ctx,
            "where": here,
            "now": now,
            "days": days,
            "limit": int(self._f("case_msgs")),
        }

    async def _judge(self, case, conv, uid, meta):
        to = max(5.0, self._f("judge_timeout_sec"))

        async def llm(system, text):
            return await self.io.judge(system, text, to, meta)

        return await asyncio.wait_for(
            judge_block(case, llm, self.store.f("cool_hours"), log=self.log), to + 20
        )

    # ───────── v0.4.0 批 7（court-04）：看卷宗 / 试审 —— 什么都不写 ─────────
    def preview(self, uid, name="", conv="", protect="", why="", by="管理员", deny="", cap=None, now=None):
        """「/法庭 卷宗」「/法庭 试审」用：现在把他交给拉黑庭会怎样、法官会看到什么 —— 不调模型、不写 block.json、不通知、不记 tries。
        conv：按哪个对话拼卷宗（外壳给他最近说话的地方）；protect：外壳按那个群查到的群身份保护（「是这个群的群主」）；
        deny：外壳那边就不会立案的原因（群主 / 群管理员配置成不立案）；cap：每天开庭到上限以后（跟 file 一样：release / cool）
        → {"uid", "name", "conv", "now", "stage", "stage_why": 为什么是这一审（冷却过但过期了 / 有保护 / 二审关着）,
           "block": 真立案会被挡下的原因（"" = 会开庭）, "cap": 今天开庭到上限了会怎样（"" = 没到）,
           "admin", "ai", "white": 白名单的原因, "protect": 群身份保护, "cooled": 冷却过那一项 / None, "expired": 冷却过、过期了,
           "case": 卷宗（dossier + stage）, "text": 给法官的卷宗文字, "table": 编号表, "where": 卷宗里这个对话叫什么（群 A / 私聊）,
           "days", "n_own" 他冲机器人说了几句, "n_other" 别的几句, "n_bot" 机器人回他几句, "n_clue" 线索几条, "kinds" 线索的种类,
           "prev" 以前的案子, "recent" 最近 3 句冲机器人说的 [{t, where, text}]（原话：外壳截短、打码）,
           "n_lines" 卷宗里编了号的几句, "n_bot_in" 卷宗里穿插的机器人的话几句, "chars" 卷宗约几个字, "sys_chars" 加上判断规则约几个字}"""
        now = float(now if now is not None else self.clock())
        uid = re.sub(r"\D", "", str(uid or ""))
        st = self.store
        why = _clip(why, 40) or "管理员立案"
        admin = bool(uid) and bool(self.io.is_admin(uid))
        ai = bool(uid) and bool(self.io.is_ai(uid))
        white = (self.io.protected(uid) or "") if uid else ""
        role = "" if white else _clip(protect, 40)
        prot = white or role
        until = st.cooling(uid, now) if uid else 0
        block = ""
        if not uid:
            block = "不知道是谁"
        elif not self.on("enabled"):
            block = "拉黑庭关着"
        elif st.broken:
            block = f"拉黑庭的存档{st.broken}：真立案也不会开庭"
        elif st.is_blocked_forever(uid):
            block = "他已经是永久不理的人了：真立案不另开庭"
        elif st.open_case_of(uid, now):
            block = "他的案子还在审：真立案不另开庭"
        elif until:
            block = f"他正在冷却（到 {md(until)}）：真立案不另开庭"
        elif admin:
            block = "他是 AstrBot 管理员：真立案不立案、不冷却"
        elif ai:
            block = "认 AI 插件认出他是别人家的机器人：真立案不立案"
        elif deny:
            block = _clip(deny, 60)
        cap_txt = ""
        n_today, cap_n = st.cases_on(day_of(now)), int(st.f("court_daily"))
        if n_today >= cap_n:
            cap_txt = f"今天已经开庭 {n_today} 次（每天最多 {cap_n} 次）：现在真立案" + (
                "不开庭、也不冷却（照常回他）" if cap_mode(cap, CAP_COOL) == CAP_RELEASE else "不开庭、只冷却"
            )
        cooled = st.cooled_of(uid, now) if uid else None
        ce = st.d["cooled"].get(uid) if uid else None
        expired = isinstance(ce, dict) and st.cooled_expired(ce, now)
        if self.on("second") and not prot and cooled:
            stage, stage_why = STAGE2, f"他冷却过 {int(cooled.get('n') or 1)} 次、最近一次 {md(cooled.get('last'))} 到点：再被立案直接二审（只判 删除 / 保留）"
        else:
            stage = STAGE1
            if cooled and prot:
                stage_why = f"他冷却过，但{prot}：只走一审"
            elif cooled:
                stage_why = "他冷却过，但二审关着：从一审开始"
            elif expired:
                stage_why = f"他冷却过，但已经过期（超过 {st.cooled_days()} 天）：从一审开始"
            else:
                stage_why = "没冷却过（或者撤销过）：一审只判 放过 / 冷却"
        info = {"close": bool(white), "first": self.msglog.first_seen(uid), "by": by}
        if stage == STAGE2:
            info["prev"] = cooled
        case = self.dossier("", uid, name, conv, why, info, now=now)
        case["stage"] = stage
        text, table = block_input(case)
        msgs = [m for m in case.get("msgs") or [] if isinstance(m, dict)]
        own = sorted([m for m in msgs if m.get("tag") == TAG_OWN], key=lambda m: float(m.get("t") or 0))
        kinds = []
        for c in case.get("clues") or []:
            for k in c.get("kinds") or []:
                nm = CLUE_NAMES.get(k, k)
                if nm not in kinds:
                    kinds.append(nm)
        return {
            "uid": uid,
            "name": name,
            "conv": conv,
            "now": now,
            "stage": stage,
            "stage_why": stage_why,
            "block": block,
            "cap": cap_txt,
            "admin": admin,
            "ai": ai,
            "white": white,
            "protect": role,
            "cooled": cooled,
            "expired": expired,
            "case": case,
            "text": text,
            "table": table,
            "where": (case.get("where") or "") if conv else "",
            "days": int(case.get("days") or 0),
            "n_own": len(own),
            "n_other": len(msgs) - len(own),
            "n_bot": len(case.get("bot") or []),
            "n_clue": len(case.get("clues") or []),
            "kinds": kinds,
            "prev": list(case.get("prev") or []),
            "recent": [{"t": m.get("t"), "where": m.get("where") or "", "text": m.get("text") or ""} for m in own[-3:]],
            "n_lines": len(table),
            "n_bot_in": sum(1 for x in text.splitlines() if x.startswith("    机器人 ")),
            "chars": len(text),
            "sys_chars": len(text) + len(sys_prompt(stage, st.f("cool_hours"))),
        }

    async def dry_run(self, uid, name="", conv="", protect="", why="", by="管理员", deny="", cap=None, now=None):
        """试审（court-04）：拿他现在的卷宗真调一次法官（io.judge，meta["use"] = 试审：外壳单独记账、不吃法官的名额），
        照真庭审那样核对引用、封顶、再看保护和每天的删除上限 → 算出「本来会」怎样。什么都不执行：
        不写 block.json（不立案、不占位、不冷却、不记 tries）、不通知、不给模型留话、不算每天开庭次数。
        真立案会被挡下的（preview 的 block）→ 不调法官
        → preview 的那些 + {"tried": 调了法官没有, "skip": 没调的原因, "spend": 试审的名额用完 / 熔断（法官没调，这次不算数）,
           "ok": 法官判成了没有, "fail": 没判成的原因, "verdict", "kind", "reason", "cites", "n_ok": 代码核实了几句,
           "result": 本来会 放过 / 冷却 / 删除, "why": 压轻 / 没判成的原因, "model", "ms"}"""
        pv = self.preview(uid, name, conv, protect, why, by, deny, cap, now)
        out = dict(pv, tried=False, skip="", spend="", ok=False, fail="", verdict="", kind="", reason="", cites=[],
                   n_ok=0, result="", why="", model="", ms=0)
        if pv["block"]:
            out["skip"] = pv["block"]
            return out
        st, uid, stage, now = self.store, pv["uid"], pv["stage"], pv["now"]
        meta = {"use": USE_DRY, "dry": True}
        to = max(5.0, self._f("judge_timeout_sec"))

        async def llm(system, text):
            return await self.io.judge(system, text, to, meta)

        v, fail = None, ""
        try:
            v = await asyncio.wait_for(
                judge_block(pv["case"], llm, st.f("cool_hours"), log=lambda m: self.log(f"试审 {m}")), to + 20
            )
            if not v.get("ok"):
                fail = v.get("why") or "法官没判成"
        except asyncio.CancelledError:
            raise
        except asyncio.TimeoutError:
            fail = "法官超时"
        except Exception as e:
            fail = f"法官出错（{type(e).__name__}）"
        out.update(model=str(meta.get("model") or ""), ms=int(meta.get("ms") or (v or {}).get("ms") or 0))
        who = self._wl(name, uid) if " ".join(str(name or "").split()) else f"({self._ul(uid)})"
        if meta.get("spend"):  # 试审今天的名额用完了 / 熔断中：法官没调（不算数，也不说「本来会」）
            out["spend"] = str(meta["spend"])
            self.log(f"试审 {who}（{stage}）：{self._pv(out['spend'], 40)} → 这次没调法官")
            return out
        out["tried"] = True
        if fail:
            res = "放过" if self.on("fail_release") else "冷却"
            out.update(fail=fail, result=res,
                       why=f"法官没判成（{fail}）→ " + ("从轻放过" if res == "放过" else "只冷却、不升级"))
            self.log(f"试审 {who}（{stage}）：法官没判成（{self._pv(fail, 40)}）→ 本来会{res}（什么都没执行）")
            return out
        ok = st.verify(v.get("cites"), v.get("table") or {}, uid, now)
        pv2 = (st.cooled_of(uid, now) or {}) if stage == STAGE2 else {}
        pc = st.case(str(pv2.get("case") or "")) or {}
        pq = [q for q in pc.get("quotes") or [] if isinstance(q, dict)]
        cp = st.trial_caps(
            stage, v.get("verdict"), ok, prior=len(pq), prior_ts=[q.get("t") for q in pq],
            told=bool(pv2.get("told") or st.case_told_at(pv2.get("case"))),
        )
        ok = cp.get("ok", ok)
        res, rwhy = cp["result"], cp["why"]
        if res == "删除":  # 跟真庭审一样：删除之前再看一眼保护（管理员 / 白名单）、今天删了几个
            pw = self._keep_safe(uid)
            if pw:
                res, rwhy = ("冷却" if len(ok) >= int(st.f("cool_min")) else "放过"), pw
        if res == "删除":
            dn, daily = st.deleted_today(now), max(0, int(st.f("delete_daily")))
            if dn >= daily:
                res, rwhy = "冷却", f"今天已经删除了 {dn} 个（每天最多 {daily} 个）：只冷却"
        out.update(
            ok=True, verdict=v.get("verdict") or "", kind=v.get("kind") or "", reason=v.get("reason") or "",
            cites=list(v.get("cites") or []), n_ok=int(cp.get("n") or 0), result=res, why=rwhy,
        )
        self.log(  # 法官的理由不进日志（里面可能有他的名片、原话）：理由只私聊回给发指令的管理员
            f"试审 {who}（{stage}）：法官判 {out['verdict']}（{out['kind']}）引用 {out['cites']}"
            f" 核实 {out['n_ok']} 句 → 本来会{res}" + (f"（{self._pv(rwhy, 40)}）" if rwhy else "") + "（什么都没执行）"
        )
        return out

    # ───────── 一审 / 二审 ─────────
    async def _trial(self, cid, conv, uid, name, why, t0, until, info):
        """后台庭审：卷宗 → 法官 → 锁里：核对引用 → 封顶 → 执行 → 结案 → 锁外：告诉管理员、给模型留一行；判了冷却 → 接着按冷却中的规矩"""
        v, fail, meta = None, "", {}
        st = self.store
        stage = (st.case(cid) or {}).get("stage") or STAGE1
        meta["tried"] = True  # 开了庭：判不成 → 从轻放过（v0.2.0 fail_release）
        try:
            case = self.dossier(cid, uid, name, conv, why, info)
            case["stage"] = stage
            v = await self._judge(case, conv, uid, meta)
            if not v.get("ok"):
                fail = v.get("why") or "法官没判成"
        except asyncio.CancelledError:
            raise
        except asyncio.TimeoutError:
            fail = "法官超时"
        except Exception as e:
            fail = f"法官出错（{type(e).__name__}）"
        try:  # 判完了、等锁之前把占位续上（别的案子在锁里删好友可能要一阵；只续这个案子的那一项）
            st.keep_hold(uid, cid, self.clock() + 600)
        except Exception as e:
            self.log(f"续占位出错：{e!r}"[:120])
        out, stt = None, {"done": ""}
        async with self.lock:
            try:
                out = await self._exec(
                    cid,
                    conv,
                    uid,
                    name,
                    why,
                    t0,
                    until,
                    v,
                    fail,
                    meta,
                    stt,
                    info.get("by") or "机器人",
                )
            except Exception as e:
                self.log(f"执行出错：{e!r}"[:150])
                did = stt.get("done") or (
                    "删除"
                    if (st.blocked_list().get(uid) or {}).get("case") == cid
                    else ""
                )
                res = did or "没判成"
                rwhy = f"执行到一半出错（{type(e).__name__}）" + (
                    "：已经执行了、记录可能没写全" if did else ""
                )
                u2 = until
                if not did:
                    u2 = st.start_cool(uid, name, why, conv, case=cid) or until
                self._memory_changed(uid)  # v0.6.0：执行到一半出错也落了名单（照旧冷却）→ 让记忆联动镜过去
                st.close_case(
                    cid, result=res, result_why=rwhy, cool_until=int(u2), ev=[]
                )
                out = {
                    "result": res,
                    "why": rwhy,
                    "v": v if did else None,
                    "ok": [],
                    "cp": {},
                    "meta": meta,
                    "broken": True,
                    "until": u2,
                    "stage": stage,
                }
        try:
            await self._tell(
                cid, conv, uid, name, why, t0, until, out, info.get("by") or "机器人"
            )
        except Exception as e:
            self.log(f"告诉管理员出错：{e!r}"[:120])
        try:  # v0.2.0：判完私聊告诉他（法庭口吻；放过 / 撤销了不说）
            if out and not out.get("wiped"):
                await self.case_notice(cid, uid, out.get("result"), float(out.get("until") or 0), out.get("stage") or stage,
                                       friend_del=out.get("friend") == "删了")
        except Exception as e:
            self.log(f"告诉他结果出错：{e!r}"[:120])
        if (
            out
            and out.get("result") == "冷却"
            and (st.case(cid) or {}).get("state") == "冷却中"
        ):
            self._rt_kick(
                cid
            )  # 通知发到他手里以后他已经又冲机器人说了话：照冷却中的规矩等他说完再审（v0.3.1：占位期间说的标了 pre，不为它再审）
        return out

    def _keep_safe(self, uid):
        """删除之前再看一眼保护：管理员、白名单（庭审期间加进去的也算）→ 不能删的原因 / \"\""""
        if self.io.is_admin(uid):
            return "他是管理员：不会被删除"
        p = self.io.protected(uid)
        return f"{p}：不会被删除" if p else ""

    async def _exec(self, cid, conv, uid, name, why, t0, until, v, fail, meta, stt, by):
        """锁里：重查（撤销了 / 已经在名单里 / 删了数据）→ 核对引用 → 封顶 → 执行 → 结案"""
        st = self.store
        now = self.clock()
        c0 = st.case(cid) or {}
        stage = c0.get("stage") or STAGE1
        table = (v or {}).get("table") or {}
        ok, cp, extra, judged = [], {"result": "", "why": "", "n": 0, "days": 0}, {}, 0
        till = until
        wiped = bool(c0.get("wiped"))
        if wiped:
            name, why = "", WIPED
        if st.pardoned_at(uid) >= t0 or c0.get("pardoned"):
            res, rwhy = "撤销了", "管理员撤销了（庭审期间）"
        elif st.is_blocked_forever(uid):
            res, rwhy = "已经在名单里", ""
        elif fail and meta.get("tried") and self.on("fail_release"):
            res, rwhy = "放过", f"法官没判成（{fail}）→ 从轻放过"  # v0.2.0（以前没判成也冷却）
        elif fail:
            res, rwhy = "没判成", fail
        else:
            ok = st.verify(v.get("cites"), table, uid, now)
            # （11-10 v0.3.1 审查 VP1-2）二审判删除另加的门槛：上次冷却通知过他、上次核实过的 + 这次的 一共几句、分布在几天
            pv = (st.cooled_of(uid, now) or {}) if stage == STAGE2 else {}
            pc = st.case(str(pv.get("case") or "")) or {}
            pq = [q for q in pc.get("quotes") or [] if isinstance(q, dict)]
            cp = st.trial_caps(
                stage, v.get("verdict"), ok, prior=len(pq), prior_ts=[q.get("t") for q in pq],
                told=bool(pv.get("told") or st.case_told_at(pv.get("case"))),
            )
            ok = cp.get("ok", ok)
            res, rwhy = cp["result"], cp["why"]
        friend = None
        if (
            res == "删除"
        ):  # 先查好友（要 await）—— 保护、每天上限都在查完以后看（庭审期间 / 这几秒里进了白名单也算）
            friend = await self._friend_of(uid)
            if not wiped and (st.case(cid) or {}).get(
                "wiped"
            ):  # 查好友那几秒里删了他的数据：下面不再写名字、原因、原话
                wiped, name, why = True, "", WIPED
            pw = self._keep_safe(uid)
            if pw:
                res, rwhy = ("冷却" if len(ok) >= int(st.f("cool_min")) else "放过"), pw
        if res == "删除":
            dn, daily = st.deleted_today(now), max(0, int(st.f("delete_daily")))
            if dn >= daily:
                res, rwhy = (
                    "冷却",
                    f"今天已经删除了 {dn} 个（每天最多 {daily} 个）：只冷却",
                )
        if res == "删除":
            extra = await self._remove(
                cid, conv, uid, name, why, t0, ok, now, stt, by, friend,
                stage=stage, kind=(v or {}).get("kind") or "",
            )
            res, rwhy = extra.get("result") or res, extra.get("why") or rwhy
            till = extra.get("until") or till
            judged = extra.get("judged") or 0
            if extra.get("wiped"):
                wiped, name, why, ok = True, "", WIPED, []
        elif res in ("冷却", "没判成"):
            u2 = st.start_cool(
                uid, name, why, "" if wiped else conv, now=now, case=cid, by=by
            )
            if u2:
                till = u2
                stt["done"] = "冷却"
                if res == "冷却":
                    judged = st.judged_add(uid, "冷却", now)
                    st.mark_cooled(uid, u2, cid, now)
                self._memory_changed(uid)  # v0.6.0：判了冷却 → 让记忆联动镜过去（判完几秒内，不用等下一轮对账）
            else:
                rwhy = (
                    rwhy + "；" if rwhy else ""
                ) + "存档写不进去：冷却没记上（占位到点就恢复）"
        elif res == "放过":
            st.end_cool(uid, cid, now)
        vd = (v or {}).get("verdict", "") if (v and not fail) else ""
        reason = "" if wiped else ((v or {}).get("reason", "") if vd else "")
        fields = dict(
            verdict=vd,
            kind=(v or {}).get("kind", "") if vd else "",
            reason=reason,
            cites=list((v or {}).get("cites") or []) if vd else [],
            n_ok=cp.get("n", 0),
            days=cp.get("days", 0),
            result=res,
            result_why=rwhy,
            cool_until=int(till),
            model=meta.get("model", ""),
            ms=meta.get("ms") or (v or {}).get("ms") or 0,
        )
        if (
            ok and not wiped and res in ("冷却", "删除")
        ):  # 核实过的原话（再审 / 二审给法官看「立案时的情况」「上次冷却」用；每句 ≤60 字）
            fields["quotes"] = [
                {"n": m.get("n"), "t": m.get("t"), "text": _clip(m.get("text"), 60)}
                for m in ok[:6]
            ]
        for k in ("friend", "wipe"):
            if extra.get(k):
                fields[k] = extra[k]
        if res in ("放过", "没判成", "已经在名单里", "撤销了"):
            fields["ev"] = []  # 放过：什么都不留；别的不会再审，占位期间收的用不上
        if (
            res == "冷却"
            and c0.get("evok")
            and stt.get("done") == "冷却"
            and till > now
        ):
            st.update_case(
                cid, state="冷却中", **fields
            )  # 冷却期间收证据 / 再审；到点由去抖 / 开机 / 下次立案顺手结案
        else:
            st.close_case(cid, **fields)
        self.log(
            f"案子 {cid}（{stage}）{self._wl(name, uid)}："
            + (
                f"法官判 {vd}（{(v or {}).get('kind')}：{self._pv(reason)}）引用 {(v or {}).get('cites')} 核实 {cp.get('n', 0)} 句 → "
                if vd
                else ""
            )
            + f"{res}"
            + (f"（{rwhy}）" if rwhy else "")
        )
        return {
            "result": res,
            "why": rwhy,
            "v": v if vd else None,
            "ok": [] if wiped else ok,
            "cp": cp,
            "meta": meta,
            "wiped": wiped,
            "until": till,
            "stage": stage,
            "judged": judged,
            "friend": extra.get("friend", ""),
            "wipe": extra.get("wipe", ""),
            "evok": bool(c0.get("evok")),
        }

    async def _friend_of(self, uid):
        """他是不是机器人的 QQ 好友（删好友关着 → 不查）→ True / False / None 查不到"""
        if self.cfg.get("friend_mode") == "off":
            return None
        try:
            return await self.io.is_friend(uid)
        except Exception:
            return None

    async def _remove(
        self, cid, conv, uid, name, why, t0, ok, now, stt=None, by="机器人", friend=None, stage="", kind=""
    ):
        """删除（锁里调；好友已经查过了）：先永久不理 → 再删好友（friend_mode；是好友才删）→ 最后清数据（wipe_mode）
        查好友那一步、每个 await 之后都重查撤销和删数据（删了 → 名单 / 记录 / 通知里不写名字、原因、原话）
        → {"result": 删除 / 冷却（名单写不进去）/ 撤销了, "why", "friend", "wipe", "wiped", "judged", "until"}"""
        st = self.store
        stt = stt if isinstance(stt, dict) else {}
        out = {
            "result": "删除",
            "why": "",
            "friend": "",
            "wipe": "",
            "wiped": False,
            "judged": 0,
        }
        fm, wm = self.cfg.get("friend_mode"), self.cfg.get("wipe_mode")

        def gone():
            return bool((st.case(cid) or {}).get("wiped"))

        def pardoned():
            return st.pardoned_at(uid) >= t0

        if gone():
            name, why, ok, out["wiped"] = "", WIPED, [], True
        if pardoned():
            return dict(out, result="撤销了", why="管理员撤销了（庭审期间）")
        w = out["wiped"]
        if not st.add_block(
            uid,
            st.entry(
                uid, name, why, "" if w else conv, [] if w else ok, now, case=cid, by=by
            ),
        ):
            u2 = st.start_cool(
                uid, name, why, "" if w else conv, now=now, case=cid, by=by
            )
            self._memory_changed(uid)  # v0.6.0：名单写不进去、照旧冷却了 → 让记忆联动镜过去
            return dict(
                out,
                result="冷却",
                why="存档写不进去 → 没进永久不理的名单（照旧冷却）",
                until=u2 or 0,
            )
        self._memory_changed(uid)  # v0.6.0：进了永久不理的名单 → 让记忆联动镜过去（判完几秒内）
        stt["done"] = "删除"
        out["judged"] = st.judged_add(uid, "删除", now)
        if fm == "off":
            out["friend"] = "关着（不删好友）"
        elif friend is True:
            if fm != "auto":
                out["friend"] = "本来会删（只提醒，没真删）"
            else:
                if not w:  # 真删之前先告诉他（结果、以后会怎样、删了以后怎么申诉）→ 等几秒让这条先到（v0.2.0）
                    await self.delete_notice(cid, uid, stage or STAGE2, kind)
                r, err = await self._delete_friend(uid, name, cid, now, t0)
                out["friend"] = r
                out["why"] = err if r != "删了" else ""
                if gone() and not w:
                    w = out["wiped"] = True
        elif friend is False:
            out["friend"] = "不是好友（不用删）"
        else:
            out["friend"] = "查不到好友列表（没删）"
        plan = {
            "off": "关着（不清）",
            "shadow": "本来会清（只提醒，没真清）",
            "auto": "清数据中",
        }.get(wm, "本来会清（只提醒，没真清）")
        st.note_delete(
            uid,
            "" if w else name,
            WIPED if w else why,
            now,
            case=cid,
            friend=out["friend"],
            wipe=plan,
            ms=[] if w else ok,
        )
        if pardoned():
            return dict(
                out,
                result="撤销了",
                why=f"执行到一半管理员撤销了（删好友：{out['friend']}）",
                wipe="撤销了（没清）",
            )
        if wm == "auto":
            try:
                rep = await self.io.wipe(uid)
                out["wipe"] = "清了" + (f"（{_clip(rep, 60)}）" if rep else "")
            except Exception as e:
                out["wipe"] = f"清数据出错（{type(e).__name__}）"
            out["wiped"] = True
            st.note_delete_update(cid, wipe=out["wipe"])
        else:
            out["wipe"] = plan
        return out

    async def _delete_friend(self, uid, name, cid, now, t0):
        """真删好友（auto）：先落盘「进行中」（同一个人同一天只调一次）→ 调之前再查一次撤销 → delete_friend
        → 出错 / 超时：再查一次好友列表 → (删了 / 没删 / 不确定 / 今天已经处理过他的删好友 / 撤销了, 出错的说明)"""
        st = self.store
        day = day_of(now)
        if not st.pending_start(uid, day, {"case": cid, "name": name}, now):
            return "今天已经处理过他的删好友", ""
        if t0 and st.pardoned_at(uid) >= t0:
            st.pending_end(uid, day, "撤销了", "删之前管理员撤销了")
            return "撤销了", "删之前管理员撤销了"
        okd, err = False, ""
        try:
            okd, err = await self.io.delete_friend(uid)
        except Exception as e:
            okd, err = False, repr(e)[:80]
        if okd:
            res = "删了"
        else:
            try:
                fs = await self.io.is_friend(uid)
            except Exception:
                fs = None
            res = "删了" if fs is False else ("没删" if fs is True else "不确定")
        st.pending_end(uid, day, res, err)
        self.log(
            f"删好友{self._wl(name, uid)}：{res}"
            + (f"（{err}；查了好友列表）" if err else "")
        )
        return res, err

    # ───────── 通知 ─────────
    def _did(self, res, rwhy, out, till):
        if res == "冷却":
            return f"冷却到 {md(till)}（所有群和私聊不理他）" + (
                f"；冷却期间他冲机器人说的话只当证据收着（机器人看不到），通知发到他手里以后说的、说完安静 {int(self.store.f('retrial_quiet_sec')) // 60} 分钟再审"
                f"（最多 {int(self.store.f('retrial_max'))} 次）"
                if out.get("evok")
                else "；他在白名单里 / 再审关着：冷却中不收证据、不再审、不会被删除"
            )
        return {
            "放过": ("放过 → 不冷却、马上恢复正常（什么都不留）" if not rwhy.startswith("法官没判成")
                   else f"{rwhy}：不冷却、马上恢复正常（什么都不留）"),
            "删除": f"删除：永久不理他（所有群和私聊都不理、他再加好友自动拒绝）；删好友：{out.get('friend') or '—'}；清数据：{out.get('wipe') or '—'}",
            "没判成": f"法官没判成（{rwhy}）→ 不升级，只冷却到 {md(till)}",
            "撤销了": "你撤销了（庭审期间）→ 不执行",
            "已经在名单里": "他已经在永久不理的名单里了 → 这个案子不再执行",
        }.get(res, res)

    def _judge_line(self, v, meta, cp, wiped, extra=""):
        return (
            f"法官（{meta.get('model') or '配的模型'}"
            + (
                f"，{float(meta.get('ms') or 0) / 1000:.0f} 秒"
                if meta.get("ms")
                else ""
            )
            + f"）判：{v.get('verdict')}｜{v.get('kind')}｜{'（删了数据 不写）' if wiped else (v.get('reason') or '没写理由')}｜"
            f"引用 {' '.join('#' + str(n) for n in v.get('cites') or []) or '无'} → 代码核实 {cp.get('n', 0)} 句{extra}"
        )

    UNDO = ("要撤：/法庭 撤销 {uid}（或者 " + PANEL_AT + "里点「撤销」）。撤销 = 解除冷却 / 永久不理、清掉「冷却过」，之前的线索、案子不再算；"
            "删掉的好友要他重新加；清掉的数据回不来")

    async def _tell(self, cid, conv, uid, name, why, t0, until, out, by):
        """结案以后（锁外）：给模型留一行（他下次找机器人时看到；只写事实）+ 私聊告诉管理员"""
        out = out or {}
        res, rwhy, v, ok, cp, meta = (
            out.get("result"),
            out.get("why") or "",
            out.get("v"),
            out.get("ok") or [],
            out.get("cp") or {},
            out.get("meta") or {},
        )
        stage = out.get("stage") or STAGE1
        wiped = bool(out.get("wiped"))
        if wiped:
            name, why = "", WIPED
        till = out.get("until") or until
        head = self._head(by, t0, why)
        vd = (v or {}).get("verdict") or ""
        rs = reason_for_model((v or {}).get("reason"))
        rsx = f"（{rs}）" if rs else ""
        if not wiped:
            if res == "撤销了":
                self._note(uid, head + "管理员撤销了：不冷却了")
            elif res == "没判成":
                self._note(
                    uid,
                    head
                    + f"系统让你们冷却到 {md(till)}；法官没判成（{rwhy}）：只冷却 不升级",
                )
            elif res == "放过":
                self._note(
                    uid,
                    head
                    + (
                        f"法官判{vd}{rsx}：不冷却"
                        if vd in ("放过", "保留")
                        else "法官没判成：从轻放过 不冷却"
                        if not vd
                        else f"法官判{vd}，但核对下来他冲你说的话不够：放过 不冷却"
                    ),
                )
            elif res == "冷却":
                self._note(
                    uid,
                    head
                    + f"法官判{vd}{rsx}"
                    + ("，核对下来不够删除" if vd == "删除" else "")
                    + f"：你们冷却到 {md(till)}",
                )
        if not self.on("notify"):
            return
        lines = [
            f"【法庭·拉黑庭 {cid}·{stage}】{self._who(name, uid)}",
            f"{by} {md(t0)} 写的原因：{why}（先不回他、等法官判）",
        ]
        pr = str((self.store.case(cid) or {}).get("protect") or "")
        if pr:  # v0.4.0（court-C6）：QQ 给的群身份（「他是这个群的群主」）
            lines.append(f"他{pr}：只走一审（最重冷却）、冷却中不收证据、不会被删除")
        if v:
            lines.append(self._judge_line(v, meta, cp, wiped))
        lines.append(
            f"结果：{self._did(res, rwhy, out, till)}"
            + (
                f"（降级：{rwhy}）"
                if rwhy and res in ("放过", "冷却") and v and not out.get("broken")
                else ""
            )
            + (f"（{rwhy}）" if out.get("broken") else "")
        )
        if out.get("judged"):
            lines.append(f"他被判过 {out['judged']} 次（冷却 / 删除都算）")
        if ok and not wiped:
            lines.append(
                "被引用的原话："
                + "；".join(
                    f"#{m.get('n')} {md(m.get('t'))}「{_clip(m.get('text'), 40)}」"
                    for m in ok[:4]
                )
            )
        if res != "撤销了":
            lines.append(self.UNDO.format(uid=uid))
        sent = await self.io.notify("\n".join(lines))
        if res == "删除" and sent and not wiped:  # v0.4.0 批 6（court-06）：判删除 → 通知后面跟一张卡片（核实过的原话）
            self._card(uid, name, ok, conv)

    # ───────── 冷却中：收证据 → 去抖 → 再审 ─────────
    def evidence(self, uid, item, now=None):
        """审理中（占位）/ 冷却中的人冲机器人说的一句 → 收进案子（只当证据）→ 收了没有；收了 → 冷却中的案子去抖再审
        item：{t, mid, conv, tag, text}；认 AI 认出的机器人、白名单（案子不收证据）、删过数据的案子 → 不收"""
        if not self.on("enabled") or not self.on("retrial"):
            return False
        uid = str(uid or "")
        st = self.store
        if not st.cooling(uid, now) or st.is_blocked_forever(uid):
            return False
        c = st.ev_case(uid, now)
        if not c or self.io.is_ai(uid):
            return False
        if not st.add_ev(c["id"], item, now):
            return False
        pre = bool((((st.case(c["id"]) or {}).get("ev") or [{}])[-1]).get("pre"))
        self.log(
            f"{self._wl(c.get('name') or '', uid)}在{'审理' if c.get('state') == '审理中' else '冷却'}中冲机器人说的话 → 只当证据收进案子 {c['id']}"
            f"（{item.get('tag')}；机器人看不到、不回"
            + ("；通知还没发到他手里：只当背景、不能引用、不为它再审" if pre else "")
            + "）"
        )
        if c.get("state") == "冷却中":
            self._rt_kick(c["id"])
        return True

    def _rt_kick(self, cid):
        """冷却中有了没审过的证据 → 这个案子的再审去抖任务（一个案子一个；已经在等的不另起）"""
        t = self.tasks.get(cid)
        if t is not None and not t.done():
            return t
        t = self._spawn(self._rt_watch(cid))
        if t is not None:
            self.tasks[cid] = t
        if len(self.tasks) > 200:
            for k in [k for k, x in self.tasks.items() if x.done()]:
                self.tasks.pop(k, None)
        return t

    async def _rt_watch(self, cid):
        """再审的去抖：最后一句之后安静满 retrial_quiet_sec 秒 → 再审一次；又说了 → 接着等；
        冷却到点 / 撤销了 / 删了数据 / 再审用完 / 已经永久不理 / 再审关了 → 不再审（冷却到点的顺手结案）"""
        st = self.store
        while True:
            c = st.case(cid) or {}
            uid = str(c.get("uid") or "")
            now = self.clock()
            if (
                not c
                or c.get("wiped")
                or c.get("state") != "冷却中"
                or not uid
                or st.is_blocked_forever(uid)
            ):
                return
            if not self.on("enabled") or not self.on("retrial"):
                return
            cu = st.cooling(uid, now)
            if not cu or float(c.get("cool_until") or 0) <= now:
                st.sweep(now)
                return
            if len(c.get("retrials") or []) >= max(0, int(st.f("retrial_max"))):
                return
            if not st.ev_due(c):
                return
            wait = float(c.get("ev_last") or 0) + st.f("retrial_quiet_sec") - now
            if wait > 0:
                await asyncio.sleep(min(wait, max(0.05, cu - now)) + 0.05)
                continue
            if not await self._retrial(cid):
                return

    def _rt_dossier(self, c, now):
        uid = str(c.get("uid"))
        where = where_map()
        where(c.get("conv"))
        ev = [
            dict(x, uid=uid, where=where(str(x.get("conv") or "")))
            for x in c.get("ev") or []
            if isinstance(x, dict)
        ]
        return {
            "stage": STAGE_RE,
            "uid": uid,
            "name": c.get("name") or "",
            "close": False,
            "ai": False,
            "now": now,
            "limit": EV_MAX,
            "ev": ev,
            "told": self.store.case_told_at(c.get("id")),  # v0.3.1：通知发到他手里的时间（之前说的 ev 里标着 pre）
            "orig": {
                "t": c.get("t"),
                "why": c.get("why"),
                "by": c.get("by") or "机器人",
                "stage": c.get("stage") or STAGE1,
                "verdict": c.get("verdict"),
                "reason": c.get("reason"),
                "quotes": c.get("quotes") or [],
                "until": c.get("cool_until"),
            },
        }

    async def _retrial(self, cid):
        """再审一次：卷宗 = 立案时的情况 + 冷却期间他冲机器人说的话（单独编号）→ 法官判 删除 / 不动 →
        锁里：核对引用（冷却期间至少 1 句、加上立案时核实过的一共 ≥ retrial_min_total；像道歉的不算）→ 删除 / 不动
        没判成 = 不动；删除（或者撤销了 / 已经永久不理）才告诉管理员 → 这次开审了没有"""
        st = self.store
        now = self.clock()
        c = st.retrial_begin(cid, now)
        if not c:
            return False
        uid, k = str(c.get("uid")), len(c.get("retrials") or []) + 1
        v, fail, meta = None, "", {}
        try:
            v = await self._judge(
                self._rt_dossier(c, now), c.get("conv") or "", uid, meta
            )
            if not v.get("ok"):
                fail = v.get("why") or "法官没判成"
        except asyncio.CancelledError:
            raise
        except asyncio.TimeoutError:
            fail = "法官超时"
        except Exception as e:
            fail = f"法官出错（{type(e).__name__}）"
        out = None
        async with self.lock:
            try:
                out = await self._rt_exec(cid, c, k, v, fail, meta)
            except Exception as e:
                self.log(f"再审执行出错：{e!r}"[:150])
                st.retrial_end(
                    cid,
                    {
                        "t": int(self.clock()),
                        "k": k,
                        "verdict": "",
                        "result": "不动",
                        "why": f"执行出错（{type(e).__name__}）",
                    },
                )
        if out and out.get("result") not in ("不动",):
            try:
                await self._rt_tell(cid, c, k, out)
            except Exception as e:
                self.log(f"再审告诉管理员出错：{e!r}"[:120])
        return True

    async def _rt_exec(self, cid, c, k, v, fail, meta):
        st = self.store
        now = self.clock()
        uid, conv = str(c.get("uid")), str(c.get("conv") or "")
        t0 = float(c.get("t") or 0)
        name, why, by = c.get("name") or "", c.get("why") or "", c.get("by") or "机器人"
        table = (v or {}).get("table") or {}
        ok, cp, extra = [], {"n": 0, "days": 0, "why": ""}, {}
        wiped = bool((st.case(cid) or {}).get("wiped"))
        if wiped:
            name, why = "", WIPED
        if st.pardoned_at(uid) >= t0:
            res, rwhy = "撤销了", "管理员撤销了"
        elif st.is_blocked_forever(uid):
            res, rwhy = "已经在名单里", ""
        elif not st.cooling(uid, now):
            res, rwhy = "不动", "冷却已经到点了"
        elif fail:
            res, rwhy = "不动", f"法官没判成（{fail}）"
        else:
            ok = st.verify(v.get("cites"), table, uid, now)
            cp = st.trial_caps(
                STAGE_RE, v.get("verdict"), ok, prior=int(c.get("n_ok") or 0),
                prior_ts=[q.get("t") for q in c.get("quotes") or [] if isinstance(q, dict)],
                told=bool(st.case_told_at(cid)),  # （11-10 v0.3.1 审查 VP1-2）删除另加的门槛：通知到了、一共几句、分布在几天
            )
            ok = cp.get("ok", ok)
            res, rwhy = cp["result"], cp["why"]
            if res == "删除" and not self.on("second"):  # （11-10 v0.3.1 审查 VP1-5）说明写的是关了二审「永远不会被判删除」，以前再审照样删
                res, rwhy = "不动", "配置「冷却过的人再被立案：二审」关着：不判删除（照旧冷却）"
        friend = None
        if res == "删除":  # 先查好友（要 await）—— 保护、每天上限都在查完以后看
            friend = await self._friend_of(uid)
            if not wiped and (st.case(cid) or {}).get("wiped"):
                wiped, name, why = True, "", WIPED
            pw = self._keep_safe(uid)
            if pw:
                res, rwhy, ok = "不动", pw, []
        if res == "删除":
            dn, daily = st.deleted_today(now), max(0, int(st.f("delete_daily")))
            if dn >= daily:
                res, rwhy = (
                    "不动",
                    f"今天已经删除了 {dn} 个（每天最多 {daily} 个）：照旧冷却",
                )
        if res == "删除":
            extra = await self._remove(
                cid, conv, uid, name, why, t0, ok, now, None, by, friend
            )
            res, rwhy = extra.get("result") or res, extra.get("why") or rwhy
            if extra.get("wiped"):
                wiped, name, why, ok = True, "", WIPED, []
            if res == "冷却":  # 名单写不进去：照旧冷却（再审里等于不动）
                res = "不动"
        vd = (v or {}).get("verdict", "") if (v and not fail) else ""
        rec = {
            "t": int(now),
            "k": k,
            "verdict": vd,
            "kind": (v or {}).get("kind", "") if vd else "",
            "reason": "" if wiped else ((v or {}).get("reason", "") if vd else ""),
            "cites": list((v or {}).get("cites") or []) if vd else [],
            "n_ok": cp.get("n", 0),
            "result": res,
            "why": rwhy,
            "model": meta.get("model", ""),
            "ms": meta.get("ms") or (v or {}).get("ms") or 0,
        }
        for f in ("friend", "wipe"):
            if extra.get(f):
                rec[f] = extra[f]
        fields = {}
        if res == "删除":
            fields = {
                "state": "结案",
                "result": res,
                "end": f"再审第 {k} 次判删除",
                "closed": int(now),
            }
        st.retrial_end(cid, rec, **fields)
        self.log(
            f"案子 {cid} 再审第 {k} 次{self._wl(name, uid)}："
            + (
                f"法官判 {vd}（{rec['kind']}：{self._pv(rec['reason'])}）引用 {rec['cites']} 核实 {cp.get('n', 0)} 句 → "
                if vd
                else ""
            )
            + res
            + (f"（{rwhy}）" if rwhy else "")
        )
        return {
            "result": res,
            "why": rwhy,
            "v": v if vd else None,
            "ok": [] if wiped else ok,
            "cp": cp,
            "meta": meta,
            "wiped": wiped,
            "judged": extra.get("judged") or 0,
            "friend": extra.get("friend", ""),
            "wipe": extra.get("wipe", ""),
            "n_ev": len(c.get("ev") or []),
        }

    async def _rt_tell(self, cid, c, k, out):
        """再审判了删除（或者撤销了 / 已经永久不理）→ 私聊告诉管理员"""
        res, rwhy, v, ok, cp, meta = (
            out.get("result"),
            out.get("why") or "",
            out.get("v"),
            out.get("ok") or [],
            out.get("cp") or {},
            out.get("meta") or {},
        )
        uid = str(c.get("uid"))
        wiped = bool(out.get("wiped"))
        name, why = ("", WIPED) if wiped else (c.get("name") or "", c.get("why") or "")
        if res == "删除" and not wiped:  # v0.2.0：私聊告诉他（真删好友的那种删之前已经说过了）
            try:
                await self.case_notice(cid, uid, "删除", 0, STAGE_RE, (v or {}).get("kind") or "",
                                       friend_del=out.get("friend") == "删了")
            except Exception as e:
                self.log(f"告诉他结果出错：{e!r}"[:120])
        if not self.on("notify"):
            return
        did = {
            "删除": f"删除：永久不理他（所有群和私聊都不理、他再加好友自动拒绝）；删好友：{out.get('friend') or '—'}；清数据：{out.get('wipe') or '—'}",
            "撤销了": f"你撤销了 → 不执行（{rwhy}）",
            "已经在名单里": "他已经在永久不理的名单里了 → 不再执行",
        }.get(res, res)
        lines = [
            f"【法庭·拉黑庭 {cid}·再审第 {k} 次】{self._who(name, uid)}",
            f"{c.get('by') or '机器人'} {md(c.get('t'))} 写的原因：{why}；冷却到 {md(c.get('cool_until'))}，"
            f"这期间他冲机器人说了 {out.get('n_ev') or 0} 句（机器人看不到、没回），说完安静了 → 再审",
        ]
        if v:
            lines.append(
                self._judge_line(
                    v,
                    meta,
                    cp,
                    wiped,
                    f"（冷却期间）+ 立案时 {int(c.get('n_ok') or 0)} 句",
                )
            )
        lines.append(f"结果：{did}")
        if out.get("judged"):
            lines.append(f"他被判过 {out['judged']} 次（冷却 / 删除都算）")
        if ok and not wiped:
            lines.append(
                "被引用的原话（冷却期间）："
                + "；".join(
                    f"#{m.get('n')} {md(m.get('t'))}「{_clip(m.get('text'), 40)}」"
                    for m in ok[:4]
                )
            )
        if res != "撤销了":
            lines.append(self.UNDO.format(uid=uid))
        sent = await self.io.notify("\n".join(lines))
        if res == "删除" and sent and not wiped:  # v0.4.0 批 6（court-06）：再审判删除 → 通知后面跟一张卡片（冷却期间核实过的原话）
            self._card(uid, name, ok, c.get("conv") or "")

    # ───────── v0.4.0 批 6（court-06）通知后面的聊天记录卡片 ─────────
    @staticmethod
    def _card_items(ms, n=CARD_MAX):
        """卡片里的那几条（按时间；他的原话）→ [{mid, t, text}]（mid 没有 = ""：外壳用记下的字重建）"""
        out = []
        rows = sorted([m for m in ms or [] if isinstance(m, dict)], key=lambda m: float(m.get("t") or 0))
        for m in rows[-max(1, int(n)):]:
            mid = m.get("mid")
            mid = "" if mid in (None, "", 0, "0") else str(mid)
            txt = _clip(m.get("text"), 200)
            if mid or txt:
                out.append({"mid": mid, "t": m.get("t"), "text": txt})
        return out

    def _card(self, uid, name, ms, conv="", n=CARD_MAX):
        """给管理员的私聊通知后面跟一张合并转发卡片（他的原消息）→ 起了没有。
        只在外壳给了 io.card、开着 notify_card 时；后台发（不耽误告诉他结果、不耽误门口）；卡片的内容不进日志"""
        fn = getattr(self.io, "card", None)
        if not callable(fn) or not self.on("notify_card"):
            return False
        items = self._card_items(ms, n)
        if not items:
            return False
        try:
            r = fn(str(uid), str(name or ""), items, str(conv or ""))
        except Exception as e:
            self.log(f"聊天记录卡片没发成（{type(e).__name__}）")
            return False
        if asyncio.iscoroutine(r):
            return self._spawn(r) is not None
        return bool(r)

    # ───────── 重启收尾 ─────────
    def boot_now(self):
        """一开机马上做（不等平台连上）：卡在「审理中」的（上次庭审到一半重启了）先把冷却写上 —— 占位到点以后他就又被回了；
        庭审期间被撤销的 / 重启前已经执行了的不碰（boot 里收尾）→ 写了几个"""
        st = self.store
        n = 0
        for c in st.stuck_cases():
            uid = str(c.get("uid") or "")
            if float(c.get("t") or 0) >= self.start_ts or not uid:
                continue
            if (st.blocked_list().get(uid) or {}).get("case") == c.get("id"):
                continue
            if c.get("pardoned") or st.pardoned_at(uid) >= float(c.get("t") or 0):
                continue
            if st.start_cool(
                uid,
                c.get("name") or "",
                c.get("why") or "",
                c.get("conv") or "",
                now=float(c.get("t") or self.clock()),
                case=c.get("id"),
                by=c.get("by") or "机器人",
            ):
                n += 1
        return n

    async def boot(self, wait=0.0):
        """开机收尾（平台连上以后一次）：
        ① 真删好友进行中的（调用期间重启了）→ 查一次好友列表，记 删了 / 没删 / 不确定
        ② 卡在「审理中」的：重启前已经执行了 → 照实记；庭审期间撤销了 → 结案、不冷却；没执行 → 没判成：冷却（从立案那一刻算）、不升级
        ③ 冷却中的案子：再审到一半重启了 → 那次按不动记；冷却到点了 → 结案；还有没审的证据 → 接着等他说完再审（证据不丢）
        ①② 有的话私聊告诉管理员一次；只管这次开机之前的 → 收尾了几件"""
        if wait:
            await asyncio.sleep(wait)
        st = self.store
        told, done = [], {}
        for p in st.pending_open():
            if float(p.get("t") or 0) >= self.start_ts:
                continue
            try:
                fs = await self.io.is_friend(p.get("uid"))
            except Exception:
                fs = None
            res = "删了" if fs is False else ("没删" if fs is True else "不确定")
            st.pending_end(p.get("uid"), p.get("day"), res, "重启后核实")
            if p.get("case"):
                done[str(p["case"])] = res
                st.note_delete_update(p["case"], friend=res)
            told.append(
                f"删 {p.get('uid')} 好友的时候插件重启了 → 开机查了好友列表：{res}"
            )
        for c in st.stuck_cases():
            if float(c.get("t") or 0) >= self.start_ts:
                continue
            uid = str(c.get("uid") or "")
            e = st.blocked_list().get(uid) or {}
            if e.get("case") == c.get("id") or str(c.get("id")) in done:
                st.close_case(
                    c["id"],
                    result="删除",
                    result_why="重启前已经执行了（结案的记录没写完，开机补上）",
                )
                told.append(
                    f"案子 {c.get('id')}「{c.get('name')}」({uid})：重启前已经执行了 → 删除（记录开机补上了）"
                )
                continue
            if c.get("pardoned") or st.pardoned_at(uid) >= float(c.get("t") or 0):
                st.close_case(
                    c["id"],
                    result="撤销了",
                    result_why="管理员撤销了（庭审到一半插件重启了）",
                    ev=[],
                )
                self.log(
                    f"开机：案子 {c.get('id')} 庭审期间管理员撤销了 → 结案、不冷却"
                )
                continue
            u2 = (
                st.start_cool(
                    uid,
                    c.get("name") or "",
                    c.get("why") or "",
                    c.get("conv") or "",
                    now=float(c.get("t") or self.clock()),
                    case=c.get("id"),
                    by=c.get("by") or "机器人",
                )
                or 0
            )
            st.close_case(
                c["id"],
                result="没判成",
                result_why="重启（庭审到一半插件重启了）",
                cool_until=int(u2 or c.get("cool_until") or 0),
                ev=[],
            )
            if u2 > self.clock():
                self._note(
                    uid,
                    self._head(
                        c.get("by") or "机器人", c.get("t"), c.get("why") or "没写原因"
                    )
                    + f"系统让你们冷却到 {md(u2)}；法官没判成（插件重启了）：只冷却 不升级",
                )
            self.log(
                f"开机：案子 {c.get('id')}（{c.get('stage') or STAGE1}）上次没审完 → 没判成（重启），冷却到 {md(u2) or '（已经到点）'}"
            )
            told.append(
                f"案子 {c.get('id')}「{c.get('name')}」({uid})：庭审到一半插件重启了 → 没判成，不升级（冷却到 {md(u2) or '已经到点'}）"
            )
        st.sweep()
        for c in st.cooling_cases():
            rr = c.get("rt_run")
            if rr and float(rr) < self.start_ts:
                st.retrial_end(
                    c["id"],
                    {
                        "t": int(self.clock()),
                        "k": len(c.get("retrials") or []) + 1,
                        "verdict": "",
                        "result": "不动",
                        "why": "重启（再审到一半插件重启了）",
                    },
                )
                self.log(
                    f"开机：案子 {c.get('id')} 上次再审到一半插件重启了 → 这次再审按不动记"
                )
            c2 = st.case(c["id"]) or {}
            if self.on("retrial") and st.ev_due(c2):
                self._rt_kick(c["id"])
        if told and self.on("notify"):
            await self.io.notify("【法庭·拉黑庭】开机收尾：\n" + "\n".join(told[:8]))
        return len(told)

    # ───────── 撤销 / 申诉 / 删数据 ─────────
    def unblock(self, uid, by="管理员"):
        """撤销（管理员指令 / 面板）：解除冷却 / 永久不理、清掉「冷却过」、记撤销时间 → 撤掉的那一项 / None
        正在等的再审去抖自己会看到案子结了、不再审；正在审的那一次执行前会看到撤销了、不执行"""
        uid = re.sub(r"\D", "", str(uid or ""))
        e = self.store.unblock(uid, by)
        if e is not None:
            self.log(
                f"{by}撤销了 {self._ul(uid)} 的{e.get('what')}（解除冷却 / 永久不理、清掉冷却过，之前的不再算）"
            )
            self.store.take_notes(
                uid
            )  # 以前留给模型的那几行（法官判冷却…）作废，换成撤销这一行
            self._note(
                uid, f"管理员 {md(self.clock())} 撤销了对他的{e.get('what')}：照常回他"
            )
            self._spawn(self._pardon_notice(uid, e))  # v0.2.0：告诉他撤销了
        return e

    def clear_cooled(self, uid, by="管理员"):
        """清掉「冷却过」（v0.4.0 court-09；/法庭 清掉、面板「冷却过 → 清掉」）：以后再被立案从一审开始 →
        (清掉的那一项, "") / (None, 为什么没清)。不是撤销：不解除永久不理 / 冷却、不记撤销时间（之前的线索、案子照旧算）、
        不动案子和证据、不给模型留话、不私聊告诉他"""
        uid = re.sub(r"\D", "", str(uid or ""))
        e, why = self.store.clear_cooled(uid, by)
        if e is not None:
            self.log(f"{by}清掉了 {self._ul(uid)} 的「冷却过」（以后再被立案从一审开始；不是撤销，不通知他）")
        return e, why

    def unblock_preview(self, uid, now=None):
        """v0.4.0 批 9（面板「撤销」先预览，统一做法一.4）：现在撤销会动哪些、会不会私聊告诉他 —— 只读（不写 block.json、不通知、不记 tries）。
        会不会告诉他跟 _pardon_notice 一样判：衔接 / 告诉他开着、不是管理员 / 认 AI 认出的机器人、在冷却 / 永久不理、这段冷却或判决告诉过他
        → {"what": 永久不理 / 冷却 / 审理中 / 冷却过 / ""（不在名单上）, "tell": 会私聊告诉他吗, "why_not": 不告诉的原因,
           "case": 案号, "cooled": 也有「冷却过」吗（一起清掉）, "live_case": 还开着的案子（审理中 / 冷却中：结案、收的证据作废）}"""
        uid = re.sub(r"\D", "", str(uid or ""))
        now = float(now if now is not None else self.clock())
        st = self.store
        out = {"what": "", "tell": False, "why_not": "", "case": "", "cooled": False, "live_case": ""}
        if not uid:
            return out
        g = st.gate(uid, now)
        e = {}
        if g == "blocked":
            e, what = st.blocked_list().get(uid) or {}, "永久不理"
        elif g in ("hold", "cool"):
            e, what = st.cool_list(now).get(uid) or {}, ("审理中" if g == "hold" else "冷却")
        else:
            what = ""
        cooled = isinstance(st.d["cooled"].get(uid), dict)
        if not what and cooled:
            what = "冷却过"
        if not what:
            return out
        live = next((c for c in st.cases(uid=uid) if c.get("state") in ("审理中", "冷却中")), None)
        out.update(what=what, case=str(e.get("case") or ""), cooled=cooled, live_case=str((live or {}).get("id") or ""))
        if not (self.on("bridge") and self.on("tell_user")):
            out["why_not"] = "配置里「告诉他」关着"
        elif self._no_tell(uid):
            out["why_not"] = "他是管理员 / 认 AI 认出的机器人"
        elif what not in ("冷却", "永久不理"):
            out["why_not"] = "案子还在审、还没告诉过他" if what == "审理中" else "只剩「冷却过」"
        elif not self._told_cool(uid, e):
            out["why_not"] = "这次的冷却 / 判决没告诉过他"
        else:
            out["tell"] = True
        return out

    # ───────── v0.2.0 告诉他（系统消息；不是机器人说话、不过模型、不进对话记录）─────────
    def _nm(self):
        return _clip(self.cfg.get("notice_name"), 12) or "机器人"

    async def _say(self, uid, text):
        fn = getattr(self.io, "tell", None)
        if not callable(fn) or not text:
            return False
        try:
            return bool(await fn(str(uid), text))
        except Exception as e:
            self.log(f"私聊告诉他出错：{e!r}"[:120])
            return False

    def _no_tell(self, uid):
        """不给他发：关着 / 管理员 / 认 AI 认出的机器人"""
        try:
            return (not self.on("tell_user")) or bool(self.io.is_admin(uid)) or bool(self.io.is_ai(uid))
        except Exception:
            return True

    def _told_case(self, cid):
        return bool(cid) and any(self.store.was_told(f"case:{cid}:{r}") for r in ("冷却", "没判成", "删除"))

    async def case_notice(self, cid, uid, res, until=0, stage=STAGE1, kind=None, friend_del=False):
        """判了（冷却 / 没判成 / 删除）→ 私聊告诉他一次（同一个案子同一个结果只说一次）→ 发出去了没有"""
        uid = str(uid or "")
        if res not in ("冷却", "没判成", "删除") or not uid or self._no_tell(uid):
            return False
        key = f"case:{cid}:{res}"
        if self.store.was_told(key) or key in self._sending:
            return False
        if kind is None:
            kind = str((self.store.case(cid) or {}).get("kind") or "")
        self._sending.add(key)  # 正在发（同一件事别同时发两次）；发出去了才记「告诉过」—— 没发出去的，他下次私聊机器人时再补
        try:
            ok = await self._say(uid, verdict_text(res, until, stage, kind, self._nm(), friend_del))
            if ok:
                self.store.mark_told(key)
                if res == "冷却":  # （11-10 v0.3.1 审查 VP1-2）记下通知发到他手里的时间：这之后他还继续说的才能当加重的依据
                    self.store.mark_case_told(cid, self.clock())
            elif callable(getattr(self.io, "tell", None)):  # v0.4.0 批 6：试过、没发到他手里（群里那条一次性提示只认这个）
                self.store.mark_told(f"miss:{key}")
        finally:
            self._sending.discard(key)
        self.log(f"案子 {cid}（{stage}）的结果私聊告诉他了：{res}" if ok else f"案子 {cid}（{stage}）的结果没发出去（可能不是好友；他下次私聊机器人时再补）")
        return ok

    async def delete_notice(self, cid, uid, stage=STAGE2, kind=""):
        """真删好友之前：先私聊告诉他（结果、以后会怎样、删了以后怎么申诉）→ 等 delete_notice_wait 秒 → 回去接着删（发不出去也照删）"""
        ok = await self.case_notice(cid, uid, "删除", 0, stage, kind, friend_del=True)
        if ok:
            await asyncio.sleep(max(0.0, self._f("delete_notice_wait")))
        return ok

    async def block_notice(self, uid, now=None):
        """冷却中 / 永久不理的人私聊机器人：判了什么还没告诉过他 → 告诉他（有案子：那条结果；没案子：一句「暂停中」）；审理中不说"""
        uid = str(uid or "")
        if not uid or self._no_tell(uid) or not self.on("enabled"):
            return False
        st = self.store
        now = float(now if now is not None else self.clock())
        g = st.gate(uid, now)
        if g == "blocked":
            e, res, until = st.blocked_list().get(uid) or {}, "删除", 0.0
        elif g == "cool":
            e = st.cool_list(now).get(uid) or {}
            res, until = "冷却", float(e.get("until") or 0)
        else:
            return False
        cid = str(e.get("case") or "")
        if cid:
            if self._told_case(cid):
                return False
            c = st.case(cid) or {}
            if c.get("wiped"):
                return False
            if res == "冷却" and c.get("result") == "没判成":
                res = "没判成"
            return await self.case_notice(cid, uid, res, until, c.get("stage") or STAGE1, friend_del=c.get("friend") == "删了")
        key = f"cool:{uid}:{int(float(e.get('t') or 0))}"
        if st.was_told(key):
            return False
        st.mark_told(key)
        return await self._say(uid, verdict_text(res, until, "", "", self._nm()))

    def _night(self, now):
        """夜里不打扰（bridge_night「0-8」）：钟点按 AstrBot 配的时区算（v0.4.0 court-C4；外壳没设 = 本机时间）"""
        m = re.match(r"\s*(\d{1,2})\s*[-~～到至]\s*(\d{1,2})\s*$", str(self.cfg.get("bridge_night") or ""))
        if not m:
            return False
        a, b = int(m.group(1)) % 24, min(24, int(m.group(2)))  # 「0-24」= 整天
        h = ck.hour(now)
        return (a <= h < b) if a <= b else (h >= a or h < b)

    def _told_cool(self, uid, e):
        """这段冷却告诉过他吗（没告诉过 = 他不知道自己在冷却 → 到点也不说）"""
        cid = str(e.get("case") or "")
        if cid:
            return self._told_case(cid)
        return self.store.was_told(f"cool:{uid}:{int(float(e.get('t') or 0))}")

    async def cool_end_scan(self, now=None):
        """定时（外壳每分钟）：冷却到点了、告诉过他在冷却的 → 告诉他恢复了；夜里到点的先记着（早上再说；他先来找机器人就先说）→ 说了几个"""
        if not (self.on("enabled") and self.on("bridge") and self.on("tell_user")):
            return 0
        now = float(now if now is not None else self.clock())
        st, n = self.store, 0
        night = self._night(now)
        for uid, e in st.cool_ends(now):
            key = f"end:{uid}:{int(float(e.get('until') or 0))}"
            if st.was_told(key) or st.gate(uid, now) or self._no_tell(uid) or not self._told_cool(uid, e):
                if st.was_told(key):
                    self.due.pop(uid, None)
                continue
            if night:
                self.due[uid] = e
                continue
            if await self._end_notice(uid, e, key):
                n += 1
        return n

    async def _end_notice(self, uid, e, key):
        st = self.store
        self.due.pop(uid, None)
        if st.was_told(key):
            return False
        st.mark_told(key)
        f = e.get("found") if isinstance(e.get("found"), dict) else {}
        n = int(f.get("p") or 0) + int(f.get("g") or 0)
        warn = self.on("second") and bool(st.cooled_of(uid)) and not self.io.protected(uid)
        ok = await self._say(uid, end_text(n, warn, self._nm(), st.cooled_days()))
        self.log(f"{self._ul(uid)} 的冷却到点了 → 私聊告诉他恢复了" + ("" if ok else "（没发出去：可能不是好友）"))
        return ok

    async def cool_end_now(self, uid, now=None):
        """他来找机器人了（群里 / 私聊、说什么都算；外壳每条消息都问一次）：冷却已经到点、到点那条还没发
        （夜里到点先记着的 / 定时还没扫到的）→ 先发，机器人再回他 → 发了没有"""
        uid = str(uid or "")
        if not uid or not (self.on("enabled") and self.on("bridge") and self.on("tell_user")):
            return False
        now = float(now if now is not None else self.clock())
        st = self.store
        e = st.cool_end_of(uid, now)
        if not e:
            self.due.pop(uid, None)
            return False
        key = f"end:{uid}:{int(float(e.get('until') or 0))}"
        if st.was_told(key) or st.gate(uid, now) or self._no_tell(uid) or not self._told_cool(uid, e):
            self.due.pop(uid, None)
            return False
        return await self._end_notice(uid, e, key)

    async def notice_backfill(self, now=None, hours=72):
        """开机以后补一次（照作者自己的机器人 v1.17.26）：正在冷却、案子是 hours 小时内判的、结果还没告诉过他
        （升级之前判的 / 当时没发出去的 / 庭审到一半重启了的）→ 告诉他 → 补了几个"""
        if not (self.on("enabled") and self.on("tell_user")):
            return 0
        now = float(now if now is not None else self.clock())
        st, n = self.store, 0
        for uid, e in st.cool_list(now).items():
            cid = str(e.get("case") or "")
            c = st.case(cid) if cid else None
            if not c or c.get("wiped") or c.get("result") not in ("冷却", "没判成"):
                continue
            if now - float(c.get("t") or e.get("t") or 0) > hours * 3600 or self._told_case(cid) or self._no_tell(uid):
                continue
            if await self.case_notice(cid, uid, c.get("result"), float(e.get("until") or 0), c.get("stage") or STAGE1):
                n += 1
        if n:
            self.log(f"开机以后补告诉了 {n} 个冷却中的人法庭的结果")
        return n

    async def _pardon_notice(self, uid, e):
        """管理员撤销了 → 告诉他（只说正在冷却 / 永久不理的、告诉过他的；早就到期的、只剩「冷却过」的不说）"""
        if not (self.on("bridge") and self.on("tell_user")) or self._no_tell(uid):
            return False
        what = str(e.get("what") or "")
        if what not in ("冷却", "永久不理") or not self._told_cool(uid, e):
            return False
        st = self.store
        key = f"pardon:{uid}:{int(st.pardoned_at(uid))}"
        if st.was_told(key):
            return False
        st.mark_told(key)
        cid = str(e.get("case") or "")
        appealed = any(str(a.get("uid")) == uid and (not cid or str(a.get("case") or "") == cid) for a in st.appeals(500))
        f = e.get("found") if isinstance(e.get("found"), dict) else {}
        n = int(f.get("p") or 0) + int(f.get("g") or 0)
        ok = await self._say(uid, pardon_text(what, appealed, bool(cid), n, self._nm()))
        self.log(f"{self._ul(uid)} 的{what}撤销了 → 私聊告诉他" + ("" if ok else "（没发出去：可能不是好友）"))
        return ok

    def state_line(self, uid, now=None):
        """申诉 / 面板：他现在是什么情况（一行）"""
        st = self.store
        uid = str(uid)
        g = st.gate(uid, now)
        if g == "blocked":
            e = st.blocked_list().get(uid) or {}
            c = st.case(str(e.get("case") or "")) or {}
            return (
                f"永久不理（{md(e.get('t'))} 起；案子 {e.get('case') or '—'}·{c.get('stage') or '—'}：法官判 {c.get('verdict') or '—'}"
                + (f"（{_clip(c.get('reason'), 40)}）" if c.get("reason") else "")
                + f"；写的原因：{e.get('why') or '—'}）",
                str(e.get("case") or ""),
            )
        if g in ("hold", "cool"):
            c0 = st.cool_list(now).get(uid) or {}
            c = st.case(str(c0.get("case") or "")) or {}
            if g == "hold":
                return (
                    f"审理中（法官还没判；案子 {c0.get('case') or '—'}；写的原因：{c0.get('why') or '—'}）",
                    str(c0.get("case") or ""),
                )
            return (
                f"冷却到 {md(c0.get('until'))}（案子 {c0.get('case') or '—'}·{c.get('stage') or '—'}：法官判 {c.get('verdict') or '—'}"
                + (f"（{_clip(c.get('reason'), 40)}）" if c.get("reason") else "")
                + f"；写的原因：{c0.get('why') or '—'}）",
                str(c0.get("case") or ""),
            )
        return "", ""

    def _appeal_sent(self, uid):
        """他之前那条申诉私聊通知到管理员了没有（老记录没记 = 当通知到了，回执照旧）"""
        a = self.store.last_appeal(uid) or {}
        return bool(a.get("sent", 1))

    def _recent_own(self, uid, cid="", now=None, n=APPEAL_CARD):
        """申诉那张卡片：他最近冲机器人说的 n 条（拉黑庭记的 [本人→机器人] + 这个案子冷却期间收的证据；同一条只算一次）"""
        st = self.store
        rows, seen = [], set()
        ev = (st.case(str(cid)) or {}).get("ev") if cid else None
        for m in list(self.msglog.msgs_for(uid, now=now)) + [x for x in ev or [] if isinstance(x, dict)]:
            if not isinstance(m, dict) or m.get("tag") != TAG_OWN:
                continue
            k = str(m.get("mid") or "") or f"{m.get('t')}|{m.get('text')}"
            if k in seen:
                continue
            seen.add(k)
            rows.append(m)
        rows.sort(key=lambda m: float(m.get("t") or 0))
        return rows[-max(1, int(n)):]

    async def appeal(self, uid, name, text, src="指令", now=None):
        """被冷却 / 永久不理的人申诉 → 私聊转给管理员（带案子情况）→ {"ok", "why", "notified"}
        法庭不审申诉；同一个案子只转一次、同一个人 appeal_days 天里最多转一次；申诉的这句不当证据（不进再审）。
        v0.4.0 批 6（court-01）：notified = 私聊真的通知到管理员了（通知关着 / 没有能私聊的管理员 / 发不出去 → False，why 写没通知到；
          申诉照样记下、占名额 —— 管理员在面板和 /法庭 申诉 里看得到）；又申诉（again）的 notified = 之前那条通知到了没有。
          通知到了 → 后面跟一张卡片（他最近冲机器人说的 5 条；court-06）"""
        if not self.on("enabled") or not self.on("appeal"):
            return {"ok": False, "why": "申诉关着"}
        uid = str(uid or "")
        st = self.store
        line, cid = self.state_line(uid, now)
        if not line:
            return {"ok": False, "why": "他现在没被冷却、也不是永久不理的人"}
        okk, why = st.appeal_check(uid, cid, now)
        if not okk:
            self.log(f"{self._wl(name, uid)}申诉：{why} → 这次不转")
            return {"ok": False, "why": why, "again": True, "notified": self._appeal_sent(uid)}
        text = _clip(text, 200)
        st.add_appeal(uid, cid, text, src, now, name=name, state=line[:60])
        self.log(
            f"{self._wl(name, uid)}申诉（{src}）→ 转给管理员：「{self._pv(text)}」"
        )
        sent = False
        if self.on("notify"):
            try:
                sent = bool(
                    await self.io.notify(
                        "\n".join(
                            [
                                f"【法庭·申诉】{self._who(name, uid)}（{src}）：「{text or '（没写理由）'}」",
                                f"他现在：{line}",
                                f"要撤：/法庭 撤销 {uid}（或者 {PANEL_AT}里点「撤销」）。法庭不审申诉；他收不到机器人的回话"
                                + (
                                    "（只收到一条「已转给管理员」的系统消息）"
                                    if self.on("appeal_tip")
                                    else ""
                                ),
                            ]
                        )
                    )
                )
            except Exception as e:
                self.log(f"申诉转给管理员没发成（{type(e).__name__}）")
                sent = False
        st.set_appeal_sent(uid, sent)
        if not sent:
            self.log(
                f"{self._wl(name, uid)}的申诉没通知到管理员（"
                + ("「每个案子私聊告诉管理员」关着" if not self.on("notify") else "没有能私聊的管理员，或者发不出去")
                + "）：只记下了，管理员在面板和 /法庭 申诉 里能看到；回执不说「已经转给管理员了」"
            )
            return {"ok": True, "why": NOT_SENT, "notified": False}
        conv = self.msglog.last_conv(uid) or str((st.case(cid) or {}).get("conv") or "")
        self._card(uid, name, self._recent_own(uid, cid, now), conv, APPEAL_CARD)
        return {"ok": True, "why": "", "notified": True}

    # ───────── v0.4.0 批 6（court-07）空的「/申诉」/ 群里一次性提示 ─────────
    @staticmethod
    def _del_kind(c):
        """案子最后判删除 / 冷却的那个判词种类（再审判删除的看那次再审的）"""
        for r in reversed([x for x in c.get("retrials") or [] if isinstance(x, dict)]):
            if r.get("result") == "删除":
                return str(r.get("kind") or "")
        return str(c.get("kind") or "")

    @staticmethod
    def _friend_gone(c):
        return c.get("friend") == "删了" or any(
            isinstance(r, dict) and r.get("friend") == "删了" for r in c.get("retrials") or []
        )

    def self_status(self, uid, now=None):
        """被挡的人发了个空的「/申诉」→ 给他的系统消息（他现在的情况、怎么正确申诉；不转、不占名额）；没被挡 → \"\""""
        st = self.store
        uid = str(uid or "")
        now = float(now if now is not None else self.clock())
        g = st.gate(uid, now)
        if not g:
            return ""
        if g == "blocked":
            e, until = st.blocked_list().get(uid) or {}, 0.0
        else:
            e = st.cool_list(now).get(uid) or {}
            until = float(e.get("until") or 0)
        cid = str(e.get("case") or "")
        c = (st.case(cid) or {}) if cid else {}
        kind = "" if (g == "hold" or c.get("wiped") or c.get("result") == "没判成") else self._del_kind(c)
        okk, _ = st.appeal_check(uid, cid, now)
        used = "" if okk else ("sent" if self._appeal_sent(uid) else "logged")
        return self_status_text(g, until, kind, self._nm(), friend_del=self._friend_gone(c), used=used)

    def _hint_key(self, uid, e):
        cid = str(e.get("case") or "")
        return f"ghint:{cid}" if cid else f"ghint:{uid}:{int(float(e.get('t') or 0))}"

    def _notice_missed(self, uid, e):
        """这段冷却的私聊通知没发到他手里吗：有案子 → 判决那条试过、没发出去（正在发的、还没轮到发的都不算）；
        没案子的冷却（只冷却）→ 没私聊告诉过他"""
        if self._told_cool(uid, e):
            return False
        cid = str(e.get("case") or "")
        if not cid:
            return True
        rs = ("冷却", "没判成")
        if any(f"case:{cid}:{r}" in self._sending for r in rs):
            return False
        return any(self.store.was_told(f"miss:case:{cid}:{r}") for r in rs)

    async def group_hint(self, uid, gid, send, now=None):
        """冷却中的人在群里冲机器人说话（外壳判的）、这段冷却的私聊通知没发到他手里 → 调 send(文字) 在这个群里 @ 他一次 → 发了没有。
        默认关（group_hint）；不写原因、不写判词；每段冷却只试一次（发不出去也不再试）；同一个群每小时最多 GROUP_HINT_MAX 条（重启不丢）；
        不算「通知发到他手里」：不记 told、不记通知时间 → 他之后说的照旧只当背景，删除门槛照旧判「通知没发到」（只往轻里压）"""
        uid, gid = str(uid or ""), str(gid or "")
        if not (uid and gid and self.on("enabled") and self.on("group_hint")) or self._no_tell(uid):
            return False
        st = self.store
        now = float(now if now is not None else self.clock())
        if st.gate(uid, now) != "cool":
            return False
        e = st.cool_list(now).get(uid) or {}
        if not e or not self._notice_missed(uid, e):
            return False
        key = self._hint_key(uid, e)
        if st.was_told(key) or key in self._sending:
            return False
        try:
            gk = f"ghg:{self._mk().key('g', gid)}:"
            uk = self._mk().key("u", uid)
        except Exception:
            return False
        if st.told_count(gk, now - GROUP_HINT_SEC) >= GROUP_HINT_MAX:
            if now - self._hint_said.get(gk, 0) > GROUP_HINT_SEC:
                self._hint_said[gk] = now
                self.log(f"{self._gl(gid)} 这一小时已经在群里提示过 {GROUP_HINT_MAX} 次（每个群每小时最多 {GROUP_HINT_MAX} 条）：这次不提示")
            return False
        self._sending.add(key)
        err = ""
        try:
            ok = bool(await send(group_hint_text(float(e.get("until") or 0), self._nm(), self.on("appeal"))))
        except Exception as ex:
            ok, err = False, type(ex).__name__
        finally:
            self._sending.discard(key)
        st.mark_told(key, now)  # 每段冷却只试一次（发不出去也不再试：群里不刷屏）
        if ok:
            st.mark_told(f"{gk}{uk}:{int(now)}", now)
        self.log(
            f"{self._ul(uid)} 在冷却中、私聊通知没发到他手里 → 在{self._gl(gid)}里 @ 他提示了一次（不写原因；不算通知发到他手里）"
            if ok
            else f"{self._ul(uid)} 的群里提示没发出去" + (f"（{err}）" if err else "") + "：这段冷却不再提示"
        )
        return ok

    def forget(self, uid, names=(), by_name=True, skip=()):
        """删数据（拉黑庭这一半）：名单 / 冷却那一项留着（名字、原因、原话抹掉）、记的聊天删掉 → 动了几条。
        by_name=True（管理员删某个人）：别人记录里提到他的名字（给的 names + 他用过的名片）换「某人」、【刚才那段】里署他名字的行删掉；
          skip = 不能拿来连带的保留名（「机器人」、机器人的名字、管理员的名片…；v0.4.0 court-10）、不到 2 个字的也不算
        by_name=False（v0.4.0 court-10：自助的「忘记我」、判删除时的真清数据）：完全不按名字 —— 不并他的历史名片、
          别人的案子 / 申诉 / 名单原因一个字不动、【刚才那段】只按 QQ 号删（把名片改成「机器人」也抹不掉机器人的话）"""
        uid = str(uid or "")
        if not uid:
            return 0
        if not by_name:
            n = self.store.forget(uid, ())
            n += self.msglog.forget(uid, (), by_name=False)
            return n
        sk = {str(x).strip().lower() for x in skip or () if str(x).strip()}
        nm = {
            str(x)
            for x in set(names or ()) | set(self.msglog.names_of(uid))
            if x and len(str(x)) >= 2 and str(x).strip().lower() not in sk
        }
        n = self.store.forget(uid, nm)
        n += self.msglog.forget(uid, nm, skip=skip)
        return n
