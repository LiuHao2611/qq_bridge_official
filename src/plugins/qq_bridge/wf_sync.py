# -*- coding: utf-8 -*-
"""每日与官方同步 Warframe 静态数据（武器 / 战甲 / 赋能 + 紫卡倾向倍率）。

为什么需要：本地 ``data/warframe_items/*.json`` 与 ``data/wf_riven_weapons.json``
是静态快照。DE 出新武器 / 改倾向后，必须刷新它们，新武器才能出现在 ``#wf 倾向``
卡片里、图标才能拉到、倾向倍率才准。

数据源（按可达性 + 权威性排序，任何一环失败都优雅降级，绝不破坏现有数据）：
  1. **DE 官方 Public Export**（``content.warframe.com/PublicExport/``）——紫卡词条
     数值与武器倾向的**唯一权威源**，与游戏客户端同源：
       ``index_{en,zh}.txt.lzma``（官方清单，LZMA1）
         → 解压得 ``ExportUpgrades_{lang}.json!<hash>`` / ``ExportWeapons_{lang}.json!<hash>``
         → 拉 ``Manifest/<entry>`` 得官方导出原文
         → 裁剪成 ``riven-public-export.json``（只留 ``/Lotus/Upgrades/Mods/Randomized/``
           下的紫卡定义 + ``omegaAttenuation>0`` 的武器 + 中文名）
         → 调 ``gen_riven_data.generate()`` 重新派生 ``riven_disp.json`` /
           ``riven_stat_base.json`` / ``riven_stat_zh.json`` 三张表。
     官方清单只给「文件名!版本哈希」，不带 `.lzma` 的 EOS 标记，故解压走
     ``FORMAT_RAW`` + 头部声明长度（见 ``_unlzma_public_export``）。
  2. npm 包 ``warframe-items``（WFCD 官方物品库的编译产物，含全部武器/战甲/赋能）
     → 拉 tarball，解包 ``package/data/json/{Primary,Secondary,Melee,Warframes,
     Mods,Arcanes}.json`` 覆盖本地 ``data/warframe_items/*.json``。
     首选国内可达镜像 ``registry.npmmirror.com``，回退 ``registry.npmjs.org`` /
     ``registry.yarnpkg.com``。其中 ``Primary/Secondary/Melee.json`` 的 ``type``
     字段是区分霰弹枪 / Kitgun / Zaw 的必备元数据（派生紫卡表时用）。

历史：旧源的 ``api.warframestat.us/pc/riven/weapons`` 已于 2026 年实测 404 失效，
且其 schema 与官方导出不同口径（会导致区间整体偏移），已彻底移除。

设计要点：
  * 原子替换：新内容先写 ``.tmp``，JSON 校验通过后才 ``os.replace``；旧文件备份为 ``.bak``。
  * 失败静默降级：某源取不到就保留本地旧文件，不影响任何功能。
  * 同步后：失效 ``warframe.py`` 的静态数据内存缓存 + 触发 ``weapon_icons`` 预拉取
    新武器图标（仅当确有文件更新时）。
  * 频率：记录上次成功同步时间，24h 内不重复（除非 force）；每日循环 + 启动钩子双保险。
  * 环境开关：``WF_SYNC_DISABLE=1`` 完全跳过；``WF_ICON_DISABLE=1`` 只跳过图标预拉取。

命令行（在你自己的机器上跑，直接看同步结果）：
    .venv\\Scripts\\python.exe src\\plugins\\qq_bridge\\wf_sync.py --now
"""
from __future__ import annotations

import asyncio
import hashlib
import importlib
import io
import json
import lzma
import os
import re
import tarfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

# src/plugins/qq_bridge/wf_sync.py -> parents[3] = 项目根（qq_bridge/）
# ⚠️ 2026-11-02 修正：原写 parents[4]，实际指向 manju_agent/（多跳一层），
# 导致同步把数据写到 D:\AI\manju_agent\data\warframe_items（另一个目录），
# 插件真正读的 qq_bridge/data/warframe_items 从未被更新（Primary.json 停在 9-16）。
# 同目录层的 game_tools/*.py 都在更深一层，故它们用 parents[4] 是对的。
_ROOT = Path(__file__).resolve().parents[3]
_ITEMS_DIR = _ROOT / "data" / "warframe_items"
_DATA_DIR = _ROOT / "data"
_STATE = _ITEMS_DIR / "_sync_state.json"

#: 要从 npm 包里解包并覆盖本地的 WFCD 物品文件（武器 + 战甲 + 赋能）。
#: ``SentinelWeapons.json``：DE 的 Rifle 紫卡 compatibleItems 收录了哨兵步枪
#: （如冰凇 / Verglas），缺它会导致这类卡 DPS 面板整块「面板数据缺失」。
_ITEM_FILES = ("Primary.json", "Secondary.json", "Melee.json",
               "SentinelWeapons.json", "Warframes.json", "Mods.json", "Arcanes.json")
_ITEM_MEMBER_TMPL = "package/data/json/{name}"  # tarball 内相对路径

_NPM_MIRRORS = ("https://registry.npmmirror.com/",
                "https://registry.npmjs.org/",
                "https://registry.yarnpkg.com/")
_NPM_PKG = "warframe-items"

#: 紫卡数据权威源：DE 官方 Public Export（与游戏客户端同源）。
_DE_BASE = "https://content.warframe.com/PublicExport/"
#: 官方只把该前缀下的 Mod 当作可洗紫卡词条定义。
_RIVEN_ROOT = "/Lotus/Upgrades/Mods/Randomized/"
#: 裁剪后的官方紫卡快照（gen_riven_data 的唯一输入）。
_RIVEN_EXPORT = "riven-public-export.json"
#: DE Manifest 本地缓存目录：手机网络对该源极慢（实测 en 3MB/26s、zh 3MB/64s），
#: 每次同步都重下会超时 → 缓存 + 按 index 的 hash 判断新鲜度（2026-12-12 根治）。
_MANIFEST_CACHE = _ITEMS_DIR / "manifest_cache"
_DE_MANIFEST_TIMEOUT = 150.0   # 单份 3MB 慢源给足 150s（实测最慢 64s）
_DE_INDEX_TIMEOUT = 45.0      # index 只有 500B，但慢 DNS 也要留余量
_DE_RETRIES = 3
#: 快照内保留的武器字段（与 koishi makeSnapshot 一致，其余字段不参与计算）。
_RIVEN_WEAPON_FIELDS = ("uniqueName", "name", "productCategory",
                        "omegaAttenuation", "primeOmegaAttenuation", "slot")
_RIVEN_LANGS = ("en", "zh")
_RIVEN_KINDS = ("ExportUpgrades", "ExportWeapons")
#: 只比较内容差异（忽略 downloadedAt / sources），避免每天无意义改写文件。
_RIVEN_CONTENT_KEYS = ("upgrades", "upgradesZh", "weapons", "weaponNamesZh",
                       "weaponTypes")
#: 官方精简导出**不含**武器↔紫卡类别的兼容关系（compatibleItems），该元数据只在
#: ``warframe-public-export-plus`` 里；缺了它就无法区分 Shotgun/Rifle、Kitgun/Zaw，
#: 也无法把 Zaw 握柄、Amp 棱镜、同伴抗原这些「组件」排除在紫卡武器之外。
_EXPORT_PLUS_PKG = "warframe-public-export-plus"
_EXPORT_PLUS_MEMBER = "package/ExportUpgrades.json"
#: 紫卡定义后缀 → 本项目的 7 类武器名（与 gen_riven_data/_RIVEN_DEFINITION_TYPES 一致）。
_RIVEN_TYPE_BY_SUFFIX = {
    "LotusRifleRandomModRare": "Rifle",
    "LotusShotgunRandomModRare": "Shotgun",
    "LotusPistolRandomModRare": "Pistol",
    "LotusArchgunRandomModRare": "Archgun",
    "PlayerMeleeWeaponRandomModRare": "Melee",
    "LotusModularPistolRandomModRare": "Kitgun",
    "LotusModularMeleeRandomModRare": "Zaw",
}

