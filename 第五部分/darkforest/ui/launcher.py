"""独立游戏启动器窗口。"""

from __future__ import annotations

import math
import os
import queue
import threading
import zipfile
from pathlib import Path

os.environ.setdefault("SDL_WINDOWS_DPI_AWARENESS", "permonitorv2")

import pygame

from ..core.rng import Rng
from ..launcher import GameInstaller, user_data_dir
from .theme import CYAN, DIM, TEXT, Button, Fonts, draw_wrapped

BG = (5, 8, 22)
PANEL = (12, 18, 38, 226)
BORDER = (70, 94, 137)
ACCENT = (54, 226, 218)


class LauncherApp:
    def __init__(self, installer: GameInstaller) -> None:
        self.installer = installer
        self.fonts = Fonts()
        self.running = True
        self.launch_game = False
        self.installing = False
        self.installed = installer.installed
        self.progress = 1.0 if self.installed else 0.0
        self.status = "游戏已安装，准备进入黑暗森林。" if self.installed else "本地安装模式 · GitHub 下载接口已预留"
        self.error = ""
        self.events: queue.Queue[tuple[str, object]] = queue.Queue()
        self.buttons: list[Button] = []
        self._worker: threading.Thread | None = None
        self._stars = self._make_stars()

    @staticmethod
    def _make_stars() -> list[tuple[float, float, int, int]]:
        rng = Rng(20261213)
        return [(rng.rand(0.0, 1.0), rng.rand(0.0, 1.0), rng.randint(1, 3), rng.randint(30, 100))
                for _ in range(150)]

    def start_install(self) -> None:
        if self.installing:
            return
        if self.installed:
            self.launch_game = True
            self.running = False
            return
        self.installing = True
        self.error = ""
        self.progress = 0.0
        self.status = "正在准备下载…"
        self._worker = threading.Thread(target=self._install_work, name="darkforest-installer",
                                        daemon=True)
        self._worker.start()

    def _install_work(self) -> None:
        try:
            self.installer.install(lambda value, text: self.events.put(("progress", (value, text))))
        except (OSError, ValueError, zipfile.BadZipFile) as exc:
            self.events.put(("error", str(exc)))
        else:
            self.events.put(("done", None))

    def _poll_worker(self) -> None:
        while True:
            try:
                kind, payload = self.events.get_nowait()
            except queue.Empty:
                return
            if kind == "progress":
                value, text = payload  # type: ignore[misc]
                self.progress = float(value)
                self.status = str(text)
            elif kind == "done":
                self.progress = 1.0
                self.installed = True
                self.installing = False
                self.status = "安装完成，可以进入游戏。"
            elif kind == "error":
                self.installing = False
                self.error = str(payload)
                self.status = "安装失败，请重试。"

    def handle_event(self, event: pygame.event.Event) -> None:
        if event.type == pygame.QUIT:
            self.running = False
        elif event.type == pygame.KEYDOWN:
            if event.key == pygame.K_ESCAPE:
                self.running = False
            elif event.key in (pygame.K_RETURN, pygame.K_KP_ENTER) and not self.installing:
                self.start_install()
        elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            for button in reversed(self.buttons):
                if button.enabled and button.rect.collidepoint(event.pos):
                    self.start_install()
                    return

    def draw(self, surface: pygame.Surface) -> None:
        self._poll_worker()
        self._draw_background(surface)
        width, height = surface.get_size()
        surface.blit(self.fonts.title.render("三体纪元", True, TEXT), (38, 30))
        surface.blit(self.fonts.large.render("黑 暗 森 林", True, TEXT), (38, 68))
        surface.blit(self.fonts.small.render("DARK FOREST", True, DIM), (40, 101))
        for x, label in ((width - 300, "游戏启动器"), (width - 190, "版本 0.1.0")):
            surface.blit(self.fonts.small.render(label, True, DIM), (x, 43))

        self._draw_news(surface, pygame.Rect(38, 170, min(360, width // 3), 280))
        center_x = int(width * 0.63)
        surface.blit(self.fonts.title.render("不要回答。不要回答。不要回答。", True, TEXT),
                     (center_x - 280, height - 285))
        surface.blit(self.fonts.normal.render("在寂静星海中，延续你的文明", True, DIM),
                     (center_x - 160, height - 242))

        button_rect = pygame.Rect(width - 350, height - 130, 300, 58)
        label = "进入游戏" if self.installed else "下载游戏"
        if self.installing:
            label = f"下载安装中  {self.progress * 100:.0f}%"
        primary = Button(button_rect, label, "install_or_play", enabled=not self.installing)
        self._draw_primary(surface, primary, self.fonts.large)
        self.buttons = [primary]
        status_color = (239, 121, 121) if self.error else DIM
        status = self.error or self.status
        draw_wrapped(surface, self.fonts.small, status,
                     pygame.Rect(width - 350, height - 62, 300, 42), status_color, 3, 2)
        if self.installing:
            bar = pygame.Rect(width - 350, height - 145, 300, 4)
            pygame.draw.rect(surface, (30, 52, 74), bar, border_radius=2)
            fill = bar.copy()
            fill.width = round(bar.width * self.progress)
            pygame.draw.rect(surface, ACCENT, fill, border_radius=2)
        surface.blit(self.fonts.small.render(f"安装位置：{self.installer.root}", True, DIM),
                     (38, height - 32))

    def _draw_background(self, surface: pygame.Surface) -> None:
        width, height = surface.get_size()
        for y in range(0, height, 4):
            amount = y / max(height, 1)
            color = (round(7 + 8 * amount), round(10 + 5 * amount), round(27 + 24 * amount))
            pygame.draw.rect(surface, color, (0, y, width, 4))
        nebula = pygame.Surface((width, height), pygame.SRCALPHA)
        for radius in range(360, 30, -24):
            alpha = round(1.5 + 9 * (1 - radius / 360))
            pygame.draw.circle(nebula, (79, 48, 160, alpha),
                               (int(width * 0.65), int(height * 0.38)), radius)
        for x, y, radius, brightness in self._stars:
            color = (brightness, brightness, min(160, brightness + 35))
            pygame.draw.circle(nebula, color, (round(x * width), round(y * height)), radius)
        pygame.draw.circle(nebula, (41, 68, 122, 90), (int(width * 0.76), int(height * 0.34)), 155)
        pygame.draw.circle(nebula, (89, 124, 186, 80), (int(width * 0.73), int(height * 0.31)), 148)
        pygame.draw.circle(nebula, (8, 14, 36, 230), (int(width * 0.70), int(height * 0.27)), 146)
        pygame.draw.arc(nebula, (93, 211, 224, 100),
                        pygame.Rect(int(width * 0.56), int(height * 0.25), 420, 170),
                        math.radians(12), math.radians(166), 2)
        surface.blit(nebula, (0, 0))

    def _draw_news(self, surface: pygame.Surface, rect: pygame.Rect) -> None:
        panel = pygame.Surface(rect.size, pygame.SRCALPHA)
        pygame.draw.rect(panel, PANEL, panel.get_rect(), border_radius=10)
        pygame.draw.rect(panel, BORDER, panel.get_rect(), 1, border_radius=10)
        surface.blit(panel, rect)
        pygame.draw.rect(surface, (26, 48, 76), (rect.x + 14, rect.y + 14, rect.width - 28, 106),
                         border_radius=6)
        surface.blit(self.fonts.large.render("危机纪元 · 星门即将开启", True, TEXT),
                     (rect.x + 28, rect.y + 47))
        surface.blit(self.fonts.small.render("新手引导关卡现已加入", True, CYAN),
                     (rect.x + 28, rect.y + 86))
        surface.blit(self.fonts.normal.render("公告", True, CYAN), (rect.x + 16, rect.y + 140))
        pygame.draw.line(surface, BORDER, (rect.x + 16, rect.y + 174),
                         (rect.right - 16, rect.y + 174))
        surface.blit(self.fonts.small.render("首次进入游戏将自动开始新手教程", True, TEXT),
                     (rect.x + 16, rect.y + 190))
        surface.blit(self.fonts.small.render("教程完成后可随时畅游完整随机星图", True, DIM),
                     (rect.x + 16, rect.y + 222))

    @staticmethod
    def _draw_primary(surface: pygame.Surface, button: Button, font: pygame.font.Font) -> None:
        hover = button.enabled and button.rect.collidepoint(pygame.mouse.get_pos())
        gradient = pygame.Surface(button.rect.size)
        for y in range(button.rect.height):
            amount = y / button.rect.height
            base = (43, 188, 201) if button.enabled else (38, 66, 79)
            end = (71, 239, 211) if button.enabled else (48, 79, 87)
            boost = 16 if hover else 0
            color = tuple(min(255, round(a + (b - a) * amount) + boost)
                          for a, b in zip(base, end, strict=True))
            pygame.draw.line(gradient, color, (0, y), (button.rect.width, y))
        mask = pygame.Surface(button.rect.size, pygame.SRCALPHA)
        pygame.draw.rect(mask, (255, 255, 255, 255), mask.get_rect(), border_radius=25)
        gradient.set_colorkey((0, 0, 0))
        clipped = pygame.Surface(button.rect.size, pygame.SRCALPHA)
        clipped.blit(gradient, (0, 0))
        clipped.blit(mask, (0, 0), special_flags=pygame.BLEND_RGBA_MIN)
        surface.blit(clipped, button.rect)
        image = font.render(button.text, True, (3, 28, 39))
        surface.blit(image, image.get_rect(center=button.rect.center))


def run_launcher(install_root: Path | None = None, *, max_frames: int | None = None,
                 screenshot_path: str | Path | None = None) -> bool:
    pygame.init()
    screen = pygame.display.set_mode((1280, 800), pygame.RESIZABLE)
    pygame.display.set_caption("三体纪元·黑暗森林 —— 游戏启动器")
    clock = pygame.time.Clock()
    app = LauncherApp(GameInstaller(install_root or user_data_dir() / "launcher"))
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
            clock.tick(60)
            if max_frames is not None and frame >= max_frames:
                break
    finally:
        pygame.quit()
    return app.launch_game
