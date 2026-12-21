"""命令行入口。

    python -m darkforest              # 启动图形界面（需要 pygame-ce）
    python -m darkforest --demo          # 用迷你世界启动，不依赖世界生成
    python -m darkforest --launcher      # 先打开游戏启动器
    python -m darkforest --tutorial      # 重新进入新手教程
    python -m darkforest --smoke         # 无头自检，CI 用（零第三方依赖）
    python -m darkforest --headless 20  # 无头跑 20 回合（M2 之后才有意义）
"""

from __future__ import annotations

import argparse
import contextlib
import logging
import os
import sys
import traceback
from pathlib import Path

from . import __version__


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="darkforest",
        description="三体纪元·黑暗森林 —— Python 复刻版",
    )
    p.add_argument("--smoke", action="store_true",
                   help="无头自检：构造迷你世界、跑事件链路、校验接口契约")
    p.add_argument("--demo", action="store_true",
                   help="用内置迷你世界启动图形界面（不需要世界生成器）")
    p.add_argument("--launcher", action="store_true", help="先打开游戏启动器")
    p.add_argument("--tutorial", action="store_true", help="重新进入新手教程关卡")
    p.add_argument("--headless", type=int, metavar="N", default=None,
                   help="无头模拟 N 个回合")
    p.add_argument("--selfcheck", type=int, metavar="N", default=None,
                   help="世界生成自检：用 N 个不同种子各造一张图并检查（02 号文档要求 200）")
    p.add_argument("--size", default="medium",
                   choices=["small", "medium", "large", "huge"],
                   help="地图档位")
    p.add_argument("--difficulty", default="normal",
                   choices=["low", "normal", "hard", "brutal", "doom"], help="电脑难度")
    p.add_argument("--pace", default="normal",
                   choices=["slow", "slower", "normal", "faster", "fast"], help="游戏进程")
    p.add_argument("--server", action="store_true", help="启动联机中继服务器")
    p.add_argument("--host", default="0.0.0.0", help="中继监听地址")
    p.add_argument("--port", type=int, default=8787, help="中继监听端口")
    p.add_argument("--seed", type=int, default=0, help="随机种子")
    p.add_argument("--version", action="version", version=f"darkforest {__version__}")
    return p


def main(argv: list[str] | None = None) -> int:
    _configure_packaged_logging()
    # Windows 的默认控制台是 GBK，打印 "⚠" 这类符号会直接抛 UnicodeEncodeError。
    # 这里让标准输出"编不出来就用问号代替"，宁可少个符号，也不要让自检崩在打印上。
    for stream in (sys.stdout, sys.stderr):
        with contextlib.suppress(AttributeError, ValueError):
            stream.reconfigure(errors="replace")

    args = build_parser().parse_args(argv)

    if args.server:
        return cmd_server(args.host, args.port)
    if args.smoke:
        return cmd_smoke()
    if args.headless is not None:
        return cmd_headless(args.headless, args.size, args.seed, args.difficulty, args.pace)
    if args.selfcheck is not None:
        return cmd_selfcheck(args.selfcheck, args.size, args.seed)
    if args.launcher:
        from .ui.launcher import run_launcher

        if not run_launcher():
            return 0
    return cmd_gui(demo=args.demo, seed=args.seed, size=args.size,
                   difficulty=args.difficulty, pace=args.pace, force_tutorial=args.tutorial)


def _configure_packaged_logging() -> None:
    if not getattr(sys, "frozen", False):
        return
    root = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "DarkForest" / "logs"
    root.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(filename=root / "darkforest.log", level=logging.INFO,
                        encoding="utf-8", format="%(asctime)s %(levelname)s %(message)s")
    previous_hook = sys.excepthook

    def log_exception(kind, value, trace) -> None:
        logging.error("未处理异常", exc_info=(kind, value, trace))
        previous_hook(kind, value, trace)

    sys.excepthook = log_exception


