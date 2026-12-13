"""③ 规则层的验收测试。

这份测试的口径是**黄金值**，不是"跑通就行"：
每个数字都是手算过的（式子写在注释里），谁把公式改歪，这里立刻红。

    产出 = 行星基础 + 人口（能源）／人口//2（科研、文化）
    战力 = combat × (0.3 + 0.7 × hp%)
    建造回合 = 基础 → 船坞 −1 → 快速 ceil(/2) → 曲率 +1

demo 世界（``make_demo_game``）的固定盘面，所有黄金值都基于它::

    (0, 0)  恒星        玩家    → 能源 +1
    (1, 0)  类地 人口 3  玩家    → 能源 2+3=5，科研 2+1=3，文化 1
    (0,-1)  海洋 人口 1  玩家    → 能源 1+1=2，科研 3+0=3，文化 0
    (4,-2)  类地 人口 3  三体    → 同上，另加 1.15 的科研倍率
    合计                          能源 8，科研 6，文化 1，人口 4
"""

from __future__ import annotations

import unittest

from darkforest.core import api
from darkforest.core.demo import make_demo_game
from darkforest.core.economy import adopt_policy, pop_cap, tile_label
from darkforest.core.hex import dist
from darkforest.core.rules import (
    ANTENNA_WIN,
    BUILDINGS,
    CEASEFIRE_TURNS,
    FRACTURE_LIFE,
    PLANET_TYPES,
    TECHS,
    UNIT_TYPES,
)
from darkforest.core.state import QueueItem
from darkforest.core.units import spawn_unit

PLAYER = 0
AI = 1

#: demo 里玩家那三格的位置，测试反复要用。
HOME_STAR = (0, 0)
HOME_TERRAN = (1, 0)
HOME_OCEAN = (0, -1)
AI_TERRAN = (4, -2)


class DemoCase(unittest.TestCase):
    """每个用例一局新的 demo 世界，互不污染。"""

    def setUp(self) -> None:
        self.g = make_demo_game(seed=7)
        self.p = self.g.civ(PLAYER)
        self.ai = self.g.civ(AI)
        assert self.p is not None and self.ai is not None


