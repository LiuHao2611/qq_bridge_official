# -*- coding: utf-8 -*-
"""斗技查看 · 唯一真源（2026-11-30）。

用户：「查看斗技功能，比如查看 八极崩，就展示斗技来源描述，和斗技数值效果，
还有0级满级数值等等」。

为什么单独成模块
----------------
* ``core.py`` 已 204725B，离 200KB 硬闸（204800B）只剩 75 字节，**一个字符都塞不进**；
* ``commands.py`` 202711B，也只剩 2KB。两边都不能当落脚点；
* 文本详情（``commands.cmd_skill_info``）与卡片详情（``card.build_skill_detail_data``）
  必须**同一套查找与同一套数值**，否则又会像 2026-11-26 那样「卡上说已领悟、
  详情说可学」。所以查找/定级/算伤害全部收在这里，两边都只调这里。

数值口径（**不得另写一份**）
---------------------------
``sk_mod.skill_mult(entry, lv) = entry["dmg"] * (1 + 0.2*(lv-1))`` 是战斗取招
（``core.damage_schedule`` → ``sk_mod.skill_mult``）的真源。本模块只加「暴击期望」
这一层（与「我的斗技」卡同口径：``1 + 暴击率/100*0.5``），**未计目标防御**——
卡片上必须写清这一点，否则玩家会拿卡面数字跟战斗实际伤害对不上。

等级区间
--------
游戏里斗技**学即 Lv1**，没有 Lv0（``p["skills"]`` 缺省按 1，``skill_mult`` 也是
1 起算）。所谓「0 级到满级」在数值上就是 Lv1 → ``core.skill_max(entry)``
（黄 5 / 玄 6 / 地 7 / 天 8），本模块按这个区间出完整阶梯，不编造 Lv0。
"""
from __future__ import annotations

import re

from . import config as cfg
from . import core
from . import skill_effects as fx
from . import skill_rank as rank_mod
from . import skills as sk_mod

#: 考据标签（[C1] / [G1] / [S2]…）是写给我自己溯源用的，不进玩家视野。
_SOURCE_TAG = re.compile(r"\s*\[[A-Z]\d+\]")
#: 纯考据来源（「游戏自设」「原著无载」等）整行不印 —— 与 cmd_skill_info 同口径。
_SOURCE_META = ("游戏自设", "游戏补白", "原著无载", "原著无", "语料", "考据",
                "游戏原创", "游戏命名", "本作")


def clean_source(src) -> str:
    """把「出处」洗成玩家能看的一句话；纯考据来源返回空串（整行不印）。

    与 ``commands._clean_source`` 逐字同口径（那边受 200KB 红线限制不能搬走，
    这里留一份供卡片层用；``tests/test_doupo_skill_detail.py`` 会校验两份一致）。
    """
    t = _SOURCE_TAG.sub("", str(src or "")).strip()
    if not t or any(w in t for w in _SOURCE_META):
        return ""
    return t


def rank_max(entry: dict) -> int:
    """该技满级（黄 5 / 玄 6 / 地 7 / 天 8）；未知阶位按黄阶。"""
    return int(core.skill_max(entry))


def skill_lookup(p: dict, name: str) -> tuple[dict | None, list[dict]]:
    """在「玩家看得见的斗技」里查一个技名。

    :return: ``(命中条目, 可见全集)``；``name`` 为空或没命中时命中项为 ``None``。

    可见集 = 已领悟（含转宗保留的他宗技、收服即会的异火技）∪ 本宗池（含未解锁），
    与 ``commands.cmd_skill_info`` 的历史口径逐字一致 —— 2026-11-26 用户实测
    「斗技卡里有帝印决、详情却说不是你的宗门」就是两处各写一份池子造成的。
    """
    pool = core.skill_pool(p)
    owned = core.equippable_entries(p)
    owned_names = {e["name"] for e in owned}
    lookup = owned + [e for e in pool if e["name"] not in owned_names]
    t = str(name or "").strip()
    if not t or not lookup:
        return None, lookup
    hit = next((e for e in lookup if e["name"] == t), None)
    if hit is None:  # 手打不全时按包含匹配兜一次（「八极」→「八极崩」）
        hit = next((e for e in lookup if t in e["name"] or e["name"] in t), None)
    return hit, lookup


def owned_names(p: dict) -> set[str]:
    """已领悟技名集合（含转宗保留 + 收服即会的异火技）。"""
    return {e["name"] for e in core.equippable_entries(p)}


def level_of(p: dict, entry: dict) -> int:
    """玩家当前该技等级（未学按 1；上限钳到满级）。"""
    lv = int((p.get("skills") or {}).get(entry["name"], 1) or 1)
    return max(1, min(rank_max(entry), lv))


