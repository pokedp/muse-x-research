"""Search public X posts via guest timelines, Yahoo! JAPAN, saved JSON or the official API."""

import argparse
import datetime as dt
import json
import re
import sys
import unicodedata
from email.utils import parsedate_to_datetime
from pathlib import Path

import x_thread as x

UTC = dt.timezone.utc
JST = dt.timezone(dt.timedelta(hours=9))
ERRORS = (
    ValueError,
    KeyError,
    TypeError,
    AttributeError,
    OSError,
    OverflowError,
    x.GqlFailure,
    x.ResponseTooLarge,
    x.ProxyConfigError,
)


def fold(s):
    return unicodedata.normalize("NFKC", s).casefold()


def moment(p):
    raw = p.get("created_at")
    if not raw:
        return None
    t = dt.datetime.fromisoformat(raw.replace("Z", "+00:00"))
    return t.replace(tzinfo=UTC) if t.tzinfo is None else t.astimezone(UTC)


def select(rows, query="", user="", since=None, until=None, media=False, *, zone=UTC, photos=False):
    seen = set()
    for p in rows:
        if p["id"] in seen or (user and fold(p["author"]) != fold(user)):
            continue
        if fold(query) not in fold(p.get("text") or ""):
            continue
        attachments = p.get("media") or []
        if media and not attachments:
            continue
        if photos and not any(
            m.get("type") in ("photo", "image")
            or (not m.get("type") and (m.get("path") or m.get("width")))
            for m in attachments
        ):
            continue
        if since or until:
            t = moment(p)
            if not t:
                continue
            day = t.astimezone(zone).date().isoformat()
            if (since and day < since) or (until and day >= until):
                continue
        seen.add(p["id"])
        yield p


def call(op, qid, **variables):
    status, data = x._gql_request(op, qid, variables, x._get_guest_token())
    if status != 200 or not data or data.get("errors") or not data.get("data"):
        raise ValueError(f"{op} HTTP {status}, missing or rejected data")
    return data["data"]


def parse_page(data, warnings=None):
    instructions = data["user"]["result"]["timeline_v2"]["timeline"]["instructions"]
    rows, cursor = [], None
    for ins in instructions:
        entries = list(ins.get("entries", []))
        if "entry" in ins:
            entries.append(ins["entry"])
        for entry in entries:
            c = entry["content"]
            if c.get("cursorType") == "Bottom":
                cursor = c["value"]
            for item in [c] + [m["item"] for m in c.get("items", [])]:
                raw = item.get("itemContent", {}).get("tweet_results", {}).get("result")
                if not raw:
                    if warnings is not None and "tweet_results" in item.get("itemContent", {}):
                        warnings.add("unreadable_entry")
                    continue
                kind, p = x.parse_result(raw)
                if kind != "tweet" or not p["id"]:
                    if warnings is not None:
                        warnings.add("unreadable_entry")
                    continue
                obj = raw.get("tweet", raw)
                old = obj.get("legacy") or {}
                timestamp = p["created_at"]
                if not timestamp and old.get("created_at"):
                    timestamp = parsedate_to_datetime(old["created_at"]).astimezone(UTC).isoformat()
                attachments = (
                    (old.get("extended_entities") or {}).get("media")
                    or obj.get("media_entities2")
                    or p["media"]
                )
                rows.append(
                    dict(
                        id=p["id"],
                        author=p["author"],
                        created_at=timestamp,
                        text=x.post_text(p),
                        url=f"https://x.com/{p['author']}/status/{p['id']}",
                        media=attachments,
                        source="guest",
                        pinned=ins.get("type") == "TimelinePinEntry",
                        repost=bool(
                            old.get("retweeted_status_id_str")
                            or old.get("retweeted_status_result")
                            or obj.get("retweeted_status_result")
                            or obj.get("reposted_status_id")
                        ),
                        links=[i["url"] for i in p["links"]],
                        parent=p.get("parent"),
                        quote_ids=[q["id"] for q in p.get("quotes", [])],
                        favorite_count=(obj.get("counts") or old).get("favorite_count"),
                        reply_count=(obj.get("counts") or old).get("reply_count"),
                        repost_count=(obj.get("counts") or old).get("retweet_count"),
                    )
                )
    if not rows:
        raise ValueError(
            "No readable timeline entries. Guest access or response format may be limited."
        )
    return rows, cursor


