#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v0.5.0 第二阶段（统一做法十一：面板操控、去改、去哪改）的单测（不用装 AstrBot、不连外网，几秒钟）：
python tests/test_ctl_050.py [插件目录 默认上一层]
测：① 「这一阵」（op hold / unhold，fishkit Holds）：
      先不立案（nofile）：所有群 / 私聊 / 单个群（只认见过的群的 ref）—— 设了回话请求里真的不给立案工具、模型调了也不立；
        别的群 / 私聊不受影响；已经在名单上的人照旧挡；管理员「/法庭 立案」照常；撤销以后恢复
      先别核对（nocheck）：照样立案，不占核对的名额（日志写「面板设了…：只记不核对」）；撤销以后照常核对
      回执带撤销（undo）；记一条打码的审计（日志 + 面板操作记录；没有原号）；拉黑庭关着 / 认不出的 kind、时长、群、id → error、一句人话
      新建一个插件实例读同一个数据目录：没到点的还在、到点的没了（懒失效，记一笔「到点了」）；/法庭、/纠错 第一行下面写着临时设置；
      体检多一条提示（有才写）
   ② 面板改配置（op set_conf / conf_ack，fishkit ConfEdit）：白名单里的（法官 / 核对模型、总开关、拉黑庭、模型立案、群聊立案、每天上限）
      改的是插件手上那同一个配置对象、save_config 一次（不重载插件）、马上生效（_refresh_cfg 现读）、回执带撤销、记审计；
      白名单外的（号码名单、默认关的花钱开关、删好友 / 清数据）、越界的、找不到的模型、类型不对的 → error、不写盘；
      配置弹窗先开着、后保存把面板改的盖回去 → state.conf_overridden 列出来，「知道了」以后不再提示
   ③ 体检的「去改」（fk.check_attach）：每一条有 ref 的都带 go（白名单里的 kind=conf 就地画控件，选模型的带 models；别的 kind=link 带直达地址）；
      全新安装：提示里有两条「新手先做」（first），群里的「/法庭 体检」照样列出来，最后一行写面板在哪
   ④ state 多带的：holds、seen（见过的群：只有 ref 和打码的编号）、conf_overridden、changed（跟默认不一样的设置）、wheres、at
