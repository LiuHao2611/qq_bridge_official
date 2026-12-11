# -*- coding: utf-8 -*-
"""tools/check_wiki_coverage.py —— wiki 覆盖率的硬门禁（2026-12-11）。

A 分母：``wiki_pages_*.json`` 里的 wiki 条目（"wiki 有的都要能查"）。
B 分母：``wiki_catalog_*.json`` 里的官方导出 ∪ 别名 ∪ wiki 条目（"游戏物品别遗漏"）。

判据不是"目录里有名字"就算过，而是 `wiki_core.build()` **真能出非空卡**
（结构化卡 / wiki 摘要卡 / 目录诚实兜底卡都算过；返回 None 才算漏）。
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--report", action="store_true")
    args = ap.parse_args()

    from src.plugins.qq_bridge.game_tools import wiki_core as wc

    idx = wc.WikiIndex.load()
    if not idx.catalog and not idx.pages:
        print("FAIL 还没有 wiki 目录/摘要分片，先跑 py -3 tools/wiki_sync.py --full")
        return 1 if args.check else 0

    a_titles = sorted(idx.pages)
    b_titles = sorted({str(v.get("title") or k)
                       for k, v in idx.catalog.items() if isinstance(v, dict)})
    a_miss = [t for t in a_titles if not wc.build(t, idx)]
    b_miss = [t for t in b_titles if not wc.build(t, idx)]

    print("A wiki 条目: %d/%d 可出卡，漏 %d" % (len(a_titles) - len(a_miss),
                                              len(a_titles), len(a_miss)))
    print("B 目录全集: %d/%d 可出卡，漏 %d" % (len(b_titles) - len(b_miss),
                                              len(b_titles), len(b_miss)))
    if a_miss:
        print("  A 漏:", a_miss[:20])
    if b_miss:
        print("  B 漏:", b_miss[:20])
    print("cursor=%s" % idx.rev)

    if args.check and (a_miss or b_miss or not a_titles or not b_titles):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
