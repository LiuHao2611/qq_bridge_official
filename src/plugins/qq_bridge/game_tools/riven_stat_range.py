# -*- coding: utf-8 -*-
"""game_tools/riven_stat_range.py —— 口令「紫卡词条范围 <武器> [组合] [词条]」。

参考卡：Rabbit「紫卡词条范围」（1029×2300），四种紫卡组合胶囊 +
正面词条 / 融合词条·正面 / 负面词条 三张双列表，列出**满级卡面波动范围**。

## 数值口径（唯一真源，零硬编码结论）
  * 基础值：``data/warframe_items/riven_stat_base.json``（DE 官方导出派生，7 类武器）。
  * 公式（与 ``riven.py`` / ``riven_card.py`` 同源，koishi 校验过）：
        standard = base × 1.2(现行统一倾向) × factor
        range    = standard × [0.9, 1.1]      # 显示时按大小排序
    factor 按组合：2正 0.99 / 2正1负 1.2375·-0.495 /
                  3正 0.75 / 3正1负 0.9375·-0.75。
  * 派系伤害在卡面是**乘子**：显示 ``1 + standard×[0.9,1.1]``（0.55×~0.64×）。
  * 中文词条名以参考卡逐字为准（Melee）；其他类别回落到 WFM 属性快照中文名。
  * 「融合词条·正面」= 参考卡划分的 14 条（复合元素/新派系/近战专属正面），
    这份划分来自用户提供的参考卡，不是猜。
  * 每条范围都可由上面公式复算；失败（武器/类别不收录）显式返回 error，不编造。
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from . import warframe
from . import riven_recommend_attrs as attrs

_ROOT = Path(__file__).resolve().parents[4]
_ITEMS = _ROOT / "data" / "warframe_items"
_BASE = _ITEMS / "riven_stat_base.json"
_DISP = _ITEMS / "riven_disp.json"

#: 现行 DE 统一倾向（44.1.3 起，与 warframe.RIVEN_DISPOSITION 同源）
DISP = 1.2
#: 参考卡四种组合：key / 胶囊文字 / 正面系数 / 负面系数
COMBOS = (
    {"key": "2+", "label": "二正 · 2+", "buff": 0.99, "curse": 0.0},
    {"key": "2+1-", "label": "二正一负 · 2+1-", "buff": 1.2375, "curse": -0.495},
    {"key": "3+", "label": "三正 · 3+", "buff": 0.75, "curse": 0.0},
    {"key": "3+1-", "label": "三正一负 · 3+1-", "buff": 0.9375, "curse": -0.75},
)
DEFAULT_COMBO = "3+1-"

#: DE 基础属性名 → WFM slug（49 条全量，逐条与 wfm_riven_attrs 快照核对）
_KEY_SLUG = {
    "Additional Combo Count Chance": "chance_to_gain_extra_combo_count",
    "Ammo Efficiency": "ammo_efficiency",
    "Ammo Maximum": "ammo_maximum",
    "Blast Damage": "blast",
    "Chance to Gain Combo Count": "chance_to_gain_combo_count",
    "Cold Damage": "cold_damage",
    "Combo Duration": "combo_duration",
    "Corrosive Damage": "corrosive",
    "Critical Chance": "critical_chance",
    "Critical Chance for Slide Attack": "critical_chance_on_slide_attack",
    "Critical Damage": "critical_damage",
    "Damage": "base_damage_/_melee_damage",
    "Damage to Corpus": "damage_vs_corpus",
    "Damage to Grineer": "damage_vs_grineer",
    "Damage to Infested": "damage_vs_infested",
    "Damage to Orokin": "damage_to_orokin",
    "Damage to Scaldra": "damage_to_scaldra",
    "Damage to Techrot": "damage_to_techrot",
    "Electricity Damage": "electric_damage",
    "Finisher Damage": "finisher_damage",
    "Fire Rate / Attack Speed": "fire_rate_/_attack_speed",
    "Gas Damage": "gas",
    "Heat Damage": "heat_damage",
    "Heavy Attack Efficiency": "channeling_efficiency",
    "Heavy Attack Wind Up Speed": "heavy_attack_wind_up_speed",
    "Impact Damage": "impact_damage",
    "Initial Combo": "channeling_damage",
    "Magazine Capacity": "magazine_capacity",
    "Magazine Reloaded/s when Holstered": "magazine_reloaded_s_when_holstered",
    "Magnetic Damage": "magnetic",
    "Melee Damage on Heavy Attack": "melee_damage_on_heavy_attack",
    "Multishot": "multishot",
    "Projectile Speed": "projectile_speed",
    "Punch Through": "punch_through",
    "Puncture Damage": "puncture_damage",
    "Radiation Damage": "radiation",
    "Range": "range",
    "Reload Speed": "reload_speed",
    "Slam Attack Damage": "slam_attack_damage",
    "Slash Damage": "slash_damage",
    "Status Chance": "status_chance",
    "Status Damage": "status_damage",
    "Status Duration": "status_duration",
    "Toxin Damage": "toxin_damage",
    "Viral Damage": "viral",
    "Weak Point Critical Chance": "weak_point_critical_chance",
    "Weak Point Damage": "weak_point_damage",
    "Weapon Recoil": "recoil",
    "Zoom": "zoom",
}

#: 参考卡「融合词条·正面」14 条（招架角度在 DE 表里缺项，基础值取连击持续时间 8.1）
FUSION_SLUGS = frozenset({
    "blast", "corrosive", "gas", "magnetic", "radiation", "viral",
    "damage_to_orokin", "damage_to_scaldra", "damage_to_techrot",
    "status_damage", "heavy_attack_wind_up_speed",
    "melee_damage_on_heavy_attack", "slam_attack_damage", "parry_angle",
})
#: 参考卡逐字中文名（Melee）；其他类别用 WFM 快照 zh
_REF_ZH = {
    "base_damage_/_melee_damage": "近战伤害", "damage_vs_corpus": "对 Corpus 的伤害",
    "damage_vs_grineer": "对 Grineer 的伤害", "damage_vs_infested": "对 Infested 的伤害",
    "channeling_damage": "初始连击", "combo_duration": "连击持续时间",
    "critical_chance_on_slide_attack": "滑行攻击暴击几率",
    "heat_damage": "火焰伤害", "fire_rate_/_attack_speed": "攻击速度",
    "toxin_damage": "毒素伤害", "range": "攻击范围", "status_chance": "触发几率",
    "chance_to_gain_extra_combo_count": "额外连击数几率",
    "critical_chance": "暴击率", "critical_damage": "暴击伤害",
    "cold_damage": "冰冻伤害", "channeling_efficiency": "重击效率",
    "electric_damage": "电击伤害", "finisher_damage": "处决伤害",
    "impact_damage": "冲击伤害", "puncture_damage": "穿刺伤害",
    "slash_damage": "切割伤害", "status_duration": "触发时间",
    "chance_to_gain_combo_count": "的几率来获得连击数",
    "blast": "爆炸伤害", "damage_to_orokin": "对奥罗金的伤害",
    "damage_to_techrot": "对科腐者的伤害", "heavy_attack_wind_up_speed": "重击准备速度",
    "melee_damage_on_heavy_attack": "在重击时的近战伤害",
    "radiation": "辐射伤害", "status_damage": "异常状态伤害",
    "corrosive": "腐蚀伤害", "damage_to_scaldra": "对炽蛇军的伤害",
    "gas": "毒气伤害", "magnetic": "磁力伤害", "parry_angle": "招架角度",
    "slam_attack_damage": "震地攻击伤害", "viral": "病毒伤害",
}
#: 参考卡左/右列顺序（slug），其余类别沿用 DE 表顺序
_REF_ORDER = {
    "pos_left": ["damage_vs_corpus", "damage_vs_infested", "channeling_damage",
                 "combo_duration", "critical_chance_on_slide_attack",
                 "base_damage_/_melee_damage", "heat_damage", "fire_rate_/_attack_speed",
                 "toxin_damage", "range", "status_chance",
                 "chance_to_gain_extra_combo_count"],
    "pos_right": ["damage_vs_grineer", "cold_damage", "channeling_efficiency",
                  "critical_chance", "critical_damage", "electric_damage",
                  "finisher_damage", "impact_damage", "puncture_damage",
                  "slash_damage", "status_duration"],
    "fus_left": ["blast", "damage_to_orokin", "damage_to_techrot",
                 "heavy_attack_wind_up_speed", "melee_damage_on_heavy_attack",
                 "radiation", "status_damage"],
    "fus_right": ["corrosive", "damage_to_scaldra", "gas", "magnetic",
                  "parry_angle", "slam_attack_damage", "viral"],
    "neg_left": ["damage_vs_corpus", "damage_vs_infested", "combo_duration",
                 "critical_chance_on_slide_attack", "base_damage_/_melee_damage",
                 "fire_rate_/_attack_speed", "puncture_damage", "slash_damage",
                 "status_duration"],
    "neg_right": ["damage_vs_grineer", "channeling_efficiency", "critical_chance",
                  "critical_damage", "finisher_damage", "impact_damage",
                  "range", "status_chance", "chance_to_gain_combo_count"],
}
#: 类别短名（参考卡胶囊左上「近战」）
_CAT = {"Melee": "近战", "Zaw": "近战", "Rifle": "主武器", "Shotgun": "主武器",
        "Pistol": "副武器", "Kitgun": "副武器", "Archgun": "空战"}
_FACTION = {"damage_vs_corpus", "damage_vs_grineer", "damage_vs_infested",
            "damage_to_orokin", "damage_to_scaldra", "damage_to_techrot"}
_SEC = {"combo_duration"}
_METER = {"range"}
#: 参考卡无单位：初始连击 / 获得连击数的几率 / 招架角度
_PLAIN = {"channeling_damage", "chance_to_gain_combo_count", "parry_angle"}
#: 参考卡注释里的筛选短名（用户可用具体词条筛选）
_ALIASES = {
    "base_damage_/_melee_damage": "基伤", "multishot": "多重",
    "critical_chance": "暴率", "critical_damage": "暴伤",
    "status_chance": "触发", "blast": "爆炸", "gas": "毒气",
    "viral": "病毒", "corrosive": "腐蚀", "magnetic": "磁力",
    "radiation": "辐射", "heat_damage": "火伤", "cold_damage": "冰伤",
    "electric_damage": "电伤", "toxin_damage": "毒伤",
}
#: 参考卡示例「基多暴爆炸毒气毒3+1-」用单字缩写，逐字匹配筛选串
_SHORT_ALIAS = {
    "base_damage_/_melee_damage": "基", "multishot": "多",
    "critical_chance": "暴", "critical_damage": "暴", "blast": "爆",
    "gas": "毒", "viral": "毒", "toxin_damage": "毒", "heat_damage": "火",
    "cold_damage": "冰", "electric_damage": "电", "corrosive": "腐",
    "magnetic": "磁", "radiation": "辐", "status_chance": "触",
}


def _load(path: Path) -> dict:
    with path.open(encoding="utf-8") as f:
        return json.load(f)


def _fmt(lo: float, hi: float, slug: str) -> str:
    """按单位输出参考卡范围文本（Python %.1f 的银行家舍入与参考卡一致）。"""
    if slug in _FACTION:
        return "%.2f×~%.2f×" % (1.0 + lo, 1.0 + hi)
    if slug in _SEC:
        return "%+.1fs~%+.1fs" % (lo, hi)
    if slug in _METER:
        return "%+.1fm~%+.1fm" % (lo, hi)
    if slug in _PLAIN:
        return "%+.1f~%+.1f" % (lo, hi)
    return "%+.1f%%~%+.1f%%" % (lo, hi)


def _range(base: float, factor: float, slug: str) -> str:
    mid = float(base) * DISP * float(factor)
    a, b = sorted((mid * 0.9, mid * 1.1))
    return _fmt(a, b, slug)


def _zh(slug: str, cat: str) -> str:
    if cat == "近战" and slug in _REF_ZH:
        return _REF_ZH[slug]
    try:
        rec = attrs.load_attrs().get("by_slug", {}).get(slug) or {}
    except Exception:
        rec = {}
    return rec.get("zh") or _REF_ZH.get(slug) or slug


def _base_rows(type_: str, factor: float, cat: str) -> dict[str, tuple[str, str]]:
    table = dict(_load(_BASE).get(type_) or {})
    if type_ in ("Melee", "Zaw"):
        table.setdefault("Parry Angle", table.get("Combo Duration", 8.1))
    out: dict[str, tuple[str, str]] = {}
    for key, base in table.items():
        slug = _KEY_SLUG.get(key) or ("parry_angle" if key == "Parry Angle" else "")
        if not slug:
            continue
        out[slug] = (_zh(slug, cat), _range(base, factor, slug))
    return out


def _ordered(slugs: list[str], rows: dict[str, tuple[str, str]]) -> list[dict]:
    """只输出给定顺序里存在的行；多余行不得串到另一列（参考卡列数固定）。"""
    seen = set()
    ordered = []
    for s in slugs:
        if s in rows and s not in seen:
            ordered.append(s)
            seen.add(s)
    return [{"slug": s, "name": rows[s][0], "range": rows[s][1]} for s in ordered]


def _split(rows: dict[str, tuple[str, str]], cat: str, which: str) -> dict:
    try:
        positive_only = {s for s, r in attrs.load_attrs().get("by_slug", {}).items()
                         if r.get("positive_only")}
    except Exception:
        positive_only = set()
    is_melee = cat == "近战"
    fus = [s for s in rows if s in FUSION_SLUGS]
    # 参考卡正面表未列「获得连击数的几率」（该词条只在负面表出现），严格照卡
    normal = [s for s in rows if s not in FUSION_SLUGS
              and s != "chance_to_gain_combo_count"]
    neg = [s for s in rows if s not in FUSION_SLUGS and s not in positive_only]
    if is_melee:
        key_l, key_r = {
            "pos": ("pos_left", "pos_right"), "fus": ("fus_left", "fus_right"),
            "neg": ("neg_left", "neg_right"),
        }[which]
        return {
            "left": _ordered(_REF_ORDER[key_l],
                             {s: rows[s] for s in (normal if which == "pos"
                                                   else fus if which == "fus" else neg)}),
            "right": _ordered(_REF_ORDER[key_r],
                              {s: rows[s] for s in (normal if which == "pos"
                                                    else fus if which == "fus" else neg)}),
        }
    half = (len(normal if which == "pos" else fus if which == "fus" else neg) + 1) // 2
    src = normal if which == "pos" else fus if which == "fus" else neg
    half = max(1, half)
    return {"left": _ordered(src[:half], {s: rows[s] for s in src}),
            "right": _ordered(src[half:], {s: rows[s] for s in src})}


def _filter_rows(tables: dict, filt: str) -> dict:
    f = re.sub(r"[\s\"'，,、]", "", filt or "").replace("伤害", "")
    if not f:
        return tables
    out = {}
    for name, cols in tables.items():
        new = {}
        for side, rows in cols.items():
            hit = []
            for r in rows:
                zh = re.sub(r"[\s]", "", r["name"]).replace("伤害", "")
                alias = _ALIASES.get(r["slug"], "")
                short = _SHORT_ALIAS.get(r["slug"], "")
                if (f and f in zh) or (alias and alias in f) or (short and short in f):
                    hit.append(r)
            new[side] = hit
        out[name] = new
    return out


def range_data(query: str) -> dict:
    """口令数据。``query`` = 「战争之剑 [2+|2+1-|3+|3+1-] [词条筛选]」。"""
    q = (query or "").strip()
    combo = DEFAULT_COMBO
    m = re.search(r"(2\+1-|3\+1-|2\+|3\+)\s*$", q)
    if m:
        combo = m.group(1)
        q = q[:m.start()].strip()
    if not q:
        return {"status": "error", "msg": "格式：紫卡词条范围 <武器> [2+/2+1-/3+/3+1-] [词条]"}
    # 武器名可能带空格（Rubico Prime），按「最长可解析前缀」切出武器 + 词条筛选串
    parts = q.split()
    weapon_q, info, filt = q, {}, ""
    for i in range(len(parts), 0, -1):
        cand = " ".join(parts[:i])
        got = warframe._resolve_weapon(cand) or {}
        if got.get("type"):
            weapon_q, info = cand, got
            filt = " ".join(parts[i:])
            break
    type_ = info.get("type") or ""
    if not type_ or type_ not in _CAT:
        return {"status": "error", "msg": "未收录该武器：%s（例：紫卡词条范围 战争之剑）" % q}
    sel = next((c for c in COMBOS if c["key"] == combo), None)
    if sel is None:
        return {"status": "error", "msg": "未知组合：%s（可用 2+ / 2+1- / 3+ / 3+1-）" % combo}
    cat = _CAT[type_]
    rows = _base_rows(type_, sel["buff"], cat)
    neg_rows = _base_rows(type_, sel["curse"], cat)
    tables = {
        "pos": _split(rows, cat, "pos"),
        "fus": _split(rows, cat, "fus"),
        # 2+ / 3+ 没有负面位，不能造出 +0.0% 的假负面范围
        "neg": _split(neg_rows, cat, "neg") if sel["curse"] else {"left": [], "right": []},
    }
    tables = _filter_rows(tables, filt)
    return {
        "status": "ok",
        "weapon": info.get("zh") or q.split()[0],
        "weapon_en": info.get("en") or "",
        "cat": cat,
        "disposition": DISP,
        "combo": combo,
        "combos": [{"key": c["key"], "label": c["label"], "selected": c["key"] == combo}
                   for c in COMBOS],
        "tables": tables,
        "notes": [
            "以上为满级紫卡的卡面范围；融合词条同一张卡最多保留一项。",
            "当前武器已统一为[%s]类倾向，可以直接按类型查询." % cat,
            '你可以使用"2+"、"2+1-"、"3+"、"3+1-"来获得不同组合的范围，例如"紫卡词条范围 近战 2+"',
            '使用具体词条可以直接筛选你想看到的词条，例如 "紫卡词条范围 绝路 基多暴爆炸毒气毒3+1-".',
        ],
    }
