# -*- coding: utf-8 -*-
"""group_fun —— 群聊娱乐玩法包（12 个确定性小游戏，零 LLM）。

对外接口
--------
* ``group_fun.engine``：纯逻辑引擎（会话态 + 规则函数）
* ``group_fun.registry``：命令识别单一真源 + 帮助文本
* ``group_fun.store``：战绩落库（sqlite 真列）
* ``group_fun.manager``：编排单例——外层 handler 只需调它

引入链路：qq_bridge/__init__.py 里 ```from .group_fun import group_fun_manager```，
命令族由 ```/群玩```（及裸词别名）触发。本包**零主包依赖**，db 路径由外层注入，
便于裸单测；回调（私聊发词）也由外层注入，无循环 import 风险。
"""
from __future__ import annotations

import os

from .engine import EngineResult, GroupFunEngine, engine
from .registry import GAMES, ALIAS_MAP, FOLLOWUPS, help_text, match_game
from .store import GroupFunStore, GroupFunStoreError

__all__ = [
    "EngineResult", "GroupFunEngine", "engine", "GAMES", "ALIAS_MAP",
    "FOLLOWUPS", "help_text", "match_game", "GroupFunStore",
    "GroupFunStoreError", "group_fun_manager", "GroupFunManager",
]


def _default_db_path() -> str:
    """默认库路径：跟随 history 库同目录，避免散落。可由外层显式覆盖。"""
    try:
        from ..config import Config  # 延迟 import，仅在无显式路径时用
        env = str(getattr(Config, "GROUPFUN_DB", "") or "").strip()
        if env:
            return env
        from ..history import DB_PATH as HISTORY_DB
        return os.path.join(os.path.dirname(HISTORY_DB), "qq_groupfun.db")
    except Exception:  # pragma: no cover — 裸单测时无主包，落临时目录
        import tempfile
        return os.path.join(tempfile.gettempdir(), "qq_groupfun_test.db")


class GroupFunManager:
    """编排：识别玩法 → 引擎计算 → 有胜负则落库 → 返回结果。"""

    def __init__(self, db_path: str | None = None) -> None:
        self.engine = GroupFunEngine()
        self.store = GroupFunStore(db_path or _default_db_path())

    def handle(self, raw: str, scope: str = "default", user_id: str = "0",
               name: str = "", deal_fn=None) -> EngineResult:
        game, arg = match_game(raw)
        if game is None:
            return EngineResult(
                "没认出这个玩法喵～发「群玩」看菜单。", ok=False)
        if game in ("结束", "取消"):
            old = self.engine.sessions.end(scope)
            return EngineResult("已结束当前的%s局喵。" % (old.game if old else "游戏"))
        res = self.engine.handle(game, arg, scope=scope, user_id=user_id,
                                 name=name, deal_fn=deal_fn)
        result = (res.extra or {}).get("result")
        if result in ("win", "lose", "draw"):
            try:
                self.store.record(scope, game, user_id, result)
            except GroupFunStoreError:
                pass  # 战绩落库失败不影响玩法本身（旁路）
        return res

    def board(self, scope: str, game: str, limit: int = 10) -> str:
        rows = self.store.leaderboard(scope, game, limit)
        if not rows:
            return "这个玩法还没有战绩喵～"
        lines = ["%s 战绩榜：" % game]
        for i, r in enumerate(rows, 1):
            lines.append("%d. %s —— %d胜/%d负/%d平（共%d局）" %
                         (i, r["user_id"], r["wins"], r["losses"], r["draws"], r["plays"]))
        return "\n".join(lines)


# 模块级单例
group_fun_manager = GroupFunManager()
