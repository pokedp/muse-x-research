"""One UTF-8 JSON object on stdin, one bounded JSON result on stdout."""

import datetime as dt
import json
import re
import sys
from collections import Counter
from urllib.parse import urlsplit

import contract
import period
import records as rec
import review
import samples
import x_search as s
import x_thread as x
import yahoo_search as jp

VERSION = "6.0.0"
MAX_REQUEST = 32768
MAX_OUTPUT = 26000


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def issue(exc, **extra):
    if isinstance(exc, (x.GqlFailure, x.Unavailable)):
        kind = exc.failure.get("kind", "unavailable")
        note = exc.failure.get("detail") or "X did not return a readable result"
    elif isinstance(exc, FileNotFoundError):
        kind, note = "snapshot_unavailable", "Sample expired or absent"
    elif isinstance(exc, OSError):
        kind, note = "io_error", type(exc).__name__ + " " + str(getattr(exc, "code", ""))
    elif isinstance(exc, (KeyError, TypeError, AttributeError, IndexError, OverflowError)):
        kind, note = "unexpected_response", "Response missing expected fields"
    elif isinstance(exc, ValueError):
        kind, note = "invalid_data", str(exc)
    else:
        kind, note = "internal_error", type(exc).__name__
    return dict(code=kind, message=str(note)[:180], **extra)


def collect(a):
    rows, reports, errors = {}, [], []
    sources = ["guest", "jp"] if a["source"] == "combined" else [a["source"]]
    query = a.get("query", "").strip()
    for user in a.get("users", [""]):
        for source in sources:
            report = rec.slim(dict(source=source, user=user))
            batch = []
            try:
                if source == "jp":
                    batch.extend(
                        jp.pages(
                            query,
                            user,
                            a.get("pages", 1),
                            report,
                            a.get("media") in ("photo", "video", "any"),
                        )
                    )
                    if report.get("skipped"):
                        errors.append(
                            dict(
                                code="skipped_entries",
                                user=user,
                                source=source,
                                count=report["skipped"],
                            )
                        )
                else:
                    batch.extend(s.timeline(user, a.get("pages", 1), report))
                    if not batch:
                        raise ValueError("No readable posts by requested author")
            except Exception as e:
                report["stop"] = "error"
                errors.append(issue(e, user=user, source=source))
            clean = []
            for p in batch:
                try:
                    item = rec.normalize(p)
                    clean.append(item)
                    if (
                        query
                        and a["source"] != "jp"
                        and s.fold(query) not in s.fold(item.get("text", ""))
                    ):
                        continue
                    key = item["id"]
                    if key in rows:
                        old = rows[key]
                        if item["source"] != old["source"]:
                            old["also_seen"] = item["source"]
                        for k in ("media", "links", "quoted_ids", "replies", "likes", "reposts"):
                            if k not in old and k in item:
                                old[k] = item[k]
                    else:
                        rows[key] = item
                except Exception as e:
                    errors.append(issue(e, user=user, source=source))
            report.update(s.summarize(clean))
            reports.append(report)
            if report.get("stop") == "duplicate_page" or report.get("stop") == "repeated_cursor":
                errors.append(dict(code=report["stop"], source=source, user=user))
    if not rows and all(r.get("stop") == "error" for r in reports):
        return dict(errors=errors, reports=reports, failed=True, rows=[])
    return dict(
        rows=list(rows.values()),
        reports=reports,
        errors=errors,
        kind="search",
        scope="sample_only",
        captured_at=dt.datetime.now(s.UTC).isoformat(timespec="seconds"),
    )


def zone(a):
    return s.UTC if a.get("zone") == "UTC" else s.JST


def domains(p):
    return {urlsplit(v).hostname.lower() for v in p.get("links", []) if rec.link(v)}


def types(p):
    return {m["type"] for m in p.get("media", [])}


def day(p, a):
    t = s.moment(p)
    return t.astimezone(zone(a)).date().isoformat() if t else None


def match(p, a):
    if a.get("users") and (p.get("author") or "").lower() not in a["users"]:
        return False
    if a.get("section") and p.get("section") != a["section"]:
        return False
    if a.get("since") or a.get("until"):
        d = day(p, a)
        if not d or d < a.get("since", "") or (a.get("until") and d >= a["until"]):
            return False
    text = s.fold(p.get("text", ""))
    if a.get("any_of") and not any(s.fold(term) in text for term in a["any_of"]):
        return False
    if "has_links" in a and bool(p.get("links")) != a["has_links"]:
        return False
    if not all(s.fold(term) in text for term in a.get("contains", [])):
        return False
    if any(s.fold(term) in text for term in a.get("exclude", [])):
        return False
    if "min_likes" in a and p.get("likes", -1) < a["min_likes"]:
        return False
    if a.get("domain"):
        host = a["domain"].lower()
        if not any(h == host or h.endswith("." + host) for h in domains(p)):
            return False
    media = a.get("media")
    if media == "any":
        return bool(types(p))
    if media == "none":
        return not types(p)
    return not media or media in types(p)