def state_of(p: dict, entry: dict, owned: set[str] | None = None) -> str:
    """一句话状态：★上阵 / 已领悟（未上阵）/ 可学（未领悟）/ 未解锁（LvN）。"""
    if entry.get("equipped"):
        return "★上阵"
    names = owned_names(p) if owned is None else owned
    if entry["name"] in names:
        return "已领悟（未上阵）"
    return "可学（未领悟）" if entry.get("unlocked") else "未解锁（Lv%d）" % int(
        entry.get("unlock", 0) or 0)


def _raw_base(p: dict) -> float:
    st = core.stats(p)
    return st["力量"] * 0.5 + st["斗气"] * 1.5


def _crit_mult(p: dict) -> float:
    return 1.0 + core.crit_rate(p) / 100.0 * 0.5


def dmg_at(p: dict, entry: dict, lv: int) -> int:
    """某等级下的**期望单击**（与「我的斗技」卡、战斗取招同源，未计目标防御）。"""
    return int(round(_raw_base(p) * sk_mod.skill_mult(entry, int(lv)) * _crit_mult(p)))


def level_table(p: dict, entry: dict, cur_lv: int | None = None) -> list[dict]:
    """Lv1 → 满级的完整阶梯：[{lv, mult, dmg, cur, maxed}]。"""
    mx = rank_max(entry)
    cur = level_of(p, entry) if cur_lv is None else int(cur_lv)
    out = []
    for lv in range(1, mx + 1):
        out.append({"lv": lv,
                    "mult": round(sk_mod.skill_mult(entry, lv), 2),
                    "dmg": dmg_at(p, entry, lv),
                    "cur": lv == cur,
                    "maxed": lv == mx})
    return out


def effect_lines(entry: dict) -> list[str]:
    """效果段：结构化词条一行一条（没有词条时给一句大白话兜底）。"""
    chips = fx.effect_chips(entry.get("effects") or [])
    lines = []
    for c in chips:
        label = str(c.get("label") or "").strip()
        # ``fx.effect_chips`` 的 value 可能以「·」开头（只有时长、没有比例时，
        # 如 stun 的「·1回合」）——那个中点是给 chip 分栏用的分隔符。这里拼成
        # 「标签：值」后它就变成「眩晕：·1回合」，标点重复（2026-11-30 线上
        # 「查看 帝印决」实拍抓到）。只在本层规范化，不动共用的 chip 函数。
        val = str(c.get("value") or "").strip().lstrip("·").strip()
        lines.append(("%s：%s" % (label, val)) if val else label)
    if not lines:
        lines.append("此技没有附加效果，威力全在基础倍率上。")
    gate = str(entry.get("gate") or "").strip()
    if gate:
        lines.append("代价：%s" % gate)
    return lines


def money(n: int) -> str:
    """千分位（卡片与文本共用同一写法，避免两处一个 4150 一个 4,150）。"""
    return "{:,}".format(int(n))

# ---------------------------------------------------------------------------
# 宗门斗技池（2026-12-02）
# ---------------------------------------------------------------------------
#: 为什么放在这里而不是 ``core``：``core.py`` 已贴在 200KB 硬闸上（余量不足 300B），
#: 而这两个函数只是 ``core.skill_pool`` 的一层过滤 + 排序，不含任何状态。
def faction_pool(p) -> list[dict]:
    """宗门斗技池 = 本宗 + 通用，**不含异火技**（宗门卡与宗门斗技卡的唯一口径）。

    异火技跟着火走、不属于任何宗门。``core.skill_pool`` 为了「上阵/详情/战斗取招」
    必须把它并进来，但宗门口径的统计与名录不能要它，否则会出现
    「共 22 门 · 本宗 16 / 通用 4」（22 ≠ 20）这种自相矛盾的副标题。
    2026-12-02 用户：「末尾的异火，这不属于云岚宗宗门斗技吧」。
    """
    return [e for e in core.skill_pool(p) if e.get("faction") != "异火"]


def faction_pool_sorted(p) -> list[dict]:
    """宗门池按原著阶级排序（宗门卡统计 / 宗门斗技名录用，不含异火技）。

    ⚠️ 不要拿 ``core.skill_pool_sorted`` 直接改：它还给「斗技」卡的**连续上阵序号**
    （``core.learned_no_map``）供数，异火技必须留在里面才有编号。
    """
    pool = faction_pool(p)
    return sorted(pool, key=lambda e: rank_mod.sort_key(e.get("rank")))
