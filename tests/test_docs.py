#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""文档和发版材料的单测（统一做法六、七、五.1；不用装 AstrBot，也不用 PyYAML）：python tests/test_docs.py [插件目录 默认上一层]

  A 版本号三处一致：metadata.yaml 的 version = main.py 的 VERSION = CHANGELOG 第一节（读文件，不 import main）；
    写法 vX.Y.Z（VERSION 不带 v）；README 里不写本插件现在的版本号、不写「试用版」
  B metadata.yaml：必填项、category 是分类 ID（ai_context）、tags 3～6 个且第一个是「鱼力max」、short_desc 不超过 30 字、
    desc 第一句讲效果、写了「一起装自动让路」、不写「细节和配置见 README」、改名说明放最后；astrbot_version 不带 v、只支持 aiocqhttp、
    没声明 views / pages
  C README 第一屏四块：一句话（40 字以内）→ 效果对比（没装 / 装了）→ 3 步上手 → 常见问题；第一屏不写版本号、系列介绍；
    每个「## 」标题前一行是 <a id>
  D README 瘦身（统一做法十.5，v0.5.0）：只有 3 步上手、常见问题、常用配置、反馈四节（AstrBot 的插件详情页把 README 全文显示出来），
    留一行完整地址指向 docs/详细说明.md；常见问题 = core/checkup.py faq_markdown(FAQ_IDS)（4～8 行，体检里带的 faq.q 都在里面），
    外加 v0.6.0 的两行记忆联动排查（只写在 README，不在体检表里）；常用配置列的就是默认露出来的那几项，
    外加一行「跟 LivingMemory 联动（memory.enabled）」（它收在「还要调别的」里，是给人指路的）。docs/详细说明.md：章节照模板的顺序
    （面板后面多一节「和 LivingMemory 联动」）、每节有 <a id>；不常见的那几条常见问题 = faq_markdown(其余的)；
    「和别的插件一起装」= core/yields.py markdown()；「花多少钱」里每个用途的「到上限以后」= core/spend.py AFTER；配置表里每个配置项
    （中文名 + 键 + 默认值）都在、常用 / 高级分得跟 _conf_schema.json 一样；main.py 认的指令都写了（外加 `/法庭 记忆`）；
    README 里没有词表里要换掉的自造词
  E 号码、链接、图：README 里 6 位以上的数字只在「反馈」一节（作者定的公开反馈群号），别的文档一个都没有；外链只有作者自己的 GitHub；
    没有相对路径的图
  F CHANGELOG（七.2、十.5、十.8）：只留最近 3 个版本，末尾一行完整地址指向 docs/CHANGELOG_更早.md；第一节「## vX.Y.Z（YYYY-MM-DD）」、
    一句话 → 升级须知（面板改版、配置页、默认行为变了的、要你动手的放最前）→ 各块、「修了」写了差距编号、有「测试」；
    没有 5 位以上的数字。第一节（v0.6.0）查这一版的词（十个页面、LivingMemory、召回、批量撤销、cases、unblock_many、导出）；
    第二节（v0.5.0）照旧查它那套词；「新手 / 体检 / 花费…各块都在、修了 15 个以上编号」查统一改造那一版（v0.4.0，在 docs/CHANGELOG_更早.md）
  G i18n：zh-CN / en-US / ja-JP / ru-RU 四个文件、合法 JSON、嵌套写法（没有点号键）；views / pages 两套面板标题都在、一样；
    zh-CN、ja-JP、ru-RU 只写面板标题；en-US 的 metadata 三项是英文，config 正好是默认露出来的几项 + 各组的 show_advanced +
    「还要调别的」下拉框 + 总开关组的那两项（高级项先不翻）
  H 发版材料：.gitattributes 的 tests/ .github/ docs/ export-ignore（老的 text=auto 还在）；.github/workflows/test.yml 在，
    旁边有主副本（astrbot_plugins/_fishkit/ci_test.yml）时逐字节一样
测试里没有号码（这个文件里没有 6 位以上的数字）。
"""

import importlib
import json
import re
import sys
from pathlib import Path


class _HideAstrBot:
    """没造的 astrbot.* 一律当没装（机器上装了也藏起来：真 AstrBot 一导入就建 data/）"""

    def find_spec(self, name, path=None, target=None):
        if name == "astrbot" or name.startswith("astrbot."):
            raise ModuleNotFoundError(f"No module named {name!r}", name=name)
        return None


sys.meta_path.insert(0, _HideAstrBot())
ROOT = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent).resolve()
sys.path.insert(0, str(ROOT))
CK = importlib.import_module("core.checkup")
Y = importlib.import_module("core.yields")
SP = importlib.import_module("core.spend")
RES = []
AUTHOR_GH = "https://github.com/Vegra85"
REPO = "astrbot_plugin_fatfish_court"
CATS = {"utility", "ai_context", "entertainment", "game", "media", "productivity", "integration", "platform_adapter", "provider_adapter", "other"}
CJK = re.compile("[" + chr(0x4E00) + "-" + chr(0x9FFF) + "]")
GROUP = {"court": "总开关", "fixup": "纠错庭", "block": "拉黑庭", "guard": "冒充核对", "appeal": "申诉", "memory": "记忆联动"}


def check(cond, msg, why=""):
    RES.append((bool(cond), msg))
    print(("  [过]   " if cond else "  [没过] ") + msg + ("" if cond or not why else f"\n           {str(why)[:700]}"))
    return bool(cond)


def read(rel):
    p = ROOT / rel
    return p.read_text(encoding="utf-8-sig") if p.is_file() else ""


def load_meta(text):
    """metadata.yaml 的简易读法（单测不装 PyYAML：只认「键: 值」和「  - 项」，跟契约检查没装 PyYAML 时一样）"""
    d, key = {}, None
    for raw in text.splitlines():
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        m = re.match(r"^([A-Za-z_][\w-]*):\s*(.*?)\s*$", raw)
        if m:
            key, val = m.group(1), m.group(2)
            d[key] = val.strip("\"'") if val else []
            continue
        m = re.match(r"^\s+-\s*(.*?)\s*$", raw)
        if m and key and isinstance(d.get(key), list):
            d[key].append(m.group(1).strip("\"'"))
    return d


def sections(md):
    """README →「## 标题」和那一节的字（到下一个「## 」为止，「### 」算在里面），按顺序；代码块里的「## 」不算"""
    out, cur, buf, fence = [], None, [], False
    for ln in md.splitlines():
        if ln.startswith("```"):
            fence = not fence
        if ln.startswith("## ") and not fence:
            if cur is not None:
                out.append((cur, "\n".join(buf)))
            cur, buf = ln[3:].strip(), []
        elif cur is not None:
            buf.append(ln)
    if cur is not None:
        out.append((cur, "\n".join(buf)))
    return out


