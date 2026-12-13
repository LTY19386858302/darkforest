"""绘制星图、天体和飞船。

静态内容放在缓存里；飞船、选中框和可达范围每帧重画。
"""

from __future__ import annotations

import os

import math

import pygame

from ..core.hex import SIDES, corners, pixel
from ..core.rules import PLANET_TYPES, STARS
from ..core.state import Game, Session, Tile, Unit
from .camera import Camera
from .theme import (
    BG,
    CYAN,
    DIM,
    DUST,
    GREEN,
    GRID,
    PURPLE,
    RED,
    TEXT,
    VOID,
    YELLOW,
    Fonts,
    mix,
    rgb,
)


class WorldRenderer:
    def __init__(self, game: Game, fonts: Fonts) -> None:
        self.game = game
        self.fonts = fonts
        self.revision = 0
        self.cache: pygame.Surface | None = None
        self.cache_key: tuple | None = None
        self.rows: dict[int, list[Tile]] = {}
        self._index_tiles()

    def set_game(self, game: Game) -> None:
        self.game = game
        self._index_tiles()
        self.invalidate()

    def invalidate(self) -> None:
        """游戏内容变化后调用，下一帧重新制作静态层。"""
        self.revision += 1
        self.cache_key = None

    def _index_tiles(self) -> None:
        """尖顶六边形按 r 分成横行，查找可见格子时只需检查可见横行。"""
        self.rows = {}
        for tile in self.game.tiles.values():
            self.rows.setdefault(tile.r, []).append(tile)
        for tiles in self.rows.values():
            tiles.sort(key=lambda t: t.q)

    def draw(self, surface: pygame.Surface, camera: Camera, session: Session,
             reachable: set[tuple[int, int]] | None = None,
             hover: tuple[int, int] | None = None, mode: str | None = None) -> None:
        key = (surface.get_size(), round(camera.x, 3), round(camera.y, 3),
               round(camera.zoom, 4), self.revision)
        if self.cache is None or key != self.cache_key:
            # 星场也一起烘进缓存，而且用不透明 Surface：
            # 全屏 SRCALPHA blit 是软件渲染里最贵的一步，这里能省掉。
            self.cache = pygame.Surface(surface.get_size())
            self._draw_starfield(self.cache, camera)
            self._draw_static(self.cache, camera)
            self.cache_key = key
        surface.blit(self.cache, (0, 0))
        self._draw_dynamic(surface, camera, session, reachable or set(), hover, mode)

    def _draw_starfield(self, surface: pygame.Surface, camera: Camera) -> None:
        """用固定公式撒星星，不使用随机数，因此画面不会闪烁。"""
        width, height = surface.get_size()
        surface.fill(BG)
        for i in range(130):
            x = (i * 197 + 37 - camera.x * camera.zoom * 0.035) % width
            y = (i * i * 43 + i * 29 + 11 - camera.y * camera.zoom * 0.035) % height
            brightness = 65 + (i * 31) % 110
            radius = 2 if i % 17 == 0 else 1
            pygame.draw.circle(surface, (brightness, brightness, min(255, brightness + 25)),
                               (round(x), round(y)), radius)

    def _visible_tiles(self, surface: pygame.Surface, camera: Camera):
        width, height = surface.get_size()
        _, top = camera.screen_to_world(0, 0, (width, height))
        _, bottom = camera.screen_to_world(width, height, (width, height))
        r0 = math.floor(top / (1.5 * SIDES)) - 2
        r1 = math.ceil(bottom / (1.5 * SIDES)) + 2
        margin = SIDES * camera.zoom * 2
        for r in range(r0, r1 + 1):
            for tile in self.rows.get(r, []):
                wx, wy = pixel(tile.q, tile.r)
                sx, sy = camera.world_to_screen(wx, wy, (width, height))
                if -margin <= sx <= width + margin and -margin <= sy <= height + margin:
                    yield tile, sx, sy

    def _draw_static(self, surface: pygame.Surface, camera: Camera) -> None:
        side = SIDES * camera.zoom
        if side < 3:
            return
        for tile, sx, sy in self._visible_tiles(surface, camera):
            known = tile.coord in self.game.explored or tile.coord in self.game.revealed
            pts = hex_points(sx, sy, side)  # 与邻居精确共用一条边，不向外放大格子
            pygame.draw.polygon(surface, self._tile_color(tile, known), pts)
            if side >= 9:              # 缩太小就没必要描边，省一半绘制开销
                pygame.draw.polygon(surface, GRID if known else VOID, pts, 1)
            if not known:
                continue
            if tile.kind == "dust":
                self._draw_dust(surface, sx, sy, side, tile)
            if tile.kind == "star":
                self._draw_star(surface, tile, sx, sy, side)
            elif tile.kind == "planet":
                self._draw_planet(surface, tile, sx, sy, side)
            if tile.fracture:
                self._draw_fracture(surface, sx, sy, side)
            if tile.ruined:
                self._draw_ruin(surface, sx, sy, side)
            if tile.buildings:
                self._draw_buildings(surface, tile, sx, sy, side)
        self._draw_galaxy_names(surface, camera)

    def _tile_color(self, tile: Tile, known: bool):
        if not known:
            return (6, 10, 18)
        if tile.kind == "dust":
            return DUST
        if tile.owner is not None:
            civ = self.game.civ(tile.owner)
            if civ:
                return mix(rgb(civ.color), BG, 0.68)
        if tile.kind == "planet" and tile.planet_type in PLANET_TYPES:
            return mix(rgb(PLANET_TYPES[tile.planet_type].color), BG, 0.68)
        shades = ((11, 16, 29), (12, 19, 35), (10, 15, 27))
        return shades[(tile.q * 7 + tile.r * 13) % 3]

    @staticmethod
    def _draw_dust(surface, sx, sy, side, tile) -> None:
        for i in range(5):
            dx = ((tile.q * 17 + tile.r * 11 + i * 23) % 31) / 31 - 0.5
            dy = ((tile.q * 7 - tile.r * 19 + i * 13) % 29) / 29 - 0.5
            radius = max(1, round(side * 0.07))
            pygame.draw.circle(surface, (115, 100, 57, 130),
                               (round(sx + dx * side), round(sy + dy * side)), radius)

    @staticmethod
    def _draw_star(surface, tile: Tile, sx, sy, side) -> None:
        info = STARS.get(tile.star_type or "yellow", STARS["yellow"])
        color = rgb(info.color)
        radius = max(5, round(side * 0.34))
        for scale, alpha in ((1.9, 20), (1.45, 45)):
            pygame.draw.circle(surface, (*color, alpha), (round(sx), round(sy)),
                               round(radius * scale))
        pygame.draw.circle(surface, mix(color, (255, 255, 255), 0.35),
                           (round(sx), round(sy)), radius)
        if tile.star_type == "binary":
            pygame.draw.circle(surface, color, (round(sx + radius), round(sy - radius / 2)),
                               max(3, round(radius * 0.65)))
        elif tile.star_type == "neutron":
            pygame.draw.line(surface, color, (sx - radius * 2.2, sy),
                             (sx + radius * 2.2, sy), 1)

    def _draw_planet(self, surface, tile: Tile, sx, sy, side) -> None:
        info = PLANET_TYPES.get(tile.planet_type or "barren")
        color = rgb(info.color if info else "#8a8a8a")
        radius = max(4, round(side * 0.25))
        pygame.draw.circle(surface, (0, 0, 0, 90),
                           (round(sx + 2), round(sy + 3)), radius + 1)
        pygame.draw.circle(surface, color, (round(sx), round(sy)), radius)
        pygame.draw.circle(surface, mix(color, (255, 255, 255), 0.45),
                           (round(sx - radius * 0.3), round(sy - radius * 0.3)),
                           max(1, round(radius * 0.35)))
        if tile.planet_type == "gas":
            pygame.draw.arc(surface, mix(color, BG, 0.35),
                            pygame.Rect(round(sx - radius), round(sy - radius * 0.35),
                                        radius * 2, max(2, round(radius * 0.7))), 0, math.pi, 1)
        if tile.p_idx and camera_font_ok(self.fonts.small, side):
            label = self.fonts.small.render(str(tile.p_idx), True, TEXT)
            surface.blit(label, (sx + radius + 2, sy + radius / 2))

    @staticmethod
    def _draw_fracture(surface, sx, sy, side) -> None:
        size = side * 0.4
        lines = [((-0.2, -1), (0.1, -0.2), (-0.3, 0.3), (0.2, 1)),
                 ((0.1, -0.2), (0.8, -0.5)), ((-0.3, 0.3), (-0.9, 0.6))]
        for line in lines:
            pts = [(sx + x * size, sy + y * size) for x, y in line]
            pygame.draw.lines(surface, PURPLE, False, pts, max(1, round(side / 25)))

    @staticmethod
    def _draw_ruin(surface, sx, sy, side) -> None:
        """不用 emoji：圆形和两根交叉线就能组成简化的废墟骷髅。"""
        radius = max(5, round(side * 0.25))
        pygame.draw.circle(surface, (150, 150, 155), (round(sx), round(sy)), radius, 2)
        for dx in (-0.35, 0.35):
            pygame.draw.circle(surface, BG, (round(sx + radius * dx), round(sy - radius * 0.15)),
                               max(1, round(radius * 0.18)))
        pygame.draw.line(surface, RED, (sx - radius, sy - radius),
                         (sx + radius, sy + radius), 2)
        pygame.draw.line(surface, RED, (sx - radius, sy + radius),
                         (sx + radius, sy - radius), 2)

    @staticmethod
    def _draw_buildings(surface, tile: Tile, sx, sy, side) -> None:
        size = max(4, round(side * 0.14))
        for i, _key in enumerate(tile.buildings[:4]):
            x = round(sx - side * 0.5 + i * (size + 2))
            y = round(sy - side * 0.55)
            rect = pygame.Rect(x, y, size, size)
            pygame.draw.rect(surface, CYAN, rect, 1)
            pygame.draw.line(surface, CYAN, (x, y + size), (x + size / 2, y - size / 2), 1)

    def _draw_galaxy_names(self, surface, camera: Camera) -> None:
        if camera.zoom < 0.32:
            return
        width, height = surface.get_size()
        for galaxy in self.game.galaxies:
            if (galaxy.q, galaxy.r) not in self.game.revealed and galaxy.id not in self.game.known_gal:
                continue
            wx, wy = pixel(galaxy.q, galaxy.r)
            sx, sy = camera.world_to_screen(wx, wy, (width, height))
            if not (0 <= sx <= width and 0 <= sy <= height):
                continue
            name = galaxy.name if galaxy.id in self.game.known_gal else "未探测星系"
            label = self.fonts.small.render(name, True, DIM)
            surface.blit(label, label.get_rect(center=(sx, sy - 30 * camera.zoom - 12)))

    def _draw_dynamic(self, surface, camera, session, reachable, hover, mode) -> None:
        size = surface.get_size()
        side = SIDES * camera.zoom
        overlay = pygame.Surface(size, pygame.SRCALPHA)
        for tile, sx, sy in self._visible_tiles(surface, camera):
            if tile.coord in reachable:
                pts = hex_points(sx, sy, side)
                pygame.draw.polygon(overlay, (*CYAN, 52), pts)
                pygame.draw.polygon(overlay, (*CYAN, 180), pts, 2)
            if hover == tile.coord:
                color = RED if mode == "attack" else CYAN
                pygame.draw.polygon(overlay, (*color, 210), hex_points(sx, sy, side + 2), 2)
        surface.blit(overlay, (0, 0))

        groups: dict[tuple[int, int], list[Unit]] = {}
        for unit in self.game.units:
            groups.setdefault((unit.q, unit.r), []).append(unit)
        player = self.game.player()
        for coord, units in groups.items():
            units.sort(key=lambda u: (u.civ_id != (player.id if player else 0), u.civ_id, u.id))
            for index, unit in enumerate(units):
                own = player is not None and unit.civ_id == player.id
                if not own and coord not in self.game.visible:
                    continue
                wx, wy = pixel(*coord)
                sx, sy = camera.world_to_screen(wx, wy, size)
                if not (-40 <= sx <= size[0] + 40 and -40 <= sy <= size[1] + 40):
                    continue
                dx, dy = self._stack_offset(index, camera.zoom)
                self._draw_unit(surface, unit, sx + dx, sy + dy, camera.zoom,
                                selected=session.sel_unit is unit)

        if session.sel_tile is not None:
            wx, wy = pixel(session.sel_tile.q, session.sel_tile.r)
            sx, sy = camera.world_to_screen(wx, wy, size)
            pygame.draw.polygon(surface, CYAN, hex_points(sx, sy, side + 3), 2)

    @staticmethod
    def _stack_offset(index: int, zoom: float) -> tuple[float, float]:
        offsets = ((0, 0), (1, -0.65), (-1, 0.65), (1, 0.65), (-1, -0.65))
        dx, dy = offsets[index % len(offsets)]
        distance = max(5, 12 * zoom) * (index // len(offsets) + 1 if index >= len(offsets) else 1)
        return dx * distance, dy * distance

    def _draw_unit(self, surface, unit: Unit, sx, sy, zoom, selected=False) -> None:
        civ = self.game.civ(unit.civ_id)
        color = rgb(civ.color if civ else "#c8c8dc")
        if unit.derelict:
            color = DIM
        draw_unit_icon(surface, unit.type, (sx, sy), zoom, color)
        if selected:
            radius = max(12, round(17 * zoom))
            pygame.draw.circle(surface, CYAN, (round(sx), round(sy)), radius, 2)
        width = max(22, round(30 * zoom))
        hp_rect = pygame.Rect(round(sx - width / 2), round(sy + 14 * zoom + 5), width, 4)
        pygame.draw.rect(surface, (35, 40, 50), hp_rect)
        fill = hp_rect.copy()
        fill.width = round(width * max(0, min(100, unit.hp)) / 100)
        pygame.draw.rect(surface, GREEN if unit.hp > 35 else RED, fill)
        if unit.sleeping:
            label = self.fonts.small.render("Z", True, DIM)
            surface.blit(label, (sx + 9, sy - 18))
        elif unit.fortified:
            pygame.draw.arc(surface, CYAN, (sx - 12, sy - 16, 24, 24), math.pi, 2 * math.pi, 2)


def camera_font_ok(font: pygame.font.Font, side: float) -> bool:
    return side >= 24



#: 六边形顶点偏移缓存：同一 zoom 下所有格子的偏移完全一样，
#: 没必要每格都算 6 次三角函数（3571 格 × 6 次 = 每帧 2 万次）。
_CORNER_CACHE: dict[float, tuple[tuple[float, float], ...]] = {}


def _corner_offsets(side: float) -> tuple[tuple[float, float], ...]:
    key = round(side, 3)
    got = _CORNER_CACHE.get(key)
    if got is None:
        got = tuple(corners(0.0, 0.0, key))
        if len(_CORNER_CACHE) > 64:          # 缩放时 side 会连续变化，别无限涨
            _CORNER_CACHE.clear()
        _CORNER_CACHE[key] = got
    return got


def hex_points(sx: float, sy: float, side: float) -> list[tuple[float, float]]:
    return [(sx + dx, sy + dy) for dx, dy in _corner_offsets(side)]


def draw_unit_icon(surface: pygame.Surface, unit_type: str,
                   pos: tuple[float, float], zoom: float, color) -> None:
    """用几何图形画 9 种单位，不依赖 emoji 或外部图片。"""
    x, y = pos
    s = max(8.0, 12.0 * zoom)

    def pts(items):
        return [(x + px * s, y + py * s) for px, py in items]

    dark = mix(color, BG, 0.55)
    if unit_type == "probe":
        pygame.draw.circle(surface, color, (round(x), round(y)), round(s * 0.42), 2)
        pygame.draw.line(surface, color, (x, y - s * 0.35), (x + s * 0.35, y - s * 0.9), 2)
        pygame.draw.circle(surface, color, (round(x + s * 0.35), round(y - s * 0.9)), 2)
    elif unit_type == "colony":
        pygame.draw.polygon(surface, color, pts([(0, -0.9), (0.65, 0.6), (0, 0.3), (-0.65, 0.6)]))
        pygame.draw.lines(surface, YELLOW, False, pts([(-0.25, 0.55), (0, 1.0), (0.25, 0.55)]), 2)
    elif unit_type == "sophon":
        pygame.draw.polygon(surface, color, pts([(0, -0.9), (0.8, 0), (0, 0.9), (-0.8, 0)]), 2)
        pygame.draw.circle(surface, color, (round(x), round(y)), max(2, round(s * 0.18)))
    elif unit_type == "ship1":
        pygame.draw.polygon(surface, color, pts([(-0.85, 0.45), (-0.5, -0.45),
                                                  (0.5, -0.45), (0.85, 0.45)]))
        pygame.draw.line(surface, dark, (x, y - s * 0.4), (x, y - s), 3)
    elif unit_type == "ship2":
        pygame.draw.polygon(surface, color, pts([(0, -1), (0.45, -0.25), (1, 0.35),
                                                  (0.35, 0.25), (0.2, 0.8), (-0.2, 0.8),
                                                  (-0.35, 0.25), (-1, 0.35), (-0.45, -0.25)]))
        pygame.draw.polygon(surface, dark, pts([(0, -0.55), (0.3, 0.35), (-0.3, 0.35)]))
    elif unit_type == "droplet":
        pygame.draw.polygon(surface, color, pts([(0, -1), (0.58, 0.05), (0.45, 0.65),
                                                  (-0.45, 0.65), (-0.58, 0.05)]))
        pygame.draw.circle(surface, mix(color, (255, 255, 255), 0.5),
                           (round(x - s * 0.18), round(y + s * 0.12)), max(2, round(s * 0.16)))
    elif unit_type == "ark":
        pygame.draw.polygon(surface, color, pts([(0, -1), (0.65, -0.25), (0.65, 0.65),
                                                  (0.3, 0.9), (-0.3, 0.9), (-0.65, 0.65),
                                                  (-0.65, -0.25)]))
        pygame.draw.rect(surface, dark, (x - s * 0.25, y - s * 0.35, s * 0.5, s * 0.8), 1)
    elif unit_type == "lightbullet":
        pygame.draw.lines(surface, color, False, pts([(-1, 0.8), (-0.45, 0.35), (0, 0)]), 3)
        pygame.draw.circle(surface, (*color, 60), (round(x), round(y)), round(s * 0.65))
        pygame.draw.circle(surface, (255, 255, 230), (round(x), round(y)), max(3, round(s * 0.32)))
    elif unit_type == "dualvector":
        pygame.draw.polygon(surface, color, pts([(-0.9, -0.45), (0.9, -0.45),
                                                  (0.9, 0.45), (-0.9, 0.45)]), 1)
        pygame.draw.line(surface, color, (x - s * 0.9, y - s * 0.45),
                         (x + s * 0.9, y + s * 0.45), 1)
        pygame.draw.line(surface, color, (x - s * 0.9, y + s * 0.45),
                         (x + s * 0.9, y - s * 0.45), 1)
    else:
        pygame.draw.circle(surface, color, (round(x), round(y)), round(s * 0.55), 2)
