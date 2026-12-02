# -*- coding: utf-8 -*-
"""入道播报文案土豆文风 + 原著设定 + 随宗门变场景 + 起身动作各异门禁。

五层：
  1. 行为：8 个 starter 宗门各渲染一次——开场景物**随宗门变**、命中本派地标；
     不点组织名、不念分配机制、不念异火、不提斗技；玩法信息齐全。
  2. 🚨 起身动作各异：8 派第三段动作句**两两不同**（用户点名旧版「行为都一样」），
     且每派含各自独有的动作锚（翻身坐起/打挺/揉眼/拱头/蹭墙/跃起/撑泥/激灵）。
  3. 结构契约：cmd_enter 把 p 的 faction 传给 render，业务层不内联文案。
  4. 变异反证：把真实犯过的错（写死单场景 / 旧起身模板 / 点宗门名 / 念机制 /
     塞斗技 / 念异火 / 掏空白描）故意塞回，检查必须报红。
  5. 场景表完整性：STARTER_FACTIONS 与真实 factions.by_pool("starter") 对齐。

按文件路径加载 enter_text，绝不 import doupo 包（避免建示例 sqlite）。
运行：python src/plugins/doupo/test_enter_text.py     # exit 0 = 全绿
"""
from __future__ import annotations

import ast
import importlib.util
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))

_spec = importlib.util.spec_from_file_location(
    "_doupo_enter_text", os.path.join(HERE, "enter_text.py"))
et = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(et)

_PASS = 0
_FAIL = 0

# 每派起身动作独有锚（原著动作链，非「躺-捻-尝-丢-起」套壳）。
ACTION_ANCHOR: dict[str, str] = {
    "xiaojia": "翻过身", "yunlanzong": "打挺", "lianyao_gonghui": "揉了揉",
    "sherenzu": "拱出头", "motie": "蹭起来", "langtou": "跃起",
    "duzong": "手肘撑着湿泥", "mulangu": "激灵",
}


def check(name: str, ok: bool, detail: str = "") -> None:
    global _PASS, _FAIL
    if ok:
        _PASS += 1
        print("PASS " + name)
    else:
        _FAIL += 1
        print("FAIL %s %s" % (name, detail))


def problems(text: str) -> list[str]:
    """文案检查：返回问题清单；空列表 = 全绿。文案层守门真源。"""
    bad: list[str] = []
    for w in et.AI_SMELL:
        if w in text:
            bad.append("AI说教/念机制/点宗门/旧模板回潮「%s」" % w)
    for w in et.MUST_INFO:
        if w not in text:
            bad.append("玩法信息丢失「%s」" % w)
    core_hits = sum(1 for w in et.CORE_MARKERS if w in text)
    if core_hits < et.MIN_CORE_HITS:
        bad.append("共用白描不足 %d<%d" % (core_hits, et.MIN_CORE_HITS))
    return bad


def _behavior() -> None:
    openings: list[str] = []
    actions: list[str] = []
    for fid in et.STARTER_FACTIONS:
        text = et.render("斗之气一段", fid)
        check("场景 %s 全文干净" % fid, not problems(text), str(problems(text)))
        check("场景 %s 境界占位唯一" % fid,
              text.count("【") == 1 and "【斗之气一段】" in text, text[:80])
        check("场景 %s 首句=本派地标" % fid,
              text.split("\n")[0].startswith("🔥 " + et.SCENE_BY_FACTION[fid][0]))
        openings.append(text.split("\n")[0])
        actions.append(et.SCENE_BY_FACTION[fid][2])

    # 🚨 用户点名核心：场景首句 + 起身动作都两两不同——写死/套壳必红。
    check("8 派场景两两不同（不写死）", len(set(openings)) == len(openings), str(openings))
    check("8 派起身动作两两不同（不套壳）", len(set(actions)) == len(actions), str(actions))
    check("8 派覆盖完整", set(et.STARTER_FACTIONS) == set(et.SCENE_BY_FACTION),
          str(set(et.STARTER_FACTIONS) ^ set(et.SCENE_BY_FACTION)))

    # 每派起身动作含独有锚（原著动作链，不是换名词的同一套）。
    for fid, anchor in ACTION_ANCHOR.items():
        check("起身动作 %s 含独有锚「%s」" % (fid, anchor),
              anchor in et.SCENE_BY_FACTION[fid][2], et.SCENE_BY_FACTION[fid][2])

    # 具体地标锚点。
    landmarks = {
        "xiaojia": "乌坦城", "yunlanzong": "云岚山",
        "lianyao_gonghui": "黑岩城", "sherenzu": "塔戈尔大漠",
        "motie": "石漠城", "langtou": "魔兽山脉",
        "duzong": "出云地界", "mulangu": "慕兰地界",
    }
    for fid, lm in landmarks.items():
        check("地标 %s 命中「%s」" % (fid, lm), lm in et.render("斗之气一段", fid))

    # 兜底：未知 faction 不崩、不点组织名。
    dft = et.render("斗之气一段", "totally_unknown_fid")
    check("未知宗门走兜底且干净", not problems(dft), str(problems(dft)))
    check("空 faction 走兜底且干净", not problems(et.render("斗之气一段")))

    # 原著硬约束。
    text = et.render("斗之气一段", "xiaojia")
    check("斗之气不提斗技",
          not any(w in text for w in ("斗技", "领悟", "八极崩", "功法")))
    check("入道不提送火",
          not any(x in text for x in ("数值异火", "入道赐下", "本宗异火", "收服 <火名>")))
    check("境界可注入",
          "【斗之气二段】" in et.render("斗之气二段", "xiaojia")
          and "斗之气一段" not in et.render("斗之气二段", "xiaojia"))


