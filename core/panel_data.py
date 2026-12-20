# -*- coding: utf-8 -*-
"""面板的数据（不依赖 AstrBot，可以单独测）：总览趋势图、KPI 卡、系统健康、导出排障包。

四个函数都是纯函数（不读写文件、不连网、不 import main / fishkit，只用标准库）：

  trend(block_cases, fix_cases, lessons, *, days=14, now=None, tz_off=None) -> {"days", "rows", "note"}
  kpi(*, block_view, lessons_view, today, cards, memory_counts=None, fix_cases=(), tz_off=None) -> dict（20 个键，见 KPI_KEYS）
  health(doctor_items, *, memory_status="", memory_text="", panel_ok=True, block_broken="", state_health="") -> list
  export_pack(state, doctor=None, spend=None, memory=None, *, now=None) -> dict

切天：tz_off 是 UTC 偏移秒数（北京时间 = 8 小时，面板 state 里的 tz_off 就是它）；不给 = 本机时间
（跟 core/clock.py 没设时区时一模一样）。kpi 的 tz_off 只影响「今天」的兜底计数（cards / today
没给数、要自己按时刻数的时候）—— main.py 传 state 里那个 tz_off，跟 today["day"] 一个口径。

记录留多少（读源码抄成常量，改了源码要回来同步这里和 trend 的 note）：
  案子   block_store.DEFAULTS["keep_days"] = 30 天（core/block_store.py 第 56 行）；
         立案 / 立案时截到最近 200 条（第 662 行 `[-200:]`）；
         view() 只给最近 30 条、新的在前（第 1397 行）；但 v0.6.0 的 main.py 用 store.cases()
         给全部（最多 200 条）—— trend / kpi 拿到的就是全部，不是那 30 条
  核对   Court.log = deque(maxlen=60)（core/court.py 第 370 行）
  教训   lessons.DEFAULTS["lesson_max"] = 80 条、lesson_days = 45 天没碰到就淡出（core/lessons.py 第 44-45 行）
"""

import re
import time
from datetime import date, timedelta

NAME = "鱼力max · 法庭"

# 源码里的保留规则（见文件头）
CASE_KEEP_MAX = 200
CASE_KEEP_DAYS = 30
CASE_VIEW_MAX = 30
COURT_LOG_MAX = 60
LESSON_KEEP_MAX = 80
LESSON_FADE_DAYS = 45

# kpi() 返回的 20 个键：契约 §5 列的 19 个 + lessons_total（全部教训，含已淡出的；live + faded 就是这个数）。
# 注意：main.py 拿到这份后还会补一个 lm_remembered（记忆联动那边才有的数），所以面板 state.kpi 上是 21 个
# llm_limit_today 例外：cards.llm 里有 limit 这个键、值是 None → 输出 None（= 不限，v0.6.0 每天上限 -1 在 main.py 那边换成 None；
# 负数 -1 防御性也当 None）；键没有 → 0；正数 → 那个数。其余 19 个都是整数。
KPI_KEYS = (
    "cooling", "blocked", "cooled", "cases_total", "cases_open", "cases_today",
    "deletes_today", "passed_total", "lessons_live", "lessons_faded", "lessons_today",
    "fix_cases_today", "fix_wrong_today", "lm_local", "lm_mirrored", "lm_pending",
    "lm_failed", "llm_calls_today", "llm_limit_today", "lessons_total",
)

# 系统健康的四个状态（契约 §5 只认这四个）
HEALTH_STATUSES = ("healthy", "warn", "unhealthy", "off")

# 导出的兜底打码跳过这些键的字符串值：它们不是号码（跟 main.py 的 PANEL_KEEP / _scrub_tree 一个规矩，
# main.py 第 6763 行；多一个 checkup 是因为它是体检缓存，不是号码）。
# 只跳过「这个键的值本身是字符串」；值是 dict / list 时照样往下走（旧的整棵跳过兜不住里面的号码）
KEEP_KEYS = frozenset((
    "id", "ref", "cref", "case", "model", "judge", "version",
    "astrbot", "tz", "day", "spend", "checkup",
))

# 这几个键的字符串值是「人」：兜底时即使不是 5 位号码也要只留第一个字（上游 main.py 已经打过码，
# 这里防的是没上游打码的输入——比如直接把 snapshot() 塞进来导出）
NAME_KEYS = frozenset(("name", "who", "about_name"))

_SCRUB = re.compile(r"\d{5,}")

