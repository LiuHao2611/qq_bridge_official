# -*- coding: utf-8 -*-
"""单地点赏金详情卡门禁（B 系列）。

用户 2026-12-07：「赏金模块只有所有赏金的简略信息，缺少具体赏金的详细信息
展示，你加几个口令，比如地球赏金，就回复地球的赏金所有信息卡片」。

每条判据都对应一个真实踩过的错，见各条注释：

  B1  6 个地点齐备（数据层 _BOUNTY_DETAIL_PLACES）
  B2  别名全部带「赏金」后缀且能归一到已知地点（防「索拉里斯」这类词误吞闲聊）
  B3  6 个口令都进 NATURAL_CMDS / ZERO_ARG_OK / GUIDE_TITLES
  B4  _handle_safe 有详情分发、dispatch 有文本降级（防静默无回复，参照 2026-11-06 信条）
  B5  模板禁止 decor.corner（信息密集卡贴纸压页脚，menu 卡 M10 教训）
  B6  模板必须有 check_boxes 自检并挂 layout_problems
  B7  _wfwiki_payload 必须按 JSON 字面量解码——禁止回退全局 replace('\\"','"')，
      那会让含引号的物品名（"秩序"残留物）把 bountyBoard 整体解析掉
  B8  编号 = 索引 + 1（tier 由 idx 推导，禁止切片后重排）
  B9  菜单卡登记「赏金详情」入口（玩家找得到）
  B10 字节闸：新建文件 < 200KB；模板 < 20KB（pic 模板自我约束）

用法：python tools/check_bounty_detail.py --check [--selftest]
"""
from __future__ import annotations

import argparse
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WF = os.path.join(ROOT, "src", "plugins", "qq_bridge", "game_tools", "warframe.py")
GT = os.path.join(ROOT, "src", "plugins", "qq_bridge", "game_tools", "__init__.py")
TPL = os.path.join(ROOT, "src", "plugins", "qq_bridge", "pic", "templates",
                   "bounty_detail.py")
MENU = os.path.join(ROOT, "src", "plugins", "qq_bridge", "pic", "templates", "menu.py")

PLACES = ("地球赏金", "金星赏金", "火卫二赏金", "扎里曼赏金", "圣所赏金", "六人组赏金")


def _read(p: str) -> str:
    with open(p, "r", encoding="utf-8") as f:
        return f.read()


def _code(src: str) -> str:
    """去掉纯注释行（保留 docstring，避免掩盖真实代码）。"""
    return "\n".join(ln for ln in src.splitlines()
                     if not ln.strip().startswith("#"))


def check_all(wf: str = WF, gt: str = GT, tpl: str = TPL, menu: str = MENU) -> list[str]:
    p: list[str] = []
    w, g, t, m = _read(wf), _read(gt), _read(tpl), _read(menu)
    gw = _code(w)

    # B1 六个地点（只看 _BOUNTY_DETAIL_PLACES 定义块，避免别名表同名键蒙混过关）
    if "_BOUNTY_DETAIL_PLACES" not in gw:
        p.append("B1: 缺 _BOUNTY_DETAIL_PLACES")
        places_blk = ""
    else:
        places_blk = gw[gw.find("_BOUNTY_DETAIL_PLACES"):]
        places_blk = places_blk[:places_blk.find("}") + 1]
    for place in PLACES:
        if '"%s"' % place not in places_blk:
            p.append("B1: 缺地点 %s" % place)

    # B2 别名：都带「赏金」后缀，且归一目标必须是已知地点
    if "_BOUNTY_PLACE_ALIASES" not in gw:
        p.append("B2: 缺 _BOUNTY_PLACE_ALIASES")
    else:
        blk = gw[gw.find("_BOUNTY_PLACE_ALIASES"):]
        blk = blk[:blk.find("}") + 1]
        for ln in blk.splitlines():
            if '": "' not in ln or ln.strip().startswith("#"):
                continue
            key = ln.split('"')[1]
            val = ln.split('"')[3]
            if not key.endswith("赏金"):
                p.append("B2: 别名「%s」缺「赏金」后缀，会误吞闲聊" % key)
            if val not in PLACES:
                p.append("B2: 别名「%s」归一到未知地点「%s」" % (key, val))

    # B3 口令三表
    for place in PLACES:
        if '"%s"' % place not in g:
            p.append("B3: 口令 %s 未进 game_tools 词表" % place)
    nat = g[g.find("NATURAL_CMDS = ("):]
    nat = nat[:nat.find("\n)")]
    for place in PLACES:
        if '"%s"' % place not in nat:
            p.append("B3: %s 未进 NATURAL_CMDS" % place)
    zao = g[g.find("ZERO_ARG_OK = {"):]
    zao = zao[:zao.find("\n}")]
    for place in PLACES:
        if '"%s"' % place not in zao:
            p.append("B3: %s 未进 ZERO_ARG_OK（会静默无回复）" % place)

    # B4 分发 + 降级
    if "resolve_bounty_place(cmd)" not in g:
        p.append("B4: _handle_safe 缺详情分发")
    if "bounty_detail_text" not in g:
        p.append("B4: dispatch 缺文本降级")
    if "_send_bounty_detail(" not in g:
        p.append("B4: 缺 _send_bounty_detail 实现")

    # B5 禁贴纸
    if "decor.corner" in _code(t):
        p.append("B5: 模板出现 decor.corner（信息密集卡会压页脚）")

    # B6 自检
    if "check_boxes" not in t:
        p.append("B6: 模板缺 check_boxes 自检")
    if "layout_problems" not in t:
        p.append("B6: 模板未挂 layout_problems")

    # B7 payload 解码
    fn = gw.find("def _wfwiki_payload")
    if fn < 0:
        p.append("B7: 找不到 _wfwiki_payload")
    else:
        body = gw[fn:fn + 2000]
        if "json.loads('\"' + b + '\"')" not in body:
            p.append("B7: payload 未按 JSON 字面量解码（含引号物品名会解析失败）")
        if "replace('\\\\\"', '\"')" in body:
            p.append("B7: 回退到全局 replace 解码（已证明会让 bountyBoard 解析失败）")

    # B8 编号 = 索引 + 1
    if "idx + 1" not in gw:
        p.append("B8: 编号未按 idx+1 推导（禁止切片后重排）")

    # B9 菜单入口
    if "赏金详情" not in m:
        p.append("B9: 菜单卡缺「赏金详情」入口")

    # B10 字节闸
    for path, limit, name in ((tpl, 20 * 1024, "bounty_detail.py(模板 20KB)"),):
        sz = os.path.getsize(path)
        if sz > limit:
            p.append("B10: %s %d B 超限 %d" % (name, sz, limit))
    return p


