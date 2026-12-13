"""平衡模拟：无头批量跑局，输出可比对的统计数字。

为什么需要它
------------
"这个数值合不合理"不能靠感觉。改完 ``economy._CONST`` 或 ``ai._AI`` 之后，
跑 50 局、看"平均多少回合结束 / 谁赢得多 / 有几局卡成僵局"，
才有依据说"改好了"还是"改崩了"。

用法
----
    python -m darkforest.tools.balance                     # 默认 20 局，最多 150 回合
    python -m darkforest.tools.balance --games 50 --turns 200
    python -m darkforest.tools.balance --size large --ai hard --out large.csv

输出
----
1. 终端摘要（结束原因分布、各座位胜率、平均终局数据）；
2. 可选 CSV：**一局一行**，方便丢进 Excel 或 pandas 画图。

两个约定
--------
* **种子 = ``seed0 + i``**：同一条命令必须能原样复现，所以不用时间做种子；
* **玩家文明全程挂机**：无头模式没有真人操作，玩家位只做"不动"的对照组，
  这也是最坏情况（真人至少会扩张）。
"""

from __future__ import annotations

import argparse
import csv
import statistics
import sys
from dataclasses import dataclass, field
from pathlib import Path

from ..core import api
from ..core.events import EventBus
from ..core.rules import AI_ENERGY_RATES, MAP_SIZES, PACE_RATES


# ============================================================ 数据结构
@dataclass
class CivStat:
    """单个文明在一局里的终局表现。"""

    civ_id: int
    name: str
    alive: bool
    tiles: int
    peak_tiles: int
    pop: int
    units: int
    peak_units: int
    energy: float


@dataclass
class GameResult:
    """一局的结果。"""

    seed: int
    turns: int
    over: bool
    reason: str
    winner_civ: int | None
    events: int
    civs: list[CivStat] = field(default_factory=list)


# ============================================================ 跑一局
def play_one(size: str, ai: str, pace: str, seed: int,
             max_turns: int, player_ai: bool = False) -> GameResult:
    """跑一局无头对局，返回统计。

    这里刻意**不捕获异常**：如果某局崩了，说明规则层有 bug，
    应该让 balance 直接失败，而不是把脏数据混进统计里。
    """
    g = api.start_game(size, ai, pace, seed=seed)

    issues = api.validate_world(g)
    if issues:
        raise RuntimeError(f"seed={seed} 世界自检失败：{issues[:3]}")

    peak_tiles: dict[int, int] = {c.id: 0 for c in g.civs}
    peak_units: dict[int, int] = {c.id: 0 for c in g.civs}
    bus = EventBus()

    for _ in range(max_turns):
        if g.over:
            break
        bus.emit_many(api.next_turn(g, player_id=0))
        # 玩家位也交给 AI：否则座位 0 永远挂机，座位胜率没法横向比
        if player_ai:
            me = g.player()
            if me is not None and me.alive and not g.over:
                bus.emit_many(api.ai_turn(g, me, player_id=0))
        for c in g.civs:
            peak_tiles[c.id] = max(peak_tiles[c.id], len(g.tiles_of(c.id)))
            peak_units[c.id] = max(peak_units[c.id], len(g.units_of(c.id)))

    # 没打完也要能统计：记为 timeout
    events = bus.drain()
    reason, winner = _read_end(g, events)
    if not g.over:
        reason = "timeout"
        winner = None

    civs = []
    for c in g.civs:
        tiles = g.tiles_of(c.id)
        civs.append(CivStat(
            civ_id=c.id,
            name=c.name,
            alive=c.alive,
            tiles=len(tiles),
            peak_tiles=peak_tiles[c.id],
            pop=sum(t.pop for t in tiles),
            units=len(g.units_of(c.id)),
            peak_units=peak_units[c.id],
            energy=round(c.energy, 1),
        ))

    return GameResult(
        seed=seed,
        turns=g.turn - 1,
        over=g.over,
        reason=reason,
        winner_civ=winner,
        events=len(events),
        civs=civs,
    )


def _read_end(g, events=()) -> tuple[str, int | None]:
    """从结局事件里读"谁赢了、怎么赢的"。

    ③ 的 ``victory.check_victory`` 只发 ``GameEvent.gameover``，**不往 g.logs
    写字典**——所以这里先扫事件，再兼容早期写 g.logs 的版本。
    """
    for ev in reversed(list(events)):
        if str(getattr(ev, "kind", "")) != "gameover":
            continue
        payload = getattr(ev, "payload", None) or {}
        title = str(payload.get("title") or "")
        won = bool(payload.get("win"))
        me = g.player()
        winner = me.id if (won and me is not None) else None
        return title or ("win" if won else "lose"), winner

    for item in reversed(g.logs):
        if isinstance(item, dict) and item.get("kind") == "end":
            return str(item.get("reason", "?")), item.get("winner")
    return "running", None


