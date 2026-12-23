"""Select only complete browser executables from Playwright's own cache."""
import asyncio
import os
import sys
from pathlib import Path


def candidates(expected):
    binary = Path(expected)
    for revision in binary.parents:
        if revision.name.startswith("chromium-") and revision.name[9:].isdigit():
            break
    else:
        return
    root = revision.parent.resolve()
    older_layout = {
        "darwin": "chrome-mac/Chromium.app/Contents/MacOS/Chromium",
        "win32": "chrome-win/chrome.exe",
    }.get(sys.platform, "chrome-linux/chrome")
    revisions = sorted(
        (p for p in root.glob("chromium-*") if p.name[9:].isdigit()),
        key=lambda p: (p.name == revision.name, int(p.name[9:])),
        reverse=True,
    )
    for folder in revisions:
        if folder.is_symlink():
            continue
        for suffix in dict.fromkeys([binary.relative_to(revision), older_layout]):
            target = (folder / suffix).resolve()
            if folder in target.parents and target.is_file() and os.access(target, os.X_OK):
                yield str(target)


async def launch_cached(chromium, **options):
    profile = options.pop("user_data_dir", None)
    if profile is None:
        launch = chromium.launch
    else:
        launch = chromium.launch_persistent_context
        options["user_data_dir"] = profile
    expected = getattr(chromium, "executable_path", None)
    if not expected:
        return await launch(**options)
    paths = list(candidates(expected))
    if not paths:
        raise RuntimeError(
            f'No cached Chromium found. Run "{sys.executable}" -m playwright install chromium'
        )
    for index, path in enumerate(paths):
        try:
            browser = await launch(executable_path=path, **options)
        except Exception:
            print(f"Chromium launch failed: {path}", file=sys.stderr)
            if index + 1 == len(paths):
                raise
        else:
            print(f"Chromium: {path}", file=sys.stderr)
            return browser


async def check():
    from playwright.async_api import async_playwright

    async with async_playwright() as driver:
        print("Python:", sys.executable)
        print("Expected:", driver.chromium.executable_path)
        browser = await launch_cached(driver.chromium, headless=False)
        try:
            page = await browser.new_page()
            await page.set_content("<h1>Browser OK</h1>")
            print("Browser OK:", browser.version)
            await page.wait_for_timeout(2000)
        finally:
            await browser.close()


if __name__ == "__main__":
    asyncio.run(check())
