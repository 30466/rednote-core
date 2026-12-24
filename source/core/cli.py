from __future__ import annotations

import asyncio
import json
from pathlib import Path
from time import perf_counter

import click

from source.application.explore import Explore
from source.expansion import Namespace
from playwright.async_api import Error as PlaywrightError
from yaml import YAMLError

from .browser import (
    DEFAULT_PROFILE_DIR,
    BrowserAutomationError,
    CreatorBrowserCrawler,
    LoginRequired,
    configure_direct_connection,
    login_with_browser,
    resolve_profile_reference,
)
from .exporter import CreatorExporter
from .media import (
    MediaError,
    Resolver,
    load_snapshot,
    local_profile,
    media_items,
    note_id,
)
from .transfer import download_note


def run(coroutine):
    return asyncio.run(coroutine)


def format_elapsed(seconds: float) -> str:
    total_seconds = max(0, round(seconds))
    hours, remainder = divmod(total_seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    if hours:
        return f"{hours} 小时 {minutes} 分 {seconds} 秒"
    if minutes:
        return f"{minutes} 分 {seconds} 秒"
    return f"{seconds} 秒"


@click.group(help="小红书作者作品导出与媒体下载 CLI")
def cli() -> None:
    configure_direct_connection()


@cli.command(help="在项目隔离的 Playwright 浏览器中扫码登录")
@click.option(
    "--profile-dir",
    type=click.Path(path_type=Path, file_okay=False),
    default=DEFAULT_PROFILE_DIR,
    show_default=True,
)
@click.option("--timeout", type=int, default=180, show_default=True)
def login(profile_dir: Path, timeout: int) -> None:
    try:
        run(login_with_browser(profile_dir, timeout_seconds=timeout))
    except BrowserAutomationError as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo("登录成功，会话已保存在项目隔离 profile 中。")


@cli.command(
    "export",
    help="按精确昵称、小红书号或主页 URL 导出作者作品 JSON/CSV",
)
@click.argument("profile_reference")
@click.option(
    "--profile-dir",
    type=click.Path(path_type=Path, file_okay=False),
    default=DEFAULT_PROFILE_DIR,
    show_default=True,
)
@click.option(
    "--data-dir",
    type=click.Path(path_type=Path, file_okay=False),
    default=Path("data"),
    show_default=True,
)
@click.option("--limit", type=int, default=0, help="0 表示不限制")
@click.option("--details/--summary-only", default=False, show_default=True)
@click.option("--headed", is_flag=True, help="以可见模式运行作者主页抓取")
def export_creator(
    profile_reference: str,
    profile_dir: Path,
    data_dir: Path,
    limit: int,
    details: bool,
    headed: bool,
) -> None:
    started_at = perf_counter()

    async def execute():
        crawler = CreatorBrowserCrawler(profile_dir)
        exporter = CreatorExporter(crawler)

        async def perform_export():
            click.echo(f"正在解析作者：{profile_reference}")
            profile_url = await resolve_profile_reference(
                profile_reference,
                profile_dir,
            )
            click.echo("作者定位完成，正在抓取主页作品清单……")
            return await exporter.export(
                profile_url,
                data_dir=data_dir,
                max_notes=max(0, limit),
                with_details=details,
                headless=not headed,
                progress=click.echo,
            )

        try:
            return await perform_export()
        except LoginRequired:
            click.echo("隔离浏览器尚未登录，正在打开扫码窗口……")
            await login_with_browser(profile_dir)
            return await perform_export()

    try:
        json_path, csv_path, document = run(execute())
    except BrowserAutomationError as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"已导出 {document['note_count']} 条作品")
    click.echo(f"JSON: {json_path.resolve()}")
    click.echo(f"CSV:  {csv_path.resolve()}")
    detail_run = document.get("detail_run") or {}
    if detail_run.get("requested"):
        click.echo(
            "详情结果："
            f"完成 {detail_run.get('complete', 0)}，"
            f"失败 {detail_run.get('failed', 0)}，"
            f"未执行 {detail_run.get('not_attempted', 0)}"
        )
    click.echo(f"总耗时：{format_elapsed(perf_counter() - started_at)}")
    if detail_run.get("requested"):
        if reason := detail_run.get("aborted_reason"):
            raise click.ClickException(
                f"详情阶段已中止（{reason}）；已完成的数据已保存在上述文件中"
            )