def sec(secs, head):
    return next((body for h, body in secs if h.startswith(head)), "")


def shown(v, item):
    """配置表「默认」那一列的写法：开 / 关、空、数字（整数不带 .0）、有选项的写选项的中文名"""
    if isinstance(v, bool):
        return "开" if v else "关"
    if v in ("", [], {}, None):
        return "空"
    opts, labels = item.get("options"), item.get("labels")
    if isinstance(opts, list) and isinstance(labels, list) and v in opts and opts.index(v) < len(labels):
        return str(labels[opts.index(v)])
    if isinstance(v, float) and v == int(v):
        return str(int(v))
    return str(v)


META_TXT = read("metadata.yaml")
META = load_meta(META_TXT)
README = read("README.md")
CHANGELOG = read("CHANGELOG.md")
MAIN = read("main.py")
SCHEMA = json.loads(read("_conf_schema.json") or "{}")
VER = str(META.get("version") or "")
SECS = sections(README)

# ═════════ A 版本号 ═════════
print("\n[A 版本号三处一致]")
mv = re.search(r"(?m)^VERSION\s*=\s*[\"']([^\"']+)[\"']", MAIN)
cl = re.search(r"(?m)^##\s+(v?\d+\.\d+\.\d+)\s*（(\d{4}-\d{2}-\d{2})）\s*$", CHANGELOG)
check(re.fullmatch(r"v\d+\.\d+\.\d+", VER), "metadata.yaml 的 version 写成 vX.Y.Z（鱼力max 统一写法）", VER)
check(mv and mv.group(1) == VER[1:], "main.py 的 VERSION = metadata.yaml 的 version（VERSION 不带 v：日志、体检、面板自己加）",
      (mv and mv.group(1), VER))
first_h2 = next((ln for ln in CHANGELOG.splitlines() if ln.startswith("## ")), "")
check(cl and first_h2.startswith(f"## {cl.group(1)}") and cl.group(1) == VER, "CHANGELOG 第一节是「## 这个版本（YYYY-MM-DD）」", first_h2)
check(VER and VER not in README and VER[1:] not in README and "试用版" not in README,
      "README 里不写本插件现在的版本号、不写「试用版」（版本号只在 metadata / main.py / CHANGELOG 三处）")

# ═════════ B metadata.yaml ═════════
print("\n[B metadata.yaml]")
check(META.get("name") == REPO and META.get("display_name") == "鱼力max · 法庭" and META.get("author") == "Vegra85"
      and META.get("desc") and META.get("repo") == f"{AUTHOR_GH}/{REPO}", "必填项：name、display_name、desc、version、author、repo",
      {k: META.get(k) for k in ("name", "display_name", "author", "repo")})
cat = str(META.get("category") or "")
check(re.fullmatch(r"[a-z0-9][a-z0-9_]*", cat) and cat in CATS and cat == "ai_context",
      "category 是分类 ID：ai_context（改对话的插件；中文分类 4.30 的市场认不出）", cat)
tags = META.get("tags") or []
check(isinstance(tags, list) and 3 <= len(tags) <= 6 and tags[0] == "鱼力max" and {"拉黑", "黑名单", "纠错"} <= set(tags)
      and not ({"插件", "AI", "机器人"} & set(tags)) and len(set(tags)) == len(tags),
      "tags 3～6 个：第一个「鱼力max」，有用户会搜的功能词（拉黑、黑名单、纠错），没有空词、不重复", tags)
sd = str(META.get("short_desc") or "")
check(sd and len(sd) <= 30 and not re.search(r"\d+\.\d+", sd) and "大肥鱼" not in sd and "拉黑" in sd,
      "short_desc：一句效果、30 字以内、不写版本和老名字", (sd, len(sd)))
desc = str(META.get("desc") or "")
one = desc.split("。")[0]
check("细节和配置见 README" not in desc and "拉黑" in one and "认错" in one and "一起装" in desc and "让路" not in desc
      and not re.search(r"v?\d+\.\d+\.\d+", desc) and desc.endswith("（原「大肥鱼 · 法庭」）"),
      "desc：第一句讲效果、写了跟鱼力max 其他插件一起装（不用「让路」这个词）、不写「细节和配置见 README」、不写版本号、改名说明放最后", desc[:120])
check(META.get("astrbot_version") == ">=4.29,<5" and META.get("support_platforms") == ["aiocqhttp"]
      and "views" not in META and "pages" not in META and META.get("license") == "MIT" and META.get("social_link") == AUTHOR_GH,
      "astrbot_version「>=4.29,<5」（不带 v、不收紧）、只支持 aiocqhttp、没声明 views / pages、license / social_link 照旧",
      {k: META.get(k) for k in ("astrbot_version", "support_platforms", "license", "social_link")})