# ====================================================================== 经济
class TestIncome(DemoCase):
    def test_golden_income(self) -> None:
        """黄金基线：8 / 6 / 1，人口 4。"""
        inc = api.civ_income(self.g, self.p)
        self.assertAlmostEqual(inc.prod, 8.0)
        self.assertAlmostEqual(inc.sci, 6.0)
        self.assertAlmostEqual(inc.cul, 1.0)
        self.assertEqual(inc.pop, 4)

    def test_income_is_pure(self) -> None:
        """UI 每帧都调它，它一旦改状态就会和 AI 的估值打架。"""
        before = (self.g.turn, self.p.energy, len(self.g.units),
                  dict(self.p.tech_prog))
        api.civ_income(self.g, self.p)
        api.civ_income(self.g, self.p)
        after = (self.g.turn, self.p.energy, len(self.g.units),
                 dict(self.p.tech_prog))
        self.assertEqual(before, after)

    def test_ai_research_rate_shows_up_in_progress(self) -> None:
        """三体的科研倍率 1.15 不进"产出"，而是乘在**进度**上（产出是面板数字）。"""
        self.assertEqual(api.civ_income(self.g, self.ai).sci, 3.0)
        self.ai.researching = "basics"
        api.process_civ_turn(self.g, self.ai)
        gain = self.ai.sci
        self.assertAlmostEqual(gain, 3.0 * self.ai.tech_rate)

    def test_energy_rate_scales_production(self) -> None:
        self.p.energy_rate = 0.5
        self.assertAlmostEqual(api.civ_income(self.g, self.p).prod, 4.0)

    def test_pace_scales_everything(self) -> None:
        self.g.pace = 0.5
        inc = api.civ_income(self.g, self.p)
        self.assertAlmostEqual(inc.prod, 4.0)
        self.assertAlmostEqual(inc.sci, 3.0)

    def test_tech_bonus_applies(self) -> None:
        """「基础科学」给 +5% 科研：6 × 1.05。"""
        self.p.researched.add("basics")
        self.assertAlmostEqual(api.civ_income(self.g, self.p).sci, 6.0 * 1.05)

    def test_policy_applies_and_can_hurt(self) -> None:
        """「计划经济」+15% 能源、−5% 科研——政策不是白拿的。"""
        self.p.researched.add("tribe")           # 先解锁政策位
        self.p.civics_done.add("tribe")
        adopt_policy(self.g, self.p, "planned")
        inc = api.civ_income(self.g, self.p)
        self.assertAlmostEqual(inc.prod, 8.0 * 1.15)
        self.assertAlmostEqual(inc.sci, 6.0 * 0.95)

    def test_buildings_add_flat_output(self) -> None:
        """研究实验室 +3 科研，写在格子上，拆掉就没了。"""
        self.g.tiles[HOME_TERRAN].buildings.append("research")
        self.assertAlmostEqual(api.civ_income(self.g, self.p).sci, 9.0)

    def test_ruined_and_flattened_planets_pay_nothing(self) -> None:
        self.g.tiles[HOME_TERRAN].ruined = True
        inc = api.civ_income(self.g, self.p)
        self.assertAlmostEqual(inc.prod, 3.0)    # 恒星 1 + 海洋 2
        self.assertAlmostEqual(inc.sci, 3.0)

    def test_pop_cap_reads_planet_type_and_farm(self) -> None:
        t = self.g.tiles[HOME_TERRAN]
        self.assertEqual(pop_cap(self.g, t), PLANET_TYPES["terran"].cap)
        t.buildings.append("farm")
        self.assertEqual(pop_cap(self.g, t), PLANET_TYPES["terran"].cap + 2)

    def test_pop_grows_every_six_turns(self) -> None:
        """第 6 回合（能被 6 整除）才长人口，且不超上限。"""
        self.g.turn = 5
        api.process_civ_turn(self.g, self.p)
        self.assertEqual(self.g.tiles[HOME_TERRAN].pop, 3)

        self.g.turn = 6
        api.process_civ_turn(self.g, self.p)
        self.assertEqual(self.g.tiles[HOME_TERRAN].pop, 4)
        self.assertEqual(self.g.tiles[HOME_OCEAN].pop, 2)

    def test_upkeep_forced_dismantle(self) -> None:
        """能源付不出维护费就拆船，拆完不许欠账。"""
        for _ in range(3):
            spawn_unit(self.g, PLAYER, "probe", HOME_TERRAN[0], HOME_TERRAN[1])
        before = len(self.g.units)
        self.p.energy = -100.0
        api.process_civ_turn(self.g, self.p)
        self.assertGreaterEqual(self.p.energy, 0.0)
        self.assertLess(len(self.g.units), before)

    def test_upkeep_golden_scenario(self) -> None:
        """文档里的例子：20 艘探测器（工资 20），只赚 8 → 拆一艘就够。

        8 − 22 = −14，拆一艘 +40 → 26，停。
        """
        for _ in range(20):
            spawn_unit(self.g, PLAYER, "probe", HOME_TERRAN[0], HOME_TERRAN[1])
        before = len(self.g.units)
        self.p.energy = 0.0
        api.process_civ_turn(self.g, self.p)
        self.assertEqual(len(self.g.units), before - 1)
        self.assertAlmostEqual(self.p.energy, 26.0)

    def test_fast_pace(self) -> None:
        self.g.pace = 1.7
        self.assertAlmostEqual(api.civ_income(self.g, self.p).prod, 8.0 * 1.7)

    def test_full_tech_tree_converts_science(self) -> None:
        """树满了科研不浪费：按 1.5 倍折成能源。"""
        self.p.researched = set(TECHS)
        self.p.researching = None
        energy_before = self.p.energy
        api.process_civ_turn(self.g, self.p)
        self.assertGreater(self.p.energy - energy_before, 8.0)   # 8 产出 + 6×1.5 折算

    def test_tech_progress_accumulates_then_unlocks(self) -> None:
        """科研够数就解锁，并把余量存进银行，不许浪费。"""
        tech = TECHS["basics"]
        self.p.researching = "basics"
        self.p.tech_prog["basics"] = tech.cost - 1.0
        api.process_civ_turn(self.g, self.p)
        self.assertIn("basics", self.p.researched)
        self.assertGreaterEqual(self.p.sci_bank, 0.0)

    def test_tile_label(self) -> None:
        """日志里的地名：``太阳系 Ⅰ``，不是元组。"""
        label = tile_label(self.g, self.g.tiles[HOME_TERRAN])
        self.assertIn("太阳系", label)
        self.assertIn("Ⅰ", label)
        self.assertIn("恒星", tile_label(self.g, self.g.tiles[HOME_STAR]))


