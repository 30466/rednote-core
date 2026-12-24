import json
import tempfile
import unittest
from pathlib import Path

from source.core.note_ids import reconcile


class NoteIdTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "author").mkdir()
        self.good = dict(
            note_id="1234567800000000abcd1111",
            author_id="u",
            type="图文",
            title="测试",
            detail_status="complete",
        )
        self.alt = dict(
            note_id="1234567800000002abcd2222",
            type="normal",
            title="测试 ",
            xsec_token="old",
        )

    def history(self, *rows):
        (self.root / "author/u_date.json").write_text(
            json.dumps(
                dict(platform="xiaohongshu", profile=dict(user_id="u"), notes=rows)
            )
        )

    def test_history_replacement_and_duplicate(self):
        self.history(self.good)
        result = reconcile([self.alt], "u", self.root)
        self.assertEqual(result[0]["note_id"], self.good["note_id"])
        self.assertNotIn("xsec_token", result[0])
        current = dict(self.good, xsec_token="fresh")
        self.assertEqual(reconcile([self.alt, current], "u", self.root), [current])

    def test_ambiguous_or_valid_ids_survive(self):
        rows = [self.good, self.alt]
        self.assertEqual(reconcile(rows, "u", self.root), rows)
        self.history(self.good, dict(self.good, note_id="1234567800000000abcd3333"))
        self.assertEqual(reconcile(rows, "u", self.root), rows)
        self.history(self.good, dict(self.alt, author_id="u", detail_status="complete"))
        self.assertEqual(reconcile(rows, "u", self.root), rows)

    def test_no_title_only_merging(self):
        self.history(self.good)
        for row in [
            dict(self.alt, title=""),
            dict(self.alt, title="其他"),
            dict(self.alt, type="video"),
            dict(self.alt, note_id="1234567800000002acdc2222"),
        ]:
            self.assertEqual(reconcile([row], "u", self.root), [row])
        self.assertEqual(reconcile([self.alt], "other", self.root), [self.alt])

    def test_first_run_requires_success_and_unavailable(self):
        for status in ["navigation_timeout", "detail_unavailable", "not_attempted"]:
            rows = [dict(self.alt, detail_status=status), self.good]
            out = reconcile(rows, "u", self.root, after_details=True)
            self.assertEqual(
                out, [self.good] if status == "detail_unavailable" else rows
            )
