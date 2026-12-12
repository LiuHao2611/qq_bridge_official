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
* ``data/warframe_items/drop_data/transientRewards.json``
    官方掉落表的**活动维度**：objectiveName（噩梦模式 / 仲裁 / 虚空风暴 / 双衍回廊 …）
    → 轮次 → 奖励。星图节点表达不了的活动掉落全在这里（``重锤射击`` 的
    噩梦模式 A 轮 1.01% 就只在这个文件里）。
* ``data/warframe_items/drop_data/enemyModTables.json``
    官方掉落表：敌人 → 掉落表几率 + 该 MOD 物品几率。
* ``Mods.json`` 每条自带的 ``drops[]``
    上面几张表的扁平汇总，``location`` 形如 ``Ceres/Seimeni (Defense), Rotation B``
    或 ``Arbitrations``；前两张表都没命中时用它兜底（派系 / 特殊活动）。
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
    "Veil Proxima": "幕障星区", "Veil": "幕障星区", "Dark Refractory, Deimos": "火卫二·暗礁",
    "Earth Proxima": "地球比邻星", "Venus Proxima": "金星比邻星",
    "Saturn Proxima": "土星比邻星", "Neptune Proxima": "海王星比邻星",
    "Pluto Proxima": "冥王星比邻星",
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

#: 活动名中文（transientRewards 的 objectiveName / drops 里的活动 location）。
#: 只写游戏内确认过的译名；拿不准的原样保留英文，不硬译。
_OBJECTIVE_ZH = {
    "Arbitrations": "仲裁",
    "Nightmare Mode Rewards": "噩梦模式",
    "Derelict Vault": "遗迹宝库",
    "Kuva Siphon": "赤毒虹吸器",
    "Kuva Flood": "赤毒洪流",
    "Fomorian Sabotage": "巨人战舰破坏",
    "Razorback": "利刃豺狼",
    "Granum Void": "格拉努虚空",
    "Extended Granum Void": "扩展格拉努虚空",
    "Nightmare Granum Void": "噩梦格拉努虚空",
    "Duviri Circuit": "无尽回廊",
    "Duviri Full Experience": "双衍王境",
    "Eidolon Teralyst": "夜灵兆力使",
    "Eidolon Gantulyst": "夜灵巨力使",
    "Eidolon Hydrolyst": "夜灵水力使",
}
#: 「Xxx (Steel Path)」统一收成「Xxx（钢铁）」
_SP_SUFFIX = " (Steel Path)"
_SP_ZH = "（钢铁）"

#: 官方语言表里查不到的少量敌人/节点/精炼状态中文（游戏内确认译名，不硬译）。
#: 只写有把握的；其余原样保留英文，由 zh_text() 兜底查官方 dict.zh.json。
_EXTRA_ZH = {
    # 中断任务爆破型敌人（dict.zh.json key = /Enemies/Disruption{Boiler,Charger,Juggernaut}Name）
    "Demolisher Boiler": "爆破型痈裂者", "Demolisher Charger": "爆破型执法员",
    "Demolisher Juggernaut": "爆破型巨兽",
    # 常见节点名（官方语言表无短条目，玩家/中文客户端通用译名）
    "Fossa": "福萨", "Seimeni": "塞梅尼", "Cetus": "希图斯",
    # 遗物精炼等级（游戏内通用译名）
    "Intact": "完好", "Exceptional": "优良", "Flawless": "无瑕", "Radiant": "璀璨",
    # 任务/活动来源里的 NPC、任务名（官方 dict.zh.json 确认：
    # /Glyphs/CephalonSimarisGlyphName=中枢 Simaris、/G1Quests/GolemQuestTitle=Jordas 枢律、
    # /Items/GolemAssassinateKey=Jordas 魔像 刺杀）。按整短语替换，见 act_zh()。
    "Cephalon Simaris": "中枢 Simaris",
    "Complete The Jordas Precept": "完成《Jordas 枢律》",
    "Jordas Golem": "Jordas 魔像",
    "The Jordas Precept": "《Jordas 枢律》",
}

