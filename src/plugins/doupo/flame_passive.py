# -*- coding: utf-8 -*-
"""异火被动补偿 · 唯一真源（2026-11-29，用户「所有异火主动被动都要丰富」）。

为什么独立成模块
----------------
core.py / config.py 已贴 200KB 红线（分别剩 ~199B / ~70B），任何新增数值都放不进去。
本模块承载**新增的补偿维度**，现有五火的既有被动（青莲 mp_max、净莲 crit/dodge、
陨落 exp、三千吸血、帝炎全属性）仍留在 core.py 原位——本模块只做「新增补偿」，
**绝不重写既有维度**，避免双真源。

维度（每级数值，随喂养等级成长；FLAME_MAX_LV 级封顶）
------------------------------------------------------
* regen_hp / regen_mp —— 脱战调息回血/回斗气的加成比例（叠加在 cfg.REGEN_*_PCT 上）
* craft_cd           —— 炼药冷却减免秒数（叠加在 cfg.CRAFT_CD_SEC 上，有下限）
* danwen             —— 丹纹率加成（叠加在 cfg.danwen_rate 上，受 DANWEN_CAP 硬顶）
* lifesteal          —— 战斗吸血比例（叠加在 battle_core 既有吸血上）
* skill_dmg          —— 技能伤害加成（转成 empower 原子注入异火主动技 effects）

克制回血（debuff_heal）、技能附加伤害（dot）、破防（pierce）属**主动技效果原子**，
放在 flame_skills.py 的 active.effects 里，不走本模块。

接线点（core.py 只留极小调用）
------------------------------
* core.regen            -> regen_add(p, cap, base_pct)
* core.craft_cd_left    -> craft_cd_bonus(p)
* core.craft/craft_batch-> danwen.roll(grade, p=p)
* battle_core.lifesteal -> lifesteal_bonus(p)
* flame_skills.entries_for -> skill_dmg_effect(entry, name, lv)（empower 原子）

玩家可见文案由 passive_lines(name) 从本表生成，flame_view._effect_of 只读这里，
杜绝「卡面说 +N%、实际另算」的两张皮。
"""
from __future__ import annotations

def _config():
    """懒加载 config：本模块多数函数不碰 cfg，延迟导入让守门脚本能单文件裸跑。"""
    try:
        from . import config as cfg
    except ImportError:
        import os, sys
        _here = os.path.dirname(os.path.abspath(__file__))
        if _here not in sys.path:
            sys.path.insert(0, _here)
        import config as cfg  # type: ignore[no-redef]
    return cfg


#: 裸跑（无父包）时 config 自身有相对 import 会炸，回退值必须与 config.FLAME_MAX_LV 一致；
#: 包内守门 test_flame_passive 会断言两者相等，防漂移。
_FALLBACK_MAX_LV = 4


def _max_lv() -> int:
    try:
        return max(1, int(_config().FLAME_MAX_LV))
    except Exception:  # noqa: BLE001  裸跑/脏配置统一回退
        return _FALLBACK_MAX_LV


