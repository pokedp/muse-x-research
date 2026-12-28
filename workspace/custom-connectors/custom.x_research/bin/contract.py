"""The JSON runner and the optional stdio MCP server share these contracts."""

import re
from datetime import date


def string(description, maximum=250, **extra):
    return dict(type="string", description=description, maxLength=maximum, minLength=1, **extra)


def choice(description, *values):
    return dict(type="string", description=description, enum=list(values))


def number(description, low, high):
    return dict(type="integer", description=description, minimum=low, maximum=high)


def many(spec, maximum):
    return dict(type="array", items=spec, minItems=1, maxItems=maximum)


handle = string("X handle, not display name", 16, pattern=r"^@?[a-zA-Z0-9_]{1,15}$")
users = many(handle, 5)
date_field = string("Calendar day YYYY-MM-DD", 10, format="date")
target = string("X post ID as a string or x.com status URL", 512)
snapshot = string(
    "Temporary local result handle returned by save=true", 32, pattern="^[a-f0-9]{32}$"
)
save = dict(
    type="boolean",
    description="Keep this sample locally for refine and stats for 30 minutes. Default false.",
)
page = dict(
    limit=number("Rows to show, default 6", 1, 20),
    offset=number("Zero-based offset in these matches", 0, 5000),
    chars=number("Max text characters per row, default 220", 40, 1500),
)
filters = dict(
    since={**date_field, "description": "First included day YYYY-MM-DD"},
    until={**date_field, "description": "First excluded day YYYY-MM-DD"},
    zone=choice("Calendar bounds and day grouping, default JST", "JST", "UTC"),
    media=choice("Filter main attachments only", "photo", "video", "any", "none"),
    any_of=many(string("Match any literal substring in retrieved text", 100), 8),
    has_links=dict(type="boolean", description="Whether an expanded link is recorded"),
    contains=many(string("Required literal substring", 100), 6),
    exclude=many(string("Exclude if any literal matches", 100), 6),
    domain=string(
        "Only posts linking to this hostname or subdomains", 120, pattern=r"^[a-zA-Z0-9.-]+$"
    ),
    min_likes=number("Ignore posts below this count or with unknown count", 0, 1000000000),
    section=choice("For cached thread samples", "posts", "replies", "ancestors", "quoted"),
)
sort = choice("Ordering of this sample only", "latest", "oldest", "likes", "replies", "original")
detail = choice(
    "Default compact. Use links or media for specific metadata.",
    "compact",
    "links",
    "media",
    "metrics",
)
schemas = {}


def operation(name, description, props, required=()):
    schemas[name] = dict(
        description=description,
        type="object",
        properties=props,
        additionalProperties=False,
        required=list(required),
    )


operation(
    "search",
    "Find public X posts. Select a source explicitly. Japanese queries use Yahoo Japan. Results are samples.",
    dict(
        source=choice(
            "jp sends terms to Yahoo. guest searches handles locally. combined queries both.",
            "jp",
            "guest",
            "combined",
        ),
        query=string("Keyword, phrase or Yahoo operators for jp", 350),
        users=users,
        pages=number("Live pages per source per handle, default 1", 1, 3),
        **{k: v for k, v in filters.items() if k != "section"},
        sort=sort,
        detail=detail,
        save=save,
        **page,
    ),
    ["source"],
)
operation(
    "profile",
    "Read public profiles and available counts by exact handle.",
    dict(users=users),
    ["users"],
)
operation(
    "post",
    "Verify one public post, including note or article text, links and metrics.",
    dict(
        target=target,
        start=number("Zero-based character position", 0, 2000000),
        chars=number("Characters to return. Default 3000", 40, 8000),
    ),
    ["target"],
)
operation(
    "media",
    "Get attached public media URLs, dimensions and alt text. No downloads.",
    dict(target=target),
    ["target"],
)
operation(
    "thread",
    "Read one author thread. Separate replies, ancestors and quoted posts. Enumeration can be partial.",
    dict(target=target, section=filters["section"], save=save, **page),
    ["target"],
)
operation(
    "refine",
    "Page through or filter a temporary sample offline. Filters apply to the saved sample.",
    dict(snapshot=snapshot, users=users, **filters, sort=sort, detail=detail, **page),
    ["snapshot"],
)
operation(
    "stats",
    "Group a saved sample offline. Counts are for that sample only.",
    dict(
        snapshot=snapshot,
        users=users,
        **filters,
        group=choice("Grouping key", "author", "day", "hashtag", "domain", "section", "media"),
        limit=number("Maximum groups, default 10", 1, 40),
    ),
    ["snapshot", "group"],
)