#: 任务/活动来源短语（长串先替换，短串后替换）。ACT_ZH 用整词，避免把
#: 任务名里的普通英文单词（如 Complete）误翻到别处。
_ACT_ZH = (
    ("Complete The Jordas Precept", "完成《Jordas 枢律》"),
    ("Cephalon Simaris", "中枢 Simaris"),
    ("Jordas Golem Assassinate", "Jordas 魔像 刺杀"),
    ("Jordas Golem", "Jordas 魔像"),
    ("Assassinate", "刺杀"),
    ("Sorties", "仲裁"),
    ("Operational Supply", "行动补给"),
    ("Corrupted Vor", "腐化沃夫"),
    # 🚨 Temporal ≠ Deep：灰机 wiki「辐照赋能」页把 Temporal Archimedea 的三档奖励写作
    # 「时光科研奥秘/黄金/白银奖励」，而「深层科研」是 Deep Archimedea（多阶段任务，
    # 英择谛实验室）。上一版把 Temporal 误翻成「深层科研」，2026-12-11 修正。
    ("Temporal Archimedea Arcane Rewards", "时光科研·赋能奖励"),
    ("Temporal Archimedea Silver Rewards", "时光科研·白银奖励"),
    ("Temporal Archimedea Gold Rewards", "时光科研·黄金奖励"),
    ("Temporal Archimedea", "时光科研"),
    ("Deep Archimedea Arcane Rewards", "深层科研·赋能奖励"),
    ("Deep Archimedea Arcane", "深层科研·赋能"),
    ("Deep Archimedea Silver Rewards", "深层科研·白银奖励"),
    ("Deep Archimedea Gold Rewards", "深层科研·黄金奖励"),
    ("Deep Archimedea", "深层科研"),
    # Netracell = 衰教室（灰机 wiki 页面标题「衰教室」，位于英择谛实验室）；
    # Coffer = 宝匣。`Entrati Netracell Coffer (Level 0 - 100)` 是赋能来源之一。
    ("Entrati Netracell Coffer", "英择谛衰教室宝匣"),
    ("Entrati Netracell", "英择谛衰教室"),
    ("Netracell Coffer", "衰教室宝匣"),
    ("Netracell", "衰教室"),
    ("Entrati", "英择谛"),
)


@lru_cache(maxsize=1024)
def act_zh(name: str) -> str:
    """把官方掉落表里的「任务/活动/NPC」来源串翻成官方中文。

    这类来源形如 ``Cephalon Simaris, Complete The Jordas Precept``、
    ``Jordas Golem Assassinate``，不是节点也不是敌人名，zh_text() 的 key 构造
    翻不动。这里按 :data:`_ACT_ZH` 的长短语优先替换；未登记的部分保持英文
    （如「Hidden Messages」官方表无中文，不硬译）。
    """
    s = str(name or "").strip()
    if not s:
        return s
    for en, zh in _ACT_ZH:
        if en in s:
            s = s.replace(en, zh)
    # 等级括号：`(Level 0 - 100)` → `（等级 0-100）`（衰教室宝匣等来源带这个尾缀）
    s = re.sub(r"\(\s*Level\s*(\d+)\s*-\s*(\d+)\s*\)",
               r"（等级 \1-\2）", s, flags=re.I)
    # 全角括号前不留半角空格（替换后形如「英择谛衰教室宝匣 （等级 0-100）」）
    s = re.sub(r"\s+(?=（)", "", s)
    return s.strip()

#: 官方 dict.zh.json 的 key 前缀——zh_text() 按这些拼 key 逐个查，只认含中文的值。
_ZH_KEY_PREFIXES = (
    "/Lotus/Language/Locations/", "/Lotus/Language/Locations/Extra/",
    "/Lotus/Language/Enemies/", "/Lotus/Language/Game/",
    "/Lotus/Language/Menu/CraftingComponent_", "/Lotus/Language/Items/",
)
_ZH_KEY_SUFFIXES = ("", "Name", "Hub", "DisplayName")