号码都是编的 5 位数，名字都是编的（阿木、小橙子、管理员甲）。"""

import asyncio
import importlib.machinery
import json
import re
import shutil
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
from core import checkup as cu  # noqa: E402

RES = []


def check(c, m, why=""):
    RES.append((bool(c), m))
    print(("  [过]   " if c else "  [没过] ") + m + ("" if c or not why else f"\n           {str(why)[:700]}"))


A, B, ADMIN, BOT = "10001", "10002", "10009", "20000"
NA, NB = "阿木", "小橙子"
G1, G2 = "75011", "75022"
GU1, GU2 = f"aiocqhttp:GroupMessage:{G1}", f"aiocqhttp:GroupMessage:{G2}"
PU_A = f"aiocqhttp:FriendMessage:{A}"
NUMS = (A, B, ADMIN, G1, G2)
NAMES = (NA, NB)
# 「这一阵」到几点跟真钟走（fishkit.until_text）：同一天「21:00」、过了午夜「明天 00:10」、再往后「12-22 08:00」。
# 晚上跑、2 ～ 3 小时的临时设置会跨天 —— 断言不能写死「到 21:00」这一种写法（以前一过晚上 9 点这个文件就有几项不过）。
# 面板 / 工具回话里是 fishkit._to：「到 21:00」「到明天 00:10」（后面这种「到」后面不留空格）；日志那行是 main._hold_log：「到 明天 00:10」
TILL = r"(?:明天 \d\d:\d\d| (?:\d\d-\d\d )?\d\d:\d\d)"
TILL_LOG = r"(?:明天 |\d\d-\d\d )?\d\d:\d\d"


def leaks(obj):
    s = obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False)
    return [n for n in NUMS if re.search(r"(?<![\d.])" + n + r"(?!\d)", s)] + [n for n in NAMES if n in s]


# ═══════════════ 假的 astrbot.api.web ═══════════════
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
TMP = Path(tempfile.mkdtemp(prefix="court_ctl_"))
DATA = [TMP / "a"]
if MAIN is not None:
    MAIN.StarTools = types.SimpleNamespace(get_data_dir=lambda name: DATA[0] / name)


class SaveConf(dict):
    """假的 AstrBotConfig：save_config 记次数（面板改配置走它；两版都不重载插件）"""

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.saves = 0

    def save_config(self, replace_config=None):
        self.saves += 1


class Prov:
    def __init__(self, pid, mods=("text", "tool_use")):
        self.provider_config = {"id": pid, "modalities": list(mods), "model": pid + "-m"}
        self._id = pid

    def meta(self):
        return types.SimpleNamespace(id=self._id)

    def get_model(self):
        return self._id + "-m"

    async def text_chat(self, *a, **k):
        raise AssertionError("不该调模型")


class CCtx(fa.Ctx):
    """假 Context：几个模型（选模型的下拉、set_conf 校验模型在不在）"""

    def __init__(self, admins=(ADMIN,)):
        super().__init__(admins=admins)
        self.provs = {"便宜模型": Prov("便宜模型"), "法官模型": Prov("法官模型")}

    def get_all_providers(self):
        return list(self.provs.values())

    def get_provider_by_id(self, pid):
        return self.provs.get(pid)

    def get_using_provider(self, umo=None):
        return self.provs["便宜模型"]

    async def get_using_provider_async(self, umo=None):
        return self.provs["便宜模型"]


class FT:
    def __init__(self, names):
        self.names = list(names)

    def get_tool(self, n):
        return n if n in self.names else None

    def remove_tool(self, n):
        self.names.remove(n)


def mkreq():
    return types.SimpleNamespace(prompt="你好", system_prompt="", func_tool=FT([MAIN.TOOL_NAME]), extra_user_content_parts=[], contexts=[])


def ev(uid, text="", gid=G1, name="", admin=False):
    return fa.Event(uid, name=name, gid=gid, admin=admin, text=text, self_id=BOT)


STARS = []


def mkstar(conf=None, sub="a", admins=(ADMIN,)):
    DATA[0] = TMP / sub
    s = MAIN.FatfishCourt(CCtx(admins=admins), conf if conf is not None else SaveConf())
    STARS.append(s)
    return s


async def get(fn, **q):
    WEBQ["q"] = {k: str(v) for k, v in q.items()}
    try:
        return await fn()
    finally:
        WEBQ["q"] = {}


async def post(s, body):
    WEBQ["body"] = body
    return await s.web_action()


def tool_given(s, e):
    req = mkreq()
    s._court_req(e, req)
    return MAIN.TOOL_NAME in req.func_tool.names


async def main_tests():
    # ═══════════════ ① 「这一阵」 ═══════════════
    print("\n[① 「这一阵」：先不立案 / 先别核对（到点自己恢复、带撤销、重启还在、只认 ref、日志打码）]")
    s = mkstar(SaveConf({"block": {"admin_file": True}}))
    eg1, eg2, ep = ev(A, "你好", G1, NA), ev(B, "你好", G2, NB), ev(A, "你好", "", NA)
    s._on_record(eg1)
    s._on_record(eg2)
    st = (await get(s.web_state))["data"]
    seen = st.get("seen") or []
    r1 = next((g for g in seen if g["show"] == s.masker.gid(G1, remember=False)), None)
    check(len(seen) == 2 and r1 and all(re.fullmatch(r"g:[a-z]{12}", g["ref"]) for g in seen) and not leaks(seen),
          "见过的群（选群下拉）：群里来过消息的两个群，只有 ref（g:…）和打码的编号，没有原号", seen)
    check(st.get("holds") == {"rows": [], "n": 0} and st.get("conf_overridden") == [] and isinstance(st.get("at"), int)
          and set(st.get("wheres") or {}) == {"court", "block", "fixup", "reload"} and isinstance(st.get("changed"), list),
          "state 多带：holds（现在没有临时设置）、conf_overridden、changed、wheres（X 关着时去哪打开、重载在哪）、at（服务器的钟）",
          {k: st.get(k) for k in ("holds", "conf_overridden", "wheres", "at")})
    check(tool_given(s, eg1) and tool_given(s, eg2) and tool_given(s, ep), "没设的时候：群里、私聊都给模型立案工具")

    n0 = len(fa.LOG.lines)
    out = await post(s, {"op": "hold", "kind": "nofile", "scope": "*", "hours": 2})
    dd = out.get("data") or {}
    rows = (dd.get("holds") or {}).get("rows") or []
    check(out.get("status") == "ok" and re.match("好了：所有群先不立案，到" + TILL + "（2 小时）自己恢复", str(dd.get("msg") or ""))
          and "管理员「/法庭 立案」照常" in dd["msg"] and dd.get("undo") == {"op": "unhold", "id": "nofile|*"}
          and len(rows) == 1 and rows[0]["where"] == "所有群" and rows[0]["what"] == "先不立案" and 7100 < rows[0]["left"] <= 7200,
          "所有群先不立案 2 小时：回执写到几点、带撤销；「现在临时生效的」列出来", dd.get("msg"))
    lines = fa.LOG.lines[n0:]
    aud = (dd.get("audit") or [{}])[0]
    check(any(re.search("「这一阵」：所有群先不立案，到 " + TILL_LOG, x) for x in lines) and "「这一阵」：所有群先不立案" in aud.get("what", "")
          and not leaks(lines) and not leaks(aud), "设：日志一行 + 面板操作记录一条（打码，只有「所有群」）", (lines[-2:], aud))
    check(not tool_given(s, eg1) and not tool_given(s, eg2) and tool_given(s, ep),
          "先不立案（所有群）真的生效：两个群的回话请求里都不给立案工具；私聊不算群（私聊另有「私聊」那一档）")
    tr = await s._tool_file(eg1, "", "他骂人")
    check(re.match("这个场合先不立案（面板设了所有群先不立案（到" + TILL + "）", tr) and A not in (s.store.view().get("cooling") or {}),
          "模型就算调了立案工具也不立（工具回一句为什么）", tr)
    pa = fa.Event(ADMIN, name="管理员甲", gid=G1, admin=True, text=f"法庭 立案 {B} 测试", self_id=BOT)
    outs = [x async for x in s.court_file(pa)]
    check(outs and "已立案" in outs[-1], "管理员「/法庭 立案」照常（这一阵只管模型立案）", outs)
    s.flow.unblock(B, "测试")
    head = await s._ck_head(pa)
    txt = s.court_status_text(None, head=head)
    check(re.match("临时 1 条：所有群先不立案（到" + TILL + "）", txt.splitlines()[1]) and "临时 1 条：所有群先不立案" in s.status_text()
          and s._tool_ok(eg1) is False,
          "/法庭、/纠错：第一行下面写着现在的临时设置（十一.6）", txt.splitlines()[:3])
    rep = await s.checkup_report(force=True)
    hx = next((x for x in rep["items"] if x["id"] == "holds.now"), None)
    check(hx and hx["status"] == "info" and "先不立案" in hx["now"] and hx["ref"] == "panel:",
          "体检多一条提示「这一阵有临时设置」（不亮状态条）", hx)

    out = await post(s, {"op": "unhold", "id": "nofile|*"})
    check(out.get("status") == "ok" and re.match("撤销了：所有群先不立案（原来到" + TILL + "）", str(out["data"].get("msg") or ""))
          and out["data"]["holds"]["n"] == 0
          and tool_given(s, eg1) and tool_given(s, ep), "撤销：恢复（又给立案工具了）、回执", out["data"].get("msg"))
    out = await post(s, {"op": "unhold", "id": "nofile|*"})
    check(out.get("status") == "ok" and "已经没了" in out["data"]["msg"], "撤过了再撤：照实说「已经没了」", out["data"].get("msg"))

    out = await post(s, {"op": "hold", "kind": "nofile", "scope": r1["ref"], "until": "morning"})
    rows = out["data"]["holds"]["rows"]
    check(out.get("status") == "ok" and rows and rows[0]["where"] == s.masker.gid(G1, remember=False) and not leaks(out["data"]["holds"])
          and not tool_given(s, eg1) and tool_given(s, eg2) and tool_given(s, ep),
          "单个群（见过的群的 ref）先不立案到明早 8 点：只管那个群，别的群、私聊照常；列表里只有打码的编号", rows)
    await post(s, {"op": "unhold", "id": rows[0]["id"]})
    out = await post(s, {"op": "hold", "kind": "nofile", "scope": "p", "hours": 1})
    check(out.get("status") == "ok" and out["data"]["holds"]["rows"][0]["where"] == "私聊" and not tool_given(s, ep) and tool_given(s, eg1),
          "私聊先不立案：只管私聊", out["data"]["holds"])
    await post(s, {"op": "unhold", "id": "nofile|p"})

    tk, why = s._check_take(A, conv=GU1)
    check(tk is not None, "没设先别核对：核对照常占名额")
    s.spend.cancel(tk)
    out = await post(s, {"op": "hold", "kind": "nocheck", "scope": "*", "hours": 3})
    tk2, why2 = s._check_take(A, conv=GU1)
    check(out.get("status") == "ok" and "只是不调模型核对（不花钱）" in out["data"]["msg"] and tk2 is None
          and re.match("面板设了所有群先别核对（到" + TILL + "）", str(why2 or "")), "先别核对：不占核对的名额（原因写面板设的、到几点）", (why2, out["data"].get("msg")))
    n0 = len(fa.LOG.lines)
    s.court.on_reply(GU1, A, "二战是 1944 年结束的", prompt="二战哪年结束的", now=time.time() - 5)
    s._on_message(ev(A, "不对吧，二战是 1945 年结束的", G1, NA))
    lines = fa.LOG.lines[n0:]
    screens = [t_ for t_ in s._tasks if "_screen" in str(s._kinds.get(t_, ""))]
    check(any("立案" in x and "面板设了所有群先别核对" in x and "只记不核对" in x for x in lines) and not screens,
          "有人说它错了：照样立案、记一笔「面板设了…：只记不核对」，不起核对的后台任务", lines[-3:])

    # 重启：新建一个插件实例读同一个数据目录
    s._save(force=True)
    s.holds.add("nofile", "p", hours=1, now=time.time() - 7200, show="私聊")  # 一条早就到点了的
    s._save(force=True)
    s2 = mkstar(SaveConf(), sub="a")
    rows2 = s2._holds_view()["rows"]
    check([r["id"] for r in rows2] == ["nocheck|*"] and s2._check_take(A, conv=GU1)[0] is None,
          "重启（新的插件实例读同一个数据目录）：没到点的「先别核对」还在、照样生效；到点的那条没了", rows2)
    check(any("到点了，恢复" in str(x.get("what")) for x in s2._audit_rows()), "到点的那条：懒失效、记一笔「到点了，恢复」",
          [x.get("what") for x in s2._audit_rows()][:3])
    check(len(s2._seen_view()) == 2, "见过的群也还在（选群下拉重启不空）", s2._seen_view())
    await post(s2, {"op": "unhold", "id": "nocheck|*"})

    errs = [(await post(s2, b))["message"] for b in (
        {"op": "hold", "kind": "zz", "scope": "*", "hours": 1},
        {"op": "hold", "kind": "nofile", "scope": "*", "hours": "两小时"},
        {"op": "hold", "kind": "nofile", "scope": "g:abcdefghijkl", "hours": 1},
        {"op": "hold", "kind": "nofile", "scope": G1, "hours": 1},
        {"op": "unhold", "id": "x"})]
    check(errs[0] == "不认识的操作" and errs[1] == "时长看不懂：写小时数（比如 2）" and errs[2].startswith("认不出是哪个群")
          and errs[3].startswith("认不出是哪个群") and errs[4].startswith("认不出要撤哪一条") and not s2._holds_view()["n"],
          "认不出的 kind / 时长 / 群（编的 ref、原号都不认）/ id：error、一句人话，什么都没设", errs)
    s3 = mkstar(SaveConf({"block": {"enabled": False}}), sub="b")
    out = await post(s3, {"op": "hold", "kind": "nofile", "scope": "*", "hours": 1})
    check(out.get("status") == "error" and "拉黑庭关着" in out["message"] and "插件卡片上的齿轮" in out["message"],
          "拉黑庭关着：先不立案不让设（本来就不立案；写着去哪打开）", out)

    # ═══════════════ ② 面板改配置 ═══════════════
    print("\n[② 面板改配置（set_conf：白名单 + 按 schema 校验 + save_config，不重载插件）]")
    conf = SaveConf({"block": {"judge_daily_max": 60}, "fixup": {}})
    s = mkstar(conf, sub="c")
    n0 = len(fa.LOG.lines)
    out = await post(s, {"op": "set_conf", "key": "block.judge_daily_max", "value": 30})
    dd = out.get("data") or {}
    check(out.get("status") == "ok" and conf["block"]["judge_daily_max"] == 30 and s.config is conf and conf.saves == 1
          and dd.get("msg", "").startswith("改好了：「法官每天最多调几次模型」60 → 30，马上生效（不用重载插件）。")
          and dd.get("undo") == {"op": "set_conf", "key": "block.judge_daily_max", "value": 60} and s._spend_limits()["法官"] == 30,
          "改每日上限：改的是插件手上那同一个配置对象、save_config 一次、马上生效；回执逐字对、带撤销", dd.get("msg"))
    lines = fa.LOG.lines[n0:]
    check(any("改了配置「法官每天最多调几次模型」：60 → 30（save_config，不用重载插件）" in x for x in lines)
          and "改了配置「法官每天最多调几次模型」" in (dd.get("audit") or [{}])[0].get("what", ""), "审计：改了什么、原来是什么（日志 + 面板操作记录）",
          lines[-2:])
    out = await post(s, dd["undo"])
    check(out.get("status") == "ok" and conf["block"]["judge_daily_max"] == 60, "撤销：改回 60")
    out = await post(s, {"op": "set_conf", "key": "block.judge_provider_id", "value": "法官模型"})
    check(out.get("status") == "ok" and conf["block"]["judge_provider_id"] == "法官模型", "选模型：现有的模型 id 能选", out.get("message"))
    out = await post(s, {"op": "set_conf", "key": "block.enabled", "value": False})
    check(out.get("status") == "ok" and not s._block_on() and s.flow.cfg["enabled"] is False and not tool_given(s, ev(A, "x", G1, NA)),
          "改开关：拉黑庭关掉马上生效（插件自己缓存的配置也现读了）", s.flow.cfg.get("enabled"))
    await post(s, {"op": "set_conf", "key": "block.enabled", "value": True})
    saves = conf.saves
    errs = [(await post(s, b)).get("message") for b in (
        {"op": "set_conf", "key": "block.notify_to", "value": ["10009"]},
        {"op": "set_conf", "key": "fixup.web_check", "value": True},
        {"op": "set_conf", "key": "block.friend_mode", "value": "auto"},
        {"op": "set_conf", "key": "block.judge_daily_max", "value": 10 ** 6},
        {"op": "set_conf", "key": "block.judge_provider_id", "value": "nope"},
        {"op": "set_conf", "key": "court.enabled", "value": "off"})]
    check(errs[:3] == ["这一项不能在面板里改：去插件配置里改（插件卡片上的齿轮）"] * 3 and errs[3] == "要在 -1～9999 之间"
          and errs[4] == "找不到模型「nope」：刷新一下页面再选" and errs[5] == "要选开或关" and conf.saves == saves
          and "notify_to" not in conf["block"] and "web_check" not in conf.get("fixup", {}) and "friend_mode" not in conf["block"],
          "白名单外的（号码名单、默认关的花钱开关、删好友）不改；越界、找不到的模型、类型不对的不改、不写盘", errs)
    await post(s, {"op": "set_conf", "key": "block.judge_daily_max", "value": 40})
    conf["block"]["judge_daily_max"] = 60  # 配置弹窗先开着、后点了保存：整份旧值盖回去
    st = (await get(s.web_state))["data"]
    check([x["key"] for x in st["conf_overridden"]] == ["block.judge_daily_max"] and st["conf_overridden"][0]["want"] == 40,
          "被配置弹窗盖回去：state.conf_overridden 列出来（面板顶上挂一条「再改一次」「知道了」）", st["conf_overridden"])
    out = await post(s, {"op": "conf_ack", "key": "block.judge_daily_max"})
    check(out.get("status") == "ok" and out["data"]["conf_overridden"] == [], "「知道了」以后不再提示")
    conf["block"]["friend_mode"] = "auto"
    ch = {x["key"]: x for x in (await get(s.web_state))["data"]["changed"]}
    check(ch.get("block.friend_mode", {}).get("warn") and ch["block.friend_mode"]["now"] == "真删" and ch["block.friend_mode"]["default"] == "只提醒"
          and "block.judge_provider_id" not in ch and "插件卡片上的齿轮" in ch["block.friend_mode"]["where"],
          "「跟默认不一样的设置」：删好友改成真删的标出来（要特别看一眼），带去哪改", ch.get("block.friend_mode"))

    # ═══════════════ ③ 体检的「去改」 ═══════════════
    print("\n[③ 体检的「去改」：每一条有 ref 的都带 go；新手先做；群里的体检]")
    conf2 = SaveConf({"court": {"enabled": False}, "block": {"judge_provider_id": "已经删掉的"}})
    s4 = mkstar(conf2, sub="d", admins=("astrbot",))  # AstrBot 的出厂设置：管理员 ID 只有 astrbot
    doc = (await get(s4.web_doctor))["data"]
    items = doc["items"]
    nogo = [x["id"] for x in items if x.get("ref") and not x.get("go")]
    en = next((x for x in items if x["id"] == "core.enabled"), {})
    check(not nogo and en.get("go", {}).get("kind") == "conf" and en["go"]["key"] == "court.enabled" and en["go"]["value"] is False
          and en["go"]["type"] == "bool" and en["go"]["hash"] == "/extension?open_config=astrbot_plugin_fatfish_court",
          "每一条有 ref 的都带「去改」；总开关关着那一条带 kind=conf 的开关（面板就地打开），也给配置页的直达地址", (nogo, en.get("go")))
    conf2["court"]["enabled"] = True
    s4._ck_cache = None
    doc = (await get(s4.web_doctor))["data"]
    items = doc["items"]
    mj = next((x for x in items if x["id"] == "model.judge"), {})
    check(mj.get("status") == "error" and mj["go"]["kind"] == "conf" and mj["go"]["special"] == "select_provider" and "models" in doc
          and any(m["id"] == "已经删掉的" and m["missing"] for m in doc["models"]) and any(m["id"] == "便宜模型" for m in doc["models"]),
          "法官模型找不到 → 那一条带选模型的下拉（models 里有现有的模型，找不到的那个标着）", (mj.get("go"), doc.get("models")))
    links = [x for x in items if (x.get("go") or {}).get("kind") == "link"]
    ad = next((x for x in items if x["id"] == "astr.admins"), {})
    check(links and all(x["go"]["hash"].startswith("/") or not x["go"]["hash"] for x in links)
          and ad.get("go", {}).get("hash") == "/config" and ad.get("first") and "管理员 ID" in ad["go"]["where"],
          f"别的给直达地址 + 点法（{len(links)} 条）：AstrBot 管理员那条（新手先做）复制「配置文件」页的地址", ad.get("go"))
    s5 = mkstar(SaveConf(), sub="e", admins=("astrbot",))
    rep = await s5.checkup_report(force=True)
    firsts = sorted(x["id"] for x in rep["items"] if x.get("first"))
    g = fa.Event(ADMIN, name="管理员甲", gid=G1, admin=True, text="法庭 体检", self_id=BOT)
    txt = await s5._ck_cmd(g)
    check(firsts == ["astr.admins", "model.judge"] and rep["headline"] == "正常" and "（新手先做）" in txt
          and txt.splitlines()[-1] == "面板：WebUI 左侧「扩展功能」→「法庭面板」（最上面点开「体检明细」）"
          and txt.splitlines()[-2] == "只读，没改任何设置；要改的请 AstrBot 管理员在 WebUI 里改。" and not leaks(txt),
          "全新安装：两条「新手先做」（管理员 ID、法官模型）；群里的「/法庭 体检」列出来，最后一行写面板在哪", (firsts, txt[-300:]))
    for x in STARS:
        await x.terminate()


if MAIN is not None:
    asyncio.run(main_tests())
src = Path(__file__).read_text(encoding="utf-8")
check(not re.findall(r"\d{6,}", src), "这个测试文件里没有 6 位以上的数")
shutil.rmtree(TMP, ignore_errors=True)
ok = sum(1 for c, _ in RES if c)
bad = [m for c, m in RES if not c]
print("\n" + "=" * 60 + f"\n  结果：{ok} 项过了" + (f"，{len(bad)} 项没过" if bad else "，全过"))
for m in bad:
    print("    -", m)
print("=" * 60)
sys.exit(1 if bad else 0)
