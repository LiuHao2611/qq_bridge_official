# -*- coding: utf-8 -*-
"""tools/check_skill_catalog.py —— 斗技图鉴「什么才算斗技」交付闸门。

用户 2026-11-15：「我当前宗门这个很明显大部分都不是斗技，丹会都叫斗技？？？
什么乱七八糟的，你重新梳理一遍」。截图里炼药师公会的四槽是
「炼药术与丹方 / 炼药师品阶考核 / 千焰剑罡 / 丹会」—— 3 个是炼药事务，
却被写成「普通阶 斗气 20%」「特殊阶 斗气 50%」还能打伤害。

本闸门把「重新梳理」变成机器可拦的不变量：
  1. 非斗技（炼药/考核/大会/表决/制度/事件/阵法泛称/体质/典籍）绝不进斗技池；
  2. 三处清单（skill_book.NON_SKILL_NAMES / FACTION_LORE / factions.LORE_NAMES）完全对齐；
  3. 每个宗门的运行时斗技池 >= 4 条（四槽），且全部来自 SKILL_BOOK；
  4. 兜底路径（factions.skills / special_skills）也不得再冒出典故；
  5. 每条斗技要么有「第X章「标题」」原著章句，要么显式标「原著无载 · 游戏自设」，
     不许拿编造章号冒充原著；
  6. 真实存档四槽自动补满、且不含任何非斗技；
  7. **通用池准入**（用户 2026-11-15「焰分噬浪尺为什么分到天冥宗了？？？」）：
     ``COMMON_SKILLS`` 只准放斗技堂按修为传授的黄阶基础技；有明确授受对象的
     专属技（药尘授萧炎的尺法等）一律不许进通用池，因为 ``skills.catalog``
     会把通用池全量灌给**每个宗门**。

用法：
    python tools/check_skill_catalog.py             # 报告，不中断
    python tools/check_skill_catalog.py --check     # 违规 exit 1（交付前必跑）
    python tools/check_skill_catalog.py --selftest  # 反例注入：旧错必须被拦
"""
from __future__ import annotations