# ---------------------------------------------------------------- 自检
def cmd_smoke() -> int:
    """CI 用。任何一步失败立即返回非零，并打印出在哪一步。"""
    from .core import api
    from .core.demo import demo_events, make_demo_game
    from .core.events import EventBus
    from .core.hex import dist, iter_map_cells, map_cell_count, pixel, pixel_to_hex
    from .core.rules import UNIT_TYPES
    from .core.save import dumps
    from .core.state import Income

    steps: list[tuple[str, bool, str]] = []

    def check(name: str, cond: bool, detail: str = "") -> None:
        steps.append((name, cond, detail))

    # 1) 世界
    try:
        g = make_demo_game(seed=7)
        check("demo 世界已构造", True, f"{len(g.tiles)} 格")
    except Exception:
        traceback.print_exc()
        print("[FAIL] demo 世界构造失败")
        return 1

    check("格子数符合公式", len(g.tiles) == map_cell_count(5),
          f"期望 {map_cell_count(5)}，实际 {len(g.tiles)}")
    check("星系数量", len(g.galaxies) == 2, f"{len(g.galaxies)} 个")
    check("文明数量", len(g.civs) == 2, f"{len(g.civs)} 个")
    check("单位都站在格子上",
          all((u.q, u.r) in g.tiles for u in g.units), f"{len(g.units)} 个单位")
    check("单位的主人都存在",
          all(g.civ(u.civ_id) is not None for u in g.units), "")
    check("恒星存在", any(t.kind == "star" for t in g.tiles.values()), "")

    # 2) 几何往返
    bad = [c for c in iter_map_cells(5)
           if pixel_to_hex(*pixel(*c)) != c]
    check("pixel→hex 往返无误差", not bad, f"{len(bad)} 个失败")
    check("距离对称", dist(0, 0, 3, -2) == dist(3, -2, 0, 0), "")
    check("自身距离为 0", dist(2, -1, 2, -1) == 0, "")

    # 3) 事件链路
    bus = EventBus()
    bus.emit(*demo_events())
    drained = bus.drain()
    check("事件总线收发正常", len(drained) == 3, f"收到 {len(drained)} 条")
    check("事件有分类", all(ev.kind for ev in drained), "")
    check("drain 后队列为空", bus.peek() == [], "")

    # 4) ② 内核：世界生成 → 回合推进 → 存档往返
    try:
        fresh = api.start_game("small", "normal", "normal", seed=11)
    except Exception:
        traceback.print_exc()
        print("[FAIL] start_game 失败")
        return 1

    check("start_game 造出世界", len(fresh.civs) >= 3, f"{len(fresh.civs)} 个文明")
    check("地图格子数符合公式",
          len(fresh.tiles) == map_cell_count(fresh.map_r),
          f"R={fresh.map_r} 期望 {map_cell_count(fresh.map_r)}，实际 {len(fresh.tiles)}")
    problems = api.validate_world(fresh)
    check("世界自检没有毛病", problems == [], "；".join(problems[:3]))
    check("每个文明的老家都在星系表里",
          all(0 <= c.home_gal < len(fresh.galaxies) for c in fresh.civs), "")

    turn_before = fresh.turn
    api.next_turn(fresh)
    check("next_turn 推进了一回合", fresh.turn == turn_before + 1,
          f"{turn_before} → {fresh.turn}")

    text1 = dumps(fresh)
    text2 = dumps(api.from_json(api.to_json(fresh)))
    check("存→读→再存 文本完全一致", text1 == text2,
          f"{len(text1)} 字节")

    # 5) ③ 规则层：产出算得出来、移动力铺得开、战力公式对得上
    try:
        inc = api.civ_income(g, g.civs[0])
        check("③ 产出算得出来", isinstance(inc, Income) and inc.prod >= 0,
              f"prod={inc.prod:.0f} sci={inc.sci:.0f} cul={inc.cul:.0f}")
    except Exception:
        traceback.print_exc()
        check("③ 产出算得出来", False, "抛异常了")

    probe = g.units[0]
    reach = api.reach_map(g, probe)
    check("③ 移动力铺得开", bool(reach), f"{len(reach)} 格可达")
    stat = UNIT_TYPES[probe.type]
    want = stat.combat * (0.3 + 0.7 * probe.hp / 100.0)
    check("③ 战力公式对得上", abs(api.power(probe) - want) < 1e-9,
          f"{api.power(probe):.2f}")

    for name in ("civ_income", "ai_turn", "snapshot_for"):
        fn = getattr(api, name)
        check(f"api.{name} 已导出", callable(fn), "")

    # 6) 汇总
    failed = [s for s in steps if not s[1]]
    print(f"darkforest {__version__} · smoke")
    print("-" * 58)
    for name, ok, detail in steps:
        mark = "ok  " if ok else "FAIL"
        print(f"  [{mark}] {name}" + (f"  ({detail})" if detail else ""))
    print("-" * 58)
    print(f"{len(steps) - len(failed)}/{len(steps)} 项通过")
    return 0 if not failed else 1