# ═════════ C README 第一屏、章节顺序 ═════════
print("\n[C README 第一屏]")
lines = README.splitlines()
body = [ln for ln in lines if ln.strip()]
check(lines and lines[0] == "# 鱼力max · 法庭", "第一行是标题「# 鱼力max · 法庭」", lines[:1])
one = body[1] if len(body) > 1 else ""
inner = one.strip("*").strip()
check(one.startswith("**") and one.endswith("**") and 0 < len(inner) <= 40 and "拉黑" in inner and "申诉" in inner,
      "标题下面一句话（加粗、40 字以内、讲效果）", (inner, len(inner)))
rows = []
for b in body[4:]:
    if not b.startswith("| "):
        break
    rows.append(b)
check(len(body) > 4 and body[2] == "| 没装 | 装了 |" and body[3] == "|---|---|" and 2 <= len(rows) <= 3 and all(r.count(" | ") == 1 for r in rows),
      "接着是「没装 / 装了」的效果对比（2～3 行，每行两格）", body[2:8])
heads = [h for h, _ in SECS]
check(heads == ["3 步上手", "常见问题（症状 → 先看什么 → 改哪项）", "常用配置", "反馈"],
      "README 只有四节（十.5）：3 步上手、常见问题、常用配置、反馈（AstrBot 的插件详情页会把 README 全文显示出来）", heads)
check(len(lines) <= 80, f"README {len(lines)} 行（≤ 80：以前 680 多行，详情页里要翻几十屏）")
first_screen = README.split("\n## 常用配置", 1)[0]
check(not re.search(r"\bv?\d+\.\d+\.\d+\b", first_screen) and "试用版" not in first_screen and "系列" not in first_screen
      and "集齐" not in first_screen, "第一屏（到「常见问题」为止）不写版本号、「试用版」、系列介绍")
steps = sec(SECS, "3 步上手")
check(all(s in steps for s in ("1. **装**", "2. **填**", "3. **体检**", "「通知谁」", "「法官用哪个模型」", "「核对用哪个模型（选个便宜的）」",
                               "「管理员 ID」", "/法庭 体检", "/法庭 卷宗", "/法庭 试审", "小号", "「显示高级项」", "「还要调别的」", "「提示」")),
      "3 步上手：装 → 填「通知谁」、选法官 / 核对模型、管理员 ID 加上自己的 QQ → 发 /法庭 体检；当场看效果用卷宗 / 试审；测立案用小号",
      steps[:300])
no_anchor = []
for i, ln in enumerate(lines):
    if ln.startswith("## "):
        prev = next((lines[j] for j in range(i - 1, -1, -1) if lines[j].strip()), "")
        if not re.fullmatch(r'<a id="[a-z0-9-]+"></a>', prev):
            no_anchor.append(ln)
check(not no_anchor, "每个「## 」标题前一行是 <a id=\"…\"></a>（市场页的标题没有锚点）", no_anchor)
anchors = re.findall(r'<a id="([a-z0-9-]+)"></a>', README)
links = set(re.findall(r"\]\(#([a-z0-9-]+)\)", README))
check(len(anchors) == len(set(anchors)) and links <= set(anchors), "锚点不重复；正文里的「(#…)」跳转都有对应的锚点",
      (sorted(links - set(anchors)), [a for a in anchors if anchors.count(a) > 1]))
DOCS_URL = f"{AUTHOR_GH}/{REPO}/blob/main/docs/详细说明.md"
check(DOCS_URL in README, "README 留一行完整的 GitHub 地址指向 docs/详细说明.md（docs/ 不进下载包，WebUI 里看不到相对链接）")
bad_words = [w for w in ("让路", "熔断", "兜底", "哪里不对", "显示这一组的高级项", "显示全部分组和高级项") if w in README]
check(not bad_words, "README 里没有词表里要换掉的自造词（十.4：让路、熔断、兜底）、不再提「哪里不对」页签和老的开关名", bad_words)

# ═════════ D README 跟代码同一份 ═════════
print("\n[D README 瘦身；docs/详细说明.md 跟代码同一份]")
DOC = read("docs/详细说明.md")
DLINES = DOC.splitlines()
DSECS = sections(DOC)
dheads = [h for h, _ in DSECS]
ORDER = ["它具体做什么", "花多少钱", "和别的插件一起装", "配置", "指令", "面板", "和 LivingMemory 联动", "隐私", "已知限制",
         "给别的插件用的接口", "测试", "鱼力max 系列"]
check(DOC.startswith("# 鱼力max · 法庭：详细说明") and len(dheads) == len(ORDER) and all(h.startswith(w) for h, w in zip(dheads, ORDER)),
      "docs/详细说明.md 的章节照模板的顺序：它具体做什么 → 花多少钱 → 和别的插件一起装 → 配置 → 指令 → 面板 → 和 LivingMemory 联动 → "
      "隐私 → 已知限制 → 给别的插件用的接口 → 测试 → 系列", dheads)
dno = []
for i, ln in enumerate(DLINES):
    if ln.startswith("## "):
        prev = next((DLINES[j] for j in range(i - 1, -1, -1) if DLINES[j].strip()), "")
        if not re.fullmatch(r'<a id="[a-z0-9-]+"></a>', prev):
            dno.append(ln)
dids = re.findall(r'<a id="([a-z0-9-]+)"></a>', DOC)
check(not dno and len(dids) == len(set(dids)), "docs 每个「## 」标题前一行都有 <a id>、锚点不重名", dno)


