"""首次进入游戏的本地玩家记录。"""

from __future__ import annotations

import json
from pathlib import Path

from .launcher import user_data_dir


class PlayerProfile:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or user_data_dir() / "profile.json"
        self.tutorial_completed = False
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            self.tutorial_completed = bool(data.get("tutorial_completed", False))
        except (OSError, ValueError, TypeError):
            pass

    @property
    def needs_tutorial(self) -> bool:
        return not self.tutorial_completed

    def complete_tutorial(self) -> None:
        self.tutorial_completed = True
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_name(self.path.name + ".tmp")
        temporary.write_text(json.dumps({"tutorial_completed": True}, ensure_ascii=False, indent=2),
                             encoding="utf-8")
        temporary.replace(self.path)
