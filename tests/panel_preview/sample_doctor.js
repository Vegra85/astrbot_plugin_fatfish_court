/* tests/panel_preview/sample_doctor.js —— 本地预览夹具用的假 doctor（编的；形状照契约 §5 / fishkit check_attach）
 * 五级都有：error 2、warn 3、info 4（2 条「新手先做」）、ok 5、skip 2；go 两种（conf / link）都有；faq 挂在要处理 / 建议上。
 */
(function () {
  "use strict";
  var NOW = Math.floor(Date.now() / 1000);
  function item(x) {
    var d = {
      id: x.id, group: x.group || "全局", status: x.status, title: x.title,
      now: x.now || "", why: x.why || "", fix: x.fix || "", where: x.where || "",
      scope: "global"
    };
    if (x.short) d.short = x.short;
    if (x.first) d.first = true;
    if (x.faq) d.faq = x.faq;
    if (x.go) d.go = x.go;
    return d;
  }
  function conf(key, label, type, value, extra) {
    var g = { kind: "conf", key: key, label: label, type: type, value: value,
      where: "插件配置 → " + (extra && extra.group ? extra.group : "拉黑庭"), hash: "/extension?open_config=astrbot_plugin_fatfish_court",
      nav: "", steps: [] };
    if (extra) Object.assign(g, extra);
    return g;
  }
  function link(hash, nav, steps) {
    return { kind: "link", hash: hash || "", nav: nav || "", steps: steps || [], search: "", where: nav || "" };
  }

  var items = [
    item({
      id: "judge_model", group: "模型", status: "error", title: "法官模型找不到：deepseek-chat",
      now: "配置里写的是 deepseek-chat，现在 AstrBot 里没有这个模型",
      why: "法官调不出来：有人被立案时判不了，只会先按冷却占位，然后按「没判成」结案",
      fix: "选一个现在认得的模型（推荐能稳定照格式写 JSON 的）",
      where: "插件配置 → 拉黑庭 → 法官用哪个模型",
      short: "法官调不出来，人就白被立案了", first: false,
      faq: { q: "法官 / 核对一直调不出来", a: "多半是模型 id 改过名或者删了：在面板「体检」里点「改成这个」重选一个。" },
      go: conf("judge_provider_id", "法官用哪个模型", "provider", "deepseek-chat", { special: "select_provider" })
    }),
    item({
      id: "panel_api", group: "面板", status: "error", title: "面板接口没注册上",
      now: "这个 AstrBot 版本没有 astrbot.api.web（4.29 以前）",
      why: "面板读不到状态：这个页面只有壳，没有数据",
      fix: "升级 AstrBot 到 4.29 或更新的版本", where: "",
      faq: { q: "面板打开是空的 / 一直「正在读」", a: "先看 AstrBot 版本；4.29 以前没有插件面板接口，升级以后重启。" },
      go: link("", "升级 AstrBot", ["在 WebUI 左侧「设置」→「关于」里看版本", "用原来的方式升级到 4.29 以上", "重启以后重新打开这个页面"])
    }),
    item({
      id: "admins", group: "身份", status: "warn", title: "AstrBot 的管理员 ID 里还没有 QQ 号",
      now: "「通知谁」填了 2 个号，但管理员 ID 里没有 QQ 号",
      why: "私聊「/法庭 体检」只有 AstrBot 管理员能看；没填的话装插件的人自己也看不了",
      fix: "把要当管理员的 QQ 号加进管理员 ID", where: "AstrBot → 配置 → 管理员 ID",
      short: "私聊指令只有 AstrBot 管理员能用", first: true,
      faq: { q: "私聊发 /法庭 没反应", a: "私聊指令只给 AstrBot 管理员；把 QQ 号加进「管理员 ID」，或者到群里发。" },
      go: link("/extension?open_config=astrbot_admin", "AstrBot → 配置 → 管理员 ID", ["把 QQ 号加到管理员 ID 里", "保存以后不用重启，下一句就生效"])
    }),
    item({
      id: "check_chat", group: "模型", status: "warn", title: "核对用的是对话模型，上限按 3 次算",
      now: "「核对用哪个模型」留空，跟着会话的对话模型",
      why: "对话模型往往最贵；每天最多核对 3 次，群里问题多的时候会被上限挡住",
      fix: "选一个便宜的模型", where: "插件配置 → 纠错庭 → 核对用哪个模型",
      short: "核对比正常回话还贵", first: false,
      faq: { q: "纠错庭核对怎么老是被上限挡住", a: "留空时跟着对话模型、上限只给 3 次；选一个便宜的核对模型就恢复成 30 次。" },
      go: conf("check_provider_id", "核对用哪个模型", "provider", "", { special: "select_provider", group: "纠错庭" })
    }),
    item({
      id: "memory_fail", group: "记忆联动", status: "warn", title: "跟 LivingMemory 同步连续失败 2 次",
      now: "上次出错：连不上 LivingMemory 的记忆引擎",
      why: "拉黑名单和教训暂时镜像不过去；法庭照常判案，只是它那边会旧一点",
      fix: "看看 LivingMemory 是不是还开着、模型配好了没有",
      where: "插件配置 → 还要调别的 → 记忆联动",
      short: "镜像停了，法庭照常工作",
      faq: { q: "记忆联动一直失败", a: "先确认 LivingMemory 插件还在、没在初始化；连续失败 5 次会自动暂停 10 分钟。" },
      go: conf("memory.enabled", "跟 LivingMemory 联动", "bool", true, { group: "还要调别的 → 记忆联动" })
    }),
    item({
      id: "admin_qq", group: "身份", status: "info", title: "第一次装：先填「通知谁」",
      now: "现在没有填通知的 QQ 号",
      why: "判了删除、有人申诉的时候没人收到私聊", fix: "填 1～2 个管理员的 QQ 号",
      where: "插件配置 → 通知 → 通知谁", first: true,
      go: conf("notify_to", "通知谁（QQ 号）", "string", "", { group: "通知" })
    }),
    item({
      id: "first_judge", group: "模型", status: "info", title: "第一次装：选一个法官模型",
      now: "现在跟着会话的对话模型",
      why: "对话模型判案不稳定，格式经常写不对", fix: "选一个能稳定写 JSON 的模型",
      where: "插件配置 → 拉黑庭 → 法官用哪个模型", first: true,
      go: conf("judge_provider_id", "法官用哪个模型", "provider", "deepseek-chat", { special: "select_provider" })
    }),
    item({
      id: "web_off", group: "纠错庭", status: "info", title: "核对时不上网查",
      now: "配置里关着", why: "有些新东西它不知道，核对会判「没错」", fix: "要 AstrBot 的网页搜索能用才开",
      where: "插件配置 → 纠错庭 → 核对时上网查",
      go: conf("fixup.web_check", "核对时上网查", "bool", false, { group: "纠错庭" })
    }),
    item({
      id: "appeal", group: "拉黑庭", status: "info", title: "申诉开着",
      now: "被拉黑的人私聊「/申诉 理由」会记一笔，通知管理员",
      why: "", fix: "不想收申诉就关掉", where: "插件配置 → 拉黑庭 → 申诉",
      go: conf("appeal.enabled", "申诉", "bool", true)
    }),
    item({ id: "store", group: "存档", status: "ok", title: "存档正常", now: "block.json / state.json 都能读写，2 秒前写过" }),
    item({ id: "clock", group: "时钟", status: "ok", title: "时钟对得上", now: "Asia/Shanghai，跟服务器差不到 1 秒" }),
    item({ id: "prefix", group: "指令", status: "ok", title: "指令前缀正常", now: "/法庭、/纠错 都认" }),
    item({ id: "guard", group: "拉黑庭", status: "ok", title: "群主 / 群管理员保护开着", now: "他们不会被立案" }),
    item({ id: "dryrun", group: "拉黑庭", status: "ok", title: "影子模式：判删除只记不删", now: "删好友和清数据都只记在案子里" }),
    item({ id: "peers", group: "面板", status: "skip", title: "面板桥版本查不了", now: "这个 AstrBot 版本不报桥的版本" }),
    item({ id: "spend", group: "花费", status: "skip", title: "模型价格没填，算不了钱", now: "只显示 token" })
  ];

  var summary = { error: 0, warn: 0, info: 0, ok: 0, skip: 0 };
  items.forEach(function (x) { summary[x.status] += 1; });

  window.__SAMPLE_DOCTOR = {
    name: "鱼力max · 法庭",
    version: "0.6.0",
    astrbot: "4.30.2",
    at: NOW - 8,
    headline: "有 2 件事要处理：法官模型找不到：deepseek-chat → 选一个现在认得的模型",
    summary: summary,
    items: items,
    models: [
      { id: "deepseek-chat", model: "DeepSeek V4", image: false, tools: true, chat: true },
      { id: "qwen-vl-max", model: "Qwen VL Max", image: true, tools: false, chat: false },
      { id: "deepseek-old", model: "", image: null, tools: null, chat: false, missing: true }
    ],
    peers: {
      known: ["astrbot_plugin_livingmemory", "astrbot_plugin_renai", "astrbot_plugin_huoren"],
      installed: ["astrbot_plugin_livingmemory", "astrbot_plugin_renai"]
    }
  };
})();