# ============================================================ 汇总
def summarize(results: list[GameResult]) -> dict[str, object]:
    """把多局结果压成几行能直接看的数字。"""
    n = len(results)
    turns = [r.turns for r in results]
    reasons: dict[str, int] = {}
    for r in results:
        reasons[r.reason] = reasons.get(r.reason, 0) + 1

    seats = max((len(r.civs) for r in results), default=0)
    wins = [0] * seats
    for r in results:
        if r.winner_civ is not None and r.winner_civ < seats:
            wins[r.winner_civ] += 1

    per_civ = []
    for i in range(seats):
        tiles = [r.civs[i].tiles for r in results if i < len(r.civs)]
        units = [r.civs[i].units for r in results if i < len(r.civs)]
        alive = sum(1 for r in results if i < len(r.civs) and r.civs[i].alive)
        per_civ.append({
            "seat": i,
            "win_rate": wins[i] / n if n else 0.0,
            "alive_rate": alive / n if n else 0.0,
            "avg_tiles": statistics.fmean(tiles) if tiles else 0.0,
            "avg_units": statistics.fmean(units) if units else 0.0,
        })

    return {
        "games": n,
        "turns_mean": statistics.fmean(turns) if turns else 0.0,
        "turns_min": min(turns) if turns else 0,
        "turns_max": max(turns) if turns else 0,
        "reasons": reasons,
        "seats": per_civ,
        "avg_events": statistics.fmean([r.events for r in results]) if results else 0.0,
    }


def print_report(summary: dict[str, object], args) -> None:
    print()
    print("=" * 62)
    print(f"平衡模拟 · {summary['games']} 局 · {args.size} · AI {args.ai} · 进度 {args.pace}")
    print(f"回合上限 {args.turns} · 种子 {args.seed0}..{args.seed0 + int(summary['games']) - 1}")
    print("=" * 62)

    print(f"\n平均结束回合：{summary['turns_mean']:.1f}  "
          f"（最短 {summary['turns_min']} / 最长 {summary['turns_max']}）")
    print(f"平均事件数：{summary['avg_events']:.0f}")

    print("\n结局分布：")
    n = int(summary["games"]) or 1
    for reason, cnt in sorted(summary["reasons"].items(), key=lambda kv: -kv[1]):
        bar = "█" * max(1, round(cnt / n * 28))
        print(f"  {reason:<12} {cnt:>3} 局  {cnt / n:>5.0%}  {bar}")

    print("\n各座位：")
    print(f"  {'座位':<4} {'胜率':>6} {'存活率':>7} {'平均领地':>9} {'平均舰队':>9}")
    for s in summary["seats"]:
        print(f"  {s['seat']:<4} {s['win_rate']:>6.1%} {s['alive_rate']:>7.1%} "
              f"{s['avg_tiles']:>9.1f} {s['avg_units']:>9.1f}")
    print()


# ============================================================ CSV
def write_csv(results: list[GameResult], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    seats = max((len(r.civs) for r in results), default=0)
    header = ["seed", "turns", "reason", "winner", "events"]
    for i in range(seats):
        header += [f"c{i}_tiles", f"c{i}_peak_tiles", f"c{i}_pop",
                   f"c{i}_units", f"c{i}_peak_units", f"c{i}_energy", f"c{i}_alive"]

    with path.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(header)
        for r in results:
            row = [r.seed, r.turns, r.reason,
                   "" if r.winner_civ is None else r.winner_civ, r.events]
            for i in range(seats):
                if i < len(r.civs):
                    c = r.civs[i]
                    row += [c.tiles, c.peak_tiles, c.pop, c.units,
                            c.peak_units, c.energy, int(c.alive)]
                else:
                    row += ["", "", "", "", "", "", ""]
            w.writerow(row)
    print(f"CSV 已写入：{path}")


# ============================================================ CLI
def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="python -m darkforest.tools.balance",
        description="无头批量对局，输出平衡统计",
    )
    p.add_argument("--games", type=int, default=20, help="跑多少局（默认 20）")
    p.add_argument("--turns", type=int, default=150, help="每局回合上限（默认 150）")
    p.add_argument("--size", default="medium", choices=sorted(MAP_SIZES))
    p.add_argument("--ai", default="normal", choices=sorted(AI_ENERGY_RATES))
    p.add_argument("--pace", default="normal", choices=sorted(PACE_RATES))
    p.add_argument("--seed0", type=int, default=1000, help="起始种子（默认 1000）")
    p.add_argument("--out", type=Path, default=None, help="写出 CSV 的路径")
    p.add_argument("--player-ai", action="store_true",
                   help="玩家位也交给 AI（座位公平性对比用）")
    p.add_argument("--json", action="store_true", help="额外打印 JSON 摘要")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.games <= 0:
        print("--games 必须大于 0", file=sys.stderr)
        return 2

    results: list[GameResult] = []
    for i in range(args.games):
        seed = args.seed0 + i
        results.append(play_one(args.size, args.ai, args.pace, seed, args.turns,
                                player_ai=args.player_ai))

    summary = summarize(results)
    print_report(summary, args)

    if args.json:
        import json
        print(json.dumps(summary, ensure_ascii=False, indent=2))

    if args.out:
        write_csv(results, args.out)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
