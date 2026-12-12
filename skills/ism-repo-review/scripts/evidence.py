"""Register external evidence and verify citations against their pinned sources."""

from collections import defaultdict
from contextlib import contextmanager, ExitStack
from datetime import date
import hashlib
import json
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import re
import stat


ARTIFACT_FIELDS = {"id", "kind", "issuer", "source", "date", "environment", "period_start", "period_end"}
ARTIFACT_KINDS = {"configuration", "operating-record", "attestation", "document"}


def artifact_id(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", value):
        raise ValueError("artifact IDs must use letters, digits, periods, hyphens or underscores")
    return value


def relative_path(raw):
    if not isinstance(raw, str) or not raw.strip() or "\x00" in raw or "\\" in raw:
        raise ValueError("expected a relative path using forward slashes")
    path = PurePosixPath(raw)
    if path.is_absolute() or not path.parts or ".." in path.parts or PureWindowsPath(raw).drive:
        raise ValueError(f"invalid relative path {raw!r}")
    return path.as_posix()


def normalize_reference(reference):
    if not isinstance(reference, dict):
        raise ValueError("evidence must be a repository reference object or an artifact object")
    if set(reference) == {"artifact_id"}:
        return {"artifact_id": artifact_id(reference["artifact_id"])}
    if set(reference) == {"artifact"}:
        artifact = reference["artifact"]
        if not isinstance(artifact, str) or not artifact.strip():
            raise ValueError("artifact must identify a specific non-repository source")
        return {"artifact": artifact.strip()}

    if "path" not in reference or reference.keys() - {"path", "start", "end", "symbol"}:
        raise ValueError("expected a repository path, artifact_id or legacy artifact description")
    result = {"path": relative_path(reference["path"])}

    for key in ("start", "end"):
        if key in reference and (type(reference[key]) is not int or reference[key] < 1):
            raise ValueError(f"{key} must be a positive integer")
    if "end" in reference and ("start" not in reference or reference["end"] < reference["start"]):
        raise ValueError("end requires a start line less than or equal to it")
    if "start" in reference:
        result["start"] = reference["start"]
        if reference.get("end", result["start"]) != result["start"]:
            result["end"] = reference["end"]
    if "symbol" in reference:
        symbol = reference["symbol"]
        if not isinstance(symbol, str) or not symbol.strip() or len(symbol.strip().splitlines()) != 1:
            raise ValueError("symbol must be non-empty text on a single line")
        result["symbol"] = symbol.strip()
    return result


def normalize_observed(value, db=None):
    if not isinstance(value, list):
        raise ValueError("observed must be a list")
    unique = {}
    for reference in value:
        normalized = normalize_reference(reference)
        if db is not None and "artifact_id" in normalized:
            get_artifact(db, normalized["artifact_id"])
        unique[tuple(normalized.items())] = normalized
    return list(unique.values())


@contextmanager
def open_source(root, name):
    """Open only regular files beneath the supplied root, without following symlinks."""
    path = root / name
    if path.resolve(strict=True) != path:
        raise ValueError("evidence path traverses a symlink")
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    with ExitStack() as stack:
        if os.open in os.supports_dir_fd and hasattr(os, "O_NOFOLLOW") and hasattr(os, "O_DIRECTORY"):
            directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
            directory = os.open(root, directory_flags)
            stack.callback(os.close, directory)
            for component in PurePosixPath(name).parts[:-1]:
                directory = os.open(component, directory_flags, dir_fd=directory)
                stack.callback(os.close, directory)
            fd = os.open(path.name, flags | os.O_NOFOLLOW, dir_fd=directory)
        else:
            expected = path.lstat()
            if not stat.S_ISREG(expected.st_mode):
                raise ValueError("evidence path must point to a regular file")
            fd = os.open(path, flags)
        stack.callback(os.close, fd)
        actual = os.fstat(fd)
        if not stat.S_ISREG(actual.st_mode) or path.resolve(strict=True) != path:
            raise ValueError("evidence path no longer points to a regular file")
        if not os.path.samestat(actual, path.lstat()):
            raise ValueError("evidence path changed while opening the file")
        with os.fdopen(fd, "rb", closefd=False) as handle:
            yield handle


def normalize_artifact(item):
    if (not isinstance(item, dict) or not ARTIFACT_FIELDS.issubset(item)
            or item.keys() - ARTIFACT_FIELDS - {"retained_path", "sha256"}):
        raise ValueError("artifacts require " + ", ".join(sorted(ARTIFACT_FIELDS))
                         + " with optional retained_path and sha256")
    result = {}
    for key, value in item.items():
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{key} must be non-empty text")
        result[key] = value.strip()
    artifact_id(result["id"])
    if result["kind"] not in ARTIFACT_KINDS:
        raise ValueError(f"unknown artifact kind {result['kind']!r}; expected " + ", ".join(sorted(ARTIFACT_KINDS)))
    for key in ("date", "period_start", "period_end"):
        try:
            if date.fromisoformat(result[key]).isoformat() != result[key]:
                raise ValueError
        except ValueError:
            raise ValueError(f"{key} must be a valid YYYY-MM-DD date") from None
    if result["period_end"] < result["period_start"]:
        raise ValueError("period_end precedes period_start")
    if "retained_path" in result:
        result["retained_path"] = relative_path(result["retained_path"])
    if "sha256" in result:
        if "retained_path" not in result or not re.fullmatch(r"[0-9a-fA-F]{64}", result["sha256"]):
            raise ValueError("sha256 requires a retained_path and a 64-digit hexadecimal digest")
        result["sha256"] = result["sha256"].lower()
    return result


def retained_digest(record, artifact_root):
    if artifact_root is None:
        raise ValueError(f"{record['id']} requires --artifact-root for its retained file")
    root = Path(artifact_root).absolute()
    if not root.is_dir() or root.resolve(strict=True) != root:
        raise ValueError("--artifact-root must identify a directory without symlinks")
    with open_source(root, record["retained_path"]) as source:
        checksum = hashlib.sha256()
        for block in iter(lambda: source.read(1024 * 1024), b""):
            checksum.update(block)
    return checksum.hexdigest()


def init_artifacts(db):
    db.execute("CREATE TABLE IF NOT EXISTS artifacts (id TEXT PRIMARY KEY, record TEXT NOT NULL)")


def has_artifacts(db):
    return bool(db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='artifacts'").fetchone())


def record_artifacts(db, batch, artifact_root=None):
    """Register immutable metadata in the caller's batch transaction."""
    init_artifacts(db)
    seen = set()
    with Path(batch).open(encoding="utf-8") as handle:
        for number, line in enumerate(handle, 1):
            if not line.strip():
                continue
            try:
                item = normalize_artifact(json.loads(line))
                key = item["id"]
                if key in seen:
                    raise ValueError(f"duplicate artifact ID {key}")
                seen.add(key)
                if "retained_path" in item:
                    digest = retained_digest(item, artifact_root)
                    if "sha256" in item and item["sha256"] != digest:
                        raise ValueError(f"{key}: retained file differs from the supplied digest")
                    item["sha256"] = digest
                saved = db.execute("SELECT record FROM artifacts WHERE id=?", (key,)).fetchone()
                if saved:
                    if json.loads(saved[0]) != item:
                        raise ValueError(f"{key} already identifies different evidence; register a new artifact ID")
                else:
                    db.execute("INSERT INTO artifacts VALUES (?,?)",
                               (key, json.dumps(item, ensure_ascii=False, sort_keys=True)))
            except (ValueError, OSError, RuntimeError) as exc:
                raise ValueError(f"{batch}:{number}: {exc}") from exc
    if not seen:
        raise ValueError("empty artifact batch")


def stored_artifact(key, raw):
    item = normalize_artifact(json.loads(raw))
    if item["id"] != key or ("retained_path" in item and "sha256" not in item):
        raise ValueError(f"invalid registry record for {key}")
    return item


def get_artifact(db, key):
    if has_artifacts(db):
        row = db.execute("SELECT record FROM artifacts WHERE id=?", (artifact_id(key),)).fetchone()
        if row:
            return stored_artifact(key, row[0])
    raise ValueError(f"unregistered artifact ID {key}")


def artifact_rows(db):
    if has_artifacts(db):
        for key, raw in db.execute("SELECT id,record FROM artifacts ORDER BY id"):
            yield stored_artifact(key, raw)


def linked_artifacts(db, decision):
    keys = {ref["artifact_id"] for entry in (decision, *decision.get("component_results", []))
            for ref in entry["observed"] if isinstance(ref, dict) and "artifact_id" in ref}
    return [get_artifact(db, key) for key in sorted(keys)]


def check_file(root, name, digest, uses):
    # Read a referenced file once, even when many controls cite it. Never include its contents in errors.
    with open_source(root, name) as handle:
        checksum = hashlib.sha256()
        has_locations = any("start" in ref or "symbol" in ref for _, ref in uses)
        found = set()
        count = 0
        if has_locations:
            searches = {(ref.get("start"), ref.get("end", ref.get("start")), ref["symbol"].encode())
                        for _, ref in uses if "symbol" in ref}
            for raw in handle:
                checksum.update(raw)
                if b"\x00" in raw:
                    raise ValueError("binary file cannot substantiate a line or symbol citation")
                for line in raw.splitlines():
                    count += 1
                    for search in searches - found:
                        start, end, symbol = search
                        if (start is None or start <= count <= end) and symbol in line:
                            found.add(search)
        else:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                checksum.update(chunk)
    if checksum.hexdigest() != digest:
        raise ValueError("content differs from the pinned file digest")
    for control, ref in uses:
        start = ref.get("start")
        end = ref.get("end", start)
        if end is not None and end > count:
            raise ValueError(f"{control}: cited line {end} exceeds the file's {count} lines")
        if "symbol" in ref and (start, end, ref["symbol"].encode()) not in found:
            location = f"lines {start}-{end}" if start is not None else "the file"
            raise ValueError(f"{control}: cited symbol {ref['symbol']!r} is absent from {location}")


def verify_evidence(db, scope_path, artifact_root=None):
    """Check repository files, registered records and cited retained files on one read snapshot."""
    metadata = dict(db.execute("SELECT key,value FROM metadata"))
    pinned = metadata.get("scope_sha256")
    if not pinned:
        raise ValueError("ledger has no pinned inventory digest for structured evidence verification")
    references = defaultdict(list)
    artifact_citations = 0
    registered = defaultdict(int)
    for control, result in db.execute("SELECT id,result FROM controls WHERE result IS NOT NULL"):
        try:
            decision = json.loads(result)
            for entry in (decision, *decision.get("component_results", [])):
                for ref in normalize_observed(entry["observed"]):
                    if "path" in ref:
                        references[ref["path"]].append((control, ref))
                    else:
                        artifact_citations += 1
                        if "artifact_id" in ref:
                            registered[ref["artifact_id"]] += 1
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"{control}: invalid observed evidence: {exc}") from exc

    inventory_hash = hashlib.sha256()
    files = {}
    with Path(scope_path).open("rb") as inventory:
        header = inventory.readline()
        inventory_hash.update(header)
        meta = json.loads(header)
        if not isinstance(meta, dict) or meta.get("format") != 1:
            raise ValueError("unsupported scope inventory format")
        for line in inventory:
            inventory_hash.update(line)
            record = json.loads(line)
            name = record["path"]
            if name in references:
                if name in files:
                    raise ValueError(f"duplicate scope inventory path {name!r}")
                files[name] = record
    if inventory_hash.hexdigest() != pinned:
        raise ValueError("scope inventory differs from the digest pinned at ledger initialisation")
    root = Path(meta["root"])
    if not root.is_absolute() or not root.is_dir() or root.resolve(strict=True) != root:
        raise ValueError("scope inventory root is unavailable or has moved")
    for name, uses in references.items():
        record = files.get(name)
        context = f"{uses[0][0]}: evidence path {name!r}"
        if not record or record["kind"] != "file":
            raise ValueError(f"{context}: no regular file at this path in the pinned inventory")
        try:
            check_file(root, name, record["sha256"], uses)
        except (OSError, RuntimeError, ValueError) as exc:
            raise ValueError(f"{context}: {exc}") from exc
    summary = {"verified_files": len(files), "verified_citations": sum(map(len, references.values())),
               "artifact_citations": artifact_citations}
    if registered:
        retained = {}
        for key in registered:
            record = get_artifact(db, key)
            if "retained_path" in record:
                path = record["retained_path"]
                if path not in retained:
                    retained[path] = retained_digest(record, artifact_root)
                if retained[path] != record["sha256"]:
                    raise ValueError(f"{key}: retained file differs from its registered digest")
        summary.update(registered_artifacts=len(registered), registered_artifact_citations=sum(registered.values()),
                       verified_retained_files=len(retained))
    return summary
