import unittest

from source.expansion.converter import Converter


class ConverterTest(unittest.TestCase):
    def test_detail_with_feedback_set(self):
        page = (
            '<script>window.__INITIAL_STATE__={"note":{"noteDetailMap":{"id":'
            '{"note":{"title":"new Set([]) undefined"}}}},'
            '"noteFeedback":{"pendingNoteIds":new Set([]),'
            '"records":new Map([]),"active":undefined}}</script>'
        )
        self.assertEqual(Converter().run(page), {"title": "new Set([]) undefined"})
