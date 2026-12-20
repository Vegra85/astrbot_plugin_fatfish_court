#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""面板数据（BE-DATA：core/panel_data.py）的单测（不用装 AstrBot、不连外网，几秒钟）：
python tests/test_panel_data.py [插件目录 默认上一层]

查四块（契约 §6）：
  trend  总览「立案与判案趋势」：14 行、补 0、今天那行在、按 tz_off 切天（同一批数据 UTC / 北京时间落在不同天）、
         各口径（立案 / 冷却 / 删除 / 放过 / 撤销 / 核对 / 核对出错 / 新教训）的数、note 写着保留规则、
         撤销时间记不上时的说法、result = 撤销了的案子也算撤销、跨年（含 366 行标签重复）不串行
  kpi    20 个键都在、取不到的给 0（llm_limit_today 例外：cards.llm.limit 是 None → None = 不限）、today 的计数优先、
         没计数时用 court.log 现数、cases_open 排除审理中被撤销的、兜底计数按 tz_off 切天（不传还是宿主机时区）、
         deletes_today 没有 cards 数时的兜底、mem counts 对上
  health 系统健康：status 只在四个值里、体检项映射（存档 / 花费 / 面板 / QQ / 两个模型 / 立案工具 / 记忆联动）、
         status 带空格 / 大小写不一 / 认不出的值、存档坏 / 面板没注册 / 记忆四种状态的覆盖
  export 排障包：能 json.dumps、5 位以上的数兜底打码（当 QQ 号、群号、token 数、dict 的键）、
         name / who / about_name 只留第一个字（未上游打码的输入也顶得住）、ref / case / day / spend 这些键不被打掉

