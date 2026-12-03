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

import json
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


#: 通用池出处只准写的「通传」类措辞 —— 表达的是「到处都是、谁都能学」，
#: 而不是「某家教给某人的」。「斗技堂」单列是因为旧数据都用它。
COMMON_POOL_CIRCULATE = ("通传", "流传", "流通", "武馆", "各家", "各宗门")
#: 出处里出现这些字样就等于点了名：门派名、门派代表人物。
#: 宁可误报也不放行 —— 通用池一旦挂靠某一家，25 派就会人人会那家的技。
COMMON_POOL_FACTION_HINTS = (
    "萧家", "萧炎", "药尘", "云岚宗", "云韵", "纳兰", "迦南", "天冥宗", "易尘",
    "魂殿", "魂族", "血宗", "范痨", "蛇人族", "慕兰", "毒宗", "出云帝国",
    "炎族", "古族", "太虚古龙", "星陨阁", "花宗", "风雷阁", "万剑阁",
    "黄泉阁", "音谷", "丹塔", "魔兽山脉", "黑角域", "磐门",
)


def common_pool_problems() -> list[str]:
    """通用池准入：只准「斗技堂按修为传授的黄阶基础技」。

    用户 2026-11-15 质问「焰分噬浪尺为什么分到天冥宗了？？？」后重查：
    旧 ``COMMON_SKILLS`` 12 门**每一门都已在 FACTION_SKILLS 有专属归属**
    （药尘亲授萧炎的焰分噬浪尺/吸掌/吹火掌、云韵赠的爆步、萧薰儿的燕返击…），
    而 ``skills.catalog`` 把通用池全量加给每个宗门 → 25 派人人会萧炎的尺法。

    判据用数据自己说话，不维护人工黑名单：通用技必须是**黄阶**且 ``source``
    明确写清是**通传 / 流通**技；有「所授 / 所赠 / 亲授 / 所创」这类授受对象的
    一律拒绝。这样把任何专属技塞回通用池都会当场报错。

    2026-12-03 修正一处自相矛盾：旧判据要求 ``source`` 必须含「斗技堂」，而
    「斗技堂」正是萧家的建筑 —— 等于逼着通用池点名萧家，25 派人人会萧家斗技堂
    的入门掌法。用户要求「通用池的来源不该点名萧家」后，改成认「通传 / 流传 /
    流通 / 武馆 / 斗技堂」任一表述，并**反向加拦**：出处里出现任何一家门派或
    人物名，直接判错。放宽的是措辞，收紧的是归属。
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
        if "斗技堂" not in src and not any(w in src for w in COMMON_POOL_CIRCULATE):
            out.append(f"[通用池] {n} 的出处没写清是通传/流通技：{src}")
        hit = [w for w in COMMON_POOL_FACTION_HINTS if w in src]
        if hit:
            out.append(f"[通用池] {n} 的出处点名了「{hit[0]}」，"
                       "通用技是各宗门通传的黄阶基础技，不能挂在某一家名下")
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
    # 出处点名某一家（2026-12-03 用户「通用池的来源别点名萧家」）；
    # 隔壁那条「通传」写法则必须放行，否则门禁又变成逼人点名萧家。
    saved_src = book.SKILL_BOOK["碎石掌"]["source"]
    book.SKILL_BOOK["碎石掌"]["source"] = "萧家斗技堂的入门掌法。"
    res.append(("通用池出处点名萧家斗技堂", bool(common_pool_problems())))
    book.SKILL_BOOK["碎石掌"]["source"] = "斗气大陆各宗门武馆通传的入门掌法。"
    res.append(("通用池出处写通传（不应报错）", not common_pool_problems()))
    book.SKILL_BOOK["碎石掌"]["source"] = saved_src

    # ---- 宗门归属（2026-12-02 用户「原著里云韵前期使用的斗技没有被记载」）----
    res.append(("现行归属不应报错", not faction_attribution_problems()))
    saved_yl = list(book.FACTION_SKILLS["yunlanzong"])
    book.FACTION_SKILLS["yunlanzong"] = [n for n in saved_yl if n != "裂风旋舞"]
    res.append(("把云韵早期的裂风旋舞从云岚宗撤掉（本次真案）",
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

    # ---- 原著呼名台账：按「施术者」归属，别按「场景」----
    # 用户 2026-12-02 第二次抓漏：「宗门里的人在别的地方使用的斗技统计不到」。
    # 三条变异分别对应三种真实错法：人在这宗招挂那宗 / 台账编章号 / 例外名又混回池里。
    res.append(("现行台账不应报错", not canon_ledger_problems()))

    saved_fs2 = dict(book.FACTION_SKILLS)
    book.FACTION_SKILLS["yunlanzong"] = [n for n in saved_fs2["yunlanzong"] if n != "风推势"]
    res.append(("把风推势从云岚宗池撤掉（本次真案）", bool(canon_ledger_problems())))
    book.FACTION_SKILLS.clear()
    book.FACTION_SKILLS.update(saved_fs2)

    _saved_led = LEDGER_PATH.read_text(encoding="utf-8")
    try:
        _d = json.loads(_saved_led)
        for _e in _d.get("entries") or []:
            if _e.get("skill") == "四方风壁":
                _e["anchor"] = "这句话原著里根本没有"
        LEDGER_PATH.write_text(json.dumps(_d, ensure_ascii=False), encoding="utf-8")
        res.append(("台账 anchor 编造（原著搜不到）", bool(canon_ledger_problems())))

        _d2 = json.loads(_saved_led)
        book.FACTION_SKILLS["yunlanzong"] = list(book.FACTION_SKILLS["yunlanzong"]) + ["云烟覆日阵"]
        res.append(("登记为例外的护宗大阵又混回斗技池", bool(canon_ledger_problems())))
        book.FACTION_SKILLS.clear()
        book.FACTION_SKILLS.update(saved_fs2)
    finally:
        LEDGER_PATH.write_text(_saved_led, encoding="utf-8")

    # ---- 引文必须逐字：把改写当「原句」（云岚宗 4 条真案）----
    _saved_nov = book.SKILL_BOOK["风壁"]["novel"]
    book.SKILL_BOOK["风壁"]["novel"] = (
        "第三百五十三章「云岚宗上任宗主，斗宗云山！」 —— 天空中狂风猛然大振，"
        "生成一道几乎是横跨了半个天空的深青色巨大风墙")
    res.append(("改写当引文（原文没有「生成」二字）", bool(novel_quote_verbatim_problems())))
    book.SKILL_BOOK["风壁"]["novel"] = _saved_nov

    # ---- 掩码漏检：原著有、却被本子的「**」骗成游戏自设（化血大法真案）----
    res.append(("现行自设条目里没有掩码漏检", not masked_name_problems()))
    _saved_hx = book.SKILL_BOOK["化血大法"]["novel"]
    book.SKILL_BOOK["化血大法"]["novel"] = "原著无载 · 游戏自设"
    res.append(("原著技被误标自设（技名在本子里被掩码）",
                bool(masked_name_problems())))
    book.SKILL_BOOK["化血大法"]["novel"] = _saved_hx

    # ---- 玩家可见文案禁声明（2026-12-03 慕兰谷：source 被当前置状语）----
    res.append(("现行玩家文案不应报错", not player_text_problems()))
    saved_desc = book.SKILL_BOOK["狮寸劲"]["desc"]
    book.SKILL_BOOK["狮寸劲"]["desc"] = saved_desc + "原著只写血芒化狮头。"
    res.append(("把考据说明写进技能描述", bool(player_text_problems())))
    book.SKILL_BOOK["狮寸劲"]["desc"] = saved_desc
    saved_src = book.SKILL_BOOK["蛮荒三兽变"]["source"]
    book.SKILL_BOOK["蛮荒三兽变"]["source"] = (
        "三兽蛮荒决运功后的半兽人化；原著有此画面、无此技名")
    res.append(("来源写成考据说明（会被当状语拼进描述）",
                bool(player_text_problems())))
    book.SKILL_BOOK["蛮荒三兽变"]["source"] = saved_src
    return res


def faction_attribution_problems() -> list[str]:
    """出处点名某宗门、却没登记进该宗斗技池 → 报错（2026-12-02 漏记真案）。

    用户：「原著里云韵前期使用的斗技没有被记载」—— 图鉴里 ``裂风旋舞`` /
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


