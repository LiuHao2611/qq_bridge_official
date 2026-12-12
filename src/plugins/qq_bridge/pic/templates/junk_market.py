# -*- coding: utf-8 -*-
"""junk_market —— 金银铜垃圾「每白金额换」卡（照用户参考图逐项对齐）。

card-design 设计前分析（动工前逐项填好）：

* 用途：把 WFM 真实行情里「1 白金能换多少杜卡德」最高的 Prime 圣装部件
  列成 20 行表格；标题 / 说明 / 四列 / 分页 / PC 页脚全部对齐参考图。
  背景的兔子涂鸦与角色立绘属用户明确排除项，不复制。
* 信息层级：标题 34 bold（蓝）> 说明 20（黑）> 表头 18 bold（蓝）>
  行内物品名 19（紫）/ 数值 19（蓝、绿）> 页脚 17。
* 尺寸：固定宽 800；高度由行数驱动（20 行时 1080），不写死高度。
* 主题：浅色 #FDFCFC 页面，紫 #734A88 / 蓝 #1A5182 / 绿 #30834B
  ——三色均从参考图逐像素取样，不是估的。
* 媒介：Pillow + 项目 Canvas；列图标用 PIL 画的小符号（非物品图标），
  无外部依赖；所有文本先 measure 再登记 boxes。
* 动态范围：物品名最长按列宽实测后省略号截断；数值最多 6 字符不换行。
* 列网格：NAME=46 / RATIO=420 / STOCK=546 / AVG=648，图标 x 固定，
  数字起点 = 图标右缘 + 8，任何行都不按内容改列起点。
* 间距 token：padding 24 / row 38（20px 字号行距）/ col gap 8 /
  分区 16 / 页脚上边距 16。
* 语义色：紫=物品名、蓝=杜卡德档/存量、绿=均价，全卡一致。

全部文本经 ``emit`` 先度量后登记；``boxes`` 登记真实包围盒供
``tools/check_junk_market_layout.py`` 做溢出/重叠/间距自检。
"""
from __future__ import annotations

from PIL import Image, ImageDraw

from ..canvas import Canvas
from ..theme import Theme

W = 800
PAD_X = 24
PAGE = "#FDFCFC"
TITLE_BLUE = "#1A5182"
PURPLE = "#734A88"
GREEN = "#30834B"
GRAY = "#7A7A85"
LINE = "#E8E8E2"
NOTE_BAR = "#1A5182"

TOP = 24
TITLE_CY = 56
TITLE_SIZE = 34
CART_SZ = 28
TITLE_GAP = 16
LINE_Y = 96
NOTE_CY = 140
NOTE_SIZE = 20
HEAD_TOP = 170
HEAD_H = 32
HEAD_SIZE = 18
ROWS_TOP = 204
ROW_H = 38
ROW_SIZE = 19
ICON_SZ = 14
ICON_GAP = 8
FOOT_GAP = 16
FOOT_SIZE = 17
PC_SIZE = 15
BOTTOM_PAD = 24

NAME_X = 46
RATIO_X = 420
STOCK_X = 546
AVG_X = 648
CONTENT_RIGHT = 754

NUM_COL = "每白金额换"
STOCK_COL = "存量"
AVG_COL = "均价"
NAME_COL = "物品名"


def _height(rows: int) -> int:
    foot_line = ROWS_TOP + rows * ROW_H + FOOT_GAP
    return foot_line + 24 + 40 + PC_SIZE + BOTTOM_PAD


def _ellipsis(s: str, size: int, role: str, max_w: int) -> str:
    s = str(s or "")
    if Canvas.text_width(s, size, role) <= max_w:
        return s
    while s and Canvas.text_width(s + "…", size, role) > max_w:
        s = s[:-1]
    return s + "…" if s else ""