号码都是编的 5 位数，名字都是编的（打码后的样子）。"""

import calendar
import json
import re
import sys
import time
from pathlib import Path

d = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent)
sys.path.insert(0, str(d))
from core import panel_data as pd  # noqa: E402

RES = []


def check(c, m, why=""):
    RES.append((bool(c), m))
    print(("  [过]   " if c else "  [没过] ") + m + ("" if c or not why else f"\n           {str(why)[:700]}"))


A, B, C = "10001", "10002", "10003"
GU1 = "75011"
# 世界时 11-26 20:30 = 北京时间 11-27 04:30（同一个时刻，两个时区差一天，跟 test_clock 一样）
T = calendar.timegm((2026, 11, 26, 20, 30, 0))
T2 = calendar.timegm((2026, 11, 27, 20, 30, 0))  # 世界时 11-27 20:30（北京 11-28）
T3 = calendar.timegm((2026, 11, 25, 1, 0, 0))  # 世界时 11-25 01:00（北京 11-25 09:00）
NOW = calendar.timegm((2026, 12, 2, 20, 0, 0))  # 世界时 12-02 20:00（北京 12-03 04:00）
UTC_OFF, BJ_OFF = 0, 28800


def lt(f, t):
    return time.strftime(f, time.localtime(t))


# ═══════════════ 0 纯函数：不碰 AstrBot、不 import main ═══════════════
print("[0 纯函数：只用标准库，不 import astrbot / main]")
src = (d / "core" / "panel_data.py").read_text(encoding="utf-8")
check(not re.search(r"^\s*(import|from)\s+(astrbot|main|fishkit)\b", src, re.M),
      "core/panel_data.py 不 import astrbot / main / fishkit")
check(not re.search(r"getLogger|import logging", src) and "asyncio" not in src,
      "没有 logging / asyncio（纯计算，不写盘）")
check(not re.findall(r"\d{5,}", src), "源码里没有 5 位以上的数（号码、时间戳都从参数来）", re.findall(r"\d{5,}", src)[:3])

# ═══════════════ 1 trend：总览趋势 ═══════════════
print("\n[1 trend：行数 / 补 0 / 按 tz_off 切天 / 各口径]")
CASES = [
    {"id": "1126-1", "t": T, "uid": A, "state": "结案", "result": "冷却", "closed": T + 60},
    {"id": "1126-2", "t": T, "uid": B, "state": "结案", "result": "删除", "closed": 0},
    {"id": "1126-3", "t": T, "uid": C, "state": "结案", "result": "放过"},
    {"id": "1126-4", "t": T, "uid": A, "state": "结案", "result": "冷却", "closed": T,
     "pardoned": T2},
]
FIX = [
    {"id": "1126-1", "t": T, "check": {"real": True, "verdict": "错了", "why": "对不上"}},
    {"id": "1126-2", "t": T + 5, "check": {"real": False, "verdict": "说不准"}},
    {"id": "1126-3", "t": T2, "check": {"real": True, "verdict": "没错"}},
]
LESSONS = [
    {"id": "l1", "t": T, "last": T2},  # 只有 t 算「新记的」：后来合并更新的是 last
    {"id": "l2", "t": T3, "last": T3},
]
u = pd.trend(CASES, FIX, LESSONS, days=14, now=NOW, tz_off=UTC_OFF)
b = pd.trend(CASES, FIX, LESSONS, days=14, now=NOW, tz_off=BJ_OFF)

check(u["days"] == 14 and len(u["rows"]) == 14 and b["days"] == 14 and len(b["rows"]) == 14,
      "14 天 = 14 行", (u["days"], len(u["rows"])))
check(u["rows"][0]["d"] == "11-19" and u["rows"][-1]["d"] == "12-02",
      "UTC：从 11-19 到今天 12-02（rows 是老的在前）", (u["rows"][0]["d"], u["rows"][-1]["d"]))
check(b["rows"][0]["d"] == "11-20" and b["rows"][-1]["d"] == "12-03",
      "北京时间：从 11-20 到今天 12-03（同一个 now，切天差一天）", (b["rows"][0]["d"], b["rows"][-1]["d"]))
check(all(len([k for k in r if k != "d"]) == 8 and set(r) == {"d", "filed", "cool", "del", "pass", "undo", "fix", "wrong", "lesson"}
        for r in u["rows"]),
      "每行的键正好是 d + 八个口径")
row_u = {r["d"]: r for r in u["rows"]}
row_b = {r["d"]: r for r in b["rows"]}
check(row_u["11-21"]["filed"] == 0 and all(v == 0 for k, v in row_u["11-21"].items() if k != "d"),
      "没数据的日子补 0（11-21 全 0）", row_u["11-21"])
check(row_u["11-26"]["filed"] == 4 and row_u["11-26"]["cool"] == 2 and row_u["11-26"]["del"] == 1
      and row_u["11-26"]["pass"] == 1 and row_u["11-26"]["fix"] == 2 and row_u["11-26"]["wrong"] == 1
      and row_u["11-26"]["lesson"] == 1,
      "UTC 11-26：立案 4、冷却 2、删除 1、放过 1、核对 2、出错 1、新教训 1", row_u["11-26"])
check(row_u["11-27"]["undo"] == 1 and row_u["11-26"]["undo"] == 0,
      "撤销按 pardoned 那天算（UTC 落在 11-27）", row_u["11-27"])
check(row_u["11-27"]["fix"] == 1 and row_u["11-27"]["wrong"] == 0, "核对「没错」不算出错", row_u["11-27"])
check(row_u["11-25"]["lesson"] == 1, "新教训按 t 那天算（11-25）", row_u["11-25"])
check(row_b["11-27"]["filed"] == 4 and row_b["11-27"]["cool"] == 2 and row_b["11-27"]["del"] == 1
      and row_b["11-27"]["pass"] == 1 and row_b["11-27"]["fix"] == 2 and row_b["11-27"]["wrong"] == 1,
      "北京时间：同一批数据全落在 11-27（UTC 是 11-26）", row_b["11-27"])
check(row_b["11-28"]["undo"] == 1 and row_b["11-27"]["lesson"] == 1,
      "北京时间：撤销落在 11-28、新教训落在 11-27", (row_b["11-28"], row_b["11-27"]))
check(row_u["11-26"] != row_b["11-27"], "同一批数据在两个时区落在不同天（不是同一行照抄）")

# 合并过的教训不重算
only_merge = pd.trend([], [], [{"id": "l3", "t": T3, "last": T}], days=14, now=NOW, tz_off=UTC_OFF)
check(sum(r["lesson"] for r in only_merge["rows"]) == 1, "教训在后来被合并（last 变了、t 没变）只算 t 那天一次")
# 同一个案子传两遍不数两遍
dup = pd.trend(CASES + [CASES[0]], [], [], days=14, now=NOW, tz_off=UTC_OFF)
check({r["d"]: r for r in dup["rows"]}["11-26"]["filed"] == 4, "同一个案子传两遍只数一次")
# 撤销时间记不上 → 按案子 t 算，并在 note 里说明
fb = pd.trend([{"id": "x1", "t": T, "result": "删除", "pardoned": True}], [], [], days=14, now=NOW, tz_off=UTC_OFF)
check({r["d"]: r for r in fb["rows"]}["11-26"]["undo"] == 1, "撤销时间记不上：按案子 t 算一条撤销")
check("按立案那天算的" in fb["note"], "撤销时间记不上：note 里说明", fb["note"])
# 审理中就被撤销的（还没判结果）也算一条撤销
mid = pd.trend([{"id": "x2", "t": T, "state": "审理中", "pardoned": T2}], [], [], days=14, now=NOW, tz_off=UTC_OFF)
check({r["d"]: r for r in mid["rows"]}["11-27"]["undo"] == 1,
      "审理中就被撤销的也算撤销（不看有没有判结果）", mid["rows"])
odd = pd.trend([{"id": {"a": 1}, "t": T}], [], [], days=14, now=NOW, tz_off=UTC_OFF)
check({r["d"]: r for r in odd["rows"]}["11-26"]["filed"] == 1, "id 不是字符串（认不出）也不炸")
check(all(x in u["note"] for x in ("200", "30 天", "全部", "60", "80", "45 天"))
      and "最近 30 条" not in u["note"],
      "note 写着实话（案子最多 200 条 / 30 天、面板趋势按全部算、核对 60 条、教训 80 条 / 45 天），不再说最近 30 条",
      u["note"])
check("撤销只数案子上的" in u["note"], "note 说明撤销只数案子上的（用户级撤销数不到）", u["note"])
check("更早的没有记录就不在图上" in u["note"], "note 有一句老实话")
# 撤销有两处记法：案子上的 pardoned（上面测过），还有执行途中被撤的 result = 「撤销了」（按结案那天算）
undo_res = pd.trend([{"id": "x3", "t": T3, "state": "结案", "result": "撤销了", "closed": T2}],
                    [], [], days=14, now=NOW, tz_off=UTC_OFF)
cut = {r["d"]: r for r in undo_res["rows"]}
check(cut["11-27"]["undo"] == 1 and cut["11-25"]["undo"] == 0 and cut["11-27"]["del"] == 0,
      "result 是「撤销了」的案子也算撤销、按结案时间算（不按立案那天）", cut["11-27"])
# 同一个案子既有 pardoned、result 又是「撤销了」→ 只数一条，不重复
both = pd.trend([{"id": "x4", "t": T, "state": "结案", "result": "撤销了", "closed": T2,
                  "pardoned": T2}], [], [], days=14, now=NOW, tz_off=UTC_OFF)
check(sum(r["undo"] for r in both["rows"]) == 1, "pardoned 和 result 撤销了同时有 → 只数一条", both["rows"])
# 跨年：日期标签是「月-日」，跨年那两行不能串行（数据按真日期落）
NY = calendar.timegm((2026, 1, 5, 12, 0, 0))
ny = pd.trend([{"id": "ny1", "t": calendar.timegm((2025, 12, 31, 12, 0, 0))},
               {"id": "ny2", "t": calendar.timegm((2026, 1, 1, 12, 0, 0))}],
              [], [], days=14, now=NY, tz_off=UTC_OFF)
nyl = [r["d"] for r in ny["rows"]]
check(nyl[0] == "12-23" and nyl[-1] == "01-05" and len(set(nyl)) == 14,
      "跨年：标签 12-23 → 01-05、14 行不重复", nyl)
check({r["d"]: r for r in ny["rows"]}["12-31"]["filed"] == 1
      and {r["d"]: r for r in ny["rows"]}["01-01"]["filed"] == 1,
      "跨年：12-31 和 01-01 各落自己那行，不串", ny["rows"])
# 366 行（正好一年零一天）首尾是同一个「月-日」：标签会重复，但数据按真日期落，不串行
bigdup = pd.trend([{"id": "bd", "t": NOW, "result": "删除", "closed": NOW}], [], [],
                  days=366, now=NOW, tz_off=UTC_OFF)
labels366 = [r["d"] for r in bigdup["rows"]]
check(labels366[0] == labels366[-1] == "12-02" and len(set(labels366)) == 365,
      "366 行跨年：首尾同是 12-02（月-日标签会重复一次，前端只看一行）", (labels366[0], labels366[-1], len(set(labels366))))
check(bigdup["rows"][0]["del"] == 0 and bigdup["rows"][-1]["del"] == 1,
      "366 行跨年：今年 12-02 判的删除落在最后一行，不落到去年同日那行", (bigdup["rows"][0], bigdup["rows"][-1]))
# days 夹紧：0 → 1 行；3650 → 366 行
one = pd.trend([], [], [], days=0, now=NOW, tz_off=UTC_OFF)
big = pd.trend([], [], [], days=3650, now=NOW, tz_off=UTC_OFF)
check(len(one["rows"]) == 1 and one["rows"][0]["d"] == "12-02", "days=0 → 只画今天一行", one["rows"])
check(big["days"] == 366 and len(big["rows"]) == 366, "days 太大 → 夹到 366 行")
# 坏数据不炸
junk = pd.trend([None, 1, "x", {"id": "j1", "t": "abc", "result": 3}], [None, {"t": T, "check": "x"}],
                [None, {"t": None}], days=3, now=NOW, tz_off=UTC_OFF)
check(len(junk["rows"]) == 3 and sum(sum(v for k, v in r.items() if k != "d") for r in junk["rows"]) == 0,
      "坏数据（None / 字符串 / 不是 dict）不炸、不瞎数", junk["rows"])

# ═══════════════ 2 kpi：KPI 卡 ═══════════════
print("\n[2 kpi：20 个键 / 取不到给 0 / 计数优先]")
BV = {
    "cooling": {A: {"until": T}},
    "blocked": {B: {"t": T}},
    "cooled": {C: {"last": T}},
    "cases": [
        {"id": "c1", "t": T, "state": "审理中"},
        {"id": "c2", "t": T, "state": "结案", "result": "放过"},
        {"id": "c3", "t": T, "state": "结案", "result": "冷却"},
        {"id": "c4", "t": T, "state": "结案", "result": "删除"},
    ],
}
LV = {"lessons": [{"t": T, "faded": False}, {"t": T, "faded": True}, {"t": T3, "faded": False}]}
CARDS = {"llm": {"calls": 3, "limit": 100, "parts": []}, "cases": {"n": 2, "limit": 10},
         "deletes": {"n": 1, "limit": 1}}
LOC = lt("%Y-%m-%d", T)  # 本机时区下 T 是哪天（kpi 没有 tz_off 参数，按本机切天）
MC = {"local_blocks": 4, "mirrored_blocks": 3, "local_lessons": 2, "mirrored_lessons": 2,
      "pending": 2, "failed": 1}
k = pd.kpi(block_view=BV, lessons_view=LV, today={"day": LOC, "screened": 9, "wrong": 4, "learned": 5},
           cards=CARDS, memory_counts=MC, fix_cases=FIX)
check(len(k) == 20 and set(k) == set(pd.KPI_KEYS), "20 个键都在、名字跟契约一致", sorted(k))
check(all(isinstance(v, int) and not isinstance(v, bool) for kk, v in k.items() if kk != "llm_limit_today"),
      "19 个计数都是整数（llm_limit_today 例外：不限时是 None）")
check((k["cooling"], k["blocked"], k["cooled"]) == (1, 1, 1), "冷却中 / 永久不理 / 冷却过的人数", k)
check((k["cases_total"], k["cases_open"], k["passed_total"]) == (4, 1, 1),
      "案子总数 / 审理中 / 放过过的", (k["cases_total"], k["cases_open"], k["passed_total"]))
check((k["cases_today"], k["deletes_today"]) == (2, 1), "今天开庭 / 今天判删除取 cards", (k["cases_today"], k["deletes_today"]))
check((k["lessons_live"], k["lessons_faded"], k["lessons_total"], k["lessons_today"]) == (2, 1, 3, 5),
      "教训：在用 2 / 淡出 1 / 全部 3 / 今天新记 5（取 today 的 learned）", k)
check((k["fix_cases_today"], k["fix_wrong_today"]) == (9, 4), "今天核对 / 其中出错取 today 的 screened / wrong", k)
check((k["lm_local"], k["lm_mirrored"], k["lm_pending"], k["lm_failed"]) == (4, 3, 2, 1),
      "记忆联动：本地 / 已镜像 / 待同步 / 失败", k)
check((k["llm_calls_today"], k["llm_limit_today"]) == (3, 100), "今天调模型 / 上限取 cards.llm", k)
# v0.6.0：cards.llm.limit = None = 不限（main.py 那边「有任何一个开着的用途不限」就给 None）；键没有 → 0
kun = pd.kpi(block_view={}, lessons_view={}, today={"day": LOC}, cards={"llm": {"calls": 7, "limit": None}}, fix_cases=[])
check(kun["llm_limit_today"] is None and kun["llm_calls_today"] == 7,
      "cards.llm.limit 是 None（不限）→ llm_limit_today 也是 None（不是 0）", kun)
kmiss = pd.kpi(block_view={}, lessons_view={}, today={"day": LOC}, cards={"llm": {"calls": 7}}, fix_cases=[])
check(kmiss["llm_limit_today"] == 0, "cards.llm 里没有 limit 这个键 → 0", kmiss)
know = pd.kpi(block_view={}, lessons_view={}, today={"day": LOC}, cards={"llm": {"calls": 7, "limit": 42}}, fix_cases=[])
check(know["llm_limit_today"] == 42, "cards.llm.limit 有数 → 那个数", know)
kneg = pd.kpi(block_view={}, lessons_view={}, today={"day": LOC}, cards={"llm": {"calls": 7, "limit": -1}}, fix_cases=[])
check(kneg["llm_limit_today"] is None, "cards.llm.limit 是 -1（main.py 还没换成 None 时）也按不限（None）算，不会把 -1 画到面板上")

z = pd.kpi(block_view={}, lessons_view={}, today=None, cards={}, memory_counts=None, fix_cases=[])
check(len(z) == 20 and all(v == 0 for v in z.values()), "什么都没有 → 20 个键全是 0", z)

# today 没给计数 → 用 court.log 现数；lessons 自己按 t 数
k2 = pd.kpi(block_view=BV, lessons_view=LV, today={"day": LOC}, cards={"llm": {"calls": None, "limit": "abc"}},
            memory_counts=None, fix_cases=FIX + [{"t": T3, "check": {"verdict": "错了"}}])
check((k2["fix_cases_today"], k2["fix_wrong_today"]) == (2, 1),
      "today 没给 screened / wrong：从 court.log 现数（只有今天的 2 次、1 次出错）", k2)
check(k2["lessons_today"] == 2, "today 没给 learned：按教训 t 现数（今天 2 条）", k2["lessons_today"])
check((k2["llm_calls_today"], k2["llm_limit_today"]) == (0, 0), "cards 给了认不出的数 → 0", k2)
# 没有 faded 键（直接传 lessons.lessons）→ 全当在用
k3 = pd.kpi(block_view={}, lessons_view=[{"t": T}, {"t": T3}], today={"day": LOC}, cards={}, fix_cases=[])
check((k3["lessons_live"], k3["lessons_faded"], k3["lessons_total"]) == (2, 0, 2),
      "教训没有 faded 键（直接传 lessons.lessons）→ 全算在用", k3)
# cards 没给今天开庭 → 用 view 里的案子按 t 数
k4 = pd.kpi(block_view=BV, lessons_view={}, today={"day": LOC}, cards={}, fix_cases=[])
check(k4["cases_today"] == 4, "cards 没给 cases.n → 用 view 里的案子按 t 现数", k4["cases_today"])

# 审理中被撤销的案子（state 还挂着「审理中」、pardoned 有值）不算「还在审」
BV_OPEN = {"cases": [
    {"id": "o1", "t": T, "state": "审理中"},
    {"id": "o2", "t": T, "state": "审理中", "pardoned": T2},
    {"id": "o3", "t": T, "state": "结案", "result": "冷却"},
]}
kop = pd.kpi(block_view=BV_OPEN, lessons_view={}, today={"day": LOC}, cards={}, fix_cases=[])
check(kop["cases_open"] == 1 and kop["cases_total"] == 3,
      "cases_open 排除审理中被撤销的（pardoned），结案的不算", (kop["cases_open"], kop["cases_total"]))

# kpi 跨时区：cards 没给数时按 tz_off 切天（跟 today["day"] 一个口径），不是按宿主机时区
# T 在世界时 11-26 20:30 = 北京 11-27 04:30：同一个案子，tz_off=0 落在 11-26、北京落在 11-27
BV_TZ = {"cases": [{"id": "tz1", "t": T}], "deletes": [{"t": T}]}
ktz_utc = pd.kpi(block_view=BV_TZ, lessons_view={"lessons": [{"t": T}]}, today={"day": "2026-11-26"},
                 cards={}, fix_cases=[{"t": T, "check": {"verdict": "错了"}}], tz_off=UTC_OFF)
ktz_bj = pd.kpi(block_view=BV_TZ, lessons_view={"lessons": [{"t": T}]}, today={"day": "2026-11-27"},
                cards={}, fix_cases=[{"t": T, "check": {"verdict": "错了"}}], tz_off=BJ_OFF)
check((ktz_utc["cases_today"], ktz_utc["lessons_today"], ktz_utc["fix_cases_today"], ktz_utc["deletes_today"])
      == (1, 1, 1, 1), "tz_off=0：T 是 11-26，案子 / 教训 / 核对 / 删除都算进 11-26", ktz_utc)
check((ktz_bj["cases_today"], ktz_bj["lessons_today"], ktz_bj["fix_cases_today"], ktz_bj["deletes_today"])
      == (1, 1, 1, 1), "tz_off=北京时间：同一个 T 是 11-27，全部算进 11-27（不是照宿主机时区）", ktz_bj)
# 宿主机时区跟给的 tz_off 不同：两边的日子都对，说明确实按 tz_off 切（宿主机是哪边都不影响）
check(ktz_utc["cases_today"] == 1 and ktz_bj["cases_today"] == 1, "宿主机时区跟 tz_off 不同也按 tz_off 切天")
# 不传 tz_off → 跟以前一样按宿主机时区
HOST_DAY = pd._day_key(T)
kdef = pd.kpi(block_view=BV_TZ, lessons_view={"lessons": [{"t": T}]}, today={"day": HOST_DAY},
              cards={}, fix_cases=[{"t": T, "check": {"verdict": "错了"}}])
check((kdef["cases_today"], kdef["lessons_today"], kdef["fix_cases_today"], kdef["deletes_today"]) == (1, 1, 1, 1),
      "不传 tz_off：跟以前的 kpi 一样按宿主机时区数「今天」", (HOST_DAY, kdef["cases_today"]))
# 删除记录有 day 就按 day；没有 day 才按 t 切天
BV_DEL = {"cases": [], "deletes": [{"t": T2, "day": "2026-11-27"}, {"t": T3}]}
kdel = pd.kpi(block_view=BV_DEL, lessons_view={}, today={"day": "2026-11-27"}, cards={}, fix_cases=[])
check(kdel["deletes_today"] == 1, "deletes_today 兜底：有 day 的按 day 数（T2 的 t 不是这天但 day 是）", kdel["deletes_today"])
kdel2 = pd.kpi(block_view=BV_DEL, lessons_view={}, today={"day": "2026-11-25"}, cards={},
               fix_cases=[], tz_off=UTC_OFF)
check(kdel2["deletes_today"] == 1, "deletes_today 兜底：没有 day 的按 t 切天（T3 落在 11-25）", kdel2["deletes_today"])
kdel3 = pd.kpi(block_view={"deletes": [{"t": T}]}, lessons_view={}, today={"day": "2026-11-26"},
               cards={}, fix_cases=[], tz_off=UTC_OFF)
check(kdel3["deletes_today"] == 1, "deletes_today 兜底：cards 连 deletes 都没有也能从 view 数", kdel3["deletes_today"])
kdel0 = pd.kpi(block_view={}, lessons_view={}, today={"day": "2026-11-26"}, cards={}, fix_cases=[])
check(kdel0["deletes_today"] == 0, "deletes_today 兜底：没有删除记录 → 0（不是 -1）", kdel0["deletes_today"])

# ═══════════════ 3 health：系统健康 ═══════════════
print("\n[3 health：四个状态 / 体检项映射 / 三种覆盖]")
ITEMS = [
    {"id": "store.block", "status": "ok", "title": "拉黑庭的存档", "now": "能读能写 · 最近一次写盘 3 分钟前"},
    {"id": "store.files", "status": "ok", "title": "别的存档", "now": "教训、状态 能读能写"},
    {"id": "conf.clamp", "status": "ok", "title": "数字项", "now": "都在能用的范围里"},
    {"id": "cost.today", "status": "ok", "title": "花费", "now": "今天调模型 3 次（上限 100）"},
    {"id": "cost.核对", "status": "warn", "title": "核对连续失败", "now": "先停到 12:30", "why": "连续失败 3 次"},
    {"id": "caps.web_api", "status": "warn", "title": "面板没注册上", "now": "面板没注册上"},
    {"id": "qq.platform", "status": "skip", "title": "QQ 平台", "now": "这一项查不了"},
    {"id": "qq.connected", "status": "ok", "title": "QQ 已连上", "now": "连着 1 个 QQ 号"},
    {"id": "model.judge", "status": "ok", "title": "法官模型", "now": "「m1」"},
    {"id": "model.check", "status": "skip", "title": "核对模型", "now": "这一项查不了"},
    {"id": "tool.active", "status": "error", "title": "立案工具被停用了", "now": "工具被停用了", "why": "模型调不了"},
    {"id": "memory.link", "status": "info", "title": "记忆联动", "now": "没装 LivingMemory"},
    {"id": "core.version", "status": "ok", "title": "版本", "now": "插件 v0.6.0"},
]
h = pd.health(ITEMS, memory_status="missing")
st = {x["id"]: x for x in h}
check(len(h) == 10 and all(set(x) == {"id", "name", "status", "detail"} for x in h),
      "10 行，每行正好 id / name / status / detail", len(h))
check(all(x["status"] in pd.HEALTH_STATUSES for x in h), "status 只在四个值里", [x["status"] for x in h])
check(len({x["id"] for x in h}) == 10, "id 不重复")
check(st["block_store"]["status"] == "healthy" and "能读能写" in st["block_store"]["detail"],
      "拉黑庭存档：store.block → 正常，detail 是「现在」那行", st["block_store"])
check(st["lessons_store"]["status"] == "healthy" and "教训" in st["lessons_store"]["detail"],
      "教训存档：store.files → 正常", st["lessons_store"])
check(st["spend"]["status"] == "warn" and "12:30" in st["spend"]["detail"],
      "花费：最差的一项（cost.核对 warn）压过 cost.today 的 ok", st["spend"])
h_un = {x["id"]: x for x in pd.health([{"id": "cost.today", "status": "ok", "title": "花费",
                                        "now": "花费（今天）：法官 3 次（不限）"}])}
check("（不限）" in h_un["spend"]["detail"] and "上限 0" not in h_un["spend"]["detail"],
      "花费那行的上限是不限（体检写的「（不限）」）：原样带出来，不改写、不丢", h_un["spend"])
check(st["panel"]["status"] == "warn", "面板接口：caps.web_api warn → warn", st["panel"])
check(st["qq"]["status"] == "healthy", "QQ 连接：qq.connected ok 压过 qq.platform 的查不了", st["qq"])
check(st["tool"]["status"] == "unhealthy" and "工具被停用了" in st["tool"]["detail"],
      "立案工具：tool.active error → unhealthy，detail 带「现在」", st["tool"])
check(st["check_model"]["status"] == "off", "核对模型：体检项 skip（查不了）→ off", st["check_model"])
check("core.version" not in {x["id"] for x in h}, "映射不到的体检项（版本）不硬塞进来")
check(st["memory"]["status"] == "off" and "LivingMemory" in st["memory"]["detail"],
      "记忆联动：missing → off，detail 是给人看的那句", st["memory"])

# 记忆四种状态
ms = {s: {x["id"]: x for x in pd.health([], memory_status=s, memory_text=f"记忆：{s}")}["memory"] for s in
      ("off", "missing", "ready", "error")}
check(ms["ready"]["status"] == "healthy" and ms["ready"]["detail"] == "记忆：ready",
      "记忆联动 ready → healthy，detail 用 memory_text", ms["ready"])
check(ms["missing"]["status"] == "off" and ms["missing"]["detail"] == "记忆：missing", "missing → off", ms["missing"])
check(ms["off"]["status"] == "off" and ms["off"]["detail"] == "记忆：off", "off → off", ms["off"])
check(ms["error"]["status"] == "warn" and "记忆：error" in ms["error"]["detail"],
      "error → warn（跟体检 memory.link 一致：同步出错不影响判案）", ms["error"])
check({x["id"]: x for x in pd.health([], memory_status="missing", memory_text="")}["memory"]["detail"],
      "memory_text 空 → 用默认那句（不会空着）")

# 三种覆盖
hb = {x["id"]: x for x in pd.health(ITEMS, block_broken="读坏了（第 1 行格式不对）", state_health="state.json 用了备份")}
check(hb["block_store"]["status"] == "unhealthy" and "backups/" in hb["block_store"]["detail"],
      "档案坏：拉黑庭存档 unhealthy，detail 说去哪换备份（backups/）", hb["block_store"])
check(hb["state_store"]["status"] == "unhealthy" and "state.json 用了备份" in hb["state_store"]["detail"],
      "状态存档的毛病：那行 unhealthy", hb["state_store"])
hp = {x["id"]: x for x in pd.health(ITEMS, panel_ok=False)}
check(hp["panel"]["status"] == "unhealthy" and ("日志" in hp["panel"]["detail"] or "重载" in hp["panel"]["detail"]),
      "面板没注册（panel_ok=False）：面板接口 unhealthy，detail 写去哪看", hp["panel"])
he = {x["id"]: x for x in pd.health([])}
check(all(x["status"] == "off" for x in he.values()) and len(he) == 10,
      "体检一条都没给：10 行全 off（不瞎报正常）", [(x["id"], x["status"]) for x in he.values()])
check(pd.health("坏数据")[0]["status"] in pd.HEALTH_STATUSES, "doctor_items 不是 list 也不炸")
# 体检的 status 带空格 / 大小写不一 → 先 strip + lower 再映射（以前只 lower，「 OK 」认成 off）
hw = {x["id"]: x for x in pd.health([
    {"id": "store.block", "status": " OK ", "now": "能读能写"},
    {"id": "cost.today", "status": " Warn ", "now": "花费", "why": "今天停了一会儿"},
])}
check(hw["block_store"]["status"] == "healthy", "status「 OK 」（带空格）→ healthy", hw["block_store"])
check(hw["spend"]["status"] == "warn" and "今天停了一会儿" in hw["spend"]["detail"],
      "status「 Warn 」（带空格）→ warn，why 也带出来", hw["spend"])
check({x["id"]: x for x in pd.health([{"id": "store.block", "status": "看不懂", "now": "x"}])}
      ["block_store"]["status"] == "off", "认不出的 status → off（不瞎报正常）")

# ═══════════════ 4 export_pack：排障包 ═══════════════
print("\n[4 export_pack：能 json.dumps / 兜底打码 / 该留的键留着]")
STATE = {
    "version": "0.6.0",
    "masked": True,
    "now": T,
    "block": {"cases": [{"id": "1126-1", "case": "1126-1", "t": T, "name": "阿*",
                         "why": "阿* 加了 10001 想骂人 的号", "ref": "u:ABCDEFGHIJKL"}]},
    "spend": {"tokens": 12345, "usd": 0.02},  # KEEP 键：整棵跳过（token 数不是号码）
    "day": "2026-11-27",
    "groups": ["群 75011 有 2 个人", "10002"],
}
DOC = {"items": [{"id": "store.block", "now": "群 75011 能读能写"}], "version": "0.6.0"}
SPEND = {"calls": 12, "money": "约 ¥1.20", "tokens_text": "12345"}
MEM = {"status": "ready", "recent": [{"who": "阿* 人#abcd", "title": "名单 75011"}]}
pack = pd.export_pack(STATE, DOC, SPEND, MEM, now=T)
try:
    dump = json.dumps(pack, ensure_ascii=False)
    ok_json = True
except Exception as e:  # noqa: BLE001
    dump, ok_json = repr(e), False
check(ok_json, "json.dumps 能序列化", dump)
check(pack["name"] == "鱼力max · 法庭" and pack["version"] == "0.6.0" and pack["exported_at"] == int(T),
      "名字 / 版本 / 导出时间", (pack["name"], pack["version"], pack["exported_at"]))
check(pack["note"] == "打了码：没有 QQ 原号、全名、群号", "note 一字不差", pack["note"])
check(pack["doctor"] == DOC or pack["doctor"]["items"][0]["now"].endswith("# 能读能写"),
      "doctor 在包里（群号打码）", pack["doctor"])
check("75011" not in dump and "10001" not in dump and "10002" not in dump,
      "5 位号码在包里搜不到（案子里的、群里的、列表里的数字）", dump)
check("12345" not in dump.replace("\"tokens\": 12345", "").replace('"tokens_text": "12345"', ""),
      "自由文字里的 5 位数换成了 #", dump)
check("阿*" in dump and "阿木" not in dump, "打码后的名字留着、全名没有（全名上游就换掉了）")
check(pack["state"]["block"]["cases"][0]["case"] == "1126-1", "case 键（案号）不被打掉", pack["state"]["block"]["cases"][0])
check(pack["state"]["block"]["cases"][0]["ref"] == "u:ABCDEFGHIJKL", "ref 键不被打掉")
check(pack["state"]["day"] == "2026-11-27", "day 键不被打掉")
check(pack["state"]["spend"]["tokens"] == 12345, "spend 那一棵整棵跳过（token 数不是号码）", pack["state"]["spend"])
check(pack["state"]["block"]["cases"][0]["why"] == "阿* 加了 # 想骂人 的号",
      "自由文字：5 位以上的数换 #，别的一个字不动", pack["state"]["block"]["cases"][0]["why"])
check(pack["memory"]["recent"][0]["title"] == "名单 #", "memory 里的自由文字也打码", pack["memory"])
check(pack["doctor"]["items"][0]["id"] == "store.block", "体检项的 id 不被打掉", pack["doctor"]["items"][0])

# 没上游打码的 state（直接把 snapshot() 塞进来）：兜底也要顶住
RAW = {
    "version": "0.6.0",
    "name": "阿木木",
    "block": {"blocked": {A: {"uid": A, "name": "阿木木", "why": "加了 10002 想骂人"}},
              "cases": [{"id": "1126-9", "case": "1126-9", "t": T, "name": "阿木木",
                         "who": "阿木木（人#abcd）"}]},
    "lessons": {"lessons": [{"name": "阿木木", "about_name": "阿木木", "src": "群 75011"}]},
    "id": {"10001": ["10002", {"name": "阿木木"}]},  # id 是 KEEP 键，但值是 dict → 照样往下打（整棵跳过兜不住）
    "audit": [{"who": "管理员 阿木木"}],
    "spend": {"tokens": 12345, "text": "用了 12345 个 token"},
}
rp = pd.export_pack(RAW, now=T)
rd = json.dumps(rp, ensure_ascii=False)
check(all(s not in rd for s in (A, B, GU1)), "没上游打码的输入：号码 / 群号一个都搜不到", rd)
check("阿木木" not in rd, "没上游打码的输入：全名搜不到（name / who / about_name 只留第一个字）", rd)
check(rp["state"]["name"] == "阿*" and rp["state"]["audit"][0]["who"] == "管*",
      "没上游打码的名称：根上的 name、审计的 who 都只留第一个字", (rp["state"]["name"], rp["state"]["audit"]))
check(set(rp["state"]["block"]["blocked"]) == {"#"} and rp["state"]["block"]["blocked"]["#"]["name"] == "阿*",
      "dict 的键也打码（QQ 号当键 → #），里面的 name 只留第一个字", rp["state"]["block"]["blocked"])
check(rp["state"]["id"]["#"] == ["#", {"name": "阿*"}],
      "KEEP 键 id 的值是 dict → 照样往下打（键 #、值 #、名字首字）", rp["state"]["id"])
check(rp["state"]["spend"]["tokens"] == 12345 and rp["state"]["spend"]["text"] == "用了 # 个 token",
      "KEEP 键 spend 的整数值留着，字符串值照样打码", rp["state"]["spend"])
check(rp["state"]["block"]["cases"][0]["case"] == "1126-9"
      and rp["state"]["block"]["cases"][0]["who"] == "阿*",
      "case 键（案号）留着、who 只留第一个字", rp["state"]["block"]["cases"][0])

p0 = pd.export_pack({})
check(p0["state"] == {} and p0["doctor"] is None and p0["spend"] is None and p0["memory"] is None,
      "只给 state：其余三个是 null（键都在）", p0)
check(pd.export_pack("坏数据")["state"] == {}, "state 不是 dict 也不炸")

# ═══════════════ 5 这个测试文件自己 ═══════════════
print("\n[5 这个测试文件]")
me = Path(__file__).resolve().read_text(encoding="utf-8")
check(not re.findall(r"\d{6,}", me), "测试文件里没有 6 位以上的数", re.findall(r"\d{6,}", me)[:3])

ok = sum(1 for c_, _ in RES if c_)
bad = [m_ for c_, m_ in RES if not c_]
print("\n" + "=" * 60)
print(f"  结果：{ok} 项过了" + (f"，{len(bad)} 项没过" if bad else "，全过"))
for m_ in bad:
    print("    -", m_)
print("=" * 60)
sys.exit(1 if bad else 0)