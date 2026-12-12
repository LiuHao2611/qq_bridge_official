# -*- coding: utf-8 -*-
"""void_trader —— 虚空商人「当前货单」卡（照用户截图重做的单列表格版）。

card-design 设计前分析（动工前逐项填好）：

* 用途：营业时展示官方当前货单 + 真实图标 + 杜卡德/现金价，并带出
  用户截图里那一套社区评分 / 标签 / 评价文字（只在名字精确命中时带出，
  没资料就留空，绝不编造）。没营业仍走纯文本，不出卡。
* 信息层级：标题 30 bold > 胶囊 18 / 列头 17 bold > 物品名 20 bold >
  价格 19 / 星级 20 / 标签 17 > 评价 15 弱文字。
* 尺寸：固定宽 913；高度由货单行数与评价行数驱动，不写死。
* 主题：浅色 #FDFBFC；蓝 #25508C（标题/列头）、紫 #8A5288（物品名）、
  金 #C79432（杜卡德/星级）、青 #DDEEF3（标签底）——均取自用户截图取样。
* 媒介：Pillow + Canvas；物品图标必须是真图字节，缺图 raise（调用方回文本）。
  装饰性金币 / 现金 / 店铺符号用 PIL 画，不冒充物品图标。
* 动态范围：物品名、标签、评价先 measure 后按最大宽折行/截断；
  数值短且不换行；评价最多 3 行，超出省略号。
* 列网格：TYPE=30 / ITEM=100 / DUCAT=350 / CREDIT=420 / RATING=525 /
  TAG=680，全部固定起点；行尾标签不随前面文字长度漂移。
* 间距 token：padding 24 / 行内 gap 8 / 行距 4 / 评价行高 22 /
  分区 16 / 页脚上边距 12。

所有文本经 ``emit`` 先度量后登记；``boxes`` 登记真实包围盒供
``tools/check_void_trader_layout.py`` 做溢出/重叠/间距自检。
"""
from __future__ import annotations

import io

from PIL import Image, ImageDraw

from ..canvas import Canvas
from ..theme import Theme

W = 913
PAD = 24
PAGE = "#FDFBFC"
HEAD_BG = "#EAF0F8"
TAG_BG = "#DDEEF3"
BLUE = "#25508C"
PURPLE = "#8A5288"
GOLD = "#C79432"
GREEN = "#3C8B63"
ORANGE = "#C4762C"
WEAK = "#8E98AD"
LINE = "#E4E7EC"

TITLE_CY = 28
TITLE_SIZE = 30
SHOP_SZ = 24
SHOP_GAP = 10
PILL_CY = 78
PILL_H = 28
PILL_GAP = 10
PILL_SIZE = 18
REMAIN_CY = 128
REMAIN_SIZE = 17
BAR_W = 300
BAR_H = 12
HEAD_TOP = 162
HEAD_H = 30
HEAD_SIZE = 17
ROWS_TOP = 198
ROW_H = 40
NOTE_H = 22
ROW_GAP = 4
NAME_SIZE = 20
NUM_SIZE = 19
STAR_SIZE = 20
TAG_SIZE = 17
NOTE_SIZE = 15
ITEM_ICON = 24
SMALL_ICON = 16
ICON_GAP = 8
FOOT_GAP = 12
FOOT_SIZE = 16
PC_SIZE = 15
BOTTOM_PAD = 24

TYPE_X = 30
ITEM_X = 100
DUCAT_X = 350
CREDIT_X = 420
RATING_X = 525
TAG_X = 680
CONTENT_RIGHT = 889

CAT_ORDER = ("MOD", "武器", "遗物", "装饰", "外观", "造物", "加成器", "其他")
LABELS = ("类型", "商品", "杜卡德金币&现金", "评分", "标签")


def _width(s: str, size: int, role: str = "regular") -> int:
    return Canvas.text_width(s, size, role)


def _ellipsis(s: str, size: int, role: str, max_w: int) -> str:
    s = str(s or "")
    if _width(s, size, role) <= max_w:
        return s
    while s and _width(s + "…", size, role) > max_w:
        s = s[:-1]
    return s + "…" if s else ""


def _wrap(text: str, size: int, max_w: int, limit: int = 3) -> list[str]:
    """按实测宽度逐字折行（CJK 安全）；超限末行加省略号。"""
    src = str(text or "").replace("/", " ").strip()
    if not src:
        return []
    lines: list[str] = []
    cur = ""
    for ch in src:
        if _width(cur + ch, size) > max_w and cur:
            lines.append(cur)
            cur = ch
        else:
            cur += ch
    if cur:
        lines.append(cur)
    if len(lines) > limit:
        lines = lines[:limit]
        lines[-1] = _ellipsis(lines[-1] + "…", size, "regular", max_w)
    return lines