# ====================================================================== 建造
class TestBuild(DemoCase):
    def test_turn_order_dock_then_rush(self) -> None:
        """顺序不能换：基础 3 → 船坞 2 → 快速 1。"""
        t = self.g.tiles[HOME_TERRAN]
        self.assertEqual(api.build_turns(self.g, t, "unit", 3, "ship1"), 3)

        t.buildings.append("dock")
        self.assertEqual(api.build_turns(self.g, t, "unit", 3, "ship1"), 2)

        t.rushed["u:ship1"] = True
        self.assertEqual(api.build_turns(self.g, t, "unit", 3, "ship1"), 1)

    def test_rush_without_dock_rounds_up(self) -> None:
        """3 回合快速建 = ceil(3/2) = 2，不是 1。"""
        t = self.g.tiles[HOME_TERRAN]
        t.rushed["u:ship1"] = True
        self.assertEqual(api.build_turns(self.g, t, "unit", 3, "ship1"), 2)

    def test_curvature_adds_one_turn(self) -> None:
        t = self.g.tiles[HOME_TERRAN]
        t.queue = QueueItem(kind="unit", key="ship1", curvature=True)
        self.assertEqual(api.build_turns(self.g, t, "unit", 3, "ship1"), 4)

    def test_all_sixteen_combinations(self) -> None:
        """船坞 × 快速 × 曲率 × 基础回合数 的 16 种组合，手算表逐条对。

        顺序：基础 → 船坞 −1（最少 1）→ 快速 ceil(/2)（最少 1）→ 曲率 +1。
        """
        table = {
            # (船坞, 快速, 曲率): {基础 3: 结果, 基础 4: 结果}
            (False, False, False): {3: 3, 4: 4},
            (True, False, False): {3: 2, 4: 3},
            (False, True, False): {3: 2, 4: 2},
            (True, True, False): {3: 1, 4: 2},
            (False, False, True): {3: 4, 4: 5},
            (True, False, True): {3: 3, 4: 4},
            (False, True, True): {3: 3, 4: 3},
            (True, True, True): {3: 2, 4: 3},
        }
        t = self.g.tiles[HOME_TERRAN]
        for (dock, rush, curv), by_base in table.items():
            for base, want in by_base.items():
                with self.subTest(dock=dock, rush=rush, curv=curv, base=base):
                    t.buildings = ["dock"] if dock else []
                    t.rushed = {"u:ship1": True} if rush else {}
                    t.queue = QueueItem(kind="unit", key="ship1", curvature=curv)
                    self.assertEqual(
                        api.build_turns(self.g, t, "unit", base, "ship1"), want)

    def test_build_gate_blocks_unknown_tech(self) -> None:
        """没研究「材料科学」就盖不了防御工事：一条日志，队列不许动。"""
        t = self.g.tiles[HOME_TERRAN]
        api.begin_build(self.g, t, "building", "defense")
        self.assertIsNone(t.queue)
        self.assertNotIn("materials", self.p.researched)

    def test_begin_build_pays_and_completes(self) -> None:
        """付费 → 排队 → 逐回合推进 → 船真的下水。"""
        t = self.g.tiles[HOME_TERRAN]
        cost = UNIT_TYPES["ship1"].cost
        api.begin_build(self.g, t, "unit", "ship1")
        self.assertAlmostEqual(self.p.energy, 120.0 - cost)
        self.assertEqual(t.queue.key, "ship1")

        for _ in range(UNIT_TYPES["ship1"].turns):
            api.process_civ_turn(self.g, self.p)
        self.assertIsNone(t.queue)
        ships = [u for u in self.g.units if u.type == "ship1"]
        self.assertEqual(len(ships), 1)
        self.assertEqual((ships[0].q, ships[0].r), HOME_TERRAN)

    def test_one_queue_per_tile(self) -> None:
        t = self.g.tiles[HOME_TERRAN]
        api.begin_build(self.g, t, "building", "farm")
        before = self.p.energy
        api.begin_build(self.g, t, "building", "research")
        self.assertAlmostEqual(self.p.energy, before)     # 第二单没扣钱
        self.assertEqual(t.queue.key, "farm")

    def test_rush_costs_three_times(self) -> None:
        """快速建造：研究实验室 40 → 120，正好是开场能源。"""
        t = self.g.tiles[HOME_TERRAN]
        base = BUILDINGS["research"].cost
        api.build_with(self.g, t, "building", "research", rush=True)
        self.assertAlmostEqual(self.p.energy, 120.0 - base * 3)
        self.assertIsNotNone(t.queue)

    def test_rush_refused_when_too_expensive(self) -> None:
        """钱不够就该一分不扣，不是扣成负数。"""
        t = self.g.tiles[HOME_TERRAN]
        api.build_with(self.g, t, "building", "farm", rush=True)
        self.assertAlmostEqual(self.p.energy, 120.0)
        self.assertIsNone(t.queue)

    def test_building_requires_planet(self) -> None:
        star = self.g.tiles[HOME_STAR]
        api.begin_build(self.g, star, "building", "research")
        self.assertIsNone(star.queue)

    def test_no_duplicate_building(self) -> None:
        t = self.g.tiles[HOME_TERRAN]
        t.buildings.append("farm")
        api.begin_build(self.g, t, "building", "farm")
        self.assertIsNone(t.queue)

    def test_only_one_capital_per_civ(self) -> None:
        """行政中心是首都专属，一个文明只能有一座。"""
        self.g.tiles[HOME_OCEAN].buildings.append("capital")
        t = self.g.tiles[HOME_TERRAN]
        api.begin_build(self.g, t, "building", "capital")
        self.assertIsNone(t.queue)


