# -*- coding: utf-8 -*-
"""WFM 紫卡市场口令「wm <武器>紫卡」回归。

prove-it 口径：守用户真能感受到的几件事——中文武器名能翻成 WFM slug、
价格 25000→25P、段数/洗练不再错位、词条中文短名不再串成「C系基伤」、
分页按 4 条一页、卡片出图且门禁真抓错。
"""
from __future__ import annotations

import asyncio
import subprocess
import sys
from pathlib import Path

from src.plugins.qq_bridge.game_tools import riven_card as rc
from src.plugins.qq_bridge.game_tools import wm_market as wm
from src.plugins.qq_bridge.pic import card_binds, list_templates

ROOT = Path(__file__).resolve().parents[1]


def _auction(name, buyout, attr_slug="viral", value=110.0, positive=True):
    return {
        "buyout_price": buyout,
        "starting_price": buyout,
        "top_bid": None,
        "created": "2026-11-30T10:00:00.000+00:00",
        "owner": {"ingame_name": "seller-" + name},
        "item": {
            "name": name, "mod_rank": 8, "mastery_level": 12,
            "re_rolls": 0, "polarity": "vazarin",
            "attributes": [{"value": value, "positive": positive,
                            "url_name": attr_slug}],
        },
    }


def test_resolve_slug_chinese_first_to_english():
    """🚨 中文直接当 slug 会被 WFM 400；必须先经 _resolve_weapon 翻英文。"""
    assert wm.resolve_slug("暗杀者紫卡") == ("sicarus", "暗杀者")
    assert wm.resolve_slug("Sicarus") == ("sicarus", "Sicarus")
    assert wm.resolve_slug("")[0] == ""


def test_attr_short_name_not_contaminated_by_base_damage():
    """回归：全局替换「伤害→基伤」曾把 C系伤害 变成 C系基伤。"""
    assert wm._attr_zh("damage_vs_corpus") == "C系伤害"
    assert wm._attr_zh("damage_vs_infested") == "I系伤害"
    assert wm._attr_zh("viral") == "病毒"
    assert wm._attr_zh("base_damage_/_melee_damage") == "基伤"
    assert wm._attr_zh("critical_chance") == "暴率"
    assert wm._attr_zh("projectile_speed") == "弹速"


def test_roll_and_range_format():
    assert wm._fmt_roll(6.2, True) == "+6.2%"
    assert wm._fmt_roll(-4.0, False) == "×0.96"
    assert wm._fmt_roll(-6.0, True) == "×1.06"  # 减负面属性 = 有利
    assert wm._attr_range([1.0, 2.0], 1.5) == ("", "mid")
    rng, tier = wm._attr_range([1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0], 10.0)
    assert tier == "high" and rng.startswith("(高")


def test_market_data_rows_and_pagination(monkeypatch):
    """4 条一页；rank/mastery/rerolls 各归各位；价格除以 1000。"""
    auctions = [_auction("r%d" % i, 25000 - i * 1000) for i in range(6)]
    monkeypatch.setattr(rc, "_fetch_auction_page",
                        lambda *a, **k: asyncio.sleep(0, result=auctions))
    wm._CACHE.clear()

    d = asyncio.run(wm.market_data("暗杀者紫卡", page=1, force=True))
    assert d["status"] == "ok"
    assert d["weapon"] == "暗杀者"
    assert d["n_total"] == 6 and d["total_pages"] == 2
    assert len(d["rows"]) == 4
    r0 = d["rows"][0]
    assert r0["rank"] == "8级" and r0["mastery"] == "12段" and r0["rerolls"] == "0洗"
    assert r0["polarity"] == "△槽"
    assert r0["buyout"] == "25" and r0["start"] == "25" and r0["top"] == "暂无"
    assert r0["attrs"][0]["zh"] == "病毒"
    assert "上架" in r0["age"]
    assert len(d["notes"]) == 3

    d2 = asyncio.run(wm.market_data("暗杀者紫卡", page=2, force=True))
    assert [r["name"] for r in d2["rows"]] == ["r4", "r5"]


def test_market_data_error_state(monkeypatch):
    """抓不到拍卖必须显式错误，不许造挂牌。"""
    async def boom(*a, **k):
        raise RuntimeError("network down")

    monkeypatch.setattr(rc, "_fetch_auction_page", boom)
    wm._CACHE.clear()
    d = asyncio.run(wm.market_data("暗杀者紫卡", force=True))
    assert d["status"] == "error" and "network down" in d["msg"]


def test_template_registered_and_gate_catches_real_defects():
    assert "wm_market" in list_templates()
    assert card_binds.resolve_card_theme(None, "星际战甲·紫卡市场") == "light"
    gate = ROOT / "tools" / "check_wm_market_layout.py"
    cp = subprocess.run([sys.executable, str(gate), "--check"],
                        capture_output=True, text=True)
    assert cp.returncode == 0, cp.stdout + cp.stderr
    assert "溢出 0 / 重叠 0 / 间距 0" in cp.stdout
    cp2 = subprocess.run([sys.executable, str(gate), "--selftest"],
                         capture_output=True, text=True)
    assert cp2.returncode == 0, cp2.stdout + cp2.stderr