def group_rows(rows, a):
    key = a["group"]
    labels = Counter()
    missing = 0
    for p in rows:
        if key == "hashtag":
            tags = set(re.findall(r"(?<!\w)#([\wー]{1,100})", s.fold(p.get("text", ""))))
        elif key == "domain":
            tags = domains(p)
        elif key == "media":
            tags = types(p) or {"no_media_recorded"}
        elif key == "day":
            tags = {day(p, a)}
        else:
            tags = {p.get(key)}
        tags.discard(None)
        if not tags:
            missing += 1
        labels.update(sorted(tags))
    return dict(
        group=key,
        missing=missing,
        group_count=len(labels),
        groups=[dict(value=v, posts=n) for v, n in labels.most_common(a.get("limit", 10))],
    )


def view(p, a):
    n = a.get("chars", 220)
    text = p.get("text", "")
    keys = [
        "id",
        "author",
        "url",
        "created_at",
        "section",
        "post_type",
        "parent",
        "quoted_ids",
        "quote_of",
        "source",
        "also_seen",
        "unavailable",
        "likes",
    ]
    if a.get("detail") == "metrics":
        keys += ["replies", "reposts"]
    out = {k: p[k] for k in keys if k in p}
    out["text"] = text[:n]
    if len(text) > n:
        out["truncated"] = True
    if p.get("media"):
        out["media_counts"] = dict(Counter(i["type"] for i in p["media"]))
        if a.get("detail") == "media":
            out["media"] = p["media"][:4]
    if p.get("links"):
        out["link_count"] = len(p["links"])
        if a.get("detail") == "links":
            out["links"] = p["links"][:6]
    return out


def present(payload, a, op):
    if payload.get("failed"):
        return dict(status="error", reports=payload["reports"], errors=payload["errors"][:8])
    if a.get("section") and payload["kind"] != "thread":
        raise ValueError("section is only available for thread samples")
    rows = [p for p in payload["rows"] if match(p, a)]
    sort = a.get("sort", "original" if payload["kind"] == "thread" or op != "search" else "latest")
    if sort in ("likes", "replies"):
        rows.sort(key=lambda p: p.get(sort, -1), reverse=True)
    if sort in ("latest", "oldest"):
        default = dt.datetime.min if sort == "latest" else dt.datetime.max
        rows.sort(
            key=lambda p: s.moment(p) or default.replace(tzinfo=s.UTC), reverse=sort == "latest"
        )
    summary = {k: v for k, v in payload.items() if k not in ("rows", "errors", "_checkpoint")}
    errors = list(payload["errors"])
    summary.update(matched=len(rows), zone=a.get("zone", payload.get("zone", "JST")))
    if not rows:
        if payload["rows"]:
            summary["empty_reason"] = "no_match_after_filters"
        elif any(r.get("unique_posts") for r in payload.get("reports", [])):
            summary["empty_reason"] = "no_keyword_match_in_sample"
        elif errors:
            summary["empty_reason"] = "inconclusive_source_error"
        else:
            summary["empty_reason"] = "no_results_in_sample"
    if a.get("save") and rows:
        try:
            summary["snapshot"] = samples.store(
                dict({k: v for k, v in payload.items() if k != "_checkpoint"}, rows=rows)
            )
            summary["ttl_seconds"] = samples.TTL
        except Exception as e:
            errors.append(issue(e, action="save"))
    elif "snapshot" in a:
        summary["snapshot"] = a["snapshot"]
    if errors:
        summary.update(status="partial", errors=errors[:8])
    if op == "links":
        summary.update(review.link_index(rows, a))
        if "next_offset" in summary:
            summary["next_call"] = dict(a, op=op, offset=summary["next_offset"])
        return summary
    if op == "stats":
        summary.update(group_rows(rows, a))
        return summary
    off = a.get("offset", 0)
    out = []
    for p in rows[off : off + a.get("limit", 6)]:
        v = view(p, a)
        if len(encode(out + [v])) > 17000:
            if out:
                break
            v = view(p, dict(a, detail="compact"))
            v["detail_omitted"] = True
        out.append(v)
    summary.update(items=out, offset=off, shown=len(out))
    if off + len(out) < len(rows):
        summary["next_offset"] = off + len(out)
        if summary.get("snapshot"):
            # Already saved in display order. Preserve only additional filters on refine.
            keep = (
                a.copy()
                if op == "refine"
                else {k: a[k] for k in ("chars", "detail", "limit") if k in a}
            )
            summary["next_call"] = dict(
                keep, op="refine", snapshot=summary["snapshot"], offset=off + len(out)
            )
    return summary


