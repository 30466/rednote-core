"""Resolve the current note and select media without persisting signed URLs."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

from .browser import (
    BrowserAutomationError,
    CreatorBrowserCrawler,
    extract_user_id,
    resolve_profile_reference,
)
from .exporter import BEIJING_TZ, canonical_note_url


class MediaError(RuntimeError):
    pass


def note_id(value: str) -> str:
    url = urlsplit(value)
    if url.scheme:
        if url.scheme != "https" or url.hostname not in {
            "www.xiaohongshu.com",
            "xiaohongshu.com",
        }:
            raise MediaError("请使用小红书网页版笔记链接或笔记 ID")
        value = url.path.rstrip("/").split("/")[-1]
    if not re.fullmatch(r"[0-9a-f]{24}", value):
        raise MediaError("请输入 24 位笔记 ID 或完整笔记链接")
    return value


def segment(value, limit=120):
    clean = re.sub(r'[\x00-\x1f/\\?%*:|"<>]', "_", value).strip()
    return clean.encode()[:limit].decode(errors="ignore").rstrip(". ") or "unknown"


def timestamp(value):
    try:
        return datetime.fromtimestamp(int(value) / 1000, BEIJING_TZ) if value else None
    except (ValueError, TypeError, OSError, OverflowError):
        return None


@dataclass(frozen=True)
class Media:
    kind: str
    index: int
    urls: tuple[str, ...] = field(repr=False)
    width: int = 0
    height: int = 0
    bitrate: int = 0
    quality: str = ""
    identity: str = field(default="", repr=False)

    @property
    def key(self):
        return f"{self.kind}:{self.index}"

    def metadata(self):
        return dict(
            kind=self.kind,
            index=self.index,
            width=self.width,
            height=self.height,
            bitrate=self.bitrate,
            quality=self.quality,
        )


def stream_item(streams, kind, index, identity=""):
    choices = []
    for codec, tracks in (streams or {}).items():
        if not isinstance(tracks, list):
            continue
        for track in tracks:
            if not isinstance(track, dict):
                continue
            urls = [track.get("masterUrl"), *(track.get("backupUrls") or [])]
            urls = tuple(dict.fromkeys(u for u in urls if u and ".m3u8" not in u))
            if urls:
                choices.append(
                    Media(
                        kind,
                        index,
                        urls,
                        int(track.get("width") or 0),
                        int(track.get("height") or 0),
                        int(track.get("videoBitrate") or track.get("bitrate") or 0),
                        str(track.get("qualityType") or codec),
                        identity,
                    )
                )
    return max(choices, key=lambda m: (m.width * m.height, m.bitrate), default=None)


def media_items(data):
    video = data.get("video") or {}
    images = data.get("imageList") or []
    items = []
    if data.get("type") == "video":
        item = stream_item((video.get("media") or {}).get("stream"), "video", 1)
        if not item:
            key = (video.get("consumer") or {}).get("originVideoKey")
            if not key:
                raise MediaError("视频笔记缺少可下载的视频流")
            item = Media("video", 1, (f"https://sns-video-bd.xhscdn.com/{key}",))
        items.append(item)
    for index, image in enumerate(images, 1):
        identity = image.get("fileId") or image.get("traceId") or ""
        live = stream_item(image.get("stream"), "live-photo-video", index, identity)
        if image.get("livePhoto") and not live:
            raise MediaError(f"第 {index} 张实况图缺少动态流")
        variants = {
            v.get("imageScene"): v.get("url") for v in image.get("infoList") or []
        }
        original = None
        if image.get("fileId") and re.fullmatch(r"[a-zA-Z0-9_/-]+", image["fileId"]):
            original = "https://sns-img-bd.xhscdn.com/" + image["fileId"]
        urls = tuple(
            dict.fromkeys(
                u
                for u in (
                    variants.get("WB_ORIGIN"),
                    original,
                    image.get("urlDefault"),
                    variants.get("WB_DFT"),
                    image.get("url"),
                    image.get("urlPre"),
                )
                if u
            )
        )
        if not urls:
            raise MediaError(f"第 {index} 张图片缺少地址")
        items.append(
            Media(
                "live-photo-image" if live else "image",
                index,
                urls,
                image.get("width"),
                image.get("height"),
                identity=identity,
            )
        )
        if live:
            items.append(live)
    if not items:
        raise MediaError("笔记没有可下载的媒体")
    return items


def load_snapshot(path):
    data = json.loads(path.read_text(encoding="utf-8"))
    if (
        not isinstance(data, dict)
        or data.get("platform") != "xiaohongshu"
        or not isinstance(data.get("notes"), list)
    ):
        raise MediaError("请提供第一阶段导出的 JSON 文件")
    return data


def local_profile(nid, folder=Path("data")):
    for path in sorted(
        folder.glob("*/*.json"), key=lambda p: p.stat().st_mtime, reverse=True
    ):
        try:
            data = load_snapshot(path)
        except (ValueError, OSError, MediaError):
            continue
        if any(n.get("note_id") == nid for n in data["notes"]):
            return data["profile"]
    return {}


class Resolver:
    """Cache only this run's profile list. Always read detail immediately before transfer."""

    def __init__(self, profile_dir, profile):
        self.crawler = CreatorBrowserCrawler(profile_dir)
        self.profile_dir = profile_dir
        self.profile = profile
        self.links = None

    async def refresh(self):
        reference = self.profile.get("red_id") or self.profile.get("nickname")
        if not reference:
            raise MediaError(
                "无法定位作者，请提供带 xsec_token 的完整笔记链接或 --from-json"
            )
        profile_url = await resolve_profile_reference(reference, self.profile_dir)
        if extract_user_id(profile_url) != self.profile["user_id"]:
            raise MediaError("作者 ID 与清单不同，已停止")
        listing = await self.crawler.crawl(profile_url, headless=False)
        self.links = {}
        for item in listing["notes"]:
            nid = item["note_id"]
            if item.get("xsec_token"):
                query = urlencode(
                    dict(
                        xsec_token=item["xsec_token"],
                        xsec_source=item.get("xsec_source") or "pc_user",
                    )
                )
                self.links[nid] = canonical_note_url(nid) + "?" + query

    async def resolve(self, value, refresh=False):
        nid = note_id(value)
        signed = "xsec_token" in parse_qs(urlsplit(value).query)
        link = value if signed else canonical_note_url(nid)
        renewed = False
        if self.profile and (refresh or not signed):
            if self.links is None or refresh:
                await self.refresh()
                renewed = True
            link = self.links.get(nid, link)
        data, status = await self.crawler.raw_detail(link)
        if status == "detail_unavailable" and self.profile and not renewed:
            await self.refresh()
            if nid in self.links:
                data, status = await self.crawler.raw_detail(self.links[nid])
        if status in {"interactive_timeout", "browser_closed"}:
            raise BrowserAutomationError(f"详情读取已中止（{status}）")
        if status != "complete" or data.get("noteId") != nid:
            raise MediaError(f"无法读取目标笔记（{status}），请复制当前完整笔记链接")
        author = (data.get("user") or {}).get("userId")
        if self.profile.get("user_id") and author != self.profile["user_id"]:
            raise MediaError("详情作者与清单不一致")
        return data
