# -*- coding: utf-8 -*-
"""紫卡热度排行榜（2026-11-30）回归。

prove-it 口径：只守用户感受得到的行为——DE 周报 JSON5 能解析、中文名有兜底、
板块按 0洗热度降序、参考价与 0洗中位同源、热度直出百分比、卡片能出图且门禁真抓错。
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from src.plugins.qq_bridge.game_tools import riven_rank as rr

ROOT = Path(__file__).resolve().parents[1]


# ---------------------------------------------------------------- 解析 ----
JSON5_SAMPLE = """[
  {itemType: 'Rifle Riven Mod', compatibility: 'Torid', rerolled: false,
   avg: 302.96, stddev: 200, min: 10, max: 2500, pop: 32, median: 320},
  {itemType: 'Rifle Riven Mod', compatibility: 'Torid', rerolled: true,
   avg: 499.81, stddev: 300, min: 15, max: 3000, pop: 54, median: 390},
  {itemType: 'Rifle Riven Mod', compatibility: 'AX-52', rerolled: false,
   avg: 49.65, stddev: 167.83, min: 2, max: 2400, pop: 10, median: 30},
]"""


def test_parse_weekly_json5():
    """DE 周报是 JSON5（单引号 + 无引号 key），必须能解析成标准记录列表。"""
    records = rr.parse_weekly(JSON5_SAMPLE)
    assert len(records) == 3
    assert records[0]["itemType"] == "Rifle Riven Mod"
    assert records[0]["compatibility"] == "Torid"
    assert records[0]["pop"] == 32


def test_parse_weekly_standard_json_also_ok():
    import json
    records = rr.parse_weekly(json.dumps([{"itemType": "X", "compatibility": "Y"}]))
    assert records[0]["compatibility"] == "Y"


# ------------------------------------------------------------ 中文名 ----
def test_weapon_zh_uses_riven_disp_and_fallback():
    """常规武器走 riven_disp.json；Kitgun 膛室/Vinquibus 近战走兜底表。"""
    assert rr.weapon_zh("Boar") == "野猪"
    assert rr.weapon_zh("Torid") == "托里德"
    assert rr.weapon_zh("Catchmoon") == "射月"       # Kitgun 膛室兜底
    assert rr.weapon_zh("Vermisplicer") == "虫置"    # Deimos 膛室兜底
    assert rr.weapon_zh("Vinquibus (Melee)") == "制胜者"
    assert rr.weapon_zh("不存在的武器xyz") == "不存在的武器xyz"  # 回落英文名


# ------------------------------------------------------------ 板块组装 ----
def _records():
    # 两把主武器（Rifle），一把 0洗热度高、一把只有已洗（缺 0洗）
    return [
        {"itemType": "Rifle Riven Mod", "compatibility": "Torid",
         "rerolled": False, "median": 320, "pop": 32},
        {"itemType": "Rifle Riven Mod", "compatibility": "Torid",
         "rerolled": True, "median": 390, "pop": 54},
        {"itemType": "Rifle Riven Mod", "compatibility": "AX-52",
         "rerolled": False, "median": 30, "pop": 10},
        {"itemType": "Rifle Riven Mod", "compatibility": "AX-52",
         "rerolled": True, "median": 77.5, "pop": 5},
        {"itemType": "Rifle Riven Mod", "compatibility": "OnlyRolled",
         "rerolled": True, "median": 100, "pop": 3},
    ]


def test_build_rows_sorts_by_heat0_and_ref_equals_mid0():
    rows = rr._build_rows(_records(), "主武器")
    assert [r["zh"] for r in rows][0] == "托里德"      # 0洗热度 32 最高
    assert rows[0]["heat0"] == "32%"                   # pop 直出百分比
    assert rows[0]["heat1"] == "54%"
    assert rows[0]["mid0"] == "320"
    assert rows[0]["ref"] == "320"                     # 参考价 = 0洗中位
    # 缺 0洗 的武器排最后，0洗列显示「—」
    assert rows[-1]["zh"] == "OnlyRolled"
    assert rows[-1]["heat0"] == "—"
    assert rows[-1]["mid0"] == "—"
    assert rows[-1]["heat1"] == "3%"
    # 中位价整数不带小数、.5 保留一位
    assert rows[1]["mid1"] == "77.5"


def test_fmt_price():
    assert rr._fmt_price(200) == "200"
    assert rr._fmt_price(200.0) == "200"
    assert rr._fmt_price(317.5) == "317.5"
    assert rr._fmt_price(None) == "—"


def test_ago():
    assert rr._ago(30) == "30秒前"
    assert rr._ago(90) == "1分30秒前"
    assert rr._ago(5 * 86400 + 17 * 3600 + 34 * 60 + 25) == "5天17小时34分25秒前"


# ------------------------------------------------------------ 端到端 ----
def test_rank_data_structure(monkeypatch):
    """rank_data 组装四大板块 + 页码 + 更新时间（mock 网络）。"""
    async def _fake_load(force=False):
        recs = _records() + [
            {"itemType": "Pistol Riven Mod", "compatibility": "Laetum",
             "rerolled": False, "median": 170, "pop": 32},
            {"itemType": "Pistol Riven Mod", "compatibility": "Laetum",
             "rerolled": True, "median": 199, "pop": 39},
            {"itemType": "Melee Riven Mod", "compatibility": "Bo",
             "rerolled": False, "median": 100, "pop": 21},
            {"itemType": "Melee Riven Mod", "compatibility": "Bo",
             "rerolled": True, "median": 200, "pop": 16},
            {"itemType": "Archgun Riven Mod", "compatibility": "Corvas",
             "rerolled": False, "median": 20, "pop": 4},
            {"itemType": "Archgun Riven Mod", "compatibility": "Corvas",
             "rerolled": True, "median": 90, "pop": 1},
        ]
        return recs, __import__("time").time() - 5 * 86400

    monkeypatch.setattr(rr, "_load_records", _fake_load)

    import asyncio
    d = asyncio.run(rr.rank_data(1))
    assert d["status"] == "ok"
    assert d["page"] == 1
    names = [s["name"] for s in d["sections"]]
    assert names == ["主武器", "副武器", "近战", "空战"]
    # 主武器 3 把、其它各 1 把
    by_name = {s["name"]: s["rows"] for s in d["sections"]}
    assert len(by_name["主武器"]) == 3
    assert by_name["副武器"][0]["zh"] == "奏凯"
    assert by_name["近战"][0]["zh"] == "玻之武杖"
    assert by_name["空战"][0]["zh"] == "黑鸦"
    assert "天" in d["updated_ago"]


# -------------------------------------------------------------- 卡片 ----
def test_template_renders_sections_and_title():
    from src.plugins.qq_bridge.pic import resolve_theme
    from src.plugins.qq_bridge.pic.templates import riven_rank as tpl
    data = {"status": "ok", "page": 1, "total_pages": 36,
            "updated_ago": "5天17小时34分25秒前",
            "sections": [
                {"name": "主武器", "rows": [
                    {"zh": "托里德", "mid0": "320", "heat0": "32%",
                     "mid1": "390", "heat1": "54%", "ref": "320"}]},
                {"name": "副武器", "rows": [
                    {"zh": "奏凯", "mid0": "170", "heat0": "32%",
                     "mid1": "199", "heat1": "39%", "ref": "170"}]},
                {"name": "近战", "rows": [
                    {"zh": "玻之武杖", "mid0": "100", "heat0": "21%",
                     "mid1": "200", "heat1": "16%", "ref": "100"}]},
                {"name": "空战", "rows": [
                    {"zh": "黑鸦", "mid0": "20", "heat0": "4%",
                     "mid1": "90", "heat1": "1%", "ref": "20"}]},
            ]}
    boxes: list = []
    c = tpl.build(resolve_theme(None, "星际战甲·紫卡排行"), data=data, boxes=boxes)
    labels = [b[0] for b in boxes]
    assert "title" in labels
    for i, nm in enumerate(("主武器", "副武器", "近战", "空战")):
        assert "sec%d.name" % i in labels
    assert "h0.weapon" in labels and "h0.mid0" in labels and "h0.ref" in labels
    assert c.img.width == 800


def test_template_error_state():
    from src.plugins.qq_bridge.pic import resolve_theme
    from src.plugins.qq_bridge.pic.templates import riven_rank as tpl
    boxes: list = []
    c = tpl.build(resolve_theme(None, "星际战甲·紫卡排行"),
                  data={"status": "error", "error": "获取失败：RivenRankError：超时"},
                  boxes=boxes)
    assert any(b[0].startswith("err.") for b in boxes)
    assert "暂无" not in "获取失败：RivenRankError：超时"


# ---------------------------------------------------------- 门禁 / 注册 ----
def test_card_design_gate_runs():
    script = ROOT / "tools" / "check_riven_rank_layout.py"
    assert script.is_file()
    for flag, expect in (("--selftest", "selftest: PASS"), ("--check", "自检 PASS")):
        r = subprocess.run([sys.executable, str(script), flag],
                           cwd=str(ROOT), capture_output=True, text=True)
        assert r.returncode == 0, r.stdout + r.stderr
        assert expect in r.stdout


def test_commands_registered():
    from src.plugins.qq_bridge.game_tools import (NATURAL_CMDS, ZERO_ARG_OK,
                                                  is_game_command, wf_reference)
    assert "紫卡排行" in NATURAL_CMDS
    assert "紫卡排行" in ZERO_ARG_OK
    assert is_game_command("紫卡排行")
    assert is_game_command("紫卡排行 -2")
    cmds = [c["cmd"] for c in wf_reference.command_reference()]
    assert any("紫卡排行" in c for c in cmds)


def test_template_registered():
    from src.plugins.qq_bridge.pic import list_templates
    assert "riven_rank" in list_templates()
