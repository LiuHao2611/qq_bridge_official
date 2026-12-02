# -*- coding: utf-8 -*-
"""斗破「反馈」口令：记录不同玩家不同时间的反馈（2026-12-02）。

独立文件（红线：core/commands/config 均贴 200KB 闸，新逻辑开新文件）。
数据落 ``store.feedback`` 表（真实列：qq/group_id/text/created_at，禁 JSON），
见 ``store._SCHEMA``。

命令层只做三件事：校验非空 → 截断超长 → 落库并回执。**不做入道检查**：
未入道的玩家也可能遇到问题，反馈不该被「尚未踏入」挡在门外。
"""
from __future__ import annotations

#: 单条反馈最大长度（字符）。超长截断，防一条反馈撑爆回执与库。
MAX_FEEDBACK_LEN = 500


async def cmd_feedback(store, qq, text: str, gid: str = "") -> str:
    """记录一条玩家反馈，返回给玩家的回执文本。

    参数：
      store  —— Store 实例（落库）；
      qq     —— 反馈者（官方 openid / NapCat QQ 号，str）；
      text   —— 反馈内容（口令后的全部文字）；
      gid    —— 会话作用域（群=真实 group_id；私聊=pv:<user_id>），用于定位来源。
    """
    text = (text or "").strip()
    if not text:
        return "用法：反馈 <问题内容>\n例：反馈 爬塔打到一半闪退、反馈 周本奖励没到账"
    if len(text) > MAX_FEEDBACK_LEN:
        text = text[:MAX_FEEDBACK_LEN]
    try:
        await store.add_feedback(str(qq), str(gid or ""), text)
    except Exception:  # noqa: BLE001 — 落库失败如实报，绝不假装已记录（CLOSE-02）
        return "反馈没存进去（数据库异常），请稍后再试。"
    return "✅ 已收到你的反馈，多谢～ 我会转给开发者看。"
