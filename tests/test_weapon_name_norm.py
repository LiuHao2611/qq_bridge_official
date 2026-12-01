# -*- coding: utf-8 -*-
"""守门：武器名「间隔号归一化」兜底（2026-12-01 用户报「紫卡词条范围 信条典客 没识别到武器」）。

真因：DE 官方中文名带间隔号（「信条·典客」），用户手打几乎从不写间隔号
（「信条典客」）→ ``_resolve_weapon`` 的别名表 / 官方中文表 / 英文键三次精确查
全部 miss，直接回「未收录该武器」。

修法：新增 ``game_tools/weapon_name_norm.py``，把「· ・ • ‧ ∙ ． . 。 空白」全部
抹掉后建一张归一化反查表，``_resolve_weapon`` 第 4 步（原名 miss 之后）查它。
本测试守四条：
  1. ``norm_name`` 把各类间隔号/空白抹平且大小写无关；
  2. 「信条典客」「信条·典客」「信条 典客」都能解析到同一把武器（Tenet Envoy / 主武器）；
  3. 归一化不得污染精确匹配：不存在的名字仍返回 None（禁止兜底成别的东西）；
  4. 源码契约：``_resolve_weapon`` 必须在返回 None 之前调用归一化表，
     否则这个兜底会被后续重构悄悄删掉。
"""
from __future__ import annotations

import sys
from pathlib import Path

_REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_REPO))
sys.path.insert(0, str(_REPO / "src"))

from src.plugins.qq_bridge.game_tools import warframe as W  # noqa: E402
from src.plugins.qq_bridge.game_tools.weapon_name_norm import (  # noqa: E402
    build_norm_lookup,
    norm_name,
)

_P = 0


def ok(cond, name):
    global _P
    assert cond, name
    _P += 1
    print("  PASS %s" % name)


def test_norm_name_strips_all_separators():
    ok(norm_name("信条·典客") == "信条典客", "A1 中点 U+00B7 被抹平")
    ok(norm_name("信条・典客") == "信条典客", "A2 片假名中点 U+30FB 被抹平")
    ok(norm_name("信条•典客") == "信条典客", "A3 bullet U+2022 被抹平")
    ok(norm_name(" 信条 典客 ") == "信条典客", "A4 半角空格被抹平")
    ok(norm_name("信条\u3000典客") == "信条典客", "A5 全角空格被抹平")
    ok(norm_name("Tenet Envoy") == "tenetenvoy", "A6 英文去空格并转小写")
    ok(norm_name("") == "" and norm_name(None) == "", "A7 空输入不炸")


def test_norm_lookup_builds_and_prefers_alias():
    got = build_norm_lookup({"信条典客": "tenet envoy"}, {"信条·典客": ["Tenet Envoy"]})
    ok(got.get("信条典客") == "tenet envoy", "B1 别名表优先")
    ok(got.get("信条典客") == "tenet envoy", "B2 中文表归一化后同键不覆盖别名")
    ok(build_norm_lookup({}, {}) == {}, "B3 空表返回空表")


def test_resolve_weapon_accepts_missing_separator():
    W._load_translate_data()
    W._load_weapons()
    a = W._resolve_weapon("信条典客")
    b = W._resolve_weapon("信条·典客")
    c = W._resolve_weapon("Tenet Envoy")
    ok(isinstance(a, dict) and a.get("en") == "Tenet Envoy", "C1 「信条典客」解析到 Tenet Envoy")
    ok(a.get("cat") == "主武器", "C2 类别 = 主武器")
    ok(isinstance(b, dict) and b.get("en") == a.get("en"), "C3 带间隔号与不带间隔号同一把")
    ok(isinstance(c, dict) and c.get("en") == a.get("en"), "C4 英文名与中文名同一把")
    ok(W._resolve_weapon(" 信条 典客 ") is not None, "C5 前后空格不影响")


def test_resolve_weapon_does_not_fabricate():
    ok(W._resolve_weapon("不存在的武器XYZ") is None, "D1 未收录武器返回 None（禁止兜底）")
    ok(W._resolve_weapon("") is None, "D2 空串返回 None")


def test_source_contract_normalization_before_none():
    src = (_REPO / "src" / "plugins" / "qq_bridge" / "game_tools" / "warframe.py")
    text = src.read_text(encoding="utf-8")
    body = text.split("def _resolve_weapon(", 1)[1].split("\ndef ", 1)[0]
    ok("_norm_lookup" in body, "E1 _resolve_weapon 仍引用归一化表")
    ok(body.rindex("_norm_lookup") < body.rindex("return None"),
       "E2 归一化查表发生在最终 return None 之前（顺序不得颠倒）")


def main():
    test_norm_name_strips_all_separators()
    test_norm_lookup_builds_and_prefers_alias()
    test_resolve_weapon_accepts_missing_separator()
    test_resolve_weapon_does_not_fabricate()
    test_source_contract_normalization_before_none()
    print("\n%d PASS / 0 FAIL" % _P)


if __name__ == "__main__":
    main()
