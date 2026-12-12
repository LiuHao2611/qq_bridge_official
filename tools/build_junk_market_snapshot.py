# -*- coding: utf-8 -*-
"""生成「垃圾部件性价比」快照（真数据，零编造）。

数据来源全部可追溯：

* 杜卡德档位：`data/warframe_items/drop_data/relics.json` 的官方奖励概率
  （25.33%→15 / 11%→45 / 2%→100，游戏规则；rarity 字段全库只有 Uncommon/Rare，
  不可用来分铜档，见 `warframe.junk_text` 的注释）。
* 物品中文名 + WFM slug：`data/wf_items_v2.json`（WFM 商品目录快照）。
* 均价 / 存量：`https://api.warframe.market/v1/items/<slug>/statistics`
  的 `statistics_closed["48hours"]`，按成交量加权平均价；存量=该时段成交总量。

用法：``python tools/build_junk_market_snapshot.py``。
输出 ``src/plugins/qq_bridge/game_tools/assets/junk_market.json``（随包走，手机
断网也有；刷新需显式跑本脚本，不冒充实时数据）。
"""
from __future__ import annotations

import json
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RELICS = ROOT / "data" / "warframe_items" / "drop_data" / "relics.json"
CATALOG = ROOT / "data" / "wf_items_v2.json"
OUT = (ROOT / "src" / "plugins" / "qq_bridge" / "game_tools" / "assets"
       / "junk_market.json")
API = "https://api.warframe.market/v1/items/{slug}/statistics"
UA = "Mozilla/5.0 (compatible; qq_bridge_junk_snapshot/1.0)"


def _chance(v) -> float:
    try:
        return float(str(v or "").rstrip("%"))
    except (TypeError, ValueError):
        return 0.0


def _ducat(entries) -> dict[str, int]:
    out: dict[str, int] = {}
    for rw in entries or []:
        name = str(((rw.get("item") or {}).get("name") or "")).strip().lower()
        if not name or "forma" in name:
            continue
        c = _chance(rw.get("chance"))
        if c >= 20:
            d = 15
        elif c >= 5:
            d = 45
        elif c > 0:
            d = 100
        else:
            continue
        out[name] = max(d, out.get(name, 0))
    return out


def _catalog() -> tuple[dict[str, str], dict[str, str]]:
    """英文名(小写) → slug；slug → 中文名。"""
    by_en: dict[str, str] = {}
    zh_by_slug: dict[str, str] = {}
    rows = json.loads(CATALOG.read_text(encoding="utf-8"))
    for x in rows:
        i18n = x.get("i18n") or {}
        en = str((i18n.get("en") or {}).get("name") or "")
        zh = str((i18n.get("zh-hans") or {}).get("name") or "")
        slug = str(x.get("slug") or "")
        if zh and slug:
            zh_by_slug.setdefault(slug, zh)
        if not en or not slug:
            continue
        by_en.setdefault(en.lower(), slug)
        by_en.setdefault((en + " blueprint").lower(), slug)
    return by_en, zh_by_slug


def _fetch(slug: str, retries: int = 3) -> dict | None:
    req = urllib.request.Request(API.format(slug=slug),
                                 headers={"User-Agent": UA,
                                          "Accept": "application/json"})
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                return json.load(r)
        except (urllib.error.URLError, TimeoutError, ValueError, OSError):
            if attempt == retries - 1:
                return None
            time.sleep(0.4 * (attempt + 1))
    return None


def _stats(payload: dict | None) -> tuple[float, int] | None:
    """(成交量加权均价, 48h 成交量)；没有成交就返回 None。"""
    p = (payload or {}).get("payload") or {}
    rows = (p.get("statistics_closed") or {}).get("48hours") or []
    if not rows and (p.get("statistics_closed") or {}).get("90days"):
        rows = (p.get("statistics_closed") or {}).get("90days") or []
    total = 0
    weighted = 0.0
    for row in rows:
        vol = int(float(row.get("volume") or 0))
        price = float(row.get("avg_price") or 0)
        if vol <= 0 or price <= 0:
            continue
        total += vol
        weighted += vol * price
    if not total:
        return None
    return round(weighted / total, 2), total


def main() -> int:
    relics = json.loads(RELICS.read_text(encoding="utf-8"))
    ducats: dict[str, int] = {}
    for r in relics:
        ducats.update(_ducat(r.get("rewards")))
    by_en, zh_by_slug = _catalog()
    candidates: dict[str, tuple[str, int]] = {}
    for en_lower, d in ducats.items():
        slug = by_en.get(en_lower)
        if slug:
            candidates[slug] = (en_lower, d)
    print("ducat items=%d, WFM slug hit=%d" % (len(ducats), len(candidates)))

    rows: list[dict] = []
    failed = 0
    with ThreadPoolExecutor(max_workers=8) as pool:
        futs = {pool.submit(_fetch, slug): slug for slug in candidates}
        for n, fut in enumerate(as_completed(futs), 1):
            slug = futs[fut]
            st = _stats(fut.result())
            if not st:
                failed += 1
                continue
            avg, volume = st
            en_lower, d = candidates[slug]
            rows.append({
                "name": zh_by_slug.get(slug) or en_lower,
                "en": en_lower,
                "slug": slug,
                "ducats": d,
                "avg": avg,
                "volume": volume,
                "ratio": round(d / avg, 2),
            })
            if n % 50 == 0:
                print("  %d/%d" % (n, len(candidates)), flush=True)
    rows.sort(key=lambda r: (-r["ratio"], r["name"]))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({
        "source": "drop_data/relics.json 官方奖励概率 + Warframe.Market v1 statistics(48h)",
        "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "total": len(rows),
        "failed": failed,
        "rows": rows,
    }, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print("saved %s: %d rows, %d no-trade, %d pages" %
          (OUT, len(rows), failed, (len(rows) + 19) // 20))
    print("top5:", [(r["name"], r["ratio"], r["avg"], r["volume"])
                    for r in rows[:5]])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