#: 三十三朵异火的新增补偿维度（每级数值）。既有五火只列新增维度，老维度不动。
#: 数值口径：脱战回复每级 ~1%（4 级 +4%，慢回不取代丹药）；炼药 CD 每级 2~3 秒
#: （60s→48s）；丹纹每级 1~2 个百分点（受 0.20 硬顶）；吸血每级 1~1.5 个点；
#: 技能伤害每级 1~2.5 个点（4 级封顶 +10%，不碰伤害主公式）。
#: 2026-11-29 第二批：21 朵工具火（B 线/兽火/新生火）补偏低数值，贴合定位——
#: 炼药火补丹纹/CD、傀儡火补脱战回复、攻击兽火补吸血；**不给 skill_dmg**
#: （这些火没有主动技载体，给了等于卡面说加成却没技能吃到，两张皮）。
PASSIVE: dict[str, dict[str, float]] = {
    # ---- 可养五火（新增补偿维度；原有 mp_max/exp/lifesteal/crit-dodge/全属性在 core）----
    "青莲地心火": {"regen_mp": 0.010, "skill_dmg": 0.010},
    "陨落心炎":   {"regen_hp": 0.010, "danwen": 0.010},
    "三千焱炎火": {"regen_hp": 0.005, "skill_dmg": 0.015},
    "净莲妖火":   {"danwen": 0.010, "craft_cd": 2.0},
    "帝炎":       {"regen_hp": 0.005, "regen_mp": 0.005, "skill_dmg": 0.020, "danwen": 0.015},
    # ---- 七朵剧情/隐藏火（S/A 线，2026-11-29 起可养）----
    "虚无吞炎":   {"lifesteal": 0.015, "skill_dmg": 0.020, "regen_hp": 0.005},
    "金帝焚天炎": {"skill_dmg": 0.025, "craft_cd": 2.0},
    "生灵之焱":   {"craft_cd": 3.0, "danwen": 0.020, "regen_hp": 0.010},
    "骨灵冷火":   {"regen_mp": 0.015, "skill_dmg": 0.010},
    "九龙雷罡火": {"skill_dmg": 0.020, "danwen": 0.010},
    "九幽金祖火": {"craft_cd": 2.0, "skill_dmg": 0.015},
    "火山石焰":   {"regen_hp": 0.010, "danwen": 0.010},
    # ---- 21 朵工具火（B 线 11 + 兽火 8 + 新生异火 2，2026-11-29 第二批）----
    # B 线炼药火：原著定位是「炼药成功率」，补丹纹/炼药 CD 放大其炼药特长。
    "九幽风炎":   {"danwen": 0.010, "craft_cd": 1.0},
    "海心焰":     {"danwen": 0.008, "craft_cd": 1.0},
    "火云水炎":   {"danwen": 0.008, "craft_cd": 1.0},
    "风怒龙炎":   {"danwen": 0.010, "craft_cd": 1.0},
    "幽冥毒火":   {"danwen": 0.012, "regen_hp": 0.005},
    "阴阳双炎":   {"danwen": 0.010, "craft_cd": 1.0},
    "万兽灵火":   {"danwen": 0.008, "regen_mp": 0.005},
    # B 线傀儡火：原著定位是「傀儡攻防」，补脱战回复放大其持久战特长。
    "荒破灭焱":   {"regen_hp": 0.008, "regen_mp": 0.005},
    "红莲业火":   {"regen_hp": 0.008, "danwen": 0.005},
    "龟灵地火":   {"regen_hp": 0.010, "regen_mp": 0.005},
    "玄黄炎":     {"regen_hp": 0.005, "regen_mp": 0.005},
    # 兽火（炼药系）：数值偏低，兽火本就弱于异火。
    "桃花火":     {"craft_cd": 1.0, "danwen": 0.005},
    "乾蓝水炎":   {"craft_cd": 1.0, "danwen": 0.005},
    "天寒火":     {"craft_cd": 1.0, "danwen": 0.005},
    "幻金火":     {"craft_cd": 1.0, "danwen": 0.006},
    # 兽火（攻击系）：补吸血 + 脱战回血，放大其战斗续航。
    "紫火":       {"lifesteal": 0.008, "regen_hp": 0.005},
    "海魔炎":     {"lifesteal": 0.010, "regen_hp": 0.005},
    "天阴魔火":   {"lifesteal": 0.010, "regen_hp": 0.005},
    "血妖焰火":   {"lifesteal": 0.012, "regen_hp": 0.005},
    # 新生异火：原著「威力不低于骨灵冷火/有前六资格」，比兽火高一档但不能盖过主线火。
    "琉璃莲心火": {"lifesteal": 0.010, "regen_hp": 0.008},
    "三千莲心火": {"lifesteal": 0.012, "regen_hp": 0.008},
}

