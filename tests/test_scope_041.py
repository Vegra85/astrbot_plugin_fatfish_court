#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v0.4.1（教训分「事 / 人 / 群」、判决挂一个附属人；Mario 11-27）的单测（不用装 AstrBot、不连外网，几秒钟）：
python tests/test_scope_041.py [插件目录 默认上一层]
测：① core/court.py：判断规则里多 scope / about 两项；【候选的人】那一段只有 人#编码 和名片（没有候选 → 输入一个字都不变）；
      parse_screen 读得严：scope 不是「事 / 人 / 群」→ 事，about 只认候选里的编码 / 序号（越界、不在名单里、写了好几个 → 没有）；
      删数据时内存里别人的案子上的候选、核对结果里的「关于谁」一起抹
   ② core/lessons.py：存 scope / about_uid / about_name；「人」认不出是谁 → 挂指出这句的人；老教训（没有 scope）= 事、行为不变；
      match：事到处用、群只在那个对话、人只在附属人说话 / @ / 引用 / 提到名片时用且排在前面；私聊照旧只在那个私聊；
      合并：只往更具体的方向改（人 > 群 > 事）、关于不同的人不并、「群」只并同一个对话；面板改范围、清附属人；删数据按附属人整条删
   ③ main.py（假的 astrbot 包）：候选人怎么找（指出的人 → @ 的人 → 引用那条的发送者 → 最近说过话的人，机器人和 @全体 不算）；
      核对 → 记下附属人（判断模型只见过编码）；回话请求里按范围给；忘记 / 忘记我按附属人删；「/纠错 教训」、日志打码；
      面板：state 打码 / full=1、op scope（立即生效）/ about_clear（只认 ref、先预览 + 确认码、审计打码）、老接口 m 不认这两个
   ④ 文档：README 写了三种范围；这个文件里没有 6 位以上的数