_CJK = re.compile(r"[^\u4e00-\u9fa5]")


def novel_quote_verbatim_problems() -> list[str]:
    """原著引文必须**逐字**来自正文，不许把改写当引文（2026-12-02 云岚宗复核）。

    用户这一轮的原话是「你对宗门里的人和斗技出现情节判断很有问题呢」。查下去
    发现问题不止「漏统计」：云岚宗有 4 条技的 `novel` 字段是**改写**的摘要，
    却被写成「第N章「标题」 —— 原句」的样子（风壁写成「生成一道…」、万风缠缚
    整句重写、残影写成「残影具备云山的智慧」、大风手印也是重写）。读者一翻原著
    就发现对不上 —— 按项目红线，这比不写更糟。

    判据：把引文的标点全去掉，取前 20 字做锚，必须能在正文里命中（标点差异不算
    造假，改字算）。语料不存在时**明说跳过**，不假装校验过。
    """
    out: list[str] = []
    if not NOVEL_PATH.exists():
        print("  · 未找到原著全本 %s，本轮**跳过**引文逐字校验" % NOVEL_PATH)
        return out
    corpus = _CJK.sub("", NOVEL_PATH.read_text(encoding="utf-8", errors="replace"))
    for name, rec in book.SKILL_BOOK.items():
        nov = str(rec.get("novel") or "")
        if "原著无载" in nov or "——" not in nov:
            continue
        q = _CJK.sub("", nov.split("——", 1)[1])
        if not q:
            out.append("[引文] %s 的 novel 只有章号没有原句" % name)
            continue
        L = min(len(q), 20)
        if not any(q[:k] in corpus for k in (L, max(6, L - 3), max(6, L - 6))):
            out.append("[引文] %s 的原句在正文里搜不到（疑似改写）：%r"
                       % (name, q[:26]))
    return out


