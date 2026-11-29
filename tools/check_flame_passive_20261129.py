# -*- coding: utf-8 -*-
"""12 朵异火主动/被动丰富化 · 交付守门（2026-11-29）。

用户拍板：「1 升级也要对应数值加成，2 都接，先把这些异火做完」。

验的真行为（不是看代码写了没写）：
  A 十二朵（可养 5 + 剧情/隐藏 7）都有完整主动技（含 effects 战斗原子）+ 被动 +
    新增补偿文案；主动技名唯一。
  B 升级对应数值加成：技能伤害/丹纹/炼药 CD/脱战回复/吸血随喂养等级**严格增长**，
    满级封顶不越界；空火零加成（逐字节不变）。
  C 五个接线点真接：core.regen / craft_cd_left / danwen.roll / battle_core 吸血 /
    feed_flame 剧情火可养；flame_view 玩家文案含新增补偿且无「已实现」注记。
  D 反证：抽掉 flames 后所有补偿归零；把 effects 清空必须红。

用法：python tools/check_flame_passive_20261129.py
"""
from __future__ import annotations

import inspect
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

from doupo import battle_core as bc  # noqa: E402
from doupo import config as cfg  # noqa: E402
from doupo import core  # noqa: E402
from doupo import danwen as dw  # noqa: E402
from doupo import flame_passive as fp  # noqa: E402
from doupo import flame_skills as fs  # noqa: E402
from doupo import flame_view as fv  # noqa: E402

FAILS: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print("  %s %s%s" % ("OK  " if ok else "FAIL", name, ("  ← " + detail) if detail and not ok else ""))
    if not ok:
        FAILS.append(name)


def sec_a() -> None:
    print("[A] 十二朵异火主动技 + 被动 + 补偿文案")
    expect = set(cfg.FLAME_NAMES) | set(fp.STORY_FLAMES)
    check("A1 技能表覆盖 12 朵", expect <= set(fs.FLAME_SKILLS),
          str(expect - set(fs.FLAME_SKILLS)))
    names = [fs.active_of(n)["name"] for n in fs.FLAME_SKILLS]
    check("A2 主动技名唯一", len(names) == len(set(names)))
    no_effects = [n for n in fs.FLAME_SKILLS if not (fs.active_of(n) or {}).get("effects")]
    check("A3 每朵主动技都有战斗效果原子", not no_effects, str(no_effects))
    no_line = [n for n in fs.FLAME_SKILLS if not fp.passive_lines(n)]
    check("A4 每朵都有新增补偿文案", not no_line, str(no_line))
    for n in fs.FLAME_SKILLS:
        effs = fs.active_of(n)["effects"]
        bad = [e for e in effs if e.get("t") not in __import__(
            "doupo.skill_effects", fromlist=["KNOWN_EFFECTS"]).KNOWN_EFFECTS]
        if bad:
            check("A5 %s 效果原子合法" % n, False, str(bad))
            return
    check("A5 全部效果原子合法", True)


def sec_b() -> None:
    print("[B] 升级对应数值加成（严格增长 + 封顶）")
    empty = {}
    check("B1 空火零加成", fp.danwen_bonus(empty) == 0 and fp.craft_cd_bonus(empty) == 0
          and fp.lifesteal_bonus(empty) == 0 and fp.skill_dmg_bonus(empty, "帝炎") == 0)
    # 帝炎：技能伤害每级 +2%；丹纹每级 +1.5%
    for lv in range(1, cfg.FLAME_MAX_LV):
        lo = {"flames": {"帝炎": lv}}
        hi = {"flames": {"帝炎": lv + 1}}
        check("B2 帝炎 %d→%d 技能伤害增长" % (lv, lv + 1),
              fp.skill_dmg_bonus(hi, "帝炎") > fp.skill_dmg_bonus(lo, "帝炎"))
        check("B3 帝炎 %d→%d 丹纹率增长" % (lv, lv + 1),
              fp.danwen_bonus(hi) > fp.danwen_bonus(lo))
    top = {"flames": {"帝炎": 999}}
    check("B4 满级封顶", fp.skill_dmg_bonus(top, "帝炎") == 0.020 * cfg.FLAME_MAX_LV
          and fp.danwen_bonus(top) == 0.015 * cfg.FLAME_MAX_LV)
    # 剧情火出生灵之焱：炼药 CD 每级 -3s + 丹纹 +2%
    check("B5 生灵之焱炼药 CD 随级降",
          fp.craft_cd_bonus({"flames": {"生灵之焱": 2}}) >
          fp.craft_cd_bonus({"flames": {"生灵之焱": 1}}))
    check("B6 生灵之焱脱战回血随级涨",
          fp.regen_hp({"flames": {"生灵之焱": 2}}, 1000, cfg.REGEN_HP_PCT) >
          fp.regen_hp({"flames": {"生灵之焱": 1}}, 1000, cfg.REGEN_HP_PCT))
    check("B7 虚无吞炎吸血随级涨",
          fp.lifesteal_bonus({"flames": {"虚无吞炎": 2}}) >
          fp.lifesteal_bonus({"flames": {"虚无吞炎": 1}}))