#: 七朵剧情火的可养数据（不在 config.py——那里只剩 ~70B）。
#: 原著无需渣升级设定，need 沿用可养火口径 60（第 N 级 = need×N）。
STORY_FLAMES: dict[str, dict] = {
    "虚无吞炎":   {"need": 70, "icon": "黑", "desc": "号称吞噬天地万物，连斗气能量都能生生吞噬"},
    "金帝焚天炎": {"need": 70, "icon": "金", "desc": "古族传承之火，金色烈焰连斗气都能点燃"},
    "生灵之焱":   {"need": 65, "icon": "绿", "desc": "催生药材，炼药师梦寐以求的异火"},
    "骨灵冷火":   {"need": 65, "icon": "白", "desc": "药老本命异火，百年一现的极寒阴火"},
    "九龙雷罡火": {"need": 65, "icon": "紫", "desc": "焚炎谷传承数百年的雷罡异火"},
    "九幽金祖火": {"need": 70, "icon": "金", "desc": "九幽地冥族金色异火，可与火山石焰融合"},
    "火山石焰":   {"need": 60, "icon": "褐", "desc": "异火榜第十七，与九幽金祖火同出一脉"},
}

#: 21 朵工具火名单（B 线 11 + 兽火 8 + 新生异火 2）——只补被动补偿、无主动技。
#: 守门用它断言「33 朵 = 12 主线 + 21 工具」覆盖完整，漏一朵必红。
TOOL_FLAMES: tuple[str, ...] = (
    "九幽风炎", "海心焰", "火云水炎", "风怒龙炎", "幽冥毒火", "阴阳双炎",
    "万兽灵火", "荒破灭焱", "红莲业火", "龟灵地火", "玄黄炎",
    "紫火", "桃花火", "乾蓝水炎", "天寒火", "海魔炎", "天阴魔火", "血妖焰火", "幻金火",
    "琉璃莲心火", "三千莲心火",
)


def flame_rec(name: str) -> dict | None:
    """喂火查表兜底：剧情火也走 feed_flame 的同一套 need 曲线。"""
    return STORY_FLAMES.get(str(name))


def lv_of(p: dict, name: str) -> int:
    return max(0, int((p.get("flames") or {}).get(name, 0) or 0))


def _sum_dim(p: dict, dim: str) -> float:
    total = 0.0
    flames = p.get("flames") or {}
    for name, per_lv in PASSIVE.items():
        if dim not in per_lv:
            continue
        lv = min(_max_lv(), max(0, int(flames.get(name, 0) or 0)))
        total += float(per_lv[dim]) * lv
    return total


def regen_hp(p: dict, cap: int, base_pct: float) -> int:
    return max(0, int(int(cap) * (float(base_pct) + _sum_dim(p, "regen_hp"))))


def regen_mp(p: dict, cap: int, base_pct: float) -> int:
    return max(0, int(int(cap) * (float(base_pct) + _sum_dim(p, "regen_mp"))))


def craft_cd_bonus(p: dict) -> float:
    """炼药 CD 减免秒数（core 接线处再夹下限，绝不为负）。"""
    return _sum_dim(p, "craft_cd")


def danwen_bonus(p: dict) -> float:
    """丹纹率加成绝对值（danwen.roll 里与 cfg.danwen_rate 相加后夹到 DANWEN_CAP）。"""
    return _sum_dim(p, "danwen")


def lifesteal_bonus(p: dict) -> float:
    """战斗吸血加成（battle_core 既有吸血之上累加）。"""
    return _sum_dim(p, "lifesteal")


def skill_dmg_bonus(p: dict, name: str) -> float:
    """单朵异火的技能伤害加成（按该朵当前等级，转 empower 原子）。"""
    per_lv = float(PASSIVE.get(name, {}).get("skill_dmg", 0.0))
    lv = min(_max_lv(), lv_of(p, name))
    return per_lv * lv


