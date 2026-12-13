# -*- coding: utf-8 -*-
"""item_wiki —— ``wk`` 的**通用物品**数据出口（战甲 / 赋能 / 武器 / MOD）。

MOD 走 :mod:`mod_wiki`（版式对齐用户截图）；这里负责其余三类，产出统一的
``{"card","kind","title","sub","stats","blocks"}`` 结构，交给
``pic/templates/item_wiki.py`` 渲染。

数据真源（全部本机快照，零外呼）：

* 战甲 ``Warframes.json`` + ``warframe_full.json``
  （生命/护盾/护甲/能量/冲刺/段位/极性/推出 + 中文简介、被动、四技能）
* 赋能 ``Arcanes.json`` + ``arcane_full.json`` + ``arcane_zh.json``
  （每级 ``levelStats``、稀有度、可交易、``drops[]``；中文名「赋能·加速」）
* 武器 ``Primary.json`` / ``Secondary.json`` / ``Melee.json``
  （``damage`` 分项、暴击、触发、射速、弹匣、装填、段位、紫卡倾向、``components[].drops``）
* 掉落 / 地名中文复用 :mod:`mod_wiki`（``_parse_location`` / ``planet_zh`` / ``mode_zh``）

口径：

* 名称：中文客户端对战甲 / 武器 / 节点保留英文原名，**不硬译**；赋能用官方中文名
  （``赋能·加速``）；只有确认过的词条（伤害类型、部件、模式、星球）才翻。
* 来源：只列官方掉落表里真有记录的条目（``drops[]`` 的 location + chance）。
  掉落表没有时**不能只说「无记录」**——那会让玩家以为这物品拿不到（2026-12-11
  用户「电男没有掉落来源？？？别误导玩家」）。按官方字段给可核实的获取途径：
  ``marketCost``（白金）/ ``bpCost``（蓝图信用币）→ 商店购买；两者都没有则
  直接写 wiki 原文；查不到就留「—」，**绝不写「掉落表无记录」这类废话**
  （2026-12-11 用户：不要有掉落表无记录这种词汇，纯废话）。
* 查不到返回 ``None``，调用方回文本，绝不拿别的物品卡冒充。
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote

from . import mod_wiki as mw

_DATA_DIR = Path(__file__).resolve().parents[4] / "data" / "warframe_items"
#: 遗物单图标下载失败时的纪元通用兜底图（随源码部署，不依赖 data 缓存）
_RELIC_ICON_DIR = Path(__file__).resolve().parent / "relic_icons"
_RELIC_GENERIC = {
    "Lith": "RelicLithD.png", "Meso": "RelicMesoD.png",
    "Neo": "RelicNeoD.png", "Axi": "RelicAxiD.png",
}
CARD_TITLE = "物品图鉴"

KIND_ZH = {"mod": "MOD", "warframe": "战甲", "arcane": "赋能", "weapon": "武器"}

#: 部件英文 → 中文（官方客户端用词）
_COMPONENT_ZH = {
    "blueprint": "蓝图", "chassis": "机体", "neuroptics": "神经光元",
    "systems": "系统", "barrel": "枪管", "receiver": "机匣", "stock": "枪托",
    "handle": "握柄", "blade": "刀刃", "hilt": "柄部", "gauntlet": "护手",
    "chain": "链节", "disc": "圆盘", "grip": "握柄", "ornament": "饰物",
    "head": "头部", "carapace": "甲壳", "cerebrum": "脑核", "harness": "骨架",
    "wings": "翼",
    # 2026-12-11 补齐：实测 42 种部件名里有这些没收录，卡片上直接漏英文
    # （Twin Vipers Wraith 的「Barrels」就是这么漏的）。
    "link": "链节", "string": "弓弦", "guard": "护手", "pouch": "箭袋",
    "stars": "星镖", "rivet": "铆钉", "war blade": "战刃", "war hilt": "战刃柄",
    "lower limb": "下肢", "upper limb": "上肢", "blades": "刀刃",
    "barrels": "枪管", "receivers": "机匣", "stocks": "枪托", "handles": "握柄",
    "hilts": "柄部", "gauntlets": "护手", "limb": "弓臂", "boot": "靴",
    "claw": "爪", "core": "核心", "shell": "外壳", "motor": "马达",
}

#: 伤害类型英文 → 中文（官方译名）
_DMG_ZH = {
    "impact": "冲击", "puncture": "穿刺", "slash": "切割", "heat": "火焰",
    "cold": "冰冻", "electricity": "电击", "toxin": "毒素", "blast": "爆炸",
    "radiation": "辐射", "gas": "毒气", "magnetic": "磁力", "viral": "病毒",
    "corrosive": "腐蚀", "void": "虚空", "tau": "τ", "true": "真实",
}

#: 赋能类型英文 → 中文
#: 武器「类型 / 扳机」——有限枚举，按中文客户端用词收（官方表里
#: `SemiAutoFantasyModDesc=仅适用于半自动扳机` 等可佐证「半自动」这类叫法）。
_WEAPON_TYPE_ZH = {
    "rifle": "步枪", "shotgun": "霰弹枪", "pistol": "手枪",
    "dual pistols": "双持手枪", "melee": "近战", "arch-gun": "曲翼枪械",
    "throwing": "投掷", "companion weapon": "同伴武器",
    "zaw component": "Zaw 组件", "primary": "主武器", "secondary": "副武器",
}
_TRIGGER_ZH = {
    "auto": "自动", "auto burst": "自动点射", "burst": "点射",
    "charge": "蓄力", "duplex": "双发", "held": "持续",
    "semi": "半自动", "active": "主动",
}

_ARCANE_TYPE_ZH = {
    "warframe arcane": "战甲赋能", "primary arcane": "主武器赋能",
    "secondary arcane": "副武器赋能", "melee arcane": "近战赋能",
    "operator arcane": "增幅器赋能", "amp arcane": "增幅器赋能",
    "arcane": "赋能",
}

#: 赋能稀有度 → 官方底板图（wiki 信息框里的金属外框，按稀有度分四档）。
#: 中文/英文两种写法都收（数据里 rarity 有时是英文原值，显示时已转中文）。
_ARCANE_RARITY = {
    "普通": "Common", "common": "Common",
    "罕见": "Uncommon", "uncommon": "Uncommon",
    "稀有": "Rare", "rare": "Rare",
    "传说": "Legendary", "legendary": "Legendary",
}
#: 底板图目录（随项目分发的本地资产，仅 4 张 512×512 PNG）。
#: 放在**源码目录**而不是 ``data/``：data/ 是生产运行态目录，部署闸门硬禁推送，
#: 放进 data/ 就无法随代码上线；这 4 张属于「运行必需的美术资产」，与
#: doupo_item_icons / void_predict_icons 同类，按源码资产随包走。
_ARCANE_PLATE_DIR = Path(__file__).resolve().parent / "arcane_plates"

#: 官方赋能图标合成画布宽高比 512:328（Module:ArcaneInfobox 的容器尺寸）。
#: 图层偏移也是同一份源码给的：底板 512px `top:-41`、符文 330px `left=91 top:-20`，
#: 外层 overflow:hidden 裁掉超出 328 高的部分 —— 照抄，别自己拍脑袋定尺寸。
_ARCANE_CANVAS = (512, 328)
_ARCANE_ICON_ASPECT = 512.0 / 328.0


def _arcane_plate_path(tier: str) -> str | None:
    """稀有度 → 底板图本地路径；档位未知或无图返回 None（卡片退化为只有符文）。"""
    t = str(tier or "").strip()
    if not t:
        return None
    p = _ARCANE_PLATE_DIR / ("Arcane%s.png" % t)
    return str(p) if p.is_file() else None

_TAG_RE = re.compile(r"<[^>]+>")
_PH_RE = re.compile(r"\|[A-Z_0-9]+\|")
#: 中文官方名里的间隔点：`终极·螺钉拐刃` / `圣洁·执法者` / `赋能·加速`。
#: 玩家手打时几乎不会带这个点，比对前两边都得去掉，否则「终极螺钉拐刃」查不到。
_SEP_RE = re.compile(r"[·・•･‧]")


def _wkey(s) -> str:
    """比对用的键：小写 + 去空白 + 去间隔点（``mw._norm`` 的放宽版）。"""
    return _SEP_RE.sub("", mw._norm(s))

#: 紫卡倾向现行口径：2026-10-22 Hotfix 44.1.3 起 DE 取消武器间差异，全部 1.2，
#: 快照里的 ``disposition`` 字段仍是作废的 1~5 星级 —— **不得**再展示星级。
#: 单一真源是 ``game_tools.warframe.RIVEN_DISPOSITION``；这里不 import 那个模块，
#: 因为它在顶层拉起 httpx / worldstate，而 ``wk`` 是纯本地链路。
#: ``tests/test_item_wiki.py::test_07f_disposition`` 盯住两边必须相等。
RIVEN_DISPOSITION = 1.2

#: 中文武器名里「玩家会前置说、官方名却在末尾」的后缀词（Wraith=亡魂等）。
#: 只登记语义明确、不会误伤普通聊天的词；_weapon_hit 用它做倒装重排兜底。
#: 例：官方「弗拉克斯·亡魂」，玩家打「亡魂弗拉克斯」。
_CN_SUFFIX_WORDS = ("亡魂", "prime")


def _read_json(name: str):
    with (_DATA_DIR / name).open("r", encoding="utf-8") as f:
        return json.load(f)


@lru_cache(maxsize=1)
def _warframes() -> list[dict]:
    return _read_json("Warframes.json")


@lru_cache(maxsize=1)
def _wf_full() -> dict:
    return _read_json("warframe_full.json").get("map") or {}


@lru_cache(maxsize=1)
def _arcanes() -> list[dict]:
    return _read_json("Arcanes.json")


@lru_cache(maxsize=1)
def _arcane_full() -> dict:
    return _read_json("arcane_full.json").get("map") or {}


@lru_cache(maxsize=1)
def _arcane_zh() -> dict:
    return _read_json("arcane_zh.json")


@lru_cache(maxsize=1)
def _dict_zh() -> dict:
    return mw._dict_zh()


#: DE 语言表里武器名/描述的目录（不同批次武器落在不同目录，按优先级试）
#: 官方语言表里放武器名/描述的子目录。`ClanTech` 是实验室武器（如托里德
#: `/ClanTech/ToridDesc = （英文：TORID）托里德能抛射出剧毒榴弹。`）——漏了它
#: 这类武器的中文简介就永远取不到，卡片只显示英文 description（2026-12-11）。
_LANG_DIRS = ("Weapons", "Items", "Menu", "Primes", "Suits", "ClanTech")


#: 官方描述常自带「（英文：BRONCO）野马是可以单手操作的小型霰弹枪。」
#: 用这个前缀建 英文名 → 中文描述 的索引，能覆盖 key 名不规律的武器
#: （野马真 key 是 Items/HandCannonDesc，uniqueName 末段却叫 HandShotGun）。
_EN_PREFIX = re.compile(r"^（英文[:：]\s*([^）]+)）\s*")


@lru_cache(maxsize=1)
def _desc_by_en_prefix() -> dict[str, str]:
    out: dict[str, str] = {}
    for v in _dict_zh().values():
        s = str(v)
        m = _EN_PREFIX.match(s)
        if not m:
            continue
        key = re.sub(r"[^A-Za-z0-9]", "", m.group(1)).lower()
        if key and key not in out and re.search(r"[一-鿿]", s):
            out[key] = _EN_PREFIX.sub("", s).strip()
    return out


def _desc_by_en_name(en_name: str) -> str:
    """按英文名查官方中文简介（uniqueName 推不出语言表 key 时的兜底）。

    两条路：① 直接拼 ``/{Dir}/{Name}Desc``（托里德 = BioWeapon → ToridDesc）；
    ② 用「（英文：XXX）」前缀索引（野马 = HandShotGun → HandCannonDesc）。
    """
    n = re.sub(r"[^A-Za-z0-9]", "", str(en_name or ""))
    if not n:
        return ""
    d = _dict_zh()
    for dr in _LANG_DIRS + ("ClanTech", "Weapons", "Items"):
        v = d.get("/Lotus/Language/%s/%sDesc" % (dr, n))
        if v and re.search(r"[一-鿿]", str(v)):
            return _EN_PREFIX.sub("", str(v)).strip()
    return _desc_by_en_prefix().get(n.lower(), "")


@lru_cache(maxsize=1)
def _weapon_lang() -> dict[str, tuple[str, str]]:
    """``uniqueName`` → (中文名, 中文描述)。查不到就不出现在表里。

    键名从 uniqueName 末段推：``SapientPrimaryWeapon`` → ``SapientPrimary``
    （DE 语言表里就是 ``/Lotus/Language/Weapons/SapientPrimaryName`` = 迅发电浆炮）。
    """
    d = _dict_zh()
    out: dict[str, tuple[str, str]] = {}
    for _f, _k in (("Primary.json", "主武器"), ("Secondary.json", "副武器"),
                   ("Melee.json", "近战武器"), ("Arch-Gun.json", "曲翼枪械"),
                   ("SentinelWeapons.json", "守护武器")):
        try:
            rows = _read_json(_f)
        except (OSError, ValueError):
            continue
        for w in rows:
            u = str(w.get("uniqueName") or "")
            base = u.rsplit("/", 1)[-1]
            if not base:
                continue
            stems = [base]
            for suf in ("Weapon", "Blueprint", "Gun"):
                if base.endswith(suf) and len(base) > len(suf):
                    stems.append(base[: -len(suf)])
            for st in stems:
                hit = None
                for dr in _LANG_DIRS:
                    k = "/Lotus/Language/%s/%sName" % (dr, st)
                    if k in d:
                        hit = (str(d[k]), str(d.get("/Lotus/Language/%s/%sDesc" % (dr, st)) or ""))
                        break
                if hit:
                    out[u] = hit
                    break
    return out


@lru_cache(maxsize=1)
def _weapons() -> dict[str, tuple[str, dict]]:
    """名称归一化 → (类别, 条目)。三类武器合并一张索引。

    中文名（客户端官方译名）与英文原名**都**能查到，玩家打哪种都认。
    """
    idx: dict[str, tuple[str, dict]] = {}
    lang = _weapon_lang()
    for fname, kind in (("Primary.json", "主武器"), ("Secondary.json", "副武器"),
                        ("Melee.json", "近战武器"), ("Arch-Gun.json", "曲翼枪械"),
                        ("SentinelWeapons.json", "守护武器")):
        try:
            rows = _read_json(fname)
        except (OSError, ValueError):
            continue
        for w in rows:
            n = _wkey(str(w.get("name") or ""))
            if n:
                idx.setdefault(n, (kind, w))
            zh = (lang.get(str(w.get("uniqueName") or "")) or ("", ""))[0]
            if zh:
                idx.setdefault(_wkey(zh), (kind, w))
    return idx


@lru_cache(maxsize=1)
def _zh_en() -> dict[str, list[str]]:
    """中文名 → 英文原名（``zh_names.json`` 的 ``zh2en``，686 条，其中 577 条是中文键）。

    补齐 ``_weapon_lang()`` 的盲区：那套是按 ``uniqueName`` 末段推 DE 语言表 key，
    只覆盖 344/964 把武器（``Bronco`` 的 uniqueName 末段是 ``HandShotGun``，可 DE 语言表
    里的键却叫 ``HandCannonName`` —— 推不出来，中文名「野马」就整条丢了）。
    ``zh2en`` 是整理好的官方译名反查表，补这一刀后 ``wk 野马`` 才认。
    """
    try:
        d = _read_json("zh_names.json")
    except (OSError, ValueError):
        return {}
    out: dict[str, list[str]] = {}
    for zh, ens in (d.get("zh2en") or {}).items():
        k = _wkey(zh)
        if k and isinstance(ens, list) and ens:
            out.setdefault(k, [str(x) for x in ens])
    return out


@lru_cache(maxsize=1)
def _zh_by_en() -> dict[str, str]:
    """英文名（归一化）→ 中文官方译名（``zh_names.json`` 的 ``map``，686 条）。

    ``_weapon_lang()`` 只覆盖 344/964 把武器，剩下的（如 ``Bronco``）靠这张表补显示名，
    卡面才不是干巴巴的英文。
    """
    try:
        d = _read_json("zh_names.json")
    except (OSError, ValueError):
        return {}
    out: dict[str, str] = {}
    for en_low, info in (d.get("map") or {}).items():
        info = info or {}
        zh = str(info.get("zh") or "")
        k = _wkey(en_low)
        if k and zh:
            out.setdefault(k, zh)
    return out


@lru_cache(maxsize=1)
def _alias_map() -> dict[str, str]:
    """社区外号 → 英文原名（``aliases.json``，现 106 条：战甲 80 / 主武器 14 / 近战 7 / 副武器 5）。

    与 :mod:`warframe` 的 ``_alias_lookup`` 读的是**同一份表**、同一套归一化口径，
    所以 ``wk 猴子`` 与紫卡查询 ``猴子`` 认的是同一个东西，不会两套说法。

    只做「外号 → 官方原名」这**一步**翻译，不把普通甲自动升级成 Prime：
    ``wk`` 是精确查询，打 ``轮椅`` 出 Ash（``warframe`` 那边顺手升级 Prime 的行为
    属于紫卡语境，这里不照搬）。
    """
    try:
        raw = _read_json("aliases.json")
    except (OSError, ValueError):
        return {}
    out: dict[str, str] = {}
    for en_low, info in (raw or {}).items():
        info = info or {}
        en = str(info.get("en") or en_low)
        keys = [en_low, en, str(info.get("zh") or "")] + list(info.get("aliases") or [])
        for k in keys:
            kk = _wkey(k)
            if kk:
                out.setdefault(kk, en)
    return out


def _alias(word: str) -> str | None:
    """外号 → 英文原名；不是外号（或别名表里没有）返回 ``None``。"""
    key = _wkey(word)
    if not key:
        return None
    return _alias_map().get(key)


def _clean(text: str) -> str:
    """去掉 DE 富文本标签与占位符（``<DT_SLASH_COLOR>`` / ``|DAMAGE|%`` / ``\\n``）。

    占位符是游戏运行时才代入的数值，快照里没有真值 —— 一律换成 ``X``，
    **不猜具体数字**；``\\n`` 是官方换行，卡片里收成空格。
    """
    s = str(text or "").replace("\\n", "，").replace("\n", "，")
    s = _TAG_RE.sub("", s)
    s = _PH_RE.sub("X", s)
    # DE 中文文案自带「（英文：ACCELTRA）」前缀，卡面副标已有原名，这里去掉避免重复
    s = re.sub(r"^（英文：[^）]*）\s*", "", s)
    s = re.sub(r"[，,]{2,}", "，", s)
    return re.sub(r"\s+", " ", s).strip()


def _uniq(lines) -> list[str]:
    """去重 + 去掉被更长行包含的碎片（``赋能复活次数 +1`` 常被单独再列一遍）。"""
    out: list[str] = []
    for x in lines:
        k = _clean(x)
        if k and k not in out:
            out.append(k)
    return [x for x in out if not any(x != y and x in y for y in out)]


def _num(v, digits: int = 0) -> str:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return "—"
    if digits == 0:
        return str(int(round(f)))
    return ("%." + str(digits) + "f") % f


def _pct(v, digits: int = 2) -> str:
    try:
        return ("%." + str(digits) + "f%%") % (float(v) * 100.0)
    except (TypeError, ValueError):
        return "—"


_RELIC_PLACE_RE = re.compile(
    r"^(Lith|Meso|Neo|Axi)\s+([A-Z]\d+)\s+Relic(?:\s*\(([^)]+)\))?$", re.I)
#: 遗物稀有度/精炼（游戏内通用译名；_RARITY_ZH 已含 rarity，这里补精炼）
_REFINEMENT_ZH = {"Intact": "完好", "Exceptional": "优良",
                  "Flawless": "无瑕", "Radiant": "璀璨"}


def _relic_label(where: str) -> str:
    """遗物掉落地点名 → 中文（``Axi A10 Relic (Radiant)`` → ``后纪 A10 遗物（璀璨）``）。

    官方数据里的遗物来源是英文短语，``objective_zh`` / ``zh_text`` 都翻不动；
    这里识别「纪元 + 编号 + Relic + 精炼」格式，复用本模块既有的 :data:`_ERA_ZH`
    与确认过的精炼译名。不是遗物格式就原样返回（不硬译）。
    """
    m = _RELIC_PLACE_RE.match(str(where or "").strip())
    if not m:
        return str(where or "")
    era, code, refine = m.group(1), m.group(2), m.group(3)
    label = "%s %s 遗物" % (_ERA_ZH.get(era, era), code)
    if refine:
        label += "（%s）" % _REFINEMENT_ZH.get(refine.strip(), mw.zh_text(refine.strip()))
    return label


def _loc_label(kind: str, where: str, node: str, with_mode: bool = True) -> tuple[str, str]:
    """location → (类型, 来源显示名)。"""
    if kind == "node":
        node_name, mode = mw._split_node(node)
        # 节点名官方语言表多无短条目，zh_text 兜底查表 / 白名单（Cetus→希图斯、
        # Fossa→福萨），翻不到保留英文原样（不硬译）。
        node_zh = mw.zh_text(node_name)
        label = "%s，%s" % (node_zh, mw.planet_zh(where))
        if mode and with_mode:
            zh = mw.mode_zh(mode)
            # 已确认的短模式才展示；赏金档位那类「Level 100 - 100 Orb Vallis Bounty」
            # 又长又和节点重名，塞进去只会被省略号切碎，直接不显示
            if zh != mode or len(mode) <= 18:
                label += "（%s）" % zh
        return "节点", label
    base = re.sub(r"\s*\([^)]+\)\s*$", "", where).strip()
    if where in mw._enemy_names() or base in mw._enemy_names():
        # 先查 _OBJECTIVE_ZH（含夜灵兆/巨/水力使之类 boss 级敌人的确认译名），
        # 查不到再走官方语言表 zh_text。否则 `Eidolon Hydrolyst` 这类有中文的
        # boss 会原样留英文（2026-12-11 赋能充沛卡来源）。
        label = mw.objective_zh(base or where)
        if label == (base or where):
            label = mw.zh_text(base or where)
        m = re.search(r"\(([^)]+)\)\s*$", where)
        if m and m.group(1).strip() in mw._MODE_ZH:
            label += "（%s）" % mw.mode_zh(m.group(1).strip())
        return "敌人", label
    # 活动 / 遗物名：遗物掉落地点先按「纪元+编号+精炼」翻成中文；否则
    # objective_zh 翻确认过的活动名，翻不动的再逐词查官方表 + 白名单。
    relic = _relic_label(where)
    if relic != where:
        return "遗物", relic
    act = mw.objective_zh(where)
    if act == where:
        # 任务/活动来源（如 Cephalon Simaris, Complete The Jordas Precept、
        # Jordas Golem Assassinate）：整短语替换官方中文任务名/NPC 名，
        # 翻不到的部分保留英文（2026-12-11 Atlas 牢大卡来源全英文的根因）。
        act = mw.act_zh(where)
    if act == where:
        parts = re.split(r"\s+", where)
        act = " ".join(mw.zh_text(p) for p in parts)
    return "活动", act


def _source_rows(drops, limit: int = 12, with_mode: bool = True) -> list[dict]:
    """``drops[]`` → 获取表（类型 / 来源 / 轮次 / 几率），按几率降序去重。"""
    seen: dict[tuple, dict] = {}
    for d in drops or []:
        if not isinstance(d, dict):
            continue
        kind, where, node, rot = mw._parse_location(str(d.get("location") or ""))
        if not where:
            continue
        try:
            chance = round(float(d.get("chance") or 0) * 100.0, 2)
        except (TypeError, ValueError):
            continue
        typ, label = _loc_label(kind, where, node, with_mode)
        key = (typ, label, rot, chance)
        if key in seen:
            seen[key]["count"] += 1
        else:
            seen[key] = {"type": typ, "label": label, "rot": rot,
                         "chance": chance, "count": 1}
    rows = sorted(seen.values(), key=lambda r: (-r["chance"], r["type"], r["label"]))
    return rows[:limit]


def _wiki_howto() -> dict[str, str]:
    """``wiki_howto.json``：逐条从灰机 wiki 抓来、**逐字核对过的入手方法**。

    为什么必须有这个文件：官方掉落表只记录"掉落"，而大量武器/战甲是商店、道场
    研究、任务、活动获得的，掉落表里本来就没有记录。2026-12-11 我用
    ``marketCost`` 猜"商店 75 白金"，被用户抓出 Volt 实际是「道场 Tenno 实验室 +
    武形秘仪台风 6 万信用币」——**字段推不出入手方式，只能照 wiki 原文**。
    """
    # 放包内（与 arcane_plates/ 同样处理）：deploy 闸门禁止推 data/，
    # 数据文件跟着 src 走才能一起上线、也才能被 drift 校验。
    p = Path(__file__).resolve().parent / "wiki_howto.json"
    try:
        return json.loads(p.read_text(encoding="utf-8")) or {}
    except Exception:  # noqa: BLE001 — 缺文件只影响提示文案，绝不能挂掉整张卡
        return {}


#: 蓝链数据 1970 条 / 354KB，单文件会撞 200KB 闸，按 md5 首位分 4 片存放。
LINKS_SHARDS = 4


def links_shard(name: str) -> int:
    """物品名 → 固定分片号（抓取器与读取端必须共用这一个函数）。"""
    import hashlib
    return int(hashlib.md5(str(name).encode("utf-8")).hexdigest()[:1], 16) % LINKS_SHARDS


@lru_cache(maxsize=1)
def _wiki_howto_links() -> dict[str, list[list[str]]]:
    """``wiki_howto_links_{0..3}.json``：入手方法正文里的蓝色 wiki 链接（显示名, 目标页）。

    2026-12-11 用户甩 Volt 官网截图：正文「在**武形秘仪**达到台风等级后」是蓝链，
    点进去是 Conclave 页。旧抓取脚本把 `[[Conclave|武形秘仪]]` 压成「武形秘仪」，
    目标丢了 ⇒ 卡片只能挂一个「官网」搜索按钮，复刻不了官网的蓝链跳转。
    单独存，保持 ``wiki_howto.json`` 的「名字→字符串」契约不动；分片防 200KB 闸。
    """
    base = Path(__file__).resolve().parent
    out: dict[str, list[list[str]]] = {}
    for i in range(LINKS_SHARDS):
        p = base / ("wiki_howto_links_%d.json" % i)
        try:
            out.update(json.loads(p.read_text(encoding="utf-8")) or {})
        except Exception:  # noqa: BLE001 — 缺分片只丢部分按钮，绝不能挂掉整张卡
            continue
    return out


def _item_empty_note(entry: dict | None, name: str = "") -> str:
    """部件表整张为空时（整件蓝图类武器，如安培克斯）该写什么。

    这类武器本来就没有"部件"，把整件获取方式写清楚才有用；查不到就说查不到。
    """
    hw = str(_wiki_howto().get(str(name or "").strip(), "") or "").strip()
    if hw:
        if len(hw) > 58:
            hw = hw[:58].rstrip("，。；、 ") + "…"
        return hw
    return "—"


def _non_drop_source(entry: dict | None, name: str = "") -> str:
    """掉落表查不到时的来源文案。

    🚨 绝不用 ``marketCost``/``bpCost`` 之类字段**推断**入手方式——那是编造，
    而且实测会错（Volt 的 marketCost=75 与 wiki 的"道场研究 + 6 万信用币"不符）。
    只做两种输出：
      * 有 wiki 逐字核实的入手方法 → 直接引用原文
      * 没有 → 如实写「掉落表无记录 · 详见官网」，把判断交给玩家（卡片本来
        就带官网跳转按钮），不猜、不编。
    """
    hw = str(_wiki_howto().get(str(name or "").strip(), "") or "").strip()
    if hw:
        # 表格列宽有限：超长原文截断（完整内容点官网按钮看，别把卡片撑爆）
        if len(hw) > 58:
            hw = hw[:58].rstrip("，。；、 ") + "…"
        return hw
    # 查不到就留短横线。绝不写「掉落表无记录 / 详见官网」这类废话
    # （2026-12-11 用户：不要有掉落表无记录这种词汇，纯废话）。
    return "—"


def _component_rows(comps, weapon_zh: str = "", entry: dict | None = None,
                    name: str = "") -> list[list[str]]:
    """部件 → 来源（取每个部件前 3 处，几率降序）。

    只取 ``/Recipes/`` 下的真部件；``components`` 里还混着建造材料
    （``/MiscItems/OrokinCell`` 这类），它们没有掉落表、也不是「部件」。

    ``weapon_zh`` 是本卡武器/战甲的中文名：官方部件译名自带武器名前缀
    （「弗拉克斯·亡魂 左拳套」），而卡片标题已有武器名，列内重复既冗余又会
    被 88px 部件列截断成省略号，故在此剥掉「武器名 + 空格」只留部件段。
    """
    rows = []
    for c in comps or []:
        if "/Recipes/" not in str(c.get("uniqueName") or ""):
            continue
        cname = str(c.get("name") or "")
        # 官方中文优先：用 uniqueName 末段（如 FuraxWraithLeftGauntlet）拼 DE
        # 语言表 key，能翻出「弗拉克斯·亡魂 左拳套」这类带武器名的完整部件名；
        # 翻不到再退回通用部件词表（blueprint→蓝图…），最后保留英文原名。
        tail = str(c.get("uniqueName") or "").rstrip("/").split("/")[-1]
        zh = mw.zh_text(tail)
        if zh == tail:
            low = cname.lower().strip()
            zh = (_COMPONENT_ZH.get(low)
                  or _COMPONENT_ZH.get(low[:-2] if low.endswith("es") else "")
                  or _COMPONENT_ZH.get(low[:-1] if low.endswith("s") else "")
                  or cname)
        elif weapon_zh and zh.startswith(weapon_zh + " "):
            zh = zh[len(weapon_zh) + 1:]
        drops = c.get("drops") or []
        srcs = _source_rows(drops, limit=3, with_mode=False)
        if srcs:
            txt = " · ".join("%s %s" % (s["label"], _pct(s["chance"] / 100.0)) for s in srcs)
            if len(drops) > len(srcs):
                txt += " 等 %d 处" % len(drops)
        else:
            txt = _non_drop_source(entry, name)
        rows.append([zh, txt])
    return rows


# ---------------------------------------------------------------- 战甲
def _wf_hit(key: str) -> dict | None:
    """按键取战甲条目（``key`` 已归一化）。"""
    return next((w for w in _warframes() if _wkey(str(w.get("name") or "")) == key), None)


def _warframe(word: str) -> dict | None:
    key = _wkey(word)
    if not key:
        return None
    entry = _wf_hit(key)
    if not entry and len(key) > 1 and key.endswith("p"):
        stem = key[:-1]
        entry = _wf_hit(stem + "prime")       # 玩家简写：Wukongp → Wukong Prime
        if not entry:
            # 外号 + p：`牢大p` 里的「牢大」是社区外号，拼成「牢大prime」永远查不到，
            # 必须先翻成官方名再加 Prime（Atlas → Atlas Prime）。2026-12-11 用户反馈。
            al = _alias(stem)
            if al:
                entry = (_wf_hit(_wkey(al + "prime")) or _wf_hit(_wkey(al)))
    if not entry:
        # 社区外号（猴子 / 轮椅 / 土甲 …）翻成官方原名再查一次
        alt = _alias(word)
        if alt:
            entry = _wf_hit(_wkey(alt))
    if not entry:
        # 中文名反查（zh_names.json）：官方名带间隔点、或本地名字表漏收时兜底
        for en in _zh_en().get(key, ()):
            entry = _wf_hit(_wkey(en))
            if entry:
                break
    if not entry:
        return None
    name = str(entry.get("name") or key)
    full = _wf_full().get(name.lower()) or {}
    prime = bool(entry.get("isPrime"))
    stats = [
        ("生命", _num(entry.get("health"))),
        ("护盾", _num(entry.get("shield"))),
        ("护甲", _num(entry.get("armor"))),
        ("能量", _num(entry.get("power"))),
        ("冲刺", _num(entry.get("sprintSpeed"), 2)),
        ("段位要求", _num(entry.get("masteryReq"))),
        ("极性", " ".join(mw.polarity(p)[0] for p in (entry.get("polarities") or [])) or "—"),
        ("推出", (lambda _n: "初始版本" if str(_n).strip().lower() == "vanilla"
          else re.sub(r"^Update\s*", "更新 ", str(_n)))(
              (entry.get("introduced") or {}).get("name") or "—")),
    ]
    blocks: list[dict] = []
    desc = str(full.get("desc") or _clean(entry.get("description")))
    if desc:
        blocks.append({"kind": "text", "title": "简介", "body": desc})
    passive = _clean(str(full.get("passive") or entry.get("passiveDescription") or ""))
    if passive:
        blocks.append({"kind": "text", "title": "被动", "body": passive})
    abilities = full.get("abilities") or [
        {"en": a.get("name"), "zh": "", "desc": _clean(a.get("description"))}
        for a in (entry.get("abilities") or [])
    ]
    if abilities:
        blocks.append({
            "kind": "list", "title": "技能",
            "items": [{"name": str(a.get("zh") or a.get("en") or ""),
                       "sub": str(a.get("en") or ""),
                       "desc": _clean(a.get("desc") or a.get("description"))}
                      for a in abilities],
        })
    comps = entry.get("components") or []
    if comps:
        blocks.append({
            "kind": "table", "title": "部件获取",
            "cols": [("部件", 88), ("获取来源", 0)],
            "rows": _component_rows(comps, str((full.get("zh") or "")), entry,
                                     str(entry.get("name") or "")), "wrap": 1,
            "empty": _item_empty_note(entry, str(entry.get("name") or "")),
        })
    return {
        "card": CARD_TITLE, "kind": "战甲",
        "title": name,
        "sub": " · ".join([x for x in (name, "战甲", "Prime" if prime else "普通") if x]),
        "badge": "PRIME" if prime else "",
        "stats": stats, "blocks": blocks,
        "icon": {"image": str(entry.get("imageName") or "") or None,
                 "en": name, "un": str(entry.get("uniqueName") or "") or None},
    }


# ---------------------------------------------------------------- 赋能
#: 官方文本里的颜色/格式标签：`<DT_RADIATION_COLOR>辐射异常</DT_RADIATION_COLOR>`
_TAG_DT = re.compile(r"</?DT_[A-Z_]+>", re.I)
#: 占位符 `|FREQ|` `|STAT|%` `|DURATION|` 等
_PH_TOKEN = re.compile(r"\|[A-Z_0-9]+\|")
#: 数字（含千分位 `1,200`）。纯 `\d+` 会把 `1,200` 拆成 1 和 200，
#: 导致护甲/生命的数值替换错位（Arcane Tanker/Ultimatum 实测踩到）。
_NUM_PAT = r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?"
_NUM_RE = re.compile(_NUM_PAT)
#: 中文满级句尾常缀「赋能复活次数 +1」——英文该级未必有，比对数字前先剥掉
_REVIVE_TAIL = re.compile(r"[，,;；]?\s*赋能复活次数\s*\+?\s*\d+\s*$")
#: 英文同理：`… 15s cooldown, +1 Arcane Revive; +1 Arcane Revive`。
#: 不剥掉它，单位类别会比中文多出若干计数，导致整行退化回英文（L3~L5 常见）。
_REVIVE_EN = re.compile(
    r"[，,;；]?\s*\+\s*(\d+)\s*Arcane Revive(?:\s*[；;]\s*\+\s*\d+\s*Arcane Revive)*",
    re.I)


def _arcane_desc_tpl(unique_name: str) -> str:
    """赋能 → 官方中文效果模板（``/Lotus/Language/Arcanes/{末段}Desc``），没有返回空串。

    只有较新的赋能才收录；老的（充沛 / 加速 / 神盾 …）没有，靠满级中文句兜底。
    """
    if not unique_name:
        return ""
    tail = str(unique_name).rstrip("/").split("/")[-1]
    v = mw._dict_zh().get("/Lotus/Language/Arcanes/%sDesc" % tail)
    return str(v) if v and re.search(r"[一-鿿]", str(v)) else ""


#: 数值 + 单位 → 语义标签。中英顺序常常不同（「15 米内…恢复 150 能量」vs
#: 「replenish 25 Energy … within 15m」），**绝不能按位置替换数字**，否则「15 米」
#: 会被写成「25 米」、「150 能量」写成「15 能量」（2026-12-11 实测踩到）。
#: 这里按单位把数值归类，再按类别对接。
_UNIT_EN = (
    (re.compile(r"(\d[\d,]*(?:\.\d+)?)\s*%"), "pct"),
    (re.compile(r"(\d[\d,]*(?:\.\d+)?)\s*m\b", re.I), "dist"),
    (re.compile(r"(\d[\d,]*(?:\.\d+)?)\s*(?:Energy|Health|Shield)\b", re.I), "res"),
    (re.compile(r"(\d[\d,]*(?:\.\d+)?)\s*Armou?r\b", re.I), "armor"),
    (re.compile(r"(\d[\d,]*(?:\.\d+)?)\s*s\b", re.I), "time"),
)
_UNIT_CN = (
    (re.compile(r"(\d[\d,]*(?:\.\d+)?)\s*%"), "pct"),
    (re.compile(r"(\d[\d,]*(?:\.\d+)?)\s*米"), "dist"),
    (re.compile(r"(\d[\d,]*(?:\.\d+)?)\s*(?:的|战甲|同伴|护甲)*\s*(?:能量|生命值|生命|护盾|超宏防护)"), "res"),
    (re.compile(r"(\d[\d,]*(?:\.\d+)?)\s*护甲"), "armor"),
    (re.compile(r"(\d[\d,]*(?:\.\d+)?)\s*秒"), "time"),
)


def _tag_units(text: str, rules) -> list[tuple[int, int, str, str]]:
    """把文本里的数值标注单位类别：``[(start, end, 值, 类别)]``，按出现顺序。

    类别只有 pct / dist / res / time / other；不带已知单位的归 other。
    """
    out = []
    for m in re.finditer(_NUM_PAT, text):
        tag = "other"
        for rx, name in rules:
            mm = rx.match(text, m.start())
            if mm and mm.start() == m.start():
                tag = name
                break
        out.append((m.start(), m.end(), m.group(0), tag))
    return out


def _sub_units(cn_text: str, en_text: str) -> str | None:
    """按**单位类别**把 ``en_text`` 的数值搬进 ``cn_text``；对不上就返回 None。

    中英语序常常不同（「15 米内…恢复 150 能量」vs「replenish 25 Energy … 15m」），
    按位置替换会把米/能量写反（实测踩过）。这里只认「类别与数量完全一致」的替换，
    任何不确定一律 None → 上层保留英文原文，绝不输出错数值。
    """
    cn = _tag_units(cn_text, _UNIT_CN)
    en = _tag_units(en_text, _UNIT_EN)
    if not cn or len(cn) != len(en):
        return None
    if sorted(x[3] for x in cn) != sorted(x[3] for x in en):
        return None
    from collections import defaultdict, deque
    pool: dict[str, deque] = defaultdict(deque)
    for _, _, val, tag in en:
        pool[tag].append(val)
    res, last = [], 0
    for start, end, val, tag in cn:
        res.append(cn_text[last:start])
        res.append(pool[tag].popleft() if pool[tag] else val)
        last = end
    res.append(cn_text[last:])
    return "".join(res)


def _sub_units_linewise(cn_text: str, en_text: str) -> str | None:
    """按行对齐后逐行换数；行数/类别对不上就整体返回 None。

    中英描述的分行结构基本一致（``On X:\\n效果``），按行比对齐整句更稳：
    有些满级中文句比该级英文多出「满级附加效果」若干行，这里只取前 len(en) 行，
    多出来的行属于满级追加，不该混进低等级。
    """
    # ⚠️ 数据里的换行常是**字面 `\n` 两个字符**（`"On Kill:\\n+5%…"`），不是真换行。
    # 不规范化就拆不出一行行，行对齐永远失败（主要无情这类的根因）。
    cn_text = str(cn_text).replace("\\n", "\n")
    en_text = str(en_text).replace("\\n", "\n")
    cn_lines = cn_text.split("\n")
    en_lines = en_text.split("\n")
    if not en_lines or len(en_lines) > len(cn_lines):
        return None
    out = []
    for i, en_line in enumerate(en_lines):
        cn_line = cn_lines[i]
        got = _sub_units(cn_line, en_line)
        if got is None:
            # 该行两边都没数字 → 原样（如「On Kill:」/「击杀时：」）
            if not _NUM_RE.search(en_line) and not _NUM_RE.search(cn_line):
                got = cn_line
            else:
                return None
        out.append(got)
    return "\n".join(out)


def _arcane_effects_zh(levels, full, unique_name: str) -> list[list[str]]:
    """赋能等级效果表 → 每级中文（尽力翻，翻不动保留英文）。

    三层策略（2026-12-11 用户「等级效果还是纯英文」）：
    1. **官方模板 + 数值顺序填充**：``/{末段}Desc`` 有中文模板时，用该级英文里的数字
       按顺序替换占位符，再剥掉颜色标签（``<DT_RADIATION_COLOR>``），最贴近官方措辞。
    2. **满级中文句 + 数值替换**：用 ``arcane_full['max']`` 的中文满级描述当模板，
       把其中数字按位替换成该级英文的数字（数字个数必须一致，否则不敢替换）。
    3. 都不可用 → 保留英文原文（绝不硬译）。
    """
    tpl = _arcane_desc_tpl(unique_name)
    # 🚨 对齐必须用**保留原始换行**的文本：_clean() 会把 \n 压成「，」，
    # 行结构一旦丢掉，_sub_units_linewise 就永远配不上（主要无情等因此整片退化英文）。
    # 两套形态都要：整句（_uniq 合并，替换成功率最高，主力）+ 原始换行（按行兜底，
    # 救「满级句比该级多出附加效果行」这类）。单独用任何一个都会漏。
    mx = _uniq((full or {}).get("max") or [])
    mx_flat = "；".join(mx)
    mx_flat_core = _REVIVE_TAIL.sub("", mx_flat).strip() if re.search(r"[一-鿿]", mx_flat) else ""
    mx_lines = [str(x) for x in ((full or {}).get("max") or []) if str(x).strip()]
    mx_raw = "\n".join(mx_lines)
    if re.search(r"[一-鿿]", mx_raw):
        keep = [ln for ln in mx_raw.split("\n")
                if not re.fullmatch(r"\s*赋能复活次数\s*\+?\s*\d+\s*", ln)]
        mx_raw_core = _REVIVE_TAIL.sub("", "\n".join(keep).strip()).strip()
    else:
        mx_raw_core = ""
    rows = []
    for r, ls in enumerate(levels or []):
        en_raw = "\n".join(str(s) for s in (ls.get("stats") or []))
        en = "；".join(_clean(s) for s in (ls.get("stats") or []))
        zh = ""
        if tpl and en:
            tokens = _PH_TOKEN.findall(tpl)
            nums = _NUM_RE.findall(en)
            if tokens and nums:
                # 模板占位符按顺序吃英文数字；个数不足就放弃（宁缺勿错）
                if len(nums) >= len(tokens):
                    it = iter(nums)
                    zh = _TAG_DT.sub("", _PH_TOKEN.sub(lambda m: next(it), tpl))
        if not zh and en_raw:
            # 先剥掉英文里的「+1 Arcane Revive」尾缀再比对，否则单位类别对不上
            # 会让 L3~L5 整行退化回英文；替换成功后按英文把中文尾缀补回去。
            en_core = _REVIVE_EN.sub("", en_raw).strip()
            revive = _REVIVE_EN.search(en_raw)
            # 整句优先（成功率高），再试剥离 revive 后的整句，最后行对齐兜底
            got = (_sub_units(mx_flat_core, en)
                   or _sub_units(mx_flat_core, en_core)
                   or (_sub_units_linewise(mx_raw_core, en_core) if mx_raw_core else "")
                   or "")
            if got:
                got = _clean(got)
                if revive:
                    got = got.rstrip("。；;，, ") + "，赋能复活次数 +%s" % revive.group(1)
                zh = got
        rows.append([str(r), zh or en])
    return rows


def _arcane(word: str) -> dict | None:
    w = str(word or "").strip()
    raw = mw._norm(w).replace("·", "")
    if not raw:
        return None
    zh_map = _arcane_zh().get("map") or {}
    zh2en = _arcane_zh().get("zh2en") or {}
    en = ""
    # 中文全名匹配：**任何前缀都认**，不只有「赋能」。
    # 中文赋能名按类别分前缀：赋能·加速 / 近战·刃影 / 主要·无情 / 次要·死首 /
    # 魔导·XXX / 神威·XXX / 正直·XXX / 瀑流·XXX / 蜕化·XXX / 双枪·滑射 …
    # 旧代码只认 startswith("赋能")，于是 `近战刃影`（官方名「近战·刃影」）永远查不到
    # （2026-12-11 用户反馈）。全名去点比较不会误伤裸词：zh_map 的值都是「前缀·名」，
    # 裸「加速」去点是「加速」，不等于「赋能加速」，所以歧义写法仍不被兜底。
    for k, v in zh_map.items():
        if mw._norm(v).replace("·", "") == raw:
            en = str(k)
            break
    # 裸名再试一次（2026-12-12）：「充沛」→「赋能·充沛」。
    # 不做这层，`wk 充沛` 会被 MOD「充沛射击」抢走，`wk 壁垒` 直接查不到。
    if not en:
        for k, v in zh_map.items():
            if mw._norm(str(v).split("·")[-1]).replace("·", "") == raw:
                en = str(k)
                break
    if not en and raw.startswith("赋能"):
        hit = zh2en.get(w) or zh2en.get(str(word or "").strip())
        if isinstance(hit, list) and hit:
            en = str(hit[0])
    if not en:
        hit = next((a for a in _arcanes()
                    if mw._norm(str(a.get("name") or "")) == raw), None)
        if hit:
            en = str(hit.get("name") or "")
    if not en:
        return None
    entry = next((a for a in _arcanes()
                  if str(a.get("name") or "").lower() == en.lower()), None)
    if not entry:
        return None
    full = _arcane_full().get(en.lower()) or {}
    name = str(entry.get("name") or en)
    levels = entry.get("levelStats") or []
    max_rank = max(len(levels) - 1, 0)
    atype = str(entry.get("type") or "")
    stats = [
        ("类型", _ARCANE_TYPE_ZH.get(atype.lower(), atype or "—")),
        ("稀有度", str(full.get("rarity") or entry.get("rarity") or "—")),
        ("最高等级", str(max_rank)),
        ("可交易", "是" if entry.get("tradable") else "否"),
    ]
    blocks = []
    max_lines = list(full.get("max") or [])
    if not max_lines and levels:
        max_lines = list(levels[-1].get("stats") or [])
    max_lines = _uniq(max_lines)
    if max_lines:
        blocks.append({"kind": "text", "title": "满级效果",
                       "body": "；".join(max_lines)})
    if max_rank:
        # 等级效果：优先官方中文（模板+数值 / 满级句换数），翻不动的保留英文原文
        rows = _arcane_effects_zh(levels, full,
                                  str(entry.get("uniqueName") or ""))
        all_zh = all(re.search(r"[一-鿿]", row[1]) for row in rows) if rows else False
        blocks.append({
            "kind": "table",
            # 全部翻成中文才敢去掉「官方原文」后缀，否则如实标注仍有原文
            "title": "等级效果" if all_zh else "等级效果（含官方原文）",
            "cols": [("等级", 52), ("效果", 0)],
            "rows": rows, "wrap": 1, "empty": "",
        })
    srcs = _source_rows(entry.get("drops"))
    blocks.append({
        "kind": "table", "title": "获取（官方掉落表）",
        "cols": [("类型", 52), ("来源", 0), ("轮次", 52), ("几率", 78)],
        "rows": [[s["type"], s["label"], s["rot"] or "—", _pct(s["chance"] / 100.0)]
                 for s in srcs],
        "empty": "—",
    })
    return {
        "card": CARD_TITLE, "kind": "赋能",
        "title": str(full.get("zh") or name),
        "sub": " · ".join([x for x in (name, "赋能") if x]),
        "badge": "",
        "stats": stats, "blocks": blocks,
        "icon": {"image": str(entry.get("imageName") or "") or None,
                 "en": name, "un": str(entry.get("uniqueName") or "") or None},
        # 赋能真图标 = 「稀有度底板 + 赋能符文」两层叠加（wiki 就是这么显示的）。
        # DE 只给符文（ArcaneProjectionXX），底板是官方参考卡的金属外框，
        # 缺底板时卡片看着和 wiki 完全不同（2026-12-11 用户「图片拿错了」）。
        "plate": _arcane_plate_path(str((_ARCANE_RARITY.get(
            str(full.get("rarity") or "").strip(), "")) or "")),
        # 官方合成画布宽高比（Module:ArcaneInfobox 容器 512×328）。模板据此把图标
        # 盒按比例做横向，而不是塞进正方形（否则符文和底板比例全错）。
        "icon_aspect": _ARCANE_ICON_ASPECT,
    }


# ---------------------------------------------------------------- 武器
def _weapon_hit(word: str) -> tuple[str, dict] | None:
    """名称 → (类别, 条目)。三路：精确名 → 社区外号 → 中文名反查。"""
    key = _wkey(word)
    if not key:
        return None
    hit = _weapons().get(key)
    if hit:
        return hit
    # 玩家简写「结尾 P = Prime」（野马p / 席芭莉丝p），与 MOD 那边同一套习惯。
    # 外号+p（如 `托里德p`）要先把外号翻成官方名再加 Prime，否则「外号prime」永远查不到。
    if len(key) > 1 and key.endswith("p"):
        hit = _weapons().get(key[:-1] + "prime")
        if hit:
            return hit
        al = _alias(key[:-1])
        if al:
            hit = (_weapons().get(_wkey(al + "prime"))
                   or _weapons().get(_wkey(al)))
            if hit:
                return hit
    # 社区外号（托里德 / 月神 / 绝路 …）翻成官方原名再查一次
    alt = _alias(word)
    if alt:
        hit = _weapons().get(_wkey(alt))
        if hit:
            return hit
    # 中文名反查（zh_names.json）：名字表漏收 / 官方名带间隔点时兜底
    for en in _zh_en().get(key, ()):
        hit = _weapons().get(_wkey(en))
        if hit:
            return hit
    # 中文倒装：玩家常把官方名的后缀词说在前面（「亡魂弗拉克斯」= 官方
    # 「弗拉克斯·亡魂」/ Furax Wraith）。把已知后缀词从开头移到末尾再查一次，
    # 只重排明确登记的后缀词，不做任意字符排列（防误伤聊天）。
    for suf in _CN_SUFFIX_WORDS:
        if key.startswith(suf) and len(key) > len(suf):
            alt_key = key[len(suf):] + suf
            for en in _zh_en().get(alt_key, ()):
                hit = _weapons().get(_wkey(en))
                if hit:
                    return hit
    return None


def _weapon(word: str) -> dict | None:
    hit = _weapon_hit(word)
    if not hit:
        return None
    key = _wkey(word)
    cat, entry = hit
    name = str(entry.get("name") or key)
    zh_name, zh_desc = _weapon_lang().get(str(entry.get("uniqueName") or ""), ("", ""))
    if not zh_desc:
        # uniqueName 末段推不出语言表 key 的武器（托里德 = BioWeapon，真 key 叫
        # ToridDesc），按英文名再查一刀，否则简介永远只有英文 description。
        zh_desc = _desc_by_en_name(str(entry.get("name") or ""))
    if not zh_name:
        zh_name = _zh_by_en().get(_wkey(name), "")
    stats = [
        ("伤害", _num(entry.get("totalDamage"))),
        ("暴击几率", _pct(entry.get("criticalChance"))),
        ("暴击倍率", _num(entry.get("criticalMultiplier"), 1) if entry.get("criticalMultiplier") else "—"),
        ("触发几率", _pct(entry.get("procChance"))),
        ("射速", _num(entry.get("fireRate"), 2)),
        ("弹匣", _num(entry.get("magazineSize"))),
        ("装填", (_num(entry.get("reloadTime"), 2) + "s") if entry.get("reloadTime") else "—"),
        ("段位要求", _num(entry.get("masteryReq"))),
        ("紫卡倾向", _num(RIVEN_DISPOSITION, 1)),
        ("类型", _WEAPON_TYPE_ZH.get(str(entry.get("type") or cat).strip().lower(),
                                     str(entry.get("type") or cat))),
        ("扳机", _TRIGGER_ZH.get(str(entry.get("trigger") or "").strip().lower(),
                                 str(entry.get("trigger") or "—"))),
        ("可交易", "是" if entry.get("tradable") else "否"),
    ]
    blocks: list[dict] = []
    desc = _clean(zh_desc or entry.get("description"))
    if desc:
        blocks.append({"kind": "text", "title": "简介", "body": desc})
    dmg = entry.get("damage") or {}
    rows = []
    for k, v in dmg.items():
        if k in ("total", "cinematic") or not isinstance(v, (int, float)):
            continue
        if float(v) > 0 and k in _DMG_ZH:
            rows.append([_DMG_ZH[k], _num(v, 1)])
    if rows:
        rows.sort(key=lambda r: -float(r[1]))
        blocks.append({
            "kind": "table", "title": "伤害构成",
            "cols": [("类型", 96), ("数值", 0)],
            "rows": rows, "empty": "",
        })
    comps = entry.get("components") or []
    if comps:
        blocks.append({
            "kind": "table", "title": "部件获取",
            "cols": [("部件", 88), ("获取来源", 0)],
            "rows": _component_rows(comps, zh_name, entry, name), "wrap": 1,
            "empty": _item_empty_note(entry, str(entry.get("name") or "")),
        })
    _ty = str(entry.get("type") or "")
    sub_parts = (([name] if zh_name else [])
                 + [cat, _WEAPON_TYPE_ZH.get(_ty.strip().lower(), _ty)])
    return {
        "card": CARD_TITLE, "kind": "武器",
        "title": zh_name or name,
        "sub": " · ".join([x for x in sub_parts if x]),
        "badge": "PRIME" if entry.get("isPrime") else "",
        "stats": stats, "blocks": blocks,
        "icon": {"image": str(entry.get("imageName") or "") or None,
                 "en": name, "un": str(entry.get("uniqueName") or "") or None},
    }


# ---------------------------------------------------------------- 遗物 / 特殊物品
#: 遗物纪元中文（官方客户端用词）
_ERA_ZH = {"Lith": "古纪", "Meso": "前纪", "Neo": "中纪", "Axi": "后纪"}
_ERA_REV = {v: k for k, v in _ERA_ZH.items()}
_RARITY_ZH = {"Common": "普通", "Uncommon": "罕见", "Rare": "稀有",
              "Legendary": "传说", "Uncommon ": "罕见"}
# 官方语言表未收录、但中文维基/客户端已有稳定译名的专有名词。
# 节点名（Formido / Plato 等）中文维基 nameZh 仍是原文，不在这里硬编。
_DISPLAY_ZH = {
    "Corrupted Vor": "堕落的Vor",
    "Hallowed Flame Mission Caches": "圣焰任务缓存",
    "Hallowed Flame Endurance Caches": "圣焰生存缓存",
}
_TAG_B = re.compile(r"</?b>", re.I)


@lru_cache(maxsize=1)
def _official_resource_names() -> dict[str, dict]:
    """DE 官方 ExportResources 全量英中对照 + uniqueName（wf_sync 每日同步）。"""
    try:
        d = _read_json("resource_names.json")
        if not isinstance(d, dict):
            return {}
        out: dict[str, dict] = {}
        for k, v in d.items():
            if not k:
                continue
            # 兼容旧格式（值直接是中文字符串）
            out[str(k)] = {"zh": str(v), "un": ""} if isinstance(v, str) else dict(v or {})
        return out
    except Exception:  # noqa: BLE001 — 老部署没有这张表时退回旧译名通道
        return {}


def _resource_unique_name(en: str) -> str:
    """官方资源英文名 → DE uniqueName（给图标直连全量贴图用）。"""
    return str((_official_resource_names().get(str(en) or "") or {}).get("un") or "")


def _display_zh(text: str) -> str:
    """显示名中文优先：专有名词表 → DE 官方资源/语言表 → 原文。"""
    raw = str(text or "").strip()
    if not raw:
        return raw
    if raw in _DISPLAY_ZH:
        return _DISPLAY_ZH[raw]
    zh = str((_official_resource_names().get(raw) or {}).get("zh") or "")
    if zh:
        return zh
    return mw.zh_text(re.sub(r"[\s\-]", "", raw)) or raw


@lru_cache(maxsize=1)
def _relics() -> list[dict]:
    return _read_json("drop_data/relics.json")


@lru_cache(maxsize=1)
def _drop_index() -> dict[str, list[tuple[str, str, float]]]:
    """扁平官方掉落表 ``all.slim.json`` → ``物品名 → [(地点, 稀有度, 几率%)]``。

    这张表是遗物掉落地点与「特殊物品」来源的唯一真源：``relics.json`` 只有
    34/773 条带 ``locations``，星图奖励表里又没有「Xxx Relic」条目，
    所以遗物在哪掉只能查这里（实测 4056 条遗物行）。
    """
    try:
        rows = _read_json("drop_data/all.slim.json")
    except (OSError, ValueError):
        return {}
    idx: dict[str, list[tuple[str, str, float]]] = {}
    for r in rows:
        if not isinstance(r, dict):
            continue
        item = str(r.get("item") or "")
        if not item:
            continue
        try:
            ch = float(r.get("chance") or 0)
        except (TypeError, ValueError):
            continue
        idx.setdefault(item, []).append(
            (_TAG_B.sub("", str(r.get("place") or "")), str(r.get("rarity") or ""), ch))
    return idx


@lru_cache(maxsize=1)
def _misc_items() -> list[dict]:
    return _read_json("drop_data/miscItems.json").get("miscItems") or []


def _places_to_rows(entries, limit: int = 12) -> list[dict]:
    """``[(place, rarity, chance)]`` → 来源行（类型 / 来源 / 轮次 / 几率）。"""
    seen: dict[tuple, dict] = {}
    for place, _rarity, chance in entries:
        kind, where, node, rot = mw._parse_location(place)
        if not where:
            continue
        typ, label = _loc_label(kind, where, node)
        label = _display_zh(label)
        key = (typ, label, rot, round(chance, 2))
        if key in seen:
            seen[key]["count"] += 1
        else:
            seen[key] = {"type": typ, "label": label, "rot": rot,
                         "chance": round(chance, 2), "count": 1}
    rows = sorted(seen.values(), key=lambda r: (-r["chance"], r["type"], r["label"]))
    return rows[:limit]


def _source_table(title: str, rows: list[dict], empty: str) -> dict:
    return {
        "kind": "table", "title": title,
        "cols": [("类型", 52), ("来源", 0), ("轮次", 52), ("几率", 78)],
        "rows": [[r["type"], r["label"], r["rot"] or "—", _pct(r["chance"] / 100.0)]
                 for r in rows],
        "empty": empty,
    }


def _relic(word: str) -> dict | None:
    """遗物卡：纪元 + 入库状态 + 六件奖励（官方未精炼概率）+ 掉落地点。"""
    w = str(word or "").strip()
    if not w:
        return None
    raw = w
    for suf in (" Relic", " relic", "遗物", " 遗物"):
        if raw.endswith(suf):
            raw = raw[: -len(suf)]
    raw = raw.strip()
    for zh, en in _ERA_REV.items():
        if raw.startswith(zh):
            raw = en + raw[len(zh):]
            break
    key = mw._norm(raw)
    if not key:
        return None
    entry = next((r for r in _relics() if mw._norm(str(r.get("name") or "")) == key), None)
    if not entry:
        return None
    name = str(entry.get("name") or raw)
    era = name.split(" ")[0]
    vaulted = bool((entry.get("vaultInfo") or {}).get("vaulted"))
    rewards = [r for r in entry.get("rewards") or [] if isinstance(r, dict)]
    rows = []
    for r in rewards:
        item = r.get("item") or {}
        rarity = str(r.get("rarity") or "")
        # 奖励物品名走官方语言表：Prime 部件（Akstiletto Prime Barrel →
        # 史提托双枪 Prime 枪管）等都有官方中文，不翻就整列英文（2026-12-11）。
        # 用 uniqueName 末段拼 key 命中率最高（与 _component_rows 同一套办法），
        # 查不到退回显示名，再查不到保留英文。
        iname = str(item.get("name") or "")
        itail = str(item.get("uniqueName") or "").rstrip("/").split("/")[-1]
        izh = mw.zh_text(itail) if itail else ""
        if not izh or izh == itail:
            izh = mw.zh_text(re.sub(r"[\s\-]", "", iname)) if iname else ""
        if not izh or izh == re.sub(r"[\s\-]", "", iname):
            izh = iname
        rows.append([_RARITY_ZH.get(rarity, rarity), izh,
                     _pct((r.get("chance") or 0) / 100.0)])
    places = _drop_index().get(name + " Relic") or []
    # 去重后是全量；表格只列几率最高的 12 处，标题里写清总处数（免得 20 条 vs 12 行对不上）
    all_srcs = _places_to_rows(places, limit=10 ** 6)
    srcs = all_srcs[:12]
    # 表格只列几率最高的 12 处；总处数写进信息格，免得「107 条」和 12 行对不上
    places_txt = ("%d 处（列 %d）" % (len(all_srcs), len(srcs))
                  if len(all_srcs) > len(srcs) else "%d 处" % len(all_srcs))
    stats = [
        ("纪元", _ERA_ZH.get(era, era)),
        ("状态", "已入库" if vaulted else "可获取"),
        ("奖励", "%d 件" % len(rows)),
        ("掉落地点", places_txt),
        ("精炼", "未精炼（Intact）"),
        ("编号", name.split(" ", 1)[1] if " " in name else name),
    ]
    blocks = [
        {"kind": "table", "title": "奖励（官方未精炼概率）",
         "cols": [("稀有度", 64), ("物品", 0), ("几率", 78)],
         "rows": rows, "wrap": 1, "empty": "官方数据里没有这件遗物的奖励记录"},
        _source_table("掉落地点（官方掉落表）", srcs,
                      "已入库 · 暂不掉落"),
    ]
    return {
        "card": CARD_TITLE, "kind": "遗物",
        "title": "%s %s" % (_ERA_ZH.get(era, era), name.split(" ", 1)[-1]),
        "sub": " · ".join([x for x in (name, "遗物") if x]),
        "badge": "入库" if vaulted else "",
        "stats": stats, "blocks": blocks,
        "icon": {
            "image": None, "en": name,
            "un": str(entry.get("uniqueName") or "") or None,
            # 单张遗物图下载失败/超时 → 纪元通用图，保证卡面永远有图
            "fallback": str(_RELIC_ICON_DIR / _RELIC_GENERIC.get(era, "RelicNeoD.png")),
        },
    }


@lru_cache(maxsize=1)
def _drop_zh_to_en() -> dict[str, str]:
    """官方掉落表的「中文官方名 → 英文 item 名」反查索引。

    `_special()` 原来只认英文名：`wk Argon Crystal` 能出卡，`wk 氩结晶` 却 miss。
    中文译名本来就由同一张 DE 官方语言表给出（`mw.zh_text`），这里从掉落表
    真源动态派生反查，不写死任何词条；新增资源只要进了掉落表就自动能查。
    """
    out: dict[str, str] = {}
    for name in _drop_index():
        # 掉落表里资源常带数量前缀（10X Alloy Plate），中文玩家只会打「合金板」。
        core = re.sub(r"^\s*\d+\s*[xX]\s+", "", name)
        for source in (name, core):
            zh = _display_zh(source)
            if zh:
                out.setdefault(mw._norm(zh), name)
    return out


def _special(word: str) -> dict | None:
    """特殊物品卡：官方掉落表里出现的任何非 MOD / 装备物品（材料 / 消耗品 / 蓝图 / 现金匣 …）。"""
    w = str(word or "").strip()
    if not w:
        return None
    idx = _drop_index()
    key = mw._norm(w)
    name = next((k for k in idx if mw._norm(k) == key), None)
    if not name:
        # 中文官方名 → 英文原名（氩结晶 → Argon Crystal / 合金板 → Alloy Plate）
        name = _drop_zh_to_en().get(key)
    if not name:
        return None
    entries = idx.get(name) or []
    srcs = _places_to_rows(entries)
    enemies = []
    for e in _misc_items():
        for it in e.get("items") or []:
            if not isinstance(it, dict) or it.get("itemName") != name:
                continue
            try:
                t = float(e.get("enemyItemDropChance") or 0)
                c = float(it.get("chance") or 0)
            except (TypeError, ValueError):
                continue
            enemies.append({
                "name": _display_zh(str(e.get("enemyName") or "")),
                "table": t, "item": c, "total": t * c / 100.0,
                "kill": (100.0 / (t * c / 100.0)) if t * c else 0.0,
            })
    enemies.sort(key=lambda r: -r["total"])
    from collections import Counter
    rarities = {r[1] for r in entries if r[1]}
    rarity = Counter(r[1] for r in entries if r[1]).most_common(1)
    # 物品名官方中文（Akstiletto Prime Barrel → 史提托双枪 Prime 枪管）；
    # 官方表没有的原样保留英文，不硬译。
    # 掉落表里「750X Alloy Plate」这类带数量前缀的条目，卡面只显示物品本身
    name_core = re.sub(r"^\s*\d+\s*[xX]\s+", "", name)
    name_zh = _display_zh(name_core)
    stats = [
        ("名称", name_zh),
        ("稀有度", _RARITY_ZH.get(rarity[0][0], rarity[0][0])
         if rarity and len(rarities) == 1 else "—"),
        ("掉落条目", str(len(entries))),
        ("敌人掉落", str(len(enemies))),
    ]
    blocks = [
        _source_table("来源", srcs, "—"),
    ]
    if enemies:
        blocks.append({
            "kind": "table", "title": "敌人掉落（官方掉落表）",
            "cols": [("敌人", 0), ("物品几率", 78), ("期望击杀", 78)],
            "rows": [[mw.zh_text(e["name"]), _pct(e["item"] / 100.0),
                      "%d" % round(e["kill"])] for e in enemies[:10]],
            "wrap": 0, "empty": "",
        })
    return {
        "card": CARD_TITLE, "kind": "特殊物品",
        "title": name_zh, "sub": "特殊物品 · 官方掉落表",
        "badge": "", "stats": stats, "blocks": blocks,
        # 图标必须去掉数量前缀：掉落表键是「240X Polymer Bundle」，
        # 但 DE/WFCD 图标索引只认核心名「Polymer Bundle」；再带官方
        # uniqueName，Aggristone 这类不在本地武器库的新资源也能直连 DE 贴图。
        "icon": {"image": None, "en": name_core,
                 "un": _resource_unique_name(name_core) or None},
    }


# ---------------------------------------------------------------- 入口
#: 玩家手打常见的顺序颠倒（日志 2026-12-12 18:16/18:25 两种写法都出现过）。
#: 只做这一条确定的别名，不扩成模糊匹配，避免吞掉别的物品名。
_RESOURCE_ALIAS = {"旋龙根": "龙旋根"}


@lru_cache(maxsize=1)
def _resource_names() -> dict[str, dict]:
    """官方语言表里的双衍王境植物资源与对应船饰：标签 → 名字/描述/uniqueName。

    真源两处，全是客户端自带数据，不靠 wiki 页面：
    * ``/Lotus/Language/Duviri/DuviriPlant[X]ContainerName`` + ``...ItemDesc``
    * ``/Lotus/Language/Plants/LisetPropDUVxGardeningPlant[X]Grown(Desc)``
    uniqueName 对应 ``data/warframe_icons/_de_weapon_map.json`` 里真实存在的
    DE PublicExport 贴图（此前资源卡没图，就是没把这条链接上）。
    """
    d = _dict_zh()
    out: dict[str, dict] = {}
    for key, val in d.items():
        key = str(key)
        name = str(val or "").strip()
        if not re.search(r"[一-鿿]", name):
            continue
        m = re.fullmatch(
            r"/Lotus/Language/Duviri/(DuviriPlant[A-G])(?:ContainerName|ItemName)", key)
        if m:
            tag = m.group(1)
            desc = str(d.get("/Lotus/Language/Duviri/%sItemDesc" % tag) or "")
            out.setdefault(tag, {}).update({
                "name": name,
                "desc": re.sub(r"\s+", " ", desc).replace("\r", "").strip(),
                "un": "/Lotus/Types/Gameplay/Duviri/Resource/DuviriPlantItem%s" % tag[-1],
            })
            continue
        m = re.fullmatch(
            r"/Lotus/Language/Plants/(LisetPropDUVxGardeningPlant[A-G]Grown)", key)
        if not m:
            continue
        plant = m.group(1)
        tag = "DuviriPlant" + re.search(r"Plant([A-G])Grown", plant).group(1)
        desc = str(d.get("/Lotus/Language/Plants/%sDesc" % plant) or "")
        out.setdefault(tag, {})["decor"] = {
            "name": name,
            "desc": re.sub(r"\s+", " ", desc).replace("\r", "").strip(),
            "un": "/Lotus/Types/Items/ShipDecos/Plants/%s" % plant,
        }
    return out


@lru_cache(maxsize=1)
def _resources() -> dict[str, tuple[str, str]]:
    """官方中文名 → (中文名, 官方描述)；资源和对应船饰都能查。"""
    out: dict[str, tuple[str, str]] = {}
    for info in _resource_names().values():
        for kind in ("self", "decor"):
            item = info if kind == "self" else info.get("decor")
            if not item:
                continue
            out[mw._norm(item["name"])] = (item["name"], item.get("desc") or "")
    return out


@lru_cache(maxsize=1)
def _resource_icons() -> dict[str, str]:
    """官方中文名 → DE uniqueName（真贴图键，缺图时 sender 会显式报错而非画占位）。"""
    out: dict[str, str] = {}
    for info in _resource_names().values():
        for kind in ("self", "decor"):
            item = info if kind == "self" else info.get("decor")
            if item and item.get("un"):
                out[mw._norm(item["name"])] = item["un"]
    return out


def _resource(word: str) -> dict | None:
    """资源卡（先只覆盖官方语言表里的双衍王境植物，缺图不画占位）。"""
    w = str(word or "").strip()
    if not w:
        return None
    key = mw._norm(_RESOURCE_ALIAS.get(w, w))
    hit = _resources().get(key)
    if not hit:
        return None
    name, desc = hit
    place = "双衍王境" if "双衍王境" in desc else ""
    body = re.sub(r"\s*获取地点：.*$", "", desc).strip() or desc
    stats = [("名称", name), ("类别", "双衍王境植物资源")]
    if place:
        stats.append(("获取地点", place))
    # 资源卡过去既没图也没按钮：DE 贴图 uniqueName 其实就在官方映射表里，
    # 关上这条链路就会变成「无图 + 只有官网按钮」（2026-12-12 用户截图）。
    un = _resource_icons().get(key)
    # 资源 ⇄ 船饰互跳：两个名字都来自官方语言表，不是编的关联。
    item_links: list[tuple[str, str]] = []
    other = name + "装饰" if not name.endswith("装饰") else name[:-2]
    if other and mw._norm(other) in _resources() and mw._norm(other) != key:
        item_links.append((other[:10], "wk " + other))
    howto_links: list[tuple[str, str]] = []
    if place:
        howto_links.append((place[:10],
                            "https://warframe.huijiwiki.com/wiki/"
                            + quote(place.replace(" ", "_"), safe="()_',.&-")))
    return {
        "card": CARD_TITLE, "kind": "资源",
        "title": name, "sub": "资源 · 官方语言表",
        "badge": "", "stats": stats,
        "blocks": [{"kind": "text", "title": "官方描述", "body": body}],
        "icon": {"image": None, "en": None, "un": un},
        "item_links": item_links, "howto_links": howto_links,
        "footer": "数据：DE 官方语言表（双衍王境）+ 官方图标库 · 描述逐字取自客户端",
    }


def _looks_arcane(word: str) -> bool:
    w = str(word or "").strip()
    if not w:
        return False
    if mw._norm(w).startswith("赋能"):
        return True
    zh_map = _arcane_zh().get("map") or {}
    raw = mw._norm(w).replace("·", "")
    for v in zh_map.values():
        full = mw._norm(v).replace("·", "")
        if full == raw:
            return True
        # 裸名（2026-12-12）：中文赋能名都是「前缀·名」，取末段。
        # 玩家说「充沛」「壁垒」「神盾」要的是赋能，而 MOD 表里有同名的
        # 「充沛射击」「神盾之风」，全名规则认不出裸名就会被 MOD 抢走，
        # 实测 `wk 充沛` 出的是 MOD「充沛射击」（答非所问）。
        if mw._norm(str(v).split("·")[-1]).replace("·", "") == raw:
            return True
    return False


def build_mod(word: str, prefix: bool = True) -> dict | None:
    """MOD 走截图版式那条链路，这里只做「能不能查到」的预检。"""
    data = mw.build(word, prefix=prefix)
    if not data:
        return None
    return {"card": mw.CARD_TITLE, "kind": "MOD",
            "title": str(data.get("zh") or ""), "mod": data}


#: 来源 → 可跳转卡片的按钮规则：(正则, 按钮标签, 目标口令)。
#: **只收语义严格一致、且目标口令真实存在**的来源（2026-12-11 全库统计 23341 条
#: 来源记录后逐项核对）：
#:   * 科研：时光科研/深层科研（Temporal/Deep Archimedea）+ 英择谛衰教室，同属科研体系
#:   * 灵化：双衍王境无尽回廊 —— 「灵化」卡本身就含普通回廊战甲轮换，点了有用
#:   * 信条：Sister Of Parvos（信条姐妹掉 Tenet 武器）
#:   * 六人组赏金：霍勒瓦尼亚的赏金（Antivirus Bounty / WF1999 Bounty）
#:   * 仲裁：Arbitrations
#: 刻意**不映射**的（查过数据/口令语义，映射会错）：
#:   * Kuva Lich（赤毒巫妖）：`赤毒` 裸口令没有对应卡片（只作市价前缀）
#:   * 裂隙/入侵/突击/警报/电波/奸商：这些是**轮换活动**，根本不作为固定掉落地点
#:     出现在物品掉落表里（全库 0 条），硬加就是编造来源
#:   * 普通星图节点、夜灵之类敌人：没有对应卡片
_LINK_RULES: tuple[tuple[str, str, str], ...] = (
    (r"时光科研|深层科研|英择谛衰教室|Temporal Archimedea|Deep Archimedea|Netracell",
     "科研", "科研"),
    (r"无尽回廊|The Circuit", "灵化", "灵化"),
    (r"Sister Of Parvos", "信条", "信条"),
    (r"Antivirus Bounty|WF1999 Bounty|霍勒瓦尼亚.*赏金", "六人组赏金", "六人组赏金"),
    # 各星球赏金（MOD 的 missions.mode 里是英文，如 `Level 50 - 70 Cetus Bounty`）
    (r"Cetus Bounty|希图斯赏金|奥斯陆赏金", "地球赏金", "地球赏金"),
    (r"Orb Vallis Bounty|福尔图娜赏金|索拉里斯赏金", "金星赏金", "金星赏金"),
    (r"Cambion Drift Bounty|英择谛赏金|亡者之城赏金", "火卫二赏金", "火卫二赏金"),
    (r"Arcana Isolation|扎里曼赏金|坚守者赏金", "扎里曼赏金", "扎里曼赏金"),
    (r"^仲裁$|Arbitrations", "仲裁", "仲裁"),
)

#: 同一张卡最多挂几个跳转按钮（QQ 按钮行宽有限，多了会换行挤压）。
_MAX_LINKS = 4


def _source_links(blocks, kind: str = "", missions=None) -> list[tuple[str, str]]:
    """从卡片的来源表里推「跳转别卡」按钮：[(标签, 口令)]，去重、限量。

    只扫表格单元格文本，按 :data:`_LINK_RULES` 正则匹配。匹配不到的来源一律
    不加按钮（宁可少，不可编造）。遗物额外补「裂隙」——遗物不是从裂隙掉，
    但开封只能进裂隙任务，按钮是实用跳转而非伪造来源。
    """
    out: list[tuple[str, str]] = []
    texts = []
    # MOD 卡的来源是结构化 missions（`mode` 形如「无尽回廊」「Cetus Bounty」），
    # 不在 blocks 表格里；遗物/武器等的来源在 blocks 表格行里。
    for m in (missions or []):
        texts.append(str(m.get("mode") or ""))
        for nd in (m.get("nodes") or []):
            texts.append("%s %s" % (nd.get("planet") or "", nd.get("node") or ""))
    for b in blocks or []:
        for r in (b.get("rows") or []):
            texts.extend(str(c) for c in (r or []))
        body = b.get("body")
        if body:
            texts.append(str(body))
    for t in texts:
        for pat, label, cmd in _LINK_RULES:
            if re.search(pat, t, re.I) and (label, cmd) not in out:
                out.append((label, cmd))
    if kind == "遗物":
        # 遗物 → 开图必经裂隙任务（放在最后，来源若有别的链接也保留）
        if ("裂隙", "裂隙") not in out:
            out.append(("裂隙", "裂隙"))
    return out[:_MAX_LINKS]


#: 部件名后缀（官方译名形如「史提托双枪 Prime 枪管」「布莱顿 Prime 枪托」）。
#: 官网正文里这类词是蓝色链接、点进去是**所属整件武器/战甲**的 wiki 页，
#: 所以这里也链到整件（`wk 史提托双枪 Prime`），不是部件本身。
_PART_SUFFIXES = (
    "枪管", "枪托", "枪机", "枪身", "弹匣", "握把", "握柄", "锤头", "刀刃", "刃部",
    "弓身", "弓弦", "连接器", "护手", "握杆", "蓝图", "系统", "机体", "神经光元",
    "上头", "下头", "外壳", "把手", "护罩", "核心", "枪口", "节",
)
#: `中纪 Z7 遗物 25.33% · 古纪 D…` → 取「中纪 Z7」
_RELIC_TOKEN = re.compile(
    r"(古纪|前纪|中纪|后纪|Lith|Meso|Neo|Axi)\s*([A-Z]{0,2}\d{1,2})", re.I)


#: 部件行首 → 按钮短前缀（用户口径：头 / 机 / 系 / 总）
_COMPONENT_SHORT = {
    "蓝图": "总", "总图": "总", "头部": "头", "神经光元": "头",
    "头部神经光元": "头", "机体": "机", "系统": "系",
}


def _component_short(name: str) -> str:
    """部件名 → 按钮前缀；未知武器部件保留原名（枪管/枪托/弹匣…）。"""
    s = re.sub(r"\s+", "", str(name or "")).strip()
    if not s:
        return ""
    if s in _COMPONENT_SHORT:
        return _COMPONENT_SHORT[s]
    # 武器/双持部件可能带「左/右」等前缀，剥到末尾 2 字更好读
    for suffix, short in (("神经光元", "头"), ("机体", "机"), ("系统", "系"),
                          ("蓝图", "总")):
        if s.endswith(suffix):
            return short
    return s


def _component_source_links(blocks, title: str = "", kind: str = "") -> list[tuple[str, str]]:
    """没有遗物的普通/特殊武器：部件 → 首条来源的 wiki 跳转（带部件前缀）。

    P 武器/战甲的遗物行由 :func:`_item_jump_links` 生成 `wk` 按钮；这里只处理
    「部件获取」表里不是遗物的行，例如弗拉克斯·亡魂的「希图斯，地球」。
    目标是来源词的 wiki 搜索页，不伪造具体卡片；前缀统一 `总/枪管/左拳套…`。
    """
    # 只给武器做「部件→来源」按钮；战甲的部件行是 Prime 遗物，走 item_links，
    # 普通战甲的来源又是一整段攻略文字，套进来会生成垃圾搜索按钮（Volt 实测）。
    if kind != "武器":
        return []
    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    for b in blocks or []:
        if str(b.get("title") or "").find("部件获取") < 0 or b.get("kind") != "table":
            continue
        for r in (b.get("rows") or []):
            src = " ".join(str(c) for c in (r[1:] or [])).strip()
            if not src or _RELIC_TOKEN.search(src):
                continue
            first = src.split(" · ")[0].strip()
            first = re.sub(r"\s+\d+(?:\.\d+)?%.*$", "", first).strip()
            first = re.sub(r"\s*等\s*\d+\s*处.*$", "", first).strip()
            if not first or first in ("—", "无", "-") or len(first) > 24:
                continue
            prefix = _component_short(str(r[0]) if r else "")
            label = (prefix + " " + first) if prefix else first
            url = wiki_search_url(first)
            key = label[:10] + "|" + url
            if url and key not in seen:
                seen.add(key)
                out.append((label[:10], url))
    return out[:6]


def _item_jump_links(blocks, kind: str, title: str = "") -> list[tuple[str, str]]:
    """卡片里「别的物品」→ ``wk <名称>`` 跳转按钮（对应官网正文的蓝色物品链接）。

    **只扫指定的表**，绝不泛扫表格单元格——实测泛扫会误命中
    「毒素」（伤害类型）/「系统」（部件名碎片）这类，跳过去是错的卡：

    * 表标题含「奖励」：第 2 列是奖励物品（遗物卡）。
      部件名先按 :data:`_PART_SUFFIXES` 剥到整件，剥不出整件就跳过。
    * 表标题含「部件获取」：每个部件行取**第一个**「XX 遗物」，
      标签加行首短前缀：战甲 `头/机/系/总`，武器 `枪管/枪托/…`。
      用户 2026-12-12：按钮必须让玩家一眼看出是哪个部件，不要四个都叫遗物名。
    * 只收 ``build()`` 真能查到卡的名字（链不过去就不加，绝不生成死按钮）。
    """
    out: list[tuple[str, str]] = []

    def add(name: str, label: str = "") -> None:
        nm = str(name or "").strip()
        if not nm or nm == title or len(nm) < 2:
            return
        lb = (str(label or "").strip() or nm)[:10]
        if any(lb == old_lb and nm == cmd[3:] for old_lb, cmd in out):
            return
        if _build_raw(nm):      # 必须真能出卡，否则就是死按钮
            out.append((lb, "wk " + nm))

    for b in blocks or []:
        ttl = str(b.get("title") or "")
        if b.get("kind") != "table":
            continue
        rows = b.get("rows") or []
        if "奖励" in ttl:
            for r in rows:
                if len(r) < 2:
                    continue
                nm = str(r[1]).strip()
                add(nm)                                  # 本身是整件（如 Prime 蓝图）？
                for suf in _PART_SUFFIXES:               # 否则剥到整件
                    if nm.endswith(suf):
                        add(nm[: -len(suf)].strip())
                        break
        elif "部件获取" in ttl:
            for r in rows:
                comp = str(r[0]) if r else ""
                src = " ".join(str(c) for c in r[1:])
                m = _RELIC_TOKEN.search(src)
                if not m:
                    continue
                relic = "%s %s" % (m.group(1), m.group(2).upper())
                prefix = _component_short(comp)
                add(relic, (prefix + " " + relic) if prefix else relic)
    if kind == "战甲":
        # 固定顺序：头 → 机 → 系 → 总（用户口径，别跟数据行序）
        order = {"头": 0, "机": 1, "系": 2, "总": 3}
        out.sort(key=lambda x: order.get(str(x[0]).split(" ")[0], 99))
    return out[:6]


_WIKI_SEARCH = "https://warframe.huijiwiki.com/index.php?search="
_WIKI_BASE = "https://warframe.huijiwiki.com"


def wiki_search_url(name: str) -> str:
    """物品 → 灰机 wiki 搜索页链接（卡上的「官网」跳转按钮）。"""
    from urllib.parse import quote
    nm = str(name or "").strip()
    return (_WIKI_SEARCH + quote(nm, safe="")) if nm else ""


def wiki_page_url(target: str) -> str:
    """入手方法正文里的蓝链 → 灰机 wiki 条目页（不是搜索页）。"""
    from urllib.parse import quote
    t = str(target or "").strip().replace(" ", "_")
    return (_WIKI_BASE + "/wiki/" + quote(t, safe="_")) if t else ""


@lru_cache(maxsize=1)
def _exact_item_names() -> frozenset[str]:
    """能出卡的**精确**物品名集合（中英都收），用于正文蓝链判定。

    🚨 绝不能拿 ``_build_raw(nm)`` 代替精确匹配：MOD 前缀兜底会把
    ``Melee`` 判成「近战指引」、`Sentient` 判成「Sentient 猛攻」、
    ``Archwing`` 判成「曲翼枪械行家」，按钮点了出的是毫不相干的卡，比不给按钮更糟。
    """
    out: set[str] = set()
    for f in ("Warframes.json", "Primary.json", "Secondary.json", "Melee.json",
              "Arch-Gun.json", "SentinelWeapons.json", "ExtraWeapons.json",
              "Arcanes.json"):
        try:
            rows = _read_json(f)
        except (OSError, ValueError):
            continue
        for r in rows:
            if not isinstance(r, dict):
                continue
            nm = str(r.get("name") or "").strip()
            if nm:
                out.add(_wkey(nm))
    for r in _warframes():
        nm = str((r or {}).get("name") or "").strip()
        if nm:
            out.add(_wkey(nm))
    for r in _arcanes():
        nm = str((r or {}).get("name") or "").strip()
        if nm:
            out.add(_wkey(nm))
    for r in _relics():
        nm = str((r or {}).get("name") or "").strip()
        if nm:
            out.add(_wkey(nm))
    for nm in _drop_index():
        if nm:
            out.add(_wkey(nm))
    out.update(_wkey(k) for k in _weapons())
    out.update(_wkey(k) for k in _zh_en())
    return frozenset(out)


def _exact_card_name(name: str) -> str:
    """精确匹配到真能出卡的物品名；匹配不上返回空串（宁可跳网页也不出错卡）。"""
    nm = str(name or "").strip()
    if len(nm) < 2:
        return ""
    if _wkey(nm) not in _exact_item_names():
        return ""
    return nm if _build_raw(nm) else ""


def build(word: str) -> dict | None:
    """通用物品解析（对外入口）：在 :func:`_build_raw` 结果上补「来源跳转按钮」。"""
    data = _build_raw(word)
    if not data:
        return None
    payload = data["mod"] if data.get("mod") else data
    _kind = str(data.get("kind") or payload.get("kind") or "")
    _title = str(payload.get("title") or payload.get("zh") or data.get("title") or "")
    links = _source_links(payload.get("blocks") or [], _kind, payload.get("missions"))
    if links:
        data["links"] = links
    # 卡内「别的物品」→ wk 互跳（对应官网表格里的蓝色物品链）
    jumps = _item_jump_links(payload.get("blocks") or [], _kind, _title)
    if jumps:
        data["item_links"] = jumps
    # 普通/特殊武器没有遗物来源时，部件 → 首条来源的 wiki 跳转（仍带部件前缀）
    comp_links = _component_source_links(payload.get("blocks") or [], _title, _kind)
    if comp_links:
        data["howto_links"] = comp_links
    # 入手方法正文里的蓝色 wiki 链（2026-12-11 Volt 截图那条 `[[Conclave|武形秘仪]]`）：
    #   * 目标若**精确**匹配到真物品 → `wk 目标` 回调按钮，点了直接出那件物品的卡片
    #     （用户：「跳转的结果最好生成卡片展示出来」）
    #   * 其余（道场/实验室/Conclave 这类非物品）→ 直达 wiki 条目页的 link 按钮
    # 🚨 判定必须用 _exact_card_name（精确名单），不能用 _build_raw 的 MOD 前缀兜底。
    hw_cards: list[tuple[str, str]] = []
    hw_links: list[tuple[str, str]] = []
    seen_url: set[str] = set()
    seen_card: set[str] = set()
    link_map = _wiki_howto_links()
    for key in (str(word or "").strip(), _title,
                str(payload.get("name") or ""), str(payload.get("en") or "")):
        for pair in (link_map.get(key) or []):
            if not isinstance(pair, (list, tuple)) or len(pair) < 2:
                continue
            label = str(pair[0] or "").strip()
            target = str(pair[1] or "")
            if not label:
                continue
            hit = _exact_card_name(target) or _exact_card_name(label)
            if hit and hit not in seen_card:
                seen_card.add(hit)
                hw_cards.append((label[:10], "wk " + hit))
                continue
            url = wiki_page_url(target)
            if url and url not in seen_url:
                seen_url.add(url)
                hw_links.append((label[:10], url))
    if hw_cards:
        data["howto_cards"] = hw_cards[:4]
    # 部件来源按钮优先：它带「总/枪管/左拳套」前缀，比旧 wiki 蓝链更直白；
    # 没有部件来源的卡才用旧蓝链兜底。
    if not data.get("howto_links") and not data.get("item_links") and hw_links:
        data["howto_links"] = hw_links[:4]
    # 官网搜索跳转（每张卡一个，link 型按钮）
    _url = wiki_search_url(_title)
    if _url:
        data["wiki_url"] = _url
    return data


def _build_raw(word: str) -> dict | None:
    """通用物品解析：返回带 ``kind`` 的卡数据；查不到返回 ``None``。

    分类不是「等用户报菜名」——按本地数据快照里真实存在的集合逐个试：

    MOD / 战甲 / 主武器 / 副武器 / 近战武器 / 曲翼枪械 / 守护武器 / 赋能 /
    遗物 / 特殊物品（官方掉落表里出现的材料、消耗品、蓝图、现金匣 …）。

    两轮匹配（顺序很重要）：

    1. **精确轮**：赋能全名 → MOD 精确 → 战甲 → 武器 → 遗物 → 特殊物品
       → 资源（官方语言表里的双衍王境植物，如「龙旋根」）。
       精确轮里 MOD 排在战甲前，因为 ``wk 膛线`` 是最常用问法；
       但只认精确，否则「Ash」会被 MOD 前缀兜底拽到占位条目 ``ashensetmod``。
    2. **前缀轮**：只剩 MOD（玩家常打半截中文名，如 ``wk 聚精``）。
    """
    w = str(word or "").strip()
    if not w:
        return None
    if _looks_arcane(w):
        got = _arcane(w)
        # 裸名歧义：赋能「加速」与 MOD「加速」同名时，MOD 精确命中优先；
        # 「充沛」这种只有赋能裸名、MOD 只有「充沛射击」的才会继续走赋能。
        if got and not build_mod(w, prefix=False):
            return got
    # 双衍植物等「资源卡」有官方描述/真图/来源说明，必须先于通用特殊物品卡，
    # 否则新增的全量资源反查会把它们抢成只有掉落表的普通特殊卡。
    for fn in (lambda s: build_mod(s, prefix=False), _warframe, _weapon,
               _relic, _arcane, _resource, _special):
        got = fn(w)
        if got:
            return got
    return build_mod(w, prefix=True)


def icon_ref(data: dict | None) -> dict:
    """取这张卡该用哪张官方图：``{image, en, un}``。

    * ``image``：官方 ``imageName``（缓存文件名，MOD / 武器 / 战甲 / 赋能都有）
    * ``en``：英文原名（没有 imageName 时按它推缓存名，如遗物 ``Axi A1``）
    * ``un``：DE ``uniqueName``，直接命中 ``PublicExport`` 全量贴图（遗物图标也在里面）
    """
    if not data:
        return {}
    if data.get("mod"):
        d = data["mod"]
        return {"image": d.get("image_name"), "en": d.get("en"), "un": d.get("unique_name")}
    return dict(data.get("icon") or {})


def text_dump(data: dict | None) -> str:
    """出图失败时的纯文本兜底：只放已核过的字段。"""
    if not data:
        return "没找到这个物品。"
    if data.get("mod"):
        return mw.text_dump(data["mod"])
    lines = ["【%s】%s" % (data.get("kind") or "", data.get("title") or "")]
    stats = data.get("stats") or []
    if stats:
        lines.append("｜".join("%s %s" % (k, v) for k, v in stats))
    for b in data.get("blocks") or []:
        if b.get("kind") == "text":
            lines.append("%s：%s" % (b.get("title"), b.get("body")))
        elif b.get("kind") == "list":
            lines.append("%s：" % b.get("title"))
            for it in b.get("items") or []:
                lines.append("  · %s：%s" % (it.get("name"), it.get("desc")))
        elif b.get("kind") == "table" and b.get("rows"):
            lines.append("%s：" % b.get("title"))
            for r in (b.get("rows") or [])[:6]:
                lines.append("  · " + "  ".join(str(x) for x in r))
    return "\n".join(lines)
