import datetime as dt
import json
import os
from urllib.parse import urlencode
from urllib.request import Request, urlopen


def request(endpoint, params, token):
    url = "https://api.x.com/2/tweets/search/" + endpoint + "?" + urlencode(params)
    with urlopen(
        Request(url, headers={"Authorization": "Bearer " + token}), timeout=20
    ) as response:
        return json.load(response)


def search(o):
    token = os.getenv("X_BEARER_TOKEN")
    if not token:
        raise ValueError("Set X_BEARER_TOKEN for official search")
    if o.api not in ("recent", "all"):
        raise ValueError("Unsupported endpoint")
    query = o.query
    if getattr(o, "photos", False):
        query = f"({query}) has:images"
    elif o.has_media:
        query = f"({query}) has:media"
    params = {
        "query": query,
        "tweet.fields": "created_at,author_id,attachments",
        "expansions": "author_id,attachments.media_keys",
        "media.fields": "type,url,preview_image_url",
    }
    for date, key in [(o.since, "start_time"), (o.until, "end_time")]:
        if date:
            zone = (
                dt.timezone(dt.timedelta(hours=9)) if getattr(o, "jst", False) else dt.timezone.utc
            )
            boundary = dt.datetime.combine(date, dt.time.min, zone)
            params[key] = boundary.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    seen, tokens = set(), set()
    for _ in range(o.pages):
        params["max_results"] = max(10, min(100, o.limit - len(seen)))
        result = request(o.api, params, token)
        if result.get("errors") or "meta" not in result:
            raise ValueError("Incomplete X API response: " + str(result.get("errors"))[:240])
        includes = result.get("includes", {})
        users = {u["id"]: u["username"] for u in includes.get("users", [])}
        media = {m["media_key"]: m for m in includes.get("media", [])}
        for row in result.get("data", []):
            tid = row["id"]
            if tid in seen:
                continue
            seen.add(tid)
            name = users.get(row["author_id"], "")
            keys = row.get("attachments", {}).get("media_keys", [])
            yield dict(
                id=tid,
                author=name,
                text=row["text"],
                created_at=row.get("created_at"),
                url=f"https://x.com/{name or 'i'}/status/{tid}",
                media=[media.get(k, {"media_key": k}) for k in keys],
            )
            if len(seen) >= o.limit:
                return
        nxt = result["meta"].get("next_token")
        if not nxt or nxt in tokens:
            break
        tokens.add(nxt)
        params["next_token"] = nxt
