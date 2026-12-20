/* court_pages_a.js —— 法庭新面板的前五页（01 控制台 / 02 总览 / 03 体检包一层 / 04 运行监控 / 05 案件队列）
 *
 * 挂在 window.CourtPanel 上（外壳 court_panel.js 由 FE-SHELL 写）：这里只登记页面、只画页面自己的内容。
 * 页面只用外壳给的 P.*、公开类名（cp- 开头的那批）和 data-cp-go / data-cp-holds / data-cp-page；
 * 不找 #fp-xxx 之类的内部 id，不碰 FishPanel，不用浏览器存储 / 弹窗 / 外网资源。
 * 按钮只传 ref（后端认得出是谁）；不可逆的操作（撤销、忘记某个人、批量撤销）后端先回确认预览 + 确认码，
 * 外壳的 P.act / P.btn 会自己问一句再带码调一次 —— 页面只管把 op 和 ref 发出去。
 * 05 案件队列走服务端检索：state 里的 st.block.cases 只有最近 30 条，翻不到全部；
 * 这一页用 P.api.apiGet("cases", {q, stage, result, page, full?}) 拉一页 20 条，只在进页面 / 条件变了 / 点刷新时拉。
 * 切页靠外壳的 onEnter / onLeave：进来把 CA 标脏重拉，离开清掉搜索防抖；异步回来的重画一律先看 CourtPanel.page。
 *
 * 逻辑蓝本：旧 views/panel/index.html 的 ignoredTable()、renderMain()、todayRows()、renderChanged()、
 * whoOf()、when()、untilOf()、unblockBtn()、holdOf()、tzDate()、caseHtml()、stamp()、secs()。
 */
