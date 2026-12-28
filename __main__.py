"""Run as a Python ZIP app or as an extracted directory. Offline by default."""

import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

PARTS = ("custom-connectors/custom.x_research", "custom-skills/x_research")
FILES = (
    (
        "CONNECTOR.md",
        "connector.yaml",
        "LICENSE",
        "README.md",
        "bin/api_search.py",
        "bin/contract.py",
        "bin/period.py",
        "bin/mcp_server.py",
        "bin/records.py",
        "bin/review.py",
        "bin/samples.py",
        "bin/x_search.py",
        "bin/x_thread.py",
        "bin/x_tool.py",
        "bin/yahoo_search.py",
    ),
    ("skill.yaml", "SKILL.md"),
)


def bundled():
    path = Path(__file__).resolve().parent
    names = [
        "workspace/" + part + "/" + name
        for part, files in zip(PARTS, FILES, strict=True)
        for name in files
    ]
    if path.is_file():
        with zipfile.ZipFile(path) as z:
            return {n[10:]: z.read(n) for n in names}
    return {n[10:]: (path / n).read_bytes() for n in names}


def probe(base):
    script = base / PARTS[0] / "bin/x_tool.py"
    for req in (
        {"op": "schema"},
        {"op": "schema", "name": "search"},
        {"op": "post", "target": "invalid"},
    ):
        p = subprocess.run(
            [sys.executable, "-B", str(script)],
            input=json.dumps(req).encode(),
            capture_output=True,
            timeout=15,
            cwd=base,
        )
        if not p.stdout:
            raise ValueError("Runner did not start: " + p.stderr.decode("utf8", "replace")[-250:])
        data = json.loads(p.stdout)
        if req["op"] == "post":
            ok = p.returncode == 1 and data["errors"][0]["code"] == "invalid_request"
        elif "name" in req:
            ok = p.returncode == 0 and data["schema"]["required"] == ["source"]
        else:
            ok = p.returncode == 0 and set(data["operations"]) == set(OPS)
        if not ok:
            raise ValueError("Failed offline runner test")


OPS = "collect search profile post media thread refine stats verify links compare diagnose".split()
V501_DIGESTS = {
    "custom-connectors/custom.x_research/CONNECTOR.md": "e970bf56d83f259a2b61b486bbc79e9aaa95382f3a34de539cc8c4572f6a4113",
    "custom-connectors/custom.x_research/LICENSE": "35bc8c8280bc1fd1763061b48c655ffaa1eccdcaf99354d2a4e798a97d1d5f01",
    "custom-connectors/custom.x_research/README.md": "c9c55de1f89004c78e651ba59396399700e851b3c6b0d370a7e05f2d54cef940",
    "custom-connectors/custom.x_research/bin/api_search.py": "97e1bf52f690f4edacf2f79edf1094f20d75ab26a7f352db7c49f03dad85d97e",
    "custom-connectors/custom.x_research/bin/contract.py": "00d88a3f1bd12cb259f86df50b62904da7de51d49632c07f4eb1e45ad0ef16f3",
    "custom-connectors/custom.x_research/bin/mcp_server.py": "3e2d80d76ad6f0f18e0b15db400112104831ba81803e5069eaf4f9fdbb8dd27c",
    "custom-connectors/custom.x_research/bin/records.py": "9a01a135a2603941f39dea75fab1af32d9038c6921871c7e2ffeab170f792eb1",
    "custom-connectors/custom.x_research/bin/review.py": "f19b1c5bcfa5cdbf88ace26edd40d0aefc25c703f4939a1efd60cff096635fe3",
    "custom-connectors/custom.x_research/bin/samples.py": "4455e179d10f63a474f0d80f7f550f7805dd975154efd816a8c0f5a773ab9193",
    "custom-connectors/custom.x_research/bin/x_search.py": "b29376701b77c112a0ab7f3f86bd5cac2c5b4083bf003c51923cea313b369ec8",
    "custom-connectors/custom.x_research/bin/x_thread.py": "d09d6314055fc45eab7c249e14a2b60d609873fd9eea73287f9c1b9681778a8f",
    "custom-connectors/custom.x_research/bin/x_tool.py": "82d4d98e4e16791fcbd02a74770aee42c0c79d66df2ea8a6e3a6f0aca1ea3855",
    "custom-connectors/custom.x_research/bin/yahoo_search.py": "af9a48946dce8247f20242b4c387c5f1be423c4f1dffe390f292fffea90a5f25",
    "custom-connectors/custom.x_research/connector.yaml": "62f2a22d3458bc4afda2195d01dce7f5c756407ae60c2b74eccc1b2a098c03d3",
    "custom-skills/x_research/SKILL.md": "822ef1d995466d13f32fa42b83eb875360cf17147ffade50533cbb64a1c86edd",
    "custom-skills/x_research/skill.yaml": "3eb3df4b8eaed478a53a310ebbcfdaa1ac7ef1c01a93be1117646d488f993632",
}

