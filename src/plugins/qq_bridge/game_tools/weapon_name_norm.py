"""game_tools/weapon_name_norm.py —— 武器名归一化匹配。

解决的问题：官方中文名带间隔号（如「信条·典客」），而用户手打时不会输入
``·``／``・``／``•``／句号／多余空格，写成「信条典客」，于是
``zh_names.json`` / ``aliases.json`` 的精确键全 miss → 「未收录该武器」。

这里的归一化只做**兜底**：调用方先走原来的精确匹配（外号 / 中文名 / 英文名），
全部 miss 后才用本模块的归一化表反查，因此不会改变既有口令的命中结果。
"""
from __future__ import annotations

import re

#: 官方中文名里出现过的间隔号变体 + 半角/全角空白 + 点号
_SEP_RE = re.compile(r"[·・•‧∙．.。\s\u3000]+")


def norm_name(s: str) -> str:
    """归一化武器/物品名：去掉间隔号、点号、空白，转小写。"""
    return _SEP_RE.sub("", (s or "")).strip().lower()


def build_norm_lookup(alias_lookup: dict, zh_lookup: dict) -> dict:
    """由既有 alias / zh 反查表构建「归一化名 -> en_lower」。

    先喂 alias（中文名/外号/英文名），再喂 zh2en；同名冲突时先到者胜，
    与 ``_resolve_weapon`` 的精确匹配优先级保持一致。
    """
    out: dict[str, str] = {}
    for k, v in (alias_lookup or {}).items():
        n = norm_name(k)
        if n and v and n not in out:
            out[n] = v
    for k, ens in (zh_lookup or {}).items():
        n = norm_name(k)
        if n and ens and n not in out:
            out[n] = (ens[0] or "").lower()
    return out
