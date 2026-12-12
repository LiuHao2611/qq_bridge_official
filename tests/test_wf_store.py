# -*- coding: utf-8 -*-
"""wf_store（sqlite 单一真源·阶段1）回归测试（2026-12-12）。

锁住实测踩过的 5 个坑：
  1. WFM/WFCD 的 uniqueName 会撞 → 必须复合主键 (source, unique_name)
  2. 重复 rebuild 必须 0 变更（meta 两源要先合并再写）
  3. WFCD 末段推不出中文 → 用 zh_names.json 反查补
  4. mod_full_extra.json 没有 "map" 包装层
  5. Windows 上连接不 close 会锁文件（with con 只提交不关闭）
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.plugins.qq_bridge import wf_store as st  # noqa: E402


def test_01_rebuild_idempotent(tmp_path):
    """全量重建两次：第二次必须 0 变更。"""
    db = str(tmp_path / "store.sqlite")
    first = st.rebuild_from_files(path=db)
    assert first["changed"] > 5000, "应从本地 JSON 装入真实数据"
    second = st.rebuild_from_files(path=db)
    assert second["changed"] == 0, "重复同步不应写库（meta 两源互相覆盖是最常见原因）"
    assert st.count(path=db) == first["total"]


def test_02_composite_key_keeps_both_sources(tmp_path):
    """同一个 uniqueName 在 WFM 与 WFCD 命名空间必须各存一行，不互相覆盖。"""
    db = str(tmp_path / "store.sqlite")
    import sqlite3
    with st.db(db) as con:
        con.execute("INSERT INTO items(unique_name,source,name_zh,payload,updated_at) "
                    "VALUES('/X','wfm','甲','{}',0)")
        con.execute("INSERT INTO items(unique_name,source,name_zh,payload,updated_at) "
                    "VALUES('/X','wfcd','乙','{}',0)")
        n = con.execute("SELECT COUNT(*) FROM items WHERE unique_name='/X'").fetchone()[0]
    assert n == 2, "复合主键失效：两个源的同名条目被覆盖成一个"


def test_03_lookup_chinese_names(tmp_path):
    """中文名必须能查到（托里德靠 zh_names 反查，回避恢复靠 mod meta）。"""
    db = str(tmp_path / "store.sqlite")
    st.rebuild_from_files(path=db)
    assert any(x["name_en"] == "Torid" for x in st.lookup("托里德", path=db))
    assert any(x["name_zh"] == "回避恢复" for x in st.lookup("回避恢复", path=db))
    assert st.lookup("", path=db) == []


def test_04_meta_extra_no_map_wrapper(tmp_path):
    """mod_full_extra.json 是直接 dict，不是 {"map":{...}}。"""
    base = tmp_path / "items"
    base.mkdir()
    (base / "dict.zh.json").write_text("{}", encoding="utf-8")
    (base / "zh_names.json").write_text('{"zh2en": {}}', encoding="utf-8")
    (base / "mod_full.json").write_text('{"map": {"a": {"zh": "甲"}}}', encoding="utf-8")
    (base / "mod_full_extra.json").write_text('{"b": {"zh": "乙"}}', encoding="utf-8")
    r = st.rebuild_from_files(items_dir=base, path=str(tmp_path / "s.sqlite"))
    assert r["sources"]["mod_full_extra.json"] == 1
    assert any(x["name_zh"] == "乙" for x in st.lookup("乙", path=str(tmp_path / "s.sqlite")))


def test_05_export_backup(tmp_path):
    """导出 JSON 备份（JSON 仍是回滚来源，阶段1 不准丢）。"""
    db = str(tmp_path / "store.sqlite")
    st.rebuild_from_files(path=db)
    out = tmp_path / "export"
    stats = st.export_backup(out, path=db)
    assert stats["wfm"] > 4000 and stats["wfcd"] > 2000 and stats["mod_meta"] > 1000
    assert (out / "items_wfm.json").exists()


if __name__ == "__main__":
    import pytest
    raise SystemExit(pytest.main([__file__, "-q"]))