# ====================================================================== 单位
class TestUnits(DemoCase):
    def _probe(self):
        return next(u for u in self.g.units
                    if u.civ_id == PLAYER and u.type == "probe")

    def test_reach_respects_move_budget(self) -> None:
        u = self._probe()
        reach = api.reach_map(self.g, u)
        self.assertTrue(reach)
        self.assertTrue(all(dist(u.q, u.r, q, r) <= u.moves for q, r in reach))
        self.assertNotIn((u.q, u.r), reach)          # 出发格不算"可达"

    def test_dust_costs_two_moves(self) -> None:
        """尘埃地一格算两格——纯 BFS 会算错在这里。"""
        from darkforest.core.units import path_cost
        u = self._probe()
        q, r = u.q + 1, u.r
        t = self.g.tiles[(q, r)]
        t.kind, t.planet_type, t.owner = "dust", None, None
        self.assertEqual(path_cost(self.g, u, (q, r)), 2)
        self.assertEqual(path_cost(self.g, u, (q + 1, r)), 3)
        self.assertIn((q, r), api.reach_map(self.g, u))

    def test_move_spends_moves(self) -> None:
        u = self._probe()
        from darkforest.core.units import path_cost
        target = (u.q + 1, u.r)
        cost = path_cost(self.g, u, target)
        self.assertIsNotNone(cost)
        api.move_unit_to(self.g, u, *target)
        self.assertEqual((u.q, u.r), target)
        self.assertEqual(u.moves, 3 - cost)

    def test_cannot_walk_into_enemy_fleet(self) -> None:
        u = self._probe()
        enemy = next(x for x in self.g.units if x.civ_id == AI)
        enemy.q, enemy.r = u.q + 1, u.r
        self.assertNotIn((enemy.q, enemy.r), api.reach_map(self.g, u))
        messages = api.move_unit_to(self.g, u, enemy.q, enemy.r)
        self.assertTrue(messages)
        self.assertEqual((u.q, u.r), (enemy.q - 1, enemy.r))   # 没动

    def test_colonize_claims_planet(self) -> None:
        colony = next(x for x in self.g.units
                      if x.civ_id == PLAYER and x.type == "colony")
        gas = self.g.tiles[(-1, 0)]
        colony.q, colony.r = gas.q, gas.r
        before = len(self.g.units)
        api.colonize(self.g, colony)
        self.assertEqual(gas.owner, PLAYER)
        self.assertEqual(gas.pop, 1)
        self.assertEqual(len(self.g.units), before - 1)

    def test_colonize_refuses_enemy_planet(self) -> None:
        colony = next(x for x in self.g.units
                      if x.civ_id == PLAYER and x.type == "colony")
        colony.q, colony.r = AI_TERRAN
        self.g.tiles[AI_TERRAN].owner = AI
        api.colonize(self.g, colony)
        self.assertEqual(self.g.tiles[AI_TERRAN].owner, AI)

    def test_auto_goto_moves_toward_target(self) -> None:
        u = self._probe()
        target = (u.q + 3, u.r)
        u.goto = target
        before = dist(u.q, u.r, *target)
        api.auto_goto(self.g)
        self.assertLess(dist(u.q, u.r, *target), before)

    def test_spawn_unit_numbers_increase(self) -> None:
        a = spawn_unit(self.g, PLAYER, "probe", HOME_TERRAN[0], HOME_TERRAN[1])
        b = spawn_unit(self.g, PLAYER, "probe", HOME_TERRAN[0], HOME_TERRAN[1])
        self.assertEqual(b.num, a.num + 1)
        self.assertNotEqual(a.id, b.id)