def _cart_icon() -> Image.Image:
    """参考图标题前的购物车符号（黑色小推车，非 emoji，不依赖字形）。"""
    im = Image.new("RGBA", (CART_SZ, CART_SZ), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.line([(4, 6), (8, 6), (12, 22), (25, 22)], fill=(26, 40, 55, 255), width=2)
    d.line([(9, 11), (26, 11), (23, 19), (11, 19)], fill=(26, 40, 55, 255), width=2)
    for x in (12, 22):
        d.ellipse((x - 2, 24, x + 2, 28), fill=(26, 40, 55, 255))
    return im


def _ducat_icon() -> Image.Image:
    """杜卡德金币：金色小徽记（参考图每行第一枚图标）。"""
    im = Image.new("RGBA", (ICON_SZ, ICON_SZ), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.ellipse((1, 1, 12, 12), fill=(199, 156, 63, 255), outline=(120, 86, 28, 255))
    d.polygon([(3, 4), (6, 9), (9, 4)], fill=(92, 62, 20, 255))
    return im


def _cube_icon() -> Image.Image:
    """存量：蓝色立方体（参考图每行第二枚图标）。"""
    im = Image.new("RGBA", (ICON_SZ, ICON_SZ), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.polygon([(7, 1), (13, 4), (7, 7), (1, 4)], fill=(130, 190, 220, 255))
    d.polygon([(1, 4), (7, 7), (7, 13), (1, 10)], fill=(70, 140, 190, 255))
    d.polygon([(13, 4), (7, 7), (7, 13), (13, 10)], fill=(40, 100, 150, 255))
    return im


def _coin_icon() -> Image.Image:
    """均价：深灰小币（参考图每行第三枚图标）。"""
    im = Image.new("RGBA", (ICON_SZ, ICON_SZ), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.ellipse((1, 2, 12, 12), fill=(88, 92, 104, 255), outline=(50, 53, 62, 255))
    d.ellipse((3, 4, 10, 10), outline=(150, 154, 164, 255))
    return im


def build(t: Theme, data: dict | None = None, boxes=None, **kw) -> Canvas:
    data = data or {}
    rows = list(data.get("rows") or [])
    if not rows:
        raise ValueError("垃圾卡没有数据行，禁止出空卡")
    H = _height(len(rows))
    c = Canvas(W, H, PAGE, theme=t)

    texts: list[tuple] = []
    rects: list[tuple] = []
    icons: list[tuple] = []

    def emit(label, x, y_cy, text, size, color, role="regular") -> int:
        w, h = Canvas.text_size(text, size, role)
        texts.append((label, int(x), int(y_cy - h // 2), text, size, color, role))
        return w

    def rect(box, fill, width=1):
        rects.append((box, fill, width))

    def paste(label, img, x, y):
        icons.append((label, img, int(x), int(y)))
        if boxes is not None:
            boxes.append((label, int(x), int(y),
                          int(x) + img.width, int(y) + img.height))

    # ---------------- 标题（购物车 + 文字整体居中） ----------------
    title = "Warframe.market 垃圾部件"
    tw = Canvas.text_width(title, TITLE_SIZE, "bold")
    block = CART_SZ + TITLE_GAP + tw
    cart_x = (W - block) // 2
    paste("header.cart", _cart_icon(), cart_x, TITLE_CY - CART_SZ // 2)
    emit("header.title", cart_x + CART_SZ + TITLE_GAP, TITLE_CY,
         title, TITLE_SIZE, TITLE_BLUE, "bold")
    rect((PAD_X * 2, LINE_Y, W - PAD_X * 2, LINE_Y + 1), LINE)

    # ---------------- 说明 ----------------
    rect((36, NOTE_CY - 16, 36, NOTE_CY + 16), NOTE_BAR, 3)
    emit("note", 54, NOTE_CY, "·每小时性价比最高的圣装部件如下：",
         NOTE_SIZE, "#202020", "bold")

    # ---------------- 表头 ----------------
    for label, x, text in (("head.name", NAME_X, NAME_COL),
                           ("head.ratio", RATIO_X, NUM_COL),
                           ("head.stock", STOCK_X, STOCK_COL),
                           ("head.avg", AVG_X, AVG_COL)):
        emit(label, x, HEAD_TOP + HEAD_H // 2, text, HEAD_SIZE, TITLE_BLUE, "bold")

    # ---------------- 数据行 ----------------
    for i, row in enumerate(rows[:20]):
        cy = ROWS_TOP + i * ROW_H + ROW_H // 2
        name = _ellipsis(str(row.get("name") or "—"), ROW_SIZE, "regular",
                         RATIO_X - NAME_X - ICON_SZ - ICON_GAP - 8)
        emit("row.%d.name" % i, NAME_X, cy, name, ROW_SIZE, PURPLE)

        for col_x, icon, label, value, color in (
            (RATIO_X, _ducat_icon(), "ratio", "%.2f" % float(row.get("ratio") or 0), PURPLE),
            (STOCK_X, _cube_icon(), "stock", str(int(row.get("volume") or 0)), TITLE_BLUE),
            (AVG_X, _coin_icon(), "avg", "%.2f" % float(row.get("avg") or 0), GREEN),
        ):
            paste("row.%d.%s.icon" % (i, label), icon, col_x, cy - ICON_SZ // 2)
            emit("row.%d.%s" % (i, label), col_x + ICON_SZ + ICON_GAP, cy,
                 value, ROW_SIZE, color)

    # ---------------- 分页 + PC 页脚 ----------------
    foot_line = ROWS_TOP + len(rows) * ROW_H + FOOT_GAP
    rect((40, foot_line, W - 40, foot_line + 1), LINE)
    page = int(data.get("page") or 1)
    pages = max(1, int(data.get("pages") or 1))
    kind = str(data.get("kind") or "")
    p1 = "页码:%d/%d" % (page, pages)
    w1 = emit("footer.page", 46, foot_line + 22, p1, FOOT_SIZE, GREEN, "bold")
    hint = " 使用\"wm %s垃圾 -%d\"查看下一页。" % (kind, min(page + 1, pages))
    emit("footer.hint", 46 + w1 + 8, foot_line + 22, hint, FOOT_SIZE, TITLE_BLUE)
    emit("footer.pc", 46, foot_line + 60,
         "PC  Warframe.market · 善用右键/长按提取文字", PC_SIZE, "#607D98")

    # ---------------- 一次性绘制：图形 → 图标 → 文字 ----------------
    for box, fill, width in rects:
        c.line(box, fill, width)
    for label, img, x, y0 in icons:
        c.paste_alpha(img, (x, y0))
    for label, x, y_top, text, size, color, role in texts:
        w, h = Canvas.text_size(text, size, role)
        c.text((x, y_top + h // 2), text, size=size, color=color, role=role,
               anchor="lm")
        if boxes is not None:
            boxes.append((label, x, y_top, x + w, y_top + h))
    return c