@lru_cache(maxsize=4096)
def zh_text(name: str) -> str:
    """把官方数据里的英文（敌人 / 节点 / 部件 / 遗物）翻成官方中文。

    优先用 DE 官方语言表 ``dict.zh.json``（拼 key、只认含中文的值，避免把英文
    值当译名返回）；表里没有的用 :data:`_EXTRA_ZH` 人工白名单兜底；两者都没有
    就原样返回英文——绝不音译硬造，符合「拿不准保留原文」口径。

    与 planet_zh/mode_zh/objective_zh 分工：那三个是「已知类别的语义翻译」，
    本函数是「任意英文短语的通用查表兜底」，供来源表 / 部件名 / 遗物精炼复用。
    """
    n = str(name or "").strip()
    if not n:
        return n
    if n in _EXTRA_ZH:
        return _EXTRA_ZH[n]
    flat = re.sub(r"[\s\-]", "", n)
    lower = n.lower()
    d = _dict_zh()
    for prefix in _ZH_KEY_PREFIXES:
        for suffix in _ZH_KEY_SUFFIXES:
            v = d.get(prefix + flat + suffix)
            if v and re.search(r"[一-鿿]", str(v)) and len(str(v)) <= 24:
                return str(v)
    # Blueprint 这类组合词：末段单独查（Akstiletto Prime Barrel 已整词命中，
    # 这里只兜「Nikana Prime Blueprint」等整词没记录的）
    if lower.endswith("blueprint"):
        stem = n[: -len("blueprint")].strip()
        zh = zh_text(stem)
        if zh != stem:
            return zh + " 蓝图"
    return n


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


#: 随代码部署的词典资产：手机 data/ 不随部署推，新 MOD 词典若只落 data 会
#: 造成「代码上线了、数据没上线」（2026-12-12 腐蚀扳机查不到的根因）。
#: 这里让数据目录优先（同步可更新），包内资产兜底（开箱即用、断网也有）。
_ASSETS_DIR = Path(__file__).resolve().parent / "assets"
_BUNDLED_EXTRA = {"Mods_extra.json", "mod_full_extra.json"}


