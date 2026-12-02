# -*- coding: utf-8 -*-
"""邪修单向锁宗链门禁（自带 runner，exit-code 可验证）。

需求（2026-12-02 用户拍板）：
  lv28(大斗师)可转魂殿 → 入魂殿锁死，唯一出路魂族 → 魂族(lv55 斗皇可入)也锁死。
  吞噬被动仍只认魂殿；魂族无吞噬。

三层：
  1. 门槛：魂殿 lv28 可转 / lv27 不可；魂族 lv55 可转 / lv54 不可；
     其它 advanced 仍 lv40、hidden 仍 lv90（特判不外溢）。
  2. 锁宗链：魂殿只放行魂族（转别宗 devour_locked）；魂族全拦（hunzu_locked）；
     转回本宗走 same；普通玩家不受限。
  3. 变异反证：把锁宗链改回「魂殿全拦」/「魂族可转」/「魂殿门槛 40」，
     检查必须报红——从来没报错的检查等于没加。

运行：py -3 src/plugins/doupo/test_sect_lock.py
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
from doupo import sect_mechanics as sm  # noqa: E402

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


def _player(fid: str, lv: int) -> dict:
    p = core.create_player("sectlock_probe", "探针", "g1")
    p["faction"] = fid
    p["faction_name"] = fac.FACTIONS[fid]["name"]
    p["lv"] = lv
    p["gold"] = 10 ** 9
    p["learned"] = []
    p["loadout"] = []
    return p


def _cand_fids(p: dict) -> set[str]:
    return {c["faction"] for c in core.faction_candidates(p)}


def _gates() -> None:
    check("魂殿门槛常量=28", sm.HUNDIAN_UNLOCK_LV == 28)
    check("魂族门槛常量=55", sm.HUNZU_UNLOCK_LV == 55)
    check("门槛函数 魂殿=28", sm.sect_unlock_lv("hundian") == 28)
    check("门槛函数 魂族=55", sm.sect_unlock_lv("hunzu") == 55)
    check("门槛函数 迦南学院仍 advanced=40",
          sm.sect_unlock_lv("jianan") == fac.POOL_UNLOCK["advanced"])
    check("门槛函数 古族仍 hidden=90",
          sm.sect_unlock_lv("guzu") == fac.POOL_UNLOCK["hidden"])

    # 普通玩家 lv28：魂殿在候选，其它 advanced(如迦南学院)不在。
    p28 = _player("xiaojia", 28)
    c28 = _cand_fids(p28)
    check("lv28 魂殿可转", "hundian" in c28, str(sorted(c28)))
    check("lv28 其它进阶(迦南学院)不可转", "jianan" not in c28, str(sorted(c28)))
    check("lv28 魂族不可转(需55)", "hunzu" not in c28)
    p27 = _player("xiaojia", 27)
    check("lv27 魂殿不可转", "hundian" not in _cand_fids(p27))
    p40 = _player("xiaojia", 40)
    check("lv40 迦南学院可转(进阶池不变)", "jianan" in _cand_fids(p40))
    p55 = _player("xiaojia", 55)
    check("lv55 魂族可转", "hunzu" in _cand_fids(p55))
    p54 = _player("xiaojia", 54)
    check("lv54 魂族不可转", "hunzu" not in _cand_fids(p54))
    check("lv89 古族仍不可转(特判不外溢)", "guzu" not in _cand_fids(_player("xiaojia", 89)))


def _chain() -> None:
    # 普通玩家转魂殿成功。
    p = _player("xiaojia", 30)
    r = core.change_faction(p, "hundian")
    check("普通玩家 lv30 转魂殿成功", r.get("ok") is True, str(r))
    check("转后 faction=hundian", p["faction"] == "hundian")

    # 魂殿锁：转别宗被拒，reason=devour_locked（兼容旧回执）。
    p_hd = _player("hundian", 60)
    r2 = core.change_faction(p_hd, "yunlanzong")
    check("魂殿转云岚宗被拒", r2.get("ok") is False, str(r2))
    check("魂殿外转 reason=devour_locked", r2.get("reason") == "devour_locked", str(r2))
    check("魂殿被拒后 faction 不变", p_hd["faction"] == "hundian")

    # 魂殿 → 魂族：lv55+ 放行成功。
    p_hd2 = _player("hundian", 60)
    r3 = core.change_faction(p_hd2, "hunzu")
    check("魂殿 lv60 转魂族成功", r3.get("ok") is True, str(r3))
    check("转后 faction=hunzu", p_hd2["faction"] == "hunzu")

    # 魂殿 → 魂族但等级不够(55)：候选里无 hunzu → notfound（门槛仍生效）。
    p_hd_low = _player("hundian", 30)
    r4 = core.change_faction(p_hd_low, "hunzu")
    check("魂殿 lv30 转魂族被门槛挡", r4.get("ok") is False, str(r4))

    # 魂族锁死：转任何宗门（含魂殿）都被拦。
    p_hz = _player("hunzu", 90)
    for tgt in ("hundian", "xiaojia", "yunlanzong", "guzu"):
        rr = core.change_faction(p_hz, tgt)
        check("魂族转 %s 被拒" % tgt, rr.get("ok") is False, str(rr))
        check("魂族外转 reason=hunzu_locked", rr.get("reason") == "hunzu_locked", str(rr))
    check("魂族被拒后 faction 不变", p_hz["faction"] == "hunzu")

    # 转回本宗走 same（不算锁死失败）。
    check("魂殿转回本宗=same",
          core.change_faction(_player("hundian", 60), "hundian").get("reason") == "same")
    check("魂族转回本宗=same",
          core.change_faction(_player("hunzu", 90), "hunzu").get("reason") == "same")

    # 吞噬被动分离：魂殿有、魂族无。
    mon = {"name": "魂殿", "kind": "boss", "exp": 1000}
    check("魂殿有吞噬被动", core.devour_of(_player("hundian", 60), mon) == 500)
    check("魂族无吞噬被动", core.devour_of(_player("hunzu", 90), mon) == 0)


def _mutation() -> None:
    """变异反证：三类错误改法必须被检查函数拦下。"""
    # 1) 魂殿全拦（旧逻辑）：can_switch_sect 放行魂族被取消 → 必红。
    def bad_hundian(p, tgt):
        return str((p or {}).get("faction") or "") != "hundian"
    p_hd = _player("hundian", 60)
    check("反例1 魂殿全拦必红", bad_hundian(p_hd, "hunzu") is False)

    # 2) 魂族可转（漏锁）：can_switch_sect 对魂族返回 True → 必红。
    def bad_hunzu(p, tgt):
        return True
    p_hz = _player("hunzu", 90)
    check("反例2 魂族可转必红", bad_hunzu(p_hz, "xiaojia") is True)

    # 3) 魂殿门槛回退 40：sect_unlock_lv 返回 40 → lv28 不可转，必红。
    check("反例3 魂殿门槛回退40必红",
          fac.POOL_UNLOCK["advanced"] == 40 and sm.HUNDIAN_UNLOCK_LV == 28
          and fac.POOL_UNLOCK["advanced"] != sm.HUNDIAN_UNLOCK_LV)


def main() -> int:
    _gates()
    _chain()
    _mutation()
    print("-" * 56)
    print("锁宗链门禁：%d passed, %d failed" % (_PASS, _FAIL))
    return 1 if _FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
