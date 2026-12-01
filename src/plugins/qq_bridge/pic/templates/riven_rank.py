# -*- coding: utf-8 -*-
"""riven_rank —— 紫卡热度排行榜卡（照 Warframe Rabbit 参考卡 850×1485 逐区复刻）。

card-design 设计前分析（参考卡实测 850×1485，配色经读图核对）：

* 用途：四大板块（主武器/副武器/近战/空战）× 每板块 5 把武器，按 0洗热度降序，
  展示 0洗中位/0洗热度/已洗中位/已洗热度/参考价 六列。
* 层级：标题 28 bold > 板块标题 20 bold > 表头 15 blue > 行 15 > 弱口径 14 灰。
* 尺寸：固定宽 800；高度**内容驱动**（标题 + Σ板块 + 注释 + 页码 + 页脚）。
* 主题：白色全幅卡（用户「背景除外」→ 不画粉色图案底/右下角插画）。
* 配色（读图核对）：
    标题/板块 深紫 #5B3E8C · 左竖条/表头 蓝 #3A6EA5
    武器名 玫紫 #A3427C · 中位/参考价 深蓝 #34558B（前置白金图标）
    热度 绿 #3F7A5A · 页码/页脚 青 #1F9E9E · 数据更新时间 浅黄胶囊
* 列网格：武器左对齐 L=48；中间四列固定中心；参考价右锚定 R=752。
  任何一行不因前文变长而改列起点。
* 白金图标：真实 ``currency_icons.draw("platinum")``，前置（照参考卡「数值前」）。
* 无 emoji（标题折线图标用几何折线画，中文字体无 📈 字形）。
* 口径：热度=DE pop 直出「X%」；参考价=0洗中位；绝不显示「暂无/预估」误导文案。

排版走 ``emit``/``rule`` 收集 + 一次性绘制，``build(boxes=...)`` 登记真实包围盒
供 ``tools/check_riven_rank_layout.py`` 查溢出/重叠/间距。
"""
from __future__ import annotations

from .. import currency_icons
from ..canvas import Canvas
from ..theme import Theme

W = 800
PAGE = "#FFFFFF"
CARD = "#FFFFFF"

C_TITLE = "#5B3E8C"     # 标题/板块标题 深紫
C_BAR = "#3A6EA5"       # 板块左竖条 蓝
C_HEAD = "#3A6EA5"      # 表头 蓝
C_WEAPON = "#A3427C"    # 武器名 玫紫
C_PRICE = "#34558B"     # 中位/参考价 深蓝
C_HEAT = "#3F7A5A"      # 热度 绿
C_NOTE = "#8A94A6"      # 注释/页脚弱字 灰
C_LINK = "#1F9E9E"      # 页码/PC标签/Warframe Rabbit 青
C_PAGE_NO = "#2E8B57"   # 页码当前页 绿
C_TAG_TXT = "#FFFFFF"   # PC 标签文字 白
C_TIME_BG = "#FFF4CC"   # 数据更新时间胶囊 浅黄
C_TIME_TXT = "#8A6D1A"  # 数据更新时间 深黄褐
C_DIV = "#E8E8E8"       # 分隔线 浅灰

PAD = 24
L = 48
R = W - L                 # 752
# 六列右边界网格（card-design §3：数值列右对齐、列边界固定，行尾不随内容宽度漂移）
#   武器列左对齐 L=48；四个数值列各自右锚定到 *_R；参考价右锚定到卡片右缘 R=752。
#   旧写法是「图标+数字整块居中」，数字宽窄不同 → 小数点与左缘全错位，已废弃。
COL_WEAPON = L            # 武器名 左对齐
COL_MID0_R = 336          # 0洗中位 右边界
COL_HEAT0_R = 432         # 0洗热度 右边界
COL_MID1_R = 528          # 已洗中位 右边界
COL_HEAT1_R = 624         # 已洗热度 右边界
COL_REF_R = R             # 参考价 右边界（=752）
COL_GAP = 16              # 列间最小间距 token（4 的倍数）

FS_TITLE = 28
FS_SEC = 20
FS_HEAD = 15
FS_ROW = 15
FS_NOTE = 14
FS_FOOT = 13

ROW_H = 34
ICON_S = 13               # 白金图标边长
ICON_GAP = 3


def _w(s: str, size: int, role: str = "regular") -> int:
    return Canvas.text_width(s, size, role)


