# -*- coding: utf-8 -*-
"""group_fun/engine.py —— 群聊玩法纯逻辑引擎（零依赖、可裸单测）。

设计原则（对齐本项目红线）
--------------------------
* **零 LLM**：全部确定性规则 + 内置题库，不 import 任何模型/网络模块。
* **零主包依赖**：不 import nonebot / config / 任何其他子包，函数式接口，
  输入文本 + 会话态，输出文本，交给外层 handler 发送。
* **会话态内存 + TTL**：和 game_tools/games.py 一致，重启即散、无副作用
  （OPS-02 持久数据声明）；需要留痕的战绩由 store.py 落库真列。
* **单一真源**：命令识别、玩法清单、帮助文本集中在 registry.py，engine
  只做"给定玩法 + 输入 → 输出"的计算。

对外只有一个入口：:func:`GroupFunEngine.handle`，返回 ``EngineResult``。
"""
from __future__ import annotations

import datetime as _dt
import random
import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from . import data as D

_TTL = 900.0  # 15 分钟无操作自动结束（对齐 game_tools/games.py）

# ------------------------------------------------------------------ 结果类型
@dataclass
class EngineResult:
    """引擎输出。text 为回复正文；extra 为可选结构化数据（按钮/卡片由外层决定）。"""
    text: str
    ok: bool = True
    extra: dict[str, Any] = field(default_factory=dict)


# ------------------------------------------------------------------ 会话态
@dataclass
class _Session:
    game: str
    ts: float
    state: dict[str, Any] = field(default_factory=dict)


class SessionStore:
    """按 scope（群/私聊）隔离的会话容器，惰性 TTL 清理。"""
    def __init__(self) -> None:
        self._data: dict[str, _Session] = {}

    def get(self, scope: str, game: str | None = None) -> _Session | None:
        s = self._data.get(scope)
        if not s:
            return None
        if time.time() - s.ts > _TTL:
            self._data.pop(scope, None)
            return None
        if game is not None and s.game != game:
            return None
        s.ts = time.time()
        return s

    def start(self, scope: str, game: str, **state: Any) -> _Session:
        s = _Session(game=game, ts=time.time(), state=dict(state))
        self._data[scope] = s
        return s

    def end(self, scope: str) -> _Session | None:
        return self._data.pop(scope, None)

    def ttl_cleanup(self) -> int:
        now = time.time()
        dead = [k for k, s in self._data.items() if now - s.ts > _TTL]
        for k in dead:
            self._data.pop(k, None)
        return len(dead)


# ------------------------------------------------------------------ 骰子表达式
_DICE_RE = re.compile(r"^\s*(\d*)d(\d+)\s*([+-]\s*\d+)?\s*$", re.I)


def roll_dice(expr: str) -> EngineResult:
    """TRPG 骰子：``d20`` / ``2d6+3`` / ``3d8-1``。防滥用：骰数≤20、面数≤1000。"""
    m = _DICE_RE.match(expr or "")
    if not m:
        return EngineResult("骰子表达式看不懂喵～用法：骰 d20 / 骰 2d6+3 / 骰 3d8-1", ok=False)
    n = int(m.group(1)) if m.group(1) else 1
    sides = int(m.group(2))
    mod = int(m.group(3).replace(" ", "")) if m.group(3) else 0
    if not (1 <= n <= 20 and 2 <= sides <= 1000):
        return EngineResult("骰子参数要在：1~20 个、面数 2~1000 之间喵。", ok=False)
    rolls = [random.randint(1, sides) for _ in range(n)]
    total = sum(rolls) + mod
    detail = "+".join(str(x) for x in rolls)
    if mod:
        detail += ("+%d" % mod) if mod > 0 else str(mod)
    text = "🎲 %s = [%s] = %d" % (expr.strip(), detail, total)
    if n == 1:
        text = "🎲 d%d = %d" % (sides, rolls[0])
    return EngineResult(text, extra={"rolls": rolls, "total": total})


# ------------------------------------------------------------------ 猜拳
_RPS = {"石头": 0, "剪刀": 1, "布": 2}
_RPS_ALIAS = {"石": "石头", "剪": "剪刀", "布": "布", "拳头": "石头", "锤": "石头"}
_RPS_NAME = ("石头", "剪刀", "布")