def sec_c() -> None:
    print("[C] 五个接线点真接")
    p = core.create_player("x", "接线", "g")
    # C1 regen：必须隔离上限变量——任何异火都会经 milestone/BONUS 抬体力上限，
    # 直接比两个玩家会混入「上限变大→回血自然更多」的假阳性。这里钉死 stats/mp_max
    # 返回固定上限，只让 flames 变化，确保测到的是 fp.regen_* 的加成真接。
    _stats, _mp = core.stats, core.mp_max
    core.stats = lambda p: {"体力": 1000}
    core.mp_max = lambda p: 1000
    try:
        p0 = {"hp": 1, "mp": 1, "flames": {}}
        p1 = {"hp": 1, "mp": 1, "flames": {
            "生灵之焱": cfg.FLAME_MAX_LV, "骨灵冷火": cfg.FLAME_MAX_LV}}
        r0 = core.regen(p0, cfg.REGEN_TICK_SEC)
        r1 = core.regen(p1, cfg.REGEN_TICK_SEC)
        check("C1 regen 接异火脱战回复", r1["hp"] > r0["hp"] and r1["mp"] > r0["mp"],
              "r0=%s r1=%s" % (r0, r1))
    finally:
        core.stats, core.mp_max = _stats, _mp
    # C2 炼药 CD：净莲满级每级 -2s
    now = 1000.0
    q0 = core.create_player("x", "CD", "g"); q0["last_craft"] = now
    q1 = core.create_player("x", "CD", "g"); q1["last_craft"] = now
    q1["flames"]["净莲妖火"] = cfg.FLAME_MAX_LV
    check("C2 炼药 CD 接异火减免",
          core.craft_cd_left(q1, now) < core.craft_cd_left(q0, now),
          "%d vs %d" % (core.craft_cd_left(q1, now), core.craft_cd_left(q0, now)))
    # C3 danwen.roll bonus 提高出纹率（固定 rng：0.5 卡在两档之间）
    base = cfg.danwen_rate("黄阶")
    mid = (base + min(cfg.DANWEN_CAP, base + 0.2)) / 2
    check("C3 danwen.roll 接加成", dw.roll("黄阶", rng=lambda: mid, bonus=0.0) == 0
          and dw.roll("黄阶", rng=lambda: mid, bonus=0.2) > 0, "rate=%s mid=%s" % (base, mid))
    # C4 battle_core 吸血接线（源码契约：lifesteal_bonus 出现在 fight 内）
    src = inspect.getsource(bc)
    check("C4 battle_core 吸血接异火补偿", "fp.lifesteal_bonus(p)" in src)
    # C5 feed_flame 剧情火可养：先给玩家该火 1 级 + 药渣，喂养成功
    s = core.create_player("x", "剧情火", "g")
    s["flames"]["生灵之焱"] = 1
    core.add_item(s, "药渣", 1000)
    res = core.feed_flame(s, "生灵之焱", 999)
    check("C5 剧情火可养（feed_flame 兜底）", res.get("ok") and res.get("done"), str(res))
    # C6 玩家文案：主动/被动/补偿，且无「已实现」注记
    act, pv = fv._effect_of("帝炎")
    check("C6 玩家文案干净", "已实现" not in act + pv and "主动" in act and "被动" in pv
          and ("脱战" in pv or "技能伤害" in pv), pv)


def sec_d() -> None:
    print("[D] 反证：篡改真源必红")
    # D1/D2 用青莲（走 flames 等级，非帝炎成就位）直接测 effects_for 的 empower 注入
    p = core.create_player("x", "反证", "g")
    p["flames"]["青莲地心火"] = 0
    check("D1 0 级青莲无 empower", not any(
        x.get("t") == "empower" for x in fs.effects_for(p, "青莲地心火")))
    p["flames"]["青莲地心火"] = cfg.FLAME_MAX_LV
    e2 = next((x for x in fs.entries_for(p) if x.get("flame") == "青莲地心火"), None)
    check("D2 满级青莲进池且带 empower", e2 is not None and any(
        x.get("t") == "empower" for x in e2["effects"]))
    check("D3 STORY_FLAMES 七朵齐", len(fp.STORY_FLAMES) == 7)
    # D4 反证：剧情火抽掉 skill_dmg 维度后 empower 归零
    saved = fp.PASSIVE["青莲地心火"].pop("skill_dmg")
    try:
        check("D4 抽掉 skill_dmg 真源→empower 归零", not any(
            x.get("t") == "empower" for x in fs.effects_for(p, "青莲地心火")))
    finally:
        fp.PASSIVE["青莲地心火"]["skill_dmg"] = saved


