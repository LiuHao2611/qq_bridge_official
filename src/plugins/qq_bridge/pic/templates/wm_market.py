# -*- coding: utf-8 -*-
"""pic/templates/wm_market.py —— WFM 紫卡市场卡（Rabbit 参考卡逐区复刻）。

参考卡（811×1200）结构，背景除外（淡粉兔耳底纹不画）：
    [标题]   购物车图标 + 「Warframe.market 紫卡市场」深青色，下方细分隔线
    [副标题] 诺，这些都是wm上出售[暗杀者]紫卡的：
    [条目×4] 紫色竖条 + 紫卡名 + 蓝框胶囊(等级/段数/洗练/槽位/倾向)
             右侧绿胶囊 ↑上架时间
             词条两列（正/负六边形图标 + 短中文名 + roll + p10/p90 分位带）
             底部橙色「一口价」胶囊 + 价格 + 卖家 + 右侧「起拍X/最高Y」
    [脚注×3] 数据缓存时间 / 历史挂牌风险 / 100 条接口上限提示
    [分页]   页码:1/25  使用"wm 暗杀者紫卡 -2"查看下一页
    [页脚]   PC 青底圆角标签 + Warframe Rabbit + 善用右键/长按提取文字

全部数值来自 ``game_tools/wm_market.py`` 的真实拍卖；本模板不生成任何数字。
"""
from __future__ import annotations

import logging

from .. import fonts
from ..canvas import Canvas
from ..theme import Theme

logger = logging.getLogger("qq_bridge")

BASE_W = 600.0
DESIGN_H = 800.0

C_BG = "#FFFFFF"
C_INK = "#35313A"
C_PURPLE = "#6E4C88"
C_TITLE = "#2D6E8A"
C_TEAL = "#2E6F86"
C_GREEN = "#3E7D5A"
C_RED = "#C0392B"
C_ORANGE = "#C86A12"
C_GRAY = "#8A8580"
C_CHIP_ED = "#8AA8C4"
C_GREENBG = "#EAF5EE"
C_GREENED = "#9DC9AC"
C_ORANGEBG = "#FFF4E4"
C_ORANGEED = "#E6B77D"
C_REDBG = "#FBE9E7"
C_PC = "#1AA5A5"

PAD = 18.0
ROW_Y0 = 74.0
ROW_STEP = 150.0
LH = 20.0
FS_TITLE, FS_SUB, FS_NAME = 19, 11.5, 12.0
FS_CHIP, FS_ATTR, FS_PRICE, FS_NOTE = 9.6, 11.0, 11.0, 9.0


def _font(role: str, size: float):
    return fonts.load(role, max(4, int(size)))


