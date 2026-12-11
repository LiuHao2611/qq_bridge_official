# -*- coding: utf-8 -*-
"""mod_wiki —— `wk <MOD名>` 的离线数据出口（照用户截图版式做数据卡）。

数据真源（全部本机快照，零外呼，查得快也不会因为断网变成「查不到」）：

* ``data/warframe_items/Mods.json``
    WFCD warframe-items 的官方导出：每张 MOD 的 ``levelStats``（每级效果）、
    ``fusionLimit``（最高等级）、``baseDrain``（基础消耗）、``polarity``、
    ``rarity``、``tradable`` / ``transmutable``、``introduced``（推出批次）。
* ``data/warframe_items/mod_full.json``
    仓库已有的中文整理表：``zh`` 中文名、``type`` 中文类型、``rarity`` 中文稀有度、
    ``max`` 满级效果（中文）。中文名与满级效果以它为准，不自己造句。
* ``data/warframe_items/drop_data/missionRewards.json``
    官方掉落表：星球 → 节点 → 游戏模式 → 轮次 → 奖励（含几率）。
* ``data/warframe_items/drop_data/enemyModTables.json``
    官方掉落表：敌人 → 掉落表几率 + 该 MOD 物品几率。
* ``data/warframe_items/dict.zh.json``
    DE 语言表，取星球中文名（节点名官方没本地化，保留英文原样）。

口径（与用户截图对齐，不硬造）：

* 任务表：按「游戏模式 + 轮次 + 几率」聚合，节点列用「节点，星球中文名」；
  截图按 1/2/3 级任务拆分，官方数据里没有「级」字段，故同一几率合并成一行，
  数值与截图逐项一致（防御 B 1.47% / 生存 B 7.69% / 间谍 C 8.6% / 拦截 B 7.14%）。
* 敌人表：``合计几率 = 掉落表几率 × 物品几率``、``期望击杀 = 100 ÷ 合计``、
  ``平均每次判定 = 合计 ÷ 100``，与截图算法一致（电击爬行者 3%×5.53%=0.1659%，
  期望 603）。
* 截图里来自 wiki 正文的「备注 / 互斥MOD / 图库」没有可达真源（灰机站对本机
  403），**不写、不编**；卡片只呈现能验证的字段。
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

_DATA_DIR = Path(__file__).resolve().parents[4] / "data" / "warframe_items"
CARD_TITLE = "MOD 图鉴"

#: 星球中文名：字典表能对上的优先，对不上的用游戏内通用译名（人工白名单）
_PLANET_ZH = {
    "Earth": "地球", "Mercury": "水星", "Venus": "金星", "Mars": "火星",
    "Phobos": "火卫一", "Ceres": "谷神星", "Jupiter": "木星", "Europa": "欧罗巴",
    "Saturn": "土星", "Uranus": "天王星", "Neptune": "海王星", "Pluto": "冥王星",
    "Sedna": "赛德娜", "Eris": "阋神星", "Void": "虚空", "Lua": "月球",
    "Deimos": "火卫二", "Kuva Fortress": "赤毒要塞", "Duviri": "双衍王境",
    "Zariman": "扎里曼", "Höllvania": "霍勒瓦尼亚", "Sanctuary": "圣所",
    "Veil Proxima": "幕障星区", "Dark Refractory, Deimos": "火卫二·暗礁",
}

#: 任务模式中文（游戏内通用译名；表里没有的原样显示英文，不瞎译）
_MODE_ZH = {
    "Survival": "生存", "Defense": "防御", "Excavation": "挖掘", "Interception": "拦截",
    "Spy": "间谍", "Capture": "捕获", "Sabotage": "破坏", "Rescue": "救援",
    "Mobile Defense": "移动防御", "Defection": "叛逃", "Disruption": "中断",
    "Assassination": "刺杀", "Exterminate": "歼灭", "Arena": "竞技场",
    "Pursuit": "追击", "Rush": "突袭", "Skirmish": "遭遇战", "Alchemy": "炼金",
    "The Circuit": "无尽回廊", "Normal": "无尽回廊", "Hard": "钢铁无尽回廊",
    "Void Flood": "虚空洪流", "Void Cascade": "虚空瀑流", "Void Armageddon": "虚空决战",
    "Ascension": "飞升", "Shrine Defense": "圣坛防御", "Infested Salvage": "异变回收",
    "Sanctuary Onslaught": "圣殿突袭", "Caches": "藏匿处", "Conclave": "武形秘仪",
    "Legacyte Harvest": "遗产收割", "Follie's Hunt": "福利的狩猎",
    "The Perita Rebellion": "佩里塔叛乱",
}

_POLARITY_NAME = {
    "madurai": "Madurai", "naramon": "Naramon", "vazarin": "Vazarin",
    "zenurik": "Zenurik", "umbra": "Umbra", "unairu": "Unairu",
    "penjaga": "Penjaga", "universal": "万能",
}
_POLARITY_SYM = {
    "madurai": "V", "naramon": "—", "vazarin": "D", "umbra": "U",
    "zenurik": "Z", "unairu": "U", "penjaga": "P",
}

#: 装备槽位中文（compatName 大小写混乱，统一小写比对；查不到就显示原文）
_SLOT_ZH = {
    "warframe": "战甲", "melee": "近战", "pistol": "手枪", "rifle": "步枪",
    "shotgun": "霰弹枪", "parazon": "灭骸之刃", "aura": "光环",
    "archgun": "曲翼枪械", "claws": "利爪", "necramech": "殁世机甲",
    "companion": "同伴", "k-drive": "滑板", "archmelee": "曲翼近战",
    "assault rifle": "突击步枪", "sniper": "狙击枪", "thrown melee": "投掷近战",
    "archwing": "曲翼", "robotic": "机械", "primary": "主武器", "beast": "野兽",
    "hound": "猎犬", "moa": "恐鸟", "tome": "典籍", "sentinel": "守护", "bow": "弓",
}

_NUM_RE = re.compile(r"[-+]?\d+(?:\.\d+)?")


def _read_json(name: str):
    with (_DATA_DIR / name).open("r", encoding="utf-8") as f:
        return json.load(f)


@lru_cache(maxsize=1)
def _mods() -> list[dict]:
    return _read_json("Mods.json")


@lru_cache(maxsize=1)
def _mod_meta() -> dict:
    return _read_json("mod_full.json").get("map") or {}


@lru_cache(maxsize=1)
def _mission_rewards() -> dict:
    return _read_json("drop_data/missionRewards.json").get("missionRewards") or {}


@lru_cache(maxsize=1)
def _enemy_mods() -> list[dict]:
    return _read_json("drop_data/enemyModTables.json").get("enemyModTables") or []


@lru_cache(maxsize=1)
def _dict_zh() -> dict:
    return _read_json("dict.zh.json")


def planet_zh(name: str) -> str:
    n = str(name or "").strip()
    if n in _PLANET_ZH:
        return _PLANET_ZH[n]
    key = "/Lotus/Language/Locations/" + n.replace(" ", "")
    v = _dict_zh().get(key)
    if v and not re.fullmatch(r"[A-Za-z0-9' .\-]+", str(v)):
        return str(v)
    return n


def mode_zh(name: str) -> str:
    n = str(name or "").strip()
    return _MODE_ZH.get(n, n)


def slot_zh(name: str) -> str:
    n = str(name or "").strip().lower()
    return _SLOT_ZH.get(n, str(name or ""))


def _stats_of(entry: dict, rank: int) -> str:
    """取某一级的数值部分（截图「效果」列就是纯数值，如 +15%）。"""
    ls = entry.get("levelStats") or []
    if rank >= len(ls):
        return ""
    vals = []
    for s in ls[rank].get("stats") or []:
        m = _NUM_RE.search(str(s))
        if not m:
            continue
        sign = "+" if "+" in str(s).split(m.group(0))[0][-1:] else ""
        vals.append(sign + m.group(0) + ("%" if "%" in str(s) else ""))
    return " / ".join(vals)


def _levels(entry: dict) -> list[tuple[int, str, int]]:
    top = int(entry.get("fusionLimit") or 0)
    base = int(entry.get("baseDrain") or 0)
    return [(r, _stats_of(entry, r), base + r) for r in range(0, top + 1)]


def _same_name(name: str) -> list[dict]:
    return [m for m in _mods() if str(m.get("name") or "") == name]


def resolve(word: str) -> tuple[str, dict] | None:
    """把玩家输入解析成 (英文键, mod_full 条目)。中文/英文/前缀都认。"""
    w = str(word or "").strip()
    if not w:
        return None
    meta = _mod_meta()
    low = w.lower()
    if low in meta:
        return low, meta[low]
    # 中文名精确 → 英文键
    for key, v in meta.items():
        if str(v.get("zh") or "") == w:
            return key, v
    # 去空格/大小写再试一次（玩家常写「聚精会神 」「Intensify」）
    w2 = re.sub(r"\s+", "", w).lower()
    for key, v in meta.items():
        if re.sub(r"\s+", "", str(v.get("zh") or "")) == w2 or key.replace(" ", "") == w2:
            return key, v
    # 前缀兜底：至少 2 字，命中最短的那个（避免「膛线」命中「并合膛线」）
    cands = []
    for key, v in meta.items():
        zh = str(v.get("zh") or "")
        if len(w) >= 2 and (zh.startswith(w) or key.lower().startswith(low)):
            cands.append((len(zh or key), key, v))
    if cands:
        cands.sort()
        return cands[0][1], cands[0][2]
    return None


def _mission_rows(en_name: str, limit: int = 14) -> list[dict]:
    groups: dict[tuple, list[tuple[str, str]]] = {}
    for planet, nodes in _mission_rewards().items():
        if not isinstance(nodes, dict):
            continue
        for node, info in nodes.items():
            if not isinstance(info, dict):
                continue
            rw = info.get("rewards")
            pairs: list[list] = []
            if isinstance(rw, dict):
                for rot, lst in rw.items():
                    if isinstance(lst, list):
                        pairs.append((rot, lst))
            elif isinstance(rw, list):
                pairs.append(("", rw))
            for rot, lst in pairs:
                for it in lst:
                    if isinstance(it, dict) and it.get("itemName") == en_name:
                        key = (info.get("gameMode") or "", rot or "", float(it.get("chance") or 0))
                        groups.setdefault(key, []).append((node, planet))
    rows = []
    for (mode, rot, chance), nodes in groups.items():
        rows.append({
            "mode": mode_zh(mode), "rot": rot, "chance": chance,
            "count": 1, "avg": chance / 100.0,
            "nodes": [{"node": n, "planet": planet_zh(p)} for n, p in nodes],
        })
    rows.sort(key=lambda r: -r["chance"])
    return rows[:limit]


def _enemy_rows(en_name: str, limit: int = 10) -> list[dict]:
    rows = []
    for e in _enemy_mods():
        for m in e.get("mods") or []:
            if not isinstance(m, dict) or m.get("modName") != en_name:
                continue
            try:
                t = float(e.get("enemyModDropChance") or 0)
                c = float(m.get("chance") or 0)
            except (TypeError, ValueError):
                continue
            total = t * c / 100.0
            rows.append({
                "name": str(e.get("enemyName") or ""),
                "table": t, "item": c, "total": total,
                "kill": (100.0 / total) if total else 0.0,
            })
    rows.sort(key=lambda r: -r["total"])
    return rows[:limit]


def _polarity(raw: str) -> tuple[str, str]:
    k = str(raw or "").strip().lower()
    return _POLARITY_NAME.get(k, str(raw or "—")), _POLARITY_SYM.get(k, "")


def text_dump(data: dict) -> str:
    """出图失败时的纯文本兜底：只放验证过的字段，不注水。"""
    if not data:
        return "没找到这张 MOD。"
    lines = ["【%s】%s" % (data.get("zh") or "", data.get("en") or "")]
    meta = [x for x in (data.get("slot"), data.get("type"), data.get("rarity")) if x]
    if meta:
        lines.append("｜".join(meta))
    if data.get("polarity"):
        lines.append("极性：" + str(data["polarity"]) + "　最高等级：" + str(data.get("max_rank") or 0)
                     + "　基础消耗：" + str(data.get("base_drain") or 0))
    if data.get("max_effects"):
        lines.append("满级效果：" + "、".join(str(x) for x in data["max_effects"]))
    rows = data.get("missions") or []
    if rows:
        lines.append("任务掉落（前 5）：")
        for m in rows[:5]:
            lines.append("  · %s %s %s，平均 %.4f" % (m.get("mode"), m.get("rot") or "—",
                                                   _fmt_pct(m.get("chance")), float(m.get("avg") or 0)))
    enemies = data.get("enemies") or []
    if enemies:
        lines.append("敌人掉落（前 5）：")
        for e in enemies[:5]:
            lines.append("  · %s %s（掉落表 %s × 物品 %s = %s）"
                         % (e.get("name"), _fmt_pct(e.get("total"), 4),
                            _fmt_pct(e.get("table")), _fmt_pct(e.get("item")),
                            _fmt_pct(e.get("total"), 4)))
    return "\n".join(lines)


def _fmt_pct(v, digits: int = 2) -> str:
    return ("%." + str(digits) + "f%%") % float(v or 0)


def build(word: str) -> dict | None:
    """给模板用的完整数据；查不到返回 None（调用方回文本，绝不假装有）。"""
    hit = resolve(word)
    if not hit:
        return None
    key, meta = hit
    entries = _same_name(str(meta.get("name") or key)) or []
    if not entries:
        # mod_full 的 key 是英文原名小写；Mods.json 的 name 可能带前缀差异
        entries = [m for m in _mods() if str(m.get("name") or "").lower() == key]
    main = max(entries, key=lambda m: int(m.get("fusionLimit") or 0)) if entries else None
    flawed = next((m for m in entries if "Beginner" in str(m.get("uniqueName") or "")), None)

    pol_name, pol_sym = _polarity((main or {}).get("polarity") or meta.get("polarity") or "")
    intro = (main or {}).get("introduced") or {}
    data = {
        "card": CARD_TITLE,
        "zh": str(meta.get("zh") or key),
        "en": str((main or {}).get("name") or meta.get("name") or key),
        "type": str(meta.get("type") or ""),
        "slot": slot_zh((main or {}).get("compatName") or ""),
        "rarity": str(meta.get("rarity") or ""),
        "polarity": pol_name + (("（%s）" % pol_sym) if pol_sym else ""),
        "max_rank": int((main or {}).get("fusionLimit") or 0),
        "base_drain": int((main or {}).get("baseDrain") or 0),
        "tradable": bool((main or {}).get("tradable")),
        "transmutable": bool((main or {}).get("transmutable")),
        "intro": str(intro.get("name") or ""),
        "intro_date": str(intro.get("date") or ""),
        "max_effects": list(meta.get("max") or []),
        "levels": _levels(main) if main else [],
        "flawed_levels": _levels(flawed) if flawed else [],
        "missions": _mission_rows(str((main or {}).get("name") or key)),
        "enemies": _enemy_rows(str((main or {}).get("name") or key)),
    }
    return data
