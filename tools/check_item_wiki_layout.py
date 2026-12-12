# -*- coding: utf-8 -*-
"""card-design + prove-it 门禁 —— 通用物品卡 ``item_wiki``（战甲 / 赋能 / 武器）。

跑法：

    python tools/check_item_wiki_layout.py --check --out tmp/gate
    python tools/check_item_wiki_layout.py --selftest

四道闸：

1. **版式闸**：boxes 由模板真实排版登记，溢出 / 同层重叠 / 最小间距必须为 0
   （复用 ``check_mod_wiki_layout`` 的实现，单一真源）。
2. **页脚闸**：内容底边必须在页脚之上，画布高度 = 内容底 + 页脚区。
3. **数据闸**：
   * 战甲 —— 八项基础数值齐全、技能条数与官方 ``abilities`` 一致、
     部件表只含 ``/Recipes/`` 真部件且每行都有来源文案；
   * 赋能 —— 等级行数 = 官方 ``levelStats`` 条数、最高等级 = 条数 - 1、
     获取表几率落在 (0, 100]；
   * 武器 —— 伤害构成分项之和 ≈ 官方 ``totalDamage``（±0.6 容差，游戏内取整）、
     段位要求 / 紫卡倾向齐全。
4. **反例闸**（``--selftest``）：注入重叠 boxes、溢出、篡改等级数 / 伤害和，
   证明检查器不是摆设。
"""
from __future__ import annotations

import argparse
import copy
import importlib.util
import json
import os
import sys
import types
from pathlib import Path

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)

W = 760

WORDS = ["Ash", "Rhino Prime", "赋能·加速", "赋能·神盾", "Acceltra", "Skana",
         "Kuva Bramma", "迅发电浆炮", "Axi A1", "Lith Q3", "Orokin Cell", "Forma",
         "猴子", "轮椅", "托里德", "终极螺钉拐刃", "野马", "龙旋根"]


def _load_standalone():
    base = os.path.join(_ROOT, "src", "plugins", "qq_bridge")

    def mkpkg(name, path):
        m = types.ModuleType(name)
        m.__path__ = [path]
        sys.modules[name] = m
        return m

    mkpkg("src", os.path.join(_ROOT, "src"))
    mkpkg("src.plugins", os.path.join(_ROOT, "src", "plugins"))
    mkpkg("src.plugins.qq_bridge", base)
    mkpkg("src.plugins.qq_bridge.pic", os.path.join(base, "pic"))
    mkpkg("src.plugins.qq_bridge.pic.templates", os.path.join(base, "pic", "templates"))
    mkpkg("src.plugins.qq_bridge.game_tools", os.path.join(base, "game_tools"))

    def load(name, path):
        spec = importlib.util.spec_from_file_location(name, path)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[name] = mod
        spec.loader.exec_module(mod)
        return mod

    load("src.plugins.qq_bridge.pic.fonts", os.path.join(base, "pic", "fonts.py"))
    load("src.plugins.qq_bridge.pic.canvas", os.path.join(base, "pic", "canvas.py"))
    load("src.plugins.qq_bridge.pic.theme", os.path.join(base, "pic", "theme.py"))
    mw = load("src.plugins.qq_bridge.game_tools.mod_wiki",
              os.path.join(base, "game_tools", "mod_wiki.py"))
    iw = load("src.plugins.qq_bridge.game_tools.item_wiki",
              os.path.join(base, "game_tools", "item_wiki.py"))
    tpl = load("src.plugins.qq_bridge.pic.templates.item_wiki",
               os.path.join(base, "pic", "templates", "item_wiki.py"))
    return mw, iw, tpl