def dsec(head):
    return next((body for h, body in DSECS if h.startswith(head)), "")
ids = [x["id"] for x in CK.TROUBLES]
more = CK.faq_more_ids()
check(4 <= len(CK.FAQ_IDS) <= 8 and CK.FAQ_IDS[0] == "no_case" and CK.FAQ_IDS[-1] == "other" and set(CK.FAQ_IDS) <= set(ids)
      and len(set(CK.FAQ_IDS)) == len(CK.FAQ_IDS) and list(more) == [i for i in ids if i not in CK.FAQ_IDS],
      "第一屏的常见问题 4～8 行（统一做法六.1）：第一行「装了没反应」、最后一行指向体检；其余的按表的顺序另列", (CK.FAQ_IDS, more))
fq_all, fq_first, fq_more = CK.faq_markdown(), CK.faq_markdown(CK.FAQ_IDS), CK.faq_markdown(more)
head2 = "| 症状 | 先看什么 | 改哪项 |\n|---|---|---|"
check(fq_all.startswith(head2) and len(fq_all.splitlines()) == len(ids) + 2 and len(fq_first.splitlines()) == len(CK.FAQ_IDS) + 2
      and len(fq_more.splitlines()) == len(more) + 2 and CK.faq_markdown(["other", "不存在的", "no_case"]).splitlines()[2:]
      == [fq_all.splitlines()[2 + ids.index("other")], fq_all.splitlines()[2]] and CK.faq_markdown([]) == head2,
      "faq_markdown(ids)：不给 = 整张表；给了只要这几行、按给的顺序、认不出的跳过")
faq = sec(SECS, "常见问题")
fq_rows = fq_first.splitlines()[2:]
pos = [faq.find(ln) for ln in fq_rows]
check(bool(fq_rows) and all(p >= 0 for p in pos) and pos == sorted(pos) and all(faq.count(ln) == 1 for ln in fq_rows)
      and faq.lstrip().startswith("先发「/法庭 体检」") and DOCS_URL in faq,
      "「常见问题」那张表 = core/checkup.py 的 faq_markdown(FAQ_IDS) 的每一行（顺序也照它；v0.6.0 的两行记忆联动插在最后一行前面）；"
      "表前一句叫先发体检、指向 docs 里另外几条", (pos, fq_first[:200]))
MEM_FAQ = ("装了 LivingMemory，面板「记忆联动」页写没连上", "想在 LivingMemory 里想得起")
check(all(w in faq for w in MEM_FAQ) and "-1" in faq and "不限次数" in faq,
      "README「常见问题」加了 v0.6.0 的两行（记忆联动没连上 / 同步失败、想让它想起某人的拉黑记录），并补了「不想有限制就填 -1」", MEM_FAQ)
check({fid for _, fid in CK.FAQ_OF} <= set(CK.FAQ_IDS) and all(f"| {x['symptom']} |" in faq for x in CK.TROUBLES if x["id"] in CK.FAQ_IDS),
      "体检里带的常见问题（faq.q）都在 README「常见问题」那张表里、一字不差")
lim = dsec("已知限制")
check(fq_more in lim and "### 不常见的问题" in lim, "不常见的那几行在 docs「已知限制」后面（faq_markdown(其余的)）", fq_more[:200])
miss = [x["symptom"] for x in CK.TROUBLES if (README + DOC).count(f"| {x['symptom']} |") != 1]
check(not miss, f"常见问题表 {len(ids)} 个症状，README 和 docs 里每个都有、只出现一次", miss)
cfg_r = sec(SECS, "常用配置")
shown_items = [(g, k, v) for g, s_ in SCHEMA.items() if s_.get("type") == "object" and not s_.get("condition")
               for k, v in s_["items"].items() if not v.get("condition") and not v.get("invisible")]
rows_all = re.findall(r"^\| (.+?)（`([a-z_.]+)`） \| (.+?) \|", cfg_r, re.M)
rows_r = [r for r in rows_all if r[1] != "memory.enabled"]  # v0.6.0 另加的一行（收在「还要调别的」里，不算默认露出的）
want_r = [(v["description"], f"{g}.{k}", shown(v.get("default"), v)) for g, k, v in shown_items]
want_r.append((SCHEMA["show_section"]["description"], "show_section", shown(SCHEMA["show_section"]["default"], SCHEMA["show_section"])))
check(sorted(rows_r) == sorted(want_r) and [k for _, k, _ in rows_r][-1] == "show_section",
      f"「常用配置」列的就是默认露出来的 {len(want_r)} 项（中文名、默认值一字不差；最后是「还要调别的」）", (rows_r, want_r))
mem_row = next((r for r in rows_all if r[1] == "memory.enabled"), None)
check(mem_row and mem_row[0] == SCHEMA["memory"]["items"]["enabled"]["description"] and mem_row[2] == "开"
      and "LivingMemory" in cfg_r and "记忆联动" in cfg_r,
      "「常用配置」另有一行「跟 LivingMemory 联动（memory.enabled）」：默认开、写了在「还要调别的」→「记忆联动」里、装了才生效", mem_row)
check(all(w in cfg_r for w in ("显示高级项", "还要调别的", "开启 鱼力max · 法庭", "插件卡片右上的开关", "价格", "照样生效", DOCS_URL,
                               "「去改」", "「快捷设置」", "不用重载插件", "配置弹窗开着时别在那边点保存")),
      "「常用配置」写了：其余收在「显示高级项」/「还要调别的」里（「开启」也在里面）、停用 = 关掉卡片右上的开关、面板「去改」和「设置」页"
      "「快捷设置」能直接改哪几项（不重载插件；配置弹窗开着别点保存）、价格不在配置页显示了、完整的在 docs", cfg_r[-400:])
