"""顶栏、日志和短提示。"""

from __future__ import annotations

import pygame

from ..core import api
from ..core.state import Game, Income
from .theme import (
    BORDER,
    CYAN,
    DIM,
    LOG_COLORS,
    PANEL,
    TEXT,
    YELLOW,
    Button,
    Fonts,
    draw_button,
    draw_wrapped,
    panel_box,
)

TOP_HEIGHT = 54
BOTTOM_HEIGHT = 32


def current_income(game: Game) -> Income | None:
    """问规则层要产出；③ 没完成时返回 None，而不是编造数字。"""
    player = game.player()
    if player is None:
        return None
    try:
        return api.civ_income(game, player)
    except NotImplementedError:
        return None


def _resource(surface, font, x: int, label: str, value: float, change: float | None) -> None:
    suffix = "--" if change is None else f"{change:+.1f}"
    text = f"{label} {value:.0f}  ({suffix})"
    surface.blit(font.render(text, True, TEXT), (x, 19))


def draw_hud(surface: pygame.Surface, game: Game, fonts: Fonts,
             logs: list, log_open: bool, fps: float) -> list[Button]:
    width, height = surface.get_size()
    pygame.draw.rect(surface, PANEL, (0, 0, width, TOP_HEIGHT))
    pygame.draw.line(surface, BORDER, (0, TOP_HEIGHT), (width, TOP_HEIGHT))
    player = game.player()
    income = current_income(game)

    name = player.name if player else "未知文明"
    surface.blit(fonts.large.render(name, True, CYAN), (12, 12))
    _resource(surface, fonts.normal, 142, "能源", player.energy if player else 0,
              income.prod if income else None)
    _resource(surface, fonts.normal, 326, "科研", player.sci if player else 0,
              income.sci if income else None)
    _resource(surface, fonts.normal, 510, "文化", player.cul if player else 0,
              income.cul if income else None)
    surface.blit(fonts.normal.render(f"回合 {game.turn}", True, YELLOW), (694, 19))

    labels = [("科技 T", "open_tech"), ("外交 D", "open_diplo"),
              ("存档 L", "open_save"), ("日志 J", "toggle_logs"),
              ("联机", "open_network"), ("菜单", "open_menu")]
    buttons: list[Button] = []
    button_width = 72
    gap = 6
    total = len(labels) * button_width + (len(labels) - 1) * gap
    x = width - total - 12
    for text, action in labels:
        button = Button(pygame.Rect(x, 10, button_width, 34), text, action)
        draw_button(surface, button, fonts.small)
        buttons.append(button)
        x += button_width + gap

    end = Button(pygame.Rect(width - 170, height - 78, 156, 42),
                 "结束回合  Enter", "end_turn", enabled=not game.over)
    draw_button(surface, end, fonts.normal)
    buttons.append(end)

    pygame.draw.rect(surface, PANEL, (0, height - BOTTOM_HEIGHT, width, BOTTOM_HEIGHT))
    tip = "左键选择 · 拖动平移 · 滚轮缩放 · H 回家 · F1 帮助"
    surface.blit(fonts.small.render(tip, True, DIM), (12, height - 23))
    perf = fonts.small.render(f"{fps:.0f} FPS · ({game.map_r}) 阶星图", True, DIM)
    surface.blit(perf, (width - perf.get_width() - 184, height - 23))

    draw_logs(surface, fonts, logs, log_open)
    return buttons


def _event_parts(event) -> tuple[str, str]:
    if isinstance(event, str):
        return event, "evt"
    return str(getattr(event, "text", event)), str(getattr(event, "cls", "evt"))


def draw_logs(surface: pygame.Surface, fonts: Fonts, logs: list, expanded: bool) -> None:
    """日志最多由 app 保存 200 条；这里把最新的放在最上面。"""
    if not logs:
        return
    width, height = surface.get_size()
    if expanded:
        rect = pygame.Rect(12, max(66, height - 356), 480, 272)
        panel_box(surface, rect, "事件日志（最新在前）", fonts.normal)
        y = rect.y + 50
        available = rect.bottom - 12
        for event in reversed(logs[-200:]):
            text, cls = _event_parts(event)
            lines = draw_wrapped(surface, fonts.small, text,
                                 pygame.Rect(rect.x + 14, y, rect.width - 28, 40),
                                 LOG_COLORS.get(cls, DIM), line_gap=2, max_lines=2)
            y = lines + 6
            if y >= available:
                break
    else:
        rect = pygame.Rect(12, height - 158, 480, 92)
        pygame.draw.rect(surface, (*PANEL, 225), rect, border_radius=6)
        pygame.draw.rect(surface, BORDER, rect, 1, border_radius=6)
        y = rect.y + 7
        for event in list(reversed(logs))[:3]:
            text, cls = _event_parts(event)
            image = fonts.small.render(text, True, LOG_COLORS.get(cls, DIM))
            if image.get_width() > rect.width - 20:
                while text and fonts.small.size(text + "…")[0] > rect.width - 20:
                    text = text[:-1]
                image = fonts.small.render(text + "…", True, LOG_COLORS.get(cls, DIM))
            surface.blit(image, (rect.x + 10, y))
            y += 26


def draw_toast(surface: pygame.Surface, fonts: Fonts, text: str) -> None:
    if not text:
        return
    max_width = min(720, surface.get_width() - 80)
    lines = []
    for line in text.splitlines():
        while fonts.normal.size(line)[0] > max_width - 32 and line:
            cut = len(line) - 1
            while cut > 1 and fonts.normal.size(line[:cut])[0] > max_width - 32:
                cut -= 1
            lines.append(line[:cut])
            line = line[cut:]
        lines.append(line)
    height = len(lines) * 24 + 18
    rect = pygame.Rect((surface.get_width() - max_width) // 2, 66, max_width, height)
    pygame.draw.rect(surface, (27, 39, 57), rect, border_radius=7)
    pygame.draw.rect(surface, CYAN, rect, 1, border_radius=7)
    y = rect.y + 9
    for line in lines:
        image = fonts.normal.render(line, True, TEXT)
        surface.blit(image, image.get_rect(centerx=rect.centerx, top=y))
        y += 24
