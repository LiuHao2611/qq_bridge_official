# -*- coding: utf-8 -*-
"""wf_store —— Warframe 词库的 sqlite 单一真源（阶段1：落地层，不改查询层）。

为什么要有这一层（2026-12-12 用户问「能不能改成数据库」）：
  现在 wm 读 WFM 目录、wk 读 WFCD 的 7 个 JSON、再加 DE 导出旁路，
  三套并存才导致「市场查得到、图鉴查不到」。而且每次同步都是整文件替换
  （Mods.json 6.7MB），没法只更新变化的那几行。

本阶段只做**落地**：同步成功把词库写进 sqlite（行级 upsert），
原来的 JSON 全部保留作导出/回滚/自愈来源，**查询代码一行不动**。
等这一层稳定，再把 item_wiki/mod_wiki/warframe 的查询切过来（阶段2/3）。

设计约束：
  * 零主包依赖（不 import config/nonebot），宿主可裸单测；
  * 库路径可用 ``WF_STORE_DB`` 覆盖，默认 ``data/warframe_store.sqlite``；
  * 任何读写异常都**不影响**既有同步/出卡流程（调用方 try/except 包裹）；
  * 只 upsert 内容有变化的行（WHERE payload != excluded.payload），重复同步零写入。
"""
from __future__ import annotations

import json
import os
from contextlib import contextmanager
import sqlite3
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
ITEMS = ROOT / "data" / "warframe_items"
DATA = ROOT / "data"

# wm 的目录形态（WFM slug 权威）
_CATALOG_FILES = ("wf_items_v2.json", "wf_items_extra.json")
# wk 的 WFCD 形态
_WK_FILES = ("Primary.json", "Secondary.json", "Melee.json", "SentinelWeapons.json",
             "Arch-Gun.json", "ExtraWeapons.json", "Warframes.json",
             "Mods.json", "Mods_extra.json", "Arcanes.json")

SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
    unique_name TEXT NOT NULL,
    source      TEXT NOT NULL DEFAULT '',
    slug        TEXT NOT NULL DEFAULT '',
    name_en     TEXT NOT NULL DEFAULT '',
    name_zh     TEXT NOT NULL DEFAULT '',
    kind        TEXT NOT NULL DEFAULT '',
    payload     TEXT NOT NULL,
    updated_at  REAL NOT NULL,
    PRIMARY KEY (source, unique_name)
);
CREATE INDEX IF NOT EXISTS idx_items_slug    ON items(slug);
CREATE INDEX IF NOT EXISTS idx_items_name_en ON items(name_en);
CREATE INDEX IF NOT EXISTS idx_items_name_zh ON items(name_zh);
CREATE INDEX IF NOT EXISTS idx_items_kind    ON items(kind);
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def db_path() -> str:
    env = str(os.environ.get("WF_STORE_DB") or "").strip()
    return env or str(DATA / "warframe_store.sqlite")


@contextmanager
def db(path: str | None = None):
    """连接上下文：既提交事务又**真正关闭**连接（Windows 上不关会锁文件）。"""
    con = connect(path)
    try:
        with con:
            yield con
    finally:
        con.close()


def connect(path: str | None = None) -> sqlite3.Connection:
    p = path or db_path()
    os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
    con = sqlite3.connect(p, timeout=15.0)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA busy_timeout=10000")
    con.execute("PRAGMA journal_mode=WAL")
    con.executescript(SCHEMA)
    return con


def _text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    return str(value)


def _read_json(path: Path):
    try:
        with path.open(encoding="utf-8") as f:
            return json.load(f)
    except Exception:  # noqa: BLE001 — 单个源坏掉不能拖垮整库
        return None