def dispatch(op, a):
    if op == "collect":
        return period.run(a)
    if op in ("refine", "stats", "links"):
        payload = samples.load(a["snapshot"])
        if payload.get("kind") == "period":
            a.setdefault("zone", payload["zone"])
        return present(payload, a, op)
    if op == "verify":
        return review.verify(a, issue)
    if op == "diagnose":
        return review.diagnose(a, issue)
    if op == "compare":
        d = review.compare(a, view)
        if d["next_offset"] is not None:
            d["next_call"] = dict(a, op=op, offset=d["next_offset"])
        return d
    if op == "profile":
        items, errors = [], []
        for user in a["users"]:
            try:
                items.append(rec.profile(user))
            except Exception as e:
                errors.append(issue(e, user=user))
        return dict(
            items=items,
            errors=errors,
            status="ok" if not errors else "partial" if items else "error",
        )
    if op == "search":
        return present(collect(a), a, op)
    tid = rec.target(a["target"])
    if op == "thread":
        rows, info, notes = rec.thread(tid)
        errors = [dict(code="incomplete", message=note[:200]) for note in notes]
        if not info["chain_ok"] or not info["start_included"]:
            errors.append(dict(code="broken_chain"))
        payload = dict(
            kind="thread",
            scope="visible_replies_only",
            rows=rows,
            thread=info,
            errors=errors,
            captured_at=dt.datetime.now(s.UTC).isoformat(timespec="seconds"),
        )
        return present(payload, a, op)
    p, warning = rec.post(tid, article=op == "post")
    result = dict(item=p)
    if op == "media":
        result["item"] = {
            k: p[k] for k in ("id", "author", "created_at", "url", "source") if k in p
        }
        result["item"]["media"] = p.get("media", [])
        return result
    if warning:
        result.update(status="partial", errors=[dict(code=warning)])
    body = p.pop("text", "")
    start = a.get("start", 0)
    if start > len(body):
        raise ValueError("start exceeds text length")
    p["text"] = body[start : start + a.get("chars", 3000)]
    p["text_length"] = len(body)
    if start + len(p["text"]) < len(body):
        result["next_start"] = start + len(p["text"])
        result["next_call"] = dict(a, op="post", start=result["next_start"])
    return result


def execute(request):
    base = {"version": VERSION, "status": "ok"}
    if not isinstance(request, dict) or not isinstance(request.get("op"), str):
        return dict(
            base,
            status="error",
            errors=[dict(code="invalid_request", message="Expected object with op")],
        )
    args = request.copy()
    op = args.pop("op")
    base["op"] = op[:32]
    try:
        if op == "schema":
            if not args:
                return dict(
                    base, operations={k: v["description"] for k, v in contract.schemas.items()}
                )
            if set(args) == {"name"} and args["name"] in contract.schemas:
                return dict(base, schema=contract.schemas[args["name"]])
            raise ValueError("Specify a valid operation name")
        if op not in contract.schemas:
            raise ValueError('Unknown op. Use {"op":"schema"}')
        contract.validate(op, args)
        for target in args.get("targets", []):
            rec.target(target)
        if "target" in args:
            rec.target(args["target"])
    except (ValueError, TypeError) as e:
        return dict(
            base, status="error", errors=[dict(code="invalid_request", message=str(e)[:200])]
        )
    try:
        result = {**base, **dispatch(op, args)}
        if len(encode(result)) > MAX_OUTPUT:
            if op == "post":
                result["item"].pop("media", None)
                result["item"].pop("links", None)
                result["attachments_omitted"] = True
            if len(encode(result)) > MAX_OUTPUT:
                return dict(
                    base,
                    status="error",
                    errors=[dict(code="too_large", message="Reduce limit, users or detail")],
                )
        return result
    except Exception as e:
        return dict(base, status="error", errors=[issue(e)])


def main():
    try:
        raw = sys.stdin.buffer.read(MAX_REQUEST + 1)
        if len(raw) > MAX_REQUEST:
            raise ValueError()
        request = json.loads(raw.decode("utf-8-sig"))
    except (ValueError, RecursionError):
        request = None
    result = execute(request)
    sys.stdout.buffer.write((encode(result) + "\n").encode("utf8", "backslashreplace"))
    return {"ok": 0, "partial": 3, "error": 1}[result["status"]]


if __name__ == "__main__":
    sys.exit(main())
