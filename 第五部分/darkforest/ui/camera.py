"""相机：负责世界坐标和屏幕坐标之间的换算。"""

from __future__ import annotations

from dataclasses import dataclass

from ..core.hex import pixel


@dataclass(slots=True)
class Camera:
    x: float = 0.0
    y: float = 0.0
    zoom: float = 0.8
    min_zoom: float = 0.15
    max_zoom: float = 2.5

    def world_to_screen(self, wx: float, wy: float,
                        viewport: tuple[int, int]) -> tuple[float, float]:
        width, height = viewport
        return (width / 2 + (wx - self.x) * self.zoom,
                height / 2 + (wy - self.y) * self.zoom)

    def screen_to_world(self, sx: float, sy: float,
                        viewport: tuple[int, int]) -> tuple[float, float]:
        width, height = viewport
        return (self.x + (sx - width / 2) / self.zoom,
                self.y + (sy - height / 2) / self.zoom)

    def pan_pixels(self, dx: float, dy: float) -> None:
        """鼠标往右拖，世界也跟着往右，所以相机要往左移动。"""
        self.x -= dx / self.zoom
        self.y -= dy / self.zoom

    def zoom_at(self, pos: tuple[int, int], steps: int,
                viewport: tuple[int, int]) -> None:
        """以鼠标为锚点缩放，鼠标下的星球不会突然跑走。"""
        before = self.screen_to_world(*pos, viewport)
        self.zoom = max(self.min_zoom, min(self.max_zoom, self.zoom * (1.1 ** steps)))
        after = self.screen_to_world(*pos, viewport)
        self.x += before[0] - after[0]
        self.y += before[1] - after[1]

    def focus(self, q: int, r: int) -> None:
        self.x, self.y = pixel(q, r)
