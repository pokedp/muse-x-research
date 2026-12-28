"""Opt-in short-lived local samples. A request can reference only opaque handles."""

import json
import os
import re
import secrets
import time
from pathlib import Path

TTL = 1800
CAP = 16
MAX_BYTES = 4 * 1024 * 1024


def directory():
    base = Path.home() / ".cache" / "muse-x-research-v4"
    base.mkdir(mode=0o700, parents=True, exist_ok=True)
    if base.is_symlink() or not base.is_dir():
        raise OSError("Unsafe sample directory")
    if os.name == "posix" and (base.stat().st_uid != os.getuid() or base.stat().st_mode & 0o077):
        raise OSError("Sample directory must be private")
    return base


def prune(base, reserve=0):
    live = []
    for p in base.glob("*.json"):
        if not re.fullmatch("[a-f0-9]{32}", p.stem) or p.is_symlink():
            continue
        try:
            t = p.stat().st_mtime
            if time.time() - t >= TTL:
                p.unlink(missing_ok=True)
            else:
                live.append((t, p))
        except FileNotFoundError:
            continue
    for _, p in sorted(live, reverse=True)[CAP - reserve :]:
        p.unlink(missing_ok=True)


def store(payload):
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf8")
    if len(body) > MAX_BYTES:
        raise ValueError("Sample too large to save. Narrow the search.")
    base = directory()
    prune(base, 1)
    token = secrets.token_hex(16)
    path = base / (token + ".json")
    with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as f:
        f.write(body)
    return token


def load(token):
    if not re.fullmatch("[a-f0-9]{32}", token):
        raise ValueError("Invalid sample handle")
    base = directory()
    prune(base)
    path = base / (token + ".json")
    if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_BYTES:
        raise FileNotFoundError("Sample expired or absent")
    with path.open(encoding="utf8") as f:
        return json.load(f)