#: 玩家可见文案的维度口径（不带「core.stats 已实现」类注记）。
#: 除 craft_cd（单位秒）外都是比例，真源存的是小数（0.02=2%），展示时 ×100。
_DIM_TEXT = {
    "regen_hp":  ("脱战回血每级 +{v}%", 100),
    "regen_mp":  ("脱战回斗气每级 +{v}%", 100),
    "craft_cd":  ("炼药冷却每级 -{v} 秒", 1),
    "danwen":    ("丹纹率每级 +{v} 个百分点", 100),
    "lifesteal": ("吸血每级 +{v}%", 100),
    "skill_dmg": ("技能伤害每级 +{v}%", 100),
}


def passive_lines(name: str) -> list[str]:
    """本模块负责的**新增**被动描述（既有五火的老被动由 flame_skills 继续提供）。

    数值来自 :data:`PASSIVE` 唯一真源；比例维度 ×100 转成玩家读的百分数，
    杜绝「存 0.02、卡面写 0.02%」的十倍差。
    """
    out = []
    for dim, per_lv in (PASSIVE.get(name) or {}).items():
        spec = _DIM_TEXT.get(dim)
        if not spec:
            continue
        tmpl, scale = spec
        shown = "%g" % (float(per_lv) * scale)
        out.append(tmpl.format(v=shown))
    return out


def _self_test() -> int:
    ok, fail = 0, []

    def chk(label, fn):
        nonlocal ok
        try:
            fn(); ok += 1; print("PASS", label)
        except Exception as e:  # noqa: BLE001
            fail.append(label); print("FAIL", label, "->", type(e).__name__, e)

    def t_no_double_source():
        # 既有五火的老维度不许出现在新表（避免双真源）
        for name in ("青莲地心火", "陨落心炎", "三千焱炎火", "净莲妖火"):
            d = PASSIVE[name]
            assert "mp_max" not in d and "exp" not in d
            assert "crit" not in d and "dodge" not in d and "lifesteal" not in d

    def t_story_养():
        assert all(n in STORY_FLAMES for n in
                   ("虚无吞炎", "金帝焚天炎", "生灵之焱", "骨灵冷火",
                    "九龙雷罡火", "九幽金祖火", "火山石焰"))
        assert all(int(r["need"]) > 0 for r in STORY_FLAMES.values())

    def t_lv_cap():
        p = {"flames": {"虚无吞炎": 99}}
        assert skill_dmg_bonus(p, "虚无吞炎") == 0.020 * _max_lv()

    def t_empty():
        assert craft_cd_bonus({}) == 0.0
        assert danwen_bonus({}) == 0.0
        assert lifesteal_bonus({}) == 0.0
        assert regen_hp({}, 1000, 0.04) == 40

    def t_text():
        lines = passive_lines("生灵之焱")
        assert any("炼药冷却" in x for x in lines) and any("丹纹率" in x for x in lines)

    def t_tools_覆盖():
        assert len(TOOL_FLAMES) == 21
        assert all(n in PASSIVE for n in TOOL_FLAMES), "工具火漏进 PASSIVE 表"
        assert all(passive_lines(n) for n in TOOL_FLAMES), "工具火没有补偿文案"

    def t_tools_无skill_dmg():
        # 工具火没有主动技载体，给 skill_dmg 等于卡面说加成却没技能吃到
        for name in TOOL_FLAMES:
            assert "skill_dmg" not in PASSIVE[name], name

    chk("既有维度不双真源", t_no_double_source)
    chk("七朵剧情火可养数据齐", t_story_养)
    chk("21朵工具火覆盖", t_tools_覆盖)
    chk("工具火不给skill_dmg", t_tools_无skill_dmg)
    chk("等级封顶", t_lv_cap)
    chk("空火逐字节不变", t_empty)
    chk("玩家可见文案", t_text)
    print("=" * 60)
    print("FLAME_PASSIVE_TOTAL=7 PASSED=%d FAILED=%d" % (ok, len(fail)))
    return 0 if not fail else 1


if __name__ == "__main__":
    import sys
    sys.exit(_self_test())
