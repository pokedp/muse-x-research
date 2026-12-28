"""Synthetic records only. Running tests never contacts X or Yahoo."""

import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import api_search
import x_search as s
import yahoo_search as y


def entry(i="1"):
    return dict(
        id=i,
        screenName="Example",
        createdAt=1798449105,
        displayTextBody="#\tSTART\tテスト\tEND\t",
        media=[{"type": "image", "item": {"thumbnailImageUrl": "https://example.org/1"}}],
    )


def page(entries, best=None, error=""):
    timeline = dict(entry=entries, head={"totalResultsReturned": len(entries)})
    data = dict(timeline=timeline, bestTweet=best, searchError={"errorType": error})
    payload = dict(props={"pageProps": {"pageData": data, "query": {"p": "テスト"}}})
    return "<script type='application/json' id='__NEXT_DATA__'>" + json.dumps(payload) + "</script>"


class YahooTests(unittest.TestCase):
    def test_highlight_and_best(self):
        p, skipped = y.parse_page(page([entry()], entry("2")), "テスト")
        self.assertEqual((len(p), skipped), (2, 0))
        self.assertEqual(p[0]["text"], "#テスト")
        self.assertEqual(p[0]["url"], "https://x.com/Example/status/1")
        self.assertEqual(p[0]["media"][0]["type"], "photo")
        self.assertEqual(len(y.parse_page(page([entry()], entry()))[0]), 1)

    def test_empty_is_explicit(self):
        self.assertEqual(y.parse_page(page([], error="zeromatch")), ([], 0))
        for html in ("<html></html>", page([]), page([], error="timeout")):
            with self.assertRaises(ValueError):
                y.parse_page(html)

    def test_different_query(self):
        with self.assertRaises(ValueError):
            y.parse_page(page([entry()]), "別の検索")

    def test_quote_is_not_a_second_hit(self):
        p, count = y.parse_page(page([dict(entry(), quotedTweet=entry("5")), {}]))
        self.assertEqual((len(p), count, p[0]["quoted"]["id"]), (1, 1, "5"))

    def test_server_operators_are_not_literal(self):
        with patch.object(y, "search", return_value=([y.post(entry())], 0)):
            result = s.run(s.arguments(["--jp", "(テスト 東京) -大阪"]))
        self.assertEqual(len(result["posts"]), 1)

    def test_cross_account_guard(self):
        with patch.object(y, "urlopen") as http:
            http.return_value.__enter__.return_value.read.return_value = page([entry()]).encode()
            with patch.object(y, "parse_page", return_value=([y.post(entry())], 0)):
                with self.assertRaisesRegex(ValueError, "unrelated"):
                    y.search("テスト", "other")


class QueryTests(unittest.TestCase):
    def test_jst_midnight(self):
        p = dict(y.post(entry()), created_at="2026-12-27T15:00:00Z")
        self.assertEqual(list(s.select([p], since="2026-12-28", zone=s.JST)), [p])
        self.assertFalse(list(s.select([p], until="2026-12-28", zone=s.JST)))
        self.assertFalse(list(s.select([p], since="2026-12-28")))

    def test_photo_not_video(self):
        p = y.post(entry())
        video = dict(p, id="2", media=[{"type": "video", "width": 900}])
        self.assertEqual(list(s.select([p, video], photos=True)), [p])
        self.assertEqual(len(list(s.select([p, video], media=True))), 2)

    def test_report_overlap(self):
        p = y.post(entry())
        pages = [([p], "a"), ([p, dict(p, id="2")], "b"), ([p], "c")]
        report = {}
        with (
            patch.object(s, "call", return_value={"user": {"result": {"rest_id": "1"}}}),
            patch.object(s, "parse_page", side_effect=pages),
        ):
            rows = list(s.timeline("example", 5, report))
        self.assertEqual([a["new"] for a in report["pages"]], [1, 1, 0])
        self.assertEqual(report["stop"], "duplicate_page")
        self.assertEqual(s.summarize(rows)["unique_posts"], 2)

    def test_combined_global_limit(self):
        p = y.post(entry())
        q = dict(p, id="2", created_at="2026-12-29T00:00:00Z")
        with (
            patch.object(s, "timeline", return_value=[p]),
            patch.object(y, "search", return_value=([p, q], 0)),
        ):
            r = s.run(s.arguments(["--combine", "--user", "Example,example", "--limit", "1"]))
        self.assertEqual(len(r["reports"]), 2)
        self.assertEqual(r["matched_before_limit"], 2)
        self.assertEqual(r["posts"], [q])

    def test_failure_keeps_results(self):
        out = io.StringIO()
        with (
            patch.object(s, "timeline", side_effect=ValueError("upstream unavailable")),
            patch.object(y, "search", return_value=([y.post(entry())], 0)),
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            code = s.main(["--combine", "--user", "example", "--json"])
        self.assertEqual(code, 3)
        result = json.loads(out.getvalue())
        self.assertEqual(result["errors"][0]["source"], "guest")
        self.assertEqual(len(result["posts"]), 1)

    def test_input_only(self):
        with tempfile.TemporaryDirectory() as folder:
            f = Path(folder, "demo.json")
            f.write_text(json.dumps({"posts": [y.post(entry())]}), encoding="utf-8-sig")
            with (
                patch.object(s, "call", side_effect=AssertionError),
                patch.object(y, "search", side_effect=AssertionError),
            ):
                self.assertEqual(len(s.run(s.arguments(["--input", str(f)]))["posts"]), 1)

    def test_bad_source_combinations(self):
        for args in [
            ["--combine"],
            ["--jp", "test", "--pages", "2"],
            ["--jp", "--api", "all", "test"],
            ["--combine", "--user", "a", "--api", "recent", "test"],
            ["--user", "a/b"],
        ]:
            with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                s.arguments(args)

    def test_api_jst_and_grouping(self):
        with (
            patch.dict(os.environ, X_BEARER_TOKEN="test"),
            patch.object(api_search, "request", return_value={"meta": {}}) as req,
        ):
            s.run(
                s.arguments(
                    ["--api", "all", "a OR b", "--photos", "--jst", "--since", "2026-12-28"]
                )
            )
        params = req.call_args.args[1]
        self.assertEqual(params["query"], "(a OR b) has:images")
        self.assertEqual(params["start_time"], "2026-12-27T15:00:00Z")
