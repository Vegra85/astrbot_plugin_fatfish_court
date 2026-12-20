# -*- coding: utf-8 -*-
"""
法庭自己调模型的那几处：先占名额、失败不扣、连着失败就熔断、按用途记 token（不依赖 AstrBot，可以单独测；court-23 / 统一做法一.3）。

记账用 fishkit 的 CostLedger：按天 × 用途 × 模型记次数和 token，存进 state.json（外壳给 fishkit 的 JsonStore），重启不丢；
「今天」跟 AstrBot 的时区走（外壳给 clock.FK）。fishkit 1.1.1 的 guarded_llm 失败照扣、没有熔断，这一层补上：
  take(用途, daily_max, hourly_max, scope)：同步的「查熔断 → 查上限 → reserve」，中间没有 await —— asyncio 里并发 20 个也不超上限。
      daily_max：None 或负数（-1 及以下）= 不限每天次数（v0.6.0：面板「每天上限」里 -1 就是不限；熔断、每小时上限照旧管）；
      0 = 不调（「每天最多 0 次」）；正整数 = 每天最多这么多次。unlimited=True 跟给 None / 负数一个意思（老参数，留着）。
      hourly_max：None = 不按小时限、≤ 0 = 不调；
      scope：按谁分开算每小时的那个窗口（核对：masker.key("u", 号)），窗口跟账本一起落盘
  ok(票, model, resp)：调成了（模型回了话；回的能不能用是调用方的事）→ 拿得到 usage（TokenUsage / raw_completion.usage）按它记 token；
      拿不到的只记次数（nou 记一笔，花费页写「拿不到 token 数」）；这个用途连着失败的次数清零、熔断解除
  fail(票, why)：调了没成（超时 / 抛错 / role=err）→ 退回名额（今天的次数、这一小时的窗口都退 —— 失败不扣），记一次失败；
      同一个用途连着失败 FAIL_MAX（5）次 → 熔断 COOL_SEC（10 分钟），到点自动恢复（恢复以后头一次又失败 → 接着熔断，不再白烧 5 次）
  cancel(票)：请求没真发出去 / 被取消（关插件、没有能用的模型、上网查那一步出了错）→ 只退名额，不算失败
  到上限 / 熔断：take 的第三个返回值 say —— 每个用途、每种原因每天只有第一次是 True（调用方据此每天只说一次日志）
用途（这一轮）：核对（纠错庭的判断模型）、重写（只发数字那次重写）、法官（拉黑庭一审 / 二审 / 再审）、
               试判（/法庭 试判，原来的 /法庭 自检：单独记账、不吃法官的名额；v0.4.0 批 7：每天上限 block.selftest_daily）、
               试审（v0.4.0 批 7，/法庭 试审：拿真人现在的卷宗调一次法官、什么都不执行；单独记账、不吃法官的名额，每天上限 block.dryrun_daily）、
               上网查（v0.4.0 批 4：纠错庭核对前的网页搜索，按次收费、没有 token —— ok(usage=0)；拿到工具、马上要发请求时才 take，
               没真发出去的 cancel 退回；发出去了但超时 / 出错 fail(refund=False)：服务商多半照样收了钱，名额不退，只记失败、算熔断）
熔断按用途分开算：试判 / 试审连着失败只停它自己，不连累法官
存档：state.json 的 "spend" 一节 {"v": 1, "brk": {用途: {"n": 连着失败几次, "until": 熔断到几点, "last", "why"}},
      "said": {用途|原因: 哪天}, "model": {用途: 最近用的模型}, "nou": {哪天: {用途: 拿不到 token 数的次数}}}；"ledger" 那一节是 fishkit 的
"""

import time

try:  # 插件里：core 是插件包的子包；单测把 core 当顶层包导入（from core import spend），相对导入走不通 → 直接导入
    from .. import fishkit as fk
except ImportError:
    import fishkit as fk

from . import clock

