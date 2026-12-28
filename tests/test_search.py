import unittest
from unittest.mock import patch

import x_search as s


class Tests(unittest.TestCase):
    p = dict(id="1", author="Example", text="宇宙 ＡＢＣ", created_at="2026-12-01", media=[{}])

    def test_filter(self):
        self.assertEqual(
            list(s.select([self.p] * 2, "宙 abc", "example", "2026-12-01", "2026-12-02", True)),
            [self.p],
        )

    def test_until(self):
        self.assertFalse(list(s.select([self.p], until="2026-12-01")))

    def test_media(self):
        self.assertFalse(list(s.select([dict(self.p, media=[])], media=True)))

    def test_cursor(self):
        with (
            patch.object(s, "call", return_value={"user": {"result": {"rest_id": "1"}}}) as call,
            patch.object(s, "parse_page", return_value=([self.p], "same")),
        ):
            self.assertEqual(len(list(s.timeline("Example", 4))), 2)
            self.assertEqual(call.call_args.kwargs["cursor"], "same")

    def test_empty(self):
        with self.assertRaises(ValueError):
            s.parse_page({"user": {"result": {"timeline_v2": {"timeline": {"instructions": []}}}}})


class ApiTests(unittest.TestCase):
    def test_api(self):
        from types import SimpleNamespace

        import api_search

        o = SimpleNamespace(
            api="recent", query="宇宙", pages=2, limit=12, since=None, until=None, has_media=True
        )
        data = dict(
            meta={"next_token": "abc"},
            data=[dict(id="1", author_id="2", text="宇宙")],
            includes={"users": [dict(id="2", username="user")]},
        )
        with (
            patch.dict("os.environ", X_BEARER_TOKEN="test"),
            patch.object(api_search, "request", return_value=data) as req,
        ):
            self.assertEqual([p["author"] for p in api_search.search(o)], ["user"])
            self.assertEqual(req.call_args.args[1]["next_token"], "abc")

    def test_no_token(self):
        import api_search

        with patch.dict("os.environ", clear=True), self.assertRaises(ValueError):
            list(api_search.search(None))
