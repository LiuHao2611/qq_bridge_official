# -*- coding: utf-8 -*-
"""斗技查看守门（2026-11-30）。

## 用户原话

「继续追加，查看斗技功能，比如查看 八极崩，就展示斗技来源描述，和斗技数值效果，
还有 0 级满级数值等等，」

## 本文件守什么

  ① ``skill_view.skill_lookup``：本名 / 手打不全（「八极」）/ 查无此技 三种都认，
     可见集 = 已领悟 ∩ 本宗池（2026-11-26「卡上有帝印决、详情说不属于本宗」的
     那对矛盾不许复活）；
  ② **满级按阶位**：黄 5 / 玄 6 / 地 7 / 天 8，八极崩（玄阶中级）必须是 6 ——
     旧口径一律 5（``config.SKILL_BY_NAME[...]["max"]``）会把 Lv6 的技卡在 5；
  ③ **阶梯完整**：Lv1 → 满级一行不落、倍率严格递增、当前级只标一个、「满」只标
     末级；「0 级到满级」在数值上就是 Lv1 起（本作无 Lv0），卡面必须写明；
  ④ **数值与战斗同源**：卡面「期望单击」必须能从 ``sk_mod.skill_mult``（战斗取招
     的真源）反推出来，不许另写一份倍率；文本详情与卡面必须是同一个数；
  ⑤ ``skill_view.clean_source`` 与 ``commands._clean_source`` **逐字一致**（两处
     各写一份就是下一对「前后矛盾」）；
  ⑥ 斗技**没有美术图**：卡面不许画头像格（拿品阶几何图充数会被当成漏图），
     且该断言有反向对照（真图物品必须能画出 icon 盒，否则断言是空跑）；
  ⑦ 三门斗技 × 明暗双主题真出图：PNG 魔数 / 宽 720 / boxes 两两不重叠 / 不出画布；
  ⑧ 接线不许被回退：手打「查看」与点「查看」按钮都必须落到 ``render_skill_detail``，
     详情卡挂 ``skill:<技名>`` 按钮族。

运行：``python tests/test_doupo_skill_detail.py`` 或 ``pytest tests/test_doupo_skill_detail.py``
"""
from __future__ import annotations

