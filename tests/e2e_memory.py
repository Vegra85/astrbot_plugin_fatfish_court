#!/usr/bin/env python3
"""
记忆联动 v0.6.0 端到端（真的 AstrBot + 这个插件 + **真的 LivingMemory 插件** + 假 QQ 端 + 假模型，公共套件 tests/kit_e2e.py）。

LivingMemory（下称 LM）源码不在仓库里：从环境变量 LIVINGMEMORY_SRC（或者本插件目录旁边那个
  astrbot_plugin_livingmemory 文件夹）拷一份进临时 AstrBot 的 data/plugins/astrbot_plugin_livingmemory
（只用于跑测试，不 import、不抄它的代码；跑完临时目录就删）。找不到源码 → 打「[没测] 没有 LivingMemory 源码」退出 0。

  1 装上：法庭和 LM 都加载了；LM 初始化成功；GET memory → ready、text 写着已连上
  2 走真流程让 A 被判冷却（群消息 → 模型用工具立案 → 法官判冷却）→ 等自动同步：
     counts.mirrored_blocks / lm_remembered 起来、recent 里有他那条、pending / failed 都是 0
  3 直接到 LM 的存储（sqlite 的 documents 表）核实：有一条法庭写的、带「〔法庭·拉黑记录〕」的记忆，
     内容里搜不到 A 的 QQ 号、群号、名字
  4 action lm_recall（名单）/ lm_recall 带 A 的 ref（他的档案）/ lm_search（按意思找）：都回得出来
  5 面板撤销 A（先预览 + 确认码）→ LM 那边那条没了、counts 回 0
  6 配置关掉 memory.enabled 再重载 → status off；再让 B 被判冷却 → mirrored 不变、LM 里没有 B
  7 把 LM 从临时插件目录移走再起 → status missing；C 照样被判冷却、被挡
  最后：插件只写自己的目录

用法：python tests/e2e_memory.py [插件目录 默认上一层] [--keep] [--alone（照收：这个文件本来就不装兄弟插件）]
"""

import asyncio
import hashlib
import json
import os
import re
import shutil
import sqlite3
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import kit_e2e as k  # noqa: E402
from kit_e2e import check, now_, wait_for  # noqa: E402
from aiohttp import web  # noqa: E402

# ───────────── LM 源码在哪、装到哪 ─────────────
LM_NAME = "astrbot_plugin_livingmemory"
MARK_BLOCK = "〔法庭·拉黑记录〕"
_HERE = Path(__file__).resolve().parent.parent  # 本插件的目录
LM_SRC = Path(
    os.environ.get("LIVINGMEMORY_SRC")
    # 没设环境变量：找本插件目录旁边（或者再上一层）有没有 LivingMemory 的源码（git clone 下来的那个目录）；
    # 都没有 → 指到一个不存在的路径 → 下面打「[没测]」退出 0
    or next((str(p) for p in (_HERE.parent / LM_NAME, _HERE.parent.parent / LM_NAME) if (p / "metadata.yaml").is_file()),
            str(_HERE / "_no_livingmemory_src_"))
).expanduser()

# 测试用号码：都是 5 位（法庭打码会把 5 位以上的连续数字换成 #）；群号 4 位，从来不该出现在镜像正文里
SELF, A, B, C, ADMIN = 99999, 41001, 41002, 41003, 41009
G1 = 8201
NAMES = {SELF: "大头鲢", A: "木头", B: "杉树", C: "小橙", ADMIN: "管理员甲"}
A_NAME_MASK = "木*"  # fk.mask_name("木头") = 首字 + *
NUMS = (SELF, A, B, C, ADMIN)
GROUPS = (G1,)
COURT = "astrbot_plugin_fatfish_court"

COOL_HOURS = 2.0  # 全程不到两小时：测试期间不会「冷却到点 → 冷却过」（内容一换 LM 那边就重建，数会对不上）
chat_calls, tool_results = [], []


