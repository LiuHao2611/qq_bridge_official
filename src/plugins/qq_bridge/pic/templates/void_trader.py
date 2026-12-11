# -*- coding: utf-8 -*-
"""void_trader —— 虚空商人「当前货单」卡（900px 三栏浅色，照用户截图版式）。

card-design 设计前分析（动工前逐项填好）：

* 用途：奸商**营业时**展示官方当前携带物品 + 真实图标 + 杜卡德/现金价。
  绝不显示第三方预测期数 / 上次日期 / 间隔 / 概率——官方没有这些字段。
* 信息层级：标题 28 bold > 分类 20 bold / 物品名 20 bold > 价格 17 >
  副标题 16 弱文字。
* 尺寸：固定宽 900，高度由分类/物品数量驱动；三栏等宽 276、gap 12。
* 主题：浅色 #F7F7F9 页底 + 白色物品块，暗字 + 蓝现金 / 金杜卡德。
* 媒介：Pillow + 项目 Canvas；图标为官方 URL 下载的真实 PNG/WebP，
  缺图直接 raise（调用方回文本），绝不画几何占位。
* 动态范围：物品名先 measure 后 ellipsis 截断；长数字不换行，价格胶囊
  宽度由实测文本宽 + padding 得出；分类按固定顺序，空分类不渲染。
* 列网格：三栏起点固定 x=24/312/600；分类标题左对齐 x=24；价格胶囊
  左起 x+8，杜卡胶囊起点 = 现金胶囊右缘 + 8，不随物品名漂移。
* 间距 token：margin 24 / padding 8 / gap 8 / 分类间 16 / 行距 8。
* 语义色：现金 #2B6CA3（蓝）、杜卡德 #A8792A（金）、弱文字 #7A7A85。

所有文本都经 ``emit`` 先度量后登记，绘制统一在末尾；``boxes`` 登记真实
包围盒供 ``tools/check_void_trader_layout.py`` 做溢出/重叠/间距自检。
"""
from __future__ import annotations

import io

from PIL import Image

from ..canvas import Canvas
from ..theme import Theme

W = 900
MARGIN_X = 24
COL_GAP = 12
COL_W = (W - MARGIN_X * 2 - COL_GAP * 2) // 3
COL_X = tuple(MARGIN_X + i * (COL_W + COL_GAP) for i in range(3))

HEADER_H = 96
CARD_H = 72
CARD_GAP = 8
CAT_HEADER_H = 30
CAT_GAP = 16

ICON_SZ = 36
PAD = 8
NAME_GAP = 8
PILL_GAP = 8

PAGE = "#F7F7F9"
CARD = "#FFFFFF"
CAT_BG = "#EEF0F4"
TEXT = "#2B2B33"
SUB = "#7A7A85"
BLUE = "#2B6CA3"
BLUE_BG = "#E5F0FA"
GOLD = "#A8792A"
GOLD_BG = "#F5E9CD"

CAT_ORDER = ("MOD", "武器", "装饰", "外观", "造物", "其他")


def _width(s: str, size: int, role: str = "regular") -> int:
    return Canvas.text_width(s, size, role)


def _ellipsis(s: str, size: int, role: str, max_w: int) -> str:
    s = str(s or "")
    if _width(s, size, role) <= max_w:
        return s
    while s and _width(s + "…", size, role) > max_w:
        s = s[:-1]
    return s + "…" if s else ""


