import json
from contextlib import chdir
import tempfile
import unittest
from email.message import Message
from io import BytesIO
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch
from urllib.error import HTTPError

from click.testing import CliRunner

from source.core.cli import batch_ids, cli, select_items
from source.core.media import MediaError, media_items, note_id, segment, Resolver
from source.core.transfer import cdn_url, download_note, transfer

NID = "a" * 24
URL = "https://sns-video-v6.xhscdn.com/movie?sign=secret"
JPG = b"\xff\xd8\xff123456"
MP4 = b"\x00\x00\x00\x1cftypisom0000"


def sample():
    return dict(
        noteId=NID,
        time=1704067200000,
        user=dict(nickname="小/红", userId="u"),
        type="video",
        desc="文:案",
        imageList=[dict(urlDefault=URL, fileId="asset")],
        video={
            "media": {
                "stream": {
                    "h264": [
                        dict(width=300, height=200, masterUrl=URL),
                        dict(width=800, height=600, masterUrl=URL),
                    ]
                }
            }
        },
    )


def response(data, status=200, **headers):
    r = BytesIO(data)
    r.status = status
    r.headers = Message()
    r.headers["Content-Type"] = "application/octet-stream"
    r.headers["Content-Length"] = str(len(data))
    for k, v in headers.items():
        r.headers[k] = v
    return r


class DownloadTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.data = sample()
        self.items = media_items(self.data)
        self.resolver = Mock(resolve=AsyncMock(return_value=self.data))

    async def save(self, force=False):
        return await download_note(
            self.resolver, NID, self.data, self.root, self.items, force, Mock()
        )

    def test_quality_and_live(self):
        self.assertEqual(self.items[0].width, 800)
        self.assertEqual(self.items[1].urls[0], "https://sns-img-bd.xhscdn.com/asset")
        self.data["type"] = "normal"
        self.data["imageList"][0]["stream"] = {"h265": [dict(masterUrl=URL)]}
        self.assertEqual(
            select_items(self.data, True, False)[0].key, "live-photo-image:1"
        )
        self.assertEqual(
            select_items(self.data, False, True)[0].key, "live-photo-video:1"
        )
        self.assertEqual(len(segment("红" * 100, 60).encode()), 60)
        self.assertEqual(segment(".."), "unknown")

    async def test_restriction_stops_before_parsing(self):
        from source.core.browser import CreatorBrowserCrawler, BrowserAutomationError

        page = Mock(url="https://www.xiaohongshu.com/")
        page.goto = AsyncMock(return_value=Mock(status=200))
        page.wait_for_timeout = AsyncMock()
        page.get_by_text.return_value.first.is_visible = AsyncMock(return_value=True)
        with self.assertRaises(BrowserAutomationError):
            await CreatorBrowserCrawler._read_raw_detail(page, page.url, NID, 1)
        page.content.assert_not_called()

    def test_kind(self):
        def keys(kind):
            return [i.key for i in select_items(self.data, False, False, kind)]

        self.assertEqual(keys("video"), ["video:1", "image:1"])
        self.assertEqual(keys("photo"), [])
        self.assertEqual(keys("live"), [])
        self.data["type"] = "normal"
        self.data["imageList"].append(
            dict(urlDefault=URL, livePhoto=True, stream={"h264": [dict(masterUrl=URL)]})
        )
        self.assertEqual(keys("photo"), ["image:1"])
        self.assertEqual(keys("video"), [])
        self.assertEqual(keys("live"), ["live-photo-image:2", "live-photo-video:2"])
        self.assertEqual(keys("all"), keys("photo") + keys("live"))

    def test_selection(self):
        s = {"notes": [dict(note_id=NID, published_at="2025-01-01_10:00:00")] * 2}
        self.assertEqual(batch_ids(s, 2025, 1, 0), [NID])
        self.assertEqual(batch_ids(s, 2025, 2, 0), [])
        with self.assertRaises(MediaError):
            batch_ids({"notes": [dict(note_id=NID)]}, 2025, None, 0)
        with self.assertRaises(MediaError):
            note_id("https://fake.xiaohongshu.com/" + NID)
        with self.assertRaises(MediaError):
            cdn_url("https://bad.example/test")

    @patch("source.core.transfer.open_media")
    async def test_skip_force_repair_and_manifest(self, op):
        op.side_effect = [
            response(MP4),
            response(JPG),
            response(JPG),
            response(MP4),
            response(JPG),
        ]
        path = await self.save()
        self.assertNotIn("secret", path.read_text())
        self.assertNotIn("Cookie", op.call_args.args[1])
        entries = json.loads(path.read_text())["entries"]
        self.assertEqual(len(entries), 2)
        folder = path.parent / ("2024-01-01_08-00-00_" + NID)
        self.assertTrue((folder / "文_案_2024-01-01_08-00-00_小_红.mp4").exists())
        await self.save()
        self.assertEqual(op.call_count, 2)
        (folder / "post_p1.jpg").write_bytes(b"x" * len(JPG))
        await self.save()
        self.assertEqual(op.call_count, 3)
        await self.save(True)
        self.assertEqual(op.call_count, 5)

    @patch("source.core.transfer.open_media")
    async def test_refresh(self, op):
        op.side_effect = [
            HTTPError(URL, 403, "expired", {}, None),
            response(MP4),
            response(JPG),
        ]
        await self.save()
        self.resolver.resolve.assert_awaited_once_with(NID, refresh=True)

    @patch("source.core.transfer.open_media")
    async def test_refresh_limit(self, op):
        op.side_effect = HTTPError(URL, 403, "expired", {}, None)
        with self.assertRaises(MediaError):
            await self.save()
        self.assertEqual(op.call_count, 2)
        self.assertFalse(list(self.root.rglob("download-manifest.json")))

    @patch("source.core.transfer.open_media")
    def test_range(self, op):
        part = self.root / "post.part"
        part.write_bytes(JPG[:3])
        (self.root / "post.part.etag").write_text('"test"')
        op.return_value = response(JPG[3:], 206, **{"Content-Range": "bytes 3-8/9"})
        self.assertEqual(transfer(URL, part, "image")[0], ".jpg")
        self.assertEqual(op.call_args.args[1]["Range"], "bytes=3-")
        self.assertEqual(part.read_bytes(), JPG)

    @patch("source.core.transfer.open_media")
    def test_invalid_response(self, op):
        op.return_value = response(b"<html>error</html>")
        with self.assertRaises(MediaError):
            transfer(URL, self.root / "test.part", "image")

    async def test_resolver_does_not_export_token(self):
        r = Resolver(self.root, dict(user_id="u"))
        r.links = {
            NID: "https://www.xiaohongshu.com/explore/" + NID + "?xsec_token=secret"
        }
        r.crawler.raw_detail = AsyncMock(return_value=(self.data, "complete"))
        self.assertEqual((await r.resolve(NID))["noteId"], NID)
        r.crawler.raw_detail.assert_awaited_once_with(r.links[NID])


