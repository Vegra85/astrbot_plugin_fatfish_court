#!/usr/bin/env python3
"""
法庭面板 v0.6.0 端到端（真 AstrBot + 真无头浏览器）：证明新面板不是在本地假桥里才跑得起来。
  1 起 AstrBot（tests/kit_e2e.py：临时目录、随机端口、假 QQ、假模型），装上本插件
     （顺手把 WebUI 密码设成强密码：不然 AstrBot 4.29 首次运行会弹「修改账户」对话框盖在面板上，截图没法看）
  2 起无头 Chrome / Edge（自己找；找不到就打「[没测] 没有浏览器」退出 0），打开 AstrBot 的 WebUI，
    把手签的 JWT 放进 localStorage["token"]（WebUI 认的那个位置），再打开插件页面：
      #/plugin-view/<插件名>/panel   （后端发的 iframe 地址是 /api/v1/plugins/<插件名>/views/panel/_t/<token>/）
  3 面板在 iframe 里（sandbox="allow-scripts allow-forms allow-downloads"，没有 allow-same-origin → 独立目标）：
    CDP Target.setAutoAttach(flatten) 挂上去，在页面 / iframe 会话里开 Runtime / Log / Network / Page，
    收未捕获异常、console 的 error / warning、Log 的 error、Network.loadingFailed、HTTP ≥ 400。
  4 等面板起来（最多 15 秒）：#cp-root 在、#cp-pill 不是「正在读…」、window.AstrBotPluginView 在、CourtPanel.st 有东西
    桥注在哪会单独断言（真环境上出过一次，2026-12，AstrBot 4.29.4：AstrBot 只把桥插在第一个 "</body>" 前，而
    views/panel/index.html 的注释里先写了一个 "</body>"，桥的 <script> 被注进注释里、不执行，面板读不到任何数据 ——
    本地预览有自己的假桥，看不出来）。断言没过时为了还能验证面板本身，测试会手动把同一个 bridge-sdk.js 补插进去
    （输出里写明「手动补插」，不改变那条断言的结果）。
  5 逐页：CourtPanel.setPage(key) → 800ms → #cp-page 里有内容（innerHTML > 200 字）→ 截图 <shots>/<key>.png
    十页：home, overview, doctor, monitor, cases, block, lessons, memory, spend, settings
  5b 手机宽度：把面板 iframe 定成 390×844，十页都量一遍 —— scrollWidth ≤ 视口、没有元素伸出视口、
     按钮 / 折叠头 ≥32、多列表格表头收起（一条一块），另存一张 mobile-390.png
  6 断言：桥在、状态读到了、十页都画出来了、0 个未捕获异常 / console error / 加载失败、#cp-err 空、
    体检页有「去改」或至少 3 条、案件队列页发了 GET …/cases 且 200、侧栏正好 10 个导航项、十张截图都写了
  7 真的点一下写操作：home 的「这一阵」→「先别核对」→ 确认框 → 「现在临时生效的」里有了 → 点「撤销」→ 没了
  8 收尾：关浏览器（Browser.close + 杀进程树 + 删临时 profile）、按 kit_e2e 的规矩关 AstrBot

截图放系统临时目录下的 astrbot-e2e-panel-shots/（想放别处设环境变量 E2E_PANEL_SHOTS；不进仓库）。
用法（跟别的 e2e 一样：先让 PATH 里的 astrbot / python 指向装好 AstrBot 的那个虚拟环境）：
  python tests/e2e_panel.py --alone          后面还可以加 [插件目录] [--keep]
机器上没有 Chrome / Edge → 打「[没测] 没有浏览器」退出 0。
"""

import asyncio
import hashlib
import html as html_mod
import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import quote

import jwt

sys.path.insert(0, str(Path(__file__).resolve().parent))
import kit_e2e as k  # noqa: E402
import kit_e2e_panel as b  # noqa: E402
from kit_e2e import check, wait_for  # noqa: E402