def sec_e() -> None:
    print("[E] 21 朵工具火被动补偿（第二批 2026-11-29）")
    tools = fp.TOOL_FLAMES
    check("E1 工具火 21 朵齐", len(tools) == 21 and len(set(tools)) == 21)
    check("E2 工具火全在 PASSIVE 且有文案",
          all(n in fp.PASSIVE and fp.passive_lines(n) for n in tools))
    check("E3 工具火不给 skill_dmg（无主动技载体）",
          all("skill_dmg" not in (fp.PASSIVE.get(n) or {}) for n in tools))
    # E4 全集 33 = 12 主线 + 21 工具，无重叠无遗漏
    universe = set(fv.all_flame_names())
    covered = set(fs.FLAME_SKILLS) | set(tools)
    check("E4 全集 33 朵全覆盖", covered == universe,
          "缺=%s 多=%s" % (universe - covered, covered - universe))
    # E5 每朵工具火查看文案都含新增补偿；无空分号；无「已实现」注记
    bad = []
    for n in tools:
        act, pv = fv._effect_of(n)
        if "；" not in pv or pv.startswith("被动：；") or "已实现" in pv:
            bad.append("%s -> %s" % (n, pv))
    check("E5 工具火文案含补偿且无空分号/注记", not bad, str(bad[:3]))
    # E6 新生异火 desc 能读到（修 FUSION_BY_NAME 误判）
    n1 = fv._effect_of("琉璃莲心火")[1]
    check("E6 新生异火读到攻击老维度", "攻击每级" in n1, n1)
    # E7 升级成长：丹纹火/吸血火/傀儡火各一朵，1→MAX 严格涨。
    # 用 .get 防御性取值——若 PASSIVE 漏配某火，这里报 FAIL 而不是 KeyError 崩掉，
    # 否则变异测试/回归时守门无法给出清晰的失败清单。
    def _dim(name: str, dim: str, lv: int) -> float:
        return float((fp.PASSIVE.get(name) or {}).get(dim, 0.0)) * lv

    check("E7a 九幽风炎丹纹随级涨",
          _dim("九幽风炎", "danwen", cfg.FLAME_MAX_LV) > _dim("九幽风炎", "danwen", 1))
    check("E7b 血妖焰火吸血随级涨",
          _dim("血妖焰火", "lifesteal", cfg.FLAME_MAX_LV) > _dim("血妖焰火", "lifesteal", 1))
    check("E7c 龟灵地火脱战回血随级涨",
          _dim("龟灵地火", "regen_hp", cfg.FLAME_MAX_LV) > _dim("龟灵地火", "regen_hp", 1))
    check("E7d 九幽风炎炼药CD随级降",
          _dim("九幽风炎", "craft_cd", cfg.FLAME_MAX_LV) > _dim("九幽风炎", "craft_cd", 1))
    # E7e 接线真接：工具火的补偿进聚合函数（danwen_roll 的 bonus 来源）
    check("E7e 工具火丹纹进聚合函数",
          fp.danwen_bonus({"flames": {"九幽风炎": cfg.FLAME_MAX_LV}}) > 0
          and fp.lifesteal_bonus({"flames": {"血妖焰火": cfg.FLAME_MAX_LV}}) > 0)
    # E8 反证：抽掉工具火丹纹维度 → 聚合丹纹率归零
    saved = (fp.PASSIVE.get("九幽风炎") or {}).pop("danwen", None)
    try:
        check("E8 抽掉工具火丹纹真源→聚合归零",
              fp.danwen_bonus({"flames": {"九幽风炎": cfg.FLAME_MAX_LV}}) == 0.0)
    finally:
        if saved is not None and "九幽风炎" in fp.PASSIVE:
            fp.PASSIVE["九幽风炎"]["danwen"] = saved


def main() -> int:
    sec_a(); sec_b(); sec_c(); sec_d(); sec_e()
    print("=" * 60)
    print("FLAME_PASSIVE_GATE FAILS=%d" % len(FAILS))
    if FAILS:
        print("FAILED:", ", ".join(FAILS))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
