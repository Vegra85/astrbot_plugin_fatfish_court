/* tests/panel_preview/sample_spend.js —— 本地预览夹具用的假 spend（编的；形状照契约 §5 / main.py spend_page）
 * brief / rows（四列）/ money / notes 是外壳读的；其余是老字段，留着看形状。
 */
(function () {
  "use strict";
  function row(use, model, today, tokens, d7, after, extra) {
    var r = {
      use: use, model: model, today_text: today, paused: "", tokens_text: tokens, d7_text: d7 + " 次",
      after_cap: "到上限以后：" + after, where: "插件配置 → " + (extra && extra.where ? extra.where : "每天上限")
    };
    if (extra) Object.assign(r, extra);
    return r;
  }
  window.__SAMPLE_SPEND = {
    brief: { calls: 34, cap: null, money: "约 ¥3.1", off: false },
    line: "今天额外花了约 ¥3.1（只算本插件自己调的模型，不含正常回话）",
    note: "",
    money: "约 ¥3.1",
    rows: [
      row("法官", "deepseek-chat（往往最贵）", "18 / 40", "2.1万", 96, "不再立案", { where: "拉黑庭 → 每天上限" }),
      row("核对", "跟着会话的对话模型（往往最贵）", "11 / 不限", "1.4万", 61, "只冷却不判", { where: "纠错庭 → 核对用哪个模型" }),
      row("重写", "deepseek-chat", "2 / 10", "3.2千", 12, "不重写", { where: "纠错庭 → 验证程序" }),
      row("上网查", "内置搜索", "3 / 20", "—（按次收费）", 15, "不查", { where: "纠错庭 → 核对时上网查" }),
      row("试判（关着）", "deepseek-chat", "0 / 5", "0", 2, "不试判", { where: "拉黑庭 → 试判" }),
      row("试审（关着）", "deepseek-chat", "0 / 5", "0", 0, "不试审", { where: "拉黑庭 → 试审" })
    ],
    notes: [
      "失败的不扣次数；同一个用途连着失败 3 次先停 30 分钟，到点自动恢复。",
      "拿不到 token 数的模型只记次数；上网查按次收费、没有 token。试判、试审是管理员手动发的，单独记账。",
      "价格三项（court.price_miss / price_hit / price_out）不在配置页显示了，改过的照样生效，要改只能手改 data/config/astrbot_plugin_fatfish_court_config.json；默认按 DeepSeek 的价格"
    ],
    default_none: "",
    price_where: "价格三项不在配置页显示了，改过的照样生效",
    uses: []
  };
})();