V5_DIGESTS = {
    "custom-connectors/custom.x_research/CONNECTOR.md": "ac46d1ed64d79cd28dd551a42cb2eb05cb38e19bf57d6640baf187e0be96ddd6",
    "custom-connectors/custom.x_research/LICENSE": "35bc8c8280bc1fd1763061b48c655ffaa1eccdcaf99354d2a4e798a97d1d5f01",
    "custom-connectors/custom.x_research/README.md": "c9c55de1f89004c78e651ba59396399700e851b3c6b0d370a7e05f2d54cef940",
    "custom-connectors/custom.x_research/bin/api_search.py": "97e1bf52f690f4edacf2f79edf1094f20d75ab26a7f352db7c49f03dad85d97e",
    "custom-connectors/custom.x_research/bin/contract.py": "00d88a3f1bd12cb259f86df50b62904da7de51d49632c07f4eb1e45ad0ef16f3",
    "custom-connectors/custom.x_research/bin/mcp_server.py": "3e2d80d76ad6f0f18e0b15db400112104831ba81803e5069eaf4f9fdbb8dd27c",
    "custom-connectors/custom.x_research/bin/records.py": "9421b6d7b1f52a378a71ad2b1c275c9cc8d75a409d84036ab8e10055b91ed707",
    "custom-connectors/custom.x_research/bin/review.py": "f19b1c5bcfa5cdbf88ace26edd40d0aefc25c703f4939a1efd60cff096635fe3",
    "custom-connectors/custom.x_research/bin/samples.py": "4455e179d10f63a474f0d80f7f550f7805dd975154efd816a8c0f5a773ab9193",
    "custom-connectors/custom.x_research/bin/x_search.py": "023ad3d3277f6449d52f4fc3d6dd0c8d6059c6223660addd26eb51a47a741157",
    "custom-connectors/custom.x_research/bin/x_thread.py": "d09d6314055fc45eab7c249e14a2b60d609873fd9eea73287f9c1b9681778a8f",
    "custom-connectors/custom.x_research/bin/x_tool.py": "d10bf0431e7ec0ccbf416a9d98af51118a35dd5439ba340aade447f94df21a59",
    "custom-connectors/custom.x_research/bin/yahoo_search.py": "af9a48946dce8247f20242b4c387c5f1be423c4f1dffe390f292fffea90a5f25",
    "custom-connectors/custom.x_research/connector.yaml": "62f2a22d3458bc4afda2195d01dce7f5c756407ae60c2b74eccc1b2a098c03d3",
    "custom-skills/x_research/SKILL.md": "93a78b32edef9a03289612333eb9a694f0dbe66db53d3cbfa565f0842b30c338",
    "custom-skills/x_research/skill.yaml": "3eb3df4b8eaed478a53a310ebbcfdaa1ac7ef1c01a93be1117646d488f993632",
}