def summarize(rows):
    dates = [t for p in rows if (t := moment(p))]
    return dict(
        unique_posts=len({p["id"] for p in rows}),
        oldest_seen=min(dates).isoformat() if dates else None,
        newest_seen=max(dates).isoformat() if dates else None,
        out_of_order=any(a < b for a, b in zip(dates, dates[1:], strict=False)),
    )


def timeline(user, pages, report=None):
    if report is None:
        report = {}
    report.update(pages=[], stop="page_limit")
    uid = call("UserByScreenName", "NimuplG1OB7Fd2btCLdBOw", screen_name=user)["user"]["result"][
        "rest_id"
    ]
    args = dict(
        userId=uid, count=20, includePromotedContent=False, withVoice=True, withV2Timeline=True
    )
    cursors, seen = set(), set()
    for _ in range(pages):
        rows, cursor = parse_page(call("UserTweets", "QWF3SzpHmykQHsQMixG0cg", **args))
        own = [p for p in rows if p["author"].lower() == user.lower()]
        ids = {p["id"] for p in own}
        report["pages"].append(
            dict(
                read=len(own),
                new=len(ids - seen),
                duplicates=len(own) - len(ids - seen),
                has_cursor=bool(cursor),
            )
        )
        yield from own
        if not cursor:
            report["stop"] = "no_cursor"
            break
        if cursor in cursors:
            report["stop"] = "repeated_cursor"
            break
        if ids and not ids - seen:
            report["stop"] = "duplicate_page"
            break
        seen.update(ids)
        cursors.add(cursor)
        args["cursor"] = cursor


def saved(files):
    for file in files:
        payload = json.loads(Path(file).read_text(encoding="utf-8-sig"))
        if payload.get("error") or not isinstance(payload.get("posts"), list):
            raise ValueError(f"{file}: expected a successful posts array")
        if payload.get("errors"):
            print(
                f"Warning: {file} includes upstream errors. Local results may be partial.",
                file=sys.stderr,
            )
        yield from payload["posts"]


def arguments(argv):
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument("query", nargs="?", default="")
    a.add_argument("--user", default="", help="Comma-separated handles")
    source = a.add_mutually_exclusive_group()
    source.add_argument(
        "--jp",
        "--yahoo",
        action="store_true",
        help="Send search to Yahoo! JAPAN Realtime (one results page per query)",
    )
    source.add_argument(
        "--api", choices=["recent", "all"], help="Paid official X search, requires X_BEARER_TOKEN"
    )
    source.add_argument("--input", nargs="+", help="Read local JSON files only")
    a.add_argument(
        "--combine",
        action="store_true",
        help="Query Yahoo and guest timelines together for --user (literal filter)",
    )
    a.add_argument("--since", type=dt.date.fromisoformat)
    a.add_argument("--until", type=dt.date.fromisoformat, help="Exclusive day")
    a.add_argument(
        "--jst", action="store_true", help="Use JST for date boundaries and terminal display"
    )
    a.add_argument("--has-media", action="store_true")
    a.add_argument("--photos", action="store_true", help="Only posts with attached photos")
    a.add_argument("--pages", type=int, default=1, choices=range(1, 6))
    a.add_argument("--limit", type=int, default=20)
    a.add_argument("--json", action="store_true")
    o = a.parse_args(argv)
    o.query = o.query.strip()
    o.users = (
        list(dict.fromkeys(v.strip().removeprefix("@").lower() for v in o.user.split(",")))
        if o.user
        else []
    )
    if o.limit < 1 or (o.since and o.until and o.until <= o.since):
        a.error("Invalid limit or date range")
    if any(not re.fullmatch("[a-z0-9_]{1,15}", u) for u in o.users):
        a.error("Invalid handle")
    if o.combine and (not o.users or o.jp or o.api or o.input):
        a.error("--combine needs --user and cannot be used with another source")
    if o.api and (o.users or not o.query):
        a.error("--api requires a query. Use from: inside it instead of --user.")
    if o.jp and (o.pages != 1 or not (o.query or o.users)):
        a.error("--jp accepts one page and needs a keyword or --user")
    if not (o.jp or o.api or o.users or o.input):
        a.error("Choose --jp for Japanese keyword search, --user, --input or explicit paid --api")
    return o