def build(t: Theme, data: dict | None = None, width: int | None = None,
          boxes: list | None = None, pills: list | None = None, **kw) -> Canvas:
    data = data or {}
    width = int(width or getattr(t, "width", 800) or 800)
    S = width / BASE_W
    c = Canvas(width, int(DESIGN_H * S), C_BG, theme=t)
    d = c.draw
    _boxes = boxes if boxes is not None else []
    _pills = pills if pills is not None else []

    def P(v: float) -> int:
        return int(round(v * S))

    def T(x, y, text, size, color, role="regular", anchor="ls", label=None):
        font = _font(role, size * S)
        d.text((P(x), P(y)), str(text), font=font, fill=color, anchor=anchor)
        if label:
            bb = d.textbbox((P(x), P(y)), str(text), font=font, anchor=anchor)
            _boxes.append((label, int(bb[0]), int(bb[1]), int(bb[2]), int(bb[3])))

    def tw(text, size, role="regular") -> float:
        return c.text_width(str(text), size * S, role) / S

    def wrap(text, size, role, max_w):
        return c.wrap(str(text), size * S, role, P(max_w))

    def fit(text, size, role, max_w) -> str:
        s = str(text)
        if tw(s, size, role) <= max_w:
            return s
        while s and tw(s + "…", size, role) > max_w:
            s = s[:-1]
        return s + "…"

    bottom = [ROW_Y0]

    def mark(y):
        bottom[0] = max(bottom[0], float(y))

    #: 胶囊统一几何（相对行基线的上/下偏移）。**所有胶囊必须走 pill()**，
    #: 旧写法把文字基线直接放在 ``y+1``、胶囊画在 ``y-5..y+18``：字号 9.6 的字顶
    #: 落在 ``y-4``，比胶囊上边框还高 1px —— 放大后能看到中文被上边框横穿。
    PILL_TOP, PILL_BOT = -5.0, 18.0

    def pill(bx, cy, w, h, fill, edge, text, color, role="regular", label="pill"):
        """画一枚胶囊 + 垂直居中的文字，并登记矩形给门禁查「文字穿出胶囊」。"""
        y0, y1 = cy - h / 2.0, cy + h / 2.0
        c.rounded_rect((P(bx), P(y0), P(bx + w), P(y1)),
                       radius=P(min(h, w) / 2.0), fill=fill, outline=edge,
                       width=max(1, P(1.0)))
        T(bx + (w - tw(text, FS_CHIP, role)) / 2.0, cy, text, FS_CHIP, color, role,
          anchor="lm", label=label)
        _pills.append((label + ".rect", P(bx), P(y0), P(bx + w), P(y1)))

    def header():
        """标题 + 分隔线（正常态/错误态共用，避免同一张卡两种外观）。"""
        # 购物车：车斗 + 两个轮子（纯几何，不依赖 emoji 字形，避免豆腐框）
        bx, by = PAD, 14.0
        seg = (
            (bx, by + 4, bx + 5, by + 4),          # 把手
            (bx + 5, by + 4, bx + 9, by + 15),     # 车斗左侧
            (bx + 9, by + 15, bx + 28, by + 15),   # 车斗底边
            (bx + 28, by + 15, bx + 32, by + 4),   # 车斗右侧
            (bx + 5, by + 4, bx + 32, by + 4),     # 车斗上沿
        )
        for x0, y0, x1, y1 in seg:
            c.line((P(x0), P(y0), P(x1), P(y1)), fill=C_TITLE,
                   width=max(2, P(1.6)))
        for cx in (bx + 14, bx + 25):
            c.ellipse((P(cx - 2), P(by + 17), P(cx + 2), P(by + 21)),
                      fill=C_TITLE)
        T(bx + 37, 18, "Warframe.market 紫卡市场", FS_TITLE, C_TITLE, "bold",
          label="hdr.title")
        c.line((P(PAD), P(40), P(BASE_W - PAD), P(40)), fill="#D8D3D8",
               width=max(1, P(0.7)))

    def sign(x, y, positive):
        """参考卡正/负六边形标记。"""
        r = 6.0
        # 显式六边形顶点，避免按字符数估算
        pts = [(x + r * 0.25, y), (x + r * 0.75, y),
               (x + r, y + r * 0.87), (x + r * 0.75, y + r * 1.74),
               (x + r * 0.25, y + r * 1.74), (x, y + r * 0.87)]
        col = C_TEAL if positive else C_RED
        fill = "#EAF3F7" if positive else "#FDEDEC"
        d.polygon([(P(a), P(b)) for a, b in pts], fill=fill, outline=col)
        T(x + r * 0.5, y + r * 0.87, "正" if positive else "负", 6.2, col,
          "bold", anchor="mm")

    if data.get("status") != "ok":
        header()
        msg = data.get("msg") or "生成失败"
        al = wrap(msg, 11.5, "bold", BASE_W - 2 * PAD - 24)[:5]
        ah = 14.0 + len(al) * 18.0
        ay = 54.0
        c.rounded_rect((P(PAD), P(ay), P(BASE_W - PAD), P(ay + ah)), radius=P(7),
                       fill=C_REDBG, outline=C_RED, width=max(1, P(1.0)))
        for i, ln in enumerate(al):
            T(PAD + 12, ay + 10 + i * 18, ln, 11.5, C_RED, "bold")
        mark(ay + ah)
        c.img = c.img.crop((0, 0, width, P(bottom[0]) + P(12)))
        return c

    header()

    weapon = data.get("weapon") or ""
    T(PAD, 50, "诺，这些都是wm上出售[%s]紫卡的：" % weapon, FS_SUB, C_INK,
      "regular", label="sub.title")
    mark(65)

    rows = (data.get("rows") or [])[:4]
    for i, row in enumerate(rows):
        y = ROW_Y0 + i * ROW_STEP
        c.line((P(PAD), P(y), P(PAD), P(y + 96)), fill=C_PURPLE,
               width=max(2, P(2.2)))

        # ---- 名称 + 信息胶囊 ----
        name_max = BASE_W - 2 * PAD - 140.0
        name = fit(row.get("name") or "", FS_NAME, "bold", name_max)
        nw = tw(name, FS_NAME, "bold")
        T(PAD + 12, y, name, FS_NAME, C_PURPLE, "bold", label="r%d.name" % i)
        chip = " ".join(x for x in (row.get("rank"), row.get("mastery"),
                                    row.get("rerolls"), row.get("polarity")) if x)
        tend = row.get("tendency") or ""
        if tend:
            chip += " · " + tend
        chip = fit(chip, FS_CHIP, "regular", BASE_W - 2 * PAD - 140.0 - nw - 12)
        cw = tw(chip, FS_CHIP, "regular") + 20.0
        cx = PAD + 12 + nw + 9.0
        cy_row = y + (PILL_TOP + PILL_BOT) / 2.0        # 胶囊垂直中线
        pill(cx, cy_row, cw, PILL_BOT - PILL_TOP, C_BG, C_CHIP_ED, chip, C_TITLE,
             "regular", label="r%d.chip" % i)

        age = row.get("age") or "上架时间未知"
        aw = tw("↑ " + age, FS_CHIP, "bold") + 22.0
        ax = BASE_W - PAD - aw
        pill(ax, cy_row, aw, PILL_BOT - PILL_TOP, C_GREENBG, C_GREENED,
             "↑ " + age, C_GREEN, "bold", label="r%d.age" % i)

        # ---- 词条：两列，逐段测量后落位 ----
        ats = (row.get("attrs") or [])[:6]
        ay = y + 29.0
        for k, at in enumerate(ats):
            col, ln = k % 2, k // 2
            x = PAD + 12 + col * 262.0
            yy = ay + ln * LH
            sign(x, yy + 1, bool(at.get("positive")))
            tx = x + 20.0
            zh = fit(at.get("zh") or "", FS_ATTR, "bold", 74.0)
            T(tx, yy, zh, FS_ATTR, C_INK, "bold", label="r%d.a%d.zh" % (i, k))
            tx += tw(zh, FS_ATTR, "bold") + 5.0
            roll = at.get("roll") or ""
            rc_ = C_RED if not at.get("positive") else C_TEAL
            T(tx, yy, roll, FS_ATTR, rc_, "bold", label="r%d.a%d.roll" % (i, k))
            tx += tw(roll, FS_ATTR, "bold") + 5.0
            rng = at.get("range") or ""
            if rng:
                tier = at.get("tier") or "mid"
                tc = C_GREEN if tier == "high" else (C_RED if tier == "low" else C_TEAL)
                T(tx, yy, rng, 10.0, tc, "regular", label="r%d.a%d.range" % (i, k))
        nl = max(1, (len(ats) + 1) // 2)
        py = ay + nl * LH + 3.0

        # ---- 一口价 / 卖家 / 起拍最高（列网格：胶囊只包文字 → 价格固定列 → 卖家固定列 → 右锚定）
        # 旧写法：胶囊固定 30..106 却把「一口价」画在 py 基线、价格画在 x=73 的胶囊内，
        # 两者都顶到胶囊上边框外（放大后可见文字被边框穿过、框内右侧大片空）。
        row_cy = py + 5.0                      # 这一行的垂直中线（原 py 是文字基线）
        TAG_H = 20.0
        tag_w = tw("一口价", FS_CHIP, "bold") + 16.0
        tag_x0 = PAD + 12
        pill(tag_x0, row_cy, tag_w, TAG_H, C_ORANGEBG, C_ORANGEED, "一口价",
             C_ORANGE, "bold", label="r%d.price.tag" % i)

        price_x = tag_x0 + tag_w + 8.0         # 价格列固定起点（胶囊外右侧）
        pv = row.get("buyout") or "暂无"
        T(price_x, row_cy, pv, 13.0, C_ORANGE, "bold", anchor="lm",
          label="r%d.price.val" % i)

        seller_x = price_x + 40.0              # 卖家列固定起点（价格列预留最宽 40px）
        bid = "起拍%s/最高%s" % (row.get("start") or "暂无", row.get("top") or "暂无")
        bid_w = tw(bid, 10.0, "regular")
        bid_x = BASE_W - PAD - bid_w
        seller_max = max(40.0, bid_x - 16.0 - seller_x)
        seller = fit(row.get("seller") or "", FS_PRICE, "regular", seller_max)
        T(seller_x, row_cy, seller, FS_PRICE, C_PURPLE, "regular", anchor="lm",
          label="r%d.seller" % i)
        T(bid_x, row_cy, bid, 10.0, C_INK, "regular", anchor="lm",
          label="r%d.bid" % i)
        mark(row_cy + TAG_H / 2 + 4)

    # ---- 脚注（参考卡 3 条 + 独立分页行）----
    ny = bottom[0] + 10.0
    for j, note in enumerate(data.get("notes") or []):
        lines = wrap("* " + str(note), FS_NOTE, "regular",
                     BASE_W - 2 * PAD - 8)[:2]
        for q, ln in enumerate(lines):
            T(PAD, ny + q * 12, ln, FS_NOTE, C_GRAY, "regular",
              label="note.%d.%d" % (j, q))
        ny += 12.0 * len(lines) + 2.0
    mark(ny)

    page = int(data.get("page") or 1)
    total = max(1, int(data.get("total_pages") or 1))
    q = data.get("query") or ""
    hint = "页码:%d/%d  使用\"wm %s -%d\"查看下一页。" % (
        page, total, q, page + 1 if page < total else 1)
    T(PAD, ny + 2, hint, 10.5, C_TITLE, "bold", label="page.hint")
    mark(ny + 18)

    # ---- 页脚（PC 青底标签 + 品牌字）----
    fy = ny + 24.0
    c.rounded_rect((P(PAD), P(fy - 3), P(PAD + 25), P(fy + 13)), radius=P(4),
                   fill=C_PC)
    T(PAD + 12.5, fy + 5, "PC", 8.5, "#FFFFFF", "bold", anchor="mm",
      label="foot.pc")
    T(PAD + 31, fy, "Warframe Rabbit *善用右键/长按提取文字", 9.0, C_GRAY,
      "regular", label="foot.brand")
    mark(fy + 16)

    c.img = c.img.crop((0, 0, width, P(bottom[0]) + P(12)))
    return c