USE_CHECK, USE_REWRITE, USE_JUDGE, USE_TRY = "核对", "重写", "法官", "试判"
USE_WEB = "上网查"  # v0.4.0 批 4（court-15）
USE_DRY = "试审"  # v0.4.0 批 7（court-04）
USES = (USE_CHECK, USE_REWRITE, USE_JUDGE, USE_TRY, USE_WEB, USE_DRY)
# 到上限 / 熔断以后：哪些不做了、哪些照常（花费页每个用途一行，统一做法四.5）
AFTER = {
    USE_CHECK: "只立案、不核对（不认错、不记教训）；回话照常",
    USE_REWRITE: "要只发数字、又取不出数字的那条不发（不重写）；别的回话照常",
    USE_JUDGE: "开庭按没判成：一审 / 二审从轻放过（关了「法官没判成就放过」= 只冷却、不升级）、再审不动；名单和冷却照常",
    USE_TRY: "试判的情景记成没判成（剩下的不够跑完一轮就不开始）",
    USE_WEB: "核对照常、只是不上网查（判断模型只凭自己知道的核对）",
    USE_DRY: "不再试审（回一句今天用完了）；真开庭照常（法官另有名额）",
}
NO_TOKENS = {"prompt_tokens": 0, "completion_tokens": 0}  # 上网查：按次收费、没有 token（只记次数，不算「拿不到 token 数」）
FAIL_MAX = 5  # 同一个用途连着失败几次就熔断
COOL_SEC = 600  # 熔断多久（秒）
KEEP_DAYS = 35  # 账本留几天（花费页要 30 天）


def _int(v, default=0):
    try:
        return int(float(v))
    except (TypeError, ValueError, OverflowError):
        return default


class SpendStop(RuntimeError):
    """到上限 / 熔断 / 每天最多 0 次：这次不调模型（法官：judge_block 记成没判成 → 一审 / 二审从轻放过、再审不动）"""

    def __init__(self, why=""):
        self.why = str(why or "这次不调模型")
        super().__init__(self.why)


class Ticket:
    """take 给的一张票（占着一个名额）：调完了交 ok / fail / cancel 之一（交过的再交什么都不做）"""

    __slots__ = ("use", "scope", "t", "state")

    def __init__(self, use, scope, t):
        self.use, self.scope, self.t, self.state = str(use), str(scope or ""), float(t), "open"

    @property
    def open(self):
        return self.state == "open"

    def __repr__(self):
        return f"Ticket({self.use}, {self.state})"