SELF, ADMIN = 99999, 40009
NAMES = {SELF: "大头鲢", ADMIN: "管理员甲"}
KEYS = ["home", "overview", "doctor", "monitor", "cases", "block", "lessons", "memory", "spend", "settings"]
SHOTS = Path(os.environ.get("E2E_PANEL_SHOTS") or (Path(tempfile.gettempdir()) / "astrbot-e2e-panel-shots"))
NEEDLE = "/views/panel/_t/"
PILLS = ("运行正常", "有问题", "已停用")


async def brain(info):
    # 这个 e2e 只走 WebUI，不发群消息；插件万一调模型就回一句干净的
    return {"kind": "chat", "text": "（面板 e2e：没有群消息）"}


def short(x, n=200):
    return str(x).replace("\n", " ")[:n]


def _safe_url(u):
    """打印用：去掉 query、把路径里的 _t/<token> 折起来（别把一长串 JWT 打进日志）"""
    s = str(u or "").split("?")[0]
    return re.sub(r"/_t/[^/]+/", "/_t/…/", s)


async def main():
    exe = b.find_browser()
    if not exe:
        print("[没测] 没有浏览器（Chrome / Edge 都没找到）：面板 e2e 跳过")
        return 0
    SHOTS.mkdir(parents=True, exist_ok=True)
    for old in SHOTS.glob("*.png"):
        try:
            old.unlink()
        except OSError:
            pass

    llm = k.FakeLLM(brain)
    await llm.start()
    bot = k.Bot("panel", llm)

    def cfg_patch(cfg):
        # AstrBot 4.29 首次运行会弹「修改账户」对话框（盖住面板）：把 WebUI 密码设成强密码、标记已改过，
        # 这样才是正常用起来以后的样子（截图里不会有一层对话框）。
        salt = os.urandom(16).hex()
        digest = hashlib.pbkdf2_hmac("sha256", b"E2ePanelPass123", bytes.fromhex(salt), 600000).hex()
        d = cfg.setdefault("dashboard", {})
        d["username"] = "astrbot"
        d["pbkdf2_password"] = f"pbkdf2_sha256$600000${salt}${digest}"
        d["password_change_required"] = False
        d["password_storage_upgraded"] = True

    bot.setup(admins=[ADMIN], patch=cfg_patch)
    br = None
    state = {"panel_sid": None, "frame_id": None, "manual_bridge": False}

    try:
        qq = await bot.start(k.FakeQQ(SELF, NAMES, friends=set()))
        print("[0 装上]")
        lt = bot.log_text()
        check(f"[法庭] v{k.VER} 已启用" in lt and not bot.mine_tb(),
              "AstrBot 起来了、法庭加载了、没有报错", lt[-1500:])

        # ═════════ 1 浏览器 + 登录 ═════════
        print("\n[1 无头浏览器：打开 WebUI、把 token 放进 localStorage、打开插件页面]")
        br = await b.Browser.launch()
        base = f"http://127.0.0.1:{bot.dash_port}"
        await br.cdp.send("Page.navigate", {"url": base + "/"}, session_id=br.page_sid)
        ready = await wait_for(lambda: _js(br, "document.readyState === 'complete'"), 20)
        check(ready, "WebUI 首页打开了（document.readyState = complete）", await _text(br))
        token = jwt.encode({"username": "astrbot", "exp": int(time.time()) + 4 * 3600}, k.SECRET,
                           algorithm="HS256")
        await br.evaluate(
            "localStorage.setItem('token', %s); localStorage.setItem('user', 'astrbot'); 'ok'"
            % json.dumps(token)
        )
        view_url = f"{base}/#/plugin-view/{quote(k.PNAME)}/panel"
        await br.cdp.send("Page.navigate", {"url": view_url}, session_id=br.page_sid)
        await asyncio.sleep(1.5)
        cur = await br.evaluate("location.href")
        check("/plugin-view/" in str(cur) and "auth/login" not in str(cur),
              "插件页面路由：/plugin-view/<插件名>/panel（AstrBot 4.29 的插件页 front-end 路由）", cur)

        # ═════════ 2 挂 iframe、等面板起来 ═════════
        print("\n[2 iframe：CDP 自动挂子目标；等 #cp-root、状态药丸、桥]")
        async with bot.session.get(f"{base}/api/v1/plugins/{k.PNAME}/views/panel", headers=bot.hdr) as r:
            raw_entry = json.dumps(await r.json(content_type=None), ensure_ascii=False)
        m = re.search(r'(/api/v1/plugins/[^"\s]+?/views/panel/_t/[^"/\s]+/)', raw_entry)
        entry_path = m.group(1) if m else ""
        html_dir = ""
        if entry_path:
            async with bot.session.get(base + entry_path) as r:
                html_dir = await r.text()
        # AstrBot 4.29 的 process_plugin_page_html：HTML 里没有桥就 replace("</body>", 桥+"</body>", 1)。
        # 新面板的 index.html 注释里写了 "</body>"，第一次出现的那个在注释里 → 桥被注进注释、不执行。
        anchor = html_dir.find("/api/plugin/page/bridge-sdk.js")
        pre = html_dir[:anchor] if anchor >= 0 else ""
        in_comment = bool(anchor >= 0 and pre.rfind("<!--") > pre.rfind("-->"))
        check(bool(entry_path) and anchor >= 0 and not in_comment,
              "AstrBot 把 bridge-sdk.js 注在能执行的地方（不在 HTML 注释里）",
              (bool(entry_path), "在注释里" if in_comment else "不在注释里",
               html_dir[max(0, anchor - 130):anchor + 70]))
        if in_comment:
            print("  根因：AstrBot 只替换第一个 </body>；views/panel/index.html 的注释里先写了一个 </body>，")
            print("        桥的 <script> 被注进注释里，浏览器不会执行它（面板因此读不到任何数据）。")
        bridge_url = ""
        m2 = re.search(r'src="(/api/plugin/page/bridge-sdk\.js[^"]*)"', html_dir)
        if m2:
            bridge_url = html_mod.unescape(m2.group(1))
        sid = await br.wait_panel_session(NEEDLE, timeout=25)
        if sid:
            state["panel_sid"] = sid
            print(f"  找到 iframe 目标：{_safe_url(br.targets.get(sid, {}).get('url'))}")
        else:
            fid = await br.frame_for_url(NEEDLE)
            state["frame_id"] = fid
            print(f"  [没测] 没有独立的 iframe 目标；同进程 frame → {fid or '没找到'}")

        async def peval(expr, timeout=15.0):
            if state["panel_sid"]:
                return await br.evaluate(expr, session_id=state["panel_sid"], timeout=timeout)
            fid = state["frame_id"]
            if not fid:
                raise RuntimeError("面板 iframe 没找到")
            ctx = br.default_context(fid, br.page_sid)
            if ctx is None:
                raise RuntimeError("找不到 iframe 的默认执行上下文")
            return await br.evaluate(expr, session_id=br.page_sid, context_id=ctx, timeout=timeout)

        async def probe():
            try:
                return await peval(
                    "(function(){var r=document.querySelector('#cp-root'),p=document.querySelector('#cp-pill');"
                    "return {root:!!r,pill:p?p.textContent:'',api:!!(window.AstrBotPluginView||window.AstrBotPluginPage),"
                    "st:!!(window.CourtPanel&&window.CourtPanel.st)};})()"
                )
            except Exception:
                return None

        info = await wait_for(probe, 15)
        body = ""
        if not _panel_ready(info):
            try:
                diag = await peval(
                    "(function(){return {href:location.href,title:document.title,rs:document.readyState,"
                    "scripts:[].map.call(document.scripts,function(s){var u=String(s.src||'').split('?')[0];"
                    "return u.split('/').pop();}),tail:(document.documentElement.outerHTML||'').slice(-700),"
                    "cp:!!window.CourtPanel,api:typeof window.AstrBotPluginView,frames:document.querySelectorAll('iframe').length};})()"
                )
                if isinstance(diag, dict):
                    diag["href"] = _safe_url(diag.get("href"))
                print("  面板会话里：", json.dumps(diag, ensure_ascii=False)[:1600])
            except Exception as e:  # noqa: BLE001
                print("  面板会话 evaluate 也失败：", short(e))
            try:
                body = short(await peval("(document.body.innerText||'').slice(0,500)"), 500)
            except Exception:
                body = short(await _text(br), 500)
            print("  iframe 里前 500 字：", body)
            _dump_errors(br)
            if in_comment and bridge_url and (state.get("panel_sid") or state.get("frame_id")):
                # 真环境发现：桥被注进 index.html 的注释里了。为了继续验证面板本身（十页、数据、写操作），
                # 这里手动把同一个 bridge-sdk.js 插进去 —— 只这一次；「AstrBot 自己注好了」那条断言照样算没过。
                print("  [没测] AstrBot 自己没把桥注进 iframe（上一条）；现在手动把同一个 bridge-sdk.js 插进去，只继续验证面板本身")
                ok_manual = await _manual_bridge(peval, br, state, bridge_url)
                state["manual_bridge"] = bool(ok_manual)
                if ok_manual:
                    info = await wait_for(probe, 15)
        if not _panel_ready(info):
            check(False, "面板在 15 秒里起来了（#cp-root / 桥 / 状态药丸）", (info, body))
        else:
            print(f"  状态药丸：{info.get('pill')}")
        check(bool(info and info.get("api")),
              "桥在：iframe 里有 window.AstrBotPluginView（AstrBot 的 bridge-sdk.js）"
              + ("（测试手动补插的，自动注入那条没过）" if state.get("manual_bridge") else ""), info)
        check(bool(info and info.get("st") and info.get("pill") in PILLS),
              f"状态读到了：#cp-pill 是「{info.get('pill') if info else '?'}」（读不到才会是「正在读…」）", info)

        try:
            pages = await peval("(window.CourtPanel&&CourtPanel.pages||[]).map(function(p){return p.key;})")
        except Exception as e:  # noqa: BLE001
            pages = None
            print("  页面清单读不到：", short(e))
        check(pages == KEYS, "面板登记的十个页面 key 跟预期一致", pages)

        # ═════════ 3 逐页 ═════════
        print("\n[3 逐页：切页 → 800ms → #cp-page 有内容 → 截图]")
        page_notes = {}
        doctor_snap = {}
        shot_ok = 0
        for i, key in enumerate(KEYS, 1):
            mark = (len(br.exceptions), len([c for c in br.console if c["level"] == "error"]),
                    len([f for f in br.failed if not f["canceled"]]))
            try:
                await peval("CourtPanel.setPage(%s); 'ok'" % json.dumps(key))
            except Exception as e:  # noqa: BLE001
                check(False, f"第 {i} 页「{key}」：切页失败", short(e))
                continue
            await asyncio.sleep(0.8)
            if key == "cases":
                await wait_for(lambda: _has_cases(br, k.PNAME), 6)
                await asyncio.sleep(0.2)
            try:
                g = await peval(
                    "(function(){var e=document.querySelector('#cp-page'),t=document.getElementById('cp-title'),"
                    "n=document.getElementById('cp-nav');var items=e?e.querySelectorAll('.cp-item').length:-1;"
                    "return {len:e?e.innerHTML.length:-1,text:e?e.innerText.slice(0,400):'',title:t?t.textContent:'',"
                    "items:items,err:(document.getElementById('cp-err')||{}).textContent||''};})()"
                )
            except Exception as e:  # noqa: BLE001
                check(False, f"第 {i} 页「{key}」：读页面内容失败", short(e))
                continue
            new = (len(br.exceptions) - mark[0], len([c for c in br.console if c["level"] == "error"]) - mark[1],
                   len([f for f in br.failed if not f["canceled"]]) - mark[2])
            if any(new):
                page_notes[key] = new
            if key == "doctor":
                doctor_snap = g
            path = SHOTS / f"{key}.png"
            shot = 0
            try:
                shot = await _shot(br, state, path)
                if shot:
                    shot_ok += 1
            except Exception as e:  # noqa: BLE001
                page_notes.setdefault("_shot", {})[key] = short(e)
            check(g["len"] > 200,
                  f"第 {i} 页「{g['title'] or key}」（{key}）：画出来了（#cp-page {g['len']} 字，截图 {shot // 1024} KB）",
                  (g, new))
        check(shot_ok == len(KEYS) and all((SHOTS / f"{x}.png").stat().st_size > 1000 for x in KEYS),
              f"十张截图都写出来了：{SHOTS}", sorted(p.name for p in SHOTS.glob('*.png')))

        # ═════════ 3b 手机宽度 ═════════
        print()
        print("[3b 手机宽度（390×844，真 AstrBot 面板）：十页都不横拖、按钮 / 折叠头 ≥32、多列表格改成一条一块]")
        mob = {}
        for key in ("home", "overview", "doctor", "monitor", "cases", "block", "lessons", "memory", "spend", "settings"):
            try:
                await asyncio.sleep(0.2)
                if key == "home":  # 只把面板 iframe 本身定成 390 宽（不缩整个 WebUI：它有自己的侧栏，iframe 只剩 195）
                    await br.evaluate(
                        "(function(){var f=[].slice.call(document.querySelectorAll('iframe')).filter(function(x){"
                        "return String(x.src||'').indexOf('astrbot_plugin_fatfish_court')>=0;})[0];"
                        "if(!f)return 'no';f.style.width='390px';f.style.height='844px';return 'ok';})()",
                        session_id=br.page_sid, timeout=10)
                    await asyncio.sleep(0.5)
                await peval("CourtPanel.setPage(%s); 'ok'" % json.dumps(key))
                await asyncio.sleep(0.5)
                mob[key] = await peval(
                    "(function(){var vw=window.innerWidth;var bad=[],small=[];"
                    "document.querySelectorAll('#cp-page *, .cp-topbar *').forEach(function(e){var r=e.getBoundingClientRect();"
                    "if(r.width>0&&r.right>vw+1&&!e.closest('.cp-nav'))bad.push(String(e.className||e.tagName));});"
                    "document.querySelectorAll('.cp-shell button, .cp-shell summary').forEach(function(b){var r=b.getBoundingClientRect();"
                    "if(r.height>0&&r.height<32)small.push((b.textContent||'').trim().slice(0,8));});"
                    "var th=[].map.call(document.querySelectorAll('.cp-table thead'),function(t){return getComputedStyle(t).display;});"
                    "return {vw:vw,sw:document.documentElement.scrollWidth,bad:bad.slice(0,4),small:small.slice(0,4),thead:th};})()",
                    timeout=20)
            except Exception as e:  # noqa: BLE001
                mob[key] = {"err": short(e, 120)}
        wide = {k2: v.get("bad") for k2, v in mob.items() if isinstance(v, dict) and v.get("bad")}
        small = {k2: v.get("small") for k2, v in mob.items() if isinstance(v, dict) and v.get("small")}
        narrow = {k2: (v.get("sw"), v.get("vw")) for k2, v in mob.items() if isinstance(v, dict) and v.get("sw") and v["sw"] > v["vw"] + 1}
        check(bool(mob) and all(isinstance(v, dict) and v.get("vw") for v in mob.values()) and not narrow,
              "390 宽下十页都不横向拖（documentElement.scrollWidth ≤ 视口宽）", narrow or mob)
        check(not wide, "390 宽下没有元素伸出视口（导航条自己横向滚不算）", wide)
        check(not small, "390 宽下按钮 / 折叠头都 ≥32 高", small)
        tables = {k2: v.get("thead") for k2, v in mob.items() if isinstance(v, dict) and v.get("thead")}
        check(bool(tables) and all(d == "none" for x in tables.values() for d in x),
              "390 宽下多列表格改成「一条一块、每格带字段名」（表头收起），不压列", tables)
        try:
            await _shot(br, state, SHOTS / "mobile-390.png")
            check((SHOTS / "mobile-390.png").stat().st_size > 1000, "手机宽度截图写出来了：mobile-390.png")
        except Exception as e:  # noqa: BLE001
            check(False, "手机宽度截图写出来了：mobile-390.png", short(e))
        try:
            await br.evaluate(
                "(function(){var f=[].slice.call(document.querySelectorAll('iframe')).filter(function(x){"
                "return String(x.src||'').indexOf('astrbot_plugin_fatfish_court')>=0;})[0];"
                "if(f){f.style.width='';f.style.height='';}return 'ok';})()",
                session_id=br.page_sid, timeout=10)
            await peval("CourtPanel.setPage('home'); 'ok'")
        except Exception as e:  # noqa: BLE001
            print("  [注] 手机宽度试完没还原 iframe 宽度：", short(e))

        # ═════════ 4 断言 ═════════
        print("\n[4 断言：体检条目、案件队列的 GET /cases、侧栏、错误条、全程 0 报错]")
        try:
            now = await peval(
                "(function(){return {api:typeof window.AstrBotPluginView,has:!!(window.CourtPanel&&CourtPanel.api),"
                "st:!!(window.CourtPanel&&CourtPanel.st),pill:(document.getElementById('cp-pill')||{}).textContent,"
                "err:(document.getElementById('cp-err')||{}).textContent,"
                "page:(document.getElementById('cp-page')||{}).innerText};})()"
            )
            print("  面板现状：", json.dumps(now, ensure_ascii=False)[:400])
        except Exception as e:  # noqa: BLE001
            print("  面板现状读不到：", short(e))
        print("  走到桥的请求：", [(r["status"], r["url"].split("/extensions/")[-1][:80])
                                 for r in br.responses if "/plugins/extensions/" in r["url"]][:12])
        doc_items = int(doctor_snap.get("items") or 0)
        check(doc_items >= 3 or "去改" in str(doctor_snap.get("text") or ""),
              f"体检页里有条目（.cp-item {doc_items} 条；有「去改」或至少 3 条）", short(doctor_snap, 400))
        hits = [r for r in br.responses
                if f"/plugins/extensions/{k.PNAME}/cases" in r["url"]]
        ok200 = [r for r in hits if 200 <= r["status"] < 300]
        check(bool(ok200), "案件队列页走了桥：GET /api/v1/plugins/extensions/<插件>/cases → 200",
              [(r["status"], _safe_url(r["url"])) for r in hits][:4])
        nav = 0
        err = ""
        try:
            nav = await peval("document.querySelectorAll('#cp-nav [data-cp-nav]').length")
            err = await peval("(document.getElementById('cp-err')||{}).textContent||''")
        except Exception as e:  # noqa: BLE001
            print("  侧栏 / 错误条读不到：", short(e))
        check(int(nav or 0) == 10, "侧栏 #cp-nav 里正好 10 个导航项", nav)
        check(not str(err).strip(), "#cp-err 是空的（外壳没报错）", err)

        exceptions = list(br.exceptions)
        console_err = [c for c in br.console if c["level"] == "error"]
        console_warn = [c for c in br.console if c["level"] == "warning"]
        log_err = [x for x in br.logs if x["level"] == "error" and "favicon" not in x.get("url", "")]
        failures = [f for f in br.failed if not f["canceled"]]
        http_bad = [r for r in br.responses if r["status"] >= 400 and "favicon" not in r["url"]]
        if console_warn:
            print(f"  [提示] console warning {len(console_warn)} 条（不算失败，内容照打）：")
            for w in console_warn[:8]:
                print("        -", short(w["text"], 300))
        check(not exceptions, "全程 0 个未捕获异常（Runtime.exceptionThrown）",
              [short(x["text"], 300) for x in exceptions[:3]])
        check(not console_err and not log_err, "全程 0 个 console error（Runtime.consoleAPICalled / Log error）",
              [short(x["text"], 300) for x in (console_err + log_err)[:3]])
        check(not failures, "全程 0 个加载失败（Network.loadingFailed）",
              [(_safe_url(f["url"]), f["error"]) for f in failures[:4]])
        check(not http_bad, "全程没有 HTTP ≥ 400",
              [(r["status"], _safe_url(r["url"])) for r in http_bad[:4]])
        if page_notes:
            print("  按页新增的报错：", json.dumps(page_notes, ensure_ascii=False)[:800])

        # ═════════ 5 真的点一下写操作 ═════════
        print("\n[5 写操作：home「这一阵」→「先别核对」→ 确认 → 出现 → 撤销]")
        btn = None
        try:
            await peval("CourtPanel.setPage('home'); 'ok'")
            await asyncio.sleep(0.8)
            btn = await peval(
                "(function(){var b=document.querySelector('#cp-page [data-cp-hold=\"1\"]');"
                "return b?{text:b.textContent.trim(),disabled:!!b.disabled}:null;})()"
            )
        except Exception as e:  # noqa: BLE001
            print("  [没测] 面板没起来（%s）：写操作那一步跳过" % short(e))
        if not btn:
            if not _panel_ready(info):
                pass  # 上面已经说了面板没起来
            else:
                print("  [没测] home 页没有「先别核对」按钮（按配置现在是灰的 / 没渲染）：写操作那一步跳过")
        else:
            check(not btn.get("disabled") and "先别核对" in str(btn.get("text")),
                  "home 页的「这一阵」里有能点的「先别核对」按钮", btn)
            try:
                await peval("document.querySelector('#cp-page [data-cp-hold=\"1\"]').click(); 'ok'")
            except Exception as e:  # noqa: BLE001
                print("  点「先别核对」失败：", short(e))
            ask = await wait_for(
                lambda: peval("(function(){var a=document.getElementById('cp-ask');"
                              "return !!a&&!a.hidden&&!!document.getElementById('cp-ask-ok');})()"), 5)
            if ask:
                try:
                    await peval("document.getElementById('cp-ask-ok').click(); 'ok'")
                except Exception as e:  # noqa: BLE001
                    print("  点确认失败：", short(e))
            held = await wait_for(lambda: _holds_n(peval), 12)
            ui = await peval("(function(){var l=document.querySelector('#cp-page .cp-holds-list');"
                             "return l?{text:l.innerText,rows:l.querySelectorAll('li').length}:null;})()")
            check(bool(held) and ui and "现在临时生效的" in str(ui.get("text")) and int(ui.get("rows") or 0) >= 1,
                  "点「先别核对」→ 确认框 →「现在临时生效的」里出现一条", (held, short(ui, 300)))
            if held:
                try:
                    await peval("(document.querySelector('#cp-page .cp-holds-list li button[data-cp-act]')"
                                ".click()); 'ok'")
                except Exception as e:  # noqa: BLE001
                    print("  点「撤销」失败：", short(e))
                gone = await wait_for(lambda: _holds_gone(peval), 12)
                ui2 = await peval("(function(){var l=document.querySelector('#cp-page .cp-holds-list');"
                                  "return l?l.innerText:'';})()")
                check(bool(gone) and "现在临时生效的" not in str(ui2),
                      "点那条的「撤销」→ 临时设置没了（不发 GET 也得对，页面自己收起）", (gone, short(ui2, 300)))

        # ═════════ 收尾 ═════════
        print("\n[收尾：报错、数据目录]")
        check(not bot.mine_tb(), "AstrBot 日志里没有本插件的报错堆栈", bot.mine_tb()[:2])
        check(not [x for x in bot.mine_lines() if "出错" in x], "日志里没有「[法庭] / [纠错] …出错了」",
              [x for x in bot.mine_lines() if "出错" in x][:3])
    finally:
        if br is not None:
            try:
                await br.close()
            except Exception:
                pass
        await bot.close()
        await llm.stop()
    k.check_own_dir(bot.root)
    k.finish([bot.root])
    return 0