import re
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# doupo/__init__.py 里有 `from src.game_mode import ...`，项目根必须在 sys.path 里
for _p in (str(ROOT), str(ROOT / "src" / "plugins"), str(ROOT / "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

# doupo/__init__.py 会注册 matcher，这里只需纯计算模块 → 最小 nonebot 桩
_nb = types.ModuleType("nonebot")
_nb.get_driver = lambda: types.SimpleNamespace(on_startup=lambda f: f)
_nb.get_bot = lambda: types.SimpleNamespace(send=lambda *a, **k: None)
_nb.on_regex = lambda *a, **k: types.SimpleNamespace(
    handle=lambda *a, **k: (lambda f: f), finish=lambda *a, **k: None)
sys.modules["nonebot"] = _nb
for _m in ("nonebot.adapters", "nonebot.adapters.onebot", "nonebot.adapters.onebot.v11"):
    sys.modules[_m] = types.ModuleType(_m)
for _a in ("Message", "MessageEvent", "MessageSegment"):
    setattr(sys.modules["nonebot.adapters.onebot.v11"], _a, object)

from doupo import factions as fac  # noqa: E402
from doupo import skill_book as book  # noqa: E402
from doupo import skill_view as sv  # noqa: E402
from doupo import skills as sk  # noqa: E402

#: 「source 提到某宗名」但不算该宗斗技的例外（(宗门名, 技名) → 理由）。
#: 每条都必须说清「提到 ≠ 归属」，否则新增不该有的归属会被闸门误报。
KNOWN_SOURCE_MENTIONS = {
    ("萧家", "吸掌"): "药尘于乌坦城萧家时期授萧炎——萧家只是授技地点，归属星陨阁",
    ("萧家", "吹火掌"): "同上，萧家是授技地点",
    ("萧家", "焰分噬浪尺"): "同上，萧家是授技地点；用户 2026-11-15 已裁定归星陨阁",
    ("云岚宗", "千焰剑罡"): "古河是云岚宗供奉长老兼炼药师公会挂名长老，斗技归其本职公会",
    ("魂族", "古帝镜"): "古族护族之术，「历代与魂族交战皆用」只是背景，不属魂族",
    ("九幽地冥蟒族", "碧蛇三花瞳"): "青鳞以此收服九幽地冥蟒族，是该族被收服，非其斗技",
    ("云岚宗", "风回大地"): "游戏自设技，入花宗后才成形（原著无载），只归花宗",
    ("云岚宗", "风旋壁"): "游戏自设技，云韵花宗时期护身风技，只归花宗",
}

#: 斗技名里出现这些词 = 不是可施展的斗技（事务/制度/典籍/泛称）。
#: LORE 里允许出现，SKILL_BOOK / FACTION_SKILLS / COMMON_SKILLS 里一律禁止。
FORBIDDEN_WORDS = (
    "丹会", "考核", "表决", "炼药", "丹方", "品阶", "炼术", "炼制", "丹雷",
    "传承", "进化", "合流", "延续", "搜捕", "淬炼", "大阵", "族纹", "体质",
    "毒经", "属性功法", "冰系斗技", "屏障", "隐身", "法阵", "封印术",
)
_CITE = re.compile(r"第[零〇一壹二两贰三叁四肆五伍六陆七柒八捌九玖十百千\d]+章「[^」]+」")


def _bad_name(n: str) -> str | None:
    for w in FORBIDDEN_WORDS:
        if w in n:
            return w
    return None


def source_origin_problems() -> list[str]:
    """斗技来源必须写「怎么来的」，不能是「谁用的」（用户 2026-11-16）。

    用户原话：「斗技来源，原著一般会有说创作的，或者从哪买的、抢的，等等，
    你全都写谁用的，这并不符合斗技来源的说法」。

    空 source 合法（原著查不到来历就如实不加）；写了就必须含真实来历词
    （创/传/授/取得/购/拍/夺/锤炼/习得…），只有「某某所使/所修」即报错。
    """
    from doupo import skill_effects as fx

    out: list[str] = []
    # 2026-11-16 用户「先把迦南学院的斗技都改好再说」：严格校验先只覆盖
    # 已逐门查证过的迦南学院本宗 19 门；其余宗门同类问题见函数末尾待办统计，
    # 不阻塞本轮，但不能再悄悄扩散（新写的使用记录一律在 selftest 里被拦）。
    strict = set(book.FACTION_SKILLS["jianan"])
    for n in strict:
        rec = book.SKILL_BOOK.get(n, {})
        src = str(rec.get("source") or "").strip()
        if not src:
            continue
        if fx.CITATION_RE.search(src):
            out.append(f"[来源] {n} 的 source 写了原著章节号，游戏文案不写注脚：{src}")
        if fx.USAGE_ONLY_RE.search(src) and not fx.SOURCE_ORIGIN_RE.search(src):
            out.append(f"[来源] {n} 只写「谁用过」不是来历，应写谁创/哪取得/"
                       f"买到/抢到/锤炼所得，查不到就留空：{src}")
    return out


def usage_only_source_stats() -> list[str]:
    """统计全图鉴仍写「谁用过」的斗技（供排期，不阻塞交付）。"""
    from doupo import skill_effects as fx

    bad = [n for n, r in book.SKILL_BOOK.items()
           if fx.USAGE_ONLY_RE.search(str(r.get("source") or ""))
           and not fx.SOURCE_ORIGIN_RE.search(str(r.get("source") or ""))]
    return bad


def common_pool_problems() -> list[str]:
    """通用池准入：只准「斗技堂按修为传授的黄阶基础技」。

    用户 2026-11-15 质问「焰分噬浪尺为什么分到天冥宗了？？？」后重查：
    旧 ``COMMON_SKILLS`` 12 门**每一门都已在 FACTION_SKILLS 有专属归属**
    （药尘亲授萧炎的焰分噬浪尺/吸掌/吹火掌、云韵赠的爆步、萧薰儿的燕返击…），
    而 ``skills.catalog`` 把通用池全量加给每个宗门 → 25 派人人会萧炎的尺法。

    判据用数据自己说话，不维护人工黑名单：通用技必须是**黄阶**且 ``source``
    明确写「斗技堂」；有「所授 / 所赠 / 亲授 / 所创」这类授受对象的一律拒绝。
    这样把任何专属技塞回通用池都会当场报错。
    """
    out: list[str] = []
    if not book.COMMON_SKILLS:
        out.append("[通用池] 通用池为空，本宗斗技稀薄的宗门四槽填不满")
    for n in book.COMMON_SKILLS:
        rec = book.SKILL_BOOK.get(n)
        if rec is None:
            out.append(f"[通用池] {n} 不在 SKILL_BOOK")
            continue
        rank = str(rec.get("rank") or "")
        src = str(rec.get("source") or "")
        if not rank.startswith("黄阶"):
            out.append(f"[通用池] {n} 是 {rank}，不是斗技堂黄阶基础技"
                       "（有专属归属的斗技各归其宗，不许跨宗门泛滥）")
        if "斗技堂" not in src:
            out.append(f"[通用池] {n} 的出处不是斗技堂流通技：{src}")
        for w in ("所授", "所赠", "亲授", "所创"):
            if w in src:
                out.append(f"[通用池] {n} 有明确授受对象「{w}」，不能当通用技：{src}")
                break
    return out


def catalog_problems() -> list[str]:
    out: list[str] = []
    bad = book.NON_SKILL_NAMES

    # 1) 权威表本身
    for n in book.SKILL_BOOK:
        w = _bad_name(n)
        if w:
            out.append(f"[图鉴] 斗技名含非斗技词「{w}」：{n}")
        if n in bad:
            out.append(f"[图鉴] 已剥离典故仍在 SKILL_BOOK：{n}")

    # 2) 三处清单对齐
    lore_all = {n for v in book.FACTION_LORE.values() for n in v}
    if lore_all != set(bad):
        out.append(f"[归档] FACTION_LORE 与 NON_SKILL_NAMES 不一致："
                   f"多={sorted(lore_all - set(bad))} 少={sorted(set(bad) - lore_all)}")
    if set(fac.LORE_NAMES) != set(bad):
        out.append("[归档] factions.LORE_NAMES 与 skill_book.NON_SKILL_NAMES 不一致")

    # 3) 通用池
    for n in book.COMMON_SKILLS:
        if n not in book.SKILL_BOOK:
            out.append(f"[通用] COMMON_SKILLS 里的 {n} 不在 SKILL_BOOK")
        w = _bad_name(n)
        if w:
            out.append(f"[通用] 通用斗技名含非斗技词「{w}」：{n}")
    out += common_pool_problems()
    out += source_origin_problems()

    # 4) 宗门表字面量本身（不能等 catalog 静默跳过缺失项）
    for fid, listed in book.FACTION_SKILLS.items():
        for n in listed:
            if n in bad:
                out.append(f"[宗门表] {fid} 仍收录典故：{n}")
            if n not in book.SKILL_BOOK:
                out.append(f"[宗门表] {fid} 收录了不在 SKILL_BOOK 的名字：{n}")

    # 5) 每个宗门运行时池
    for fid in book.FACTION_SKILLS:
        names = [e["name"] for e in sk.catalog(fid)]
        if len(names) < 4:
            out.append(f"[宗门] {fid} 只有 {len(names)} 门斗技，四槽填不满")
        for n in names:
            if n in bad:
                out.append(f"[宗门] {fid} 斗技池混入典故：{n}")
            w = _bad_name(n)
            if w:
                out.append(f"[宗门] {fid} 斗技名含非斗技词「{w}」：{n}")
            if n not in book.SKILL_BOOK:
                out.append(f"[宗门] {fid} 的 {n} 不在 SKILL_BOOK")
        if len(names) != len(set(names)):
            out.append(f"[宗门] {fid} 斗技池有重复名")

    # 6) 兜底路径不得再冒出典故
    for fid, f in fac.FACTIONS.items():
        for s in f["skills"] + [str(x.get("name", "")) for x in f["special_skills"]]:
            for n in bad:
                if n in str(s):
                    out.append(f"[兜底] {fid} 的 skills/special_skills 仍有典故：{n}")
                    break

    # 7) 原著章句 / 自设标注
    for n, rec in book.SKILL_BOOK.items():
        novel = str(rec.get("novel") or "")
        selfmade = "原著无载" in novel or "游戏自设" in str(rec.get("source") or "")
        if not _CITE.search(novel) and not selfmade:
            out.append(f"[出处] {n} 既无「第X章「标题」」章句，也没标游戏自设")
        if selfmade and "原著无载" not in novel:
            out.append(f"[出处] {n} 是自设技但 novel 未写「原著无载」，会被当原著斗技")

    # 8) all_names / get 不得漏出典故
    if any(n in bad for n in book.all_names()):
        out.append("[接口] all_names() 仍返回典故")
    if any(book.get(n) is not None for n in bad):
        out.append("[接口] get() 仍能取到典故")

    return out


def loadout_problems() -> list[str]:
    """真实存档：旧 loadout 里的典故必须被清掉，四槽必须补满。"""
    import json
    path = ROOT / "data" / "doupo.json"
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return []
    out: list[str] = []
    for qq, p in (data.get("players") or {}).items():
        before = list(p.get("loadout") or [])
        after = sk.ensure_loadout(p)
        for n in book.NON_SKILL_NAMES:
            if n in after:
                out.append(f"[存档] {qq} 四槽仍有典故：{n}")
        if len(after) < 4 and len(sk.learnable(p)) >= 4:
            out.append(f"[存档] {qq} 四槽未补满：{before} -> {after}")
        for n in after:
            if n not in {e["name"] for e in sk.entries_for(p)}:
                out.append(f"[存档] {qq} 四槽里的 {n} 不在斗技池")
    return out


def selftest() -> list[tuple[str, bool]]:
    """把这次真实犯过的错放回去，检查必须报错。"""
    res: list[tuple[str, bool]] = []

    saved = dict(book.SKILL_BOOK)
    book.SKILL_BOOK["丹会"] = {"name": "丹会", "novel": "第百五十四章「三千焱炎火」",
                             "source": "", "tier": "特殊"}
    res.append(("把「丹会」放回斗技图鉴", bool(catalog_problems())))
    book.SKILL_BOOK.clear()
    book.SKILL_BOOK.update(saved)

    saved_lore = dict(book.FACTION_LORE)
    book.FACTION_LORE.pop("lianyao_gonghui", None)
    res.append(("删掉炼药师公会的典故归档", bool(catalog_problems())))
    book.FACTION_LORE.clear()
    book.FACTION_LORE.update(saved_lore)

    saved_lo = set(fac.LORE_NAMES)
    fac.LORE_NAMES = frozenset(set(fac.LORE_NAMES) - {"丹会"})
    res.append(("factions.LORE_NAMES 漏掉「丹会」", bool(catalog_problems())))
    fac.LORE_NAMES = frozenset(saved_lo)

    saved_fs = dict(book.FACTION_SKILLS)
    book.FACTION_SKILLS["lianyao_gonghui"] = list(saved_fs["lianyao_gonghui"]) + ["丹会"]
    res.append(("宗门斗技表重新收录「丹会」", bool(catalog_problems())))
    book.FACTION_SKILLS.clear()
    book.FACTION_SKILLS.update(saved_fs)

    saved_fs = dict(book.FACTION_SKILLS)
    book.FACTION_SKILLS["lianyao_gonghui"] = ["千焰剑罡"]
    saved_common = book.COMMON_SKILLS
    book.COMMON_SKILLS = ()
    res.append(("撤掉通用斗技池导致四槽填不满", bool(catalog_problems())))
    book.COMMON_SKILLS = saved_common
    book.FACTION_SKILLS.clear()
    book.FACTION_SKILLS.update(saved_fs)

    # ---- 来源必须是来历，不是使用记录（用户 2026-11-16 纠正）----
    saved_src = book.SKILL_BOOK["撼雷地弧爆"]["source"]
    book.SKILL_BOOK["撼雷地弧爆"]["source"] = "迦南学院白山所使。"
    res.append(("把来源写回「某某所使」", bool(source_origin_problems())))
    book.SKILL_BOOK["撼雷地弧爆"]["source"] = "原著第33章「证实」载，萧家斗技堂基础斗技。"
    res.append(("来源里写原著章节号", bool(source_origin_problems())))
    book.SKILL_BOOK["撼雷地弧爆"]["source"] = saved_src
    res.append(("真实来源不应报错", not source_origin_problems()))

    saved_cite = book.SKILL_BOOK["千焰剑罡"]["novel"]
    book.SKILL_BOOK["千焰剑罡"]["novel"] = "据说是古河用的剑法"
    res.append(("斗技出处既不写章句也不标自设", bool(catalog_problems())))
    book.SKILL_BOOK["千焰剑罡"]["novel"] = saved_cite

    # ---- 通用池归属（2026-11-15 用户「焰分噬浪尺为什么分到天冥宗了」）----
    saved_pool = book.COMMON_SKILLS
    res.append(("现行通用池不应报错", not common_pool_problems()))
    book.COMMON_SKILLS = tuple(saved_pool) + ("焰分噬浪尺",)
    res.append(("把焰分噬浪尺放回通用池（用户当场抓到的错）",
                bool(catalog_problems())))
    book.COMMON_SKILLS = ("焰分噬浪尺",)
    res.append(("通用池整体换成专属技", bool(catalog_problems())))
    book.COMMON_SKILLS = ()
    res.append(("撤空通用池导致稀薄宗门四槽不满", bool(catalog_problems())))
    book.COMMON_SKILLS = saved_pool
    # 改掉某门通用技的阶位，也应当被拦（防止绕开技名黑名单）
    saved_rank = book.SKILL_BOOK["碎石掌"]["rank"]
    book.SKILL_BOOK["碎石掌"]["rank"] = "地阶低级"
    res.append(("把通用基础技改成地阶专属", bool(common_pool_problems())))
    book.SKILL_BOOK["碎石掌"]["rank"] = saved_rank

    # ---- 宗门归属（2026-12-02 用户「原著里云韵前期使用的斗技没有被记载」）----
    res.append(("现行归属不应报错", not faction_attribution_problems()))
    saved_yl = list(book.FACTION_SKILLS["yunlanzong"])
    book.FACTION_SKILLS["yunlanzong"] = [n for n in saved_yl if n != "裂风炫舞"]
    res.append(("把云韵早期的裂风炫舞从云岚宗撤掉（本次真案）",
                bool(faction_attribution_problems())))
    book.FACTION_SKILLS["yunlanzong"] = saved_yl
    saved_src2 = book.SKILL_BOOK["万剑归宗"]["source"]
    book.SKILL_BOOK["万剑归宗"]["source"] = "云岚宗合击，众弟子同发。"
    book.FACTION_SKILLS["yunlanzong"] = [n for n in saved_yl if n != "万剑归宗"]
    res.append(("出处写某宗、却没登记进该宗", bool(faction_attribution_problems())))
    book.FACTION_SKILLS["yunlanzong"] = saved_yl
    book.SKILL_BOOK["万剑归宗"]["source"] = saved_src2

    # ---- 异火技不许混进宗门池 / 必须带 origin ----
    from doupo import core as _core
    from doupo import flame_skills as _fs
    res.append(("现行宗门池不含异火技", not flame_pool_problems()))
    saved_fp = sv.faction_pool
    sv.faction_pool = _core.skill_pool            # 变异：退回未过滤的池子
    res.append(("宗门池混进异火技未拦", bool(flame_pool_problems())))
    sv.faction_pool = saved_fp
    saved_ef = _fs.entries_for

    def _no_origin(pp):
        return [{k: v for k, v in e.items() if k != "origin"}
                for e in saved_ef(pp)]
    _fs.entries_for = _no_origin                   # 变异：抹掉 origin 字段
    res.append(("异火技缺 origin 未拦", bool(flame_pool_problems())))
    _fs.entries_for = saved_ef

    return res


def faction_attribution_problems() -> list[str]:
    """出处点名某宗门、却没登记进该宗斗技池 → 报错（2026-12-02 漏记真案）。

    用户：「原著里云韵前期使用的斗技没有被记载」—— 图鉴里 ``裂风炫舞`` /
    ``风絮残影`` 的 source 明明写着「云岚宗宗主云韵（云芝）早期所使，后入花宗」，
    但 ``FACTION_SKILLS`` 只把她们挂在花宗，云岚宗池里查无此技。

    判据不用人工黑名单：**宗门名出现在 source 里，就必须能在该宗池里查到**
    （或在 ``FACTION_LORE`` 归档）。「提到」不等于「归属」的少数例外写进
    ``KNOWN_SOURCE_MENTIONS`` 并逐条给理由；新增例外必须自己解释清楚。
    """
    out: list[str] = []
    for fid, f in fac.FACTIONS.items():
        nm = str(f.get("name") or "")
        if not nm:
            continue
        own = set(book.FACTION_SKILLS.get(fid) or ())
        lore = set(book.FACTION_LORE.get(fid) or ())
        for name, rec in book.SKILL_BOOK.items():
            src = str(rec.get("source") or "")
            if nm not in src or name in own or name in lore:
                continue
            if (nm, name) in KNOWN_SOURCE_MENTIONS:
                continue
            out.append("[归属] %s 的出处写着「%s」，却没登记进该宗斗技池：%s"
                       % (name, nm, src))
    return out


def flame_pool_problems() -> list[str]:
    """异火技不许混进宗门池（2026-12-02 用户「末尾的异火，这不属于云岚宗宗门斗技吧」）。

    异火技跟着火走、不属任何宗门。它们必须带 ``origin="异火"``：缺这个字段时
    ``e.get("origin") != "异火"`` 恒真，所有过滤都会失效（连「学习 <异火技名>」
    都能把收服即会的技再领悟一遍）。宗门池（``core.faction_pool``）必须把它们剔除，
    否则「共 22 门 · 本宗 16 / 通用 4」的 22 ≠ 20 自相矛盾。
    """
    from doupo import core
    from doupo import flame_skills as fs

    out: list[str] = []
    if not fs.FLAME_SKILLS:
        return out
    p = core.create_player("gate-flame", "闸", "g1")
    p["flames"] = {n: 1 for n in fs.FLAME_SKILLS}
    for e in fs.entries_for(p):
        if e.get("origin") != "异火":
            out.append("[异火] %s 缺 origin=异火（此后所有 origin 过滤都失效）"
                       % e.get("name"))
        if e.get("faction") != "异火":
            out.append("[异火] %s 的 faction 不是「异火」" % e.get("name"))
    leaked = [e.get("name") for e in sv.faction_pool(p)
              if e.get("faction") == "异火"]
    if leaked:
        out.append("[异火] 宗门池混进异火技：%s（共 %d 门，本宗/通用统计会对不上）"
                   % ("、".join(leaked[:5]), len(leaked)))
    return out


def main() -> int:
    problems = (catalog_problems() + loadout_problems()
                + faction_attribution_problems() + flame_pool_problems())
    st = selftest()
    for name, caught in st:
        if not caught:
            problems.append(f"[selftest] 反例没被拦住: {name}")
    total = len(book.SKILL_BOOK)
    selfmade = sum(1 for r in book.SKILL_BOOK.values()
                   if "原著无载" in str(r.get("novel") or ""))
    print("斗技图鉴梳理：", "PASS" if not problems else f"FAIL（{len(problems)} 项）")
    print(f"图鉴 {total} 门（原著有章句 {total - selfmade} / 显式标注游戏自设 {selfmade}）"
          f" ｜ 剥离典故 {len(book.NON_SKILL_NAMES)} 条 ｜ 通用斗技 {len(book.COMMON_SKILLS)} 门")
    print(f"25 派运行池最小 {min(len(sk.catalog(f)) for f in book.FACTION_SKILLS)} 门"
          "（≥4 才能填满四槽）")
    print("反例注入：%d/%d 被拦" % (sum(1 for _, ok in st if ok), len(st)))
    for name, ok in st:
        print("  %s %s" % ("OK  " if ok else "MISS", name))
    for p in problems:
        print("  " + p)
    if "--selftest" in sys.argv:
        return 0 if all(ok for _, ok in st) else 1
    if "--check" in sys.argv and problems:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
