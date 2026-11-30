# -*- coding: utf-8 -*-
"""「紫卡词条范围」回归：55 个范围逐条对齐 Rabbit 参考卡 + 版式门禁。

参考值来自用户提供的 Rabbit 卡片截图（战争之剑 / 3+1-），不是从代码反推，
改动公式或基础值只要有一位对不上就红。
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from src.plugins.qq_bridge.game_tools import riven_stat_range as rs
from src.plugins.qq_bridge.pic import card_binds, list_templates

ROOT = Path(__file__).resolve().parents[1]

# ---- 参考卡正面 23 条 ----
POS = {
    "damage_vs_corpus": "1.46×~1.56×", "damage_vs_infested": "1.46×~1.56×",
    "damage_vs_grineer": "1.46×~1.56×",
    "channeling_damage": "+24.8~+30.3", "combo_duration": "+8.2s~+10.0s",
    "critical_chance_on_slide_attack": "+121.5%~+148.5%",
    "base_damage_/_melee_damage": "+166.8%~+203.8%",
    "heat_damage": "+91.1%~+111.4%", "fire_rate_/_attack_speed": "+55.6%~+67.9%",
    "toxin_damage": "+91.1%~+111.4%", "range": "+2.0m~+2.4m",
    "status_chance": "+91.1%~+111.4%",
    "chance_to_gain_extra_combo_count": "+59.5%~+72.7%",
    "cold_damage": "+91.1%~+111.4%", "channeling_efficiency": "+74.4%~+90.9%",
    "critical_chance": "+182.2%~+222.8%", "critical_damage": "+91.1%~+111.4%",
    "electric_damage": "+91.1%~+111.4%", "finisher_damage": "+121.2%~+148.1%",
    "impact_damage": "+121.2%~+148.1%", "puncture_damage": "+121.2%~+148.1%",
    "slash_damage": "+121.2%~+148.1%", "status_duration": "+101.2%~+123.7%",
}
# ---- 参考卡融合正面 14 条 ----
FUS = {
    "blast": "+91.1%~+111.4%", "damage_to_orokin": "1.46×~1.56×",
    "damage_to_techrot": "1.46×~1.56×",
    "heavy_attack_wind_up_speed": "+121.2%~+148.1%",
    "melee_damage_on_heavy_attack": "+121.2%~+148.1%",
    "radiation": "+91.1%~+111.4%", "status_damage": "+91.1%~+111.4%",
    "corrosive": "+91.1%~+111.4%", "damage_to_scaldra": "1.46×~1.56×",
    "gas": "+91.1%~+111.4%", "magnetic": "+91.1%~+111.4%",
    "parry_angle": "+8.2~+10.0", "slam_attack_damage": "+121.2%~+148.1%",
    "viral": "+91.1%~+111.4%",
}
# ---- 参考卡负面 18 条 ----
NEG = {
    "damage_vs_corpus": "0.55×~0.64×", "damage_vs_infested": "0.55×~0.64×",
    "damage_vs_grineer": "0.55×~0.64×",
    "combo_duration": "-8.0s~-6.6s",
    "critical_chance_on_slide_attack": "-118.8%~-97.2%",
    "base_damage_/_melee_damage": "-163.1%~-133.4%",
    "fire_rate_/_attack_speed": "-54.4%~-44.5%",
    "puncture_damage": "-118.5%~-97.0%", "slash_damage": "-118.5%~-97.0%",
    "status_duration": "-99.0%~-81.0%",
    "channeling_efficiency": "-72.7%~-59.5%",
    "critical_chance": "-178.2%~-145.8%", "critical_damage": "-89.1%~-72.9%",
    "finisher_damage": "-118.5%~-97.0%", "impact_damage": "-118.5%~-97.0%",
    "range": "-1.9m~-1.6m", "status_chance": "-89.1%~-72.9%",
    "chance_to_gain_combo_count": "-103.8~-84.9",
}


def _rows(d, table):
    return {r["slug"]: r["range"] for side in ("left", "right")
            for r in d["tables"][table][side]}


def test_reference_table_values_war_3p1n():
    d = rs.range_data("战争之剑")
    assert d["status"] == "ok" and d["weapon"] == "战争之剑"
    assert d["cat"] == "近战" and d["combo"] == "3+1-"
    assert [c["selected"] for c in d["combos"]] == [False, False, False, True]
    for key, expected in (("pos", POS), ("fus", FUS), ("neg", NEG)):
        got = _rows(d, key)
        assert set(got) == set(expected), (key, set(got) ^ set(expected))
        for slug, want in expected.items():
            assert got[slug] == want, "%s/%s: %s != %s" % (key, slug, got[slug], want)
    assert len(d["tables"]["pos"]["left"]) == 12
    assert len(d["tables"]["pos"]["right"]) == 11
    assert [len(d["tables"][k]["left"]) for k in ("fus", "neg")] == [7, 9]


def test_combos_change_factor_and_no_fake_negative():
    vals = {}
    for combo in ("2+", "2+1-", "3+", "3+1-"):
        d = rs.range_data("战争之剑 " + combo)
        assert d["combo"] == combo
        vals[combo] = _rows(d, "pos")["base_damage_/_melee_damage"]
        if combo in ("2+", "3+"):
            assert d["tables"]["neg"] == {"left": [], "right": []}
    assert vals == {"2+": "+176.1%~+215.2%", "2+1-": "+220.1%~+269.0%",
                    "3+": "+133.4%~+163.1%", "3+1-": "+166.8%~+203.8%"}


def test_stat_filter():
    d = rs.range_data("战争之剑 基多暴爆炸毒气毒 3+1-")
    pos = _rows(d, "pos")
    assert "base_damage_/_melee_damage" in pos and "critical_chance" in pos
    assert "combo_duration" not in pos
    assert "blast" in _rows(d, "fus") and "viral" in _rows(d, "fus")


def test_error_state_no_fabrication():
    d = rs.range_data("不存在的武器xyz")
    assert d["status"] == "error" and "未收录" in d["msg"]
    assert rs.range_data("")[ "status"] == "error"


def test_command_handler_sends_full_card():
    """口令处理器必须真出图并交给 send_pic（曾把同步 range_data 当 await）。"""
    import asyncio
    from unittest.mock import patch

    from src.plugins.qq_bridge import media
    from src.plugins.qq_bridge.game_tools import _send_riven_stat_range

    class Bot:
        async def send(self, event, text):
            raise AssertionError("不应走纯文本兜底：" + str(text)[:80])

    class Event:
        user_id = 1
        group_id = 0
        channel = "napcat"

    got = {}

    async def fake_send_pic(ctx, png):
        got["png"] = png

    with patch.object(media, "send_pic", fake_send_pic):
        asyncio.run(_send_riven_stat_range(Bot(), Event(), "战争之剑"))
    assert len(got.get("png") or b"") > 50000


def test_template_registered_and_gate_real_errors():
    assert "riven_stat_range" in list_templates()
    assert card_binds.resolve_card_theme(None, "星际战甲·紫卡词条范围") == "light"
    gate = ROOT / "tools" / "check_riven_stat_range_layout.py"
    cp = subprocess.run([sys.executable, str(gate), "--check"],
                        capture_output=True, text=True)
    assert cp.returncode == 0, cp.stdout + cp.stderr
    assert "溢出 0 / 重叠 0 / 间距 0" in cp.stdout
    cp2 = subprocess.run([sys.executable, str(gate), "--selftest"],
                         capture_output=True, text=True)
    assert cp2.returncode == 0, cp2.stdout + cp2.stderr