def normalize_wfm(row: dict) -> dict | None:
    """WFM 目录（slug 权威）→ 统一行。"""
    if not isinstance(row, dict):
        return None
    un = _text(row.get("gameRef")) or _text(row.get("uniqueName"))
    if not un:
        return None
    i18n = row.get("i18n") or {}
    en = _text((i18n.get("en") or {}).get("name"))
    zh = _text((i18n.get("zh") or {}).get("name"))
    tags = row.get("tags") or []
    kind = "mod" if "mod" in tags else (
        "warframe" if "warframe" in tags else (
            "primary" if "primary" in tags else (
                "secondary" if "secondary" in tags else (
                    "melee" if "melee" in tags else "item"))))
    return {"unique_name": un, "slug": _text(row.get("slug")),
            "name_en": en, "name_zh": zh, "kind": kind,
            "source": "wfm", "payload": row}


def normalize_wfcd(row: dict, zh_map: dict | None = None,
                   wfm_zh: dict | None = None,
                   en_zh: dict | None = None) -> dict | None:
    """WFCD 物品（wk 图鉴）→ 统一行；中文名从 dict.zh.json 补。"""
    if not isinstance(row, dict):
        return None
    un = _text(row.get("uniqueName"))
    if not un:
        return None
    en = _text(row.get("name"))
    zh = ""
    if zh_map:
        tail = un.rstrip("/").split("/")[-1]
        zh = _text(zh_map.get(tail + "Name") or zh_map.get(tail))
    if not zh and wfm_zh:
        # WFCD 的 uniqueName 末段常推不出语言表 key（托里德=BioWeapon，
        # 真 key 叫 ToridName）。WFM 目录的 gameRef 与它同源，跨源补中文。
        zh = _text(wfm_zh.get(un))
    if not zh and en_zh:
        # WFM 的 i18n.zh 常是空的；`zh_names.json` 的 zh2en 是项目整理好的
        # 官方译名反查表（托里德 -> Torid），这里反建 英文名→中文。
        zh = _text(en_zh.get(en.lower()))
    return {"unique_name": un, "slug": "", "name_en": en, "name_zh": zh,
            "kind": _text(row.get("category")) or "wfcd",
            "source": "wfcd", "payload": row}


def normalize_meta(name_en: str, meta: dict) -> dict | None:
    """mod_full*.json 的 map 项 → 统一行（只取有中文名的，避免空壳）。"""
    if not isinstance(meta, dict):
        return None
    zh = _text(meta.get("zh"))
    if not zh:
        return None
    un = _text(meta.get("uniqueName")) or ("name:" + _text(name_en))
    return {"unique_name": un, "slug": _text(name_en).lower().replace(" ", "_"),
            "name_en": _text(name_en), "name_zh": zh,
            "kind": _text(meta.get("type")) or "mod", "source": "mod_meta",
            "payload": meta}


def upsert(rows, path: str | None = None) -> int:
    """行级 upsert。返回**真正写入/变更的行数**（内容相同的重复同步返回 0）。"""
    changed = 0
    with db(path) as con:
        now = time.time()
        for r in rows:
            if not isinstance(r, dict) or not r.get("unique_name"):
                continue
            payload = json.dumps(r.get("payload") or {}, ensure_ascii=False,
                                 sort_keys=True, separators=(",", ":"))
            cur = con.execute(
                """INSERT INTO items
                   (unique_name, slug, name_en, name_zh, kind, source, payload, updated_at)
                   VALUES (?,?,?,?,?,?,?,?)
                   ON CONFLICT(source, unique_name) DO UPDATE SET
                     slug=excluded.slug, name_en=excluded.name_en,
                     name_zh=excluded.name_zh, kind=excluded.kind,
                     source=excluded.source, payload=excluded.payload,
                     updated_at=excluded.updated_at
                   WHERE items.payload != excluded.payload""",
                (_text(r.get("unique_name")), _text(r.get("slug")),
                 _text(r.get("name_en")), _text(r.get("name_zh")),
                 _text(r.get("kind")), _text(r.get("source")), payload, now))
            changed += max(0, cur.rowcount)
    return changed


