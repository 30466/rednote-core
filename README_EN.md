# rednote-core

[简体中文](README.md) · [Project skill](.agents/skills/rednote-core/SKILL.md) · [Test notes](TODO.md)

Export an author's RedNote posts to JSON and CSV, then download selected images, videos with covers, or Live Photo pairs. Downloads run sequentially. The batch CLI waits a fixed two seconds after processing each note before resolving the next. Stage 1 detail exports use a randomized delay averaging two seconds. Stop if the account is restricted. The [169-note test](TODO.md) finished in multiple runs. A full note URL also works without a prior export.

## Use the project skill

Open this repository in Codex. The skill ships in `.agents/skills/rednote-core/SKILL.md`. Type `$rednote-core` in your request or ask your agent to read that file directly. No personal skill installation is needed. For example:

> $rednote-core Check Playwright, then export full details for RedNote account 819540154. Report any failures and wait before downloading.

> $rednote-core Use that snapshot to download only videos with covers from March 2026. Report output paths and failed note IDs.

## Set up Playwright

Run commands from the repository root with Python 3.12+, [uv](https://docs.astral.sh/uv/) and a graphical desktop.

```bash
uv sync
uv run python -m playwright --version
uv run python source/core/browser_runtime.py
```

The version check verifies the Python package. The browser check opens a temporary window without using account data. Look for `Browser OK` and a version. The check and all browser commands use the same startup order.

1. Try the full Chromium executable matching the current Playwright version.
2. If missing or unable to launch, try other full Chromium binaries in the active cache, newest revision first. Headless shell alone is insufficient.
3. Finally try installed Google Chrome with an isolated profile. Website errors and rate limits do not trigger browser switching.

If Playwright is missing, run `uv sync`. If no browser starts or you need the matching build, install it and check again.

```bash
uv run python -m playwright install chromium
uv run python source/core/browser_runtime.py
```

On Linux, missing system libraries may require `uv run python -m playwright install --with-deps chromium`. Keep any custom `PLAYWRIGHT_BROWSERS_PATH` consistent across installation, checks and use.

Run `uv run python rednote.py login` to check the saved session. Scan the QR code if prompted. The default login timeout is 180 seconds. All stages use `Volume/playwright-profile/` unless you specify the same `--profile-dir` throughout. Run one command per profile at a time. Set `REDNOTE_DIRECT=0` to allow proxy settings.

## Stage 1 · Export

```bash
uv run python rednote.py export '819540154'
uv run python rednote.py export 'exact nickname' --details
uv run python rednote.py export 'full profile URL' --details --limit 3
```

The browser collects the initial listing and pagination responses and deduplicates by note ID. Use a unique RedNote account number if nicknames collide. The default exports summaries. Use `--details` for text, dates and tags. Complete login or verification in the current window if prompted. Detail collection waits up to 300 seconds.

Each run writes a timestamped JSON and CSV pair under `data/<nickname>/` or the chosen `--data-dir`. For full details, verify the account, `detail_run.requested`, `complete == note_count`, and zero failed or unattempted notes. A limited export only covers the requested subset.

The exporter checks suspected alternate IDs against verified details for the same author under the selected data directory. Ambiguous matches are retained. Review warnings before downloading and never deduplicate by title alone.

## Stage 2 · Preview and download

Use a full web note URL with its query parameters or a note ID found in a local export. For custom exports, pass `--from-json`. Use the JSON snapshot for batches.

```bash
uv run python rednote.py media 'NOTE_ID' --json
uv run python rednote.py download 'FULL_NOTE_URL'
uv run python rednote.py download 'NOTE_ID' --kind video --from-json 'snapshot.json'
uv run python rednote.py batch-download 'snapshot.json' --year 2026 --month 3 --kind live
uv run python rednote.py batch-download 'snapshot.json' --kind photo --limit 3
```

| Option | Files |
| --- | --- |
| Default or `--kind all` | All available media |
| `--kind photo` | Ordinary images, excluding covers and Live Photos |
| `--kind video` | Main video and available covers |
| `--kind live` | Static and motion files for each Live Photo |
| `--images-only` | All static files, including covers and Live Photo stills |
| `--videos-only` | All video files, including Live Photo motion, without covers |

Choose one filter. Mixed galleries are filtered per item. A month requires a year. Date filters use exported publication dates. The limit applies before media selection.

The browser retrieves fresh access tokens from the author listing as needed. Each note is resolved and downloaded before proceeding to the next. The downloader tries alternate URLs and refreshes expired links once. Browser cookies are never forwarded to the CDN. Video selection ranks available direct streams by pixel count and bitrate. Fallback images may be smaller than the dimensions reported by the page.

Files go to `downloads/<nickname>/<Beijing timestamp>_<note ID>/` or the chosen `--output` root. Images use `post_p1`, Live Photo pairs share `post_lp1`, and video names include text, timestamp and author. File extensions reflect the detected format. The account's `download-manifest.json` stores relative paths, sizes and SHA-256 checksums without signed links. Verified files are skipped unless you use `--force`. Partial downloads can resume with strong ETags and HTTP Range support.

Based on [JoeanAmier/XHS-Downloader](https://github.com/JoeanAmier/XHS-Downloader). See [GPL-3.0](LICENSE). Only download content you have permission to save. Run local tests with `uv run python -m unittest discover -s tests`.
