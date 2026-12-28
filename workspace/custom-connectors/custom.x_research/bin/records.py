"""Normalize public X records for small, source-attributed LLM responses."""

import re
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit

import x_search as search
import x_thread as x


def slim(d):
    return {k: v for k, v in d.items() if v is not None and v != "" and v != [] and v != {}}


def link(value):
    if not isinstance(value, str) or len(value) > 2048:
        return None
    try:
        u = urlsplit(value)
        if u.scheme in ("http", "https") and u.hostname and not u.username and not u.password:
            return value
    except ValueError:
        pass
    return None


def target(value):
    if re.fullmatch(r"[0-9]{5,20}", value):
        return value
    parsed = urlsplit(value)
    if (
        parsed.scheme not in ("http", "https")
        or parsed.hostname
        not in {
            "x.com",
            "twitter.com",
            "www.x.com",
            "www.twitter.com",
            "mobile.twitter.com",
            "mobile.x.com",
            "m.x.com",
            "m.twitter.com",
            "fxtwitter.com",
            "vxtwitter.com",
        }
        or parsed.username is not None
        or parsed.password is not None
    ):
        raise ValueError("Expected public X status URL or numeric string ID")
    m = re.fullmatch(
        r"/(?:[A-Za-z0-9_]{1,15}|i/web)/status(?:es)?/([0-9]{5,20})(?:/(?:photo|video)/[0-9]+)?/?",
        parsed.path,
    )
    if not m:
        raise ValueError("Invalid status path")
    return m[1]


def status_url(author, tid):
    if not tid or not re.fullmatch("[0-9]{1,20}", str(tid)):
        return None
    handle = author if re.fullmatch("[a-zA-Z0-9_]{1,15}", author or "") else "i"
    return f"https://x.com/{handle}/status/{tid}"


def media_fields(items):
    out = []
    for m in items or []:
        kind = m.get("type") or "photo"
        if kind == "image":
            kind = "photo"
        size = m.get("original_info") or {}
        image = link(m.get("media_url_https") or m.get("url"))
        preview = link(m.get("preview_image_url"))
        out.append(
            slim(
                dict(
                    type=kind,
                    url=image if kind == "photo" else None,
                    preview=preview or (image if kind != "photo" else None),
                    width=size.get("width", m.get("width")),
                    height=size.get("height", m.get("height")),
                    alt=(m.get("ext_alt_text") or "")[:500],
                )
            )
        )
    return out


def normalize(p, source=None):
    raw_links = [l.get("url") if isinstance(l, dict) else l for l in p.get("links") or []]
    links = list(dict.fromkeys(v for v in raw_links if link(v)))
    quoted = list(p.get("quote_ids") or [])
    quoted.extend(q["id"] for q in p.get("quotes") or [] if q.get("id"))
    if (p.get("quoted") or {}).get("id"):
        quoted.append(p["quoted"]["id"])
    t = search.moment(p)
    return slim(
        dict(
            id=p["id"],
            author=p.get("author"),
            url=status_url(p.get("author"), p["id"]),
            created_at=t.isoformat() if t else None,
            text=p.get("text", ""),
            source=source or p.get("source"),
            parent=p.get("parent"),
            quoted_ids=list(dict.fromkeys(quoted)),
            quote_of=p.get("quote_of"),
            media=media_fields(p.get("media")),
            links=links[:15],
            likes=p.get("favorite_count"),
            replies=p.get("reply_count"),
            reposts=p.get("repost_count"),
            unavailable=p.get("unavailable"),
            article_title=p.get("article_title"),
        )
    )


def profile(user):
    data = search.call("UserByScreenName", "NimuplG1OB7Fd2btCLdBOw", screen_name=user)
    raw = data["user"]["result"]
    legacy = raw.get("legacy") or {}
    core = raw.get("core") or {}
    name = core.get("screen_name") or legacy.get("screen_name")
    if not name or name.lower() != user.lower():
        raise ValueError("Profile unavailable or account changed")
    bio = raw.get("profile_bio") or legacy
    metrics = raw.get("relationship_counts") or legacy
    site = (((legacy.get("entities") or {}).get("url") or {}).get("urls") or [{}])[0]
    return slim(
        dict(
            id=str(raw["rest_id"]),
            user=name,
            url="https://x.com/" + name,
            name=core.get("name") or legacy.get("name"),
            bio=(bio.get("description") or "")[:500],
            website=link(site.get("expanded_url")),
            followers=metrics.get("followers_count"),
            following=metrics.get("friends_count"),
            post_count=legacy.get("statuses_count"),
            media_count=legacy.get("media_count"),
            created_at=core.get("created_at") or legacy.get("created_at"),
            protected=legacy.get("protected"),
            source="x_profile",
        )
    )


def post(tid, article=True):
    data = x.gql("TweetResultByRestId", x.rid_variables(tid), tid)
    kind, p = x.parse_rid(data, tid)
    if kind != "tweet":
        raise x.Unavailable(p)
    if p.get("empty_body") or p["id"] != tid:
        raise ValueError("Empty or mismatched post")
    obj = data["data"]["tweet_result_by_rest_id"]["result"]
    obj = obj.get("tweet") or obj
    old = obj.get("legacy") or {}
    if not p.get("created_at") and old.get("created_at"):
        p["created_at"] = parsedate_to_datetime(old["created_at"]).isoformat()
    p["media"] = (
        obj.get("media_entities2")
        or (old.get("extended_entities") or {}).get("media")
        or p["media"]
    )
    counts = obj.get("counts") or old
    for key in ("favorite_count", "reply_count"):
        if p.get(key) is None:
            p[key] = counts.get(key)
    p["repost_count"] = counts.get("retweet_count")
    warning = None
    if article and p.get("is_article") and not p.get("full_text"):
        try:
            title, body = x.fetch_article(tid, tid)
            p["article_title"] = title or p["article_title"]
            p["full_text"] = body
        except x.GqlFailure:
            pass
        if not p.get("full_text"):
            warning = "article_body_unavailable"
    p["text"] = x.post_text(p)
    return normalize(p, "x_post"), warning


def thread(tid):
    t = x.build(tid)
    data = x.to_json(t)
    items = []
    for group in ("posts", "ancestors", "quoted", "replies"):
        for raw, shaped in zip(getattr(t, group), data[group], strict=True):
            shaped["media"] = raw.get("media")
            shaped["links"] = raw.get("links")
            shaped["quotes"] = raw.get("quotes")
            items.append(dict(normalize(shaped, "x_thread"), section=group))
    diag = data["diagnostics"]
    info = dict(
        start_id=tid,
        root_id=data["root_id"],
        chain_ok=diag["chain_ok"],
        start_included=diag["start_included"],
        excluded=data["excluded"],
        sections={k: len(data[k]) for k in ("posts", "ancestors", "quoted", "replies")},
    )
    return items, info, diag["incomplete"]