def _icon_image(raw, size: int) -> Image.Image | None:
    if not raw:
        return None
    try:
        im = Image.open(io.BytesIO(raw)).convert("RGBA")
        im.thumbnail((size, size), Image.LANCZOS)
        canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        canvas.alpha_composite(im, ((size - im.width) // 2, (size - im.height) // 2))
        return canvas
    except Exception:  # noqa: BLE001
        return None


def _shop_icon() -> Image.Image:
    im = Image.new("RGBA", (SHOP_SZ, SHOP_SZ), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rectangle((5, 9, 19, 21), outline=(37, 80, 140, 255), width=2)
    d.polygon([(3, 9), (6, 4), (18, 4), (21, 9)], fill=(37, 80, 140, 255))
    d.rectangle((10, 15, 15, 21), outline=(37, 80, 140, 255))
    return im


def _ducat_icon() -> Image.Image:
    im = Image.new("RGBA", (SMALL_ICON, SMALL_ICON), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.ellipse((1, 1, 14, 14), fill=(199, 148, 50, 255), outline=(120, 82, 25, 255))
    d.polygon([(3, 4), (7, 11), (11, 4)], fill=(88, 58, 18, 255))
    return im


def _cash_icon() -> Image.Image:
    im = Image.new("RGBA", (SMALL_ICON, SMALL_ICON), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.ellipse((1, 2, 14, 14), fill=(56, 116, 168, 255), outline=(25, 70, 120, 255))
    d.line([(4, 6), (11, 6), (4, 10), (11, 10)], fill=(220, 238, 250, 255), width=1)
    return im


def _plan(data: dict) -> tuple[int, list[tuple[int, dict, list[str]]]]:
    """内容驱动高度：返回 (画布高, [(行顶, 物品, 评价行)])。"""
    y = ROWS_TOP
    laid: list[tuple[int, dict, list[str]]] = []
    for it in data.get("items") or []:
        note_lines = _wrap(it.get("note"), NOTE_SIZE, CONTENT_RIGHT - ITEM_X - 8)
        laid.append((y, it, note_lines))
        y += ROW_H + len(note_lines) * NOTE_H + ROW_GAP
    return y + FOOT_GAP + 24 + 40 + PC_SIZE + BOTTOM_PAD, laid


def build(t: Theme, data: dict | None = None, boxes=None, **kw) -> Canvas:
    data = data or {}
    items = list(data.get("items") or [])
    if not items:
        raise ValueError("奸商货单没有物品，禁止出空卡")
    H, laid = _plan(data)
    c = Canvas(W, H, PAGE, theme=t)

    texts: list[tuple] = []
    rects: list[tuple] = []
    icons: list[tuple] = []
    labels: list[tuple] = []

    def emit(label, x, y_cy, text, size, color, role="regular") -> int:
        w, h = Canvas.text_size(text, size, role)
        texts.append((label, int(x), int(y_cy - h // 2), text, size, color, role))
        return w

    def rect(box, fill, radius=0):
        rects.append((box, fill, radius))

    def paste(label, img, x, y):
        icons.append((label, img, int(x), int(y)))
        if boxes is not None:
            boxes.append((label, int(x), int(y),
                          int(x) + img.width, int(y) + img.height))

    # ---------------- 标题（店铺图标 + 文字整体居中） ----------------
    title = str(data.get("title") or "虚空商人")
    if title.lower().startswith("baro"):
        title = "虚空商人"
    tw = _width(title, TITLE_SIZE, "bold")
    start = (W - SHOP_SZ - SHOP_GAP - tw) // 2
    paste("header.shop", _shop_icon(), start, TITLE_CY - SHOP_SZ // 2)
    emit("header.title", start + SHOP_SZ + SHOP_GAP, TITLE_CY,
         title, TITLE_SIZE, BLUE, "bold")

    # ---------------- 胶囊：本期商品 / 地点 ----------------
    cap1 = "本期商品"
    cap2 = str(data.get("location") or "—")
    w1 = _width(cap1, PILL_SIZE, "bold") + PILL_GAP * 2 + 14
    w2 = _width(cap2, PILL_SIZE, "bold") + PILL_GAP * 2 + 14
    cx = (W - w1 - PILL_GAP - w2) // 2
    rect((cx, PILL_CY - PILL_H // 2, cx + w1, PILL_CY + PILL_H // 2), HEAD_BG, 14)
    rect((cx + w1 + PILL_GAP, PILL_CY - PILL_H // 2,
          cx + w1 + PILL_GAP + w2, PILL_CY + PILL_H // 2), TAG_BG, 14)
    labels.append(("dot", cx + PILL_GAP, PILL_CY - 4, 8, 8, GREEN))
    emit("header.tag", cx + PILL_GAP + 14, PILL_CY, cap1, PILL_SIZE, GREEN, "bold")
    labels.append(("dot", cx + w1 + PILL_GAP + PILL_GAP, PILL_CY - 4, 8, 8, ORANGE))
    emit("header.location", cx + w1 + PILL_GAP * 2 + 14, PILL_CY,
         cap2, PILL_SIZE, ORANGE, "bold")

    # ---------------- 剩余时间条 ----------------
    lab = "·剩余时间："
    emit("remain.label", 70, REMAIN_CY, lab, REMAIN_SIZE, BLUE, "bold")
    bar_x = 70 + _width(lab, REMAIN_SIZE, "bold") + ICON_GAP
    rect((bar_x, REMAIN_CY - BAR_H // 2, bar_x + BAR_W, REMAIN_CY + BAR_H // 2),
         HEAD_BG, 6)
    ratio = float(data.get("remain_ratio") or 0)
    if ratio > 0:
        rect((bar_x, REMAIN_CY - BAR_H // 2,
              bar_x + int(BAR_W * min(1.0, ratio)), REMAIN_CY + BAR_H // 2),
             BLUE, 6)
    emit("remain.text", bar_x + BAR_W + 12, REMAIN_CY,
         str(data.get("remain") or "—"), REMAIN_SIZE, ORANGE, "bold")

    # ---------------- 列头 ----------------
    rect((PAD, HEAD_TOP, W - PAD, HEAD_TOP + HEAD_H), HEAD_BG, 8)
    for label, x in zip(LABELS, (TYPE_X, ITEM_X, DUCAT_X, RATING_X, TAG_X)):
        emit("head.%s" % label, x, HEAD_TOP + HEAD_H // 2,
             label, HEAD_SIZE, BLUE, "bold")

    # ---------------- 逐行 ----------------
    for i, (y0, it, note_lines) in enumerate(laid):
        cy = y0 + ROW_H // 2
        cat = str(it.get("category") or "其他")
        emit("row.%d.type" % i, TYPE_X, cy, cat, 18, BLUE, "bold")

        img = _icon_image(it.get("icon"), ITEM_ICON)
        if img is None:
            raise ValueError("奸商物品图标缺失：%s" % it.get("name"))
        paste("row.%d.icon" % i, img, ITEM_X, cy - ITEM_ICON // 2)
        name = _ellipsis(str(it.get("name") or "—"), NAME_SIZE, "bold",
                         DUCAT_X - ITEM_X - ITEM_ICON - ICON_GAP - 12)
        emit("row.%d.name" % i, ITEM_X + ITEM_ICON + ICON_GAP, cy,
             name, NAME_SIZE, PURPLE, "bold")

        paste("row.%d.ducat.icon" % i, _ducat_icon(), DUCAT_X, cy - SMALL_ICON // 2)
        emit("row.%d.ducats" % i, DUCAT_X + SMALL_ICON + ICON_GAP, cy,
             str(int(it.get("ducats") or 0)), NUM_SIZE, GOLD, "bold")
        paste("row.%d.cash.icon" % i, _cash_icon(), CREDIT_X, cy - SMALL_ICON // 2)
        emit("row.%d.credits" % i, CREDIT_X + SMALL_ICON + ICON_GAP, cy,
             "%dk" % round(int(it.get("credits") or 0) / 1000.0),
             NUM_SIZE, ORANGE, "bold")

        rating = it.get("rating")
        stars = "★" * int(rating) if rating else "-"
        emit("row.%d.rating" % i, RATING_X, cy, stars, STAR_SIZE, GOLD)

        tags = _ellipsis(str(it.get("tags") or "-"), TAG_SIZE, "regular",
                         CONTENT_RIGHT - TAG_X)
        emit("row.%d.tags" % i, TAG_X, cy, tags, TAG_SIZE, BLUE)

        for j, line in enumerate(note_lines):
            ny = y0 + ROW_H + j * NOTE_H + NOTE_H // 2
            rect((ITEM_X, ny - NOTE_H // 2, W - PAD, ny + NOTE_H // 2), HEAD_BG, 4)
            emit("row.%d.note.%d" % (i, j), ITEM_X + PILL_GAP, ny,
                 line, NOTE_SIZE, WEAK)

    # ---------------- 页脚 ----------------
    foot_y = laid[-1][0] + ROW_H + len(laid[-1][2]) * NOTE_H + ROW_GAP + FOOT_GAP
    rect((PAD, foot_y, W - PAD, foot_y + 1), LINE)
    hint = ("*使用「奸商 完整」查看完整货单；评分/标签为社区转录，"
            "没有资料的物品留空，不编造。")
    emit("footer.hint", TYPE_X, foot_y + 22, hint, FOOT_SIZE, BLUE)
    emit("footer.pc", TYPE_X, foot_y + 58,
         "PC  Warframe.market · 善用右键/长按提取文字", PC_SIZE, WEAK)

    # ---------------- 一次性绘制 ----------------
    for box, fill, radius in rects:
        c.rounded_rect(box, radius=radius, fill=fill)
    for _label, x0, y0, w0, h0, fill in labels:
        c.ellipse((x0, y0, x0 + w0, y0 + h0), fill=fill)
    for _label, img, x, y0 in icons:
        c.paste_alpha(img, (x, y0))
    for label, x, y_top, text, size, color, role in texts:
        w, h = Canvas.text_size(text, size, role)
        c.text((x, y_top + h // 2), text, size=size, color=color, role=role,
               anchor="lm")
        if boxes is not None:
            boxes.append((label, x, y_top, x + w, y_top + h))
    return c