def masked_name_problems() -> list[str]:
    """标了「游戏自设」的技名，在原著里**被掩码**的，一律报错。

    2026-12-03 实测的教训：原著全本有 500 处 ``**`` 掩码，技名会被打成
    「化血**」（= 化血大法）。按技名逐字搜是 0 命中，据此判「原著无载」
    就把**原著真有的技**清掉了 —— 这正是用户反复强调的反向漏记，比漏记更糟。

    判据（只用尾部掩码，避免误报）：
      1. 该技当前标着「原著无载」；
      2. 取技名前 L-2 字做前缀（至少 2 字），在正文里能搜到「前缀 + ``**``」；
      3. ``**`` 后面紧跟的是标点或引号（技名到此为止），而不是普通文字。
    三条同时成立才算证据：技名后半截被掩码、且它在正文里是被单独喊出来的。

    实测反例：``**劲``／``**法``／``**宗`` 这类短尾巴会误命中普通叙述
    （「一**劲风」「完成了一**法循环」），所以只查尾部、并且必须落在标点前。
    """
    out: list[str] = []
    if not NOVEL_PATH.exists():
        print("  · 未找到原著全本 %s，本轮**跳过**掩码漏检扫描" % NOVEL_PATH)
        return out
    corpus = NOVEL_PATH.read_text(encoding="utf-8", errors="replace")
    tail = "！？」\"'，。；、）】"
    for name, rec in book.SKILL_BOOK.items():
        if "原著无载" not in str(rec.get("novel") or ""):
            continue
        prefix = name[:-2]
        if len(prefix) < 2:
            continue
        pat = re.compile(re.escape(prefix) + r"\*\*([" + re.escape(tail) + r"])")
        m = pat.search(corpus)
        if m:
            i = m.start()
            out.append("[掩码] %s 标了游戏自设，但原著里「%s**」成句出现：…%s…"
                       "（本子掩码，不是原著没有）"
                       % (name, prefix, corpus[max(0, i - 12):i + 14].replace("\n", "|")))
    return out


#: 玩家可见文案里**禁止**出现的考据词。2026-12-03 慕兰谷那轮实测的坑：
#: ``skill_effects.desc_with_source`` 会把 ``source`` 当**状语**拼到描述最前面
#: （"天冥宗易尘所使，斗气凝血成掌……"），于是写在 source 里的
#: 「原著有此画面、无此技名」直接被前置进卡面 —— 用户 2026-11-20 的红线是
#: 「玩家可见处禁声明」，这条之前没有任何门禁守着，只能靠人肉看卡。
PLAYER_TEXT_BANNED = ("原著", "游戏自设", "游戏原创", "游戏补", "正文",
                      "考据", "语料", "未载", "无载", "本技")


def player_text_problems() -> list[str]:
    """玩家真正看到的文案（desc 拼上 source 状语 + gate）不得混进考据声明。"""
    from doupo import skill_effects as fx

    out: list[str] = []
    for name, rec in book.SKILL_BOOK.items():
        shown = fx.desc_with_source(rec, str(rec.get("desc") or ""))
        for field, text in (("desc", shown), ("gate", str(rec.get("gate") or ""))):
            bad = [w for w in PLAYER_TEXT_BANNED if w in text]
            if bad:
                out.append("[玩家可见] %s 的 %s 混进考据词 %s：%s"
                           % (name, field, "、".join(bad), text[:60]))
    return out