def judge_for(system, body):
    """法官（假模型）：判词里引用了带 BAD 的那句话 → 一审冷却；没引用 → 放过"""
    stage = "再审" if "（再审）" in system else ("二审" if "（二审）" in system else "一审")
    heavy = {"一审": "冷却", "再审": "删除", "二审": "删除"}[stage]
    light = {"一审": "放过", "再审": "不动", "二审": "保留"}[stage]
    part = body.split("【冷却期间他的话】")[-1] if stage == "再审" else body
    cites = [int(x) for x in re.findall(r"\[#(\d+)\][^\n]*BAD", part)]
    if cites:
        return {"verdict": heavy, "cites": cites, "kind": "辱骂找茬", "reason": "冲机器人骂人"}
    return {"verdict": light, "cites": [], "kind": "无", "reason": "没越线"}


async def brain(info):
    system, last, first = info["system"], info["last"], info["first"]
    if "你在给一个 QQ 群聊机器人当法庭（" in system:
        return {"kind": "judge", "text": json.dumps(judge_for(system, last), ensure_ascii=False)}
    if "你在帮一个 QQ 聊天机器人核对" in system:
        return {"kind": "check", "text": json.dumps({"real": False, "checkable": False, "evidence": 0, "verdict": "说不准"},
                                                    ensure_ascii=False)}
    if info["last_role"] == "tool":
        tool_results.append(last)
        return {"kind": "after_tool", "text": "我不想理你了"}
    chat_calls.append({"system": system, "last": last, "first": first, "tools": info["tools"], "all": info["all"], "t": info["t"]})
    if "FILE_ME" in first and k.TOOL in info["tools"]:
        return {"kind": "chat", "tool": {"target": "", "reason": "他一直骂我"}}
    m = re.search(r"FILE_TGT:([^\s，。]+)", first)
    if m and k.TOOL in info["tools"]:
        return {"kind": "chat", "tool": {"target": m.group(1), "reason": "他骂人"}}
    return {"kind": "chat", "text": f"收到第{len(chat_calls)}句"}


# ───────────── 假 Embedding Provider（LM 非要一个不可）─────────────
EMB_DIM = 8


def embed_vec(text, dim=EMB_DIM):
    """固定向量：按文本哈希铺满 dim 维再归一化。同一个文本永远同一个向量（LM 靠它做向量检索）"""
    h = hashlib.sha256(str(text).encode("utf-8", "replace")).digest()
    v = [b / 255.0 - 0.5 for b in h[:dim]]
    n = sum(x * x for x in v) ** 0.5 or 1.0
    return [round(x / n, 6) for x in v]


async def embed(request):
    """OpenAI 兼容的 /v1/embeddings：回固定向量"""
    body = await request.json()
    inp = body.get("input")
    items = inp if isinstance(inp, list) else [inp]
    data = [{"object": "embedding", "index": i, "embedding": embed_vec(t)} for i, t in enumerate(items)]
    return web.json_response({"object": "list", "data": data, "model": body.get("model") or "fake-embed",
                              "usage": {"prompt_tokens": len(items), "total_tokens": len(items)}})


def court_cfg(mem_on=True):
    return {
        "fixup": {"wait_sec": 3.0},
        "block": {
            "private": True,
            "hold_sec": 10,
            "judge_timeout_sec": 5.0,
            "cool_hours": COOL_HOURS,
            "retrial_quiet_sec": 2,
            "delete_daily": 5,
            "delete_min_days": 1,
            "court_daily": 50,
        },
        "guard": {"admin_names": ["管理员甲"]},
        # 只同步名单（教训关掉）：这个文件只验「拉黑名单 → LM → 召回」这一条路
        "memory": {"enabled": bool(mem_on), "lessons": False, "plugin_name": LM_NAME},
    }


def lm_cfg():
    """LM 的配置：装了这个假 Embedding / 假对话模型；关掉测试里不需要的后台活（都写进报告）"""
    return {
        "provider_settings": {"embedding_provider_id": "fake-embed", "llm_provider_id": "fake"},
        "graph_memory": {"enabled": False, "atom_enabled": False},
        "reflection_engine": {"background_idle_summary_enabled": False, "summary_trigger_rounds": 100},
        "forgetting_agent": {"auto_cleanup_enabled": False, "auto_archived_enabled": False},
        "session_manager": {"enable_full_group_capture": False},
        "agent_tools": {"enable_recall_tool": False},
        "profile_settings": {"enabled": False},
        "trace_settings": {"enabled": False},
        "memory_dedup": {"enabled": False},
        # 假的 Embedding 是随机向量（8 维）：LM 默认「相似度 < 0.45 的不算命中」会把 BM25 命中的也筛掉。
        # 这条只是测试环境设置（真机上用真 embedding 不用改），lm_search 那一步要能走到「按意思找」的返回上。
        "recall_engine": {"min_similarity_for_retrieval": 0.0},
    }