def rps(choice: str) -> EngineResult:
    c = _RPS_ALIAS.get((choice or "").strip(), (choice or "").strip())
    if c not in _RPS:
        return EngineResult("出石头、剪刀还是布呀？例：猜拳 石头", ok=False)
    mine = random.randrange(3)
    you = _RPS[c]
    # 0石头 1剪刀 2布；石头赢剪刀、剪刀赢布、布赢石头
    if you == mine:
        verdict, result = "平局！", "draw"
    elif (you - mine) % 3 == 1:
        verdict, result = "你赢了喵～🎉", "win"
    else:
        verdict, result = "我赢了，你输了喵～😼", "lose"
    text = "✊✌️🖐️ 你出【%s】，我出【%s】——%s" % (_RPS_NAME[you], _RPS_NAME[mine], verdict)
    return EngineResult(text, extra={"result": result, "you": c, "mine": _RPS_NAME[mine]})


# ------------------------------------------------------------------ 题库抽取类
def _pick_from(seq: list, what: str) -> EngineResult:
    if not seq:
        return EngineResult("%s题库是空的喵。" % what, ok=False)
    return EngineResult(random.choice(seq))


def truth_or_dare(kind: str) -> EngineResult:
    if kind in ("真心话", "truth", "真"):
        return _pick_from(D.TRUTHS, "真心话")
    if kind in ("大冒险", "dare", "险"):
        return _pick_from(D.DARES, "大冒险")
    return EngineResult("说「真心话」或「大冒险」喵～", ok=False)


def riddle_start(scope: str, store: SessionStore) -> EngineResult:
    q, ans = random.choice(D.RIDDLES)
    store.start(scope, "riddle", question=q, answer=ans, asked_at=time.time())
    return EngineResult("🧩 谜语来了：\n%s\n\n用「猜答案 <你的答案>」作答。" % q)


def riddle_guess(scope: str, guess: str, store: SessionStore) -> EngineResult:
    s = store.get(scope, "riddle")
    if not s:
        return EngineResult("还没有谜语在进行中喵，发「谜语」开一题。", ok=False)
    g = (guess or "").strip()
    if not g:
        return EngineResult("要给出你的答案喵～", ok=False)
    answers = [a.strip() for a in re.split(r"[/／]", s.state["answer"])]
    hit = any(a == g or a in g or g in a for a in answers if a)
    store.end(scope)
    if hit:
        return EngineResult("🎉 答对啦！答案是【%s】。再来一题发「谜语」。" % s.state["answer"],
                            extra={"result": "win"})
    return EngineResult("❌ 不对喵～答案是【%s】。再来一题发「谜语」。" % s.state["answer"],
                        extra={"result": "lose"})


def answer_book(question: str) -> EngineResult:
    ans = random.choice(D.ANSWER_BOOK)
    head = "🔮 答案之书说：\n%s" % ans
    if question.strip():
        head = "🔮 关于「%s」，答案之书说：\n%s" % (question.strip()[:40], ans)
    return EngineResult(head)


def daily_quote(day: str | None = None) -> EngineResult:
    """按日期确定性取签：同一天全群同一句（可重复挑战不刷屏）。"""
    d = day or _dt.date.today().isoformat()
    idx = sum(ord(c) for c in d) % len(D.DAILY_QUOTES)
    return EngineResult("☀️ 今日一言（%s）：\n%s" % (d, D.DAILY_QUOTES[idx]),
                        extra={"quote": D.DAILY_QUOTES[idx]})


def fortune_slip() -> EngineResult:
    title, text = random.choice(D.FORTUNE_SLIPS)
    return EngineResult("🎴 %s\n%s" % (title, text), extra={"title": title})


def brain_teaser_start(scope: str, store: SessionStore) -> EngineResult:
    q, ans = random.choice(D.BRAIN_TEASERS)
    store.start(scope, "brain", question=q, answer=ans, asked_at=time.time())
    return EngineResult("🧠 脑筋急转弯：\n%s\n\n用「猜答案 <你的答案>」作答。" % q)


def brain_teaser_guess(scope: str, guess: str, store: SessionStore) -> EngineResult:
    s = store.get(scope, "brain")
    if not s:
        return EngineResult("还没有脑筋急转弯在进行中喵，发「急转弯」开一题。", ok=False)
    g = (guess or "").strip()
    if not g:
        return EngineResult("要给出你的答案喵～", ok=False)
    answers = [a.strip() for a in re.split(r"[/／]", s.state["answer"])]
    hit = any(a == g or (len(g) >= 2 and (a in g or g in a)) for a in answers if a)
    store.end(scope)
    if hit:
        return EngineResult("🎉 猜中啦！答案是【%s】。" % s.state["answer"], extra={"result": "win"})
    return EngineResult("❌ 没猜中～答案是【%s】。" % s.state["answer"], extra={"result": "lose"})


