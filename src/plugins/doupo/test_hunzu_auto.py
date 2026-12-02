# -*- coding: utf-8 -*-
"""魂殿 → 魂族「自动晋升」门禁（自带 runner，exit-code 可验证）。

需求（2026-12-02 用户拍板）：
  「达到斗皇后自动进入魂族」——歧义已确认为 **仅魂殿玩家**：魂殿玩家升到
  斗皇（lv55）那一瞬自动被魂族吞并，其它宗门一律不受影响。

三层：
  1. 触发边界：魂殿 lv54 不触发 / lv55 触发 / lv56+ 也触发；
  2. 隔离：非魂殿（各池随机抽样）到 lv100 都不触发；魂族自己不再触发；
  3. 晋升后的存档完整性：faction/faction_name 正确、一次性标记置位、幂等，
     且 **已领悟表 / 四槽 / 技能等级一字未动**（2026-12-02 用户红线：
     「不要搞这种自动影响玩家配置的逻辑」）；
  4. 变异反证：去掉等级判断 / 去掉宗门判断 / 私自重配四槽 —— 必须报红，
     从来没报错的检查等于没加。

运行：py -3 src/plugins/doupo/test_hunzu_auto.py
"""
from __future__ import annotations

import os
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGINS_DIR = os.path.dirname(HERE)
REPO_ROOT = os.path.dirname(os.path.dirname(PLUGINS_DIR))
for _p in (REPO_ROOT, PLUGINS_DIR):
    if _p not in sys.path:
        sys.path.insert(0, _p)
os.environ["DOUPO_CHANCE_RATE"] = "0"


def _stub_nonebot() -> None:
    nb = types.ModuleType("nonebot")
    nb.get_driver = lambda: types.SimpleNamespace(on_startup=lambda f: f)

    def on_regex(*a, **k):
        m = types.SimpleNamespace()
        m.handle = lambda *a, **k: (lambda f: f)
        m.finish = lambda *a, **k: None
        return m
    nb.on_regex = on_regex
    sys.modules["nonebot"] = nb
    sys.modules["nonebot.adapters"] = types.ModuleType("nonebot.adapters")
    sys.modules["nonebot.adapters.onebot"] = types.ModuleType("nonebot.adapters.onebot")
    v11 = types.ModuleType("nonebot.adapters.onebot.v11")
    v11.MessageEvent = object
    v11.Message = object
    v11.MessageSegment = types.SimpleNamespace(
        text=lambda *a, **k: None, image=lambda *a, **k: None)
    sys.modules["nonebot.adapters.onebot.v11"] = v11


_stub_nonebot()
from doupo import core, config as cfg, factions as fac  # noqa: E402
from doupo import hunzu_auto as ha  # noqa: E402
from doupo import sect_mechanics as sm  # noqa: E402
from doupo import skills as sk  # noqa: E402

_PASS = 0
_FAIL = 0


def check(name: str, ok: bool, detail: str = "") -> None:
    global _PASS, _FAIL
    if ok:
        _PASS += 1
        print("PASS " + name)
    else:
        _FAIL += 1
        print("FAIL %s %s" % (name, detail))


def _player(fid: str, lv: int, learned: bool = True) -> dict:
    p = core.create_player("hza_probe", "探针", "g1")
    p["faction"] = fid
    p["faction_name"] = fac.FACTIONS[fid]["name"]
    p["lv"] = lv
    p["gold"] = 10 ** 9
    if learned:
        pool = sk.learnable(p)
        p["learned"] = [e["name"] for e in pool]
        p["loadout"] = [e["name"] for e in pool][:cfg.LOADOUT_SIZE]
    else:
        p.pop("learned", None)          # 老档：无 learned 字段
        p["loadout"] = []
    return p


# ---------------------------------------------------------------------------
# 1. 触发边界
# ---------------------------------------------------------------------------
print("== 1. 触发边界 ==")
for lv, want in ((54, False), (55, True), (56, True), (70, True), (100, True)):
    p = _player("hundian", lv)
    got = ha.should_promote(p)
    check("魂殿 lv%d should_promote=%s" % (lv, want), got is want, "got %s" % got)

p = _player("hundian", 54)
check("魂殿 lv54 auto_hunzu 不动存档",
      ha.auto_hunzu(p) is False and p["faction"] == "hundian", p["faction"])

p = _player("hundian", 55)
moved = ha.auto_hunzu(p)
check("魂殿 lv55 晋升返回 True", moved is True)
check("魂殿 lv55 后 faction=hunzu", p["faction"] == "hunzu", p["faction"])
check("faction_name 同步为魂族",
      p["faction_name"] == fac.FACTIONS["hunzu"]["name"], p["faction_name"])
check("PROMOTED_FLAG 置位", int(p.get(ha.PROMOTED_FLAG) or 0) == 1)

# ---------------------------------------------------------------------------
# 2. 隔离：非魂殿一律不触发
# ---------------------------------------------------------------------------
print("\n== 2. 隔离 ==")
others = [f for f in fac.FACTIONS if f not in (cfg.DEVOUR_SECT, sm.HUNZU_SECT)]
hit = []
for fid in others:
    p = _player(fid, 100)
    if ha.auto_hunzu(p) or p["faction"] != fid:
        hit.append(fid)
check("其它 %d 个宗门 lv100 全不触发" % len(others), not hit, str(hit[:5]))

p = _player(sm.HUNZU_SECT, 100)
check("魂族自身不再触发", ha.auto_hunzu(p) is False)

check("非 dict 不崩", ha.auto_hunzu(None) is False and ha.auto_hunzu("x") is False)
bad = {"faction": "hundian", "lv": "abc"}
check("lv 非数字不崩且不触发", ha.auto_hunzu(bad) is False and bad["faction"] == "hundian")

