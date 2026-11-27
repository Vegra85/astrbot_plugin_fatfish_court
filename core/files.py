# -*- coding: utf-8 -*-
"""
存档读写的两个小工具（不依赖 AstrBot，可以单独测；统一做法一.5「状态落盘」，底下用的是 fishkit 的公开函数）：
  load_json_or(路径, 默认, warn, 叫什么)：读（fishkit load_json）—— 读坏了把坏文件改名 .broken 留着、用 backups/ 里最新的好备份；
      读不了（被别的程序占着）→ 只读：这次运行不写，不拿空的把好存档盖掉
  write_json_text(路径, 文字)：已经序列化好的 JSON 写下去（可以放进线程里调）—— 每天第一次写之前把旧文件备份一份，再原子写
msgs.json（core/block_log.py）、lessons.json（core/lessons.py）用；block.json 读坏了要「只读、原文件一个字都不动」，不用 load_json_or；
state.json 用 fishkit 的 JsonStore（main.py）。每日备份文件名里的日期跟 core/clock.py 的时区走。
"""

from pathlib import Path

try:  # 插件里：core 是插件包的子包；单测把 core 当顶层包导入（from core import files），相对导入走不通 → 直接导入
    from .. import fishkit as fk
except ImportError:
    import fishkit as fk

from . import clock as ck


def write_json_text(path, text):
    """已经序列化好的 JSON 写下去（可以放进线程里调）：每天第一次写之前把旧文件备份成 backups/<名>.bak-年月日.json（留 3 份；
    旧文件是坏的不进备份），再原子写（临时文件 + fsync + os.replace）→ 写成没有"""
    p = Path(path)
    try:
        if p.exists():
            day = ck.FK.now().strftime("%Y%m%d")
            if not any(b.get("day") == day for b in fk.list_backups(p)):
                fk.backup_now(p, day=day)
        fk.atomic_write_text(p, text)
        return True
    except (OSError, ValueError):  # ValueError：原话里有编不了码的字（落单的代理字符）
        return False


def load_json_or(path, default, warn, what):
    """读存档 → (数据, 能写吗, 要不要马上写回去)：
    读坏了 → 坏文件改名 .broken 留着、用最新的好备份（要马上写回去，免得主文件一直不在）；备份也读不了 → 从空的开始；
    读不了（被占着）→ 只读：这次运行不写，不拿空的把好存档盖掉"""
    d, how = fk.load_json(path, default)
    how = str(how or "")
    if how.startswith("backup:"):
        warn(f"{what}读坏了：坏的那份改名成 .broken 留着，用了备份 {how[7:]}")
        return d, True, True
    if how == "broken":
        warn(f"{what}读坏了、备份也读不了：从空的开始（坏的那份改名成 .broken 留着）")
        return d, True, False
    if how == "unreadable":
        warn(f"{what}读不了（多半被杀毒 / 同步盘 / 备份软件占着）：这次只读不写，不拿空的把它盖掉；占用解除后重载插件")
        return d, False, False
    return d, True, False


def _has(f, has):
    """这个备份 / .broken 文件里有他吗（has(文字) → True / False）；读不了 → 当有（宁可少一份备份，也不留他的数据）"""
    try:
        text = Path(f).read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return True
    try:
        return bool(has(text))
    except Exception:  # noqa: BLE001
        return True


def scrub_backups(path, has=None):
    """删数据（忘记我 / 管理员删某个人）以后：这个存档的每日备份和 .broken 里还有他的东西 → 删掉那几份，
    再按现在（已经删干净）的存档备份一份（宁可少几天的备份，也不留他的数据）→ 删了几个文件。
    has（v0.4.0 复查）：has(文件的文字) → 里面有没有他（他的号 / 编码 / 名字）—— 给了就只删有他的那几份，没有他的（迁移前留的
    .bak-…-v032、读坏了留着修复用的 .broken）照旧留着；一份都没删就不另备份（当天那份本来就是干净的）。不给 = 以前那样全删"""
    p = Path(path)
    n = 0
    bd = p.parent / "backups"
    for b in fk.list_backups(p):
        f = bd / b["name"]
        if has is not None and not _has(f, has):
            continue
        try:
            f.unlink()
            n += 1
        except OSError:
            pass
    for f in fk.list_broken(p):
        if has is not None and not _has(f, has):
            continue
        try:
            Path(f).unlink()
            n += 1
        except OSError:
            pass
    if has is not None and not n:
        return 0
    try:
        fk.backup_now(p, day=ck.FK.now().strftime("%Y%m%d"))
    except Exception:  # noqa: BLE001
        pass
    return n


__all__ = ["write_json_text", "load_json_or", "scrub_backups"]
