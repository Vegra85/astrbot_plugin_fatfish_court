# -*- coding: utf-8 -*-
"""核心逻辑（不依赖 AstrBot，可以单独测）：
纠错庭：court 有人指出说错了 / verify 格式和验证要求 / lessons 教训 / text 小工具（原来的「大肥鱼 · 纠错」v0.1.0，没改）
拉黑庭：block_judge 法官（提示词、卷宗、判词）/ block_store 名单和记账 / block_flow 流程 / block_log 卷宗材料 /
        impostor 冒充核对 / selftest 试判的 19 个情景（指令原来叫「/法庭 自检」，v0.4.0 改名「/法庭 试判」；这个文件没动）
v0.4.0：clock 时区（日期、钟点跟 AstrBot 配的 timezone 走）/ spend 花费账本外面那层（先占名额、失败不扣、熔断）/
        files 存档读写的小工具（读坏了用备份、每天一份 .bak）；
        批 7：block_flow 的 preview / dry_run（「/法庭 卷宗」「/法庭 试审」：什么都不写）；
        批 8：checkup 体检的规则（一项一个纯函数）、拼字和「哪里不对」表 / yields 让路表（含会让模型直接拉黑的插件）"""