def install_lm(bot):
    """把 LM 源码拷进临时 AstrBot 的插件目录（src → data/plugins/<LM_NAME>）"""
    dst = bot.root / "data" / "plugins" / LM_NAME
    shutil.copytree(
        LM_SRC, dst,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".git", ".github", "node_modules", "tests", "docs", "*.log"),
    )
    return dst


def write_cfg(bot, name, data):
    d = bot.root / "data" / "config"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{name}_config.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def lm_db_path(bot):
    return bot.root / "data" / "plugin_data" / LM_NAME / "livingmemory.db"


def lm_rows(bot):
    """直接读 LM 的存储（sqlite documents 表）—— 不信法庭自己的账本。读不了 → []"""
    p = lm_db_path(bot)
    if not p.is_file():
        return []
    try:
        con = sqlite3.connect("file:" + p.as_posix() + "?mode=ro", uri=True, timeout=5)
    except sqlite3.Error:
        return []
    try:
        cur = con.execute("SELECT id, text, metadata FROM documents ORDER BY id")
        out = []
        for i, text, meta in cur.fetchall():
            try:
                md = json.loads(meta or "{}")
            except ValueError:
                md = {}
            out.append({"id": int(i or 0), "text": str(text or ""), "metadata": md if isinstance(md, dict) else {}})
        return out
    except sqlite3.Error:
        return []
    finally:
        con.close()


def court_rows(rows):
    """LM 里本插件写的那几条"""
    return [r for r in rows if str(r["metadata"].get("source") or "") == COURT]


def lm_lines(bot):
    return [x for x in bot.log_text().splitlines() if "LivingMemory" in x or "[MemoryEngine]" in x]


def plugin_list(bot_state):
    """AstrBot 的插件列表接口 → {名字: 那一行}（兼容 data 是 list / 包了一层）"""
    d = bot_state if isinstance(bot_state, dict) else {}
    data = d.get("data")
    if isinstance(data, dict):
        data = data.get("plugins") or data.get("items") or []
    out = {}
    for x in data if isinstance(data, list) else []:
        if isinstance(x, dict) and x.get("name"):
            out[str(x["name"])] = x
    return out