号码都是编的 5 位数，名字都是编的（阿木、小橙、老王、大刘、管理员甲）。"""

import asyncio
import json
import re
import sys
import tempfile
import time
import types
from pathlib import Path

d = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent)
sys.path.insert(0, str(d))
sys.path.insert(0, str(d / "tests"))
import fake_astr as fa  # noqa: E402

fa.install()
from core import court as ct  # noqa: E402
from core import lessons as ls  # noqa: E402

RES = []


def check(c, m, why=""):
    RES.append((bool(c), m))
    print(("  [过]   " if c else "  [没过] ") + m + ("" if c or not why else f"\n           {str(why)[:700]}"))


A, B, C, D, ADMIN, BOT = "10001", "10002", "10003", "10004", "10009", "20000"
NA, NB, NC, ND, NADM = "阿木", "小橙", "老王", "大刘", "管理员甲"
G1, G2 = "75011", "75022"
GU1, GU2 = f"aiocqhttp:GroupMessage:{G1}", f"aiocqhttp:GroupMessage:{G2}"
PA = f"aiocqhttp:FriendMessage:{A}"
NUMS = (A, B, C, D, ADMIN, BOT, G1, G2)
NAMES = (NA, NB, NC, ND, NADM)
T = 1_800_000_000.0
BANNED = ("你可以说", "比如说", "语气", "口吻", "卖萌", "撒娇", "记得要")


def leaks(obj):
    """测试号码（按整段数字认）和名字"""
    s = obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False)
    out = [n for n in NUMS if re.search(r"(?<![\d.])" + n + r"(?!\d)", s)]
    return out + [n for n in NAMES if n in s]


def judge_json(**kw):
    base = {"real": True, "checkable": True, "evidence": 1, "verdict": "机器人错了", "wrong": "", "right": "", "basis": "", "topic": ""}
    base.update(kw)
    return json.dumps(base, ensure_ascii=False)


CANDS = [
    {"uid": A, "code": "人#aaaa", "name": NA, "why": "指出这句的人"},
    {"uid": B, "code": "人#bbbb", "name": NB, "why": "这句 @ 的人"},
    {"uid": C, "code": "人#cccc", "name": "", "why": "最近说过话"},
]

# ═══════════════ ① core/court.py ═══════════════
print("[① core/court.py：判断规则、候选人那一段、读 scope / about]")
check("9. scope" in ct.SCREEN and "10. about" in ct.SCREEN and '"scope": "事/人/群"' in ct.SCREEN and '"about": ""' in ct.SCREEN
      and "拿不准写 事" in ct.SCREEN and "【候选的人】" in ct.SCREEN and ct.SCOPES == ("事", "人", "群"),
      "判断规则多两项：scope（事 / 人 / 群，拿不准写事）、about（从【候选的人】里抄编号）；JSON 格式里也有这两项", ct.SCREEN[-700:])
check(not [w for w in BANNED if w in ct.SCREEN + ct.ABOUT_HEAD], "判断规则、候选那一段的标题里没有禁用词")
norm = ct.about_cands(CANDS + [{"uid": D, "code": "人#aaaa", "name": ND}, {"uid": D, "code": "10004", "name": ND}, "x",
                               {"uid": D, "code": "人#dddd", "name": f"「{ND}」号 {D}"}])
check([c["code"] for c in norm] == ["人#aaaa", "人#bbbb", "人#cccc", "人#dddd"] and norm[3]["name"] == f"{ND}号 #",
      "候选整理：编号得是 人#xxxx、同一个编号只留第一个、不是 dict 的不要；名片里的「」去掉、5 位以上的数换成 #", norm)
many = [{"uid": str(10010 + i), "code": "人#" + "abcdefgh"[i] * 4, "name": f"人{i}"} for i in range(8)]
check(len(ct.about_cands(many)) == ct.ABOUT_MAX == 6, "候选最多 ABOUT_MAX（6）个")
case = {"name": NA, "his": "你说错了，我生日是 3 月 5 日", "her": "你生日是 3 月 6 日", "how": "它刚回过他", "prompt": "我生日是几号"}
plain = ct.screen_input(case, ["阿木: 我生日是几号"], now=T)
check("【候选的人】" not in plain and ct.screen_input(dict(case, about_cands=[]), ["阿木: 我生日是几号"], now=T) == plain,
      "没有候选 → 判断模型的输入里没有那一段（跟以前一字不差）", plain[-200:])
withc = ct.screen_input(dict(case, about_cands=CANDS), ["阿木: 我生日是几号"], now=T)
check(withc.startswith(plain) and "\n" + ct.ABOUT_HEAD + "\n1. 人#aaaa「阿木」：指出这句的人\n2. 人#bbbb「小橙」：这句 @ 的人\n3. 人#cccc（没名片）：最近说过话" in withc
      and A not in withc and B not in withc and C not in withc,
      "有候选 → 多一段【候选的人】：序号 + 人#编码 + 「名片」+ 为什么；不放 QQ 号", withc[-260:])
web = "【网上查到的（可能不准）】\nx\n【网上查到的到此为止】"
w2 = ct.screen_input(dict(case, about_cands=CANDS), [], now=T, web=web)
check(w2.index("【候选的人】") < w2.index("【网上查到的"), "上网查的那段照旧在最后（候选在它前面）")

v = ct.parse_screen(judge_json(scope="人", about="人#bbbb"), CANDS)
check(v and v["scope"] == "人" and v["about"] == "人#bbbb" and v["about_uid"] == B and v["about_name"] == NB,
      "scope=人、about=人#bbbb → 范围「人」、关于小橙（原号只从候选里取）", v)
v0 = ct.parse_screen(judge_json(), CANDS)
check(v0["scope"] == "事" and v0["about"] == "" and v0["about_uid"] == "" and v0["about_name"] == "",
      "没写 scope / about（老格式的回答）→ 事、没有附属人", v0)
check(ct.parse_screen(judge_json(scope="人", about="人#bbbb")) ["about_uid"] == "", "没给候选（cands=None）→ about 一律没有")
for raw_s, want in (("群", "群"), (" 人。", "人"), ("「事」", "事"), ("人（阿木）", "事"), ("个人", "事"), ("person", "事"),
                    ("", "事"), (None, "事"), (3, "事"), ("事/人/群", "事")):
    got = ct.parse_screen(judge_json(scope=raw_s), CANDS)["scope"]
    check(got == want, f"scope 写成 {raw_s!r} → {want}（只认这三个字，去掉空白引号句号以后要正好对上）", got)
for raw_a, want in (("人#BBBB", B), ("bbbb", B), ("#bbbb", B), ("人＃bbbb", B), ("人#bbbb（小橙）", B), (2, B), ("2", B),
                    (1.0, A), (0, ""), (4, ""), ("9", ""), ("-1", ""), ("人#zzzz", ""), ("人#aaaa 或 人#bbbb", ""), ("无", ""),
                    ("", ""), (None, ""), (True, ""), ("小橙", ""), ([1], ""), ({"code": "人#bbbb"}, "")):
    got = ct.parse_screen(judge_json(scope="人", about=raw_a), CANDS)["about_uid"]
    check(got == want, f"about 写成 {raw_a!r} → {'关于 ' + want if want else '没有'}（越界 / 不在名单里 / 好几个 / 写名字 → 没有）", got)
check(ct.parse_screen('{"real": true, "verdict": "不好说", "scope": "人"}', CANDS) is None, "verdict 认不出照旧 None（scope 不救它）")

c = ct.Court(clock=lambda: T)
c.her[GU1] = [{"t": T - 30, "text": "你生日是 3 月 6 日", "uid": A, "prompt": "我生日是几号"}]
k = c.observe(GU1, False, A, NA, "你说错了，我生日是 3 月 5 日", now=T, to_her=True)
k["about_cands"] = [dict(x) for x in CANDS]
c.set_result(k, ct.parse_screen(judge_json(scope="人", about="人#bbbb"), k["about_cands"]), now=T + 1)
c.forget_uid(B)
r = c.res.get((GU1, A)) or {}
check(r and [x["uid"] for x in r["case"]["about_cands"]] == [A, C] and r["v"]["about_uid"] == "" and r["v"]["about"] == "",
      "删小橙的数据：阿木那一案上的候选里去掉他、核对结果里「关于谁」是他的抹掉（案子本身留着）", r)

# ═══════════════ ② core/lessons.py ═══════════════
print("\n[② core/lessons.py：存、用、合并、改、删]")
tmp = Path(tempfile.mkdtemp())
now = [T]


def store(name="l.json"):
    return ls.LessonStore(tmp / name, clock=lambda: now[0])


def fact(L, conv=GU1, uid=A, name=NA, cid="1-1", her="你生日是 3 月 6 日", prompt="我生日是几号", private=False, **v):
    base = {"real": True, "verdict": "错了", "wrong": her, "right": "生日是 3 月 5 日", "basis": "他自己说的", "topic": "生日 几号"}
    base.update(v)
    return L.add_fact({"id": cid, "conv": conv, "private": private, "uid": uid, "name": name, "her": her, "prompt": prompt}, base)


L = store()
lp = fact(L, scope="人", about_uid=B, about_name=NB)
x = L.get(lp)
check(x["scope"] == "人" and x["about_uid"] == B and x["about_name"] == NB and x["uid"] == A and ls.scope_of(x) == "人",
      "记一条「人」：范围、附属人（原号 + 名片）跟着存；指出的人照旧在 uid", x)
check(L.last_add == {"id": lp, "merged": False, "scope": "人", "was": ""}, "last_add：新记的一条（外壳记日志用）", L.last_add)
L2 = store("l2.json")
l2 = fact(L2, scope="人")
check(L2.get(l2)["about_uid"] == A and L2.get(l2)["about_name"] == NA, "范围「人」却没认出关于谁 → 挂指出这句的人", L2.get(l2))
l3 = fact(L2, cid="1-2", uid=C, name=C, her="地球是平的", prompt="地球什么形状", topic="地球 形状", right="地球是球体", scope="人")
check(L2.get(l3)["about_uid"] == C and L2.get(l3)["about_name"] == "", "挂指出的人时：他没名片（名字就是号）→ 不把号当名片记", L2.get(l3))
l4 = fact(L2, cid="1-3", uid=D, name=ND, her="月亮是方的", prompt="月亮什么样", topic="月亮 形状", right="月亮是圆的", scope="人间")
check(L2.get(l4)["scope"] == "事" and L2.get(l4)["about_uid"] == "", "scope 写坏了（存档里也一样）→ 事", L2.get(l4))
check(ls.scope_of({"kind": "事实"}) == "事" and ls.scope_of({"kind": "事实", "scope": "人"}) == "事"
      and ls.scope_of({"kind": "事实", "scope": "群"}) == "群" and ls.scope_of({"kind": "格式", "scope": "人"}) == ""
      and ls.scope_of({"scope": "x"}) == "事" and ls.scope_of(None) == "",
      "scope_of：没写 / 写坏了 = 事；「人」没有附属人 = 事；格式教训 = \"\"")

# ── match：三种范围 ──
L = store("m.json")
le = fact(L, cid="2-1", her="二战是 1944 年结束的", prompt="二战哪年结束", right="1945 年", topic="二战 结束 年份")
lg = fact(L, cid="2-2", her="群聚会是 6 点", prompt="我们群聚会几点", right="群聚会是 7 点", topic="群聚会 几点", scope="群")
lpp = fact(L, cid="2-3", her="阿木生日是 3 月 6 日", prompt="阿木生日是几号", right="阿木生日是 3 月 5 日", topic="生日 几号",
           scope="人", about_uid=A, about_name=NA)
ids = lambda rows: [r["id"] for r in rows]  # noqa: E731
check(ids(L.match(GU2, D, ["二战到底哪一年结束的"])) == [le], "「事」：别的群、别的人问到也提醒（跟以前一样）")
check(ids(L.match(GU1, D, ["群聚会几点开始来着"])) == [lg] and L.match(GU2, D, ["群聚会几点开始来着"]) == []
      and L.match(PA, A, ["群聚会几点开始来着"]) == [],
      "「群」：只在记下它的那个群；别的群、私聊都不给")
q = ["生日是几号来着"]
check(L.match(GU1, D, q) == [] and L.match(GU2, B, q) == [], "「人」：别人问、没 @ / 引用 / 提到他 → 不给（话题词对得上也不给）")
check(ids(L.match(GU2, A, q)) == [lpp], "「人」：附属人自己在说话 → 给（哪个群都行）")
check(ids(L.match(GU1, D, q, mentioned={A})) == [lpp] and L.match(GU1, D, q, mentioned={B}) == [],
      "「人」：这一轮 @ / 引用了附属人（外壳给 mentioned）→ 给；@ 的是别人 → 不给")
check(ids(L.match(GU1, D, ["阿木的生日是几号"])) == [lpp], "「人」：话里提到他存着的名片 → 给")
check(ids(L.match(GU1, D, ["小木头的生日是几号"], names={A: {"小木头"}})) == [lpp] and L.match(GU1, D, ["木的生日是几号"], names={A: {"木"}}) == [],
      "「人」：提到外壳记的他用过的名片也算；1 个字的名片不算")
check(L.match(GU1, D, ["阿木今天吃什么"]) == [], "「人」：提到他但话题词对不上两个 → 照旧不给")
# 一条「事」：话题词对上的比「人」那条还多一个、也是阿木指出的 —— 不加分的话它排前面
lpb = fact(L, cid="2-4", her="我的快递是几号来着", prompt="快递几号到", right="快递 9 号到", topic="快递 几号")
rows = L.match(GU1, A, ["我的生日是几号来着"], n=2)
check(lpb != lpp and ids(rows) == [lpp, lpb], "「人」对上附属人时加的分高（PERSON_BONUS）：话题词少对上一个也排在前面", ids(rows))
L.lessons.append({"id": "old00001", "kind": "事实", "t": T, "last": T, "n": 1, "when": "二战哪年结束", "wrong": "1944 年", "right": "1945 年",
                  "src": "x指出、核对过", "conv": GU1, "uid": C, "uids": [C], "keys": sorted(ls.topic_keys("二战 结束 年份", "1944 年", "1945 年"))})
check("old00001" in ids(L.match(GU2, D, ["二战到底哪一年结束的"], n=5)), "老教训（没有 scope / about_uid 这两项）：照旧到处给")
L.lessons.append({"id": "bad00001", "kind": "事实", "t": T, "last": T, "n": 1, "scope": "人", "about_uid": "", "wrong": "火星有 3 个卫星",
                  "right": "火星有 2 个卫星", "conv": GU1, "uid": C, "keys": sorted(ls.topic_keys("火星 卫星"))})
check(ids(L.match(GU2, D, ["火星有几个卫星"])) == ["bad00001"], "坏数据（「人」没有附属人）→ 当「事」用（不至于永远用不上）")

# ── 老数据兼容：没有 scope 的 lessons.json 读进来，跟以前一模一样 ──
oldf = tmp / "old.json"
oldf.write_text(json.dumps({"lessons": [
    {"id": "o1", "kind": "事实", "t": T, "last": T, "n": 1, "used": 0, "used_t": 0, "when": "长城多长", "wrong": "长城 2 万公里",
     "right": "长城 21196 公里", "basis": "测绘", "topic": "长城 长度", "src": "老王指出、核对过", "conv": GU1, "private": False,
     "uid": C, "uids": [C], "name": NC, "case": "9-1", "keys": sorted(ls.topic_keys("长城 长度", "长城 2 万公里", "长城 21196 公里", "长城多长"))},
    {"id": "o2", "kind": "事实", "t": T, "last": T, "n": 1, "when": "我家在哪", "wrong": "东门", "right": "西门", "topic": "住哪 门口",
     "src": "阿木指出、核对过", "conv": PA, "private": True, "uid": A, "uids": [A], "name": NA, "keys": sorted(ls.topic_keys("住哪 门口 东门 西门"))},
]}, ensure_ascii=False), encoding="utf-8")
before = oldf.read_bytes()
LO = ls.LessonStore(oldf, clock=lambda: T)
check(ids(LO.match(GU2, D, ["长城到底有多长"])) == ["o1"] and ids(LO.match(PA, A, ["住哪个门口 西门"])) == ["o2"]
      and LO.match(GU1, A, ["住哪个门口 西门"]) == [] and oldf.read_bytes() == before,
      "老存档：没有范围的都当「事」到处给；私聊里记的照旧只在那个私聊（private_stay 不变）；读进来不改文件", oldf.read_text(encoding="utf-8")[:80])
vo = {r["id"]: r for r in LO.view()["lessons"]}
check(vo["o1"]["scope"] == "事" and vo["o1"]["about_uid"] == "" and LO.counts()["scope"] == {"事": 2, "人": 0, "群": 0},
      "面板 view：老教训显示范围「事」、没有附属人；counts 按范围数", (vo["o1"], LO.counts()))
LP = store("p.json")
lpv = fact(LP, conv=PA, private=True, scope="人", about_uid=A, about_name=NA)
check(ids(LP.match(PA, A, q)) == [lpv] and LP.match(GU1, A, q) == [], "私聊里记的「人」：照旧只在那个私聊里用（他去群里说话也不带）")

# ── 合并：只往更具体的方向改 ──
print("\n[② 合并：人 > 群 > 事]")
LM = store("merge.json")
m1 = fact(LM, cid="3-1", her="长城 2 万公里", prompt="长城多长", right="长城 21196 公里", topic="长城 长度")
m1b = fact(LM, cid="3-2", uid=B, name=NB, her="长城 2 万公里", prompt="长城多长", right="长城 21196 公里", topic="长城 长度",
           scope="人", about_uid=B, about_name=NB)
xm = LM.get(m1)
check(m1b == m1 and xm["scope"] == "人" and xm["about_uid"] == B and xm["n"] == 2
      and LM.last_add == {"id": m1, "merged": True, "scope": "人", "was": "事"},
      "「事」+ 同一件事判成「人」（关于小橙）→ 并进去、范围改成「人」、附属人跟这一次的", (xm, LM.last_add))
m1c = fact(LM, cid="3-3", uid=C, name=NC, her="长城 2 万公里", prompt="长城多长", right="长城 21196 公里", topic="长城 长度")
check(m1c == m1 and LM.get(m1)["scope"] == "人" and LM.get(m1)["about_uid"] == B and LM.last_add["was"] == "人",
      "「人」+ 同一件事判成「事」→ 并进去、范围不往回改（还是「人」、还是小橙）", LM.get(m1))
m1d = fact(LM, cid="3-4", uid=D, name=ND, her="长城 2 万公里", prompt="长城多长", right="长城 21196 公里", topic="长城 长度",
           scope="人", about_uid=C, about_name=NC)
check(m1d and m1d != m1 and LM.get(m1d)["about_uid"] == C, "关于小橙的和关于老王的（同一句错话）→ 不并：两条", [x["id"] for x in LM.lessons])
g1 = fact(LM, cid="4-1", her="群聚会是 6 点", prompt="聚会几点", right="群聚会是 7 点", topic="群聚会 几点", scope="群")
g2 = fact(LM, cid="4-2", conv=GU2, uid=B, name=NB, her="群聚会是 6 点", prompt="聚会几点", right="群聚会是 7 点", topic="群聚会 几点")
check(g2 != g1 and LM.get(g1)["conv"] == GU1 and LM.get(g2)["conv"] == GU2 and ls.scope_of(LM.get(g2)) == "事",
      "群 1 的「群」+ 群 2 判成「事」的同一件事 → 不并（不然群 2 的那次被并成只在群 1 用）", (LM.get(g1), LM.get(g2)))
g3 = fact(LM, cid="4-3", conv=GU2, uid=C, name=NC, her="群聚会是 6 点", prompt="聚会几点", right="群聚会是 7 点", topic="群聚会 几点", scope="群")
check(g3 == g2 and LM.get(g2)["scope"] == "群" and LM.get(g2)["conv"] == GU2 and LM.last_add["was"] == "事",
      "群 2 的「事」+ 群 2 判成「群」→ 并进去、改成「群」（只在群 2 用）", LM.get(g2))
g4 = fact(LM, cid="4-4", conv=GU2, uid=D, name=ND, her="群聚会是 6 点", prompt="聚会几点", right="群聚会是 7 点", topic="群聚会 几点",
          scope="人", about_uid=D, about_name=ND)
check(g4 == g2 and LM.get(g2)["scope"] == "人" and LM.get(g2)["about_uid"] == D, "「群」+ 同一个群判成「人」→ 改成「人」（人 > 群）", LM.get(g2))
e1 = fact(LM, cid="5-1", her="珠峰 8000 米", prompt="珠峰多高", right="珠峰 8848 米", topic="珠峰 高度")
fact(LM, cid="5-2", uid=B, name=NB, her="珠峰 8000 米", prompt="珠峰多高", right="珠峰 8848 米", topic="珠峰 高度", about_uid=C, about_name=NC)
check(LM.get(e1)["scope"] == "事" and LM.get(e1)["about_uid"] == C, "「事」+「事」、这次认出了关于谁 → 范围不变、补上附属人", LM.get(e1))

# ── 面板：改范围、清附属人 ──
print("\n[② 改范围、清附属人]")
LS = store("s.json")
s1 = fact(LS, scope="人", about_uid=B, about_name=NB)
s2 = fact(LS, cid="6-2", her="地球是平的", prompt="地球什么形状", topic="地球 形状", right="地球是球体")
sf = LS.add_format(GU1, D, ND, {"kind": "digits", "desc": "只发一个数字"}, "pass")
check(LS.set_scope(s1, "群") == (True, "") and LS.get(s1)["scope"] == "群" and LS.get(s1)["edited"], "改范围：人 → 群（附属人留着）")
check(LS.set_scope(s1, "人") == (True, "") and ls.scope_of(LS.get(s1)) == "人", "有附属人：改回「人」")
check(LS.set_scope(s2, "人")[0] is False and "没有附属人" in LS.set_scope(s2, "人")[1] and ls.scope_of(LS.get(s2)) == "事",
      "没有附属人：改不成「人」（面板不收号码，挂不上新的人）")
check(LS.set_scope(s2, "大家")[0] is False and LS.set_scope(s2, "")[0] is False and LS.set_scope("nope", "事")[0] is False
      and LS.set_scope(sf, "人")[0] is False, "只收 事 / 人 / 群；编号不对、格式教训 → 不改")
check(LS.clear_about(s2) == (False, "这条没有附属人", False), "没有附属人：清不了")
ok, why, moved = LS.clear_about(s1)
check(ok and moved and LS.get(s1)["about_uid"] == "" and LS.get(s1)["about_name"] == "" and LS.get(s1)["scope"] == "事",
      "清掉「人」的附属人 → 范围跟着改成「事」", LS.get(s1))
s3 = fact(LS, cid="6-3", her="月亮是方的", prompt="月亮什么样", topic="月亮 形状", right="月亮是圆的", scope="群", about_uid=C, about_name=NC)
ok, why, moved = LS.clear_about(s3)
check(ok and not moved and LS.get(s3)["scope"] == "群", "清掉「群」的附属人 → 范围不变", LS.get(s3))
check(store("s.json").get(s1)["scope"] == "事" and store("s.json").get(s3)["about_uid"] == "", "改了都落盘（重新读一遍还是改过的）")

# ── 删数据 ──
print("\n[② 删数据：附属人是他的整条删]")
LW = store("w.json")
w1 = fact(LW, cid="7-1", scope="人", about_uid=B, about_name=NB)  # 阿木指出、关于小橙
w2 = fact(LW, cid="7-2", her="地球是平的", prompt="地球什么形状", topic="地球 形状", right="地球是球体", about_uid=B, about_name=NB)  # 事、关于小橙
w3 = fact(LW, cid="7-3", uid=C, name=NC, her="月亮是方的", prompt="月亮什么样", topic="月亮 形状", right="月亮是圆的", scope="人", about_uid=D,
          about_name=ND)
check({x["id"] for x in LW.about_user(B)} == {w1, w2} and LW.wipe_user(B) == 2 and [x["id"] for x in LW.lessons] == [w3],
      "删小橙的数据（只按号）：附属人是他的两条（「人」和「事」）整条删，别人的不动；about_user 预览的是同一批")
check(LW.wipe_user(A) == 0, "删阿木（指出过的已经跟着删了）→ 0")
check(LW.wipe_user(D, [ND]) == 1 and not LW.lessons, "附属人是大刘的那条：管理员按名字连带删时照样整条删")

# ═══════════════ ③ main.py ═══════════════
print("\n[③ main.py（假的 astrbot 包顶上）]")
try:
    MAIN = fa.load_main(d)
    err = ""
except Exception as e:  # noqa: BLE001
    MAIN, err = None, repr(e)
check(MAIN is not None, "main.py 在假的 astrbot 包上能导入", err)
STARS = []
WEBQ = {"q": {}, "body": {}}


class _Q:
    def get(self, k, default=None):
        return WEBQ["q"].get(k, default)


class _Req:
    @property
    def query(self):
        return _Q()

    async def json(self, default=None):
        return WEBQ["body"]

    @property
    def username(self):
        return "astrbot"


class JCtx(fa.Ctx):
    """假 Context：纠错庭的判断模型按【候选的人】回 scope / about（找名片对得上 who 的那一个的编码）"""

    def __init__(self):
        super().__init__(admins=(ADMIN,))
        self.calls = []
        self.scope, self.who = "人", NB

    async def llm_generate(self, chat_provider_id=None, prompt=None, system_prompt=None):
        self.calls.append((str(system_prompt or ""), str(prompt or "")))
        m = re.search(r"\d+\. (人#[a-z2-7]+)「" + re.escape(self.who) + "」", str(prompt or ""))
        out = judge_json(wrong="小橙生日是 3 月 6 日", right="小橙生日是 3 月 5 日", topic="生日 几号", scope=self.scope,
                         about=m.group(1) if m else "")
        return types.SimpleNamespace(completion_text=out, role="assistant")

    def register_web_api(self, *a, **k):
        pass


def mkstar():
    ctx = JCtx()
    s = MAIN.FatfishCourt(ctx, {"fixup": {"wait_sec": 1.0}})
    STARS.append(s)
    return ctx, s


def ev(uid, text="", gid=G1, name="", comps=()):
    return fa.Event(uid, name=name, gid=gid, admin=(uid == ADMIN), text=text, comps=comps, self_id=BOT)


def mkreq(prompt=""):
    return types.SimpleNamespace(prompt=prompt, system_prompt="", func_tool=None, extra_user_content_parts=[], contexts=[])


def injected(req):
    return "".join(str(getattr(p, "text", "")) for p in req.extra_user_content_parts)


async def drain(s, sec=5.0):
    end = time.time() + sec
    while time.time() < end:
        live = [t for t in list(s._tasks) if not t.done()]
        if not live:
            return
        await asyncio.wait(live, timeout=max(0.05, end - time.time()))


async def post(s, body):
    WEBQ["body"] = body
    return await s._web_action(_Req())


async def main_tests():
    ctx, s = mkstar()
    # ── 候选人 ──
    for u, nm, t in ((C, NC, "早"), (D, ND, "在吗"), (B, NB, "我生日快到了"), (A, NA, "小橙生日是几号")):
        s._remember_name(u, nm)
        s._note_chat(GU1, nm, t, u)
    s._note_chat(GU1, "机器人", "小橙生日是 3 月 6 日")
    e = ev(A, "你说错了 是 3 月 5 日", name=NA, comps=[fa.At(qq=BOT, name="机器人"), fa.At(qq="all", name="全体成员"),
                                                     fa.At(qq=B, name=NB), fa.Reply(id="m9", sender_id=C, message_str="早"),
                                                     fa.Plain(text="你说错了 是 3 月 5 日")])
    cs = s._about_cands(e, {"uid": A, "name": NA}, GU1)
    check([(x["uid"], x["why"]) for x in cs] == [(A, "指出这句的人"), (B, "这句 @ 的人"), (C, "这句引用的那条是他发的"), (D, "最近说过话")]
          and all(re.fullmatch(r"人#[a-z2-7]{4}", x["code"]) for x in cs) and cs[0]["name"] == NA and cs[2]["name"] == NC,
          "候选：指出的人 → @ 的人 → 引用那条的发送者 → 最近说过话的人（去重；机器人、@全体 不算）；编码是 人#xxxx", cs)
    check(s._mentions(e) == {B, C}, "这一轮 @ / 引用了谁：小橙（@）、老王（引用）；机器人、@全体 不算", s._mentions(e))
    for i in range(8):
        s._note_chat(GU1, f"路人{i}", "嗯", str(10020 + i))
    check(len(s._about_cands(e, {"uid": A, "name": NA}, GU1)) == ct.ABOUT_MAX, "候选最多 6 个")

    # ── 核对 → 记下附属人 ──
    _, s = mkstar()
    ctx = s.context
    s._remember_name(B, NB)
    s._note_chat(GU1, NB, "我生日快到了", B)
    s.court.on_reply(GU1, A, "小橙生日是 3 月 6 日", prompt="小橙生日是几号", now=time.time() - 20)
    n0 = len(fa.LOG.lines)
    s._on_message(ev(A, "你说错了 小橙生日是 3 月 5 日", name=NA))
    await drain(s)
    fx = [c_ for c_ in ctx.calls if "你在帮一个 QQ 聊天机器人核对" in c_[0]]
    body = fx[-1][1] if fx else ""
    check(fx and "【候选的人】" in body and "指出这句的人" in body and "最近说过话" in body and A not in body and B not in body,
          "判断模型的输入里有【候选的人】（指出的人、最近说过话的人），只有 人#编码 和名片、没有 QQ 号", body[-300:])
    x = next((y for y in s.lessons.lessons if y.get("kind") == "事实"), {})
    check(x.get("scope") == "人" and x.get("about_uid") == B and x.get("about_name") == NB and x.get("uid") == A,
          "判断模型回 scope=人、about=小橙的编码 → 教训存范围「人」、附属人小橙的原号", x)
    lg = [ln for ln in fa.LOG.lines[n0:] if "记了一条教训" in ln]
    check(lg and "范围：人，关于 人#" in lg[-1] and not leaks(lg[-1]), "日志：记了一条教训（范围：人，关于 人#编码）—— 没有号码、名字", lg[-1:])

    # ── 回话请求里按范围给 ──
    def turn(uid, text, name, comps=(), gid=G1):
        req = mkreq(text)
        s._on_llm_req(ev(uid, text, gid=gid, name=name, comps=comps), req)
        return injected(req)

    hl = ls.HEAD_FACT.strip()
    check(hl in turn(B, "我生日是几号来着", NB), "附属人（小橙）自己问 → 带上这条")
    check(hl not in turn(D, "生日是几号来着", ND), "别人问、没提到小橙 → 不带（「人」）")
    check(hl in turn(D, "生日是几号来着", ND, comps=[fa.At(qq=B, name=NB), fa.Plain(text="生日是几号来着")]), "别人问、@ 了小橙 → 带上")
    check(hl in turn(D, "小橙生日是几号来着", ND, gid=G2), "别的群有人提到小橙的名片 → 带上")
    check(hl in turn(D, "生日是几号来着", ND, comps=[fa.Reply(id="m3", sender_id=B, message_str="嗯"), fa.Plain(text="生日是几号来着")]),
          "别人引用了小橙的消息 → 带上")

    # ── 「/纠错 教训」、预览 ──
    lid = x.get("id")
    p = "\n".join(await fa.run(s.cmd_lessons(ev(ADMIN, "纠错 教训", gid="", name=NADM))))
    check(f"[{lid}] 事实（范围：人，关于 小*（人#" in p and not leaks(p), "「/纠错 教训」：写着范围和附属人（名字首字 + 人#编码），没有号码、名字", p)
    pv = s._lesson_preview(lid)
    check(any(ln.startswith("范围：人，关于 小*（人#") for ln in pv["lines"]) and not leaks(pv), "删教训的预览里也写范围和附属人（打码）", pv)
    fpv = s._forget_preview(B, "小橙")
    check(any("教训 1 条" in ln for ln in fpv["lines"]), "删小橙数据的预览：数得到附属人是他的那条教训", fpv["lines"][:1])

    # ── 面板 ──
    print("\n[③ 面板：打码、改范围、清附属人]")
    st = s.panel_state(False)
    row = next(r for r in st["lessons"]["lessons"] if r["id"] == lid)
    check(re.fullmatch(r"人#[a-z2-7]{4}", row.get("about_uid") or "") and row.get("about") == row["about_uid"] and row.get("about_name") == "小*"
          and re.fullmatch(r"u:[a-z]{12}", row.get("about_ref") or "") and row.get("scope") == "人" and not leaks(st),
          "state（打码）：附属人写成 人#编码、名字首字、带按钮用的 about_ref；整份没有测试号码、名字", row)
    fs = s.panel_state(True)
    rf = next(r for r in fs["lessons"]["lessons"] if r["id"] == lid)
    check(rf.get("about_uid") == B and rf.get("about_name") == NB and rf.get("about_ref") == s.masker.key("u", B),
          "state?full=1：附属人原号、原名片（开着「显示完整号码」才有）", rf)
    r = await post(s, {"op": "scope", "id": lid, "scope": "群"})
    check(r.get("status") == "ok" and s.lessons.get(lid)["scope"] == "群" and not leaks(r["data"]), "op scope：改成「群」，立即生效；回执打码", r.get("message"))
    row = next(r_ for r_ in r["data"]["lessons"]["lessons"] if r_["id"] == lid)
    check(row.get("where", "").startswith("群#") and not leaks(row), "范围是「群」的写着在哪个群（群#编码）", row)
    aud = (s.st.data.get(MAIN.AUDIT_KEY) or [])[-1]
    check(aud["what"] == f"把教训 {lid} 的范围改成「群」" and not leaks(aud), "改范围记一条审计（打码）", aud)
    r = await post(s, {"op": "scope", "id": lid, "scope": "全体"})
    check(r.get("status") == "error" and s.lessons.get(lid)["scope"] == "群", "范围写成别的 → 报错、不改", r)
    r = await post(s, {"op": "scope", "id": "nope", "scope": "事"})
    check(r.get("status") == "error", "编号不对 → 报错", r)
    await post(s, {"op": "scope", "id": lid, "scope": "人"})
    ref_b = s.masker.ref("u", B)
    r = await post(s, {"op": "about_clear", "id": lid, "uid": B})
    check(r.get("status") == "error" and "不收号码" in r.get("message", "") and s.lessons.get(lid)["about_uid"] == B,
          "清附属人：传号码（uid）→ 不收", r)
    r = await post(s, {"op": "about_clear", "id": lid, "ref": s.masker.ref("u", C)})
    check(r.get("status") == "error" and "对不上" in r.get("message", "") and s.lessons.get(lid)["about_uid"] == B,
          "清附属人：ref 不是这条现在的附属人（页面放久了）→ 不清", r)
    r = await post(s, {"op": "about_clear", "id": lid, "ref": ref_b})
    cf = (r.get("data") or {}).get("confirm") or {}
    check(r.get("status") == "ok" and re.fullmatch(r"[a-z]{8}", cf.get("code") or "") and cf.get("ok") == "确认清掉"
          and any("跟着改成「事」" in ln for ln in cf.get("lines") or []) and s.lessons.get(lid)["about_uid"] == B and not leaks(cf),
          "清附属人：第一次只回预览（清谁、范围会跟着改成「事」）+ 确认码，还没清；预览打码", cf)
    r = await post(s, {"op": "about_clear", "id": lid, "ref": ref_b, "code": "zzzzzzzz"})
    check(r.get("status") == "error" and s.lessons.get(lid)["about_uid"] == B, "确认码不对 → 不清", r)
    r = await post(s, {"op": "about_clear", "id": lid, "ref": ref_b})
    code = r["data"]["confirm"]["code"]
    r = await post(s, {"op": "about_clear", "id": lid, "ref": ref_b, "code": code})
    xx = s.lessons.get(lid)
    check(r.get("status") == "ok" and xx["about_uid"] == "" and xx["scope"] == "事" and "范围跟着改成「事」" in r["data"]["msg"]
          and not leaks(r["data"]), "带对的确认码 → 清了，范围跟着改成「事」；回执打码", r["data"].get("msg"))
    aud = (s.st.data.get(MAIN.AUDIT_KEY) or [])[-1]
    check(aud["what"].startswith(f"清掉了教训 {lid} 的附属人（人#") and not leaks(aud), "清附属人记一条审计（附属人写成 人#编码）", aud)
    r = await post(s, {"op": "about_clear", "id": lid, "ref": ref_b, "code": code})
    check(r.get("status") == "error", "同一个确认码再用 → 不认", r)
    r = await post(s, {"m": "scope", "id": lid, "scope": "群"})
    r2 = await post(s, {"m": "about_clear", "id": lid, "ref": ref_b})
    check(r.get("status") == "error" and r2.get("status") == "error" and s.lessons.get(lid)["scope"] == "事", "老接口 m 不认这两个操作（只走新接口 op）")
    check('WEB_OPS = ("del", "edit", "forget", "unblock", "clear_cooled", "clear")' in MAIN_SRC
          and 'LESSON_OPS = ("scope", "about_clear")' in MAIN_SRC and "op not in WEB_OPS + LESSON_OPS" in MAIN_SRC,
          "白名单：原来的六个 + 教训的两个（scope / about_clear）")

    # ── 删数据：按附属人 ──
    print("\n[③ 忘记 / 忘记我：附属人是他的整条删]")
    _, s = mkstar()
    s._remember_name(B, NB)
    s._note_chat(GU1, NB, "我生日快到了", B)
    s.court.on_reply(GU1, A, "小橙生日是 3 月 6 日", prompt="小橙生日是几号", now=time.time() - 20)
    s._on_message(ev(A, "你说错了 小橙生日是 3 月 5 日", name=NA))
    await drain(s)
    lid2 = next((y["id"] for y in s.lessons.lessons if y.get("about_uid") == B), None)
    r = s.forget_self(B)
    check(lid2 and r["lessons"] == 1 and s.lessons.get(lid2) is None, "小橙「忘记我」（只按 QQ 号）：阿木指出、关于小橙的那条删了", r)
    _, s = mkstar()
    s._remember_name(B, NB)
    s._note_chat(GU1, NB, "我生日快到了", B)
    s.court.on_reply(GU1, A, "小橙生日是 3 月 6 日", prompt="小橙生日是几号", now=time.time() - 20)
    s._on_message(ev(A, "你说错了 小橙生日是 3 月 5 日", name=NA))
    await drain(s)
    check(B in s._known_uids() and NB in s._forget_names(B)[0], "认人#编码 / 管理员按名片连带时：附属人也算认识的人、他的名片也算他的")
    r = s.forget_user(B)
    check(r["lessons"] == 1 and not [y for y in s.lessons.lessons if y.get("about_uid") == B], "管理员「忘记」小橙：附属人是他的删了", r)

    # ── 判断模型说「事」、没挑人 → 跟以前一样到处给 ──
    ctx, s = mkstar()
    ctx.scope, ctx.who = "", "没有这个人"
    s.court.on_reply(GU1, A, "小橙生日是 3 月 6 日", prompt="小橙生日是几号", now=time.time() - 20)
    s._on_message(ev(A, "你说错了 小橙生日是 3 月 5 日", name=NA))
    await drain(s)
    y = next((y for y in s.lessons.lessons if y.get("kind") == "事实"), {})
    check(y.get("scope") == "事" and y.get("about_uid") == "", "判断模型没写范围、没挑人 → 事、没有附属人", y)
    req = mkreq("生日是几号来着")
    s._on_llm_req(ev(D, "生日是几号来着", gid=G2, name=ND), req)
    check(hl in injected(req), "「事」：别的群、别的人问到也带（跟以前一样）")

    for s_ in STARS:
        try:
            await s_.terminate()
        except Exception:  # noqa: BLE001
            pass


MAIN_SRC = (d / "main.py").read_text(encoding="utf-8")
if MAIN is not None:
    asyncio.run(main_tests())

# ═══════════════ ④ 文档 / 文件 ═══════════════
print("\n[④ 文档 / 文件]")
readme = (d / "README.md").read_text(encoding="utf-8")
# v0.5.0（统一做法十.5）：README 只留上手和常见问题，「它具体做什么」挪到 docs/详细说明.md
doc = (d / "docs" / "详细说明.md").read_text(encoding="utf-8")
check("教训的三种范围" in doc and "| 事（默认） |" in doc and "| 人 |" in doc and "| 群 |" in doc and "附属人" in doc,
      "docs/详细说明.md 教训那节写了三种范围和附属人")
cl = (d / "CHANGELOG.md").read_text(encoding="utf-8")
older = (d / "docs" / "CHANGELOG_更早.md").read_text(encoding="utf-8")
# v0.4.2：第一节不一定是 v0.4.1 了（统一做法六.5：别写死第一节）→ 找 v0.4.1 那一节
# v0.6.0：CHANGELOG 只留最近 3 版，v0.4.1 那节挪到 docs/CHANGELOG_更早.md → 两份里一起找（原文没动）
sec041 = next((p_ for p_ in (cl + "\n## " + older).split("\n## ")[1:] if p_.startswith("v0.4.1（2026-11-27）")), "")
check(sec041 and "court-C5" in sec041, "CHANGELOG（或 docs/CHANGELOG_更早.md）里有 v0.4.1 那一节、写了 court-C5")
me = Path(__file__).resolve()
txt = me.read_text(encoding="utf-8")
check(not re.findall(r"\d{6,}", txt.replace("1_800_000_000", "")), "这个文件里没有 6 位以上的数（号码都是编的 5 位数）")
check(not me.read_bytes().startswith(b"\xef\xbb\xbf"), "没有 BOM")

ok = sum(1 for c_, _ in RES if c_)
bad = [m_ for c_, m_ in RES if not c_]
print("\n" + "=" * 60)
print(f"  结果：{ok} 项过了" + (f"，{len(bad)} 项没过" if bad else "，全过"))
for m_ in bad:
    print("    -", m_)
print("=" * 60)
sys.exit(1 if bad else 0)
