#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v0.6.0「每天上限填 -1 = 不限」的单测（不用装 AstrBot、不连外网，几秒钟）：
python tests/test_unlimited.py [插件目录 默认上一层]
测：① 配置范围 / 面板范围：六项每天上限的下限是 -1（court_daily、delete_daily、judge_hourly_per_user 这些保护性的上限照旧 0）
   ② main.py 的换算：六项填 -1 → `_spend_limits()` / `_left()` / `_cards()` / `spend_page()` / 花费页是 None（不是 0）
      `_spend_line()` 写「（不限）」；填 0 还是「不调」；填 -5 夹成 -1
   ③ 真的不拦：六项各填 -1 → take 1000 次都给票；不限时熔断、同一个人每小时的上限照旧管
   ④ 指令回复：试审 / 试判不限时不写「用完了」「还能 0 次」「不够就不开始」；0 的时候照旧拦
   ⑤ 面板 set_conf：改成 -1 存得进去、回显「不限」；改成 -5 夹成 -1
   ⑥ 体检 facts：limit 是 None（JSON 里 null），`/法庭 体检` 不报「用完」/「每天最多 0 次」
号码都是编的 5 位数，名字都是编的（阿木、管理员甲）。"""

import asyncio
import importlib.machinery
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
from core import block_judge as bj  # noqa: E402
from core import checkup as cu  # noqa: E402
from core import spend as sp  # noqa: E402

RES = []


def check(c, m, why=""):
    RES.append((bool(c), m))
    print(("  [过]   " if c else "  [没过] ") + m + ("" if c or not why else f"\n           {str(why)[:700]}"))


A, B, ADMIN, BOT = "10001", "10002", "10009", "20000"
NA, NB, NADM = "阿木", "小橙子", "管理员甲"
G1 = "75011"
GU1 = f"aiocqhttp:GroupMessage:{G1}"
DAY = 86400

# ═══════════════ 假的 astrbot.api.web（面板 set_conf 走它）═══════════════
WEBQ = {"q": {}, "body": {}, "user": "astrbot"}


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
        return WEBQ["user"]


web = types.ModuleType("astrbot.api.web")
web.request = _Req()
web.__spec__ = importlib.machinery.ModuleSpec("astrbot.api.web", None)
sys.modules["astrbot.api.web"] = web

try:
    MAIN = fa.load_main(d)
    err = ""
except Exception as e:  # noqa: BLE001
    MAIN, err = None, repr(e)
check(MAIN is not None, "main.py 在假的 astrbot 包上能导入", err)
TMP = Path(tempfile.mkdtemp(prefix="court_unl_"))
DATA = [TMP / "a"]
if MAIN is not None:
    MAIN.StarTools = types.SimpleNamespace(get_data_dir=lambda name: DATA[0] / name)


class SaveConf(dict):
    """假的 AstrBotConfig：save_config 记次数"""

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.saves = 0

    def save_config(self, replace_config=None):
        self.saves += 1


class Prov:
    def __init__(self, pid):
        self.provider_config = {"id": pid, "modalities": ["text", "tool_use"], "model": pid + "-m"}
        self._id = pid

    def meta(self):
        return types.SimpleNamespace(id=self._id)

    def get_model(self):
        return self._id + "-m"


class JCtx(fa.Ctx):
    """假 Context：两个模型（set_conf 校验、体检拿模型）+ 假模型调用（法官 / 核对 / 重写都走 llm_generate）"""

    def __init__(self, admins=(ADMIN,)):
        super().__init__(admins=admins)
        self.provs = {"便宜模型": Prov("便宜模型"), "假法官": Prov("假法官")}
        self.calls, self.mode = [], ""

    def get_all_providers(self):
        return list(self.provs.values())

    def get_provider_by_id(self, pid):
        return self.provs.get(pid)

    def get_using_provider(self, umo=None):
        return self.provs["便宜模型"]

    async def get_using_provider_async(self, umo=None):
        return self.provs["便宜模型"]

    async def llm_generate(self, chat_provider_id=None, prompt=None, system_prompt=None):
        self.calls.append((chat_provider_id, str(system_prompt or ""), str(prompt or "")))
        if self.mode == "boom":
            raise RuntimeError("调不通")
        sysp, text = str(system_prompt or ""), str(prompt or "")
        stage = "再审" if "（再审）" in sysp else ("二审" if "（二审）" in sysp else "一审")
        bad = [int(x) for x in re.findall(r"\[#(\d+)\][^\n]*BAD", text)]
        nm = (re.search(r"【他】名片：(\S+)", text) or [None, "他"])[1]
        heavy = {"一审": "冷却", "再审": "删除", "二审": "删除"}[stage]
        light = {"一审": "放过", "再审": "不动", "二审": "保留"}[stage]
        v = {"verdict": heavy, "cites": bad, "kind": "辱骂找茬", "reason": f"{nm}一直冲机器人骂人"} if bad else {
            "verdict": light, "cites": [], "kind": "无", "reason": "斗嘴"}
        return types.SimpleNamespace(completion_text=json.dumps(v, ensure_ascii=False))


STARS = []


def mkstar(conf=None, sub="a", ctx=None):
    DATA[0] = TMP / sub
    s = MAIN.FatfishCourt(ctx or JCtx(), conf if conf is not None else SaveConf())
    STARS.append(s)
    return s


def ev(uid, text="", gid="", name="", admin=None):
    return fa.Event(uid, name=name, gid=gid, admin=(uid == ADMIN) if admin is None else admin, text=text, self_id=BOT)


def plain(outs):
    return [str(x) for x in outs]


async def post(s, body):
    WEBQ["body"] = body
    return await s.web_action()


async def drain(s, sec=8.0):
    """等后台任务（试审 / 试判）跑完"""
    end = time.time() + sec
    while time.time() < end:
        live = [t for t in list(s._tasks) if not t.done()]
        if not live:
            return True
        await asyncio.wait(live, timeout=max(0.05, end - time.time()))
    return False


def admin_dm(ctx, n0=0):
    """管理员私聊收到的（试审 / 试判跑完发回来的那句）"""
    return [t for sess, t in ctx.sent[n0:] if sess.endswith(f":FriendMessage:{ADMIN}")]


def seed(st, ml, uid=A, name=NA):
    """他 2 句冲机器人说的（1 句带 BAD）：试审有卷宗可看"""
    now = time.time()
    for i, t in enumerate(["你好呀", "又骂 BAD"]):
        ml.note(uid, name, GU1, t, bj.TAG_OWN, mid=f"{uid[-2:]}o{i}", now=now - 120 + i * 60)


# 六项每天上限：配置键 → 账本用途（fixup.web_daily_max 不在 _spend_limits 里，单独算）
SIX = (
    ("fixup.judge_daily_max", "fixup", "judge_daily_max", MAIN.USE_CHECK if MAIN else "核对", 9999),
    ("fixup.rewrite_daily_max", "fixup", "rewrite_daily_max", MAIN.USE_REWRITE if MAIN else "重写", 9999),
    ("fixup.web_daily_max", "fixup", "web_daily_max", MAIN.USE_WEB if MAIN else "上网查", 9999),
    ("block.judge_daily_max", "block", "judge_daily_max", MAIN.USE_JUDGE if MAIN else "法官", 9999),
    ("block.selftest_daily", "block", "selftest_daily", MAIN.USE_TRY if MAIN else "试判", 9999),
    ("block.dryrun_daily", "block", "dryrun_daily", MAIN.USE_DRY if MAIN else "试审", 999),
)


def lim_of(s, key):
    """配置里的这一项（照 main.py 的换算）→ 每天上限（None = 不限，0 = 不调）"""
    if key == "fixup.web_daily_max":
        return s._cap_num(s._c("web_daily_max", 30))
    if key == "fixup.judge_daily_max":
        return s._spend_limits()[MAIN.USE_CHECK]
    use = next(u for k, _, _, u, _ in SIX if k == key)
    return s._spend_limits()[use]


def conf_for(key, v):
    grp = key.split(".", 1)[0]
    return SaveConf({grp: {key.split(".", 1)[1]: v}, "block": {"judge_provider_id": "假法官"}})


def main_cfg_test():
    print("\n[① 配置范围 / 面板范围：六项下限 -1，保护性的上限照旧]")
    for key, grp, kk, _, hi in SIX:
        check(MAIN.CLAMP[grp][kk] == (-1, hi), f"{key} 的安全范围是 -1～{hi}（-1 = 不限）", MAIN.CLAMP[grp].get(kk))
    check(all(MAIN.CONF_PANEL[key]["min"] == -1 and MAIN.CONF_PANEL[key]["max"] == hi for key, _, _, _, hi in SIX),
          "面板「快捷设置」的范围也是 -1～N（跟 CLAMP 同一份）")
    check(MAIN.CONF_PANEL["block.judge_daily_max"]["min"] == -1 and MAIN.CONF_PANEL["block.dryrun_daily"]["min"] == -1,
          "面板输入框的下限是 -1：设置页填得进「-1 = 不限」")
    check(MAIN.CLAMP["block"]["court_daily"] == (0, 9999) and MAIN.CLAMP["block"]["delete_daily"] == (0, 999)
          and MAIN.CLAMP["fixup"]["judge_hourly_per_user"] == (0, 999),
          "不在范围里的（每天开庭 / 每天删除 / 同一个人每小时）照旧 0～N：0 就是 0", (
              MAIN.CLAMP["block"]["court_daily"], MAIN.CLAMP["block"]["delete_daily"],
              MAIN.CLAMP["fixup"]["judge_hourly_per_user"]))


def main_calc_test():
    print("\n[② 换算：六项填 -1 → None（不是 0）；0 还是 0；-5 夹成 -1]")
    s = mkstar(SaveConf({
        "block": {"judge_provider_id": "假法官", "judge_daily_max": -1, "selftest_daily": -1, "dryrun_daily": -1},
        "fixup": {"judge_provider_id": "便宜模型", "judge_daily_max": -1, "rewrite_daily_max": -1, "web_daily_max": -1},
    }))
    lim = s._spend_limits()
    check(all(lim[u] is None for u in (MAIN.USE_CHECK, MAIN.USE_REWRITE, MAIN.USE_JUDGE, MAIN.USE_TRY, MAIN.USE_DRY)),
          "五个用途的上限都是 None（不限），不是 0", lim)
    check(s._cap_num(s._c("web_daily_max", 30)) is None and s._web_snapshot()["limit"] is None, "上网查的上限也是 None")
    check(s._left(MAIN.USE_DRY) == (None, None) and s._left(MAIN.USE_TRY) == (None, None),
          "试审 / 试判「还剩几次」是不限 → (None, None)，不算成 0 次")
    cards = s._cards()
    check(cards["llm"]["limit"] is None and cards["screened"]["limit"] is None,
          "面板「今天」的卡片：llm.limit / screened.limit 是 None（core/panel_data.kpi 按不限画）", cards["llm"])
    page = s.spend_page()
    check(page["brief"]["cap"] is None, "花费页 brief.cap 是 None（有一个开着的用途不限 → 合计写「不限」）", page["brief"])
    snap = s.spend_snapshot()
    check(snap["uses"] and all(x["limit"] is None for x in snap["uses"]),
          "花费页每个用途的 limit 都是 None", [x["limit"] for x in snap["uses"]])
    f = s._ck_spend({"block": True, "court": True, "fixup": True, "fixup_dup": False, "court_enable": True,
                     "check": True, "verify": True, "rewrite": True, "web_check": True})
    check(all(x["limit"] is None for x in f["uses"]), "体检 facts 里每个用途的 limit 都是 None", [x["limit"] for x in f["uses"]])
    jk = s._ck_judges()
    check("cap" not in jk["fixup"] and "chat_cap" not in jk["fixup"],
          "核对填 -1 不算「还是默认的 200」→ 体检不会写「按 50 / 200 次算」，更不写「按 -1 次算」", jk["fixup"])

    # 0 还是 0（不调）、-5 夹成 -1
    s0 = mkstar(SaveConf({"block": {"judge_daily_max": 0, "selftest_daily": 0, "dryrun_daily": 0}}), sub="b")
    check(s0._spend_limits()[MAIN.USE_JUDGE] == 0 and s0._left(MAIN.USE_DRY) == (0, 0), "填 0：还是 0（不调），不折成不限")
    tk, why, _ = s0.spend.take(MAIN.USE_JUDGE, daily_max=0)
    check(tk is None and "每天最多 0 次" in why, "0 → take 直接回「每天最多 0 次：不调」", why)
    s5 = mkstar(SaveConf({"block": {"judge_daily_max": -5, "dryrun_daily": -5}}), sub="c")
    check(s5._bf("judge_daily_max", 60) == -1 and s5._bf("dryrun_daily", 10) == -1
          and s5._spend_limits()[MAIN.USE_JUDGE] is None and s5._left(MAIN.USE_DRY) == (None, None),
          "-5 夹到下限 -1，再换算成不限（不会把 -5 当次数算）", (s5._bf("judge_daily_max", 60), s5._bf("dryrun_daily", 10)))
    cl = {x["key"]: x for x in s5.cfg_clamped()}
    check(cl.get("block.judge_daily_max", {}).get("used") == -1 and cl.get("block.dryrun_daily", {}).get("used") == -1,
          "体检的「填了不能原样用」也按夹完的 -1 报", cl.get("block.judge_daily_max"))
    # 不在范围里的照旧夹成 0（0 就是 0，不是不限）
    sc = mkstar(SaveConf({"block": {"court_daily": -1, "delete_daily": -5}}), sub="d")
    check(sc._bf("court_daily", 10) == 0 and sc._cards()["cases"]["limit"] == 0
          and sc._cards()["deletes"]["limit"] == 0 and sc._cards()["llm"]["limit"] >= 0,
          "每天开庭 / 每天删除填 -1：照旧夹成 0（不在「-1 = 不限」的范围里）",
          (sc._bf("court_daily", 10), sc._cards()["cases"], sc._cards()["deletes"]))


def main_take_test():
    print("\n[③ take：六项 -1 都不拦（1000 次都给票）；不限时熔断 / 每小时照旧]")
    s = mkstar(SaveConf({
        "block": {"judge_provider_id": "假法官", "judge_daily_max": -1, "selftest_daily": -1, "dryrun_daily": -1},
        "fixup": {"judge_provider_id": "便宜模型", "judge_daily_max": -1, "rewrite_daily_max": -1, "web_daily_max": -1},
    }), sub="t")
    for key, _, _, use, _ in SIX:
        v = lim_of(s, key)
        n = 0
        for _ in range(1000):
            tk, why, say = s.spend.take(use, daily_max=v)
            n += 1 if tk is not None else 0
        check(v is None and n == 1000, f"{key} = -1 → 调 1000 次都给票（不拦）", (key, v, n))
    tk, why, _ = s.spend.take(MAIN.USE_JUDGE, daily_max=-1)
    check(tk is not None, "直接把 -1 交给 take 也认（负数 = 不限）", why)

    # 同一个人每小时的上限照旧（不限每天次数，不等于没刹车）
    sh = mkstar(SaveConf({"fixup": {"judge_provider_id": "便宜模型", "judge_daily_max": -1, "judge_hourly_per_user": 2}}), sub="h")
    tks = [sh._check_take(A) for _ in range(3)]
    check(all(t[0] is not None for t in tks[:2]) and tks[2][0] is None and "一小时" in tks[2][1],
          "每天不限，但同一个人每小时最多 2 次照旧管（第 3 次不核对）", tks[2][1])
    for t in tks[:2]:
        sh.spend.cancel(t[0])

    # 连着失败 5 次照样熔断 10 分钟
    sb = mkstar(SaveConf({"fixup": {"judge_provider_id": "便宜模型", "judge_daily_max": -1}}), sub="brk")
    for _ in range(sp.FAIL_MAX):
        tk, _ = sb._check_take(B)
        sb.spend.fail(tk, why="调不通")
    tk, why = sb._check_take(B)
    check(tk is None and "先停到" in why and "连着失败" in why,
          "不限每天次数，连着失败 5 次照样熔断（先停一会儿）", why)

    # 花费那一行写「（不限）」
    for u in (MAIN.USE_CHECK, MAIN.USE_REWRITE, MAIN.USE_JUDGE):
        tk, _, _ = s.spend.take(u, daily_max=None)
        s.spend.ok(tk, model="m", usage=sp.NO_TOKENS)
    line = s._spend_line((MAIN.USE_CHECK, MAIN.USE_REWRITE, MAIN.USE_JUDGE))
    check(line.count("（不限）") == 3 and "上限 0" not in line and "-1" not in line,
          "指令回复 / 状态里的花费那一行：三项都写「（不限）」，不写「上限 0 / 上限 -1」", line)


async def main_cmd_test():
    print("\n[④ /法庭 试审、/法庭 试判：不限时不写「用完了 / 还能 0 次 / 不够就不开始」；0 照旧拦]")
    s = mkstar(SaveConf({"block": {"judge_provider_id": "假法官", "dryrun_daily": -1, "selftest_daily": -1}}), sub="u", ctx=JCtx())
    ctx = s.context
    seed(s.store, s.msglog)
    intro = plain(await fa.run(s.court_dryrun(ev(ADMIN, f"法庭 试审 {A}"), A)))
    it = intro[0] if intro else ""
    check("不限次数" in it and "用完了" not in it and "还剩 0 次" not in it,
          "不带「确认」的说明：写「不限次数」，不写「今天还剩 0 次」", it)
    n_sent = len(ctx.sent)
    out = plain(await fa.run(s.court_dryrun(ev(ADMIN, f"法庭 试审 {A} 确认"), A)))
    await drain(s)
    dm = admin_dm(ctx, n_sent)
    rt = dm[-1] if dm else ""
    check(rt and "不限次数" in rt and "用完了" not in rt and "还能 0 次" not in rt,
          "试审跑完那一句：写「不限次数」，不写「用完了」", rt or out)
    check(any("当法庭" in c[1] for c in ctx.calls), "试审真的调了法官（不限 = 不拦）", len(ctx.calls))

    n0 = len(ctx.calls)
    d0 = plain(await fa.run(s.court_tryjudge(ev(ADMIN, "法庭 试判"))))
    t0 = d0[0] if d0 else ""
    check("试判不限次数" in t0 and "不够就不开始" not in t0 and "还能调" not in t0,
          "试判不带「确认」的说明：写「试判不限次数」，不写「不够就不开始」", t0)
    ack = plain(await fa.run(s.court_tryjudge(ev(ADMIN, "法庭 试判 确认"))))
    await drain(s, 30)
    jcalls = [c for c in ctx.calls[n0:] if "当法庭" in c[1]]
    check(ack and ack[0].startswith("开始试判：19 个情景") and len(jcalls) == 19,
          "试判真的跑了 19 个情景（不限 = 不拦）", (ack, len(jcalls)))

    # 0 照旧拦
    s0 = mkstar(SaveConf({"block": {"judge_provider_id": "假法官", "dryrun_daily": 0, "selftest_daily": 0}}), sub="z", ctx=JCtx())
    ctx0 = s0.context
    seed(s0.store, s0.msglog)
    out0 = plain(await fa.run(s0.court_dryrun(ev(ADMIN, f"法庭 试审 {B} 确认"), B)))
    check(out0 and "用完了" in out0[0] and not ctx0.calls, "试审 0 → 还是「用完了」、不调法官", out0)
    d0 = plain(await fa.run(s0.court_tryjudge(ev(ADMIN, "法庭 试判 确认"))))
    check(d0 and "不开始" in d0[0] and not ctx0.calls, "试判 0 → 还是「不开始」、不调法官", d0)


async def main_panel_test():
    print("\n[⑤ 面板 set_conf：改成 -1 存得进去、回显「不限」；-5 夹成 -1]")
    conf = SaveConf({"block": {"judge_daily_max": 60, "judge_provider_id": "假法官"}})
    s = mkstar(conf, sub="p")
    out = await post(s, {"op": "set_conf", "key": "block.judge_daily_max", "value": -1})
    dd = out.get("data") or {}
    row = next((x for x in dd.get("conf_panel") or [] if x["key"] == "block.judge_daily_max"), {})
    check(out.get("status") == "ok" and conf["block"]["judge_daily_max"] == -1 and "→ 不限" in dd.get("msg", "")
          and row.get("value") == -1 and row.get("text") == "不限" and s._spend_limits()[MAIN.USE_JUDGE] is None,
          "改成 -1：配置里是 -1、回执写「→ 不限」、设置页回显「不限」、马上不限", (conf["block"].get("judge_daily_max"), dd.get("msg"), row))
    out = await post(s, {"op": "set_conf", "key": "block.judge_daily_max", "value": -5})
    dd = out.get("data") or {}
    check(out.get("status") == "ok" and conf["block"]["judge_daily_max"] == -1,
          "-5 夹成 -1（不当成填错、也不真的存 -5）", (out.get("status"), conf["block"].get("judge_daily_max"), dd.get("msg")))
    out = await post(s, {"op": "set_conf", "key": "block.dryrun_daily", "value": -3})
    check(out.get("status") == "ok" and conf["block"]["dryrun_daily"] == -1 and s._left(MAIN.USE_DRY) == (None, None),
          "试审每天上限填 -3 → 夹成 -1（不限）", conf["block"].get("dryrun_daily"))
    out = await post(s, {"op": "set_conf", "key": "block.dryrun_daily", "value": 10 ** 6})
    check(out.get("status") == "error" and "要在 -1～999 之间" in (out.get("message") or "")
          and conf["block"]["dryrun_daily"] == -1,
          "超上限照旧报错（只夹下限，不乱改上限）", out.get("message"))


async def main_checkup_test():
    print("\n[⑥ 体检：limit 是 None（JSON 里 null）、/法庭 体检 不报「用完 / 每天最多 0 次」]")
    s = mkstar(SaveConf({"block": {"judge_provider_id": "假法官", "judge_daily_max": -1}}), sub="ck")
    tk, _, _ = s.spend.take(MAIN.USE_JUDGE, daily_max=None)
    s.spend.ok(tk, model="假法官", usage=sp.NO_TOKENS)
    facts = {"now": time.time(),
             "spend": {"uses": [{"use": MAIN.USE_JUDGE, "calls": 300, "fail": 0, "limit": None, "brk": 0,
                                 "on": True, "need": True, "after": "开庭按没判成"}],
                       "line": "花费（今天，只算法庭自己调的模型）：法官 300 次（不限）"}}
    it = cu.r_cost(facts)
    check(it and it.get("id") == "cost.today" and it.get("status") == "ok" and "用完" not in str(it),
          "体检的花费项：limit = None（不限）→ 调了 300 次也报 ok，不报「用完」", it)
    it0 = cu.r_cost({"now": time.time(),
                     "spend": {"uses": [{"use": MAIN.USE_JUDGE, "calls": 1, "fail": 0, "limit": 0, "brk": 0,
                                         "on": True, "need": True, "after": "开庭按没判成"}], "line": ""}})
    it0 = it0[0] if isinstance(it0, list) and it0 else it0
    check(it0 and it0.get("status") == "warn" and "每天最多 0 次" in str(it0),
          "对照组：limit = 0（不调）照旧报「每天最多 0 次」", it0)
    rep = await s.checkup_report(max_age=0)
    cost = next((x for x in rep.get("items") or [] if x.get("id") == "cost.today"), {})
    check(cost and cost.get("status") == "ok" and "（不限）" in str(cost.get("now") or ""),
          "体检的花费项：报告里是 ok、那一行写「（不限）」", cost)
    text = "\n".join(plain(await fa.run(s.court_checkup(ev(ADMIN, "法庭 体检")))))
    check(text and "用完" not in text and "每天最多 0 次" not in text,
          "/法庭 体检 的文字：不写「用完」「每天最多 0 次」", text[:400])
    check("None" not in text and "null" not in text and "-1" not in text, "体检文字里不出现 None / null / -1", text[:400])


async def main_tests():
    main_cfg_test()
    main_calc_test()
    main_take_test()
    for fn in (main_cmd_test, main_panel_test, main_checkup_test):
        try:
            await fn()
        except Exception as e:  # noqa: BLE001
            import traceback

            check(False, f"{fn.__name__} 跑到一半抛了异常", traceback.format_exc()[-1500:])
    for s_ in STARS:
        try:
            await s_.terminate()
        except Exception:  # noqa: BLE001
            pass


if MAIN is not None:
    asyncio.run(main_tests())

me = Path(__file__).resolve()
check(not re.findall(r"\d{6,}", me.read_text(encoding="utf-8")), "这个测试文件里没有 6 位以上的数（号码都是编的 5 位数）")

ok = sum(1 for c_, _ in RES if c_)
bad = [m_ for c_, m_ in RES if not c_]
print("\n" + "=" * 60)
print(f"  结果：{ok} 项过了" + (f"，{len(bad)} 项没过" if bad else "，全过"))
sys.exit(0 if not bad else 1)