# ------------------------------------------------------------------ 飞花令
def feihua_start(scope: str, key: str, store: SessionStore) -> EngineResult:
    key = (key or "").strip()
    if not key:
        key = random.choice(list(D.FEIHUA_VERSES.keys()))
    if key not in D.FEIHUA_VERSES:
        return EngineResult("这个字我这儿没有诗句库喵，换个字试试：%s"
                            % "、".join(D.FEIHUA_VERSES.keys()), ok=False)
    first = random.choice(D.FEIHUA_VERSES[key])
    store.start(scope, "feihua", key=key, used=[first], round=1)
    return EngineResult("🌸 飞花令·【%s】\n我先来：%s\n\n你也接一句含「%s」的诗句（用「接 <诗句>」）。"
                        % (key, first, key))


def feihua_play(scope: str, verse: str, store: SessionStore) -> EngineResult:
    s = store.get(scope, "feihua")
    if not s:
        return EngineResult("还没有飞花令在进行中喵，发「飞花令 月」开局。", ok=False)
    v = (verse or "").strip()
    key = s.state["key"]
    if not v:
        return EngineResult("要接一句诗喵～", ok=False)
    if key not in v:
        return EngineResult("这句里没有「%s」字喵，换一句～" % key, ok=False)
    if v in s.state["used"]:
        return EngineResult("这句已经用过啦，换一句～", ok=False)
    s.state["used"].append(v)
    s.state["round"] += 1
    # 机器人接一句库中没用过的
    pool = [x for x in D.FEIHUA_VERSES[key] if x not in s.state["used"]]
    if not pool:
        store.end(scope)
        return EngineResult("👍 好句！我库里的含「%s」诗句都被你接光了，你赢啦～" % key,
                            extra={"result": "win"})
    nxt = random.choice(pool)
    s.state["used"].append(nxt)
    return EngineResult("👍 接得好！我接：%s\n\n轮到你（第%d轮），继续～" % (nxt, s.state["round"]))


# ------------------------------------------------------------------ 谁是卧底（群多人版）
def spy_start(scope: str, store: SessionStore) -> EngineResult:
    civ, spy = random.choice(D.SPY_WORD_PAIRS)
    store.start(scope, "spy", civ=civ, spy=spy, votes={}, players=set(), phase="join")
    return EngineResult("🕵️ 谁是卧底开局！\n词对已就绪。想玩的群友发「卧底 加入」报名（至少3人）。\n"
                        "报名完发「卧底 发词」，我会私发各自的词。")


def spy_join(scope: str, user_id: str, name: str, store: SessionStore) -> EngineResult:
    s = store.get(scope, "spy")
    if not s:
        return EngineResult("还没有卧底局喵，发「卧底」开局。", ok=False)
    if s.state["phase"] != "join":
        return EngineResult("已经发过词啦，这局报名结束了喵。", ok=False)
    s.state["players"].add(user_id)
    s.state.setdefault("names", {})[user_id] = name or str(user_id)
    return EngineResult("✅ %s 已加入（当前%d人）。" % (name or user_id, len(s.state["players"])))


def spy_deal(scope: str, store: SessionStore, deal_fn: Callable[[str, str], None] | None = None) -> EngineResult:
    """发词：把词私发每位玩家。deal_fn(uid, text) 由外层注入（走私聊发送）。"""
    s = store.get(scope, "spy")
    if not s:
        return EngineResult("还没有卧底局喵，发「卧底」开局。", ok=False)
    players = list(s.state["players"])
    if len(players) < 3:
        return EngineResult("至少要3个人才能开卧底局喵，现在只有%d人。" % len(players), ok=False)
    spy_uid = random.choice(players)
    for uid in players:
        word = s.state["spy"] if uid == spy_uid else s.state["civ"]
        if deal_fn:
            deal_fn(uid, "🕵️ 你这局的词是：【%s】。请描述它，但别说出来。" % word)
    s.state["spy_uid"] = spy_uid
    s.state["phase"] = "describe"
    s.state["votes"] = {}
    names = s.state.get("names", {})
    return EngineResult("📩 词已私发完毕（%d人）。大家轮流描述自己的词，别点破！\n"
                        "描述完发「卧底 投 <玩家名>」投票。"
                        % len(players), extra={"players": [names.get(p, p) for p in players]})


