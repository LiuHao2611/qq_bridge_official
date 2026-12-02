# -*- coding: utf-8 -*-
"""魂殿 / 魂族 斗技强化门禁（自带 runner，exit-code 可验证）。

需求（2026-12-02 用户三次校正）：
  「别搞这些不属于魂殿和魂族的斗技，只加强魂殿和魂族的斗技」。
  → 只有 `entry["faction"]` 是 hundian / hunzu 的斗技吃系数（1.25 / 1.50），
    其它 23 派、通用技、异火技、无宗门兜底技一律 ×1.00，与改造前逐字节一致。

四层：
  1. 系数表：**只允许 2 个键**，且魂族 > 魂殿；
  2. 范围：遍历全部宗门 id + 通用 + 异火 + 空串，系数 != 1.0 的只能是那两家；
  3. 接线：`skills.skill_mult` 真的按「技的归属宗门」加成（不是玩家当前宗门），
     并对全量技能表逐条断言「非目标宗门倍率不变」；
  4. 变异反证：加第三个宗门 / 把魂族压到低于魂殿 / 让系数恒 1 —— 必须报红。

运行：py -3 src/plugins/doupo/test_skill_power.py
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
from doupo import config as cfg, skills as sk, skill_power as pw  # noqa: E402
from doupo import factions as fac, core  # noqa: E402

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


def _e(fid: str, dmg: float = 1.4, tier: str = "高阶") -> dict:
    return {"name": "探针", "faction": fid, "dmg": dmg, "tier": tier}


# ---------------------------------------------------------------------------
# 1. 系数表形态
# ---------------------------------------------------------------------------
print("== 1. 系数表形态 ==")
keys = set(pw.FACTION_MUL)
check("系数表恰好 2 个键 %s" % sorted(keys), keys == {cfg.DEVOUR_SECT, "hunzu"}, str(sorted(keys)))
check("魂殿系数 = 1.25", pw.FACTION_MUL[cfg.DEVOUR_SECT] == 1.25, str(pw.FACTION_MUL))
check("魂族系数 = 1.50", pw.FACTION_MUL["hunzu"] == 1.50, str(pw.FACTION_MUL))
check("魂族 > 魂殿（原著：魂族是本体，魂殿是外围据点）",
      pw.FACTION_MUL["hunzu"] > pw.FACTION_MUL[cfg.DEVOUR_SECT])
check("都要真的加强（> 1.00）", all(v > 1.0 for v in pw.FACTION_MUL.values()))
check("幅度克制（< 2.0，否则会击穿几回合打完的设计值）",
      all(v < 2.0 for v in pw.FACTION_MUL.values()), str(pw.FACTION_MUL))

# ---------------------------------------------------------------------------
# 2. 范围：不许扩散到别家
# ---------------------------------------------------------------------------
print("\n== 2. 范围 ==")
all_fids = sorted(fac.FACTIONS)
leaked = [f for f in all_fids
          if pw.faction_mult(f) != 1.0 and f not in (cfg.DEVOUR_SECT, "hunzu")]
check("全部 %d 个宗门里只有魂殿/魂族吃系数" % len(all_fids), not leaked, str(leaked))

for special in ("通用", "异火", "", None, "some_unknown_fid"):
    got = pw.faction_mult(special)
    check("faction_mult(%r) == 1.00" % (special,), got == 1.00, str(got))

check("25 派里吃系数的恰好 2 家",
      sum(1 for f in all_fids if pw.boosted(f)) == 2,
      str([f for f in all_fids if pw.boosted(f)]))
check("is_target 只认这两家",
      all(pw.is_target(f) == (f in (cfg.DEVOUR_SECT, "hunzu")) for f in all_fids))

# ---------------------------------------------------------------------------
# 3. 接线：按「技的归属」加成，不是「玩家当前宗门」
# ---------------------------------------------------------------------------
print("\n== 3. 接线 ==")
base = 1.4 * (1 + 0.2 * 4)          # dmg 1.4 @ Lv5，不含系数
m_hundian = sk.skill_mult(_e(cfg.DEVOUR_SECT), 5)
m_hunzu = sk.skill_mult(_e("hunzu"), 5)
m_other = sk.skill_mult(_e("xiaojia"), 5)
m_common = sk.skill_mult(_e("通用"), 5)
m_empty = sk.skill_mult(_e(""), 5)

check("魂殿技 = 基础 × 1.25", abs(m_hundian - base * 1.25) < 1e-9,
      "%.4f vs %.4f" % (m_hundian, base * 1.25))
check("魂族技 = 基础 × 1.50", abs(m_hunzu - base * 1.50) < 1e-9,
      "%.4f vs %.4f" % (m_hunzu, base * 1.50))
check("魂族技 > 魂殿技", m_hunzu > m_hundian)
check("其它宗门技 = 基础（逐字节不变）", abs(m_other - base) < 1e-9,
      "%.4f vs %.4f" % (m_other, base))
check("通用技 = 基础（不吃）", abs(m_common - base) < 1e-9, "%.4f" % m_common)
check("兜底技（faction 空）= 基础（不吃）", abs(m_empty - base) < 1e-9, "%.4f" % m_empty)

# 归属：魂殿玩家学过的萧家技不能被算成魂殿技
p = core.create_player("sect_boost", "探针", "g1")
p["lv"] = 60
p["faction"] = cfg.DEVOUR_SECT
p["faction_name"] = fac.FACTIONS[cfg.DEVOUR_SECT]["name"]
xiaojia_skill = next(iter(sk.catalog("xiaojia")), None)
if xiaojia_skill:
    p["learned"] = [xiaojia_skill["name"]]
    p["loadout"] = [xiaojia_skill["name"]]
    hit = next((e for e in sk.learned_entries(p) if e["name"] == xiaojia_skill["name"]), None)
    check("魂殿玩家名下的萧家技 faction 仍是 xiaojia（不被冒领）",
          hit is not None and hit["faction"] == "xiaojia", str(hit and hit["faction"]))
    check("该技倍率不吃魂殿系数",
          hit is not None and abs(sk.skill_mult(hit, 5) - float(hit["dmg"]) * 1.8) < 1e-9,
          str(hit and sk.skill_mult(hit, 5)))

hd = next((e for e in sk.catalog(cfg.DEVOUR_SECT) if e["faction"] == cfg.DEVOUR_SECT), None)
check("魂殿本宗技确实吃 1.25",
      hd is not None and abs(sk.skill_mult(hd, 1) - float(hd["dmg"]) * 1.25) < 1e-9,
      str(hd and sk.skill_mult(hd, 1)))
hz = next((e for e in sk.catalog("hunzu") if e["faction"] == "hunzu"), None)
check("魂族本宗技确实吃 1.50",
      hz is not None and abs(sk.skill_mult(hz, 1) - float(hd and hd["dmg"]) * 1.5) < 1e-9
      or (hz is not None and abs(sk.skill_mult(hz, 1) - float(hz["dmg"]) * 1.50) < 1e-9),
      str(hz and sk.skill_mult(hz, 1)))

# 全量扫描：非这两家的条目，倍率必须与「不含系数」逐条一致
diff = []
for name, rec in sk.book.SKILL_BOOK.items():
    owner = None
    for f, names in sk.book.FACTION_SKILLS.items():
        if name in names:
            owner = f
            break
    if owner in (cfg.DEVOUR_SECT, "hunzu"):
        continue
    for lv in (1, 3, 8):
        want = rec["dmg"] / 100.0 * (1 + 0.2 * (lv - 1))
        got = sk.skill_mult({"name": name, "faction": owner or "通用",
                             "dmg": rec["dmg"] / 100.0}, lv)
        if abs(got - want) > 1e-9:
            diff.append((name, owner, lv, round(got, 6), round(want, 6)))
check("非魂殿/魂族的 %d 条技倍率逐条不变" % len(sk.book.SKILL_BOOK), not diff, str(diff[:3]))

# ---------------------------------------------------------------------------
# 4. 变异反证
# ---------------------------------------------------------------------------
print("\n== 4. 变异反证 ==")


def _mut_third() -> list:
    """给第三个宗门加系数 → 「只有 2 家」必须失败。"""
    src = dict(pw.FACTION_MUL)
    try:
        pw.FACTION_MUL["xiaojia"] = 1.2
        return [f for f in all_fids if pw.faction_mult(f) != 1.0]
    finally:
        pw.FACTION_MUL.clear()
        pw.FACTION_MUL.update(src)


r = _mut_third()
check("反例1 加第三个宗门必红", len(r) > 2, str(r))


def _mut_order() -> bool:
    """把魂族压到低于魂殿 → 「魂族 > 魂殿」必须失败。"""
    src = dict(pw.FACTION_MUL)
    try:
        pw.FACTION_MUL["hunzu"] = 1.10
        return pw.FACTION_MUL["hunzu"] > pw.FACTION_MUL[cfg.DEVOUR_SECT]
    finally:
        pw.FACTION_MUL.clear()
        pw.FACTION_MUL.update(src)


check("反例2 魂族压到低于魂殿必红", _mut_order() is False, str(_mut_order()))


def _mut_no_boost() -> float:
    """让系数恒 1 → 「魂族技 > 基础」必须失败。"""
    src = dict(pw.FACTION_MUL)
    try:
        pw.FACTION_MUL.clear()
        return sk.skill_mult(_e("hunzu"), 5)
    finally:
        pw.FACTION_MUL.clear()
        pw.FACTION_MUL.update(src)


check("反例3 系数恒 1 必红", abs(_mut_no_boost() - base) < 1e-9, "%.4f" % _mut_no_boost())

print("-" * 56)
print("魂殿/魂族斗技强化门禁：%d passed, %d failed" % (_PASS, _FAIL))
sys.exit(1 if _FAIL else 0)