# ---------------------------------------------------------------------------
# 3. 晋升后的存档完整性
# ---------------------------------------------------------------------------
print("\n== 3. 存档完整性（玩家配置一字不动）==")
p = _player("hundian", 55)
# 塞几门「非魂族」的他宗师门技并上阵，模拟真实玩家手配：晋升后必须原样还在。
other_skills = [e["name"] for e in sk.catalog("yunlanzong")][:cfg.LOADOUT_SIZE]
if other_skills:
    p["learned"] = list(dict.fromkeys(list(p["learned"]) + other_skills))
    p["loadout"] = list(other_skills)[:cfg.LOADOUT_SIZE]
p["skills"] = {n: 3 for n in p["loadout"]}
learned_before = list(p["learned"])
loadout_before = list(p["loadout"])
levels_before = dict(p["skills"])

ha.auto_hunzu(p)

check("已领悟表一字未动", p["learned"] == learned_before,
      "多了 %s 少了 %s" % (sorted(set(p["learned"]) - set(learned_before)),
                           sorted(set(learned_before) - set(p["learned"]))))
check("四槽一字未动", p["loadout"] == loadout_before,
      "before=%s after=%s" % (loadout_before, p["loadout"]))
check("技能等级一字未动", p.get("skills") == levels_before, str(p.get("skills")))
check("他宗师门技仍在上阵（没被踢出）",
      bool(loadout_before) and all(n in (p["loadout"] or []) for n in loadout_before),
      str(p["loadout"]))

# 同一玩家重放：结果必须完全一致（没有随机赠技这回事了）
p2 = _player("hundian", 55)
p2["qq"] = p["qq"]
p2["learned"] = list(learned_before)
p2["loadout"] = list(loadout_before)
ha.auto_hunzu(p2)
check("同 qq 重放已领悟表仍一致", p2["learned"] == learned_before)
check("同 qq 重放四槽仍一致", p2["loadout"] == loadout_before)

# 幂等
p3 = _player("hundian", 55)
ha.auto_hunzu(p3)
snap = (p3["faction"], list(p3["learned"]), list(p3["loadout"]))
again = ha.auto_hunzu(p3)
check("第二次调用返回 False（幂等）", again is False)
check("第二次调用不改存档",
      (p3["faction"], p3["learned"], p3["loadout"]) == snap)

# 老档（无 learned）
p4 = _player("hundian", 55, learned=False)
ok4 = ha.auto_hunzu(p4)
check("老档（无 learned）不崩且晋升", ok4 is True and p4["faction"] == "hunzu")
check("老档不被写入 learned 列表", not isinstance(p4.get("learned"), list))

# 门槛常量对齐
check("HUNZU_AUTO_LV == sm.HUNZU_UNLOCK_LV",
      ha.HUNZU_AUTO_LV == sm.HUNZU_UNLOCK_LV,
      "%s vs %s" % (ha.HUNZU_AUTO_LV, sm.HUNZU_UNLOCK_LV))

# ---------------------------------------------------------------------------
# 4. 变异反证
# ---------------------------------------------------------------------------
print("\n== 4. 变异反证 ==")


def _mut_no_level() -> list:
    """去掉等级判断：lv1 魂殿也该被晋升 → 正例必须失败。"""
    src = ha.should_promote

    def bad(p):
        if not isinstance(p, dict):
            return False
        return str(p.get("faction") or "") == cfg.DEVOUR_SECT
    ha.should_promote = bad
    try:
        p = _player("hundian", 1)
        return [ha.auto_hunzu(p), p["faction"]]
    finally:
        ha.should_promote = src


r = _mut_no_level()
check("反例1 去掉等级判断必红", r[0] is True and r[1] == "hunzu", str(r))


def _mut_no_faction() -> list:
    """去掉宗门判断：任何宗门到 lv55 都被晋升 → 隔离用例必须失败。"""
    src = ha.should_promote

    def bad(p):
        if not isinstance(p, dict):
            return False
        try:
            return int(p.get("lv", 1)) >= HUNZU_AUTO_LV
        except (TypeError, ValueError):
            return False
    ha.should_promote = bad
    try:
        out = []
        for fid in ("xiaojia", "yunlanzong"):
            p = _player(fid, 55)
            out.append(ha.auto_hunzu(p) and p["faction"] == "hunzu")
        return out
    finally:
        ha.should_promote = src


HUNZU_AUTO_LV = ha.HUNZU_AUTO_LV
check("反例2 去掉宗门判断必红", all(_mut_no_faction()), "非魂殿也被吞并")


def _mut_repack_loadout() -> bool:
    """私自重配四槽（复刻旧版行为）：第 3 节「四槽一字未动」必须报红。"""
    src = ha.auto_hunzu

    def bad(p):
        if not ha.should_promote(p):
            return False
        p["faction"] = "hunzu"
        p["faction_name"] = fac.FACTIONS["hunzu"]["name"]
        p[ha.PROMOTED_FLAG] = 1
        names = [e["name"] for e in sk.catalog("hunzu")]
        p["loadout"] = names[:cfg.LOADOUT_SIZE]
        return True

    ha.auto_hunzu = bad
    try:
        p = _player("hundian", 55)
        before = list(p["loadout"])
        ha.auto_hunzu(p)
        return p["loadout"] != before
    finally:
        ha.auto_hunzu = src


check("反例3 私自重配四槽必红", _mut_repack_loadout(), "四槽未变，说明用例没咬住")

print("-" * 56)
print("魂族自动晋升级门禁：%d passed, %d failed" % (_PASS, _FAIL))
sys.exit(1 if _FAIL else 0)
