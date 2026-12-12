# -*- coding: utf-8 -*-
"""金银铜垃圾卡的数据层：只从随包快照读真数据，不联网、不编造。

真源 ``assets/junk_market.json`` 由 ``tools/build_junk_market_snapshot.py``
生成：杜卡德档位来自官方遗物奖励概率，均价/存量来自 Warframe.Market
statistics(48h) 成交量加权。快照时间写在文件里，卡片页脚标出，绝不冒充实时。

口令：``wm 垃圾``（全档）/ ``wm 金垃圾`` / ``wm 银垃圾`` / ``wm 铜垃圾``；
翻页 ``-N``（也认截图里的 ``垃圾 -2 银`` 写法）。
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

DATA = Path(__file__).resolve().parent / "assets" / "junk_market.json"
PAGE_SIZE = 20
_DUCAT_KIND = {"金": 100, "银": 45, "铜": 15}
_KIND_ALIAS = {"gold": "金", "silver": "银", "bronze": "铜"}
_PAGE_RE = re.compile(r"-\s*(\d+)")


@lru_cache(maxsize=1)
def snapshot() -> dict:
    """读随包快照；缺文件或坏 JSON 直接抛，绝不静默造空数据。"""
    raw = DATA.read_text(encoding="utf-8")
    d = json.loads(raw)
    if not d.get("rows"):
        raise ValueError("junk_market.json 没有数据行")
    return d


def parse_query(text: str) -> tuple[str, int]:
    """`(档位, 页码)`；档位 "" = 全三档。非垃圾词返回 (None, 1)。"""
    t = str(text or "").strip()
    if "垃圾" not in t:
        return None, 1
    page = 1
    m = _PAGE_RE.search(t)
    if m:
        page = max(1, int(m.group(1)))
        t = _PAGE_RE.sub("", t).strip()
    kind = ""
    for k in ("金", "银", "铜"):
        if k in t:
            kind = k
            break
    if not kind:
        for en, zh in _KIND_ALIAS.items():
            if en in t.lower():
                kind = zh
                break
    return kind, page


def is_junk(text: str) -> bool:
    kind, _ = parse_query(text)
    return kind is not None


def query(kind: str = "", page: int = 1) -> dict:
    """返回 ``{kind,page,pages,total,fetched_at,rows}``；rows 已按性价比降序。"""
    snap = snapshot()
    rows = list(snap["rows"])
    if kind:
        d = _DUCAT_KIND.get(kind)
        if d is None:
            raise ValueError("未知垃圾档位: %r" % kind)
        rows = [r for r in rows if int(r.get("ducats") or 0) == d]
    if not rows:
        raise ValueError("该档位没有行情数据: %r" % kind)
    pages = (len(rows) + PAGE_SIZE - 1) // PAGE_SIZE
    page = max(1, min(int(page or 1), pages))
    start = (page - 1) * PAGE_SIZE
    return {
        "kind": str(kind or ""), "page": page, "pages": pages,
        "total": len(rows), "fetched_at": str(snap.get("fetched_at") or ""),
        "rows": rows[start:start + PAGE_SIZE],
    }
