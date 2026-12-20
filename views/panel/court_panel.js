/* court_panel.js —— 鱼力max · 法庭 的面板外壳（0.6.0，由 fishkit_panel.js 1.3.0 那套逻辑 fork 出来，骨架和样式全部重写）
 *
 * 跟旧外壳的关系：逻辑照搬（等桥、读 state / doctor / spend、轮询节流、act + 确认码、复制、set_conf / conf_ack / hold / unhold、
 * 「显示完整号码」5 分钟自动关、<details data-key> 记开合、「这一阵」），外观换成截图那一套（黑底 + 亮黄 + 编号侧栏）。
 *
 * index.html 里：
 *   <script src="court_panel.js"></script>
 *   <script src="court_pages_a.js"></script>
 *   <script src="court_pages_b.js"></script>
 *   <script>CourtPanel.mount({name:"法庭", plugin:"astrbot_plugin_fatfish_court", poll:15, confirmField:"code", …});</script>
 * 页面文件里：CourtPanel.registerPages([{key, title, kicker, render(el, st, P), badge?, when?,
 *                                        onEnter?(st, P), onLeave?(st, P)}, …]);
 *             CourtPanel.addOnClick(function (ev, P) { … return true / false; });
 *
 * 页面只许用 P.* 小工具、§4 的公开类名、data-cp-go / data-cp-holds / data-cp-page 三个 data 属性。
 * 页生命周期钩子（FIX-FE 新增）：onEnter 在切进这一页之后调一次，onLeave 在切走之前调一次；
 *   页面用它清自己的定时器（搜索防抖）/ 把「已加载」标脏，别让异步回来的重画盖到别的页上。
 * 新增小工具：P.fmtInt（上限这类数原样显示，不走「万 / 千」）；P.toast 第 4 个参数 ms（不带「撤销」时默认 4 秒自己消失）。
 * 不引外网资源；不用浏览器存储（插件页在 sandbox iframe 里，一碰就抛错）；不用 alert / confirm / prompt。
 * 面板跳不出 iframe：一律「复制直达地址 → 粘到浏览器地址栏」。
 */
