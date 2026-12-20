# -*- coding: utf-8 -*-
"""
跟 LivingMemory（下称 LM）联动：把拉黑名单、在用的教训**镜像**给它的长期记忆（不依赖 AstrBot，可以单独测）。

一条铁律：**本地存档（block.json / lessons.json）永远是唯一的真相，LM 只是镜像**。
LM 没装 / 没开 / 还没初始化 / 调超时 / 抛异常 / 返回奇怪类型 —— 任何一步都不影响法庭判案、拦人、立案。
这边所有对 LM 的调用都关在 EngineTransport 里（全是 async、每一步 asyncio.wait_for），
MemoryBridge 只跟它打交道，将来换个通道（比如 LM 公开的 memory-recall 服务）不用动桥的逻辑。

镜像什么（内容都是给模型看的中文自然语言，身份一律打码「阿*（人#9c1e）」，不带原号、不带全名）：
  名单：每个人一条。冷却中 / 永久不理 / 冷却过各写一句；到点恢复写 MM-DD HH:MM（跟法庭的钟 core/clock.py 一个时区）。
        写哪个作用域看 LM 的设置（filtering_settings.memory_scope_mode / use_session_filtering）：见下面「作用域」。
        importance 0.8。
  教训：memory.lessons 开着才镜；只镜「还在用」的（淡出了就不镜）。importance 0.7。
        范围：事 → livingmemory:global；人 → 附属人；群 → 那个群；私聊里记的 → 那个私聊。
作用域（LM 的三种模式都认，读它实例上的 config_manager.get("filtering_settings.…")，读不到当 session）：
  session：每个会话一个作用域（= unified_msg_origin）→ 名单写「案发那个会话 + 他自己的私聊」（相同只写一条）。
  global ：一条，session_id="livingmemory:global"。
  user   ：一条，session_id="livingmemory:user:<平台名小写>:<号>"；开 user_scope_ignore_platform 时去掉平台段
           （platform_type() 没给 / 空 → user 模式退回按会话写）。
  「事」的教训三种模式下都写 livingmemory:global —— 按会话隔离时 LM 的召回过滤看不到它（它自己的作用域模型，
  改不了）；view() 的 notes 里写实话。
人格（LM 默认 filtering_settings.use_persona_filtering=true，召回时按 persona_id 过滤，
  core/managers/memory_engine_recall.py:277-282 / 626）：每次 add_memory 都带 persona_id=await persona_of(案发会话)，
  同一个会话缓存 10 分钟（失败 2 分钟）；人格变了重写（进 hash）。persona_of 没给 / 抛错 / 超时 → 退回账本里上次那个
  （没有就 None），view() 的 notes 提示「这样写进去的它想不起来」。
账本（st.data["lm"]，键里只有 masker 的 u: 引用 / 教训编号，没有原号）：
  {"v":1, "items":{"b:u:xxxx":{id,ids,h,mh,s,ph,persona,t,kind,state,title,who},"l:<教训编号>":{…}},
   "dirty":[…最多 500], "fail":{key:次数}, "err":{key:最后一次为什么}, "stats":{…},
   "last","last_ok","last_err","err_at","streak","brk_until","remembered"}
  内容 / metadata / 会话位置 / 人格各算一个 hash：全一样就不动 LM；内容变了 → 删旧 + 新建（LM 的 update_memory 改内容
  是「新建一条再删旧的」、编号会变，所以内容变了不能用它）；只有 metadata 变了 → update_memory（编号不变）。
怎么知道它变了：mark_block / mark_lesson 记进 dirty（立刻同步）；另外每次 sync 都比一遍本地实际状态，
  漏了 mark 也只是晚一次同步，不会漏镜；人格缓存过期也算「该看一眼」。
账本里的编号只认「还是我们的那条」：删 / 改 / 认「还活着」之前都拿 get_memory 复核 metadata.source 和
  ref（名单）/ lid（教训）。LM 重装、换数据目录、从备份导入以后编号会从 1 重排 —— 账本里的旧编号可能已经是
  别人的记忆，那种只从账本里剔掉编号，绝不调 delete_memory / update_memory。
合并进来的（两条会话写一条、锚定已有条目）：add 之前先按固定标记 list_memories_page 认领「已经写过的同一条」
  （账本丢了、上次 add 超时但 LM 已经写进去了、add 成功后另一步失败），认到就记账、不再写第二遍。
本地名单读不出来（block.json / lessons.json 里字段坏了、存档被占着）绝不当成「名单空了」：那次不删镜像，
  拼不出来的键单独记下来跳过；教训只读（LessonStore.readonly）时连教训的镜像一起跳过。
sync 整段加锁（面板「立即同步」和后台循环会同时进来）；一次 sync 有总时限（SYNC_BUDGET），到点就停、
  剩下的留在 dirty 下次接着来。
出错：连续失败 5 次 → 暂停 10 分钟（brk_until），期间 sync 直接跳过；一次 sync 里一个键都没失败才清零。
  暂停过了、下一次 sync 成功 → status 回到 ready。
recent / view 全是打码的；整份 JSON 里搜不到 QQ 原号、群号、全名（5 位以上连续数字一律换成 #）。

召回（用户补充：「可以召回记忆，他是记忆基础建设啊」）—— 不写本地存档、不调模型、LM 不在 / 出错 / 超时一律 []：
  recall("blocks")：LM 现在还记着（status=active）的名单条目；recall("lessons")：在用的教训镜像。
  recall_person(uid)：某个人的档案（他的拉黑记录 + 关于他的教训）。
  走 LM 的 list_memories_page 按固定标记（〔法庭·拉黑记录〕/〔法庭·教训〕）列举 —— 确定性、不调 embedding；
  只留 metadata.source 是本插件、kind 对得上的；同一个人写两处会话 → 内容一样只留一条。
  翻页按 LM 给的 total / has_more 走（上限 LIST_MAX_PAGES 页），没列全时不拿截断后的数写面板的「它还记着几条」。
  唯一会写的是账本里那个给面板看的 remembered 数（create=True 的账本），block.json / lessons.json 一个字节都不动。
  老版本 LM 没有 list_memories_page：recall 直接 []，recall_person 退回 search_memories（慢一点、要 embedding）。

LM 的事实（v2.18.1，commit 8864655，到源码里核过）：
  主类 LivingMemoryPlugin（main.py:109；**没有 @register**：main.py:107-108 写明元数据在 metadata.yaml）；
  引擎 star_cls.initializer.memory_engine（main.py:129 / 224），initializer.is_initialized 是 property
  （core/plugin_initializer.py:151-154）；所有方法 async（core/managers/memory_engine_crud.py:41 /
  core/managers/memory_engine_recall.py:45 / crud.py:295 / crud.py:516）。
  它的配置在 star_cls.config_manager.get("a.b.c", default)（main.py:126 / core/base/config_manager.py:102）。
  get_memory 是 retrieve_documents 按 id 直取（queries.py:51-71 / retrieval/vector_search.py:20-56），**不过滤 status**：
  归档（archive_memories 写 metadata.status="archived" + archived_at，memory_engine_batch.py:246-253）和
  被合并掉的（metadata.superseded_by 非空，crud.py:581-612）都可能照样返回一行 —— 全量对账时按
  status=="active" 且没有 superseded_by 才算「还记着」。
  许可证 AGPL-3.0：这边不 import 它的模块、不抄它代码，只做运行时鸭子类型调用。
"""

from __future__ import annotations

import asyncio
import hashlib
import inspect
import json
import re
import time

try:  # 插件里：core 是插件包的子包；单测把 core 当顶层包导入（from core import memory），相对导入走不通 → 直接导入
    from .. import fishkit as fk
except ImportError:
    import fishkit as fk

from . import clock as ck
from .lessons import scope_of as _scope_of

PLUGIN = "astrbot_plugin_fatfish_court"
SOURCE = PLUGIN
K_LM = "lm"
VER = 1
DEFAULTS = {"enabled": True, "lessons": True, "plugin_name": "astrbot_plugin_livingmemory"}

SCAN_SEC = 600.0  # 连上以后 10 分钟内不重复扫 get_all_stars
RESCAN_SEC = 20.0  # 还没连上（missing / error）时 20 秒再认一次：AstrBot 是一个一个加载插件的，法庭排在 LivingMemory 前面，
#                   开机那一下多半认成「没装」（真机实测：按 10 分钟节流，每次启动后要等 10 分钟才连得上）
BRK_FAILS = 5  # 连续失败几次暂停
BRK_SEC = 600.0  # 暂停多久
DEBOUNCE = 3.0  # 有待同步：等 3 秒合并
TICK = 30.0  # 闲时醒来看看的间隔
FULL_SEC = 6 * 3600.0  # 每 6 小时全量对一次账
FAIL_RETRY_SEC = 60.0  # 一次 sync 里有失败：至少过这么久再试（别原地空转）
DIRTY_MAX = 500
RECENT_MAX = 12
TITLE_MAX = 60
ERR_MAX = 160
IMP_BLOCK = 0.8
IMP_LESSON = 0.7
# 一次 sync 最多干多久：键数 × 会话数 × 8 秒会慢到分钟级（面板「立即同步」会一直转圈，后台循环也卡住）
SYNC_BUDGET = 30.0
# 召回最多翻几页（100 条一页）：LM 里条目多得列不完时，别把一次面板请求拖死；超过就当「没列全」
LIST_MAX_PAGES = 40
# 每条镜像末尾挂一个固定标记：LM 自己从聊天里总结出来的东西不会有这两个字，召回时靠它列举（确定性、不调 embedding）
MARK_BLOCK = "〔法庭·拉黑记录〕"
MARK_LESSON = "〔法庭·教训〕"
# LM 的作用域字符串（core/memory_scope.py:12-14）：global / user；按会话的作用域就是 unified_msg_origin 本身。
GLOBAL_SCOPE = "livingmemory:global"
USER_SCOPE_PREFIX = "livingmemory:user:"
# 会话人格缓存：同一个会话 10 分钟内只问一次 AstrBot（拿不到 → 60 秒后再试，别把一次失败当成「这个人没人格」）
PERSONA_TTL = 600.0
PERSONA_ERR_TTL = 120.0
PERSONA_TIMEOUT = 3.0

_LONG = re.compile(r"\d{5,}")
_DIGITS = re.compile(r"\D+")
_DISPLAY = "鱼力max · 法庭"
# 兄弟插件（能不能认出来看 fk.peer；认不出就别编）：id, 简称, 公开方法, 标题, 说明, 算不算「已委托」
SIBLINGS = (
    ("aiguard", "aiguard", "is_bot", "认 AI", "问它这个人是不是别家插件调出来的机器人", False),
    ("alive", "alive", "record_usage", "活人感", "把自己额外调模型的用量交给它记账", True),
    ("seememe", "seememe", "forget_user", "认识我", "删数据的时候请它一起忘掉这个人", True),
)


# ════════════════════════════ 小工具 ════════════════════════════
def _attr(obj, name, default=None):
    """getattr 的稳妥版（属性是 property 且抛错 → default）"""
    try:
        return getattr(obj, name, default)
    except Exception:  # noqa: BLE001
        return default


def _val(v, default=None):
    """property / 方法 / 值 都取成值（LM 的 is_initialized 两版有写成 property 的、也有写成方法的）"""
    if callable(v):
        try:
            return v()
        except Exception:  # noqa: BLE001
            return default
    return default if v is None else v


def _num(v):
    """int / 数字字符串 → int；别的（None、bool、奇怪类型）→ None"""
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, int):
        return v
    if isinstance(v, float) and v == int(v):
        return int(v)
    if isinstance(v, str) and v.strip().lstrip("+-").isdigit():
        return int(v.strip())
    return None


def _digits(uid):
    """QQ 号只留数字（跟 core/block_flow.py 一样）；空 → \"\""""
    return _DIGITS.sub("", str(uid or ""))


def _binds(fn, *args, **kwargs):
    """这些参数能不能按这个函数 / 方法的签名调 → True / False / None（拿不到签名，不知道）。
    以前是「先带全套关键字调，抛 TypeError 就当老版本退回最少的写法」—— LM 内部抛的 TypeError
    （比如索引坏了）也会被误判成「老版本不认这些关键字」，再拿最少参数写一遍（重复写 / 掩盖错误）。"""
    try:
        sig = inspect.signature(fn)
    except (TypeError, ValueError):
        return None
    try:
        sig.bind(*args, **kwargs)
    except TypeError:
        return False
    return True


def _sha(text):
    return hashlib.sha1(str(text or "").encode("utf-8")).hexdigest()[:16]


