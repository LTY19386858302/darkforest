"""无头批量对战与胜率统计。"""

from __future__ import annotations

import argparse
import time
from dataclasses import dataclass

from ..core import api
from ..core.rules import AI_ENERGY_RATES


@dataclass(slots=True)
class BalanceResult:
    games: int
    player_wins: int
    ai_wins: int
    unfinished: int
    average_turns: float
    elapsed: float


def run_games(games: int = 10, difficulty: str = "normal", *, size: str = "small",
              turns: int = 200, seed: int = 0) -> BalanceResult:
    if games < 1 or turns < 1:
        raise ValueError("局数和回合上限必须大于 0")
    if difficulty not in AI_ENERGY_RATES:
        raise ValueError(f"未知难度：{difficulty}")
    started = time.perf_counter()
    player_wins = ai_wins = unfinished = 0
    played_turns = 0
    for index in range(games):
        game = api.start_game(size, difficulty, "normal", seed=seed + index)
        player = game.civ(0)
        if player is not None:
            player.is_player = False
            player.human = False
        for _ in range(turns):
            if game.over:
                break
            api.next_turn(game, player_id=0)
        played_turns += game.turn - 1
        if not game.over:
            unfinished += 1
        elif game.won:
            player_wins += 1
        else:
            ai_wins += 1
    return BalanceResult(
        games=games,
        player_wins=player_wins,
        ai_wins=ai_wins,
        unfinished=unfinished,
        average_turns=played_turns / games,
        elapsed=time.perf_counter() - started,
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m darkforest.tools.balance")
    parser.add_argument("--games", type=int, default=10)
    parser.add_argument("--difficulty", choices=list(AI_ENERGY_RATES), default="normal")
    parser.add_argument("--size", choices=["small", "medium", "large", "huge"], default="small")
    parser.add_argument("--turns", type=int, default=200)
    parser.add_argument("--seed", type=int, default=0)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    result = run_games(args.games, args.difficulty, size=args.size,
                       turns=args.turns, seed=args.seed)
    decided = result.player_wins + result.ai_wins
    ai_rate = result.ai_wins / decided * 100 if decided else 0.0
    player_rate = result.player_wins / decided * 100 if decided else 0.0
    print("难度        局数   电脑胜率   玩家胜率   未分胜负   平均回合   耗时")
    print(f"{args.difficulty:<10} {result.games:>4}   {ai_rate:>7.1f}%   {player_rate:>7.1f}%"
          f"   {result.unfinished:>7}   {result.average_turns:>8.1f}   {result.elapsed:>5.1f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
