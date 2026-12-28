"""Bounded, resumable scans of guest-visible timeline entries."""

import datetime as dt
import os
import time
from collections import Counter

import api_search
import records
import samples
import x_search as s


def classify(p):
    if p.get("repost"):
        return "repost"
    if p.get("parent"):
        return "reply"
    if p.get("quote_ids"):
        return "quote"
    return "original"


def official_page(data, state, zone):
    params = {
        "query": "from:" + data["user"],
        "max_results": 100,
        "tweet.fields": "created_at,author_id,referenced_tweets,public_metrics,attachments,entities",
        "expansions": "author_id,attachments.media_keys",
        "media.fields": "type,url,preview_image_url",
    }
    for key, field in (("since", "start_time"), ("until", "end_time")):
        date = dt.datetime.fromisoformat(data[key]).replace(tzinfo=zone)
        params[field] = date.astimezone(s.UTC).isoformat().replace("+00:00", "Z")
    if state["cursors"]:
        params["next_token"] = state["cursors"][-1]
    response = api_search.request(data["source"], params, os.environ["X_BEARER_TOKEN"])
    entries = response.get("data", [])
    meta = response["meta"]
    if response.get("errors") or meta.get("result_count") != len(entries):
        raise ValueError("Incomplete API response")
    includes = response.get("includes", {})
    names = {u["id"]: u["username"].lower() for u in includes.get("users", [])}
    media = {m["media_key"]: m for m in includes.get("media", [])}
    rows = []
    for entry in entries:
        author = names[entry["author_id"]]
        if author != data["user"]:
            raise ValueError("Unexpected author")
        metrics = entry.get("public_metrics", {})
        refs = {r["type"]: r["id"] for r in entry.get("referenced_tweets", [])}
        rows.append(
            dict(
                id=entry["id"],
                author=author,
                text=entry["text"],
                created_at=entry["created_at"],
                favorite_count=metrics.get("like_count"),
                reply_count=metrics.get("reply_count"),
                repost_count=metrics.get("retweet_count"),
                source=data["source"],
                links=[u.get("expanded_url") for u in entry.get("entities", {}).get("urls", [])],
                media=[
                    media[k]
                    for k in entry.get("attachments", {}).get("media_keys", [])
                    if k in media
                ],
                parent=refs.get("replied_to"),
                repost="retweeted" in refs,
                quote_ids=[refs["quoted"]] if "quoted" in refs else [],
            )
        )
    return rows, meta.get("next_token")


