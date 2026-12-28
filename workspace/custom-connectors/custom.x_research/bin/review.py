"""Read-only evidence checks and offline views over saved samples."""

import datetime as dt
import sys
from collections import defaultdict
from pathlib import Path
from urllib.parse import urlsplit

import contract
import records as rec
import samples
import x_search as s
import yahoo_search as jp


def same_time(first, second):
    if not first.get("created_at") or not second.get("created_at"):
        return None
    return s.moment(first).replace(microsecond=0) == s.moment(second).replace(microsecond=0)


def handle_of(value):
    if value.isdigit():
        return None
    name = urlsplit(value).path.split("/")[1]
    return None if name.lower() == "i" else name


def excerpt(text, phrase, chars):
    # Use indices of the original string: Unicode casefold/NFKC can change length.
    if not phrase:
        return 0, text[:chars]
    pos = text.find(phrase)
    if pos < 0:
        return 0, text[:chars]
    start = max(0, pos - max(0, chars - len(phrase)) // 2)
    return start, text[start : start + chars]


def verify(a, issue):
    refs = {}
    errors = []
    if "snapshot" in a:
        sample = samples.load(a["snapshot"])
        refs = {p["id"]: p for p in sample["rows"]}
        if sample.get("errors"):
            errors.append(dict(code="partial_source_sample"))
    targets = a.get("targets")
    if not targets:
        start = a.get("offset", 0)
        targets = list(refs)[start : start + a.get("limit", 3)]
    chosen = {}
    for value in targets:
        tid = rec.target(value)
        if "snapshot" in a and tid not in refs:
            raise ValueError("Target not present in this snapshot")
        chosen.setdefault(tid, set())
        name = handle_of(value)
        if name:
            chosen[tid].add(name.lower())
    if not chosen:
        raise ValueError("No candidates at this offset")
    term = a.get("phrase")
    items = []
    for tid, handles in chosen.items():
        ref = refs.get(tid, {})
        if ref.get("author") and ref["author"] != "?":
            handles.add(ref["author"].lower())
        try:
            p, warning = rec.post(tid, article=True)
            if p["id"] != tid:
                raise ValueError("Returned ID does not match the request")
        except Exception as exc:
            errors.append(issue(exc, id=tid))
            continue
        cmp = {}
        if handles:
            cmp["author"] = (
                "unknown"
                if not p.get("author")
                else "match"
                if handles == {p["author"].lower()}
                else "mismatch"
            )
            if cmp["author"] != "match":
                cmp["expected_handles"] = sorted(handles)
        if ref:
            equal = same_time(ref, p)
            cmp["time"] = "unknown" if equal is None else "match" if equal else "mismatch"
        if any(cmp.get(k) in ("mismatch", "unknown") for k in ("author", "time")):
            errors.append(dict(code="identity_check_inconclusive", id=tid))
        if warning:
            errors.append(dict(code=warning, id=tid))
        body = p.get("text", "")
        if term:
            cmp["literal_phrase"] = (
                "found" if term in body else ("unknown" if warning or not body else "not_found")
            )
        start, quote = excerpt(body, term, a.get("chars", 320))
        row = {
            k: p[k]
            for k in (
                "id",
                "author",
                "url",
                "created_at",
                "likes",
                "replies",
                "reposts",
                "quoted_ids",
                "article_title",
            )
            if k in p
        }
        row.update(
            checks=cmp,
            excerpt=quote,
            excerpt_start=start,
            text_length=len(body),
            media_count=len(p.get("media", [])),
            link_count=len(p.get("links", [])),
        )
        if a.get("detail") == "links":
            row["links"] = [v for v in p.get("links", []) if len(v) <= 600][:3]
        if a.get("detail") == "media":
            row["media"] = [
                {
                    k: v
                    for k, v in m.items()
                    if k in ("url", "type", "height", "width") and len(str(v)) <= 450
                }
                for m in p.get("media", [])[:4]
            ]
        items.append(row)
    return dict(
        status="error" if not items else "partial" if errors else "ok",
        scope="public_post_lookup_only",
        requested=len(chosen),
        retrieved=len(items),
        checked_at=dt.datetime.now(s.UTC).isoformat(timespec="seconds"),
        items=items,
        errors=errors,
    )


def link_index(rows, a):
    refs = defaultdict(dict)
    internal = {"twitter.com", "x.com", "t.co", "twimg.com"}
    for p in rows:
        for link in p.get("links", []):
            if not rec.link(link):
                continue
            domain = urlsplit(link).hostname.lower()
            if not a.get("include_x") and any(
                domain == suf or domain.endswith("." + suf) for suf in internal
            ):
                continue
            if a.get("domain"):
                host = a["domain"].lower()
                if domain != host and not domain.endswith("." + host):
                    continue
            refs[link][p["id"]] = p.get("url") or rec.status_url(None, p["id"])
    start = a.get("offset", 0)
    keys = sorted(refs, key=lambda key: -len(refs[key]))
    items = []
    budget = 15000
    for k in keys[start : start + a.get("limit", 6)]:
        if budget < len(k) + 400:
            break
        items.append(dict(url=k, posts=len(refs[k]), cited_by=list(refs[k].values())[:3]))
        budget -= len(k) + 400
    return rec.slim(
        dict(
            unique_links=len(keys),
            offset=start,
            shown=len(items),
            next_offset=start + len(items) if start + len(items) < len(keys) else None,
            fetched_destinations=False,
        )
    ) | {"items": items}


def compare(a, view):
    left, right = (samples.load(a[k]) for k in ("left", "right"))
    if left.get("kind") != right.get("kind"):
        raise ValueError("Compare snapshots of the same kind")
    before, after = ({p["id"]: p for p in side["rows"]} for side in (left, right))
    groups = {
        "right_only": after.keys() - before.keys(),
        "left_only": before.keys() - after.keys(),
        "shared": before.keys() & after.keys(),
    }
    which = a.get("show", "right_only")
    index = before if which == "left_only" else after
    ordered = [tid for tid in index if tid in groups[which]]
    items = []
    start = a.get("offset", 0)
    for tid in ordered[start : start + a.get("limit", 6)]:
        item = view(index[tid], {"chars": 200})
        if which == "shared":
            delta = {
                k: after[tid][k] - before[tid][k]
                for k in ("likes", "replies", "reposts")
                if type(after[tid].get(k)) is int and type(before[tid].get(k)) is int
            }
            item.update(right_minus_left=delta, left_source=before[tid].get("source"))
        items.append(item)
    errors = [
        dict(code="partial_source_sample", side=key)
        for key, sample in [("left", left), ("right", right)]
        if sample.get("errors")
    ]
    return dict(
        status="partial" if errors else "ok",
        errors=errors,
        show=which,
        scope="set_difference_only_not_deletions_or_new_publications",
        counts={k: len(v) for k, v in groups.items()},
        left_at=left.get("captured_at"),
        right_at=right.get("captured_at"),
        items=items,
        offset=start,
        next_offset=start + len(items) if start + len(items) < len(ordered) else None,
    )


def diagnose(a, issue):
    root = Path(__file__).resolve().parent.parent
    skill = root.parent.parent / "custom-skills" / "x_research"
    checks = {}
    for name, folder, descriptor, needle, guide in (
        ("connector", root, "connector.yaml", 'id: "custom.x_research"', "CONNECTOR.md"),
        ("skill", skill, "skill.yaml", 'name: "x_research"', "SKILL.md"),
    ):
        try:
            ok = (
                needle in (folder / descriptor).read_text(encoding="utf8").splitlines()
                and (folder / guide).stat().st_size > 0
            )
        except OSError:
            ok = False
        checks[name] = "present" if ok else "missing_or_changed"
    errors = [dict(code="layout_issue", component=k) for k, v in checks.items() if v != "present"]
    probes = {}
    if a.get("live"):
        for key, fn in [
            ("yahoo", lambda: len(jp.search("日本", "")[0])),
            ("x_profile", lambda: bool(rec.profile("NASA").get("user"))),
            (
                "x_post",
                lambda: (
                    rec.post("2082663972772479395", article=False)[0]["id"] == "2082663972772479395"
                ),
            ),
        ]:
            try:
                value = fn()
                probes[key] = "ok" if value else "empty"
                if not value:
                    errors.append(dict(code="empty_probe", source=key))
            except Exception as exc:
                probes[key] = "failed"
                errors.append(issue(exc, source=key))
    return dict(
        status="partial" if errors else "ok",
        errors=errors,
        layout=checks,
        python=sys.version.split()[0],
        operations=len(contract.schemas),
        network=probes or "not_tested",
        muse_discovery="not_observable_from_python",
        muse_checks=["muse.connector_search: custom.x_research", "muse.skill_search: x_research"],
    )
