# -*- coding: utf-8 -*-
"""riven_rank —— 紫卡热度排行榜（照 Warframe Rabbit 参考卡开发）。

数据源（实测，2026-11-30）：
  * DE 官方紫卡周报 ``https://www-static.warframe.com/repos/weeklyRivensPC.json``
    （旧域名 ``n9e5v4d8.ssl.hwcdn.net`` 已失效；新域名本机与手机均可达）。
  * 该文件是 **JSON5**（单引号字符串 + 不带引号的 key），标准 ``json.loads`` 会抛
    ``Expecting property name enclosed in double quotes``，需先正则转标准 JSON。
  * ``Last-Modified`` 响应头 = DE 生成周报的时间戳，是卡面「数据更新时间」的真源。

字段语义：
  * ``itemType``  紫卡类别（Rifle/Shotgun/Pistol/Kitgun/Melee/Zaw/Archgun Riven Mod）
  * ``compatibility``  武器英文名（null = 未开封紫卡，不在四大板块内）
  * ``rerolled``  true=已洗 / false=0洗
  * ``median``    中位价（白金，可能有 .5 小数）
  * ``pop``       热度（0~100 整数，DE 的 popularity 指数，卡面直接显示为百分比）

板块映射（照参考卡四大板块）：
  主武器 = Rifle + Shotgun；副武器 = Pistol + Kitgun；近战 = Melee + Zaw；空战 = Archgun。
  「未开」= compatibility 为 null 的记录，仅出现在底部「可用分类」说明里，不进卡。

口径红线（照 card-design / prove-it）：
  * 热度 = DE ``pop`` 字段直出（0~100），显示为「X%」，**绝不自造归一化/百分比换算**；
  * 参考价 = 0洗中位价（median of rerolled=false），与参考卡「参考价=0洗中位」一致；
  * 每个板块按 0洗热度（pop of rerolled=false）降序；缺 0洗记录的武器排最后；
  * 数据获取失败**显式抛 RivenRankError**，不降级、不填「暂无」、不估算。
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import time
from pathlib import Path

import httpx

from ..config import get_logger, jlog

log = get_logger()

#: DE 官方紫卡周报（新域名；旧 n9e5v4d8 已失效）
DE_WEEKLY_URL = "https://www-static.warframe.com/repos/weeklyRivensPC.json"

#: 周报缓存 TTL（秒）：DE ``Cache-Control: max-age=86400``，这里 6 小时刷一次够用
CACHE_TTL = 6 * 3600.0

#: 每板块每页行数（参考卡每板块 5 行）
ROWS_PER_PAGE = 5

#: itemType → 板块（四大板块，顺序即卡面顺序）
_ITEMTYPE_TO_SECTION = {
    "Rifle Riven Mod": "主武器",
    "Shotgun Riven Mod": "主武器",
    "Pistol Riven Mod": "副武器",
    "Kitgun Riven Mod": "副武器",
    "Melee Riven Mod": "近战",
    "Zaw Riven Mod": "近战",
    "Archgun Riven Mod": "空战",
}

SECTIONS = ("主武器", "副武器", "近战", "空战")

#: riven_disp.json 缺失的武器中文名兜底（6 个 Kitgun 膛室 + Vinquibus 近战变体）。
#: Kitgun 膛室国服译名：射月/凝视/响腹/墓指 + Deimos 孢射/虫置（经官方中文维基核实）。
_FALLBACK_ZH = {
    "Catchmoon": "射月",
    "Gaze": "凝视",
    "Rattleguts": "响腹",
    "Tombfinger": "墓指",
    "Sporelacer": "孢射",
    "Vermisplicer": "虫置",
    "Vinquibus (Melee)": "制胜者",
}


class RivenRankError(RuntimeError):
    """紫卡排行业务显式错误（不吞、不降级）。"""


# --------------------------------------------------------------- 路径 ----
def _data_dir() -> Path:
    """数据目录：与 riven_trend 同源（项目根 ``data/``；容器里是 bind mount）。"""
    override = os.environ.get("QQ_DATA_DIR")
    if override:
        return Path(override).resolve()
    vol = Path("/app/data")
    if os.name == "posix" and vol.is_dir():
        return vol
    return Path(__file__).resolve().parents[4] / "data"


def _cache_path() -> Path:
    override = os.environ.get("WF_RIVEN_RANK_FILE")
    if override:
        return Path(override)
    return _data_dir() / "wf_riven_rank_weekly.json"


def _disp_path() -> Path:
    return _data_dir() / "warframe_items" / "riven_disp.json"


# ------------------------------------------------------------ 中文名 ----
_disp_zh: dict[str, str] | None = None


def _weapon_zh_map() -> dict[str, str]:
    """English 名 → 中文名（riven_disp.json 权威 + Kitgun/Zaw 兜底）。"""
    global _disp_zh
    if _disp_zh is not None:
        return _disp_zh
    m: dict[str, str] = dict(_FALLBACK_ZH)
    try:
        raw = json.loads(_disp_path().read_text(encoding="utf-8"))
        for en, v in raw.items():
            if isinstance(v, dict) and v.get("zh"):
                m[str(en)] = str(v["zh"])
    except Exception as e:  # noqa: BLE001 — 中文名缺失不致命，回落英文名
        log.warning(jlog("riven_rank_disp_load_failed", err=type(e).__name__))
    _disp_zh = m
    return m


def weapon_zh(en: str) -> str:
    """英文名 → 中文名；查不到回落英文名本身。"""
    return _weapon_zh_map().get((en or "").strip(), (en or "").strip())


# ------------------------------------------------------------ 解析 ----
def parse_weekly(text: str) -> list[dict]:
    """DE 周报文本 → 记录列表（JSON5 → 标准 JSON 后再解析）。"""
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        # JSON5：不带引号的 key + 单引号字符串 + 尾随逗号。
        # 周报数值/武器名里无单引号，可安全替换。
        s = re.sub(r"([{,])\s*([A-Za-z_][A-Za-z0-9_]*)\s*:", r'\1"\2":', text)
        s = s.replace("'", '"')
        s = re.sub(r",\s*([}\]])", r"\1", s)   # 去掉尾随逗号
        data = json.loads(s)
    if not isinstance(data, list):
        raise RivenRankError("DE 周报格式异常：顶层不是数组")
    return [r for r in data if isinstance(r, dict)]


# ------------------------------------------------------------ 拉取 ----
async def _fetch_weekly() -> tuple[list[dict], float]:
    """拉 DE 周报；返回 (记录列表, 更新时间戳)。失败抛 RivenRankError。"""
    try:
        async with httpx.AsyncClient(
                headers={"User-Agent": "Mozilla/5.0 (WarframeRivenRankBot)"},
                follow_redirects=True, timeout=15.0) as c:
            resp = await c.get(DE_WEEKLY_URL)
            resp.raise_for_status()
            text = resp.text
    except httpx.HTTPError as e:  # noqa: BLE001 — 网络/HTTP 异常显式上抛
        raise RivenRankError("拉取 DE 周报失败：%s" % type(e).__name__)
    if not text or not text.strip().lstrip("[").strip():
        raise RivenRankError("拉取 DE 周报失败：响应为空")
    # 更新时间：优先 Last-Modified，其次 Date，最后取当前时间
    ts = None
    for hdr in ("last-modified", "date"):
        v = resp.headers.get(hdr)
        if v:
            try:
                from email.utils import parsedate_to_datetime
                ts = parsedate_to_datetime(v).timestamp()
                break
            except Exception:  # noqa: BLE001
                ts = None
    if ts is None:
        ts = time.time()
    return parse_weekly(text), ts


# ------------------------------------------------------------ 缓存 ----
def _read_cache() -> tuple[list[dict], float, float] | None:
    """读本地缓存；过期/损坏返回 None。返回 (记录, 更新时间戳, 抓取时间戳)。"""
    p = _cache_path()
    try:
        if not p.is_file():
            return None
        d = json.loads(p.read_text(encoding="utf-8"))
        fetched = float(d.get("fetched_at") or 0)
        if time.time() - fetched > CACHE_TTL:
            return None
        return (list(d.get("records") or []), float(d.get("updated_at") or 0), fetched)
    except Exception as e:  # noqa: BLE001 — 坏缓存退化为重新拉取
        log.warning(jlog("riven_rank_cache_read_failed", err=type(e).__name__))
        return None


def _write_cache(records: list[dict], updated_at: float) -> None:
    p = _cache_path()
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(
            {"records": records, "updated_at": updated_at, "fetched_at": time.time()},
            ensure_ascii=False), encoding="utf-8")
        tmp.replace(p)
    except Exception as e:  # noqa: BLE001 — 缓存写失败不致命，下次重拉
        log.warning(jlog("riven_rank_cache_write_failed", err=type(e).__name__))


async def _load_records(force: bool = False) -> tuple[list[dict], float]:
    """取周报记录（缓存优先）；返回 (记录列表, 更新时间戳)。"""
    if not force:
        hit = _read_cache()
        if hit is not None:
            return hit[0], hit[1]
    records, updated_at = await _fetch_weekly()
    _write_cache(records, updated_at)
    return records, updated_at


# ------------------------------------------------------------ 组装 ----
def _fmt_price(v) -> str:
    """中位价：整数不带小数位，.5 保留一位（照参考卡 120 / 317.5 / 82.5）。"""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return "—"
    if f != f:  # NaN
        return "—"
    return "%g" % f


def _fmt_heat(v) -> str:
    """热度：pop 直出为「X%」。"""
    try:
        return "%d%%" % int(v)
    except (TypeError, ValueError):
        return "—"


def _build_rows(records: list[dict], section: str) -> list[dict]:
    """把一个板块的 records（含 0洗+已洗）合并成按 0洗热度降序的行列表。"""
    by_weapon: dict[str, dict] = {}
    for r in records:
        c = r.get("compatibility")
        if c is None:
            continue
        key = str(c)
        slot = by_weapon.setdefault(key, {"zh": weapon_zh(key), "en": key})
        if r.get("rerolled"):
            slot["mid1"] = r.get("median")
            slot["heat1"] = r.get("pop")
        else:
            slot["mid0"] = r.get("median")
            slot["heat0"] = r.get("pop")
    rows: list[dict] = []
    for key, s in by_weapon.items():
        mid0 = s.get("mid0")
        heat0 = s.get("heat0")
        mid1 = s.get("mid1")
        heat1 = s.get("heat1")
        # 参考价 = 0洗中位
        ref = mid0
        rows.append({
            "zh": s["zh"], "en": s["en"],
            "mid0": _fmt_price(mid0), "heat0": _fmt_heat(heat0),
            "mid1": _fmt_price(mid1), "heat1": _fmt_heat(heat1),
            "ref": _fmt_price(ref),
            "_heat0_raw": -1 if heat0 is None else float(heat0),
        })
    # 0洗热度降序；缺 0洗记录的排最后
    rows.sort(key=lambda r: -r["_heat0_raw"])
    for r in rows:
        r.pop("_heat0_raw", None)
    return rows


def _ago(seconds: float) -> str:
    """秒 → 「X天X小时X分X秒前」（照参考卡「数据更新时间」粒度）。"""
    s = int(max(0, seconds))
    d, s = divmod(s, 86400)
    h, s = divmod(s, 3600)
    m, s = divmod(s, 60)
    if d:
        return "%d天%d小时%d分%d秒前" % (d, h, m, s)
    if h:
        return "%d小时%d分%d秒前" % (h, m, s)
    if m:
        return "%d分%d秒前" % (m, s)
    return "%d秒前" % s


async def rank_data(page: int = 1, force: bool = False) -> dict:
    """`#紫卡排行 [-N]` 的数据。

    :param page: 页码（1 起）；每板块每页 5 行，总页数 = 板块最大行数 / 5 向上取整。
    :param force: True 时跳过缓存强制重拉。
    """
    page = max(1, int(page or 1))
    records, updated_at = await _load_records(force=force)

    # 按 itemType 聚合到四大板块（compatibility 为 null 的未开紫卡不进卡）
    by_section: dict[str, list[dict]] = {s: [] for s in SECTIONS}
    for r in records:
        sec = _ITEMTYPE_TO_SECTION.get(r.get("itemType"))
        if sec is None or r.get("compatibility") is None:
            continue
        by_section[sec].append(r)

    # 组装全部行（含 0洗热度原始值用于排序），再按页切
    all_rows: dict[str, list[dict]] = {}
    for sec in SECTIONS:
        all_rows[sec] = _build_rows(by_section[sec], sec)

    total_pages = 1
    for sec in SECTIONS:
        n = len(all_rows[sec])
        if n:
            total_pages = max(total_pages, (n + ROWS_PER_PAGE - 1) // ROWS_PER_PAGE)

    page = min(page, total_pages)
    start = (page - 1) * ROWS_PER_PAGE
    sections = []
    for sec in SECTIONS:
        rows = all_rows[sec][start:start + ROWS_PER_PAGE]
        if rows:
            sections.append({"name": sec, "rows": rows})

    return {
        "status": "ok",
        "page": page,
        "total_pages": total_pages,
        "updated_ago": _ago(time.time() - updated_at),
        "sections": sections,
    }


__all__ = [
    "CACHE_TTL", "DE_WEEKLY_URL", "ROWS_PER_PAGE", "RivenRankError", "SECTIONS",
    "parse_weekly", "rank_data", "weapon_zh",
]