RESULT_COOL, RESULT_DEL, RESULT_PASS, RESULT_UNDO = "冷却", "删除", "放过", "撤销了"


# ───────── 小工具 ─────────
def _int(x, default=0):
    """→ int；空的 / 认不出的 / bool → default"""
    if isinstance(x, bool):
        return default
    try:
        return int(float(x))
    except (TypeError, ValueError, OverflowError):
        return default


def _stat(today, key):
    """today（main._today() 的 dict）里的一个计数 → int；没有 / 不是数 → None"""
    if isinstance(today, dict):
        v = today.get(key)
        if isinstance(v, int) and not isinstance(v, bool):
            return v
    return None


def _date_of(ts, tz_off=None):
    """时刻 → 哪一天（datetime.date）；tz_off 给了按它，没给按本机；认不出 → None"""
    try:
        t = float(ts)
    except (TypeError, ValueError):
        return None
    if t != t or t in (float("inf"), float("-inf")):
        return None
    try:
        st = time.localtime(t) if tz_off is None else time.gmtime(t + float(tz_off))
    except (OverflowError, OSError, ValueError):
        return None
    return date(st.tm_year, st.tm_mon, st.tm_mday)


def _day_text(today, now=None, tz_off=None):
    """kpi 用的「今天」：today 是 dict（main._today()）→ 里面的 day；是字符串 → 前 10 个字；都没有 → 现算"""
    if isinstance(today, dict):
        s = str(today.get("day") or "")
        if len(s) >= 10:
            return s[:10]
    elif isinstance(today, str):
        s = today.strip()
        if len(s) >= 10:
            return s[:10]
    d = _date_of(now if now is not None else time.time(), tz_off)
    return d.strftime("%Y-%m-%d") if d else ""


def _rows_of(lessons_view):
    """教训的输入 → [每条教训]：{"lessons": [...]} 或者直接 []"""
    if isinstance(lessons_view, dict):
        rows = lessons_view.get("lessons")
    elif isinstance(lessons_view, (list, tuple)):
        rows = lessons_view
    else:
        rows = None
    return [x for x in (rows or ()) if isinstance(x, dict)]


def _seq(x):
    """可能是 list / tuple / deque / None → 能 for 的（认不出给空）"""
    if isinstance(x, (list, tuple)):
        return x
    try:
        return list(x or ())
    except TypeError:
        return ()


# ───────── 趋势 ─────────
def _trend_note(undo_fallback):
    """一句老实话：数字是哪儿来的、留了多少、哪些算不出准的"""
    s = (
        f"按法庭还留着的记录统计（案子最多留 {CASE_KEEP_MAX} 条 / {CASE_KEEP_DAYS} 天，"
        f"面板趋势按全部算；核对留 {COURT_LOG_MAX} 条；"
        f"教训留 {LESSON_KEEP_MAX} 条、{LESSON_FADE_DAYS} 天不看就淡出），更早的没有记录就不在图上。"
        "判冷却 / 删除按结案那天算（还在冷却、没结案的按立案那天），撤销按撤销那天算；"
        "撤销只数案子上的（人早结了案、后来被撤销的，案子上没记，这里数不到）。"
    )
    if undo_fallback:
        s += " 有几条撤销的时间记不上，按立案那天算的。"
    return s


