#!/usr/bin/env python3
"""Inventory a Git worktree and reconcile the review's repository areas."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
from collections import Counter, defaultdict


def git(root, *args, check=True):
    return subprocess.run(["git", "-C", root, *args], check=check, stdout=subprocess.PIPE)


def paths0(root, *args):
    return [os.fsdecode(item) for item in git(root, *args).stdout.split(b"\0") if item]


def line(record):
    return (json.dumps(record, ensure_ascii=True, separators=(",", ":")) + "\n").encode()


def worktree(root):
    raw = git(root, "rev-parse", "--show-toplevel").stdout.removesuffix(b"\n")
    return Path(os.fsdecode(raw)).resolve()


def head(root):
    value = git(root, "rev-parse", "--verify", "--quiet", "HEAD", check=False)
    if value.returncode not in (0, 1):
        raise ValueError(f"Cannot identify revision of {root}")
    return value.stdout.decode().strip() or None


def describe(root, name, indexed, parents):
    # Git can still list paths beneath a tracked directory replaced by a symlink.
    path = root / name
    for parent in reversed(Path(name).parents):
        if parent not in parents:
            parents[parent] = (root / parent).is_symlink()
        if parents[parent]:
            return {"kind": "obstructed"}
    try:
        mode = path.lstat().st_mode
    except (FileNotFoundError, NotADirectoryError):
        return {"kind": "missing"}
    if stat.S_ISLNK(mode):
        return {"kind": "symlink", "sha256": hashlib.sha256(os.fsencode(os.readlink(path))).hexdigest()}
    if stat.S_ISDIR(mode):
        gitlink = any(entry.startswith("160000 ") for entry in indexed)
        kind = "submodule" if gitlink else "directory-boundary"
        revision = head(path) if (path / ".git").exists() else None
        return {"kind": kind, "revision": revision}
    if stat.S_ISREG(mode):
        digest = hashlib.sha256()
        with path.open("rb") as source:
            for chunk in iter(lambda: source.read(1024 * 1024), b""):
                digest.update(chunk)
        return {"kind": "file", "executable": bool(mode & 0o111), "sha256": digest.hexdigest()}
    return {"kind": "special"}


def snapshot_rows(root, depth):
    revision = head(root)
    yield {"format": 1, "root": str(root), "revision": revision, "depth": depth}
    entries = defaultdict(list)
    for record in paths0(root, "ls-files", "--stage", "-z"):
        indexed, name = record.split("\t", 1)
        entries[name].append(indexed)
    for name in paths0(root, "ls-files", "--others", "--exclude-standard", "-z"):
        entries.setdefault(name.rstrip("/"), [])
    parents = {}
    for name, indexed in sorted(entries.items()):
        parts = name.split("/")
        area = "/".join(parts[:-1][:depth]) or "."
        try:
            detail = describe(root, name, indexed, parents)
        except PermissionError:
            detail = {"kind": "unreadable"}
        if detail["kind"] in {"submodule", "directory-boundary"}:
            area = name
        yield {"path": name, "area": area, "index": indexed, **detail}


def capture(args):
    root = worktree(args.repo)
    target = args.snapshot.resolve()
    if target.exists():
        raise ValueError("Snapshot already exists. Use verify or choose a new snapshot.")
    if target.is_relative_to(root) and git(root, "check-ignore", "-q", "--", target.relative_to(root), check=False).returncode:
        raise ValueError("Place snapshot outside the inventoried paths or in a Git-ignored directory.")
    with tempfile.NamedTemporaryFile(dir=target.parent) as scratch:
        count = 0
        for count, row in enumerate(snapshot_rows(root, args.depth)):
            scratch.write(line(row))
        scratch.flush()
        os.link(scratch.name, target)
    print(f"Captured {count} paths in {target}")


def verify(args):
    with args.snapshot.open("rb") as source:
        meta = json.loads(source.readline())
        source.seek(0)
        for expected in snapshot_rows(Path(meta["root"]), meta["depth"]):
            if line(expected) != source.readline():
                raise ValueError(f"Scope changed near {expected.get('path', 'snapshot metadata')!r}. Reconcile before resuming.")
        if source.readline():
            raise ValueError("Scope changed at end of inventory. Reconcile before resuming.")
    print("Snapshot matches the current worktree inventory and content digests.")


def records(snapshot):
    with snapshot.open("rb") as source:
        if json.loads(source.readline()).get("format") != 1:
            raise ValueError("Unsupported scope snapshot.")
        for row in source:
            yield json.loads(row)


def summarize(snapshot):
    groups = defaultdict(Counter)
    for row in records(snapshot):
        groups[row["area"]][row["kind"]] += 1
    return groups


def display(args):
    if args.command == "areas":
        rows = ({"area": area, "kinds": dict(counts)} for area, counts in sorted(summarize(args.snapshot).items()))
    else:
        rows = ({"path": row["path"], "kind": row["kind"], "tracked": bool(row["index"])}
                for row in records(args.snapshot) if row["area"] == args.area)
    count = 0
    for count, row in enumerate(rows, 1):
        if args.offset < count <= args.offset + args.limit:
            print(json.dumps(row, ensure_ascii=True))
    print(f"{count} total; offset={args.offset}, limit={args.limit}", file=sys.stderr)


def check(args):
    expected = set(summarize(args.snapshot))
    seen = set()
    counts = Counter()
    statuses = ("reviewed", "excluded", "unavailable")
    with args.dispositions.open(encoding="utf-8") as source:
        for number, raw in enumerate(source, 1):
            if not raw.strip():
                continue
            row = json.loads(raw)
            if not isinstance(row, dict):
                raise ValueError(f"Expected an object on disposition line {number}.")
            area, status, basis = (row.get(key) for key in ("area", "status", "basis"))
            if not isinstance(area, str) or area not in expected or area in seen or status not in statuses or not isinstance(basis, str) or not basis.strip():
                raise ValueError(f"Invalid, unknown or duplicate area disposition on line {number}.")
            seen.add(area)
            counts[status] += 1
    missing = sorted(expected - seen)
    print(json.dumps({"total": len(expected), **dict(counts), "pending": len(missing), "next": missing[:10]}))
    if missing:
        raise SystemExit(1)


def natural(value):
    number = int(value)
    if number < 0:
        raise argparse.ArgumentTypeError("Expected a non-negative number.")
    return number


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("capture", "areas", "paths", "verify", "check"):
        cmd = commands.add_parser(name)
        if name == "capture":
            cmd.add_argument("repo", type=Path)
            cmd.add_argument("--depth", type=int, choices=range(1, 9), default=2)
        cmd.add_argument("snapshot", type=Path)
        if name == "paths":
            cmd.add_argument("area")
        if name in ("areas", "paths"):
            cmd.add_argument("--offset", type=natural, default=0)
            cmd.add_argument("--limit", type=int, choices=range(1, 101), metavar="1..100", default=25)
        if name == "check":
            cmd.add_argument("dispositions", type=Path)
    args = parser.parse_args()
    {"capture": capture, "areas": display, "paths": display, "verify": verify, "check": check}[args.command](args)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as error:
        sys.exit(str(error))