def run(o):
    rows, reports, errors = [], [], []
    zone = JST if o.jst else UTC
    if o.api:
        import api_search

        posts = list(api_search.search(o))
        return dict(scope="X API " + o.api, posts=posts, errors=errors)
    if o.input:
        rows = [p for p in saved(o.input) if not o.users or p["author"].lower() in o.users]
        scope = "saved posts only"
        reports.append(summarize(rows))
    else:
        sources = ["guest", "yahoo_jp"] if o.combine else ["yahoo_jp" if o.jp else "guest"]
        scope = " + ".join(sources) + " (sampled public posts only)"
        for user in o.users or [""]:
            for source in sources:
                report = {"user": user or None, "source": source}
                batch = []
                try:
                    if source == "yahoo_jp":
                        import yahoo_search

                        batch, skipped = yahoo_search.search(o.query, user)
                        report.update(skipped=skipped, stop="single_page")
                        if skipped:
                            errors.append(
                                dict(source=source, user=user, message=f"Skipped {skipped} entries")
                            )
                    else:
                        batch.extend(timeline(user, o.pages, report))
                        if not batch:
                            raise ValueError("No readable posts by the requested author")
                except ERRORS as exc:
                    report["stop"] = "error"
                    errors.append(dict(source=source, user=user or None, message=str(exc)[:250]))
                report.update(summarize(batch))
                reports.append(report)
                rows.extend(batch)
    # Only pure --jp delegates all matching, including operators, to Yahoo.
    matches = list(
        select(
            rows,
            "" if o.jp else o.query,
            since=o.since and str(o.since),
            until=o.until and str(o.until),
            media=o.has_media,
            zone=zone,
            photos=o.photos,
        )
    )
    earliest = dt.datetime.min.replace(tzinfo=UTC)
    matches.sort(key=lambda p: moment(p) or earliest, reverse=True)
    return dict(
        scope=scope,
        date_zone="JST" if o.jst else "UTC",
        reports=reports,
        errors=errors,
        matched_before_limit=len(matches),
        posts=matches[: o.limit],
    )


def main(argv=None):
    o = arguments(argv)
    result = run(o)
    if o.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"{len(result['posts'])} shown ({result['scope']})")
        for r in result.get("reports", []):
            print(
                f"{r.get('source', 'local')} {r.get('user') or '-'}: {r['unique_posts']} unique, "
                f"{r['oldest_seen']} .. {r['newest_seen']} (UTC, sampled only)"
                + (" [not chronological]" if r["out_of_order"] else "")
                + (" [" + r["stop"] + "]" if "stop" in r else ""),
                file=sys.stderr,
            )
        for p in result["posts"]:
            t = moment(p)
            stamp = t.astimezone(JST if o.jst else UTC).isoformat() if t else "?"
            print(stamp, p.get("url", ""))
            print(p["text"])
    for err in result["errors"]:
        print(
            f"Warning ({err['source']} {err['user'] or 'search'}): {err['message']}",
            file=sys.stderr,
        )
    if result["errors"]:
        return 3 if result["posts"] or any(r["stop"] != "error" for r in result["reports"]) else 1
    return 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    try:
        sys.exit(main())
    except ERRORS as exc:
        sys.exit(f"Search failed: {exc}")