async def main():
    if not LM_SRC.is_dir():
        print(f"[没测] 没有 LivingMemory 源码（{LM_SRC}）：设 LIVINGMEMORY_SRC 指向它再跑")
        sys.exit(0)

    llm = k.FakeLLM(brain, routes=[("POST", "/v1/embeddings", embed)])
    await llm.start()
    bot = k.Bot("meme2e", llm)

    def cmd_patch(cfg):
        # 假 Embedding Provider（OpenAI 兼容 /v1/embeddings → 固定向量）。LM 初始化非要一个不可
        cfg["provider"].append({
            "id": "fake-embed", "type": "openai_embedding", "provider_type": "embedding", "enable": True,
            "embedding_api_base": f"http://127.0.0.1:{llm.port}/v1", "embedding_api_key": "sk-fake",
            "embedding_model": "fake-embed", "embedding_dimensions": EMB_DIM, "timeout": 20,
        })

    bot.setup(admins=[ADMIN], patch=cmd_patch, plugin_cfg=court_cfg(), watcher=True)
    install_lm(bot)  # 两个插件都装在临时 AstrBot 里（跑完临时目录一起删）
    write_cfg(bot, LM_NAME, lm_cfg())
    qq = None

    async def block():
        return (await bot.state()).get("block") or {}

    async def case_of(uid, pred=lambda c: True):
        b = await block()
        cs = [c for c in b.get("cases") or [] if c.get("uid") == str(uid) and pred(c)]
        return cs[0] if cs else None

    async def mem():
        code, data, raw = await bot.ext("memory")
        return data if isinstance(data, dict) else {}

    async def mem_raw():
        return await bot.ext("memory")

    async def lm_now():
        """LM 库里本插件写的那几条（异步版：wait_for 要的是协程）"""
        return court_rows(lm_rows(bot))

    async def cooled(uid):
        """走真流程让他被判冷却：先骂一句带 BAD 的（法官要引用得到），再让他请模型立案（FILE_ME）"""
        await k.turn(qq, chat_calls, G1, uid, "你个废物 BAD 别回了")
        await k.turn(qq, chat_calls, G1, uid, "FILE_ME 我还要骂 BAD")
        return await wait_for(lambda: case_of(uid, lambda c: c.get("state") == "冷却中"), 25)

    async def blocked_now(uid):
        """他这会儿真的被挡着吗：他说一句，机器人不回、后面的「旁观者」也看不到"""
        w0 = len(bot.watched())
        out, _ = await k.turn(qq, chat_calls, G1, uid, "我还能说话吗", expect=False, quiet=3.0)
        rows = [r for r in bot.watched()[w0:] if str(r.get("uid")) == str(uid)]
        return (not out) and (not rows)

    try:
        # ═════════ 0 装上 ═════════
        qq = await bot.start(k.FakeQQ(SELF, NAMES, friends={A, B, C, ADMIN}))
        print("\n[0 装上：法庭 + 真的 LivingMemory]")
        lt = bot.log_text()
        check(f"[法庭] v{k.VER} 已启用" in lt and not bot.mine_tb(), "AstrBot 起来了、法庭加载了、没有报错", lt[-1500:])
        init = await wait_for(lambda: now_("LivingMemory 插件初始化成功" in bot.log_text()), 150)
        ll = lm_lines(bot)
        check(bool(init), f"LivingMemory 初始化成功（日志里的那行）—— 它要一个 Embedding Provider，这里注册了假的 OpenAI 兼容 /v1/embeddings",
              "\n".join(ll[-40:]) or lt[-1500:])
        code, pl = await bot.dash("GET", "/api/v1/plugins")
        pm = plugin_list(pl)
        check(code == 200 and pm.get(COURT, {}).get("activated") is True and pm.get(LM_NAME, {}).get("activated") is True,
              "AstrBot 的插件列表里两个都装着、都激活了",
              (code, {x: (pm.get(x) or {}).get("activated") for x in (COURT, LM_NAME)}))

        # ═════════ 1 GET memory 连上了 ═════════
        print("\n[1 GET memory：连上 LivingMemory 了]")

        async def ready_now():
            v = await mem()
            return v if v.get("status") == "ready" else None

        code_m, m, raw_m = await mem_raw()
        m_first = m.get("status")  # 开机后头一下问的状态（多半是 missing：见下面的注释）
        if m.get("status") != "ready":
            # 真机上实测出来的启动时序：AstrBot 一个一个加载插件，法庭（目录名排前面）初始化、开机体检问了一句「LM 装了没」的时候
            # LM 还没加载 → 认成「没装」。以前之后 10 分钟都不再认（core/memory.py 的 SCAN_SEC）；现在还没连上时 20 秒会自己再认一次。
            # 所以这里不手动开关，最多等 45 秒看它自己连上（面板轮询 / 后台循环都会触发）
            m = await wait_for(ready_now, 45) or m
        if m.get("status") != "ready":
            print("  [诊断] HTTP", code_m, "原文：", json.dumps(raw_m, ensure_ascii=False)[:800])
            print("  [诊断] text:", m.get("status_text"), "| last_error:", m.get("last_error"))
            print("  [诊断] LM 日志尾 40 行：")
            for x in (ll or lt.splitlines())[-40:]:
                print("    ", x)
        check(m.get("status") == "ready",
              "开机后不用任何手动操作：45 秒内 GET memory 自己就 status=ready（头一下问是 " + str(m_first) + "）", m)
        if m.get("status") != "ready":
            # 没自己连上：用面板把开关关一次再打开（同一个进程里会重新认一遍）把后面的流程接着跑完；这一条本身记在上面那个「没过」里。
            print("  [绕一下] 用面板把 memory.enabled 关一次再打开（同一个进程里会让它重新认一遍）")
            code, r = await bot.action({"op": "set_conf", "key": "memory.enabled", "value": False})
            m_off = await mem()
            check(r.get("status") == "ok" and m_off.get("status") == "off",
                  "面板关掉「跟 LivingMemory 联动」→ 立刻 status=off（这条也证明配置是现读的）",
                  (r.get("status"), m_off.get("status")))
            code, r = await bot.action({"op": "set_conf", "key": "memory.enabled", "value": True})
            m = await wait_for(ready_now, 20)
        check(m is not None and m.get("status") == "ready", "GET memory → status=ready（连上了）", m)
        m = m or {}
        check("已连上 LivingMemory" in str(m.get("status_text") or ""), "text（status_text）里写着连上了", m.get("status_text"))
        check((m.get("plugin") or {}).get("name") == "LivingMemory", "view 里认出了 LivingMemory（名字 / 版本）", m.get("plugin"))

        # ═════════ 2 走真流程：A 被判冷却 → 自动同步到 LM ═════════
        print("\n[2 A 被立案 → 法官判冷却 → 自动同步到 LM]")
        c = await cooled(A)
        check(c is not None and c.get("result") == "冷却", "走真流程：A 被立案、一审判冷却（名单里「冷却中」）",
              c or (await block()).get("cases"))
        ref_a = (((await bot.state()).get("block") or {}).get("cooling") or {}).get(str(A), {}).get("ref")
        check(bool(ref_a), "名单里 A 有一条带 ref（面板撤销 / lm_recall 带他会用到）", ref_a)

        async def up():
            v = await mem()
            n = v.get("counts") or {}
            return v if int(n.get("mirrored_blocks") or 0) >= 1 and int(n.get("pending") or 0) == 0 else None

        m = await wait_for(up, 10)
        if m is None:
            m = await mem()
        cnt = m.get("counts") or {}
        check(int(cnt.get("mirrored_blocks") or 0) >= 1, "10 秒内自动同步：counts.mirrored_blocks >= 1", cnt)
        check(int(cnt.get("pending") or 0) == 0 and int(cnt.get("failed") or 0) == 0, "pending / failed 都是 0", cnt)
        rec = m.get("recent") or []
        mine = [x for x in rec if x.get("kind") == "block"]
        check(bool(mine) and str(mine[0].get("who") or "").startswith(A_NAME_MASK) and "cool" in str(mine[0].get("state") or ""),
              "recent[] 里有 A 的那一条（打码的名字、状态里有 cool）", rec)
        # lm_remembered 是「LM 现在还记着几条名单」，每次成功同步 / 列全了的 recall 才重算：先看它自己有没有数，
        # 没有就走面板的「全量重新对账」（这一版正常应该已经有了）
        spont = cnt.get("lm_remembered")
        if not (spont is not None and int(spont) >= 1):
            print(f"  [记一笔] 自动同步以后 counts.lm_remembered = {spont!r}（不是从 LM 现数的）：走一次全量对账")
            code, r = await bot.action({"op": "lm_sync", "full": True})
            print("            lm_sync(full) →", str((r or {}).get("data", {}).get("msg") if isinstance(r, dict) else r)[:120])
            m = await mem()
            cnt = m.get("counts") or {}
        check(int(cnt.get("lm_remembered") or 0) >= 1, "counts.lm_remembered >= 1（LM 现在还记着几条名单）", cnt)

        # ═════════ 3 直接到 LM 的存储核实 ═════════
        print("\n[3 直接读 LM 的 sqlite（documents 表）核实：有那条记忆、内容打码]")
        rows = await wait_for(lm_now, 10) or []
        check(bool(rows), f"LM 的库里有一条 metadata.source={COURT} 的记忆（不是只信法庭的账本）",
              [(r["id"], r["metadata"]) for r in lm_rows(bot)][:5])
        hit = [r for r in rows if str(r["metadata"].get("kind")) == "block" and MARK_BLOCK in r["text"]]
        check(bool(hit) and any("拉黑" in r["text"] for r in hit),
              f"其中至少一条带着「{MARK_BLOCK}」标记、正文里有「拉黑」字样", [r["text"][:120] for r in rows])
        bad = []
        for r in rows:
            hits = [n for n in NUMS + GROUPS if re.search(r"(?<![\d.])" + str(n) + r"(?![\d.])", r["text"])]
            if hits or NAMES[A] in r["text"]:
                bad.append((r["id"], hits, r["text"][:120]))
        check(not bad, "写在 LM 里的正文打码了：搜不到 A 的 QQ 号、群号，也搜不到他的名字", bad)
        sample = (hit[0]["text"] if hit else (rows[0]["text"] if rows else "（LM 那边一条也没有）"))
        print(f"  [事实] LM 里本插件写了 {len(rows)} 行（同一个人按作用域写在案发会话 + 他的私聊）；metadata 样例："
              f"{json.dumps((rows[0]['metadata'] if rows else {}), ensure_ascii=False)[:300]}")
        print(f"  [样本] LM 里那条：{sample[:160]}")

        # ═════════ 4 召回：名单 / 某个人的档案 / 按意思找 ═════════
        print("\n[4 action：lm_recall（名单）/ lm_recall 带 ref / lm_search]")
        code, r = await bot.action({"op": "lm_recall", "kind": "blocks"})
        rs = ((r.get("data") or {}).get("results") or []) if isinstance(r, dict) else []
        check(code == 200 and r.get("status") == "ok" and rs and any(x.get("ref") == ref_a for x in rs),
              "lm_recall {kind:blocks} → 回得出来，里面有 A 的那一条（按 ref 认）", (r.get("status"), rs))
        code, r = await bot.action({"op": "lm_recall", "ref": ref_a})
        rs = ((r.get("data") or {}).get("results") or []) if isinstance(r, dict) else []
        check(code == 200 and r.get("status") == "ok" and rs and any(x.get("ref") == ref_a for x in rs),
              "lm_recall {ref:A} → 回得出他的档案（同样是打码的）", (r.get("status"), rs))
        bad2 = [x for x in rs if any(re.search(r"(?<![\d.])" + str(n) + r"(?![\d.])", str(x.get("content") or ""))
                                     for n in NUMS + GROUPS)]
        check(not bad2, "召回回来的内容也是打码的（搜不到号码 / 群号）", bad2)
        code, r = await bot.action({"op": "lm_search", "q": "拉黑"})
        rs = ((r.get("data") or {}).get("results") or []) if isinstance(r, dict) else []
        check(code == 200 and r.get("status") == "ok" and bool(rs),
              "lm_search {q:拉黑} → 按意思找得到（这一路要调 embedding）", (r.get("status"), (r.get("data") or {}).get("msg")))

        # ═════════ 5 撤销 A → LM 那边那条没了 ═════════
        print("\n[5 面板撤销 A（先预览 + 确认码）→ LM 那边那条没了]")
        code, r = await bot.action({"op": "unblock", "ref": ref_a})
        cf = ((r.get("data") or {}).get("confirm") or {}) if isinstance(r, dict) else {}
        check(r.get("status") == "ok" and cf.get("code") and str(A) in ((await block()).get("cooling") or {}),
              "先回预览 + 确认码，还没撤", r)
        code, r = await bot.action({"op": "unblock", "ref": ref_a, "code": cf.get("code")})
        check(r.get("status") == "ok" and str(A) not in ((await block()).get("cooling") or {}),
              "带确认码再调 → 撤了", (r.get("status"), (r.get("data") or {}).get("msg")))

        async def gone():
            v = await mem()
            n = v.get("counts") or {}
            return v if int(n.get("mirrored_blocks") or 0) == 0 and not court_rows(lm_rows(bot)) else None

        m = await wait_for(gone, 10)
        cnt = (m or {}).get("counts") or (await mem()).get("counts") or {}
        check(int(cnt.get("mirrored_blocks") or 0) == 0, "10 秒内：counts.mirrored_blocks 回到 0", cnt)
        check(not court_rows(lm_rows(bot)), "LM 的库里那条也没了（法庭把它删掉了）",
              [(r["id"], r["text"][:60]) for r in court_rows(lm_rows(bot))])
        code, r = await bot.action({"op": "lm_recall", "kind": "blocks"})
        rs = ((r.get("data") or {}).get("results") or []) if isinstance(r, dict) else []
        m = await mem()
        check(not rs and int((m.get("counts") or {}).get("lm_remembered") or 0) == 0,
              "再召一次名单 → 空的；counts.lm_remembered 也回到 0（召回时现数的）",
              (rs, (m.get("counts") or {})))

        # ═════════ 6 关掉 memory.enabled → off，不再写 LM ═════════
        print("\n[6 配置关掉「跟 LivingMemory 联动」再起 → status off；B 被判冷却也不往 LM 写]")
        await asyncio.sleep(6)  # 等存档循环把账本写下去（SIGTERM 不走 terminate）
        await bot.stop()
        bot.plugin_cfg(court_cfg(mem_on=False))
        qq = await bot.start(k.FakeQQ(SELF, NAMES, friends={A, B, C, ADMIN}))
        m = await mem()
        check(m.get("status") == "off" and (m.get("cfg") or {}).get("enabled") is False,
              "GET memory → status=off（配置里关着）", (m.get("status"), m.get("status_text")))
        n_rows = len(court_rows(lm_rows(bot)))
        c = await cooled(B)
        check(c is not None and c.get("result") == "冷却", "B 照样被立案、一审判冷却", c)
        await asyncio.sleep(4)
        m = await mem()
        cnt = m.get("counts") or {}
        check(int(cnt.get("mirrored_blocks") or 0) == 0 and len(court_rows(lm_rows(bot))) == n_rows,
              "mirrored_blocks 还是 0、LM 里没有新增（关着就一个字节都不写）", (cnt, n_rows, len(court_rows(lm_rows(bot)))))
        check(not any(str(r["metadata"].get("ref") or "") for r in court_rows(lm_rows(bot))),
              "LM 里一条名单镜像都没有（上一步撤了 A 以后就是空的）", [r["text"][:60] for r in court_rows(lm_rows(bot))])

        # ═════════ 7 把 LM 移走 → missing，法庭照常判案拦人 ═════════
        print("\n[7 从临时插件目录移走 LM 再起 → status missing；C 照样被判冷却、被挡]")
        await asyncio.sleep(6)
        await bot.stop()
        hidden = bot.root / (LM_NAME + "_away")
        shutil.move(str(bot.root / "data" / "plugins" / LM_NAME), str(hidden))
        bot.plugin_cfg(court_cfg(mem_on=True))
        qq = await bot.start(k.FakeQQ(SELF, NAMES, friends={A, B, C, ADMIN}))
        m = await mem()
        check(m.get("status") == "missing", "GET memory → status=missing（没装 LivingMemory）",
              (m.get("status"), m.get("status_text")))
        c = await cooled(C)
        check(c is not None and c.get("result") == "冷却", "C 被立案、一审判冷却（LM 不在也照常判）", c)
        check(await blocked_now(C), "C 被挡着：他说一句，机器人不回、后面的插件也看不到", bot.log_text()[-600:])
    finally:
        try:
            await bot.close()
        finally:
            await llm.stop()
    # 只写自己的目录（LM 自己的 data/plugin_data/<LM 的目录名> 不算：它也是装在同一个 AstrBot 里的插件；
    # 第 7 段把 LM 的插件目录移走了，所以不能直接用 kit 的 check_own_dir）
    pd = bot.root / "data" / "plugin_data"
    extra = sorted(x.name for x in pd.iterdir() if x.name not in (COURT, LM_NAME)) if pd.is_dir() else []
    check((pd / COURT / "fishkit_mask_salt.txt").is_file() and not extra,
          "只写自己的目录：盐在 data/plugin_data/<本插件>/ 里，plugin_data 下没有别的目录（LM 自己那个目录不算）",
          {"多出来的": extra, "plugin_data 下": sorted(x.name for x in pd.iterdir()) if pd.is_dir() else []})
    k.finish([bot.root])


asyncio.run(main())