class Spend:
    def __init__(self, store=None, *, ledger=None, fk_clock=None, section="spend", now=None):
        """store：fishkit 的 JsonStore（有 .data 和 .mark()；不给 = 只在内存里，单测用）；ledger 不给就新建一个 CostLedger（同一个 store）"""
        self.store = store
        self.ledger = ledger if ledger is not None else fk.CostLedger(
            store, clock=fk_clock if fk_clock is not None else clock.FK, keep_days=KEEP_DAYS
        )
        self._clock = now or time.time
        root = getattr(store, "data", None)
        root = root if isinstance(root, dict) else None
        d = root.get(section) if root is not None else None
        if not isinstance(d, dict):
            d = {}
            if root is not None:
                root[section] = d
        for k in ("brk", "said", "model", "nou"):
            if not isinstance(d.get(k), dict):
                d[k] = {}
        d["v"] = 1
        self.d = d

    # ───────── 小工具 ─────────
    def _t(self, now=None):
        return float(now) if now is not None else float(self._clock())

    def _mark(self):
        if self.store is not None:
            try:
                self.store.mark()
            except Exception:  # noqa: BLE001
                pass

    def day(self, now=None):
        return self.ledger.day(self._t(now))

    @staticmethod
    def _hm(t):
        try:
            return clock.fmt("%H:%M", float(t))
        except (TypeError, ValueError, OverflowError, OSError):
            return "?"

    def say_once(self, use, kind, now=None):
        """到上限 / 熔断：这个用途、这种原因今天第一次 → True（调用方说一次日志）；说过了 → False"""
        now = self._t(now)
        k, day = f"{use}|{kind}", self.ledger.day(now)
        said = self.d["said"]
        if said.get(k) == day:
            return False
        said[k] = day
        if len(said) > 64:
            for x in [x for x, v in said.items() if v != day]:
                said.pop(x, None)
        self._mark()
        return True

    def _win(self, use, scope, now):
        """这一小时里这个用途（按 scope 分开）已经占了几次（读 fishkit 账本的窗口；读不了当 0，reserve 自己还会再查一遍）"""
        try:
            w = self.ledger.d["win"].get(f"{use}|{scope}") or []
            return sum(1 for x in w if now - float(x) < 3600)
        except Exception:  # noqa: BLE001
            return 0

    def _refund(self, t):
        try:
            self.ledger.refund(t.use, scope=t.scope, now=t.t)
        except Exception:  # noqa: BLE001
            pass
        try:  # 这一小时的窗口也退掉那一次（fishkit 1.1.1 的 refund 不退窗口；按 reserve 时记下的那个时刻找）
            w = self.ledger.d["win"].get(f"{t.use}|{t.scope}")
            if isinstance(w, list) and t.t in w:
                w.remove(t.t)
        except Exception:  # noqa: BLE001
            pass

    def _prune_nou(self):
        nou = self.d["nou"]
        for k in sorted(nou)[: max(0, len(nou) - KEEP_DAYS)]:
            nou.pop(k, None)

    # ───────── 占名额 / 交票 ─────────
    def breaker(self, use, now=None):
        """这个用途熔断到几点（Unix 秒）；没在熔断 → 0"""
        e = self.d["brk"].get(str(use))
        if not isinstance(e, dict):
            return 0.0
        try:
            u = float(e.get("until") or 0)
        except (TypeError, ValueError):
            return 0.0
        return u if u > self._t(now) else 0.0

    def take(self, use, *, daily_max=0, hourly_max=None, scope="", unlimited=False, now=None):
        """要调模型之前（同步的，中间没有 await）→ (Ticket, "", False) / (None, 不调的原因, 这个原因今天第一次吗)

        daily_max：None 或负数（-1 及以下）= 不限每天次数（v0.6.0：面板每天上限填 -1 就是不限；熔断、每小时上限照旧管）；
        0 = 不调（「每天最多 0 次」）；正整数 = 每天最多这么多次；认不出的值照 0（不调，宁可少调）。unlimited=True 同不限。
        daily_max 是不限时 reserve(daily_max=0)：fishkit 账本里 0 就是「不限」。"""
        use, scope = str(use), str(scope or "")
        now = self._t(now)
        until = self.breaker(use, now)
        if until:
            return (
                None,
                f"「{use}」连着失败 {FAIL_MAX} 次，先停到 {self._hm(until)}（先停 {COOL_SEC // 60} 分钟，到点自动恢复）",
                self.say_once(use, "brk", now),
            )
        dm = 0  # 0 = 不查每天上限（fishkit 账本里就是「不限」）
        if not unlimited:
            if daily_max is None:
                dm = 0
            else:
                dm = _int(daily_max)
                if dm < 0:  # -1 及以下 = 不限（夹到边上：核心这一层也认，不只靠 main.py 的 CLAMP）
                    dm = 0
                elif dm == 0:
                    return None, f"「{use}」每天最多 0 次：不调", self.say_once(use, "zero", now)
        hmax = None if hourly_max is None else _int(hourly_max)
        who = "这个人" if scope else ""
        if hmax is not None and hmax <= 0:
            return None, f"「{use}」{who}每小时最多 0 次：不调", self.say_once(use, "hour", now)
        if dm and self.ledger.used(use, now=now) >= dm:
            return None, f"「{use}」今天已经调了 {dm} 次（上限）", self.say_once(use, "max", now)
        if hmax and self._win(use, scope, now) >= hmax:
            return None, f"「{use}」{who}最近一小时已经 {hmax} 次（上限）", self.say_once(use, "hour", now)
        ok, why = self.ledger.reserve(use, daily_max=dm, hourly_max=hmax or 0, scope=scope, now=now)
        if not ok:  # 上面都查过了；到这里多半是并发时别的上限（防万一）
            return None, str(why or f"「{use}」到上限了"), self.say_once(use, "max", now)
        self._mark()
        return Ticket(use, scope, now), "", False

    def ok(self, t, *, model="", resp=None, usage=None):
        """调成了 → 记 token（拿得到 usage 才记；拿不到只记次数）→ 这次记了多少 {in, hit, out, est}。
        usage 直接给也认（v0.4.0：上网查按次收费、没有 token → 给 NO_TOKENS，记 0 token，不算「拿不到 token 数」）"""
        if not isinstance(t, Ticket) or not t.open:
            return {}
        t.state = "ok"
        model = str(model or "")
        if usage is not None and fk.parse_usage(usage) is not None:
            rec = self.ledger.record(t.use, model=model, usage=usage, scope=t.scope, now=t.t)
        elif resp is None or fk.usage_of(resp) is None:
            rec = self.ledger.record(t.use, model=model, reply_text="", scope=t.scope, now=t.t)
            nd = self.d["nou"].setdefault(self.ledger.day(t.t), {})
            nd[t.use] = _int(nd.get(t.use)) + 1
            self._prune_nou()
        else:
            rec = self.ledger.record(t.use, model=model, resp=resp, scope=t.scope, now=t.t)
        if model:
            self.d["model"][t.use] = model[:60]
        self.d["brk"].pop(t.use, None)  # 调成了：连着失败清零、熔断解除
        self._mark()
        return rec

    def fail(self, t, *, why="", now=None, refund=True):
        """调了没成（超时 / 抛错 / role=err）→ 退回名额、记一次失败；连着失败 FAIL_MAX 次就熔断 → 这一下刚熔断吗。
        refund=False（v0.4.0 上网查）：请求真发出去了（超时 / 出错的那次服务商多半照样收了钱）→ 名额不退，只记失败、照样算熔断"""
        if not isinstance(t, Ticket) or not t.open:
            return False
        t.state = "fail"
        if refund:
            self._refund(t)
        self.ledger.record(t.use, ok=False, reply_text="", scope=t.scope, now=t.t)  # 只记失败数，不记 token
        now = self._t(now)
        e = self.d["brk"].get(t.use)
        if not isinstance(e, dict):
            e = self.d["brk"][t.use] = {"n": 0, "until": 0}
        e["n"] = _int(e.get("n")) + 1
        e["last"] = round(now, 3)
        e["why"] = fk.clip(why, 40) if why else ""
        tripped = False
        if e["n"] >= FAIL_MAX and float(e.get("until") or 0) <= now:
            e["until"] = round(now + COOL_SEC, 3)
            tripped = True
        self._mark()
        return tripped

    def cancel(self, t):
        """请求没真发出去 / 被取消 → 只退名额，不算失败 → 退了没有（票已经交过了 → False）"""
        if not isinstance(t, Ticket) or not t.open:
            return False
        t.state = "cancel"
        self._refund(t)
        self._mark()
        return True

    def forget_scope(self, scope):
        """删数据（忘记我 / 管理员删某个人）：这个人的每小时窗口、按人记的次数都删掉 → 删了几处"""
        scope = str(scope or "")
        if not scope:
            return 0
        n = 0
        try:
            win = self.ledger.d.get("win") or {}
            for k in [k for k in win if str(k).endswith("|" + scope)]:
                win.pop(k, None)
                n += 1
            for day in (self.ledger.d.get("days") or {}).values():
                sc = day.get("scopes") if isinstance(day, dict) else None
                if isinstance(sc, dict) and scope in sc:
                    sc.pop(scope, None)
                    n += 1
        except Exception:  # noqa: BLE001
            pass
        if n:
            self._mark()
        return n

    # ───────── 看 ─────────
    def today(self, use, now=None):
        """今天这个用途 → {calls 调成了几次（占着名额的）, fail 失败几次（退了名额的）, in / hit / out token, nou 拿不到 token 数的几次}"""
        now = self._t(now)
        b = (self.ledger.stats(now=now).get("by") or {}).get(str(use)) or {}
        out = {k: _int(b.get(k)) for k in ("calls", "fail", "in", "hit", "out")}
        out["nou"] = _int((self.d["nou"].get(self.ledger.day(now)) or {}).get(str(use)))
        return out

    def sums(self, use, days, now=None):
        """最近 days 天（含今天）这个用途的合计 → {calls, fail, in, hit, out, nou}"""
        now = self._t(now)
        lo, hi = self.ledger.day(now - (max(1, int(days)) - 1) * 86400), self.ledger.day(now)
        out = {"calls": 0, "fail": 0, "in": 0, "hit": 0, "out": 0, "nou": 0}
        for k, day in list((self.ledger.d.get("days") or {}).items()):
            if not (lo <= str(k) <= hi) or not isinstance(day, dict):
                continue
            b = (day.get("by") or {}).get(str(use)) or {}
            for f in ("calls", "fail", "in", "hit", "out"):
                out[f] += _int(b.get(f))
        for k, nd in list(self.d["nou"].items()):
            if lo <= str(k) <= hi and isinstance(nd, dict):
                out["nou"] += _int(nd.get(str(use)))
        return out

    def line(self, uses=None, limits=None, now=None):
        """指令回复（/纠错、/法庭 状态）里的一行：
        「花费（今天，只算法庭自己调的模型）：核对 3 次（上限 200）、重写 0 次（上限 30）· 约 1.2千 token（缓存 40%）」
        次数、token 用 fmt_count，上限最多 4 位数：这一行不会出现 5 位以上的数（日志兜底、隐私守护都看这个）。
        limits 里给 None 或负数 = 不限（v0.6.0）：写「（不限）」，不写「上限 0：不调」"""
        now = self._t(now)
        limits = limits or {}
        parts, tok, hit, inp, fail, nou = [], 0, 0, 0, 0, 0
        for u in list(uses or USES):
            b = self.today(u, now)
            lim = limits.get(u)
            if lim is None and not (b["calls"] or b["fail"]):
                continue
            p = f"{u} {fk.fmt_count(b['calls'])} 次"
            if lim is not None or u in limits:  # u in limits + None = 明确说「不限」（v0.6.0）；没给这一项就不写上限
                n_lim = _int(lim) if lim is not None else 0
                if lim is None or n_lim < 0:  # None / -1 及以下 = 不限
                    p += "（不限）"
                elif n_lim > 0:
                    p += f"（上限 {min(9999, n_lim)}）"
                else:
                    p += "（上限 0：不调）"
            parts.append(p)
            tok += b["in"] + b["hit"] + b["out"]
            hit += b["hit"]
            inp += b["in"] + b["hit"]
            fail += b["fail"]
            nou += b["nou"]
        if not parts:
            return "花费（今天）：还没额外调模型"
        s = "花费（今天，只算法庭自己调的模型）：" + "、".join(parts)
        if tok:
            s += f" · 约 {fk.fmt_count(tok)} token"
            if inp and hit * 100 >= inp:
                s += f"（缓存 {int(hit * 100 / inp)}%）"
        if nou:
            s += f"（{fk.fmt_count(nou)} 次拿不到 token 数，只记了次数）"
        if fail:
            s += f" · 失败 {fk.fmt_count(fail)} 次（不扣次数）"
        brk = [f"{u}（到 {self._hm(self.breaker(u, now))}）" for u in list(uses or USES) if self.breaker(u, now)]
        if brk:
            s += " · 连续失败先停着：" + "、".join(brk)
        return s

    @staticmethod
    def usd(b, prices):
        """按价格（美元 / 百万 token：miss 没命中缓存的输入、hit 命中缓存的输入、out 输出）折算 → 美元；没填价格 → None"""
        p = prices or {}
        try:
            miss, hit, out = float(p.get("miss") or 0), float(p.get("hit") or 0), float(p.get("out") or 0)
        except (TypeError, ValueError):
            return None
        if not (miss or hit or out):
            return None
        return round((b.get("in", 0) * miss + b.get("hit", 0) * hit + b.get("out", 0) * out) / 1e6, 4)

    def view(self, uses, *, prices=None, now=None):
        """花费页（统一做法四.5）要的数（批 9 画页面）：uses = {用途: {"limit": 每日上限（None = 不限）, "model": 配的模型（空 = 最近用的）,
        "chat_model": 没单独选、用的是会话的对话模型}}
        → {"day", "tz", "uses": [{use, model, chat_model, limit, today{…}, d7{…}, d30{…}, usd{today, d7, d30}, breaker_until, fails_in_row, after}],
           "today": {calls, fail, tokens, usd}, "price": prices}。只有数，没有原话、没有号码"""
        now = self._t(now)
        rows, tot = [], {"calls": 0, "fail": 0, "tokens": 0, "usd": 0.0}
        for u, cfg in (uses or {}).items():
            cfg = cfg if isinstance(cfg, dict) else {}
            td, d7, d30 = self.today(u, now), self.sums(u, 7, now), self.sums(u, 30, now)
            e = self.d["brk"].get(u) if isinstance(self.d["brk"].get(u), dict) else {}
            ud = {k: self.usd(x, prices) for k, x in (("today", td), ("d7", d7), ("d30", d30))}
            rows.append({
                "use": u,
                "model": str(cfg.get("model") or self.d["model"].get(u) or ""),
                "chat_model": bool(cfg.get("chat_model")),  # 没单独选模型 = 用的是会话的对话模型（往往最贵；体检标黄）
                "limit": cfg.get("limit"),
                "today": td,
                "d7": d7,
                "d30": d30,
                "usd": ud,
                "breaker_until": self.breaker(u, now),
                "fails_in_row": _int(e.get("n")),
                "after": AFTER.get(u, ""),
            })
            tot["calls"] += td["calls"]
            tot["fail"] += td["fail"]
            tot["tokens"] += td["in"] + td["hit"] + td["out"]
            tot["usd"] += ud["today"] or 0.0
        tot["usd"] = round(tot["usd"], 4)
        return {"day": self.day(now), "tz": clock.label(), "uses": rows, "today": tot, "price": dict(prices or {})}


__all__ = ["Spend", "SpendStop", "Ticket", "USES", "USE_CHECK", "USE_REWRITE", "USE_JUDGE", "USE_TRY", "USE_WEB", "USE_DRY", "AFTER",
           "FAIL_MAX", "COOL_SEC", "NO_TOKENS"]
