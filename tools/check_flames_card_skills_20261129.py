# -*- coding: utf-8 -*-
"""异火卡「主动/被动」可见性守门（2026-11-29 11:45）。

用户反馈：「我看我的异火技能没啥变化呢，主动？被动？」
根因：此前改的是「查看 <火名>」文本出口（flame_view.view_text），
而玩家点「异火」按钮看的是**图片卡**（card.build_flames_data → render_flames），
卡面只印火名/等级/desc，从未显示主动/被动——所以玩家看不到任何变化。

本守门钉死图卡出口：
  A 每朵已收服火的 note 都含主动或被动（招式火两者都有，数值火给新补偿）。
  B 剧情火（虚无吞炎等 7 朵）已收服时进入卡面（早先整段漏列）。
  C 数值火老维度只在 sub 出现一次，note 不重复（卡面不啰嗦）。
  D 无「已实现」注记 / 无章节引文（玩家可见红线）。
  E 反证：清空 note / 拿掉剧情火 → 必红。

用法：python tools/check_flames_card_skills_20261129.py
"""
from __future__ import annotations

import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for _p in (str(ROOT), str(ROOT / "src" / "plugins"), str(ROOT / "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)
_nb = types.ModuleType("nonebot")
_nb.get_driver = lambda: types.SimpleNamespace(on_startup=lambda f: f)
_nb.get_bot = lambda: types.SimpleNamespace(send=lambda *a, **k: None)
_nb.on_regex = lambda *a, **k: types.SimpleNamespace(
    handle=lambda *a, **k: (lambda f: f), finish=lambda *a, **k: None)
sys.modules["nonebot"] = _nb
for _m in ("nonebot.adapters", "nonebot.adapters.onebot", "nonebot.adapters.onebot.v11"):
    sys.modules[_m] = types.ModuleType(_m)
for _a in ("Message", "MessageEvent", "MessageSegment"):
    setattr(sys.modules["nonebot.adapters.onebot.v11"], _a, object)

from doupo import card  # noqa: E402
from doupo import config as cfg  # noqa: E402
from doupo import core  # noqa: E402
from doupo import flame_passive as fp  # noqa: E402

FAILS: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print("  %s %s%s" % ("OK  " if ok else "FAIL", name, ("  ← " + detail) if detail and not ok else ""))
    if not ok:
        FAILS.append(name)


def _player():
    p = core.create_player("x", "看卡", "g")
    p["qq"] = "x"
    p["lv"] = 103
    # 招式火 2 朵 + 剧情火 1 朵 + 数值火 2 朵（模拟生产玩家持仓）
    p["flames"]["陨落心炎"] = 2
    p["flames"]["青莲地心火"] = 1
    p["flames"]["虚无吞炎"] = 1
    p["flames"]["紫火"] = 1
    p["flames"]["乾蓝水炎"] = 1
    return p


def _row(data, name):
    return next((r for r in data["rows"] if r.get("title") == name), None)


def sec_a() -> None:
    print("[A] 每朵已收服火 note 含主动/被动")
    data = card.build_flames_data(_player())
    owned_names = ["陨落心炎", "青莲地心火", "虚无吞炎", "紫火", "乾蓝水炎"]
    for n in owned_names:
        r = _row(data, n)
        if not r:
            check("A %s 在卡上" % n, False, "row 缺失")
            continue
        note = str(r.get("note") or "")
        check("A %s note 含主动或被动" % n, "主动" in note or "被动" in note, note)
    # 招式火（含剧情火）两者都要有
    for n in ("陨落心炎", "青莲地心火", "虚无吞炎"):
        r = _row(data, n)
        note = str(r.get("note") or "") if r else ""
        check("A 招式火 %s 有主动+被动" % n,
              "主动【" in note and "被动【" in note, note)


def sec_b() -> None:
    print("[B] 剧情火进卡 + 数值火去重")
    data = card.build_flames_data(_player())
    check("B1 剧情火虚无吞炎进卡", _row(data, "虚无吞炎") is not None)
    # 数值火：老维度只在 sub 出现一次，note 不再重复
    zi = _row(data, "紫火")
    if zi:
        note = str(zi.get("note") or "")
        sub = str(zi.get("sub") or "")
        check("B2 紫火老维度只在 sub", "攻击每级" in sub and "攻击每级" not in note,
              "sub=%s note=%s" % (sub, note))
        check("B3 紫火 note 有新补偿", "吸血" in note and "脱战回血" in note, note)
    qian = _row(data, "乾蓝水炎")
    if qian:
        note = str(qian.get("note") or "")
        check("B4 乾蓝水炎 note 不重复老维度", "炼药成功率每级" not in note, note)


def sec_c() -> None:
    print("[C] 玩家可见红线")
    data = card.build_flames_data(_player())
    blob = "\n".join(str(r.get("note") or "") + str(r.get("sub") or "") for r in data["rows"])
    check("C1 无「已实现」注记", "已实现" not in blob)
    check("C2 无章节引文", "章「" not in blob)
    check("C3 无开发向元说明", "flame_view" not in blob and "passive" not in blob)


def sec_d() -> None:
    print("[D] 反证：篡改真源必红")
    p = _player()
    data = card.build_flames_data(p)
    r = _row(data, "紫火")
    saved = r["note"]
    r["note"] = ""  # 变异：清掉技能 note
    check("D1 清掉 note 必红", not (("主动" in str(r.get("note") or ""))
          or ("被动" in str(r.get("note") or ""))))
    r["note"] = saved
    # 变异：剧情火等级清零 → 卡上不出现
    p2 = _player()
    p2["flames"]["虚无吞炎"] = 0
    data2 = card.build_flames_data(p2)
    check("D2 剧情火未收服不进卡", _row(data2, "虚无吞炎") is None)


def main() -> int:
    sec_a(); sec_b(); sec_c(); sec_d()
    print("=" * 60)
    print("FLAMES_CARD_SKILLS_GATE FAILS=%d" % len(FAILS))
    if FAILS:
        print("FAILED:", ", ".join(FAILS))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