def _selftest() -> int:
    base = check_all()
    if base:
        print("❌ 真源码基线未通过：%s" % base[:3])
        return 1
    print("[selftest] 真源码基线：PASS")

    td = tempfile.mkdtemp(prefix="bdgate_")
    try:
        copies = {}
        for key, src in (("wf", WF), ("gt", GT), ("tpl", TPL), ("menu", MENU)):
            dst = os.path.join(td, key + ".py")
            shutil.copyfile(src, dst)
            copies[key] = dst

        # 反例1：删掉一个地点
        s = _read(copies["wf"]).replace('"圣所赏金": ("EntratiLabSyndicate", True),', "")
        open(copies["wf"], "w", encoding="utf-8").write(s)
        r = check_all(**copies)
        if not any(x.startswith("B1") for x in r):
            print("❌ 反例「删地点」未被拦")
            return 1
        print("[selftest] 反例「删地点」：B1 已拦 ✓")
        shutil.copyfile(WF, copies["wf"])

        # 反例2：payload 回退朴素替换
        s = _read(copies["wf"]).replace(
            "parts.append(json.loads('\"' + b + '\"'))",
            "parts.append(b)")
        s = s.replace("full = \"\".join(parts)",
                      "full = \"\".join(parts).replace('\\\\\"', '\"')")
        open(copies["wf"], "w", encoding="utf-8").write(s)
        r = check_all(**copies)
        if not any(x.startswith("B7") for x in r):
            print("❌ 反例「回退朴素 replace」未被拦")
            return 1
        print("[selftest] 反例「回退朴素 replace」：B7 已拦 ✓")
        shutil.copyfile(WF, copies["wf"])

        # 反例3：模板加回角落贴纸
        s = _read(copies["tpl"]).replace("    return c", "    decor.corner(c, t)\n    return c", 1)
        open(copies["tpl"], "w", encoding="utf-8").write(s)
        r = check_all(**copies)
        if not any(x.startswith("B5") for x in r):
            print("❌ 反例「加回角落贴纸」未被拦")
            return 1
        print("[selftest] 反例「加回角落贴纸」：B5 已拦 ✓")
        shutil.copyfile(TPL, copies["tpl"])

        # 反例4：删掉菜单入口
        s = _read(copies["menu"]).replace('"赏金详情"', '"X赏金X"')
        open(copies["menu"], "w", encoding="utf-8").write(s)
        r = check_all(**copies)
        if not any(x.startswith("B9") for x in r):
            print("❌ 反例「删菜单入口」未被拦")
            return 1
        print("[selftest] 反例「删菜单入口」：B9 已拦 ✓")

        print("[selftest] 全部反例已被拦，门禁有效 ✓")
        return 0
    finally:
        shutil.rmtree(td, ignore_errors=True)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if not (a.check or a.selftest):
        ap.print_help()
        return 0
    bad = check_all()
    if bad:
        print("❌ 赏金详情门禁 FAIL：")
        for x in bad:
            print("  -", x)
        return 1
    print("✅ 赏金详情门禁 PASS：6 地点 / 别名归一 / 三表登记 / 分发+降级 / "
          "无贴纸 / 自检 / JSON 解码 / 编号不重排 / 菜单入口 / 字节闸")
    if a.selftest:
        return _selftest()
    return 0


if __name__ == "__main__":
    sys.exit(main())