operation(
    "verify",
    "Re-read up to five public X posts by string IDs/URLs or saved sample. Checks author, time and literal phrase where available. Does not fact-check claims.",
    dict(
        targets=many(target, 5),
        snapshot=snapshot,
        offset=page["offset"],
        limit=number("First N from snapshot if no explicit targets. Default 3", 1, 5),
        phrase=string("Exact case-sensitive phrase to look for in the returned text", 120),
        chars=number("Max excerpt length per post, default 320", 120, 1000),
        detail=choice("Attachment summary or selected URLs", "compact", "links", "media"),
    ),
)
operation(
    "links",
    "List unique expanded URLs referenced in a saved sample without visiting them. Excludes X domains unless include_x is true.",
    dict(
        snapshot=snapshot,
        users=users,
        **filters,
        include_x=dict(type="boolean"),
        offset=page["offset"],
        limit=page["limit"],
    ),
    ["snapshot"],
)
operation(
    "compare",
    "Compare IDs and available counts of two local samples. A post missing from one sample need not have been deleted.",
    dict(
        left=snapshot,
        right=snapshot,
        show=choice("Set to display, defaults to right_only", "left_only", "right_only", "shared"),
        offset=page["offset"],
        limit=page["limit"],
    ),
    ["left", "right"],
)
operation(
    "diagnose",
    "Check the installed layout. Optional live test of public Yahoo and X endpoints. Cannot inspect Muse discovery.",
    dict(
        live=dict(
            type="boolean",
            description="Default false. True tests fixed public requests without personal search terms.",
        )
    ),
)


def check(value, spec, key):
    kind = spec["type"]
    if kind == "array":
        if type(value) is not list or not spec["minItems"] <= len(value) <= spec["maxItems"]:
            raise ValueError(f"{key}: expected a list with 1..{spec['maxItems']} items")
        for item in value:
            check(item, spec["items"], key)
    elif kind == "integer":
        if type(value) is not int or not spec["minimum"] <= value <= spec["maximum"]:
            raise ValueError(f"{key}: expected integer {spec['minimum']}..{spec['maximum']}")
    elif kind == "boolean":
        if type(value) is not bool:
            raise ValueError(f"{key}: expected true or false")
    elif kind == "string":
        if (
            not isinstance(value, str)
            or not value.strip()
            or len(value) > spec.get("maxLength", 1000)
        ):
            raise ValueError(f"{key}: expected nonempty string within size limit")
        if "pattern" in spec and not re.fullmatch(spec["pattern"], value):
            raise ValueError(f"{key}: wrong format")
        if "enum" in spec and value not in spec["enum"]:
            raise ValueError(f"{key}: choose from {spec['enum']}")
        if spec.get("format") == "date" and date.fromisoformat(value).isoformat() != value:
            raise ValueError(f"{key}: use YYYY-MM-DD")


def validate(op, args):
    spec = schemas[op]
    for k in spec["required"]:
        if k not in args:
            raise ValueError("Missing " + k)
    for k, v in args.items():
        if k not in spec["properties"]:
            raise ValueError(f"Unknown field {k[:80]}")
        check(v, spec["properties"][k], k)
    if args.get("until") and args.get("since", "") >= args["until"]:
        raise ValueError("until must be later than since")
    if op == "collect":
        if "resume" in args:
            if set(args) - {"resume", "pages", "source"}:
                raise ValueError("Resume accepts only resume, source and pages")
        elif not {"user", "since", "until"} <= args.keys():
            raise ValueError("Provide user, since and until or resume")
    if op == "verify":
        if not (args.get("targets") or args.get("snapshot")):
            raise ValueError("Pass targets or a saved snapshot")
        if "targets" in args and ("limit" in args or "offset" in args):
            raise ValueError("Use offset/limit only with an implicit selection from a snapshot")
    if op == "search":
        if not args.get("users") and (args["source"] != "jp" or not args.get("query")):
            raise ValueError("Specify users for account lookup, or use source jp with query")
    if "users" in args:
        args["users"] = list(dict.fromkeys(u.removeprefix("@").lower() for u in args["users"]))


operation(
    "collect",
    "Count visible X timeline posts for a date interval. Supply user, since, until or resume. Saves a private 30-minute snapshot. Never proof of account-wide completeness.",
    dict(
        user=handle,
        source=choice(
            "Default guest. recent or all use potentially billable X API with explicit authorization only, default one page.",
            "guest",
            "recent",
            "all",
        ),
        since=filters["since"],
        until=filters["until"],
        zone=filters["zone"],
        pages=number("Page budget per call, default guest 10 or official 1", 1, 25),
        resume={
            **snapshot,
            "description": "Resume only with the last collect next_call. Do not repeat on rate limits.",
        },
    ),
)