_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
       "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")

_SYNC_INTERVAL = 24 * 3600  # 每日一次
_TARGBALL_TIMEOUT_FACTOR = 4  # tarball 比单文件大，给更长时间

_STATE_LOCK = threading.Lock()

#: 最近一次成功解出的 DE 官方导出（供同一轮同步生成 WM 新物品词典，避免重复下载）
_LAST_EXPORT_DOCS: dict[str, dict] = {}


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------
def _urllib_get(url: str, timeout: float) -> bytes | None:
    """GET 一个 URL，返回字节或 None（任何失败都静默返回 None）。"""
    req = urllib.request.Request(
        url, headers={"User-Agent": _UA, "Accept": "application/json,*/*;q=0.8"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310
            if getattr(r, "status", 200) == 200:
                return r.read()
        return None
    except urllib.error.HTTPError:
        return None
    except Exception:  # noqa: BLE001 — 连接/超时等，交给下一个镜像/源
        return None


async def _fetch_bytes(url: str, timeout: float) -> bytes | None:
    return await asyncio.to_thread(_urllib_get, url, timeout)


def _stream_get(url: str, timeout: float) -> bytes | None:
    """流式 GET（慢源专用）：分块读，避免大响应一次性 read 超时。

    失败静默返 None，由上层重试 / 回退缓存。绝不让单个网络异常冒泡打断同步。
    """
    req = urllib.request.Request(
        url, headers={"User-Agent": _UA, "Accept": "application/json,*/*;q=0.8"})
    buf = bytearray()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            while True:
                chunk = r.read(65536)
                if not chunk:
                    break
                buf.extend(chunk)
        return bytes(buf) if buf else None
    except Exception:  # noqa: BLE001
        return None


async def _fetch_with_retry(url: str, timeout: float,
                            retries: int = _DE_RETRIES) -> bytes | None:
    """慢源下载：指数退避重试。失败返回 None，绝不抛。"""
    for i in range(retries):
        got = await asyncio.to_thread(_stream_get, url, timeout)
        if got:
            return got
        if i < retries - 1:
            await asyncio.sleep(2 ** i)
    return None


def _load_manifest_cache(key: str, entry: str):
    """按 `<kind>_<lang>!<entry hash>` 读缓存；hash 变了就当失效。"""
    try:
        p = _MANIFEST_CACHE / (key + ".json")
        meta = json.loads(p.with_suffix(".meta.json").read_text(encoding="utf-8"))
        if str(meta.get("entry") or "") != entry:
            return None
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 — 缓存缺失/损坏 == 未命中
        return None


def _save_manifest_cache(key: str, entry: str, doc: dict) -> None:
    """原子写缓存；失败只影响下次命中率，绝不影响本轮出卡。"""
    try:
        _MANIFEST_CACHE.mkdir(parents=True, exist_ok=True)
        p = _MANIFEST_CACHE / (key + ".json")
        p.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
        p.with_suffix(".meta.json").write_text(
            json.dumps({"entry": entry, "saved": time.time()}), encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass


def _read_state() -> dict:
    try:
        d = json.loads(_STATE.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def _write_state_unlocked(d: dict) -> None:
    """写状态文件的**无锁**核心；调用方负责持有 ``_STATE_LOCK``。

    ⚠️ 2026-09-30 事故：``sync_warframe_data`` 曾在 `with _STATE_LOCK:` 内直接调
    ``_write_state``（其内部又取同一把**不可重入**的 Lock）→ 同线程二次获取永久死锁，
    且发生在事件循环线程里，导致整个 bridge 冻结（CPU 0、HTTP 不响应、消息不处理）。
    故拆分：锁只在 ``_write_state``（对外入口）与显式 ``with _STATE_LOCK`` 块中存在。
    """
    try:
        _ITEMS_DIR.mkdir(parents=True, exist_ok=True)
        _STATE.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def _write_state(d: dict) -> None:
    """写状态文件（自带锁，供外部独立调用）。"""
    with _STATE_LOCK:
        _write_state_unlocked(d)


# ---------------------------------------------------------------------------
# 原子替换（带备份）
# ---------------------------------------------------------------------------
def _replace_json(local: Path, new_bytes: bytes) -> bool:
    """校验 JSON 并原子替换本地文件；内容未变返回 False（不写、不备份）。

    成功返回 True。任何异常（解析失败/磁盘）返回 False，保留旧文件。
    """
    try:
        json.loads(new_bytes.decode("utf-8"))
    except Exception:  # noqa: BLE001 — 不是合法 JSON → 绝不覆盖
        return False
    try:
        if local.exists() and local.read_bytes() == new_bytes:
            return False  # 内容一致，无需更新
        if local.exists():  # 备份旧文件
            local.with_suffix(local.suffix + ".bak").write_bytes(local.read_bytes())
        tmp = local.with_suffix(local.suffix + ".tmp")
        tmp.write_bytes(new_bytes)
        os.replace(tmp, local)
        return True
    except OSError:
        return False
    finally:
        try:
            local.with_suffix(local.suffix + ".tmp").unlink()
        except OSError:
            pass


def _extract_members(tar_bytes: bytes, names: set[str]) -> dict[str, bytes]:
    out: dict[str, bytes] = {}
    try:
        tf = tarfile.open(fileobj=io.BytesIO(tar_bytes))
        for m in tf.getmembers():
            if m.name in names:
                f = tf.extractfile(m)
                if f:
                    out[m.name] = f.read()
    except Exception:  # noqa: BLE001
        return out
    return out


def _unlzma_public_export(blob: bytes) -> bytes:
    """解压 DE PublicExport 的 ``*.txt.lzma``。

    ⚠️ 官方索引是 **LZMA1 alone 头部（1 字节 props + 4 字节 dict + 8 字节长度）
    但不写 EOS 结束标记** 的流。Python 的 ``FORMAT_ALONE`` 解码器要求 EOS，
    遇到该文件直接抛 ``LZMAError: Corrupt input data``；必须按头部参数自己
    组 ``FORMAT_RAW`` 过滤器，并用头部声明的解压长度做 ``max_length``。

    实测（2026-11）：``index_en.txt.lzma`` 496B → 798B，props=0x5d（lc3/lp0/pb2），
    dict=16MiB，usize=798。
    """
    if len(blob) < 13:
        raise ValueError("官方索引长度不足 13 字节，疑似下载被截断")
    props = blob[0]
    dict_size = int.from_bytes(blob[1:5], "little")
    usize = int.from_bytes(blob[5:13], "little")
    if not dict_size or not usize:
        raise ValueError(f"官方索引头部非法：dict={dict_size} usize={usize}")
    lc = props % 9
    rest = props // 9
    lp, pb = rest % 5, rest // 5
    filters = [{"id": lzma.FILTER_LZMA1, "dict_size": dict_size,
                "lc": lc, "lp": lp, "pb": pb}]
    dec = lzma.LZMADecompressor(format=lzma.FORMAT_RAW, filters=filters)
    out = dec.decompress(blob[13:], max_length=usize)
    if len(out) != usize:
        raise ValueError(f"官方索引解压不完整：{len(out)}/{usize} 字节")
    return out


def _manifest_entry(index_text: str, kind: str, lang: str) -> str | None:
    """从官方清单里取唯一的 ``<kind>_<lang>.json!<hash>`` 条目。"""
    prefix = f"{kind}_{lang}.json!"
    hits = [ln.strip() for ln in index_text.replace("\r", "").split("\n")
            if ln.strip().startswith(prefix)]
    return hits[0] if len(hits) == 1 else None


def _riven_definitions(doc: dict) -> list[dict]:
    """筛出官方导出里所有紫卡词条定义（只保留 uniqueName + upgradeEntries）。"""
    out: list[dict] = []
    for d in doc.get("ExportUpgrades") or []:
        un = d.get("uniqueName") or ""
        entries = d.get("upgradeEntries") or []
        if un.startswith(_RIVEN_ROOT) and entries:
            out.append({"uniqueName": un, "upgradeEntries": entries})
    return out


def _riven_weapon_types(upgrades: dict) -> dict[str, str]:
    """由 ``warframe-public-export-plus`` 的 ExportUpgrades 建 武器uniqueName→紫卡类别。

    该文件是 ``{路径: {uniqueName, compatibleItems: [...], ...}}``，7 个
    ``*RandomModRare`` 定义了「哪把武器能洗哪类紫卡」——这是官方精简导出里
    唯一缺失的权威关系。实测（v0.6.12）覆盖 Rifle 104 / Shotgun 21 /
    Pistol 93 / Archgun 15 / Melee 167 / Kitgun 6 / Zaw 11。
    """
    out: dict[str, str] = {}
    for key, value in (upgrades or {}).items():
        if not isinstance(value, dict):
            continue
        un = value.get("uniqueName") or key
        if not isinstance(un, str):
            continue
        rtype = _RIVEN_TYPE_BY_SUFFIX.get(un.rsplit("/", 1)[-1])
        if not rtype:
            continue
        for item in value.get("compatibleItems") or []:
            if isinstance(item, str) and item:
                out[item] = rtype
    return out


def _extract_export_plus_types(tar_bytes: bytes) -> dict[str, str]:
    """从 warframe-public-export-plus tarball 里抽 ExportUpgrades 并建类别表。"""
    extracted = _extract_members(tar_bytes, {_EXPORT_PLUS_MEMBER})
    raw = extracted.get(_EXPORT_PLUS_MEMBER)
    if not raw:
        raise ValueError("包内缺少 ExportUpgrades.json")
    return _riven_weapon_types(json.loads(raw.decode("utf-8")))


def _build_riven_snapshot(docs: dict[str, dict], sources: dict[str, dict],
                          weapon_types: dict[str, str]) -> dict:
    """按 koishi ``makeSnapshot`` 的同一规则裁剪并校验官方导出。

    校验逐条对齐（数值必须有限、定义与武器都不能为空），任何一条不满足直接
    抛异常 → 上层保留旧快照，绝不写入半成品。
    注意：DE 2026-10-22 热修 44.1.3 起紫卡倾向全武器统一 1.2，下面对
    omegaAttenuation 的范围检查只用于**历史快照完整性**，不再代表现行规则，
    现行值以 warframe.RIVEN_DISPOSITION 为唯一来源。
    """
    upgrades = _riven_definitions(docs["ExportUpgrades_en"])
    upgrades_zh = _riven_definitions(docs["ExportUpgrades_zh"])
    weapons: list[dict] = []
    for w in docs["ExportWeapons_en"].get("ExportWeapons") or []:
        om = w.get("omegaAttenuation")
        if not isinstance(om, (int, float)) or om <= 0:
            continue  # 倾向 0/缺失 = 不可洗紫卡（任务物品、Archwing 等）
        weapons.append({k: w[k] for k in _RIVEN_WEAPON_FIELDS if k in w})
    if not upgrades or not weapons:
        raise ValueError("官方导出缺少紫卡定义或武器（导出结构可能已变更）")
    for d in upgrades:
        for e in d["upgradeEntries"]:
            if not e.get("tag") or not e.get("upgradeValues"):
                raise ValueError(f"紫卡定义条目非法：{d['uniqueName']}")
            for v in e["upgradeValues"]:
                if not isinstance(v.get("value"), (int, float)):
                    raise ValueError(f"紫卡词条数值非法：{d['uniqueName']}")
    for w in weapons:
        for key in ("omegaAttenuation", "primeOmegaAttenuation"):
            if key not in w:
                continue
            v = w[key]
            # 44.1.3 后官方值恒为 1.2；这里仅拦截明显损坏的历史字段
            if not isinstance(v, (int, float)) or not (0 < v <= 1.550001):
                raise ValueError(f"历史倾向字段异常：{w.get('uniqueName')} {key}={v}")
    names_zh = {w.get("uniqueName"): w.get("name")
                for w in docs["ExportWeapons_zh"].get("ExportWeapons") or []}
    return {
        "schemaVersion": 2,
        "downloadedAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "sources": sources,
        "upgrades": upgrades,
        "upgradesZh": upgrades_zh,
        "weapons": weapons,
        "weaponNamesZh": names_zh,
        # schemaVersion 2 新增：武器 → 紫卡类别（来自 warframe-public-export-plus
        # 的 compatibleItems）。为空表示该源不可达，派生时回退 npm type + productCategory。
        "weaponTypes": weapon_types,
    }


def _riven_payload_changed(local: Path, snapshot: dict) -> bool:
    """只比较内容（忽略 downloadedAt / sources），无实质变化则不重写文件。"""
    try:
        old = json.loads(local.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 — 不存在/损坏都算「需要写」
        return True
    return any(old.get(k) != snapshot.get(k) for k in _RIVEN_CONTENT_KEYS)


def _write_riven_mult_cache(snapshot: dict) -> int:
    """由官方快照派生 ``data/wf_riven_weapons.json``（``warframe._riven_mults`` 的口径）。

    该文件原先由 warframestat.us 直接提供（现已 404），格式为
    ``[{disposition, i18n:{en:{name}}, slug}, ...]``。这里用官方
    ``omegaAttenuation`` 按同一 schema 重建，``#wf 倾向`` 卡片才不会停在旧值。
    返回写入的武器数。
    """
    rows = []
    for w in snapshot.get("weapons") or []:
        name = (w.get("name") or "").strip()
        om = w.get("omegaAttenuation")
        if not name or not isinstance(om, (int, float)):
            continue
        rows.append({"disposition": float(om),
                     "i18n": {"en": {"name": name}},
                     "slug": name.lower().replace(" ", "-")})
    if not rows:
        return 0
    rows.sort(key=lambda r: r["i18n"]["en"]["name"])
    payload = json.dumps(rows, ensure_ascii=False).encode("utf-8")
    _replace_json(_DATA_DIR / "wf_riven_weapons.json", payload)
    return len(rows)


def _refresh_wiki_modcards(timeout: float = 1800.0) -> str:
    """每周一次：本地离线合成 WFCD 风格 mod 卡（替代已失效的 wiki 真卡抓取）。

    背景：原 ``tools/fetch_wiki_mod_cards.py`` 用 Playwright 过 Cloudflare 抓 wiki
    真卡，现已被墙失效。改为本地合成（``tools/gen_mod_cards.py``）——卡框/极性/字体
    是仓库 vendored 的 WFCD genesis-assets（零外网），真实 DE 立绘优先走
    **DE 官方 Public Export contentHash CDN**（``content.warframe.com``，容器内可达、
    mod 更新即同步），browse.wf 仅作宿主兜底。

    用独立子进程：合成 1733 张 + 立绘拉取较重，子进程跑完即退，崩了也带不走消息循环。
    增量模式（--missing）：只补本地缺失的卡图，新 mod 才外呼 DE 官方 CDN。
    ``WF_WIKI_MODCARDS_DISABLE=1`` 可整段关闭。
    """
    import subprocess
    import sys as _sys
    tool = _ROOT / "tools" / "gen_mod_cards.py"
    if not tool.is_file():
        return "skip:no-tool"
    try:
        r = subprocess.run([_sys.executable, str(tool), "--prefetch-art", "--missing"],
                           cwd=str(_ROOT), capture_output=True, text=True,
                           timeout=timeout)
        tail = (r.stdout or "").strip().splitlines()[-2:]
        return "ok:" + " | ".join(tail) if r.returncode == 0 else f"err:{r.returncode}"
    except Exception as e:  # noqa: BLE001
        return f"fail:{type(e).__name__}"


def _refresh_mod_frames() -> int:
    """校验 mod 卡图所需的 vendored 卡框/极性/字体素材是否齐备（仓库已内置，无需下载）。

    背景：mod 卡图不是现成图片——DE 不发布成品卡，社区（WFCD/genesis-assets）只给
    卡框模板，成品要本地合成（见 ``tools/gen_mod_cards.py``）。卡框素材已随镜像
    COPY 进容器（src/plugins/qq_bridge/game_tools/modcard/assets/），此处只做存在性
    清点，失败绝不影响数据同步。
    """
    try:
        from pathlib import Path as _P
        assets = _ROOT / "src" / "plugins" / "qq_bridge" / "game_tools" / "modcard" / "assets"
        frames = assets / "modFrames"
        pol = assets / "polarities"
        font = assets / "msyh.ttc"
        n = 0
        if frames.is_dir():
            n += len(list(frames.glob("*.png")))
        if pol.is_dir():
            n += len(list(pol.glob("*.png")))
        if font.is_file():
            n += 1
        if n == 0:
            logger.warning("wf_mod_frames_missing: vendored assets not found at %s", assets)
        return n
    except Exception as e:  # noqa: BLE001 — 素材校验失败绝不影响数据同步
        logger.warning(f"wf_mod_frames_refresh_failed: {type(e).__name__}: {e}")
        return 0


def _regen_riven_tables(export_path: Path) -> dict:
    """由快照重新派生 riven_disp / riven_stat_base / riven_stat_zh 三张表。"""
    from .game_tools.gen_riven_data import generate
    return generate(export_path)


# ---------------------------------------------------------------------------
# 各数据源同步
# ---------------------------------------------------------------------------
_RARITY_ZH = {"COMMON": "普通", "UNCOMMON": "罕见", "RARE": "稀有",
              "LEGENDARY": "传说", "RIVEN": "裂罅"}
_TYPE_ZH = {"PRIMARY": "主武器MOD", "SECONDARY": "副武器MOD",
            "WARFRAME": "战甲MOD", "MELEE": "近战MOD", "AURA": "光环MOD",
            "ARCH-GUN": "曲翼枪械MOD", "ARCH-MELEE": "曲翼近战MOD",
            "COMPANION": "同伴MOD", "PLEXUS": "航电MOD"}
_POL_ZH = {"AP_ATTACK": ("V", "madurai"), "AP_TACTIC": ("—", "naramon"),
           "AP_DEFENSE": ("D", "vazarin"), "AP_UMBRA": ("U", "umbra"),
           "AP_WARD": ("U", "unairu"), "AP_PRECEPT": ("P", "penjaga")}


def _clean_stat_text(value: object) -> str:
    return re.sub(r"<[^>]+>", "", str(value or "")).strip()


def _sync_mod_wiki_extras_from_docs(docs: dict[str, dict] | None = None) -> int:
    """把 DE 官方 ExportUpgrades 里的新 MOD 补进 wk 的旁路数据。

    ``wm`` 已用 WFM 目录，``wk`` 仍读 Mods.json/mod_full.json；不补的话会出现
    「市场查得到、图鉴查不到」。这里按 uniqueName 去重，只追加新条目：
    - ``Mods_extra.json``：完整 levelStats（wk 伤害/等级表）
    - ``mod_full_extra.json``：中文名 / 类型 / 稀有度 / 满级效果
    """
    docs = docs or _LAST_EXPORT_DOCS
    if not docs:
        return 0
    en_rows = _doc_rows((docs or {}).get("ExportUpgrades_en"))
    zh_rows = _doc_rows((docs or {}).get("ExportUpgrades_zh"))
    if not en_rows:
        return 0
    zh_by_un = {
        str(x.get("uniqueName") or ""): {
            "name": str(x.get("name") or ""),
            "levelStats": x.get("levelStats") or [],
        }
        for x in zh_rows if x.get("uniqueName")
    }
    mods_path = _ITEMS_DIR / "Mods.json"
    meta_path = _ITEMS_DIR / "mod_full.json"
    extra_mods_path = _ITEMS_DIR / "Mods_extra.json"
    extra_meta_path = _ITEMS_DIR / "mod_full_extra.json"
    try:
        base_mods = json.loads(mods_path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        base_mods = []
    try:
        base_meta = json.loads(meta_path.read_text(encoding="utf-8")).get("map") or {}
    except Exception:  # noqa: BLE001
        base_meta = {}
    try:
        extra_mods = json.loads(extra_mods_path.read_text(encoding="utf-8"))
        if not isinstance(extra_mods, list):
            extra_mods = []
    except Exception:  # noqa: BLE001
        extra_mods = []
    try:
        extra_meta = json.loads(extra_meta_path.read_text(encoding="utf-8"))
        if not isinstance(extra_meta, dict):
            extra_meta = {}
    except Exception:  # noqa: BLE001
        extra_meta = {}
    base_refs = {str(x.get("uniqueName") or "") for x in base_mods
                 if isinstance(x, dict) and x.get("uniqueName")}
    extra_by_un = {str(x.get("uniqueName") or ""): x for x in extra_mods
                   if isinstance(x, dict) and x.get("uniqueName")}
    changed = 0
    for x in en_rows:
        un = str(x.get("uniqueName") or "")
        en = str(x.get("name") or "").strip()
        zh_row = zh_by_un.get(un) or {}
        zh = str(zh_row.get("name") or "").strip()
        if not un or not en or not zh or un in base_refs:
            continue
        typ = str(x.get("type") or "").upper()
        # 占位/未启用项（type 空或 "---"，如 SampleAntiqueUpgrade）不是真 MOD；
        # 架势（STANCE）也不进 MOD 图鉴。两者都排除，别把脏数据塞进卡片。
        if not typ or typ in ("---", "STANCE"):
            continue
        # 中文 levelStats 优先（英文导出里的 Corrosive 不能直接上中文卡面）
        levels = zh_row.get("levelStats") or x.get("levelStats") or []
        if not isinstance(levels, list):
            levels = []
        # 🚨 允许空 levels：功能型 MOD 本来就没有数值加成。
        # 2026-12-12 用户查「扫描水生生命体」(LocateCreatures, COMMON/SENTINEL)
        # 查不到，根因就是这里原来 `or not levels: continue` 把它当无效条目跳过。
        rarity = str(x.get("rarity") or "").upper()
        pol_sym, pol_name = _POL_ZH.get(str(x.get("polarity") or ""), ("", ""))
        drain = int(x.get("baseDrain") or 0)
        max_rank = int(x.get("fusionLimit") or 0)
        # levels 可能为空（功能型 MOD 无数值），取末级前必须防越界
        last_level = (levels[-1] or {}) if levels else {}
        max_stats = [_clean_stat_text(s) for s in (last_level.get("stats") or [])]
        meta_key = en.lower()
        old = extra_by_un.get(un)
        rec = {
            "name": en, "uniqueName": un, "category": "Mods",
            "compatName": str(x.get("compatName") or typ.title()),
            "type": _TYPE_ZH.get(typ, "MOD"),
            "polarity": pol_name or str(x.get("polarity") or "").lower(),
            "rarity": _RARITY_ZH.get(rarity, rarity.title()),
            "baseDrain": drain, "fusionLimit": max_rank,
            "levelStats": levels, "tradable": True, "transmutable": False,
        }
        if old is None:
            extra_mods.append(rec)
            extra_by_un[un] = rec
            changed += 1
        elif old.get("levelStats") != levels:
            old.update(rec)
            changed += 1
        extra_meta[meta_key] = {
            "zh": zh, "name": en, "type": _TYPE_ZH.get(typ, "MOD"),
            "rarity": _RARITY_ZH.get(rarity, rarity.title()),
            "polarity": pol_sym, "drain": drain, "max": max_stats,
        }
    if not changed:
        return 0
    _replace_json(extra_mods_path, json.dumps(extra_mods, ensure_ascii=False).encode("utf-8"))
    _replace_json(extra_meta_path, json.dumps(extra_meta, ensure_ascii=False).encode("utf-8"))
    return changed


async def _sync_resource_names(timeout: float = 30.0) -> int:
    """同步 DE 官方 ExportResources 中英对照（数千条材料/船饰，一次全量）。

    旧 ``dict.zh.json`` 是历史快照，新资源（如 Aggristone/龙涎石）没有；
    ``mw.zh_text`` 因此查不到，`wk 龙涎石` 整条 miss。官方 ExportResources_en/zh
    按 uniqueName 一一对应，是这类词条的权威全量源。
    """
    async def _fetch() -> int:
        idx = await _fetch_bytes(f"{_DE_BASE}index_en.txt.lzma", timeout)
        text_en = await asyncio.to_thread(_unlzma_public_export, idx) if idx else None
        idx_zh = await _fetch_bytes(f"{_DE_BASE}index_zh.txt.lzma", timeout)
        text_zh = await asyncio.to_thread(_unlzma_public_export, idx_zh) if idx_zh else None
        if not text_en or not text_zh:
            return 0
        rows: dict[str, dict[str, str]] = {}
        for lang, blob in (("en", text_en), ("zh", text_zh)):
            entry = _manifest_entry(blob.decode("utf-8"), "ExportResources", lang)
            if not entry:
                return 0
            raw = None
            for _ in range(3):  # 官方 CDN 偶发抖动，单源重试，不拖垮同步
                raw = await _fetch_bytes(f"{_DE_BASE}Manifest/{entry}", timeout * 3)
                if raw:
                    break
            if not raw:
                return 0
            try:
                doc = json.loads(raw.decode("utf-8"))
            except Exception:  # noqa: BLE001
                return 0
            items = doc.get("ExportResources") if isinstance(doc, dict) else doc
            if not isinstance(items, list):
                return 0
            for x in items:
                if not isinstance(x, dict):
                    continue
                un = str(x.get("uniqueName") or "")
                name = str(x.get("name") or "").strip()
                if un and name:
                    rows.setdefault(un, {})[lang] = name
        # 同时落 uniqueName：图标不能只靠英文名反查（Aggristone 就不在本地武器库里），
        # 直接给 ensure_icon(un=...) 命中 DE 全量贴图。
        def _rank(u: str) -> tuple[int, int]:
            # 正式条目优先于 Tutorial/Quest/Deco 变体（PolymerBundle 有三种 un）
            bad = any(k in u for k in ("Tutorial", "Quest", "Deco", "Container"))
            return (1 if bad else 0, len(u))

        out: dict[str, dict] = {}
        for un, v in rows.items():
            en = v.get("en")
            if not en or not v.get("zh"):
                continue
            old = out.get(en)
            if old is None or _rank(un) < _rank(str(old.get("un") or "")):
                out[en] = {"zh": v["zh"], "un": un}
        if not out:
            return 0
        _replace_json(_ITEMS_DIR / "resource_names.json",
                      json.dumps(out, ensure_ascii=False).encode("utf-8"))
        return len(out)

    return await _fetch()


def _sync_wf_items_catalog(timeout: float = 30.0) -> int:
    """拉 WFM 当前全量物品目录，用 DE 中文导出补缺失中文名，合并写回本地词典。

    WFM ``/v2/items`` 是当前 slug 的权威源（旧 npm 包/本地快照会滞后）；
    ``?language=zh-hans`` 可达，但新物品的 zh-hans.name 可能为空，故用 DE
    ExportUpgrades_zh / ExportWeapons_zh 按 gameRef 回填（如 caustic_trigger
    → 腐蚀扳机）。
    """
    import urllib.request
    url = "https://api.warframe.market/v2/items?language=zh-hans"
    try:
        req = urllib.request.Request(url, headers={
            "User-Agent": _UA, "Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310
            payload = json.loads(r.read().decode("utf-8"))
    except Exception:  # noqa: BLE001 — 保留旧词典，不破坏本地
        return 0
    items = payload.get("data") if isinstance(payload, dict) else payload
    if not isinstance(items, list) or not items:
        return 0

    def _rows(doc):
        return _doc_rows(doc)

    zh_by_un: dict[str, str] = {}
    for kind in ("ExportUpgrades", "ExportWeapons"):
        for x in _rows((_LAST_EXPORT_DOCS or {}).get(kind + "_zh")):
            un = str(x.get("uniqueName") or "")
            zh = str(x.get("name") or "").strip()
            if un and zh:
                zh_by_un[un] = zh

    base_path = _DATA_DIR / "wf_items_v2.json"
    try:
        local = json.loads(base_path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        local = []
    # 旧版 .bak 保存着被 WFM 目录覆盖前的中文名；当前文件若丢了中文名，用它回填。
    backup_zh: dict[str, str] = {}
    backup_en: dict[str, str] = {}
    try:
        old_rows = json.loads((base_path.with_suffix(".json.bak")).read_text(encoding="utf-8"))
        for y in old_rows if isinstance(old_rows, list) else []:
            ref = str(y.get("gameRef") or y.get("slug") or "")
            i18n = y.get("i18n") or {}
            z = str((i18n.get("zh-hans") or {}).get("name") or "").strip()
            e = str((i18n.get("en") or {}).get("name") or "").strip()
            if ref and z:
                backup_zh[ref] = z
            if ref and e:
                backup_en[ref] = e
    except Exception:  # noqa: BLE001
        pass
    by_ref: dict[str, dict] = {}
    for x in local:
        if isinstance(x, dict):
            key = str(x.get("gameRef") or x.get("slug") or "")
            if key:
                by_ref[key] = x
    added = 0
    for x in items:
        if not isinstance(x, dict):
            continue
        ref = str(x.get("gameRef") or x.get("slug") or "")
        if not ref:
            continue
        old = by_ref.get(ref)
        rec = dict(x)
        # 老物品以本地中文名为准：WFM 的 zh-hans 对新/旧条目可能直接回英文，
        # 不能把「Saryn Prime 一套」覆盖成「Saryn Prime Set」。
        if old:
            old_i18n = old.get("i18n") or {}
            old_zh = (old_i18n.get("zh-hans") or {}).get("name") or ""
            old_en = (old_i18n.get("en") or {}).get("name") or ""
            old_zh = old_zh or backup_zh.get(ref, "")
            old_en = old_en or backup_en.get(ref, "")
            rec["i18n"] = dict(x.get("i18n") or {})
            i18n = dict(rec["i18n"])
            new_zh = dict(i18n.get("zh-hans") or {})
            new_en = dict(i18n.get("en") or {})
            if old_zh:
                new_zh["name"] = old_zh
            if old_en:
                new_en["name"] = old_en
            i18n["zh-hans"] = new_zh
            i18n["en"] = new_en
            rec["i18n"] = i18n
        else:
            added += 1
        i18n = dict(rec.get("i18n") or {})
        zh = dict(i18n.get("zh-hans") or {})
        if not str(zh.get("name") or "").strip() and ref in zh_by_un:
            zh["name"] = zh_by_un[ref]
        i18n["zh-hans"] = zh
        rec["i18n"] = i18n
        by_ref[ref] = rec
    out = list(by_ref.values())
    _replace_json(base_path, json.dumps(out, ensure_ascii=False).encode("utf-8"))
    return added


def _doc_rows(doc: object) -> list[dict]:
    """DE 导出 JSON → 物品行列表（``{"ExportUpgrades":[...]}`` 或裸 list）。"""
    if isinstance(doc, list):
        return [x for x in doc if isinstance(x, dict)]
    if isinstance(doc, dict):
        for value in doc.values():
            if isinstance(value, list):
                return [x for x in value if isinstance(x, dict)]
    return []


def _slugify_item(name: str) -> str:
    """官方英文名 → WFM 通用 slug（Caustic Trigger → caustic_trigger）。"""
    s = str(name or "").strip().lower().replace("&", " and ")
    s = s.replace("'", "").replace("’", "")
    s = re.sub(r"[^a-z0-9]+", "_", s)
    return s.strip("_")


def _sync_item_catalog_from_docs(docs: dict[str, dict] | None = None) -> int:
    """把 DE 官方导出中的**新物品**合并进 WM 词典旁路文件。

    为什么需要：WFM 的 item 列表被 Cloudflare 403，npm ``warframe-items`` 也
    不保证当天发布；但 DE 官方导出已经包含新 MOD/武器。这里用 gameRef 去重，
    只追加本地 ``wf_items_v2.json`` 尚未收录的条目，英文名生成 WFM slug，
    中文名来自 Export*_zh，供 `wm 腐蚀扳机` 这类新词解析。
    """
    docs = docs or _LAST_EXPORT_DOCS
    if not docs:
        return 0
    base_path = _DATA_DIR / "wf_items_v2.json"
    extra_path = _DATA_DIR / "wf_items_extra.json"
    try:
        base = json.loads(base_path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        base = []
    try:
        extra = json.loads(extra_path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        extra = []
    base = [x for x in base if isinstance(x, dict)]
    extra = [x for x in extra if isinstance(x, dict)]
    extra_before = list(extra)
    # WFM 目录已经覆盖的条目从旁路文件移除，避免旧英文名 slug 覆盖新 slug
    base_refs = {str(x.get("gameRef") or "") for x in base if x.get("gameRef")}
    extra = [x for x in extra if str(x.get("gameRef") or "") not in base_refs]
    known_refs = {str(x.get("gameRef") or "") for x in base + extra if x.get("gameRef")}
    known_slugs = {str(x.get("slug") or "") for x in base + extra if x.get("slug")}
    added: list[dict] = []

    for kind, tag in (("ExportUpgrades", "mod"), ("ExportWeapons", "weapon")):
        en_rows = _doc_rows((docs or {}).get(kind + "_en"))
        zh_rows = _doc_rows((docs or {}).get(kind + "_zh"))
        if not en_rows:
            continue
        zh_by_un = {
            str(x.get("uniqueName") or ""): str(x.get("name") or "")
            for x in zh_rows if x.get("uniqueName")
        }
        for x in en_rows:
            un = str(x.get("uniqueName") or "")
            en = str(x.get("name") or "").strip()
            zh = zh_by_un.get(un, "").strip()
            if not un or not en or not zh or un in known_refs:
                continue
            slug = _slugify_item(en)
            if not slug or slug in known_slugs:
                continue
            typ = str(x.get("type") or x.get("productCategory") or "").lower()
            tags = [tag] + ([typ] if typ and typ != tag else [])
            rec = {
                "id": "", "slug": slug, "gameRef": un, "tags": tags,
                "i18n": {"en": {"name": en}, "zh-hans": {"name": zh}},
            }
            extra.append(rec)
            added.append(rec)
            known_refs.add(un)
            known_slugs.add(slug)
    if not added and len(extra) == len(extra_before):
        return 0
    _replace_json(extra_path, json.dumps(extra, ensure_ascii=False).encode("utf-8"))
    return len(added)


async def _sync_item_files(timeout: float) -> tuple[int, str | None]:
    """从 npm 包拉 tarball 并解包覆盖本地 WFCD 物品 JSON。返回 (更新数, 版本号)。"""
    # 1) 解析 tarball 地址（依次试镜像）
    tarball_url: str | None = None
    version: str | None = None
    for mirror in _NPM_MIRRORS:
        data = await _fetch_bytes(mirror + _NPM_PKG + "/latest", timeout)
        if not data:
            continue
        try:
            meta = json.loads(data)
            tarball_url = (meta.get("dist") or {}).get("tarball")
            version = meta.get("version")
            if tarball_url:
                break
        except Exception:  # noqa: BLE001
            continue
    if not tarball_url:
        return 0, version
    # 2) 下载 tarball（更大，给足超时）
    tb = await _fetch_bytes(tarball_url, timeout * _TARGBALL_TIMEOUT_FACTOR)
    if not tb:
        return 0, version
    # 3) 解包需要的成员并原子替换（重活放线程，绝不阻塞事件循环）
    member_to_name = {_ITEM_MEMBER_TMPL.format(name=n): n for n in _ITEM_FILES}
    extracted = await asyncio.to_thread(_extract_members, tb, set(member_to_name))
    updated = 0
    for member, name in member_to_name.items():
        nb = extracted.get(member)
        if not nb:
            continue
        if await asyncio.to_thread(_replace_json, _ITEMS_DIR / name, nb):
            updated += 1
    return updated, version


async def _sync_riven_export(timeout: float) -> tuple[bool, str]:
    """同步 DE 官方紫卡快照并重派生本地表。返回 (是否有实质更新, 说明)。

    流程：清单 → 四个官方导出 → 裁剪校验 → 原子替换快照 → 重派生三张表。
    任一步失败返回 ``(False, 原因)`` 并**保留旧数据**（绝不半覆盖）。
    表每次都重派生（快照无变化时是幂等重写），保证「表 ⊆ 快照」始终成立，
    也让首次迁移 / 表被误删后能自愈。
    """
    docs: dict[str, dict] = {}
    sources: dict[str, dict] = {}
    for lang in _RIVEN_LANGS:
        name = f"index_{lang}"
        url = f"{_DE_BASE}{name}.txt.lzma"
        blob = await _fetch_with_retry(url, _DE_INDEX_TIMEOUT)
        if not blob:
            # index 都拿不到 → 用缓存的 index（若有），否则才真失败
            try:
                blob = (_MANIFEST_CACHE / (name + ".txt.lzma")).read_bytes()
            except Exception:
                return False, f"{name} 下载失败"
        try:
            text = (await asyncio.to_thread(_unlzma_public_export, blob)).decode("utf-8")
        except Exception as exc:  # noqa: BLE001
            return False, f"{name} 解压失败：{type(exc).__name__} {exc}"
        sources[name] = {"url": url, "sha256": hashlib.sha256(blob).hexdigest(),
                         "bytes": len(blob)}
        try:  # 缓存 index 本体，供下次 index 也超时时兜底
            _MANIFEST_CACHE.mkdir(parents=True, exist_ok=True)
            (_MANIFEST_CACHE / (name + ".txt.lzma")).write_bytes(blob)
        except Exception:  # noqa: BLE001
            pass
        for kind in _RIVEN_KINDS:
            entry = _manifest_entry(text, kind, lang)
            if not entry:
                return False, f"{name} 缺少或重复 {kind} 清单条目"
            key = f"{kind}_{lang}"
            cached = _load_manifest_cache(key, entry)
            if cached is not None:
                docs[key] = cached
                sources[key] = {"url": "cache:" + entry, "entry": entry,
                                "from_cache": True}
                continue
            man_url = f"{_DE_BASE}Manifest/{entry}"
            raw = await _fetch_with_retry(man_url, _DE_MANIFEST_TIMEOUT)
            if not raw:
                # 下载失败也不放弃：尝试旧缓存（hash 可能已变，但总比没有强）。
                # 这里**不校验 hash**——正是网络失败时最需要陈旧数据顶上。
                try:
                    fallback = json.loads(
                        (_MANIFEST_CACHE / (key + ".json")).read_text(encoding="utf-8"))
                except Exception:  # noqa: BLE001
                    fallback = None
                if fallback is None:
                    return False, f"{key} 下载失败且无缓存"
                docs[key] = fallback
                sources[key] = {"url": "stale-cache:" + entry, "from_cache": True,
                                "stale": True}
                continue
            try:
                doc = json.loads(raw.decode("utf-8"))
            except Exception as exc:  # noqa: BLE001
                return False, f"{key} 解析失败：{type(exc).__name__}"
            docs[key] = doc
            _save_manifest_cache(key, entry, doc)
            sources[key] = {"url": man_url, "sha256": hashlib.sha256(raw).hexdigest(),
                            "bytes": len(raw)}
            sources[f"{kind}_{lang}"] = {"url": man_url,
                                         "sha256": hashlib.sha256(raw).hexdigest(),
                                         "bytes": len(raw)}
    # 供同一轮同步生成本地 WM 新物品旁路词典（不重复下载官方导出）
    global _LAST_EXPORT_DOCS
    _LAST_EXPORT_DOCS = dict(docs)
    # compatibleItems（武器↔紫卡类别）只在 warframe-public-export-plus 里，属可选增强：
    # 取不到就沿用旧快照里的类别表（绝不清空），仍可退回 npm type + productCategory。
    local = _ITEMS_DIR / _RIVEN_EXPORT
    weapon_types: dict[str, str] = {}
    tb_url: str | None = None
    for mirror in _NPM_MIRRORS:
        meta_raw = await _fetch_bytes(mirror + _EXPORT_PLUS_PKG + "/latest", timeout)
        if not meta_raw:
            continue
        try:
            tb_url = (json.loads(meta_raw).get("dist") or {}).get("tarball")
        except Exception:  # noqa: BLE001
            tb_url = None
        if tb_url:
            break
    if tb_url:
        tb = await _fetch_bytes(tb_url, timeout * _TARGBALL_TIMEOUT_FACTOR * 3)
        if tb:
            sources["export_plus"] = {"url": tb_url,
                                      "sha256": hashlib.sha256(tb).hexdigest(),
                                      "bytes": len(tb)}
            try:
                weapon_types = await asyncio.to_thread(_extract_export_plus_types, tb)
            except Exception:  # noqa: BLE001
                weapon_types = {}
    if not weapon_types:
        try:
            weapon_types = json.loads(local.read_text(encoding="utf-8")).get("weaponTypes") or {}
        except Exception:  # noqa: BLE001
            weapon_types = {}
    if weapon_types:
        sources.setdefault("export_plus", {})["types"] = len(weapon_types)

    try:
        snapshot = await asyncio.to_thread(_build_riven_snapshot, docs, sources, weapon_types)
    except Exception as exc:  # noqa: BLE001
        return False, f"快照校验失败：{exc}"
    changed = await asyncio.to_thread(_riven_payload_changed, local, snapshot)
    if changed:
        payload = json.dumps(snapshot, ensure_ascii=False, indent=2).encode("utf-8")
        if not await asyncio.to_thread(_replace_json, local, payload):
            return False, "快照落盘失败"
    try:
        diag = await asyncio.to_thread(_regen_riven_tables, local)
    except Exception as exc:  # noqa: BLE001
        return changed, f"表派生失败：{type(exc).__name__} {exc}"
    mult = await asyncio.to_thread(_write_riven_mult_cache, snapshot)
    return changed, (f"快照{'更新' if changed else '无变化'}，"
                     f"武器{diag.get('weapons_total')} 词条{diag.get('stat_keys_total')} "
                     f"倾向{mult}")


# ---------------------------------------------------------------------------
# 缓存失效 + 图标预拉取
# ---------------------------------------------------------------------------
def _invalidate_caches() -> None:
    """数据更新后失效 warframe.py 的静态数据内存缓存（下次查询重新从磁盘加载）。

    ⚠️ 旧代码写的是 ``from ..game_tools.warframe``——本模块以 ``qq_bridge.wf_sync``
    导入，``..game_tools`` 指向不存在的 ``plugins.game_tools``，异常被 except 静默
    吞掉，导致「同步了但缓存不失效」。这里按正确相对路径优先，并保留旧路径兜底。
    """
    for mod in (".game_tools.warframe", "..game_tools.warframe"):
        try:
            module = importlib.import_module(mod, __package__)
            module.reset_warframe_caches()
            return
        except Exception:  # noqa: BLE001
            continue


async def _prefetch_icons(timeout: float) -> tuple[int, int]:
    try:
        from ..pic.weapon_icons import prefetch_known_icons
        return await prefetch_known_icons(timeout=timeout)
    except Exception:  # noqa: BLE001
        return 0, 0


# ---------------------------------------------------------------------------
# 主入口
# ---------------------------------------------------------------------------
async def sync_warframe_data(force: bool = False, timeout: float = 15.0) -> dict:
    """执行一次同步（武器/战甲/赋能 + 紫卡倾向）。

    返回摘要 dict。``WF_SYNC_DISABLE=1`` 时整体跳过；24h 内且非 force 时跳过。
    """
    if (os.environ.get("WF_SYNC_DISABLE") or "").strip() in ("1", "true", "True"):
        return {"ok": False, "skipped": "disabled"}
    st = _read_state()
    last = float(st.get("last", 0) or 0)
    if not force and (time.time() - last) < _SYNC_INTERVAL:
        # 24h 节流跳过时仍要**首次建库**：新部署的手机 last 是旧时间，
        # 若这里直接 return，sqlite 会永远不存在（2026-12-12 实测踩到）。
        store_note = "skipped(recent)"
        try:
            from . import wf_store as _store  # noqa: PLC0415
            if not Path(_store.db_path()).exists():
                _s = _store.rebuild_from_files()
                store_note = "first_build:%d" % _s["total"]
        except Exception as e:  # noqa: BLE001 — 建库是增强，失败不影响跳过
            store_note = "fail:%s" % type(e).__name__
        return {"ok": False, "skipped": "recent", "last": last, "store": store_note}

    riven, riven_note = await _sync_riven_export(timeout)
    # WFM 当前目录是 slug 权威源；DE 导出补中文名，随后生成旁路词典
    try:
        catalog = await asyncio.to_thread(_sync_wf_items_catalog, timeout)
    except Exception:  # noqa: BLE001 — 目录失败保留旧词典
        catalog = 0
    try:
        resources_named = await _sync_resource_names(timeout)
    except Exception:  # noqa: BLE001 — 官方资源表失败保留旧快照
        resources_named = 0
    # 🚨 兜底：即使本轮 DE 源全挂（_LAST_EXPORT_DOCS 残缺/为空），也要用
    # 本地已落盘的 Manifest 缓存重建旁路词典 —— 手机网络对该源极慢，
    # 2026-12-12 就因为下载失败导致新 MOD 词典永远生成不出来。
    docs_for_extra = dict(_LAST_EXPORT_DOCS)
    if not all(k in docs_for_extra for k in
               ("ExportUpgrades_en", "ExportUpgrades_zh")):
        for key in ("ExportUpgrades_en", "ExportUpgrades_zh",
                    "ExportWeapons_en", "ExportWeapons_zh"):
            try:
                cached = json.loads(
                    (_MANIFEST_CACHE / (key + ".json")).read_text(encoding="utf-8"))
                docs_for_extra.setdefault(key, cached)
            except Exception:  # noqa: BLE001
                pass
    try:
        items_extra = await asyncio.to_thread(_sync_item_catalog_from_docs,
                                              docs_for_extra)
    except Exception:  # noqa: BLE001 — 旁路词典失败不影响主同步
        items_extra = 0
    try:
        mods_extra = await asyncio.to_thread(_sync_mod_wiki_extras_from_docs,
                                             docs_for_extra)
    except Exception:  # noqa: BLE001 — wk 旁路失败不影响主同步
        mods_extra = 0
    items, version = await _sync_item_files(timeout)
    frames = 0
    wiki_note = ""
    _off = (os.environ.get("WF_MODCARDS_DISABLE") or "").strip() in ("1", "true", "True")
    if not _off:
        frames = await asyncio.to_thread(_refresh_mod_frames)
        # 真卡每周刷一次（首次没有时间戳就当需要）
        _st = _read_state()
        if time.time() - float(_st.get("last_wiki_modcards", 0) or 0) > 7 * 86400:
            if (os.environ.get("WF_WIKI_MODCARDS_DISABLE") or "").strip() not in ("1", "true", "True"):
                wiki_note = await asyncio.to_thread(_refresh_wiki_modcards)
                with _STATE_LOCK:
                    _s2 = _read_state()
                    _s2["last_wiki_modcards"] = time.time()
                    _s2["last_wiki_modcards_note"] = wiki_note
                    _write_state_unlocked(_s2)
    changed = (items > 0 or riven or items_extra > 0 or catalog > 0
               or mods_extra > 0 or resources_named > 0)

    icons = (0, 0)
    if changed:
        _invalidate_caches()
        if (os.environ.get("WF_ICON_DISABLE") or "").strip() not in ("1", "true", "True"):
            icons = await _prefetch_icons(timeout)

    with _STATE_LOCK:
        ns = _read_state()
        ns["last"] = time.time()
        if version:
            ns["version"] = version
        ns["last_items_updated"] = items
        ns["last_riven_updated"] = bool(riven)
        ns["last_riven_note"] = riven_note
        ns["last_icons"] = {"ok": icons[0], "fail": icons[1]}
        _write_state_unlocked(ns)  # 已持锁，必须用无锁版，否则自锁死（见其 docstring）

    # export_docs 暴露「这轮到底有没有拿到 DE 导出」：0 个键说明 items_extra /
    # mods_extra 的 0 只是「没比对」，不是「无新增」（2026-12-12 踩过这个歧义）。
    # 阶段1：落 sqlite 单一真源（不动任何查询代码，JSON 仍是权威/回滚来源）。
    # 只在有变化或首次建库时重建；任何失败都吞掉，绝不影响同步与出卡。
    store_note = ""
    try:
        from . import wf_store as _store  # noqa: PLC0415
        need_store = changed or not Path(_store.db_path()).exists()
        if need_store:
            _s = _store.rebuild_from_files()
            store_note = "changed=%d,total=%d" % (_s["changed"], _s["total"])
        else:
            store_note = "skipped"
    except Exception as e:  # noqa: BLE001 — sqlite 是增强，失败只记说明
        store_note = "fail:%s" % type(e).__name__

    return {"ok": changed, "items_updated": items, "items_extra": items_extra,
            "items_catalog": catalog, "mods_extra": mods_extra,
            "resources_named": resources_named,
            "export_docs": len(_LAST_EXPORT_DOCS), "store": store_note,
            "riven_updated": bool(riven),
            "riven_note": riven_note, "version": version, "mod_frames": frames,
            "wiki_modcards": wiki_note,
            "icons": {"ok": icons[0], "fail": icons[1]}}


# ---------------------------------------------------------------------------
# 每日循环 + 启动/关闭钩子
# ---------------------------------------------------------------------------
_daily_task: "asyncio.Task | None" = None


async def _daily_loop() -> None:
    """每 24h 跑一次同步；单次失败只记日志，绝不退出循环。

    ⚠️ 加 `asyncio.wait_for` 硬超时：即便某源彻底无响应、或代码再出阻塞 bug，
    也只拖住「这一次同步」，绝不永久占死事件循环（2026-09-30 冻结事故的兜底）。
    """
    while True:
        try:
            res = await asyncio.wait_for(sync_warframe_data(force=False), timeout=600.0)
            logger.info("wf_sync_tick %s", json.dumps(res, ensure_ascii=False)[:500])
        except asyncio.TimeoutError:
            logger.warning("wf_sync_tick_timeout after 600s")
        except Exception as e:  # noqa: BLE001 — 单次失败不杀循环，但必须留日志
            logger.warning("wf_sync_tick_failed %s: %s", type(e).__name__, e)
        await asyncio.sleep(_SYNC_INTERVAL)


def start_sync_scheduler() -> None:
    """拉起每日同步循环（幂等：已在跑则不重复创建）。"""
    global _daily_task
    if _daily_task is not None and not _daily_task.done():
        return
    try:
        _daily_task = asyncio.get_running_loop().create_task(_daily_loop())
    except RuntimeError:
        pass


def stop_sync_scheduler() -> None:
    """取消每日同步循环。"""
    global _daily_task
    if _daily_task is not None:
        _daily_task.cancel()
        _daily_task = None


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def _main() -> int:
    import sys
    # 以脚本方式直跑时 __package__ 为空，模块内的相对导入（.game_tools.*）会失败。
    # 这里补一个最小 qq_bridge 包壳，让 `python wf_sync.py --now` 与插件内运行等价。
    if not __package__:
        import types
        pkg_name = "qq_bridge"
        # ⚠️ 直跑时 sys.path[0] = 本文件所在目录（qq_bridge/），其中的 queue/ 包会
        # **遮蔽标准库 queue**，导致 concurrent.futures / asyncio.to_thread 全崩
        # （ModuleNotFoundError: httpx，因为 queue/__init__.py 自己 import 了 httpx）。
        # 包壳已通过 __path__ 提供子模块查找，故把脚本目录移出 sys.path 最安全。
        here = str(Path(__file__).resolve().parent)
        sys.path[:] = [p for p in sys.path if os.path.abspath(p or ".") != here]
        if pkg_name not in sys.modules:
            pkg = types.ModuleType(pkg_name)
            pkg.__path__ = [here]
            pkg.__package__ = pkg_name
            sys.modules[pkg_name] = pkg
        globals()["__package__"] = pkg_name
    if "--now" in sys.argv:
        res = asyncio.run(sync_warframe_data(force=True, timeout=30.0))
        print("同步结果：", json.dumps(res, ensure_ascii=False))
        return 0
    print(__doc__)
    print("用法：--now 立即同步一次")
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
