"""教程关卡的引导面板与目标标记。"""

from __future__ import annotations

import pygame

from ..core.hex import pixel
from ..core.tutorial import TUTORIAL_HOME, TUTORIAL_ORDER, TUTORIAL_TARGET, TutorialGuide
from .camera import Camera
from .theme import CYAN, DIM, PANEL, TEXT, YELLOW, Button, Fonts, draw_button, draw_wrapped

STEP_TEXT = {
    "welcome": ("欢迎来到黑暗森林", "在这个独立的训练星图中，你将亲手完成一次殖民。训练对手不会主动行动，可以放心尝试。"),
    "select": ("第一步：选择殖民船", "在母星上找到闪烁的殖民船，用鼠标左键点击它。右侧会显示单位详情。"),
    "move": ("第二步：进入移动模式", "点击右侧单位面板中的“移动 M”，也可以直接按键盘 M。"),
    "destination": ("第三步：前往目标行星", "点击星图中被标记的“新家园”。亮起的格子都是本回合可以到达的位置。"),
    "colonize": ("第四步：建立新殖民地", "殖民船已经抵达无主行星。点击右侧面板的“殖民 C”，或按键盘 C。"),
    "end_turn": ("第五步：结束回合", "点击右下角“结束回合 Enter”，或按 Enter。资源会结算，飞船会恢复行动力。"),
    "complete": ("教程完成", "你已经掌握选择、移动、殖民与回合结算。点击“开始正式游戏”，在完整随机星图中延续文明。"),
}


def draw_tutorial(surface: pygame.Surface, fonts: Fonts, guide: TutorialGuide,
                  camera: Camera) -> tuple[list[Button], pygame.Rect]:
    width = min(410, surface.get_width() - 48)
    rect = pygame.Rect(24, 82, width, 236)
    pygame.draw.rect(surface, (*PANEL, 245), rect, border_radius=9)
    pygame.draw.rect(surface, CYAN, rect, 1, border_radius=9)
    progress = f"新手教程  ·  {min(guide.index + 1, 6)} / 6"
    surface.blit(fonts.small.render(progress, True, CYAN), (rect.x + 18, rect.y + 16))
    title, body = STEP_TEXT[guide.step]
    surface.blit(fonts.large.render(title, True, TEXT), (rect.x + 18, rect.y + 46))
    draw_wrapped(surface, fonts.normal, body,
                 pygame.Rect(rect.x + 18, rect.y + 87, rect.width - 36, 78), DIM, 5)
    buttons = []
    skip = Button(pygame.Rect(rect.x + 18, rect.bottom - 48, 106, 32), "跳过教程", "tutorial_skip")
    draw_button(surface, skip, fonts.small)
    buttons.append(skip)
    if guide.step == "welcome":
        start = Button(pygame.Rect(rect.right - 164, rect.bottom - 48, 146, 32),
                       "开始学习", "tutorial_start")
        draw_button(surface, start, fonts.small)
        buttons.append(start)
    elif guide.step == "complete":
        finish = Button(pygame.Rect(rect.right - 184, rect.bottom - 48, 166, 32),
                        "开始正式游戏", "tutorial_finish")
        draw_button(surface, finish, fonts.small)
        buttons.append(finish)

    target = TUTORIAL_TARGET if guide.step in ("destination", "colonize") else TUTORIAL_HOME
    center = tuple(round(v) for v in camera.world_to_screen(*pixel(*target), surface.get_size()))
    if 0 <= center[0] < surface.get_width() and 0 <= center[1] < surface.get_height():
        pygame.draw.circle(surface, YELLOW, center, 34, 2)
        pygame.draw.circle(surface, YELLOW, center, 40, 1)
        label = "新家园" if target == TUTORIAL_TARGET else "殖民船"
        image = fonts.small.render(label, True, YELLOW)
        surface.blit(image, image.get_rect(center=(center[0], center[1] - 51)))
    if guide.step == "complete":
        done = f"{len(TUTORIAL_ORDER) - 1} / {len(TUTORIAL_ORDER) - 1}"
        surface.blit(fonts.small.render(done, True, CYAN), (rect.right - 70, rect.y + 16))
    return buttons, rect
