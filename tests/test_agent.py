"""Offline checks with fabricated posts and a disposable home."""

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import records
import samples
import x_tool as t
import yahoo_search as jp

ROOT = Path(__file__).resolve().parents[1]


def sample(i, author="alice"):
    return dict(
        id=str(i),
        author=author,
        created_at="2026-12-27T15:00:00Z",
        text="Ｘ apple #News #news",
        favorite_count=i,
        source="yahoo_jp",
        links=["https://sub.example.com/item", "https://example.com/test"],
        media=[dict(type="photo", preview_image_url="https://example.com/image")],
    )


def fake(query, user, count, report, media_tab=False):
    report.update(stop="page_limit")
    for i in range(10000, 10010):
        yield sample(i, user or "alice")


class Agent(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.home = Path(d.name)
        for ctx in (
            patch.object(Path, "home", return_value=self.home),
            patch.object(jp, "pages", side_effect=fake),
        ):
            ctx.start()
            self.addCleanup(ctx.stop)

    def search(self, **kw):
        return t.execute(dict(op="search", source="jp", query="test", **kw))

    def test_schema(self):
        self.assertEqual(len(t.execute(dict(op="schema"))["operations"]), 12)
        self.assertIn("properties", t.execute(dict(op="schema", name="post"))["schema"])

    def test_validation(self):
        for r in [
            None,
            [],
            {},
            dict(op="search", source="guest"),
            dict(op="search", source="jp", query="q", pages=True),
            dict(op="media", target="https://x.com.invalid/a/status/12345"),
            dict(op="post", target=123456789),
            dict(op="refine", snapshot="../bad"),
            dict(op="profile", users=["a;ls"]),
            dict(op="search", source="jp", query="q", since="2026-02-29"),
            dict(op="search", source="jp", query="q", api="all"),
        ]:
            self.assertEqual(t.execute(r)["status"], "error")

    def test_sample_freshness_and_no_default_write(self):
        a = self.search(limit=1, chars=50)
        self.assertNotIn("snapshot", a)
        self.assertEqual(list(self.home.iterdir()), [])
        self.assertEqual(a["next_offset"], 1)
        self.assertEqual(a["matched"], 10)
        self.assertEqual(len(a["items"]), 1)

    def test_filter_sort(self):
        r = self.search(
            contains=["x", "APPLE"],
            domain="example.com",
            min_likes=10005,
            since="2026-12-28",
            sort="likes",
            media="photo",
        )
        self.assertEqual(r["matched"], 5)
        self.assertEqual(r["items"][0]["id"], "10009")
        for args in (
            dict(domain="ample.com"),
            dict(media="video"),
            dict(exclude=["Apple"]),
            dict(since="2026-12-28", zone="UTC"),
        ):
            self.assertEqual(self.search(**args)["matched"], 0)

    def test_snapshots(self):
        a = self.search(limit=2, save=True)
        token = a["snapshot"]
        with patch.object(jp, "pages", side_effect=AssertionError):
            b = t.execute(
                dict(op="refine", snapshot=token, offset=a["next_offset"], detail="links")
            )
            self.assertEqual(b["items"][0]["id"], "10002")
            self.assertEqual(len(b["items"][0]["links"]), 2)
            for group in ("author", "hashtag", "day", "media"):
                r = t.execute(dict(op="stats", snapshot=token, group=group))
                self.assertEqual(r["matched"], 10)
                self.assertEqual(r["group_count"], 1)
                self.assertEqual(r["groups"][0]["posts"], 10)
        file = samples.directory() / (token + ".json")
        os.utime(file, (time.time() - 1900,) * 2)
        self.assertEqual(
            t.execute(dict(op="refine", snapshot=token))["errors"][0]["code"],
            "snapshot_unavailable",
        )
        self.assertFalse(file.exists())

    def test_partial_page(self):
        def fail(*args):
            yield sample(10001)
            raise OSError("failed loading second page")

        with patch.object(jp, "pages", side_effect=fail):
            r = self.search(pages=2, save=True)
            self.assertEqual(r["status"], "partial")
            self.assertEqual(r["matched"], 1)
            self.assertEqual(
                t.execute(dict(op="stats", snapshot=r["snapshot"], group="author"))["status"],
                "partial",
            )
        with patch.object(jp, "pages", side_effect=OSError):
            self.assertEqual(self.search()["status"], "error")

    def test_no_mixing_replies(self):
        rows = [
            dict(records.normalize(sample(10010)), section=k)
            for k in ("posts", "quoted", "replies")
        ]
        with patch.object(
            records,
            "thread",
            return_value=(rows, dict(chain_ok=True, start_included=True), ["missing replies"]),
        ):
            r = t.execute(dict(op="thread", target="10010", save=True))
            self.assertEqual(r["status"], "partial")
            self.assertEqual(
                t.execute(dict(op="refine", snapshot=r["snapshot"], section="replies"))["matched"],
                1,
            )

    def test_longform(self):
        with patch.object(
            records, "post", side_effect=lambda *a, **k: (dict(text="a" * 70 + "b" * 60), None)
        ):
            a = t.execute(dict(op="post", target="10001", chars=70))
            b = t.execute(dict(op="post", target="10001", start=a["next_start"]))
            self.assertEqual(b["item"]["text"], "b" * 60)

    def test_scope_dedup(self):
        with patch.object(t.s, "timeline", return_value=[dict(sample(10000), source="guest")]):
            r = t.execute(dict(op="search", source="combined", users=["alice"]))
            self.assertEqual(r["matched"], 10)
            self.assertEqual(r["items"][0]["also_seen"], "yahoo_jp")

    def test_status_validation(self):
        self.assertEqual(records.target("https://x.com/i/web/status/12345?ref=link"), "12345")
        self.assertEqual(records.target("https://x.com/user/status/12345/photo/1"), "12345")
        self.assertFalse(records.link("javascript:void(0)"))


class Paging(unittest.TestCase):
    def test_older_pages(self):
        def row(i):
            return dict(id=str(i), screenName="example", createdAt=1750000000, displayTextBody="OK")

        d = dict(
            timeline={"entry": [row(12345)]},
            pagination={"path": "/pagination"},
            timelineSettings={"oldestTweetId": "12345"},
        )
        other = json.dumps({"timeline": {"entry": [row(12344)]}})
        report = {}
        with (
            patch.object(jp, "fetch", side_effect=["ignored", other, other]) as f,
            patch.object(jp, "page_data", return_value=d),
        ):
            rows = list(jp.pages("abc", "example", 3, report, True))
            self.assertEqual(len(rows), 2)
            self.assertEqual(report["stop"], "duplicate_page")
            self.assertEqual(f.call_args_list[1].args[1]["oldestTweetId"], "12345")
            self.assertEqual(f.call_args_list[2].args[1]["oldestTweetId"], "12344")
            self.assertEqual(f.call_args_list[2].args[1]["mtype"], "image")


class Installer(unittest.TestCase):
    def test_idempotent_and_conflict(self):
        with tempfile.TemporaryDirectory() as td:
            ws = Path(td) / "space with blank"
            original = ws / "custom-connectors/custom.x_thread/CONNECTOR.md"
            original.parent.mkdir(parents=True)
            original.write_text("existing")

            def install():
                return subprocess.run(
                    [sys.executable, "-B", str(ROOT), "install", "--workspace", str(ws)],
                    capture_output=True,
                    text=True,
                    timeout=20,
                )

            for _ in range(2):
                r = install()
                self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(original.read_text(), "existing")
            p = ws / "custom-skills/x_research/SKILL.md"
            p.write_text("local edit")
            self.assertNotEqual(install().returncode, 0)
            self.assertEqual(p.read_text(), "local edit")