(function () {
  "use strict";
  if (window.CourtPanel && window.CourtPanel.mount) return;

  var SHELL_VERSION = "0.6.0";
  var FULL_SEC = 5 * 60;              // 「显示完整号码」开 5 分钟自动关
  var SLOW_MS = 60 * 1000;            // doctor / spend 多久重读一次
  var BRIDGE_WAIT = 5 * 1000;         // 等桥最多 5 秒
  var LEVELS = ["error", "warn", "info", "ok", "skip"];
  var LEVEL_NAME = { error: "要处理", warn: "建议", info: "提示", ok: "正常", skip: "查不了" };
  var LEVEL_TONE = { error: "bad", warn: "warn", info: "info", ok: "ok", skip: "info" };
  var SPEND_NOTE = "只算本插件自己调的模型，不含正常回话（正常回话的 token 在 WebUI 左侧「数据与日志」→「统计」）。";
  var HOLD_HOURS = [1, 2, 4, 8, 24, "morning"];
  var HOLD_EMPTY = "现在没有临时设置，全按配置走。";
  var PAGE_MISSING = "这一页还没接上：写这一页的脚本（court_pages_a.js / court_pages_b.js）还没放上来。";
  var CONF_GROUPS = ["模型", "开关", "每天上限", "记忆联动"];

  // ───────── 小工具（跟旧外壳同名同义）─────────
  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", "\"": "&quot;", "'": "&#39;" }[c];
    });
  }
  function sleep(ms) { return new Promise(function (r) { setTimeout(r, ms); }); }
  function msgOf(e) { return e && e.message ? e.message : String(e || "出错了"); }
  function fmt(n) {
    var x = Number(n);
    if (!isFinite(x)) return "?";
    var sign = x < 0 ? "-" : "";
    x = Math.abs(x);
    if (x < 1000) return sign + String(Math.round(x));
    var units = [["亿", 1e8], ["万", 1e4], ["千", 1e3]];
    for (var i = 0; i < units.length; i++) {
      if (x >= units[i][1]) return sign + (x / units[i][1]).toFixed(1).replace(/\.0$/, "") + units[i][0];
    }
    return sign + String(Math.round(x));
  }
  function fmtInt(n) {   // 上限 / 次数这种「就是个整数」的数：原样显示，别把 9999 写成「10千」
    var x = Number(n);
    if (!isFinite(x)) return "?";
    return String(Math.round(x));
  }
  function ago(t) {
    if (!t) return "";
    var s = Math.max(0, Math.floor(Date.now() / 1000 - Number(t)));
    if (s < 60) return s + " 秒前";
    if (s < 3600) return Math.floor(s / 60) + " 分钟前";
    if (s < 86400) return Math.floor(s / 3600) + " 小时前";
    return Math.floor(s / 86400) + " 天前";
  }
  function left(s) {
    s = Math.max(0, Number(s) || 0);
    if (s >= 3600) return Math.floor(s / 3600) + " 小时 " + Math.floor((s % 3600) / 60) + " 分钟";
    return Math.max(1, Math.ceil(s / 60)) + " 分钟";
  }
  function leftShort(s) {
    s = Math.max(0, Math.floor(Number(s) || 0));
    if (s < 60) return "不到 1 分";
    var h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60);
    if (h && m) return h + " 小时 " + m + " 分";
    return h ? h + " 小时" : m + " 分";
  }
  function serverNow() {
    var st = S.st;
    if (st && Number(st.at) && S.lastOk) return Number(st.at) + (Date.now() - S.lastOk) / 1000;
    return Date.now() / 1000;
  }
  function hm(ts) {
    var d = new Date(Number(ts) * 1000);
    return ("0" + d.getHours()).slice(-2) + ":" + ("0" + d.getMinutes()).slice(-2);
  }
  function until(x) {
    if (x == null || x === "") return "";
    var txt = "", rest = null;
    if (typeof x === "object") {
      txt = String(x.until_text || (x.until ? hm(x.until) : ""));
      if (x.until) rest = Number(x.until) - serverNow();
      else if (x.left != null) rest = Number(x.left);
    } else {
      txt = hm(x);
      rest = Number(x) - Date.now() / 1000;
    }
    if (!txt) return "";
    var to = "到" + (/^[\x00-\x7f]/.test(txt) ? " " : "") + txt;
    if (rest == null || !isFinite(rest)) return to;
    return to + "（" + (rest > 0 ? "还有 " + leftShort(rest) : "马上") + "）";
  }
  function cell(c) {
    if (c && typeof c === "object" && "html" in c) return String(c.html == null ? "" : c.html);
    return esc(c);
  }
  function call(fn, a, b) {
    try { return fn(a, b); } catch (e) { return undefined; }
  }
  function levelOf(x) {
    var s = String((x && x.status) || "");
    if (s === "ok" && x.tip) return "info";
    return LEVELS.indexOf(s) >= 0 ? s : "skip";
  }
  function countItems(items) {
    var c = { error: 0, warn: 0, info: 0, ok: 0, skip: 0 };
    (items || []).forEach(function (x) { c[levelOf(x)] += 1; });
    return c;
  }
  function headlineOf(doc) {
    if (doc && doc.headline) return String(doc.headline);
    var items = (doc && doc.items) || [];
    var c = (doc && doc.summary) || countItems(items);
    var e = Number(c.error) || 0, w = Number(c.warn) || 0;
    if (!e && !w) return "正常";
    var lv = e ? "error" : "warn";
    var head = e ? "有 " + e + " 件事要处理" : "有 " + w + " 条建议";
    var first = null;
    for (var i = 0; i < items.length; i++) {
      if (levelOf(items[i]) === lv) { first = items[i]; break; }
    }
    if (!first) return head;
    var shortText = String(first.short || String(first.fix || "").split(/[。；;！!？?\n]/)[0] || "").trim();
    var t = String(first.title || "");
    if (t.length > 40) t = t.slice(0, 40) + "…";
    if (shortText.length > 30) shortText = shortText.slice(0, 30) + "…";
    return head + "：" + t + (shortText ? " → " + shortText : "");
  }
  function sumText(c) {
    var parts = [];
    if (c.error) parts.push(c.error + " 件要处理");
    if (c.warn) parts.push(c.warn + " 条建议");
    if (c.info) parts.push(c.info + " 条提示");
    if (c.ok) parts.push(c.ok + " 项正常");
    if (c.skip) parts.push(c.skip + " 项查不了");
    return parts.join("、");
  }
  function fixText(x) {
    var where = String(x.where || "").trim(), f = String(x.fix || "").trim();
    if (where && f) return where + (/[」）]$/.test(where) ? "→ " : " → ") + f;
    return where || f;
  }

  // ───────── 直达地址、复制（面板是沙箱 iframe，跳不出去：只能复制地址、粘到浏览器地址栏）─────────
  function webBase() {
    if (S.base != null) return S.base;
    var c = [];
    try { var ao = window.location.ancestorOrigins; if (ao && ao.length) c.push(["ancestorOrigins", String(ao[ao.length - 1])]); } catch (e) { /* 没有 */ }
    try { if (document.referrer) c.push(["referrer", String(document.referrer)]); } catch (e) { /* 没有 */ }
    try { c.push(["origin", String(window.location.origin)]); } catch (e) { /* 没有 */ }
    try { c.push(["href", String(window.location.href)]); } catch (e) { /* 没有 */ }
    S.base = "";
    S.baseFrom = "";
    for (var i = 0; i < c.length; i++) {
      var m = /^([a-z][a-z0-9+.\-]*:\/\/[^\/?#]+)/i.exec(c[i][1] || "");
      if (m && !/^(about|blob|data|file):/i.test(m[1])) { S.base = m[1]; S.baseFrom = c[i][0]; break; }
    }
    return S.base;
  }
  function fullUrl(hash) {
    var h = String(hash || "");
    if (h.charAt(0) !== "#") h = "#" + (h.charAt(0) === "/" ? "" : "/") + h;
    var b = webBase();
    return b ? b + "/" + h : h;
  }

  // ───────── 状态 ─────────
  var S = {
    o: null, api: null, st: null, doc: null, spend: null, root: null,
    pages: [], pending: [], clicks: [], page: "",
    full: false, fullUntil: 0, freshFull: false, busy: false, asking: false,
    lastOk: 0, docAt: 0, spendAt: 0, opened: {}, started: false, timer: null, enteredKey: "",
    base: null, baseFrom: "", copied: null, holdsSel: { scope: null, who: "", hours: null }
  };
  var $ = function (id) { return document.getElementById(id); };

  function showErr(t) { var e = $("cp-err"); if (e) e.textContent = t || ""; }
  function oops(prefix, e) { showErr((prefix || "") + msgOf(e)); }

  // ── 页面内的 key 带页面前缀：两页用同一个 key 也互不影响；重画后照样开着 ──
  // 页面自己给的 key 已经带了「页:」前缀（如 "cases:2"）就不再套一层，免得记成 "cases:cases:2"
  function pageKey(k) {
    var p = String(S.page || "_") + ":";
    k = String(k == null ? "" : k);
    return k.indexOf(p) === 0 ? k : p + k;
  }

  // ───────── 骨架 ─────────
  function pluginDir(o) {
    if (o.plugin) return String(o.plugin);
    var m = /([A-Za-z0-9_]+)\/?$/.exec(String(o.repo || ""));
    return m ? m[1] : "";
  }
  function brandOf(o) {
    var b = o.brand && typeof o.brand === "object" ? o.brand : {};
    return {
      mark: String(b.mark || "FC"),
      line1: String(b.line1 || "ASTRBOT · 鱼力max · 法庭"),
      line2: String(b.line2 || "FATFISH COURT")
    };
  }
  function skeleton(o) {
    var root = document.createElement("div");
    root.className = "cp-shell";
    root.id = "cp-root";
    var br = brandOf(o);
    root.innerHTML =
      '<aside class="cp-side">' +
      '<div class="cp-brand"><span class="cp-mark">' + esc(br.mark) + "</span>" +
      '<div class="cp-brand-copy"><p class="cp-brand-line1">' + esc(br.line1) + "</p>" +
      '<h1 class="cp-brand-line2">' + esc(br.line2) + "</h1></div></div>" +
      '<nav class="cp-nav" id="cp-nav" role="tablist" aria-label="法庭的页"></nav>' +
      '<div class="cp-side-foot" id="cp-sidefoot">' +
      '<span class="cp-chip" id="cp-pill">正在读…</span>' +
      '<p class="cp-side-ver" id="cp-sidever"></p>' +
      '<p class="cp-side-stats" id="cp-sidestats"></p>' +
      '<p class="cp-side-hint" id="cp-sidehint"></p>' +
      "</div></aside>" +
      '<main class="cp-main">' +
      '<header class="cp-topbar"><div class="cp-topbar-l">' +
      '<p class="cp-kicker" id="cp-kicker"></p><h2 class="cp-title" id="cp-title"></h2></div>' +
      '<div class="cp-actions">' +
      // 「显示完整号码」放页头右上（窄屏侧栏底部整块不显示，放那儿就够不着了）
      '<label class="cp-full-toggle" title="打开后 5 分钟自动关"><input type="checkbox" id="cp-full"><span>显示完整号码</span></label>' +
      '<button type="button" class="cp-iconbtn" data-cp-copycfg="1" title="复制插件配置直达地址" aria-label="复制插件配置直达地址">↗</button>' +
      '<button type="button" class="cp-iconbtn" data-cp-refresh="1" title="立即刷新" aria-label="立即刷新">⟳</button>' +
      "</div></header>" +
      '<div class="cp-tools" id="cp-tools" hidden></div>' +
      '<div class="cp-msgs">' +
      '<div id="cp-err" class="cp-err" role="alert"></div>' +
      '<div id="cp-msg" class="cp-toast" role="status" hidden></div>' +
      '<div id="cp-banner" class="cp-ybar" hidden></div>' +
      '<div id="cp-cbar" class="cp-ybar" hidden></div>' +
      '<div id="cp-fullbar" class="cp-ybar" hidden></div>' +
      '<div id="cp-ask" class="cp-ask" hidden></div>' +
      "</div>" +
      '<section id="cp-page" class="cp-page" aria-live="off"></section>' +
      "</main>";
    return root;
  }

  // ───────── 导航 / 页 ─────────
  function mergePages(reg, opt) {
    var out = [], byKey = {};
    (opt || []).forEach(function (p) {
      if (p && p.key && !byKey.hasOwnProperty(p.key)) { out.push(p); byKey[p.key] = out.length - 1; }
    });
    (reg || []).forEach(function (p) {
      if (!p || !p.key) return;
      if (byKey.hasOwnProperty(p.key)) out[byKey[p.key]] = Object.assign({}, out[byKey[p.key]], p);
      else { out.push(p); byKey[p.key] = out.length - 1; }
    });
    return out;
  }
  function pageOf(key) {
    for (var i = 0; i < S.pages.length; i++) if (S.pages[i] && S.pages[i].key === key) return S.pages[i];
    return null;
  }
  function pageVisible(p) {
    if (!p) return false;
    if (typeof p.when !== "function") return true;
    return call(p.when, S.st, CourtPanel) !== false;
  }
  function visiblePages() {
    return S.pages.filter(pageVisible);
  }
  function pageBadge(p) {
    if (!p || typeof p.badge !== "function") return "";
    var b = call(p.badge, S.st, CourtPanel);
    if (b == null || b === "" || b === 0 || b === false) return "";
    return String(b);
  }
  function initialPage() {
    var h = "";
    try { h = String(window.location.hash || ""); } catch (e) { h = ""; }
    h = h.replace(/^#\/?/, "");
    if (h && pageOf(h)) return h;
    var want = S.o && S.o.page;
    if (want && pageOf(want)) return want;
    var vis = visiblePages();
    return vis.length ? vis[0].key : "";
  }
  function pageLeave(p) {
    if (p && typeof p.onLeave === "function") call(p.onLeave, S.st, CourtPanel);
  }
  function pageEnter(p) {
    if (p && typeof p.onEnter === "function") call(p.onEnter, S.st, CourtPanel);
  }
  // 切页：换 key → render（render 里负责 onLeave / onEnter）→ 滚回顶部，窄屏把选中的导航项滚进可视区
  function setPage(key) {
    if (!pageOf(key)) return;
    if (key === S.page) return;
    S.page = key;
    render();
    try { window.scrollTo(0, 0); } catch (e) { /* 老浏览器 */ }
    if (S.root) {
      var on = S.root.querySelector('[data-cp-nav="' + String(key).replace(/["\\]/g, "") + '"]');
      if (on) {
        try {
          // ≤1120 时导航变成横向滚动的条：选中的页可能在可视区外，滚进来（桌面竖排导航不受影响）
          if (window.innerWidth <= 1120) on.scrollIntoView({ block: "nearest", inline: "nearest" });
        } catch (e) { /* 老浏览器 */ }
      }
    }
  }

  function renderNav() {
    var nav = $("cp-nav");
    if (!nav) return;
    var pages = visiblePages();
    nav.innerHTML = pages.map(function (p) {
      var on = p.key === S.page;
      var b = pageBadge(p);
      return '<button type="button" class="cp-nav-item' + (on ? " active" : "") + '" data-cp-nav="' + esc(p.key) +
        '" role="tab" aria-selected="' + (on ? "true" : "false") + '">' +
        '<span class="cp-nav-name">' + esc(p.title || p.key) + "</span>" +
        (b ? '<span class="cp-nav-badge">' + esc(b) + "</span>" : "") + "</button>";
    }).join("");
  }
  function renderTop() {
    var p = pageOf(S.page);
    var k = $("cp-kicker"), t = $("cp-title");
    if (k) k.textContent = p ? String(p.kicker || "") : "";
    if (t) t.textContent = p ? String(p.title || "") : "";
    var tools = $("cp-tools");
    if (tools) {
      var extra = "";
      if (p && p.tools) extra = typeof p.tools === "function" ? call(p.tools, S.st, CourtPanel) : p.tools;
      tools.innerHTML = extra || "";
      tools.hidden = !extra;
    }
  }
  function spendBrief() {
    var sp = S.spend;
    if (!sp || sp._err) return "";
    var b = sp.brief;
    if (!b) {
      var calls = 0, cap = 0;
      (sp.rows || []).forEach(function (r) { calls += Number(r.today) || 0; cap += Number(r.cap) || 0; });
      b = { calls: calls, cap: cap, money: "", off: !(sp.rows || []).length };
    }
    if (b.off && !Number(b.calls)) return "默认不额外调模型";
    // 上限：null / 负（配置填了 -1）= 不限；0 = 都没开（不调）；正数 = 每天最多这么多次
    var cap = Number(b.cap), unlimited = b.cap == null || !isFinite(cap) || cap < 0, money = b.money ? "（约 " + b.money + "）" : "";
    if (unlimited) return "额外调模型 " + fmt(b.calls || 0) + " 次，今天不限" + money;
    if (!(cap > 0)) return "额外调模型 " + fmt(b.calls || 0) + " 次";
    return "额外调模型 " + fmt(b.calls || 0) + " / " + fmtInt(cap) + " 次" + money;
  }
  function renderSide() {
    var pill = $("cp-pill"), ver = $("cp-sidever"), hint = $("cp-sidehint");
    if (!pill) return;
    var st = S.st || {};
    var ind = "ok", label = "运行正常";
    var en = st.enabled;
    if (S.o && typeof S.o.enabled === "function") en = call(S.o.enabled, st, CourtPanel);
    else if (S.o && S.o.enabled != null) en = S.o.enabled;
    if (!S.st) { ind = ""; label = "正在读…"; }
    else if (en === false) { ind = "bad"; label = "已停用"; }
    else {
      var doc = S.doc;
      var c = doc && !doc._err ? (doc.summary || countItems(doc.items)) : null;
      if (doc && doc._err) { ind = "warn"; label = "有问题"; }
      else if (c && (c.error || c.warn)) { ind = "warn"; label = "有问题"; }
      else { ind = ""; label = "运行正常"; }
    }
    pill.className = "cp-chip" + (ind ? " " + ind : "");
    pill.textContent = label;
    var bits = [];
    if (st.version) bits.push("v" + String(st.version).replace(/^v/, ""));
    if (st.astrbot) bits.push("AstrBot " + st.astrbot);
    if (S.lastOk) bits.push(Math.max(0, Math.floor((Date.now() - S.lastOk) / 1000)) + " 秒前更新");
    ver.textContent = bits.join(" · ");
    var stb = [];
    if (S.st && S.o && typeof S.o.stats === "function") {
      (call(S.o.stats, S.st, CourtPanel) || []).forEach(function (x) { if (x) stb.push(String(x)); });
    }
    var hn = holdRows(S.st).length;
    if (hn) stb.push("临时 " + hn + " 条");
    var sb = spendBrief();
    if (sb) stb.push(sb);
    var sl = $("cp-sidestats");
    if (sl) { sl.textContent = stb.join(" · "); sl.hidden = !stb.length; }
    hint.textContent = st.conf_where ? "配置：" + st.conf_where : "";
  }

  // ───────── 消息区 ─────────
  var toastTimer = null;
  function toast(t, bad, undo, ms) {
    var m = $("cp-msg");
    if (!m) return;
    if (toastTimer) { clearTimeout(toastTimer); toastTimer = null; }
    if (!t) { m.hidden = true; m.innerHTML = ""; return; }
    m.innerHTML = esc(t) + (undo && typeof undo === "object" && undo.op ? " " + btn("撤销", undo, { cls: "mini" }) : "");
    m.className = "cp-toast" + (bad ? " bad" : "");
    m.hidden = false;
    // 带「撤销」的提示不自己消失（要让人来得及点）；其它默认 4 秒后清掉
    if (!(undo && typeof undo === "object" && undo.op)) {
      var wait = Number(ms) > 0 ? Number(ms) : 4000;
      toastTimer = setTimeout(function () { toastTimer = null; toast(""); }, wait);
    }
  }
  function renderMsgs() {
    var st = S.st || {};
    var b = $("cp-banner");
    var bt = S.o && S.o.banner ? call(S.o.banner, st, CourtPanel) : "";
    if (b) { b.hidden = !bt; b.textContent = bt || ""; }
    var co = Array.isArray(st.conf_overridden) ? st.conf_overridden : [];
    var cb = $("cp-cbar");
    if (cb) {
      cb.hidden = !co.length;
      cb.innerHTML = co.map(function (c) {
        return "<div>面板上把「" + esc(c.label || c.key) + "」改成了" + esc(c.want_text) + "，现在配置里是" + esc(c.now_text) +
          "（多半是配置弹窗先开着、后来点了保存，把面板改的盖回去了）" +
          btn("再改成" + c.want_text, { op: "set_conf", key: c.key, value: c.want }, { cls: "mini" }) +
          btn("知道了", { op: "conf_ack", key: c.key }, { cls: "mini" }) + "</div>";
      }).join("");
    }
    var fb = $("cp-fullbar");
    if (fb) {
      fb.hidden = !S.full;
      if (S.full) {
        fb.innerHTML = "正在显示完整号码和群名，截图前记得关（<span id=\"cp-fullleft\"></span> 后自动关）" +
          '<button type="button" class="mini" data-cp-fulloff="1">现在关</button>';
      }
    }
  }

  // ───────── 页面小工具（P.*）─────────
  function plainText(h) {
    var s = h == null ? "" : (typeof h === "object" ? String(h.html != null ? h.html : (h.text || "")) : String(h));
    return s.replace(/<[^>]*>/g, "").replace(/\s+/g, " ").trim();
  }
  function table(head, rows, o) {
    o = o || {};
    rows = rows || [];
    if (!rows.length) return empty(o.empty || "没有。");
    var hasMore = typeof o.more === "function";
    var ncol = Math.max(head ? head.length : 0, rows.reduce(function (m, r) { return Math.max(m, (r || []).length); }, 0)) + (hasMore ? 1 : 0);
    // 每一格的字段名：窄屏（≤560）把表格拆成「一条一块、每格前面写字段名」（表头那时收起来了），靠 data-label 取
    var labels = (head || []).map(function (h, hi) {
      return plainText(h) || (hi === (head || []).length - 1 ? "操作" : "");
    });
    return '<div class="cp-table"><table' + (o.cls ? ' class="' + esc(o.cls) + '"' : "") + ">" +
      (head && head.length ? "<thead><tr>" + head.map(function (h, hi) {
        // 最后一列表头空着 = 操作列（撤销 / 删 / 详情）：给读屏一个名字，视觉上不占位
        if (String(h == null ? "" : (typeof h === "object" ? h.html : h)) === "" && hi === head.length - 1) {
          return '<th scope="col"><span class="cp-sr">操作</span></th>';
        }
        return "<th>" + cell(h) + "</th>";
      }).join("") +
        (hasMore ? '<th scope="col"><span class="cp-sr">操作</span></th>' : "") + "</tr></thead>" : "") +
      "<tbody>" + rows.map(function (r, ri) {
        var more = hasMore ? String(o.more(ri) || "") : "";
        var key = pageKey((o.moreKey || "row") + ":" + ri);
        var opened = more && S.opened[key] === true;
        return "<tr>" + (r || []).map(function (c2, i) {
          var num = o.num && o.num.indexOf(i) >= 0;
          var lab = labels[i] || "";
          var cv = cell(c2);
          // 整格内容包一层：窄屏时只有这一层受网格约束，里面的 chip / 小字照常行内排
          return "<td" + (num ? ' class="cp-num"' : "") + (lab ? ' data-label="' + esc(lab) + '"' : "") + ">" +
            (cv ? '<div class="cp-cellv">' + cv + "</div>" : "") + "</td>";
        }).join("") + (hasMore ? '<td data-label="">' + (more ? '<button type="button" class="link" data-cp-more="' + esc(key) + '">' +
          (opened ? "收起 ▾" : "详情 ▸") + "</button>" : "") + "</td>" : "") + "</tr>" +
          (more ? '<tr class="cp-moretr" data-cp-morerow="' + esc(key) + '"' + (opened ? "" : " hidden") +
            '><td colspan="' + ncol + '">' + more + "</td></tr>" : "");
      }).join("") + "</tbody></table></div>";
  }
  function fold(key, title, html, open) {
    var k = pageKey(key);
    var isOpen = S.opened.hasOwnProperty(k) ? S.opened[k] : !!open;
    return '<details class="cp-detail" data-key="' + esc(k) + '"' + (isOpen ? " open" : "") + '><summary class="cp-summary">' +
      esc(title) + "</summary>" + (html || "") + "</details>";
  }
  function detail(summary, bodyHtml, o) {
    o = o || {};
    // 没给 key 时用标题（把数字换成 #，标题里「今天（开庭 6 / 20）」这种数变了也不会收起）当 key
    var key = o.key || ("d:" + String(summary || "").replace(/\d+/g, "#").slice(0, 48));
    return fold(key, summary, bodyHtml, o.open);
  }
  function btn(label, body, o) {
    o = o || {};
    if (o.why) {
      return '<button type="button" class="mini cp-dis ' + esc(o.cls || "") + '" data-cp-why="' + esc(o.why) + '" title="' +
        esc(o.why) + '">' + esc(label) + "</button>";
    }
    var a = ' data-cp-act="' + esc(JSON.stringify(body || {})) + '"';
    if (o.ask) a += ' data-cp-ask="' + esc(JSON.stringify(o.ask)) + '"';
    return '<button type="button" class="' + esc(o.cls || "") + '"' + a + (o.disabled ? " disabled" : "") + ">" + esc(label) + "</button>";
  }
  function menu(html, o) {
    o = o || {};
    if (!html) return "";
    var k = o.key ? pageKey(o.key) : "";
    var isOpen = k && S.opened[k] === true;
    return '<details class="cp-menu"' + (k ? ' data-key="' + esc(k) + '"' : "") + (isOpen ? " open" : "") + '><summary class="cp-summary">' +
      esc(o.label || "更多") + '</summary><div class="cp-menubody">' + html + "</div></details>";
  }
  function help(text, o) {
    o = o || {};
    if (!text) return "";
    return detail(o.title || "这是什么", o.html ? String(text) : esc(text), { key: o.key || ("h:" + String(text).slice(0, 30)) });
  }
  function once(el, html) {
    if (!el || el.getAttribute("data-cp-built") === "1") return false;
    el.innerHTML = html;
    el.setAttribute("data-cp-built", "1");
    return true;
  }
  function who(x) {
    x = x || {};
    if (S.full && x.raw_id) return esc(x.raw_name || "某人") + ' <span class="cp-muted">（' + esc(x.raw_id) + "）</span>";
    return esc(x.name || "") + (x.show ? ' <span class="cp-muted">' + esc(x.show) + "</span>" : "");
  }
  function group(x) {
    x = x || {};
    if (S.full && x.raw_id) {
      return "<b>群 " + esc(x.raw_id) + "</b>" + (x.raw_name ? " " + esc(x.raw_name) : "") +
        (x.show ? ' <span class="cp-muted cp-small">' + esc(x.show) + "</span>" : "");
    }
    return "<b>" + esc(x.show || "群#?") + "</b>" + (x.name ? " " + esc(x.name) : "");
  }
  function empty(text) { return '<div class="cp-empty">' + esc(text) + "</div>"; }
  function chip(text, tone) { return '<span class="cp-chip' + (tone ? " " + tone : "") + '">' + esc(text) + "</span>"; }
  function kpis(list, o) {
    o = o || {};
    var cols = Number(o.cols || 0);
    var cls = "cp-kpis" + (cols >= 2 && cols <= 4 ? " cp-kpis-" + cols : "");
    var rows = (list || []).map(function (k) {
      k = k || {};
      var tone = k.tone ? " tone-" + k.tone : "";
      var go = k.go ? ' data-cp-go="' + esc(k.go) + '" role="button" tabindex="0"' : "";
      return '<div class="cp-kpi' + tone + (k.go ? " cp-kpi-go" : "") + '"' + go + ">" +
        '<p class="cp-kpi-label">' + esc(k.label || "") + "</p>" +
        '<strong class="cp-kpi-value">' + esc(k.value == null ? "" : k.value) + "</strong>" +
        (k.sub ? '<p class="cp-kpi-sub">' + esc(k.sub) + "</p>" : "") + "</div>";
    });
    return '<div class="' + cls + '">' + rows.join("") + "</div>";
  }
  function card(inner, o) {
    o = o || {};
    var badge = "";
    if (o.badge != null && o.badge !== "") {
      badge = typeof o.badge === "object" ? chip(o.badge.text, o.badge.tone) : chip(o.badge);
    }
    var headInner = "";
    if (o.title || o.sub || o.right || badge) {
      headInner = "<div>" +
        (o.title ? '<h3 class="cp-card-title">' + esc(o.title) + "</h3>" : "") +
        (o.sub ? '<p class="cp-card-sub">' + esc(o.sub) + "</p>" : "") +
        '</div><div class="cp-card-right">' + badge + (o.right || "") + "</div>";
    }
    var body = '<div class="cp-card-body">' + (inner || "") + "</div>";
    if (o.open === true || o.open === false) {
      return '<details class="cp-card cp-card-open"' + (o.open ? " open" : "") + ">" +
        '<summary class="cp-summary cp-card-h">' + headInner + "</summary>" + body + "</details>";
    }
    return '<div class="cp-card">' + (headInner ? '<div class="cp-card-h">' + headInner + "</div>" : "") + body + "</div>";
  }
  function item(x) {
    x = x || {};
    var tone = x.tone ? " " + x.tone : "";
    var go = x.go ? ' data-cp-go="' + esc(x.go) + '" role="button" tabindex="0"' : "";
    var badge = "";
    if (x.badge != null && x.badge !== "") badge = typeof x.badge === "object" ? chip(x.badge.text, x.badge.tone) : chip(x.badge);
    return '<div class="cp-item' + tone + (x.go ? " cp-item-go" : "") + '"' + go + ">" +
      '<div class="cp-item-h">' + badge + '<strong class="cp-item-title">' + esc(x.title || "") + "</strong></div>" +
      (x.sub ? '<p class="cp-item-sub">' + esc(x.sub) + "</p>" : "") +
      (x.body ? '<div class="cp-item-body">' + String(x.body) + "</div>" : "") +
      (x.right ? '<div class="cp-item-right">' + x.right + "</div>" : "") + "</div>";
  }
  function module(x) {
    x = x || {};
    var badge = "";
    if (x.badge != null && x.badge !== "") badge = typeof x.badge === "object" ? chip(x.badge.text, x.badge.tone) : chip(x.badge);
    return '<div class="cp-module"' + (x.go ? ' data-cp-go="' + esc(x.go) + '" role="button" tabindex="0"' : "") + ">" +
      '<div class="cp-module-h"><strong class="cp-item-title">' + esc(x.title || "") + "</strong>" + badge +
      '<span class="cp-arrow">→</span></div>' +
      (x.desc ? '<p class="cp-module-desc">' + esc(x.desc) + "</p>" : "") +
      (x.stat ? '<p class="cp-module-stat">' + esc(x.stat) + "</p>" : "") + "</div>";
  }
  function bars(list) {
    list = list || [];
    var max = 1;
    list.forEach(function (b) { max = Math.max(max, Number((b || {}).max) || Number((b || {}).value) || 0); });
    return '<div class="cp-bars">' + list.map(function (b) {
      b = b || {};
      var v = Number(b.value) || 0;
      var pct = Math.max(0, Math.min(100, Math.round((v / max) * 100)));
      var num = b.num != null ? b.num : fmt(v);
      return '<div class="cp-bar-row' + (b.tone ? " " + b.tone : "") + '"><span class="cp-bar-label">' + esc(b.label || "") +
        '</span><span class="cp-bar-track"><i class="cp-bar-fill" style="--value:' + pct + '"></i></span>' +
        '<span class="cp-bar-num">' + esc(num) + "</span></div>";
    }).join("") + "</div>";
  }
  function checkRow(x) {
    x = x || {};
    var c = x.chip || {};
    var ch = typeof c === "object" ? chip(c.text, c.tone) : chip(c);
    return '<div class="cp-check"><div><strong>' + esc(x.name || "") + "</strong>" +
      (x.detail ? "<small>" + esc(x.detail) + "</small>" : "") + "</div>" + ch + "</div>";
  }
  function modelPicker(models, value, o) {
    o = o || {};
    var list = Array.isArray(models) ? models : [];
    var v = value == null ? "" : String(value);
    var opts = ['<option value=""' + (v ? "" : " selected") + ">" + esc(o.empty || "不选（留空：按这一项说明里的默认）") + "</option>"];
    var seen = false;
    list.forEach(function (m) {
      if (!m || !m.id) return;
      var tags = [];
      if (m.image === true) tags.push("能看图"); else if (m.image === false) tags.push("不能看图");
      if (m.tools === true) tags.push("能用工具");
      if (m.image == null && m.tools == null && !m.missing) tags.push("没标能力");
      if (m.chat) tags.push("对话模型，往往最贵");
      if (m.missing) tags.push("现在找不到，要重选");
      if (String(m.id) === v) seen = true;
      opts.push('<option value="' + esc(m.id) + '"' + (String(m.id) === v ? " selected" : "") + ">" +
        esc(m.id + (m.model && m.model !== m.id ? "（" + m.model + "）" : "") + (tags.length ? " · " + tags.join(" · ") : "")) + "</option>");
    });
    if (v && !seen) opts.push('<option value="' + esc(v) + '" selected>' + esc(v + " · 现在找不到，要重选") + "</option>");
    if (!list.length && !v) return '<span class="cp-muted">（读不到模型列表：去配置页选）</span>';
    return '<select class="cp-select cp-model"' + (o.key ? ' data-cp-conf-input="' + esc(o.key) + '"' : "") + ">" + opts.join("") + "</select>";
  }
  function groupPick(list, o) {
    o = o || {};
    var v = o.value == null ? (o.all === false ? "" : "*") : String(o.value);
    var opts = [];
    if (o.all !== false) opts.push(["*", "所有群"]);
    (list || []).forEach(function (g) { if (g && g.ref) opts.push([g.ref, (g.show || "群#?") + (g.name ? " " + g.name : "")]); });
    if (o.private) opts.push(["p", "私聊"]);
    return '<select class="' + esc(o.cls || "cp-select") + '">' + opts.map(function (x) {
      return '<option value="' + esc(x[0]) + '"' + (x[0] === v ? " selected" : "") + ">" + esc(x[1]) + "</option>";
    }).join("") + "</select>";
  }
  function copyLink(hash, o) {
    o = o || {};
    if (!hash && hash !== 0) return "";
    var u = fullUrl(hash);
    return '<span class="cp-link"><button type="button" class="pri" data-cp-copy="' + esc(u) + '">' +
      esc(o.label || "复制直达地址") + "</button>" + (o.short ? "" : '<span class="cp-url">' + esc(u) + "</span>") + "</span>";
  }
  function stepsHtml(g, landed) {
    var st = (g.steps || []).filter(Boolean);
    var out = "";
    if (g.hash) {
      out += "<div>" + copyLink(g.hash) + "</div>";
      if (st.length) out += '<div class="cp-small cp-muted">粘到浏览器地址栏回车，' + esc(landed || "到了以后") + "：</div>";
    } else if (g.nav) {
      out += "<div>" + esc(g.nav) + (st.length ? "，然后：" : "") + "</div>";
    }
    if (st.length) out += '<ol class="cp-steps">' + st.map(function (s) { return "<li>" + esc(s) + "</li>"; }).join("") + "</ol>";
    if (g.hash && g.nav) out += '<div class="cp-small cp-muted">不想复制：' + esc(g.nav) + (st.length ? "，再照上面点" : "") + "。</div>";
    return out;
  }
  function confRow(c) {
    c = c || {};
    var k = String(c.key || "");
    var v = c.value;
    var h = "";
    if (c.type === "bool") {
      h = '<button type="button" class="' + (v === true ? "" : "pri") + '" data-cp-conf="' + esc(k) + '" data-cp-val="' +
        (v === true ? "false" : "true") + '">' + (v === true ? "关掉" : "打开") + "</button>" +
        '<span class="cp-small cp-muted">现在：' + (v === true ? "开" : "关") + "</span>";
    } else if (c.type === "provider" || String(c.special || "").indexOf("select_provider") === 0) {
      var models = S.doc && S.doc.models;
      h = modelPicker(models, v, { key: k }) +
        ((Array.isArray(models) && models.length) || v ? '<button type="button" class="pri" data-cp-conf="' + esc(k) + '">改成这个</button>' : "");
    } else if (c.type === "select" || Array.isArray(c.options)) {
      var labels = c.labels || c.options || [];
      var opts = c.options || [];
      h = '<select class="cp-select" data-cp-conf-input="' + esc(k) + '">' + opts.map(function (o, i) {
        return '<option value="' + esc(o) + '"' + (o === v ? " selected" : "") + ">" + esc(labels[i] == null ? o : labels[i]) + "</option>";
      }).join("") + '</select><button type="button" class="pri" data-cp-conf="' + esc(k) + '">改</button>';
    } else if (c.type === "int" || c.type === "float") {
      h = '<input type="number" class="cp-input cp-num" data-cp-conf-input="' + esc(k) + '" value="' + esc(v == null ? "" : v) + '"' +
        (c.min != null ? ' min="' + esc(c.min) + '"' : "") + (c.max != null ? ' max="' + esc(c.max) + '"' : "") +
        ' step="' + esc(c.step != null ? c.step : c.type === "int" ? 1 : "any") + '">' +
        '<button type="button" class="pri" data-cp-conf="' + esc(k) + '">改</button>' +
        (c.min === -1 ? '<span class="cp-small cp-muted">（-1 = 不限 · 0 = 不调）</span>'
          : (c.min != null || c.max != null ? '<span class="cp-small cp-muted">（' + esc(c.min != null ? c.min : "…") + "～" +
            esc(c.max != null ? c.max : "…") + "）</span>" : "")) +
        (c.min === -1 && Number(c.value) === -1 ? '<span class="cp-small cp-muted">现在：不限</span>'
          : c.min === -1 && Number(c.value) === 0 ? '<span class="cp-small cp-muted">现在：不调</span>' : "");
    } else {
      h = '<input type="text" class="cp-input" data-cp-conf-input="' + esc(k) + '" value="' + esc(v == null ? "" : v) + '">' +
        '<button type="button" class="pri" data-cp-conf="' + esc(k) + '">改</button>';
    }
    return '<div class="cp-conf-row" data-cp-conf-box="' + esc(k) + '"><div class="cp-conf-label">' + esc(c.label || k) + "</div>" +
      '<div class="cp-conf">' + h + "</div>" +
      (c.hint ? '<p class="cp-note cp-small">' + esc(c.hint) + "</p>" : "") + "</div>";
  }
  function confRows(list) {
    list = Array.isArray(list) ? list : [];
    if (!list.length) return empty("后端还没给可改的清单（插件版本旧了）：去插件配置里改。");
    var order = [], groups = {};
    list.forEach(function (c) {
      var g = String((c && c.group) || "开关");
      if (!groups[g]) { groups[g] = []; order.push(g); }
      groups[g].push(c);
    });
    order.sort(function (a, b) {
      var ia = CONF_GROUPS.indexOf(a), ib = CONF_GROUPS.indexOf(b);
      return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib);
    });
    return '<div class="cp-stack">' + order.map(function (g) {
      return card(groups[g].map(confRow).join(""), { title: g });
    }).join("") + "</div>";
  }
  function field(x) {
    x = x || {};
    var k = String(x.key || "");
    var ctl = "";
    if (x.type === "select") {
      ctl = '<select class="cp-select" data-cp-input="' + esc(k) + '">' + (x.options || []).map(function (o) {
        var val = o && typeof o === "object" ? o.value : o;
        var lab = o && typeof o === "object" ? (o.label == null ? o.value : o.label) : o;
        return '<option value="' + esc(val) + '"' + (String(val) === String(x.value == null ? "" : x.value) ? " selected" : "") + ">" + esc(lab) + "</option>";
      }).join("") + "</select>";
    } else {
      var type = x.type === "search" ? "search" : "text";
      ctl = '<input type="' + type + '" class="cp-input' + (type === "search" ? " cp-search" : "") + '" data-cp-input="' + esc(k) +
        '" value="' + esc(x.value == null ? "" : x.value) + '" placeholder="' + esc(x.placeholder || "") + '" autocomplete="off">';
    }
    return '<label class="cp-field"><span class="cp-field-label">' + esc(x.label || "") + "</span>" + ctl + "</label>";
  }
  function toolbar(left, right) {
    var l = Array.isArray(left) ? left.join("") : String(left || "");
    var r = Array.isArray(right) ? right.join("") : String(right || "");
    return '<div class="cp-toolbar"><div class="cp-toolbar-l">' + l + '</div><div class="cp-btnrow">' + r + "</div></div>";
  }
  function pagination(total, page, size, key) {
    var n = Math.max(1, Math.ceil(Number(total || 0) / Math.max(1, Number(size || 20))));
    var p = Math.min(n, Math.max(1, Number(page || 1)));
    function b(label, to, dis) {
      return '<button type="button"' + (dis ? " disabled" : "") + ' data-cp-page="' + esc(String(key) + ":" + to) + '">' + esc(label) + "</button>";
    }
    return '<div class="cp-pager">' + b("上一页", Math.max(1, p - 1), p <= 1) +
      '<span class="cp-small cp-muted">第 ' + p + " / " + n + " 页</span>" + b("下一页", Math.min(n, p + 1), p >= n) + "</div>";
  }
  function exportBtn(label) {
    var ex = S.o && S.o.debug && S.o.debug.export;
    if (!ex) return "";
    return '<button type="button" class="pri" data-cp-export="1">' + esc(label || ex.label || "导出排障信息") + "</button>";
  }

  // ───────── 内置页面块 ─────────
  function docItemHtml(x, brief) {
    var lv = levelOf(x);
    var tone = lv === "error" ? "bad" : lv === "warn" ? "warn" : lv === "ok" ? "ok" : "";
    var body = "";
    if (x.now) body += "<div><span class=\"cp-muted\">现在：</span>" + esc(x.now) + "</div>";
    if (x.why) body += "<div><span class=\"cp-muted\">影响：</span>" + esc(x.why) + "</div>";
    if (!brief) {
      if (x.fix) body += "<div><span class=\"cp-muted\">怎么改：</span>" + esc(x.fix) + "</div>";
      if (x.where) body += "<div><span class=\"cp-muted\">去哪改：</span>" + esc(x.where) + "</div>";
    } else {
      var fx = fixText(x);
      if (fx) body += "<div><span class=\"cp-muted\">改：</span>" + esc(fx) + "</div>";
    }
    body += goHtml(x);
    if (x.faq && x.faq.q) {
      body += '<div class="cp-faq">常见问题「' + esc(x.faq.q) + "」" + (x.faq.a ? "：" + esc(x.faq.a) : "") + "</div>";
    }
    return item({
      title: x.title || "",
      badge: { text: LEVEL_NAME[lv], tone: LEVEL_TONE[lv] },
      tone: tone,
      body: body,
      right: x.first ? chip("新手先做", "info") : ""
    });
  }
  function goHtml(x) {
    var g = x && x.go;
    if (!g || typeof g !== "object") return "";
    if (g.kind === "conf") {
      var conf = Object.assign({}, g, { hint: g.where || "" });
      // 每条要改的设置各用一个 details key（体检页 7 个「也可以去配置页改」以前共用一个 key，
      // 开中间任意一个，下次重画就被收起）。同一条配置出现在两处时再用条目 id 分开。
      var dk = "doc_go:" + (g.key || g.hash || g.nav || "") + (x && (x.id || x.title) ? ":" + (x.id || x.title) : "");
      return '<div class="cp-go">' + confRow(conf) +
        ((g.hash || g.nav) ? detail("也可以去配置页改", stepsHtml(g, "会直接弹出本插件的配置"), { key: dk }) : "") + "</div>";
    }
    if (g.kind === "link" && (g.hash || g.nav || (g.steps || []).length)) {
      return '<div class="cp-go"><p class="cp-small cp-muted">去改：</p>' + stepsHtml(g) + "</div>";
    }
    return "";
  }
  function recheckRow() {
    var at = S.doc && S.doc.at ? ago(S.doc.at) + "查的 · " : "";
    return '<div class="cp-note cp-small">' + esc(at) + "只读：不调模型、不连外网、不改任何设置 " +
      '<button type="button" data-cp-recheck="1">重新检查</button></div>';
  }
  function docSummaryText() {
    var doc = S.doc;
    if (!doc || doc._err) return "";
    var items = (doc.items || []).slice();
    var lines = [headlineOf(doc)];
    items.filter(function (x) { return levelOf(x) === "error"; }).forEach(function (x) {
      lines.push("要处理：" + String(x.title || ""));
    });
    items.filter(function (x) { return levelOf(x) === "warn"; }).forEach(function (x) {
      lines.push("建议：" + String(x.title || ""));
    });
    return lines.join("\n");
  }
  function builtinDoctor(el, st, P) {
    var doc = S.doc;
    var h = '<div class="cp-hero"><span class="cp-hero-kicker">INSPECT · 体检</span>' +
      '<h3 class="cp-hero-title">体检只读：不调模型、不连外网、不改设置</h3>' +
      (doc && doc.headline ? '<p class="cp-hero-body cp-hero-lead"><strong>' + esc(doc.headline) + "</strong></p>" : "") +
      '<p class="cp-hero-body">要处理 / 建议在前，提示、正常收着；每一条下面有「去改」。</p></div>';
    if (!doc) { el.innerHTML = h + empty("正在体检……"); return; }
    if (doc._err) {
      el.innerHTML = h + '<div class="cp-err">体检结果拿不到：' + esc(doc._err) + "</div>" + recheckRow();
      return;
    }
    var items = doc.items || [];
    var by = { error: [], warn: [], info: [], ok: [], skip: [] };
    items.forEach(function (x) { by[levelOf(x)].push(x); });
    by.info = by.info.filter(function (x) { return x.first; }).concat(by.info.filter(function (x) { return !x.first; }));
    h += '<div class="cp-toolbar"><span class="cp-small cp-muted">' +
      esc(sumText(doc.summary || countItems(items))) + '</span><div class="cp-btnrow">' +
      '<button type="button" class="pri" data-cp-copysum="1">复制摘要</button></div></div>';
    h += '<div class="cp-stack">';
    if (!by.error.length && !by.warn.length) h += empty("没有要处理的事，也没有建议。");
    by.error.forEach(function (x) { h += docItemHtml(x); });
    by.warn.forEach(function (x) { h += docItemHtml(x); });
    h += "</div>";
    if (by.info.length) {
      h += fold("doc_info", "提示（" + by.info.length + "）", '<div class="cp-stack">' +
        by.info.map(function (x) { return docItemHtml(x, true); }).join("") + "</div>",
        !by.error.length && !by.warn.length);
    }
    if (by.ok.length) {
      h += fold("doc_ok", "另有 " + by.ok.length + " 项正常", '<ul class="cp-list">' + by.ok.map(function (x) {
        return "<li>" + esc(x.title || "") + (x.now ? ' <span class="cp-muted">· ' + esc(x.now) + "</span>" : "") + "</li>";
      }).join("") + "</ul>");
    }
    if (by.skip.length) {
      h += fold("doc_skip", by.skip.length + " 项查不了", '<ul class="cp-list">' + by.skip.map(function (x) {
        return "<li>" + esc(x.title || "") + (x.now ? ' <span class="cp-muted">· ' + esc(x.now) + "</span>" : "") + "</li>";
      }).join("") + "</ul>");
    }
    var pe = doc.peers;
    if (pe && (pe.known || []).length) {
      var inst = pe.installed || [], miss = (pe.known || []).filter(function (n) { return inst.indexOf(n) < 0; });
      h += fold("doc_peers", "同类插件：认得 " + (pe.known || []).length + " 个，现在装了 " + inst.length + " 个",
        (inst.length ? "<div>装了：" + esc(inst.join("、")) +
          '<span class="cp-muted">（一起装会怎样、要不要去它哪项关，写在上面对应的那一条里）</span></div>' : "") +
        (miss.length ? '<div class="cp-muted">没装：' + esc(miss.join("、")) + "</div>" : ""));
    }
    el.innerHTML = h + recheckRow();
  }
  function builtinSpend(el, st, P) {
    var sp = S.spend;
    if (!sp) { el.innerHTML = empty("正在读花费……"); return; }
    if (sp._err) { el.innerHTML = '<div class="cp-err">花费读不到：' + esc(sp._err) + "</div>"; return; }
    var rows = (sp.rows || []).map(function (r) {
      var use = "<b>" + esc(r.use || "") + "</b>" + (r.model ? '<div class="cp-small cp-muted">' + esc(r.model) + "</div>" : "");
      var ac = String(r.after_cap || "");
      if (ac) use += '<div class="cp-small cp-muted">' + esc(/^到上限以后/.test(ac) ? ac : "到上限以后：" + ac) + "</div>";
      if (r.where) use += '<div class="cp-small cp-muted">去哪改：' + esc(r.where) + "</div>";
      var today = esc(r.today_text != null ? r.today_text
        : fmt(r.today || 0) + (r.cap === null || Number(r.cap) < 0 ? " / 不限" : r.cap != null ? " / " + fmtInt(r.cap) : ""));
      if (r.paused) today += '<div class="cp-small">（连续失败，暂停到 ' + esc(r.paused) + "）</div>";
      return [{ html: use }, { html: today }, r.tokens_text != null ? r.tokens_text : fmt(r.tokens || 0),
        r.d7_text != null ? r.d7_text : fmt(r.d7 || 0) + " 次"];
    });
    if (sp.money) rows.push([{ html: "<b>合计</b>" }, "", sp.money, ""]);
    var inner = '<p class="cp-note cp-small">' + esc(SPEND_NOTE) + "</p>" +
      (sp.note ? '<p class="cp-note">' + esc(sp.note) + "</p>" : "") +
      table(["用途", "今天 次数 / 上限", "今天 token", "近 7 天次数"], rows,
        { empty: "这个插件不额外调模型。", num: [1, 2, 3] }) +
      (sp.notes || []).map(function (x) { return '<p class="cp-note cp-small">' + esc(x) + "</p>"; }).join("");
    el.innerHTML = card(inner, { title: "花费细账", sub: "每个用途一行：今天几次、上限、token、近 7 天", right: sp.money ? chip(sp.money, "info") : "" });
  }
  function builtinAudit(el, st, P) {
    el.innerHTML = table(["什么时候", "谁", "在哪", "做了什么"], (st.audit || []).map(function (a) {
      return [{ html: ago(a.t) }, a.who || "", a.where || "面板", a.what || ""];
    }), { empty: "还没在面板上做过什么。" });
  }
  var BUILTINS = { doctor: builtinDoctor, spend: builtinSpend, audit: builtinAudit };

  // ───────── 画（只画当前页）─────────
  function keepOpen(el, fn) {
    if (!el) return;
    Array.prototype.forEach.call(el.querySelectorAll("details[data-key]"), function (d) {
      S.opened[d.getAttribute("data-key")] = d.open;
    });
    try {
      fn();
    } catch (e) {
      el.innerHTML = '<div class="cp-err">这一页画不出来：' + esc(msgOf(e)) + "</div>";
    }
  }
  function renderPage() {
    var box = $("cp-page");
    if (!box) return;
    var p = pageOf(S.page);
    if (!S.st) { box.innerHTML = empty("正在读插件状态……"); return; }
    if (!p || typeof p.render !== "function") { box.innerHTML = empty(PAGE_MISSING); return; }
    var self = p;
    keepOpen(box, function () { self.render(box, S.st, CourtPanel); });
    mountHolds(box);
  }

  // ── 「这一阵」 ──
  function holdsOpt() { var h = S.o && S.o.holds; return h && typeof h === "object" ? h : null; }
  function holdRows(st) {
    var h = holdsOpt();
    if (!h || !st) return [];
    var r = typeof h.rows === "function" ? call(h.rows, st, CourtPanel) : (st.holds && st.holds.rows);
    return Array.isArray(r) ? r : [];
  }
  function holdScopes(st) {
    var h = holdsOpt();
    if (!h || h.scopes === false) return null;
    var list = typeof h.scopes === "function" ? call(h.scopes, st, CourtPanel) : null;
    if (!Array.isArray(list)) {
      list = [{ ref: "*", show: "所有群" }].concat((st.seen || []).filter(function (g) { return g && g.ref; }));
      if (h.private) list.push({ ref: "p", show: "私聊" });
    }
    return list;
  }
  function hourLabel(x) {
    if (x === "morning") return "到明早 8 点";
    var n = Number(x);
    return n < 1 ? Math.round(n * 60) + " 分钟" : n + " 小时";
  }
  function holdButtons(st) {
    var h = holdsOpt();
    var b = h && (typeof h.buttons === "function" ? call(h.buttons, st, CourtPanel) : h.buttons);
    return Array.isArray(b) ? b : [];
  }
  function selectHtml(list, value, cls, label) {
    return '<select class="cp-select ' + esc(cls || "") + '"' + (label ? ' aria-label="' + esc(label) + '"' : "") + ">" + list.map(function (x) {
      return '<option value="' + esc(x[0]) + '"' + (String(x[0]) === String(value) ? " selected" : "") + ">" + esc(x[1]) + "</option>";
    }).join("") + "</select>";
  }
  function renderHolds(slot) {
    var h = holdsOpt();
    if (!slot || !h || !S.st) return;
    var st = S.st;
    var scopes = holdScopes(st);
    var hours = typeof h.hours === "function" ? call(h.hours, st, CourtPanel) : h.hours;
    hours = (hours && hours.length) ? hours : HOLD_HOURS;
    var hdef = typeof h.hoursDefault === "function" ? call(h.hoursDefault, st, CourtPanel) : h.hoursDefault;
    var sel = S.holdsSel;
    var scopeVal = sel.scope != null ? sel.scope : (h.scope || "*");
    var hourVal = sel.hours != null ? sel.hours : (hdef != null ? hdef : hours[0]);
    var whoVal = sel.who || "";
    var html = '<div class="cp-holds">' +
      '<div class="cp-card-h"><div><h3 class="cp-card-title">' + esc(h.title || "这一阵（临时，到点自己恢复）") + "</h3></div>" +
      '<div class="cp-card-right">' + (h.help ? help(h.help, { key: "_holds_help" }) : "") + "</div></div>" +
      '<div class="cp-holds-bar">' +
      (scopes ? selectHtml(scopes.map(function (s) { return [s.ref, (s.show || "") + (s.name ? " " + s.name : "")]; }), scopeVal, "cp-hscope", "范围") : "") +
      (h.person ? (function () {
        var ppl = (typeof h.person.list === "function" ? call(h.person.list, st, CourtPanel) : null) || [];
        var po = ppl.map(function (p) { return [p.ref, (p.show || "") + (p.name ? " · " + p.name : "")]; });
        var list = po.length ? [["", h.person.placeholder || "选一个人…"]].concat(po) : [["", h.person.empty || "（这次运行还没见过人）"]];
        return selectHtml(list, whoVal, "cp-hwho", "谁");
      })() : "") +
      selectHtml(hours.map(function (x) { return [x, hourLabel(x)]; }), hourVal, "cp-hhours", "多久") +
      '<span class="cp-btnrow cp-hbtns">' + holdButtons(st).map(function (b, i) {
        return b.why ? btn(b.label, null, { why: b.why, cls: b.cls }) :
          '<button type="button"' + (b.cls ? ' class="' + esc(b.cls) + '"' : "") + ' data-cp-hold="' + i + '">' + esc(b.label) + "</button>";
      }).join("") + "</span></div>" +
      '<p class="cp-holds-note cp-small cp-muted">' + esc(typeof h.note === "function" ? (call(h.note, st, CourtPanel) || "") : (h.note || "")) + "</p>" +
      '<div class="cp-holds-list"></div></div>';
    slot.innerHTML = html;
    var note = slot.querySelector(".cp-holds-note");
    if (note && !note.textContent) note.hidden = true;
    var rows = holdRows(st);
    var list = slot.querySelector(".cp-holds-list");
    list.innerHTML = rows.length
      ? '<p class="cp-small cp-muted">现在临时生效的：</p><ul class="cp-list">' + rows.map(function (r) {
        return "<li><b>" + esc(r.where || r.show || "") + "</b> " + esc(r.what || "") + " · " + esc(until(r)) + "自己恢复" +
          (r.by ? ' <span class="cp-muted cp-small">· ' + esc(r.by) + "设的</span>" : "") +
          btn("撤销", r.undo || { op: "unhold", id: r.id }, { cls: "mini" }) + "</li>";
      }).join("") + "</ul>"
      : empty(h.empty || HOLD_EMPTY);
  }
  function mountHolds(box) {
    var slot = box.querySelector("[data-cp-holds]");
    if (!slot) return;
    if (!holdsOpt()) { if (slot.parentNode) slot.parentNode.removeChild(slot); return; }
    renderHolds(slot);
  }
  async function holdClick(b) {
    var h = holdsOpt(), slot = b.closest(".cp-holds");
    var spec = holdButtons(S.st)[Number(b.getAttribute("data-cp-hold"))];
    if (!h || !slot || !spec) return;
    var sc = slot.querySelector(".cp-hscope"), hr = slot.querySelector(".cp-hhours"), wh = slot.querySelector(".cp-hwho");
    var body = Object.assign({ op: spec.op || "hold", kind: spec.kind }, spec.body || {});
    if (!spec.noScope) body.scope = sc ? sc.value : (body.scope || "*");
    if (spec.who) {
      if (!wh || !wh.value) { toast((h.person && h.person.need) || "先在下拉里选一个人。", true); if (wh) wh.focus(); return; }
      body.who = wh.value;
    }
    if (hr && !spec.noHours) {
      if (hr.value === "morning") body.until = "morning";
      else body.hours = Number(hr.value);
    }
    var scopeText = sc && sc.selectedIndex >= 0 ? sc.options[sc.selectedIndex].text : "所有群";
    var q = typeof spec.ask === "function" ? call(spec.ask, body, scopeText) : spec.ask;
    if (q && !(await ask(q))) { toast("算了：什么都没动。"); return; }
    act(body, b);
  }
  async function confClick(b) {
    var key = b.getAttribute("data-cp-conf") || "", val;
    if (b.hasAttribute("data-cp-val")) {
      val = b.getAttribute("data-cp-val") === "true";
    } else {
      var box = b.closest("[data-cp-conf-box]") || b.parentNode;
      var inp = box && box.querySelector("[data-cp-conf-input]");
      if (!inp) return;
      val = inp.value;
      if (inp.type === "number") {
        if (String(val).trim() === "") { toast("要填一个数。", true); return; }
        val = Number(val);
      }
    }
    await act({ op: "set_conf", key: key, value: val }, b);
  }

  // ───────── 读接口 ─────────
  async function loadState(extra) {
    var params = Object.assign({}, S.full ? { full: 1 } : {}, S.full && S.freshFull ? { fresh: 1 } : {}, extra || {});
    S.freshFull = false;
    var d = await S.api.apiGet("state", params);
    if (!d || typeof d !== "object") throw new Error("插件回的东西看不懂");
    S.st = d;
    S.lastOk = Date.now();
    showErr("");
    if (S.o.onState) call(S.o.onState, d, CourtPanel);
    return d;
  }
  async function loadDoctor(refresh) {
    try {
      S.doc = await S.api.apiGet("doctor", refresh ? { refresh: 1 } : {});
      if (!S.doc || typeof S.doc !== "object") S.doc = { _err: "回的东西看不懂" };
    } catch (e) {
      S.doc = { _err: msgOf(e) };
    }
    S.docAt = Date.now();
  }
  async function loadSpend() {
    try {
      S.spend = await S.api.apiGet("spend", {});
      if (!S.spend || typeof S.spend !== "object") S.spend = { _err: "回的东西看不懂" };
    } catch (e) {
      S.spend = { _err: msgOf(e) };
    }
    S.spendAt = Date.now();
  }
  function editing() {
    var a = document.activeElement;
    if (!a || !S.root || !S.root.contains(a) || a.id === "cp-full") return false;
    var t = (a.tagName || "").toUpperCase();
    if (t === "TEXTAREA" || t === "SELECT") return true;
    return t === "INPUT" && /^(text|search|number|email|url|tel|password|)$/i.test(a.type || "");
  }
  async function tick(force) {
    if (!S.api) return;
    if (!force && (S.busy || S.asking || document.visibilityState === "hidden" || editing())) return;
    var jobs = [loadState().catch(function (e) { oops("读不到插件状态：", e); })];
    if (force || Date.now() - S.docAt > SLOW_MS) jobs.push(loadDoctor(false));
    if (force || Date.now() - S.spendAt > SLOW_MS) jobs.push(loadSpend());
    await Promise.all(jobs);
    render();
  }
  async function reload() {
    try { await loadState(); } catch (e) { oops("读不到插件状态：", e); }
    render();
  }
  async function recheck() {
    var b = document.querySelector("[data-cp-recheck]");
    if (b) b.disabled = true;
    await loadDoctor(true);
    render();
  }
  // 顶栏「立即刷新」：刷完把那句「正在刷新……」换成结果（4 秒后自己消失，不会一直挂在页头下）
  async function doRefresh(b) {
    if (b) b.disabled = true;
    toast("正在刷新……");
    try { await tick(true); toast("刷新好了。"); }
    catch (e) { toast("没刷新成：" + msgOf(e), true); }
    finally { if (b) b.disabled = false; }
  }

  // ───────── 确认框、act ─────────
  function ask(q) {
    q = q || {};
    // 一个确认框只让问一件不可逆的事：第二个开着的时候再点别的确认按钮，直接当「算了」，
    // 不覆盖第一个框（否则第一个 Promise 永远不 resolve，按钮永久 disabled，确认码也白作废）
    if (S.asking) return Promise.resolve(false);
    return new Promise(function (resolve) {
      var box = $("cp-ask");
      if (!box) { resolve(false); return; }
      var secLeft = Number(q.sec || 0), timer = null;
      var held = [];
      S.asking = true;
      box.setAttribute("role", "dialog");
      box.setAttribute("aria-modal", "true");
      box.setAttribute("aria-label", String(q.title || "确定吗？"));
      box.innerHTML = "<div><b>" + esc(q.title || "确定吗？") + "</b></div>" +
        ((q.lines || []).length ? "<ul>" + q.lines.map(function (x) { return "<li>" + esc(x) + "</li>"; }).join("") + "</ul>" : "") +
        '<div class="cp-btnrow"><button type="button" class="danger" id="cp-ask-ok">' + esc(q.ok || "确定") + "</button>" +
        '<button type="button" id="cp-ask-no">' + esc(q.cancel || "算了") + '</button> <span id="cp-ask-left" class="cp-small cp-muted"></span></div>';
      box.hidden = false;
      // 弹框期间把页面上其它会动数据的按钮先禁掉（关框恢复），免得第二个点进来把框顶掉
      Array.prototype.forEach.call(document.querySelectorAll("[data-cp-act],[data-cp-hold],[data-cp-conf],[data-ct-forget]"), function (b) {
        if (b && !b.disabled && !box.contains(b)) { b.disabled = true; held.push(b); }
      });
      function done(v) {
        if (timer) clearInterval(timer);
        box.hidden = true;
        box.innerHTML = "";
        S.asking = false;
        held.forEach(function (b) { b.disabled = false; });
        held = [];
        document.removeEventListener("keydown", key);
        resolve(v);
      }
      function key(ev) { if (ev.key === "Escape") done(false); }
      function show() { var l = $("cp-ask-left"); if (l && secLeft) l.textContent = "确认码 " + secLeft + " 秒内有效"; }
      $("cp-ask-ok").onclick = function () { done(true); };
      $("cp-ask-no").onclick = function () { done(false); };
      document.addEventListener("keydown", key);
      if (secLeft) {
        show();
        timer = setInterval(function () {
          secLeft -= 1;
          if (secLeft <= 0) {
            clearInterval(timer);
            timer = null;
            var ok = $("cp-ask-ok"), l = $("cp-ask-left");
            if (ok) ok.disabled = true;
            if (l) l.textContent = "确认码过期了：点「算了」，再点一次按钮。";
          } else show();
        }, 1000);
      }
      try { box.scrollIntoView({ block: "nearest" }); } catch (e) { /* 老浏览器 */ }
      var no = $("cp-ask-no");
      if (no) no.focus();
    });
  }
  function challenge(d) {
    if (!d || typeof d !== "object") return null;
    var c = d.confirm;
    if (c && typeof c === "object") {
      var code = c.code != null ? c.code : c.token;
      if (code == null) return null;
      return { code: code, title: c.title || c.text || c.what || d.what || "确定吗？", lines: c.lines || [],
        sec: Number(c.sec || c.expires_in || c.ttl || 60), field: c.field || (S.o && S.o.confirmField) || "confirm", ok: c.ok };
    }
    if (typeof c === "string" && c) {
      return { code: c, title: d.what || d.msg || "确定吗？", lines: d.lines || [], sec: Number(d.expires || 60),
        field: (S.o && S.o.confirmField) || "confirm" };
    }
    if (d.need_confirm) {
      return { code: true, title: d.what || d.msg || "确定吗？", lines: d.lines || [], sec: 0,
        field: (S.o && S.o.confirmField) || "confirm" };
    }
    return null;
  }
  function applied(d) {
    var next = null;
    if (S.o.isState && call(S.o.isState, d, CourtPanel)) next = d;
    else if (d && d.state && typeof d.state === "object") next = d.state;
    if (next) {
      S.st = next;
      S.lastOk = Date.now();
      if (S.o.onState) call(S.o.onState, next, CourtPanel);
      render();
      return Promise.resolve();
    }
    return reload();
  }
  async function act(body, el) {
    // 确认框开着的时候不许再发第二个 action（第一个的确认码还在等），
    // 也不让 S.busy 跨 await 一直挂着（那会把 8 秒的 lm_sync 期间轮询全卡住）
    if (!S.api || S.busy || S.asking) return null;
    S.busy = true;
    if (el) el.disabled = true;
    var d = null;
    try {
      d = await S.api.apiPost("action", Object.assign({}, body, S.full ? { full: 1 } : {}));
      var ch = challenge(d);
      if (ch) {
        S.busy = false;
        var ok = await ask({ title: ch.title, lines: ch.lines, ok: ch.ok, sec: ch.sec });
        if (!ok) { toast("算了：什么都没动。"); return d; }
        S.busy = true;
        var b2 = Object.assign({}, body, S.full ? { full: 1 } : {});
        b2[ch.field] = ch.code;
        d = await S.api.apiPost("action", b2);
      }
      toast((d && d.msg) || "好了。", false, d && d.undo);
      showErr("");
      if (body && (body.op === "set_conf" || body.op === "conf_ack")) await loadDoctor(false);
      await applied(d);
    } catch (e) {
      toast("没成：" + msgOf(e), true);
      try { await loadState(); render(); } catch (e2) { /* 页面过期了（插件重启过）：上面那句已经说了 */ }
    } finally {
      S.busy = false;
      if (el) el.disabled = false;
    }
    return d;
  }

  // ───────── 复制 ─────────
  function selectText(el) {
    try {
      var r = document.createRange();
      r.selectNodeContents(el);
      var sel = window.getSelection();
      sel.removeAllRanges();
      sel.addRange(r);
      return true;
    } catch (e) { return false; }
  }
  async function copyText(u) {
    var ok = false, how = "", err = "";
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) { await navigator.clipboard.writeText(u); ok = true; how = "clipboard"; }
      else err = "没有 navigator.clipboard（不是 https / localhost 打开的）";
    } catch (e) { ok = false; err = String((e && e.name ? e.name + "：" : "") + msgOf(e)).slice(0, 160); }
    if (!ok) {
      var ta = null;
      try {
        ta = document.createElement("textarea");
        ta.value = u;
        ta.setAttribute("readonly", "");
        ta.style.position = "fixed";
        ta.style.top = "0";
        ta.style.left = "0";
        ta.style.opacity = "0";
        document.body.appendChild(ta);
        ta.focus();
        ta.select();
        ok = !!document.execCommand("copy");
        how = ok ? "execCommand" : "";
      } catch (e) { ok = false; }
      if (ta && ta.parentNode) ta.parentNode.removeChild(ta);
    }
    S.copied = { ok: ok, how: how, url: u, clipboard_err: err };
    CourtPanel.copied = S.copied;
    return ok;
  }
  async function doCopy(b) {
    var u = b.getAttribute("data-cp-copy") || "";
    var ok = await copyText(u);
    var rel = u.charAt(0) === "#";
    if (ok) {
      toast(rel ? "复制好了（只有 # 后面那截）：在浏览器地址栏里，把 WebUI 地址里 # 和后面的字换成它，回车。"
        : "复制好了：粘到浏览器地址栏回车（别在这个面板里打开，会被关在框里）。");
      return;
    }
    var span = b.parentNode && b.parentNode.querySelector(".cp-url");
    if (span) selectText(span);
    // short 模式的按钮旁边没渲染地址：失败时把地址直接写进提示里，不然「按 Ctrl+C」没东西可复制
    toast(span
      ? "这里复制不了：地址已经选中了，按 Ctrl+C 复制，再粘到浏览器地址栏回车。"
      : "这里复制不了：手动复制这个地址 " + u + "，粘到浏览器地址栏回车。", true);
  }
  async function copySummary(b) {
    var text = docSummaryText();
    if (!text) { toast("体检还没读到，没东西可复制。", true); return; }
    var ok = await copyText(text);
    if (ok) toast("复制好了：体检摘要（一句话状态 + 要处理 / 建议）。");
    else toast("这里复制不了：按 Ctrl+C 手动复制。", true);
  }
  function doCopyConfig() {
    var dir = pluginDir(S.o || {});
    if (!dir) { toast("不知道插件目录名：去左侧「插件」里找本插件的卡片。", true); return; }
    var btnEl = document.querySelector("[data-cp-copycfg]");
    var u = fullUrl("/extension?open_config=" + dir);
    copyText(u).then(function (ok) {
      if (ok) toast("复制好了：粘到浏览器地址栏回车，会直接弹出本插件的配置。");
      else {
        var sel = btnEl ? selectText(btnEl) : false;
        toast("这里复制不了：" + (sel ? "按钮已经选中了，" : "") + "地址是 " + u + "，按 Ctrl+C 复制。", true);
      }
    });
  }

  // ───────── 导出 ─────────
  async function doExport(b) {
    var ex = S.o && S.o.debug && S.o.debug.export;
    if (!ex || !S.api) return;
    if (b) b.disabled = true;
    try {
      await S.api.download(ex.endpoint || "export", ex.params || {}, ex.filename || "export.json");
      toast("导出了（打过码）。");
    } catch (e) {
      toast("没导出来：" + msgOf(e), true);
    } finally {
      if (b) b.disabled = false;
    }
  }

  // ───────── 「显示完整号码」、每秒那几样 ─────────
  async function setFull(on) {
    S.full = !!on;
    S.freshFull = S.full;
    var cb = $("cp-full");
    if (cb) cb.checked = S.full;
    S.fullUntil = S.full ? Date.now() + FULL_SEC * 1000 : 0;
    renderMsgs();
    everySecond();
    if (!S.api) return;
    try { await loadState(); } catch (e) { oops("读不到插件状态：", e); }
    render();
  }
  function everySecond() {
    if (S.lastOk) {
      var s = $("cp-sidever");
      if (s && S.st) {
        var bits = [];
        if (S.st.version) bits.push("v" + String(S.st.version).replace(/^v/, ""));
        if (S.st.astrbot) bits.push("AstrBot " + S.st.astrbot);
        bits.push(Math.max(0, Math.floor((Date.now() - S.lastOk) / 1000)) + " 秒前更新");
        s.textContent = bits.join(" · ");
      }
    }
    if (S.full) {
      var ms = S.fullUntil - Date.now();
      if (ms <= 0) { setFull(false); return; }
      var l = $("cp-fullleft");
      if (l) l.textContent = Math.floor(ms / 60000) + ":" + ("0" + Math.floor((ms % 60000) / 1000)).slice(-2);
    }
  }

  // ───────── 点击分发 ─────────
  async function onClick(ev) {
    var t = ev.target;
    if (!t || !t.closest) return;
    if (S.o && typeof S.o.onClick === "function") {
      if (call(S.o.onClick, ev, CourtPanel) === true) return;
    }
    for (var i = 0; i < S.clicks.length; i++) {
      if (call(S.clicks[i], ev, CourtPanel) === true) return;
    }
    if (t.closest("[data-cp-fulloff]")) { setFull(false); return; }
    if (t.closest("[data-cp-recheck]")) { recheck(); return; }
    if (t.closest("[data-cp-export]")) { doExport(t.closest("[data-cp-export]")); return; }
    if (t.closest("[data-cp-copysum]")) { copySummary(t.closest("[data-cp-copysum]")); return; }
    if (t.closest("[data-cp-refresh]")) { doRefresh(t.closest("[data-cp-refresh]")); return; }
    if (t.closest("[data-cp-copycfg]")) { doCopyConfig(); return; }
    var wb = t.closest("[data-cp-why]");
    if (wb) { toast(wb.getAttribute("data-cp-why") || "现在点不了。"); return; }
    var cp = t.closest("[data-cp-copy]");
    if (cp) { doCopy(cp); return; }
    var mo = t.closest("[data-cp-more]");
    if (mo) {
      var k = mo.getAttribute("data-cp-more") || "";
      var tr = S.root.querySelector('tr[data-cp-morerow="' + k.replace(/["\\]/g, "") + '"]');
      if (tr) { tr.hidden = !tr.hidden; S.opened[k] = !tr.hidden; mo.textContent = tr.hidden ? "详情 ▸" : "收起 ▾"; }
      return;
    }
    var hb = t.closest("[data-cp-hold]");
    if (hb && !hb.disabled) { holdClick(hb); return; }
    var cfb = t.closest("[data-cp-conf]");
    if (cfb && !cfb.disabled) { confClick(cfb); return; }
    var ab = t.closest("button[data-cp-act]");
    if (ab && !ab.disabled) {
      var body = {}, q = null;
      try { body = JSON.parse(ab.getAttribute("data-cp-act") || "{}"); } catch (e) { return; }
      try { q = ab.hasAttribute("data-cp-ask") ? JSON.parse(ab.getAttribute("data-cp-ask")) : null; } catch (e) { q = null; }
      if (q && !(await ask(q))) { toast("算了：什么都没动。"); return; }
      act(body, ab);
      return;
    }
    var go = t.closest("[data-cp-go]");
    if (go) { setPage(go.getAttribute("data-cp-go") || ""); return; }
    var nav = t.closest("[data-cp-nav]");
    if (nav) { setPage(nav.getAttribute("data-cp-nav") || ""); return; }
  }

  // ───────── 总渲染 ─────────
  // 重画以后把焦点还给同一个按钮 / 卡片（键盘用户在轮询重画后不会丢位置）；
  // 输入框 / 下拉交给页面自己恢复（它们还得恢复光标），这里不抢。
  var FOCUS_ATTRS = ["data-cp-go", "data-cp-nav", "data-cp-act", "data-cp-hold", "data-cp-conf", "data-cp-copy",
    "data-cp-more", "data-cp-page", "data-cp-refresh", "data-cp-copycfg", "data-cp-recheck", "data-cp-copysum",
    "data-cp-export", "data-cp-fulloff", "data-ct"];
  function focusKeyOf(el) {
    if (!el || !el.hasAttribute) return "";
    var tag = String(el.tagName || "").toUpperCase();
    if (tag === "INPUT" || tag === "SELECT" || tag === "TEXTAREA") return "";
    for (var i = 0; i < FOCUS_ATTRS.length; i++) {
      if (el.hasAttribute(FOCUS_ATTRS[i])) {
        return "[" + FOCUS_ATTRS[i] + '="' + String(el.getAttribute(FOCUS_ATTRS[i]) || "").replace(/["\\]/g, "") + '"]';
      }
    }
    return "";
  }
  function restoreFocus(sel) {
    if (!sel || !S.root) return;
    var a = document.activeElement;
    if (a && a !== document.body) return;   // 用户已经点了别的地方：不抢回来
    var el = null;
    try { el = S.root.querySelector(sel); } catch (e) { el = null; }
    if (!el || typeof el.focus !== "function") return;
    try { el.focus({ preventScroll: true }); } catch (e) { try { el.focus(); } catch (e2) { /* 老浏览器 */ } }
  }
  function render() {
    if (!S.root) return;
    var vis = visiblePages();
    var cur = pageOf(S.page);
    if (!cur || !pageVisible(cur)) {
      if (vis.length) S.page = vis[0].key;
      else S.page = "";
    }
    // 页生命周期：真换了页才调 onLeave / onEnter（调在重画之前，页面可以先把「已加载」标脏）
    var ek = String(S.enteredKey == null ? "" : S.enteredKey);
    if (ek !== String(S.page || "")) {
      var old = pageOf(ek);
      if (old) pageLeave(old);
      S.enteredKey = S.page || "";
      var np = pageOf(S.page);
      if (np) pageEnter(np);
    }
    var af = document.activeElement, fk = S.root.contains(af) ? focusKeyOf(af) : "";
    renderNav();
    renderTop();
    renderSide();
    renderMsgs();
    renderPage();
    if (fk) restoreFocus(fk);
  }

  // ───────── 开始 ─────────
  function bind() {
    document.addEventListener("click", function (ev) { onClick(ev); });
    // 可点击的 KPI 卡 / 模块卡 / 列表项是 div（role="button" tabindex="0"）：回车、空格跟鼠标点一样切页
    document.addEventListener("keydown", function (ev) {
      var t = ev.target;
      if (!t || !t.getAttribute) return;
      var go = t.getAttribute("data-cp-go");
      if (go && (ev.key === "Enter" || ev.key === " " || ev.key === "Spacebar")) {
        ev.preventDefault();
        setPage(go);
      }
    });
    var cb = $("cp-full");
    if (cb) cb.addEventListener("change", function () { setFull(!!cb.checked); });
    document.addEventListener("change", function (ev) {
      var t2 = ev.target;
      if (!t2 || !t2.classList) return;
      if (t2.classList.contains("cp-hscope")) S.holdsSel.scope = t2.value;
      else if (t2.classList.contains("cp-hwho")) S.holdsSel.who = t2.value;
      else if (t2.classList.contains("cp-hhours")) S.holdsSel.hours = t2.value;
    });
    S.root.addEventListener("toggle", function (ev) {
      var d = ev.target;
      if (!d || d.tagName !== "DETAILS" || !d.hasAttribute("data-key")) return;
      S.opened[d.getAttribute("data-key")] = d.open;
    }, true);
    document.addEventListener("visibilitychange", function () { if (document.visibilityState === "visible") tick(); });
  }
  function applyTheme(ctx) {
    var dark = null;
    if (ctx && typeof ctx.isDark === "boolean") dark = ctx.isDark;
    if (dark == null) return;
    document.documentElement.setAttribute("data-theme", dark ? "dark" : "light");
  }
  async function start() {
    if (S.started) return;
    S.started = true;
    var o = S.o || {};
    S.pages = mergePages(S.pending, o.pages || []);
    S.page = initialPage();
    S.root = skeleton(o);
    var host = o.root ? (typeof o.root === "string" ? document.querySelector(o.root) : o.root) : document.body;
    (host || document.body).appendChild(S.root);
    bind();
    render();
    for (var i = 0; i < 50 && !window.AstrBotPluginView && !window.AstrBotPluginPage; i++) await sleep(100);
    S.api = window.AstrBotPluginView || window.AstrBotPluginPage || null;
    if (!S.api) {
      showErr("这个页面要在 AstrBot 的插件页面里打开。");
      render();
      return;
    }
    try {
      var ctx = await Promise.race([S.api.ready(), sleep(BRIDGE_WAIT)]);
      applyTheme(ctx);
    } catch (e) { /* 拿不到主题也照样读 */ }
    await Promise.all([
      loadState(o.openParams || {}).catch(function (e) { oops("读不到插件状态：", e); }),
      loadDoctor(false),
      loadSpend()
    ]);
    render();
    var poll = Math.min(20, Math.max(10, Number(o.poll) || 15));
    S.timer = setInterval(tick, poll * 1000);
    setInterval(everySecond, 1000);
  }

  function mount(opts) {
    if (S.o) return CourtPanel;   // 一页只挂一次
    S.o = opts || {};
    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
    else start();
    return CourtPanel;
  }
  function registerPages(list) {
    (list || []).forEach(function (p) { if (p && p.key) S.pending.push(p); });
    if (S.o) {
      S.pages = mergePages(S.pending, S.o.pages || []);
      if (!pageOf(S.page)) S.page = initialPage();
      render();
    }
    return CourtPanel;
  }
  function addOnClick(fn) {
    if (typeof fn === "function") S.clicks.push(fn);
    return CourtPanel;
  }

  var CourtPanel = {
    version: SHELL_VERSION,
    mount: mount,
    registerPages: registerPages,
    addOnClick: addOnClick,
    setPage: setPage,
    builtins: BUILTINS,
    copied: null,
    esc: esc, fmt: fmt, fmtInt: fmtInt, ago: ago, left: left, until: until, table: table, fold: fold, btn: btn, menu: menu, help: help,
    once: once, who: who, group: group, copyLink: copyLink, modelPicker: modelPicker, groupPick: groupPick,
    act: act, ask: ask, toast: toast, oops: oops, reload: reload, recheck: recheck,
    levelOf: levelOf, headline: headlineOf,
    kpis: kpis, chip: chip, card: card, item: item, module: module, bars: bars, checkRow: checkRow, empty: empty,
    confRow: confRow, confRows: confRows, detail: detail, field: field, toolbar: toolbar, pagination: pagination,
    exportBtn: exportBtn,
    where: function () { return { base: webBase(), from: S.baseFrom }; }
  };
  Object.defineProperty(CourtPanel, "st", { get: function () { return S.st; }, enumerable: true });
  Object.defineProperty(CourtPanel, "doc", { get: function () { return S.doc; }, enumerable: true });
  Object.defineProperty(CourtPanel, "spend", { get: function () { return S.spend; }, enumerable: true });
  Object.defineProperty(CourtPanel, "full", { get: function () { return S.full; }, enumerable: true });
  Object.defineProperty(CourtPanel, "api", { get: function () { return S.api; }, enumerable: true });
  Object.defineProperty(CourtPanel, "page", { get: function () { return S.page; }, enumerable: true });
  Object.defineProperty(CourtPanel, "pages", { get: function () { return S.pages; }, enumerable: true });
  window.CourtPanel = CourtPanel;
})();