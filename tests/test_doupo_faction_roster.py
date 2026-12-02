# -*- coding: utf-8 -*-
"""宗门斗技名录（「宗门斗技」卡 / 纯文本）取数与统计门禁。

两个 2026-12-02 用户报的问题：
  1. 「原著里云韵前期使用的斗技没有被记载」—— 云岚宗池里查不到
     ``裂风旋舞``（132 章）与 ``风絮残影``（222 章），因为图鉴只把它们挂在花宗；
  2. 「末尾的异火，这不属于云岚宗宗门斗技吧」—— 异火技被并进宗门池，卡片末尾
     多出两门，且副标题「共 22 门 · 本宗 16 / 通用 4」22 ≠ 20。

本文件把三条不变量钉死：
  A. 宗门池 = 本宗 + 通用，**不含异火技**；总门数 == 本宗 + 通用；
  B. 宗主/少宗主在原著里用过的技，必须能在本宗池里查到（云韵 云岚宗案例）；
  C. 异火技必须带 ``origin="异火"``，否则「学习」等所有 origin 过滤失效。

运行：python tests/test_doupo_faction_roster.py
"""
from __future__ import annotations

import os
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
for _p in (REPO, os.path.join(REPO, "src", "plugins")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

_nb = types.ModuleType("nonebot")
_nb.get_driver = lambda: types.SimpleNamespace(on_startup=lambda f: f)

_m = types.SimpleNamespace()
_m.handle = lambda *a, **k: (lambda f: f)
_m.finish = lambda *a, **k: None
_nb.on_regex = lambda *a, **k: _m
sys.modules["nonebot"] = _nb
sys.modules["nonebot.adapters"] = types.ModuleType("nonebot.adapters")
sys.modules["nonebot.adapters.onebot"] = types.ModuleType("nonebot.adapters.onebot")
_v11 = types.ModuleType("nonebot.adapters.onebot.v11")
_v11.MessageEvent = object
_v11.Message = object
_v11.MessageSegment = types.SimpleNamespace(text=lambda *a, **k: None,
                                           image=lambda *a, **k: None)
sys.modules["nonebot.adapters.onebot.v11"] = _v11

from doupo import card, core, flame_skills as fs, skills as sk  # noqa: E402
from doupo import skill_view as sv  # noqa: E402

#: 云岚宗原著斗技全集（章号/原句见 tools/canon_ledger.json，那条才是真源）。
#: 2026-12-02 第二轮补的 7 门全部是「按场景统计」漏掉的：云韵在魔兽山脉叫
#: 「神秘女人」、在沙漠叫「黑袍人」，那几段正文没有「云岚宗」三个字。
YUNLAN_CANON = {
    "青木剑诀": "玄阶低 · 5 章，葛叶当众亮功",
    "爆步": "玄阶中 · 143 章，云芝所留卷轴",
    "玄岩盾": "玄阶中 · 340 章，云棱结印",
    "风火木壁": "玄阶高 · 345 章，三长老三角合击",
    "风灵分形剑": "玄阶中 · 335 章，纳兰嫣然",
    "飞絮": "玄阶低 · 336 章，「云岚宗的飞絮身法斗技」",
    "大悲撕风手": "地阶低 · 613 章，云山",
    "风刹湮罡": "地阶低 · 615 章，云山",
    "风壁": "地阶低 · 353 章，云山",
    "万风缠缚": "地阶低 · 353 章，云山",
    "残影": "地阶中 · 364 章，云山分身",
    "大风手印": "地阶低 · 364 章，云山",
    "风之极·陨杀": "地阶高 · 132 章，云韵",
    "风之极·落日耀": "地阶高 · 330 章，纳兰嫣然",
    "裂风旋舞": "地阶低 · 132 章，云韵（原著「旋」不是「炫」）",
    "风絮残影": "地阶低 · 222 章，云韵",
    "风推势": "玄阶高 · 132 章，云韵（正文称「神秘女人」）",
    "风旋壁": "地阶低 · 222 章，云韵（正文称「黑袍人」）",
    "四方风壁": "地阶中 · 222 章，云韵",
    "风回大地": "地阶中 · 220 章，云韵（此时仍是云岚宗宗主）",
    "千风罡": "玄阶高 · 299/337 章，纳兰嫣然",
    "重岩壁": "玄阶高 · 341 章，云棱",
    "风缚": "玄阶高 · 345 章，云岚宗白袍长老",
}
#: 游戏自设（原著无载），与上面分开放，避免把自设混进「原著齐全」的判据。
YUNLAN_SELFMADE = {"天道神雷剑诀", "万剑归宗"}


def _player(lv: int = 60, flames: bool = False) -> dict:
    p = core.create_player("roster-probe", "探针", "g1")
    p["faction"] = "yunlanzong"
    p["faction_name"] = "云岚宗"
    p["lv"] = lv
    p["gold"] = 10 ** 9
    if flames:
        p["flames"] = {n: 1 for n in fs.FLAME_SKILLS}
    return p


def test_canon_skills_present():
    """云韵早期原著斗技必须都在云岚宗池里。"""
    names = {e["name"] for e in sv.faction_pool(_player())}
    missing = [n for n in YUNLAN_CANON if n not in names]
    assert not missing, "云岚宗池缺原著斗技：%s" % [
        "%s（%s）" % (n, YUNLAN_CANON[n]) for n in missing]


def test_pool_excludes_flames():
    """宗门池不许有异火技；且异火技确实在 players 技能目录里（不是被删了）。"""
    p = _player(flames=True)
    have = {e["name"] for e in fs.entries_for(p)}
    assert have, "探针没拿到任何异火技，用例空跑"
    pool = {e["name"] for e in sv.faction_pool(p)}
    leaked = sorted(pool & have)
    assert not leaked, "宗门池混进异火技：%s" % leaked
    full = {e["name"] for e in core.skill_pool(p)}
    assert have <= full, "异火技从上阵/详情用的池子里丢了：%s" % sorted(have - full)


def test_roster_counts_add_up():
    """「宗门斗技」卡：总门数 == 本宗 + 通用，且 == 实际行数。"""
    d = card.build_roster_data(_player(flames=True))
    rows = d["rows"]
    own = sum(1 for e in sv.faction_pool(_player(flames=True))
              if e.get("origin") == "本宗")
    common = sum(1 for e in sv.faction_pool(_player(flames=True))
                 if e.get("origin") == "通用")
    sub = d["subtitle"]
    assert "共 %d 门" % len(rows) in sub, "行数 %d 与副标题不符：%s" % (len(rows), sub)
    assert "本宗 %d / 通用 %d" % (own, common) in sub, \
        "本宗/通用与池子不符（%d/%d）：%s" % (own, common, sub)
    assert own + common == len(rows), \
        "总门数 %d ≠ 本宗 %d + 通用 %d（中间差了异火技）" % (len(rows), own, common)


def test_roster_has_no_flame_rows():
    """卡面行里不许出现异火技（连「异火技〔X〕」的副行也不许）。"""
    d = card.build_roster_data(_player(flames=True))
    bad = [r["title"] for r in d["rows"]
           if str(r.get("sub") or "").startswith("异火技〔")]
    assert not bad, "宗门斗技卡仍列异火技：%s" % bad


def test_faction_card_stats_add_up():
    """宗门卡五阶门数之和必须等于「斗技总数」（异火技曾让两者对不上）。"""
    d = card.build_faction_data(_player(flames=True))
    total = d["total_skills"]
    s = sum(d["tier_counts"].values())
    assert s == total, "宗门卡：五阶合计 %d ≠ 总数 %d" % (s, total)


def test_my_skills_subtitle_counts_flames():
    """「我的斗技」副标题：本/他/通/异 加起来必须等于「已领悟」数。"""
    p = _player(flames=True)
    p["learned"] = [e["name"] for e in core.equippable_entries(p)][:3]
    d = card.build_learned_data(p)
    sub = d["subtitle"]
    learned = core.learned_skill_pool(p)
    assert "已领悟 %d" % len(learned) in sub, sub
    n = {k: sum(1 for e in learned if e.get("origin") == k)
         for k in ("本宗", "他宗", "通用", "异火")}
    assert sum(n.values()) == len(learned), \
        "分桶合计 %d ≠ 已领悟 %d（%s）" % (sum(n.values()), len(learned), n)
    if n["异火"]:
        assert "异%d" % n["异火"] in sub, "有异火技却在副标题漏计：%s" % sub


def test_learn_flame_skill_rejected():
    """「学习 <异火技名>」必须拒绝：异火技收服即会，不占领悟名额。"""
    p = _player(flames=True)
    name = next(iter(fs.entries_for(p)))["name"]
    res = core.learn_named(p, name)
    assert not res.get("ok"), "异火技竟能被「学习」领悟：%s" % res
    assert res.get("reason") == "noskill", "拒绝理由不对：%s" % res


def test_flame_entries_carry_origin():
    """每条异火技都必须带 origin=异火 / faction=异火。"""
    p = _player(flames=True)
    bad = [(e["name"], e.get("origin"), e.get("faction"))
           for e in fs.entries_for(p)
           if e.get("origin") != "异火" or e.get("faction") != "异火"]
    assert not bad, "异火技缺 origin/faction 标记：%s" % bad


def test_ledger_entries_all_in_pool():
    """原著呼名台账里每条「甲宗的人喊的」，甲的池里就必须有这门。

    这是「按施术者归属」的可执行表述 —— 台账是真源，池子是结论，两者脱节就红。
    """
    missing = _ledger_missing()
    assert not missing, "台账里有、宗门池里没有：%s" % missing


def test_pool_counts_locked():
    """云岚宗 = 原著 23 门 + 游戏自设 2 门；池子再加 4 门通用。

    数字锁死是为了让「又漏了几门」或「悄悄多塞几门」都必须显式改这里有据的数字。
    """
    p = _player()
    own = [e for e in sv.faction_pool(p) if e.get("origin") == "本宗"]
    common = [e for e in sv.faction_pool(p) if e.get("origin") == "通用"]
    names = {e["name"] for e in own}
    assert YUNLAN_SELFMADE <= names, "自设技掉了：%s" % (YUNLAN_SELFMADE - names)
    assert len(own) == len(YUNLAN_CANON) + len(YUNLAN_SELFMADE), (
        "云岚宗本宗 %d 门 ≠ 原著 %d + 自设 %d"
        % (len(own), len(YUNLAN_CANON), len(YUNLAN_SELFMADE)))
    assert len(common) == 4, "通用池应为 4 门，实为 %d" % len(common)


# ---------------------------------------------------------------------------
# 变异反证：把错放回去，上面的断言必须红（用例自己跑一遍证明不是空转）。
# ---------------------------------------------------------------------------
def _mut_pool_back() -> bool:
    """撤掉 faction_pool 过滤（回到旧的 skill_pool）→「池里无异火」必须失败。"""
    saved = sv.faction_pool
    sv.faction_pool = core.skill_pool
    try:
        p = _player(flames=True)
        have = {e["name"] for e in fs.entries_for(p)}
        return bool({e["name"] for e in sv.faction_pool(p)} & have)
    finally:
        sv.faction_pool = saved


def _mut_drop_canon() -> bool:
    """把裂风旋舞从云岚宗池里摘掉 →「原著斗技齐全」必须失败。"""
    from doupo import skill_book as book
    saved = list(book.FACTION_SKILLS["yunlanzong"])
    book.FACTION_SKILLS["yunlanzong"] = [n for n in saved if n != "裂风旋舞"]
    try:
        names = {e["name"] for e in sv.faction_pool(_player())}
        return "裂风旋舞" not in names
    finally:
        book.FACTION_SKILLS["yunlanzong"] = saved


def _mut_strip_origin() -> bool:
    """抹掉异火技的 origin →「学习」过滤会失效，必须能被检出。"""
    saved = fs.entries_for

    def _no_origin(p):
        return [{k: v for k, v in e.items() if k != "origin"} for e in saved(p)]
    fs.entries_for = _no_origin
    try:
        p = _player(flames=True)
        bad = [e["name"] for e in fs.entries_for(p) if e.get("origin") != "异火"]
        return bool(bad)
    finally:
        fs.entries_for = saved


def _ledger_missing() -> list[str]:
    import json
    led = os.path.join(REPO, "tools", "canon_ledger.json")
    entries = json.load(open(led, encoding="utf-8")).get("entries") or []
    out = []
    for e in entries:
        if str(e.get("faction")) != "yunlanzong":
            continue
        p = _player()
        names = {x["name"] for x in sv.faction_pool(p)}
        if e.get("skill") not in names:
            out.append(e.get("skill"))
    return out


def _mut_drop_new_canon() -> bool:
    """把风推势从云岚宗池里摘掉 → 台账用例必须红（本次真案）。"""
    from doupo import skill_book as book
    saved = list(book.FACTION_SKILLS["yunlanzong"])
    book.FACTION_SKILLS["yunlanzong"] = [n for n in saved if n != "风推势"]
    try:
        return "风推势" in _ledger_missing()
    finally:
        book.FACTION_SKILLS["yunlanzong"] = saved


def test_mutations_bite():
    assert _mut_pool_back(), "变异1 没生效：撤掉过滤后仍查不到异火技"
    assert _mut_drop_canon(), "变异2 没生效：摘掉裂风旋舞后仍在池里"
    assert _mut_strip_origin(), "变异3 没生效：抹掉 origin 后仍标着异火"
    assert _mut_drop_new_canon(), "变异4 没生效：摘掉风推势后台账仍说齐全"


TESTS = [test_canon_skills_present, test_pool_excludes_flames,
         test_roster_counts_add_up, test_roster_has_no_flame_rows,
         test_faction_card_stats_add_up, test_my_skills_subtitle_counts_flames,
         test_learn_flame_skill_rejected, test_flame_entries_carry_origin,
         test_ledger_entries_all_in_pool, test_pool_counts_locked,
         test_mutations_bite]

if __name__ == "__main__":
    ok = 0
    for fn in TESTS:
        try:
            fn()
            ok += 1
            print("PASS", fn.__name__)
        except Exception as e:  # noqa: BLE001
            print("FAIL", fn.__name__, type(e).__name__, str(e)[:300])
    print("\n%d/%d passed" % (ok, len(TESTS)))
    sys.exit(0 if ok == len(TESTS) else 1)