@cli.command(help="解析单篇作品详情，不下载媒体")
@click.argument("note_url")
@click.option(
    "--profile-dir",
    type=click.Path(path_type=Path, file_okay=False),
    default=DEFAULT_PROFILE_DIR,
    show_default=True,
)
def detail(note_url: str, profile_dir: Path) -> None:
    async def execute():
        data, status = await CreatorBrowserCrawler(profile_dir).raw_detail(note_url)
        if status != "complete":
            raise BrowserAutomationError(f"作品详情读取失败：{status}")
        return Explore().run(Namespace(data))

    try:
        result = run(execute())
    except BrowserAutomationError as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(json.dumps(result, ensure_ascii=False, indent=2))


def media_options(fn):
    fn = click.option(
        "--kind",
        type=click.Choice(["all", "photo", "video", "live"]),
        default="all",
        show_default=True,
        help="全部、普通图片、视频含封面、实况图和动态文件",
    )(fn)
    fn = click.option(
        "--profile-dir",
        type=click.Path(path_type=Path, file_okay=False),
        default=DEFAULT_PROFILE_DIR,
    )(fn)
    fn = click.option(
        "--images-only", is_flag=True, help="只保存静态图片、GIF 和视频封面"
    )(fn)
    return click.option("--videos-only", is_flag=True, help="只保存视频和实况动态文件")(
        fn
    )


def download_options(fn):
    fn = click.option(
        "--output",
        type=click.Path(path_type=Path, file_okay=False),
        default=Path("downloads"),
        show_default=True,
    )(fn)
    return click.option("--force", is_flag=True, help="重新下载已完成的文件")(
        media_options(fn)
    )


def snapshot_option(fn):
    return click.option(
        "--from-json",
        type=click.Path(exists=True, dir_okay=False, path_type=Path),
        help="指定包含该笔记的第一阶段 JSON",
    )(fn)


def select_items(data, images_only, videos_only, kind="all"):
    is_video = data.get("type") == "video"
    if (kind == "video" and not is_video) or (kind == "photo" and is_video):
        return []
    items = media_items(data)
    if kind == "photo":
        return [item for item in items if item.kind == "image"]
    if kind == "video":
        return [item for item in items if item.kind in {"video", "image"}]
    if kind == "live":
        return [item for item in items if item.kind.startswith("live-photo-")]
    return [
        item
        for item in items
        if (not images_only or item.kind in {"image", "live-photo-image"})
        and (not videos_only or item.kind in {"video", "live-photo-video"})
    ]


def run_media(task, **options):
    if options.get("kind") != "all" and (
        options.get("images_only") or options.get("videos_only")
    ):
        raise click.UsageError("--kind 指定分类时不能同时按文件类型筛选")
    if options.get("images_only") and options.get("videos_only"):
        raise click.UsageError("--images-only 和 --videos-only 不能同时使用")
    try:
        run(task(**options))
    except (MediaError, BrowserAutomationError) as exc:
        raise click.ClickException(str(exc)) from None
    except RuntimeError:
        raise click.ClickException(
            "浏览器启动或运行失败，请检查隔离目录是否被占用，并运行浏览器自检"
        ) from None
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        PlaywrightError,
        YAMLError,
    ) as exc:
        raise click.ClickException(
            f"请检查文件、浏览器或媒体数据（{type(exc).__name__}）"
        ) from None