class CliTests(unittest.TestCase):
    def test_serial_download(self):
        ids = [NID, "b" * 24]
        events = []

        async def resolve(nid):
            events.append(("resolve", nid))
            return dict(sample(), noteId=nid)

        async def download(resolver, nid, data, output, items, force, progress):
            self.assertEqual([i.kind for i in items], ["video", "image"])
            events.append(("saved", nid))

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "notes.json"
            path.write_text(
                json.dumps(
                    dict(
                        platform="xiaohongshu",
                        profile={},
                        notes=[dict(note_id=n) for n in ids],
                    )
                )
            )
            with (
                patch("source.core.cli.Resolver.resolve", side_effect=resolve),
                patch("source.core.cli.download_note", side_effect=download),
                patch("source.core.cli.asyncio.sleep", new_callable=AsyncMock) as wait,
            ):
                out = CliRunner().invoke(
                    cli, ["batch-download", str(path), "--kind", "video"]
                )
            wait.assert_awaited_once_with(2.0)
            self.assertEqual(out.exit_code, 0, out.output)
            self.assertEqual(
                events, [(action, n) for n in ids for action in ["resolve", "saved"]]
            )

    @patch("source.core.cli.Resolver.resolve", new_callable=AsyncMock)
    def test_cli(self, resolve):
        resolve.return_value = sample()
        runner = CliRunner()
        with tempfile.TemporaryDirectory() as folder, chdir(folder):
            out = runner.invoke(cli, ["media", NID, "--videos-only"])
            self.assertEqual(out.exit_code, 0, out.output)
            self.assertNotIn("secret", out.output)
            self.assertEqual(len(json.loads(out.output)["items"]), 1)
            for kind, count in [("video", 2), ("photo", 0), ("live", 0), ("all", 2)]:
                out = runner.invoke(cli, ["media", NID, "--kind", kind])
                self.assertEqual(out.exit_code, 0, out.output)
                self.assertEqual(len(json.loads(out.output)["items"]), count)
            self.assertEqual(
                runner.invoke(
                    cli, ["download", NID, "--kind", "live", "--videos-only"]
                ).exit_code,
                2,
            )
            snapshot = dict(
                platform="xiaohongshu", profile={}, notes=[dict(note_id=NID)]
            )
            Path("notes.json").write_text(json.dumps(snapshot))
            with patch("source.core.transfer.open_media", return_value=response(MP4)):
                out = runner.invoke(
                    cli, ["batch-download", "notes.json", "--videos-only"]
                )
                self.assertEqual(out.exit_code, 0, out.output)
                self.assertEqual(len(list(Path("downloads").rglob("*.mp4"))), 1)