# ====================================================================== 战斗
class TestCombat(DemoCase):
    def _ship(self, civ_id: int, type_key: str, q: int, r: int, hp: int = 100):
        u = spawn_unit(self.g, civ_id, type_key, q, r)
        u.hp = hp
        return u

    def test_power_formula_golden(self) -> None:
        """ship1 基础 15：满血 15.0 / 半血 9.75 / 一成血 5.55。"""
        u = self._ship(PLAYER, "ship1", HOME_TERRAN[0], HOME_TERRAN[1])
        self.assertAlmostEqual(api.power(u), 15.0)
        u.hp = 50
        self.assertAlmostEqual(api.power(u), 9.75)
        u.hp = 10
        self.assertAlmostEqual(api.power(u), 5.55)

    def test_both_sides_take_damage(self) -> None:
        """没有先手：弱的也能还手。"""
        a = self._ship(PLAYER, "probe", 1, 0)
        d = self._ship(AI, "probe", 2, 0)
        api.attack_unit(self.g, a, d)
        self.assertLess(a.hp, 100)
        self.assertLess(d.hp, 100)
        self.assertEqual(a.moves, 0)               # 打完不能跑

    def test_attack_declares_war(self) -> None:
        a = self._ship(PLAYER, "probe", 1, 0)
        d = self._ship(AI, "probe", 2, 0)
        api.attack_unit(self.g, a, d)
        self.assertIn(AI, self.p.war_with)
        self.assertIn(PLAYER, self.ai.war_with)

    def test_dead_unit_is_removed(self) -> None:
        a = self._ship(PLAYER, "ship2", 1, 0)
        d = self._ship(AI, "probe", 2, 0, hp=1)
        api.attack_unit(self.g, a, d)
        self.assertNotIn(d, self.g.units)

    def test_untargetable_cannot_be_attacked(self) -> None:
        """智子打不着——这是它的全部价值。"""
        a = self._ship(PLAYER, "ship1", 1, 0)
        d = self._ship(AI, "sophon", 2, 0)
        api.attack_unit(self.g, a, d)
        self.assertEqual(d.hp, 100)

    def test_same_civ_refused(self) -> None:
        a = self._ship(PLAYER, "probe", 1, 0)
        b = self._ship(PLAYER, "probe", 2, 0)
        api.attack_unit(self.g, a, b)
        self.assertEqual((a.hp, b.hp), (100, 100))

    def test_average_damage_matches_design(self) -> None:
        """文档给的验收口径：战力相当 ≈ 30/30；战力两倍 ≈ 60/15。

        单场伤害有 ±20% 浮动，所以取 300 场的均值来判断。
        """
        import statistics

        g = self.g

        def sample(a_type: str, d_type: str, d_hp: int = 100):
            dealt, taken = [], []
            for _ in range(300):
                a = spawn_unit(g, PLAYER, a_type, 1, 0)
                d = spawn_unit(g, AI, d_type, 2, 0)
                a.hp, d.hp = 100, d_hp
                a0, d0 = a.hp, d.hp
                api.attack_unit(g, a, d)
                dealt.append(d0 - d.hp)
                taken.append(a0 - a.hp)
                for u in (a, d):
                    if u in g.units:
                        g.units.remove(u)
            return statistics.mean(dealt), statistics.mean(taken)

        even = sample("probe", "probe")
        self.assertAlmostEqual(even[0], 30.0, delta=3.0)
        self.assertAlmostEqual(even[1], 30.0, delta=3.0)

        # 探测器 4 战力；对手血 29% 时战力 ≈ 2，正好是两倍差距
        double = sample("probe", "probe", d_hp=29)
        self.assertAlmostEqual(double[0], 60.0, delta=6.0)
        self.assertAlmostEqual(double[1], 15.0, delta=3.0)

    def test_tile_defense_baseline(self) -> None:
        """裸恒星 = 10 基础 + 10 恒星加成。"""
        self.assertAlmostEqual(api.tile_defense(self.g, self.g.tiles[HOME_STAR]), 20.0)

    def test_tile_defense_counts_buildings(self) -> None:
        t = self.g.tiles[HOME_TERRAN]
        base = api.tile_defense(self.g, t)
        t.buildings.append("defense")
        self.assertAlmostEqual(api.tile_defense(self.g, t),
                              base + BUILDINGS["defense"].mods["defense"])

    def test_capture_flips_owner_and_halves_pop(self) -> None:
        t = self.g.tiles[AI_TERRAN]
        t.pop, t.hp = 3, 5
        api.capture_tile(self.g, PLAYER, t)
        self.assertEqual(t.owner, PLAYER)
        self.assertEqual(t.pop, 1)
        self.assertEqual(t.hp, 30)
        self.assertIsNone(t.queue)

    def test_attack_tile_can_capture(self) -> None:
        """地块血打光就易主。"""
        t = self.g.tiles[AI_TERRAN]
        t.hp = 1
        u = self._ship(PLAYER, "ship2", t.q - 1, t.r)
        api.attack_tile(self.g, u, t)
        self.assertEqual(t.owner, PLAYER)