def _read_json(name: str):
    candidates = [_DATA_DIR / name]
    if name in _BUNDLED_EXTRA:
        candidates.append(_ASSETS_DIR / name)
    last = None
    for p in candidates:
        try:
            with p.open("r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:  # noqa: BLE001 — 换下一个候选
            last = e
    raise last or FileNotFoundError(name)


@lru_cache(maxsize=1)
def _mods() -> list[dict]:
    rows = list(_read_json("Mods.json"))
    # wf_sync 从 DE 官方导出补的新 MOD；与主数据同样结构，不覆盖旧条目。
    try:
        extra = _read_json("Mods_extra.json")
        if isinstance(extra, list):
            rows.extend(x for x in extra if isinstance(x, dict))
    except Exception:  # noqa: BLE001 — 旁路缺失/损坏不影响旧卡
        pass
    return rows


@lru_cache(maxsize=1)
def _mod_meta() -> dict:
    meta = dict(_read_json("mod_full.json").get("map") or {})
    try:
        extra = _read_json("mod_full_extra.json")
        if isinstance(extra, dict):
            meta.update(extra)
    except Exception:  # noqa: BLE001 — 旁路缺失/损坏不影响旧卡
        pass
    return meta


def reset_caches() -> None:
    """同步新 MOD 后失效内存缓存（供 warframe.reset_warframe_caches 调用）。"""
    _mods.cache_clear()
    _mod_meta.cache_clear()


@lru_cache(maxsize=1)
def _mission_rewards() -> dict:
    return _read_json("drop_data/missionRewards.json").get("missionRewards") or {}


@lru_cache(maxsize=1)
def _enemy_mods() -> list[dict]:
    return _read_json("drop_data/enemyModTables.json").get("enemyModTables") or []


@lru_cache(maxsize=1)
def _transient() -> list[dict]:
    return _read_json("drop_data/transientRewards.json").get("transientRewards") or []


@lru_cache(maxsize=1)
def _enemy_names() -> frozenset:
    """敌人名集合：用来把 ``drops[].location`` 分流到「敌人表」还是「地点表」。"""
    names = set()
    for e in _enemy_mods():
        n = str(e.get("enemyName") or "").strip()
        if n:
            names.add(n)
    try:
        for m in _read_json("drop_data/modLocations.json").get("modLocations") or []:
            for e in m.get("enemies") or []:
                n = str(e.get("enemyName") or "").strip()
                if n:
                    names.add(n)
    except (OSError, ValueError):
        pass
    return frozenset(names)


def _norm(s: str) -> str:
    """比对用归一化：小写 + 去所有空白。玩家常写「顶天立地prime」「聚精会神 」。"""
    return re.sub(r"\s+", "", str(s or "")).lower()


def _norm_set(s: str) -> set[str]:
    """归一化 + 玩家简写变体（结尾 ``P`` = ``Prime``，如「顶天立地P」）。"""
    n = _norm(s)
    out = {n}
    if len(n) > 1 and n.endswith("p"):
        out.add(n[:-1] + "prime")
    return out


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
    if n in _MODE_ZH:
        return _MODE_ZH[n]
    if n.endswith(_SP_SUFFIX):
        return mode_zh(n[: -len(_SP_SUFFIX)]) + _SP_ZH
    if n in _OBJECTIVE_ZH:
        return _OBJECTIVE_ZH[n]
    return n


def objective_zh(name: str) -> str:
    """活动名（客观名）中文；没有确认过译名的原样返回英文。"""
    n = str(name or "").strip()
    if n.endswith(_SP_SUFFIX):
        return objective_zh(n[: -len(_SP_SUFFIX)]) + _SP_ZH
    if n in _OBJECTIVE_ZH:
        return _OBJECTIVE_ZH[n]
    if n in _MODE_ZH:
        return _MODE_ZH[n]
    return n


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


def _meta_ok(v: dict) -> bool:
    """过滤整理表里的占位条目（``ashensetmod`` 这类：稀有度 ``?``、无效果、无消耗）。"""
    return str(v.get("rarity") or "") != "?" and bool(v.get("max") or v.get("drain") is not None)


def resolve(word: str, prefix: bool = True) -> tuple[str, dict] | None:
    """把玩家输入解析成 (英文键, mod_full 条目)。中文/英文/前缀都认。

    归一化比对是必须的：库里中文名写作 ``顶天立地 Prime``（空格 + 大写 P），
    玩家只会打 ``顶天立地prime`` / ``顶天立地P``；只做精确比较会假报「没找到」。

    ``prefix=False`` 只做精确匹配（通用物品卡先用它，避免「Ash」被前缀拽去
    MOD 的 ``ashensetmod`` 占位条目，而不是战甲 Ash）。
    """
    w = str(word or "").strip()
    if not w:
        return None
    meta = {k: v for k, v in _mod_meta().items() if _meta_ok(v)}
    low = w.lower()
    if low in meta:
        return low, meta[low]
    # 中文名精确 → 英文键
    for key, v in meta.items():
        if str(v.get("zh") or "") == w:
            return key, v
    # 归一化（去空白 + 小写）后比中文名、比英文键；结尾 P 视同 Prime（顶天立地P）
    nw = _norm_set(w)
    if nw and nw != {""}:
        for key, v in meta.items():
            if nw & _norm_set(v.get("zh")) or nw & _norm_set(key):
                return key, v
    if not prefix:
        return None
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


def _parse_location(loc: str) -> tuple[str, str, str, str]:
    """拆一条掉落 location → (kind, 星球/活动, 节点, 轮次)。

    * ``Ceres/Seimeni (Defense), Rotation B`` → ``("node", "Ceres", "Seimeni (Defense)", "B")``
    * ``Arbitrations``                        → ``("act", "Arbitrations", "", "")``
    """
    s = str(loc or "").strip()
    rot = ""
    m = re.search(r",\s*Rotation\s*([A-C])\s*$", s)
    if m:
        rot = m.group(1)
        s = s[: m.start()].strip()
    planet, sep, node = s.partition("/")
    if sep and planet and node:
        return "node", planet, node, rot
    return "act", s, "", rot


def _split_node(node: str) -> tuple[str, str]:
    """``Seimeni (Defense)`` → (``Seimeni``, ``Defense``)；没写模式的就只给节点。"""
    n = str(node or "").strip()
    m = re.match(r"^(.*?)\s*\(([^)]+)\)\s*$", n)
    if m and m.group(1).strip():
        return m.group(1).strip(), m.group(2).strip()
    return n, ""


def _star_rows(en_name: str) -> list[dict]:
    """星图节点掉落（missionRewards：星球 → 节点 → 模式 → 轮次）。"""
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
            "mode": mode_zh(mode), "rot": rot, "chance": chance, "src": "star",
            "count": 1, "avg": chance / 100.0,
            "nodes": [{"node": n, "planet": planet_zh(p)} for n, p in nodes],
        })
    return rows


