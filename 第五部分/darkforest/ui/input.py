"""鼠标输入的小工具。

点击和拖动共用左键，所以必须设置一个 6 像素的拖动门槛。
"""

from __future__ import annotations

from dataclasses import dataclass

from .camera import Camera

DRAG_THRESHOLD = 6


@dataclass(slots=True)
class DragTracker:
    active: bool = False
    moved: bool = False
    start: tuple[int, int] = (0, 0)
    last: tuple[int, int] = (0, 0)

    def begin(self, pos: tuple[int, int]) -> None:
        self.active = True
        self.moved = False
        self.start = pos
        self.last = pos

    def move(self, pos: tuple[int, int], camera: Camera) -> bool:
        if not self.active:
            return False
        distance = max(abs(pos[0] - self.start[0]), abs(pos[1] - self.start[1]))
        if not self.moved and distance < DRAG_THRESHOLD:
            return False
        self.moved = True
        dx, dy = pos[0] - self.last[0], pos[1] - self.last[1]
        camera.pan_pixels(dx, dy)
        self.last = pos
        return True

    def end(self) -> bool:
        """返回 True 表示这是一次点击，False 表示刚才是在拖动。"""
        was_click = self.active and not self.moved
        self.active = False
        self.moved = False
        return was_click

    def cancel(self) -> None:
        self.active = False
        self.moved = False
