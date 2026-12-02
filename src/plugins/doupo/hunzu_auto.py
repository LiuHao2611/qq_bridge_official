# -*- coding: utf-8 -*-
"""魂殿 → 魂族「自动晋升」（2026-12-02 用户拍板）。

## 规则

**已身在魂殿**的玩家升到 **斗皇（lv55）** 那一瞬，自动被魂族吞并（`faction` 改为
`hunzu`），不需要手点转宗、不扣金币。其它宗门玩家一律不受影响 —— 用户的拍板
原话是「达到斗皇后自动进入魂族」，歧义（是否所有玩家都被拉进）已确认为
**仅魂殿玩家**。

## 为什么单独开文件

`core.py` 贴 200KB 单文件红线（204754 / 204800，只剩 46B），`level_up` 里放不下
这段逻辑；`sect_mechanics.py` 的模块头声明的依赖是「只依赖 config / flame_bonus」，
把斗技表（`skills`）拖进去会破坏那条声明。所以独立成文件，由 `sect_mechanics`
末尾转发一行（`core` 已 import `sm`，不必再加 import 字节）。

## 只换师门，绝不自动改玩家配置（2026-12-02 用户红线）

自动晋升**只改两件事**：`faction` 与 `faction_name`（卡面/文案都读后者，不改就
显示旧宗门名），外加一次性播报标记。

旧版曾复刻转宗的「赠 1 门入门技 + 按新宗重配四槽」，2026-12-02 用户明确裁定
「不要搞这种自动影响玩家配置的逻辑」——玩家手配的四槽（如帝印决）被静默踢出，
学什么、上阵什么一律由玩家自己决定。`skills.ensure_loadout` 的允许集合早已是
「已领悟（含他宗技）∪ 异火技」，不动四槽也不会静默清空。

## 幂等

只在 `faction == 魂殿` 且 `lv >= 55` 时触发，触发后 `faction` 立刻变成魂族，
所以第二次调用必然 no-op。`hunzu_promoted` 是**一次性播报标记**，由命令层
读完就清，不参与任何数值判定。
"""
from __future__ import annotations

from . import config as cfg
from . import factions as fac

#: 自动晋升的等级门槛 = 斗皇首级。与 `sect_mechanics.HUNZU_UNLOCK_LV` 同值，
#: 但那一个是「能不能主动转宗」的门槛，语义不同，故各自成常量、由门禁对齐。
HUNZU_AUTO_LV = 55

#: 播报标记字段名（一次性，命令层读后清除）。
PROMOTED_FLAG = "hunzu_promoted"


def should_promote(p) -> bool:
    """是否该自动晋升（只判定，不改任何字段）。"""
    if not isinstance(p, dict):
        return False
    if str(p.get("faction") or "") != cfg.DEVOUR_SECT:
        return False
    try:
        return int(p.get("lv", 1)) >= HUNZU_AUTO_LV
    except (TypeError, ValueError):
        return False


def auto_hunzu(p) -> bool:
    """魂殿玩家到斗皇自动入魂族。返回是否发生了晋升（幂等）。

    非魂殿 / 未到 lv55 / 非 dict 一律 no-op 返回 False，绝不动存档。
    """
    if not should_promote(p):
        return False
    f = fac.FACTIONS.get("hunzu") or {}
    p["faction"] = "hunzu"
    p["faction_name"] = str(f.get("name") or "魂族")
    p[PROMOTED_FLAG] = 1
    # 已领悟、四槽、技能等级、背包一律原样保留（2026-12-02 用户红线）。
    return True


def notice(name: str = "") -> str:
    """晋升播报文案（命令层在升级回执里追加）。"""
    who = str(name or "魂族")
    return (f"　魂气自四肢百骸翻涌而上——你的修为破入斗皇那一刻，"
            f"魂殿的烙印彻底褪去。【{who}】的血脉在体内苏醒，"
            "此后再无退路，也再不必回头。")