# ====================================================================== 外交
class TestDiplo(DemoCase):
    def test_declare_and_peace(self) -> None:
        api.declare_war(self.g, self.p, self.ai)
        self.assertIn(AI, self.p.war_with)
        api.make_peace(self.g, self.p, self.ai)
        self.assertNotIn(AI, self.p.war_with)
        self.assertEqual(self.p.ceasefire[str(AI)], CEASEFIRE_TURNS)

    def test_declare_twice_is_quiet(self) -> None:
        api.declare_war(self.g, self.p, self.ai)
        self.assertEqual(api.declare_war(self.g, self.p, self.ai), [])

    def test_ceasefire_ticks_down(self) -> None:
        from darkforest.core.diplo import tick_ceasefire
        api.declare_war(self.g, self.p, self.ai)
        api.make_peace(self.g, self.p, self.ai)
        for _ in range(CEASEFIRE_TURNS):
            tick_ceasefire(self.g, self.p)
        self.assertEqual(self.p.ceasefire, {})

    def test_attitude_in_range_and_mood_text(self) -> None:
        from darkforest.core.diplo import mood_text
        value = api.attitude_of(self.g, self.ai)
        self.assertGreaterEqual(value, -1.0)
        self.assertLessEqual(value, 1.0)
        self.assertTrue(mood_text(value))

    def test_war_lowers_attitude(self) -> None:
        before = api.attitude_of(self.g, self.ai)
        api.declare_war(self.g, self.p, self.ai)
        self.assertLess(api.attitude_of(self.g, self.ai), before)