V4_DIGESTS = {
    "custom-connectors/custom.x_research/CONNECTOR.md": "5b07b6ef8162a4b2d8e8207f416347cb156f4b05a04d1a48391baa2c347d3aca",
    "custom-connectors/custom.x_research/LICENSE": "35bc8c8280bc1fd1763061b48c655ffaa1eccdcaf99354d2a4e798a97d1d5f01",
    "custom-connectors/custom.x_research/README.md": "7fc758a2892637261d740fd4e4784a97c6a6cd39519b6f56158daecc87bc4949",
    "custom-connectors/custom.x_research/bin/api_search.py": "97e1bf52f690f4edacf2f79edf1094f20d75ab26a7f352db7c49f03dad85d97e",
    "custom-connectors/custom.x_research/bin/contract.py": "dc0380d8f680fbd1ef5b099dfba6da032a3ecfe39ec65232f7f8de0c0d657f3d",
    "custom-connectors/custom.x_research/bin/mcp_server.py": "3e2d80d76ad6f0f18e0b15db400112104831ba81803e5069eaf4f9fdbb8dd27c",
    "custom-connectors/custom.x_research/bin/records.py": "9421b6d7b1f52a378a71ad2b1c275c9cc8d75a409d84036ab8e10055b91ed707",
    "custom-connectors/custom.x_research/bin/samples.py": "4455e179d10f63a474f0d80f7f550f7805dd975154efd816a8c0f5a773ab9193",
    "custom-connectors/custom.x_research/bin/x_search.py": "023ad3d3277f6449d52f4fc3d6dd0c8d6059c6223660addd26eb51a47a741157",
    "custom-connectors/custom.x_research/bin/x_thread.py": "d09d6314055fc45eab7c249e14a2b60d609873fd9eea73287f9c1b9681778a8f",
    "custom-connectors/custom.x_research/bin/x_tool.py": "da57af056dba11fc740e8a74a004a16dfb45ab5fc454a988364af800a61b1049",
    "custom-connectors/custom.x_research/bin/yahoo_search.py": "af9a48946dce8247f20242b4c387c5f1be423c4f1dffe390f292fffea90a5f25",
    "custom-connectors/custom.x_research/connector.yaml": "4bb2cb33e8909ee4769ca91b09635ce7c8255882fc9bcee166bfd81a2fbb283a",
    "custom-skills/x_research/SKILL.md": "9bb3c35334d799d34a2941e0135b05eef64a970bdc438a77a5f300faf38957c4",
    "custom-skills/x_research/skill.yaml": "f627817dc23e1d82a109dddea91a905ae3963373563b3098ca92a13274f90081",
}


def state(base, files):
    states = {}
    if base.is_symlink():
        raise ValueError("Choose a real workspace directory")
    for part in PARTS:
        dest = base / part
        if dest.parent.is_symlink() or dest.is_symlink():
            raise ValueError("Refusing symlink: " + str(dest))
        if not dest.exists():
            states[part] = "missing"
            continue
        if not dest.is_dir():
            raise ValueError("Unexpected layout: " + str(dest))
        got = {}
        for child in dest.rglob("*"):
            if child.is_symlink():
                raise ValueError("Refusing symlink: " + str(child))
            rel = child.relative_to(base).as_posix()
            if child.is_dir():
                if child.name == "__pycache__" or rel == PARTS[0] + "/bin":
                    continue
                raise ValueError("Extra directory, preserving it: " + str(child))
            if child.parent.name == "__pycache__" and child.suffix == ".pyc" and child.is_file():
                continue
            if not child.is_file() or child.stat().st_size > 2048 * 1024:
                raise ValueError("Unexpected file: " + str(child))
            got[rel] = hashlib.sha256(child.read_bytes()).hexdigest()
        prefix = part + "/"
        new = {
            n: hashlib.sha256(body).hexdigest() for n, body in files.items() if n.startswith(prefix)
        }
        old = {n: h for n, h in V4_DIGESTS.items() if n.startswith(prefix)}
        previous = {n: h for n, h in V5_DIGESTS.items() if n.startswith(prefix)}
        patch = {n: h for n, h in V501_DIGESTS.items() if n.startswith(prefix)}
        if got == new:
            states[part] = "6.0.0"
        elif got == patch:
            states[part] = "5.0.1"
        elif got == previous:
            states[part] = "5.0"
        elif got == old:
            states[part] = "v4"
        else:
            nearest = min(
                [old, previous, patch, new],
                key=lambda expected: len(set(got.items()) ^ set(expected.items())),
            )
            modified = sorted(n for n in set(got) | set(nearest) if got.get(n) != nearest.get(n))
            raise ValueError("Local differences, no overwrite: " + ", ".join(modified[:8]))
    return states


