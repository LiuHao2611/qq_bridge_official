# -*- coding: utf-8 -*-
"""异火「原著外观描述」唯一真源（2026-11-29）。

为什么独立成模块
----------------
config.py / core.py 都贴 204800B 红线，而这次要给 **全集 33 朵** 异火各写一句
纯外观描述，- 不能塞进那两个文件。

它解决什么
----------
异火图卡每行原来只有一行 ``sub``，印的是 config 的 desc——那句话前半段是外观、
**后半段是技能数值**（「斗气槽上限每级 +25%」）。而下方 ``note`` 的被动又把同一
数值写了一遍，玩家看到「上面说一遍、下面说一遍」的重叠。

本模块把「外观」与「技能」彻底分家：
  * ``APPEARANCE[name]`` —— 纯原著外观（颜色 / 形态 / 成因 / 榜位），**不含任何技能数值**；
  * 技能数值仍由 ``flame_view._effect_of`` / ``flame_passive.passive_lines`` 唯一真源负责，
    图卡 note 负责显示，sub 只走这里。

原著红线
--------
每条描述都取自项目自带 1608 章语料（tmp/novel/q.py 可复核），不编造。少数原本
game_only 的兽火（幻金火/天阴魔火），描述只写设定里有据的形体色相，不引章节。
玩家可见，禁出现「原著/语料/考据/章『』/已实现」等开发向元说明。
"""
from __future__ import annotations

#: 33 朵异火纯外观描述（颜色 / 形态 / 成因 / 榜位），无一句技能数值。
#: 键覆盖 flame_view.all_flame_names() 全集；守门逐朵校验。
APPEARANCE: dict[str, str] = {
    # ---- 可养异火 5 ----
    "青莲地心火": "地底岩浆中孕育的青色莲火，一朵青莲于岩浆深处温婉而立，异火榜第十九。",
    "陨落心炎": "火由心生、无形无色，藏于天焚炼气塔地底，异火榜第十四。",
    "三千焱炎火": "成形于遥遥星空、长年汲取星辰之力的银黑星火，异火榜第九，别名三千星空焱炎火。",
    "净莲妖火": "天地间寥寥数朵、色呈粉红的妖火，异火榜第三。",
    "帝炎": "二十二种异火本源融合凝聚、萧炎自命帝炎，异火榜第一，并非某一朵特定火焰。",
    # ---- S/A 剧情隐藏火 7 ----
    "虚无吞炎": "异火榜第二、至今少有人见到真容的神秘黑焰。",
    "金帝焚天炎": "古族传承的璀璨金焰，异火榜第四。",
    "生灵之焱": "碧绿火海之中药材袅袅升起、欣欣向荣的异火，异火榜第五。",
    "骨灵冷火": "药老本命异火，百年一现于极寒极阴之地的森白色火焰，异火榜第十一。",
    "九龙雷罡火": "焚炎谷传承数百年的雷罡异火，异火榜第十二。",
    "九幽金祖火": "九幽地冥族的金色异火，异火榜第七。",
    "火山石焰": "与九幽金祖火同出一脉的褐色石焰，异火榜第十七。",
    # ---- B 线数值异火 11 ----
    "九幽风炎": "成形于极阴深渊风罡最烈处的墨色火焰，异火榜第十。",
    "海心焰": "深蓝水相之火，升腾如海水涟漪，异火榜第十五。",
    "火云水炎": "炎族火耀长老所掌的水相之炎，异火榜第十六。",
    "风怒龙炎": "生于古老沙漠龙卷风风眼、风火相合的黄焰，异火榜第十八。",
    "幽冥毒火": "幽冥毒泽瘴气所养的剧毒绿焰，异火榜第二十。",
    "阴阳双炎": "黑白双色并生的异火，异火榜第二十一。",
    "万兽灵火": "万兽之魂血脉凝结、升腾间隐现万兽模样的赤色火焰，异火榜第二十二。",
    "荒破灭焱": "炎族火炫所降的霸道墨焰，异火榜第六。",
    "红莲业火": "深红妖艳、火苗化莲的异火，异火榜第八。",
    "龟灵地火": "形如巨龟的褐色异火，异火榜第十三。",
    "玄黄炎": "深黄之火，异火榜末位第二十三。",
    # ---- 新生异火 2（萧炎融合，非榜火）----
    "琉璃莲心火": "萧炎融合青莲地心火与陨落心炎所生、亲自命名的新生异火，色青碧。",
    "三千莲心火": "萧炎融合三种异火所生、亲自命名的新生异火，色玄。",
    # ---- 兽火 8 ----
    "紫火": "紫晶翼狮王体内凝结的艳丽紫色兽火。",
    "桃花火": "五阶木系魔兽奎木兽体内的粉色兽火，温顺易驯。",
    "乾蓝水炎": "惊涛龙兽体内、色如深蓝海水的兽火。",
    "天寒火": "天骨蟒体内的白色兽火，外冷内热。",
    "海魔炎": "七阶魔兽海魔兽体内的深蓝兽火。",
    "天阴魔火": "天阴三头狮的淡黑色兽火。",
    "血妖焰火": "近千头火属性魔兽血液融合而成的血红兽火。",
    "幻金火": "幻火蝎龙兽体内的金黄色兽火。",
}


def appearance_of(name: str) -> str:
    """取一朵异火的纯外观描述；守门保证 33 朵全覆盖，兜底空串。"""
    return APPEARANCE.get(str(name), "")


def _selfcheck() -> None:
    """模块自检：全集覆盖 + 无技能数值 + 无开发向元说明。"""
    from . import flame_view as fv
    universe = set(fv.all_flame_names())
    ok, fail = 0, 0
    # 1) 全集 33 朵全覆盖、无多余键
    if set(APPEARANCE) == universe:
        ok += 1
    else:
        fail += 1
        print("  FAIL 覆盖: 缺=%s 多=%s" % (
            sorted(universe - set(APPEARANCE)), sorted(set(APPEARANCE) - universe)))
    # 2) 逐朵无技能数值 / 无元说明
    bans = ("每级", "+", "%", "已实现", "原著", "语料", "考据", "章「", "flame_", "passive")
    for name, text in APPEARANCE.items():
        hit = [b for b in bans if b in text]
        if hit or not text:
            fail += 1
            print("  FAIL %s: %s (hit=%s)" % (name, text, hit))
        else:
            ok += 1
    print("FLAME_APPEARANCE_TOTAL=%d PASSED=%d FAILED=%d" % (len(APPEARANCE), ok, fail))
    if fail:
        raise SystemExit(1)


if __name__ == "__main__":
    # 单文件直载：复刻守门脚本的 stub（config/weapon_curve 有包内相对导入）
    import sys
    import types
    from pathlib import Path
    _root = Path(__file__).resolve().parents[2]
    for _p in (str(_root), str(Path(__file__).resolve().parents[1]), str(_root / "src")):
        if _p not in sys.path:
            sys.path.insert(0, _p)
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
    from doupo import flame_appearance as _self
    _self._selfcheck()
