# -*- coding: utf-8 -*-
"""bounty_detail.py —— 单地点赏金详情卡（`地球赏金` / `金星赏金` 等）。

与 `bounty` 一览卡的分工：
  * ``bounty``         —— 全景一览，每区只放 top2 + 轮换奖励；
  * ``bounty_detail``  —— **一个地点**的全部赏金任务（含隔离库），每个任务
                          带**全量奖励**（真实图标 + 数量）。

数据由 ``warframe.bounty_detail_data(place)`` 准备（官方 worldstate 定等级/
jobType/剩余时间，wf.wiki bountyBoard 定奖励），本模块只负责排版。

@skill:card-design 落地：
  * 所有宽度走 ``bounty_atoms.tw`` 实测 + ``ellipsis`` 截断，禁止手写坐标估算；
  * 行计划 ``_job_h`` 与绘制 ``_draw_job`` 共用同一份常量，高度与绘制零漂移；
  * 渲染后 ``check_boxes`` 逐卡自检，违规显式落日志并挂 Canvas（测试严格断言）；
  * **禁装饰贴纸**（信息密集卡贴纸会压末行/页脚，见 menu 卡 M10 门禁教训）。
"""
from __future__ import annotations

import logging

from .. import decor
from ..canvas import Canvas
from . import bounty_atoms as A

log = logging.getLogger("qq_bridge.pic.bounty_detail")

# ---------------- 配色（与 bounty_layout 同一套语义色）----------------
C_PAGE = "#F5F7FA"
C_CARD = "#FFFFFF"
C_BORDER = "#BFD6E8"
C_LINE = "#D8E3EE"
C_TITLE = "#1F5C99"
C_BLUE = "#1668B3"
C_TEXT = "#2B3A4A"
C_DIM = "#6B7C8D"
C_ORANGE = "#E07800"
C_GREEN = "#3E8E41"
C_GREEN_BG = "#F1F8EC"
C_GREEN_LINE = "#C9E3BC"
C_VAULT = "#8E44AD"
C_VAULT_BG = "#F5EEF8"
C_VAULT_LINE = "#DCC6E0"
C_TAG_BG = "#EFF2F6"
C_TAG_LINE = "#D5DEE8"
C_FOOT_BAR = "#E8EEF5"
C_FOOT_FILL = "#1E6E96"

# ---------------- 间距 / 字号（4 的倍数，同层统一）----------------
PAD = 16                  # 页面外边距
CARD_PAD = 14             # 卡内边距
CARD_GAP = 10             # 卡间距
GAP = 8                   # 元素间距
CARD_R = 12

FS_MAIN = 28              # 主标题
FS_SUB = 16               # 副标题
FS_JOB = 19               # 任务名
FS_BADGE = 15             # 赏金徽章
FS_TAG = 13               # 右侧标签
FS_REW = 13               # 奖励名
FS_DIM = 13               # 节点 / 挑战
FS_FOOT = 14              # 页脚

HEAD_H = 32               # 卡头行高（徽章高 15+2*6=27，留余量）
TARGET_H = 20             # 挑战行高
HEADER_H = 64             # 页头（标题 + 副标题）
REW_COLS = 3              # 奖励列数（3 列而非 4：4 列文字区仅 139px，
                          # 「Gara 头部神经元 蓝图」这类长名会被截断，违背信息不遗漏）
REW_ICON = 34             # 奖励图标边长
REW_ROW_H = 42            # 奖励行高（图标 34 + 行间隙）
BADGE_PAD_Y = 6
TAG_PAD_X = 8


def _rew_row_h() -> int:
    return REW_ROW_H


def _job_h(job: dict) -> int:
    """单张赏金卡高度（measure 与 draw 共用）。"""
    n = len(job.get("rewards") or [])
    rows = (n + REW_COLS - 1) // REW_COLS if n else 0
    h = CARD_PAD * 2 + HEAD_H
    if rows:
        h += rows * _rew_row_h()
    if job.get("target"):
        h += TARGET_H
    return h


def _header_h() -> int:
    return HEADER_H


def _footer_h() -> int:
    return GAP + 1 + GAP + 22


# ---------------------------------------------------------------- 绘制 ----
def _tags(job: dict) -> list[tuple[str, str, str, str]]:
    """右侧标签（从左到右）：Lv / 阶段 / 隔离库 / 合一众。"""
    out: list[tuple[str, str, str, str]] = []
    if job.get("lvl"):
        out.append(("Lv " + str(job["lvl"]), C_BLUE, "#E8F1FA", "#C3DAEC"))
    if job.get("stages"):
        out.append(("%d 阶段" % int(job["stages"]), C_TEXT, C_TAG_BG, C_TAG_LINE))
    if job.get("vault"):
        out.append(("隔离库", C_VAULT, C_VAULT_BG, C_VAULT_LINE))
    if job.get("narmer"):
        out.append(("合一众", C_ORANGE, "#FFF4E5", "#F5D9B3"))
    return out