def rebuild_from_files(items_dir=None, path: str | None = None) -> dict:
    """从现有 JSON 全量重建/补齐（首次建库或库损坏时自愈）。

    注意：WFM 与 WFCD 的 uniqueName 命名空间不同（slug vs /Lotus/...），
    同一个游戏物品在库里会是两行——这是**刻意**的，阶段1 只做落地，
    等阶段3 才做跨源归并，避免误合并掉权威字段。
    """
    base = Path(items_dir) if items_dir else ITEMS
    data_root = base.parent
    zh_map = _read_json(base / "dict.zh.json") or {}
    # zh_names.json 的 zh2en 是「中文 -> [英文...]」，反建成「英文小写 -> 中文」
    en_zh: dict[str, str] = {}
    _z2e = ((_read_json(base / "zh_names.json") or {}).get("zh2en") or {})
    for _zh, _ens in _z2e.items():
        if not any("\u4e00" <= ch <= "\u9fff" for ch in str(_zh)):
            continue  # 跳过 Ash -> [Ash] 这类同名条目
        for _en in (_ens if isinstance(_ens, list) else [_ens]):
            en_zh.setdefault(str(_en).lower(), str(_zh))
    counts: dict[str, int] = {}
    rows = []
    wfm_zh: dict[str, str] = {}
    for fn in _CATALOG_FILES:
        got = _read_json(data_root / fn)
        if isinstance(got, list):
            for r in got:
                if not isinstance(r, dict):
                    continue
                ref = _text(r.get("gameRef"))
                zh = _text(((r.get("i18n") or {}).get("zh") or {}).get("name"))
                if ref and zh:
                    wfm_zh[ref] = zh
                item = normalize_wfm(r)
                if item:
                    rows.append(item)
            counts["wfm:" + fn] = len(got)
    for fn in _WK_FILES:
        got = _read_json(base / fn)
        if isinstance(got, list):
            rows.extend(x for x in (normalize_wfcd(r, zh_map, wfm_zh, en_zh) for r in got) if x)
            counts["wfcd:" + fn] = len(got)
    # 两个 meta 源先合并（extra 覆盖主库）再一次性写：
    # 若分开 upsert，同名键每轮都会被「主库→extra」来回覆盖，幂等永远为假。
    merged_meta: dict = {}
    for fn in ("mod_full.json", "mod_full_extra.json"):
        got = _read_json(base / fn)
        if not isinstance(got, dict):
            continue
        # mod_full.json = {"map": {...}}；mod_full_extra.json 直接是 {...}（wf_sync 写的）
        m = got.get("map")
        if not isinstance(m, dict):
            m = got
        merged_meta.update(m)
        counts[fn] = len(m)
    rows.extend(x for x in (normalize_meta(k, v) for k, v in merged_meta.items()) if x)
    changed = upsert(rows, path=path)
    with db(path) as con:
        total = con.execute("SELECT COUNT(*) FROM items").fetchone()[0]
        con.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('last_rebuild',?)",
                    (str(time.time()),))
    return {"changed": changed, "total": total, "sources": counts}


def count(path: str | None = None) -> int:
    with db(path) as con:
        return int(con.execute("SELECT COUNT(*) FROM items").fetchone()[0])


def lookup(name: str, path: str | None = None) -> list[dict]:
    """按中文名/英文名/slug 精确查（阶段2 查询层切换的入口）。"""
    q = _text(name)
    if not q:
        return []
    with db(path) as con:
        cur = con.execute(
            "SELECT * FROM items WHERE name_zh=? OR name_en=? OR slug=? LIMIT 20",
            (q, q, q))
        return [dict(r) for r in cur.fetchall()]


def export_backup(out_dir=None, path: str | None = None) -> dict:
    """导出回 JSON（回滚/审计用）——JSON 仍是权威备份，阶段1 不能丢。"""
    out = Path(out_dir) if out_dir else (DATA / "warframe_store_export")
    out.mkdir(parents=True, exist_ok=True)
    stats = {}
    with db(path) as con:
        for source in ("wfm", "wfcd", "mod_meta"):
            rows = [dict(r) for r in con.execute(
                "SELECT * FROM items WHERE source=? ORDER BY unique_name", (source,))]
            p = out / ("items_%s.json" % source)
            p.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
            stats[source] = len(rows)
    return stats