check("卡片底部的齿轮（插件配置）" in README and "WebUI 左侧「扩展功能」→「法庭面板」" in README and "「去改」" in README
      and not re.search(r"AstrBot 配置 →|本插件配置 →|插件列表里点「停用」|AI → 其他配置|系统配置 →", README + DOC),
      "README 模板 v4（十一）：配置在哪写「卡片底部的齿轮」、面板在哪写「WebUI 左侧「扩展功能」→「法庭面板」」，"
      "体检明细每一条有「去改」；README、docs 里没有 WebUI 上没有的老叫法")
co = dsec("和别的插件一起装")
allrows = list(Y.YIELDS) + list(Y.ASTRBOT)
ym = Y.markdown()
check(ym in co and all(r["name"] in co for r in allrows) and len(ym.splitlines()) == len(allrows) + 2 and "让路" not in co,
      "「和别的插件一起装」那张表 = core/yields.py 的 markdown()（体检的「同类插件」同一份；外加 AstrBot 自带的几项；不用「让路」这个词）", ym[:200])
check(all(set(r) >= {"id", "name", "what", "why", "fix"} and r["kind"] == "astrbot" for r in Y.ASTRBOT)
      and not {r["id"] for r in Y.ASTRBOT} & {r["id"] for r in Y.YIELDS}
      and not Y.match(["astrbot", "AstrBot「流式输出」"], ["streaming"]) and all("|" not in r["name"] for r in allrows),
      "AstrBot 自带的那几行只是给人看的：字段齐全、id 不跟让路表撞、不参与 match（体检里各有自己的规则）")
cost = dsec("花多少钱")
miss = [u for u, a in SP.AFTER.items() if a not in cost or f"| {u}" not in cost]
check(not miss and "失败的不扣" in cost and "连着失败 5 次先停 10 分钟" in cost and "熔断" not in cost and "决策模型" in cost and "约 ¥" in cost
      and "六项都是花钱的每天上限" in cost and "= 不限次数" in cost,
      "「花多少钱」：每个用途一行，「到上限以后」= core/spend.py 的 AFTER（面板花了多少同一份）；写了失败不扣、连续失败先停、"
      "为什么不用决策模型、钱写约 ¥x、六项花钱上限 -1 = 不限", miss)
conf_sec = dsec("配置")
common_txt = conf_sec.split("### 高级", 1)[0]
adv_txt = conf_sec.split("### 高级", 1)[1] if "### 高级" in conf_sec else ""
common, adv = [], []
for g, s_ in SCHEMA.items():
    for k, v in (s_.get("items") or {}).items():
        (adv if (s_.get("condition") or "condition" in v or v.get("invisible")) else common).append((g, k, v))
bad_c = [f"{g}.{k}" for g, k, v in common if f"| {v['description']}（`{g}.{k}`） | {shown(v.get('default'), v)} |" not in common_txt]
bad_a = [f"{g}.{k}" for g, k, v in adv
         if f"| {GROUP[g]} | {v['description']}（`{g}.{k}`） | {shown(v.get('default'), v)} |" not in adv_txt]
check(not bad_c and not bad_a, "配置表：每一项「中文名（`组.键`）| 默认」都在，中文名跟配置表一字不差，常用 / 高级分得对", (bad_c, bad_a))
n_rows = len([ln for ln in conf_sec.splitlines() if re.match(r"^\|.*（`[a-z_]+\.[a-z_]+`）", ln)])
check(n_rows == len(common) + len(adv) and {f"{g}.{k}" for g, k, _ in common} == set(CK.BASIC),
      "配置表不多不少：配置表有几项就几行；「常用」那几项就是体检认的默认露出来的那几项", (n_rows, len(common) + len(adv)))
SIX = ("fixup.judge_daily_max", "fixup.rewrite_daily_max", "fixup.web_daily_max",
       "block.judge_daily_max", "block.dryrun_daily", "block.selftest_daily")
bad6 = [k for k in SIX if not any(f"（`{k}`）" in ln and "= 不限" in ln for ln in adv_txt.splitlines())]
check(not bad6, "v0.6.0：六项花钱的每天上限在配置表里写了「-1 = 不限（0 = 不调）」（法官 / 试审 / 试判 / 核对 / 重写 / 上网查）", bad6)
ss_ = SCHEMA["show_section"]
check(f"| {ss_['description']}（`show_section`） | 不调 |" in common_txt and "不在配置页显示" in conf_sec and "还要调别的" in adv_txt,
      "配置表：「还要调别的」在常用里；写明价格三项、老开关不在配置页显示（改过的照样生效）")
pn = dsec("面板")
check(all(w in pn for w in ("十个页面", "控制台", "总览", "运行监控", "案件队列", "记忆联动", "花费", "设置", "召回", "批量撤销", "导出",
                            "court_panel.js", "court_pages_a.js", "court_pages_b.js", "fishkit_panel.js", "这一阵",
                            "先不立案", "先别核对", "去改", "复制直达地址", "撤销", "显示完整号码"))
      and "页签" not in pn,
      "docs「面板」一节写的是新面板：十个页面各干什么、这一阵、案件队列检索 / 批量撤销 / 导出、新的外壳文件；不再说旧的页签",
      pn[:200])
lm = dsec("和 LivingMemory 联动")
check(all(w in lm for w in ("本地存档", "唯一的真相", "召回", "memory.enabled", "memory.lessons", "memory.plugin_name",
                            "没装 LivingMemory", "内部接口", "按会话", "按人格", "记忆联动：已连上 LivingMemory", "写到哪儿",
                            "scope", "notes")),
      "docs 有「和 LivingMemory 联动」一节：本地存档是唯一的真相、写什么 / 写到哪 / 从哪召回、三个配置项、没装照常、内部接口没契约、"
      "`/法庭 记忆` 的回执、scope / notes", lm[:200])
