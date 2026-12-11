"""界面的颜色、字体和按钮。

把外观集中放在这里，想换配色时不用翻遍所有文件。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pygame

BG = (4, 6, 13)
PANEL = (12, 19, 33)
PANEL_LIGHT = (20, 31, 50)
GRID = (38, 54, 90)
TEXT = (219, 228, 240)
DIM = (138, 151, 173)
CYAN = (77, 208, 225)
GREEN = (102, 187, 106)
RED = (229, 115, 115)
YELLOW = (255, 213, 79)
PURPLE = (179, 136, 255)
BORDER = (52, 73, 105)
VOID = (10, 15, 27)
DUST = (75, 65, 38)

LOG_COLORS = {
    "good": GREEN,
    "bad": RED,
    "warn": YELLOW,
    "evt": DIM,
}


def rgb(value: str | tuple[int, int, int] | None, default=CYAN):
    """把 ``#4dd0e1`` 这样的文字颜色变成 pygame 使用的三个数字。"""
    if isinstance(value, tuple):
        return value
    if isinstance(value, str) and value.startswith("#") and len(value) == 7:
        try:
            return tuple(int(value[i:i + 2], 16) for i in (1, 3, 5))
        except ValueError:
            pass
    return default


def mix(a, b, amount: float):
    """混合两种颜色。amount=0 得到 a，amount=1 得到 b。"""
    return tuple(round(x + (y - x) * amount) for x, y in zip(a, b, strict=False))


def _load_font(size: int, bold: bool = False):
    """优先用随程序携带的字体，没有就寻找 Windows 中文字体。"""
    folder = Path(__file__).resolve().parent.parent / "assets" / "fonts"
    if folder.exists():
        files = sorted(list(folder.glob("*.ttf")) + list(folder.glob("*.otf"))
                       + list(folder.glob("*.ttc")))
        if files:
            return pygame.font.Font(str(files[0]), size)
    return pygame.font.SysFont("microsoftyahei,simhei,notosanscjk,arial", size, bold=bold)


class Fonts:
    """程序里常用的四种字号。"""

    def __init__(self) -> None:
        self.small = _load_font(13)
        self.normal = _load_font(16)
        self.large = _load_font(20, bold=True)
        self.title = _load_font(28, bold=True)


@dataclass(slots=True)
class Button:
    """一个按钮既有外观，也有点击后要执行的动作名。"""

    rect: pygame.Rect
    text: str
    action: str
    enabled: bool = True
    value: object = None
    hint: str = ""


def draw_button(surface: pygame.Surface, button: Button, font: pygame.font.Font) -> None:
    mouse = pygame.mouse.get_pos()
    hover = button.rect.collidepoint(mouse) and button.enabled
    color = PANEL_LIGHT if not hover else mix(PANEL_LIGHT, CYAN, 0.22)
    if not button.enabled:
        color = (17, 23, 35)
    pygame.draw.rect(surface, color, button.rect, border_radius=5)
    pygame.draw.rect(surface, BORDER if button.enabled else GRID,
                     button.rect, width=1, border_radius=5)
    text_color = TEXT if button.enabled else DIM
    image = font.render(button.text, True, text_color)
    surface.blit(image, image.get_rect(center=button.rect.center))


def wrap_text(font: pygame.font.Font, text: str, width: int) -> list[str]:
    """按实际像素宽度换行；中文可以逐字断开，英文也不会超出面板。"""
    lines: list[str] = []
    for paragraph in str(text).splitlines() or [""]:
        current = ""
        for char in paragraph:
            trial = current + char
            if current and font.size(trial)[0] > width:
                lines.append(current)
                current = char
            else:
                current = trial
        lines.append(current)
    return lines


def draw_wrapped(surface: pygame.Surface, font: pygame.font.Font, text: str,
                 rect: pygame.Rect, color=TEXT, line_gap: int = 4,
                 max_lines: int | None = None) -> int:
    """在矩形里画多行文字，返回下一行的 y 坐标。"""
    y = rect.y
    lines = wrap_text(font, text, rect.width)
    if max_lines is not None:
        lines = lines[:max_lines]
    for line in lines:
        if y + font.get_height() > rect.bottom:
            break
        surface.blit(font.render(line, True, color), (rect.x, y))
        y += font.get_height() + line_gap
    return y


def panel_box(surface: pygame.Surface, rect: pygame.Rect, title: str,
              font: pygame.font.Font) -> None:
    pygame.draw.rect(surface, PANEL, rect, border_radius=8)
    pygame.draw.rect(surface, BORDER, rect, width=1, border_radius=8)
    if title:
        surface.blit(font.render(title, True, CYAN), (rect.x + 14, rect.y + 10))
        pygame.draw.line(surface, BORDER, (rect.x + 12, rect.y + 42),
                         (rect.right - 12, rect.y + 42))