def _clip(text, n=TITLE_MAX):
    s = " ".join(str(text or "").split())
    if n and len(s) > n:
        s = s[:n] + "…"
    return s


def _title(content, mark=""):
    """面板「最近镜像的条目」的标题：去掉末尾那个给召回用的固定标记，再截到 60 字"""
    s = str(content or "")
    if mark and s.endswith(mark):
        s = s[: -len(mark)].rstrip()
    return fk.clip(s, TITLE_MAX)


def _truthy(v, default=False):
    if v is None:
        return default
    if isinstance(v, bool):
        return v
    return str(v).strip().lower() in ("1", "true", "yes", "on", "开", "是")


def _valid_umo(umo):
    """像不像一个 unified_msg_origin（平台:GroupMessage/FriendMessage:会话）"""
    try:
        return str(umo or "").count(":") >= 2 and fk.parse_umo(umo)["type"] != "other"
    except Exception:  # noqa: BLE001
        return False


def _kind_of(meta):
    k = str((meta or {}).get("kind") or "")
    return k if k in ("block", "lesson") else ""


# ════════════════════════════ 通道 ════════════════════════════
class EngineTransport:
    """跟 LM 记忆引擎之间的唯一通道：直连它的记忆引擎（**内部接口、没有契约**，随时可能变）。

    所有方法 async、每步都 asyncio.wait_for；LM 那边的异常原样抛给桥，桥接住、记账、继续下一条。
    LM 公开的进程内接口只有只读的 memory-recall 服务（AstrBot ≥ 4.30.4，要管理员在它那边建授权 token），
    这一版没接 —— 所以别把这里说成「官方接口」，写「直连它的记忆引擎」。
    """

    def __init__(self, star=None, now=time.time):
        self.star = star
        self.now = now or time.time

    def set_star(self, star):
        self.star = star

    def engine(self):
        """star_cls.initializer.memory_engine，退回 star_cls.memory_engine"""
        ini = _attr(self.star, "initializer")
        return _attr(ini, "memory_engine") or _attr(self.star, "memory_engine")

    def probe(self):
        """→ {"ok": bool, "state": "ready"|"missing"|"error", "why": str}
        没实例 / 没开 / 还没初始化 → missing；初始化失败 / 拿不到引擎 / 引擎缺方法 → error。"""
        if self.star is None:
            return {"ok": False, "state": "missing", "why": "没装 LivingMemory"}
        ini = _attr(self.star, "initializer")
        failed = bool(_val(_attr(ini, "is_failed", False), False)) if ini is not None else False
        inited = _val(_attr(ini, "is_initialized", None)) if ini is not None else None
        eng = self.engine()
        if failed:
            return {
                "ok": False,
                "state": "error",
                "why": "LivingMemory 初始化失败了（多半是没配 Embedding Provider）：去它那边配好，配好以后法庭会自动连上",
            }
        if ini is not None and inited is False:
            # 引擎是异步初始化的（main.py:146-163 / core/plugin_initializer.py:151-154）：还没好就等会儿再试
            return {"ok": False, "state": "missing", "why": "LivingMemory 正在启动，还没开好"}
        if eng is None:
            return {"ok": False, "state": "error", "why": "拿不到它的记忆引擎"}
        # get_memory / update_memory 是必用的（删 / 改之前拿它复核归属、只改 metadata 时用它）；
        # LM 升级改名以后少一个，「ready」就会变成「一同步就全失败」，不如现在就说
        lack = [
            m
            for m in ("add_memory", "update_memory", "get_memory", "search_memories", "delete_memory")
            if not callable(_attr(eng, m))
        ]
        if lack:
            return {"ok": False, "state": "error", "why": "它的记忆引擎没有 " + lack[0]}
        return {"ok": True, "state": "ready", "why": ""}

    async def _do(self, name, args, kwargs, timeout):
        eng = self.engine()
        fn = _attr(eng, name)
        if not callable(fn):
            raise RuntimeError("记忆引擎没有 " + name)
        r = fn(*args, **kwargs)
        if inspect.isawaitable(r):
            return await asyncio.wait_for(r, float(timeout or 8.0))
        return r  # 同步实现 / 奇怪返回值：原样交回去，由上层判类型

    async def add(self, content, session_id=None, persona_id=None, importance=0.5, metadata=None, timeout=8.0):
        """新建一条 → 记忆编号。空内容 LM 抛 ValueError、索引没好抛 RuntimeError。
        persona_id 别给 None 了事：LM 默认按人格隔离召回（filtering_settings.use_persona_filtering=true），
        写进去时没带人格，它按会话召回时就把这条过滤掉了（core/managers/memory_engine_recall.py:278-282）。"""
        kw = {
            "session_id": session_id,
            "persona_id": (str(persona_id) if persona_id else None),
            "importance": float(importance),
            "metadata": dict(metadata or {}),
        }
        fn = _attr(self.engine(), "add_memory")
        if not callable(fn):
            raise RuntimeError("记忆引擎没有 add_memory")
        fits = _binds(fn, str(content), **kw)
        if fits is False:  # 签名说这些关键字绑不上（老版本 LM）：直接退回最少的写法
            kw = {"session_id": session_id}
        try:
            r = await self._do("add_memory", (str(content),), kw, timeout)
        except TypeError:
            if fits is not None:  # 签名能绑 → 这个 TypeError 是 LM 内部抛的，别当「老版本」再写一遍
                raise
            r = await self._do("add_memory", (str(content),), {"session_id": session_id}, timeout)
        mid = _num(r)
        if mid is None:
            raise RuntimeError("add_memory 没返回记忆编号（%s）" % type(r).__name__)
        return int(mid)

    async def replace_meta(self, mid, metadata, timeout=8.0):
        """只改 metadata / importance（编号不变）。**内容变了别用这个**（LM 会新建一条再删旧的、编号变）
        LM 的签名是 update_memory(memory_id, updates)（core/managers/memory_engine_crud.py:295）—— updates 传位置参数。
        → 它说没改成（False / 奇怪返回值）就返回 False：调用方（桥）据此重试或者删旧 + 新建，不能当成功记账。"""
        r = await self._do("update_memory", (int(mid), {"metadata": dict(metadata or {})}), {}, timeout)
        return r is True or (isinstance(r, int) and not isinstance(r, bool) and r == 1)

    async def remove(self, mid, timeout=8.0):
        """删一条 → LM 说删掉了没有。False 可能是「早就没了」，也可能是「索引没开、没删掉」：
        桥会再 get_memory 复核（None 才算删掉，还在就报错重试），别把 False 一律当成功。"""
        r = await self._do("delete_memory", (int(mid),), {}, timeout)
        return r is True or (isinstance(r, int) and not isinstance(r, bool) and r == 1)

    async def get(self, mid, timeout=8.0):
        """查一条 → LM 的 {"id","text","metadata"} / None（没了）。奇怪类型 → 当不存在。"""
        r = await self._do("get_memory", (int(mid),), {}, timeout)
        return r if isinstance(r, dict) else None

    async def search(self, query, k=5, session_id=None, timeout=8.0):
        """→ list（LM 的 HybridResult 或 dict）；奇怪类型 → []"""
        kw = {"k": int(k or 5), "session_id": session_id, "persona_id": None}
        fn = _attr(self.engine(), "search_memories")
        if not callable(fn):
            raise RuntimeError("记忆引擎没有 search_memories")
        fits = _binds(fn, str(query), **kw)
        args = (str(query),)
        if fits is False:  # 老版本：只有 search_memories(query, k)
            args, kw = (str(query), int(k or 5)), {}
        try:
            r = await self._do("search_memories", args, kw, timeout)
        except TypeError:
            if fits is not None:
                raise
            r = await self._do("search_memories", (str(query), int(k or 5)), {}, timeout)
        if isinstance(r, (list, tuple)):
            return list(r)
        if r is None:
            return []
        if isinstance(r, dict) and isinstance(r.get("results"), list):
            return list(r["results"])
        raise RuntimeError("search_memories 返回了奇怪的东西（%s）" % type(r).__name__)

    def has_list(self):
        """老版本 LM 可能没有 list_memories_page（core/managers/memory_engine_queries.py:115）"""
        return callable(_attr(self.engine(), "list_memories_page", None))

    async def list_page(self, keyword="", status="active", session_id=None, page=1, page_size=100, timeout=5.0):
        """列举（确定性、不调 embedding）：→ {"items":[{id,text,metadata(dict)}], "has_more": bool, "total": int|None}
        LM 这个接口的 metadata 是数据库里的原始值（可能是 JSON 字符串），这里统一解析成 dict；
        session_id=None = 不限会话；status="active" 只算还在的（archived / deleted 不算）。
        total 是 LM 那一侧一共多少条（queries.py:115-291）：翻页时用它判断是不是真列完了。"""
        kw = {
            "session_id": session_id,
            "persona_id": None,
            "keyword": str(keyword or ""),
            "status": str(status or "all"),
            "page": int(page or 1),
            "page_size": int(page_size or 100),
        }
        r = await self._do("list_memories_page", (), kw, timeout)
        if not isinstance(r, dict):
            return {"items": [], "has_more": False, "total": None}
        items = []
        for row in list(r.get("items") or []):
            if not isinstance(row, dict):
                continue
            meta = row.get("metadata")
            if isinstance(meta, str):
                try:
                    meta = json.loads(meta)
                except ValueError:
                    meta = {}
            if not isinstance(meta, dict):
                meta = {}
            items.append(
                {
                    "id": _num(row.get("id")) or 0,
                    "text": str(row.get("text") or ""),
                    "metadata": meta,
                }
            )
        return {"items": items, "has_more": bool(r.get("has_more")), "total": _num(r.get("total"))}