def spy_vote(scope: str, target: str, store: SessionStore) -> EngineResult:
    s = store.get(scope, "spy")
    if not s or s.state["phase"] != "describe":
        return EngineResult("还没有进入投票阶段喵，先发「卧底 发词」。", ok=False)
    names = s.state.get("names", {})
    hits = [uid for uid, nm in names.items() if nm == target or str(uid) == target]
    if not hits:
        return EngineResult("没找到叫「%s」的玩家喵。" % target, ok=False)
    s.state["votes"][hits[0]] = s.state["votes"].get(hits[0], 0) + 1
    return EngineResult("🗳️ 已投给 %s（本轮%d票）。全员投完发「卧底 揭晓」。" %
                        (target, sum(s.state["votes"].values())))


def spy_reveal(scope: str, store: SessionStore) -> EngineResult:
    s = store.get(scope, "spy")
    if not s or s.state["phase"] != "describe":
        return EngineResult("还没有卧底局可揭晓喵。", ok=False)
    votes = s.state["votes"]
    spy_uid = s.state["spy_uid"]
    names = s.state.get("names", {})
    if not votes:
        return EngineResult("还没人投票喵，先「卧底 投 <玩家名>」。", ok=False)
    top_uid = max(votes, key=lambda k: votes[k])
    caught = top_uid == spy_uid
    store.end(scope)
    spy_name = names.get(spy_uid, str(spy_uid))
    text = ("🔍 揭晓！卧底是【%s】（词：%s），平民词：%s。\n"
            % (spy_name, s.state["spy"], s.state["civ"]))
    text += ("🎉 大家抓对了卧底！" if caught else "😼 卧底溜了，平民惜败～")
    return EngineResult(text, extra={"result": "win" if caught else "lose"})


# ------------------------------------------------------------------ 海龟汤
def turtle_start(scope: str, store: SessionStore) -> EngineResult:
    soup = random.choice(D.TURTLE_SOUPS)
    store.start(scope, "turtle", soup=soup, asks=0, clues_hit=set(), phase="ask")
    return EngineResult("🐢 海龟汤开局！\n汤面：%s\n\n"
                        "用「问 <你的问题>」提问，我只答是/不是/无关；"
                        "用「猜汤 <你的猜测>」揭底。" % soup["surface"])


def turtle_ask(scope: str, question: str, store: SessionStore) -> EngineResult:
    s = store.get(scope, "turtle")
    if not s or s.state["phase"] != "ask":
        return EngineResult("还没有海龟汤在进行中喵，发「海龟汤」开局。", ok=False)
    q = (question or "").strip()
    if not q:
        return EngineResult("要提问喵～", ok=False)
    s.state["asks"] += 1
    soup = s.state["soup"]
    # 命中线索词 → 答"是"；明确否定词 → "不是"；否则"无关"。全确定性，无模型。
    hit = [c for c in soup["clues"] if c in q]
    if hit:
        s.state["clues_hit"].update(hit)
        return EngineResult("✅ 是！（线索：%s）已问%d次。" % ("、".join(hit), s.state["asks"]))
    if any(k in q for k in ("不是", "没有", "会不会", "他是不是", "她是不是")):
        return EngineResult("❌ 不是。已问%d次。" % s.state["asks"])
    if s.state["asks"] >= 15:
        return EngineResult("⚠️ 已经问满15次啦，提示：这几个方向很关键——%s。"
                            % "、".join(soup["clues"][:3]))
    return EngineResult("➖ 无关。已问%d次。" % s.state["asks"])


def turtle_guess(scope: str, guess: str, store: SessionStore) -> EngineResult:
    s = store.get(scope, "turtle")
    if not s or s.state["phase"] != "ask":
        return EngineResult("还没有海龟汤在进行中喵，发「海龟汤」开局。", ok=False)
    g = (guess or "").strip()
    soup = s.state["soup"]
    hit = [c for c in soup["clues"] if c in g]
    store.end(scope)
    if len(hit) >= 2:
        return EngineResult("🎉 接近真相！汤底是：\n%s\n\n（你命中了 %s）"
                            % (soup["truth"], "、".join(hit)), extra={"result": "win"})
    return EngineResult("😼 还差一点～汤底揭晓：\n%s" % soup["truth"], extra={"result": "lose"})


