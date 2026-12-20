/* tests/panel_preview/sample_state.js —— 本地预览夹具用的假 state（编的；全部按后端打码后的形状写）
 *
 * 真实数据里没有原号：人写成「阿*  人#a2b4」，群写成「群#k3fa」；这里也一样（masked:true）。
 * 字段名照契约 §5「现有字段速查」和 main.py 的 panel_state() / _mask_state() / block_snapshot()。
 *
 * 编的身份（写在这里方便对号，页面上看不到）：
 *   阿木 10001 → 人#a2b4    小橙子 10002 → 人#c3d5    老王 10003 → 人#e5f2
 *   大刘 10004 → 人#g7h3    小雨 10005 → 人#k2m4      阿青 10006 → 人#n7p5
 *   管理员甲 10007 → 人#q4r6     群 75011 → 群#k3fa     群 75022 → 群#m7qe
 */
(function () {
  "use strict";
  var NOW = Math.floor(Date.now() / 1000);
  function m(min) { return NOW - Math.round(Number(min || 0) * 60); }
  function d(days, hour) { return NOW - Math.round(Number(days || 0) * 86400) + Math.round(Number(hour || 0) * 3600); }

  var P = {
    amu: { uid: "人#a2b4", ref: "u:abcdefghijkl", name: "阿*" },
    orange: { uid: "人#c3d5", ref: "u:bcdefghijklm", name: "小*" },
    wang: { uid: "人#e5f2", ref: "u:cdefghijklmn", name: "老*" },
    liu: { uid: "人#g7h3", ref: "u:defghijklmno", name: "大*" },
    rain: { uid: "人#k2m4", ref: "u:efghijklmnop", name: "小*" },
    qing: { uid: "人#n7p5", ref: "u:fghijklmnopq", name: "阿*" },
    admin: { uid: "人#q4r6", ref: "u:ghijklmnopqr", name: "管*" }
  };
  var G1 = { ref: "g:abcdefghijkl", show: "群#k3fa", name: "高三 (3) 班" };
  var G2 = { ref: "g:mnopqrstuvwx", show: "群#m7qe", name: "周五摸鱼群" };
  function who(p, where) {
    return { uid: p.uid, name: p.name, ref: p.ref, where: where || G1.show };
  }

  // ───── 名单：冷却中 3、永久不理 2、冷却过 4 ─────
  function cooling() {
    var out = {};
    out[P.amu.uid] = Object.assign(who(P.amu), {
      why: "在群里连着骂人、点名要人退群", t: m(35), until: m(-55), by: "机器人", case: "C-0412"
    });
    out[P.liu.uid] = Object.assign(who(P.liu, "私聊"), {
      why: "私聊里反复让机器人替他骂另一个人", t: m(160), until: m(-500), by: "管理员甲", case: "C-0409"
    });
    out[P.qing.uid] = Object.assign(who(P.qing, G2.show), {
      why: "刷屏、发广告链接", t: m(20), until: m(-140), by: "机器人", case: "C-0415"
    });
    return out;
  }
  function blocked() {
    var out = {};
    out[P.wang.uid] = Object.assign(who(P.wang), {
      why: "判了删除：三个月里第三次越线，还要挟群友", t: m(1400), by: "机器人", case: "C-0395"
    });
    out[P.rain.uid] = Object.assign(who(P.rain, "私聊"), {
      why: "判了删除：私聊里发违规内容，劝了不改", t: m(2600), by: "管理员甲", case: "C-0388"
    });
    return out;
  }
  function cooled() {
    var out = {};
    out[P.orange.uid] = Object.assign(who(P.orange), { n: 1, last: m(600), case: "C-0380" });
    out[P.qing.uid] = Object.assign(who(P.qing, G2.show), { n: 2, last: m(240), case: "C-0392" });
    out[P.rain.uid] = Object.assign(who(P.rain, "私聊"), { n: 1, last: m(2000), case: "C-0371", also: "永久不理" });
    out[P.admin.uid] = Object.assign(who(P.admin, G1.show), { n: 1, last: d(9, 0), case: "C-0330", expired: true });
    return out;
  }

  // ───── 案子：36 条，覆盖一审 / 再审 / 二审、放过 / 冷却 / 删除 / 没判成 / 撤销了 ─────
  var CASE_SPECS = [
    // [分钟前, 人, 阶段, 立案人, 法官判, 结果, 结果说明, 状态]
    [12, "amu", "一审", "机器人", "冷却", "冷却", "骂人、点名要人退群", "冷却中"],
    [25, "qing", "一审", "机器人", "冷却", "冷却", "刷屏广告", "冷却中"],
    [48, "orange", "一审", "管理员甲", "放过", "放过", "只是复读梗，没针对人", "结案"],
    [70, "liu", "一审", "机器人", "冷却", "冷却", "私聊里让机器人替他骂人", "冷却中"],
    [95, "wang", "二审", "机器人", "删除", "删除", "冷却过再犯，判删除", "结案"],
    [120, "rain", "一审", "管理员甲", "删除", "删除", "私聊发违规内容", "结案"],
    [150, "amu", "再审", "机器人", "删除", "删除", "冷却中又冲机器人说话", "结案"],
    [180, "orange", "再审", "机器人", "不动", "放过", "再审只多说了两句气话", "结案"],
    [210, "qing", "二审", "机器人", "删除", "删除", "二审：冷过再犯", "结案"],
    [250, "wang", "一审", "机器人", "冷却", "冷却", "第一次越线", "结案"],
    [290, "liu", "一审", "机器人", "冷却", "冷却", "带脏话的语音转文字", "结案"],
    [330, "rain", "二审", "机器人", "删除", "删除", "二审：冷过再犯", "结案"],
    [380, "orange", "一审", "机器人", "冷却", "冷却", "说人「滚」并 @ 了三次", "结案"],
    [420, "amu", "一审", "管理员甲", "删除", "删除", "管理员直接判删除", "结案"],
    [470, "qing", "一审", "机器人", null, "没判成", "法官超时，先按冷却占位", "结案"],
    [520, "wang", "再审", "机器人", "删除", "删除", "再审：冷却中继续挑衅", "结案"],
    [580, "liu", "一审", "机器人", "放过", "放过", "只是语气冲", "结案"],
    [650, "rain", "一审", "机器人", "冷却", "冷却", "发擦边图", "结案"],
    [700, "orange", "再审", "机器人", "不动", "放过", "再审：只发了个问号", "结案"],
    [760, "amu", "一审", "机器人", "冷却", "冷却", "骂群友", "结案"],
    [820, "qing", "二审", "机器人", "删除", "删除", "二审：冷过再犯", "结案"],
    [880, "wang", "一审", "机器人", "放过", "放过", "争议梗，没点名", "结案"],
    [940, "liu", "再审", "机器人", "删除", "删除", "再审：冷却中继续", "结案"],
    [1000, "rain", "一审", "机器人", "冷却", "冷却", "私聊骚扰群友", "结案"],
    [1080, "orange", "一审", "管理员甲", null, "撤销了", "管理员当场撤销", "结案"],
    [1160, "amu", "一审", "机器人", "放过", "放过", "第一次，放过", "结案"],
    [1240, "qing", "一审", "机器人", "冷却", "冷却", "刷屏", "结案"],
    [1320, "wang", "再审", "机器人", "删除", "删除", "再审：又越线", "结案"],
    [1400, "liu", "二审", "机器人", "删除", "删除", "二审：冷过再犯", "结案"],
    [1480, "rain", "一审", "机器人", "放过", "放过", "没针对人", "结案"],
    [1560, "orange", "一审", "机器人", "冷却", "冷却", "带刺的玩笑", "结案"],
    [1640, "amu", "再审", "机器人", null, "没判成", "法官回了看不懂的东西", "结案"],
    [1720, "qing", "一审", "机器人", "放过", "放过", "只是口头禅", "结案"],
    [1800, "wang", "一审", "机器人", "冷却", "冷却", "越线", "结案"],
    [1880, "liu", "一审", "机器人", "冷却", "冷却", "越线", "结案"],
    [1960, "rain", "一审", "机器人", "放过", "放过", "语气冲，没内容", "结案"],
    [2040, "orange", "二审", "机器人", "删除", "删除", "二审：冷过再犯", "结案"]
  ];
  function quotesFor(p, n) {
    var texts = [
      "你算什么东西，也配在这说话",
      "都给我滚出去，这个群不欢迎你们",
      "再说一句我找人收拾你",
      "天天发这些垃圾，烦不烦",
      "有本事别在群里叫，私聊我"
    ];
    var out = [];
    for (var i = 0; i < n; i++) out.push({ n: i + 1, t: m(20 + i * 3), text: texts[i % texts.length] });
    return out;
  }
  function buildCases() {
    return CASE_SPECS.map(function (s, i) {
      var p = P[s[1]];
      var t0 = m(s[0]);
      var bad = s[5] === "冷却" || s[5] === "删除";
      var c = {
        id: "C-" + ("0" + (420 - i)).slice(-4),
        t: t0,
        uid: p.uid,
        name: p.name,
        ref: p.ref,
        where: (i % 5 === 0 ? "私聊" : (i % 3 === 0 ? G2.show : G1.show)),
        why: s[6],
        by: s[3],
        state: s[7],
        stage: s[2],
        verdict: s[4],
        result: s[5],
        result_why: s[6],
        reason: s[4] === "冷却" ? "越线了，先冷却让他冷静" : (s[4] === "删除" ? "反复越线，判删除" : (s[4] === "放过" ? "证据不够" : "")),
        n_ok: 1 + (i % 4),
        days: 1 + (i % 5),
        kind: ["骂人", "广告", "威胁", "刷屏", "骚扰"][i % 5],
        model: i % 7 === 0 ? "跟着会话的对话模型" : "deepseek-chat",
        ms: 700 + (i % 9) * 130,
        friend: s[5] === "删除" ? (i % 2 ? "真删了" : "影子模式：本来会删") : "",
        wipe: s[5] === "删除" ? "只清最近 7 天" : "",
        n_ev: s[2] === "再审" ? 1 + (i % 3) : 0,
        end: s[7] === "结案" ? (s[5] === "删除" ? "删好友" : "冷却到点") : "",
        closed: s[7] === "结案" ? t0 + 3600 : 0
      };
      if (i === 3) c.protect = "是这个群的群主";
      if (bad) c.quotes = quotesFor(p, 1 + (i % 3));
      if (i === 6) { c.pardoned = true; c.end = "管理员撤销"; }
      if (i === 14) { c.wiped = true; c.quotes = []; c.end = "删过数据"; }
      if (s[2] === "再审" || s[2] === "二审") {
        c.retrials = [];
        var k = s[2] === "二审" ? 2 : 1;
        for (var j = 1; j <= k; j++) {
          c.retrials.push({ k: j, t: t0 + j * 1800, verdict: j === k ? s[4] : "冷却",
            kind: ["骂人", "广告", "威胁"][j % 3], reason: j === k ? "又越线" : "冷却中又说话",
            n_ok: 1 + j, result: j === k ? s[5] : "冷却", why: j === k ? s[6] : "先冷却",
            friend: j === k && s[5] === "删除" ? "影子模式：本来会删" : "",
            wipe: j === k && s[5] === "删除" ? "只清最近 7 天" : "",
            model: "deepseek-chat", ms: 900 + j * 120 });
        }
      }
      return c;
    });
  }

  // ───── 立案记录 18 条 ─────
  function buildTries() {
    var rows = [
      ["/法庭 立案", "amu", "立案", "", "模型要把@的人交给拉黑庭"], 
      ["/法庭 立案", "qing", "只冷却", "今天开庭到上限", "上限了，先只冷却"],
      ["模型", "orange", "没立成", "是管理员", "认出来是 AstrBot 管理员"],
      ["模型", "wang", "立案", "", ""],
      ["/法庭 撤销", "wang", "撤销", "", "管理员撤销"],
      ["/法庭 清掉", "admin", "清掉", "", "清掉冷却过"],
      ["模型", "rain", "立案", "", ""],
      ["/法庭 立案", "liu", "立案", "", ""],
      ["模型", "amu", "没立成", "认 AI 认出是机器人", "认 AI 说是机器人"],
      ["模型", "qing", "立案", "", ""],
      ["/法庭 撤销", "orange", "撤销", "", ""],
      ["模型", "rain", "只冷却", "对不上是谁", "号对不上"],
      ["/法庭 立案", "liu", "没立成", "这一小时立案到上限", ""],
      ["模型", "orange", "立案", "", ""],
      ["/法庭 立案", "amu", "没立成", "群主 / 群管理员不立案", "他是群管理员"],
      ["模型", "wang", "立案", "", ""],
      ["/法庭 清掉", "rain", "清掉", "", "清掉冷却过"],
      ["模型", "qing", "立案", "", ""]
    ];
    return rows.map(function (r, i) {
      var p = P[r[1]];
      return { t: m(18 + i * 47), by: r[0], uid: p.uid, name: p.name, ref: p.ref,
        where: i % 4 === 0 ? "私聊" : G1.show, kind: r[2], why_not: r[3], why: r[4],
        res: r[2] + (r[3] ? "：" + r[3] : "") };
    }).reverse();
  }

  function buildAppeals() {
    return [
      { t: m(90), uid: P.amu.uid, name: P.amu.name, ref: P.amu.ref, where: "私聊", src: "私聊", case: "C-0412",
        sent: 1, text: "我那是在跟朋友开玩笑，不是真要他退群", state: "冷却中" },
      { t: m(400), uid: P.wang.uid, name: P.wang.name, ref: P.wang.ref, where: "私聊", src: "加好友时", case: "C-0395",
        sent: 0, text: "我知道错了，能不能放我进群", state: "永久不理" },
      { t: m(1300), uid: P.orange.uid, name: P.orange.name, ref: P.orange.ref, where: G1.show, src: "私聊", case: "C-0380",
        sent: 1, text: "那句话是引用的别人的话，不是我说的", state: "冷却过" }
    ];
  }

  function buildLessons() {
    var rows = [
      ["事实", "病毒", "计算机病毒不是生物，是一段能自我复制的程序", "高中信息技术课本第一册", "病毒", "事", "", false],
      ["事实", "光合作用", "光合作用把光能转成化学能，产物是葡萄糖和氧气", "生物必修一", "光合作用", "事", "", false],
      ["事实", "秦始皇", "秦始皇统一的是六国，不是「统一了中国」这种现代说法", "历史课本", "秦朝", "事", "", false],
      ["事实", "π", "圆周率是无理数，3.14 只是近似值", "数学课本", "圆周率", "事", "", false],
      ["事实", "群规", "本群晚上 11 点以后不组织刷屏活动", "群公告 2026-11-02", "群规", "群", "群", false],
      ["事实", "老王的口头禅", "老王说的「整点薯条」是玩笑，不是要人请客", "群里 10-28 的对话", "玩笑", "人", "wang", false],
      ["事实", "小橙子的名字", "小橙子不喜欢被叫「橙子哥」，叫小橙子就行", "群里 11-05 的对话", "称呼", "人", "orange", false],
      ["事实", "校历", "这学期期末考试是 1 月 12 日那一周", "教务处通知", "考试", "群", "群", false],
      ["事实", "地铁", "本市的 3 号线不到高铁站，要换 2 号线", "交通官网", "地铁", "事", "", false],
      ["格式", "写代码", "贴代码要带语言标记，不要整段贴聊天记录", "管理员要求", "代码", "", "", false],
      ["格式", "报数", "报数题只发数字，不要带单位", "群里的规矩", "报数", "", "", false],
      ["事实", "旧说法", "「吃维生素 C 能防感冒」这个说法现在证据不足", "2026 年综述", "维生素", "事", "", true],
      ["事实", "旧梗", "「蓝瘦香菇」是 2016 年的梗，现在没人用了", "网络资料", "梗", "事", "", true],
      ["事实", "过期通知", "群里 9 月说的「周末补课」已经取消了", "群公告 09-20", "补课", "群", "", true]
    ];
    return rows.map(function (r, i) {
      var about = r[6] ? P[r[6]] : null;
      // 后端 core/lessons.py：scope 只有「事 / 人 / 群」；人时的附属人放在 about_uid/about_name/about_ref。
      // 夹具里第 7 列写的是「人 / 群」或者附属人的 ref（老的写法），这里归一成后端形状。
      var scope = about ? "人" : (r[6] === "群" ? "群" : "事");
      return {
        id: "L-" + ("0" + (140 - i)).slice(-3),
        kind: r[0], when: r[1], wrong: r[2], right: r[3], basis: r[4], topic: r[5],
        scope: scope,
        about_uid: about ? about.uid : "",
        about_name: about ? about.name : "",
        about_ref: about ? about.ref : "",
        where: scope === "群" || (scope === "事" && r[0] === "格式") ? G1.show : "",
        private: i === 5,
        t: m(200 + i * 300), last: m(30 + i * 40), n: 1 + (i % 5), used: i % 7,
        src: i % 4 === 0 ? "管理员改的" : "核对时记的",
        faded: !!r[7],
        mask_edit: i === 5
      };
    });
  }

  // ───── 纠错庭最近 30 条 ─────
  function buildFixCases() {
    var out = [];
    for (var i = 0; i < 30; i++) {
      var p = [P.amu, P.orange, P.wang, P.liu, P.rain, P.qing][i % 6];
      var real = i % 3 !== 2;
      var right = i % 2 === 0;
      out.push({
        t: m(6 + i * 33), where: i % 4 === 0 ? "私聊" : (i % 3 === 0 ? G2.show : G1.show),
        uid: p.uid, name: p.name, ref: p.ref,
        kind: real ? "事实" : "格式", inst: i % 2 === 0 ? "它记错了" : "它照着旧说法回答",
        his: "不对吧，我记得不是这样", her: "就是这样的，课本上都写着",
        reply: "那可能是我记错了，我再查查",
        admin: i % 7 === 0, given: i % 5 === 0, stance: i % 4 === 0 ? "承认了" : "",
        check: real ? { real: true, verdict: right ? "错了" : "没错", right: right ? "正确答案在课本第 3 章" : "", basis: "课本原文", why: "查了课本" }
          : { real: false, verdict: "不算纠正", right: "", basis: "", why: "只是换个说法" },
        web: i % 6 === 0 ? { on: true, ready: true, q: "这个知识点", n: 2, used: true, top: ["资料一", "资料二"], judge: "相关", ms: 420 }
          : { on: false, ready: true, q: "", used: false, why: "没开" }
      });
    }
    return out;
  }

  function buildLive() {
    return [
      { ref: P.orange.ref, cref: "c:abcdefghijkl", where: G1.show, uid: P.orange.uid, name: P.orange.name,
        fails: 3, con: "报数格式", last: "只发了 3 个数", stop_left: 240 },
      { ref: P.qing.ref, cref: "c:bcdefghijklm", where: G2.show, uid: P.qing.uid, name: P.qing.name,
        fails: 2, con: "代码块", last: "没带语言标记", stop_left: 0 }
    ];
  }
  function buildEvents() {
    var rows = [];
    for (var i = 0; i < 6; i++) {
      rows.push({ t: m(40 + i * 90), where: i % 2 ? G2.show : G1.show, uid: P.amu.uid, name: P.amu.name,
        kind: i % 2 ? "解除" : "停着", text: i % 2 ? "连着对了 3 次，解除纠错" : "连着 3 次没过格式，先停 10 分钟" });
    }
    return rows;
  }

  function buildCards() {
    return {
      llm: { calls: 34, limit: null, parts: [
        { use: "法官", calls: 18, limit: 40, fail: 0, brk: false },
        { use: "核对", calls: 11, limit: 30, fail: 1, brk: false },
        { use: "重写", calls: 2, limit: 10, fail: 0, brk: false },
        { use: "上网查", calls: 3, limit: 20, fail: 0, brk: false }
      ] },
      cases: { n: 6, limit: 20 },
      deletes: { n: 2, limit: 6 },
      cooling: 3,
      blocked: 2,
      screened: { n: 9, limit: 30 },
      learned: 2,
      usd: 0.42
    };
  }

  function buildToday() {
    return {
      day: "2026-12-19", cases: 6, rejected: 2, screened: 9, wrong: 3, learned: 2, given: 7,
      reminded: 1, format_turns: 2, digits_fixed: 1, digits_dropped: 1
    };
  }

  function trendRows() {
    var vals = [
      ["12-06", 3, 1, 0, 1, 0, 4, 2, 1],
      ["12-07", 5, 2, 1, 1, 1, 6, 1, 2],
      ["12-08", 2, 2, 0, 0, 0, 3, 2, 0],
      ["12-09", 6, 3, 1, 1, 0, 7, 3, 2],
      ["12-10", 4, 1, 0, 2, 1, 5, 1, 1],
      ["12-11", 7, 4, 1, 0, 1, 9, 4, 2],
      ["12-12", 3, 2, 0, 1, 0, 2, 0, 0],
      ["12-13", 1, 0, 0, 0, 0, 1, 0, 0],
      ["12-14", 5, 3, 1, 2, 0, 8, 3, 1],
      ["12-15", 4, 2, 0, 1, 1, 6, 2, 2],
      ["12-16", 8, 5, 1, 1, 0, 10, 4, 3],
      ["12-17", 6, 3, 2, 0, 1, 7, 3, 1],
      ["12-18", 5, 2, 0, 1, 0, 6, 2, 1],
      ["12-19", 6, 3, 1, 1, 0, 9, 3, 2]
    ];
    return vals.map(function (x) {
      return { d: x[0], filed: x[1], cool: x[2], del: x[3], pass: x[4], undo: x[5], fix: x[6], wrong: x[7], lesson: x[8] };
    });
  }

  function buildHealth() {
    return [
      { id: "store", name: "存档", status: "healthy", detail: "block.json / state.json 都读得到，最近 2 秒前写过" },
      { id: "panel", name: "面板接口", status: "healthy", detail: "state / doctor / spend / action 都注册上了" },
      { id: "judge", name: "法官模型", status: "healthy", detail: "deepseek-chat，今天 18 次全部正常" },
      { id: "check", name: "判断模型", status: "warn", detail: "今天有 1 次失败，暂时用对话模型顶上" },
      { id: "web", name: "上网查", status: "off", detail: "配置里关着：核对时不上网查" },
      { id: "memory", name: "记忆联动", status: "healthy", detail: "LivingMemory 2.18.1，待同步 2 条" },
      { id: "admin", name: "管理员 ID", status: "warn", detail: "配置里还没有 QQ 号，私聊指令只有 AstrBot 管理员能用" },
      { id: "clock", name: "时钟", status: "healthy", detail: "Asia/Shanghai，跟服务器差不到 1 秒" }
    ];
  }

  function confPanel() {
    // 真实后端 CONF_PANEL 的白名单：两个模型、五个开关、六个每天上限、两个记忆联动（别加不在里面的项）
    return [
      { key: "block.judge_provider_id", label: "法官用哪个模型", group: "模型", type: "provider", value: "deepseek-chat",
        hint: "拉黑庭判案用它；留空 = 跟着会话的对话模型", where: "插件配置 → 拉黑庭 → 法官用哪个模型" },
      { key: "fixup.judge_provider_id", label: "核对用哪个模型（选个便宜的）", group: "模型", type: "provider", value: "",
        hint: "留空 = 跟着会话的对话模型，上限只给 3 次", where: "插件配置 → 纠错庭 → 核对用哪个模型" },
      { key: "court.enabled", label: "开启 鱼力max · 法庭", group: "开关", type: "bool", value: true,
        hint: "总开关：关着两个庭都不做事", where: "插件配置 → 总开关" },
      { key: "block.enabled", label: "开启拉黑庭", group: "开关", type: "bool", value: true,
        hint: "关着：模型不立案，已经在名单上的人照旧挡着", where: "插件配置 → 拉黑庭" },
      { key: "block.model_file", label: "模型能自己立案", group: "开关", type: "bool", value: true,
        hint: "关着：只有管理员能立案", where: "插件配置 → 拉黑庭 → 模型能自己立案" },
      { key: "block.group", label: "群聊里能立案", group: "开关", type: "bool", value: true,
        hint: "关着：只在私聊里立案", where: "插件配置 → 拉黑庭 → 群聊里能立案" },
      { key: "memory.enabled", label: "跟 LivingMemory 联动", group: "记忆联动", type: "bool", value: true,
        hint: "装了才生效；没装照常工作", where: "插件配置 → 还要调别的 → 记忆联动" },
      { key: "memory.lessons", label: "教训也同步过去", group: "记忆联动", type: "bool", value: true,
        hint: "在用的教训镜像给 LivingMemory", where: "插件配置 → 还要调别的 → 记忆联动" },
      { key: "block.judge_daily_max", label: "法官每天最多调几次模型", group: "每天上限", type: "int", value: 60, min: -1, max: 9999, step: 1,
        hint: "拉黑庭判案（含再审）每天的次数上限", where: "插件配置 → 拉黑庭 → 每天上限" },
      { key: "block.dryrun_daily", label: "试审每天最多调几次法官", group: "每天上限", type: "int", value: 10, min: -1, max: 999, step: 1,
        hint: "管理员手动「/法庭 试审」用的", where: "插件配置 → 拉黑庭 → 每天上限" },
      { key: "block.selftest_daily", label: "试判每天最多调几次法官", group: "每天上限", type: "int", value: 60, min: -1, max: 9999, step: 1,
        hint: "管理员手动「/法庭 试判」用的", where: "插件配置 → 拉黑庭 → 每天上限" },
      { key: "fixup.judge_daily_max", label: "每天最多核对几次", group: "每天上限", type: "int", value: -1, min: -1, max: 9999, step: 1,
        hint: "纠错庭核对每天的次数上限", where: "插件配置 → 纠错庭 → 每天上限" },
      { key: "fixup.rewrite_daily_max", label: "每天最多重写几次", group: "每天上限", type: "int", value: 30, min: -1, max: 9999, step: 1,
        hint: "验证程序没过时重写回话的次数上限", where: "插件配置 → 纠错庭 → 每天上限" },
      { key: "fixup.web_daily_max", label: "每天最多上网查几次", group: "每天上限", type: "int", value: 30, min: -1, max: 9999, step: 1,
        hint: "核对时上网查（配置里那个开关开着才用得上）", where: "插件配置 → 纠错庭 → 每天上限" }
    ];
  }

  function memory(state) {
    if (state === "missing") {
      return {
        cfg: { enabled: true, lessons: true, where: "插件配置 → 还要调别的 → 记忆联动" },
        status: "missing", status_text: "没装 LivingMemory",
        plugin: null,
        counts: { local_blocks: 9, mirrored_blocks: 0, local_lessons: 14, mirrored_lessons: 0, pending: 9, failed: 0 },
        last_sync: 0, last_ok: 0, last_error: "", consecutive_fail: 0, paused_until: null,
        scope: { mode: "", text: "没装：什么都同步不出去" },
        recent: [],
        notes: [],
        peers: [
          { id: "livingmemory", title: "LivingMemory", desc: "长期记忆：拉黑名单 / 教训镜像过去，模型以后能想起来",
            status: "missing", status_text: "未安装", delegated: false, mode: "" },
          { id: "renai", title: "认 AI", desc: "认出谁是机器人，拉黑庭不立案", status: "ok", status_text: "正常",
            delegated: true, mode: "fatfish_court_bot_bridge" },
          { id: "huoren", title: "活人感", desc: "让回话不那么像客服", status: "missing", status_text: "未安装",
            delegated: false, mode: "" }
        ]
      };
    }
    return {
      cfg: { enabled: true, lessons: true, where: "插件配置 → 还要调别的 → 记忆联动" },
      status: "ready", status_text: "已连上 LivingMemory v2.18.1",
      plugin: { id: "astrbot_plugin_livingmemory", name: "LivingMemory", version: "2.18.1" },
      counts: { local_blocks: 9, mirrored_blocks: 9, local_lessons: 14, mirrored_lessons: 12, pending: 2, failed: 0 },
      last_sync: m(3), last_ok: m(3), last_error: "", consecutive_fail: 0, paused_until: null,
      scope: { mode: "session", text: "按会话（LivingMemory 的默认设置）" },
      recent: [
        { kind: "block", ref: P.amu.ref, who: "阿* 人#a2b4", title: "拉黑：阿* 在群#k3fa 说了越线的话，判冷却 12 小时", state: "冷却中", t: m(12), synced: true, err: "" },
        { kind: "lesson", ref: "", who: "", title: "教训：计算机病毒不是生物，是一段能自我复制的程序", state: "在用", t: m(30), synced: true, err: "" },
        { kind: "block", ref: P.orange.ref, who: "小* 人#c3d5", title: "拉黑：小* 的冷却到点了，现在是「冷却过」", state: "冷却过", t: m(48), synced: true, err: "" },
        { kind: "block", ref: P.liu.ref, who: "大* 人#g7h3", title: "拉黑：大* 在私聊里让机器人替他骂人，判冷却 12 小时", state: "冷却中", t: m(160), synced: false, err: "" },
        { kind: "lesson", ref: "", who: "", title: "教训：报数题只发数字，不要带单位", state: "在用", t: m(300), synced: true, err: "" },
        { kind: "block", ref: P.wang.ref, who: "老* 人#e5f2", title: "拉黑：老* 判了删除（三个月里第三次越线）", state: "永久不理", t: m(400), synced: true, err: "" },
        { kind: "block", ref: P.qing.ref, who: "阿* 人#n7p5", title: "拉黑：阿青 刷屏、发广告链接", state: "冷却中", t: m(20), synced: false, err: "" },
        { kind: "lesson", ref: "", who: "", title: "教训：群规——晚上 11 点以后不组织刷屏活动", state: "在用", t: m(600), synced: true, err: "" }
      ],
      notes: [],
      peers: [
        { id: "livingmemory", title: "LivingMemory", desc: "长期记忆：拉黑名单 / 教训镜像过去，模型以后能想起来",
          status: "ok", status_text: "已连上 LivingMemory 2.18.1", delegated: true, mode: "fatfish_court_memory_bridge" },
        { id: "renai", title: "认 AI", desc: "认出谁是机器人，拉黑庭不立案", status: "ok", status_text: "正常",
          delegated: true, mode: "fatfish_court_bot_bridge" },
        { id: "huoren", title: "活人感", desc: "让回话不那么像客服", status: "off", status_text: "关着",
          delegated: false, mode: "" }
      ]
    };
  }

  function build(lmState) {
    var block = {
      enabled: true, model_file: true, group: true, private: true, retrial: true, second: true,
      friend_mode: "shadow", wipe_mode: "week", notify: true, guard: true, appeal: true,
      judge: "deepseek-chat", cool_hours: 12, court_daily: 20, delete_daily: 6,
      cooled_days: 30, cap_action: "只冷却不判", group_role: "群主 / 群管理员不立案",
      file_per_hour: 8, skip_groups: 2, hide_all: false,
      selftest: { t: m(900), judge: "deepseek-chat", summary: { line: "试判：判冷却 12 小时，核实 3 句，没删好友（影子模式）" } },
      msglog: 128,
      blocked: blocked(), cooling: cooling(), cooled: cooled(),
      cases: buildCases(), tries: buildTries(), appeals: buildAppeals(),
      deletes: [
        { t: m(1400), uid: P.wang.uid, name: P.wang.name, ref: P.wang.ref, where: G1.show,
          why: "三个月里第三次越线", evidence: "群里的原话 3 句", friend: "影子模式：本来会删", wipe: "只清最近 7 天" }
      ],
      judged: {},
      broken: ""
    };

    var out = {
      version: "0.6.0", astrbot: "4.30.2", masked: true,
      enabled: true, all: true, court: true, check: true, verify: true,
      judge: "deepseek-chat",
      web: { on: true, ready: true, why: "" },
      spend: { today: 0.42, d7: 2.1 },
      tz: "Asia/Shanghai", checkup: null,
      now: NOW + 0.4, at: NOW, loaded_at: d(2, 0), tz_off: 28800,
      today: buildToday(),
      counts: { all: 14, live: 11, fact: 12, format: 2, scope: { "事": 7, "人": 2, "群": 2 } },
      lessons: { lesson_days: 30, lessons: buildLessons() },
      cases: buildFixCases(),
      live: buildLive(),
      events: buildEvents(),
      block: block,
      cards: buildCards(),
      audit: [
        { t: m(2), who: "WebUI 账号 管*", where: "面板", what: "「这一阵」：群#k3fa 先不立案，到 21:30 自己恢复" },
        { t: m(9), who: "WebUI 账号 管*", where: "面板", what: "改了配置「冷却几小时」：24 小时 → 12 小时（save_config，不用重载插件）" },
        { t: m(25), who: "WebUI 账号 管*", where: "面板", what: "撤销了 老*（人#e5f2）的名单（永久不理）" },
        { t: m(60), who: "WebUI", where: "面板", what: "打开了「显示完整号码」（页面上 5 分钟后自动关）" },
        { t: m(90), who: "WebUI 账号 管*", where: "面板", what: "「这一阵」：私聊 先别核对，到 21:30 自己恢复" },
        { t: m(140), who: "WebUI 账号 管*", where: "面板", what: "删了教训「「吃维生素 C 能防感冒」这个说法现在证据不足」" },
        { t: m(300), who: "管理员 人#q4r6", where: "指令", what: "忘记某个人：删了他的案子和核对结果（打码）" },
        { t: m(420), who: "WebUI 账号 管*", where: "面板", what: "改了配置「拉黑庭每天最多开庭几次」：30 → 20（save_config，不用重载插件）" },
        { t: m(600), who: "WebUI 账号 管*", where: "面板", what: "清掉 管*（人#q4r6）的「冷却过」（只清这一项）" },
        { t: m(900), who: "WebUI 账号 管*", where: "面板", what: "体检里「重新检查」了一次（只读）" },
        { t: m(1200), who: "WebUI 账号 管*", where: "面板", what: "改了配置「跟 LivingMemory 联动」：关 → 开（save_config，不用重载插件）" },
        { t: m(1800), who: "WebUI 账号 管*", where: "面板", what: "全量重新同步了一次 LivingMemory（12 条教训 + 9 条名单）" }
      ],
      conf_where: "左侧「插件」→「鱼力max · 法庭」卡片底部的齿轮（插件配置）",
      full_sec: 300, confirm_sec: 60,
      holds: {
        n: 2,
        rows: [
          { id: "nofile|g:abcdefghijkl", where: G1.show, show: G1.show, what: "先不立案",
            until: NOW + 3600, until_text: "21:30", by: "WebUI", undo: { op: "unhold", id: "nofile|g:abcdefghijkl" } },
          { id: "nocheck|p", where: "私聊", show: "私聊", what: "先别核对",
            until: NOW + 7200, until_text: "22:30", by: "WebUI", undo: { op: "unhold", id: "nocheck|p" } }
        ]
      },
      seen: [G1, G2],
      conf_overridden: [
        { key: "block.cool_hours", label: "冷却几小时", want: 12, want_text: "12 小时", now_text: "24 小时", now: 24 }
      ],
      changed: [
        { key: "block.cool_hours", label: "冷却几小时", now: "12 小时", "default": "24 小时",
          where: "插件配置 → 拉黑庭 → 冷却几小时", warn: false },
        { key: "block.court_daily", label: "拉黑庭每天最多开庭几次", now: "20", "default": "30",
          where: "插件配置 → 拉黑庭 → 每天上限", warn: false },
        { key: "block.friend_mode", label: "判删除时删好友", now: "影子模式：只记不删", "default": "影子模式",
          where: "插件配置 → 拉黑庭 → 判删除时删好友", warn: false },
        { key: "fixup.web_check", label: "核对时上网查", now: "开", "default": "关",
          where: "插件配置 → 纠错庭 → 核对时上网查", warn: false }
      ],
      wheres: {
        court: "插件配置 → 总开关 → 开启 鱼力max · 法庭",
        block: "插件配置 → 拉黑庭 → 拉黑庭",
        fixup: "插件配置 → 纠错庭 → 纠错庭",
        reload: "插件卡片底部的刷新图标（重载插件）"
      },
      kpi: {
        cooling: 3, blocked: 2, cooled: 4, cases_total: 36, cases_open: 3, cases_today: 6,
        deletes_today: 2, passed_total: 9, lessons_live: 11, lessons_faded: 3, lessons_today: 2,
        fix_cases_today: 9, fix_wrong_today: 3, lm_local: 9, lm_mirrored: lmState === "missing" ? 0 : 9,
        lm_pending: lmState === "missing" ? 9 : 2, lm_failed: 0, lm_remembered: lmState === "missing" ? 0 : 7,
        llm_calls_today: 34, llm_limit_today: null
      },
      trend: { days: 14, rows: trendRows(),
        note: "开庭 = 新立的案子；判 = 冷却 + 删除；纠错 = 核对 + 确实错了。周末开庭少，因为群里人也少。" },
      health: buildHealth(),
      memory: memory(lmState),
      conf_panel: confPanel()
    };
    // 案子总数 / 放过的 / 审着的：跟下面那份案子列表对得上（页面 05 的 KPI 和列表翻页都用它）
    out.kpi.cases_total = block.cases.length;
    out.kpi.passed_total = block.cases.filter(function (c) { return c.result === "放过"; }).length;
    out.kpi.cases_open = block.cases.filter(function (c) { return c.state === "审理中"; }).length;
    return out;
  }

  window.__SAMPLE_STATE = build("ready");
  window.__SAMPLE_STATE_LM_MISSING = build("missing");
  window.__SAMPLE = { state: window.__SAMPLE_STATE, doctor: null, spend: null };
})();