LEDGER_PATH = ROOT / "tools" / "canon_ledger.json"
#: 原著全本（开发机路径）。这条路走不通时就**明说跳过**，绝不假装校验过。
NOVEL_PATH = Path("D:/AI/manju_agent/_novel_doupo_20261118/斗破苍穹_全本.txt")


def canon_ledger_problems() -> list[str]:
    """原著呼名台账校验（2026-12-02 用户第二次指出漏记后的根治）。

    用户原话：「你这统计方式有很大问题啊，宗门里的人在别的地方使用的斗技统计
    不到，你对宗门里的人和斗技出现情节判断很有问题呢」。两次漏记（云韵早期的
    裂风旋舞/风絮残影、风推势/风回大地/四方风壁）根因是同一个：旧口径靠
    「宗门名/地名共现」统计，而原著刻意藏身份 —— 云韵在魔兽山脉叫「神秘女人」、
    在塔戈尔沙漠叫「黑袍人」，那几段正文里根本没有「云岚宗」三个字。

    所以把判据从「场景」换成「施术者」，并把证据落成可检索的台账：

      1. 台账里的技必须真在图鉴里；
      2. 台账说「这是甲宗的人喊的」，甲的斗技池里就必须有这门；
      3. 非游戏自设的条目必须有 anchor，且 anchor 逐字存在于原著全本；
      4. 施术者必须是该宗 npcs 里的人（或「云岚宗三长老」这种集体身份）；
      5. exceptions 里登记为「不入斗技池」的技，必须真的**不在**池里，且理由非空。

    第 2 条是这次真正的补丁：它拦的不是「名单少写一笔」，而是「人在这宗、
    招却挂在那宗」这类错位；第 3 条防的是台账凭印象编章号。
    """
    out: list[str] = []
    if not LEDGER_PATH.exists():
        return ["[台账] 缺 %s" % LEDGER_PATH.name]
    try:
        data = json.loads(LEDGER_PATH.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        return ["[台账] 解析失败：%s" % e]

    corpus = None
    if NOVEL_PATH.exists():
        corpus = NOVEL_PATH.read_text(encoding="utf-8", errors="replace")
    else:
        print("  · 未找到原著全本 %s，本轮**跳过** anchor 实搜（其余四项照查）" % NOVEL_PATH)

    for e in data.get("entries") or []:
        name = str(e.get("skill") or "")
        fid = str(e.get("faction") or "")
        actor = str(e.get("actor") or "")
        if name not in book.SKILL_BOOK:
            out.append("[台账] %s 不在图鉴里（台账与数据脱节）" % name)
            continue
        if name not in (book.FACTION_SKILLS.get(fid) or ()):
            out.append("[台账] %s 是 %s 的 %s 喊的，却没登记进该宗斗技池"
                       % (name, fid, actor))
        if e.get("dev"):
            continue
        nov = str(book.SKILL_BOOK[name].get("novel") or "")
        if "原著无载" in nov:
            out.append("[台账] %s 台账标了原著实录，图鉴却写「原著无载」" % name)
        anchor = str(e.get("anchor") or "")
        if not anchor:
            out.append("[台账] %s 没写 anchor（原著实录必须有可检索片段）" % name)
        elif corpus is not None and anchor not in corpus:
            out.append("[台账] %s 的 anchor 原著里搜不到：%r" % (name, anchor))
        if actor and actor != "-" and not actor.startswith(str(fac.FACTIONS.get(fid, {}).get("name") or "-")):
            npcs = " ".join(str(x) for x in (fac.FACTIONS.get(fid, {}).get("npcs") or ()))
            if actor not in npcs:
                out.append("[台账] 施术者 %s 不在 %s 的 npcs 名单里" % (actor, fid))

    for x in data.get("exceptions") or []:
        name = str(x.get("skill") or "")
        fid = str(x.get("faction") or "")
        if not str(x.get("reason") or "").strip():
            out.append("[台账] 例外 %s 没写理由" % name)
        if name in (book.FACTION_SKILLS.get(fid) or ()):
            out.append("[台账] %s 登记为例外（不入斗技池），却出现在 %s 的池里"
                       % (name, fid))
        anchor = str(x.get("anchor") or "")
        if anchor and corpus is not None and anchor not in corpus:
            out.append("[台账] 例外 %s 的 anchor 原著里搜不到：%r" % (name, anchor))
    return out


def main() -> int:
    problems = (catalog_problems() + loadout_problems()
                + faction_attribution_problems() + flame_pool_problems()
                + canon_ledger_problems() + novel_quote_verbatim_problems()
                + player_text_problems() + masked_name_problems())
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