# ------------------------------------------------------------------ 随机点名
def pick_one(candidates: list[str], reason: str = "") -> EngineResult:
    uniq = []
    for c in candidates:
        c = c.strip()
        if c and c not in uniq:
            uniq.append(c)
    if not uniq:
        return EngineResult("没有可点名的对象喵，发「点名 甲 乙 丙」。", ok=False)
    who = random.choice(uniq)
    head = ("🎯 %s" % reason) if reason else "🎯 点名结果"
    return EngineResult("%s：**%s**（共%d人里抽中）" % (head, who, len(uniq)), extra={"picked": who})


# ------------------------------------------------------------------ 幸运抽奖
_PRIZES: list[tuple[str, int]] = [
    ("谢谢参与", 40), ("喵币×10", 25), ("喵币×50", 15),
    ("一张体验卡", 10), ("神秘福袋", 7), ("大奖·限定头衔", 3),
]


def lottery() -> EngineResult:
    total = sum(w for _, w in _PRIZES)
    r = random.randint(1, total)
    acc = 0
    prize = _PRIZES[-1][0]
    for name, w in _PRIZES:
        acc += w
        if r <= acc:
            prize = name
            break
    return EngineResult("🎁 抽奖结果：**%s**" % prize, extra={"prize": prize})


# ------------------------------------------------------------------ 引擎入口
class GroupFunEngine:
    """统一入口：把 registry 解析出的 (玩法, 参数) 交给对应规则函数。"""
    def __init__(self) -> None:
        self.sessions = SessionStore()

    def handle(self, game: str, arg: str, scope: str = "default",
               user_id: str = "0", name: str = "",
               deal_fn: Callable[[str, str], None] | None = None) -> EngineResult:
        g = game.lower()
        if g == "骰子" or g == "dice":
            return roll_dice(arg)
        if g == "猜拳" or g == "rps":
            return rps(arg)
        if g == "真心话" or g == "大冒险":
            return truth_or_dare(g)
        if g == "谜语":
            return riddle_start(scope, self.sessions) if not arg else riddle_guess(scope, arg, self.sessions)
        if g in ("猜答案", "猜谜底", "answer"):
            cur = self.sessions.get(scope)
            if cur and cur.game == "riddle":
                return riddle_guess(scope, arg, self.sessions)
            if cur and cur.game == "brain":
                return brain_teaser_guess(scope, arg, self.sessions)
            return EngineResult("没有待猜的题目喵，先发「谜语」或「急转弯」。", ok=False)
        if g == "答案之书":
            return answer_book(arg)
        if g == "今日一言":
            return daily_quote()
        if g == "运势签":
            return fortune_slip()
        if g == "脑筋急转弯" or g == "急转弯":
            return brain_teaser_start(scope, self.sessions) if not arg else brain_teaser_guess(scope, arg, self.sessions)
        if g == "飞花令":
            return feihua_start(scope, arg, self.sessions)
        if g == "接":
            return feihua_play(scope, arg, self.sessions)
        if g == "卧底":
            sub = (arg or "").strip()
            if not sub or sub == "开局":
                return spy_start(scope, self.sessions)
            if sub == "加入":
                return spy_join(scope, user_id, name, self.sessions)
            if sub in ("发词", "开始", "发"):
                return spy_deal(scope, self.sessions, deal_fn)
            if sub.startswith("投"):
                return spy_vote(scope, sub[1:].strip(), self.sessions)
            if sub in ("揭晓", "结算", "结果"):
                return spy_reveal(scope, self.sessions)
            return EngineResult("卧底玩法：卧底 / 卧底 加入 / 卧底 发词 / 卧底 投 <名字> / 卧底 揭晓", ok=False)
        if g == "海龟汤":
            sub = (arg or "").strip()
            if not sub or sub == "开局":
                return turtle_start(scope, self.sessions)
            if sub.startswith("问"):
                return turtle_ask(scope, sub[1:].strip(), self.sessions)
            if sub.startswith("猜"):
                return turtle_guess(scope, sub[1:].strip(), self.sessions)
            return EngineResult("海龟汤玩法：海龟汤 / 问 <问题> / 猜汤 <猜测>", ok=False)
        if g == "点名":
            parts = (arg or "").split()
            reason = ""
            if parts and parts[0].startswith("为"):
                reason = parts.pop(0)[1:] + "点名"
            return pick_one(parts, reason)
        if g == "抽奖":
            return lottery()
        return EngineResult("未知玩法：%s" % game, ok=False)


# 模块级单例（和 games.py / checkin 一致）
engine = GroupFunEngine()
