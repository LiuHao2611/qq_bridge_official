# -*- coding: utf-8 -*-
"""group_fun/store.py —— 群玩战绩持久化（sqlite3，零主包依赖，可裸单测）。

落库约定（用户红线：玩家数据写真列，不塞 JSON blob）
------------------------------------------------
表 ``stats(scope, game, user_id, wins, losses, draws, plays, updated_at)``
主键 (scope, game, user_id)，每一列都是真实标量列，可 SQL 聚合查排行榜。
* 仅记录**跨会话需要留痕**的数据（胜负/次数）；谜语题目、卧底词、海龟汤进度
  这类临时态仍在 engine.SessionStore 内存里，重启即散，无副作用。
* 不 import nonebot，不 import 主包；db 路径由构造参数注入（外层从 Config 取）。
"""
from __future__ import annotations

import os
import sqlite3
import time


class GroupFunStoreError(Exception):
    """战绩库读写失败。"""


_SCHEMA = """
CREATE TABLE IF NOT EXISTS stats (
    scope      TEXT    NOT NULL,
    game       TEXT    NOT NULL,
    user_id    TEXT    NOT NULL,
    wins       INTEGER NOT NULL DEFAULT 0,
    losses     INTEGER NOT NULL DEFAULT 0,
    draws      INTEGER NOT NULL DEFAULT 0,
    plays      INTEGER NOT NULL DEFAULT 0,
    updated_at REAL    NOT NULL,
    PRIMARY KEY (scope, game, user_id)
);
CREATE INDEX IF NOT EXISTS idx_gfun_rank
    ON stats(scope, game, wins DESC);
"""


class GroupFunStore:
    """战绩存储（单例见外层）。"""

    def __init__(self, db_path: str) -> None:
        self.db_path = db_path
        self._init_db()

    def _conn(self) -> sqlite3.Connection:
        os.makedirs(os.path.dirname(self.db_path) or ".", exist_ok=True)
        con = sqlite3.connect(self.db_path, timeout=10.0)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA busy_timeout=5000")
        return con

    def _init_db(self) -> None:
        try:
            with self._conn() as con:
                con.executescript(_SCHEMA)
        except Exception as e:  # noqa: BLE001
            raise GroupFunStoreError("群玩库初始化失败：%s" % str(e)[:200]) from e

    def record(self, scope: str, game: str, user_id: str, result: str) -> None:
        """记一局结果。result ∈ win / lose / draw；其它值忽略。"""
        if result not in ("win", "lose", "draw"):
            return
        col = {"win": "wins", "lose": "losses", "draw": "draws"}[result]
        try:
            with self._conn() as con:
                con.execute(
                    "INSERT INTO stats(scope,game,user_id,%s,plays,updated_at) "
                    "VALUES(?,?,?,1,1,?) "
                    "ON CONFLICT(scope,game,user_id) DO UPDATE SET "
                    "%s=%s+1, plays=plays+1, updated_at=excluded.updated_at"
                    % (col, col, col),
                    (scope, game, str(user_id), time.time()),
                )
        except Exception as e:  # noqa: BLE001
            raise GroupFunStoreError("战绩落库失败：%s" % str(e)[:200]) from e

    def profile(self, scope: str, game: str, user_id: str) -> dict:
        try:
            with self._conn() as con:
                row = con.execute(
                    "SELECT wins,losses,draws,plays FROM stats "
                    "WHERE scope=? AND game=? AND user_id=?",
                    (scope, game, str(user_id)),
                ).fetchone()
        except Exception as e:  # noqa: BLE001
            raise GroupFunStoreError("战绩读取失败：%s" % str(e)[:200]) from e
        if not row:
            return {"wins": 0, "losses": 0, "draws": 0, "plays": 0}
        return {k: int(row[k]) for k in ("wins", "losses", "draws", "plays")}

    def leaderboard(self, scope: str, game: str, limit: int = 10) -> list[dict]:
        try:
            with self._conn() as con:
                rows = con.execute(
                    "SELECT user_id,wins,losses,draws,plays FROM stats "
                    "WHERE scope=? AND game=? ORDER BY wins DESC, plays DESC LIMIT ?",
                    (scope, game, int(limit)),
                ).fetchall()
        except Exception as e:  # noqa: BLE001
            raise GroupFunStoreError("排行榜读取失败：%s" % str(e)[:200]) from e
        return [dict(r) for r in rows]
