"""Stream media using a separate HTTP client without the browser cookie jar."""

import hashlib
import json
import re
import time
from datetime import datetime, timezone
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .media import MediaError, media_items, segment, timestamp


class Expired(MediaError):
    pass


def cdn_url(url):
    if url.startswith("//"):
        url = "https:" + url
    if url.startswith("http://"):
        url = "https://" + url[7:]
    parsed = urlsplit(url)
    if (
        parsed.scheme != "https"
        or not parsed.netloc.lower().endswith((".xhscdn.com", ".xiaohongshu.com"))
        or "@" in parsed.netloc
    ):
        raise MediaError("媒体地址不属于支持的小红书域名")
    return url


class CdnRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return super().redirect_request(req, fp, code, msg, headers, cdn_url(newurl))


def open_media(url, headers):
    return build_opener(CdnRedirect).open(Request(url, headers=headers), timeout=45)


def digest(path):
    with path.open("rb") as src:
        return hashlib.file_digest(src, "sha256").hexdigest()


def write_json(path, data):
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    tmp.replace(path)


def extension(path, kind):
    with path.open("rb") as f:
        head = f.read(32)
    if kind in ("video", "live-photo-video"):
        if head[4:8] == b"ftyp":
            return ".mov" if head[8:12] == b"qt  " else ".mp4"
    else:
        if head.startswith(b"\xff\xd8\xff"):
            return ".jpg"
        if head.startswith(b"\x89PNG\r\n\x1a\n"):
            return ".png"
        if head.startswith((b"GIF89a", b"GIF87a")):
            return ".gif"
        if head[8:12] == b"WEBP" and head.startswith(b"RIFF"):
            return ".webp"
        if head[4:8] == b"ftyp":
            if head[8:12] in (b"avif", b"avis"):
                return ".avif"
            if head[8:12] in (b"heic", b"heix", b"mif1"):
                return ".heic"
    raise MediaError("响应不是支持的媒体文件，未写入完成清单")


def transfer(url, part, kind):
    url = cdn_url(url)
    query = parse_qs(urlsplit(url).query)
    for key in ("Expires", "expires", "x-expires"):
        expiry = query.get(key, [""])[0]
        if expiry.isdigit() and len(expiry) == 10 and int(expiry) < time.time() + 15:
            raise Expired("媒体地址即将到期")
    validator = part.with_name(part.name + ".etag")
    headers = {
        "User-Agent": "Mozilla/5.0",
        "Referer": "https://www.xiaohongshu.com/",
        "Accept-Encoding": "identity",
    }
    offset = 0
    if part.exists() and validator.exists():
        etag = validator.read_text()
        if re.fullmatch(r'"[^"\r\n]+"', etag):
            offset = part.stat().st_size
            headers.update({"Range": f"bytes={offset}-", "If-Range": etag})
    try:
        response = open_media(url, headers)
    except HTTPError as exc:
        exc.close()
        if exc.code == 429:
            from .browser import BrowserAutomationError

            raise BrowserAutomationError(
                "媒体请求过于频繁（HTTP 429），已停止"
            ) from None
        if exc.code == 416 and offset:
            validator.unlink(missing_ok=True)
            return transfer(url, part, kind)
        error = Expired if exc.code in (401, 402, 403, 404, 410) else MediaError
        raise error(f"CDN HTTP {exc.code}") from None
    with response as r:
        length = r.headers.get("Content-Length")
        total = int(length) if length else None
        if r.status == 206:
            match = re.fullmatch(
                r"bytes (\d+)-(\d+)/(\d+)", r.headers.get("Content-Range", "")
            )
            if (
                not match
                or int(match[1]) != offset
                or int(match[2]) + 1 != int(match[3])
            ):
                raise MediaError("续传范围不匹配")
            if offset and r.headers.get("ETag", etag) != etag:
                validator.unlink(missing_ok=True)
                raise MediaError("续传文件已变化，请重新执行")
            total = int(match[3])
        elif r.status == 200:
            offset = 0
        else:
            raise MediaError(f"意外响应 HTTP {r.status}")
        mime = r.headers.get_content_type()
        if mime.startswith("text/") or "json" in mime:
            raise Expired("媒体地址返回了错误页面")
        with part.open("ab" if offset else "wb") as out:
            if not offset:
                validator.write_text(r.headers.get("ETag", ""))
            while chunk := r.read(256 * 1024):
                out.write(chunk)
    if total is not None and part.stat().st_size != total:
        raise MediaError("媒体传输不完整，保留临时文件")
    suffix = extension(part, kind)
    validator.unlink(missing_ok=True)
    return suffix, mime