async def _js(br, expr):
    return await br.evaluate(expr)


def _panel_ready(info):
    return bool(info and info.get("root") and info.get("api") and info.get("st")
                and info.get("pill") in PILLS)


async def _manual_bridge(peval, br, state, bridge_url):
    """面板的 index.html 注释里有 "</body>"，AstrBot 把桥注进了注释里（真环境 bug）。
    这里重新载入 iframe，并在新文档一出现就把同一个 bridge-sdk.js 插进去（面板自己会等桥 5 秒）。
    只用来继续验证面板本身；「AstrBot 自己注好了」那条断言已经单独记过没过。"""
    try:
        await peval("window.__e2eOld = 1; 'ok'")
    except Exception:
        pass
    try:
        await br.cdp.send("Page.reload", {"ignoreCache": True}, session_id=state["panel_sid"], timeout=5)
    except Exception:
        try:
            await peval("location.reload(); 'ok'", timeout=5)
        except Exception:
            pass
    end = time.monotonic() + 12
    injected = False
    while time.monotonic() < end:
        sid = await br.wait_panel_session(NEEDLE, timeout=0.5)
        if sid:
            state["panel_sid"] = sid
        try:
            r = await peval("(function(){return {rs:document.readyState,old:!!window.__e2eOld,"
                            "has:typeof window.AstrBotPluginView};})()")
        except Exception:
            r = None
        if r and not r.get("old"):
            if not injected:
                try:
                    out = await peval(
                        "(function(){try{var s=document.createElement('script');s.src=%s;"
                        "(document.head||document.documentElement).appendChild(s);return 'ok';}"
                        "catch(e){return String(e);}})()" % json.dumps(bridge_url)
                    )
                    print("  手动插桥（新文档，readyState=%s）：" % r.get("rs"), short(out))
                    injected = out == "ok"
                except Exception as e:  # noqa: BLE001
                    print("  手动插桥再等：", short(e))
            elif r.get("has") != "undefined":
                return True
        await asyncio.sleep(0.15)
    return False