def trend(block_cases, fix_cases, lessons, *, days=14, now=None, tz_off=None):
    """总览的「立案与判案趋势」。

    block_cases = store.view(now=now)["cases"]（原样；v0.6.0 的 main.py 传 store.cases() 的全部，最多 200 条）
    fix_cases   = court.log（纠错庭的核对记录，deque）
    lessons     = lessons.lessons（教训存档里的原样）

    → {"days": 14, "rows": [{"d": "12-06", "filed", "cool", "del", "pass", "undo", "fix", "wrong", "lesson"}], "note": "…"}
    rows 从最早的一天到今天，共 days 行（今天那行也在），没数据的日子补 0。
    口径：filed = 这天立的案（案子 t）；cool / del / pass = 这天判的（结案时间，没结案按 t）；
          undo = 撤销（案子上的 pardoned；有的撤销记在 result = 「撤销了」、按结案时间算；
                 拿不到时间按案子 t，note 里说明）；fix = 这天核对了几次；
          wrong = 其中核对说「错了」的；lesson = 这天新记的教训（教训 t）。
    """
    now = time.time() if now is None else float(now)
    n = _int(days, 14)
    n = max(1, min(n, 366))
    end = _date_of(now, tz_off)
    if end is None:
        end = date.today()

    rows, idx = [], {}
    d = end - timedelta(days=n - 1)
    for _ in range(n):
        row = {"d": d.strftime("%m-%d"), "filed": 0, "cool": 0, "del": 0, "pass": 0,
               "undo": 0, "fix": 0, "wrong": 0, "lesson": 0}
        rows.append(row)
        idx[d] = row
        d += timedelta(days=1)

    def hit(ts):
        return idx.get(_date_of(ts, tz_off))

    seen = set()
    undo_fallback = False
    for c in _seq(block_cases):
        if not isinstance(c, dict):
            continue
        cid = c.get("id")
        if isinstance(cid, (str, int, float)) and not isinstance(cid, bool):
            if cid in seen:  # 传进来的列表要是拼过（全量 + 最近 30），同一个案子不数两遍
                continue
            seen.add(cid)
        row = hit(c.get("t"))
        if row is not None:
            row["filed"] += 1
        if c.get("pardoned"):  # 撤销：不管原来是审理中还是判完了，被撤销的都算一条
            pv = c.get("pardoned")
            pts = 0.0 if isinstance(pv, bool) else _int_ts(pv)
            if pts <= 0:
                pts = c.get("t")
                undo_fallback = True
            row = hit(pts)
            if row is not None:
                row["undo"] += 1
        elif str(c.get("result") or c.get("end") or "") == RESULT_UNDO:
            # 有的撤销是在执行途中被撤的（block_flow 写 result = 撤销了、state = 结案）：
            # 案子上没有 pardoned，只有结案时间 —— 那也算一条撤销，按结案那天算
            pts = _int_ts(c.get("closed")) or _int_ts(c.get("t"))
            if pts <= 0:
                undo_fallback = True
            row = hit(pts)
            if row is not None:
                row["undo"] += 1
        res = str(c.get("result") or c.get("state") or "")
        if res not in (RESULT_COOL, RESULT_DEL, RESULT_PASS):
            continue
        when = c.get("closed") or c.get("t")  # 结案时间；还在冷却（没结案）→ 立案那天
        row = hit(when)
        if row is not None:
            row[{"冷却": "cool", "删除": "del", "放过": "pass"}[res]] += 1

    for x in _seq(fix_cases):
        if not isinstance(x, dict):
            continue
        chk = x.get("check")
        if not isinstance(chk, dict):
            continue
        row = hit(x.get("t"))
        if row is None:
            continue
        row["fix"] += 1
        if str(chk.get("verdict") or "") == "错了":
            row["wrong"] += 1

    for x in _seq(lessons):
        if not isinstance(x, dict):
            continue
        row = hit(x.get("t"))
        if row is not None:
            row["lesson"] += 1

    return {"days": n, "rows": rows, "note": _trend_note(undo_fallback)}


def _int_ts(x):
    """时间戳（可能被存成 str / float）→ float；认不出 → 0.0"""
    try:
        if isinstance(x, bool):
            return 0.0
        return float(x)
    except (TypeError, ValueError):
        return 0.0