def _draw_tags(c: Canvas, tags: list[tuple[str, str, str, str]], right: int,
               y: int, label: str, boxes: list[tuple]) -> int:
    """右锚定画标签，返回最左标签的左边距（供任务名避让）。"""
    rx = right
    for i, (text, color, bg, line) in reversed(list(enumerate(tags))):
        w = A.tw(text, FS_TAG, "bold") + TAG_PAD_X * 2
        rx -= w
        b, _bw, _bh = A.badge(c, rx, y, text, size=FS_TAG, fill=bg, color=color,
                              outline=line, pad_x=TAG_PAD_X, pad_y=BADGE_PAD_Y)
        boxes.append(("%s.tag%d" % (label, i),) + tuple(b))
        rx -= GAP
    return rx


def _draw_reward(c: Canvas, rew: dict, x: int, y: int, w: int,
                 label: str, boxes: list[tuple], missing: list[str]) -> None:
    """单个奖励：图标 + 名称 + ×数量（名称按实测宽截断）。"""
    if not A.item_image(c, rew.get("image"), x, y, REW_ICON):
        missing.append(str(rew.get("name") or ""))
        A.icon(c, "diamond", x + REW_ICON // 2, y + REW_ICON // 2,
               int(REW_ICON * 0.6), C_DIM)
    tx = x + REW_ICON + 6
    avail = w - REW_ICON - 6
    cnt = int(rew.get("count") or 1)
    cnt_s = "×%d" % cnt if cnt > 1 else ""
    cnt_w = A.tw(cnt_s, FS_REW, "bold") + 4 if cnt_s else 0
    nm = A.ellipsis(str(rew.get("name") or ""), FS_REW, "regular", avail - cnt_w)
    tokens = [(nm, C_TEXT, "regular")]
    if cnt_s:
        tokens.append((cnt_s, C_ORANGE, "bold"))
    _t, bs = A.draw_tokens(c, tx, y + REW_ICON // 2, tokens, FS_REW, gap=4)
    for k, b in enumerate(bs):
        boxes.append(("%s.rew%d" % (label, k),) + tuple(b))


def _draw_job(c: Canvas, job: dict, x0: int, y0: int, w: int, h: int,
              label: str) -> tuple[list[tuple], list[str]]:
    """一张赏金卡：徽章 + 任务名 + 右侧标签 + 奖励网格 / 挑战行。"""
    c.rounded_rect((x0, y0, x0 + w, y0 + h), radius=CARD_R,
                   fill=C_CARD, outline=C_BORDER, width=1)
    boxes: list[tuple] = []
    missing: list[str] = []
    left = x0 + CARD_PAD
    right = x0 + w - CARD_PAD
    y = y0 + CARD_PAD

    # 赏金编号徽章（绿色圆环，与一览卡同语义）
    tier_txt = "赏金%d" % int(job.get("tier") or 1)
    b, bw, _bh = A.badge(c, left, y, tier_txt, size=FS_BADGE, fill=C_GREEN_BG,
                         color=C_GREEN, outline=C_GREEN_LINE, dot=True,
                         pad_x=TAG_PAD_X, pad_y=BADGE_PAD_Y)
    boxes.append((label + ".tier",) + tuple(b))

    tags = _tags(job)
    tag_left = _draw_tags(c, tags, right, y, label, boxes) if tags else right

    # 任务名：徽章右侧到标签左侧之间按实测宽截断
    name_x = left + bw + GAP
    name_w = tag_left - name_x
    if name_w > 0:
        name = A.ellipsis(str(job.get("name") or ""), FS_JOB, "bold", name_w)
        if name:
            nb = A.text_box(c, name_x, y + _bh // 2, name, FS_JOB, C_TITLE,
                            "bold", anchor="lm")
            boxes.append((label + ".name",) + tuple(nb))
            # 节点（派系卡：任务名 = 类型词，节点单独标）
            if job.get("node"):
                nb2 = A.text_box(c, nb[2] + GAP, y + _bh // 2,
                                 A.ellipsis(str(job["node"]), FS_DIM, "regular",
                                            max(0, tag_left - nb[2] - GAP)),
                                 FS_DIM, C_BLUE, "regular", anchor="lm")
                boxes.append((label + ".node",) + tuple(nb2))

    y += HEAD_H

    # 挑战行（派系卡才有）
    if job.get("target"):
        tb = A.text_box(c, left, y + TARGET_H // 2,
                        A.ellipsis("挑战：" + str(job["target"]), FS_DIM,
                                   "regular", right - left),
                        FS_DIM, C_DIM, "regular", anchor="lm")
        boxes.append((label + ".target",) + tuple(tb))
        y += TARGET_H

    # 奖励网格
    rews = job.get("rewards") or []
    if rews:
        col_w = (right - left - (REW_COLS - 1) * GAP) // REW_COLS
        for i, rew in enumerate(rews):
            ci, ri = i % REW_COLS, i // REW_COLS
            _draw_reward(c, rew, left + ci * (col_w + GAP),
                         y + ri * _rew_row_h(), col_w,
                         "%s.r%d" % (label, i), boxes, missing)
    return boxes, missing


def _draw_footer(c: Canvas, source: str, y: int, w: int) -> list[tuple]:
    boxes: list[tuple] = []
    c.line((PAD, y, w - PAD, y), fill=C_LINE, width=1)
    fy = y + GAP + 11
    c.rounded_rect((PAD, fy - 11, w - PAD, fy + 11), radius=6, fill=C_FOOT_BAR)
    b = A.text_box(c, PAD + 10, fy, A.ellipsis(source, FS_FOOT, "regular",
                                              w - PAD * 2 - 20),
                   FS_FOOT, C_FOOT_FILL, "regular", anchor="lm")
    boxes.append(("foot.src",) + tuple(b))
    return boxes


# ----------------------------------------------------------------- 入口 ----
def build(t, data: dict | None = None, width: int | None = None,
          source: str | None = None, **kw) -> Canvas:
    """渲染单地点赏金详情卡；返回 Canvas（附带 layout_problems 供自检）。"""
    w = int(width or getattr(t, "width", 800) or 800)
    data = data or {}
    jobs = list(data.get("jobs") or [])
    card_w = w - PAD * 2
    src = source or "数据源：wf.wiki + 官方 worldstate"

    if not jobs:
        c = Canvas(w, PAD * 2 + _header_h() + 120, C_PAGE, theme=t)
        decor.background(c, t, tpl="bounty", only_override=True)
        y = PAD + 24
        A.text_box(c, PAD, y, "赏金数据暂时没拉到，稍后再试～", 20, C_TEXT, "bold")
        c.layout_problems = []
        c.layout_boxes = []
        c.missing_icons = []
        return c

    heights = [_job_h(j) for j in jobs]
    total_h = (PAD + _header_h() + GAP
               + sum(heights) + CARD_GAP * (len(jobs) - 1)
               + _footer_h() + PAD)

    c = Canvas(w, total_h, C_PAGE, theme=t)
    decor.background(c, t, tpl="bounty", only_override=True)

    all_boxes: list[tuple] = []
    problems: list[str] = []
    all_missing: list[str] = []

    # 页头：居中主标题 + 副标题（任务数 / 剩余时间）
    title = str(data.get("title") or "赏金详情")
    title_w = A.tw(title, FS_MAIN, "bold")
    icon_w = FS_MAIN + 4
    start_x = (w - title_w - icon_w - GAP) // 2 + icon_w + GAP
    A.icon(c, "globe", start_x - icon_w - GAP + icon_w // 2,
           PAD + 24, FS_MAIN, C_TITLE)
    tb = A.draw_tokens(c, start_x, PAD + 24,
                       [(title, C_TITLE, "bold")], FS_MAIN, gap=GAP)[1]
    for b in tb:
        all_boxes.append(("head.title",) + tuple(b))

    sub_bits: list[tuple[str, str, str]] = [
        ("%d 个赏金任务" % len(jobs), C_BLUE, "bold")]
    if data.get("remain"):
        sub_bits.append(("剩余 " + str(data["remain"]), C_ORANGE, "bold"))
    _, sbs = A.draw_tokens_centered(c, w // 2, PAD + 52, sub_bits, FS_SUB, gap=16)
    for i, b in enumerate(sbs):
        all_boxes.append(("head.sub%d" % i,) + tuple(b))
    hy = PAD + _header_h() - 8
    c.line((PAD, hy, w - PAD, hy), fill=C_LINE, width=1)

    y = PAD + _header_h() + GAP
    for i, job in enumerate(jobs):
        cb, cm = _draw_job(c, job, PAD, y, card_w, heights[i], "j%d" % i)
        all_boxes += cb
        all_missing += cm
        problems += A.check_boxes((PAD + CARD_PAD, y + CARD_PAD,
                                   PAD + card_w - CARD_PAD,
                                   y + heights[i] - CARD_PAD), cb, min_gap=2)
        y += heights[i] + CARD_GAP

    foot_y = y - CARD_GAP
    fb = _draw_footer(c, src, foot_y, w)
    all_boxes += fb
    problems += A.check_boxes((PAD, foot_y, w - PAD, total_h - PAD), fb, min_gap=2)
    problems += A.check_boxes((PAD, 0, w - PAD, total_h), all_boxes, min_gap=2)

    c.layout_problems = problems
    c.layout_boxes = all_boxes
    c.missing_icons = all_missing
    if problems:
        log.warning("bounty_detail_check_failed count=%d first=%s",
                    len(problems), problems[:3])
    if all_missing:
        log.warning("bounty_detail_missing_icons count=%d first=%s",
                    len(all_missing), all_missing[:5])
    return c