def _icon_image(raw) -> Image.Image | None:
    """真实图标字节 → 44×44 RGBA（contain 不裁切）；缺图返回 None。"""
    if not raw:
        return None
    try:
        im = Image.open(io.BytesIO(raw)).convert("RGBA")
        im.thumbnail((ICON_SZ, ICON_SZ), Image.LANCZOS)
        canvas = Image.new("RGBA", (ICON_SZ, ICON_SZ), (0, 0, 0, 0))
        canvas.alpha_composite(im, ((ICON_SZ - im.width) // 2,
                                    (ICON_SZ - im.height) // 2))
        return canvas
    except Exception:  # noqa: BLE001
        return None


def _money(v) -> str:
    try:
        return f"{int(v or 0):,}"
    except (TypeError, ValueError):
        return "0"


def _plan(data: dict) -> tuple[int, list[tuple[str, list[dict]]]]:
    """内容驱动高度；返回 (画布高, [(分类, [items])])。"""
    items = list(data.get("items") or [])
    groups: dict[str, list[dict]] = {k: [] for k in CAT_ORDER}
    for it in items:
        k = str(it.get("category") or "其他")
        if k not in groups:
            k = "其他"
        groups[k].append(it)
    ordered = [(k, groups[k]) for k in CAT_ORDER if groups[k]]
    h = HEADER_H + 16
    for _, rows in ordered:
        lines = (len(rows) + 2) // 3
        h += CAT_HEADER_H + lines * (CARD_H + CARD_GAP)
        h += CAT_GAP
    return h + 16, ordered


def build(t: Theme, data: dict | None = None, width: int | None = None,
          boxes=None, **kw) -> Canvas:
    data = data or {}
    H, groups = _plan(data)
    c = Canvas(W, H, PAGE, theme=t)

    texts: list[tuple] = []   # (label, x, y_top, text, size, color, role)
    rects: list[tuple] = []   # (box, fill, outline, width, radius)
    icons: list[tuple] = []   # (label, img, x, y)

    def emit(label, x, y_cy, text, size, color, role="regular") -> tuple[int, int]:
        w, h = Canvas.text_size(text, size, role)
        texts.append((label, int(x), int(y_cy - h // 2), text, size, color, role))
        return w, h

    def rect(box, fill, outline=None, lw=1, radius=0):
        rects.append((box, fill, outline, lw, radius))

    # ---------------- 头部 ----------------
    title = _ellipsis(str(data.get("title") or "Baro Ki'Teer"), 28, "bold", 400)
    loc = _ellipsis(str(data.get("location") or ""), 18, "bold", 260)
    subtitle = _ellipsis("官方实时货单 · 剩余 %s" % (data.get("remain") or "—"),
                         16, "regular", 500)
    emit("header.title", MARGIN_X, 34, title, 28, TEXT, "bold")
    emit("header.sub", MARGIN_X, 68, subtitle, 16, SUB)
    lw = _width(loc, 18, "bold")
    emit("header.location", W - MARGIN_X - lw, 34, loc, 18, BLUE, "bold")
    src = "官方数据 · 非预测"
    sw = _width(src, 15)
    emit("header.source", W - MARGIN_X - sw, 68, src, 15, SUB)

    rect((MARGIN_X, HEADER_H - 8, W - MARGIN_X, HEADER_H - 7), "#DDE2EA")

    # ---------------- 分类 + 三栏物品 ----------------
    y = HEADER_H + 16
    for cat, rows in groups:
        emit("cat.%s" % cat, MARGIN_X, y + CAT_HEADER_H // 2,
             "%s %d 件" % (cat, len(rows)), 20, TEXT, "bold")
        rect((MARGIN_X, y + CAT_HEADER_H - 4, W - MARGIN_X,
              y + CAT_HEADER_H - 3), CAT_BG)
        y += CAT_HEADER_H
        for idx, it in enumerate(rows):
            col, row = idx % 3, idx // 3
            x0 = COL_X[col]
            y0 = y + row * (CARD_H + CARD_GAP)
            rect((x0, y0, x0 + COL_W, y0 + CARD_H), CARD,
                 outline="#E6E8ED", lw=1, radius=10)

            img = _icon_image(it.get("icon"))
            if img is None:
                raise ValueError("奸商物品图标缺失：%s" % it.get("name"))
            ix, iy = x0 + PAD, y0 + PAD
            icons.append(("item.%s.%d.icon" % (cat, idx), img, ix, iy))
            if boxes is not None:
                boxes.append(("item.%s.%d.icon" % (cat, idx), ix, iy,
                              ix + ICON_SZ, iy + ICON_SZ))

            name_x = ix + ICON_SZ + NAME_GAP
            name = _ellipsis(str(it.get("name") or "—"), 18, "bold",
                             COL_W - (name_x - x0) - PAD)
            emit("item.%s.%d.name" % (cat, idx), name_x, y0 + PAD + 9,
                 name, 18, TEXT, "bold")

            credits = "现金 %s" % _money(it.get("credits"))
            ducats = "杜卡 %s" % _money(it.get("ducats"))
            cw = _width(credits, 17) + PILL_GAP * 2
            dw = _width(ducats, 17) + PILL_GAP * 2
            py = y0 + 44
            px = x0 + PAD
            rect((px, py, px + cw, py + 24), BLUE_BG, radius=12)
            emit("item.%s.%d.credits" % (cat, idx), px + PILL_GAP, py + 12,
                 credits, 17, BLUE, "bold")
            px2 = px + cw + PILL_GAP
            rect((px2, py, px2 + dw, py + 24), GOLD_BG, radius=12)
            emit("item.%s.%d.ducats" % (cat, idx), px2 + PILL_GAP, py + 12,
                 ducats, 17, GOLD, "bold")
        y += ((len(rows) + 2) // 3) * (CARD_H + CARD_GAP) + CAT_GAP

    # ---------------- 一次性绘制：图形 → 图标 → 文字 ----------------
    for box, fill, outline, lw_, radius in rects:
        c.rounded_rect(box, radius=radius, fill=fill, outline=outline, width=lw_)
    for label, img, x, y0 in icons:
        c.paste_alpha(img, (x, y0))
    for label, x, y_top, text, size, color, role in texts:
        w, h = Canvas.text_size(text, size, role)
        c.text((x, y_top + h // 2), text, size=size, color=color, role=role,
               anchor="lm")
        if boxes is not None:
            boxes.append((label, x, y_top, x + w, y_top + h))
    return c