# ───────── KPI ─────────
def kpi(*, block_view, lessons_view, today, cards, memory_counts=None, fix_cases=(), tz_off=None):
    """控制台 / 总览 / 拉黑庭 / 教训库 / 记忆联动用的 20 个数（取不到的给 0；唯一例外见下）。

    block_view   = store.view(now=now)（cooling / blocked / cooled / cases / deletes；
                   main.py 另把 cases 换成 store.cases() 的全部、最多 200 条；直接传 view 就只有最近 30 条）
    lessons_view = lessons.view()（{"lessons": [{.., faded}], ...}；也行，直接传 lessons.lessons）
    today        = main._today()（dict：day / screened / wrong / learned …；只给日期字符串也行）
    cards        = main._cards()（llm.calls / llm.limit、cases.n / deletes.n）
    memory_counts= state.memory["counts"]（local_blocks / mirrored_blocks / pending / failed）
    fix_cases    = court.log（today 没给 screened / wrong 计数时，用它现数今天的核对）
    tz_off       = UTC 偏移秒数（面板 state 里那个）；兜底按时刻数「今天」时用，跟 today["day"] 一个口径。
                   不给 = 宿主机时区（跟以前的 kpi 行为一样；main.py 还没传的时候不会变）

    llm_limit_today（v0.6.0）：cards.llm 里有 limit 这个键、值是 None → None = 不限（main.py 那边「有任何一个开着的用途不限」就给 None；
    防御性：负数 -1 也按 None）；键没有 → 0；有正数 → 那个数。前端按「None = 不限」画（「今天 x / 不限」），别的 19 个键照旧都是整数。
    """
    bv = block_view if isinstance(block_view, dict) else {}
    cooling = bv.get("cooling") if isinstance(bv.get("cooling"), dict) else {}
    blocked = bv.get("blocked") if isinstance(bv.get("blocked"), dict) else {}
    cooled = bv.get("cooled") if isinstance(bv.get("cooled"), dict) else {}
    cases = [c for c in _seq(bv.get("cases")) if isinstance(c, dict)]

    day = _day_text(today, tz_off=tz_off)

    # 还在审的：审理中、且没被撤销（撤销了的案子 state 还挂在审理中，不能算「还在审」）
    open_n = sum(
        1 for c in cases
        if str(c.get("state") or "") == "审理中" and not c.get("pardoned")
    )
    passed_n = sum(
        1 for c in cases
        if str(c.get("result") or c.get("state") or "") == RESULT_PASS
    )

    cd = cards if isinstance(cards, dict) else {}
    llm = cd.get("llm") if isinstance(cd.get("llm"), dict) else {}
    card_cases = cd.get("cases") if isinstance(cd.get("cases"), dict) else {}
    card_del = cd.get("deletes") if isinstance(cd.get("deletes"), dict) else {}

    cases_today = _int(card_cases.get("n"), -1)
    if cases_today < 0:  # cards 没给 → 用 view 里的案子按 t 现数
        cases_today = sum(
            1 for c in cases if day and _day_key(c.get("t"), tz_off) == day
        )

    # 今天判了几个删除：cards 没给 → 用 view 里的删除记录现数（deletes 里有 day 就按它，没有按 t 切天；
    # view 只给最近 30 条，所以只是兜底、不一定全 —— 跟上限没关系的 KPI 卡够用）
    deletes_today = _int(card_del.get("n"), -1)
    if deletes_today < 0:
        deletes_today = sum(
            1 for x in _seq(bv.get("deletes"))
            if isinstance(x, dict)
            and day
            and (
                str(x.get("day") or "") == day
                or (not str(x.get("day") or "") and _day_key(x.get("t"), tz_off) == day)
            )
        )

    lessons = _rows_of(lessons_view)
    faded = sum(1 for x in lessons if x.get("faded"))
    lessons_total = len(lessons)

    learned = _stat(today, "learned")
    if learned is not None:
        lessons_today = learned
    else:
        lessons_today = sum(1 for x in lessons if day and _day_key(x.get("t"), tz_off) == day)

    screened = _stat(today, "screened")
    wrong = _stat(today, "wrong")
    fix_today = screened
    wrong_today = wrong
    if fix_today is None or wrong_today is None:
        f_n = w_n = 0
        for x in _seq(fix_cases):
            if not isinstance(x, dict) or not isinstance(x.get("check"), dict):
                continue
            if not day or _day_key(x.get("t"), tz_off) != day:
                continue
            f_n += 1
            if str(x["check"].get("verdict") or "") == "错了":
                w_n += 1
        if fix_today is None:
            fix_today = f_n
        if wrong_today is None:
            wrong_today = w_n

    mc = memory_counts if isinstance(memory_counts, dict) else {}
    if "limit" in llm:  # v0.6.0：None = 不限（有任何一个开着的用途不限时 main.py 给 None）；负数（-1）防御性也按不限
        lim_raw = llm.get("limit")
        llm_limit = None if lim_raw is None or _int(lim_raw) < 0 else _int(lim_raw)
    else:  # cards 没给 limit 这个键（老版本 / 拿不到）→ 0
        llm_limit = 0
    out = {
        "cooling": len(cooling),
        "blocked": len(blocked),
        "cooled": len(cooled),
        "cases_total": len(cases),
        "cases_open": open_n,
        "cases_today": cases_today,
        "deletes_today": deletes_today,
        "passed_total": passed_n,
        "lessons_live": max(0, lessons_total - faded),
        "lessons_faded": faded,
        "lessons_today": lessons_today,
        "fix_cases_today": fix_today,
        "fix_wrong_today": wrong_today,
        "lm_local": _int(mc.get("local_blocks")),
        "lm_mirrored": _int(mc.get("mirrored_blocks")),
        "lm_pending": _int(mc.get("pending")),
        "lm_failed": _int(mc.get("failed")),
        "llm_calls_today": _int(llm.get("calls")),
        "llm_limit_today": llm_limit,
        "lessons_total": lessons_total,
    }
    return {k: out[k] for k in KPI_KEYS}


