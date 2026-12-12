# -*- coding: utf-8 -*-
"""垃圾部件图卡回归：口令解析 / 真数据 / 版式 / 命令入口。"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src" / "plugins"))

from qq_bridge.game_tools import junk_market as jm  # noqa: E402
from qq_bridge.pic import resolve_theme  # noqa: E402
from qq_bridge.pic.templates import junk_market as tpl  # noqa: E402

_CHECKS: list[tuple[str, bool, str]] = []


def check(name, cond, detail=""):
    _CHECKS.append((name, bool(cond), detail))


def test_parse():
    check("全档", jm.parse_query("垃圾") == ("", 1), str(jm.parse_query("垃圾")))
    check("银档翻页", jm.parse_query("银垃圾 -2") == ("银", 2),
          str(jm.parse_query("银垃圾 -2")))
    check("铜档", jm.parse_query("铜垃圾") == ("铜", 1), "")
    check("英文档", jm.parse_query("gold 垃圾") == ("金", 1), "")
    check("普通物品不误吃", not jm.is_junk("绝路 Prime"), "")
    check("页码兜底", jm.parse_query("垃圾 -0") == ("", 1), "")


def test_data():
    snap = jm.snapshot()
    check("快照有真数据", len(snap["rows"]) >= 500, str(len(snap["rows"])))
    check("快照有取样时间", bool(snap.get("fetched_at")), "")
    all_ = jm.query("", 1)
    check("每页 20 行", len(all_["rows"]) == jm.PAGE_SIZE, str(len(all_["rows"])))
    check("性价比降序", all(r["ratio"] >= all_["rows"][i + 1]["ratio"]
                        for i, r in enumerate(all_["rows"][:-1])), "")
    silver = jm.query("银", 1)
    check("银档只 45 杜卡德", all(r["ducats"] == 45 for r in silver["rows"]), "")
    check("分档后总行变少", silver["total"] < all_["total"],
          str((silver["total"], all_["total"])))
    last = jm.query("", 10 ** 6)
    check("越界页码收敛", last["page"] == last["pages"], str(last["page"]))


def test_render():
    boxes: list = []
    c = tpl.build(resolve_theme(None, "星际战甲·垃圾部件"),
                  data=jm.query("", 1), boxes=boxes)
    labels = {b[0] for b in boxes}
    check("宽 800", c.img.width == 800, str(c.img.size))
    check("高度内容驱动", 1000 < c.img.height < 1200, str(c.img.size))
    for k in ("header.title", "head.name", "head.ratio", "head.stock", "head.avg",
              "row.0.name", "row.19.avg", "footer.page", "footer.pc"):
        check("登记包围盒:%s" % k, k in labels, "")
    check("无溢出", all(0 <= b[1] and 0 <= b[2] and b[3] <= 800 and b[4] <= c.img.height
                    for b in boxes), "")
    check("PNG 可导出", c.to_bytes()[:8] == b"\x89PNG\r\n\x1a\n", "")
    broken = dict(jm.query("", 1))
    broken["rows"] = []
    try:
        tpl.build(resolve_theme(None, "星际战甲·垃圾部件"), data=broken)
        check("空卡硬拦", False, "未抛异常")
    except ValueError:
        check("空卡硬拦", True, "")


def test_route():
    src = (ROOT / "src" / "plugins" / "qq_bridge" / "game_tools" / "__init__.py") \
        .read_text(encoding="utf-8")
    check("垃圾口令在 dispatch 前拦下",
          "if cmd in (\"垃圾\", \"金垃圾\", \"银垃圾\", \"铜垃圾\")" in src, "")
    check("主流程调用垃圾卡入口", "_send_junk_card(bot, event" in src, "")
    check("失败降级文字表", "await warframe.junk_text(kind)" in src, "")
    pic_src = (ROOT / "src" / "plugins" / "qq_bridge" / "pic" / "__init__.py") \
        .read_text(encoding="utf-8")
    check("模板已注册", '"junk_market": _junk_market.build' in pic_src, "")


def _run_all() -> int:
    for name in sorted((k for k in globals() if k.startswith("test_")), ):
        globals()[name]()
    ok = sum(1 for _, c, _ in _CHECKS if c)
    print("[junk_market] %d/%d pass" % (ok, len(_CHECKS)))
    for name, c, detail in _CHECKS:
        if not c:
            print("  FAIL:", name, detail)
    return 0 if ok == len(_CHECKS) else 1


if __name__ == "__main__":
    raise SystemExit(_run_all())