async def single(
    value,
    profile_dir,
    from_json,
    images_only,
    videos_only,
    kind,
    output=None,
    force=False,
):
    nid = note_id(value)
    if from_json:
        snapshot = load_snapshot(from_json)
        if not any(n.get("note_id") == nid for n in snapshot["notes"]):
            raise MediaError("清单中没有此笔记")
        profile = snapshot["profile"]
    else:
        profile = local_profile(nid)
    resolver = Resolver(profile_dir, profile)
    data = await resolver.resolve(value)
    items = select_items(data, images_only, videos_only, kind)
    if output is None:
        click.echo(
            json.dumps(
                {"postId": nid, "items": [m.metadata() for m in items]},
                indent=2,
                ensure_ascii=False,
            )
        )
    elif items:
        path = await download_note(
            resolver, value, data, output, items, force, click.echo
        )
        click.echo(f"下载完成，清单 {path}")
    else:
        click.echo("没有匹配的媒体")


@cli.command(help="预览单篇媒体信息（不下载、不输出临时链接）")
@click.argument("value")
@snapshot_option
@media_options
@click.option("--json", "as_json", is_flag=True, help="以 JSON 输出（默认）")
def media(as_json, **options):
    run_media(single, **options)


@cli.command(help="下载单篇笔记，接受完整链接或本地导出过的笔记 ID")
@click.argument("value")
@snapshot_option
@download_options
@click.option("--cookie", hidden=True, help="兼容旧参数，已停用")
def download(cookie, **options):
    if cookie:
        click.echo("已忽略旧参数 --cookie，登录由隔离浏览器管理。", err=True)
    run_media(single, **options)


def batch_ids(snapshot, year, month, limit):
    ids = []
    seen = set()
    for note in snapshot["notes"]:
        nid = note_id(note["note_id"])
        if nid in seen:
            continue
        if year:
            published = note.get("published_at")
            if not published:
                raise MediaError(
                    "按年月筛选需要完整发布时间，请使用 --details 导出的清单"
                )
            prefix = f"{year:04d}-" + (f"{month:02d}-" if month else "")
            if not published.startswith(prefix):
                continue
        ids.append(nid)
        seen.add(nid)
        if limit and len(ids) == limit:
            break
    return ids


async def batch(
    snapshot_path,
    profile_dir,
    images_only,
    videos_only,
    kind,
    output,
    force,
    year,
    month,
    limit,
):
    if month and not year:
        raise click.UsageError("--month 必须与 --year 一起使用")
    snapshot = load_snapshot(snapshot_path)
    ids = batch_ids(snapshot, year, month, limit)
    resolver = Resolver(profile_dir, snapshot["profile"])
    failed = skipped = 0
    for index, nid in enumerate(ids, 1):
        if index > 1:
            await asyncio.sleep(2.0)
        click.echo(f"解析 {nid}（{index}/{len(ids)}）")
        try:
            data = await resolver.resolve(nid)
            items = select_items(data, images_only, videos_only, kind)
            if not items:
                skipped += 1
                continue
            await download_note(resolver, nid, data, output, items, force, click.echo)
        except MediaError as exc:
            failed += 1
            click.echo(f"{nid} 失败，{exc}", err=True)
    click.echo(
        f"共 {len(ids)} 篇，完成 {len(ids) - failed - skipped}，无匹配媒体 {skipped}，失败 {failed}"
    )
    if failed:
        raise MediaError("有笔记下载失败，修复后可重新运行相同命令")


@cli.command(help="读取第一阶段 JSON，按顺序逐篇解析并下载")
@click.argument(
    "snapshot_path", type=click.Path(exists=True, dir_okay=False, path_type=Path)
)
@click.option("--year", type=click.IntRange(1, 9999))
@click.option("--month", type=click.IntRange(1, 12))
@click.option("--limit", type=click.IntRange(0), default=0)
@download_options
def batch_download(**options):
    run_media(batch, **options)


if __name__ == "__main__":
    cli()