# ════════════════════════════ 桥 ════════════════════════════
class MemoryBridge:
    """把名单 / 教训镜像给 LivingMemory；LM 出任何问题都不影响法庭（只影响镜像这一层）。

    store = core.block_store.BlockStore、lessons = core.lessons.LessonStore、
    masker = fishkit.Masker、st = fishkit.JsonStore（账本在 st.data["lm"]）、
    cfg(k) 读本插件配置（memory.enabled / memory.lessons / memory.plugin_name，带点号）、
    umo_private(uid) / umo_group(gid) 拼 unified_msg_origin，mask_text(s) 给自由文字打码。
    persona_of(umo)（async，可选）：这个会话现在的会话人格（LM 的 persona_id）；不给 / 出错 → None。
    platform_type()（同步，可选）：平台类型名（「aiocqhttp」这种，LM 的 user 作用域要它）。
    """

    def __init__(
        self,
        *,
        context,
        store,
        lessons,
        masker,
        st,
        cfg,
        log=None,
        now=time.time,
        umo_private,
        umo_group,
        mask_text,
        clock_label=None,
        persona_of=None,
        platform_type=None,
    ):
        self.context = context
        self.store = store
        self.lessons = lessons
        self.masker = masker
        self.st = st
        self._cfg = cfg
        self.log = log
        self.now = now or time.time
        self._umo_private = umo_private
        self._umo_group = umo_group
        self._mask_text = mask_text
        self._clock_label = clock_label
        self._persona_of = persona_of
        self._platform_type = platform_type

        self._transport = EngineTransport(None, now=self.now)
        self._star = None
        self._md = None
        self._status = ""
        self._why = ""
        self._ver = ""
        self._scanned_at = 0.0
        self._wake = None
        self._closed = False
        self._next_sync_at = 0.0
        self._lock = None  # 惰性建 asyncio.Lock（建桥时可能还没有事件循环）：sync 整段在锁里
        self._claim_rows = None  # 一次 sync 里「LM 里已经有的我们的镜像」缓存（认领同一条时复用，别每条都翻一遍）
        self._recall_partial = False  # 最近一次召回是不是没列全（LM 里条目多到翻页上限）
        self._personas = {}  # umo → (人格 / None, 什么时候问的, 问到了没有)
        self._persona_missing_at = 0.0  # 最近一次没拿到会话语人格的时间（view 的 notes 用）

    # ───────── 配置 / 账本 ─────────
    def _cfg_get(self, key, default=None):
        try:
            v = self._cfg(key)
        except Exception:  # noqa: BLE001
            v = None
        return default if v is None else v

    @property
    def enabled(self):
        return _truthy(self._cfg_get("memory.enabled", DEFAULTS["enabled"]), True)

    @property
    def lessons_on(self):
        return _truthy(self._cfg_get("memory.lessons", DEFAULTS["lessons"]), True)

    @property
    def plugin_name(self):
        s = str(self._cfg_get("memory.plugin_name", DEFAULTS["plugin_name"]) or "").strip()
        return s or DEFAULTS["plugin_name"]

    def _ledger(self, create=False):
        """st.data["lm"]（结构见模块开头）。create=False 时只读、不改任何东西（view 用）：
        以前这里会给已经存在的账本补 items / dirty / fail… 的默认键，读一遍就偷偷改了存档。"""
        data = _attr(self.st, "data", None)
        if not isinstance(data, dict):
            return None
        lg = data.get(K_LM)
        if not isinstance(lg, dict):
            if not create:
                return None
            lg = {}
            data[K_LM] = lg
        if not create:
            return lg
        if not isinstance(lg.get("items"), dict):
            lg["items"] = {}
        if not isinstance(lg.get("dirty"), list):
            lg["dirty"] = []
        if not isinstance(lg.get("fail"), dict):
            lg["fail"] = {}
        if not isinstance(lg.get("err"), dict):
            lg["err"] = {}
        if not isinstance(lg.get("stats"), dict):
            lg["stats"] = {}
        lg.setdefault("v", VER)
        return lg

    def _mark(self):
        try:
            self.st.mark()
        except Exception:  # noqa: BLE001
            pass

    def _add_dirty(self, key):
        if not self.enabled:  # 关着：什么都不记（LM 那边一个字节都不动；重新打开以后靠本地 diff 补上）
            return
        lg = self._ledger(create=True)
        if lg is None:
            return
        ds = lg["dirty"]
        if key in ds:
            ds.remove(key)
        ds.append(key)
        if len(ds) > DIRTY_MAX:
            del ds[: len(ds) - DIRTY_MAX]
        self._mark()
        if self._wake is not None:
            try:
                self._wake.set()
            except Exception:  # noqa: BLE001
                pass

    def _log(self, level, text):
        fn = self.log
        if not fn:
            return
        # 日志里也可能有异常自带的原文（LM 的报错里经常带会话 id / 原号）：跟面板一样先打码再输出
        msg = ("[记忆联动] " + self._mt(text))[:300]
        try:
            fn(msg)
        except TypeError:
            try:
                fn(level, self._mt(text)[:300])
            except Exception:  # noqa: BLE001
                pass
        except Exception:  # noqa: BLE001
            pass

    # ───────── 认 LM ─────────
    @staticmethod
    def _norm(s):
        return re.sub(r"[^a-z0-9\u4e00-\u9fff]", "", str(s or "").lower())

    def _looks_like_lm(self, md):
        """LM 没有 @register：认 metadata 的 name / display_name / plugin_id / root_dir_name / module_path"""
        needles = ("livingmemory", "astrbotpluginlivingmemory")
        for field in ("name", "display_name", "root_dir_name", "module_path", "plugin_id"):
            v = self._norm(_attr(md, field, ""))
            if v and any(n in v for n in needles):
                return True
        return False

    def _find_star(self):
        ctx = self.context
        names = ["LivingMemory", self.plugin_name, "astrbot_plugin_livingmemory"]
        for n in names:
            if not n:
                continue
            try:
                md = ctx.get_registered_star(n)
            except Exception:  # noqa: BLE001
                md = None
            if md is not None and (self._looks_like_lm(md) or self._norm(n) == self._norm(_attr(md, "name", ""))):
                return md
        try:
            stars = ctx.get_all_stars() or []
        except Exception:  # noqa: BLE001
            return None
        for md in stars:
            if self._looks_like_lm(md):
                return md
        return None

    def refresh(self) -> str:
        """重新认 LM → "off" / "missing" / "ready" / "error"（连上以后 10 分钟内不重复扫 get_all_stars；还没连上 20 秒再认一次）"""
        if not self.enabled:
            self._set("off", "配置里关着", "")
            return "off"
        now = float(self.now())
        gap = SCAN_SEC if self._status == "ready" else RESCAN_SEC
        if self._scanned_at and now - self._scanned_at < gap:
            # 节流中：直接按现在的状态回（别调 status()：它对 missing / error 会再调 refresh()，就套娃了）
            if self._status == "ready":
                return "error" if self._paused() else "ready"
            return self._status or "missing"
        self._scanned_at = now
        md = self._find_star()
        if md is None:
            self._set("missing", "没装 LivingMemory（装上并在它那边配好模型，法庭会自动认出来）", "")
            return "missing"
        self._md = md
        self._ver = str(_attr(md, "version", "") or "")
        if _attr(md, "activated", True) is False:
            self._set("missing", "LivingMemory 没开（插件卡片上的开关）", self._ver)
            return "missing"
        star = _attr(md, "star_cls", None)
        if star is None:
            self._set("missing", "LivingMemory 没开 / 还没加载好", self._ver)
            return "missing"
        self._star = star
        self._transport.set_star(star)
        info = self._transport.probe()
        if info.get("ok"):
            self._set("ready", "", self._ver)
        else:
            self._set(str(info.get("state") or "error"), str(info.get("why") or ""), self._ver)
        return self._status

    def _set(self, status, why, ver):
        st = status if status in ("off", "missing", "ready", "error") else "missing"
        if st == "off":
            # 关掉再打开：节流的时间戳要清掉，不然 refresh() 十分钟内直接返回旧的 off
            self._scanned_at = 0.0
        self._status = st
        self._why = str(why or "")
        if st == "ready" and ver:
            self._ver = ver
        if st != "ready":
            self._star = None
            self._transport.set_star(None)
            # LM 被卸载 / 停用 / 初始化失败：面板别再报它的版本（plugin 那一栏跟着变空）
            self._md = None
            self._ver = ""

    def _paused(self, now=None):
        lg = self._ledger()
        if not lg:
            return 0.0
        try:
            brk = float(lg.get("brk_until") or 0)
        except (TypeError, ValueError):
            return 0.0
        now = float(self.now() if now is None else now)
        return brk if brk > now else 0.0

    def status(self) -> str:
        """"off"（配置关了）/ "missing"（没装 / 没开 / 还没初始化）/ "ready" / "error"（引擎拿不到 / 初始化失败 / 暂停中）"""
        if not self.enabled:
            return "off"
        if not self._status or self._status == "off":
            # 还没认过 / 刚被关过又打开：重新认一次（_set("off") 已经把扫描节流的时间戳清了）
            self.refresh()
        elif self._status in ("missing", "error"):
            # 还没连上：每次问都试着再认（refresh 自己按 RESCAN_SEC 节流）—— LM 排在法庭后面刚加载好、或者刚配好模型，
            # 面板刷新一下、后台循环转一圈就该看到，不用等 10 分钟
            self.refresh()
        if self._status == "ready" and self._paused():
            return "error"
        return self._status or "missing"

    def _status_text(self, status=None):
        st = self.status() if status is None else status
        if st == "off":
            return "配置里关着，不往外同步"
        if st == "missing":
            return self._why or "没装 LivingMemory"
        if st == "error":
            brk = self._paused()
            if brk:
                return f"连续失败，先停到 {_md(brk)}（{self._tz_label()}）"
            lg = self._ledger()
            err = str((lg or {}).get("last_err") or "")
            return err or self._why or "LivingMemory 出错了"
        v = f" {self._ver}" if self._ver else ""
        return "已连上 LivingMemory" + v

    # ───────── 时间显示 ─────────
    def _tz_label(self):
        cl = self._clock_label
        try:
            if callable(cl):
                s = cl()
            elif cl:
                s = cl
            else:
                s = ""
        except Exception:  # noqa: BLE001
            s = ""
        if s:
            return str(s)
        try:
            return ck.label_time()
        except Exception:  # noqa: BLE001
            return "本机时间"

    def _when(self, t):
        try:
            return ck.fmt("%m-%d %H:%M", float(t or 0)) if t else ""
        except Exception:  # noqa: BLE001
            return ""

    # ───────── 打码 ─────────
    def _mt(self, text):
        """自由文字过 mask_text（BE-INT 传 main 的 _mtext，名字 / 长数字都换成 #）+ 兜底把 5 位以上数字换掉"""
        s = str(text or "")
        fn = self._mask_text
        if callable(fn):
            try:
                s = str(fn(s) or "")
            except Exception:  # noqa: BLE001
                s = str(text or "")
        return _LONG.sub("#", s)

    def _person_name(self, name, uid):
        """名片 → 能放进镜像的：没名片 / 名字就是一串数字 / 名字就是号 → ""（不把原号写进去）"""
        n = " ".join(str(name or "").split())
        if not n or n == str(uid or "") or _LONG.fullmatch(n) or n.isdigit():
            return ""
        return n

    def _who(self, name, uid):
        """「阿*（人#9c1e）」/「人#9c1e」"""
        try:
            return self.masker.who(self._person_name(name, uid), uid)
        except Exception:  # noqa: BLE001
            return "人#?"

    def _priv(self, uid):
        try:
            u = self._umo_private(str(uid or ""))
        except Exception:  # noqa: BLE001
            u = ""
        return u if _valid_umo(u) else ""

    def _grp(self, gid):
        try:
            u = self._umo_group(str(gid or ""))
        except Exception:  # noqa: BLE001
            u = ""
        return u if _valid_umo(u) else ""

    # ───────── LM 的配置（作用域 / 人格）─────────
    def _lm_conf(self, key, default=None):
        """LM 实例上的配置：star_cls.config_manager.get("a.b.c", default)（main.py:126 / core/base/config_manager.py:102）。
        拿不到（没连上 / 老版本 / 抛错）→ default（调用方给的就是 LM 自己的默认值）。"""
        cm = _attr(self._star, "config_manager", None)
        fn = _attr(cm, "get", None)
        if not callable(fn):
            return default
        try:
            v = fn(key, default)
        except Exception:  # noqa: BLE001
            return default
        return default if v is None else v

    def _use_persona(self):
        """LM 默认按人格隔离召回（_conf_schema.json:514-518、memory_scope_mode:526、user_scope_ignore_platform:556）；关着时人格写错也不影响召回"""
        return _truthy(self._lm_conf("filtering_settings.use_persona_filtering", True), True)

    def _scope_info(self):
        """→ (mode, ignore_platform)。mode = "session" / "global" / "user"。
        LM 的 memory_scope_mode（legacy 默认）+ use_session_filtering（默认 true）：
          legacy + use_session → session；legacy + 不按会话 → global；session / global / user 照写。
        配置读不到 → session（拿 LM 的默认值）。"""
        mode = str(self._lm_conf("filtering_settings.memory_scope_mode", "legacy") or "legacy").strip().lower()
        ignore = _truthy(self._lm_conf("filtering_settings.user_scope_ignore_platform", False), False)
        if mode in ("global", "user", "session"):
            return mode, ignore
        use_session = _truthy(self._lm_conf("filtering_settings.use_session_filtering", True), True)
        return ("session" if use_session else "global"), ignore

    def _platform_name(self):
        """平台类型名（LM 的 user 作用域要「aiocqhttp」这种，不是平台实例 id）；没给 / 不像 → \"\""""
        fn = self._platform_type
        if not callable(fn):
            return ""
        try:
            s = str(fn() or "").strip().lower()
        except Exception:  # noqa: BLE001
            return ""
        return s if s and ":" not in s and "\n" not in s else ""

    def _user_scope(self, uid, ignore, plat=""):
        """livingmemory:user:<平台>:<号>；开了 user_scope_ignore_platform → livingmemory:user:<号>（core/memory_scope.py:553-577）"""
        uid = _digits(uid)
        if not uid:
            return ""
        if ignore:
            return USER_SCOPE_PREFIX + uid
        plat = plat or self._platform_name()
        return (USER_SCOPE_PREFIX + plat + ":" + uid) if plat else ""

    def _scope_text(self, mode, ignore):
        """面板上「写哪个作用域」那一句人话"""
        if mode == "global":
            return "全局：所有条目都写在 " + GLOBAL_SCOPE
        if mode == "user":
            plat = "" if ignore else (self._platform_name() or "?")
            if not plat and not ignore:
                return "按人：没拿到平台类型，退回按会话写"
            return "按人：写在 " + (
                USER_SCOPE_PREFIX + "<号>" if ignore else USER_SCOPE_PREFIX + plat + ":<号>"
            )
        return (
            "按会话（LivingMemory 的默认设置）：名单写在案发那个会话和他自己的私聊"
            "（既没有案发会话、也拿不到他私聊的那种，写在 " + GLOBAL_SCOPE + "）"
        )

    def _adapter_of(self, sess):
        """这条镜像的 adapter_id（LM 的归属判定用，filtering_settings.shared_adapter_ids）。
        按会话写的条目不用我们给：LM 自己从 session_id 的第一段推（infer_adapter_id，memory_scope.py:89-116），
        我们瞎写反而可能跟它那边的实例 id 对不上、让人家看不见。只有 global / 按人的作用域推不出来（第一段是
        livingmemory）→ 用平台类型补上；平台类型也拿不到 → 空（view 的 notes 会说一句）。"""
        for sid in list(sess or []):
            if not str(sid or "").startswith("livingmemory"):
                return ""
        return self._platform_name()

    def _persona_fresh(self, umo):
        """这个会话语人格的缓存还新鲜吗（has_work 用它判断「该去看一眼了」，不用 await）"""
        c = self._personas.get(str(umo or ""))
        if not c:
            return False
        _, at, ok = c
        return (float(self.now()) - float(at)) < (PERSONA_TTL if ok else PERSONA_ERR_TTL)

    def _persona_cached(self, umo):
        c = self._personas.get(str(umo or ""))
        return c[0] if c else None

    async def _persona(self, umo, timeout=None):
        """await persona_of(umo) → 人格 / None；同一个会话 10 分钟（失败 2 分钟）只问一次"""
        return await self._persona_ask(umo, float(timeout or PERSONA_TIMEOUT))

    async def _persona_ask(self, umo, timeout):
        if not self._persona_of:
            return None
        k = str(umo or "")
        c = self._personas.get(k)
        if c and (float(self.now()) - float(c[1])) < (PERSONA_TTL if c[2] else PERSONA_ERR_TTL):
            return c[0]
        val, ok = None, False
        prev_ok = c[2] if c else None
        try:
            r = self._persona_of(k)
            if inspect.isawaitable(r):
                r = await asyncio.wait_for(r, float(timeout or PERSONA_TIMEOUT))
            s = str(r).strip() if r is not None else ""
            if s in ("[%None]", "None", "null", "无", "默认"):
                s = ""
            val, ok = (s or None), True
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001
            if prev_ok is not False:  # 只在「从好变坏」时记一行（一直拿不到别刷日志，面板 notes 里有）
                self._log("debug", "拿会话人格出错：%r" % (e,))
        if val is None:
            self._persona_missing_at = float(self.now())
        else:
            self._persona_missing_at = 0.0
        self._personas[k] = (val, float(self.now()), ok)
        return val

    async def _persona_for(self, lg, key, umo):
        """这次该用哪个人格：拿不到就沿用账本里上次那个（别因为一次超时把它冲成 None，那样 LM 就再也想不起来了）"""
        p = await self._persona(umo)
        if p:
            return p
        old = (lg.get("items") or {}).get(key) if isinstance(lg, dict) else None
        return str((old or {}).get("persona") or "") or None

    # ───────── 待同步 ─────────
    def mark_block(self, uid) -> None:
        """这个人的名单状态变了（立案 / 判冷却 / 判删除 / 撤销 / 清掉冷却过 / 删数据）→ 记进待同步"""
        uid = _digits(uid)
        if not uid:
            return
        try:
            ref = self.masker.key("u", uid)
        except Exception:  # noqa: BLE001
            return
        self._add_dirty("b:" + ref)

    def mark_lesson(self, lid) -> None:
        lid = str(lid or "").strip()
        if not lid:
            return
        self._add_dirty("l:" + lid)

    def forget_user(self, uid) -> None:
        """忘掉一个人：名单那条、以及关于他的教训的镜像全部删掉（同步里真删）；顺手请「认识我」也忘掉他。
        本地数据由调用方（main._forget）删；这里只管 LM 里的镜像。"""
        uid = _digits(uid)
        if not uid:
            return
        try:
            ref = self.masker.key("u", uid)
        except Exception:  # noqa: BLE001
            return
        lg = self._ledger(create=True) if self.enabled else None
        if lg is not None:
            keys = ["b:" + ref]
            keys += [k for k, v in list(lg["items"].items()) if isinstance(v, dict) and v.get("ref") == ref]
            for k in keys:
                it = lg["items"].get(k)
                if isinstance(it, dict):
                    it["drop"] = True
                self._add_dirty(k)
        try:  # 兄弟插件「认识我」：它有自己的公开方法 forget_user；没装 / 没开 / 方法不对 → 什么都不做
            fk.peer_call(self.context, "seememe", "forget_user", uid, default=None)
        except Exception:  # noqa: BLE001
            pass

    def _store_ok(self):
        fn = _attr(self.store, "ok", None)
        if not callable(fn):
            return True
        try:
            return bool(fn())
        except Exception:  # noqa: BLE001
            return False

    def _lessons_ok(self):
        """教训名单这次可不可信：存档被占着读不了（LessonStore.readonly=True，lessons 被清空）→ 不可信。
        这时候 lessons 列表是空的，但那是「读不出来」不是「本地全删了」—— 不能拿它去删 LM 里的镜像。"""
        if _attr(self.lessons, "readonly", False):
            return False
        return isinstance(_attr(self.lessons, "lessons", None), list)

    # ───────── 本地想要的样子 ─────────
    def _desired(self):
        """本地实际状态 → (want, bad, err)
        want = {账本键: {kind, content, meta, sess, ref, lid, state, who, title, importance}}；
        bad  = 这次读不出来 / 拼不出来、**不能**当成「本地没了」的键（sync 一律跳过，不删镜像）；
        err  = 本地名单整体读不出来（block.json 里字段坏到 cool_list 都抛）→ sync 报错、这次不动 LM。
        以前这里把异常吞成空名单：一次读取失败就把所有人的镜像删光。"""
        want, bad, err = {}, set(), ""
        if not self.enabled:
            return want, bad, err
        now = float(self.now())
        items = (self._ledger() or {}).get("items") or {}
        blocked, cool, cooled = {}, {}, {}
        names_ok = self._store_ok()
        if names_ok:
            try:
                blocked = self.store.blocked_list() or {}
                cool = self.store.cool_list(now) or {}
                cooled = self.store.cooled_list(now) or {}
            except Exception as e:  # noqa: BLE001
                names_ok = False
                self._log("debug", "读名单出错：%r" % (e,))
        if not names_ok:
            # 名单读不出来：账本里所有名单键都当「不知道」，这次一条名单镜像都不动
            for k in items:
                if str(k).startswith("b:"):
                    bad.add(k)
            err = "拉黑庭的名单这次读不出来：先不动 LivingMemory 里的镜像"
            blocked, cool, cooled = {}, {}, {}
        # 「冷却过」已经过期的（cooled_days 天没再犯）本地当没有（cooled_of 返回 None），这里也别写成「再被立案二审」
        cooled = {u: e for u, e in cooled.items() if not (isinstance(e, dict) and e.get("expired"))}
        uids = []
        for m in (blocked, cool, cooled):
            for u in list(m.keys()):
                u = str(u or "")
                if u and u not in uids:
                    uids.append(u)
        for uid in uids:
            try:
                ref = self.masker.key("u", uid)
            except Exception:  # noqa: BLE001
                ref = ""
            try:
                item = self._block_item(uid, blocked, cool, cooled)
            except Exception as e:  # noqa: BLE001
                self._log("debug", "拼名单镜像出错：%r" % (e,))
                if ref:
                    bad.add("b:" + ref)  # 这一条拼不出来 ≠ 本地没有他
                continue
            if item:
                want[item["key"]] = item
        if self.lessons_on:
            if not self._lessons_ok():
                # 教训存档临时读不了：镜像一条都不删（教训列表是空的，但不是「本地没了」）
                for k in items:
                    if str(k).startswith("l:"):
                        bad.add(k)
            else:
                for x in list(_attr(self.lessons, "lessons", None) or []):
                    if not isinstance(x, dict):
                        continue
                    lid = str(x.get("id") or "").strip()
                    try:
                        item = self._lesson_item(x, now)
                    except Exception as e:  # noqa: BLE001
                        self._log("debug", "拼教训镜像出错：%r" % (e,))
                        if lid:
                            bad.add("l:" + lid)
                        continue
                    if item:
                        want[item["key"]] = item
        return want, bad, err

    def _block_item(self, uid, blocked, cool, cooled):
        b = blocked.get(uid)
        c = cool.get(uid)
        d = cooled.get(uid)
        states = []
        if isinstance(b, dict):
            states.append("blocked")
        if isinstance(c, dict):
            states.append("cool")
        if isinstance(d, dict):
            states.append("cooled")
        if not states:
            return None
        try:
            ref = self.masker.key("u", uid)
        except Exception:  # noqa: BLE001
            return None
        name, why = "", ""
        for e in (b, c, d):
            if isinstance(e, dict):
                if not name:
                    name = str(e.get("name") or "")
                if not why:
                    why = str(e.get("why") or "")
        who = self._who(name, uid)
        why_t = self._mt(_clip(why, 60)) if why and why != "（删数据时抹掉了）" else ""
        tz = self._tz_label()
        body = []
        state_bits = []
        if "blocked" in states:
            state_bits.append("blocked")
            body.append(
                "判了「永久不理」"
                + ("（原因：" + why_t + "）" if why_t else "")
                + "，法庭以后不再理他（永久不理），只有管理员撤销才恢复"
            )
        if "cool" in states:
            state_bits.append("cool")
            until = 0.0
            try:
                until = float(c.get("until") or 0)
            except (TypeError, ValueError):
                until = 0.0
            at = self._when(until)
            body.append(
                "判了冷却"
                + ("（原因：" + why_t + "）" if why_t else "")
                + (f"，到 {at}（{tz}）到点自动恢复" if at else "，到点自动恢复")
                + "，到点前他冲机器人说的话会被当成证据"
            )
        if "cooled" in states:
            state_bits.append("cooled")
            body.append("冷却过：再被立案直接二审（只判删除 / 保留）")
        content = f"{who} 在拉黑庭：" + "；".join(body) + "。" + MARK_BLOCK

        sess = []
        conv = ""
        case_id = ""
        for e in (b, c):
            if isinstance(e, dict) and e.get("conv"):
                conv = str(e.get("conv"))
                break
        for e in (b, c, d):
            if isinstance(e, dict) and e.get("case"):
                case_id = str(e.get("case"))
                break
        priv = self._priv(uid)
        mode, ignore = self._scope_info()
        if mode == "global":
            sess = [GLOBAL_SCOPE]
        elif mode == "user":
            u = self._user_scope(uid, ignore)
            sess = [u] if u else self._session_sess(conv, priv)
        else:
            sess = self._session_sess(conv, priv)
        # 人格按「案发那个会话」取（global / user 作用域也这样：LM 按会话算人格，作用域再换）
        persona_umo = conv if _valid_umo(conv) else (priv or "")

        meta = {"source": SOURCE, "kind": "block", "ref": ref, "state": "+".join(state_bits)}
        adapter = self._adapter_of(sess)
        if adapter:
            meta["adapter_id"] = adapter
        if case_id:
            meta["case"] = case_id[:24]
        if why_t:
            meta["why"] = why_t[:60]
        try:
            meta["t0"] = int(float((b or c or d or {}).get("t") or 0))
        except (TypeError, ValueError):
            pass
        if "cool" in states:
            try:
                meta["until"] = int(float(c.get("until") or 0))
            except (TypeError, ValueError):
                pass
        return {
            "key": "b:" + ref,
            "kind": "block",
            "content": content,
            "meta": meta,
            "sess": sess,
            "persona_umo": persona_umo,
            "ref": ref,
            "lid": "",
            "state": "+".join(state_bits),
            "who": who,
            "title": _title(content, MARK_BLOCK),
            "importance": IMP_BLOCK,
        }

    def _session_sess(self, conv, priv):
        """按会话模式：案发那个会话 + 他自己的私聊（相同只留一条）；都没有 → 全局"""
        out = []
        if _valid_umo(conv):
            out.append(conv)
        if priv and priv not in out:
            out.append(priv)
        return out or [GLOBAL_SCOPE]

    def _lesson_sessions(self, x, sc):
        """教训写哪个作用域：
        事 → livingmemory:global（三种模式都一样：LM 按会话隔离时它想不起来，这是它的作用域模型）；
        人 → 附属人；群 → 那个群；私聊里记的 → 那个私聊（三种模式各自换算）。"""
        conv = str(x.get("conv") or "")
        about = _digits(x.get("about_uid"))
        owner = _digits(x.get("uid"))
        mode, ignore = self._scope_info()
        if sc == "事" or mode == "global":
            return [GLOBAL_SCOPE]
        if mode == "user":
            u = self._user_scope(about if (sc == "人" and about) else owner, ignore)
            if u:
                return [u]
            # 没平台 / 没人 → 退回按会话
        if sc == "人" and about:
            p = self._priv(about)
            if p:
                return [p]
        if sc == "群":
            try:
                gid = fk.parse_umo(conv)["group_id"] if conv else ""
            except Exception:  # noqa: BLE001
                gid = ""
            if gid:
                g = self._grp(gid)
                if g:
                    return [g]
            if _valid_umo(conv):
                return [conv]
            return [GLOBAL_SCOPE]
        if conv:
            try:
                if fk.parse_umo(conv)["type"] == "private":
                    return [conv]
            except Exception:  # noqa: BLE001
                pass
        return [GLOBAL_SCOPE]

    def _lesson_item(self, x, now):
        lid = str(x.get("id") or "").strip()
        if not lid:
            return None
        try:
            if self.lessons.faded(x, now):
                return None
        except Exception:  # noqa: BLE001
            pass
        sc = _scope_of(x) or "事"
        kind = str(x.get("kind") or "事实")
        uid = _digits(x.get("uid"))
        about = _digits(x.get("about_uid"))
        name = self._person_name(x.get("name"), uid)
        who = self._who(x.get("about_name") if about else name, about or uid)
        if not about and not uid:
            who = ""
        when_t = self._mt(_clip(x.get("when"), 80))
        wrong_t = self._mt(_clip(x.get("wrong"), 80))
        right_t = self._mt(_clip(x.get("right"), 80))
        basis_t = self._mt(_clip(x.get("basis"), 80))
        topic_t = self._mt(_clip(x.get("topic"), 40))
        if kind == "格式":
            # 格式教训也带上「关于谁」：「人#编码」要出现在正文里，recall_person 才列得到它
            # （列举是按关键词「人#编码」过滤的，不调 embedding；以前格式教训正文里没有身份，召回来就少一条）
            content = (("关于" + who + "的") if who else "") + "纠错庭的格式教训：" + (when_t + "；" if when_t else "")
            content += f"正确的是「{right_t}」" if right_t else "照着它要的格式回"
            if basis_t:
                content += "；依据：" + basis_t
        else:
            # 关于谁的教训把身份写进去：召回某个人时靠「人#编码」这个关键词列举（不用 embedding）
            head = ("关于" + who + "的") if about and who else ((who + " 指出过的") if who else "")
            content = f"{head}纠错庭教训（{sc}）："
            content += (when_t + "。") if when_t else ""
            if wrong_t:
                content += f"它说错了「{wrong_t}」，正确的是「{right_t}」"
            else:
                content += f"正确的是「{right_t}」"
            if basis_t:
                content += "；依据：" + basis_t
            if topic_t:
                content += "；聊到「" + topic_t + "」时用"
        content += "。" + MARK_LESSON
        ref = ""
        try:
            if about:
                ref = self.masker.key("u", about)
            elif uid:
                ref = self.masker.key("u", uid)
        except Exception:  # noqa: BLE001
            ref = ""
        meta = {"source": SOURCE, "kind": "lesson", "ref": ref, "lid": lid, "state": sc}
        sess = self._lesson_sessions(x, sc)
        adapter = self._adapter_of(sess)
        if adapter:
            meta["adapter_id"] = adapter
        try:
            meta["t0"] = int(float(x.get("t") or 0))
        except (TypeError, ValueError):
            pass
        return {
            "key": "l:" + lid,
            "kind": "lesson",
            "content": content,
            "meta": meta,
            "sess": sess,
            "persona_umo": self._lesson_persona_umo(x, sc),
            "ref": ref,
            "lid": lid,
            "state": sc,
            "who": who,
            "title": _title(content, MARK_LESSON),
            "importance": IMP_LESSON,
        }

    def _lesson_persona_umo(self, x, sc):
        """按哪个会话取人格：案发那个会话 > 附属人私聊 > 记这条的人私聊（global / user 作用域也这样）"""
        conv = str(x.get("conv") or "")
        if _valid_umo(conv):
            return conv
        about = _digits(x.get("about_uid"))
        if sc == "人" and about:
            p = self._priv(about)
            if p:
                return p
        owner = _digits(x.get("uid"))
        return self._priv(owner) if owner else ""

    def _pack(self, item, persona=None):
        """算四个 hash：内容 / metadata / 作用域 / 人格（任何一个变了才动 LM）"""
        meta = item["meta"]
        return {
            "h": _sha(item["content"]),
            "mh": _sha(json.dumps(meta, sort_keys=True, ensure_ascii=False)),
            "s": _sha(json.dumps(item["sess"], ensure_ascii=False)),
            "ph": _sha("p:" + str(persona or "")),
            "content": item["content"],
            "meta": meta,
            "sess": item["sess"],
            "persona": persona,
        }

    def _ids(self, item):
        if not isinstance(item, dict):
            return []
        out = []
        for v in list(item.get("ids") or []) + [item.get("id")]:
            n = _num(v)
            if n is not None and n not in out:
                out.append(int(n))
        return out

    def _pending_keys(self, lg, want, full=False, personas=None, bad=None):
        """要动 LM 的键：dirty + 本地变了（hash 不同）+ 本地没了 + full 时整本账。
        personas：key → 这次该带的人格（sync 里先 await 好；不给就按 None 算）；
        bad：本地读不出来 / 拼不出来的键（既不看「变了」，也不走「不在 want 里就删」）。"""
        keys = []
        seen = set()
        personas = personas or {}
        bad = bad or set()

        def add(k):
            if k and k not in seen and k not in bad:
                seen.add(k)
                keys.append(k)

        for k in list((lg or {}).get("dirty") or []):
            add(k)
        items = (lg or {}).get("items") or {}
        for k, w in want.items():
            old = items.get(k)
            if not isinstance(old, dict):
                add(k)
                continue
            p = self._pack(w, personas.get(k))
            if old.get("drop"):
                add(k)
            elif (
                (old.get("h") != p["h"])
                or (old.get("mh") != p["mh"])
                or (old.get("s") != p["s"])
                or ((old.get("ph") or _sha("p:")) != p["ph"])
            ):
                add(k)
        for k, v in items.items():
            if k in bad:
                continue
            if k not in want or (isinstance(v, dict) and v.get("drop")):
                add(k)
        if full:
            for k in items.keys():
                add(k)
        return keys

    def has_work(self) -> bool:
        """有要同步的吗（dirty，或者本地状态跟账本不一样，或者人格缓存过期该重看一眼）"""
        lg = self._ledger()
        if lg and lg.get("dirty"):
            return True
        if not self.enabled or self.status() != "ready":
            return False
        try:
            want, bad, err = self._desired()
        except Exception:  # noqa: BLE001
            return False
        if err:
            return False  # 本地名单这次读不出来：别空转（tick 到下一次再试）
        items = (lg or {}).get("items") or {}
        if self._persona_of:  # 人格缓存过期 → 跑一次 sync 去问（问完没变就什么都不做）
            for k, w in want.items():
                if w.get("persona_umo") and not self._persona_fresh(w["persona_umo"]):
                    return True
        for k in want:
            if k not in items:
                return True
        for k, v in items.items():
            if k in bad:
                continue  # 本地这一条读不出来：不算「本地没了」
            if isinstance(v, dict) and v.get("drop"):
                return True
            if k not in want:
                return True
            p = self._pack(want[k], self._persona_cached(want[k].get("persona_umo")))
            if (v.get("h"), v.get("mh"), v.get("s")) != (p["h"], p["mh"], p["s"]):
                return True
            if (v.get("ph") or _sha("p:")) != p["ph"]:
                return True
        return False

    # ───────── 同步 ─────────
    def _fail(self, lg, key, err):
        lg["fail"][key] = int(lg["fail"].get(key) or 0) + 1
        lg["err"][key] = self._mt(_clip(err, ERR_MAX))
        if key not in lg["dirty"]:  # 失败的下一次还要试（哪怕它是「本地变了」而不是 mark 进来的）
            lg["dirty"].append(key)
            if len(lg["dirty"]) > DIRTY_MAX:
                del lg["dirty"][: len(lg["dirty"]) - DIRTY_MAX]
        lg["last_err"] = self._mt(_clip(err, ERR_MAX))
        lg["err_at"] = int(float(self.now()))
        reached = int(_num(lg.get("streak")) or 0) + 1
        lg["streak"] = min(reached, BRK_FAILS * 20)  # 夹个上限：坏掉的时候别让这个数无限涨
        if reached >= BRK_FAILS and not self._paused():
            # 从「没暂停」进「暂停」只记一次；进来就把 streak 清零 —— 否则暂停过了以后第一轮失败又立刻跳一次，
            # 每 10 分钟记一条一模一样的 warning（review 26）。面板那边 paused 时至少显示 5（它是「连续失败」的下限）
            lg["streak"] = 0
            lg["brk_until"] = int(float(self.now()) + BRK_SEC)
            self._log("warning", f"连续失败 {reached} 次，先停 {int(BRK_SEC)} 秒不再调 LivingMemory")
        self._mark()

    def _ok(self, lg, key):
        """这一条成功了：清 fail / err。**不清 streak** —— 连续失败是按「整轮 sync」算的，
        以前这里一清，同一轮里别的键全失败也永远到不了 5 次（熔断形同虚设）。"""
        lg["fail"].pop(key, None)
        lg["err"].pop(key, None)

    @staticmethod
    def _meta_of(doc):
        """LM 的一条的 metadata（可能是 JSON 字符串）→ dict；看不懂 → {}"""
        meta = doc.get("metadata") if isinstance(doc, dict) else None
        if isinstance(meta, str):
            try:
                meta = json.loads(meta)
            except ValueError:
                meta = {}
        return meta if isinstance(meta, dict) else {}

    def _owned(self, doc, ref="", lid=""):
        """这条文档还是账本里「我们这一条」吗：metadata.source 是本插件，ref（名单）/ lid（教训）对得上。
        LM 重装 / 换数据目录 / 从备份导入以后编号会从 1 重排，账本里的旧编号可能正好落在别人的记忆上
        （探针实测：改内容 -> delete_memory 把用户自己的私密记忆删了）—— 那种只从账本剔除，绝不碰 LM。"""
        if not isinstance(doc, dict):
            return False
        meta = self._meta_of(doc)
        src = meta.get("source")
        if src not in (None, "") and str(src) != SOURCE:
            return False
        if lid:
            return str(meta.get("lid") or "") == str(lid)
        if ref:
            return str(meta.get("ref") or "") == str(ref)
        # 没有 ref / lid 可核对（正常不会走到）：只认「source 是本插件 + 正文以我们的固定标记结尾」
        text = str(doc.get("text") or "")
        return str(meta.get("source") or "") == SOURCE and (
            text.endswith(MARK_BLOCK) or text.endswith(MARK_LESSON)
        )

    async def _delete_ids(self, ids, timeout, ref="", lid="") -> int:
        """删我们自己的镜像 → 删掉 / 确认早就不在了的条数。
        别人的（编号被复用 / 不是本插件的）只从账本剔除、不调 delete_memory；
        LM 说没删掉、复核还在 → 抛错让 sync 记失败重试（账本不能当它没了，不然撤销的人还能被召回）。"""
        n = 0
        for mid in ids:
            doc = await self._transport.get(mid, timeout)
            if doc is None:
                n += 1  # 早就不在了：算删掉
                continue
            if not self._owned(doc, ref=ref, lid=lid):
                continue  # 别人的 / 不是这一条的：不碰
            if not await self._transport.remove(mid, timeout):
                if await self._transport.get(mid, timeout) is not None:
                    raise RuntimeError("delete_memory 没删掉 #%s（也许编号已经被别人用了）" % mid)
            n += 1
        return n

    async def _one(self, lg, key, want, old, timeout, full, persona=None):
        """处理一条 → {"added", "deleted", "updated", "restored"}（数字）；出错抛给 sync 记 fail[key]"""
        ids = self._ids(old)
        drop = bool(isinstance(old, dict) and old.get("drop"))
        ref = str((want or {}).get("ref") or "")
        lid = str((want or {}).get("lid") or "")
        if not ref and not lid:  # want 没了（要删）：用账本里记的身份去核对
            ref = str((old or {}).get("ref") or "")
            lid = str((old or {}).get("lid") or "")
        if want is None or drop:
            n = await self._delete_ids(ids, timeout, ref, lid)
            lg["items"].pop(key, None)
            self._ok(lg, key)
            return {"deleted": n}
        p = self._pack(want, persona)
        same = (
            bool(ids)
            and isinstance(old, dict)
            and old.get("h") == p["h"]
            and old.get("mh") == p["mh"]
            and old.get("s") == p["s"]
            and (old.get("ph") or _sha("p:")) == p["ph"]
        )
        if same and not full:
            return {}
        if same:  # full：到 LM 里看这条还在不在（LM 会自己归档 / 整理 / 遗忘 / 合并）
            alive, foreign = [], 0
            for mid in ids:
                doc = await self._transport.get(mid, timeout)
                if doc is None:
                    continue
                if not self._owned(doc, ref=ref, lid=lid):
                    foreign += 1  # 编号已经是别人的了：别删
                    continue
                if self._alive(doc, ref=ref, lid=lid):
                    alive.append(mid)
            if not foreign and len(alive) == len(ids):
                self._ok(lg, key)
                return {}
            # 少了一条 / 被归档 / 被合并掉了：我们自己的旧条目都删掉（归档的也删，别留垃圾），整条重建
            n_del = await self._delete_ids(ids, timeout, ref, lid)
            new_ids = await self._add_all(p, want, timeout, lg)
            lg["stats"]["restored"] = int(_num(lg["stats"].get("restored")) or 0) + 1
            self._save_item(lg, key, want, p, new_ids)
            self._ok(lg, key)
            return {"added": len(new_ids), "deleted": n_del, "restored": 1}
        if (
            ids
            and old.get("h") == p["h"]
            and old.get("s") == p["s"]
            and (old.get("ph") or _sha("p:")) == p["ph"]
        ):
            # 只有 metadata 变了（比如冷却到几点晚了几十秒，写出来还是同一个 MM-DD HH:MM）：改 metadata，编号不变
            # 人格变了别走这里：persona_id 是 add_memory 的参数，改 metadata 不一定改得到，重写才靠得住
            updated, gone = 0, False
            for mid in ids:
                doc = await self._transport.get(mid, timeout)
                if doc is None or not self._owned(doc, ref=ref, lid=lid):
                    gone = True  # 它那边这条没了 / 编号被别人用了：落到下面删旧 + 新建
                    continue
                if await self._transport.replace_meta(mid, p["meta"], timeout):
                    updated += 1
                    continue
                doc = await self._transport.get(mid, timeout)
                if doc is None or not self._alive(doc, ref=ref, lid=lid):
                    gone = True
                else:
                    # LM 说没改成（False）但条目还在：账本不能记成「已同步」，抛错让它重试
                    raise RuntimeError("update_memory 没改成 #%s" % mid)
            if not gone:
                self._touch(lg, key, old, p, ids, want)
                self._ok(lg, key)
                return {"updated": updated}
        # 内容 / 作用域 / 人格变了：删旧 + 新建（LM 的 update_memory 改内容会新建一条再删旧的、编号变，不能让账本对不上）
        n_del = await self._delete_ids(ids, timeout, ref, lid)
        new_ids = await self._add_all(p, want, timeout, lg)
        self._save_item(lg, key, want, p, new_ids)
        self._ok(lg, key)
        return {"added": len(new_ids), "deleted": n_del}

    def _alive(self, doc, *, ref="", kind="", lid=""):
        """LM 的一条还「记着」吗：不是 None 还不够 —— 归档的、被合并掉的也可能照样返回一行。
        archive_memories 写 metadata.status="archived"（memory_engine_batch.py:246-253）；
        被合并的写 metadata.superseded_by（memory_engine_crud.py:581-612）；
        检索侧的「还活着」是 status 默认 active + superseded_by 为空（memory_scope.py:471）。
        另外必须是「我们的这一条」（source + ref / lid 对得上）：编号被复用以后，别人的 active 记忆
        以前会被当成「我们的镜像还在」。"""
        if not self._owned(doc, ref=ref, lid=lid):
            return False
        meta = self._meta_of(doc)
        if str(meta.get("status") or "active").strip().lower() != "active":
            return False
        if meta.get("superseded_by") is not None:
            return False
        if kind:
            k = _kind_of(meta)
            if k and k != kind:
                return False
        return True

    async def _claim_index(self, timeout):
        """这次 sync 里「LM 已存在的我们的镜像」行（按两种固定标记列举一次）→ [行]。
        只在真要写的时候才建（_add_all 第一次被调用），一次 sync 复用；翻不出来 → 空（退回直接写）。"""
        if self._claim_rows is not None:
            return self._claim_rows
        rows = []
        try:
            for mark in (MARK_BLOCK, MARK_LESSON):
                got, _complete = await self._list_all(mark, timeout)
                rows.extend(got)
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001
            self._log("debug", "认领已有镜像出错（退回直接写）：%r" % (e,))
            rows = []
        self._claim_rows = rows
        return rows

    async def _claim(self, lg, want, p, timeout):
        """先在 LM 里认领「已经写过的同一条」→ {会话: 编号}。
        要解决三种重复（review 4）：账本丢了 / state.json 被清；add 已经写进 DB、LM 随后做索引时超时取消；
        add 成功了一条会话、另一条失败（重试时第一条不该再写一遍）。只认 metadata.source 是本插件、
        ref（名单）/ lid（教训）对得上、会话也对得上是我们要写的那个、**正文一模一样**的；
        认不出来（老版本没有 list_memories_page）→ {}，退回「直接写」。"""
        if not self._transport.has_list():
            return {}
        ref, lid = str(want.get("ref") or ""), str(want.get("lid") or "")
        if not ref and not lid:
            return {}
        rows = await self._claim_index(timeout)
        used = set()
        for v in ((lg or {}).get("items") or {}).values():
            used.update(self._ids(v))
        sides = [str(s) for s in p["sess"]]
        out = {}
        for row in rows:
            meta = row.get("metadata") or {}
            if not isinstance(meta, dict) or meta.get("source") != SOURCE:
                continue
            # 正文得一模一样才算同一条：只靠 ref / lid 认领的话，账本丢了以后可能把「旧内容的镜像」
            # 认成「这次要写的那条」，账本记上新 hash、LM 里却一直留着旧内容
            if str(row.get("text") or "") != p["content"]:
                continue
            if lid:
                if str(meta.get("lid") or "") != lid:
                    continue
            elif str(meta.get("ref") or "") != ref:
                continue
            mid = _num(row.get("id"))
            sid = str(meta.get("session_id") or "")
            if mid is None or int(mid) in used or sid not in sides or sid in out:
                continue
            doc = await self._transport.get(int(mid), timeout)  # 这一轮里可能刚被我们删掉（缓存是开头那一眼）
            if doc is None or str(doc.get("text") or "") != p["content"]:
                continue
            out[sid] = int(mid)
        return out

    async def _add_all(self, p, want, timeout, lg=None):
        """按会话各写一条 → 编号列表。先认领已经写过的（不重复写）；写了一半出错就把这次新建的删掉再抛，
        别留孤儿（下次 sync 又写一遍 = LM 里两条一模一样的）。"""
        have = await self._claim(lg, want, p, timeout)
        new_ids, created = [], []
        try:
            for sid in p["sess"]:
                mid = have.get(str(sid))
                if mid is not None:
                    new_ids.append(int(mid))
                    continue
                mid = await self._transport.add(p["content"], sid, p.get("persona"), want["importance"], p["meta"], timeout)
                new_ids.append(int(mid))
                created.append(int(mid))
        except asyncio.CancelledError:
            raise
        except Exception:
            for mid in created:  # 收拾这次已经写进去的（best-effort，删不掉也不影响记账：下次靠认领）
                try:
                    await self._transport.remove(mid, timeout)
                except Exception:  # noqa: BLE001
                    pass
            raise
        if not new_ids:
            raise RuntimeError("add_memory 一条也没建起来")
        return new_ids

    def _touch(self, lg, key, old, p, ids, want):
        old.update(
            id=ids[0] if ids else 0,
            ids=list(ids),
            h=p["h"],
            mh=p["mh"],
            s=p["s"],
            ph=p["ph"],
            persona=p.get("persona") or "",
            t=int(float(self.now())),
            kind=want["kind"],
            state=want["state"],
            title=want["title"],
            who=want["who"],
            ref=want.get("ref") or "",
            lid=want.get("lid") or "",
        )
        old.pop("drop", None)
        lg["items"][key] = old

    def _save_item(self, lg, key, want, p, ids):
        lg["items"][key] = {
            "id": ids[0] if ids else 0,
            "ids": list(ids),
            "h": p["h"],
            "mh": p["mh"],
            "s": p["s"],
            "ph": p["ph"],
            "persona": p.get("persona") or "",
            "t": int(float(self.now())),
            "kind": want["kind"],
            "state": want["state"],
            "title": want["title"],
            "who": want["who"],
            "ref": want.get("ref") or "",
            "lid": want.get("lid") or "",
        }

    def _lock_ev(self):
        """sync 用的锁（惰性建：建桥时可能还没有事件循环）。
        面板「立即同步」和后台循环会同时进来；两个 sync 交错算 want / 各写一遍 add 会写重复、留孤儿
        （探针实测：引擎里 4 条、账本只记 2 个 id）。"""
        if self._lock is None:
            self._lock = asyncio.Lock()
        return self._lock

    async def sync(self, full=False, timeout=8.0, budget=SYNC_BUDGET) -> dict:
        """串行同步（整段在锁里）：一步失败记 fail[key] += 1 并继续下一条；连续失败 5 次 → 停 10 分钟。
        budget：这一次最多用多少秒（真实时间，防「键数 × 会话数 × 8 秒」把面板拖住）；到点就停，
        剩下的留在 dirty 下次接着来。→ {"ok", "added", "updated", "deleted", "failed", "skipped",
        "error", "status", "restored"}（restored 是这一次补回来的条数，不是累计）"""
        async with self._lock_ev():
            return await self._sync(full, timeout, budget)

    async def _sync(self, full=False, timeout=8.0, budget=SYNC_BUDGET) -> dict:
        now = float(self.now())
        t0 = time.time()
        out = {
            "ok": False, "added": 0, "updated": 0, "deleted": 0, "failed": 0,
            "skipped": 0, "error": "", "status": self.status(), "restored": 0,
        }
        lg = None
        if not self.enabled:
            # 关着：一个字节都不写（连账本都不建）
            old = self._ledger()
            out["status"] = "off"
            out["skipped"] = len((old or {}).get("dirty") or [])
            out["error"] = "配置里关着"
            return out
        lg = self._ledger(create=True)
        if lg is None:
            out["error"] = "账本不在 st.data 里"
            return out
        brk = self._paused()
        if brk:
            out["status"] = "error"
            out["skipped"] = len(lg.get("dirty") or [])
            out["error"] = "暂停中"
            return out
        if not self._store_ok():
            out["skipped"] = len(lg.get("dirty") or [])
            out["error"] = "拉黑庭的存档读坏了：先不动 LivingMemory 里的镜像"
            return out
        st = self.refresh()
        out["status"] = st
        if st != "ready" or self._star is None:
            out["skipped"] = len(lg.get("dirty") or [])
            out["error"] = self._status_text(st)
            return out
        # want / bad 在锁里算（等锁期间本地可能又变了）
        want, bad, err = self._desired()
        if err:
            out["ok"] = False
            out["skipped"] = len(lg.get("dirty") or [])
            out["error"] = err
            # 本地读不出来：别每一轮都原地重试（后台循环 3 秒一次），过一分钟再看
            self._next_sync_at = float(self.now()) + FAIL_RETRY_SEC
            return out
        personas = {}
        for k, w in want.items():
            pu = str(w.get("persona_umo") or "")
            if pu and self._persona_of:
                personas[k] = await self._persona_for(lg, k, pu)
            else:
                # 没有 persona_of / 这条没有源会话：沿用账本里上次的人格（别把已经写对的人格冲成 None）
                old = (lg.get("items") or {}).get(k)
                personas[k] = str((old or {}).get("persona") or "") or None
        keys = self._pending_keys(lg, want, full, personas, bad)
        lg["last"] = int(now)
        lg["stats"]["runs"] = int(_num(lg["stats"].get("runs")) or 0) + 1
        self._claim_rows = None  # 认领缓存只活在这一次 sync 里
        failed, truncated, ran = 0, False, set()
        for key in keys:
            if budget and float(budget) > 0 and (time.time() - t0) > float(budget):
                # 一次同步的总时限：剩下的键留在 dirty，下一轮接着来（别让自动同步跑成分钟级）
                truncated = True
                self._log("debug", "一次同步用太久：先停下，剩下的下次接着来")
                break
            ran.add(key)
            try:
                got = await self._one(lg, key, want.get(key), lg["items"].get(key), timeout, full, personas.get(key))
            except asyncio.CancelledError:
                self._mark()
                raise
            except Exception as e:  # noqa: BLE001
                failed += 1
                self._fail(lg, key, f"{type(e).__name__}: {e}")
                continue
            if isinstance(got, dict):
                out["added"] += int(got.get("added") or 0)
                out["updated"] += int(got.get("updated") or 0)
                out["deleted"] += int(got.get("deleted") or 0)
                out["restored"] += int(got.get("restored") or 0)
        # dirty 只留这次没搞定的（成功的键已经跟本地一致了；没轮到的、本地读不出来的也留着）
        left = set()
        for key in list(lg["dirty"]):
            if (int(_num(lg["fail"].get(key)) or 0) > 0) or (key not in ran):
                left.add(key)
        lg["dirty"] = [k for k in lg["dirty"] if k in left]
        if failed:
            self._next_sync_at = float(self.now()) + FAIL_RETRY_SEC
            out["failed"] = failed
            out["ok"] = False
        else:
            lg["last_ok"] = int(float(self.now()))
            lg["last_err"] = ""
            lg["streak"] = 0  # 一整轮一个键都没失败才清零（见 _ok 的说明）
            lg["stats"]["ok_runs"] = int(_num(lg["stats"].get("ok_runs")) or 0) + 1
            out["ok"] = True
            self._next_sync_at = 0.0
        out["skipped"] = len(lg["dirty"])
        if not failed and not truncated:
            # 每次成功同步都重算「LM 现在还记着几条名单」（以前只在 full 时算：撤销一个人以后面板 KPI 还是旧数）
            lg["remembered"] = self._remembered_count(lg)
        self._mark()
        return out

    def _remembered_count(self, lg):
        """账本里「LM 现在还记着几条名单」：有编号、没标删、这次没失败的名单条目"""
        n = 0
        fails = (lg or {}).get("fail") or {}
        for k, v in ((lg or {}).get("items") or {}).items():
            if not isinstance(v, dict) or not str(k).startswith("b:"):
                continue
            if v.get("drop") or not self._ids(v):
                continue
            if int(_num(fails.get(k)) or 0) > 0:
                continue
            n += 1
        return n

    # ───────── 查 ─────────
    async def search(self, query, umo=None, k=5, timeout=8.0) -> list:
        """在 LM 里查一查 → [{content（打码）, t, kind, score}]。
        只留本插件写的（metadata.source）：以前是「来源不是本插件、但正文里有『法庭』也返回」，
        结果别的插件 / 用户写的、恰好提到法庭的记忆被翻给面板看。没有 source 的早期条目按
        「kind 对得上 + 正文以我们的固定标记结尾」认（那是我们镜像的写法，别人不会正好这样）。"""
        q = str(query or "").strip()
        if not q or not self.enabled:
            return []
        if self.status() != "ready" or self._star is None:
            return []
        try:
            rows = await self._transport.search(q, k, umo if _valid_umo(umo) else None, timeout)
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001
            self._log("debug", "查 LivingMemory 出错：%r" % (e,))
            return []
        out = []
        for r in rows:
            try:
                content = str(_attr(r, "content", None) or (r.get("content") if isinstance(r, dict) else "") or "")
                meta = _attr(r, "metadata", None) or (r.get("metadata") if isinstance(r, dict) else {}) or {}
                if not isinstance(meta, dict):
                    meta = {}
                score = _attr(r, "final_score", None)
                if score is None and isinstance(r, dict):
                    score = r.get("score") or r.get("final_score")
                try:
                    score = float(score or 0.0)
                except (TypeError, ValueError):
                    score = 0.0
                try:
                    t = float(meta.get("create_time") or 0)
                except (TypeError, ValueError):
                    t = 0.0
            except Exception:  # noqa: BLE001
                continue
            masked = self._mt(content)
            if not masked:
                continue
            src = str(meta.get("source") or "")
            if src != SOURCE:
                # 早期没写 source 的镜像：只认 kind 对得上、正文以固定标记结尾的
                kind = _kind_of(meta)
                mark = MARK_BLOCK if kind == "block" else (MARK_LESSON if kind == "lesson" else "")
                if not (mark and masked.endswith(mark)):
                    continue
            out.append({"content": masked, "t": t, "kind": _kind_of(meta), "score": round(score, 3)})
        return out[: int(k or 5)]

    # ───────── 召回（读 block.json / lessons.json 以外的都只读；不调模型、LM 不在 / 出错 / 超时一律 []）─────────
    async def _list_all(self, keyword, timeout, max_pages=LIST_MAX_PAGES):
        """按关键词列举（list_memories_page，确定性、不调 embedding）→ ([行], 列全了没有)。
        以前固定最多 6 页（600 行）静默截断，还把截断后的数当「LM 里现在记着几条」写进面板；
        现在按 LM 给的 total / has_more 一直翻，到 LIST_MAX_PAGES 页还没完才算了，并且如实说没列全。"""
        rows = []
        page = 1
        complete = True
        while True:
            r = await self._transport.list_page(
                keyword=keyword, status="active", page=page, page_size=100, timeout=timeout
            )
            got = list(r.get("items") or [])
            rows.extend(got)
            total = _num(r.get("total"))
            if total is not None and len(rows) >= total:
                break
            if not r.get("has_more") or not got:
                break
            if page >= int(max_pages or 1):
                complete = False  # 还有，但不再翻了
                break
            page += 1
        return rows, complete

    def _recall_row(self, kind, text, meta):
        """LM 的一行 → 面板要的一条（content 打码；不带原号）。"""
        row = {
            "kind": kind,
            "content": self._mt(text),
            "t": 0,
            "state": str(meta.get("state") or ""),
            "until": 0,
            "case": str(meta.get("case") or ""),
            "lid": str(meta.get("lid") or ""),
            "score": None,
        }
        try:
            row["t"] = int(float(meta.get("t0") or meta.get("create_time") or 0))
        except (TypeError, ValueError):
            row["t"] = 0
        try:
            row["until"] = int(float(meta.get("until") or 0))
        except (TypeError, ValueError):
            row["until"] = 0
        if kind == "block":
            ref = str(meta.get("ref") or "")
            row["ref"] = ref
            row["who"] = self._led_who(ref)
            row["why"] = str(meta.get("why") or "")
        return row

    def _led_who(self, ref):
        """账本里镜像时记下的打码身份（「阿*（人#9c1e）」）；LM 那边只存 ref，不存名字"""
        lg = self._ledger()
        for v in ((lg or {}).get("items") or {}).values():
            if isinstance(v, dict) and v.get("ref") == ref and v.get("who"):
                return str(v.get("who"))
        return ""

    @staticmethod
    def _dedupe(rows):
        """同一个人 / 同一条教训会写两处会话：内容一样的只留一条"""
        out = []
        seen = set()
        for r in rows:
            k = str(r.get("content") or "")
            if not k or k in seen:
                continue
            seen.add(k)
            out.append(r)
        return out

    def _remember(self, n):
        """recall('blocks') 走过以后把「LM 现在还记着几条名单」记进账本（view 直接读，不再问 LM）"""
        lg = self._ledger(create=True)
        if lg is None:
            return
        lg["remembered"] = int(n)
        self._mark()

    async def recall(self, kind="blocks", *, timeout=5.0) -> list:
        """从 LM 召回：kind="blocks" 现在还记着的名单（状态 cooling / blocked / cooled），kind="lessons" 在用的教训。
        只读本地存档：不写 block.json / lessons.json、不调模型；LM 不在 / 出错 / 超时 / 老版本没有
        list_memories_page → []。唯一会写的是账本里那个给面板看的 remembered 数（列全了才写）。
        走 list_memories_page 按固定标记（〔法庭·拉黑记录〕/〔法庭·教训〕）确定性列举，不调 embedding；
        只留 metadata.source 是本插件、kind 对得上的（LM 自己总结的、别人写的一律不返回）；
        status="active"（归档 / 删掉的不算「还记着」）。
        返回：[{kind, content（打码）, t, state, until, case, lid, score=None}]；名单那条多 ref / who / why。
        """
        k = str(kind or "").strip().lower()
        if k in ("blocks", "block", "名单", "拉黑"):
            want = "block"
        elif k in ("lessons", "lesson", "教训"):
            want = "lesson"
        else:
            return []
        if not self.enabled or self.status() != "ready" or self._star is None:
            return []
        if not self._transport.has_list():
            return []  # 老版本 LM：不拿 search 顶（那要调 embedding，还不能保证列全）
        try:
            rows, complete = await self._list_all(MARK_BLOCK if want == "block" else MARK_LESSON, timeout)
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001
            self._log("debug", "召回（%s）出错：%r" % (want, e))
            return []
        out = []
        for row in rows:
            meta = row.get("metadata") or {}
            if not isinstance(meta, dict) or meta.get("source") != SOURCE:
                continue
            if _kind_of(meta) != want:
                continue
            out.append(self._recall_row(want, row.get("text") or "", meta))
        out = self._dedupe(out)
        out.sort(key=lambda r: -int(r.get("t") or 0))
        if want == "block":
            # 「LM 现在记着几条」只在真列全了的时候写：截断以后的数是错的（面板会当 KPI）
            self._recall_partial = not complete
            if complete:
                self._remember(len(out))
        return out

    async def recall_person(self, uid, *, timeout=5.0) -> list:
        """从 LM 召回某个人的档案：镜像过的拉黑记录 + 关于他的教训（只读，不写任何东西）。
        先按「人#编码」这个关键词用 list_memories_page 列举（确定性、不调 embedding），再按 metadata.ref 精确过滤；
        老版本 LM 没有 list_memories_page → 退回 search_memories（query「人#编码 法庭 拉黑庭」，要调 embedding，慢一点）。
        LM 不在 / 出错 / 超时 → []（不抛异常、不碰 store / lessons）。
        返回同上（kind=block 的带 ref / who / why）。"""
        uid = _digits(uid)
        if not uid or not self.enabled or self.status() != "ready" or self._star is None:
            return []
        try:
            ref = self.masker.key("u", uid)
            code = self.masker.code("u", uid)
        except Exception:  # noqa: BLE001
            return []
        word = "人#" + str(code)
        rows = []
        if self._transport.has_list():
            try:
                rows, _complete = await self._list_all(word, timeout)
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001
                self._log("debug", "召回某人出错：%r" % (e,))
                return []
        else:
            try:
                hits = await self._transport.search(word + " 法庭 拉黑庭", 20, None, timeout)
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001
                self._log("debug", "召回某人（退回 search）出错：%r" % (e,))
                return []
            for h in hits:
                meta = _attr(h, "metadata", None) or (h.get("metadata") if isinstance(h, dict) else {}) or {}
                if not isinstance(meta, dict):
                    meta = {}
                text = _attr(h, "content", None) or (h.get("content") if isinstance(h, dict) else "") or ""
                rows.append({"text": text, "metadata": meta})
        out = []
        for row in rows:
            meta = row.get("metadata") or {}
            if not isinstance(meta, dict) or meta.get("source") != SOURCE:
                continue
            kind = _kind_of(meta)
            if kind not in ("block", "lesson"):
                continue
            if str(meta.get("ref") or "") != ref:
                continue
            out.append(self._recall_row(kind, row.get("text") or "", meta))
        out = self._dedupe(out)
        out.sort(key=lambda r: -int(r.get("t") or 0))
        return out

    # ───────── 面板 ─────────
    def view(self) -> dict:
        """就是 state.memory（契约 §5），全部打码；顶层键跟契约一字不差
        （counts 里多一个 lm_remembered：LM 现在还记着几条名单，用最近一次成功同步 / 列全了的 recall 缓存下来的数）。
        账本被写坏（t / streak / last 是字符串、items 里塞了奇怪东西）也不能整页抛异常：能用 _num 的都走 _num。"""
        if not self.enabled:
            self._set("off", "配置里关着", "")  # 走 _set：顺手把扫描节流时间清掉（关掉再打开要立刻重新认）
        elif not self._scanned_at:
            self.refresh()
        st = self.status()
        lg = self._ledger()
        items = (lg or {}).get("items") if isinstance((lg or {}).get("items"), dict) else {}
        want = {}
        if self.enabled:
            try:
                want, _bad, _err = self._desired()
            except Exception:  # noqa: BLE001
                want = {}
        # 本地名单数直接看存档：以前用 _desired 算，memory.enabled 关着时 _desired 返回空 → 恒为 0
        local_blocks = self._local_block_count()
        if local_blocks is None:
            # 存档这次读不出来：退回账本里记着的名单条数（比报 0 强，notes 里会说存档读坏了）
            local_blocks = sum(1 for k in items if str(k).startswith("b:"))
        try:  # 本地教训数跟 mirror 开关无关（关掉 lessons 也照旧算本地有几条在用的）
            local_lessons = sum(
                1 for x in list(_attr(self.lessons, "lessons", None) or []) if not self.lessons.faded(x)
            )
        except Exception:  # noqa: BLE001
            local_lessons = sum(1 for k in want if k.startswith("l:"))
        mirrored_blocks = 0
        mirrored_lessons = 0
        for k, v in items.items():
            if not isinstance(v, dict) or v.get("drop") or not self._ids(v):
                continue
            if str(v.get("kind")) == "lesson" or k.startswith("l:"):
                mirrored_lessons += 1
            else:
                mirrored_blocks += 1
        fail = (lg or {}).get("fail") if isinstance((lg or {}).get("fail"), dict) else {}
        recent = []
        rows = sorted(
            [(k, v) for k, v in items.items() if isinstance(v, dict) and not v.get("drop")],
            key=lambda kv: -int(_num(kv[1].get("t")) or 0),
        )[:RECENT_MAX]
        errs = (lg or {}).get("err") if isinstance((lg or {}).get("err"), dict) else {}
        for k, v in rows:
            recent.append(
                {
                    "kind": _kind_of({"kind": v.get("kind")}) or ("lesson" if k.startswith("l:") else "block"),
                    "who": str(v.get("who") or ""),
                    # _title 已经截到 60 字了：这里只打码，不再截一次（截两次会把「…」也吃掉）
                    "title": self._mt(v.get("title") or ""),
                    "state": str(v.get("state") or ""),
                    "t": int(_num(v.get("t")) or 0),
                    "synced": bool(self._ids(v)),
                    "err": str(errs.get(k) or ""),
                }
            )
        paused = self._paused()
        last_sync = int(_num((lg or {}).get("last")) or 0)
        last_ok = int(_num((lg or {}).get("last_ok")) or 0)
        streak = int(_num((lg or {}).get("streak")) or 0)
        if paused and streak < BRK_FAILS:
            streak = BRK_FAILS  # 暂停是「连续失败 5 次」的结果：进来以后 streak 内部清零了，面板至少显示 5
        mode, ignore = self._scope_info()
        remembered = _num((lg or {}).get("remembered"))
        return {
            "cfg": {
                "enabled": bool(self.enabled),
                "lessons": bool(self.lessons_on),
                "where": self._where(),
            },
            "status": st,
            "status_text": self._status_text(st),
            # id = LM 的插件目录名（面板「复制配置直达地址」要拼 open_config=<目录名>：AstrBot 只认目录名，不认展示名）
            "plugin": ({"id": str(_attr(self._md, "name", "") or self.plugin_name or ""),
                        "name": str(_attr(self._md, "display_name", "") or "LivingMemory"), "version": self._ver}
                       if self._md is not None else None),
            "scope": {"mode": mode, "text": self._scope_text(mode, ignore)},
            "notes": self._notes(mode, ignore),
            "counts": {
                "local_blocks": local_blocks,
                "mirrored_blocks": mirrored_blocks,
                "local_lessons": local_lessons,
                "mirrored_lessons": mirrored_lessons,
                "pending": len((lg or {}).get("dirty") or []),
                "failed": sum(1 for v in fail.values() if _num(v) or 0),
                # LM 现在还记着几条名单：最近一次成功同步 / 列全了的 recall 缓存下来的数（不在这里问 LM）；拿不到 None
                "lm_remembered": int(remembered) if (st == "ready" and remembered is not None) else None,
            },
            "last_sync": last_sync,
            "last_ok": last_ok,
            "last_error": str((lg or {}).get("last_err") or ""),
            "consecutive_fail": streak,
            "paused_until": int(paused) if paused else None,
            "recent": recent,
            "peers": self._peers(st),
        }

    def _local_block_count(self):
        """本地名单上有几个人（永久不理 + 冷却中 + 没过期的冷却过）；读不出来 → None（调用方退回）
        跟 memory.enabled 无关：关着记忆联动，本地名单照样在。"""
        if not self._store_ok():
            return None
        try:
            now = float(self.now())
            blocked = self.store.blocked_list() or {}
            cool = self.store.cool_list(now) or {}
            cooled = self.store.cooled_list(now) or {}
        except Exception:  # noqa: BLE001
            return None
        uids = set()
        for m in (blocked, cool, cooled):
            if not isinstance(m, dict):
                continue
            for u, e in m.items():
                if isinstance(e, dict) and e.get("expired"):
                    continue
                if str(u or ""):
                    uids.add(str(u))
        return len(uids)

    def _where(self):
        try:
            w = fk.card_where("config", plugin=PLUGIN, name=_DISPLAY)["text"]
        except Exception:  # noqa: BLE001
            w = "左侧「插件」→「" + _DISPLAY + "」卡片底部的齿轮（插件配置）"
        return w + "→「记忆联动」"

    def _notes(self, mode, ignore=False):
        """面板上要写的实话（都没加码：只有作用域名字和一句人话）：
        人格没拿到 → LM 默认按人格隔离，写进去它想不起来；「事」的教训在按会话隔离时召不回来；
        LM 配了身份别名 / 平台别名、或按人/全局作用域推不出 adapter_id 时也如实说（那种部署里可能召回不到）。"""
        out = []
        if self.enabled and not self._store_ok():
            out.append("拉黑庭的存档读坏了：镜像这一层先不动（名单的镜像一条都不删）")
        ready = self._md is not None and self.status() in ("ready", "error")
        if ready:
            if self._persona_of is None:
                out.append("没传入会话人格：LivingMemory 默认按人格隔离记忆，这样写进去的它想不起来")
            elif not self._use_persona():
                out.append("LivingMemory 关着「按人格隔离记忆」：人格对不上也不影响召回")
            elif self._persona_missing_at and (
                float(self.now()) - float(self._persona_missing_at) < PERSONA_TTL
            ):
                out.append("没拿到会话人格：LivingMemory 默认按人格隔离记忆，这样写进去的它想不起来")
            if self.lessons_on and mode != "global" and self._has_fact_lessons():
                out.append("「事」的教训写在 " + GLOBAL_SCOPE + "：LivingMemory 按会话隔离时想不起来（它自己的作用域模型）")
            if mode == "user" and not ignore and not self._platform_name():
                out.append("不知道平台类型：「按人」的作用域退回按会话写")
            if mode == "user" and self._lm_has_aliases():
                out.append(
                    "LivingMemory 配了身份别名 / 平台别名：它按别名算「按人」的作用域，法庭按原号写 —— "
                    "改了别名的人写进去的镜像它可能召回不到"
                )
            if (mode == "global" or (mode == "user" and ignore)) and not self._platform_name():
                out.append(
                    "没拿到平台名：写在 " + GLOBAL_SCOPE + " / 按人作用域的条目没带归属（adapter_id），"
                    "LivingMemory 配了「共享适配器」时可能召回不到"
                )
        if self._recall_partial:
            out.append("LivingMemory 里的镜像多得列不完：召回只看了前面一部分（「它还记着几条」也先不更新）")
        return out

    def _lm_has_aliases(self):
        """LM 配了身份别名 / 平台别名吗：「按人」的作用域它按别名算（memory_scope.py:196-218 / 89-116 上面的
        resolve_user_memory_scope），桥只按原号写 —— 那种部署里写进去的它召回不到，面板要说实话。"""
        for key in ("access_control.identity_aliases", "filtering_settings.scope_platform_aliases"):
            v = self._lm_conf(key, "")
            if isinstance(v, (list, tuple, dict)) and len(v):
                return True
            if isinstance(v, str) and v.strip():
                return True
        return False

    def _has_fact_lessons(self):
        """本地还有没有「事」范围的教训（没有就别提那条注）"""
        try:
            return any(
                _scope_of(x) == "事" and not self.lessons.faded(x)
                for x in list(_attr(self.lessons, "lessons", None) or [])
            )
        except Exception:  # noqa: BLE001
            return False

    def _peers(self, st=None):
        """列表卡：LivingMemory 自己那张一定有；兄弟插件（认 AI / 活人感 / 认识我）认得出就列，认不出别编"""
        st = self.status() if st is None else st
        out = [
            {
                "id": "livingmemory",
                "title": "LivingMemory",
                "desc": "长期记忆插件：法庭把拉黑名单和在用的教训镜像过去（直连它的记忆引擎，不是它的官方接口）",
                "status": {"ready": "ok", "missing": "missing", "error": "error", "off": "off"}.get(st, "error"),
                "status_text": self._status_text(st),
                "delegated": st == "ready",
                "mode": "fatfish_court_memory_bridge" if st == "ready" else "",
            }
        ]
        for pid, alias, method, title, desc, delegate in SIBLINGS:
            cls = None
            try:
                cls = fk.peer(self.context, alias)
            except Exception:  # noqa: BLE001
                cls = None
            if cls is None:
                continue
            ok = callable(_attr(cls, method, None))
            out.append(
                {
                    "id": pid,
                    "title": title,
                    "desc": desc,
                    "status": "ok" if ok else "error",
                    "status_text": ("装了，" + method + " 能用" if ok else "装了，但没有 " + method + "（版本不对？）"),
                    "delegated": bool(ok and delegate),
                    "mode": "",
                }
            )
        return out

    # ───────── 后台循环 ─────────
    def _wake_ev(self):
        if self._wake is None:
            self._wake = asyncio.Event()
        return self._wake

    async def _wait(self, stop, timeout):
        """等 stop 或者唤醒信号，最多 timeout 秒（stop 一 set 立刻返回）"""
        if stop is not None and stop.is_set():
            return
        wake = self._wake_ev()
        wake.clear()
        tasks = []
        if stop is not None:
            tasks.append(asyncio.ensure_future(stop.wait()))
        tasks.append(asyncio.ensure_future(wake.wait()))
        try:
            await asyncio.wait(tasks, timeout=float(timeout), return_when=asyncio.FIRST_COMPLETED)
        finally:
            for t in tasks:
                if not t.done():
                    t.cancel()
            try:
                await asyncio.gather(*tasks, return_exceptions=True)
            except asyncio.CancelledError:
                pass

    async def run(self, stop) -> None:
        """后台循环：有待同步 → 停 3 秒合并 → sync()；每 10 分钟（没 ready 时）refresh；
        每 6 小时 sync(full=True)；stop 一 set 就退出（正在进行的 LM 调用会被取消）。"""
        stop = stop if stop is not None else asyncio.Event()
        last_scan = float(self.now())
        last_full = float(self.now())
        while not stop.is_set() and not self._closed:
            try:
                if self._paused():
                    await self._wait(stop, TICK)
                    if stop.is_set():
                        break
                    continue
                if self.has_work() and float(self.now()) >= self._next_sync_at:
                    await self._wait(stop, DEBOUNCE)
                    if stop.is_set():
                        break
                    await self._quiet(False)
                else:
                    await self._wait(stop, TICK)
                    if stop.is_set():
                        break
                now = float(self.now())
                if now - last_scan >= (SCAN_SEC if self._status == "ready" else RESCAN_SEC):
                    last_scan = now
                    if self.status() != "ready":
                        self._quiet_refresh()
                if now - last_full >= FULL_SEC:
                    if self.status() == "ready":
                        # 只有真连上了才算「这次全量做过了」：没连上就记成做过，要再等 6 小时才会补
                        last_full = now
                        await self._quiet(True)
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001
                self._log("warning", "后台循环出错：%r" % (e,))
                await self._wait(stop, TICK)

    async def _quiet(self, full=False):
        try:
            await self.sync(full=full)
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001
            self._log("warning", "同步出错：%r" % (e,))

    def _quiet_refresh(self):
        try:
            self.refresh()
        except Exception as e:  # noqa: BLE001
            self._log("debug", "认 LivingMemory 出错：%r" % (e,))

    async def close(self) -> None:
        """退出：叫醒后台循环、放掉实例引用（后台任务由调用方取消）"""
        self._closed = True
        self._star = None
        self._transport.set_star(None)
        if self._wake is not None:
            try:
                self._wake.set()
            except Exception:  # noqa: BLE001
                pass


def _md(ts):
    try:
        return ck.fmt("%m-%d %H:%M", float(ts or 0)) if ts else ""
    except Exception:  # noqa: BLE001
        return ""