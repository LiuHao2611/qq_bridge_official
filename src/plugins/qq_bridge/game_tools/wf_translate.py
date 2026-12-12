# -*- coding: utf-8 -*-
"""wf_translate —— Warframe 全词汇中英互译（离线、零网络、手机自持）。

数据源（全部随 data 同步，手机端已核实存在）：
  * ``dict.zh.json``   36165 条 DE 官方语言表：``/Lotus/Language/.../ToridName`` → 托里德
  * ``zh_names.json``  战甲/武器 官方中英名（``map`` / ``zh2en``）
  * ``mod_zh.json`` / ``arcane_zh.json``  MOD / 赋能中英反查
  * ``aliases.json``   社区外号（牢大 → Atlas 等）
  * ``warframe_zh.json`` 战甲技能中英名
  * ``wiki_howto.json``  入手方法里出现的中英词（补充）

为什么不用现有 ``warframe.translate_text``：那个只覆盖战甲/武器的名字和外号，
MOD、赋能、遗物、节点、敌人、资源、伤害类型、状态等「各种词汇」查不到。
本模块把 DE 完整语言表用起来，并保留老口令不动（它对外号支持更细）。

设计约束：
  * 零网络（用户永久红线：机器人不自动调外部模型/接口）；
  * 全量索引只建一次（lru_cache），手机冷启动不卡；
  * 未命中给灰机 Wiki 链接兜底，绝不静默不回。
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

_DATA = Path(__file__).resolve().parents[4] / "data" / "warframe_items"
_WIKI_SEARCH = "https://warframe.huijiwiki.com/index.php?search="

#: 高频规范词：语言表里混着内部描述名（赋能·加速 → Long Gun Speed On Crit），
#: 这些必须给玩家真正认的官方英文，不能照抄索引。
_CANON = {
    # 伤害 / 状态
    "病毒": "Viral", "火焰": "Heat", "冰冻": "Cold", "电击": "Electricity",
    "毒素": "Toxin", "冲击": "Impact", "穿刺": "Puncture", "切割": "Slash",
    "爆炸": "Blast", "辐射": "Radiation", "毒气": "Gas", "磁力": "Magnetic",
    "腐蚀": "Corrosive", "虚空": "Void", "真实": "True",
    "流血": "Bleed", "燃烧": "Burning", "中毒": "Poison", "冰冻异常": "Freeze",
    # 赋能（用官方 export 名，去掉内部效果描述）
    "赋能·加速": "Arcane Acceleration", "赋能· energize": "Arcane Energize",
    "赋能·充沛": "Arcane Energize", "赋能·神盾": "Arcane Aegis",
    "赋能·守护": "Arcane Guardian", "赋能·复仇": "Arcane Avenger",
    "赋能·辐照": "Arcane Radiation",
}
_CANON_EN = {v.lower(): k for k, v in _CANON.items()}

#: 从语言表 key 提取英文词条：末段去掉 Name/Desc 等后缀，再拆驼峰。
_EN_SUFFIX = re.compile(r"(Name|Description|Desc|Text|Tip|Title|Label)$")
#: 英语尾段里的通用分类后缀，翻译时不该出现在词条里（Vital Sense Mod → Vital Sense）
_EN_NOISE = re.compile(r"\s+(Mod|Weapon|Blueprint|Item|Abbrev|Recipe)$")


def _read(name: str):
    try:
        with (_DATA / name).open(encoding="utf-8") as f:
            return json.load(f)
    except Exception:  # noqa: BLE001 — 缺单个源不影响其它源
        return None


def _en_from_key(key: str) -> str:
    tail = str(key or "").rstrip("/").split("/")[-1]
    tail = _EN_SUFFIX.sub("", tail)
    tail = _EN_NOISE.sub("", tail)
    tail = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", tail)
    return tail.strip()


def _split_cjk(value: str) -> list[str]:
    """中文名按常见分隔切词，增加命中率（赋能·加速 / 双枪·滑射）。"""
    out = [value]
    for sep in ("·", "：", ":", "（", "("):
        if sep in value:
            out.append(value.split(sep)[0].strip())
            out.append(value.split(sep)[-1].strip().rstrip("）)"))
    return [x for x in dict.fromkeys(out) if x]


@lru_cache(maxsize=1)
def indexes() -> dict:
    """构建四张索引（只建一次）。返回 dict of dict[str, list[str]]。"""
    zh2en: dict[str, list[str]] = {}     # 中文 → 英文名列表
    en2zh: dict[str, list[str]] = {}     # 英文 → 中文名列表
    alias2en: dict[str, list[str]] = {}  # 外号/别称 → 官方英文

    def add_zh_en(zh: str, en: str) -> None:
        zh, en = str(zh or "").strip(), str(en or "").strip()
        if not zh or not en or len(zh) > 18:
            return  # 语言表里混着整句描述（如「（英文：TORID）…」），不能当中译
        if len(zh2en.setdefault(zh, [])) < 8 and en not in zh2en[zh]:
            zh2en[zh].append(en)
        if len(en2zh.setdefault(en.lower(), [])) < 8 and zh not in en2zh[en.lower()]:
            en2zh[en.lower()].append(zh)

    # 1) DE 官方语言表（36165 条，覆盖面最广）
    for key, zh in (_read("dict.zh.json") or {}).items():
        add_zh_en(zh, _en_from_key(key))

    # 2) 战甲/武器 官方中英名
    names = _read("zh_names.json") or {}
    for en, info in (names.get("map") or {}).items():
        if isinstance(info, dict):
            add_zh_en(info.get("zh") or "", info.get("en") or en)
    for zh, ens in (names.get("zh2en") or {}).items():
        for en in ens[:3]:
            add_zh_en(zh, en)

    # 3) MOD / 赋能
    for fn in ("mod_zh.json", "arcane_zh.json"):
        d = _read(fn) or {}
        for en, zh in (d.get("map") or {}).items():
            add_zh_en(zh, en)
        for zh, ens in (d.get("zh2en") or {}).items():
            for en in ens[:3]:
                add_zh_en(zh, en)

    # 3.5) mod_full 系 meta：含 DE 新补的 MOD（腐蚀扳机等旧语言表没有）
    for fn in ("mod_full.json", "mod_full_extra.json"):
        got = _read(fn) or {}
        m = got.get("map") if isinstance(got.get("map"), dict) else got
        for en, info in (m or {}).items():
            if isinstance(info, dict) and info.get("zh"):
                add_zh_en(info["zh"], info.get("name") or en)

    # 4) 社区外号（牢大 → Atlas）
    for key, info in (_read("aliases.json") or {}).items():
        if not isinstance(info, dict):
            continue
        en = str(info.get("en") or key)
        for a in [key, info.get("zh") or "", *(info.get("aliases") or [])]:
            a = str(a or "").strip().lower()
            if a and en and en not in alias2en.setdefault(a, []):
                alias2en[a].append(en)

    # 5) 战甲技能
    for info in (_read("warframe_zh.json") or {}).values():
        if isinstance(info, dict):
            for ab in (info.get("abilities") or []):
                if isinstance(ab, dict):
                    add_zh_en(ab.get("zh") or "", ab.get("en") or "")

    return {"zh2en": zh2en, "en2zh": en2zh, "alias2en": alias2en}


def _is_cjk(text: str) -> bool:
    return any("\u4e00" <= ch <= "\u9fff" for ch in str(text))


def lookup(word: str, limit: int = 6) -> dict:
    """返回 ``{"query", "direction", "exact", "near"}``。

    direction: zh2en / en2zh；exact 是精确命中，near 是包含匹配。
    """
    idx = indexes()
    w = str(word or "").strip()
    low = w.lower()
    zh2en, en2zh = idx["zh2en"], idx["en2zh"]

    # 规范词优先（高频且必须干净，避免内部描述名/长句混进结果）
    if w in _CANON:
        return {"query": w, "direction": "zh2en", "exact": [_CANON[w]], "near": []}
    if low in _CANON_EN:
        return {"query": w, "direction": "en2zh", "exact": [_CANON_EN[low]], "near": []}

    if _is_cjk(w):
        # 中文 → 英文（外号也要认：牢大 → Atlas）
        exact = list(zh2en.get(w, []))
        for en in idx["alias2en"].get(low, []):
            for zh in en2zh.get(en.lower(), []):
                if zh not in exact:
                    exact.append(zh)
        if not exact:
            for part in _split_cjk(w):
                if part != w:
                    exact = list(zh2en.get(part, []))
                    if exact:
                        break
        near = []
        if not exact and len(w) >= 2:
            cands = [(zh, ens) for zh, ens in zh2en.items()
                     if w in zh or zh in w]
            cands.sort(key=lambda x: len(x[0]))  # 短词=正式名，优先于长描述
            for zh, ens in cands:
                for en in ens[:2]:
                    if en not in near:
                        near.append(en)
                if len(near) >= limit:
                    break
        return {"query": w, "direction": "zh2en", "exact": exact[:limit],
                "near": near[:limit]}

    # 英文 → 中文（含外号）
    exact = list(en2zh.get(low, []))
    aliases = idx["alias2en"].get(low, [])
    alias_hits: list[str] = []
    for en in aliases:
        alias_hits.extend(en2zh.get(en.lower(), []))
    exact = list(dict.fromkeys(exact + alias_hits))
    near = []
    if not exact and len(low) >= 3:
        cands = sorted(((en, zhs) for en, zhs in en2zh.items()
                        if low in en or en in low), key=lambda x: len(x[0]))
        for en, zhs in cands:
            if low in en or en in low:
                for zh in zhs[:2]:
                    if zh not in near:
                        near.append(zh)
            if len(near) >= limit:
                break
    return {"query": w, "direction": "en2zh", "exact": exact[:limit],
            "near": near[:limit]}


def translate_text(word: str) -> str:
    """口令输出：全词汇双向互译（未命中给 Wiki 链接）。"""
    w = str(word or "").strip()
    if not w:
        return ("格式：翻译 <词>（中英互译，例：翻译 托里德 / 翻译 Torid / 翻译 牢大 / 翻译 赋能加速）\n"
                "覆盖：战甲·武器·MOD·赋能·遗物·节点·敌人·资源·伤害类型等官方词汇")
    r = lookup(w)
    hits = r["exact"] or r["near"]
    if not hits:
        from urllib.parse import quote
        return ("词库里没有「%s」，去灰机 Wiki 查：\n%s%s"
                % (w, _WIKI_SEARCH, quote(w)))
    lines = [f"【翻译】「{w}」"]
    if r["exact"]:
        # 去掉回流（中文→英文结果里又混回同一个中文词）
        clean = [h for h in hits[:3]
                 if str(h).strip().lower() != w.strip().lower()]
        if not clean:
            clean = hits[:1]
        lines.append(w + " → " + " / ".join(clean))
    else:
        lines.append("近似匹配：" + "、".join(hits[:6]))
    if len(hits) > 3:
        lines.append("同译/多义：" + "、".join(hits[3:6]))
    return "\n".join(lines)