def _day_key(ts, tz_off=None):
    """kpi 用：时刻 → 「2026-11-27」（按 tz_off；没给按本机，跟 today["day"] 一个口径）"""
    d = _date_of(ts, tz_off)
    return d.strftime("%Y-%m-%d") if d else ""


# ───────── 系统健康 ─────────
# (id, 名字, 体检项 id 前缀)：只映射这几类；体检里其余项（版本、总开关、通知、面板能力…）不硬塞进来
_HEALTH_ROWS = (
    ("block_store", "拉黑庭存档", ("store.block",)),
    ("lessons_store", "教训存档", ("store.files",)),
    ("state_store", "状态存档 / 配置", ("conf.clamp",)),
    ("spend", "花费", ("cost",)),
    ("panel", "面板接口", ("caps.web_api",)),
    ("qq", "QQ 连接", ("qq",)),
    ("judge_model", "法官模型", ("model.judge",)),
    ("check_model", "核对模型", ("model.check",)),
    ("tool", "立案工具", ("tool",)),
    ("memory", "记忆联动", ("memory",)),
)

# 体检的五级 → 系统健康的四级（info = 提示，不用改 → 正常；skip = 这一版查不了 → 关/查不了）
_ITEM_STATUS = {
    "error": "unhealthy",
    "warn": "warn",
    "info": "healthy",
    "ok": "healthy",
    "skip": "off",
}
_RANK = {"off": 0, "healthy": 1, "warn": 2, "unhealthy": 3}

MEMORY_STATES = ("off", "missing", "ready", "error")


def _clip(s, n=160):
    s = " ".join(str(s or "").split())
    return s if len(s) <= n else s[: n - 1] + "…"


def _match(iid, prefixes):
    iid = str(iid or "")
    return any(iid == p or iid.startswith(p + ".") for p in prefixes)


def _item_text(x):
    """体检项 → 一句人话（「现在：」那行；要处理 / 建议的带上「为什么」）"""
    st = str(x.get("status") or "").strip().lower()
    now = str(x.get("now") or x.get("title") or "").strip()
    why = str(x.get("why") or "").strip()
    if why and st in ("error", "warn"):
        return f"{now}（{_clip(why, 60)}）" if now else _clip(why, 60)
    return now


def health(doctor_items, *, memory_status="", memory_text="", panel_ok=True,
           block_broken="", state_health=""):
    """运行监控的「系统健康」→ [{id, name, status, detail}]（status 只能是 healthy / warn / unhealthy / off）。

    doctor_items = doctor["items"]（GET /doctor 回来的那份）
    memory_status = state.memory["status"]（off / missing / ready / error）；memory_text = 给人看的那句
    panel_ok = 面板接口注册上了没有；block_broken = block.json 读坏的原因；state_health = 状态存档的毛病
    """
    items = [x for x in _seq(doctor_items) if isinstance(x, dict)]
    out = []
    for rid, name, prefixes in _HEALTH_ROWS:
        mine = [x for x in items if _match(x.get("id"), prefixes)]
        status, parts = "off", []
        for x in mine:
            # 体检那边的 status 可能带空格 / 大小写不一（「 OK 」「Warn」）→ 先归一，认不出的当 skip（off）
            s = _ITEM_STATUS.get(str(x.get("status") or "").strip().lower(), "off")
            if _RANK[s] > _RANK[status]:
                status = s
            t = _item_text(x)
            if t and t not in parts:
                parts.append(t)
        if rid == "memory" and str(memory_status or "").strip().lower() in MEMORY_STATES:
            mem = str(memory_status).strip().lower()
            # 没装 / 关着 = off；同步出错 = warn（跟体检 memory.link 一致：记忆同步出问题不影响法庭判案、拦人）
            status = {"ready": "healthy", "missing": "off", "off": "off", "error": "warn"}[mem]
            t = _clip(memory_text, 120) or {
                "ready": "已连上 LivingMemory：名单和教训照常镜像过去",
                "missing": "没装 LivingMemory：法庭照常工作，只是不往外同步记忆",
                "off": "配置里关了「跟 LivingMemory 联动」：要同步得先打开",
                "error": "上次同步出错：看「记忆联动」页写的出错原因",
            }[mem]
            parts = [t]
        detail = _clip(" · ".join(parts), 160)
        if not detail:
            if rid == "memory" and not mine:
                detail = "没开记忆联动：法庭照常工作（装了 LivingMemory 才往外同步记忆）"
            else:
                detail = "体检里没查这一项（这一版拿不到要看的东西）"
        out.append({"id": rid, "name": name, "status": status, "detail": detail})

    by_id = {x["id"]: x for x in out}

    if str(block_broken or "").strip():
        r = by_id["block_store"]
        r["status"] = "unhealthy"
        r["detail"] = _clip(
            f"拉黑庭的存档{str(block_broken).strip()}：只读不写、不立案；"
            "换成 backups/ 里前几天的备份（或者删掉 block.json）再重载插件"
        )

    if str(state_health or "").strip():
        r = by_id["state_store"]
        r["status"] = "unhealthy"
        r["detail"] = _clip(
            f"状态存档写着：{str(state_health).strip()}；"
            "换成 backups/ 里前几天的备份，再重载插件"
        )

    if panel_ok is False:
        r = by_id["panel"]
        r["status"] = "unhealthy"
        r["detail"] = (
            "面板接口没注册上：面板打不开（指令照常）；"
            "去 AstrBot 日志看注册接口那几行，或者重载插件"
        )

    return out