(function () {
  "use strict";

  // ───────── 工具（render 的第三个参数 P，也挂在 CourtPanel 上）─────────
  function F() { return window.CourtPanel; }
  function builtin(name) {
    var f = F();
    return f && f.builtins ? f.builtins[name] : null;
  }
  // 当前是哪一页（异步回来的重画、搜索防抖都先看这个，别把别的页盖掉）
  function pageNow() { var f = F(); return f ? String(f.page || "") : ""; }
  function onCases() { return pageNow() === "cases"; }
  function num(x, d) {
    var v = Number(x);
    return isFinite(v) ? v : (d == null ? 0 : d);
  }
  function n0(x) { return num(x, 0); }
  function lim(x) {   // 每天上限：null / 空 / 负（-1 = 不限）= 不限 → null；别的给数字
    if (x == null || x === "") return null;
    var v = Number(x);
    if (!isFinite(v) || v < 0) return null;
    return v;
  }
  function capText(P, x, zeroText) {   // 上限怎么画：不限 / 0（不调） / 数字（上限是整数，原样显示）
    var v = lim(x);
    if (v == null) return "不限";
    if (!v) return zeroText || "0";
    return P.fmtInt ? P.fmtInt(v) : P.fmt(v);
  }
  function p2(n) { return ("0" + n).slice(-2); }
  function tzOff(P) {
    var st = (P && P.st) || F().st || {};
    return typeof st.tz_off === "number" ? st.tz_off : null;
  }
  function tzDate(P, t) {
    var d, off = tzOff(P);
    if (off == null) {
      d = new Date(num(t) * 1000);
      return { M: d.getMonth() + 1, D: d.getDate(), h: d.getHours(), m: d.getMinutes() };
    }
    d = new Date((num(t) + off) * 1000);
    return { M: d.getUTCMonth() + 1, D: d.getUTCDate(), h: d.getUTCHours(), m: d.getUTCMinutes() };
  }
  function serverNow(P) {
    var st = (P && P.st) || F().st || {};
    return st && st.at ? num(st.at, Date.now() / 1000) : Date.now() / 1000;
  }
  function stamp(P, t) {   // 06-12 14:03（按 AstrBot 配的时区）
    if (!t) return "";
    var x = tzDate(P, t);
    return p2(x.M) + "-" + p2(x.D) + " " + p2(x.h) + ":" + p2(x.m);
  }
  function untilOf(P, t) {   // 「到 21:00（还有 1 小时 5 分）」
    if (!t) return "";
    var x = tzDate(P, t), y = tzDate(P, serverNow(P));
    var txt = (x.M === y.M && x.D === y.D ? "" : p2(x.M) + "-" + p2(x.D) + " ") + p2(x.h) + ":" + p2(x.m);
    return P.until({ until: num(t), until_text: txt });
  }
  function when(P, t) {   // 鼠标停上去看具体几点
    if (!t) return "";
    return '<span title="' + P.esc(stamp(P, t)) + '">' + P.esc(P.ago(t)) + "</span>";
  }
  function secs(ms) { return ms ? (num(ms) / 1000).toFixed(1) + " 秒" : ""; }
  function whoOf(P, e, key) {   // 人：默认打码（名字首字 + 人#编码）；开着「显示完整号码」后端给原号 + raw_id
    var st = P.st || F().st || {};
    e = e || {};
    if (st.masked === false) return P.who({ raw_id: e.uid || key || "?", raw_name: e.name || "" });
    return P.who({ name: e.name || "", show: e.uid || "人#?" });
  }
  function refOf(e, key) { return (e && e.ref) || key || ""; }
  function holdOf(b, e) {   // 这个人的案子还在审（冷却中那一项其实是立案占位）
    var cs = (b && b.cases) || [];
    for (var i = 0; i < cs.length; i++) {
      if (cs[i] && cs[i].id && cs[i].id === (e && e.case)) return cs[i].state === "审理中";
    }
    return false;
  }
  function resOf(c) { return String((c && (c.result || c.state)) || ""); }
  function docCounts(doc) {
    var out = { error: 0, warn: 0, info: 0, ok: 0, skip: 0 };
    var items = (doc && doc.items) || [];
    if (items.length) {
      items.forEach(function (x) {
        var s = String((x && x.status) || "");
        if (out.hasOwnProperty(s)) out[s] += 1;
        else out.skip += 1;
      });
    } else if (doc && doc.summary && typeof doc.summary === "object") {
      Object.keys(out).forEach(function (k) { out[k] = n0(doc.summary[k]); });
    }
    return out;
  }
  function llmToday(st) {
    var c = (st && st.cards && st.cards.llm) || {};
    var k = (st && st.kpi) || {};
    return {
      calls: k.llm_calls_today != null ? n0(k.llm_calls_today) : n0(c.calls),
      limit: Object.prototype.hasOwnProperty.call(k, "llm_limit_today") ? lim(k.llm_limit_today) : lim(c.limit),
      parts: Array.isArray(c.parts) ? c.parts : []
    };
  }
  function kval(st, key, fallback) {   // 新字段（st.kpi…）没接上时退回老数据
    var k = (st && st.kpi) || {};
    return k[key] != null ? k[key] : fallback;
  }
  function lessonsLive(st) {
    var c = (st && st.counts) || {};
    if (c.live != null) return n0(c.live);
    var ls = (st && st.lessons && st.lessons.lessons) || [];
    return ls.filter(function (x) { return x && !x.faded; }).length;
  }

  // ───────── 01 控制台：舞台（格子背景 + 黄方块 + 三个小方块 + 三条细线）─────────
  // 方块的分列用行内定位写死：外壳的 .cp-stage / .cp-stage-core / .cp-stage-node 只管样子（颜色、切角），
  // 位置由这里钉住，三条连线用同一条归一化坐标系（viewBox 0 0 100 100），保证跟方块对得上。
  function stageHtml() {
    function node(left, top) {
      return '<div class="cp-stage-node" style="position:absolute;left:' + left + "%;top:" + top +
        '%;width:32px;height:32px;margin:-16px 0 0 -16px"></div>';
    }
    function line(x2, y2) {
      return '<line x1="50" y1="50" x2="' + x2 + '" y2="' + y2 + '" stroke="currentColor" stroke-opacity=".38" ' +
        'stroke-width="1" vector-effect="non-scaling-stroke"></line>';
    }
    return '<div class="cp-stage" style="position:relative;overflow:hidden" aria-hidden="true">' +
      '<svg viewBox="0 0 100 100" preserveAspectRatio="none" ' +
        'style="position:absolute;left:0;top:0;width:100%;height:100%;pointer-events:none">' +
        line(22, 28) + line(68, 22) + line(72, 70) +
      "</svg>" +
      '<div class="cp-stage-core" style="position:absolute;left:50%;top:50%;width:72px;height:72px;margin:-36px 0 0 -36px"></div>' +
      node(22, 28) + node(68, 22) + node(72, 70) +
      "</div>";
  }

  function quickHtml(P) {
    var items = [["体检", "doctor"], ["案件", "cases"], ["拉黑庭", "block"], ["教训", "lessons"], ["记忆", "memory"], ["设置", "settings"]];
    return '<div class="cp-quick">' + items.map(function (x) {
      return '<button type="button" data-cp-go="' + P.esc(x[1]) + '">' + P.esc(x[0]) + "</button>";
    }).join("") + "</div>";
  }

  function pulseHtml(st, P, dc, off, bad, llm) {
    var docErr = !!(P.doc && P.doc._err);
    var title, tone, text;
    if (off) {
      title = "法庭现在停着：两个庭都不做事";
      tone = "bad";
      text = "已停用";
    } else if (docErr) {
      title = "法庭在跑，但体检这次没读出来";
      tone = "warn";
      text = "体检读不到";
    } else if (dc.error) {
      title = "有 " + P.fmt(dc.error) + " 件事要处理，先看一眼体检";
      tone = "bad";
      text = "有 " + P.fmt(dc.error) + " 件事";
    } else if (dc.warn) {
      title = "有 " + P.fmt(dc.warn) + " 条建议，回头看一眼体检";
      tone = "warn";
      text = "有 " + P.fmt(dc.warn) + " 条建议";
    } else {
      title = "法庭正在盯着每一条想拉黑人的念头";
      tone = "ok";
      text = dc.ok || dc.info || dc.skip ? "正常" : "正常（还没体检）";
    }
    var capShow = capText(P, llm.limit, "0（现在不调）");
    return '<div class="cp-hero">' +
      '<div class="cp-hero-kicker">COURT PULSE</div>' +
      '<div class="cp-hero-title">' + P.esc(title) + "</div>" +
      '<div class="cp-hero-body">模型只能立案；法官看他本人的原话判；判了才冷却；他能申诉。</div>' +
      '<div class="cp-hero-bridge">' + P.chip(text, tone) +
        "<span>已连上法庭接口 · 额外调模型 " + P.esc(P.fmt(llm.calls)) + " / " + P.esc(capShow) + "</span></div>" +
      quickHtml(P) +
      "</div>";
  }

  function memStat(st, P) {
    var m = st.memory || {};
    var c = m.counts || {};
    if (m.status === "missing") return "没装 LivingMemory";
    if (m.status === "off") return "记忆联动关着";
    if (m.status === "error") return "同步出错" + (m.last_error ? "：" + String(m.last_error).slice(0, 40) : "（法庭照常判案）");
    if (!m.status) return "这次读不到记忆联动的状态";   // {} / 没给：不是「版本旧」，别让人去更新
    var s = "已镜像 " + P.fmt(n0(c.mirrored_blocks)) + " 条";
    if (n0(c.pending)) s += " · 待同步 " + P.fmt(n0(c.pending));
    if (n0(c.failed)) s += " · 失败 " + P.fmt(n0(c.failed));
    return s;
  }

  function renderHome(el, st, P) {
    var c = st.cards || {};
    var dc = docCounts(P.doc || st.checkup);
    var off = st.all === false;
    var llm = llmToday(st);
    var cooling = n0(kval(st, "cooling", c.cooling));
    var blocked = n0(kval(st, "blocked", c.blocked));
    var casesN = n0(kval(st, "cases_today", (c.cases || {}).n));
    var casesCap = lim((c.cases || {}).limit);
    var lessons = n0(kval(st, "lessons_live", lessonsLive(st)));
    var screened = n0((st.today || {}).screened);
    var bad = dc.error + dc.warn;

    var h = "";
    h += '<div class="cp-grid2">' + stageHtml() + pulseHtml(st, P, dc, off, bad, llm) + "</div>";

    h += P.kpis([
      { label: "冷却中", value: P.fmt(cooling), sub: "这段时间所有群和私聊都不理他", go: "block" },
      { label: "永久不理", value: P.fmt(blocked), sub: "判了删除：加好友自动拒绝", go: "block" },
      { label: "今天开庭", value: P.fmt(casesN) + " / " + capText(P, casesCap, "0（不开庭）"), sub: "判了才冷却，放过就没事", go: "cases" },
      { label: "教训在用", value: P.fmt(lessons), sub: "淡出的不算", go: "lessons" }
    ]);

    h += '<div class="cp-section-label">法庭的两个庭</div>';
    h += '<div class="cp-grid4">' +
      P.module({
        title: "拉黑庭",
        desc: "有人越线 → 立案 → 法官看他本人的原话判 → 冷却或删除",
        stat: "今天开庭 " + P.fmt(casesN) + " · 冷却中 " + P.fmt(cooling),
        go: "block"
      }) +
      P.module({
        title: "纠错庭 · 教训库",
        desc: "有人说它说错了，核对下来确实错了，就记一条教训",
        stat: "教训 " + P.fmt(lessons) + " · 今天核对 " + P.fmt(screened),
        go: "lessons"
      }) +
      P.module({
        title: "记忆联动",
        desc: "把拉黑名单和教训镜像给 LivingMemory（装了才生效，没装照常跑）",
        stat: memStat(st, P),
        go: "memory",
        badge: (st.memory && st.memory.status === "error") ? { text: "出错", tone: "bad" } : ""
      }) +
      P.module({
        title: "体检",
        desc: "只读：不调模型、不连外网、不改设置",
        stat: "要处理 " + P.fmt(dc.error) + " · 建议 " + P.fmt(dc.warn),
        go: "doctor",
        badge: bad ? P.fmt(bad) : ""
      }) +
      "</div>";

    h += '<div data-cp-holds></div>';
    el.innerHTML = h;
  }

  // ───────── 02 总览 ─────────
  function ignoredRows(b, P) {   // 现在不理的人（冷却中 + 永久不理），各带「撤销」
    var cool = b.cooling || {}, blk = b.blocked || {}, rows = [], more = [];
    Object.keys(cool).forEach(function (k) {
      var e = cool[k] || {}, hold = holdOf(b, e);
      rows.push([
        { html: '<span style="white-space:nowrap">' + whoOf(P, e, k) + "</span>" },
        { html: P.chip(hold ? "审理中" : "冷却中", "bad") },
        { html: P.esc(untilOf(P, e.until)) || "—" },
        { html: P.btn("撤销", { op: "unblock", ref: refOf(e, k) }, { cls: "danger" }) }
      ]);
      more.push(
        (e.why ? "原因：" + P.esc(e.why) : "") +
        '<div class="cp-small cp-muted">' + P.esc([
          e.where ? String(e.where) : "",
          e.t ? stamp(P, e.t) + " 开始" : "",
          e.by ? String(e.by) + " 立案" : "",
          e.case ? "案子 " + String(e.case) : ""
        ].filter(Boolean).join(" · ")) + "</div>"
      );
    });
    Object.keys(blk).forEach(function (k) {
      var e = blk[k] || {};
      rows.push([
        { html: '<span style="white-space:nowrap">' + whoOf(P, e, k) + "</span>" },
        { html: P.chip("永久不理", "bad") },
        { html: e.t ? P.esc(P.ago(e.t)) + " 起" : "—" },
        { html: P.btn("撤销", { op: "unblock", ref: refOf(e, k) }, { cls: "danger" }) }
      ]);
      more.push(
        (e.why ? "原因：" + P.esc(e.why) : "") +
        '<div class="cp-small cp-muted">' + P.esc([
          e.where ? String(e.where) : "",
          e.case ? "案子 " + String(e.case) : "",
          "删掉的好友要他重新加；清掉的数据回不来"
        ].filter(Boolean).join(" · ")) + "</div>"
      );
    });
    return { rows: rows, more: more };
  }
  function ignoredCard(st, P) {
    var b = st.block || {};
    var got = ignoredRows(b, P);
    var n = got.rows.length;
    var inner;
    if (!n) {
      inner = P.empty("现在没有不理的人：没人在冷却，也没人被永久不理。" +
        (st.all === false ? "（「开启 鱼力max · 法庭」关着：两个庭都不做事。）" : ""));
    } else {
      inner = P.help("冷却中 = 这段时间所有群和私聊都不理他，他冲机器人说的话只当证据收，到点自己恢复；" +
        "永久不理 = 判了删除。「撤销」= 马上解除（先给你看会动哪些、会不会私聊告诉他，确认了才撤）。",
        { key: "ignored_help", title: "这些词什么意思" }) +
        P.table(["谁", "现在", "到几点", ""], got.rows, {
          more: function (i) { return got.more[i] || ""; },
          moreKey: "ignored"
        });
    }
    return P.card(inner, {
      title: "现在不理的人",
      right: P.chip(n ? P.fmt(n) + " 人" : "没人", "")
    });
  }

  function trendLegend() {
    // 柱子 / 图例都走令牌：浅色主题下亮黄、亮绿压白底只有 1.1:1（几乎看不见），浅色那套给的是深一档的黄绿
    return '<span class="cp-small cp-muted"><i style="color:var(--cp-trend-filed)">■</i> 开庭　' +
      '<i style="color:var(--cp-trend-judged)">■</i> 判冷却 / 删除　' +
      '<i style="color:var(--cp-trend-fix)">■</i> 纠错核对</span>';
  }
  function trendBars(rows, P) {
    var max = 0;
    rows.forEach(function (r) {
      var t = n0(r.filed) + n0(r.cool) + n0(r.del) + n0(r.wrong) + n0(r.fix);
      if (t > max) max = t;
    });
    if (!max) max = 1;
    function seg(left, width, color) {
      if (width <= 0) return "";
      return '<span class="cp-bar-fill" style="position:absolute;left:' + left.toFixed(2) + "%;width:" + width.toFixed(2) +
        '%;top:1px;bottom:1px;background:' + color + '"></span>';
    }
    return '<div class="cp-bars">' + rows.map(function (r) {
      var filed = n0(r.filed), judged = n0(r.cool) + n0(r.del), fixed = n0(r.wrong) + n0(r.fix);
      var w1 = filed / max * 100, w2 = judged / max * 100, w3 = fixed / max * 100;
      return '<div class="cp-bar-row">' +
        '<span class="cp-bar-label">' + P.esc(r.d || "") + "</span>" +
        '<span class="cp-bar-track" style="position:relative">' +
          seg(0, w1, "var(--cp-trend-filed)") + seg(w1, w2, "var(--cp-trend-judged)") +
          seg(w1 + w2, w3, "var(--cp-trend-fix)") +
        "</span>" +
        '<span class="cp-bar-num" title="开庭 ' + P.esc(P.fmt(filed)) + " · 判 " + P.esc(P.fmt(judged)) + '">' +
          P.esc(P.fmt(filed + judged)) + "</span>" +
        "</div>";
    }).join("") + "</div>";
  }
  function trendCard(st, P) {
    var t = st.trend && Array.isArray(st.trend.rows) ? st.trend : null;
    var body;
    if (!t || !t.rows.length) {
      body = P.empty("趋势还没接上：后端更新到 v0.6.0 就有。");
    } else {
      body = trendBars(t.rows, P) + (t.note ? '<div class="cp-panel-note">' + P.esc(t.note) + "</div>" : "");
    }
    return P.card(body, {
      title: "立案与判案趋势",
      sub: "最近 " + P.fmt(t && t.days ? t.days : 14) + " 天，每天一行",
      right: trendLegend()
    });
  }

  function statusCard(st, P) {
    var dc = docCounts(P.doc || st.checkup);
    var off = st.all === false;
    var c = st.cards || {};
    var doc = P.doc || st.checkup || null;
    var head = doc ? P.headline(doc) : "正在体检……";
    var tone = off ? "bad" : (!doc ? "info" : (dc.error ? "bad" : (dc.warn ? "warn" : "ok")));
    var text = off ? "已停用"
      : !doc ? "还没读到体检"
      : dc.error ? "要处理 " + P.fmt(dc.error) + " 件事"
      : dc.warn ? "建议 " + P.fmt(dc.warn) + " 条"
      : "正常";
    var line = "今天开庭 " + P.fmt(n0(kval(st, "cases_today", (c.cases || {}).n))) +
      "，判删除 " + P.fmt(n0(kval(st, "deletes_today", (c.deletes || {}).n))) +
      "，核对 " + P.fmt(n0((st.today || {}).screened)) + " 次；现在冷却中 " +
      P.fmt(n0(kval(st, "cooling", c.cooling))) + "，永久不理 " + P.fmt(n0(kval(st, "blocked", c.blocked))) + "。";
    var body = '<div class="cp-item-title">' + P.esc(head) + "</div>" +
      '<div class="cp-small cp-muted">' + P.esc(line) + "</div>" +
      "<div>" + P.chip(text, tone) + "</div>";
    return P.card(body, { title: "当前状态" });
  }

  function todayRows(st, P) {   // 只列不是 0 的
    var c = st.cards || {}, t = st.today || {}, llm = c.llm || {};
    var rows = [];
    function add(label, show, val) { if (show) rows.push([label, { html: val }]); }
    add("拉黑庭：开庭", n0((c.cases || {}).n), P.esc(P.fmt(n0((c.cases || {}).n))) + " / " + P.esc(capText(P, (c.cases || {}).limit, "0（不开庭）")));
    add("拉黑庭：判删除", n0((c.deletes || {}).n), P.esc(P.fmt(n0((c.deletes || {}).n))) + " / " + P.esc(capText(P, (c.deletes || {}).limit, "0")));
    add("纠错庭：立案（不受理的）", n0(t.cases) || n0(t.rejected),
      P.esc(P.fmt(n0(t.cases))) + "（" + P.esc(P.fmt(n0(t.rejected))) + "）");
    add("纠错庭：核对了几次 / 确实错了", n0(t.screened) || n0(t.wrong),
      P.esc(P.fmt(n0(t.screened))) + " / " + P.esc(P.fmt(n0(t.wrong))));
    add("纠错庭：记的教训 / 核对结果给模型看", n0(t.learned) || n0(t.given),
      P.esc(P.fmt(n0(t.learned))) + " / " + P.esc(P.fmt(n0(t.given))));
    add("纠错庭：提醒以前说错过（条）", n0(t.reminded), P.esc(P.fmt(n0(t.reminded))));
    add("只发数字的题：给格式要求（轮）/ 取出了数字 / 没发", n0(t.format_turns) || n0(t.digits_fixed) || n0(t.digits_dropped),
      P.esc(P.fmt(n0(t.format_turns))) + " / " + P.esc(P.fmt(n0(t.digits_fixed))) + " / " + P.esc(P.fmt(n0(t.digits_dropped))));
    var parts = (llm.parts || []).filter(function (p) { return p && (p.calls || p.fail || p.brk); }).map(function (p) {
      return P.esc(String(p.use || "")) + " " + P.esc(P.fmt(n0(p.calls))) + " / " + P.esc(capText(P, p.limit, "0（不调）")) +
        (p.brk ? "（连续失败，先停着）" : "") + (p.fail ? "（失败 " + P.esc(P.fmt(n0(p.fail))) + "）" : "");
    }).join(" · ");
    add("额外调模型（法庭自己调的）", n0(llm.calls),
      P.esc(P.fmt(n0(llm.calls))) + " / " + P.esc(capText(P, llm.limit, "0（现在不调）")) +
      (parts ? '<div class="cp-small cp-muted">' + parts + "</div>" : ""));
    return rows;
  }
  function todayFold(st, P) {
    var c = st.cards || {}, t = st.today || {};
    var title = "今天（开庭 " + P.fmt(n0((c.cases || {}).n)) + " / " + capText(P, (c.cases || {}).limit, "0（不开庭）") +
      "，纠错庭核对 " + P.fmt(n0(t.screened)) + " 次）";
    return P.detail(title, P.table(["哪一项", "今天"], todayRows(st, P), { empty: "今天还什么都没发生。" }),
      { key: "overview:today" });
  }
  function changedFold(st, P) {
    var rows = st.changed || [];
    var html = P.table(["哪一项", "现在", "默认"], rows.map(function (r) {
      return [r.label || r.key, { html: r.warn ? P.chip(String(r.now || ""), "warn") : P.esc(r.now || "") }, r["default"] || ""];
    }), {
      empty: "全是默认设置。",
      moreKey: "changed",
      more: function (i) { return rows[i] && rows[i].where ? "去哪改：" + P.esc(rows[i].where) : ""; }
    }) + '<div class="cp-small cp-muted">改配置：' + P.esc(st.conf_where || "") +
      "；选模型、每天最多几次、体检指着的开关，在上面「体检」页里能直接改。</div>";
    return P.detail("跟默认不一样的设置（" + P.fmt(rows.length) + " 项）", html, { key: "overview:changed" });
  }

  function renderOverview(el, st, P) {
    var c = st.cards || {};
    var cooling = n0(kval(st, "cooling", c.cooling));
    var blocked = n0(kval(st, "blocked", c.blocked));
    var casesN = n0(kval(st, "cases_today", (c.cases || {}).n));
    var deletesN = n0(kval(st, "deletes_today", (c.deletes || {}).n));
    var lessons = n0(kval(st, "lessons_live", lessonsLive(st)));
    var screened = n0((st.today || {}).screened);

    var h = "";
    h += P.kpis([
      { label: "冷却中", value: P.fmt(cooling), sub: "到点自己恢复", go: "block" },
      { label: "永久不理", value: P.fmt(blocked), sub: "判了删除的人", go: "block" },
      { label: "今天开庭", value: P.fmt(casesN), sub: "拉黑庭立的案", go: "cases" },
      { label: "今天判删除", value: P.fmt(deletesN), sub: "永久不理 + 删好友 / 清数据", go: "block" },
      { label: "教训在用", value: P.fmt(lessons), sub: "淡出的不算", go: "lessons" },
      { label: "今天核对", value: P.fmt(screened), sub: "纠错庭调判断模型核对了几次", go: "lessons" }
    ], { cols: 3 });
    // 左栏 = 趋势（长），右栏 = 当前状态 + 现在不理的人；窄屏照旧上下排
    h += '<div class="cp-grid2">' + trendCard(st, P) +
      '<div class="cp-stack">' + statusCard(st, P) + ignoredCard(st, P) + "</div>" +
      "</div>";
    h += '<div class="cp-stack">' + todayFold(st, P) + changedFold(st, P) + "</div>";
    el.innerHTML = h;
  }

  // ───────── 03 体检（外壳内置，这里只登记 + 算徽标）─────────
  function renderDoctor(el, st, P) {
    var fn = builtin("doctor");
    if (typeof fn !== "function") {
      el.innerHTML = P.empty("体检页是外壳画的（CourtPanel.builtins.doctor 没加载上）：刷新一下面板试试。");
      return;
    }
    try {
      fn(el, st, P);
    } catch (e) {
      el.innerHTML = P.empty("体检这次画不出来：" + String((e && e.message) || e) + "（点一下刷新，或者发「/法庭 体检」）。");
    }
  }
  function doctorBadge(st) {
    var f = F();
    var doc = (f && f.doc) || (st && st.checkup) || null;
    var dc = docCounts(doc);
    var n = dc.error + dc.warn;
    return n ? String(n) : "";
  }

  // ───────── 04 运行监控 ─────────
  function healthText(s) {
    s = String(s || "");
    if (s === "healthy") return "正常";
    if (s === "warn") return "留意";
    if (s === "unhealthy") return "有问题";
    return "关着";
  }
  function healthTone(s) {
    s = String(s || "");
    if (s === "healthy") return "ok";
    if (s === "warn") return "warn";
    if (s === "unhealthy") return "bad";
    return "info";
  }
  function healthCard(health, P) {
    var body;
    if (!health.length) {
      body = P.empty("后端还没给健康检查的数据（更新到 v0.6.0 就有）。");
    } else {
      body = '<div class="cp-check-list">' + health.map(function (x) {
        x = x || {};
        return P.checkRow({
          name: String(x.name || x.id || "?"),
          detail: String(x.detail || ""),
          chip: { text: healthText(x.status), tone: healthTone(x.status) }
        });
      }).join("") + "</div>";
    }
    return P.card(body, { title: "系统健康", sub: "只说接到哪儿、关没关、存不存得进去，不调模型" });
  }
  function hotCard(llm, P) {
    var rows = (llm.parts || []).filter(function (p) { return p && typeof p === "object"; });
    var body;
    if (!rows.length) {
      body = P.empty("今天还没额外调模型。");
    } else {
      body = P.bars(rows.map(function (p) {
        var l = lim(p.limit), v = n0(p.calls);   // 不限（null）不参与比例、不标黄褐
        return { label: String(p.use || "?"), value: v, tone: l != null && l > 0 && v / l >= 0.8 ? "warn" : "" };
      }));
      body += '<div class="cp-panel-note">上限：' + P.esc(rows.map(function (p) {
        return String(p.use || "?") + " " + capText(P, p.limit, "0（不调）");
      }).join(" · ")) + "</div>";
      var near = rows.filter(function (p) { var l = lim(p.limit); return l != null && l > 0 && n0(p.calls) / l >= 0.8; });
      if (near.length) {
        body += '<div class="cp-panel-note">快到上限：' + P.esc(near.map(function (p) {
          return String(p.use || "?") + " " + P.fmt(n0(p.calls)) + " / " + capText(P, p.limit, "0");
        }).join(" · ")) + "</div>";
      }
      var brk = rows.filter(function (p) { return p.brk; });
      if (brk.length) {
        body += '<div class="cp-panel-note">连续失败先停着：' + P.esc(brk.map(function (p) {
          return String(p.use || "?");
        }).join(" · ")) + "</div>";
      }
    }
    return P.card(body, { title: "监控热点", sub: "各用途今天调了几次（条形按最多的一条归一）" });
  }
  function callsCard(st, llm, P) {
    var sp = P.spend || {};
    var spendRows = Array.isArray(sp.rows) ? sp.rows : [];
    var by = {};
    (llm.parts || []).forEach(function (p) {
      if (!p) return;
      by[String(p.use || "").replace(/（关着）\s*$/, "")] = p;
    });
    var rows = [], used = {};
    spendRows.forEach(function (r) {
      r = r || {};
      var use = String(r.use || "");
      var key = use.replace(/（关着）\s*$/, "");
      var p = by[key] || null;
      var tt = String(r.today_text || "");
      var mm = /^([^\/]*)\s*\/\s*(.+)$/.exec(tt);   // 后端已经写好「次数 / 上限」：没 parts 的时候拆开用
      used[key] = true;
      rows.push({
        use: use,
        model: String(r.model || "—"),
        calls: p && p.calls != null ? P.fmt(n0(p.calls)) : (mm ? mm[1].trim() : (tt || "—")),
        limit: p && p.limit !== undefined ? capText(P, p.limit, "0（不调）") : (mm ? mm[2].trim() : "—"),
        fail: p ? n0(p.fail) : 0,
        d7: String(r.d7_text || "—")
      });
    });
    (llm.parts || []).forEach(function (p) {
      if (!p) return;
      var key = String(p.use || "");
      if (used[key]) return;
      used[key] = true;
      rows.push({
        use: key,
        model: "—",
        calls: P.fmt(n0(p.calls)),
        limit: capText(P, p.limit, "0（不调）"),
        fail: n0(p.fail),
        d7: "—"
      });
    });
    var cells = rows.map(function (r) {
      return [
        { html: "<b>" + P.esc(r.use || "?") + "</b>" },
        P.esc(r.model || "—"),
        { html: '<span class="cp-mono">' + P.esc(r.calls) + "</span>" },
        { html: '<span class="cp-mono">' + P.esc(r.limit) + "</span>" },
        { html: r.fail > 0 ? P.chip(String(r.fail), "bad") : "0" },
        { html: '<span class="cp-mono">' + P.esc(r.d7) + "</span>" }
      ];
    });
    return P.card(P.table(["用途", "模型", "今天 次数", "上限", "失败", "近 7 天"], cells, {
      empty: "这一路没额外调模型（默认不调，或者都关着）。"
    }), { title: "模型调用", sub: "只算法庭自己调的（法官 / 核对 / 重写 / 试判 / 试审），不含正常回话" });
  }
  function auditFallback(st, P) {
    var rows = (st.audit || []).map(function (a) {
      a = a || {};
      return [{ html: when(P, a.t) }, String(a.who || ""), String(a.where || "面板"), String(a.what || "")];
    });
    return P.table(["什么时候", "谁", "在哪", "做了什么"], rows, { empty: "还没在面板上做过什么。" });
  }
  function renderMonitor(el, st, P) {
    var health = Array.isArray(st.health) ? st.health.filter(function (x) { return x && typeof x === "object"; }) : [];
    var nBad = 0, nWarn = 0;
    health.forEach(function (x) {
      var s = String(x.status || "");
      if (s === "unhealthy") nBad += 1;
      else if (s === "warn") nWarn += 1;
    });
    var llm = llmToday(st);

    var h = "";
    h += P.kpis([
      { label: "健康检查", value: health.length ? P.fmt(health.length) : "—", sub: "体检 + 面板这几项" },
      { label: "不正常", value: health.length ? P.fmt(nBad + nWarn) : "—", sub: "要处理 + 要留意的项",
        tone: nBad ? "bad" : (nWarn ? "warn" : "") },
      { label: "总体状态",
        value: !health.length ? "—" : (nBad ? "unhealthy" : (nWarn ? "留意" : "healthy")),
        sub: !health.length ? "后端还没给健康检查的数据"
          : nBad ? "有 " + P.fmt(nBad) + " 项不正常，先看下面"
          : nWarn ? P.fmt(nWarn) + " 项要留意"
          : "都正常",
        tone: !health.length ? "" : (nBad ? "bad" : (nWarn ? "warn" : "good")) },
      { label: "今天调模型", value: P.fmt(llm.calls) + " / " + capText(P, llm.limit, "0（现在不调）"),
        sub: lim(llm.limit) == null ? "不限次数；连着出错先停" : "上限用完先停" }
    ]);
    h += '<div class="cp-grid2" style="align-items:start">' + healthCard(health, P) + hotCard(llm, P) + "</div>";
    h += callsCard(st, llm, P);
    h += P.card('<div data-cp-audit></div>', {
      title: "面板操作记录",
      sub: "在面板上做过的撤销、清掉、删教训、忘记某个人、改配置、「这一阵」、打开完整号码；只记打过码的：谁、做了什么"
    });
    el.innerHTML = h;
    var box = el.querySelector("[data-cp-audit]");
    if (box) {
      var fn = builtin("audit");
      if (typeof fn === "function") {
        try { fn(box, st, P); } catch (e) { box.innerHTML = auditFallback(st, P); }
      } else {
        box.innerHTML = auditFallback(st, P);
      }
    }
  }

  // ───────── 05 案件队列 ─────────
  var CASE_STAGES = [
    { v: "", t: "全部阶段" },
    { v: "审理中", t: "审理中" },
    { v: "一审", t: "一审" },
    { v: "再审", t: "再审" },
    { v: "二审", t: "二审" },
    { v: "已结案", t: "已结案" }
  ];
  var CASE_RESULTS = [
    { v: "", t: "全部结果" },
    { v: "放过", t: "放过" },
    { v: "冷却", t: "冷却" },
    { v: "删除", t: "删除" },
    { v: "没判成", t: "没判成" },
    { v: "撤销了", t: "撤销了" }
  ];
  var CASE_SIZE = 20;

  var ui = {
    q: "",          // 搜索词（案号 / 原因 / 判词 / 谁 / 在哪）
    stage: "",      // 阶段下拉
    result: "",     // 结果下拉
    page: 1,        // 第几页
    pick: {},       // 勾了谁（按 ref 记）
    open: {}        // 哪张案子卡展开着（按案号记）
  };
  var qTimer = null;

  // 案子由后端筛 / 分页（GET cases）：state 里的 st.block.cases 只有最近 30 条，翻不到全部。
  // 只在「进这一页 / 搜索词 / 筛选 / 页码变了 / 点刷新」时拉一次，不跟着 15 秒轮询重拉。
  var CA = {
    el: null, st: null,
    rows: [], total: 0, page: 1, pages: 1, size: CASE_SIZE,
    key: "", loaded: false, busy: false, err: "", waiting: false, req: 0, fp: null
  };

  function sigOf() { return [ui.q, ui.stage, ui.result, ui.page, (F() && F().full) ? "full" : ""].join("|"); }
  function paramsOf() {
    var p = { q: ui.q, stage: ui.stage, result: ui.result, page: ui.page };
    // 开着「显示完整号码」时让 GET cases 也回原号 + ref（后端认 full=1；没上线时多带一个参数也无害）
    var f = F();
    if (f && f.full) p.full = 1;
    return p;
  }
  function pickedCount() { return Object.keys(ui.pick).filter(function (k) { return ui.pick[k]; }).length; }
  // 状态里的「案子指纹」：总数 / 审理中 / 最新一条案子的 id + 状态。
  // 面板开着期间别人新立案、撤销、结案，轮询重画时指纹变了就强制重拉（否则一直显示旧的）
  function fpOf(st) {
    var k = (st && st.kpi) || {};
    var cs = (st && st.block && Array.isArray(st.block.cases)) ? st.block.cases : [];
    var first = cs[0] || {};
    return [n0(k.cases_total), n0(k.cases_open), String(first.id || ""), String(first.state || "")].join("|");
  }
  function listedRefs(b) {   // 在名单上的人（冷却中 / 永久不理 / 冷却过）→ 按 ref 查
    var out = {};
    ["cooling", "blocked", "cooled"].forEach(function (k) {
      var m = (b && b[k]) || {};
      Object.keys(m).forEach(function (key) {
        var e = m[key] || {};
        out[refOf(e, key)] = true;
      });
    });
    return out;
  }
  function optsHtml(list, value, P) {
    return list.map(function (o) {
      return '<option value="' + P.esc(o.v) + '"' + (o.v === value ? " selected" : "") + ">" + P.esc(o.t) + "</option>";
    }).join("");
  }
  function caseCard(c, st, P) {
    var id = String(c.id || "");
    var res = resOf(c);
    var bad = res === "删除" || res === "冷却";
    var ok = res === "放过";
    var rt = (c.retrials || []).filter(function (r) { return r && typeof r === "object"; });
    var qs = (c.quotes || []).filter(function (q) { return q && typeof q === "object"; });
    var ref = c.ref || "";
    var picked = !!(ref && ui.pick[ref]);

    var chips = "";
    if (c.stage) chips += P.chip(String(c.stage), "");
    chips += P.chip(String(c.by || "机器人") + "立案", "");
    if (c.verdict) chips += P.chip("法官判 " + String(c.verdict), "");
    if (res) chips += P.chip(res, bad ? "bad" : (ok ? "ok" : ""));
    if (rt.length) chips += P.chip("再审 " + P.fmt(rt.length) + " 次", "");
    if (c.wiped) chips += P.chip("删过数据", "bad");
    if (c.pardoned || res === "撤销了") chips += P.chip("撤销了", "ok");

    var head = '<div class="cp-item-h">' +
      '<label class="cp-check"><input type="checkbox" data-cp-pick="' + P.esc(ref) + '"' +
        (picked ? " checked" : "") + (ref ? "" : " disabled") + "></label>" +
      '<span class="cp-item-title">' + when(P, c.t) +
        (c.where ? " · " + P.esc(c.where) : "") + " · " + whoOf(P, c, id) + "</span>" +
      '<span class="cp-item-right">' + chips + "</span>" +
      "</div>";
    var sub = '<div class="cp-item-sub">原因：' + P.esc(c.why || "（没写）") +
      (c.reason ? " · 法官：" + P.esc(c.reason) : "") + "</div>";

    var li = [];
    li.push("案号 " + P.esc(id) + " · 核实 " + P.esc(P.fmt(n0(c.n_ok))) + " 句" +
      (c.days ? "（分布 " + P.esc(c.days) + " 天）" : "") +
      (c.kind ? " · 越线的种类：" + P.esc(c.kind) : "") +
      (c.protect ? " · " + P.esc(c.protect) + "：只走一审、不会被删除" : ""));
    if (c.result_why) li.push("结果说明：" + P.esc(c.result_why));
    if (c.model || c.ms) li.push("法官模型：" + P.esc(c.model || "（没记）") + (c.ms ? " · 用时 " + P.esc(secs(c.ms)) : ""));
    if (c.friend || c.wipe) li.push("删好友：" + P.esc(c.friend || "—") + " · 清数据：" + P.esc(c.wipe || "—"));
    if (c.n_ev) li.push("冷却中收了他 " + P.esc(P.fmt(n0(c.n_ev))) + " 句当证据");
    if (c.end) li.push("结案：" + P.esc(c.end) + (c.closed ? "（" + P.esc(stamp(P, c.closed)) + "）" : ""));

    var quotes = qs.length
      ? "<div>被引用、代码核实过的原话：</div>" +
        '<ul class="cp-small">' + qs.map(function (q) {
          return "<li>[#" + P.esc(q.n) + "] " + P.esc(stamp(P, q.t)) + " 「" + P.esc(q.text) + "」</li>";
        }).join("") + "</ul>"
      : '<div class="cp-small cp-muted">没有记下引用的原话（放过 / 没判成的不留原话；删过数据的抹掉了）。</div>';

    var rts = rt.length
      ? "<div>每次再审：</div>" + '<ul class="cp-small">' + rt.map(function (r) {
          return "<li>第 " + P.esc(r.k || "?") + " 次（" + P.esc(stamp(P, r.t)) + "）：" +
            (r.verdict
              ? "法官判 " + P.esc(r.verdict) + (r.kind ? "（" + P.esc(r.kind) + (r.reason ? "：" + P.esc(r.reason) : "") + "）"
                : (r.reason ? "（" + P.esc(r.reason) + "）" : ""))
              : "法官没判出来") +
            " · 核实 " + P.esc(P.fmt(n0(r.n_ok))) + " 句 → " + P.esc(r.result || "") +
            (r.why ? "（" + P.esc(r.why) + "）" : "") +
            (r.friend ? " · 删好友：" + P.esc(r.friend) : "") +
            (r.wipe ? " · 清数据：" + P.esc(r.wipe) : "") +
            (r.model ? " · 模型 " + P.esc(r.model) : "") +
            (r.ms ? " · 用时 " + P.esc(secs(r.ms)) : "") + "</li>";
        }).join("") + "</ul>"
      : "";

    var tools = ref
      ? '<div class="cp-btnrow">' + P.btn("忘记他（删他的数据）", { op: "forget", ref: ref }, { cls: "danger" }) +
        '<span class="cp-small cp-muted">先给你看会删多少，确认了才删</span></div>'
      : '<div class="cp-small cp-muted">这一条没有 ref（旧版本的后端）：不能在这里删他的数据。</div>';

    return '<div class="cp-item" style="grid-template-columns:minmax(0,1fr)">' + head + sub +
      '<details class="cp-detail" data-cp-case="' + P.esc(id) + '"' + (ui.open[id] ? " open" : "") + ">" +
      '<summary class="cp-summary">查看详情</summary>' +
      '<div class="cp-item-body">' +
      '<ul class="cp-small">' + li.map(function (x) { return "<li>" + x + "</li>"; }).join("") + "</ul>" +
      quotes + rts + tools +
      "</div></details></div>";
  }

  function casesKpis(st, P) {   // 新字段（st.kpi）没接上就不画这一排
    var k = (st && st.kpi) || {};
    var list = [];
    if (k.cases_total != null) list.push({ label: "案子总数", value: P.fmt(n0(k.cases_total)), sub: "存档里的全部案子" });
    if (k.cases_open != null) list.push({ label: "审理中", value: P.fmt(n0(k.cases_open)), sub: "还在等法官判" });
    if (k.cooling != null) list.push({ label: "冷却中", value: P.fmt(n0(k.cooling)), sub: "到点自己恢复" });
    if (k.passed_total != null) list.push({ label: "放过", value: P.fmt(n0(k.passed_total)), sub: "法官看完判没事" });
    return list.length ? P.kpis(list) : "";
  }
  function applyCases(d) {   // GET cases 的回执：{total, page, pages, size, rows}
    var data = d && typeof d === "object" ? d : {};
    if (data.data && typeof data.data === "object" && (Array.isArray(data.data.rows) || data.data.total != null)) data = data.data;
    CA.rows = (Array.isArray(data.rows) ? data.rows : []).filter(function (x) { return x && typeof x === "object"; });
    CA.total = n0(data.total);
    CA.size = n0(data.size) || CASE_SIZE;
    CA.pages = Math.max(1, n0(data.pages) || Math.ceil(CA.total / CA.size) || 1);
    var pg = Math.min(CA.pages, Math.max(1, n0(data.page) || ui.page));
    if (pg !== ui.page) {
      // 后端把页码纠回来了（比如换了筛选、页数少了）：刚才那一页回来的行是无效页的（空的），
      // 不能留在 CA.rows 里，也不能把 CA.key 记成新页码（那就再也不会重拉了）→ 标脏，让 renderCases 重拉
      ui.page = pg;
      ui.pick = {};
      CA.page = pg;
      CA.rows = [];
      CA.err = "";
      CA.loaded = false;
      CA.key = "";
      return;
    }
    CA.page = ui.page;
    CA.err = "";
    CA.loaded = true;
    CA.key = sigOf();
  }
  function loadCases(P) {
    var api = (P && P.api) || (F() && F().api);
    if (!api || typeof api.apiGet !== "function") { CA.waiting = true; return; }   // 桥还没就绪
    CA.waiting = false;
    var req = ++CA.req, key = sigOf(), pr;
    CA.busy = true;
    CA.err = "";
    try { pr = api.apiGet("cases", paramsOf()); } catch (e) { pr = Promise.reject(e); }
    Promise.resolve(pr).then(function (d) {
      if (req !== CA.req || sigOf() !== key) return;   // 这次已经作废 / 条件又变了：丢掉，重画时会重新拉
      if (!onCases()) return;                          // 已经切走了：别把案件队列画到别的页上
      applyCases(d);
    }, function (e) {
      if (req !== CA.req || sigOf() !== key) return;
      if (!onCases()) return;
      CA.rows = [];
      CA.total = 0;
      CA.pages = 1;
      CA.page = ui.page;
      CA.err = (e && e.message) ? String(e.message) : "读不到案子";
      CA.loaded = true;
      CA.key = key;
    }).then(function () {
      if (req !== CA.req) return;
      CA.busy = false;
      if (!onCases()) return;
      redrawCases(P);   // 条件变了的，这里会重新拉一次
    });
  }
  function redrawCases(P) {   // 只重画这一页（不再读 state、不再拉案子：条件没变的话）
    if (!onCases()) return;   // CA.el 永远是同一个 #cp-page（切页不销毁）：不看当前页就会把别的页盖掉
    if (!CA.el) return;
    var st = (F() && F().st) || CA.st || null;
    if (!st) return;
    var el = CA.el;
    try { if (el.isConnected === false) return; } catch (e) { /* 老浏览器 */ }
    renderCases(el, st, P);
  }
  function forceCases(P) {   // 「刷新」/ 撤销完：作废在飞的请求，强制重拉当前这一页
    CA.req += 1;
    CA.busy = false;
    CA.key = "";
    CA.loaded = false;
    redrawCases(P);
  }
  function countLine(P) {
    var s = CA.loaded
      ? "共 " + P.fmt(CA.total) + " 条 · 第 " + P.fmt(ui.page) + " / " + P.fmt(CA.pages) + " 页"
      : "正在读案子";
    var n = pickedCount();
    var rows = 0;
    CA.rows.forEach(function (x) { if (x && x.ref && ui.pick[x.ref]) rows += 1; });
    // 勾选按人算（同一个人的几条案子共用一个勾）：20 条案子全勾上、其实只有 6 个人 —— 两个数都写出来，别让「全选」和「批量撤销（6）」打架
    if (n) s += " · 勾了这一页的 " + P.fmt(n) + " 个人" + (rows > n ? "（" + P.fmt(rows) + " 条案子）" : "");
    if (CA.err) s += " · 上次没读成";
    return s;
  }
  function casesToolbar(P, busy) {
    var picked = pickedCount();
    return P.toolbar([
      '<label class="cp-field"><span class="cp-field-label">搜索</span>' +
        '<input class="cp-input cp-search" type="search" data-cp-a="q" autocomplete="off" value="' + P.esc(ui.q) +
        '" placeholder="案号 / 原因 / 判词 / 谁 / 在哪"></label>',
      '<label class="cp-field"><span class="cp-field-label">阶段</span>' +
        '<select class="cp-select" data-cp-a="stage">' + optsHtml(CASE_STAGES, ui.stage, P) + "</select></label>",
      '<label class="cp-field"><span class="cp-field-label">结果</span>' +
        '<select class="cp-select" data-cp-a="result">' + optsHtml(CASE_RESULTS, ui.result, P) + "</select></label>"
    ], [
      '<button type="button" data-cp-a="all"' + (CA.rows.length ? "" : " disabled") + ">全选本页</button>",
      '<button type="button" data-cp-a="none"' + (picked ? "" : " disabled") + ">取消选择</button>",
      '<button type="button" class="danger" data-cp-a="bulk"' + (busy || !picked ? " disabled" : "") + ">批量撤销" +
        (picked ? "（" + P.fmt(picked) + "）" : "") + "</button>",
      '<button type="button" data-cp-a="refresh"' + (busy ? " disabled" : "") + ">刷新</button>"
    ]);
  }
  function bulkUnblock(P, el) {   // 勾上的人里、在名单上的（冷却中 / 永久不理 / 冷却过）才撤
    var listed = listedRefs((P.st || {}).block || {});
    var refs = [], seen = {};
    CA.rows.forEach(function (x) {
      if (!x || !x.ref || !ui.pick[x.ref] || !listed[x.ref] || seen[x.ref]) return;
      seen[x.ref] = true;
      refs.push(x.ref);
    });
    if (!refs.length) {
      P.toast("勾上的人里没有在冷却中 / 永久不理 / 冷却过的：他们本来就不用撤销。", true);
      return;
    }
    P.ask({
      title: "将撤销 " + refs.length + " 个人的冷却 / 永久不理 / 冷却过",
      lines: ["撤销 = 马上解除：他再说话就会正常回。", "确认以后后端会先列一遍要动哪些人、给一个 60 秒的确认码，填了才真撤。"],
      ok: "撤销"
    }).then(function (ok) {
      if (!ok) { P.toast("算了：什么都没动。"); return; }
      P.act({ op: "unblock_many", refs: refs }, el).then(function (d) {
        if (d && !d.confirm) { ui.pick = {}; forceCases(P); }
      });
    });
  }
  function renderCases(el, st, P) {
    CA.el = el;
    CA.st = st;
    var fp = fpOf(st);
    if (CA.fp != null && CA.fp !== fp) { CA.loaded = false; CA.key = ""; }   // 状态里的案子变了：重拉
    CA.fp = fp;
    if ((!CA.loaded || CA.key !== sigOf()) && !CA.busy) loadCases(P);   // 进这一页 / 条件变了才拉
    var busy = CA.busy;
    var h = casesKpis(st, P);
    h += casesToolbar(P, busy);
    h += '<div class="cp-small cp-muted">' + countLine(P) + "</div>";
    if (busy && CA.rows.length) h += '<div class="cp-small cp-muted">读取中……</div>';
    if (CA.err) {
      h += P.empty("读不到案子：" + CA.err + "。点「刷新」再试一次。");
    } else if (!CA.rows.length) {
      h += P.empty(CA.waiting ? "正在连法庭接口……" : (!CA.loaded ? "正在读案子……" : "没有符合条件的案子：换个词试试，或者点「刷新」。"));
    } else {
      h += CA.rows.map(function (x) { return caseCard(x, st, P); }).join("");
    }
    if (CA.loaded && CA.total > CA.size) h += P.pagination(CA.total, ui.page, CA.size, "cases");
    el.innerHTML = h;
  }
  function casesBadge(st) {
    var k = (st && st.kpi) || {};
    if (k.cases_open != null) return n0(k.cases_open) ? String(n0(k.cases_open)) : "";
    var b = (st && st.block) || {};
    var n = 0;
    (Array.isArray(b.cases) ? b.cases : []).forEach(function (x) {
      if (x && String(x.state || "") === "审理中") n += 1;
    });
    return n ? String(n) : "";
  }

  // ───────── 页面自己的点击（翻页、全选、批量撤销、刷新）─────────
  function onPageClick(ev, P) {
    var t = ev && ev.target;
    if (!t || !t.closest) return false;
    var pg = t.closest("[data-cp-page]");
    if (pg) {
      var v = String(pg.getAttribute("data-cp-page") || "");
      var m = /^cases:(\d+)$/.exec(v);
      if (!m) return false;
      var n = Math.max(1, parseInt(m[1], 10) || 1);
      if (n !== ui.page) {   // 翻页：勾选只算当前页，翻过去就清空
        ui.page = n;
        ui.pick = {};
        redrawCases(P);
      }
      return true;
    }
    var el = t.closest("[data-cp-a]");
    // 案件卡上的「忘记他」走外壳的 act，但在这一页成功以后要强制重拉（刚删了他的数据：列表 / 勾选都得按新的来）
    var ab = t.closest("button[data-cp-act]");
    if (ab && !ab.disabled && !ab.hasAttribute("data-cp-ask") && onCases()) {
      var body = null;
      try { body = JSON.parse(ab.getAttribute("data-cp-act") || "{}"); } catch (e) { body = null; }
      if (body && body.op === "forget") {
        P.act(body, ab).then(function (d) { if (d) forceCases(P); });
        return true;
      }
    }
    if (!el) return false;
    var tag = String(el.tagName || "").toUpperCase();
    if (tag === "INPUT" || tag === "SELECT" || tag === "TEXTAREA" || tag === "LABEL") return false;
    var a = el.getAttribute("data-cp-a");
    if (!a) return false;
    if (a === "all") {   // 只勾当前页的行
      CA.rows.forEach(function (x) { if (x && x.ref) ui.pick[x.ref] = true; });
      redrawCases(P);
      return true;
    }
    if (a === "none") {
      ui.pick = {};
      redrawCases(P);
      return true;
    }
    if (a === "refresh") {
      forceCases(P);
      return true;
    }
    if (a === "bulk") {
      bulkUnblock(P, el);
      return true;
    }
    return false;
  }

  function restorePick(ref) {
    if (!ref) return;
    setTimeout(function () {
      if (!onCases()) return;
      var box = null;
      Array.prototype.forEach.call(document.querySelectorAll("[data-cp-pick]"), function (x) {
        if (x.getAttribute("data-cp-pick") === ref) box = x;
      });
      if (!box) return;
      try { box.focus(); } catch (e) { /* 老浏览器 */ }
    }, 0);
  }
  // ───────── 输入框 / 下拉：改了就重画（搜索等 300 毫秒，别每打一个字都拉一次接口）─────────
  function restoreSearch() {
    if (!onCases()) return;   // 切页了：别把焦点抢到别的页上（那儿也没有这个搜索框）
    var tries = 0;
    function again() {
      if (!onCases()) return;
      tries += 1;
      var i = document.querySelector('[data-cp-a="q"]');
      if (!i) { if (tries < 6) setTimeout(again, 120); return; }
      // 只在焦点已经掉到 body 上时恢复（用户刚点了「全选本页」/ 别处就不抢）
      var a = document.activeElement;
      if (a && a !== document.body && a !== i) return;
      if (a === i) return;
      try { i.focus(); var n = String(i.value || "").length; i.setSelectionRange(n, n); } catch (e) { /* 老浏览器 */ }
    }
    setTimeout(again, 200);
  }
  document.addEventListener("input", function (ev) {
    var t = ev.target;
    if (!t || !t.getAttribute) return;
    if (t.getAttribute("data-cp-a") !== "q") return;
    ui.q = String(t.value || "");
    if (qTimer) clearTimeout(qTimer);
    qTimer = setTimeout(function () {
      qTimer = null;
      if (!onCases()) return;   // 防抖没走完就切页了：这一下作废（切页时 onLeave 也会清）
      var P = F();
      if (!P) return;
      ui.page = 1;   // 换了搜索词：回到第一页、勾选清空（勾选只算当前页）
      ui.pick = {};
      redrawCases(P);
      restoreSearch();
    }, 300);
  });
  document.addEventListener("change", function (ev) {
    var t = ev.target;
    if (!t || !t.getAttribute) return;
    var P = F();
    if (!P) return;
    var pick = t.getAttribute("data-cp-pick");
    if (pick != null) {   // 勾 / 取消勾一个人：只重画，不重新拉
      if (t.checked) ui.pick[pick] = true;
      else delete ui.pick[pick];
      redrawCases(P);
      // 重画会把勾选框整个换掉、焦点掉到 body 上（手机上连点两个人时第二下就点空了）：把焦点还回同一个勾选框
      restorePick(pick);
      return;
    }
    var a = t.getAttribute("data-cp-a");
    if (a === "stage" || a === "result") {
      if (a === "stage") ui.stage = String(t.value || "");
      else ui.result = String(t.value || "");
      ui.page = 1;
      ui.pick = {};
      redrawCases(P);
    }
  });
  document.addEventListener("toggle", function (ev) {   // 案子卡展开 / 收起：重画时照旧开着
    var d = ev.target;
    if (!d || !d.getAttribute) return;
    var id = d.getAttribute("data-cp-case");
    if (id != null) ui.open[String(id)] = !!d.open;
  }, true);

  // ───────── 登记页面 ─────────
  if (!window.CourtPanel || typeof window.CourtPanel.registerPages !== "function" || typeof window.CourtPanel.addOnClick !== "function") {
    if (document.body) {
      document.body.textContent = "面板脚本 court_panel.js 没加载上：插件卡片底部最右的「⋯」→「重新安装」，或者到插件的 GitHub 页面反馈。";
    }
    return;
  }

  F().registerPages([
    { key: "home", title: "控制台", kicker: "DASHBOARD", render: renderHome },
    { key: "overview", title: "总览", kicker: "OVERVIEW", render: renderOverview },
    { key: "doctor", title: "体检", kicker: "INSPECT", render: renderDoctor, badge: doctorBadge },
    { key: "monitor", title: "运行监控", kicker: "MONITOR", render: renderMonitor },
    { key: "cases", title: "案件队列", kicker: "CASES", render: renderCases, badge: casesBadge,
      // 切进来就拉一次；切走先清搜索防抖（防抖回来时 onCases() 也会拦一道）
      onEnter: function () { CA.loaded = false; CA.key = ""; },
      onLeave: function () { if (qTimer) { clearTimeout(qTimer); qTimer = null; } } }
  ]);
  F().addOnClick(onPageClick);
})();