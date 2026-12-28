"""Read-only operations, offline pagination and failure semantics."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import records
import samples
import x_tool as t
import yahoo_search as jp
from test_agent import fake, sample


class Review(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for ctx in (
            patch.object(Path, "home", return_value=Path(tmp.name)),
            patch.object(jp, "pages", side_effect=fake),
        ):
            ctx.start()
            self.addCleanup(ctx.stop)
        self.first = t.execute(
            dict(op="search", source="jp", query="test", sort="likes", limit=2, save=True)
        )
        self.token = self.first["snapshot"]

    def test_follow_saved_sort(self):
        p = self.first
        ids = []
        while True:
            ids.extend(int(x["id"]) for x in p["items"])
            if not p.get("next_call"):
                break
            p = t.execute(p["next_call"])
        self.assertEqual(ids, list(range(10009, 9999, -1)))

    def test_local_filter_carries_over(self):
        r = t.execute(
            dict(
                op="refine",
                snapshot=self.token,
                any_of=["peach", "APPLE"],
                min_likes=10006,
                has_links=True,
                limit=2,
                sort="oldest",
            )
        )
        self.assertEqual(r["matched"], 4)
        p = t.execute(r["next_call"])
        self.assertEqual(p["matched"], 4)
        self.assertEqual([i["id"] for i in p["items"]], ["10007", "10006"])
        self.assertNotIn("next_call", p)

    def test_empty_reasons(self):
        r = t.execute(dict(op="refine", snapshot=self.token, has_links=False))
        self.assertEqual(r["empty_reason"], "no_match_after_filters")
        with patch.object(jp, "pages", return_value=[]):
            r = t.execute(dict(op="search", source="jp", query="nope"))
            self.assertEqual(r["empty_reason"], "no_results_in_sample")
        with patch.object(jp, "pages", side_effect=OSError):
            r = t.execute(dict(op="search", source="jp", query="nope"))
            self.assertEqual(r["status"], "error")
            self.assertNotIn("empty_reason", r)

    def test_verify_selection_and_exact_excerpt(self):
        def fetch(tid, article):
            p = records.normalize(sample(int(tid)), "x_post")
            p["text"] = "a" * 550 + "宇宙" + "b" * 550
            p["created_at"] = "2026-12-28T00:00:00.999+09:00"
            return p, None

        with patch.object(records, "post", side_effect=fetch):
            a = t.execute(
                dict(
                    op="verify",
                    snapshot=self.token,
                    limit=2,
                    offset=1,
                    phrase="宇宙",
                    chars=120,
                )
            )
        self.assertEqual(a["status"], "ok")
        self.assertEqual([p["id"] for p in a["items"]], ["10008", "10007"])
        for p in a["items"]:
            self.assertEqual(
                p["checks"], dict(author="match", time="match", literal_phrase="found")
            )
            self.assertIn("宇宙", p["excerpt"])
            self.assertGreater(p["excerpt_start"], 0)

    def test_early_validation_no_requests(self):
        with patch.object(records, "post") as fn:
            for a in [
                dict(targets=["10003", "file:///foo"]),
                dict(targets=["10001"] * 6),
                dict(targets=["10101"], snapshot=self.token),
                {},
                dict(snapshot=self.token, limit=0),
                dict(targets=["10001"], offset=0),
                dict(targets=[10001]),
            ]:
                self.assertEqual(t.execute(dict(op="verify", **a))["status"], "error")
            fn.assert_not_called()

    def test_link_in_wrong_author_path(self):
        with patch.object(
            records, "post", return_value=(records.normalize(sample(10001)), None)
        ) as f:
            d = t.execute(
                dict(
                    op="verify",
                    targets=["10001", "https://x.com/bob/status/10001"],
                    phrase="BANANA",
                )
            )
        self.assertEqual(f.call_count, 1)
        self.assertEqual(d["status"], "partial")
        self.assertEqual(d["items"][0]["checks"]["author"], "mismatch")
        self.assertEqual(d["items"][0]["checks"]["literal_phrase"], "not_found")
        self.assertIn("/alice/", d["items"][0]["url"])

    def test_mixed_failures(self):
        with patch.object(
            records,
            "post",
            side_effect=[(records.normalize(sample(10001)), "article_body_unavailable"), OSError()],
        ):
            r = t.execute(dict(op="verify", targets=["10001", "10002"], phrase="absent"))
        self.assertEqual(r["status"], "partial")
        self.assertEqual(r["retrieved"], 1)
        self.assertEqual(r["items"][0]["checks"]["literal_phrase"], "unknown")
        self.assertEqual(r["errors"][1]["id"], "10002")

    def test_offline_link_index(self):
        r = t.execute(dict(op="links", snapshot=self.token, limit=1, domain="example.com"))
        self.assertEqual(r["unique_links"], 2)
        self.assertEqual(r["items"][0]["posts"], 10)
        self.assertEqual(len(r["items"][0]["cited_by"]), 3)
        self.assertFalse(r["fetched_destinations"])
        self.assertNotEqual(t.execute(r["next_call"])["items"][0]["url"], r["items"][0]["url"])
        r = t.execute(dict(op="links", snapshot=self.token, domain="sub.example.com"))
        self.assertEqual(r["unique_links"], 1)

    def test_compare(self):
        r = samples.load(self.token)
        r["rows"] = r["rows"][:2] + [records.normalize(sample(50010))]
        r["rows"][0]["likes"] += 10
        r["rows"][1].pop("likes")
        r["errors"] = [dict(code="partial_source_sample")]
        b = samples.store(r)
        d = t.execute(dict(op="compare", left=self.token, right=b, show="shared", limit=1))
        self.assertEqual(d["counts"], dict(shared=2, right_only=1, left_only=8))
        self.assertEqual(d["status"], "partial")
        self.assertEqual(d["items"][0]["right_minus_left"], dict(likes=10))
        self.assertNotIn("likes", t.execute(d["next_call"])["items"][0]["right_minus_left"])

    def test_check_default_offline(self):
        with (
            patch.object(jp, "search") as y,
            patch.object(records, "profile") as p,
            patch.object(records, "post") as x,
        ):
            d = t.execute(dict(op="diagnose"))
        self.assertEqual(d["status"], "ok")
        self.assertEqual(d["network"], "not_tested")
        for fn in (y, x, p):
            fn.assert_not_called()

    def test_probes_are_independent(self):
        with (
            patch.object(jp, "search", side_effect=TimeoutError),
            patch.object(records, "profile", return_value={"user": "NASA"}),
            patch.object(records, "post", return_value=({"id": "2082663972772479395"}, None)),
        ):
            d = t.execute(dict(op="diagnose", live=True))
        self.assertEqual(d["status"], "partial")
        self.assertEqual(d["network"], dict(yahoo="failed", x_post="ok", x_profile="ok"))