def _mod_checker():
    spec = importlib.util.spec_from_file_location(
        "check_mod_wiki_layout", os.path.join(_ROOT, "tools", "check_mod_wiki_layout.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def check_data(iw, d: dict) -> list[str]:
    errs: list[str] = []
    kind = d.get("kind")
    if not str(d.get("title") or "").strip():
        errs.append("没有标题")
    stats = dict(d.get("stats") or [])
    blocks = d.get("blocks") or []
    tables = {b.get("title"): b for b in blocks if b.get("kind") == "table"}

    if kind == "战甲":
        for k in ("生命", "护盾", "护甲", "能量", "冲刺", "段位要求"):
            if k not in stats:
                errs.append("战甲缺数值: %s" % k)
        entry = next((w for w in iw._warframes()
                      if str(w.get("name") or "") == d.get("title")), None)
        if not entry:
            errs.append("战甲条目找不到: %s" % d.get("title"))
        else:
            ab = entry.get("abilities") or []
            skills = next((b for b in blocks if b.get("title") == "技能"), None)
            if ab and not skills:
                errs.append("有技能却没有技能块")
            elif skills and len(skills.get("items") or []) != len(ab):
                errs.append("技能条数 %d ≠ 官方 %d" % (len(skills.get("items") or []), len(ab)))
            # 部件表必须是真部件（/Recipes/），不能把建造材料当部件
            real = [c for c in (entry.get("components") or [])
                    if "/Recipes/" in str(c.get("uniqueName") or "")]
            row = tables.get("部件获取")
            if real and not row:
                errs.append("有部件却没有部件表")
            elif row and len(row.get("rows") or []) != len(real):
                errs.append("部件行数 %d ≠ 官方部件 %d"
                            % (len(row.get("rows") or []), len(real)))
            for r in (row or {}).get("rows") or []:
                if not r[1].strip():
                    errs.append("部件行没有来源文案: %s" % r[0])
                if r[0] in ("Orokin Cell", "Nano Spores", "Alloy Plate"):
                    errs.append("建造材料混进部件表: %s" % r[0])

    elif kind == "赋能":
        entry = next((a for a in iw._arcanes()
                      if str(a.get("name") or "") == d.get("sub", "").split(" · ")[0]), None)
        if not entry:
            errs.append("赋能条目找不到: %s" % d.get("sub"))
        else:
            levels = entry.get("levelStats") or []
            want = max(len(levels) - 1, 0)
            if stats.get("最高等级") != str(want):
                errs.append("最高等级 %s ≠ 官方 %d" % (stats.get("最高等级"), want))
            # 2026-12-11 起等级效果翻中文，标题是「等级效果」或「等级效果（含官方原文）」
            tab = tables.get("等级效果") or tables.get("等级效果（含官方原文）")
            if levels and not tab:
                errs.append("有等级数据却没有等级表")
            elif tab and len(tab.get("rows") or []) != len(levels):
                errs.append("等级行数 %d ≠ 官方 %d"
                            % (len(tab.get("rows") or []), len(levels)))
        src = tables.get("获取（官方掉落表）")
        if not src:
            errs.append("赋能缺获取表")
        for r in (src or {}).get("rows") or []:
            v = r[3].rstrip("%")
            try:
                f = float(v)
            except ValueError:
                errs.append("几率不是数字: %r" % r[3])
                continue
            if not 0 < f <= 100:
                errs.append("几率越界: %s %s = %s" % (r[1], r[2], v))

    elif kind == "武器":
        for k in ("伤害", "暴击几率", "触发几率", "段位要求", "紫卡倾向"):
            if k not in stats:
                errs.append("武器缺数值: %s" % k)
        entry = iw._weapons().get(iw.mw._norm(str(d.get("title") or "")))
        entry = entry[1] if entry else None
        if not entry:
            # 中文名兜底：从 sub 里取英文原名（sub = 英文名 · 类别 · 类型）
            en = str(d.get("sub") or "").split(" · ")[0]
            hit = iw._weapons().get(iw.mw._norm(en))
            entry = hit[1] if hit else None
        if entry:
            total = float(entry.get("totalDamage") or 0)
            tab = tables.get("伤害构成")
            s = sum(float(r[1]) for r in (tab or {}).get("rows") or [])
            if total and abs(s - total) > 0.6:
                errs.append("伤害分项和 %.2f ≠ 官方总伤害 %.2f" % (s, total))
    elif kind == "遗物":
        entry = next((r for r in iw._relics()
                      if iw.mw._norm(str(r.get("name") or ""))
                      == iw.mw._norm(d.get("sub", "").split(" · ")[0])), None)
        if not entry:
            errs.append("遗物条目找不到: %s" % d.get("sub"))
        else:
            rewards = entry.get("rewards") or []
            tab = tables.get("奖励（官方未精炼概率）")
            if rewards and not tab:
                errs.append("有奖励却没有奖励表")
            elif tab and len(tab.get("rows") or []) != len(rewards):
                errs.append("奖励行数 %d ≠ 官方 %d"
                            % (len(tab.get("rows") or []), len(rewards)))
            for r in (tab or {}).get("rows") or []:
                v = r[2].rstrip("%")
                try:
                    f = float(v)
                except ValueError:
                    errs.append("遗物几率不是数字: %r" % r[2])
                    continue
                if not 0 < f <= 100:
                    errs.append("遗物几率越界: %s %s = %s" % (r[1], r[0], v))
            vaulted = bool((entry.get("vaultInfo") or {}).get("vaulted"))
            want = "已入库" if vaulted else "可获取"
            if stats.get("状态") != want:
                errs.append("入库状态 %s ≠ %s" % (stats.get("状态"), want))
        src = tables.get("掉落地点（官方掉落表）")
        if not src:
            errs.append("遗物缺掉落地点表")
        for r in (src or {}).get("rows") or []:
            v = r[3].rstrip("%")
            try:
                f = float(v)
            except ValueError:
                errs.append("地点几率不是数字: %r" % r[3])
                continue
            if not 0 < f <= 100:
                errs.append("地点几率越界: %s = %s" % (r[1], v))

    elif kind == "特殊物品":
        if not str(d.get("title") or "").strip():
            errs.append("特殊物品没有名字")
        # 2026-12-11 20:54 用户「不要掉落表无记录这种废话」→ 表标题简化为「来源」
        src = tables.get("来源") or tables.get("来源（官方掉落表）")
        if not src:
            errs.append("特殊物品缺来源表")
        for r in (src or {}).get("rows") or []:
            v = r[3].rstrip("%")
            try:
                f = float(v)
            except ValueError:
                errs.append("来源几率不是数字: %r" % r[3])
                continue
            if not 0 < f <= 100:
                errs.append("来源几率越界: %s = %s" % (r[1], v))
        # 来源必须真的能在扁平掉落表里查到（不许凭空造条目）。
        # 查表用 icon.en（原始英文名），不用 title——2026-12-11 起 title 会翻成
        # 官方中文（Akstiletto Prime Barrel → 史提托双枪 Prime 枪管），而
        # _drop_index 的键是英文原名，拿中文 title 查会误报。
        idx = iw._drop_index()
        lookup = str((d.get("icon") or {}).get("en") or d.get("title") or "")
        if lookup not in idx:
            errs.append("特殊物品不在官方掉落表里: %s" % lookup)

    elif kind == "资源":
        # 真源闸：名字与描述必须逐字来自官方语言表，禁手写/编造用途。
        name = str(d.get("title") or "").strip()
        hit = iw._resources().get(iw.mw._norm(name))
        if not hit:
            errs.append("资源不在官方语言表里: %s" % name)
        else:
            body = str(next(((b.get("body") or "") for b in blocks
                             if b.get("kind") == "text"), ""))
            if body != hit[1].split("获取地点：")[0].strip():
                errs.append("资源描述与语言表不一致: %s" % name)
            # 2026-12-12「wk 缺图片」根治：资源卡必须带真 DE uniqueName，且该
            # uniqueName 能在官方贴图映射表里解析到 textureLocation；同时禁止
            # 伪造 image/en（资源没有 imageName/英文名，填了就是编的）。
            icon = d.get("icon") or {}
            un = str(icon.get("un") or "")
            de_map_path = Path(_ROOT) / "data" / "warframe_icons" / "_de_weapon_map.json"
            de_map = json.loads(de_map_path.read_text(encoding="utf-8"))
            if not un or un not in de_map:
                errs.append("资源卡缺真 DE 贴图 un: %s (%s)" % (name, un))
            if icon.get("image") or icon.get("en"):
                errs.append("资源卡不得伪造 image/en: %s" % name)
            # 每张卡必须有来源说明与至少一个内部跳转按钮
            if not str(d.get("footer") or "").strip():
                errs.append("资源卡缺来源说明: %s" % name)
            if not (d.get("item_links") or d.get("howto_links")):
                errs.append("资源卡缺跳转按钮: %s" % name)

    else:
        errs.append("未知物品类型: %r" % kind)
    return errs


def _icon_fixture() -> str:
    """生成一张 96×96 的假图标（带 alpha），用于「带图版式」闸。"""
    from PIL import Image, ImageDraw

    p = Path(_ROOT) / "tmp" / "gate_icon.png"
    p.parent.mkdir(parents=True, exist_ok=True)
    im = Image.new("RGBA", (96, 96), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.ellipse((4, 4, 92, 92), fill=(91, 200, 232, 220))
    im.save(p)
    return str(p)


def run_check(iw, tpl, chk, words, out=None) -> list[str]:
    errs: list[str] = []
    for w in words:
        d = iw.build(w)
        if not d:
            errs.append("查不到物品: %s" % w)
            continue
        if d.get("mod"):
            continue
        errs += ["[%s] %s" % (w, e) for e in check_data(iw, d)]
        boxes: list = []
        c = tpl.build(None, data=d, boxes=boxes)
        # 带图版：真实贴一张缩略图，确认 icon 盒不压任何文字
        d_icon = dict(d)
        d_icon["icon_file"] = _icon_fixture()
        boxes_i: list = []
        c_i = tpl.build(None, data=d_icon, boxes=boxes_i)
        errs += ["[%s+图] %s" % (w, e) for e in chk.check_boxes(boxes_i, c_i.img.size[1])]
        errs += ["[%s+图] %s" % (w, e) for e in chk.check_footer(boxes_i)]
        if not any(b[0] == "icon" for b in boxes_i):
            errs.append("[%s+图] 没有登记 icon 盒" % w)
        errs += ["[%s] %s" % (w, e) for e in chk.check_boxes(boxes, c.img.size[1])]
        errs += ["[%s] %s" % (w, e) for e in chk.check_footer(boxes)]
        if out:
            name = os.path.join(out, "%s_%s.png"
                                % (d.get("kind"), str(d.get("title")).replace("/", "_")))
            c.img.save(name)
            print("saved", name, c.img.size)
    return errs


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--out")
    args = ap.parse_args()

    chk = _mod_checker()
    mw, iw, tpl = _load_standalone()
    iw.mw = mw  # 数据闸要用归一化函数

    if args.check:
        out = args.out
        if out:
            os.makedirs(out, exist_ok=True)
        errs = run_check(iw, tpl, chk, WORDS, out)
        if errs:
            print("FAIL")
            for e in errs:
                print("  ", e)
            return 1
        print("PASS: 版式/数据/页脚三闸通过（%s）" % "、".join(WORDS))
        return 0

    if args.selftest:
        ok = True
        bad = [("a", 10, 10, 100, 30), ("b", 50, 10, 120, 30)]
        if not any("重叠" in e for e in chk.check_boxes(bad, 500)):
            print("SELFTEST FAIL: 重叠没抓到")
            ok = False
        if not any("溢出" in e for e in chk.check_boxes([("a", 700, 10, 900, 30)], 500)):
            print("SELFTEST FAIL: 溢出没抓到")
            ok = False
        if not chk.check_footer([("x", 10, 10, 100, 30), ("footer", 10, 28, 100, 40)]):
            print("SELFTEST FAIL: 页脚压字没抓到")
            ok = False

        d = iw.build("赋能·加速")
        d2 = copy.deepcopy(d)
        tab = next(b for b in d2["blocks"]
                   if str(b.get("title") or "").startswith("等级效果"))
        tab["rows"] = tab["rows"][:-1]
        if not any("等级行数" in e for e in check_data(iw, d2)):
            print("SELFTEST FAIL: 篡改等级行数没抓到")
            ok = False

        d3 = copy.deepcopy(iw.build("Acceltra"))
        t3 = next(b for b in d3["blocks"] if b.get("title") == "伤害构成")
        t3["rows"][0][1] = "999.0"
        if not any("伤害分项和" in e for e in check_data(iw, d3)):
            print("SELFTEST FAIL: 篡改伤害没抓到")
            ok = False

        d4 = copy.deepcopy(iw.build("Ash"))
        t4 = next(b for b in d4["blocks"] if b.get("title") == "部件获取")
        t4["rows"].append(["Orokin Cell", "官方掉落表无记录"])
        if not any("建造材料" in e for e in check_data(iw, d4)):
            print("SELFTEST FAIL: 建造材料混进部件表没抓到")
            ok = False

        # 2026-12-12「wk 缺图/缺来源/缺按钮」反例：把资源卡的真 un、来源、
        # 按钮逐个抹掉，数据闸必须分别报错（证明这三道不是摆设）。
        base_res = iw.build("龙旋根")
        d5 = copy.deepcopy(base_res)
        d5["icon"] = {"image": None, "en": None, "un": None}
        if not any("缺真 DE 贴图" in e for e in check_data(iw, d5)):
            print("SELFTEST FAIL: 资源卡抹掉真图 un 没抓到")
            ok = False
        d6 = copy.deepcopy(base_res)
        d6["icon"]["un"] = "/Lotus/NotARealTexture"
        if not any("缺真 DE 贴图" in e for e in check_data(iw, d6)):
            print("SELFTEST FAIL: 资源卡假 un 没抓到")
            ok = False
        d7 = copy.deepcopy(base_res)
        d7["footer"] = ""
        if not any("缺来源说明" in e for e in check_data(iw, d7)):
            print("SELFTEST FAIL: 资源卡抹掉来源说明没抓到")
            ok = False
        d8 = copy.deepcopy(base_res)
        d8["item_links"] = []
        d8["howto_links"] = []
        if not any("缺跳转按钮" in e for e in check_data(iw, d8)):
            print("SELFTEST FAIL: 资源卡抹掉跳转按钮没抓到")
            ok = False

        print("SELFTEST PASS" if ok else "SELFTEST FAIL")
        return 0 if ok else 1

    ap.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