# ---------------------------------------------------------------- 无头
def cmd_headless(turns: int, size: str, seed: int,
                 difficulty: str = "normal", pace: str = "normal") -> int:
    from .core import api
    from .core.events import EventBus
    from .core.turn import skipped_hooks

    print(f"darkforest {__version__} · headless {turns} 回合 · {size} · seed={seed}")
    g = api.start_game(size, difficulty, pace, seed=seed)
    print(f"  {len(g.galaxies)} 个星系 / {len(g.tiles)} 格 / {len(g.civs)} 个文明")

    bus = EventBus()
    for _ in range(turns):
        bus.emit_many(api.next_turn(g, player_id=0))
        if g.over:
            break

    # bus.drain() 会把事件"取走"，所以先数完再取最后一轮
    total = len(bus.history()) + len(bus.peek())
    print(f"  完成 {g.turn - 1} 回合，{total} 条事件")

    skipped = skipped_hooks()
    if skipped:
        print(f"  [提示] 有 {len(skipped)} 个 ④/⑥ 的步骤还没实现，本回合被跳过：")
        # 按"第N步"里的数字排序，读起来才跟回合流程一个顺序
        def step_no(step: str) -> int:
            digits = "".join(ch for ch in step.split(" ")[0] if ch.isdigit())
            return int(digits) if digits else 99

        for step, times in sorted(skipped.items(), key=lambda kv: step_no(kv[0])):
            print(f"         - {step} ×{times}")
        print("  → 这些归 ④/⑥。② 的流程和 ③ 的规则本身是完整的。")

    player = g.player()
    if player is not None:
        print(f"  玩家 {player.name}：能源 {player.energy:.0f}"
              f" / 地块 {len(g.tiles_of(player.id))} / 部队 {len(g.units_of(player.id))}")
    return 0


# ---------------------------------------------------------------- 世界生成自检
def cmd_selfcheck(count: int, size: str, seed: int) -> int:
    """用很多个不同种子各造一张图，全都要过 ``validate_world``。

    02 号文档的要求是 200 次：世界生成的 bug 往往是"某个种子刚好凑巧"才出现，
    跑一两次看不出来，跑 200 次才有底气。
    """
    from .core import api
    from .core.rules import AI_ENERGY_RATES

    strengths = list(AI_ENERGY_RATES)
    print(f"darkforest {__version__} · 世界生成自检 {count} 次 · {size}")
    bad = 0
    for i in range(count):
        strength = strengths[i % len(strengths)]
        g = api.start_game(size, strength, "normal", seed=seed + i)
        problems = api.validate_world(g)
        if problems:
            bad += 1
            print(f"  [FAIL] 第 {i + 1} 次（seed={seed + i} / {strength}）：")
            for p in problems[:5]:
                print(f"         - {p}")
        if (i + 1) % 50 == 0:
            print(f"  ... 已检查 {i + 1} 张，失败 {bad} 张")

    print(f"  共 {count} 张，失败 {bad} 张")
    return 0 if bad == 0 else 1


# ---------------------------------------------------------------- 中继服务器
def cmd_server(host: str, port: int) -> int:
    from .server.relay import RelayServer

    server = RelayServer(host, port)
    print(f"黑暗森林中继服务器：http://{host}:{server.address[1]}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.httpd.server_close()
    return 0


# ---------------------------------------------------------------- 图形界面
def cmd_gui(demo: bool, seed: int, size: str = "medium",
            difficulty: str = "normal", pace: str = "normal", *,
            force_tutorial: bool = False, profile_path: Path | None = None) -> int:
    os.environ.setdefault("SDL_WINDOWS_DPI_AWARENESS", "permonitorv2")
    try:
        import pygame  # noqa: F401
    except ImportError:
        print("没有安装 pygame。请先执行：")
        print("    pip install pygame-ce")
        print("或者用无头自检：python -m darkforest --smoke")
        return 2

    from .ui.app import run

    if demo:
        from .core.demo import make_demo_game
        return run(make_demo_game(seed=seed), title="黑暗森林 · DEMO")

    from .core import api
    from .profile import PlayerProfile

    def normal_game():
        return api.start_game(size, difficulty, pace, seed=seed)

    profile = PlayerProfile(profile_path)
    tutorial = force_tutorial or profile.needs_tutorial
    if tutorial:
        from .core.tutorial import TutorialGuide, make_tutorial_game

        game = make_tutorial_game(seed=seed)
        guide = TutorialGuide()
    else:
        game = normal_game()
        guide = None
    return run(game, title="黑暗森林 · 新手教程" if tutorial else "黑暗森林",
               tutorial=guide, profile=profile,
               normal_game_factory=normal_game if tutorial else None)


if __name__ == "__main__":
    sys.exit(main())