# ====================================================================== 视野
class TestFog(DemoCase):
    def test_visible_is_subset_of_map(self) -> None:
        api.compute_fog(self.g, PLAYER)
        self.assertTrue(self.g.visible)
        self.assertTrue(self.g.visible <= set(self.g.tiles))

    def test_explored_accumulates(self) -> None:
        api.compute_fog(self.g, PLAYER)
        first = set(self.g.explored)
        u = next(x for x in self.g.units if x.civ_id == PLAYER and x.type == "probe")
        u.q, u.r = 3, -1
        api.compute_fog(self.g, PLAYER)
        self.assertTrue(first <= self.g.explored)

    def test_meeting_a_neighbour_is_recorded(self) -> None:
        """看见敌人就记进 met——外交面板靠它决定"你能不能跟它说话"。"""
        u = next(x for x in self.g.units if x.civ_id == PLAYER and x.type == "probe")
        u.q, u.r = AI_TERRAN[0] - 1, AI_TERRAN[1]
        api.compute_fog(self.g, PLAYER)
        self.assertIn(AI, self.g.met)


# ====================================================================== 黑暗森林
class TestDarkForest(DemoCase):
    def test_broadcast_needs_energy(self) -> None:
        self.p.energy = 10.0
        api.do_broadcast(self.g, 0, 1)
        self.assertAlmostEqual(self.p.energy, 10.0)     # 一分没扣

    def test_broadcast_pays(self) -> None:
        self.p.energy = 120.0
        api.do_broadcast(self.g, 0, 1)
        self.assertAlmostEqual(self.p.energy, 20.0)

    def test_broadcast_needs_owned_star(self) -> None:
        self.p.energy = 120.0
        api.do_broadcast(self.g, 1, 0)                  # 三体的恒星，玩家无权广播
        self.assertAlmostEqual(self.p.energy, 120.0)

    def test_lightbullet_destroys_galaxy(self) -> None:
        self.g.strikes.append({"kind": "lightbullet", "gal": 1, "born": 0})
        api.process_strikes(self.g)
        self.assertTrue(self.g.galaxies[1].dead)
        self.assertTrue(all(t.ruined for t in self.g.tiles.values()
                            if t.galaxy_id == 1 and t.kind == "planet"))

    def test_black_domain_shrugs_it_off(self) -> None:
        """黑域是光粒唯一的正解，这条不能失灵。"""
        self.ai.researched.add("blackdomain")
        self.g.strikes.append({"kind": "lightbullet", "gal": 1, "born": 0})
        api.process_strikes(self.g)
        self.assertFalse(self.g.galaxies[1].dead)

    def test_strike_queued_this_turn_arrives_next_turn(self) -> None:
        """本回合发出去的光粒，不能当回合就落地——玩家要有反应时间。"""
        self.g.strikes.append({"kind": "lightbullet", "gal": 1, "born": self.g.turn})
        api.process_strikes(self.g)
        self.assertFalse(self.g.galaxies[1].dead)
        self.assertEqual(len(self.g.strikes), 1)

    def test_curvature_ship_escapes(self) -> None:
        u = spawn_unit(self.g, AI, "ship1", AI_TERRAN[0], AI_TERRAN[1])
        u.curvature = True
        self.g.strikes.append({"kind": "lightbullet", "gal": 1, "born": 0})
        api.process_strikes(self.g)
        self.assertIn(u, self.g.units)
        self.assertLess(u.hp, 100)
        self.assertEqual(u.recuperate, 2)

    def test_foil_flattens_area(self) -> None:
        self.g.strikes.append({"kind": "area", "q": HOME_TERRAN[0],
                               "r": HOME_TERRAN[1], "born": 0})
        api.process_strikes(self.g)
        self.assertTrue(self.g.tiles[HOME_TERRAN].flattened)
        self.assertEqual(self.g.tiles[HOME_TERRAN].pop, 0)

    def test_fractures_spawn_and_expire(self) -> None:
        api.spawn_fractures(self.g)
        spots = [t for t in self.g.tiles.values() if t.fracture]
        self.assertTrue(spots)

        t = spots[0]
        t.fracture_born = self.g.turn - FRACTURE_LIFE
        api.process_fractures(self.g)
        self.assertFalse(t.fracture)

    def test_fracture_gives_science(self) -> None:
        api.spawn_fractures(self.g)
        t = next(x for x in self.g.tiles.values() if x.fracture)
        u = next(x for x in self.g.units if x.civ_id == PLAYER and x.type == "probe")
        u.q, u.r = t.q, t.r
        before = self.p.sci_bank
        api.process_fractures(self.g)
        self.assertGreater(self.p.sci_bank, before)

    def test_random_events_never_break_the_world(self) -> None:
        """随机事件只许动叙事和小数值，不许动地图结构。

        （demo 世界是手搓的迷你盘面，``cfg.map_r`` 本来就和它不一致，
        所以这里比"结构快照"，不拿 ``validate_world`` 当尺子。）
        """
        def snapshot() -> dict:
            return {(t.q, t.r): (t.kind, t.planet_type, t.owner)
                    for t in self.g.tiles.values()}

        before = snapshot()
        for _ in range(300):
            self.g.turn += 1
            api.random_event(self.g)
        self.assertEqual(before, snapshot())


