"""游戏启动器的安装、下载接口与窗口状态测试。"""

from __future__ import annotations

import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from darkforest.launcher import GameInstaller, GitHubSource

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

try:
    import pygame
except ImportError:
    pygame = None

if pygame is not None:
    from darkforest.ui.launcher import LauncherApp, run_launcher


class TestInstaller(unittest.TestCase):
    def test_local_install_persists(self) -> None:
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as folder:
            root = Path(folder)
            progress = []
            manifest = GameInstaller(root).install(lambda value, text: progress.append((value, text)))
            self.assertEqual(manifest.source, "local")
            self.assertTrue(GameInstaller(root).installed)
            self.assertEqual(progress[-1][0], 1.0)
            self.assertTrue((root / "game" / "local-install.json").is_file())

    def test_missing_or_corrupt_manifest_is_not_installed(self) -> None:
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as folder:
            installer = GameInstaller(Path(folder))
            self.assertFalse(installer.installed)
            installer.root.mkdir(exist_ok=True)
            installer.manifest_path.write_text("not json", encoding="utf-8")
            self.assertFalse(installer.installed)

    def test_github_url_is_configurable(self) -> None:
        source = GitHubSource("example/darkforest", "release")
        self.assertEqual(
            source.archive_url,
            "https://codeload.github.com/example/darkforest/zip/refs/heads/release",
        )

    def test_github_archive_is_unpacked(self) -> None:
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as folder:
            root = Path(folder)
            archive = root / "fixture.zip"
            with zipfile.ZipFile(archive, "w") as bundle:
                bundle.writestr("source-main/darkforest/__main__.py", "# game\n")
                bundle.writestr("source-main/README.md", "fixture")
            installer = GameInstaller(root / "installed", "example/darkforest")
            with patch.object(GitHubSource, "download", return_value=archive):
                manifest = installer.install_from_github()
            self.assertTrue(installer.installed)
            self.assertEqual(manifest.source, "github:example/darkforest@main")
            self.assertTrue((installer.game_dir / "darkforest" / "__main__.py").is_file())


@unittest.skipIf(pygame is None, "需要安装 pygame-ce")
class TestLauncherWindow(unittest.TestCase):
    def setUp(self) -> None:
        pygame.init()
        pygame.display.set_mode((1280, 800))

    def tearDown(self) -> None:
        pygame.quit()

    def test_install_changes_button_to_enter_game(self) -> None:
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as folder:
            app = LauncherApp(GameInstaller(Path(folder)))
            screen = pygame.display.get_surface()
            app.draw(screen)
            self.assertEqual(app.buttons[0].text, "下载游戏")
            app.start_install()
            app._worker.join(timeout=5)
            app._poll_worker()
            app.draw(screen)
            self.assertTrue(app.installed)
            self.assertEqual(app.buttons[0].text, "进入游戏")
            app.start_install()
            self.assertTrue(app.launch_game)
            self.assertFalse(app.running)

    def test_window_renders_and_closes(self) -> None:
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as folder:
            self.assertFalse(run_launcher(Path(folder), max_frames=2))


if __name__ == "__main__":
    unittest.main()
