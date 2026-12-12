# -*- coding: utf-8 -*-
"""wf_sync 的 MOD 旁路同步：功能型 MOD 必须能进、脏数据必须被挡（2026-12-12）。

为什么单独一个文件：这些断言改的是「哪些 DE 条目算真 MOD」的判定逻辑，
以前靠联网跑一次同步肉眼看，出问题只能等用户发现「某张卡查不到」。
用合成 docs 在 tmp 目录跑，零网络、零真实数据污染。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.plugins.qq_bridge import wf_sync as w  # noqa: E402


def _docs(en_rows, zh_rows):
    return {"ExportUpgrades_en": en_rows, "ExportUpgrades_zh": zh_rows,
            "ExportWeapons_en": [], "ExportWeapons_zh": []}


def _seed(tmp: Path):
    (tmp / "Mods.json").write_text("[]", encoding="utf-8")
    (tmp / "mod_full.json").write_text('{"map": {}}', encoding="utf-8")


def test_function_mod_without_levelstats_is_kept(tmp_path, monkeypatch):
    """功能型 MOD（无 levelStats）必须收录。

    真实案例：`LocateCreatures`「扫描水生生命体」COMMON/SENTINEL 无数值加成，
    旧代码 `if not levels: continue` 直接跳过，卡片永远查不到。
    """
    monkeypatch.setattr(w, "_ITEMS_DIR", tmp_path)
    _seed(tmp_path)
    en = [{"uniqueName": "/Lotus/Types/Sentinels/SentinelPrecepts/LocateCreatures",
           "name": "Locate Creatures", "type": "SENTINEL", "rarity": "COMMON",
           "polarity": "AP_PRECEPT", "baseDrain": 0, "fusionLimit": 3,
           "levelStats": []}]
    zh = [{"uniqueName": "/Lotus/Types/Sentinels/SentinelPrecepts/LocateCreatures",
           "name": "扫描水生生命体", "levelStats": []}]
    n = w._sync_mod_wiki_extras_from_docs(_docs(en, zh))
    assert n == 1, f"功能型 MOD 应被收录，实际 {n}"
    rows = json.loads((tmp_path / "Mods_extra.json").read_text(encoding="utf-8"))
    assert any("LocateCreatures" in str(r.get("uniqueName")) for r in rows)
    meta = json.loads((tmp_path / "mod_full_extra.json").read_text(encoding="utf-8"))
    assert meta.get("locate creatures", {}).get("zh") == "扫描水生生命体"


def test_stance_and_placeholder_are_rejected(tmp_path, monkeypatch):
    """架势（STANCE）与占位项（type 空 / "---"）都不是 MOD，必须挡在门外。"""
    monkeypatch.setattr(w, "_ITEMS_DIR", tmp_path)
    _seed(tmp_path)
    en = [
        {"uniqueName": "/Lotus/Weapons/Tenno/Melee/MeleeTrees/BayonetCmbOneMeleeTree",
         "name": "Bayonet Combo", "type": "STANCE", "rarity": "RARE",
         "polarity": "AP_ATTACK", "levelStats": []},
        {"uniqueName": "/Lotus/Upgrades/Mods/Antiques/SampleAntiqueUpgrade",
         "name": "Sample Antique", "type": "---", "rarity": "COMMON",
         "polarity": "AP_UNIVERSAL", "levelStats": [{"stats": ["+1"]}]},
        {"uniqueName": "/Lotus/Upgrades/Mods/Broken/NoType",
         "name": "No Type", "type": "", "rarity": "COMMON", "polarity": "AP_ATTACK"},
    ]
    zh = [{"uniqueName": x["uniqueName"], "name": "某个中文名"} for x in en]
    n = w._sync_mod_wiki_extras_from_docs(_docs(en, zh))
    assert n == 0, f"架势/占位项不该入库，实际收了 {n} 条"
    assert not (tmp_path / "Mods_extra.json").exists() or \
        json.loads((tmp_path / "Mods_extra.json").read_text(encoding="utf-8")) == []


def test_normal_mod_still_works(tmp_path, monkeypatch):
    """常规带数值的 MOD 不受影响（防止上两条把正常路也堵了）。"""
    monkeypatch.setattr(w, "_ITEMS_DIR", tmp_path)
    _seed(tmp_path)
    en = [{"uniqueName": "/Lotus/Upgrades/Mods/Rifle/TestMod",
           "name": "Test Mod", "type": "PRIMARY", "rarity": "RARE",
           "polarity": "AP_ATTACK", "baseDrain": 4, "fusionLimit": 5,
           "levelStats": [{"stats": ["+15%"]}, {"stats": ["+30%"]}]}]
    zh = [{"uniqueName": "/Lotus/Upgrades/Mods/Rifle/TestMod",
           "name": "测试卡", "levelStats": [{"stats": ["+15%"]}, {"stats": ["+30%"]}]}]
    n = w._sync_mod_wiki_extras_from_docs(_docs(en, zh))
    assert n == 1
    rows = json.loads((tmp_path / "Mods_extra.json").read_text(encoding="utf-8"))
    assert rows[0]["levelStats"] == [{"stats": ["+15%"]}, {"stats": ["+30%"]}]


def test_sync_result_exposes_export_docs():
    """同步结果必须暴露 export_docs，用来区分「没比对」和「无新增」。"""
    import inspect
    src = inspect.getsource(w.sync_warframe_data)
    assert '"export_docs"' in src, "sync 返回值缺少 export_docs，0 会继续含义不清"


def test_throttled_sync_still_first_build(tmp_path, monkeypatch):
    """24h 节流跳过时，库不存在也必须建（否则新部署的手机永远没库）。"""
    import asyncio
    import inspect
    src = inspect.getsource(w.sync_warframe_data)
    # 静态锁：节流分支里必须触及 wf_store 与 db_path().exists
    recent_branch = src.split("if not force and", 1)[1].split("riven, riven_note", 1)[0]
    assert "wf_store" in recent_branch and "db_path()" in recent_branch, \
        "节流分支直接 return，首次建库会被跳过"

    # 动态验证：用临时库 + 伪造 state（last=now）调一次 force=False
    import time
    state = tmp_path / "_sync_state.json"
    state.write_text(json.dumps({"last": time.time(), "version": "test"}), encoding="utf-8")
    monkeypatch.setattr(w, "_STATE", state)
    monkeypatch.setenv("WF_STORE_DB", str(tmp_path / "new.sqlite"))
    monkeypatch.setenv("WF_MODCARDS_DISABLE", "1")
    monkeypatch.setenv("WF_ICON_DISABLE", "1")
    r = asyncio.run(w.sync_warframe_data(force=False, timeout=10.0))
    assert r.get("skipped") == "recent"
    assert (tmp_path / "new.sqlite").exists(), "节流时未首次建库"


def test_manifest_cache_logic(tmp_path, monkeypatch):
    """DE Manifest 缓存：hash 相同命中、hash 变化失效、无校验兜底可读陈旧缓存。"""
    monkeypatch.setattr(w, "_MANIFEST_CACHE", tmp_path / "cache")
    key = "ExportUpgrades_en"
    doc = {"ExportUpgrades": [{"uniqueName": "/Lotus/Test"}]}
    # 未建缓存 → None
    assert w._load_manifest_cache(key, "hashA") is None
    w._save_manifest_cache(key, "hashA", doc)
    # hash 一致 → 命中
    assert w._load_manifest_cache(key, "hashA") == doc
    # hash 变了 → 失效（触发重下）
    assert w._load_manifest_cache(key, "hashB") is None
    # 下载失败兜底：不校验 hash，仍能读旧缓存
    assert json.loads((tmp_path / "cache" / (key + ".json")).read_text(encoding="utf-8")) == doc


def test_de_timeout_constants():
    """慢源超时必须给足：manifest 150s（实测手机中文 3MB 要 64s），index 45s。"""
    assert w._DE_MANIFEST_TIMEOUT >= 120, "manifest 超时太短，手机必失败"
    assert w._DE_INDEX_TIMEOUT >= 30
    assert w._DE_RETRIES >= 3


if __name__ == "__main__":
    import pytest
    raise SystemExit(pytest.main([__file__, "-q"]))
