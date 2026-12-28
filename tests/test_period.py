import datetime as dt
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import samples
import x_search as s
from x_tool import execute

req = dict(op="collect", user="@Example", since="2025-01-01", until="2025-01-08")


def post(n, **extra):
    stamp = dt.datetime(2025, 1, 7, 15, tzinfo=s.UTC) - dt.timedelta(minutes=n * 67)
    return dict(
        id=str(100000 + n),
        created_at=stamp.isoformat(),
        author="Example",
        text="test",
        favorite_count=2,
        **extra,
    )


class Period(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for mock in (
            patch.object(samples, "directory", return_value=Path(tmp.name)),
            patch("period.time.sleep"),
            patch.object(s, "call", return_value={"user": {"result": {"rest_id": "9"}}}),
        ):
            mock.start()
            self.addCleanup(mock.stop)

    def test_week(self):
        pages = [([post(i) for i in range(n, n + 20)], str(n)) for n in range(0, 200, 20)]
        pages[0][0].insert(0, post(900, pinned=True))
        pages[1][0].insert(0, post(19))
        with patch.object(s, "parse_page", side_effect=pages):
            r = execute(dict(req, pages=3))
            self.assertFalse(r["complete"])
            self.assertEqual(r["matched"], 59)
            self.assertEqual(r["stop_reason"], "page_budget")
            r = execute(r["next_call"])
            self.assertEqual(r["matched"], 119)
            r = execute(r["next_call"])
        self.assertTrue(r["complete"])
        self.assertEqual(r["matched"], 150)
        self.assertEqual(sum(r["daily"].values()), 150)
        self.assertEqual(r["metrics"]["likes"]["total"], 300)
        self.assertEqual(r["pages_read"], 9)
        self.assertEqual(
            execute(dict(op="refine", snapshot=r["snapshot"], offset=140))["matched"], 150
        )

    def test_unordered(self):
        with patch.object(
            s,
            "parse_page",
            side_effect=[([post(500), post(2)], "a"), ([post(501), post(502)], "a")],
        ):
            r = execute(req)
        self.assertFalse(r["complete"])
        self.assertEqual(r["stop_reason"], "repeated_cursor")
        self.assertIn("non_chronological", r["warnings"])

    def test_types_and_bounds(self):
        rows = [
            post(0),
            post(1, repost=True),
            post(2, parent="3"),
            post(3, quote_ids=["2"]),
            post(4),
        ]
        rows[-1]["created_at"] = "2024-12-31T15:00:00Z"
        with patch.object(s, "parse_page", return_value=(rows, None)):
            r = execute(req)
        self.assertEqual(r["by_type"], dict(original=1, repost=1, reply=1, quote=1))
        self.assertEqual(r["daily"]["2025-01-01"], 1)
        self.assertFalse(r["complete"])

    def test_rate_limit(self):
        with patch.object(
            s,
            "parse_page",
            side_effect=[([post(1)], "opaque"), ValueError("HTTP 429"), ([post(2)], None)],
        ):
            r = execute(req)
            self.assertEqual(r["stop_reason"], "rate_limited")
            view = execute(dict(op="refine", snapshot=r["snapshot"]))
            self.assertNotIn("_checkpoint", view)
            self.assertEqual(view["status"], "partial")
            self.assertEqual(execute(r["retry_later"])["matched"], 2)

    def test_invalid(self):
        for a in [
            dict(req, pages=26),
            dict(req, resume="a" * 32),
            dict(req, until=req["since"]),
            dict(op="collect"),
        ]:
            self.assertEqual(execute(a)["status"], "error")

    def test_api(self):
        row = dict(
            id="123",
            author_id="23",
            created_at="2025-01-01T00:00:00Z",
            text="test",
            referenced_tweets=[dict(type="retweeted", id="321")],
        )
        page = dict(
            meta=dict(result_count=1, next_token="page2"),
            data=[row],
            includes=dict(users=[dict(id="23", username="Example")]),
        )
        with (
            patch.dict("os.environ", {"MUSE_X_ALLOW_API": "1", "X_BEARER_TOKEN": "mock-only"}),
            patch(
                "api_search.request", side_effect=[page, dict(meta=dict(result_count=0))]
            ) as fetch,
        ):
            r = execute(dict(req, source="all"))
            self.assertEqual(fetch.call_args.args[1]["start_time"], "2024-12-31T15:00:00Z")
            self.assertFalse(r["complete"])
            self.assertEqual(execute(dict(r["next_call"], source="guest"))["status"], "error")
            r = execute(r["next_call"])
            self.assertEqual(fetch.call_args.args[1]["next_token"], "page2")
            self.assertTrue(r["complete"])
            self.assertEqual(r["by_type"], {"repost": 1})
            self.assertNotIn("mock-only", str(samples.load(r["snapshot"])))

    def test_api_disabled(self):
        with (
            patch.dict("os.environ", {"MUSE_X_ALLOW_API": "0"}),
            patch("api_search.request") as fetch,
        ):
            self.assertEqual(execute(dict(req, source="recent"))["status"], "error")
            fetch.assert_not_called()
