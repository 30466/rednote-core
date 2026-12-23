import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, call

from source.core.browser_runtime import candidates, launch_cached


class BrowserCacheTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.expected = self.root / "chromium-100/bin/browser"

    def binary(self, folder):
        path = self.root / folder / "bin/browser"
        path.parent.mkdir(parents=True)
        path.touch(mode=0o755)
        return str(path)

    async def test_missing_then_failed_build(self):
        self.binary("chromium_headless_shell-101")
        self.binary("chromium-invalid")
        browser = SimpleNamespace(executable_path=str(self.expected), launch=AsyncMock())
        browser.launch.side_effect = RuntimeError("missing")
        with self.assertRaisesRegex(RuntimeError, "install chromium"):
            await launch_cached(browser)
        browser.launch.assert_awaited_once_with(channel="chrome")
        newer = self.binary("chromium-102")
        old = self.binary("chromium-99")
        self.assertEqual(list(candidates(self.expected)), [newer, old])
        matched = self.binary("chromium-100")
        self.assertEqual(list(candidates(self.expected)), [matched, newer, old])
        browser.launch.side_effect = [RuntimeError("broken"), "ready"]
        self.assertEqual(await launch_cached(browser, headless=False), "ready")
        browser.launch.assert_awaited_with(executable_path=newer, headless=False)

    async def test_persistent_profile_is_preserved(self):
        binary = self.binary("chromium-99")
        browser = SimpleNamespace(
            executable_path=str(self.expected), launch_persistent_context=AsyncMock()
        )
        await launch_cached(browser, user_data_dir="isolated", headless=True)
        browser.launch_persistent_context.assert_awaited_once_with(
            executable_path=binary, user_data_dir="isolated", headless=True
        )

    async def test_system_chrome_after_all_cached_launches_fail(self):
        matched = self.binary("chromium-100")
        other = self.binary("chromium-102")
        launch = AsyncMock(side_effect=[RuntimeError(), RuntimeError(), "ready"])
        browser = SimpleNamespace(
            executable_path=str(self.expected), launch_persistent_context=launch
        )
        options = dict(user_data_dir="isolated", headless=False)
        self.assertEqual(await launch_cached(browser, **options), "ready")
        self.assertEqual(launch.await_args_list, [
            call(executable_path=matched, **options),
            call(executable_path=other, **options),
            call(channel="chrome", **options),
        ])
