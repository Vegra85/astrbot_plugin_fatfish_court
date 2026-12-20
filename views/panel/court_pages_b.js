/* court_pages_b.js —— 法庭新面板的后五个页面（06 拉黑庭 / 07 教训库 / 08 记忆联动 / 09 花费 / 10 设置）
 *
 * 只依赖 court_panel.js 给的 P（契约 §4）和公开类名（§4）；不碰 #fp- 之类的内部 id、不引 FishPanel、
 * 不用浏览器存储 / 弹窗。撤销、删教训、清掉附属人、忘记某个人这些不可逆的：按钮只管发 op，后端第一次回确认码，
 * 外壳自动问一句、带码再调一次（P.btn / P.act 都是这个套路）。
 *
 * 数据字段以契约 §5 为准；新字段（kpi / memory / conf_panel）取不到时画空状态，不抛错。
 * 搜索框（立案记录 / 教训库）打完 300 毫秒自己重画并恢复焦点和光标；「按意思找」（data-ct-q="lm"）只管存值，点「查」才发。
 */
(function () {
  "use strict";

  var CP = window.CourtPanel;
  if (!CP || typeof CP.registerPages !== "function") return;

  // ───────── 常量（那些词照旧不改：冷却 / 永久不理 / 冷却过 / 一审 / 再审 / 二审 / 教训 / 范围 / 附属人）─────────
  var FIELDS = [["when", "什么情况"], ["wrong", "错的说法"], ["right", "对的说法"], ["basis", "依据"], ["topic", "话题词"]];
  var SCOPES = ["事", "人", "群"];
  var SCOPE_TIP = "事 = 到处用；人 = 只在附属人说话、或者有人 @ / 引用 / 提到他时用；群 = 只在记下它的那个群（私聊）里用";
  var LOCKED = "这一条里有打了码的字：先打开右上的「显示完整号码」再改（不然存回去的就是打码的字）";
  var WORDS = [
    ["冷却", "这段时间所有群和私聊都不理他；他冲机器人说的话只当证据收（机器人看不到、不回），到点自己恢复"],
    ["永久不理", "判了删除：所有群和私聊都不理、他再加好友自动拒绝"],
    ["冷却过", "冷却到点、没被删的人：再被立案直接二审"],
    ["一审", "第一次被立案：法官只判 放过 / 冷却"],
    ["再审", "冷却中他又冲机器人说了话：说完安静一阵再审，判 删除 / 不动"],
    ["二审", "冷却过的人再被立案：判 删除 / 保留"]
  ];
  var TRY_KINDS = ["立案", "没立成", "只冷却", "撤销", "清掉", "其他"];
  var MEM_STATUS = { ok: ["正常", "ok"], missing: ["未安装", "info"], error: ["出错", "bad"], off: ["关着", "info"] };

  // 这一页里的临时状态（刷新就回到默认；外壳重画时靠它撑住）
  var ui = {
    editing: null,        // 正在改哪条教训
    draft: {},            // 改了一半的字（字段 → 值）
    forget: {},           // 「忘记某个人」手填的字（按页面分开记）
    q: {},                // 搜索词（含 ui.q.lm = 「从 LivingMemory 召回」那个框）
    sel: {},              // 下拉筛选
    lm: { rows: null, err: "", note: "", busy: false, caption: "" }   // 召回 / 搜出来的结果
  };

  function F() { return window.CourtPanel; }
  function ST() { var p = F(); return (p && p.st) || {}; }
  function obj(x) { return x && typeof x === "object" ? x : {}; }
  function list(x) { return Array.isArray(x) ? x : []; }
  function num(x) { var v = Number(x); return isFinite(v) ? v : 0; }
  function has(o, k) { return o && typeof o === "object" && Object.prototype.hasOwnProperty.call(o, k); }

  // ───── 时间：钟点按 AstrBot 配的时区（后端给 tz_off；「几分钟前」用外壳的 P.ago）─────
  function p2(n) { return ("0" + n).slice(-2); }
  function tzDate(t) {
    var st = ST(), off = typeof st.tz_off === "number" ? st.tz_off : null;
    if (off == null) {
      var l = new Date(Number(t) * 1000);
      return { M: l.getMonth() + 1, D: l.getDate(), h: l.getHours(), m: l.getMinutes() };
    }
    var u = new Date((Number(t) + off) * 1000);
    return { M: u.getUTCMonth() + 1, D: u.getUTCDate(), h: u.getUTCHours(), m: u.getUTCMinutes() };
  }
  function stamp(t) {
    if (!t || !isFinite(Number(t))) return "";
    var x = tzDate(t);
    return p2(x.M) + "-" + p2(x.D) + " " + p2(x.h) + ":" + p2(x.m);
  }
  function when(P, t) {
    if (!t) return "";
    var n = Number(t);
    if (!isFinite(n) || n <= 0) return '<span class="cp-small cp-muted">' + P.esc(String(t)) + "</span>";
    return '<span title="' + P.esc(stamp(n)) + '">' + P.esc(P.ago(n) || stamp(n)) + "</span>";
  }
  function untilOf(P, t) {   // 「到 21:00（还有 1 小时 5 分）」：钟点按 AstrBot 的时区（不是今天的带上日期）
    if (!t) return "";
    var x = tzDate(t), y = tzDate(Date.now() / 1000);
    var txt = (x.M === y.M && x.D === y.D ? "" : p2(x.M) + "-" + p2(x.D) + " ") + p2(x.h) + ":" + p2(x.m);
    return P.until({ until: Number(t), until_text: txt });
  }

  // ───── 人（默认打码：名字首字 + 人#编码；开着「显示完整号码」时后端给原号）：外壳的 P.who 画 ─────
  function whoOf(P, e, key) {
    var st = ST();
    e = e || {};
    if (st.masked === false) return P.who({ raw_id: e.uid || key || "?", raw_name: e.name || "" });
    return P.who({ name: e.name || "", show: e.uid || "人#?" });
  }
  function refOf(e, key) { return (e && e.ref) || key || ""; }
  function unblockBtn(P, e, k) { return P.btn("撤销", { op: "unblock", ref: refOf(e, k) }, { cls: "danger" }); }
  function cell(html) { return { html: html }; }

  // ───── 工具条 / 表单格（用公开类名 cp-toolbar / cp-field / cp-field-label / cp-input / cp-select）─────
  function fieldHtml(P, label, control) {
    return '<label class="cp-field"><span class="cp-field-label">' + P.esc(label) + "</span>" + control + "</label>";
  }
  function searchBox(P, key, placeholder, value) {
    return fieldHtml(P, "搜索", '<input type="search" class="cp-input cp-search" data-ct-q="' + P.esc(key) +
      '" placeholder="' + P.esc(placeholder) + '" value="' + P.esc(value || "") + '" autocomplete="off">');
  }
  function selectBox(P, key, label, opts, value) {
    var cur = String(value == null ? "" : value);
    var o = list(opts).map(function (x) {
      var v = String(x[0]), t = String(x[1]);
      return '<option value="' + P.esc(v) + '"' + (v === cur ? " selected" : "") + ">" + P.esc(t) + "</option>";
    }).join("");
    return fieldHtml(P, label, '<select class="cp-select" data-ct-sel="' + P.esc(key) + '">' + o + "</select>");
  }
  function toolbar(P, left, right) {
    if (typeof P.toolbar === "function") {
      try {
        var h = P.toolbar(list(left), list(right));
        if (h) return h;
      } catch (e) { /* 退回自己画 */ }
    }
    return '<div class="cp-toolbar">' + list(left).join("") +
      (list(right).length ? '<div class="cp-btnrow">' + list(right).join("") + "</div>" : "") + "</div>";
  }
  function rawBtn(P, label, act, attrs, cls, why) {   // 页面自己处理的小按钮（不走后端）：点了外壳交回 addOnClick
    if (why) return P.btn(label, null, { why: why, cls: cls });
    return '<button type="button"' + (cls ? ' class="' + P.esc(cls) + '"' : "") +
      ' data-ct="' + P.esc(act) + '"' + (attrs || "") + ">" + P.esc(label) + "</button>";
  }
  function parseCnt(s) {   // 「1.2千 次」→ 1200（只给花费页的近 7 天兜底用）
    var m = /([0-9]+(?:\.[0-9]+)?)\s*(万|千|亿)?/.exec(String(s == null ? "" : s));
    if (!m) return 0;
    var n = Number(m[1]);
    if (!isFinite(n)) return 0;
    if (m[2] === "万") n *= 1e4; else if (m[2] === "千") n *= 1e3; else if (m[2] === "亿") n *= 1e8;
    return Math.round(n);
  }
  function reloadAt(st) { return ((st && st.wheres) || {}).reload || "插件卡片底部的刷新图标（重载插件）"; }
  function after(p, fn, bad) {   // P.act 正忙时可能回 null（旧外壳就是这么写的）：别对着 null 挂 then
    if (p && typeof p.then === "function") p.then(fn, bad || function () { });
    return p;
  }
  // KPI 卡一律走外壳的 P.kpis：4 张 P.kpis(list)，3 列（6 张 → 3+3；5 张 → 3+2 且第二行补满）P.kpis(list, { cols: 3 })
  function kpiGrid(P, items) { return P.kpis(items, { cols: 3 }); }

  // ───── 搜索框打字后的重画（第七条：教训库 / 立案记录以前打字没反应）─────
  // 这两页只在 15 秒轮询 / 手动操作时重画，而输入框有焦点时外壳又暂停轮询 → 打完 300 毫秒自己 reload 一次。
  // 「按意思找」（data-ct-q="lm"）有「查」按钮，保持只管存值。
  var qTimers = {};
  function queryPageOf(qk) { return qk === "tries" ? "block" : (qk === "lessons" ? "lessons" : ""); }
  function restoreQueryFocus(qk) {
    // 重画后焦点掉回 body 才恢复（用户已经点了「全选本页」/ 别的地方就不抢），光标放到末尾
    var a = document.activeElement;
    if (a && a !== document.body) return;
    var i = null;
    try { i = document.querySelector('[data-ct-q="' + String(qk).replace(/["\\]/g, "") + '"]'); } catch (e) { i = null; }
    if (!i) return;
    try { i.focus(); var n = String(i.value || "").length; i.setSelectionRange(n, n); } catch (e) { /* 老浏览器 */ }
  }
  function onQueryInput(qk) {
    var want = queryPageOf(qk);
    if (!want) return;
    if (qTimers[qk]) clearTimeout(qTimers[qk]);
    qTimers[qk] = setTimeout(function () {
      qTimers[qk] = null;
      var f = F();
      if (!f || String(f.page || "") !== want) return;   // 已经切页了：这一下作废，别盖到别的页上
      var pr = f.reload();
      if (pr && typeof pr.then === "function") pr.then(function () { restoreQueryFocus(qk); }, function () { });
    }, 300);
  }

  // ═════════════════════ 06 拉黑庭 ═════════════════════
  // 到上限以后干什么：后端给的是内部枚举（release / cool），翻成人话；已经是中文就原样显示
  var CAP_ACTION_TEXT = { release: "不立案（照常回他）", cool: "只冷却、不判" };
  function capActionText(x) {
    var s = String(x == null ? "" : x).trim();
    if (!s) return "";
    if (CAP_ACTION_TEXT[s]) return CAP_ACTION_TEXT[s];
    return /[^\x00-\x7f]/.test(s) ? s : "";   // 认不出的英文枚举：别硬翻，退回通用说法
  }

  function blockKpis(P, st) {
    var b = obj(st.block), k = obj(st.kpi), c = obj(st.cards);
    var cooling = has(k, "cooling") ? num(k.cooling) : Object.keys(obj(b.cooling)).length;
    var blocked = has(k, "blocked") ? num(k.blocked) : Object.keys(obj(b.blocked)).length;
    var cooled = has(k, "cooled") ? num(k.cooled) : Object.keys(obj(b.cooled)).length;
    var today = has(k, "cases_today") ? num(k.cases_today) : num(obj(c.cases).n);
    var limit = num(obj(c.cases).limit);   // 开庭上限（block.court_daily，不在「-1 = 不限」那六项里）：正数 = 每天最多这么多次；0 = 不开庭
    return P.kpis([
      { label: "冷却中", value: P.fmt(cooling), sub: "这一段所有群和私聊都不理" },
      { label: "永久不理", value: P.fmt(blocked), sub: "判了删除的" },
      { label: "冷却过", value: P.fmt(cooled), sub: "再被立案直接二审" },
      { label: "今天开庭", value: (P.fmtInt ? P.fmtInt(today) : P.fmt(today)) + (limit > 0 ? " / " + (P.fmtInt ? P.fmtInt(limit) : P.fmt(limit)) : " / 0（不开庭）"),
        sub: capActionText(b.cap_action) ? "到上限以后：" + capActionText(b.cap_action) : "到上限今天就不再立案" }
    ]);
  }

  function holdOf(b, e) {   // 他这个案子还在审理中？（冷却占位的时候显示「审理中」）
    var cs = list(b.cases), cid = obj(e).case;
    for (var i = 0; i < cs.length; i++) {
      if (cs[i] && cs[i].id && cs[i].id === cid) return cs[i].state === "审理中";
    }
    return false;
  }

  function ignoredCard(P, st) {
    var b = obj(st.block), cool = obj(b.cooling), blk = obj(b.blocked);
    var rows = [];
    Object.keys(cool).forEach(function (k) {
      var e = obj(cool[k]), hold = holdOf(b, e);
      var extra = [e.where ? P.esc(e.where) : "", e.by ? P.esc(e.by) + " 立案" : "",
        e.case ? "案子 " + P.esc(e.case) : ""].filter(Boolean).join(" · ");
      rows.push([
        cell(whoOf(P, e, k)),
        cell(P.chip(hold ? "审理中" : "冷却中", "bad")),
        cell(P.esc(untilOf(P, e.until)) || "—"),
        cell((e.why ? P.esc(e.why) : "—") + (extra ? '<div class="cp-small cp-muted">' + extra + "</div>" : "")),
        cell(unblockBtn(P, e, k))
      ]);
    });
    Object.keys(blk).forEach(function (k) {
      var e = obj(blk[k]);
      var extra = [e.where ? P.esc(e.where) : "", e.case ? "案子 " + P.esc(e.case) : ""].filter(Boolean).join(" · ");
      rows.push([
        cell(whoOf(P, e, k)),
        cell(P.chip("永久不理", "bad")),
        cell(e.t ? P.esc(P.ago(e.t)) + "起" : "—"),
        cell((e.why ? P.esc(e.why) : "—") + (extra ? '<div class="cp-small cp-muted">' + extra + "</div>" : "")),
        cell(unblockBtn(P, e, k))
      ]);
    });
    if (!rows.length) {
      return P.card(P.empty("现在没有不理的人：没人在冷却，也没人被永久不理。"), { title: "现在不理的人" });
    }
    return P.card(P.table(["谁", "现在", "到几点", "原因", ""], rows, { empty: "现在没有不理的人。" }) +
      P.help("冷却中 = 这段时间所有群和私聊都不理他，他冲机器人说的话只当证据收，到点自己恢复；永久不理 = 判了删除。" +
        "「撤销」= 马上解除（先给你看会动哪些、会不会私聊告诉他，确认了才撤）。", { key: "block_ignored_help" }),
      { title: "现在不理的人（" + rows.length + " 个）", sub: "冷却中 + 永久不理；「撤销」先给你看会动哪些，确认了才撤" });
  }

  function cooledCard(P, st) {
    var b = obj(st.block), cooled = obj(b.cooled), ks = Object.keys(cooled);
    if (!ks.length) return P.card(P.empty("还没有冷却过的人。"), { title: "冷却过" });
    var rows = ks.map(function (k) {
      var e = obj(cooled[k]);
      var also = e.also ? ("他还在" + e.also + "：「清掉」只清冷却过、不解除" + e.also + "，要解除用「撤销」") : "";
      var clearBtn = e.also ? P.btn("清掉", null, { why: also, cls: "mini" }) :
        P.btn("清掉", { op: "clear_cooled", ref: refOf(e, k) }, { cls: "mini", ask: {
          title: "清掉他的「冷却过」？", ok: "清掉",
          lines: ["只清「冷却过」：以后再被立案从一审开始", "不解除永久不理 / 冷却，不记撤销，也不通知他", "要解除名单请用「撤销」"] } });
      return [
        cell(whoOf(P, e, k)),
        cell(P.chip("冷却过 " + num(e.n || 1) + " 次", "") +
          (e.expired ? " " + P.chip("已过期：再被立案从一审开始", "info") : "") +
          (e.also ? " " + P.chip("也在" + e.also, "bad") : "")),
        cell(e.last ? P.esc(P.ago(e.last)) + "到期" : "—"),
        cell(clearBtn + " " + unblockBtn(P, e, k) + (also ? '<div class="cp-small cp-muted">' + P.esc(also) + "</div>" : ""))
      ];
    });
    return P.card(P.table(["谁", "状态", "到期", ""], rows, { empty: "还没有冷却过的人。" }) +
      P.help("「清掉」只清「冷却过」（以后从一审开始，不通知他）；「撤销」解除名单、之前的都不算。", { key: "block_cooled_help" }),
      { title: "冷却过（" + ks.length + " 个）" });
  }

  function triesCard(P, st) {
    var b = obj(st.block), all = list(b.tries).slice().reverse();
    var q = String(ui.q.tries || "").trim().toLowerCase();
    var kind = String(ui.sel.tries || "");
    var rows = all.filter(function (x) {
      x = obj(x);
      if (kind && String(x.kind || "其他") !== kind) return false;
      if (!q) return true;
      return [x.by, x.uid, x.name, x.why, x.res, x.why_not, x.where, x.kind]
        .join(" ").toLowerCase().indexOf(q) >= 0;
    });
    var trs = rows.map(function (x) {
      x = obj(x);
      var k = x.kind || "其他";
      var tone = k === "没立成" ? "bad" : (k === "立案" || k === "只冷却" ? "warn" : (k === "撤销" || k === "清掉" ? "ok" : ""));
      var target = x.uid ? whoOf(P, x, "") : (x.name ? P.esc(x.name) + '<span class="cp-small cp-muted">（没认出是谁）</span>' : "—");
      return [
        cell(when(P, x.t)),
        P.esc(x.by || "管理员"),
        cell(target),
        cell(P.chip(k, tone) + (x.why_not ? ' <span class="cp-small cp-muted">' + P.esc(x.why_not) + "</span>" : ""))
      ];
    });
    var table = P.table(["时间", "谁立案", "对谁", "结果"], trs, {
      empty: all.length ? "这个搜索 / 筛选下没有记录。" : "还没有立案记录。",
      moreKey: "block_tries",
      more: function (i) {
        var x = obj(rows[i]), h = "";
        if (x.why) h += '<div class="cp-small">原因：' + P.esc(x.why) + "</div>";
        if (x.res) h += '<div class="cp-small cp-muted">结果：' + P.esc(x.res) + "</div>";
        return h || '<div class="cp-small cp-muted">没有更多详情。</div>';
      }
    });
    var tools = toolbar(P, [
      searchBox(P, "tries", "搜原因 / 结果 / 谁", ui.q.tries || ""),
      selectBox(P, "tries", "结果", [["", "全部"]].concat(TRY_KINDS.map(function (k) { return [k, k]; })), kind)
    ], [rawBtn(P, "刷新", "refresh", "", "")]);
    return P.card(tools + table, {
      title: "立案记录",
      sub: "每次有人（模型 / 管理员）想把谁交给拉黑庭都记一笔，没立成的写原因；撤销、清掉也记在这里",
      right: P.chip(list(b.tries).length + " 条", "info") });
  }

  function appealsCard(P, st) {
    var ap = list(obj(st.block).appeals);
    if (!ap.length) {
      return P.card(P.empty("还没有人申诉。"), {
        title: "申诉",
        sub: "他私聊「/申诉 理由」或加好友时写的话；法庭不审申诉，要撤就点「现在不理的人」里的「撤销」" });
    }
    var rows = ap.map(function (a) {
      a = obj(a);
      return [
        cell(when(P, a.t)),
        cell(whoOf(P, a, "")),
        cell(P.chip(a.src || "申诉", "") + (a.sent === 0 ? " " + P.chip("没私聊通知到管理员", "warn") : "")),
        cell("「" + P.esc(a.text || "（没写理由）") + "」" +
          (a.case ? '<div class="cp-small cp-muted">案子 ' + P.esc(a.case) + "</div>" : "") +
          (a.state ? '<div class="cp-small cp-muted">当时：' + P.esc(a.state) + "</div>" : ""))
      ];
    });
    return P.card(P.table(["时间", "谁", "从哪来", "说了什么"], rows, { empty: "还没有人申诉。" }) +
      P.help("他私聊「/申诉 理由」或加好友时写的话；法庭不审申诉，要撤就点「现在不理的人」里的「撤销」。", { key: "block_appeal_help" }),
      { title: "申诉（" + rows.length + " 条）" });
  }

  function wordsDetail(P) {
    var body = "<ul>" + WORDS.map(function (w) {
      return "<li><b>" + P.esc(w[0]) + "</b>：" + P.esc(w[1]) + "</li>";
    }).join("") + "</ul>";
    return P.detail("这些词什么意思", body, { open: false });
  }

  function forgetBody(P, key) {
    return '<div data-ct-forget-card="' + P.esc(key) + '">' +
      '<div class="cp-small cp-muted">跟指令「/法庭 忘记」一样：纠错庭里他指出的、关于他的、提到他名字或 QQ 号的教训，他的案子和核对结果；' +
      "拉黑庭里记的他的话、线索、申诉。永久不理 / 冷却的名单还留着他的号（不然删数据 = 解封），名字、原因、原话抹掉。" +
      "删了就找不回来；群友也可以自己发「/纠错 忘记我」。</div>" +
      toolbar(P, [
        fieldHtml(P, "QQ 号或 人#编码", '<input type="text" class="cp-input" data-ct-forget="' + P.esc(key) +
          '" maxlength="20" autocomplete="off" placeholder="QQ 号或 人#编码" value="' + P.esc(ui.forget[key] || "") + '">'),
        rawBtn(P, "忘记他（删他的数据）", "forget", ' data-src="' + P.esc(key) + '"', "danger")
      ], []) +
      '<div class="cp-small cp-muted">先给你看会删多少，确认了才删。</div></div>';
  }

  function renderBlock(el, st, P) {
    var b = obj(st.block), h = "";
    if (b.broken) {
      h += P.item({
        title: "拉黑庭的存档" + b.broken,
        tone: "bad",
        body: "这次只读不写（不立案）。修好、或者删掉 block.json，再点" + P.esc(reloadAt(st)) + "。"
      });
    }
    h += blockKpis(P, st);
    h += ignoredCard(P, st);
    h += cooledCard(P, st);
    h += triesCard(P, st);
    h += appealsCard(P, st);
    h += wordsDetail(P);
    h += P.card(forgetBody(P, "block"), { title: "忘记某个人（删他的数据，两个庭一起删）" });
    el.innerHTML = h;
  }

  // ═════════════════════ 07 教训库 ═════════════════════
  function lessonScopeCounts(st) {   // 范围 KPI 只算在用的（跟「教训在用」一个口径；淡出的不算）
    var ls = list(obj(st.lessons).lessons), out = { "事": 0, "人": 0, "群": 0 };
    if (ls.length) {
      ls.forEach(function (x) {
        x = obj(x);
        if (x.faded) return;
        var sc = SCOPES.indexOf(x.scope) >= 0 ? x.scope : "事";
        out[sc] += 1;
      });
      return out;
    }
    var c = obj(obj(st.counts).scope);
    out["事"] = num(c["事"]); out["人"] = num(c["人"]); out["群"] = num(c["群"]);
    return out;
  }
  function lessonsKpis(P, st) {
    var k = obj(st.kpi), c = obj(st.counts), sc = lessonScopeCounts(st);
    var live = has(k, "lessons_live") ? num(k.lessons_live) : num(c.live);
    var faded = has(k, "lessons_faded") ? num(k.lessons_faded) : Math.max(0, num(c.all) - num(c.live));
    var items = [
      { label: "教训在用", value: P.fmt(live), sub: "现在还给模型看" },
      { label: "已淡出", value: P.fmt(faded), sub: "太久没碰到 / 没用到" },
      { label: "范围：事", value: P.fmt(num(sc["事"])), sub: "到处用（淡出的不算）" },
      { label: "范围：人", value: P.fmt(num(sc["人"])), sub: "只对附属人用（淡出的不算）" },
      { label: "范围：群", value: P.fmt(num(sc["群"])), sub: "只在那个群里用（淡出的不算）" }
    ];
    if (has(k, "lessons_today") && k.lessons_today != null) {
      items.push({ label: "今天新增", value: P.fmt(num(k.lessons_today)), sub: "今天记下的教训" });
    }
    return kpiGrid(P, items);   // 6 张排成 3 列两行（.cp-kpis 默认 4 列，第二行只放 2 张会空一半）
  }

  function lessonCard(P, st, x) {
    x = obj(x);
    var fact = (x.kind || "事实") === "事实";
    var id = String(x.id == null ? "" : x.id);
    var kind = x.kind || "事实";
    var body = fact
      ? (x.when ? P.esc(x.when) + "：" : "") + "说「" + P.esc(x.wrong || "") + "」→ 对的是「" + P.esc(x.right || "（没写）") + "」"
      : P.esc(x.when || "") + "：要" + P.esc(x.right || "");

    // 种类写在卡标题上（不再重复一枚同样的 chip）；其余都是卡片右侧 / 标题旁边的小标签
    var chips = (x.faded ? " " + P.chip("已淡出", "bad") : "") +
      (fact && x.scope ? " " + P.chip("范围：" + (SCOPES.indexOf(x.scope) >= 0 ? x.scope : "事"), x.scope === "事" ? "" : "warn") : "") +
      (fact && x.scope === "群" && x.where ? ' <span class="cp-small cp-muted">' + P.esc(x.where) + "</span>" : "") +
      (x.about_uid ? ' <span class="cp-small">关于 ' + whoOf(P, { uid: x.about_uid, name: x.about_name }, "") + "</span>" : "") +
      (x.private ? " " + P.chip("私聊里的", "") : "");
    var meta = '<span class="cp-small cp-muted">' + P.esc(stamp(x.last || x.t) || "—") + " · " +
      P.esc(String(num(x.n || 1))) + " 次 · 给看过 " + P.esc(String(num(x.used))) + " 次" +
      (x.src ? " · 来源：" + P.esc(x.src) : "") + "</span>" +
      (x.edited ? " " + P.chip("改过", "info") : "");

    var lock = !!st.masked && !!x.mask_edit;
    var editBtn = lock ? P.btn("改", null, { why: LOCKED }) :
      rawBtn(P, "改", "edit-lesson", ' data-id="' + P.esc(id) + '"', "");
    var scopeSel = fact && x.scope
      ? '<select class="cp-select" data-ct-scope="' + P.esc(id) + '">' +
        SCOPES.map(function (s) {
          var label = s === "事" ? "事（到处用）" : (s === "人" ? "人（只对附属人）" : "群（只在这个群）");
          return '<option value="' + s + '"' + (s === x.scope ? " selected" : "") +
            (s === "人" && !x.about_uid ? " disabled" : "") + ">" + P.esc(label) + "</option>";
        }).join("") + "</select>"
      : "";
    var aboutBtn = fact && x.about_uid && x.about_ref
      ? P.btn("清掉附属人", { op: "about_clear", id: id, ref: x.about_ref }, { cls: "danger mini" })
      : "";
    var menu = P.menu(P.btn("删", { op: "del", id: id }, { cls: "danger mini" }) + aboutBtn, { key: "more:" + id });

    var form = "";
    if (ui.editing === id) {
      var draft = obj(ui.draft);
      form = '<div class="cp-grid2">' + FIELDS.map(function (f) {
        var v = has(draft, f[0]) ? draft[f[0]] : (x[f[0]] || "");
        // 「错的说法 / 对的说法」常常是整句：单行 input 在手机上只能看到前半截，换成 3 行文本框
        var long = (f[0] === "wrong" || f[0] === "right");
        return fieldHtml(P, f[1], long
          ? '<textarea class="cp-input cp-textarea" rows="3" data-f="' + f[0] +
            '" data-orig="' + P.esc(x[f[0]] || "") + '">' + P.esc(v) + "</textarea>"
          : '<input type="text" class="cp-input" data-f="' + f[0] +
            '" data-orig="' + P.esc(x[f[0]] || "") + '" value="' + P.esc(v) + '">');
      }).join("") + "</div>" +
        '<div class="cp-btnrow">' + rawBtn(P, "保存", "save-lesson", ' data-id="' + P.esc(id) + '"', "pri") +
        " " + rawBtn(P, "算了", "cancel-lesson", "", "") +
        '<span class="cp-small cp-muted">只存改过的那几项</span></div>';
    }

    // 标题 + 小标签一行靠左，范围下拉 + 改 + 更多 ▾ 一行靠右（.cp-field 是外壳给的表单格，放得下就同一行，窄了才换行）
    return '<div class="cp-card" data-id="' + P.esc(id) + '">' +
      '<div class="cp-card-h">' +
      '<div class="cp-toolbar-l"><div class="cp-card-title">' + P.esc(kind) + "</div>" + chips + meta + "</div>" +
      (scopeSel ? '<label class="cp-field" title="' + P.esc(SCOPE_TIP) + '">' + scopeSel + "</label>" : "") +
      '<div class="cp-card-right">' + editBtn + menu + "</div></div>" +
      '<div class="cp-card-body"><div class="cp-stack">' +
      "<div>" + body + "</div>" +
      (x.basis ? '<div class="cp-small cp-muted">依据：' + P.esc(x.basis) + "</div>" : "") +
      form +
      "</div></div></div>";
  }

  function recentChecksCard(P, st) {
    var cs = list(st.cases);
    if (!cs.length) return P.card(P.empty("最近没有人说它说错了。"), { title: "最近的核对" });
    var rows = cs.map(function (r) {
      r = obj(r);
      var ck = r.check && typeof r.check === "object" ? r.check : null;
      var res = ck ? (ck.real ? ("核对：" + (ck.verdict || "")) : "核对：不算纠正") : "没核对";
      var flag = ck && ck.real && ck.verdict === "错了" ? " " + P.chip("确实错了", "bad")
        : (ck && ck.real && ck.verdict === "没错" ? " " + P.chip("没说错", "ok") : "");
      return [
        cell(when(P, r.t)),
        cell(P.esc(r.where || "")),
        cell(whoOf(P, r, "") + (r.admin ? ' <span class="cp-small cp-muted">（管理员）</span>' : "")),
        cell(P.esc(r.his || "")),
        cell(P.esc(res) + flag + (r.given ? " " + P.chip("给模型看过", "info") : ""))
      ];
    });
    return P.card(P.table(["时间", "在哪", "谁", "他说了", "核对"], rows, {
      empty: "最近没有人说它说错了。",
      moreKey: "recent_checks",
      more: function (i) {
        var r = obj(cs[i]), ck = r.check && typeof r.check === "object" ? r.check : null, h = "";
        h += '<div class="cp-small">质疑的是它这句：「' + P.esc(r.her || "") + "」</div>";
        if (ck && ck.basis) h += '<div class="cp-small cp-muted">依据：' + P.esc(ck.basis) + "</div>";
        if (ck && ck.why) h += '<div class="cp-small cp-muted">为什么这么判：' + P.esc(ck.why) + "</div>";
        if (r.reply) h += '<div class="cp-small cp-muted">它回的是：「' + P.esc(r.reply) + "」</div>";
        return h;
      }
    }), { title: "最近的核对", sub: "有人指出它说错了、判断模型核对过的那几次" });
  }

  function liveCard(P, st) {
    var lv = list(st.live), ev = list(st.events);
    var rows = lv.map(function (r) {
      r = obj(r);
      return [
        cell(P.esc(r.where || "")),
        cell(whoOf(P, r, "")),
        cell(P.esc(String(num(r.fails))) + " 次"),
        cell((r.con ? P.chip(r.con, "") + " " : "") + (r.stop_left
          ? P.chip("停着，还有 " + Math.ceil(num(r.stop_left) / 60) + " 分钟", "bad") : "") +
          '<div class="cp-small cp-muted">最后一次：' + P.esc(r.last || "") + "</div>"),
        cell(P.btn("解除", { op: "clear", ref: r.ref || "", cref: r.cref || "" }))
      ];
    });
    var evRows = ev.map(function (e) {
      e = obj(e);
      return [cell(when(P, e.t)), P.esc(e.where || ""), cell(whoOf(P, e, "")), P.esc(e.kind || ""), P.esc(e.text || "")];
    });
    var body = P.table(["在哪", "谁", "没过", "现在", ""], rows, { empty: "现在没有在纠错的（验证程序判它没过才会有）。" }) +
      (evRows.length ? '<div class="cp-small cp-muted">最近的事：</div>' +
        P.table(["时间", "在哪", "谁", "什么", "说了什么"], evRows, { empty: "没有。" }) : "");
    return P.card(body, { title: "格式 / 验证要求" });
  }

  function renderLessons(el, st, P) {
    var lv = obj(st.lessons), all = list(lv.lessons);
    var q = String(ui.q.lessons || "").trim().toLowerCase();
    var scope = String(ui.sel.lessons || "");
    var kind = String(ui.sel.lessons_kind || "");
    var rows = all.filter(function (x) {
      x = obj(x);
      if (scope && String(x.scope || "") !== scope) return false;
      if (kind && String(x.kind || "事实") !== kind) return false;
      if (!q) return true;
      return [x.when, x.wrong, x.right, x.basis, x.topic, x.src, x.about_name]
        .join(" ").toLowerCase().indexOf(q) >= 0;
    });
    var h = lessonsKpis(P, st);
    var tools = toolbar(P, [
      searchBox(P, "lessons", "搜错的说法 / 对的说法 / 依据 / 话题词", ui.q.lessons || ""),
      selectBox(P, "lessons", "范围", [["", "全部"]].concat(SCOPES.map(function (s) { return [s, s]; })), scope),
      selectBox(P, "lessons_kind", "种类", [["", "全部"], ["事实", "事实"], ["格式", "格式"]], kind)
    ], [rawBtn(P, "刷新", "refresh", "", "")]);
    h += P.card(tools, { title: "教训", sub: "共 " + all.length + " 条，现在列出 " + rows.length + " 条" });
    h += '<div class="cp-stack">' + (rows.length ? rows.map(function (x) { return lessonCard(P, st, x); }).join("") :
      P.empty(all.length ? "这个搜索 / 筛选下没有教训。" : "还没有教训。有人指出它说错了、核对下来它确实错了，就会记一条。")) + "</div>";
    h += P.help("真错了才记（判断模型核对过、它确实错了；或者验证程序那种场合连着没过）。同一件事会合并；" +
      (lv.lesson_days == null ? "-" : num(lv.lesson_days)) + " 天没碰到、没用到就淡出（淡出的不再给模型看）。" +
      "每一条都能改、能删（删要再确认一次）。范围：" + SCOPE_TIP + "。", { key: "lessons_help" });
    h += '<div class="cp-grid2">' + recentChecksCard(P, st) + liveCard(P, st) + "</div>";
    el.innerHTML = h;
  }

  // ═════════════════════ 08 记忆联动 ═════════════════════
  function peerCard(P, p, m) {
    var x = obj(p), id = String(x.id || ""), title = String(x.title || id || "同类插件");
    var st_ = String(x.status || ""), lab = MEM_STATUS[st_] || ["未知", "info"];
    // 状态的药丸只写短词（未安装 / 出错 / 关着）；后端那句长的（「没装 LivingMemory（装上并在它那边配好模型…）」）
    // 放到卡片正文第一行 —— 塞进药丸里会在真环境那种窄卡片里折成好几行（真机截图看出来的）
    var chips = P.chip(lab[0], lab[1]) + " " + P.chip(x.delegated ? "已委托" : "未委托", x.delegated ? "ok" : "");
    var why = String(x.status_text || "");
    var mode = x.mode ? ("适配器 " + x.mode) : (st_ === "missing" ? "没装" : "没跟法庭对接（各管各的）");
    var isLM = x.mode === "fatfish_court_memory_bridge" || /livingmemory/i.test(id + " " + title);
    // 复制面板地址：AstrBot 的 open_config 认插件目录名（m.plugin.id），不是展示名（m.plugin.name）
    var plugO = obj(obj(m).plugin), plug = String(plugO.id || plugO.name || "");
    var ready = st_ === "ok" || st_ === "ready";   // 后端就绪时给的是 "ok"（旧夹具写过 "ready"，两个都认）
    var btn = "";
    if (isLM && ready) btn = P.btn("立即同步", { op: "lm_sync" }, { cls: "pri mini" });
    else if (isLM && plug) btn = P.copyLink("/extension?open_config=" + plug, { label: "复制面板地址", short: true });
    return '<div class="cp-card"><div class="cp-card-h"><div class="cp-card-title">' + P.esc(title) + "</div>" +
      '<div class="cp-card-right">' + chips + "</div></div>" +
      '<div class="cp-card-body"><div class="cp-stack">' +
      (why && why !== lab[0] ? '<div class="cp-small">' + P.esc(why) + "</div>" : "") +
      '<div class="cp-small' + (why && why !== lab[0] ? " cp-muted" : "") + '">' + P.esc(x.desc || "") + "</div>" +
      '<div class="cp-mono cp-small cp-muted">' + P.esc(mode) + "</div>" +
      (btn ? '<div class="cp-btnrow">' + btn + "</div>" : "") +
      "</div></div></div>";
  }

  function memoryKpis(P, st, m) {
    var k = obj(st.kpi), c = obj(m.counts);
    var local = has(k, "lm_local") ? num(k.lm_local) : num(c.local_blocks);
    var mirrored = has(k, "lm_mirrored") ? num(k.lm_mirrored) : num(c.mirrored_blocks);
    var pending = has(k, "lm_pending") ? num(k.lm_pending) : num(c.pending);
    var failed = has(k, "lm_failed") ? num(k.lm_failed) : num(c.failed);
    var rem = has(k, "lm_remembered") ? k.lm_remembered : undefined;
    var remOk = rem != null && rem !== "" && isFinite(Number(rem));
    return [
      { label: "本地拉黑记录", value: P.fmt(local), sub: "法庭自己存着的名单" },
      { label: "已镜像到 LM", value: P.fmt(mirrored), sub: "LivingMemory 那边也记着的" },
      { label: "LM 还记着的名单", value: remOk ? P.fmt(Number(rem)) : "—", sub: remOk ? "从 LivingMemory 数出来的" : "拿不到" },
      { label: "待同步", value: P.fmt(pending), sub: "下一次同步会推过去", tone: pending ? "warn" : "" },
      { label: "同步失败", value: P.fmt(failed), sub: "上次没推过去的", tone: failed ? "bad" : "" }
    ];
  }

  function syncCard(P, m) {
    var rows = [
      { name: "上次成功同步", detail: m.last_ok ? P.ago(m.last_ok) : "还没成功过",
        chip: { text: m.last_ok ? "成功过" : "还没", tone: m.last_ok ? "ok" : "info" } },
      { name: "上次出错", detail: m.last_error || "没有",
        chip: { text: m.last_error ? "出过错" : "没有", tone: m.last_error ? "bad" : "ok" } },
      { name: "连续失败", detail: P.fmt(num(m.consecutive_fail)) + " 次（连着 5 次先暂停 10 分钟）",
        chip: { text: num(m.consecutive_fail) ? "在涨" : "0 次", tone: num(m.consecutive_fail) ? "warn" : "" } }
    ];
    if (m.paused_until) {
      rows.push({ name: "暂停", detail: untilOf(P, m.paused_until) || "—", chip: { text: "先停着", tone: "warn" } });
    }
    var scope = obj(m.scope), mode = String(scope.mode || "");
    if (mode) {   // 后端新给的：名单 / 教训写到哪个作用域（按会话 / 全局 / 按人）
      var label = mode === "global" ? "全局" : (mode === "user" ? "按人" : "按会话");
      rows.push({ name: "写到哪儿", detail: String(scope.text || ""), chip: { text: label, tone: "info" } });
    }
    // notes：每条一句实话，不是错；空数组就不画
    var notes = list(m.notes).filter(function (n) { return n != null && String(n).trim(); });
    var body = (notes.length ? '<div class="cp-stack">' + notes.map(function (n) {
      return '<p class="cp-note cp-small">' + P.esc(String(n)) + "</p>";
    }).join("") + "</div>" : "") +
      '<div class="cp-check-list">' + rows.map(function (r) { return P.checkRow(r); }).join("") + "</div>";
    var right = P.btn("立即同步", { op: "lm_sync" }, { cls: "pri mini" }) + " " +
      P.btn("全量重新同步", { op: "lm_sync", full: true }, { cls: "mini", ask: {
        title: "全量重新同步？", ok: "重新同步",
        lines: ["把所有该镜像的重新推一遍，跟 LivingMemory 对一次账", "多花一点时间，不花钱"] } });
    return P.card(body, { title: "同步状态", sub: "本地存档永远是唯一的真相；LivingMemory 只是镜像", right: right });
  }

  // 「从 LivingMemory 召回」：不只把名单 / 教训写进去，还要能读回来（用户 12-19 明确要求）
  function recallWhy(status, m) {
    if (status === "missing") return "没装 LivingMemory：装好、在它那边配好模型，法庭认出来就能召回";
    if (status === "off") return "联动关着：把「跟 LivingMemory 联动」打开以后就能召回";
    if (status === "error") return "跟 LivingMemory 连不上：先看上面写的出错原因";
    return "还没认出 LivingMemory：它会自动重认，认出以后就能召回";
  }

  // LivingMemory 那边的 state 是内部码：block = cool / blocked / cooled（可能 "cooled+blocked" 这种组合），
  // lesson = 范围（事 / 人 / 群）。别把内部码直接甩给用户。
  var LM_STATE_TEXT = { cool: "冷却中", cooling: "冷却中", blocked: "永久不理", cooled: "冷却过" };
  function recallStateChip(P, r) {
    var s = String(r.state || "").trim();
    if (r.kind === "lesson") {
      var scope = SCOPES.indexOf(s) >= 0 ? s : (s || "事");
      return P.chip("范围：" + scope, "ok");
    }
    if (!s) return "";
    return s.split("+").map(function (x) {
      var t = String(x || "").trim();
      if (!t) return "";
      var txt = LM_STATE_TEXT[t] || t;   // 认不出来的原样显示（别吞掉信息）
      var tone = txt === "冷却中" || txt === "永久不理" ? "bad" : (txt === "冷却过" ? "warn" : "");
      return P.chip(txt, tone);
    }).filter(Boolean).join(" ");
  }

  function recallResultsHtml(P) {
    var x = obj(ui.lm);
    var cap = x.caption ? '<div class="cp-small cp-muted">' + P.esc(x.caption) + "</div>" : "";
    var body;
    if (x.err) {
      body = P.chip("没拿到结果", "bad") + ' <span class="cp-small">' + P.esc(x.err) + "</span>";
    } else if (x.busy) {
      body = P.empty("正在 LivingMemory 里找……");
    } else if (x.rows == null) {
      body = P.empty(x.note || "还没召回：点上面两个按钮，或者写一句「按意思找」。");
    } else if (!x.rows.length) {
      body = P.empty("LivingMemory 里没有法庭写的条目（还没同步过，或者它那边已经忘了）");
    } else {
      var rows = x.rows.map(function (r) {
        r = obj(r);
        var kind = r.kind === "lesson" ? "教训" : (r.kind === "block" ? "拉黑记录" : "");
        var bits = "";
        if (r.why) bits += '<div class="cp-small cp-muted">' + P.esc(r.why) + "</div>";
        if (r.case) bits += '<div class="cp-small cp-muted">案子 ' + P.esc(r.case) + "</div>";
        return [
          cell(kind ? P.chip(kind, "") : ""),
          cell(recallStateChip(P, r)),
          cell(r.who ? P.esc(r.who) : '<span class="cp-muted">—</span>'),
          cell(r.until ? P.esc(untilOf(P, r.until)) : '<span class="cp-muted">—</span>'),
          cell(P.esc(r.content || "") + bits),
          cell(when(P, r.t))
        ];
      });
      body = P.table(["种类", "状态", "谁", "到几点", "内容", "时间"], rows, { empty: "没有条目。" });
    }
    return cap ? '<div class="cp-stack">' + cap + body + "</div>" : body;
  }
  function fillLm(P) {
    var box = document.querySelector("[data-ct-lmres]");
    if (box) box.innerHTML = recallResultsHtml(P);
  }

  function lmRecallCard(P, m, status) {
    var ready = status === "ready";
    var why = ready ? "" : recallWhy(status, m);
    function actBtn(label, act, attrs, cls) {
      if (why) return P.btn(label, null, { why: why, cls: cls || "" });
      return rawBtn(P, label, act, attrs || "", cls || "");
    }
    var field = fieldHtml(P, "按意思找", '<input type="search" class="cp-input cp-search" data-ct-q="lm"' +
      (ready ? "" : " disabled") + ' value="' + P.esc(ui.q.lm || "") + '" placeholder="' +
      P.esc(ready ? "人、群、某句话" : "现在搜不了") + '" autocomplete="off">');
    var resBox = ready || obj(ui.lm).rows != null ? recallResultsHtml(P)
      : P.empty("连上 LivingMemory 以后，召回的名单 / 教训会显示在这里。");
    var body = '<div class="cp-stack" data-ct-lm>' +
      '<div class="cp-small cp-muted">只列法庭写进去的条目，LivingMemory 自己从聊天里总结的不算。</div>' +
      toolbar(P, [field, actBtn("查", "lm-search", "", "pri")], []) +
      '<div class="cp-btnrow">' + actBtn("召回现在记着的名单", "lm-recall", ' data-kind="blocks"', "") +
      " " + actBtn("召回教训", "lm-recall", ' data-kind="lessons"', "") + "</div>" +
      '<div data-ct-lmres>' + resBox + "</div>" +
      (why ? '<div class="cp-small cp-muted">' + P.esc("为什么点不了：" + why) + "</div>" : "") +
      "</div>";
    return P.card(body, {
      title: "从 LivingMemory 召回",
      sub: "联动不只是把名单、教训写进去：也能从它那边读回来（现在记着的名单、教训、某个人的档案）"
    });
  }

  function recentMirrorCard(P, m, status) {
    var rs = list(m.recent);
    var why = status === "ready" ? "" : recallWhy(status, m);
    if (!rs.length) return P.card(P.empty("还没有镜像出去的条目。"), { title: "最近镜像的条目" });
    var rows = rs.map(function (r) {
      r = obj(r);
      var sync = r.err ? P.chip("没同步成", "bad") : (r.synced ? P.chip("同步了", "ok") : P.chip("等着", "warn"));
      var rec = "";
      if (r.ref) {
        rec = why ? P.btn("召回他的档案", null, { why: why }) :
          rawBtn(P, "召回他的档案", "lm-recall-ref", ' data-ref="' + P.esc(r.ref) + '" data-who="' + P.esc(r.who || "") + '"', "mini");
      }
      return [
        cell(when(P, r.t)),
        cell(r.who ? P.esc(r.who) : "—"),
        cell(P.chip(r.kind === "lesson" ? "教训" : "拉黑", "")),
        cell(P.esc(r.title || "") + (r.err ? '<div class="cp-small cp-muted">' + P.esc(r.err) + "</div>" : "")),
        cell(sync),
        cell(rec)
      ];
    });
    return P.card(P.table(["时间", "谁", "种类", "内容", "状态", ""], rows, { empty: "还没有镜像出去的条目。" }) +
      P.help("「召回他的档案」= 去 LivingMemory 里把这个人的拉黑记录 + 关于他的教训读回来，显示在上面「从 LivingMemory 召回」的结果区。",
        { key: "memory_recent_help" }),
      { title: "最近镜像的条目", right: P.chip(rs.length + " 条", "info") });
  }

  function memorySwitches(P, st, m) {
    var conf = list(st.conf_panel);
    var pick = function (key) {
      for (var i = 0; i < conf.length; i++) {
        var c = obj(conf[i]);
        if (String(c.key || "") === key) return c;
      }
      return null;
    };
    var a = pick("memory.enabled"), b = pick("memory.lessons");
    if (!a) {
      a = { key: "memory.enabled", label: "跟 LivingMemory 联动", type: "bool",
        value: !!obj(m.cfg).enabled, hint: "装了 LivingMemory 才生效；关掉 = 法庭照常判案，只是不往外同步记忆" };
    }
    if (!b) {
      b = { key: "memory.lessons", label: "教训也同步过去", type: "bool",
        value: !!obj(m.cfg).lessons, hint: "开着的时候，在用的教训也镜像到 LivingMemory" };
    }
    return P.card('<div class="cp-stack">' + P.confRow(a) + P.confRow(b) + "</div>", {
      title: "联动的开关", sub: "改了立刻生效，不用重载插件" });
  }

  // 没连上时先把话说清楚（不是一屏 0）：本地有多少、为什么不联动、去哪改
  function statusLeadCard(P, st, m, status) {
    var c = obj(m.counts), cfg = obj(m.cfg);
    var local = "本地现在记着：拉黑名单 " + P.fmt(num(c.local_blocks)) + " 个人、教训 " + P.fmt(num(c.local_lessons)) + " 条。";
    if (status === "missing") {
      return P.card(P.empty("没装 LivingMemory：法庭照常判案、拉黑，只是不往外同步记忆。装上它（插件市场搜 LivingMemory）并在它那边配好模型，法庭会自动认出来。") +
        '<div class="cp-small cp-muted">' + P.esc(local + "装上以后这些会镜像过去，也能从它那边召回。") + "</div>",
        { title: "LivingMemory 没装：现在不联动" });
    }
    if (status === "off") {
      var where = String(cfg.where || "");
      return P.card('<div class="cp-small">配置里把「跟 LivingMemory 联动」关着了：法庭照常判案，只是不往外同步记忆，也不从它那边召回。</div>' +
        '<div class="cp-small cp-muted">' + P.esc(local) + "</div>" +
        (where ? '<div class="cp-small cp-muted">去哪打开：' + P.esc(where) + "</div>" : ""),
        { title: "联动关着" });
    }
    if (status === "error") {
      return P.item({
        title: "跟 LivingMemory 同步出错了",
        tone: "bad",
        body: "上次的错：" + P.esc(String(m.last_error || "（没记原因）")) +
          (num(m.consecutive_fail) ? "；连着失败 " + num(m.consecutive_fail) + " 次" : "") +
          (m.paused_until ? "；暂停 " + P.esc(untilOf(P, m.paused_until)) : "") +
          "。法庭照常判案、拉黑，不受影响。" +
          '<div class="cp-small cp-muted">' + P.esc(local) + "</div>"
      });
    }
    return P.card(P.empty("还没认出 LivingMemory：法庭照常工作，认出它以后会自动同步，也能从它那边召回。"), { title: "记忆联动" });
  }

  function renderMemory(el, st, P) {
    var m = obj(st.memory);
    if (!st.memory || typeof st.memory !== "object") {
      el.innerHTML = P.empty("这次读不到记忆联动的状态（后端还没接上这一块）：法庭照常判案、拉黑，不受影响。");
      return;
    }
    var status = String(m.status || "");
    var peers = list(m.peers);
    var h = "";
    if (peers.length) {
      h += '<div class="cp-grid3">' + peers.map(function (p) { return peerCard(P, p, m); }).join("") + "</div>";
    }
    if (status !== "ready") h += statusLeadCard(P, st, m, status);
    if (status === "ready" || status === "error") {
      h += kpiGrid(P, memoryKpis(P, st, m));   // 5 张：3 + 2（.cp-kpis 默认 4 列会剩一个孤零零的）
      h += syncCard(P, m);
    }
    h += lmRecallCard(P, m, status);
    if (status === "ready" || status === "error" || list(m.recent).length) {
      h += recentMirrorCard(P, m, status);
    }
    h += memorySwitches(P, st, m);
    el.innerHTML = h;
  }

  // ═════════════════════ 09 花费（包一层外壳的细账）═════════════════════
  function renderSpend(el, st, P) {
    var sp = obj(P.spend), brief = obj(sp.brief), uses = list(sp.uses), rows = list(sp.rows), today = obj(sp.today);
    var calls = num(brief.calls), cap = num(brief.cap), money = String(brief.money || "");
    // 上限：null / 负（配置填了 -1）= 不限；0 = 这几路都没开（不调）；正数 = 每天最多这么多次
    var capShow = brief.cap == null || cap < 0 ? "不限" : (cap > 0 ? (P.fmtInt ? P.fmtInt(cap) : P.fmt(cap)) : "0（不调）");
    var d7 = 0, fail = 0;
    uses.forEach(function (u) {
      u = obj(u);
      d7 += num(obj(u.d7).calls);
      fail += num(obj(u.today).fail);
    });
    if (!d7) rows.forEach(function (r) { d7 += parseCnt(obj(r).d7_text); });
    if (!fail) fail = num(today.fail);
    var items = [
      { label: "今天 次数 / 上限", value: P.fmt(calls) + " / " + capShow, sub: "法庭自己调的模型" },
      { label: "花了多少", value: money ? (/^约/.test(money) ? money : "约 " + money) : "—", sub: money ? "按配置里的价格估的" : "没填价格：只记 token" },
      { label: "近 7 天次数", value: P.fmt(d7), sub: "这几路加起来" },
      { label: "今天失败几次", value: P.fmt(fail), sub: "失败的不扣次数", tone: fail ? "bad" : "good" }
    ];
    el.innerHTML = P.kpis(items) + '<div data-ct-spend></div>';
    var box = el.querySelector ? el.querySelector("[data-ct-spend]") : null;
    var builtins = F().builtins || {};
    if (box && typeof builtins.spend === "function") {
      try {
        builtins.spend(box, st, P);
      } catch (e) {
        box.innerHTML = P.empty("细账画不出来：刷新一下试试。");
      }
    } else if (box) {
      box.innerHTML = P.empty("这次读不到花费细账：刷新一下，或者等一会儿。");
    }
  }

  // ═════════════════════ 10 设置 ═════════════════════
  function changedCard(P, st) {
    var rows = list(st.changed);
    if (!rows.length) return P.card(P.empty("全是默认设置。"), { title: "跟默认不一样的设置（0 项）" });
    var trs = rows.map(function (r) {
      r = obj(r);
      return [
        P.esc(r.label || r.key || ""),
        cell(r.warn ? P.chip(String(r.now || ""), "warn") : P.esc(r.now == null ? "" : String(r.now))),
        P.esc(r["default"] == null ? "" : String(r["default"]))
      ];
    });
    return P.card(P.table(["哪一项", "现在", "默认"], trs, {
      empty: "全是默认设置。",
      moreKey: "settings_changed",
      more: function (i) {
        var r = obj(rows[i]);
        return r.where ? '<div class="cp-small cp-muted">去哪改：' + P.esc(r.where) + "</div>" : '<div class="cp-small cp-muted">没有额外的说明。</div>';
      }
    }), { title: "跟默认不一样的设置（" + rows.length + " 项）" });
  }

  function dataCard(P, st) {
    var k = obj(st.kpi), b = obj(st.block), c = obj(st.counts), mem = obj(st.memory), mc = obj(mem.counts);
    var cases = has(k, "cases_total") ? num(k.cases_total) : list(b.cases).length;
    var lessons = has(k, "lessons_live") ? num(k.lessons_live) : num(c.live);
    var cooling = has(k, "cooling") ? num(k.cooling) : Object.keys(obj(b.cooling)).length;
    var mirrored = num(mc.mirrored_blocks);
    var parts = ["案子 " + P.fmt(cases), "教训 " + P.fmt(lessons), "冷却中 " + P.fmt(cooling)];
    if (String(mem.status || "") === "ready" || mirrored) parts.push("已镜像 " + P.fmt(mirrored));
    var line = parts.join(" · ");
    var exp = "";
    if (typeof P.exportBtn === "function") {
      try { exp = P.exportBtn() || ""; } catch (e) { exp = ""; }
    }
    var body = '<div class="cp-small cp-muted">现在的数：' + P.esc(line) + "</div>" +
      (exp ? '<div class="cp-btnrow">' + exp + "</div>" +
        '<div class="cp-small cp-muted">导出的排障信息是打过码的（没有号码、没有全名）。</div>' : "") +
      forgetBody(P, "settings");
    return P.card(body, { title: "数据管理" });
  }

  function whereCard(P, st) {
    var body = '<div class="cp-small">改配置：' + P.esc(st.conf_where || "插件卡片底部的齿轮（插件配置）") + "</div>" +
      '<div class="cp-btnrow">' + P.copyLink("/extension?open_config=astrbot_plugin_fatfish_court", { label: "复制插件配置直达地址" }) + "</div>" +
      '<div class="cp-small cp-muted">重载插件：' + P.esc(((st.wheres) || {}).reload || "插件卡片底部的刷新图标（重载插件）") + "</div>" +
      '<div class="cp-small cp-muted">选模型、每天最多几次、体检指着的开关，在「快捷设置」里就能直接改，不用重载。</div>';
    return P.card(body, { title: "去哪改" });
  }

  function renderSettings(el, st, P) {
    var conf = list(st.conf_panel);
    var quick = conf.length && typeof P.confRows === "function"
      ? P.confRows(conf)
      : P.empty("这次读不到能改的设置：去「去哪改」里打开插件配置页。");
    var h = P.card(quick, { title: "快捷设置", sub: "改了立刻生效（不用重载插件）" });
    h += changedCard(P, st);
    h += dataCard(P, st);
    h += whereCard(P, st);
    el.innerHTML = h;
  }

  // ═════════════════════ 登记页面 ═════════════════════
  function badgeBlock(st) {
    var b = obj(obj(st).block);
    var n = Object.keys(obj(b.cooling)).length + Object.keys(obj(b.blocked)).length;
    return n > 0 ? n : "";
  }
  function badgeMemory(st) {
    var m = obj(obj(st).memory);
    var status = String(m.status || "");
    if (status && status !== "ready" && status !== "error") return "";   // 没装 / 关着：待同步数没意义
    var n = num(obj(m.counts).pending);
    return n > 0 ? n : "";
  }

  F().registerPages([
    { key: "block", title: "拉黑庭", kicker: "BLOCK", badge: badgeBlock, render: renderBlock },
    { key: "lessons", title: "教训库", kicker: "LESSONS", render: renderLessons },
    { key: "memory", title: "记忆联动", kicker: "MEMORY", badge: badgeMemory, render: renderMemory },
    { key: "spend", title: "花费", kicker: "SPEND", render: renderSpend },
    { key: "settings", title: "设置", kicker: "SETTINGS", render: renderSettings }
  ]);

  // 召回 / 按意思找：结果都写进同一块结果区（按钮下方），回来晚、页面重画都不丢
  function recallGo(P, body, caption, b) {
    ui.lm = { rows: null, err: "", note: "", busy: true, caption: caption || "" };
    fillLm(P);
    var pr = P.act(body, b);
    if (!pr || typeof pr.then !== "function") {
      ui.lm = { rows: null, err: "刚才没发出去（面板正忙着），再点一次。", note: "", busy: false, caption: caption || "" };
      fillLm(P);
      return;
    }
    pr.then(function (d) {
      if (d && Array.isArray(d.results)) {
        ui.lm = { rows: d.results, err: "", note: "", busy: false, caption: caption || "" };
      } else if (d && d.confirm) {
        ui.lm = { rows: null, err: "", note: "这次没做：确认框被取消了（什么都没动）。", busy: false, caption: caption || "" };
      } else if (!d) {
        ui.lm = { rows: null, err: "没拿到结果：刚才那一步没成（看页面上面那句提示）。", note: "", busy: false, caption: caption || "" };
      } else {
        ui.lm = { rows: null, err: "", note: "这次没拿到条目：如果是在本地预览，夹具里没有假数据；在真环境里会在这里列出结果。", busy: false, caption: caption || "" };
      }
      fillLm(P);
    }, function (e) {
      ui.lm = { rows: null, err: (e && e.message ? e.message : String(e || "出错了")), note: "", busy: false, caption: caption || "" };
      fillLm(P);
    });
  }

  // ═════════════════════ 页面自己的点击：改教训 / 保存 / 算了 / 忘记某个人 / 刷新 / 从 LivingMemory 召回 ═════════════════════
  F().addOnClick(function (ev, P) {
    var t = ev && ev.target;
    var b = t && t.closest ? t.closest("[data-ct]") : null;
    if (!b || b.disabled) return false;
    var op = b.getAttribute("data-ct");

    if (op === "refresh") { P.reload(); return true; }

    if (op === "edit-lesson") { ui.editing = b.getAttribute("data-id") || null; ui.draft = {}; P.reload(); return true; }
    if (op === "cancel-lesson") { ui.editing = null; ui.draft = {}; P.reload(); return true; }

    if (op === "save-lesson") {
      var id = b.getAttribute("data-id") || "";
      var card = b.closest(".cp-card") || document;
      var fields = {};
      Array.prototype.forEach.call(card.querySelectorAll("input[data-f], textarea[data-f]"), function (i) {
        if (i.value !== i.getAttribute("data-orig")) fields[i.getAttribute("data-f")] = i.value;
      });
      if (!Object.keys(fields).length) {
        ui.editing = null; ui.draft = {}; P.toast("没改什么。"); P.reload(); return true;
      }
      after(P.act({ op: "edit", id: id, fields: fields }, b), function (d) {
        if (d && d.lessons) { ui.editing = null; ui.draft = {}; P.reload(); }
      }, function () { /* 没改成：保留改了一半的字 */ });
      return true;
    }

    if (op === "forget") {
      var src = b.getAttribute("data-src") || "block";
      var box = b.closest("[data-ct-forget-card]");
      var inp = box ? box.querySelector("[data-ct-forget]") : null;
      var raw = String((inp && inp.value) || ui.forget[src] || "").trim();
      if (!raw) {
        P.toast("先填 QQ 号或者 人#编码。", true);
        if (inp) inp.focus();
        return true;
      }
      ui.forget[src] = raw;
      after(P.act({ op: "forget", uid: raw }, b), function (d) {
        // 成功后：act 已经按回执重画过一版了，但那一版是从 ui.forget 取的值（还留着号），
        // 而且回调里的 inp 是重画前已经脱离 DOM 的那个 → 清掉记的值再重画一次，新输入框才是空的
        if (d && !d.confirm) { ui.forget[src] = ""; P.reload(); }
      }, function () { /* 没说成：字留着，人好再点一次 */ });
      return true;
    }

    if (op === "lm-search") {
      var wrap = b.closest("[data-ct-lm]");
      var field = wrap ? wrap.querySelector('[data-ct-q="lm"]') : null;
      var q = String((field && field.value) || ui.q.lm || "").trim();
      if (!q) {
        P.toast("先写要查什么。", true);
        if (field) field.focus();
        return true;
      }
      ui.q.lm = q;
      recallGo(P, { op: "lm_search", q: q }, "按意思找：「" + q + "」", b);
      return true;
    }

    if (op === "lm-recall") {
      var kindQ = b.getAttribute("data-kind") === "lessons" ? "lessons" : "blocks";
      recallGo(P, { op: "lm_recall", kind: kindQ },
        kindQ === "lessons" ? "LivingMemory 里法庭写进去的教训" : "LivingMemory 里法庭写进去的名单", b);
      return true;
    }

    if (op === "lm-recall-ref") {
      var ref = b.getAttribute("data-ref") || "";
      if (!ref) { P.toast("这一条没有档案引用，召回不了。", true); return true; }
      recallGo(P, { op: "lm_recall", ref: ref },
        "正在看 " + (b.getAttribute("data-who") || "这个人") + " 的档案", b);
      return true;
    }

    return false;
  });

  // 改了一半的字、搜索词、手填的号：记在这一页里（轮询重画时照样在）
  document.addEventListener("input", function (ev) {
    var i = ev.target;
    if (!i || !i.getAttribute) return;
    if (ui.editing && i.getAttribute("data-f")) ui.draft[i.getAttribute("data-f")] = i.value;
    var qk = i.getAttribute("data-ct-q");
    if (qk) {
      ui.q[qk] = i.value;
      if (qk !== "lm") onQueryInput(qk);
    }
    var fk = i.getAttribute("data-ct-forget");
    if (fk) ui.forget[fk] = i.value;
  });

  document.addEventListener("change", function (ev) {
    var s = ev.target;
    if (!s || !s.getAttribute) return;
    var scopeId = s.getAttribute("data-ct-scope");
    if (scopeId) {   // 改教训的范围：立即生效、改得回来（「人」要有附属人）
      F().act({ op: "scope", id: scopeId, scope: s.value }, s);
      return;
    }
    var sel = s.getAttribute("data-ct-sel");
    if (sel) {       // 搜索 / 筛选下拉：选了就重画（数据在浏览器里筛）
      ui.sel[sel] = s.value;
      F().reload();
    }
  });
})();