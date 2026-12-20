/* tests/panel_preview/mock_bridge.js —— 本地预览夹具的假桥（真桥是 AstrBot 在 </body> 前插的 bridge-sdk.js）
 *
 * 只实现面板外壳用到的那几个方法：ready / apiGet / apiPost / download。
 *   ready()          → {isDark}（?theme=light 时 false）
 *   apiGet(name)     → state / doctor / spend（从 window.__SAMPLE_* 取，克隆一份）
 *   apiPost("action")→ 记进 window.__CALLS；不可逆的 op 第一次回确认码，带 code 再调才成功
 *   download(...)    → 记进 window.__CALLS
 * 样例数据是编的：号码 5 位、名字打码（阿* 人#a2b4）；没有真实 QQ 号、群号、名字。
 */
(function () {
  "use strict";
  var W = window;
  W.__CALLS = W.__CALLS || [];
  var qs = {};
  try {
    var sp = new URLSearchParams(W.location.search || "");
    qs.page = sp.get("page") || "";
    qs.theme = sp.get("theme") || "";
    qs.lm = sp.get("lm") || "";
    qs.stub = sp.get("stub") || "";
    qs.debug = sp.get("debug") || "";
    qs.clean = sp.get("clean") || "";
  } catch (e) { /* 老浏览器：按默认 */ }
  W.__PREVIEW = qs;
  var IS_DARK = qs.theme !== "light";

  function clone(x) { return x == null ? x : JSON.parse(JSON.stringify(x)); }
  function baseState() {
    if (qs.lm === "missing" && W.__SAMPLE_STATE_LM_MISSING) return W.__SAMPLE_STATE_LM_MISSING;
    return W.__SAMPLE_STATE || {};
  }
  function nowState() {
    var s = clone(baseState());
    var now = Date.now() / 1000;
    s.now = Math.round(now * 1000) / 1000;
    s.at = Math.floor(now);
    return s;
  }
  function doctorNow() {
    var d = clone(W.__SAMPLE_DOCTOR || {});
    d.at = Math.floor(Date.now() / 1000) - 8;
    return d;
  }
  function withMsg(msg, undo) {
    var s = nowState();
    s.msg = msg || "好了。";
    if (undo) s.undo = undo;
    return s;
  }
  var CONFIRM = {
    unblock: { title: "撤销他的名单？", lines: ["会解除永久不理 / 冷却，清掉「冷却过」", "不通知他，也不记成撤销以外的别的"] },
    del: { title: "删掉这条教训？", lines: ["删了就找不回来", "以后它不会再给模型看"] },
    forget: { title: "忘记这个人（删他的数据）？", lines: ["他会指出的、关于他的、提到他的教训都会删", "他的案子、核对结果也会删", "名单还留着他的号（不然删数据 = 解封）"] },
    about_clear: { title: "清掉这条教训的附属人？", lines: ["教训本身留着，范围会改成「事」", "他以后说话不会再被这条教训管"] },
    unblock_many: { title: "批量撤销这些人？", lines: ["只撤在冷却中 / 永久不理 / 冷却过的人", "确认以后后端会先列一遍要动哪些人、给一个 60 秒的确认码，填了才真撤"] }
  };
  function confirmOf(body) {
    var op = String((body && body.op) || "");
    var c = CONFIRM[op];
    if (!c) return null;
    return { code: "4821", title: c.title, lines: c.lines, sec: 60, ok: "确定" };
  }

  function apiGet(name, params) {
    return new Promise(function (resolve, reject) {
      setTimeout(function () {
        try {
          if (name === "state") return resolve(nowState());
          if (name === "doctor") return resolve(doctorNow());
          if (name === "spend") return resolve(clone(W.__SAMPLE_SPEND || {}));
          if (name === "memory") return resolve(clone((nowState().memory) || {}));
          if (name === "export") return resolve({ ok: true });
          if (name === "cases") return resolve(casesPage(params));
          reject(new Error("假桥里没有这个接口：" + name));
        } catch (e) { reject(e); }
      }, 25);
    });
  }

  // GET cases?q=&stage=&result=&page= → {total, page, pages, size: 20, rows}
  // q 对案号 / 原因 / 判词 / 人#编码 / 名字 / 在哪 / 阶段 / 结果 / 法官判 / 结果说明 不分大小写子串；stage / result 精确匹配（空 = 全部）
  function casesPage(params) {
    var p = params || {};
    var q = String(p.q == null ? "" : p.q).trim().toLowerCase();
    var stage = String(p.stage == null ? "" : p.stage);
    var result = String(p.result == null ? "" : p.result);
    var size = 20;
    var all = ((nowState().block || {}).cases || []);
    var rows = all.filter(function (c) {
      if (stage && String(c.stage || "") !== stage) return false;
      if (result && String(c.result || "") !== result) return false;
      if (!q) return true;
      var hay = [c.id, c.why, c.reason, c.result_why, c.uid, c.name, c.where, c.stage, c.result, c.verdict, c.by]
        .map(function (x) { return String(x == null ? "" : x).toLowerCase(); }).join(" ");
      return hay.indexOf(q) >= 0;
    });
    var pages = Math.max(1, Math.ceil(rows.length / size));
    var page = Math.min(pages, Math.max(1, Number(p.page) || 1));
    return { total: rows.length, page: page, pages: pages, size: size,
      rows: rows.slice((page - 1) * size, page * size) };
  }

  // 假的 LivingMemory 条目（召回 / 按意思找都用这一份；3～5 条，覆盖冷却中 / 永久不理 / 冷却过 / 教训）
  // state 跟真后端一个形状：block = cool / blocked / cooled（可组合），lesson = 范围 事 / 人 / 群
  function lmRows() {
    var now = Math.floor(Date.now() / 1000);
    return [
      { kind: "block",
        content: "[法庭·拉黑记录] 群友 阿*（人#a2b4）因为「刷屏」被法庭判冷却，到 12-19 21:00 自动恢复。",
        t: now - 7200, state: "cool", until: now + 3600, case: "1219-1900-abcd",
        who: "阿* 人#a2b4", why: "刷屏", lid: "", score: 0.88 },
      { kind: "block",
        content: "[法庭·拉黑记录] 群友 老*（人#e5f2）被判「永久不理」：三个月里第三次越线。",
        t: now - 172800, state: "blocked", until: null, case: "1217-2100-efgh",
        who: "老* 人#e5f2", why: "反复越线", lid: "", score: 0.81 },
      { kind: "block",
        content: "[法庭·拉黑记录] 群友 小*（人#c3d5）的冷却已经到点，现在是「冷却过」，再被立案直接二审。",
        t: now - 86400, state: "cooled+blocked", until: null, case: "1218-0900-ijkl",
        who: "小* 人#c3d5", why: "刷屏", lid: "", score: 0.74 },
      { kind: "lesson",
        content: "[法庭·教训] 计算机病毒不是生物，是一段能自我复制的程序。",
        t: now - 18000, state: "事", until: null, case: "", who: "", why: "", lid: "L-0140", score: 0.69 },
      { kind: "lesson",
        content: "[法庭·规矩] 报数题只发数字，不要带单位。",
        t: now - 72000, state: "事", until: null, case: "", who: "", why: "", lid: "L-0139", score: 0.62 }
    ];
  }
  // 面板的 ref（u:…）→ 那个人在结果里的写法（「阿* 人#a2b4」）；认不出 → ""
  function whoOfRef(ref) {
    if (!ref) return "";
    var b = baseState().block || {};
    var pools = [(b.cooling || {}), (b.blocked || {}), (b.cooled || {})];
    for (var i = 0; i < pools.length; i++) {
      var keys = Object.keys(pools[i]);
      for (var j = 0; j < keys.length; j++) {
        var e = pools[i][keys[j]] || {};
        if (e.ref === ref) return (e.name ? e.name + " " : "") + (e.uid || "");
      }
    }
    var lists = [(b.cases || []), (b.tries || []), (b.appeals || [])];
    for (var k = 0; k < lists.length; k++) {
      for (var m = 0; m < lists[k].length; m++) {
        var x = lists[k][m] || {};
        if (x.ref === ref) return (x.name ? x.name + " " : "") + (x.uid || "");
      }
    }
    return "";
  }

  function apiPost(name, body) {
    return new Promise(function (resolve) {
      setTimeout(function () {
        W.__CALLS.push({ api: name, body: clone(body) });
        if (name !== "action") return resolve({});
        var b = body || {};
        var op = String(b.op || "");
        if (CONFIRM[op] && !b.code) return resolve({ confirm: confirmOf(b), msg: "" });
        if (op === "unblock") return resolve(withMsg("撤销了。他以后照常能说话；之前记的不再算。"));
        if (op === "unblock_many") return resolve(withMsg("撤销了 " + ((b.refs || []).length || 2) + " 个。"));
        if (op === "del") return resolve(withMsg("删掉了。"));
        if (op === "forget") return resolve(withMsg("忘了这个人：他的案子、核对结果、提到他的教训都删了。"));
        if (op === "about_clear") return resolve(withMsg("清掉了附属人；这一条改成「事」，到处都能用。"));
        if (op === "edit") return resolve(withMsg("改好了。"));
        if (op === "scope") return resolve(withMsg("范围改成「" + b.scope + "」了。"));
        if (op === "clear") return resolve(withMsg("解除了。"));
        if (op === "clear_cooled") return resolve(withMsg("清掉了「冷却过」，以后再被立案从一审开始。"));
        if (op === "set_conf") {
          return resolve(withMsg("改好了：面板改的会直接生效，不用重载插件。",
            { op: "set_conf", key: b.key, value: false }));
        }
        if (op === "conf_ack") return resolve(withMsg("好，这一项不再提示。"));
        if (op === "hold") {
          return resolve(withMsg("设好了：到点自己恢复。", { op: "unhold", id: "nofile|g:abcdefghijkl" }));
        }
        if (op === "unhold") return resolve(withMsg("撤销了。"));
        if (op === "lm_sync") return resolve(withMsg(b.full ? "全量对完账了：9 条名单、12 条教训。" : "同步好了：加了 1 条，改了 1 条。"));
        if (op === "lm_search" || op === "lm_recall") {
          var rows = lmRows();
          var who = "";
          if (op === "lm_recall") {
            if (b.ref) {   // 召回某个人的档案（案件 / 名单那行的小按钮）
              who = whoOfRef(b.ref);
              rows = who ? rows.filter(function (r) { return r.who === who; }) : [];
              return resolve(Object.assign(withMsg(who
                ? "召回 " + who + " 的档案：" + rows.length + " 条（假数据）。"
                : "认不出这个人（页面放久了）：刷新一下再点。"), { results: rows }));
            }
            var wantKind = String(b.kind || "blocks") === "lessons" ? "lesson" : "block";
            rows = rows.filter(function (r) { return r.kind === wantKind; });
            return resolve(Object.assign(withMsg((wantKind === "lesson" ? "召回现在记着的教训：" : "召回现在记着的名单：")
              + rows.length + " 条（假数据）。"), { results: rows }));
          }
          var q = String(b.q == null ? "" : b.q).trim().toLowerCase();
          if (q) rows = rows.filter(function (r) {
            var hay = [r.content, r.who, r.why, r.state, r.case, r.lid].join(" ").toLowerCase();
            return hay.indexOf(q) >= 0;
          });
          return resolve(Object.assign(withMsg("从 LivingMemory 查到 " + rows.length + " 条（假数据）。"), { results: rows }));
        }
        return resolve(withMsg("好了。"));
      }, 40);
    });
  }

  W.AstrBotPluginView = {
    ready: function () { return Promise.resolve({ isDark: IS_DARK }); },
    apiGet: apiGet,
    apiPost: apiPost,
    download: function (endpoint, params, filename) {
      W.__CALLS.push({ download: { endpoint: endpoint, params: clone(params || {}), filename: filename } });
      return Promise.resolve();
    },
    getContext: function () { return { isDark: IS_DARK }; }
  };
})();