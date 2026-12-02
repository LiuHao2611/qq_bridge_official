# -*- coding: utf-8 -*-
"""斗技三阶 · 四槽上阵 · 战斗/掠夺 骨架验收（零依赖、exit-code 可验证）。

运行：
    python src/plugins/doupo/test_skills_module.py
"""
from __future__ import annotations

import os
import sys
import types

PLUGINS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO_ROOT = os.path.dirname(os.path.dirname(PLUGINS_DIR))
for _p in (REPO_ROOT, PLUGINS_DIR):
    if _p not in sys.path:
        sys.path.insert(0, _p)

os.environ["DOUPO_CHANCE_RATE"] = "0"


def _stub_nonebot():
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
    v11.MessageSegment = types.SimpleNamespace(text=lambda *a, **k: None,
                                               image=lambda *a, **k: None)
    sys.modules["nonebot.adapters.onebot.v11"] = v11


_stub_nonebot()
from doupo import core, config as cfg, factions as fac, skills as sk  # noqa: E402


# ---------------------------------------------------------------------------
# 1. 入道分宗 + 四槽
# ---------------------------------------------------------------------------
def test_create_player_assigns_faction_and_loadout():
    p = core.create_player("9001", "甲", "g1")
    assert p.get("faction") in fac.FACTIONS, "入道未分配宗门"
    lo = p.get("loadout")
    assert isinstance(lo, list) and 1 <= len(lo) <= cfg.LOADOUT_SIZE, "四槽数量非法"
    unlocked = {e["name"] for e in core.skill_pool(p) if e["unlocked"]}
    assert all(n in unlocked for n in lo), "四槽含未解锁/非本宗技能"


def test_faction_is_stable_per_player():
    a = core.create_player("777", "乙", "g1")
    b = core.create_player("777", "乙", "g1")
    assert a["faction"] == b["faction"], "同一玩家两次入道应分到同一宗门（不可重掷）"
    c = core.create_player("778", "丙", "g1")
    assert c["faction"] in fac.FACTIONS


def test_every_faction_has_learnable_at_its_unlock_level():
    """每个宗门在「它自己进池的等级」必须至少有一门可学斗技。

    不能统一用 1 级判定：风雷阁 / 太虚古龙这类高段宗门的斗技都是地阶、天阶，
    它们是 40 级、90 级才进池的，1 级无可学是设计如此，不是缺陷。
    """
    for fid, f in fac.FACTIONS.items():
        cat = sk.catalog(fid)
        assert cat, "%s 无斗技目录" % fid
        base = fac.POOL_UNLOCK.get(f.get("pool"), 1)
        assert any(int(e["unlock"]) <= base for e in cat), (
            "%s 在进池等级 %d 时无任何可学斗技" % (fid, base))


# ---------------------------------------------------------------------------
# 2. 按阶斗气
# ---------------------------------------------------------------------------
def test_tier_mp_cost_is_increasing():
    mx = 10000
    c0, c1, c2 = (sk.tier_cost(t, mx) for t in ("普通", "高阶", "特殊"))
    assert c0 < c1 < c2, "斗气消耗应 普通<高阶<特殊"
    assert c0 == round(mx * cfg.SKILL_TIER_MP_FRAC["普通"])


def test_mp_frac_decreases_with_realm():
    """2026-11-26 用户：斗宗施展普通斗技不该还扣 20%——占比须随境界递减。"""
    # 采样点取各档起点：idx0(lv1) / idx3(lv28) / idx6(lv55) / idx8(lv73)
    fracs = [(lv, cfg.skill_mp_frac("普通", lv)) for lv in (1, 28, 55, 73)]
    vals = [f for _lv, f in fracs]
    assert all(a > b for a, b in zip(vals, vals[1:])), \
        "普通斗技占比须随境界严格递减：%s" % fracs
    assert vals[0] == 0.20 and vals[-1] == 0.12, fracs
    # 高阶/特殊也递减，但任意境界下仍保持 普通<高阶<特殊
    for lv in (1, 28, 55, 73):
        f0, f1, f2 = (cfg.skill_mp_frac(t, lv) for t in ("普通", "高阶", "特殊"))
        assert f0 < f1 < f2, "lv%d 阶梯破坏：%s" % (lv, (f0, f1, f2))


