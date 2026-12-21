"""启动器的安装状态与可替换下载源。"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import urllib.request
import zipfile
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

from . import __version__

Progress = Callable[[float, str], None]


def user_data_dir() -> Path:
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    return base / "DarkForest"


@dataclass(frozen=True, slots=True)
class InstallManifest:
    version: str
    source: str
    installed_at: str
    game_dir: str


class GitHubSource:
    """GitHub 源码压缩包下载接口；在 installer 中配置仓库后启用。"""

    def __init__(self, repository: str, ref: str = "main", timeout: int = 60) -> None:
        self.repository = repository.strip().strip("/")
        self.ref = ref.strip() or "main"
        self.timeout = timeout

    @property
    def archive_url(self) -> str:
        if not self.repository:
            raise ValueError("尚未配置 GitHub 仓库")
        return f"https://codeload.github.com/{self.repository}/zip/refs/heads/{self.ref}"

    def download(self, target: Path, progress: Progress) -> Path:
        request = urllib.request.Request(
            self.archive_url, headers={"User-Agent": "DarkForest-Launcher/1"}
        )
        with urllib.request.urlopen(request, timeout=self.timeout) as response, target.open("wb") as stream:
            total = int(response.headers.get("Content-Length", 0))
            received = 0
            while chunk := response.read(128 * 1024):
                stream.write(chunk)
                received += len(chunk)
                fraction = received / total if total else 0.0
                progress(min(0.7, fraction * 0.7), "正在从 GitHub 下载游戏源码…")
        return target


class GameInstaller:
    """本地模式登记随启动器携带的游戏；GitHub 模式下载并解压源码。"""

    def __init__(self, root: Path, repository: str = "", ref: str = "main") -> None:
        self.root = Path(root)
        self.repository = repository
        self.ref = ref
        self.manifest_path = self.root / "install.json"
        self.game_dir = self.root / "game"

    @property
    def installed(self) -> bool:
        try:
            data = json.loads(self.manifest_path.read_text(encoding="utf-8"))
            return bool(data.get("version") and data.get("source")
                        and Path(data.get("game_dir", "")).is_dir())
        except (OSError, ValueError, TypeError):
            return False

    def install(self, progress: Progress = lambda _value, _text: None) -> InstallManifest:
        if self.repository.strip():
            return self.install_from_github(progress)
        return self.install_local(progress)

    def install_local(self, progress: Progress = lambda _value, _text: None) -> InstallManifest:
        progress(0.15, "正在检查随启动器携带的游戏文件…")
        package = Path(__file__).resolve().parent
        if not (package / "__main__.py").is_file():
            raise ValueError("未找到本地游戏文件，请重新下载启动器")
        progress(0.55, "正在安装游戏组件…")
        self.root.mkdir(parents=True, exist_ok=True)
        self.game_dir.mkdir(parents=True, exist_ok=True)
        marker = self.game_dir / "local-install.json"
        self._write_json(marker, {"package": package.name, "version": __version__})
        progress(0.9, "正在校验安装结果…")
        manifest = InstallManifest(
            version=__version__,
            source="local",
            installed_at=datetime.now(UTC).isoformat(),
            game_dir=str(self.game_dir),
        )
        self._write_json(self.manifest_path, asdict(manifest))
        progress(1.0, "安装完成，可以进入游戏。")
        return manifest

    def install_from_github(self, progress: Progress = lambda _value, _text: None) -> InstallManifest:
        source = GitHubSource(self.repository, self.ref)
        self.root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="download-", dir=self.root) as folder:
            workspace = Path(folder)
            archive = source.download(workspace / "source.zip", progress)
            progress(0.75, "正在解压游戏源码…")
            extracted = workspace / "source"
            with zipfile.ZipFile(archive) as bundle:
                for member in bundle.infolist():
                    destination = (extracted / member.filename).resolve()
                    if extracted.resolve() not in destination.parents and destination != extracted.resolve():
                        raise ValueError("下载的压缩包包含不安全路径")
                bundle.extractall(extracted)
            packages = list(extracted.glob("*/darkforest/__main__.py"))
            if len(packages) != 1:
                raise ValueError("GitHub 压缩包中没有找到 darkforest 游戏源码")
            progress(0.9, "正在安装游戏文件…")
            staging = self.root / "game-installing"
            if staging.exists():
                shutil.rmtree(staging)
            shutil.copytree(packages[0].parent.parent, staging)
            if self.game_dir.exists():
                shutil.rmtree(self.game_dir)
            staging.replace(self.game_dir)
            manifest = InstallManifest(
                version=__version__,
                source=f"github:{self.repository}@{self.ref}",
                installed_at=datetime.now(UTC).isoformat(),
                game_dir=str(self.game_dir),
            )
            self._write_json(self.manifest_path, asdict(manifest))
        progress(1.0, "下载安装完成，可以进入游戏。")
        return manifest

    @staticmethod
    def _write_json(path: Path, data: dict) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(path.name + ".tmp")
        temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(path)


def main() -> int:
    from .__main__ import _configure_packaged_logging

    _configure_packaged_logging()
    from .ui.launcher import run_launcher

    if not run_launcher():
        return 0
    from .__main__ import cmd_gui

    return cmd_gui(demo=False, seed=0)