def _activity_rows(en_name: str) -> list[dict]:
    """活动掉落（transientRewards：噩梦 / 仲裁 / 虚空风暴 / 双衍回廊 …）。

    星图节点表里根本没有这些条目 —— 只扫 missionRewards 会把
    ``重锤射击``（唯一来源是噩梦模式 A 轮 1.01%）误判成「无掉落」。
    """
    groups: dict[tuple, int] = {}
    for obj in _transient():
        name = str(obj.get("objectiveName") or "")
        for r in obj.get("rewards") or []:
            if not isinstance(r, dict) or r.get("itemName") != en_name:
                continue
            key = (name, str(r.get("rotation") or ""), float(r.get("chance") or 0))
            groups[key] = groups.get(key, 0) + 1
    rows = []
    for (name, rot, chance), count in groups.items():
        rows.append({
            "mode": objective_zh(name), "rot": rot, "chance": chance, "src": "activity",
            "count": count, "avg": chance / 100.0, "nodes": [],
        })
    return rows


def _drop_rows(entry: dict) -> list[dict]:
    """``Mods.json`` 自带 ``drops[]`` 的兜底：只剩活动 / 派系 / 特殊地点。

    敌人条目走敌人表（不在这里重复），星图节点优先用 missionRewards（节点更全、
    与官方 wiki 同源），所以这里只负责「前两张表全空」时的兜底。
    """
    enemies = _enemy_names()
    groups: dict[tuple, list[dict]] = {}
    for d in entry.get("drops") or []:
        if not isinstance(d, dict):
            continue
        kind, where, node, rot = _parse_location(str(d.get("location") or ""))
        if kind == "act" and where in enemies:
            continue
        try:
            chance = round(float(d.get("chance") or 0) * 100.0, 2)
        except (TypeError, ValueError):
            continue
        if kind == "node":
            node_name, mode = _split_node(node)
            nodes = [{"node": node_name, "planet": planet_zh(where)}]
            key = (mode, rot, chance)
        else:
            nodes = []
            key = (objective_zh(where), rot, chance)
        groups.setdefault(key, []).append(nodes)
    rows = []
    for (mode, rot, chance), node_lists in groups.items():
        nodes = [n for lst in node_lists for n in lst]
        rows.append({
            "mode": mode_zh(mode), "rot": rot, "chance": chance, "src": "drops",
            "count": 1, "avg": chance / 100.0, "nodes": nodes,
        })
    return rows


def _merge_rows(rows: list[dict]) -> list[dict]:
    """同「模式 + 轮次 + 几率」合并节点，避免同一行拆成好几条。"""
    merged: dict[tuple, dict] = {}
    for r in rows:
        key = (r["mode"], r["rot"], r["chance"])
        cur = merged.get(key)
        if not cur:
            cur = dict(r)
            cur["nodes"] = list(r.get("nodes") or [])
            merged[key] = cur
        else:
            seen = {(n["node"], n["planet"]) for n in cur["nodes"]}
            for n in r.get("nodes") or []:
                if (n["node"], n["planet"]) not in seen:
                    cur["nodes"].append(n)
                    seen.add((n["node"], n["planet"]))
    return list(merged.values())


def _mission_rows(en_name: str, entry: dict | None = None, limit: int = 14) -> list[dict]:
    rows = _merge_rows(_star_rows(en_name) + _activity_rows(en_name))
    if not rows and entry:
        rows = _merge_rows(_drop_rows(entry))
    rows.sort(key=lambda r: (-r["chance"], r["mode"], r["rot"]))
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


def polarity(raw: str) -> tuple[str, str]:
    """极性名 + 符号（给通用物品卡复用）。"""
    return _polarity(raw)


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


def build(word: str, prefix: bool = True) -> dict | None:
    """给模板用的完整数据；查不到返回 None（调用方回文本，绝不假装有）。"""
    hit = resolve(word, prefix=prefix)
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
    en_name = str((main or {}).get("name") or key)
    missions = _mission_rows(en_name, main)
    enemies = _enemy_rows(en_name)
    empty_note = "—"
    if not missions and not enemies and (main or {}).get("tradable"):
        empty_note += "，可通过玩家交易获得"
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
        "missions": missions,
        "mission_empty": empty_note,
        "enemies": enemies,
        # 卡面右上角官方图：image_name 是 DE 快照里的图名（缓存键），
        # unique_name 直接命中 content.warframe.com 的 PublicExport 全量贴图
        "image_name": str((main or {}).get("imageName") or "") or None,
        "unique_name": str((main or {}).get("uniqueName") or "") or None,
    }
    return data
