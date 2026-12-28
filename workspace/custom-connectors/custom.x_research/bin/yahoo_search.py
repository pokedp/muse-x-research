"""On-demand search of Yahoo! JAPAN's public Realtime results."""

import datetime as dt
import json
import re
from html.parser import HTMLParser
from urllib.parse import urlencode
from urllib.request import urlopen

BASE = "https://search.yahoo.co.jp/realtime/search"
MAX_PAGE = 5 * 1024 * 1024


class Payload(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.inside = False
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag == "script":
            self.inside = dict(attrs).get("id") == "__NEXT_DATA__"

    def handle_endtag(self, tag):
        if tag == "script":
            self.inside = False

    def handle_data(self, data):
        if self.inside:
            self.parts.append(data)


def clean(value):
    return (value or "").replace("\tSTART\t", "").replace("\tEND\t", "")


def post(entry, *, nested=False):
    tid = str(entry.get("id") or "")
    author = entry.get("screenName") or ""
    if not re.fullmatch("[0-9]{1,20}", tid) or not re.fullmatch("[A-Za-z0-9_]{1,15}", author):
        raise ValueError("Invalid Yahoo post identifier")
    body = entry.get("displayTextBody") or entry.get("displayText")
    if not isinstance(body, str) and not entry.get("media"):
        raise ValueError("Missing display text")
    timestamp = dt.datetime.fromtimestamp(int(entry["createdAt"]), dt.timezone.utc)
    media = []
    for m in entry.get("media") or []:
        item = m.get("item") or {}
        kind = m.get("type") or "unknown"
        media.append(
            dict(
                type="photo" if kind == "image" else kind,
                preview_image_url=item.get("thumbnailImageUrl") or item.get("mediaUrl"),
                display_url=item.get("displayUrl"),
            )
        )
    p = dict(
        id=tid,
        author=author,
        created_at=timestamp.isoformat(),
        text=clean(body),
        url=f"https://x.com/{author}/status/{tid}",
        media=media,
        source="yahoo_jp",
        links=[link["expandedUrl"] for link in entry.get("urls") or [] if link.get("expandedUrl")],
    )
    for src, dst in [
        ("likesCount", "favorite_count"),
        ("replyCount", "reply_count"),
        ("rtCount", "repost_count"),
    ]:
        if str(entry.get(src, "")).isdigit():
            p[dst] = int(entry[src])
    if not nested and entry.get("quotedTweet"):
        try:
            p["quoted"] = post(entry["quotedTweet"], nested=True)
        except (ValueError, KeyError, TypeError, OSError, OverflowError, AttributeError):
            p["quoted_unavailable"] = True
    return p


def page_data(html, expected=None):
    parser = Payload()
    parser.feed(html)
    parser.close()
    if not parser.parts:
        raise ValueError("Yahoo results unavailable: missing embedded search data")
    props = json.loads("".join(parser.parts))["props"]["pageProps"]
    if expected is not None and props["query"]["p"] != expected:
        raise ValueError("Yahoo returned a different query")
    return props["pageData"]


def parse_page(html, expected=None):
    return extract(page_data(html, expected))


def extract(data):
    error = (data.get("searchError") or {}).get("errorType")
    timeline = data["timeline"]
    entries = timeline["entry"]
    if not isinstance(entries, list):
        raise ValueError("Unexpected Yahoo timeline format")
    if error == "zeromatch" and not entries and timeline["head"]["totalResultsReturned"] == 0:
        return [], 0
    if error:
        raise ValueError(f"Yahoo search error: {error}")
    best = data.get("bestTweet")
    if best and best.get("id"):
        entries = entries + [best]
    posts, skipped = {}, 0
    for entry in entries:
        try:
            p = post(entry)
        except (ValueError, KeyError, TypeError, OSError, OverflowError, AttributeError):
            skipped += 1
            continue
        posts.setdefault(p["id"], p)
    if not posts:
        raise ValueError("No readable Yahoo posts and no confirmed zero-match response")
    return list(posts.values()), skipped


def fetch(url, params):
    with urlopen(url + "?" + urlencode(params), timeout=20) as response:
        raw = response.read(MAX_PAGE + 1)
    if len(raw) > MAX_PAGE:
        raise ValueError("Yahoo response exceeds size limit")
    return raw.decode("utf-8")


def author_check(rows, user):
    if not user:
        return rows, 0
    filtered = [p for p in rows if p["author"].casefold() == user.casefold()]
    if rows and not filtered:
        raise ValueError("Yahoo returned only unrelated authors")
    return filtered, len(rows) - len(filtered)


def search(query, user=""):
    term = (f"id:{user} " + query if user else query).strip()
    rows, skipped = parse_page(fetch(BASE, {"p": term}), term)
    filtered, other = author_check(rows, user)
    return filtered, skipped + other


def pages(query, user, count, report, media_tab=False):
    """Follow the public 'more' cursor only. Never use a host supplied by a response."""
    term = (f"id:{user} " + query if user else query).strip()
    params = {"p": term}
    if media_tab:
        params["mtype"] = "image"
    data = page_data(fetch(BASE, params), term)
    settings = data.get("timelineSettings") or {}
    pagination = data.get("pagination") or {}
    cursor = settings.get("oldestTweetId")
    report.update(pages=[], stop="page_limit", skipped=0, tab="media" if media_tab else "all")
    seen, cursors = set(), set()
    for index in range(count):
        if index:
            if (
                not re.fullmatch("[0-9]{1,20}", str(cursor or ""))
                or pagination.get("path") != "/pagination"
                or settings.get("useOffsetTimeline")
            ):
                report["stop"] = "no_usable_cursor"
                break
            if cursor in cursors:
                report["stop"] = "repeated_cursor"
                break
            cursors.add(cursor)
            more = dict(params, b=index, oldestTweetId=cursor, rkf=3)
            data = json.loads(fetch("https://search.yahoo.co.jp/realtime/api/v1/pagination", more))
            t = data["timeline"]
            if (
                t.get("entry") == []
                and t["head"]["totalResultsReturned"] == 0
                and not (data.get("searchError") or {}).get("errorType")
            ):
                report["stop"] = "empty_page"
                break
            cursor = t["entry"][-1]["id"] if t["entry"] else None
        rows, skip = extract(data)
        own, ignored = author_check(rows, user)
        report["skipped"] += skip + ignored
        fresh = [p for p in own if p["id"] not in seen]
        report["pages"].append(
            dict(read=len(own), new=len(fresh), duplicates=len(own) - len(fresh))
        )
        if not fresh:
            report["stop"] = "zero_match" if not rows else "duplicate_page"
            break
        seen.update(p["id"] for p in fresh)
        yield from fresh
        if not cursor:
            report["stop"] = "no_cursor"
            break