def extract(base, files):
    for name, content in files.items():
        p = base / name
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("xb") as out:
            out.write(content)


def deploy(base, files, current):
    base.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=base, prefix=".xresearch-stage-") as tmp:
        stage = Path(tmp)
        extract(stage, files)
        probe(stage)
        if state(base, files) != current:
            raise ValueError("Workspace changed during staging. Retry plan.")
        backup = None
        if set(current.values()) & {"v4", "5.0", "5.0.1"}:
            backup = Path(tempfile.mkdtemp(dir=base, prefix=".xresearch-backup-"))
            print("Previous installation backup:", backup)
        moved = []
        placed = []
        try:
            for part, kind in current.items():
                if kind == "6.0.0":
                    continue
                dst = base / part
                dst.parent.mkdir(parents=True, exist_ok=True)
                if kind in {"v4", "5.0", "5.0.1"}:
                    old = backup / part
                    old.parent.mkdir(parents=True, exist_ok=True)
                    dst.rename(old)
                    moved.append((old, dst))
                if dst.exists() or dst.is_symlink():
                    raise ValueError("Target changed during installation")
                (stage / part).rename(dst)
                placed.append((dst, stage / part))
            if set(state(base, files).values()) != {"6.0.0"}:
                raise ValueError("Installation incomplete")
            probe(base)
        except BaseException:
            for dst, previous in reversed(placed):
                dst.rename(previous)
            for old, dst in reversed(moved):
                old.rename(dst)
            raise


def run():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "command",
        choices=["plan", "install", "upgrade", "check", "test"],
        nargs="?",
        default="plan",
    )
    ap.add_argument("--workspace", type=Path, default=Path.home() / "workspace")
    ap.add_argument("--live", action="store_true", help="check only: fixed public Yahoo/X requests")
    o = ap.parse_args()
    if o.live and o.command != "check":
        ap.error("--live is only valid for check")
    base = o.workspace.expanduser().absolute()
    files = bundled()
    if o.command == "test":
        with tempfile.TemporaryDirectory() as tmp:
            extract(Path(tmp), files)
            probe(Path(tmp))
        print("PASS: offline smoke test, 12 operations")
        return
    current = state(base, files)
    for part, kind in current.items():
        print(kind, base / part)
    if o.command == "plan":
        return
    if set(current.values()) & {"v4", "5.0", "5.0.1"} and o.command == "install":
        raise ValueError(
            "An original v4, 5.0 or 5.0.1 is installed. Use upgrade to back up and replace it."
        )
    if set(current.values()) == {"6.0.0"}:
        probe(base)
    elif o.command == "check":
        raise ValueError(
            "Incomplete v6 installation. Use upgrade for a clean install or original v4, 5.0 or 5.0.1."
        )
    else:
        deploy(base, files, current)
    print("PASS: v6 files and local runner. Check Muse discovery inside Muse.", flush=True)
    if o.live:
        result = subprocess.run(
            [sys.executable, "-B", str(base / PARTS[0] / "bin/x_tool.py")],
            input=b'{"op":"diagnose","live":true}',
            timeout=120,
        )
        sys.exit(result.returncode)


if __name__ == "__main__":
    if sys.version_info < (3, 10):
        sys.exit("Python 3.10+ required")
    try:
        run()
    except Exception as e:
        sys.exit("ERROR: " + str(e))