# ───────── 导出排障包 ─────────
def _mask_name(s):
    """名字只留第一个字（跟 fishkit.mask_name 一个口径；这里不能 import fishkit，纯函数只用标准库）：
    「张三丰」→「张*」、一个字 →「*」、空 →「?」"""
    t = " ".join(str(s or "").split())
    if not t:
        return "?"
    if len(t) <= 1:
        return "*"
    return _SCRUB.sub("#", t[:1]) + "*"


def _scrub_key(k):
    """dict 的键也打码：字符串键里 5 位以上的连续数字换成 #（未打码的 state 会拿 QQ 号当键）；
    非字符串键只有它的字面值里出现 5 位以上数字时才改成打码后的字符串（别的一动不动）"""
    if isinstance(k, str):
        return _SCRUB.sub("#", k)
    if isinstance(k, bool):
        return k
    s = str(k)
    return _SCRUB.sub("#", s) if _SCRUB.search(s) else k


def _scrub(o):
    """兜底打码：所有字符串里 5 位以上的连续数字换成 #；dict 的键也打码；
    name / who / about_name 的字符串值只留第一个字（上游已经打过码，这里防的是没打码的输入）；
    KEEP_KEYS 里那几个键只在「值是字符串」时跳过（编号、ref、模型名、版本、时区、day、spend、checkup
    不是号码；值是 dict / list 时照样往下走，不然里面的号码兜不住）"""
    if isinstance(o, dict):
        out = {}
        for k, v in o.items():
            key = _scrub_key(k)
            if isinstance(v, str):
                if str(k) in NAME_KEYS:
                    out[key] = _mask_name(v)
                elif str(k) in KEEP_KEYS:
                    out[key] = v
                else:
                    out[key] = _SCRUB.sub("#", v)
            else:
                out[key] = _scrub(v)
        return out
    if isinstance(o, (list, tuple)):
        return [_SCRUB.sub("#", v) if isinstance(v, str) else _scrub(v) for v in o]
    return o


def export_pack(state, doctor=None, spend=None, memory=None, *, now=None):
    """「导出排障信息」→ 一份 JSON 可序列化的包（state 已经是面板那份打码过的）。

    {"name": "鱼力max · 法庭", "exported_at": 秒, "version": "0.6.0", "state": …, "doctor": …,
     "spend": …, "memory": …, "note": "打了码：没有 QQ 原号、全名、群号"}
    顺手兜底：包里所有字符串里 5 位以上的连续数字换成 #；dict 的键也打；name / who / about_name
    只留第一个字（KEEP_KEYS 里那几个键只在值是字符串时留着）
    """
    now = time.time() if now is None else float(now)
    st = state if isinstance(state, dict) else {}
    ver = st.get("version")
    return {
        "name": NAME,
        "exported_at": int(now),
        "version": str(ver) if isinstance(ver, (str, int, float)) and not isinstance(ver, bool) else "",
        "state": _scrub(st),
        "doctor": _scrub(doctor) if doctor is not None else None,
        "spend": _scrub(spend) if spend is not None else None,
        "memory": _scrub(memory) if memory is not None else None,
        "note": "打了码：没有 QQ 原号、全名、群号",
    }