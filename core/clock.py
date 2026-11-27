# -*- coding: utf-8 -*-
"""
法庭的钟（不依赖 AstrBot，可以单独测；court-C4 / 统一做法一.5「时区」）。
日期、钟点、每日计数、凌晨 3 点切天、夜里不打扰、通知里的「到 X月X日 HH:MM 自动恢复」、纠错庭给判断模型的【现在】都走这里。

  set_tz(tz, label)：main.py 开机和每次刷新配置时设成 AstrBot 配置的 timezone（fishkit Clock(context)：
      4.29.4 读默认配置、4.30 也先按默认配置；认不出 / 没装 tzdata → fishkit 退回北京时间，体检报）。
  不设（tz=None，单测默认）= 本机时间，跟以前一模一样（time.localtime / time.strftime）。
存档里的时间都是 Unix 秒，跟时区无关：换时区不用迁移；只是换了时区的那天，每日计数切天的钟点跟着变（可能多算 / 少算一点）。
模块级的状态：同一个插件包里的 core 各文件共用一份（单测把 core 当顶层包导入时是另一份，互不影响）。
"""

import time
from datetime import datetime, timezone

LOCAL = "本机时间"
_TZ = None  # None = 本机时间
_LABEL = LOCAL


def set_tz(tz=None, label=""):
    """换时区：tz 是 tzinfo（fishkit Clock(context).tz）/ None = 本机时间；label 是给人看的名字（「北京时间」「UTC」「Asia/Tokyo」）"""
    global _TZ, _LABEL
    _TZ = tz
    if tz is None:
        _LABEL = LOCAL
    else:
        _LABEL = str(label or "").strip() or str(getattr(tz, "key", "") or "") or str(tz)


def tz():
    return _TZ


def label():
    """现在用的时区叫什么（「北京时间」「UTC」…；没设 =「本机时间」）"""
    return _LABEL


def label_time():
    """写进句子里的：「北京时间」「本机时间」原样，别的加「时间」（「UTC 时间」「Asia/Tokyo 时间」）"""
    s = _LABEL
    return s if s.endswith("时间") else f"{s} 时间"


def _ts(t):
    return time.time() if t is None else float(t)


def localtime(t=None):
    """→ time.struct_time（tm_hour 这些），跟 time.localtime 一样用"""
    t = _ts(t)
    if _TZ is None:
        return time.localtime(t)
    return datetime.fromtimestamp(t, _TZ).timetuple()


def fmt(f, t=None):
    """time.strftime(f, …) 的时区版（%A 这种跟系统语言走，跟以前一样）；时间离谱（溢出）照样抛异常，调用方自己兜"""
    t = _ts(t)
    if _TZ is None:
        return time.strftime(f, time.localtime(t))
    return datetime.fromtimestamp(t, _TZ).strftime(f)


def day_of(t=None, cut_hour=0):
    """「2026-11-27」；cut_hour=3 表示凌晨 3 点才算新的一天（拉黑庭数「分布在几天」）"""
    return fmt("%Y-%m-%d", _ts(t) - float(cut_hour or 0) * 3600)


def hour(t=None):
    """几点（0~23）：夜里不打扰按它算"""
    return localtime(t).tm_hour


def now_dt(t=None):
    """带时区的 datetime（给 fishkit 的存档读写算「今天」用）"""
    t = _ts(t)
    if _TZ is not None:
        return datetime.fromtimestamp(t, _TZ)
    try:  # 本机时间：从 UTC 转本地（Windows 上 naive 的 fromtimestamp(...).astimezone() 遇到很早的时间会报错）
        return datetime.fromtimestamp(t, timezone.utc).astimezone()
    except (OSError, OverflowError, ValueError):
        return datetime.fromtimestamp(t, timezone.utc)


class _FkClock:
    """交给 fishkit 的「钟」（atomic_write_json / JsonStore / CostLedger 的 clock 参数）：它只调 .now() / .day()，
    这样每日备份的文件名、花费账本的「今天」也跟这个模块的时区走（不用 fishkit 默认的北京时间）"""

    def now(self, ts=None):
        return now_dt(ts)

    def day(self, ts=None, *, cut_hour=0):
        return day_of(ts, cut_hour)

    def hm(self, ts=None):
        return fmt("%H:%M", ts)

    def label(self):
        return label()


FK = _FkClock()

__all__ = ["set_tz", "tz", "label", "label_time", "localtime", "fmt", "day_of", "hour", "now_dt", "FK", "LOCAL"]
