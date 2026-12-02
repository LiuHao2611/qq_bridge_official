# -*- coding: utf-8 -*-
"""斗之气无技 / 斗者授技逻辑门禁（2026-12-02 原著修订，零依赖 exit-code）。

覆盖：
  1. 入道（斗之气一段）learned/loadout 皆空，随机宗门仍分配且稳定；
  2. can_learn_skill：斗之气 lv1-9 False，斗者 lv10+ True；
  3. insight / learn_named 在斗之气一律 reason=dou_zhi，不扣金币不学成；
  4. 突破成斗者(lv9→10)经 level_up 赐 1 门低阶技并上阵，幂等不重复；
  5. 战斗无技路径不崩（_pick_skill 返回 None → 普攻兜底）。

运行：python src/plugins/doupo/test_douzhe_gate.py   # exit 0 = 全绿
"""
from __future__ import annotations

import os
import sys
import tempfile
import types

PLUGINS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO_ROOT = os.path.dirname(os.path.dirname(PLUGINS_DIR))
for _p in (REPO_ROOT, PLUGINS_DIR):
    if _p not in sys.path:
        sys.path.insert(0, _p)
os.environ.setdefault("DOUPO_DATA_PATH",
                      os.path.join(tempfile.mkdtemp(prefix="doupo_dz_"), "doupo.json"))


def _stub_nonebot():
    nb = types.ModuleType("nonebot")

    def on_regex(*a, **k):
        m = types.SimpleNamespace()
        m.handle = lambda *a, **k: (lambda f: f)
        m.finish = lambda *a, **k: None
        return m

    nb.on_regex = on_regex
    nb.get_driver = lambda: types.SimpleNamespace(on_startup=lambda f: f)
    sys.modules["nonebot"] = nb
    for name in ("nonebot.adapters", "nonebot.adapters.onebot",
                 "nonebot.adapters.onebot.v11"):
        sys.modules[name] = types.ModuleType(name)
    v11 = sys.modules["nonebot.adapters.onebot.v11"]
    v11.MessageEvent = object
    v11.MessageSegment = object
    v11.Message = object


_stub_nonebot()

from doupo import core, douzhe_gate as dg, skills as sk  # noqa: E402

_PASSED = 0
_FAILED = 0


def check(name, cond, detail=""):
    global _PASSED, _FAILED
    if cond:
        _PASSED += 1
        print("PASS  %s" % name)
    else:
        _FAILED += 1
        print("FAIL  %s  ->  %s" % (name, detail))


def test_enter_no_skill():
    for qq in ("9001", "777", "778", "10001"):
        p = core.create_player(qq, "测试", "g1")
        check("入道无斗技(%s)" % qq, (p.get("learned") or []) == [], str(p.get("learned")))
        check("入道空上阵(%s)" % qq, (p.get("loadout") or []) == [], str(p.get("loadout")))
        check("入道仍随机分宗(%s)" % qq, bool(p.get("faction_name")), str(p.get("faction")))
    a = core.create_player("stable-sect", "甲", "g1")
    b = core.create_player("stable-sect", "甲", "g1")
    check("宗门按 qq 稳定", a["faction"] == b["faction"],
          f"{a.get('faction')} vs {b.get('faction')}")


def test_can_learn_gate():
    for lv in range(1, 10):
        p = {"lv": lv}
        check("斗之气不可学技(lv%d)" % lv, dg.can_learn_skill(p) is False)
    for lv in (10, 11, 18, 40):
        p = {"lv": lv}
        check("斗者可学技(lv%d)" % lv, dg.can_learn_skill(p) is True)


def test_insight_gate():
    p = core.create_player("dz-poor", "穷", "g1")   # lv1 斗之气
    p["gold"] = 100000
    r = core.insight(p, rng=lambda: 0.0)
    check("斗之气 insight 拒绝", r.get("ok") is False and r.get("reason") == "dou_zhi", str(r))
    check("拒绝不扣金币", p["gold"] == 100000, str(p["gold"]))
    check("拒绝不学成", (p.get("learned") or []) == [], str(p.get("learned")))
    r2 = core.learn_named(p, "八极崩")
    check("斗之气 learn_named 拒绝",
          r2.get("ok") is False and r2.get("reason") == "dou_zhi", str(r2))


def test_douzhe_grant():
    p = core.create_player("dz-grant", "破境", "g1")
    p["lv"] = 9
    p["exp"] = 10 ** 9     # 经验充足，level_up 必成
    check("破境前无技", (p.get("learned") or []) == [])
    res = core.level_up(p)
    check("level_up 成功", res.get("ok") is True, str(res))
    check("lv9→10 成斗者", p["lv"] == 10, str(p["lv"]))
    got = p.get("learned") or []
    check("斗者赐 1 门技", len(got) == 1, str(got))
    check("首技已上阵", (p.get("loadout") or [])[:1] == got, str(p.get("loadout")))
    check("返回值带 first_skill", res.get("first_skill") == got[0], str(res))
    tier = next((e["tier"] for e in sk.catalog(p["faction"]) if e["name"] == got[0]), None)
    check("首技是普通阶", tier == "普通", f"{got[0]} tier={tier}")
    # 幂等：再调一次不覆盖
    before = list(p["learned"])
    again = dg.grant_douzhe_skill(p)
    check("重复授予 no-op", again == "" and p["learned"] == before, str(p["learned"]))


def test_no_skill_battle_safe():
    p = core.create_player("dz-fight", "徒手", "g1")
    entry, cost = core._pick_skill(p, mp=100, rng=lambda: 0.5)
    check("无技选招返回 None", entry is None and cost == 0, str((entry, cost)))
    # _hit 用普攻兜底不崩
    hit = core._hit(p, 10, None, rng=lambda: 0.5)
    check("无技普攻兜底出伤害", isinstance(hit, dict) and hit.get("dmg", 0) >= 0, str(hit)[:120])


def main() -> int:
    test_enter_no_skill()
    test_can_learn_gate()
    test_insight_gate()
    test_douzhe_grant()
    test_no_skill_battle_safe()
    print("=" * 56)
    print("斗之气/斗者逻辑门禁：%d passed, %d failed" % (_PASSED, _FAILED))
    return 1 if _FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