def _ellipsis(s: str, size: int, role: str, max_w: int) -> str:
    s = str(s or "")
    if _w(s, size, role) <= max_w:
        return s
    while s and _w(s + "…", size, role) > max_w:
        s = s[:-1]
    return s + "…" if s else ""


def build(t: Theme, data: dict | None = None, width: int | None = None,
          boxes=None, **kw) -> Canvas:
    data = data or {}
    ops: list[tuple] = []     # (label, x, y_top, text, size, color, role, anchor)
    rules: list[tuple] = []   # (label, kind, args)

    def emit_l(label, x, y_cy, text, size, color, role="regular"):
        """左对齐（anchor=lm，x=左缘）。"""
        w, h = Canvas.text_size(text, size, role)
        ops.append((label, int(x), int(y_cy - h // 2), text, size, color, role, "lm"))
        return w, h

    def emit_c(label, cx, y_cy, text, size, color, role="regular"):
        """水平居中（anchor=mm，cx=中心）。"""
        w, h = Canvas.text_size(text, size, role)
        ops.append((label, int(cx), int(y_cy - h // 2), text, size, color, role, "mm"))
        return w, h

    def emit_r(label, x, y_cy, text, size, color, role="regular"):
        """右对齐（anchor=rm，x=右缘）。"""
        w, h = Canvas.text_size(text, size, role)
        ops.append((label, int(x), int(y_cy - h // 2), text, size, color, role, "rm"))
        return w, h

    def picon(label, cx, cy, size=ICON_S):
        rules.append((label, "picon", (int(cx), int(cy), int(size))))

    def hline(label, x0, y, x1):
        rules.append((label, "hline", (int(x0), int(y), int(x1))))

    def price_cell(label, right, y_cy, value):
        """价格单元：白金图标 + 数字，**数字右缘右锚定到列右边界 right**。

        card-design §3：数值列右对齐、行尾元素右锚定，不随自身宽度或前文漂移。
        图标贴在数字左缘外一个 ICON_GAP，保证「图标—数字」间距全卡一致。
        """
        txt = str(value or "—")
        nw = _w(txt, FS_ROW, "bold")
        picon(label + ".icon", right - nw - ICON_GAP - ICON_S / 2, y_cy)
        emit_r(label + ".num", right, y_cy, txt, FS_ROW, C_PRICE, "bold")

    # ---------------- 错误态 ----------------
    if data.get("status") != "ok":
        msg = str(data.get("error") or "紫卡排行数据获取失败")
        y = 60
        emit_l("err.title", (W - _w("紫卡热度排行榜", FS_TITLE, "bold")) / 2, y,
               "紫卡热度排行榜", FS_TITLE, C_TITLE, "bold")
        y += FS_TITLE + 24
        for ln in Canvas.wrap(msg, FS_NOTE, "regular", W - 2 * PAD)[:4]:
            emit_l("err.line", PAD, y + FS_NOTE // 2, ln, FS_NOTE, C_NOTE)
            y += FS_NOTE + 8
        y += PAD
        c = Canvas(W, int(y) + PAD, PAGE, theme=t)
        _draw(c, ops, rules, boxes)
        return c

    y = 24.0

    # ---------------- 标题 ----------------
    title = "紫卡热度排行榜"
    tw_ = _w(title, FS_TITLE, "bold")
    icon_w = 30
    gap = 8
    sx = (W - (icon_w + gap + tw_)) / 2
    rules.append(("title.icon", "chart", (sx, y + FS_TITLE / 2, icon_w, FS_TITLE)))
    emit_l("title", sx + icon_w + gap, y + FS_TITLE / 2, title, FS_TITLE, C_TITLE, "bold")
    y += FS_TITLE + 16

    sections = list(data.get("sections") or [])

    for si, sec in enumerate(sections):
        if si:
            y += 10
        hline("div.%d" % si, L, int(y) + 4, R)
        y += 16
        sec_name = str(sec.get("name") or "")
        bar_h = FS_SEC
        rules.append(("sec%d.bar" % si, "bar", (L, int(y + FS_SEC / 2), bar_h)))
        emit_l("sec%d.name" % si, L + 12, y + FS_SEC / 2, sec_name, FS_SEC, C_TITLE, "bold")
        y += FS_SEC + 14

        # 表头：与数据同列、同对齐方式（右对齐到同一列右边界）
        emit_l("h%d.weapon" % si, COL_WEAPON, y + FS_HEAD / 2, "武器", FS_HEAD, C_HEAD, "bold")
        emit_r("h%d.mid0" % si, COL_MID0_R, y + FS_HEAD / 2, "0洗中位", FS_HEAD, C_HEAD, "bold")
        emit_r("h%d.heat0" % si, COL_HEAT0_R, y + FS_HEAD / 2, "0洗热度", FS_HEAD, C_HEAD, "bold")
        emit_r("h%d.mid1" % si, COL_MID1_R, y + FS_HEAD / 2, "已洗中位", FS_HEAD, C_HEAD, "bold")
        emit_r("h%d.heat1" % si, COL_HEAT1_R, y + FS_HEAD / 2, "已洗热度", FS_HEAD, C_HEAD, "bold")
        emit_r("h%d.ref" % si, COL_REF_R, y + FS_HEAD / 2, "参考价", FS_HEAD, C_HEAD, "bold")
        y += FS_HEAD + 6
        hline("div.%d.hdr" % si, L, int(y), R)
        y += 8

        # 数据行（数值列一律右对齐；武器名按「最宽价格实测宽 + 图标 + gap」反推截断上限）
        _max_num_w = _w("99999.5", FS_ROW, "bold")
        name_max = int((COL_MID0_R - _max_num_w - ICON_GAP - ICON_S) - COL_WEAPON - COL_GAP)
        for ri, row in enumerate(sec.get("rows") or []):
            rcy = y + ROW_H / 2
            name = _ellipsis(row.get("zh") or row.get("en") or "—",
                             FS_ROW, "regular", name_max)
            emit_l("s%d.r%d.name" % (si, ri), COL_WEAPON, rcy, name, FS_ROW, C_WEAPON)
            price_cell("s%d.r%d.mid0" % (si, ri), COL_MID0_R, rcy, row.get("mid0"))
            emit_r("s%d.r%d.heat0" % (si, ri), COL_HEAT0_R, rcy, row.get("heat0"), FS_ROW, C_HEAT, "bold")
            price_cell("s%d.r%d.mid1" % (si, ri), COL_MID1_R, rcy, row.get("mid1"))
            emit_r("s%d.r%d.heat1" % (si, ri), COL_HEAT1_R, rcy, row.get("heat1"), FS_ROW, C_HEAT, "bold")
            price_cell("s%d.r%d.ref" % (si, ri), COL_REF_R, rcy, row.get("ref"))
            y += ROW_H
        y += 4

    # ---------------- 底部注释 ----------------
    y += 6
    hline("div.foot", L, int(y), R)
    y += 14
    note1 = "· 可用分类：未开、主武、副武、近战、空战、步枪、霰弹枪、手枪、组合枪、Zaw、守护。"
    for ln in Canvas.wrap(note1, FS_NOTE, "regular", R - L):
        emit_l("note.cat", L, y + FS_NOTE // 2, ln, FS_NOTE, C_NOTE)
        y += FS_NOTE + 6

    # 数据更新时间：label + 浅黄胶囊
    ago = str(data.get("updated_ago") or "—")
    lbl = "· 数据更新时间："
    lw = _w(lbl, FS_NOTE, "regular")
    emit_l("note.time.label", L, y + FS_NOTE // 2, lbl, FS_NOTE, C_NOTE)
    ago_w = _w(ago, FS_NOTE, "bold")
    cap_x0 = L + lw
    cap_h = FS_NOTE + 8
    rules.append(("note.time.cap", "cap",
                  (int(cap_x0), int(y + FS_NOTE / 2 - cap_h / 2),
                   int(ago_w + 14), int(cap_h))))
    emit_l("note.time.ago", cap_x0 + 7, y + FS_NOTE / 2, ago, FS_NOTE, C_TIME_TXT, "bold")
    y += FS_NOTE + 8

    # ---------------- 页码 ----------------
    y += 8
    page = int(data.get("page") or 1)
    total = int(data.get("total_pages") or 1)
    head = "页码:"
    head_w = _w(head, FS_NOTE)
    no = str(page)
    no_w = _w(no, FS_NOTE, "bold")
    rest = "/%d　使用“紫卡排行 -%d”查看下一页." % (total, page + 1) if page < total else "/%d" % total
    emit_l("pg.head", L, y + FS_NOTE // 2, head, FS_NOTE, C_LINK)
    emit_l("pg.no", L + head_w, y + FS_NOTE // 2, no, FS_NOTE, C_PAGE_NO, "bold")
    emit_l("pg.rest", L + head_w + no_w, y + FS_NOTE // 2, rest, FS_NOTE, C_LINK)
    y += FS_NOTE + 10

    # ---------------- 页脚 ----------------
    y += 6
    tag_w = _w("PC", FS_FOOT, "bold") + 12
    tag_h = FS_FOOT + 6
    rules.append(("foot.tag", "tag", (L, int(y + FS_FOOT / 2 - tag_h / 2), int(tag_w), int(tag_h))))
    emit_c("foot.tag.txt", L + tag_w / 2, y + FS_FOOT / 2, "PC", FS_FOOT, C_TAG_TXT, "bold")
    emit_l("foot.brand", L + tag_w + 8, y + FS_FOOT / 2, "Warframe Rabbit", FS_FOOT, C_LINK, "bold")
    brand_w = _w("Warframe Rabbit", FS_FOOT, "bold")
    emit_l("foot.note", L + tag_w + 8 + brand_w + 8, y + FS_FOOT / 2,
           "禁用右键/长按提取文字", FS_FOOT, C_NOTE)
    y += FS_FOOT + 8

    y += PAD
    h = int(y) + 8

    c = Canvas(W, h, PAGE, theme=t)
    _draw(c, ops, rules, boxes)
    return c


def _draw(c: Canvas, ops, rules, boxes) -> None:
    """一次性绘制：先规则（线/图标/胶囊/标签），再文本。boxes 登记真实包围盒。"""
    for label, kind, args in rules:
        if kind == "hline":
            x0, yy, x1 = args
            c.line((x0, yy, x1, yy), fill=C_DIV, width=1)
            if boxes is not None:
                boxes.append((label, x0, yy, x1, yy + 1))
        elif kind == "bar":
            x, cy, h = args
            c.rect((x, int(cy - h / 2), x + 4, int(cy + h / 2)), fill=C_BAR)
            if boxes is not None:
                boxes.append((label, x, int(cy - h / 2), x + 4, int(cy + h / 2)))
        elif kind == "chart":
            x, cy, w, h = args
            p0 = (x + w * 0.05, cy + h * 0.28)
            p1 = (x + w * 0.50, cy + h * 0.02)
            p2 = (x + w * 0.95, cy - h * 0.18)
            c.line((p0[0], p0[1], p1[0], p1[1]), fill=C_BAR, width=3)
            c.line((p1[0], p1[1], p2[0], p2[1]), fill=C_BAR, width=3)
            for px, py in (p0, p2):
                c.ellipse((px - 3, py - 3, px + 3, py + 3), fill=C_BAR)
            if boxes is not None:
                boxes.append((label, int(x), int(cy - h / 2), int(x + w), int(cy + h / 2)))
        elif kind == "picon":
            cx, cy, size = args
            currency_icons.draw(c, "platinum", cx, cy, size)
            if boxes is not None:
                boxes.append((label, int(cx - size / 2), int(cy - size / 2),
                              int(cx + size / 2), int(cy + size / 2)))
        elif kind == "cap":
            x0, y0, w, h = args
            c.rounded_rect((x0, y0, x0 + w, y0 + h), radius=h // 2, fill=C_TIME_BG)
            if boxes is not None:
                boxes.append((label, x0, y0, x0 + w, y0 + h))
        elif kind == "tag":
            x0, y0, w, h = args
            c.rounded_rect((x0, y0, x0 + w, y0 + h), radius=4, fill=C_LINK)
            if boxes is not None:
                boxes.append((label, x0, y0, x0 + w, y0 + h))

    for label, x, y_top, text, size, color, role, anchor in ops:
        ww, hh = Canvas.text_size(text, size, role)
        c.text((x, y_top + hh // 2), text, size=size, color=color,
               role=role, anchor=anchor)
        if boxes is not None:
            if anchor in ("rm", "ra", "rs"):
                x0 = x - ww
            elif anchor in ("mm", "ma", "ms"):
                x0 = x - ww // 2
            else:  # lm / la / ls
                x0 = x
            boxes.append((label, x0, y_top, x0 + ww, y_top + hh))