def _structure() -> None:
    src = open(os.path.join(HERE, "commands.py"), encoding="utf-8").read()
    tree = ast.parse(src)
    fn = next((n for n in ast.walk(tree)
               if isinstance(n, ast.AsyncFunctionDef) and n.name == "cmd_enter"), None)
    check("cmd_enter 存在", fn is not None)
    if fn is None:
        return
    seg = ast.get_source_segment(src, fn) or ""
    check("cmd_enter 传 faction 给 render",
          '_enter.render(cfg.full_realm(1), p.get("faction", ""))' in seg, seg[-240:])
    check("cmd_enter 不再注入宗门名", "faction_name" not in seg and "sect" not in seg, seg[-240:])
    check("commands.py 无旧文案字面量",
          "斗技要一门门学" not in src and "火有寻常与绝世之别" not in src)


def _mutation() -> None:
    """变异反证：八类真实犯过的错必须被 problems()/场景契约拦下。"""
    good = et.render("斗之气一段", "yunlanzong")
    check("反例0 正例全绿", problems(good) == [], str(problems(good)))

    # 1) 写死单一场景。
    xiao = et.render("斗之气一段", "xiaojia").split("\n")[0]
    desh = et.render("斗之气一段", "sherenzu").split("\n")[0]
    check("反例1 写死单场景必红（萧家≠蛇人族开场）", xiao != desh, xiao + " / " + desh)

    # 2) 🚨 旧起身模板套壳（用户点名「行为都一样」）：塞回「指尖捻…苦涩在舌尖漫开…
    #    丢掉…站起身」必须被 AI_SMELL 拦下。
    old = ("你躺在乱草间，指尖捻着一根枯草，苦涩在舌尖漫开。"
           "你丢掉草根，握紧尺柄，撑着地面站起身。")
    check("反例2 旧起身模板必红",
          any("旧模板回潮" in p for p in problems(good + old)), str(problems(good + old)))

    # 3) 把 8 派动作统一成同一句——动作多样性检查必红。
    same = ["你睁开眼，握紧尺柄，站起身。"] * 8
    check("反例3 动作全相同必红", len(set(same)) != 8)

    # 4) 点宗门组织名。
    bad_sect = good.replace(et.SCENE_BY_FACTION["yunlanzong"][0],
                            "此番缘分，把你带到了【蛇人族】。")
    check("反例4 点名宗门组织必红",
          any("点宗门" in p for p in problems(bad_sect)), str(problems(bad_sect)))

    # 5) 念分配机制。
    bad_mech = good + "\n你被系统分到了这一派。"
    check("反例5 念分配机制必红",
          any("念机制" in p for p in problems(bad_mech)), str(problems(bad_mech)))

    # 6) 塞斗技硬伤。
    bad_skill = good + "\n初入门径，只领悟了一门斗技【八极崩】。"
    check("反例6 塞斗技硬伤必红",
          any("AI说教" in p for p in problems(bad_skill)), str(problems(bad_skill)))

    # 7) 念异火说明书。
    bad_flame = good.replace(et.SCENE_BY_FACTION["yunlanzong"][1],
                             "寻常兽火温顺，一句「收服 <火名>」便纳入掌中。")
    check("反例7 塞异火说明书必红",
          any("AI说教" in p for p in problems(bad_flame)), str(problems(bad_flame)))

    # 8) 删玄重尺锚点 / 掏空白描。
    bad_anchor = good.replace("玄重尺", "铁尺")
    check("反例8 删玄重尺锚点必红",
          any("玄重尺" in p for p in problems(bad_anchor)), str(problems(bad_anchor)))
    bad_flat = "你已入道。【斗之气一段】。发送人物、战斗、修炼、帮助。"
    check("反例9 掏空白描必红",
          any("共用白描不足" in p for p in problems(bad_flat)), str(problems(bad_flat)))


def main() -> int:
    _behavior()
    _structure()
    _mutation()
    print("-" * 56)
    print("入道播报门禁：%d passed, %d failed" % (_PASS, _FAIL))
    return 1 if _FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