api = dsec("给别的插件用的接口")
check(all(w in api for w in ("/astrbot_plugin_fatfish_court/cases", "/astrbot_plugin_fatfish_court/memory",
                             "/astrbot_plugin_fatfish_court/export", "unblock_many", "lm_sync", "lm_search", "lm_recall")),
      "docs「给别的插件用的接口」写了 v0.6.0 的新接口：cases / memory / export 和 action 的四个新 op", api[:200])
lim = dsec("已知限制")
check(all(w in lim for w in ("内部记忆引擎，没有契约", "按会话", "从 LivingMemory 找回名单", "200 条、30 天")),
      "「已知限制」补了记忆联动的四条：内部接口没契约、LM 默认按会话 / 人格隔离、「事」的教训它想不起来、没做从 LM 找回名单、趋势按还留着的记录统计", lim[-200:])
cmd = dsec("指令")
court_sub = re.findall(r'@court_cmd\.command\("([^"]+)"\)', MAIN)
fix_sub = re.findall(r'@fixup_cmd\.command\("([^"]+)"\)', MAIN)
miss = [f"/法庭 {x}" for x in court_sub if f"`/法庭 {x}" not in cmd] + [f"/纠错 {x}" for x in fix_sub if f"`/纠错 {x}" not in cmd]
check(len(court_sub) >= 10 and len(fix_sub) >= 5 and not miss and all(f"`{x}`" in cmd for x in ("/法庭", "/纠错"))
      and "`/申诉" in cmd and 'APPEAL_CMD = "申诉"' in MAIN and "`/法庭 记忆`" in cmd,
      f"main.py 认的指令（/法庭 的 {len(court_sub)} 个、/纠错 的 {len(fix_sub)} 个、/申诉）都写了，外加 /法庭 记忆", miss)
tst = dsec("测试")
scripts = sorted(p.name for p in (ROOT / "tests").glob("*.py") if p.name.startswith(("test_", "e2e")))
miss = [n for n in scripts if f"tests/{n}" not in tst]
check(len(scripts) >= 20 and not miss and "4.29.4" in tst and "4.30.0b2" in tst and "3.10" in tst and ".github/workflows/test.yml" in tst,
      f"「测试」一节列了每个单测 / 端到端脚本（{len(scripts)} 个），写了 CI 跑哪两个 AstrBot 版本、哪几个 Python", miss)
who = re.search(r'WHO_FORMS = "([^"]+)"', read("core/text.py"))
check(who and all(w.strip() in cmd for w in ("@ 他", "引用他的消息", "序号", "人#编码", "QQ 号")),
      "指令里指人的五种写法（core/text.py 的 WHO_FORMS）都写了", who and who.group(1))

# ═════════ E 号码、链接、图 ═════════
print("\n[E 号码、链接、图]")
LONG = re.compile(r"(?<![\d.])\d{6,}(?![\d.])")
outside = [(h, m.group(0)[:2] + "…") for h, b in SECS if "反馈" not in h for m in LONG.finditer(b)]
outside += [("开头", m.group(0)[:2] + "…") for m in LONG.finditer(README.split("\n## ", 1)[0])]
outside += [("docs", m.group(0)[:2] + "…") for m in LONG.finditer(DOC)]
check(not outside, "README 里 6 位以上的数字只在「反馈」一节（作者定的公开反馈群号；别处、docs 里一个都没有）", outside)
fb = sec(SECS, "反馈")
check(len(LONG.findall(fb)) <= 1 and f"{AUTHOR_GH}/{REPO}/issues" in fb and "/法庭 体检" in fb,
      "「反馈」：issue 链接、最多一个群号、叫人附上 /法庭 体检 的结果")
OLDER = read("docs/CHANGELOG_更早.md")
docs = {"metadata.yaml": META_TXT, "CHANGELOG.md": CHANGELOG, "docs/CHANGELOG_更早.md": OLDER, ".gitattributes": read(".gitattributes"),
        "tests/test_docs.py": read("tests/test_docs.py")}
for p in sorted((ROOT / ".astrbot-plugin" / "i18n").glob("*.json")):
    docs[f".astrbot-plugin/i18n/{p.name}"] = p.read_text(encoding="utf-8-sig")
check(not [f for f, t in docs.items() if LONG.search(t)], "metadata、CHANGELOG、i18n、.gitattributes、这个文件里都没有 6 位以上的数字",
      [f for f, t in docs.items() if LONG.search(t)])
urls = re.findall(r"https?://[^\s)>\]」，。；`]+", README + CHANGELOG + META_TXT + DOC + OLDER)
check(urls and all(u.startswith(AUTHOR_GH + "/") or u == AUTHOR_GH for u in urls), "外链只有作者自己的 GitHub",
      [u for u in urls if not u.startswith(AUTHOR_GH)][:5])
check(not re.search(r"!\[[^\]]*\]\((?!https?://)", README + DOC), "没有相对路径的图（WebUI 读本地 README，相对路径的图显示不出来）")
check(not re.search(r"\]\((?!https?://|#)[^)]+\)", README + DOC), "没有相对路径的链接（docs/ 不进下载包、WebUI 里看不到；一律写完整的 GitHub 地址）",
      re.findall(r"\]\((?!https?://|#)[^)]+\)", README + DOC)[:3])