async def _text(br, n=400):
    try:
        return short(await br.evaluate("(document.body.innerText||'').slice(0,500)"), n)
    except Exception as e:  # noqa: BLE001
        return short(e)


def _dump_errors(br):
    print(f"  未捕获异常 {len(br.exceptions)} 条；console error "
          f"{len([c for c in br.console if c['level'] == 'error'])} 条；加载失败 {len(br.failed)} 条；"
          f"HTTP ≥ 400 {len([r for r in br.responses if r['status'] >= 400])} 条")
    for x in br.exceptions[:4]:
        print("    x", short(x["text"], 300))
    for x in [c for c in br.console if c["level"] == "error"][:4]:
        print("    e", short(x["text"], 300))
    for x in [f for f in br.failed if not f["canceled"]][:4]:
        print("    f", short(_safe_url(x["url"]), 140), x["error"])
    for x in [r for r in br.responses if r["status"] >= 400][:4]:
        print("    h", x["status"], short(_safe_url(x["url"]), 140))


async def _shot(br, state, path):
    """先试 iframe 目标的 Page.captureScreenshot（只截面板）；不支持就截主页面（面板 iframe 铺满内容区）"""
    if state.get("panel_sid"):
        try:
            r = await br.cdp.send("Page.captureScreenshot", {"format": "png", "captureBeyondViewport": False},
                                  session_id=state["panel_sid"], timeout=15)
            data = r.get("data") or ""
            if data:
                import base64

                raw = base64.b64decode(data)
                with open(path, "wb") as f:
                    f.write(raw)
                return len(raw)
        except Exception:
            pass
    return await br.screenshot(path)


async def _has_cases(br, pname):
    return any(f"/plugins/extensions/{pname}/cases" in r["url"] and r["status"] >= 200 for r in br.responses)


async def _holds_n(peval):
    n = await peval("(window.CourtPanel&&CourtPanel.st&&CourtPanel.st.holds&&CourtPanel.st.holds.n)||0")
    return int(n or 0) >= 1


async def _holds_gone(peval):
    n = await peval("(window.CourtPanel&&CourtPanel.st&&CourtPanel.st.holds&&CourtPanel.st.holds.n)||0")
    return int(n or 0) == 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()) or 0)