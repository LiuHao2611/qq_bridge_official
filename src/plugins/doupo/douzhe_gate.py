# -*- coding: utf-8 -*-
"""斗之气 / 斗者斗技资格闸（2026-12-02 原著考据修订）。

原著设定（起点 / 百度百科多源一致）：
  * 斗之气一至九段只「温养筋骨、扩经锻体」，无法运用斗气作战；
  * 斗者聚气成气旋、压缩斗气，方「有修炼功法斗技的资格」。

故本项目统一口径：斗之气阶段不发放、不领悟、不施展斗技，玩家用玄重尺普攻；
突破成斗者（lv10）时才赐首门低阶技，之后才开放「学斗技」。

独立成文件：core.py 贴 200KB 闸（HEAD 204725B），新逻辑开新文件。
零 nonebot 依赖，可被 core / commands / 测试直接 import。
"""
from __future__ import annotations

import random

from . import config as cfg
from . import skills as sk_mod

#: 斗者 = REALM_TABLE 第 1 阶（斗之气=0）。
DOUZHE_REALM_IDX = 1
_FIRST_SKILL_SEED = "douzhe-first:"


def can_learn_skill(p) -> bool:
    """是否已入斗者（有修炼斗技资格）。斗之气阶段一律 False（原著）。"""
    try:
        return cfg.realm_index(int(p.get("lv", 1))) >= DOUZHE_REALM_IDX
    except (TypeError, ValueError, IndexError):
        return False


def grant_douzhe_skill(p) -> str:
    """突破成斗者时授予首门低阶斗技（幂等，按 qq 定种子稳定）。

    只在「刚跨入斗者（lv==10）且 learned 为空」时给 1 门普通阶技并上阵；
    老档 / 已学技 / 非斗者临界一律 no-op，避免重复授予覆盖玩家进度。
    返回授予的技名（空串=未授予）供突破文案播报。
    """
    if int(p.get("lv", 1)) != 10:
        return ""
    if not can_learn_skill(p):
        return ""
    if isinstance(p.get("learned"), list) and p["learned"]:
        return ""
    try:
        low = [e["name"] for e in sk_mod.learnable(p) if e["tier"] == "普通"]
        if not low:                       # 极少数宗门入池等级无普通阶 → 任意最低解锁技
            low = [e["name"] for e in sk_mod.learnable(p)]
        if not low:
            return ""
        name = random.Random(_FIRST_SKILL_SEED + str(p.get("qq", ""))).choice(low)
    except Exception:
        return ""
    p["learned"] = [name]
    p["loadout"] = [name][:cfg.LOADOUT_SIZE]
    return name


def first_skill_notice(first: str) -> str:
    """突破成斗者的首技播报行；无授予返回空串（调用方据此决定是否追加）。"""
    if not first:
        return ""
    return (f"　气旋已成，本宗传你一门【{first}】——"
            "斗技自此可修，发「斗技」查看，用「上阵」带上场。")