def fetch(item, part):
    expired = False
    for url in item.urls:
        try:
            return transfer(url, part, item.kind)
        except MediaError as exc:
            expired |= isinstance(exc, Expired)
            message = str(exc)
        except (URLError, TimeoutError, ConnectionError, HTTPException) as exc:
            message = f"媒体传输中断（{type(exc).__name__}）"
    raise (Expired if expired else MediaError)(message)


def now():
    return datetime.now(timezone.utc).isoformat()


async def download_note(
    resolver, value, data, root: Path, selected, force=False, progress=print
):
    nid = data["noteId"]
    user = data.get("user") or {}
    publisher = (
        user.get("nickname") or user.get("nickName") or user.get("userId") or "unknown"
    )
    account = root / segment(publisher)
    published = timestamp(data.get("time"))
    stamp = published.strftime("%Y-%m-%d_%H-%M-%S") if published else "unknown-time"
    folder = account / f"{stamp}_{nid}"
    folder.mkdir(parents=True, exist_ok=True)
    path = account / "download-manifest.json"
    manifest = (
        json.loads(path.read_text(encoding="utf-8"))
        if path.exists()
        else {
            "version": 1,
            "sourceAccount": publisher,
            "entries": {},
        }
    )
    if manifest.get("version") != 1 or not isinstance(manifest.get("entries"), dict):
        raise MediaError("下载清单格式错误，已停止写入")
    entries = manifest["entries"]
    for item in selected:
        key = f"{nid}:{item.key}"
        old = entries.get(key)
        asset = (
            hashlib.sha256(item.identity.encode()).hexdigest()
            if item.identity
            else None
        )
        if old and not force and old.get("assetHash") == asset:
            file = account / old["path"]
            if (
                file.resolve().parent == folder.resolve()
                and file.is_file()
                and file.stat().st_size == old["bytes"]
                and digest(file) == old["sha256"]
            ):
                progress(f"已校验，跳过 {file}")
                continue
        title = None
        if item.kind == "video":
            title = (
                (data.get("desc") or "").strip()
                or (data.get("title") or "").strip()
                or "video"
            )
            stem = f"{segment(title)}_{stamp}_{segment(publisher, 60)}"
        else:
            prefix = "lp" if item.kind.startswith("live-photo") else "p"
            stem = f"post_{prefix}{item.index}"
        part = folder / f"{stem}.{item.kind}.part"
        if force:
            part.unlink(missing_ok=True)
        progress(f"下载 {nid} {item.key}")
        try:
            suffix, mime = fetch(item, part)
        except Expired:
            progress("媒体链接不可用，重新解析一次")
            fresh = await resolver.resolve(value, refresh=True)
            match = next(
                (
                    m
                    for m in media_items(fresh)
                    if m.key == item.key and m.identity == item.identity
                ),
                None,
            )
            if not match:
                raise MediaError("刷新后媒体不匹配，已停止") from None
            item = match
            suffix, mime = fetch(item, part)
        destination = folder / (stem + suffix)
        part.replace(destination)
        entry = dict(
            postId=nid,
            sourcePostId=nid,
            source="post",
            mediaId=item.key,
            assetHash=asset,
            path=destination.relative_to(account).as_posix(),
            title=title,
            publisherName=publisher,
            publishedAtRaw=published.isoformat() if published else None,
            mimeType=mime,
            bytes=destination.stat().st_size,
            sha256=digest(destination),
            downloadedAt=now(),
            **item.metadata(),
        )
        entries[key] = entry
        manifest["updatedAt"] = now()
        write_json(path, manifest)
        progress(f"已保存 {destination}")
    return path