# ═════════ F CHANGELOG ═════════
print("\n[F CHANGELOG：最近 3 个版本、第一节]")
parts = re.split(r"(?m)^## ", CHANGELOG)
top = parts[1] if len(parts) > 1 else ""
second = parts[2] if len(parts) > 2 else ""
vers = re.findall(r"(?m)^## (v\d+\.\d+\.\d+)", CHANGELOG)
oldv = re.findall(r"(?m)^## (v\d+\.\d+\.\d+)", OLDER)
check(len(vers) <= 3 and CHANGELOG.rstrip().splitlines()[-1].endswith(f"{AUTHOR_GH}/{REPO}/blob/main/docs/CHANGELOG_更早.md"),
      f"CHANGELOG 只留最近 3 个版本（{len(vers)} 个），末尾一行完整地址指向 docs/CHANGELOG_更早.md（十.5）", vers)
check(OLDER.startswith("# 更新日志（更早的版本）") and "v0.1.0" in oldv and "v0.4.0" in oldv and not set(vers) & set(oldv),
      "更早的版本都在 docs/CHANGELOG_更早.md（不重复）", (vers, oldv))
check(top.startswith("v0.6") and all(w in top for w in ("十个页面", "LivingMemory", "召回", "批量撤销", "cases", "unblock_many", "导出",
                                                        "-1", "不限次数",
                                                        "**面板**", "**记忆联动**", "**接口**", "**隐私**", "**兼容与降级**", "**测试**")),
      "第一节 v0.6.0 写清：面板十个页面、跟 LivingMemory 联动 / 召回、批量撤销、cases / unblock_many、导出、上限 -1 = 不限，各块齐全", top[:300])
check(second.startswith("v0.5") and all(w in second for w in ("面板改版", "「体检」「花费」「哪里不对」三个页签没了", "体检明细", "花了多少",
                                                              "还要调别的", "显示高级项", "价格")),
      "第二节 v0.5.0 的升级须知照旧写清（十.8）：面板改版（三个页签没了、在哪看）、「显示全部分组」换成「还要调别的」、哪些项不在配置页显示了", second[:300])
# v0.4.1：「新手 / 体检 / 面板 / 隐私 / 花费 / AstrBot 4.30 / 修了 / 测试 各块都在、修了带 15 个以上差距编号」是 v0.4.0（九个插件统一改造的
#   那一版）那一节的规矩（以前第一节就是它，写死在这里）；之后的小版本照统一做法七.2「没有的块不写」：各节只查
#   一句话 → **升级须知**（默认行为变了的、要你动手的）→ 各块、最后有「测试」，写了「修了」的带差距编号；各块的老规矩改查 v0.4.0 那一节
big = next((p for p in re.split(r"(?m)^## ", OLDER)[1:] if p.startswith("v0.4.0（")), "")
i_one, i_up = top.find("一句话："), top.find("**升级须知**")
i_def, i_do, i_test = top.find("**默认行为变了的**"), top.find("**要你动手的**"), top.find("- **测试**")
top_fix = top.split("**修了**", 1)[1] if "**修了**" in top else ""
check(CHANGELOG.startswith("# 更新日志") and 0 < i_one < i_up < i_def < i_test and i_up < i_do < i_test
      and (not top_fix or re.search(r"court-(?:\d{2}|C\d)", top_fix)),
      "第一节：一句话 → **升级须知**（默认行为变了的、要动手的放最前）→ 各块（最后有「测试」；写了「修了」的带差距编号）",
      (i_one, i_up, i_def, i_do, i_test))
b_one, b_up, b_first = big.find("一句话："), big.find("**升级须知**"), big.find("- **新手**")
b_def, b_do = big.find("**默认行为变了的**"), big.find("**要你动手的**")
check(0 < b_one < b_up < b_first and b_up < b_def < b_first and b_up < b_do < b_first and all(
    s in big for s in ("**新手**", "**体检**", "**面板**", "**隐私**", "**花费**", "**AstrBot 4.30**", "**修了**", "**测试**")),
      "v0.4.0（统一改造那一版）各块都在：升级须知里的默认行为变了的、要你动手的，新手、体检、面板、隐私、花费、AstrBot 4.30、修了、测试")
fixed = big.split("**修了**", 1)[1] if "**修了**" in big else ""
fids = set(re.findall(r"court-(?:\d{2}|C\d)", fixed))
check(len(fids) >= 15 and all(re.fullmatch(r"court-(?:\d{2}|C\d)", x) for x in fids), "v0.4.0 的「修了」带差距编号（court-NN / court-CN）", sorted(fids))
check(not re.search(r"\d{5,}", CHANGELOG + OLDER), "CHANGELOG（连同更早的那份）里没有 5 位以上的数字（不贴号码）")

# ═════════ G i18n ═════════
print("\n[G i18n]")
idir = ROOT / ".astrbot-plugin" / "i18n"
loc = {}
for name in ("zh-CN", "en-US", "ja-JP", "ru-RU"):
    try:
        loc[name] = json.loads((idir / f"{name}.json").read_text(encoding="utf-8-sig"))
    except Exception as e:  # noqa: BLE001
        loc[name] = e
check(all(isinstance(v, dict) for v in loc.values()), "zh-CN / en-US / ja-JP / ru-RU 四个文件都在、都是合法 JSON 对象",
      {k: repr(v)[:60] for k, v in loc.items() if not isinstance(v, dict)})


def dotted(o, path=""):
    if isinstance(o, dict):
        for k, v in o.items():
            if "." in str(k):
                yield path + str(k)
            yield from dotted(v, f"{path}{k}.")


check(not [k for v in loc.values() if isinstance(v, dict) for k in dotted(v)], "嵌套写法：没有带点号的键（AstrBot 只认嵌套）")


def title(d, pre):
    return ((d.get(pre) or {}).get("panel") or {}).get("title") if isinstance(d, dict) else None