# ====================================================================== 胜负
class TestVictory(DemoCase):
    def test_no_victory_on_turn_one(self) -> None:
        self.assertEqual(api.check_victory(self.g, PLAYER), [])
        self.assertFalse(self.g.over)

    def test_conquest_wins(self) -> None:
        self.ai.alive = False
        events = api.check_victory(self.g, PLAYER)
        self.assertTrue(self.g.over)
        self.assertTrue(self.g.won)
        self.assertTrue(events)

    def test_dead_player_loses(self) -> None:
        self.p.alive = False
        api.check_victory(self.g, PLAYER)
        self.assertTrue(self.g.over)
        self.assertFalse(self.g.won)

    def test_elimination_needs_both_planets_and_colony_ship(self) -> None:
        """还有殖民船就不算死——"流浪文明"能翻盘。"""
        for t in self.g.tiles_of(PLAYER):
            t.owner = None
        api.check_elimination(self.g)
        self.assertTrue(self.p.alive)               # 殖民船还在漂流

        for u in [x for x in self.g.units if x.civ_id == PLAYER and x.type == "colony"]:
            self.g.units.remove(u)
        api.check_elimination(self.g)
        self.assertFalse(self.p.alive)

    def test_eliminated_civ_leaves_derelicts(self) -> None:
        for t in self.g.tiles_of(AI):
            t.owner = None
        for u in [x for x in self.g.units if x.civ_id == AI]:
            self.g.units.remove(u)
        api.check_elimination(self.g)
        self.assertFalse(self.ai.alive)

    def test_swordholder_win(self) -> None:
        """执剑人：研究 + 天线建够就赢。"""
        self.p.researched.add("swordholder")
        need = ANTENNA_WIN + (1 if self.g.doom else 0)
        for t in list(self.g.tiles_of(PLAYER))[:need]:
            t.buildings.append("antenna")
        api.check_victory(self.g, PLAYER)
        self.assertTrue(self.g.over)
        self.assertTrue(self.g.won)

    def test_victory_progress_reports_all_routes(self) -> None:
        from darkforest.core.victory import victory_progress
        prog = victory_progress(self.g, PLAYER)
        self.assertEqual(set(prog), {"conquest", "swordholder", "curvature"})


# ====================================================================== 与 ② 的整合
class TestIntegrationWithCore02(DemoCase):
    def test_queue_and_buildings_survive_save(self) -> None:
        """③ 往地块上写的东西，存档一个都不能丢。"""
        t = self.g.tiles[HOME_TERRAN]
        t.buildings.append("farm")
        api.begin_build(self.g, t, "building", "research")
        text = api.to_json(self.g)
        back = api.from_json(text)
        t2 = back.tiles[HOME_TERRAN]
        self.assertIn("farm", t2.buildings)
        self.assertIsNotNone(t2.queue)
        self.assertEqual(t2.queue.key, "research")

    def test_a_few_turns_keep_world_valid(self) -> None:
        """真世界里连推 30 回合，③ 的操作不能把世界改坏。"""
        g = api.start_game("small", "normal", "normal", seed=5)
        for _ in range(30):
            api.next_turn(g, player_id=PLAYER)
        self.assertEqual(api.validate_world(g), [])


if __name__ == "__main__":
    unittest.main()
