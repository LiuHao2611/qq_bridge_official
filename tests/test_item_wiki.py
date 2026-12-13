# -*- coding: utf-8 -*-
"""`wk` 通用物品卡守门：解析优先级 / 战甲 / 赋能 / 武器 / 掉落来源 / 渲染 / 零外呼。

直接跑（本机没装 pytest）：``python tests/test_item_wiki.py``
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import sys
import types
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

CHECKS: list[tuple[str, bool, str]] = []


def check(name, cond, detail=""):
    CHECKS.append((name, bool(cond), detail))


def _mkpkg(name, path):
    m = types.ModuleType(name)
    m.__path__ = [path]
    sys.modules[name] = m
    return m


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


BASE = os.path.join(ROOT, "src", "plugins", "qq_bridge")

_mkpkg("iwtest", BASE)
_mkpkg("iwtest.game_tools", os.path.join(BASE, "game_tools"))
_mkpkg("iwtest.pic", os.path.join(BASE, "pic"))
_mkpkg("iwtest.pic.templates", os.path.join(BASE, "pic", "templates"))
_load("iwtest.pic.fonts", os.path.join(BASE, "pic", "fonts.py"))
_load("iwtest.pic.canvas", os.path.join(BASE, "pic", "canvas.py"))
_load("iwtest.pic.theme", os.path.join(BASE, "pic", "theme.py"))
mw = _load("iwtest.game_tools.mod_wiki", os.path.join(BASE, "game_tools", "mod_wiki.py"))
iw = _load("iwtest.game_tools.item_wiki", os.path.join(BASE, "game_tools", "item_wiki.py"))
tpl = _load("iwtest.pic.templates.item_wiki",
            os.path.join(BASE, "pic", "templates", "item_wiki.py"))


def _kind(word):
    d = iw.build(word)
    return d.get("kind") if d else None


def _table(d, title):
    """按标题取块；标题带「共 N 处，列前 M」这类后缀时按前缀匹配。"""
    return next((b for b in d.get("blocks") or []
                 if str(b.get("title") or "").startswith(title)), None)


def test_01_dispatch():
    """wk 自动识别类型：MOD / 战甲 / 赋能 / 武器，不误吞。"""
    check("膛线 → MOD", _kind("膛线") == "MOD")
    check("Serration → MOD", _kind("Serration") == "MOD")
    check("Ash → 战甲（不是 MOD 占位条目）", _kind("Ash") == "战甲",
          str(iw.build("Ash", ) and iw.build("Ash").get("title")))
    check("Rhino Prime → 战甲", _kind("Rhino Prime") == "战甲")
    check("赋能·加速 → 赋能", _kind("赋能·加速") == "赋能")
    check("Arcane Acceleration → 赋能", _kind("Arcane Acceleration") == "赋能")
    check("Acceltra → 武器", _kind("Acceltra") == "武器")
    check("迅发电浆炮（中文武器名）→ 武器", _kind("迅发电浆炮") == "武器")
    check("空刃（中文武器名）→ 武器", _kind("空刃") == "武器")
    check("不存在 → None", iw.build("这个物品不存在zzz") is None)
    check("空串 → None", iw.build("") is None)


def test_02_mod_regressions():
    """玩家实测报过的两次错，通用入口也不许退回去。"""
    d = iw.build("顶天立地prime")
    check("顶天立地prime 查得到", bool(d))
    check("顶天立地prime 是 Prime 那张", bool(d) and "Prime" in d["mod"]["zh"])
    d2 = iw.build("顶天立地P")
    check("顶天立地P 也认", bool(d2) and "Prime" in d2["mod"]["zh"])
    d3 = iw.build("重锤射击")
    check("重锤射击 查得到", bool(d3))
    if d3:
        ms = d3["mod"]["missions"]
        check("重锤射击 有掉落行", bool(ms), str(ms))
        check("重锤射击 噩梦模式 A 1.01%",
              any(m["mode"] == "噩梦模式" and m["rot"] == "A"
                  and abs(m["chance"] - 1.01) < 1e-9 for m in ms), str(ms[:2]))


def test_03_warframe():
    d = iw.build("Rhino")
    check("Rhino 标题", d and d["title"] == "Rhino")
    stats = dict(d["stats"])
    check("生命 570?（官方值）", stats.get("生命") in ("570", "455", "270"), str(stats))
    for k in ("生命", "护盾", "护甲", "能量", "冲刺", "段位要求", "极性"):
        check("战甲有 %s" % k, k in stats)
    skills = _table(d, "技能") or next(
        (b for b in d["blocks"] if b.get("title") == "技能"), None)
    check("有技能块", bool(skills))
    names = [it["name"] for it in (skills or {}).get("items") or []]
    check("技能是中文名（犀牛冲锋/钢化皮肤…）", names[:2] == ["犀牛冲锋", "钢化皮肤"], str(names))
    comp = _table(d, "部件获取")
    check("有部件获取表", bool(comp))
    body = " ".join(r[1] for r in (comp or {}).get("rows") or [])
    # 2026-12-11 起：有掉落就列掉落原文，没有掉落必须给可核实途径（商店白金 /
    # 蓝图信用币 / 中性「商店·道场·入侵或活动」），**不许再出现裸的「无记录」**
    # ——那会让玩家以为这物品拿不到（用户「电男没有掉落来源？？别误导玩家」）。
    check("部件来源可核实（遗物/掉落/wiki/官网）",
          any(k in body for k in ("遗物", "掉落", "实验室", "道场", "—")),
          body[:80])
    check("建造材料没混进部件表", "Orokin Cell" not in
          " ".join(r[0] for r in (comp or {}).get("rows") or []))


def test_04_arcane():
    d = iw.build("赋能·加速")
    stats = dict(d["stats"])
    check("赋能有类型", stats.get("类型") == "战甲赋能", str(stats))
    check("赋能最高等级 5", stats.get("最高等级") == "5", str(stats))
    # 2026-12-11 起等级效果翻中文，标题为「等级效果」或「等级效果（含官方原文）」
    tab = _table(d, "等级效果")
    check("等级表 6 行", len((tab or {}).get("rows") or []) == 6)
    eff = _table(d, "获取（官方掉落表）")
    check("赋能获取表非空", bool((eff or {}).get("rows")), str((eff or {}).get("rows"))[:80])
    check("获取行有类型/来源/几率",
          all(len(r) == 4 and r[0] in ("敌人", "节点", "活动") for r in eff["rows"]))
    full = next((b for b in d["blocks"] if b.get("title") == "满级效果"), None)
    check("满级效果是中文", bool(full) and "射速" in str(full.get("body")), str(full))


def test_05_weapon():
    d = iw.build("Acceltra")
    check("Acceltra 中文名 迅发电浆炮", d["title"] == "迅发电浆炮", d["title"])
    stats = dict(d["stats"])
    check("总伤害 70", stats.get("伤害") == "70", str(stats))
    check("段位要求 8", stats.get("段位要求") == "8")
    tab = _table(d, "伤害构成")
    rows = (tab or {}).get("rows") or []
    total = sum(float(r[1]) for r in rows)
    check("伤害分项和 ≈ 70", abs(total - 70) < 0.6, str(rows))
    check("伤害类型是中文", {r[0] for r in rows} <= {"冲击", "穿刺", "切割", "火焰", "冰冻",
                                                     "电击", "毒素", "爆炸", "辐射", "毒气",
                                                     "磁力", "病毒", "腐蚀", "虚空", "τ"},
          str(rows))
    desc = next((b for b in d["blocks"] if b.get("title") == "简介"), None)
    check("简介是中文", bool(desc) and "电浆" in str(desc.get("body")), str(desc)[:80])


def test_06_sources_are_real():
    """来源只能是官方掉落表里真有记录的条目，不许编。"""
    d = iw.build("赋能·加速")
    eff = _table(d, "获取（官方掉落表）")
    entry = next(a for a in iw._arcanes() if a.get("name") == "Arcane Acceleration")
    want = {round(float(x["chance"]) * 100, 2) for x in entry.get("drops") or []}
    got = {round(float(r[3].rstrip("%")), 2) for r in eff["rows"]}
    check("获取几率来自 drops[]", got <= want, "%s ⊄ %s" % (sorted(got), sorted(want)))


def test_07_render():
    """渲染不炸，且高度 = 内容底 + 页脚区（页脚不压字）。"""
    for w in ("Rhino", "赋能·加速", "Acceltra"):
        d = iw.build(w)
        boxes: list = []
        c = tpl.build(None, data=d, boxes=boxes)
        check("渲染 %s" % w, c.img.size[0] == 760 and c.img.size[1] > 400, str(c.img.size))
        foot = [b for b in boxes if b[0] == "footer"]
        body = [b for b in boxes if b[0] != "footer"]
        check("%s 页脚不压字" % w, bool(foot) and max(b[4] for b in body) <= foot[0][2] - 6)


def test_07b_relic():
    """遗物：纪元 / 入库状态 / 六件奖励 / 官方掉落地点，全部来自真数据。"""
    d = iw.build("Axi A1")
    check("Axi A1 → 遗物", d and d["kind"] == "遗物")
    check("中文纪元也能查（后纪 A1）", (iw.build("后纪 A1") or {}).get("title") == "后纪 A1")
    check("带 Relic 后缀也认", (iw.build("Axi A1 Relic") or {}).get("title") == "后纪 A1")
    stats = dict(d["stats"])
    check("纪元=后纪", stats.get("纪元") == "后纪")
    check("Axi A1 已入库", stats.get("状态") == "已入库")
    tab = _table(d, "奖励（官方未精炼概率）")
    check("奖励 6 件", len((tab or {}).get("rows") or []) == 6, str(tab))
    rows = {r[1]: float(r[2].rstrip("%")) for r in (tab or {}).get("rows") or []}
    check("奖励几率来自官方（侍刃 Prime 蓝图 2%）",
          abs(rows.get("侍刃 Prime 蓝图", -1) - 2.0) < 1e-9, str(rows))
    src = _table(d, "掉落地点（官方掉落表）")
    check("入库遗物允许没有掉落地点", bool(src), str(src))
    check("入库遗物地点为空", not (src or {}).get("rows"))

    d2 = iw.build("Lith Q3")
    check("Lith Q3 可获取", dict(d2["stats"]).get("状态") == "可获取")
    src2 = _table(d2, "掉落地点（官方掉落表）")
    check("Lith Q3 有掉落地点", len((src2 or {}).get("rows") or []) > 0)
    check("Lith Q3 地点行有轮次/几率",
          all(len(r) == 4 and r[0] in ("敌人", "节点", "活动") for r in src2["rows"]))


def test_07c_special():
    """特殊物品：材料 / 消耗品 / 现金匣，来源必须是官方掉落表里真有的条目。"""
    d = iw.build("Orokin Cell")
    check("Orokin Cell → 特殊物品", d and d["kind"] == "特殊物品")
    src = _table(d, "来源")
    check("有来源表", bool((src or {}).get("rows")))
    idx = iw._drop_index()
    official = idx.get("Orokin Cell") or []
    node_names = set()
    for place, _r, _c in official:
        if "/" in place:
            node_names.add(iw.mw._norm(place.split("/")[1].split(" (")[0].split(",")[0]))
    shown = [r for r in src["rows"] if r[0] == "节点"]
    check("来源条数不超过官方条目数", len(src["rows"]) <= len(official))
    check("节点来源都来自官方表", all(
        iw.mw._norm(r[1].split("，")[0]) in node_names for r in shown), str(shown[:2]))
    enemy = _table(d, "敌人掉落（官方掉落表）")
    check("有敌人掉落表", bool((enemy or {}).get("rows")))
    check("Forma 也查得到", (iw.build("Forma") or {}).get("kind") == "特殊物品")
    check("现金匣也查得到", (iw.build("2,000 Credits Cache") or {}).get("kind") == "特殊物品")


def test_07d_icon_ref():
    """每种卡都要给出官方图引用（DE uniqueName 是全量源，手机实测 200）。"""
    for q, want_un in (("膛线", True), ("Rhino", True), ("Acceltra", True),
                       ("赋能·加速", True), ("Axi A1", True)):
        d = iw.build(q)
        ref = iw.icon_ref(d)
        check("%s 有图标引用" % q, bool(ref.get("image") or ref.get("en")), str(ref))
        if want_un:
            check("%s 有 DE uniqueName" % q, bool(ref.get("un")), str(ref))
    d = iw.build("膛线")
    check("MOD 走 image_name/unique_name",
          bool(d["mod"].get("image_name")) and bool(d["mod"].get("unique_name")))


def test_07e_alias():
    """社区外号：``wk 猴子`` 必须出战甲 Wukong（与 ``warframe`` 模块同一份 aliases.json）。"""
    cases = (("猴子", "战甲", "Wukong"), ("齐天大圣", "战甲", "Wukong"),
             ("悟空", "战甲", "Wukong"), ("轮椅", "战甲", "Ash"),
             ("阿屎", "战甲", "Ash"), ("土甲", "战甲", "Atlas"),
             ("龙甲", "战甲", "Chroma"), ("猴子p", "战甲", "Wukong Prime"),
             ("托里德", "武器", "托里德"), ("月神", "武器", "月神 Prime"),
             ("赤毒沙皇", "武器", "赤毒·沙皇"))
    for q, kind, title in cases:
        d = iw.build(q)
        check("别名 %s → %s" % (q, kind), d and d["kind"] == kind, str((d or {}).get("kind")))
        check("别名 %s → %s" % (q, title), d and title in str(d.get("title") or ""),
              str((d or {}).get("title")))
    # 别名表就是 warframe 那份，别自己另存一套说法
    amap = iw._alias_map()
    check("别名表非空", len(amap) >= 200, "条数=%d" % len(amap))
    check("别名不改精确名", (iw.build("Ash") or {}).get("title") == "Ash")
    check("别名不抢 MOD", (iw.build("膛线") or {}).get("kind") == "MOD")
    check("别名不认得就返回空", iw._alias("这显然不是外号") is None)


def test_07g_sep_and_zhname():
    """带间隔点的官方中文名 / 名字表漏收的中文名 / 「结尾 P = Prime」都要认。

    2026-12-11 用户实测 ``wk 终极螺钉拐刃`` 无响应：官方名是「终极·螺钉拐刃」，
    归一化时那个 ``·`` 没去掉，整条查不到。
    """
    for q, want in (("终极螺钉拐刃", "终极·螺钉拐刃"), ("终极·螺钉拐刃", "终极·螺钉拐刃"),
                    ("圣洁执法者", "圣洁·执法者"), ("圣洁·执法者", "圣洁·执法者")):
        d = iw.build(q)
        check("%s → %s" % (q, want), d and d["kind"] == "武器" and d["title"] == want,
              str(((d or {}).get("kind"), (d or {}).get("title"))))
    # Bronco 的 uniqueName 末段是 HandShotGun，DE 语言表 key 却叫 HandCannonName ——
    # 名字表推不出来，只能靠 zh_names.json 反查
    d = iw.build("野马")
    check("野马 → 副武器 Bronco", d and d["kind"] == "武器" and d["title"] == "野马",
          str(((d or {}).get("kind"), (d or {}).get("title"))))
    check("野马p → 野马 Prime", (iw.build("野马p") or {}).get("title") == "野马 Prime")
    check("wukongp → Wukong Prime", (iw.build("wukongp") or {}).get("title") == "Wukong Prime")
    check("去间隔点后仍认赋能", (iw.build("赋能加速") or {}).get("title") == "赋能·加速")


def test_07f_disposition():
    """紫卡倾向只能是现行统一口径 1.2，不能把快照里作废的 1~5 星级端上桌。"""
    check("item_wiki 口径 = 1.2", abs(iw.RIVEN_DISPOSITION - 1.2) < 1e-9)
    # 与单一真源（warframe.py）读源码比对：不 import 它，避免把 worldstate 依赖拖进测试
    import re as _re
    src = open(os.path.join(BASE, "game_tools", "warframe.py"), encoding="utf-8").read()
    m = _re.search(r"^RIVEN_DISPOSITION\s*=\s*([0-9.]+)", src, _re.M)
    check("warframe.py 有口径常量", bool(m), src[:0])
    if m:
        check("两边口径一致", abs(float(m.group(1)) - iw.RIVEN_DISPOSITION) < 1e-9,
              m.group(1))
    d = iw.build("Torid")   # 快照里 disposition=4（星级），卡面不许出现 4
    stats = dict(d.get("stats") or [])
    check("卡面倾向 = 1.2", stats.get("紫卡倾向") == "1.2", str(stats.get("紫卡倾向")))


def test_07h_send_icon_import():
    """发送侧取图那行 import 必须指向真位置。

    2026-12-11 踩过：写成 ``from .. import weapon_icons``（该模块在 pic 包里），
    每次 ImportError 被 except 吞掉 → 所有卡都没图，日志只留一行 info。
    """
    src = open(os.path.join(BASE, "game_tools", "__init__.py"), encoding="utf-8").read()
    check("发送侧用 from ..pic import weapon_icons", "from ..pic import weapon_icons" in src)
    check("不再写成顶层 import", "from .. import weapon_icons as _icons" not in src)
    check("weapon_icons 真在 pic 包里",
          os.path.exists(os.path.join(BASE, "pic", "weapon_icons.py")))
    icons = _load("iwtest.pic.weapon_icons", os.path.join(BASE, "pic", "weapon_icons.py"))
    check("ensure_icon 存在", hasattr(icons, "ensure_icon"))
    check("icon_cache_path 存在", hasattr(icons, "icon_cache_path"))
    # 2026-12-12「wk 缺图」真正的根因：取图判定漏了 uniqueName，导致资源卡
    # （image/en 都为 None、只有 un）永远不下载；回读缓存也没传 un，下载成功
    # 也找不回来。这行断言锁住两处，防止以后再退化成「官方有图却不出图」。
    check("取图判定含 uniqueName", 'ref.get("image") or ref.get("en") or ref.get("un")' in src)
    check("回读缓存含 uniqueName",
          'icon_cache_path(ref.get("image"), ref.get("en"),\n'
          '                                           unique_name=ref.get("un"))' in src)
    check("缓存名推导单一入口", hasattr(icons, "_resolve_cache_name"))
    un = "/Lotus/Types/Gameplay/Duviri/Resource/DuviriPlantItemF"
    check("uniqueName 末段缓存名一致",
          icons._resolve_cache_name(None, None, un) == "DuviriPlantItemF.png",
          str(icons._resolve_cache_name(None, None, un)))


def test_08_text_fallback():
    d = iw.build("Rhino")
    t = iw.text_dump(d)
    check("兜底有标题", "Rhino" in t)
    check("兜底有技能", "技能" in t)
    t2 = iw.text_dump(None)
    check("查不到也说话", "没找到" in t2)


def test_09_offline_only():
    src = open(os.path.join(BASE, "game_tools", "item_wiki.py"), encoding="utf-8").read()
    for bad in ("import httpx", "import requests", "urllib.request", "aiohttp"):
        check("无网络依赖:%s" % bad, bad not in src)
    check("有本地数据根", "warframe_items" in src)


def test_10_zh_sources():
    """中文来源：官方掉落表的英文地点 / 敌人 / 部件 / 精炼翻成官方中文（2026-12-11）。"""
    # 通用官方语言表查询：地名、敌人、部件、精炼均由 DE dict.zh.json / 白名单翻出
    check("zh_text 地点 Cetus→希图斯", mw.zh_text("Cetus") == "希图斯")
    check("zh_text 节点 Fossa→福萨", mw.zh_text("Fossa") == "福萨")
    check("zh_text 敌人 Demolisher Juggernaut→爆破型巨兽",
          mw.zh_text("Demolisher Juggernaut") == "爆破型巨兽")
    check("zh_text 部件 FuraxWraithLeftGauntlet→中文",
          "左拳套" in mw.zh_text("FuraxWraithLeftGauntlet"))
    check("zh_text 精炼 Radiant→璀璨", mw.zh_text("Radiant") == "璀璨")
    check("zh_text 查不到保留英文（不硬译）",
          mw.zh_text("Demolisher Thrasher") == "Demolisher Thrasher")

    # 武器部件表：翻成中文且剥掉武器名前缀（88px 列放不下完整译名）
    d = iw.build("弗拉克斯·亡魂")
    tab = _table(d, "部件获取")
    rows = tab["rows"] if tab else []
    check("部件中文且无武器名前缀",
          any(r[0] == "左拳套" for r in rows), str(rows[:3]))
    check("部件来源地点中文",
          any("希图斯，地球" in r[1] for r in rows), str(rows[:3]))

    # Rhino 卡的节点来源：Fossa→福萨
    d2 = iw.build("Rhino")
    t2 = _table(d2, "部件获取")
    check("Rhino 来源 Fossa→福萨",
          any("福萨，金星" in r[1] for r in (t2["rows"] if t2 else [])),
          str((t2 or {}).get("rows")))

    # 遗物掉落来源：Axi A10 Relic (Radiant) → 后纪 A10 遗物（璀璨）
    check("遗物来源中文",
          iw._relic_label("Axi A10 Relic (Radiant)") == "后纪 A10 遗物（璀璨）",
          iw._relic_label("Axi A10 Relic (Radiant)"))
    check("非遗物地点原样返回", iw._relic_label("Earth/Cetus") == "Earth/Cetus")


def test_11_zh_inverted_name():
    """中文倒装名：玩家打「亡魂弗拉克斯」= 官方「弗拉克斯·亡魂」（2026-12-11）。"""
    d = iw.build("亡魂弗拉克斯")
    check("倒装名出卡", bool(d))
    check("倒装名归一到官方译名", (d or {}).get("title") == "弗拉克斯·亡魂")
    check("正装名仍可查", (iw.build("弗拉克斯·亡魂") or {}).get("title") == "弗拉克斯·亡魂")
    check("倒装不误伤聊天", iw.build("亡魂") is None)
    check("倒装后缀只登记明确的词",
          "亡魂" in iw._CN_SUFFIX_WORDS and "双枪" not in iw._CN_SUFFIX_WORDS)


def test_12_act_source_zh():
    """任务/活动类来源英译中（2026-12-11 Atlas 牢大卡来源全英文）。"""
    # 官方确认的任务名/NPC（dict.zh.json: GolemQuestTitle=Jordas 枢律、
    # CephalonSimarisGlyphName=中枢 Simaris、GolemAssassinateKey=Jordas 魔像 刺杀）
    check("act_zh NPC+任务",
          mw.act_zh("Cephalon Simaris, Complete The Jordas Precept")
          == "中枢 Simaris, 完成《Jordas 枢律》")
    check("act_zh Boss+模式",
          mw.act_zh("Jordas Golem Assassinate") == "Jordas 魔像 刺杀")
    check("act_zh 查不到的保留英文（不硬译）",
          "Hidden Messages" in mw.act_zh("Cephalon Simaris, Complete Hidden Messages"))
    # Atlas 卡部件来源必须为中文（用户实际看到的卡）
    d = iw.build("牢大")
    tab = _table(d, "部件获取")
    rows = tab["rows"] if tab else []
    check("Atlas 来源是中枢 Simaris+Jordas 枢律",
          any("中枢 Simaris" in r[1] and "Jordas 枢律" in r[1] for r in rows),
          str(rows[:2]))
    check("Atlas 机体来源是 Jordas 魔像 刺杀",
          any("Jordas 魔像 刺杀" in r[1] for r in rows), str(rows[:4]))


def test_13_arcane_source_and_icon():
    """赋能卡来源中文 + 通用投影占位图不冒充真图标（2026-12-11 赋能辐照）。"""
    d = iw.build("赋能辐照")
    # 来源：Temporal Archimedea 三条奖励档 = 深层科研（conquest_zh.json 官方表）
    tab = _table(d, "获取（官方掉落表）")
    rows = tab["rows"] if tab else []
    check("赋能来源是时光科研（Temporal，非 Deep）",
          any("时光科研" in r[1] for r in rows), str(rows[:3]))
    check("赋能来源无纯英文奖励档",
          not any("Arcane Rewards" in r[1] or "Silver Rewards" in r[1]
                  for r in rows), str(rows[:3]))
    # 🚨 Temporal≠Deep：灰机 wiki 辐照赋能页写的是「时光科研」奖励，深层科研是 Deep。
    check("act_zh Temporal=时光科研",
          mw.act_zh("Temporal Archimedea Arcane Rewards") == "时光科研·赋能奖励"
          and mw.act_zh("Temporal Archimedea Gold Rewards") == "时光科研·黄金奖励")
    check("act_zh Deep=深层科研",
          mw.act_zh("Deep Archimedea Arcane") == "深层科研·赋能"
          and mw.act_zh("Deep Archimedea Gold Rewards") == "深层科研·黄金奖励")
    check("act_zh Netracell=英择谛衰教室宝匣",
          mw.act_zh("Entrati Netracell Coffer (Level 0 - 100)")
          == "英择谛衰教室宝匣（等级 0-100）",
          mw.act_zh("Entrati Netracell Coffer (Level 0 - 100)"))
    # 图标：**DE 的 ArcaneProjectionXX 是各赋能真实的官方图标**（2026-12-11 与灰机
    # wiki 逐像素比对：加速/辐照 mask 一致率 100%），不是通用占位图 —— 早期
    # 「占位图」判断是错的，绝不能再加「跳过赋能图标」的拦截（否则赋能卡全无图）。
    # 这里守护反面：源码里不得出现跳过赋能图标的逻辑。
    src = open(os.path.join(BASE, "game_tools", "__init__.py"), encoding="utf-8").read()
    check("不得跳过赋能图标（ArcaneProjection 是真图标）",
          "gt_wiki_icon_skip_arcane_placeholder" not in src)
    check("赋能名字官方确认", (d or {}).get("title") == "赋能·辐照")
    check("赋能图标引用存在（imageName+uniqueName）",
          bool((d or {}).get("icon", {}).get("image"))
          and bool((d or {}).get("icon", {}).get("un")))
    # 不同赋能必须是不同的图标文件 / 不同 DE uniqueName（防「全拿同一张」的错配）。
    a = iw.build("赋能辐照") or {}
    b = iw.build("赋能加速") or {}
    ia, ib = (a.get("icon") or {}), (b.get("icon") or {})
    check("辐照与加速图标文件不同", ia.get("image") != ib.get("image"),
          "%s vs %s" % (ia.get("image"), ib.get("image")))
    check("辐照与加速 uniqueName 不同", ia.get("un") != ib.get("un"))

    # 稀有度底板：赋能真图标 = 底板 + 符文两层（wiki 信息框就这么显示）。
    # 缺底板时卡片只有纯符文，和 wiki 视觉完全不同（用户「图片拿错了」根因）。
    check("辐照底板=传说", (a.get("plate") or "").endswith("ArcaneLegendary.png"),
          str(a.get("plate")))
    check("加速底板=罕见", (b.get("plate") or "").endswith("ArcaneUncommon.png"),
          str(b.get("plate")))
    check("神盾底板=稀有",
          ((iw.build("赋能神盾") or {}).get("plate") or "").endswith("ArcaneRare.png"))
    check("底板文件真实存在", bool(a.get("plate")) and os.path.isfile(a["plate"]),
          str(a.get("plate")))
    # 四档底板必须齐全（缺一档会让该档赋能退回纯符文）
    for tier in ("Common", "Uncommon", "Rare", "Legendary"):
        # 底板放下 src 源码目录（不是 data/：生产数据目录部署闸门硬禁推送）
        p = os.path.join(BASE, "game_tools", "arcane_plates",
                         "Arcane%s.png" % tier)
        check("底板资产存在:%s" % tier, os.path.isfile(p), p)
    # 渲染层必须做「底板+符文」合成（源码契约，防只画符文的老行为回退）
    src2 = open(os.path.join(BASE, "game_tools", "__init__.py"), encoding="utf-8").read()
    check("渲染层有底板合成逻辑",
          'payload.get("plate")' in src2 and "alpha_composite" in src2)
    # 🚨 合成规格必须照抄官方 Module:ArcaneInfobox，不能自己拍尺寸：
    #   容器 512×328；底板 512px top:-41；符文 330px left=91 top:-20。
    check("合成画布=512×328（官方容器）", iw._ARCANE_CANVAS == (512, 328),
          str(iw._ARCANE_CANVAS))
    check("图标宽高比=512/328", abs(iw._ARCANE_ICON_ASPECT - 512 / 328) < 1e-9)
    check("赋能数据带 icon_aspect", abs(float((d or {}).get("icon_aspect") or 0)
                                        - 512 / 328) < 1e-9)
    check("合成用官方偏移(-41 / 330 / 91 / -20)",
          "base.crop((0, 41" in src2 and "(330, 330)" in src2 and "(91, 0)" in src2)

    # 模板图标盒按 aspect 自适应：横图不能塞进正方形（用户「大小和位置跟官网不一样」）。
    # _layout 与 build 两套函数必须同源取尺寸（曾各算一份 → build 里 NameError 被吞）。
    sys.path.insert(0, os.path.join(BASE, "pic", "templates"))
    tpl_mod = sys.modules.get("iwtest.pic.templates.item_wiki")
    if tpl_mod is not None:
        check("模板有 _icon_size 自适应", hasattr(tpl_mod, "_icon_size"))
        w_sq, h_sq = tpl_mod._icon_size({})            # 无 aspect → 方形
        check("方形物品图标盒仍为正方形", w_sq == h_sq == tpl_mod.ICON,
              "%dx%d" % (w_sq, h_sq))
        w_ar, h_ar = tpl_mod._icon_size({"icon_aspect": 512 / 328})
        check("赋能图标盒为横向", w_ar > h_ar, "%dx%d" % (w_ar, h_ar))
        check("赋能图标盒比例≈512:328",
              abs(w_ar / h_ar - 512 / 328) < 0.05, "%dx%d" % (w_ar, h_ar))
        tsrc = open(os.path.join(BASE, "pic", "templates", "item_wiki.py"),
                    encoding="utf-8").read()
        check("build 用 _icon_size 取尺寸（不各自算）",
              tsrc.count("_icon_size(") >= 3)


def test_14_alias_p_suffix_and_arcane_prefix():
    """外号+p、不带「赋能」二字的中文赋能名（2026-12-11 用户反馈两例查不到）。"""
    # `牢大p`：外号「牢大」=Atlas，旧代码拼「牢大prime」永远查不到，必须先翻外号再加 Prime
    d = iw.build("牢大p")
    check("外号+p 能识别", bool(d), str(d and d.get("title")))
    check("外号+p 归一到 Prime",
          (d or {}).get("title") == "Atlas Prime", str(d and d.get("title")))
    check("外号本体仍可查", (iw.build("牢大") or {}).get("title") == "Atlas")
    # 武器同款：野马p / Wukongp 既有行为不能被破坏
    check("野马p=野马 Prime", (iw.build("野马p") or {}).get("title") == "野马 Prime")
    check("Wukongp=Wukong Prime",
          (iw.build("Wukongp") or {}).get("title") == "Wukong Prime")

    # `近战刃影`：官方中文名「近战·刃影」，旧代码只认 startswith("赋能") → 永远查不到
    m = iw.build("近战刃影")
    check("近战刃影 能识别", bool(m), str(m and m.get("title")))
    check("近战刃影 归一到官方名",
          (m or {}).get("title") == "近战·刃影", str(m and m.get("title")))
    check("近战刃影 是赋能", (m or {}).get("kind") == "赋能")
    # 其他前缀类中文赋能名必须同样能查（主要/次要/魔导/神威）
    for w, want in (("主要无情", "主要·无情"), ("魔导封锁", "魔导·封锁")):
        got = (iw.build(w) or {}).get("title")
        check("中文赋能名可查:%s" % w, got == want, str(got))
    # 裸词歧义仍不被赋能兜底（「加速」应仍走 MOD，而不是赋能·加速）
    bare = iw.build("加速")
    check("裸「加速」仍走 MOD（未被赋能误吞）",
          (bare or {}).get("kind") == "MOD", str((bare or {}).get("kind")))


def test_15_zh_effects_coverage():
    """赋能等级效果中文覆盖率（2026-12-11 用户「效果描述还是纯英文」）。

    官方中文来源有三层：① `/{末段}Desc` 模板；② `arcane_full['max']` 中文满级句
    按单位换数；③ 都没有就保留英文。这里锁住整体覆盖率，防止将来退化。
    """
    import re as _re
    full = iw._arcane_full()
    total = zh = 0
    leftovers = []
    for a in iw._arcanes():
        name = str(a.get("name") or "")
        f = full.get(name.lower()) or {}
        rows = iw._arcane_effects_zh(a.get("levelStats") or [], f,
                                     str(a.get("uniqueName") or ""))
        if not rows:
            continue
        total += 1
        if all(_re.search(r"[一-鿿]", r[1]) for r in rows):
            zh += 1
        elif len(leftovers) < 6:
            leftovers.append(name)
    check("有等级表的赋能都被处理", total > 100, str(total))
    check("等级效果中文覆盖率 ≥95%%", zh / max(total, 1) >= 0.95,
          "%d/%d 未翻：%s" % (zh, total, leftovers))
    # 数值绝不能错位：充沛 L0 必须是「15 米内 … 25 能量」（不是 25 米/15 能量）
    d = iw.build("赋能充沛")
    tab = _table(d, "等级效果")
    row0 = (tab or {}).get("rows", [["", ""]])[0][1]
    check("充沛 L0 数值正确（15 米 + 25 能量）",
          "15 米" in row0 and "25 能量" in row0, row0)
    check("充沛 L0 不是错位的 25 米", "25 米" not in row0, row0)


def test_16_source_jump_links():
    """来源跳转按钮（2026-12-11 用户「来源能触发别的卡片就加跳转按钮」）。

    守三件事：① 该跳的跳对了；② 不该跳的绝不硬跳（编造）；③ 目标口令必须真实存在。
    """
    # 赋能辐照来源=时光科研 → 科研
    d = iw.build("赋能辐照")
    check("辐照带科研按钮", ("科研", "科研") in ((d or {}).get("links") or []),
          str((d or {}).get("links")))
    # 遗物 → 裂隙（遗物本身不是从裂隙掉，但开封只能进裂隙，属实用跳转）
    r = iw.build("Axi A1")
    check("遗物带裂隙按钮", ("裂隙", "裂隙") in ((r or {}).get("links") or []),
          str((r or {}).get("links")))
    # 赋能充沛来源只有夜灵 boss → 没有对应卡，必须零按钮（不许编）
    e = iw.build("赋能充沛")
    check("夜灵来源不硬造按钮", not ((e or {}).get("links") or []),
          str((e or {}).get("links")))
    # 普通星图节点武器 → 零按钮
    t = iw.build("托里德")
    check("普通节点不硬造按钮", not ((t or {}).get("links") or []),
          str((t or {}).get("links")))
    # 所有链接的目标口令必须是 inventory 真实口令（零编造）
    from src.plugins.qq_bridge.channel.command_inventory import get_inventory
    real = set(get_inventory().commands)
    bad = []
    for w in ("赋能辐照", "Axi A1", "膛线", "适应"):
        for label, cmd in ((iw.build(w) or {}).get("links") or []):
            if cmd not in real:
                bad.append((w, label, cmd))
    check("跳转口令全部真实存在", not bad, str(bad))
    # 多来源必须多按钮：Amar's Contempt 同时有地球/金星赏金来源
    a = iw.build("Amar's Contempt")
    lk = (a or {}).get("links") or []
    check("多来源出多按钮", len(lk) >= 2, str(lk))
    # 按钮数上限（QQ 按钮行宽有限）
    check("按钮数不超上限", all(len((iw.build(w) or {}).get("links") or []) <= 4
                              for w in ("赋能辐照", "Axi A1", "膛线", "Amar's Contempt")))


def test_17_source_link_keyboard_sentinel():
    """哨兵 → 按钮解析：真口令通过、假口令丢弃（零编造不变量）。"""
    from src.plugins.qq_bridge.channel import qq_keyboard as kb
    got = kb.buttons_for("__src_links__|科研=科研;裂隙=裂隙")
    check("哨兵解析出按钮", [b.cmd for b in got] == ["科研", "裂隙"],
          str([b.cmd for b in got]))
    fake = kb.buttons_for("__src_links__|瞎编=这个口令不存在")
    check("假口令被丢弃（零编造）", fake == (), str(fake))
    # 上限已提到 9（三类合计：来源≤4 + 物品互跳≤4 + 官网 1），正好两行
    over = kb.buttons_for("__src_links__|" + ";".join(
        "cmd:b%d=%s" % (i, c) for i, c in enumerate(
            ["裂隙", "灵化", "仲裁", "信条", "科研", "突击", "赏金", "入侵", "电波", "警报"])))
    check("超上限截断到 9 个", len(over) == 9, str(len(over)))


def test_18_item_jump_and_wiki_link():
    """卡内物品互跳（官网蓝链）+ 官网搜索跳转（2026-12-11 用户新增两类按钮）。"""
    # 遗物奖励是部件 → 跳所属整件（不是部件本身）
    r = iw.build("Axi A1")
    jumps = (r or {}).get("item_links") or []
    cmds = [c for _, c in jumps]
    check("遗物奖励跳整件武器", "wk 史提托双枪 Prime" in cmds, str(cmds))
    # 战甲部件获取 → 跳遗物卡（玩家最需要的互跳）
    a = iw.build("牢大p")
    acmds = [c for _, c in ((a or {}).get("item_links") or [])]
    check("战甲部件跳遗物", any(c.startswith("wk 中纪 ") for c in acmds), str(acmds))
    # 2026-12-12 用户口径：按钮必须带部件前缀 头/机/系/总，不能只写遗物名
    alabels = [lb for lb, _ in ((a or {}).get("item_links") or [])]
    check("P 甲按钮有头/机/系/总前缀",
          all(any(lb.startswith(x + " ") for lb in alabels)
              for x in ("头", "机", "系", "总")), str(alabels))
    # 武器同样按部件前缀（P 武器是遗物来源，普通/特殊武器有来源时也不应丢前缀）
    zw = iw.build("Zhuge Prime") or {}
    zlabels = [lb for lb, _ in (zw.get("item_links") or [])]
    check("P 武器按钮有部件前缀",
          any(lb.startswith("枪管 ") for lb in zlabels)
          and any(lb.startswith("总 ") for lb in zlabels), str(zlabels))
    # 普通/特殊武器：部件有来源也要带前缀（弗拉克斯·亡魂）
    fw = iw.build("Furax Wraith") or {}
    flabels = [lb for lb, _ in (fw.get("howto_links") or [])]
    check("特殊武器部件来源有前缀",
          any(lb.startswith("总 ") for lb in flabels)
          and any(lb.startswith("左拳套 ") for lb in flabels), str(flabels))
    # 每个互跳目标都必须真能出卡（不许死按钮）
    dead = [c for w in ("Axi A1", "牢大p")
            for _, c in ((iw.build(w) or {}).get("item_links") or [])
            if not iw.build(c[3:])]
    check("互跳目标全部可解析（无死按钮）", not dead, str(dead))
    # 遗物卡兜底图：单张遗物图下载失败也必须能落到纪元通用图
    relic = iw.build("中纪 B2") or {}
    fb = str((relic.get("icon") or {}).get("fallback") or "")
    check("遗物卡有纪元兜底图", bool(fb) and os.path.isfile(fb)
          and fb.endswith("RelicNeoD.png"), fb)
    # 官网链接：每张卡都有，且是灰机 wiki 搜索页
    for w in ("Axi A1", "托里德", "赋能辐照", "膛线"):
        u = str((iw.build(w) or {}).get("wiki_url") or "")
        check("官网链接存在:%s" % w, u.startswith("https://warframe.huijiwiki.com/"), u)
    # 哨兵能解析三类按钮
    from src.plugins.qq_bridge.channel import qq_keyboard as kb
    btns = kb.buttons_for("__src_links__|cmd:科研=科研;wk:中纪 Z7=wk 中纪 Z7;"
                          "link:官网=https://warframe.huijiwiki.com/x")
    kinds = [b.kind for b in btns]
    check("三类按钮并存", kinds == ["callback", "callback", "link"], str(kinds))
    check("官网按钮是 link 型", btns[-1].kind == "link" and btns[-1].cmd.startswith("https://"))
    # 伪造的 link（非 https）必须丢弃
    bad = kb.buttons_for("__src_links__|link:假的=http://evil.example.com")
    check("非 https 的 link 被丢弃", bad == (), str(bad))


def test_19_no_misleading_no_source():
    """「无来源」类误导表述的硬约束（2026-12-11 用户「电男没有掉落来源？别误导玩家」）。

    掉落表查不到 ≠ 物品拿不到。商店货（Volt / Amprex 等）掉落表本来就没记录，
    写「官方掉落表无记录」等于告诉玩家拿不到，属硬误导。现在必须给可核实途径。
    """
    # Volt（电男）是典型商店货：必须有白金/信用币价格，不能只说无记录
    d = iw.build("电男")
    body = ""
    for b in (d or {}).get("blocks") or []:
        if "部件获取" in str(b.get("title") or ""):
            body = " ".join(" ".join(str(c) for c in r) for r in (b.get("rows") or []))
            empty = str(b.get("empty") or "")
    # 🚨 电男=道场 Tenno 实验室（wiki 原文），**不是**商店 75 白金——
    # 那是 2026-12-11 我用 marketCost 瞎推的错误答案，被用户当场抓出。
    check("电男给出 wiki 真实入手方法（道场 Tenno 实验室）",
          "Tenno 实验室" in body or "道场" in body, body[:80])
    check("电男不再出现编造的商店白金价",
          "75 白金" not in body, body[:80])
    check("电男不再出现「掉落表无记录」类废话",
          "掉落表无记录" not in body and "无记录" not in body, body[:70])
    # 该批次的全库扫描：任何卡的获取表都不得出现裸「官方掉落表无记录」
    real_bad = []
    for w in ("电男", "Banshee", "Grendel", "Twin Vipers Wraith", "托里德", "Axi A1"):
        dd = iw.build(w)
        p = (dd or {}).get("mod") or dd or {}
        for b in (p.get("blocks") or []):
            txt = " ".join(" ".join(str(c) for c in r) for r in (b.get("rows") or []))
            if "无记录" in txt:
                real_bad.append(w)
    check("样本卡无废话表述", not real_bad, str(real_bad))
    # 空表文案也要中性（不能让人以为物品不存在）
    a = iw.build("Ekwana Ii Ruhang")
    empties = [str(b.get("empty") or "") for b in ((a or {}).get("mod") or a or {})
               .get("blocks") or [] if "部件获取" in str(b.get("title") or "")]
    # 2026-12-11 20:54 用户「不要有掉落表无记录这种词汇，纯废话」→ 查不到就留「—」
    check("空表不再写废话（留短横线）",
          all(("掉落表" not in e) and ("官网" not in e) for e in empties), str(empties))
    # 部件名不许漏英文（Barrels 曾因词表缺复数漏出）
    tw = iw.build("Twin Vipers Wraith")
    part_names = []
    for b in ((tw or {}).get("mod") or tw or {}).get("blocks") or []:
        if "部件获取" in str(b.get("title") or ""):
            part_names = [str(r[0]) for r in (b.get("rows") or [])]
    check("部件名已中文化（无 Barrels）",
          not any(n.isascii() and n[:1].isupper() for n in part_names), str(part_names))


def test_20_wiki_howto_coverage():
    """wiki 入手方法库的覆盖率与质量（2026-12-11 「检查所有物品来源」）。"""
    got = iw._wiki_howto()
    check("wiki_howto 有足够条目", len(got) >= 100, str(len(got)))
    # 不许混进"售价/制造总成本"这类非来源
    bad = [k for k, v in got.items()
           if ("总成本" in v or "价格出售" in v) and "研究" not in v and "商店" not in v]
    check("无售价残留", not bad, str(bad[:6]))
    # 不许带 wiki 列表符号
    star = [k for k, v in got.items() if "*" in v or "#" in v]
    check("无 wiki 标记残留", not star, str(star[:6]))
    # 关键物品必须覆盖到真实来源（这些是用户点过名/最容易查错的）
    for name, kw in (("Volt", ("实验室", "道场")), ("Banshee", ("道场", "实验室")),
                     ("Wukong", ("实验室", "道场")), ("Amprex", ("实验室", "研究"))):
        v = str(got.get(name, "") or "")
        check("%s 来源含 %s" % (name, kw), any(k in v for k in kw), v[:60])
    # 表里显示要截断（否则撑爆列宽）
    d = iw.build("电男")
    for b in (d or {}).get("blocks") or []:
        if "部件获取" in str(b.get("title") or ""):
            for r in (b.get("rows") or []):
                check("来源列不超长", len(str(r[1])) <= 70, str(r[1])[:80])


def test_21_howto_wiki_links():
    """入手方法正文的蓝色 wiki 链接必须能跳到对应条目页（2026-12-11 用户甩图）。"""
    lm = iw._wiki_howto_links()
    check("wiki_howto_links 有数据", len(lm) >= 20, str(len(lm)))
    volt = [list(x) for x in (lm.get("Volt") or [])]
    check("Volt 蓝链目标未丢（Conclave）", ["武形秘仪", "Conclave"] in volt, str(volt))
    check("Volt 蓝链含道场/Tenno实验室",
          ["道场", "道场"] in volt and ["Tenno实验室", "Tenno实验室"] in volt, str(volt))
    d = iw.build("Volt") or {}
    hl = d.get("howto_links") or []
    urls = [u for _lb, u in hl]
    check("Volt 卡片带武形秘仪跳转按钮",
          any(lb == "武形秘仪" and u.endswith("/wiki/Conclave") for lb, u in hl), str(hl))
    check("蓝链直达条目页而非搜索页",
          all("/wiki/" in u and "index.php?search=" not in u for u in urls), str(urls))
    check("wiki_page_url 编码正确",
          iw.wiki_page_url("Conclave") == "https://warframe.huijiwiki.com/wiki/Conclave",
          iw.wiki_page_url("Conclave"))
    # 接线：game_tools 组装必须把 howto_links 写进哨兵，且优先于其它按钮
    src = (Path(__file__).resolve().parents[1] / "src" / "plugins" / "qq_bridge"
           / "game_tools" / "__init__.py").read_text(encoding="utf-8")
    check("按钮接线含 howto_links", 'data.get("howto_links")' in src, "")
    check("正文蓝链排在来源按钮之前",
          src.index('data.get("howto_links")') < src.index('data.get("links")'), "")
    # 反证：把链接库清空后按钮必须消失（证明上面的断言不是空跑）
    old = iw._wiki_howto_links
    iw._wiki_howto_links = lambda: {}
    try:
        check("反例：链接库清空则无按钮", not (iw.build("Volt") or {}).get("howto_links"), "")
    finally:
        iw._wiki_howto_links = old


def test_22_howto_cards_and_blue_links():
    """蓝链目标能出卡就生成卡片按钮；link 按钮蓝色（2026-12-11 用户三条要求）。"""
    # 🚨 精确匹配：绝不能让 MOD 前缀兜底把类目词当成物品
    for bad in ("Melee", "Sentient", "Archwing", "Conclave"):
        check("类目词不误判成卡:%s" % bad, not iw._exact_card_name(bad),
              iw._exact_card_name(bad))
    for good in ("Lex", "雷克斯", "Axi A1"):
        check("真物品精确识别:%s" % good, bool(iw._exact_card_name(good)), "")

    d = iw.build("Aklex") or {}
    cards = d.get("howto_cards") or []
    cmds = [c for _, c in cards]
    check("正文蓝链能出卡时给 wk 按钮", any(c.startswith("wk ") for c in cmds), str(cards))
    # 出成卡的链接不该再重复挂成网页按钮
    links = [u for _lb, u in (d.get("howto_links") or [])]
    check("能出卡的不再挂网页按钮", all("Lex" not in u for u in links), str(links))
    # 全库扫一遍：不许出现「近战指引 / Sentient 猛攻 / 曲翼枪械行家」这类错卡
    wrong = []
    for name in ("Ack & Brunt", "Basmu", "Corvas", "Volt", "Aklex"):
        dd = iw.build(name) or {}
        wrong += [c for _, c in (dd.get("howto_cards") or [])
                  if any(x in c for x in ("近战指引", "Sentient 猛攻", "曲翼枪械行家"))]
    check("无 MOD 前缀误跳", not wrong, str(wrong))

    # link 按钮蓝色（RenderData.style=1），callback 仍灰
    from src.plugins.qq_bridge.channel import qq_keyboard as kb
    btns = kb.buttons_for(
        "__src_links__|cmd:科研=科研;wk:雷克斯=wk 雷克斯;"
        "link:武形秘仪=https://warframe.huijiwiki.com/wiki/Conclave")
    check("按钮解析出三类", [b.kind for b in btns] == ["callback", "callback", "link"],
          str([b.kind for b in btns]))
    check("link 按钮为蓝色 primary", all(b.primary for b in btns if b.kind == "link"),
          str([(b.label, b.primary, b.kind) for b in btns]))
    check("callback 按钮不蓝", all(not b.primary for b in btns if b.kind != "link"),
          str([(b.label, b.primary, b.kind) for b in btns]))


def test_23_howto_links_full_coverage_and_shards():
    """全分类蓝链已入库且分片不撞 200KB 闸（2026-12-11 用户「别遗漏」）。"""
    lm = iw._wiki_howto_links()
    check("全分类蓝链覆盖 ≥1900 件", len(lm) >= 1900, str(len(lm)))
    check("蓝链总数 ≥6000", sum(len(v) for v in lm.values()) >= 6000,
          str(sum(len(v) for v in lm.values())))
    # 四个分类都要有真实样例（不只 169 件掉落表为空的武器/战甲）
    for name in ("Arcane Acceleration", "Orokin Cell", "Forma", "Volt", "Aklex"):
        check("蓝链覆盖:%s" % name, bool(lm.get(name)), str((lm.get(name) or [])[:2]))
    base = Path(__file__).resolve().parents[1] / "src" / "plugins" / "qq_bridge" / "game_tools"
    sizes = []
    for i in range(iw.LINKS_SHARDS):
        p = base / ("wiki_howto_links_%d.json" % i)
        check("分片存在:%d" % i, p.exists(), str(p))
        if p.exists():
            sizes.append(p.stat().st_size)
    check("每片都低于 200KB 闸", bool(sizes) and max(sizes) < 204800, str(sizes))
    check("分片合计覆盖全部", sum(len(json.loads((base / ("wiki_howto_links_%d.json" % i))
          .read_text(encoding="utf-8"))) for i in range(iw.LINKS_SHARDS)) >= 1900, "")


def test_24_duviri_resources():
    """wk 龙旋根（2026-12-12 日志 miss）：官方语言表里的资源也要能出卡。"""
    for word in ("龙旋根", "旋龙根", "福烁草", "瑶丛"):
        d = iw.build(word)
        check("资源可查:%s" % word, bool(d) and d.get("kind") == "资源", str(d))
        check("资源官方名:%s" % word, bool(d) and bool(d.get("title")), str(d))
    d = iw.build("龙旋根") or {}
    check("描述逐字来自语言表",
          any("魇龙幼体的主食" in str(b.get("body") or "")
              for b in d.get("blocks") or []), str(d.get("blocks")))
    check("获取地点来自描述", any(k == "获取地点" and "双衍王境" in str(v)
                                for k, v in d.get("stats") or []), str(d.get("stats")))
    # 2026-12-12「wk 总是缺图片」根治：资源卡必须带真 DE uniqueName（在官方
    # 贴图映射表里能查到），不再「无图不伪造」——那等于主动放弃官方真图。
    import json
    from pathlib import Path as _Path
    de_map = json.loads((_Path(iw.__file__).parents[4] / "data" / "warframe_icons"
                         / "_de_weapon_map.json").read_text(encoding="utf-8"))
    for word in ("龙旋根", "福烁草", "瑶丛"):
        dd = iw.build(word) or {}
        icon = dd.get("icon") or {}
        check("资源带真图 un:%s" % word,
              bool(icon.get("un")) and icon["un"] in de_map, str(icon))
        check("资源未伪造 image/en:%s" % word,
              not icon.get("image") and not icon.get("en"), str(icon))
        check("资源卡带来源说明:%s" % word, bool(dd.get("footer")), str(dd.get("footer")))
        check("资源卡带跳转按钮:%s" % word,
              bool(dd.get("item_links") or dd.get("howto_links")), "")
    check("普通词不误判资源", not iw.build("不存在的资源名"), "")


def test_zh_special_item_lookup():
    """官方掉落表里的中文资源名必须能反查出对应英文条目。"""
    for word in ("氩结晶", "合金板", "龙涎石"):
        got = iw.build(word) or {}
        check("中文特殊物品可查:%s" % word,
              got.get("kind") == "特殊物品" and got.get("title")
              and not re.match(r"^\d+X", str(got.get("title") or "")),
              str((got.get("kind"), got.get("title"))))
    en = iw.build("Argon Crystal") or {}
    check("中英同条资源一致", (en.get("kind"), en.get("title")) == ("特殊物品", "氩结晶"),
          str((en.get("kind"), en.get("title"))))
    labels = [str(cell) for b in (en.get("blocks") or []) for row in (b.get("rows") or [])
              for cell in (row[1:2] if len(row) > 1 else [])]
    check("敌人中文名", any("堕落的Vor" in x for x in labels), str(labels[:6]))
    check("活动缓存中文名", any("圣焰" in x for x in labels), str(labels[:6]))
    icon_en = str(((en.get("icon") or {}).get("en") or ""))
    check("图标名去掉数量前缀", icon_en == "Argon Crystal" and not icon_en[:1].isdigit(),
          icon_en)
    poly = iw.build("聚合物束") or {}
    check("聚合物束图标走核心名",
          (poly.get("icon") or {}).get("en") == "Polymer Bundle",
          str((poly.get("icon") or {}).get("en")))
    check("同名变体不抢正式图标",
          (poly.get("icon") or {}).get("un") == "/Lotus/Types/Items/MiscItems/PolymerBundle",
          str((poly.get("icon") or {}).get("un")))
    dragon = iw.build("龙涎石") or {}
    check("新资源图标走官方 uniqueName",
          (dragon.get("icon") or {}).get("un") == "/Lotus/Types/Gameplay/Duviri/Resource/DuviriRockItem",
          str((dragon.get("icon") or {}).get("un")))


def _run_all() -> int:
    fns = sorted((v for k, v in globals().items()
                  if k.startswith("test_") and callable(v)), key=lambda f: f.__name__)
    for fn in fns:
        fn()
    ok = sum(1 for _, c, _ in CHECKS if c)
    print("[item_wiki] %d/%d pass" % (ok, len(CHECKS)))
    for name, c, detail in CHECKS:
        if not c:
            print("  FAIL:", name, detail)
    return 0 if ok == len(CHECKS) else 1


if __name__ == "__main__":
    raise SystemExit(_run_all())