check(all(title(d, "views") and title(d, "views") == title(d, "pages") for d in loc.values()),
      "面板标题：views.panel.title 和 pages.panel.title 都写了、一样（4.29.4 的插件卡片读 pages.，4.30 先读 views.）",
      {k: (title(d, "views"), title(d, "pages")) for k, d in loc.items()})
zh, en = loc.get("zh-CN"), loc.get("en-US")
check(isinstance(zh, dict) and set(zh) == {"views", "pages"} and "法庭" in str(title(zh, "views")),
      "zh-CN 只写面板标题（配置的中文以 _conf_schema.json 为准，不重复写）", zh)
check(all(isinstance(loc.get(k), dict) and set(loc[k]) == {"views", "pages"} for k in ("ja-JP", "ru-RU")),
      "ja-JP / ru-RU 只写面板标题（不然 4.29.4 的日语、俄语界面里显示成「panel」）")
em = ((en or {}).get("metadata") or {}) if isinstance(en, dict) else {}
check(str(em.get("display_name") or "").startswith("FatFish") and em.get("short_desc") and em.get("desc")
      and not CJK.search(str(em.get("display_name")) + str(em.get("short_desc")) + str(em.get("desc"))),
      "en-US 的 metadata：display_name「FatFish · …」、short_desc、desc 都在，是英文", em)
ec = ((en or {}).get("config") or {}) if isinstance(en, dict) else {}
want_cfg = {"court": {"enabled", "show_advanced"},  # 总开关组：收进「还要调别的」以前就翻好的两项留着
            "memory": {"enabled", "lessons", "plugin_name"},  # v0.6.0：记忆联动那一组（BE-CFG 也翻了）
            # v0.6.0：六项「每天上限」是高级项，但说明里加了「-1 = 不限」，一并翻了（别的高级项还是先不翻）
            "block": {"judge_daily_max", "dryrun_daily", "selftest_daily"},
            "fixup": {"judge_daily_max", "rewrite_daily_max", "web_daily_max"}}
for g, k, _ in common:
    want_cfg.setdefault(g, set()).add(k)
grp_ec = {g: v for g, v in ec.items() if g in GROUP}
got_cfg = {g: {k for k, v in (grp_ec.get(g) or {}).items() if isinstance(v, dict)} for g in grp_ec}
items_ok = all(isinstance(v, dict) and v.get("description") and v.get("hint") and set(v) <= {"description", "hint", "labels", "subtitles"}
               for g in grp_ec for v in (grp_ec.get(g) or {}).values() if isinstance(v, dict))
ess = ec.get("show_section") or {}
check(got_cfg == want_cfg and items_ok and all((ec.get(g) or {}).get("description") for g in want_cfg)
      and (ec.get("fixup") or {}).get("hint") and not (ec.get("court") or {}).get("hint")
      and set(ec) == set(want_cfg) | {"show_section"} and ess.get("description") and ess.get("hint")
      and len(ess.get("labels") or []) == len(SCHEMA["show_section"]["options"]),
      "en-US 的 config 正好是默认露出来的那几项 + 各组的 show_advanced + 「还要调别的」（labels 跟 options 一样多）+ 总开关组那两项"
      "+ 记忆联动三项 + 六项每天上限（高级项里只翻这六项，说明里有「-1 = 不限」）；每项都有 description 和 hint", (got_cfg, want_cfg, sorted(ec)))
check("First time" in str((ec.get("block") or {}).get("enabled", {}).get("hint", "")) and "First time" not in str((ec.get("fixup") or {}).get("hint", "")),
      "en-US：「第一次用」那句跟着挪到默认露出的第一项「开启拉黑庭」（十一.7）", (ec.get("block") or {}).get("enabled"))

# ═════════ H 发版材料 ═════════
print("\n[H .gitattributes、CI]")
ga = read(".gitattributes")
check(all(re.search(rf"(?m)^{re.escape(x)}\s+export-ignore\s*$", ga) for x in ("tests/", ".github/", "docs/"))
      and re.search(r"(?m)^\*\s+text=auto\s*$", ga) and not re.search(r"(?m)^(data|core|views)/?\s+export-ignore", ga),
      "市场下载包不带 tests/、.github/、docs/（export-ignore）；老的 text=auto 还在；data/（试判的情景）、core/、views/ 照常打包", ga)
wf = ROOT / ".github" / "workflows" / "test.yml"
wft = wf.read_text(encoding="utf-8") if wf.is_file() else ""
check(wft and all(s in wft for s in ("name: test", "contract:", "unit:", "e2e:", "tests/test_*.py", "tests/e2e*.py")),
      ".github/workflows/test.yml 在：契约检查、单测、e2e 三个任务都有", wf)
master = ROOT.parent / "_fishkit" / "ci_test.yml"
if master.is_file():
    check(wf.is_file() and wf.read_bytes() == master.read_bytes(), "跟主副本 _fishkit/ci_test.yml 逐字节一样（9 个插件一字不改）")
else:
    print("  [没测] 旁边没有主副本 _fishkit/ci_test.yml（插件自己的仓库里）：不比逐字节")
check((ROOT / "logo.png").is_file() and (ROOT / "LICENSE").is_file() and (ROOT / "data" / "court_cases.json").is_file(),
      "logo.png、LICENSE、试判的情景 data/court_cases.json 还在")

ok = sum(1 for c, _ in RES if c)
bad = [m for c, m in RES if not c]
print("\n" + "=" * 60 + f"\n  结果：{ok} 项过了" + (f"，{len(bad)} 项没过" if bad else "，全过"))
for m in bad:
    print("    -", m)
print("=" * 60)
sys.exit(1 if bad else 0)