def test_skill_count_per_battle_grows_with_realm():
    """练级涨斗气上限要有实感：每战可放普通斗技次数随境界增长（取整有平台期）。"""
    counts = []
    for lv in (1, 28, 55, 73):
        p = core.create_player("cnt", "次数", "g")
        p["lv"] = lv
        mx = core.mp_max(p)
        cost = sk.tier_cost_by_lv("普通", mx, lv)
        counts.append(mx // cost)
    assert counts[0] == 5, "新手仍应 5 次：%s" % counts
    assert all(a <= b for a, b in zip(counts, counts[1:])), \
        "每战次数不得随境界倒退：%s" % counts
    assert counts[-1] >= 8 and counts[-1] > counts[0], \
        "斗尊普通斗技应比新手明显多放：%s" % counts


def test_tier_cost_by_lv_matches_frac():
    """实算消耗 = round(mp_max × cfg.skill_mp_frac)，与卡面同源。"""
    for lv in (1, 55, 82):
        p = core.create_player("同源", "同源", "g")
        p["lv"] = lv
        mx = core.mp_max(p)
        for t in ("普通", "高阶", "特殊"):
            got = sk.tier_cost_by_lv(t, mx, lv)
            want = max(1, round(mx * cfg.skill_mp_frac(t, lv)))
            assert got == want, "lv%d %s 实算 %d ≠ 占比 %d" % (lv, t, got, want)


def test_pick_skill_falls_back_when_no_mp():
    p = core.create_player("9002", "丁", "g1")
    e, c = core._pick_skill(p, 0, lambda: 0.0)
    assert e is None and c == 0, "斗气不足必须转武器普攻"
    e2, c2 = core._pick_skill(p, core.mp_max(p), lambda: 0.0)
    assert e2 is not None and c2 > 0, "斗气充足应能放斗技"


def test_card_shows_realm_scaled_mp_frac():
    """宗门斗技卡显示的斗气% = 该境界实算占比（防卡面 20%、实扣 12% 两张皮）。"""
    from doupo import card

    for lv in (1, 55, 73):
        p = core.create_player("卡面", "卡面", "g")
        p["lv"] = lv
        d = card.build_roster_data(p)  # 宗门名录含三阶全技，稳定可测
        for g in d.get("groups", []):
            tier = g.get("tier")
            if tier not in cfg.SKILL_TIERS:
                continue
            want = int(round(cfg.skill_mp_frac(tier, lv) * 100))
            for row in g.get("rows", []):
                meta = str(row.get("meta", ""))
                assert ("斗气 %d%%" % want) in meta, \
                    "lv%d %s 卡面应显示 斗气%d%%，实际：%s" % (lv, tier, want, meta)


def test_fight_log_uses_skills_and_reports_basic_attack():
    p = core.create_player("9003", "戊", "g1")
    p["lv"] = 3
    p["hp"] = core.stats(p)["体力"]
    mon = core.monster_scaled(p, core.pick_monster(p))
    res = core.fight(p, mon, rng=lambda: 0.5)
    kinds = {it.get("kind") for it in res["log"] if not it.get("taken") and not it.get("miss")}
    assert "普攻" in kinds, "斗气耗尽后应出现武器普攻"
    assert any(k != "普攻" for k in kinds), "应至少释放过斗技"


# ---------------------------------------------------------------------------
# 3. 上阵四槽
# ---------------------------------------------------------------------------
def test_set_loadout_caps_at_four():
    p = core.create_player("9201", "辛", "g1")
    p["lv"] = 1
    pool = [e["name"] for e in core.skill_pool(p) if e["unlocked"]]
    core.set_loadout(p, pool * 2)
    assert len(p["loadout"]) <= cfg.LOADOUT_SIZE
    core.set_loadout(p, ["绝不存在的斗技"])
    assert "绝不存在的斗技" not in p["loadout"], "非法技名不得进四槽"


# ---------------------------------------------------------------------------
# 4. 掠夺 duel
# ---------------------------------------------------------------------------
def test_duel_returns_skill_based_result():
    p = core.create_player("9101", "己", "g1")
    v = core.create_player("9102", "庚", "g1")
    r = core.duel(p, v, rng=lambda: 0.5)
    assert {"win", "rounds", "log", "hp_p", "hp_v"} <= set(r)
    assert r["rounds"] >= 1 and len(r["log"]) >= 1
    assert any(it.get("kind") != "普攻" for it in r["log"]), "掠夺也应释放四槽斗技"


# ---------------------------------------------------------------------------
# 5. 转宗：进阶池 / 隐世池 17 派的唯一入口
# ---------------------------------------------------------------------------
def test_switch_blocked_below_pool_unlock():
    """lv1 只能在新手池里转，不能跳级进进阶池（否则四槽全空、全程普攻）。"""
    p = core.create_player("9301", "壬", "g1")
    p["gold"] = 10 ** 7
    res = core.change_faction(p, "迦南学院")
    assert not res["ok"] and res["reason"] == "notfound", res
    names = core.faction_candidates(p)
    assert names and all(c["pool"] == "starter" for c in names), "lv1 不该出现进阶池"


def test_switch_works_at_pool_level():
    """lv45 能转迦南学院：只扣金币换师门，**四槽原样保留**。

    2026-12-02 用户红线翻转旧口径：旧版断言「四槽全属新派」，转宗会替玩家
    重配四槽、把已上阵的他宗技（如帝印决）静默踢掉。现在只换宗门，
    已领悟/四槽/等级一律不动。
    """
    p = core.create_player("9302", "癸", "g1")
    p["lv"] = 45
    p["gold"] = 500000
    before = int(p["gold"])
    loadout_before = list(p.get("loadout") or [])
    learned_before = list(p.get("learned") or [])
    res = core.change_faction(p, "迦南学院")
    assert res["ok"], res
    assert res["faction"] == "jianan"
    assert int(p["gold"]) == before - res["cost"], "金币没按代价扣"
    assert list(p.get("loadout") or []) == loadout_before, \
        "转宗擅自改了玩家手配的四槽：%s → %s" % (loadout_before, p.get("loadout"))
    assert list(p.get("learned") or []) == learned_before, \
        "转宗擅自增删了已领悟斗技：%s → %s" % (learned_before, p.get("learned"))


def test_switch_keeps_cross_faction_loadout_verbatim():
    """🔒 12-02 真案：云岚宗玩家四槽里的他宗技「帝印决」转宗后必须还在。

    变异反证：把 change_faction 里的「重配四槽」放回去，本用例必红。
    """
    p = core.create_player("9302b", "守槽", "g1")
    p["lv"] = 103
    p["gold"] = 500000
    # 模拟玩家手配：他宗技在前，新宗技在后（旧实现会按新宗池过滤掉前者）
    p["learned"] = ["帝印决", "风雷动", "劈山掌", "铁山拳", "残影"]
    p["loadout"] = ["帝印决", "风雷动", "铁山拳"]
    p["skills"] = {"帝印决": 5, "风雷动": 5}
    before = (list(p["learned"]), list(p["loadout"]), dict(p["skills"]))
    res = core.change_faction(p, "云岚宗")
    assert res["ok"], res
    assert (list(p["learned"]), list(p["loadout"]), dict(p["skills"])) == before, \
        "转宗改了玩家斗技配置：%s → %s" % (
            before, (p["learned"], p["loadout"], p["skills"]))
    assert "帝印决" in p["loadout"], "他宗技被踢出四槽（12-02 线上真案）"


def test_switch_keeps_all_learned_skills():
    """2026-11-24 BUG 修复：转宗不得舍弃已学斗技（原著「技艺已学不会忘」）。

    反证：旧实现 kept 只留新宗通用技，老宗专属技在 p["learned"] 被覆盖删除。
    守的是玩家可感知行为——转宗前后「学过的技」一个都不少，而不是内部变量名。
    """
    p = core.create_player("9310", "保留", "g1")
    p["lv"] = 45
    p["gold"] = 500000
    # 人为塞入跨宗专属技 + 通用技，模拟玩家一路学来的积累。
    import doupo.skill_book as book
    before = list(p.get("learned") or [])
    real_extra = [n for n in ("黄泉掌", "碎石掌") if n in set(book.all_names())]
    assert real_extra, "探针需至少一个真实跨宗技"
    p["learned"] = list(dict.fromkeys(before + real_extra))
    before_set = set(p["learned"])
    res = core.change_faction(p, "迦南学院")
    assert res["ok"], res
    after_set = set(p.get("learned") or [])
    lost = before_set - after_set
    assert not lost, "转宗不该丢弃已学斗技，丢失=%s" % sorted(lost)
    for n in real_extra:
        assert n in after_set, "跨宗已学技 %s 被舍弃" % n


def test_switch_does_not_grant_starter_items():
    """转宗只换师门，不重发入道物品 —— 否则转一次刷一次。"""
    p = core.create_player("9303", "甲", "g1")
    p["lv"] = 45
    p["gold"] = 500000
    bag_before = dict(core.bag(p))
    core.change_faction(p, "焚炎谷")
    assert core.bag(p) == bag_before, "转宗动了背包（等于刷物品）"


def test_switch_needs_gold_and_rejects_same():
    p = core.create_player("9304", "乙", "g1")
    p["lv"] = 45
    p["gold"] = 0
    res = core.change_faction(p, "花宗")
    assert not res["ok"] and res["reason"] == "gold", res
    p["gold"] = 500000
    cur = p["faction_name"]
    res2 = core.change_faction(p, cur)
    assert not res2["ok"] and res2["reason"] == "same", res2


def test_switch_keeps_skill_levels():
    """技能等级按技名保留：转走再转回来，等级还在。"""
    p = core.create_player("9305", "丙", "g1")
    p["lv"] = 45
    p["gold"] = 500000
    first = sk.catalog(p["faction"])[0]["name"]
    p.setdefault("skills", {})[first] = 4
    old_fid = p["faction"]
    core.change_faction(p, "丹塔")
    core.change_faction(p, old_fid)
    assert int(p["skills"][first]) == 4, "转宗把技能等级弄丢了"


def test_legacy_save_gets_stable_faction():
    """老档（入道时还没有分宗功能，faction=None）每次读都要补到同一个宗门。

    2026-11-15 实测宿主存档 lv47 的玩家 faction 就是 None，`_ensure_faction`
    当时用无种子 random，问一次变一次；必须与 create_player 用同一套 qq 种子。
    """
    base = {"qq": "1743124119", "name": "老档", "group": "g", "lv": 47,
            "gold": 50000, "skills": {}, "bag": {}, "flames": {}}
    got = []
    for _ in range(3):
        p = dict(base)
        core._ensure_faction(p)
        sk.ensure_loadout(p)
        got.append((p.get("faction"), tuple(p.get("loadout") or ())))
    assert len(set(got)) == 1, "老档分宗不稳定：%s" % (got,)
    assert got[0][0] in fac.FACTIONS, "老档没补上宗门"
    assert got[0][1], "老档补宗后四槽不能为空"


# ---------------------------------------------------------------------------
# 魂殿邪修 v2（2026-11-24 用户定案）
# ---------------------------------------------------------------------------
def _hundian_player(qq="94001"):
    """造一个已入魂殿、可稳定打赢的玩家（只用于核心逻辑单测）。"""
    p = core.create_player(qq, "邪修", "g1")
    p["lv"] = 60
    p["faction"] = cfg.DEVOUR_SECT
    p["faction_name"] = fac.FACTIONS[cfg.DEVOUR_SECT]["name"]
    p["hp"] = 10 ** 9
    p["mp"] = 10 ** 9
    p["exp"] = 0
    p["pill_exp"] = 0
    return p


def _weak_mon(kind="魂殿", exp=1000):
    """一血怪，保证玩家一击必杀；kind 决定 mon_tier 档位。"""
    return {"name": "探针怪", "kind": kind, "lv": 1,
            "hp": 1, "atk": 1, "def": 0, "exp": exp, "gold": 0}


def test_devour_formula_and_tier():
    """吞噬量 = 怪 exp × DEVOUR_RATE；只 boss/elite 触发，normal 不触发。"""
    assert cfg.DEVOUR_RATE == 0.5, cfg.DEVOUR_RATE
    assert core.devour_amount(1000) == 500
    assert core.devour_amount(0) == 0
    p = _hundian_player()
    assert core.mon_tier("魂殿") == "boss"
    assert core.mon_tier("塔·elite") == "elite"
    assert core.mon_tier("魔兽") == "normal"
    assert core.devour_of(p, _weak_mon("魂殿", 1000)) == 500, "boss 应吞"
    assert core.devour_of(p, _weak_mon("塔·elite", 1000)) == 500, "elite 应吞"
    assert core.devour_of(p, _weak_mon("魔兽", 1000)) == 0, "normal 不该吞"


def test_devour_writes_exp_and_pill_exp():
    """斩 boss 后：p['exp'] 增战斗所得+吞噬；pill_exp 恰好等于吞噬，受根基罚。"""
    p = _hundian_player()
    res = core.fight(p, _weak_mon("魂殿", exp=1000), rng=lambda: 0.5,
                     roll_aid=False, auto_pill=False)
    assert res["win"], "探针怪应被一击必杀"
    assert res.get("devour") == 500, "战报吞噬值应=500，实际=%s" % res.get("devour")
    assert int(p["pill_exp"]) == 500, "pill_exp 应记吞噬量，实际=%s" % p["pill_exp"]
    fight_exp = int(res["exp"])        # 战斗本身所得（不含吞噬）
    assert int(p["exp"]) == fight_exp + 500, (
        "总修为=战斗所得+吞噬：%s vs %s+500" % (p["exp"], fight_exp))
    # 根基罚：吞噬占比越高系数越低（此处占比小，仍为 1.0，只验字段联动方向）
    assert 0.55 <= cfg.root_factor(p) <= 1.0


def test_normal_sect_no_devour():
    """非魂殿弟子斩 boss 不吞——老玩法逐字节不变。"""
    p = core.create_player("94002", "常规", "g1")
    p["lv"] = 60
    p["hp"] = 10 ** 9
    p["mp"] = 10 ** 9
    p["exp"] = 0
    p["pill_exp"] = 0
    res = core.fight(p, _weak_mon("魂殿", exp=1000), rng=lambda: 0.5,
                     roll_aid=False, auto_pill=False)
    assert res["win"]
    assert "devour" not in res, "非魂殿不该挂 devour 键"
    assert int(p["pill_exp"]) == 0, "非魂殿 pill_exp 不该变"


def test_devour_sect_locks_faction():
    """入魂殿后不能再转宗；转回本宗走 same 分支（不算锁死失败）。"""
    p = _hundian_player()
    p["lv"] = 90
    p["gold"] = 10 ** 9
    # 找一个当前开放的别宗
    cands = core.faction_candidates(p)
    other = next((c for c in cands if c["faction"] != cfg.DEVOUR_SECT), None)
    assert other, "探针需至少一个可转的别宗"
    res = core.change_faction(p, other["faction"])
    assert not res.get("ok") and res.get("reason") == "devour_locked", (
        "魂殿应锁死转宗，实际=%s" % res)
    assert p["faction"] == cfg.DEVOUR_SECT, "锁死后宗门不该变"
    # 转回本宗：same 分支（不是 devour_locked）
    same = core.change_faction(p, cfg.DEVOUR_SECT)
    assert same.get("reason") == "same", same


def test_devour_rate_zero_disables():
    """DEVOUR_RATE=0 是合法值（关闭吞噬），显式判 0 不用 or。"""
    saved = cfg.DEVOUR_RATE
    try:
        cfg.DEVOUR_RATE = 0
        assert core.devour_amount(1000) == 0
        p = _hundian_player()
        assert core.devour_of(p, _weak_mon("魂殿", 1000)) == 0
    finally:
        cfg.DEVOUR_RATE = saved


# ---------------------------------------------------------------------------
# runner
# ---------------------------------------------------------------------------
def _run_all():
    fns = [(k, v) for k, v in sorted(globals().items())
           if k.startswith("test_") and callable(v)]
    ok, fail = 0, []
    for name, fn in fns:
        try:
            fn()
            ok += 1
            print("PASS  %s" % name)
        except Exception as e:  # noqa: BLE001
            fail.append((name, e))
            print("FAIL  %s  ->  %s: %s" % (name, type(e).__name__, e))
    print("=" * 70)
    print("SKILLMOD_TOTAL=%d PASSED=%d FAILED=%d" % (len(fns), ok, len(fail)))
    return 0 if not fail else 1


if __name__ == "__main__":
    sys.exit(_run_all())