import asyncio
import io
import os
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (ROOT, os.path.join(ROOT, "src", "plugins")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

os.environ.setdefault("DOUPO_CHANCE_RATE", "0")


def _stub():
    """nonebot 桩：本文件只测纯业务/渲染，不需要真实适配器。"""
    nb = types.ModuleType("nonebot")
    nb.get_driver = lambda: types.SimpleNamespace(on_startup=lambda f: f)

    def on_regex(*a, **k):
        m = types.SimpleNamespace()
        m.handle = lambda *a, **k: (lambda f: f)
        m.finish = lambda *a, **k: None
        return m

    nb.on_regex = on_regex
    nb.on_command = on_regex
    nb.on_notice = on_regex
    nb.on_message = on_regex
    sys.modules["nonebot"] = nb
    ad = types.ModuleType("nonebot.adapters")
    ad.Event = type("Event", (), {})
    sys.modules["nonebot.adapters"] = ad
    for n in ("nonebot.adapters.onebot", "nonebot.adapters.onebot.v11"):
        sys.modules[n] = types.ModuleType(n)
    v11 = sys.modules["nonebot.adapters.onebot.v11"]
    v11.MessageEvent = ad.Event
    v11.MessageSegment = object
    v11.Message = object


_stub()

from doupo import card, commands, core, config as cfg  # noqa: E402
from doupo import skill_view as sv  # noqa: E402
from doupo import skills as sk_mod  # noqa: E402

NAME = "八极崩"
PKG = os.path.dirname(os.path.abspath(card.__file__))


# ---------------------------------------------------------------------------
# 造档 / 取模块
# ---------------------------------------------------------------------------
def _player(lv: int = 40, skills: dict | None = None):
    """一个已领悟八极崩的档（等级足以解锁玄阶技）。"""
    p = core.create_player("skill-gate", "守门", "g1")
    p["lv"] = lv
    p["learned"] = [NAME]
    p["skills"] = dict(skills if skills is not None else {NAME: 3})
    return p


def _hit(p, name: str = NAME):
    hit, lookup = sv.skill_lookup(p, name)
    return hit, lookup


def _pic():
    p = card._load_pic()
    assert p is not None, "pic 包加载失败"
    return p


def _tpl(name: str):
    pic = _pic()
    return sys.modules[pic.__name__ + ".templates." + name]


def _render(data: dict, style: str = "light"):
    """出图 + 拿真实 boxes（走生产同一条 render_sync 路径）。

    ⚠️ 主题只有 ``game`` / ``light`` 两个（``card_theme.STYLES``），且 pic 包有
    渲染缓存 —— 换主题必须 ``set_default`` + 清 ``pic_cache``，否则两次拿到同一
    张图（首版守门就这样把「双主题」跑成了同一张）。
    """
    from PIL import Image
    from doupo import card_theme
    pic = _pic()
    tpl_doupo = _tpl("doupo")
    boxes: list[tuple] = []
    old = card_theme.resolve_default()
    card_theme.set_default(style)
    try:
        pic.pic_cache.clear()
    except Exception:  # noqa: BLE001 — 老版本无该缓存属性
        pass
    tok = tpl_doupo.set_style(style)
    try:
        png = pic.render_sync("doupo_item", style, card.CARD_SKILL_NAME,
                              width=720, data=data, boxes=boxes)
    finally:
        tpl_doupo.reset_style(tok)
        card_theme.set_default(old)
    return Image.open(io.BytesIO(png)).size, boxes


def _overlaps(boxes) -> list[tuple]:
    """所有盒两两重叠对（半开区间：贴边不算）。"""
    out = []
    for i, a in enumerate(boxes):
        for b in boxes[i + 1:]:
            if a[3] <= b[1] or b[3] <= a[1] or a[4] <= b[2] or b[4] <= a[2]:
                continue
            out.append((a[0], b[0]))
    return out


def _src(rel: str) -> str:
    with open(os.path.join(PKG, rel), encoding="utf-8") as f:
        return f.read()


def _rows(data: dict, group: str) -> list[str]:
    for g in data.get("groups") or []:
        if str(g.get("name")) == group:
            return [str(r) for r in for_rows(g)]
    return []


def for_rows(g: dict) -> list:
    return [r for r in (g.get("rows") or []) if r]


# ---------------------------------------------------------------------------
# ① 查找
# ---------------------------------------------------------------------------
def test_lookup_three_ways():
    p = _player()
    hit, lookup = _hit(p)
    assert hit is not None, "八极崩查不到（可见集 %d 项）" % len(lookup)
    assert hit["name"] == NAME, hit["name"]
    assert lookup, "可见集为空"
    # 手打不全
    part, _ = _hit(p, "八极")
    assert part is not None and part["name"] == NAME, "「八极」应命中八极崩"
    # 查无此技：不许瞎猜成第一项
    none, _ = _hit(p, "子虚乌有拳")
    assert none is None, "查无此技却命中了 %s" % (none or {}).get("name")


def test_lookup_keeps_owned_across_factions():
    """2026-11-26 那对矛盾：斗技卡列着已领悟的跨宗技，详情必须认得。"""
    p = _player()
    owned = {e["name"] for e in core.equippable_entries(p)}
    _, lookup = _hit(p)
    names = {e["name"] for e in lookup}
    missing = owned - names
    assert not missing, "可见集漏掉已领悟技：%s" % sorted(missing)[:5]


# ---------------------------------------------------------------------------
# ② 满级按阶位
# ---------------------------------------------------------------------------
def test_max_by_rank():
    assert core.SKILL_MAX_BY_RANK == {"黄": 5, "玄": 6, "地": 7, "天": 8}, \
        core.SKILL_MAX_BY_RANK
    for rank, want in (("黄阶低级", 5), ("玄阶中级", 6), ("地阶高级", 7), ("天阶低级", 8)):
        assert sv.rank_max({"rank": rank}) == want, (rank, sv.rank_max({"rank": rank}))
    # 八极崩是玄阶中级 ⇒ 满级 6（旧口径一律 5 会把第 6 重吃掉）
    hit, _ = _hit(_player())
    assert sv.rank_max(hit) == 6, "八极崩（%s）满级应为 6，实测 %d" % (
        hit.get("rank"), sv.rank_max(hit))
    assert cfg.SKILL_BY_NAME[NAME]["max"] == 5, \
        "config 旧表 max 仍是 5 —— 它只能当兜底，绝不能被当满级真源"


# ---------------------------------------------------------------------------
# ③ 阶梯
# ---------------------------------------------------------------------------
def test_level_table_full_stair():
    p = _player()
    hit, _ = _hit(p)
    mx = sv.rank_max(hit)
    rows = sv.level_table(p, hit)
    assert [r["lv"] for r in rows] == list(range(1, mx + 1)), \
        "阶梯不连续：%s" % [r["lv"] for r in rows]
    # 倍率严格递增，且等于战斗真源
    mults = [r["mult"] for r in rows]
    assert mults == sorted(mults) and len(set(mults)) == len(mults), mults
    for r in rows:
        real = sk_mod.skill_mult(hit, r["lv"])
        assert abs(r["mult"] - round(real, 2)) < 1e-9, \
            "Lv%d 倍率 %s ≠ skill_mult %s" % (r["lv"], r["mult"], real)
    # 伤害随等级严格递增
    dmgs = [r["dmg"] for r in rows]
    assert dmgs == sorted(dmgs) and len(set(dmgs)) == len(dmgs), dmgs
    # 当前级只标一个、满级只标末级
    assert sum(1 for r in rows if r["cur"]) == 1, [r["cur"] for r in rows]
    assert [r["lv"] for r in rows if r["cur"]] == [3], \
        "当前级应为 Lv3（存档 skills=3）"
    assert [r["lv"] for r in rows if r["maxed"]] == [mx], \
        "「满」应只标 Lv%d" % mx


def test_level_clamped_to_max():
    """存档里等级超上限（老档/改档）不得渲出 Lv9。"""
    p = _player(skills={NAME: 99})
    hit, _ = _hit(p)
    assert sv.level_of(p, hit) == sv.rank_max(hit), sv.level_of(p, hit)
    # 0 / 负值同样钳到 1（本作没有 Lv0）
    for bad in (0, -3):
        p2 = _player(skills={NAME: bad})
        h2, _ = _hit(p2)
        assert sv.level_of(p2, h2) == 1, (bad, sv.level_of(p2, h2))


# ---------------------------------------------------------------------------
# ④ 数值与战斗同源 + 文本/卡面同一个数
# ---------------------------------------------------------------------------
def test_card_numbers_derive_from_battle_source():
    p = _player()
    hit, _ = _hit(p)
    st = core.stats(p)
    base = st["力量"] * 0.5 + st["斗气"] * 1.5
    crit = 1.0 + core.crit_rate(p) / 100.0 * 0.5
    for lv in range(1, sv.rank_max(hit) + 1):
        want = int(round(base * sk_mod.skill_mult(hit, lv) * crit))
        assert sv.dmg_at(p, hit, lv) == want, \
            "Lv%d 期望单击 %d ≠ 由 skill_mult 反推的 %d" % (
                lv, sv.dmg_at(p, hit, lv), want)
    # 卡面「满级」行必须写真实满级伤害，不许写 config 旧表算出来的数
    d = card.build_skill_detail_data(p, NAME)
    num = " ".join(_rows(d, "数值"))
    assert sv.money(sv.dmg_at(p, hit, sv.rank_max(hit))) in num, \
        "卡面没写满级期望单击：%s" % num
    stale = int(round(base * cfg.skill_dmg_mult(NAME, 5) * crit))
    if stale != sv.dmg_at(p, hit, sv.rank_max(hit)):
        assert sv.money(stale) not in num, \
            "卡面出现了 config 旧表（max=5/dmg_mult）算的 %s" % sv.money(stale)


def test_text_detail_same_numbers_as_card():
    p = _player()
    hit, _ = _hit(p)
    lv = sv.level_of(p, hit)

    class _S:
        async def get_player(self, qq):
            return p

    txt = asyncio.run(commands.cmd_skill_info(_S(), "skill-gate", NAME))
    assert ("Lv%d" % lv) in txt, "文本没标当前等级 Lv%d：%s" % (lv, txt[:60])
    assert str(sv.dmg_at(p, hit, lv)) in txt, \
        "文本伤害 %s 与卡面 %d 不同源" % (txt[:120], sv.dmg_at(p, hit, lv))
    assert sv.state_of(p, hit) in txt, \
        "文本状态串与 skill_view 不同源：%s" % txt.splitlines()[0]
    # 「0 级」不存在：任何一处都别再提 Lv0
    assert "Lv0" not in txt, "文本出现了本作不存在的 Lv0"


def test_card_declares_no_level_zero():
    """用户问的是「0 级到满级」：卡面必须自己说清学即 Lv1。"""
    d = card.build_skill_detail_data(_player(), NAME)
    step = " ".join(_rows(d, "各重威力"))
    assert "无 0 级" in step or "学即 Lv1" in step, \
        "卡面没交代「本作无 0 级」：%s" % step


# ---------------------------------------------------------------------------
# ⑤ 来源清洗两处一致
# ---------------------------------------------------------------------------
def test_clean_source_identical():
    samples = ["原著第1章[C1]", "游戏自设", "", "药尘授萧炎[S2]\t",
               "原著无载", "  [G3]萧家后山  ", "本作补白"]
    for s in samples:
        a = commands._clean_source(s)
        b = sv.clean_source(s)
        assert a == b, "clean_source 两份不一致：%r -> %r vs %r" % (s, a, b)
        assert "[" not in b and "\t" not in b, "考据标签漏进玩家视野：%r" % b


def test_source_shown_on_card():
    d = card.build_skill_detail_data(_player(), NAME)
    hit, _ = _hit(_player())
    src = sv.clean_source(hit.get("source"))
    if src:
        assert sv.clean_source(src) == src
        got = " ".join(_rows(d, "来历"))
        assert src in got, "来历段没印来源：%s" % got
    # 考据标签绝不上卡
    flat = " ".join(" ".join(_rows(d, g)) for g in ("数值", "各重威力", "效果", "施展", "来历"))
    assert "[C" not in flat and "[S" not in flat and "[G" not in flat, \
        "卡面出现考据标签：%s" % flat[:120]


# ---------------------------------------------------------------------------
# ⑥ 无美术图就不画头像格（带反向对照）
# ---------------------------------------------------------------------------
def test_no_image_means_no_icon_box():
    d = card.build_skill_detail_data(_player(), NAME)
    assert not d.get("image"), "斗技不该带 image（没有美术图）：%r" % d.get("image")
    _size, boxes = _render(d)
    icons = [b for b in boxes if b[0] == "icon"]
    assert not icons, "无图却画了头像格（拿几何图充数）：%s" % icons

    # 反向对照：真图物品必须能画出 icon 盒，否则上面的断言是空跑
    _size2, boxes2 = _render({"title": "聚气散", "subtitle": "丹药",
                              "image": "聚气散",
                              "groups": [{"name": "本效", "rows": ["修为 +500"]}],
                              "tip": "对照"})
    assert [b for b in boxes2 if b[0] == "icon"], "对照物品没画出 icon 盒，断言失效"


# ---------------------------------------------------------------------------
# ⑦ 三门 × 双主题真出图，boxes 不打架
# ---------------------------------------------------------------------------
def _three_skills():
    p = _player()
    _, lookup = _hit(p)
    picked: list[str] = []
    ranks = {"黄": None, "玄": None, "地": None, "天": None}
    for e in lookup:
        r = str(e.get("rank") or "")[:1]
        if r in ranks and ranks[r] is None and e["name"] not in picked:
            ranks[r] = e["name"]
    for nm in ranks.values():
        if nm:
            picked.append(nm)
    for e in lookup:
        if len(picked) >= 3:
            break
        if e["name"] not in picked:
            picked.append(e["name"])
    return p, picked[:3]


def test_render_three_skills_two_themes():
    p, names = _three_skills()
    assert len(names) == 3, names
    problems = []
    digests = {}
    for nm in names:
        d = card.build_skill_detail_data(p, nm)
        assert d, "%s 取不到卡数据" % nm
        # 主题只有 game / light（card_theme.STYLES）；label 用中文名，报错好认
        for style in ("game", "light"):
            (w, h), boxes = _render(d, style)
            tag = "%s/%s" % (nm, style)
            digests.setdefault(style, set()).add(hash(tuple(map(str, boxes))))
            if w != 720:
                problems.append("%s 宽 %d≠720" % (tag, w))
            if h < 300:
                problems.append("%s 高 %d 过矮" % (tag, h))
            for a, b in _overlaps(boxes):
                problems.append("%s 重叠 %s×%s" % (tag, a, b))
            for b in boxes:
                if b[1] < 0 or b[2] < 0 or b[3] > w or b[4] > h:
                    problems.append("%s 出画布 %s" % (tag, b[0]))
            # 段落名必须都在（模板登记为 g<N>_name）：段名数 == 数据里的分组数
            got = {str(b[0]) for b in boxes if str(b[0]).endswith("_name")}
            want = len([g for g in (d.get("groups") or []) if g.get("rows")])
            if len(got) != want:
                problems.append("%s 段名盒 %d 个 ≠ 分组 %d 个：%s"
                                % (tag, len(got), want, sorted(got)))
    assert not problems, "渲染问题：\n  " + "\n  ".join(problems[:12])


def test_two_themes_really_differ():
    """双主题守门的自证：两个主题必须出**不同**的图，否则上面的循环是空跑。"""
    from doupo import card_theme
    d = card.build_skill_detail_data(_player(), NAME)
    pngs = {}
    pic = _pic()
    old = card_theme.resolve_default()
    try:
        for style in card_theme.STYLES:
            card_theme.set_default(style)
            try:
                pic.pic_cache.clear()
            except Exception:  # noqa: BLE001
                pass
            pngs[style] = asyncio.run(card.render_skill_detail(_player(), NAME))
    finally:
        card_theme.set_default(old)
    assert len(pngs) == 2, sorted(pngs)
    assert pngs["game"] != pngs["light"], "两个主题出了字节相同的图（主题没生效）"
    assert d, "卡数据为空"


def test_unlearned_skill_wording():
    """没领悟的技不许写「当前 Lv1」/「修为到 Lv1 后学」——实拍抓到的假门槛。"""
    p = _player(skills={})          # 只有八极崩算已领悟，其余都在本宗池里
    _, lookup = _hit(p)
    pool_only = [e for e in lookup if not e.get("equipped")
                 and e["name"] not in {NAME}]
    cand = next((e for e in pool_only if e.get("unlocked")), None)
    assert cand is not None, "本宗池里没有「已解锁未领悟」的技，用例失效"
    d = card.build_skill_detail_data(p, cand["name"])
    assert d, "%s 取不到卡" % cand["name"]
    assert "可学（未领悟）" in d["subtitle"], d["subtitle"]
    num = " ".join(_rows(d, "数值"))
    assert "当前 Lv" not in num, "未领悟却写「当前 Lv」：%s" % num
    assert "领悟后 Lv" in num, "未领悟应写「领悟后 Lv」：%s" % num
    assert "修为到" not in d["tip"], "已解锁的技不该再给修为门槛：%s" % d["tip"]
    assert "学斗技" in d["tip"], d["tip"]
    # 未领悟不标 ▲（那不是玩家所在的位置）
    step = [r for r in _rows(d, "各重威力") if r.strip().startswith("Lv")]
    assert not any("▲" in r for r in step), "未领悟的阶梯标了当前记号：%s" % step[:2]


def test_locked_skill_shows_real_threshold():
    """真未解锁的技才给修为门槛，且数字来自 unlock 字段。"""
    p = _player(lv=1, skills={})
    _, lookup = _hit(p)
    locked = next((e for e in lookup if not e.get("unlocked")), None)
    if locked is None:
        return                      # 该玩家池子里全解锁，跳过（不伪造前提）
    d = card.build_skill_detail_data(p, locked["name"])
    assert d, "%s 取不到卡" % locked["name"]
    want = "Lv%d" % int(locked.get("unlock", 1) or 1)
    assert want in d["tip"] and "修为到" in d["tip"], \
        "未解锁技的门槛写错：%s" % d["tip"]
    assert "未解锁" in d["subtitle"], d["subtitle"]


def test_non_damage_skill_shows_multiplier_only():
    """身法/增益类不许列「期望单击」——那不是伤害，且与「不看倍率看效果」自相矛盾。

    2026-11-30 真档实拍：地阶身法「风雷动」数值段写「非直接伤害技（增益/功能），
    不看倍率看效果」，紧接着的段落却列出 214,565 这种「期望单击」。
    """
    p = _player()
    _, lookup = _hit(p)
    nd = next((e for e in lookup
               if e.get("kind") not in ("攻击", "控制", "召唤", "秘法")), None)
    assert nd is not None, "本宗池里没有非伤害技，用例失效"
    d = card.build_skill_detail_data(p, nd["name"])
    assert d, "%s 取不到卡" % nd["name"]
    names = [str(g.get("name")) for g in d["groups"]]
    assert "各重倍率" in names, "非伤害技的阶梯段名应为「各重倍率」：%s" % names
    assert "各重威力" not in names, "非伤害技还在写「各重威力」：%s" % names
    step = " ".join(_rows(d, "各重倍率"))
    assert "期望单击" not in step, "非伤害技列了期望单击：%s" % step
    # 但倍率阶梯本身要在（每重 +20% 是通用规则）
    assert "%" in step and "Lv1" in step, step
    # 反向：伤害技仍必须是「各重威力」+ 期望单击
    d2 = card.build_skill_detail_data(p, NAME)
    assert "各重威力" in [str(g.get("name")) for g in d2["groups"]]
    assert "期望单击" in " ".join(_rows(d2, "各重威力"))


def test_effect_lines_have_no_leading_dot():
    """效果行的 value 不许带 chip 分隔符「·」——线上「眩晕：·1回合」实拍抓到。"""
    # 造一个只有时长没有比例的效果（fx.effect_chips 会给出「·N回合」）
    lines = sv.effect_lines({"effects": [{"t": "stun", "d": 1}]})
    assert lines, lines
    assert "眩晕：1回合" in lines, "时长效果没规范化：%s" % lines
    assert not any("：·" in ln for ln in lines), "效果行仍有重复标点：%s" % lines
    # 带比例的 chip 不能被误伤
    pct = sv.effect_lines({"effects": [{"t": "pierce_def", "v": 0.2}]})
    assert pct and "·" not in pct[0], pct


def test_no_zero_width_glyphs():
    """卡面每一个字都必须有字形宽度 —— 零宽字符会**无声消失**。

    2026-11-30 实测：初版「当前重数」记号写的是 ``◀``，``UI.tw("◀",17,"regular")``
    返回 0（字体缺该字形），渲出来的图里标识直接不见，代码和测试却全绿。
    ``checkin.py`` 里也留过同一条坑的注释（「风格字体缺 ✓/▶ 字形…杜绝豆腐框」）。
    """
    UI = sys.modules[_pic().__name__ + ".templates.doupo_ui"]
    d = card.build_skill_detail_data(_player(), NAME)
    texts = [str(d.get("title") or ""), str(d.get("subtitle") or ""),
             str(d.get("tip") or "")]
    for g in d.get("groups") or []:
        texts.extend(str(r) for r in (g.get("rows") or []))
    bad = []
    for s in texts:
        for ch in s:
            if ch.isspace():
                continue
            if UI.tw(ch, 17, "regular") <= 0:
                bad.append((ch, s[:28]))
    assert not bad, "卡面含零宽字形（会无声消失）：%s" % bad[:6]


def test_cur_level_marker_present_and_visible():
    """「当前重数」必须真出现在阶梯里，且用的记号有字形。"""
    UI = sys.modules[_pic().__name__ + ".templates.doupo_ui"]
    d = card.build_skill_detail_data(_player(), NAME)
    step = _rows(d, "各重威力")
    marks = [r for r in step if "▲" in r]
    assert marks, "阶梯里没有当前重数记号：%s" % step[:2]
    assert UI.tw("▲", 17, "regular") > 0, "▲ 也是零宽，记号又白写了"
    # 当前重（Lv3）那一格必须带记号
    hit, _ = _hit(_player())
    lv = sv.level_of(_player(), hit)
    cell = [c for r in step for c in r.split("｜")
            if c.strip().startswith("Lv%d " % lv)]
    assert cell and any("▲" in c for c in cell), \
        "Lv%d 那格没标当前：%s" % (lv, cell)


def test_render_returns_png_bytes():
    png = asyncio.run(card.render_skill_detail(_player(), NAME))
    assert png and png[:8] == b"\x89PNG\r\n\x1a\n", (png or b"")[:8]
    # 不是斗技 → None（调用方据此走文本，绝不拿占位卡糊人）
    assert asyncio.run(card.render_skill_detail(_player(), "子虚乌有拳")) is None


# ---------------------------------------------------------------------------
# ⑧ 接线不许回退
# ---------------------------------------------------------------------------
def test_manual_command_wiring():
    src = _src("__init__.py")
    assert "sv.skill_lookup" in src, "手打「查看」没接斗技查找"
    assert "card.render_skill_detail" in src, "手打「查看」没接斗技出图"
    assert 'card_key = "skill:%s"' in src, "斗技卡没登记 skill:<技名> 卡键"
    # 出图失败必须退回「斗技详情」文本，不许退成「没找到这件东西」
    assert "commands.cmd_skill_info(store, qq, skill_name)" in src, \
        "斗技出图失败没退到 cmd_skill_info，玩家会看到「没找到这件东西」"
    # 顺序：物品 → 火焰 → 斗技（火焰命中就不该再查斗技）
    i_item = src.index("card.render_item_detail(p, name)")
    i_flame = src.index("card.render_flame_detail(p, flame_name)")
    i_skill = src.index("card.render_skill_detail(p, skill_name)")
    assert i_item < i_flame < i_skill, "「查看」三段顺序被打乱"


def test_button_wiring():
    src = _src("button_dispatch.py")
    assert "card_mod.render_skill_detail" in src, "点「查看」按钮不出斗技卡"
    assert 'send_key = "skill:%s"' in src, "点按钮没登记 skill 卡键（按钮族会挂错）"
    # 按钮路径也必须按 物品→火焰→斗技 走
    i_item = src.index("card_mod.render_item_detail(p, _nm)")
    i_flame = src.index("card_mod.render_flame_detail(p, _f)")
    i_skill = src.index("card_mod.render_skill_detail(p, _s)")
    assert i_item < i_flame < i_skill, "按钮「查看」三段顺序与手打不一致"


def test_skill_card_buttons():
    bol = sys.modules.get("doupo_buttons")
    if bol is None:
        sys.path.insert(0, os.path.join(ROOT, "src", "plugins", "qq_bridge", "channel"))
        import doupo_buttons as bol  # noqa: PLC0415
    btns = bol.buttons_for_card("skill:" + NAME)
    assert btns, "斗技详情卡零按钮"
    cmds = [b.cmd for b in btns]
    assert ("doupo:cbtn:升级 " + NAME) in cmds, cmds
    assert cmds[:1] == ["doupo:cbtn:升级 " + NAME], "「升级 <技名>」应排第一：%s" % cmds
    assert all(len(b.label) <= 10 for b in btns), [b.label for b in btns]
    assert all(not b.primary for b in btns), "按钮必须全灰"
    # 空技名不许瞎猜
    assert bol.buttons_for_card("skill:") == (), "空技名应零按钮"
    assert bol.buttons_for_card("bogus") == (), "未知卡应零按钮"


TESTS = [test_lookup_three_ways, test_lookup_keeps_owned_across_factions,
         test_max_by_rank, test_level_table_full_stair, test_level_clamped_to_max,
         test_card_numbers_derive_from_battle_source,
         test_text_detail_same_numbers_as_card,
         test_card_declares_no_level_zero, test_clean_source_identical,
         test_source_shown_on_card, test_no_image_means_no_icon_box,
         test_render_three_skills_two_themes, test_two_themes_really_differ,
         test_unlearned_skill_wording, test_locked_skill_shows_real_threshold,
         test_non_damage_skill_shows_multiplier_only,
         test_effect_lines_have_no_leading_dot,
         test_no_zero_width_glyphs, test_cur_level_marker_present_and_visible,
         test_render_returns_png_bytes,
         test_manual_command_wiring, test_button_wiring, test_skill_card_buttons]

if __name__ == "__main__":
    ok = 0
    for fn in TESTS:
        try:
            fn()
            ok += 1
            print("PASS", fn.__name__)
        except Exception as e:  # noqa: BLE001
            print("FAIL", fn.__name__, type(e).__name__, str(e)[:300])
    print("\n%d/%d passed" % (ok, len(TESTS)))
    sys.exit(0 if ok == len(TESTS) else 1)
