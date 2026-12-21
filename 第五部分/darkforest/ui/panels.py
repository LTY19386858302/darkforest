"""侧栏、弹窗和存档管理。

面板只负责显示与收集操作；游戏规则仍然通过 ``core.api`` 调用。
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

import pygame

from ..core import api
from ..core.rules import CIVICS, PLANET_TYPES, POLICIES, STARS, TECHS, UNIT_TYPES
from ..core.state import Game, Session, Tile, Unit
from .theme import (
    BORDER,
    CYAN,
    DIM,
    GREEN,
    PANEL_LIGHT,
    RED,
    TEXT,
    YELLOW,
    Button,
    Fonts,
    draw_button,
    draw_wrapped,
    panel_box,
)

KIND_NAMES = {"void": "空旷宇宙", "star": "恒星", "planet": "行星", "dust": "尘埃带"}


class PanelManager:
    def __init__(self, fonts: Fonts, save_root: Path) -> None:
        self.fonts = fonts
        self.saves = SaveManager(save_root)
        self.modal: str | None = None
        self.side_rect: pygame.Rect | None = None
        self.text_rect: pygame.Rect | None = None
        self.save_tab = "manual"
        self.input_mode = "save"
        self.text = ""
        self.rename_target: Path | None = None
        self.confirm_delete: Path | None = None
        self.net_server = "http://127.0.0.1:8787"
        self.net_room = ""
        self.net_name = "人类"
        self.net_status = "输入服务器地址后创建或加入房间。"
        self.net_focus = "server"
        self.net_players: list[dict] = []
        self.net_busy = False
        self.net_can_start = False

    def open(self, name: str, game: Game) -> None:
        self.modal = name
        self.confirm_delete = None
        if name == "save":
            self.input_mode = "save"
            self.rename_target = None
            self.text = f"第{game.turn}回合"

    def close(self) -> None:
        self.modal = None
        self.text_rect = None
        self.confirm_delete = None

    def blocks_map(self, pos: tuple[int, int]) -> bool:
        if self.modal is not None:
            return True
        return self.side_rect is not None and self.side_rect.collidepoint(pos)

    def draw_side(self, surface: pygame.Surface, game: Game,
                  session: Session) -> list[Button]:
        self.side_rect = None
        if session.sel_unit is None and session.sel_tile is None:
            return []
        width, height = surface.get_size()
        rect = pygame.Rect(width - 318, 66, 306, max(360, height - 158))
        self.side_rect = rect
        if session.sel_unit is not None:
            return self._unit_panel(surface, rect, game, session.sel_unit)
        return self._tile_panel(surface, rect, game, session.sel_tile)

    def _unit_panel(self, surface, rect: pygame.Rect, game: Game,
                    unit: Unit) -> list[Button]:
        panel_box(surface, rect, "单位详情", self.fonts.normal)
        info = UNIT_TYPES.get(unit.type)
        name = info.name if info else unit.type
        owner = game.civ(unit.civ_id)
        y = rect.y + 54
        surface.blit(self.fonts.large.render(f"{name} · {unit.num}", True, TEXT),
                     (rect.x + 14, y))
        y += 36
        rows = [
            f"归属：{owner.name if owner else '无主残骸'}",
            f"位置：({unit.q}, {unit.r})",
            f"生命：{unit.hp}/100    移动力：{unit.moves}",
            f"定位：{info.tag if info else '未知'}    维护：{info.upkeep if info else '--'}",
        ]
        if unit.curvature:
            rows.append("已安装曲率引擎")
        if unit.recuperate:
            rows.append(f"休整中：还需 {unit.recuperate} 回合")
        if unit.refit_turns:
            rows.append(f"曲率改造：还需 {unit.refit_turns} 回合")
        for row in rows:
            surface.blit(self.fonts.small.render(row, True, DIM), (rect.x + 14, y))
            y += 24
        try:
            power_text = f"{api.power(unit):.1f}"
        except NotImplementedError:
            power_text = "等待③"
        surface.blit(self.fonts.normal.render(f"战力：{power_text}", True, CYAN),
                     (rect.x + 14, y + 5))

        buttons: list[Button] = []
        player = game.player()
        own = player is not None and unit.civ_id == player.id and not unit.derelict
        actions = [("移动 M", "unit_move", unit.moves > 0, "选择本回合可到达的格子"),
                   ("攻击 A", "unit_attack", unit.moves > 0 and (info is None or not info.untargetable),
                    "选择相邻的敌方单位或地块"),
                   ("殖民 C", "unit_colonize", api.can_colonize(game, unit),
                    "殖民船必须停在无主、未毁坏的行星上"),
                   ("驻守 F", "unit_fortify", unit.moves > 0, "结束本回合并进入驻守状态")]
        if unit.type == "ark":
            actions.append(("方舟启航", "unit_launch", True, "抵达星图边缘后获得曲率航行胜利"))
        elif unit.type == "lightbullet":
            actions.append(("光粒打击", "unit_lightbullet", unit.moves > 0, "选择已抵达的敌方恒星"))
        elif unit.type == "dualvector":
            actions.append(("展开二向箔", "unit_dualvector", unit.moves > 0, "在所在敌方地块展开"))
        for i, (text, action, available, hint) in enumerate(actions):
            button = Button(pygame.Rect(rect.x + 14, rect.bottom - 40 * len(actions) - 12 + i * 40,
                                        rect.width - 28, 34), text, action,
                            enabled=own and available, hint=hint)
            draw_button(surface, button, self.fonts.normal)
            buttons.append(button)
        if not own:
            draw_wrapped(surface, self.fonts.small, "只能指挥自己的单位。",
                         pygame.Rect(rect.x + 14, rect.bottom - 38, rect.width - 28, 30), DIM)
        return buttons

    def _tile_panel(self, surface, rect: pygame.Rect, game: Game,
                    tile: Tile | None) -> list[Button]:
        if tile is None:
            return []
        panel_box(surface, rect, "地块详情", self.fonts.normal)
        y = rect.y + 54
        title = KIND_NAMES.get(tile.kind, tile.kind)
        if tile.kind == "planet" and tile.planet_type in PLANET_TYPES:
            title = PLANET_TYPES[tile.planet_type].name
        elif tile.kind == "star" and tile.star_type in STARS:
            title = STARS[tile.star_type].name
        if tile.ruined:
            title += "（废墟）"
        surface.blit(self.fonts.large.render(title, True, TEXT), (rect.x + 14, y))
        y += 38
        owner = game.civ(tile.owner) if tile.owner is not None else None
        galaxy = game.galaxies[tile.galaxy_id] if tile.galaxy_id is not None else None
        rows = [
            f"坐标：({tile.q}, {tile.r})",
            f"归属：{owner.name if owner else '无主'}    人口：{tile.pop}",
            f"耐久：{tile.hp}/100    星系：{galaxy.name if galaxy else '--'}",
        ]
        if tile.flattened:
            rows.append("状态：已被二向箔压平")
        if tile.fracture:
            rows.append(f"四维碎片：剩余 {tile.fracture_life} 回合")
        if tile.buildings:
            rows.append("建筑：" + "、".join(tile.buildings))
        else:
            rows.append("建筑：无")
        if tile.queue:
            queue = api.queue_info(game, tile)
            if queue:
                rows.append(f"建造中：{queue['name']}  {queue['progress']}/{queue['turns']}，还需 {queue['left']} 回合")
        for row in rows:
            y = draw_wrapped(surface, self.fonts.small, row,
                             pygame.Rect(rect.x + 14, y, rect.width - 28, 44), DIM, 2) + 2

        buttons: list[Button] = []
        player = game.player()
        can_show_build = player is not None and tile.owner == player.id and tile.kind == "planet"
        if not can_show_build:
            return buttons
        y += 5
        pygame.draw.line(surface, BORDER, (rect.x + 12, y), (rect.right - 12, y))
        surface.blit(self.fonts.normal.render("建造选项（能否建造由③判断）", True, CYAN),
                     (rect.x + 14, y + 8))
        y += 40
        options = api.buildable(game, tile, player)
        column_width = (rect.width - 34) // 2
        for i, item in enumerate(options):
            kind, key = str(item["kind"]), str(item["key"])
            name, cost = str(item["name"]), int(item["cost"])
            col, row = i % 2, i // 2
            button_rect = pygame.Rect(rect.x + 14 + col * (column_width + 6),
                                      y + row * 36, column_width, 31)
            if button_rect.bottom > rect.bottom - 10:
                continue
            text = f"{name} {cost}"
            enabled = tile.queue is None and player.energy >= cost
            button = Button(button_rect, text, "build", value=(kind, key), enabled=enabled,
                            hint=f"{item['turns']} 回合；需要 {cost} 能源")
            draw_button(surface, button, self.fonts.small)
            buttons.append(button)
        return buttons

    # ------------------------------------------------------------ 弹窗
    def draw_modal(self, surface: pygame.Surface, game: Game) -> list[Button]:
        self.text_rect = None
        if self.modal is None:
            return []
        shade = pygame.Surface(surface.get_size(), pygame.SRCALPHA)
        shade.fill((0, 0, 0, 175))
        surface.blit(shade, (0, 0))
        width = min(920, surface.get_width() - 60)
        height = min(640, surface.get_height() - 60)
        rect = pygame.Rect((surface.get_width() - width) // 2,
                           (surface.get_height() - height) // 2, width, height)
        titles = {"tech": "科技树", "civics": "市政与政策", "diplo": "文明外交",
                  "save": "存档管理", "menu": "游戏菜单", "help": "操作说明",
                  "gameover": "本局结束", "victory": "胜利进度", "network": "联机大厅"}
        panel_box(surface, rect, titles.get(self.modal, ""), self.fonts.large)
        buttons = [Button(pygame.Rect(rect.right - 48, rect.y + 10, 34, 30), "×", "close_modal")]
        draw_button(surface, buttons[0], self.fonts.normal)
        if self.modal == "tech":
            buttons += self._tech_tree(surface, rect, game)
        elif self.modal == "civics":
            buttons += self._civics(surface, rect, game)
        elif self.modal == "diplo":
            buttons += self._diplomacy(surface, rect, game)
        elif self.modal == "save":
            buttons += self._save_panel(surface, rect, game)
        elif self.modal == "menu":
            buttons += self._menu(surface, rect)
        elif self.modal == "help":
            self._help(surface, rect)
        elif self.modal == "gameover":
            self._gameover(surface, rect, game)
        elif self.modal == "victory":
            self._victory(surface, rect, game)
        elif self.modal == "network":
            buttons += self._network(surface, rect)
        return buttons

    def _menu(self, surface, rect: pygame.Rect) -> list[Button]:
        labels = [("继续游戏", "close_modal", None), ("保存游戏", "open_save", None),
                  ("联机大厅", "open_network", None), ("胜利进度", "open_victory", None),
                  ("操作说明", "open_help", None), ("退出游戏", "quit", None)]
        buttons = []
        for i, (text, action, value) in enumerate(labels):
            button = Button(pygame.Rect(rect.centerx - 140, rect.y + 100 + i * 60, 280, 42),
                            text, action, value=value)
            draw_button(surface, button, self.fonts.normal)
            buttons.append(button)
        return buttons

    def _help(self, surface, rect: pygame.Rect) -> None:
        text = (
            "【地图】左键点击选择单位或地块；按住左键拖动地图；滚轮缩放。"
            "缩放始终以鼠标为中心，轻微手抖不会被当成拖动。\n\n"
            "【单位】M 移动、A 攻击、C 殖民、F 驻守。方舟抵达星图边缘后可启航；"
            "光粒与二向箔通过单位面板发动。\n\n"
            "【界面】T 科技树，D 外交，L 存档，J 展开/收起日志，H 回到母星，"
            "Enter 结束回合，Esc 关闭窗口或打开菜单。科技树内可切换市政与政策。\n\n"
            "【存档】手动存档可以随时命名。自动存档每 5 回合生成。"
            "存档页支持读取、改名、删除、导入和导出。\n\n"
            "【联机】菜单进入联机大厅。房主开始游戏并统一结算；客人通过快照同步，"
            "按 Enter 表示本回合已准备。"
        )
        draw_wrapped(surface, self.fonts.normal, text,
                     pygame.Rect(rect.x + 34, rect.y + 70, rect.width - 68, rect.height - 100),
                     TEXT, 9)

    def _gameover(self, surface, rect: pygame.Rect, game: Game) -> None:
        title = "文明延续" if game.won else "文明毁灭"
        color = GREEN if game.won else RED
        image = self.fonts.title.render(title, True, color)
        surface.blit(image, image.get_rect(center=(rect.centerx, rect.centery - 30)))
        detail = f"你坚持到了第 {game.turn} 回合。"
        surface.blit(self.fonts.normal.render(detail, True, TEXT),
                     (rect.centerx - 90, rect.centery + 20))

    def _tech_tree(self, surface, rect: pygame.Rect, game: Game) -> list[Button]:
        if not TECHS:
            draw_wrapped(surface, self.fonts.normal,
                         "③ 尚未提供科技数据。\n\n这里已经支持四层布局、前置连线和"
                         "“已研究 / 可研究 / 未解锁”三种状态；等 TECHS 表填入数据后会自动显示。",
                         pygame.Rect(rect.x + 50, rect.y + 110, rect.width - 100, 230), DIM, 10)
            return []
        player = game.player()
        researched = player.researched if player else set()
        content = pygame.Rect(rect.x + 22, rect.y + 62, rect.width - 44, rect.height - 82)
        positions = tech_tree_layout(content)
        for key in positions:
            item = TECHS[key]
            for requirement in _requirements(item):
                if requirement in positions:
                    start = positions[key].midtop
                    end = positions[requirement].midbottom
                    pygame.draw.line(surface, BORDER, start, end, 2)
        buttons = []
        for key, node in positions.items():
            item = TECHS[key]
            requirements = _requirements(item)
            if key in researched:
                status, color = "已研究", GREEN
            elif all(req in researched for req in requirements):
                status, color = "可研究", CYAN
            else:
                status, color = "未解锁", DIM
            name = str(_field(item, "name", key))
            cost = _field(item, "cost", "--")
            if player and key == player.researching:
                status = f"研究中 {player.tech_prog.get(key, 0):.0f}/{cost}"
            button = Button(node, f"{name}\n{cost} · {status}", "tech_research", value=key,
                            enabled=status == "可研究" or status.startswith("研究中"))
            self._draw_tech_node(surface, button, color)
            buttons.append(button)
        civic_button = Button(pygame.Rect(rect.right - 210, rect.y + 10, 150, 30),
                              "市政与政策", "open_civics")
        draw_button(surface, civic_button, self.fonts.small)
        buttons.append(civic_button)
        return buttons

    def _draw_tech_node(self, surface, button: Button, color) -> None:
        pygame.draw.rect(surface, PANEL_LIGHT, button.rect, border_radius=6)
        pygame.draw.rect(surface, color, button.rect, 2, border_radius=6)
        first, second = (button.text.split("\n", 1) + [""])[:2]
        name = self.fonts.normal.render(first, True, TEXT)
        surface.blit(name, name.get_rect(center=(button.rect.centerx, button.rect.y + 22)))
        status = self.fonts.small.render(second, True, color)
        surface.blit(status, status.get_rect(center=(button.rect.centerx, button.rect.bottom - 18)))

    def _civics(self, surface, rect: pygame.Rect, game: Game) -> list[Button]:
        player = game.player()
        buttons = [Button(pygame.Rect(rect.right - 180, rect.y + 10, 120, 30),
                          "返回科技", "open_tech")]
        draw_button(surface, buttons[0], self.fonts.small)
        if player is None:
            return buttons
        surface.blit(self.fonts.normal.render("市政（文化自动推进）", True, CYAN),
                     (rect.x + 28, rect.y + 62))
        for index, civic in enumerate(CIVICS.values()):
            row = pygame.Rect(rect.x + 24, rect.y + 96 + index * 62, 480, 54)
            pygame.draw.rect(surface, PANEL_LIGHT, row, border_radius=5)
            done = civic.id in player.civics_done
            available = all(req in player.civics_done for req in civic.reqs)
            status = "已完成" if done else "可推行" if available else "未解锁"
            if civic.id == player.civic:
                status += f"  {player.civ_prog.get(civic.id, 0):.0f}/{civic.cost}"
            surface.blit(self.fonts.normal.render(f"{civic.name} · {civic.cost}", True, TEXT),
                         (row.x + 12, row.y + 6))
            surface.blit(self.fonts.small.render(civic.note, True, DIM), (row.x + 12, row.y + 30))
            button = Button(pygame.Rect(row.right - 92, row.y + 10, 80, 34), status,
                            "choose_civic", value=civic.id, enabled=available and not done)
            draw_button(surface, button, self.fonts.small)
            buttons.append(button)
        surface.blit(self.fonts.normal.render("政策（同槽自动替换）", True, CYAN),
                     (rect.x + 536, rect.y + 62))
        unlocked = set(api.unlocked_policies(player))
        for index, policy in enumerate(POLICIES.values()):
            row = pygame.Rect(rect.x + 532, rect.y + 96 + index * 62, rect.width - 556, 54)
            pygame.draw.rect(surface, PANEL_LIGHT, row, border_radius=5)
            active = player.policies.get(policy.slot) == policy.id
            surface.blit(self.fonts.normal.render(policy.name + (" · 已启用" if active else ""),
                                                True, GREEN if active else TEXT),
                         (row.x + 12, row.y + 6))
            surface.blit(self.fonts.small.render(policy.desc, True, DIM), (row.x + 12, row.y + 30))
            button = Button(pygame.Rect(row.right - 76, row.y + 10, 64, 34),
                            "已选" if active else "启用", "adopt_policy", value=policy.id,
                            enabled=policy.id in unlocked and not active)
            draw_button(surface, button, self.fonts.small)
            buttons.append(button)
        return buttons

    def _victory(self, surface, rect: pygame.Rect, game: Game) -> None:
        player = game.player()
        progress = api.victory_progress(game, player.id if player else 0)
        conquest = progress.get("conquest", {})
        sword = progress.get("swordholder", {})
        curvature = progress.get("curvature", {})
        lines = [
            f"统治胜利：仍有 {conquest.get('left', 0)} 个文明存活。",
            f"执剑人胜利：天线 {sword.get('antennas', 0)}/{sword.get('need', 0)}；"
            f"执剑人科技：{'已完成' if sword.get('tech') else '未完成'}。",
            f"曲率航行胜利：建造星舰方舟并抵达星图边缘；已启航 {curvature.get('launched', 0)} 艘。",
            "文明延续：保住至少一颗殖民行星，或保留一艘殖民船。",
        ]
        draw_wrapped(surface, self.fonts.normal, "\n\n".join(lines),
                     pygame.Rect(rect.x + 40, rect.y + 90, rect.width - 80, 400), TEXT, 8)

    def _network(self, surface, rect: pygame.Rect) -> list[Button]:
        buttons: list[Button] = []
        fields = [("server", "服务器", self.net_server),
                  ("room", "房间号", self.net_room), ("name", "文明名", self.net_name)]
        for index, (key, label, value) in enumerate(fields):
            y = rect.y + 70 + index * 52
            surface.blit(self.fonts.normal.render(label, True, DIM), (rect.x + 30, y + 8))
            field_rect = pygame.Rect(rect.x + 120, y, rect.width - 300, 38)
            pygame.draw.rect(surface, (5, 10, 20), field_rect, border_radius=4)
            pygame.draw.rect(surface, CYAN if self.net_focus == key else BORDER,
                             field_rect, 1, border_radius=4)
            surface.blit(self.fonts.normal.render(value + ("│" if self.net_focus == key else ""),
                                                True, TEXT), (field_rect.x + 10, y + 7))
            focus = Button(field_rect, "", "network_focus", value=key)
            buttons.append(focus)
        specs = [("测试连接", "network_test"), ("创建房间", "network_create"),
                 ("加入房间", "network_join"), ("重连", "network_rejoin")]
        for index, (text, action) in enumerate(specs):
            button = Button(pygame.Rect(rect.x + 30 + index * 180, rect.y + 238, 164, 38),
                            text, action, enabled=not self.net_busy)
            draw_button(surface, button, self.fonts.small)
            buttons.append(button)
        start = Button(pygame.Rect(rect.right - 190, rect.y + 238, 150, 38),
                       "开始游戏", "network_start", enabled=self.net_can_start and not self.net_busy)
        draw_button(surface, start, self.fonts.small)
        buttons.append(start)
        draw_wrapped(surface, self.fonts.normal, self.net_status,
                     pygame.Rect(rect.x + 30, rect.y + 296, rect.width - 60, 70), YELLOW)
        surface.blit(self.fonts.normal.render("房间成员", True, CYAN), (rect.x + 30, rect.y + 378))
        if not self.net_players:
            surface.blit(self.fonts.small.render("尚未进入房间", True, DIM),
                         (rect.x + 30, rect.y + 414))
        for index, player in enumerate(self.net_players[:6]):
            state = "在线" if player.get("online", True) else "离线"
            text = f"{player.get('slot')}. {player.get('name')} · {state}"
            surface.blit(self.fonts.normal.render(text, True, TEXT),
                         (rect.x + 30, rect.y + 414 + index * 30))
        return buttons

    def _diplomacy(self, surface, rect: pygame.Rect, game: Game) -> list[Button]:
        buttons = []
        player = game.player()
        others = [c for c in game.civs if player is None or c.id != player.id]
        if not others:
            surface.blit(self.fonts.normal.render("这片星域还没有其他文明。", True, DIM),
                         (rect.x + 30, rect.y + 80))
            return []
        row_height = min(82, max(58, (rect.height - 100) // len(others)))
        for i, civ in enumerate(others):
            row = pygame.Rect(rect.x + 24, rect.y + 62 + i * row_height,
                              rect.width - 48, row_height - 8)
            pygame.draw.rect(surface, PANEL_LIGHT, row, border_radius=5)
            at_war = player is not None and civ.id in player.war_with
            state = "交战中" if at_war else ("已灭亡" if not civ.alive else "和平")
            try:
                attitude_value = float(api.attitude_of(game, civ))
                attitude = f"{attitude_value:+.0f}"
            except NotImplementedError:
                attitude_value = None
                attitude = "等待③"
            surface.blit(self.fonts.normal.render(civ.name, True, TEXT), (row.x + 12, row.y + 8))
            surface.blit(self.fonts.small.render(f"态度：{attitude}    状态：{state}",
                                                True, RED if at_war else DIM),
                         (row.x + 12, row.y + 34))
            # 态度条只负责显示③的结果：左侧敌对、右侧友好，灰色表示未知。
            bar = pygame.Rect(row.x + 225, row.y + 40, 120, 7)
            pygame.draw.rect(surface, BORDER, bar, border_radius=3)
            if attitude_value is not None:
                ratio = (max(-100.0, min(100.0, attitude_value)) + 100) / 200
                fill = bar.copy()
                fill.width = max(2, round(bar.width * ratio))
                pygame.draw.rect(surface, GREEN if ratio >= 0.5 else RED, fill, border_radius=3)
            pygame.draw.line(surface, TEXT, (bar.centerx, bar.y - 2),
                             (bar.centerx, bar.bottom + 2), 1)
            specs = [("宣战", "declare_war", not at_war and civ.alive),
                     ("议和", "make_peace", at_war and civ.alive),
                     ("赠礼 50", "send_gift", civ.alive and player is not None and player.energy >= 50)]
            for j, (text, action, enabled) in enumerate(specs):
                button = Button(pygame.Rect(row.right - 318 + j * 102, row.y + 10, 96, 34),
                                text, action, enabled=enabled, value=civ.id)
                draw_button(surface, button, self.fonts.small)
                buttons.append(button)
        return buttons

    def _save_panel(self, surface, rect: pygame.Rect, game: Game) -> list[Button]:
        buttons = []
        for i, (label, value) in enumerate((("手动存档", "manual"), ("自动存档", "auto"))):
            button = Button(pygame.Rect(rect.x + 24 + i * 130, rect.y + 56, 120, 34),
                            label, "save_tab", value=value)
            draw_button(surface, button, self.fonts.normal)
            buttons.append(button)
        import_button = Button(pygame.Rect(rect.right - 192, rect.y + 56, 166, 34),
                               "从文件导入", "save_import_mode")
        draw_button(surface, import_button, self.fonts.normal)
        buttons.append(import_button)

        y = rect.y + 102
        if self.save_tab == "manual" or self.input_mode == "import":
            labels = {"save": "存档名称", "rename": "新的名称", "import": "文件完整路径"}
            confirm_text = {"save": "保存当前游戏", "rename": "确认改名", "import": "导入并读取"}
            surface.blit(self.fonts.small.render(labels[self.input_mode], True, DIM),
                         (rect.x + 26, y + 10))
            self.text_rect = pygame.Rect(rect.x + 112, y, rect.width - 312, 36)
            pygame.draw.rect(surface, (5, 10, 20), self.text_rect, border_radius=4)
            pygame.draw.rect(surface, CYAN, self.text_rect, 1, border_radius=4)
            text = self.text
            while text and self.fonts.normal.size(text + "│")[0] > self.text_rect.width - 18:
                text = text[1:]
            surface.blit(self.fonts.normal.render(text + "│", True, TEXT),
                         (self.text_rect.x + 8, self.text_rect.y + 7))
            confirm = Button(pygame.Rect(rect.right - 186, y, 160, 36),
                             confirm_text[self.input_mode], "save_confirm")
            draw_button(surface, confirm, self.fonts.small)
            buttons.append(confirm)
            y += 48
        else:
            surface.blit(self.fonts.small.render("每 5 回合自动保存；也可以读取较早的自动存档。",
                                                True, DIM), (rect.x + 26, y + 10))
            y += 38

        files = self.saves.list_saves(self.save_tab)
        if not files:
            surface.blit(self.fonts.normal.render("这里还没有存档。", True, DIM),
                         (rect.x + 30, y + 26))
        for path in files[:6]:
            row = pygame.Rect(rect.x + 24, y, rect.width - 48, 54)
            pygame.draw.rect(surface, PANEL_LIGHT, row, border_radius=4)
            surface.blit(self.fonts.normal.render(path.stem, True, TEXT), (row.x + 12, row.y + 7))
            modified = datetime.fromtimestamp(path.stat().st_mtime).strftime("%m-%d %H:%M")
            surface.blit(self.fonts.small.render(modified, True, DIM), (row.x + 12, row.y + 31))
            specs = [("读取", "save_load", True), ("改名", "save_rename_mode", True),
                     ("导出", "save_export", True),
                     ("确认删" if self.confirm_delete == path else "删除", "save_delete", True)]
            for j, (text, action, enabled) in enumerate(specs):
                button = Button(pygame.Rect(row.right - 326 + j * 80, row.y + 10, 74, 34),
                                text, action, enabled=enabled, value=path)
                draw_button(surface, button, self.fonts.small)
                buttons.append(button)
            y += 60
            if y + 54 > rect.bottom - 34:
                break
        if self.confirm_delete is not None:
            surface.blit(self.fonts.small.render("再点一次“确认删”才会删除；切换窗口可取消。",
                                                True, RED), (rect.x + 26, rect.bottom - 28))
        return buttons


class SaveManager:
    """用普通 JSON 文件管理存档，不引入数据库或其他依赖。"""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.manual_dir = root / "manual"
        self.auto_dir = root / "auto"
        self.export_dir = root / "exports"

    def list_saves(self, kind: str) -> list[Path]:
        folder = self.auto_dir if kind == "auto" else self.manual_dir
        if not folder.exists():
            return []
        return sorted(folder.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)

    def save(self, game: Game, name: str) -> Path:
        filename = _safe_filename(name) or "未命名存档"
        path = self.manual_dir / f"{filename}.json"
        self._write(game, path)
        return path

    def load(self, path: Path) -> Game:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError as exc:
            raise ValueError("找不到这个存档文件") from exc
        except json.JSONDecodeError as exc:
            raise ValueError(f"存档不是合法的 JSON：{exc}") from exc
        if not isinstance(data, dict):
            raise ValueError("存档顶层应该是一个 JSON 对象")
        return api.from_json(data)

    def rename(self, path: Path, new_name: str) -> Path:
        filename = _safe_filename(new_name)
        if not filename:
            raise ValueError("新名称不能为空")
        target = path.with_name(filename + ".json")
        if target.exists() and target != path:
            raise ValueError("已经有同名存档，请换一个名称")
        path.rename(target)
        return target

    def delete(self, path: Path) -> None:
        path.unlink()

    def export(self, path: Path) -> Path:
        target = _unique_path(self.export_dir / path.name)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(path.read_bytes())
        return target

    def import_file(self, source_text: str) -> tuple[Game, Path]:
        source = Path(source_text.strip().strip('"'))
        game = self.load(source)
        target = _unique_path(self.manual_dir / ((_safe_filename(source.stem) or "导入存档") + ".json"))
        self._write(game, target)
        return game, target

    @staticmethod
    def _write(game: Game, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        text = json.dumps(api.to_json(game), ensure_ascii=False, sort_keys=True, indent=2)
        temporary = path.with_name(path.name + ".tmp")
        temporary.write_text(text, encoding="utf-8")
        temporary.replace(path)


def _safe_filename(name: str) -> str:
    name = Path(name.strip()).stem
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .")[:60]


def _unique_path(path: Path) -> Path:
    if not path.exists():
        return path
    for i in range(2, 1000):
        candidate = path.with_name(f"{path.stem}_{i}{path.suffix}")
        if not candidate.exists():
            return candidate
    raise ValueError("同名文件太多，请先整理存档目录")


def _field(item, name: str, default=None):
    if isinstance(item, dict):
        return item.get(name, default)
    return getattr(item, name, default)


def _requirements(item) -> list[str]:
    for name in ("requires", "prerequisites", "pre", "deps"):
        value = _field(item, name, None)
        if value is not None:
            return [value] if isinstance(value, str) else list(value)
    return []


def tech_tree_layout(rect: pygame.Rect) -> dict[str, pygame.Rect]:
    """把科技按 tier 分成四层；相同层从上到下排列。"""
    tiers: list[list[str]] = [[], [], [], []]
    for key, item in TECHS.items():
        tier = int(_field(item, "tier", _field(item, "stage", 1)))
        tiers[max(0, min(3, tier - 1))].append(str(key))
    max_rows = max((len(row) for row in tiers), default=1)
    row_height = min(82, max(58, (rect.height - 12) // max(1, max_rows)))
    column_width = rect.width / 4
    result = {}
    for tier, keys in enumerate(tiers):
        node_width = min(180, int(column_width) - 16)
        for row, key in enumerate(keys):
            x = round(rect.x + tier * column_width + (column_width - node_width) / 2)
            result[key] = pygame.Rect(x, rect.y + row * row_height, node_width, row_height - 10)
    return result
