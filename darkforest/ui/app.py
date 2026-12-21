"""黑暗森林的 pygame 图形界面。

主循环仍然是简单的三步：处理输入 → 更新游戏 → 绘制画面。
"""

from __future__ import annotations

import os
import threading
from collections.abc import Callable

# 必须在 import pygame 之前设置，减少 Windows 125% 缩放导致的模糊。
os.environ.setdefault("SDL_WINDOWS_DPI_AWARENESS", "permonitorv2")

from pathlib import Path

import pygame

from ..core import api
from ..core.events import EventBus, EventKind
from ..core.hex import dist, pixel_to_hex
from ..core.rules import UNIT_TYPES
from ..core.state import Game, Session, Unit
from ..core.tutorial import TUTORIAL_TARGET, TutorialGuide
from ..net.client import RelayClient, load_connection, save_connection
from ..net.session import MultiplayerSession
from ..profile import PlayerProfile
from .camera import Camera
from .hud import draw_hud, draw_toast
from .input import DragTracker
from .panels import PanelManager
from .render_world import WorldRenderer
from .theme import Button, Fonts
from .tutorial import draw_tutorial


class DarkForestApp:
    def __init__(self, game: Game, title: str, save_root: Path | None = None, *,
                 tutorial: TutorialGuide | None = None, profile: PlayerProfile | None = None,
                 normal_game_factory: Callable[[], Game] | None = None) -> None:
        self.game = game
        self.title = title
        self.tutorial = tutorial
        self.profile = profile
        self.normal_game_factory = normal_game_factory
        self.tutorial_rect: pygame.Rect | None = None
        self.fonts = Fonts()
        self.renderer = WorldRenderer(game, self.fonts)
        self.camera = Camera(zoom=0.85 if game.size_key == "tiny" else 0.65)
        self.session = Session()
        self.drag = DragTracker()
        self.panels = PanelManager(self.fonts, save_root or Path.cwd() / "saves")
        self.bus = EventBus(cap=200)
        self.logs = list(game.logs[-200:])
        self.reachable: set[tuple[int, int]] = set()
        self.mode: str | None = None
        self.buttons: list[Button] = []
        self.running = True
        self.toast_text = ""
        self.toast_until = 0
        self.log_open = False
        self.fps = 60.0
        self.net_session: MultiplayerSession | None = None
        self._network_thread: threading.Thread | None = None
        self._focus_home()
        if game.size_key == "tiny" and not self.logs:
            from ..core.demo import demo_events

            self.bus.emit_many(demo_events())
            self._consume_events()

    # ------------------------------------------------------------ 主循环
    def draw(self, screen: pygame.Surface) -> None:
        self._poll_network()
        mouse = pygame.mouse.get_pos()
        hover = None
        if not self.panels.blocks_map(mouse):
            wx, wy = self.camera.screen_to_world(*mouse, screen.get_size())
            hover = pixel_to_hex(wx, wy)
        self.renderer.draw(screen, self.camera, self.session, self.reachable, hover, self.mode)
        hud_buttons = draw_hud(screen, self.game, self.fonts, self.logs, self.log_open, self.fps)
        side_buttons = self.panels.draw_side(screen, self.game, self.session)
        modal_buttons = self.panels.draw_modal(screen, self.game)
        self.buttons = modal_buttons if self.panels.modal else hud_buttons + side_buttons
        self.tutorial_rect = None
        if self.tutorial is not None and not self.panels.modal:
            tutorial_buttons, self.tutorial_rect = draw_tutorial(
                screen, self.fonts, self.tutorial, self.camera)
            self.buttons += tutorial_buttons
        if self.toast_text and pygame.time.get_ticks() < self.toast_until:
            draw_toast(screen, self.fonts, self.toast_text)

    def handle_event(self, event: pygame.event.Event) -> None:
        if event.type == pygame.QUIT:
            self.running = False
            if self.net_session is not None:
                self.net_session.client.close()
            return
        if event.type == pygame.KEYDOWN:
            self._key_down(event)
            return
        if event.type == pygame.TEXTINPUT:
            if self.panels.modal == "save" and self.panels.text_rect is not None:
                self.panels.text = (self.panels.text + event.text)[:240]
            elif self.panels.modal == "network":
                self._network_input(event.text)
            return
        if event.type == pygame.MOUSEWHEEL:
            pos = pygame.mouse.get_pos()
            if not self.panels.blocks_map(pos) and not (
                    self.tutorial_rect and self.tutorial_rect.collidepoint(pos)):
                self.camera.zoom_at(pos, event.y, pygame.display.get_surface().get_size())
            return
        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            for button in reversed(self.buttons):
                if button.rect.collidepoint(event.pos):
                    if button.enabled:
                        self.dispatch(button.action, button.value)
                    elif button.hint:
                        self.set_toast(button.hint)
                    return
            if not self.panels.blocks_map(event.pos) and not (
                    self.tutorial_rect and self.tutorial_rect.collidepoint(event.pos)):
                self.drag.begin(event.pos)
            return
        if event.type == pygame.MOUSEMOTION:
            self.drag.move(event.pos, self.camera)
            return
        if event.type == pygame.MOUSEBUTTONUP and event.button == 1:
            if self.drag.active and self.drag.end() and not self.panels.blocks_map(event.pos):
                self._map_click(event.pos)
            return
        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 3:
            self._cancel_modes()
            if self.panels.modal:
                self.panels.close()

    # ------------------------------------------------------------ 键盘
    def _key_down(self, event: pygame.event.Event) -> None:
        if self.panels.modal == "network":
            if event.key == pygame.K_ESCAPE:
                self.panels.close()
            elif event.key == pygame.K_BACKSPACE:
                self._network_input("\b")
            elif event.key == pygame.K_TAB:
                fields = ["server", "room", "name"]
                index = fields.index(self.panels.net_focus)
                self.panels.net_focus = fields[(index + 1) % len(fields)]
            elif event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                self.dispatch("network_join")
            return
        if self.panels.modal == "save":
            if event.key == pygame.K_ESCAPE:
                self.panels.close()
            elif event.key == pygame.K_BACKSPACE and self.panels.text_rect is not None:
                self.panels.text = self.panels.text[:-1]
            elif (event.key in (pygame.K_RETURN, pygame.K_KP_ENTER)
                  and self.panels.text_rect is not None):
                self.dispatch("save_confirm")
            return
        if event.key == pygame.K_ESCAPE:
            if self.panels.modal:
                self.panels.close()
            elif self.mode:
                self._cancel_modes()
            else:
                self.panels.open("menu", self.game)
            return
        if self.panels.modal:
            return
        shortcuts = {
            pygame.K_t: "open_tech", pygame.K_d: "open_diplo",
            pygame.K_l: "open_save", pygame.K_j: "toggle_logs",
            pygame.K_m: "unit_move", pygame.K_a: "unit_attack",
            pygame.K_c: "unit_colonize", pygame.K_f: "unit_fortify",
            pygame.K_F1: "open_help",
        }
        if event.key in shortcuts:
            self.dispatch(shortcuts[event.key])
        elif event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
            if self.tutorial is not None and self.tutorial.step == "welcome":
                self.dispatch("tutorial_start")
            elif self.tutorial is not None and self.tutorial.step == "complete":
                self.dispatch("tutorial_finish")
            elif self.tutorial is not None and self.tutorial.step != "end_turn":
                self.set_toast("请先完成当前教程步骤。")
            else:
                self.end_turn()
        elif event.key == pygame.K_h:
            self._focus_home()
        elif event.key in (pygame.K_EQUALS, pygame.K_PLUS, pygame.K_KP_PLUS):
            size = pygame.display.get_surface().get_size()
            self.camera.zoom_at((size[0] // 2, size[1] // 2), 1, size)
        elif event.key in (pygame.K_MINUS, pygame.K_KP_MINUS):
            size = pygame.display.get_surface().get_size()
            self.camera.zoom_at((size[0] // 2, size[1] // 2), -1, size)

    # ------------------------------------------------------------ 按钮分发
    def dispatch(self, action: str, value=None) -> None:
        if action == "tutorial_start":
            if self.tutorial is not None:
                self.tutorial.notify("start")
        elif action in ("tutorial_skip", "tutorial_finish"):
            self._finish_tutorial()
        elif action == "quit":
            self.running = False
            if self.net_session is not None:
                self.net_session.client.close()
        elif action == "close_modal":
            self.panels.close()
        elif action == "open_menu":
            self.panels.open("menu", self.game)
        elif action == "open_help":
            self.panels.open("help", self.game)
        elif action == "open_tech":
            self.panels.open("tech", self.game)
        elif action == "open_civics":
            self.panels.open("civics", self.game)
        elif action == "open_victory":
            self.panels.open("victory", self.game)
        elif action == "open_network":
            self.panels.open("network", self.game)
            self.panels.net_can_start = bool(self.net_session and self.net_session.is_host)
        elif action == "open_diplo":
            self.panels.open("diplo", self.game)
        elif action == "open_save":
            self.panels.open("save", self.game)
        elif action == "toggle_logs":
            self.log_open = not self.log_open
        elif action == "end_turn":
            self.end_turn()
        elif action == "unit_move":
            self._start_move()
        elif action == "unit_attack":
            self._start_attack()
        elif action == "unit_colonize":
            self._colonize()
        elif action == "unit_fortify":
            self._fortify()
        elif action == "unit_launch":
            self._launch_ark()
        elif action == "unit_lightbullet":
            self._start_lightbullet()
        elif action == "unit_dualvector":
            self._dualvector()
        elif action == "build":
            self._build(value)
        elif action in ("declare_war", "make_peace", "send_gift"):
            self._diplomacy(action, value)
        elif action == "tech_research":
            self._research(value)
        elif action in ("choose_civic", "adopt_policy"):
            self._civic_or_policy(action, value)
        elif action == "network_focus":
            self.panels.net_focus = str(value)
        elif action.startswith("network_"):
            self._network_action(action)
        elif action.startswith("save_"):
            self._save_action(action, value)

    def _finish_tutorial(self) -> None:
        try:
            if self.profile is not None:
                self.profile.complete_tutorial()
        except OSError as exc:
            self.set_toast(f"无法保存教程进度：{exc}", 5000)
            return
        self.tutorial = None
        self.tutorial_rect = None
        if self.normal_game_factory is not None:
            self._replace_game(self.normal_game_factory())
            self.set_toast("教程记录已保存。欢迎来到完整的黑暗森林宇宙。", 5000)

    def _selected_own_unit(self) -> Unit | None:
        if self.session.spectate or (self.net_session and self.net_session.spectate):
            self.set_toast("观察者只能观看，不能指挥文明。")
            return None
        unit = self.session.sel_unit
        player = self.game.player()
        if unit is None or player is None or unit.civ_id != player.id or unit.derelict:
            self.set_toast("请先用左键选择一支自己的飞船。")
            return None
        return unit

    def _start_move(self) -> None:
        unit = self._selected_own_unit()
        if unit is None:
            return
        try:
            self.reachable = set(api.reach_map(self.game, unit))
        except NotImplementedError:
            self.set_toast("移动范围由③的 reach_map 计算；该规则目前还没有实现。")
            return
        self.mode = "move"
        self.session.move_mode = True
        if self.tutorial is not None:
            self.tutorial.notify("move_mode")
        self.set_toast("请选择亮起的格子。右键或 Esc 取消移动。")

    def _start_attack(self) -> None:
        if self._selected_own_unit() is None:
            return
        self.reachable.clear()
        self.mode = "attack"
        self.set_toast("请选择敌方单位或地块。右键或 Esc 取消攻击。")

    def _colonize(self) -> None:
        unit = self._selected_own_unit()
        if unit is None:
            return
        order = {"action": "colonize", "unit": unit.id}
        if self._rule_with_order(order, api.colonize, self.game, unit):
            if self.tutorial is not None:
                self.tutorial.notify("colonized")
            self.session.sel_unit = None
            self.session.sel_tile = self.game.tile(unit.q, unit.r)
            self._cancel_modes()

    def _fortify(self) -> None:
        unit = self._selected_own_unit()
        if unit is not None:
            order = {"action": "fortify", "unit": unit.id}
            if self._rule_with_order(order, api.fortify_unit, self.game, unit):
                self._cancel_modes()

    def _launch_ark(self) -> None:
        unit = self._selected_own_unit()
        if unit is not None:
            order = {"action": "launch_ark", "unit": unit.id}
            self._rule_with_order(order, api.launch_ark, self.game, unit)

    def _start_lightbullet(self) -> None:
        if self._selected_own_unit() is not None:
            self.mode = "lightbullet"
            self.reachable.clear()
            self.set_toast("请选择这支光粒已经抵达的敌方恒星。")

    def _dualvector(self) -> None:
        unit = self._selected_own_unit()
        if unit is not None:
            order = {"action": "dualvector", "unit": unit.id}
            if self._rule_with_order(order, api.use_dualvector, self.game, unit):
                self.session.sel_unit = None
                self._cancel_modes()

    def _build(self, value) -> None:
        tile = self.session.sel_tile
        if tile is None or value is None:
            return
        kind, key = value
        order = {"action": "build", "tile": list(tile.coord), "kind": kind, "key": key}
        self._rule_with_order(order, api.build_with, self.game, tile, kind, key)

    def _diplomacy(self, action: str, civ_id: int) -> None:
        player = self.game.player()
        other = self.game.civ(civ_id)
        if player is None or other is None:
            return
        functions = {"declare_war": api.declare_war, "make_peace": api.make_peace,
                     "send_gift": api.send_gift}
        order_action = {"declare_war": "war", "make_peace": "peace", "send_gift": "gift"}[action]
        order = {"action": order_action, "civ": civ_id}
        self._rule_with_order(order, functions[action], self.game, player, other)

    def _research(self, key: str) -> None:
        player = self.game.player()
        if player is not None:
            order = {"action": "research", "key": key}
            self._rule_with_order(order, api.choose_research, self.game, player, key)

    def _civic_or_policy(self, action: str, key: str) -> None:
        player = self.game.player()
        if player is None:
            return
        if action == "choose_civic":
            order = {"action": "civic", "key": key}
            self._rule_with_order(order, api.choose_civic, self.game, player, key)
        else:
            order = {"action": "policy", "key": key}
            self._rule_with_order(order, api.adopt_policy, self.game, player, key)

    def _map_click(self, pos: tuple[int, int]) -> None:
        size = pygame.display.get_surface().get_size()
        wx, wy = self.camera.screen_to_world(*pos, size)
        coord = pixel_to_hex(wx, wy)
        tile = self.game.tile(*coord)
        if tile is None:
            self.set_toast("这里已经超出星图边界。")
            return
        if self.mode == "move":
            self._move_to(coord)
            return
        if self.mode == "attack":
            self._attack_at(coord)
            return
        if self.mode == "lightbullet":
            self._lightbullet_at(coord)
            return
        units = [u for u in self.game.units if (u.q, u.r) == coord]
        player = self.game.player()
        units.sort(key=lambda u: (u.civ_id != (player.id if player else 0), u.id))
        if units:
            if self.session.sel_unit in units:
                index = (units.index(self.session.sel_unit) + 1) % len(units)
            else:
                index = 0
            self.session.sel_unit = units[index]
            self.session.sel_tile = tile
            if self.tutorial is not None and units[index].type == "colony":
                self.tutorial.notify("select_colony")
        else:
            self.session.sel_unit = None
            self.session.sel_tile = tile
        self.reachable.clear()

    def _move_to(self, coord: tuple[int, int]) -> None:
        unit = self._selected_own_unit()
        if unit is None:
            return
        if (self.tutorial is not None and self.tutorial.step == "destination"
                and coord != TUTORIAL_TARGET):
            self.set_toast("请点击黄色圆环标记的“新家园”。")
            return
        if coord not in self.reachable:
            self.set_toast("这个格子不在本回合的可达范围内。")
            return
        order = {"action": "move", "unit": unit.id, "tile": list(coord)}
        if self._rule_with_order(order, api.move_unit_to, self.game, unit, *coord):
            self.session.sel_tile = self.game.tile(*coord)
            if self.tutorial is not None and coord == TUTORIAL_TARGET:
                self.tutorial.notify("moved_to_target")
            self._cancel_modes()

    def _attack_at(self, coord: tuple[int, int]) -> None:
        attacker = self._selected_own_unit()
        if attacker is None:
            return
        if dist(attacker.q, attacker.r, *coord) > 1:
            self.set_toast("只能攻击本格或相邻格的敌方目标。")
            return
        targets = [u for u in self.game.units
                   if (u.q, u.r) == coord and u.id != attacker.id]
        if targets:
            target = targets[0]
            info = UNIT_TYPES.get(target.type)
            if info and info.untargetable:
                self.set_toast("智子和二向箔无法被攻击，请选择其他目标。")
                return
            order = {"action": "attack_unit", "unit": attacker.id, "target": target.id}
            ok = self._rule_with_order(order, api.attack_unit, self.game, attacker, target)
        else:
            tile = self.game.tile(*coord)
            order = {"action": "attack_tile", "unit": attacker.id, "tile": list(coord)}
            ok = tile is not None and self._rule_with_order(
                order, api.attack_tile, self.game, attacker, tile)
        if ok:
            self._cancel_modes()

    def _lightbullet_at(self, coord: tuple[int, int]) -> None:
        unit = self._selected_own_unit()
        if unit is None:
            return
        galaxy = next((gal for gal in self.game.galaxies if (gal.q, gal.r) == coord), None)
        if galaxy is None:
            self.set_toast("光粒只能瞄准恒星。")
            return
        order = {"action": "lightbullet", "unit": unit.id, "galaxy": galaxy.id}
        if self._rule_with_order(order, api.use_lightbullet, self.game, unit, galaxy.id):
            self.session.sel_unit = None
            self._cancel_modes()

    def _cancel_modes(self) -> None:
        self.mode = None
        self.reachable.clear()
        self.session.move_mode = False
        self.session.move_target = None

    # ------------------------------------------------------------ 回合与事件
    def _rule_with_order(self, order: dict, function, *args) -> bool:
        if self.net_session is None:
            return self._call_rule(function, *args)
        try:
            events = self.net_session.submit_order(order)
        except ValueError as exc:
            self.set_toast(str(exc), 4500)
            return False
        self.bus.emit_many(events)
        self._consume_events()
        self.renderer.invalidate()
        if not self.net_session.is_host:
            self.set_toast("指令已发送，等待房主同步。")
        return True

    def _call_rule(self, function, *args) -> bool:
        """统一处理规则拒绝，不隐藏其他程序错误。"""
        try:
            events = function(*args)
        except NotImplementedError:
            self.set_toast("这个操作需要③的规则模块。界面已接好，但不能伪造规则结果。", 4500)
            return False
        except ValueError as exc:
            self.set_toast(str(exc), 4500)
            return False
        self.bus.emit_many(events)
        self._consume_events()
        self.renderer.invalidate()
        return True

    def end_turn(self) -> None:
        if self.game.over:
            self.panels.open("gameover", self.game)
            return
        player = self.game.player()
        player_id = player.id if player else 0
        try:
            if self.net_session is not None:
                events = self.net_session.end_turn()
            else:
                events = api.next_turn(self.game, player_id=player_id,
                                       autosave_dir=self.panels.saves.auto_dir)
        except (OSError, ValueError) as exc:
            self.set_toast(f"回合推进失败：{exc}")
            return
        self.bus.emit_many(events)
        self.session = Session()
        self._cancel_modes()
        self.renderer.invalidate()
        self._consume_events()
        if not self.game.over and self.tutorial is not None:
            self.tutorial.notify("turn_ended")
        if not self.game.over:
            if self.net_session is not None and not events:
                self.set_toast("本回合已准备，等待其他在线玩家。", 4000)
            else:
                self.set_toast(f"已进入第 {self.game.turn} 回合。", 4000)

    def _consume_events(self) -> None:
        for event in self.bus.drain():
            if event.kind == EventKind.LOG:
                self.logs.append(event)
                if event.cls in ("bad", "warn"):
                    self.log_open = True
            elif event.kind == EventKind.TOAST:
                self.set_toast(event.text)
            elif event.kind == EventKind.REFRESH:
                self.renderer.invalidate()
            elif event.kind == EventKind.GAMEOVER:
                self.game.over = True
                self.game.won = bool(event.payload.get("win", False))
                self.panels.open("gameover", self.game)
            elif event.kind == EventKind.MODAL:
                self.panels.open(str(event.payload.get("name", "menu")), self.game)
        if len(self.logs) > 200:
            del self.logs[:len(self.logs) - 200]

    def set_toast(self, text: str, duration: int = 3500) -> None:
        self.toast_text = str(text)
        self.toast_until = pygame.time.get_ticks() + duration

    # ------------------------------------------------------------ 联机
    def _network_input(self, text: str) -> None:
        field = self.panels.net_focus
        attribute = {"server": "net_server", "room": "net_room", "name": "net_name"}[field]
        value = getattr(self.panels, attribute)
        value = value[:-1] if text == "\b" else (value + text)[:240]
        setattr(self.panels, attribute, value)

    def _network_action(self, action: str) -> None:
        if self.panels.net_busy:
            return
        if action == "network_start" and self.net_session is None:
            self.panels.net_status = "请先创建房间。"
            return
        if action == "network_join" and not self.panels.net_room.strip():
            self.panels.net_status = "请输入四位房间号。"
            return
        self.panels.net_busy = True
        self.panels.net_status = "连接中…"
        self._network_thread = threading.Thread(target=self._network_work, args=(action,),
                                                name="darkforest-lobby", daemon=True)
        self._network_thread.start()

    def _network_work(self, action: str) -> None:
        try:
            if action == "network_test":
                RelayClient(self.panels.net_server).ping()
                self.panels.net_status = "服务器连接正常。"
                return
            if action == "network_start":
                assert self.net_session is not None
                self.net_session.start()
                self.panels.net_status = "游戏已开始，快照已发送给所有座位。"
                self.panels.net_can_start = False
                return

            saved = load_connection(self.panels.saves.root / "network.json")
            server = self.panels.net_server.strip()
            room = self.panels.net_room.strip().upper()
            ident = None
            if action == "network_rejoin" and saved is not None:
                server = server or saved.server
                room = room or saved.room
                if server == saved.server and room == saved.room:
                    ident = saved.ident
            if not room and action == "network_rejoin":
                raise ValueError("没有可重连的房间信息")
            client = RelayClient(server, self.panels.net_name.strip() or "人类", ident)
            session = MultiplayerSession(self.game, client)
            session.autosave_dir = self.panels.saves.auto_dir
            if action == "network_create":
                session.create()
            elif action == "network_join":
                session.join(room)
            elif action == "network_rejoin":
                session.rejoin(room)
            else:
                raise ValueError("未知联机操作")
            previous = self.net_session
            self.net_session = session
            if previous is not None:
                previous.client.close()
            save_connection(client.info(), self.panels.saves.root / "network.json")
            self.panels.net_server = server
            self.panels.net_room = client.room
            self.panels.net_players = session.players
            self.panels.net_can_start = session.is_host
            role = "房主" if session.is_host else "客人"
            self.panels.net_status = f"已连接（你是{role}），房间 {client.room}，座位 {client.slot}。"
        except (OSError, ValueError) as exc:
            self.panels.net_status = f"连接失败：{exc}"
        finally:
            self.panels.net_busy = False

    def _poll_network(self) -> None:
        session = self.net_session
        if session is None:
            return
        for kind, payload in session.drain():
            if kind == "snapshot" and isinstance(payload, dict):
                self._replace_game(api.from_json(payload), preserve_camera=True)
                session = self.net_session
                self.set_toast("已同步房主的最新星图。")
            elif kind == "events":
                self.bus.emit_many(payload)
                self._consume_events()
                self.renderer.invalidate()
            elif kind == "lobby":
                self.panels.net_players = list(payload)
                self.panels.net_can_start = session.is_host
            elif kind == "host":
                if not payload and not session.is_host:
                    self.panels.net_status = "房主已离线，等待重连…"
            elif kind == "spectate":
                self.session.spectate = True
                self.panels.net_status = "本局已开始，你以观察者身份观看。"
            elif kind == "ready":
                self.panels.net_status = "回合准备状态已更新。"
            elif kind == "error":
                self.panels.net_status = str(payload)
                self.set_toast(str(payload), 4500)
            elif kind == "status":
                self.panels.net_status = str(payload)

    # ------------------------------------------------------------ 存档
    def _save_action(self, action: str, value) -> None:
        try:
            if action == "save_tab":
                self.panels.save_tab = str(value)
                self.panels.input_mode = "save"
                self.panels.text = f"第{self.game.turn}回合" if value == "manual" else ""
                self.panels.confirm_delete = None
            elif action == "save_rename_mode":
                self.panels.input_mode = "rename"
                self.panels.rename_target = value
                self.panels.text = value.stem
                self.panels.confirm_delete = None
            elif action == "save_import_mode":
                self.panels.input_mode = "import"
                self.panels.text = ""
                self.panels.confirm_delete = None
                self.set_toast("请输入或粘贴 JSON 存档的完整路径，然后点击“导入并读取”。", 5000)
            elif action == "save_confirm":
                self._save_confirm()
            elif action == "save_load":
                self._replace_game(self.panels.saves.load(value))
                self.set_toast(f"已读取：{value.stem}")
            elif action == "save_export":
                target = self.panels.saves.export(value)
                self.set_toast(f"已导出到：{target}", 5000)
            elif action == "save_delete":
                if self.panels.confirm_delete != value:
                    self.panels.confirm_delete = value
                    self.set_toast("为避免误删，请再点击一次“确认删”。")
                else:
                    self.panels.saves.delete(value)
                    self.panels.confirm_delete = None
                    self.set_toast("存档已删除。")
        except (OSError, ValueError) as exc:
            self.set_toast(f"存档操作失败：{exc}", 5000)

    def _save_confirm(self) -> None:
        mode = self.panels.input_mode
        if mode == "save":
            path = self.panels.saves.save(self.game, self.panels.text)
            self.set_toast(f"已保存：{path.name}")
        elif mode == "rename":
            if self.panels.rename_target is None:
                return
            target = self.panels.saves.rename(self.panels.rename_target, self.panels.text)
            self.panels.rename_target = target
            self.set_toast(f"已改名为：{target.name}")
        elif mode == "import":
            game, target = self.panels.saves.import_file(self.panels.text)
            self._replace_game(game)
            self.set_toast(f"已导入并读取：{target.name}")

    def _replace_game(self, game: Game, preserve_camera: bool = False) -> None:
        previous_modal = self.panels.modal
        self.game = game
        if self.net_session is not None:
            self.net_session.game = game
        self.renderer.set_game(game)
        self.session = Session(spectate=bool(self.net_session and self.net_session.spectate))
        self._cancel_modes()
        self.logs = list(game.logs[-200:])
        self.bus.clear()
        self.panels.close()
        if not preserve_camera:
            self._focus_home()
        elif previous_modal not in (None, "network", "gameover"):
            self.panels.open(previous_modal, game)
        if game.over:
            self.panels.open("gameover", game)

    def _focus_home(self) -> None:
        player = self.game.player()
        if player is None:
            return
        for galaxy in self.game.galaxies:
            if galaxy.id == player.home_gal:
                self.camera.focus(galaxy.q, galaxy.r)
                return


def run(game: Game, title: str = "黑暗森林", *, max_frames: int | None = None,
        screenshot_path: str | Path | None = None, save_root: Path | None = None,
        tutorial: TutorialGuide | None = None, profile: PlayerProfile | None = None,
        normal_game_factory: Callable[[], Game] | None = None) -> int:
    """启动窗口。``max_frames`` 只用于自动测试；正常玩游戏时保持 None。"""
    pygame.init()
    screen = pygame.display.set_mode((1280, 800), pygame.RESIZABLE)
    pygame.display.set_caption(title)
    clock = pygame.time.Clock()
    app = DarkForestApp(game, title, save_root=save_root, tutorial=tutorial, profile=profile,
                        normal_game_factory=normal_game_factory)
    frame = 0
    try:
        while app.running:
            for event in pygame.event.get():
                if event.type == pygame.VIDEORESIZE:
                    screen = pygame.display.set_mode(event.size, pygame.RESIZABLE)
                app.handle_event(event)
            app.draw(screen)
            pygame.display.flip()
            frame += 1
            if screenshot_path is not None and frame == 1:
                target = Path(screenshot_path)
                target.parent.mkdir(parents=True, exist_ok=True)
                pygame.image.save(screen, str(target))
            app.fps = clock.get_fps()
            clock.tick(60)
            if max_frames is not None and frame >= max_frames:
                break
    finally:
        if app.net_session is not None:
            app.net_session.client.close()
        pygame.quit()
    return 0


if __name__ == "__main__":  # pragma: no cover
    from ..core.demo import make_demo_game

    raise SystemExit(run(make_demo_game()))