def run(a):
    source = a.get("source", "guest")
    official = source != "guest"
    budget = a.get("pages", 1 if official else 10)
    if official and (os.getenv("MUSE_X_ALLOW_API") != "1" or not os.getenv("X_BEARER_TOKEN")):
        raise ValueError("Official search requires MUSE_X_ALLOW_API=1 and X_BEARER_TOKEN")
    if "resume" in a:
        data = samples.load(a["resume"])
        if data.get("kind") != "period" or not data.get("_checkpoint"):
            raise ValueError("Not a resumable period snapshot")
        if data["source"] != source:
            raise ValueError("Resume with the same source")
        state = data.pop("_checkpoint")
    else:
        data = dict(
            kind="period",
            source=source,
            scope="api_search_results_only" if official else "guest_visible_timeline_only",
            user=a["user"].lstrip("@").lower(),
            since=a["since"],
            until=a["until"],
            zone=a.get("zone", "JST"),
            rows=[],
            errors=[],
            pages_read=0,
            started_at=dt.datetime.now(s.UTC).isoformat(),
        )
        state = dict(cursors=[], seen=[], warnings=[], last=None)
    zone = s.JST if data["zone"] == "JST" else s.UTC
    user = data["user"]
    seen = set(state["seen"])
    warnings = set(state["warnings"])
    if (
        data["until"]
        > dt.datetime.fromisoformat(data["started_at"]).astimezone(zone).date().isoformat()
    ):
        warnings.add("interval_still_open")
    stop = "page_budget"
    for i in range(budget):
        if i:
            time.sleep(1)
        try:
            if official:
                rows, cursor = official_page(data, state, zone)
            else:
                if "uid" not in state:
                    state["uid"] = s.call(
                        "UserByScreenName", "NimuplG1OB7Fd2btCLdBOw", screen_name=user
                    )["user"]["result"]["rest_id"]
                params = dict(
                    userId=state["uid"],
                    count=20,
                    includePromotedContent=False,
                    withVoice=True,
                    withV2Timeline=True,
                )
                if state["cursors"]:
                    params["cursor"] = state["cursors"][-1]
                rows, cursor = s.parse_page(
                    s.call("UserTweets", "QWF3SzpHmykQHsQMixG0cg", **params), warnings
                )
            batch = []
            for p in rows:
                if not p.get("author"):
                    warnings.add("unknown_author")
                if (p.get("author") or "").lower() != user:
                    continue
                stamp = s.moment(p)
                if not stamp:
                    warnings.add("missing_timestamp")
                    continue
                row = records.normalize(p)
                row["post_type"] = classify(p)
                batch.append((row, stamp, p.get("pinned")))
        except s.ERRORS as exc:
            stop = (
                "rate_limited"
                if "HTTP 429" in str(exc) or getattr(exc, "code", None) == 429
                else "source_error"
            )
            break
        data["pages_read"] += 1
        days = []
        for row, stamp, pinned in batch:
            if row["id"] in seen:
                continue
            seen.add(row["id"])
            day = stamp.astimezone(zone).date().isoformat()
            if not pinned and not official:
                if state["last"] and stamp > dt.datetime.fromisoformat(state["last"]):
                    warnings.add("non_chronological")
                state["last"] = stamp.isoformat()
                days.append(day)
            if data["since"] <= day < data["until"]:
                data["rows"].append(row)
        if len(days) >= 2 and max(days) < data["since"] and "non_chronological" not in warnings:
            stop = "past_since"
            break
        if official and not cursor:
            stop = "api_exhausted"
            break
        if not cursor or cursor in state["cursors"]:
            stop = "no_cursor" if not cursor else "repeated_cursor"
            break
        state["cursors"].append(cursor)
        if len(seen) >= 4900 or data["pages_read"] >= 250:
            stop = "scan_limit"
            break
    state.update(seen=sorted(seen), warnings=sorted(warnings))
    complete = stop in ("past_since", "api_exhausted") and not warnings
    data.update(
        complete=complete,
        stop_reason=stop,
        warnings=sorted(warnings),
        captured_at=dt.datetime.now(s.UTC).isoformat(timespec="seconds"),
        errors=[] if complete else [dict(code="partial_timeline", reason=stop)],
    )
    if stop in ("page_budget", "source_error", "rate_limited"):
        data["_checkpoint"] = state
    result = {k: v for k, v in data.items() if k not in ("_checkpoint", "rows")}
    rows = data["rows"]
    daily = Counter(s.moment(p).astimezone(zone).date().isoformat() for p in rows)
    result.update(
        status="ok" if complete else "partial",
        matched=len(rows),
        by_type=dict(Counter(p["post_type"] for p in rows)),
        daily=dict(sorted(daily.items())[:90]),
        daily_truncated=len(daily) > 90,
        metrics={
            k: dict(
                total=sum(p.get(k) or 0 for p in rows),
                known=sum(p.get(k) is not None for p in rows),
            )
            for k in ("likes", "replies", "reposts")
        },
    )
    try:
        token = samples.store(data)
    except (ValueError, OSError):
        result.update(status="partial", snapshot_error="storage_limit_or_io")
        return result
    result.update(snapshot=token, ttl_seconds=samples.TTL)
    if "_checkpoint" in data:
        key = "next_call" if stop == "page_budget" else "retry_later"
        result[key] = dict(op="collect", resume=token, source=source, pages=budget)
    return result
