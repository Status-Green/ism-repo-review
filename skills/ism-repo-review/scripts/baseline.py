#!/usr/bin/env python3
"""Compare two ISM review baselines and prepare reviewer-selected decisions for a fresh ledger."""

import argparse
from collections import defaultdict
from contextlib import closing
from dataclasses import dataclass
from fnmatch import fnmatchcase
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
import tempfile

import evidence
import matrix


IDENTITY = ("index_sha256", "scope_sha256", "snapshot", "control_scope")
DEFAULT_NAMES = (".env*", "defaults.*", "*settings.*", "*compose*.y*ml", "Dockerfile*", "config.*")


def identity(metadata):
    return {key: metadata[key] for key in IDENTITY}


def validate_carry_forward(value, metadata, control_id):
    """Check a reviewer-selected decision's origin, intended control and destination baseline."""
    fields = {"id", "source", "target", "source_decision_sha256", "approval_sha256", "reviewer", "basis"}
    if not isinstance(value, dict) or set(value) != fields or value["id"] != control_id:
        raise ValueError(f"{control_id}: invalid carry-forward provenance or control ID")
    for key in ("source", "target"):
        baseline = value[key]
        if not isinstance(baseline, dict) or set(baseline) != set(IDENTITY):
            raise ValueError(f"{control_id}: invalid {key} baseline")
        for name, v in baseline.items():
            if not isinstance(v, str) or not v.strip() or (name.endswith("_sha256") and not re.fullmatch("[a-f0-9]{64}", v)):
                raise ValueError(f"{control_id}: invalid {key} baseline {name}")
    if identity(metadata) != value["target"]:
        raise ValueError(f"{control_id}: carry-forward proposal belongs to a different destination baseline")
    for key in ("source_decision_sha256", "approval_sha256"):
        if not isinstance(value[key], str) or not re.fullmatch("[a-f0-9]{64}", value[key]):
            raise ValueError(f"{control_id}: invalid {key}")
    for key in ("reviewer", "basis"):
        if not isinstance(value[key], str) or not value[key].strip():
            raise ValueError(f"{control_id}: carry-forward needs a {key}")
    return value


@dataclass
class Baseline:
    db: sqlite3.Connection
    metadata: dict
    catalogue: dict
    results: dict
    header: dict
    paths: dict
    inventory_digest: str
    citations: dict


def load(db, catalog, scope):
    db.execute("BEGIN")
    metadata = dict(db.execute("SELECT key,value FROM metadata"))
    matrix.check_catalogue(db, catalog)
    catalogue_bytes = catalog.read_bytes()
    if hashlib.sha256(catalogue_bytes).hexdigest() != metadata["index_sha256"]:
        raise ValueError(f"{catalog}: catalogue no longer matches its ledger")
    catalogue = {row["id"]: row for row in json.loads(catalogue_bytes)["controls"]}
    results = dict(db.execute("SELECT id,result FROM controls"))
    inventory_digest = hashlib.sha256()
    paths = {}
    with scope.open("rb") as stream:
        raw = stream.readline()
        inventory_digest.update(raw)
        header = json.loads(raw)
        if header.get("format") != 1:
            raise ValueError(f"{scope}: unsupported inventory")
        for raw in stream:
            inventory_digest.update(raw)
            row = json.loads(raw)
            path = row["path"]
            if path in paths:
                raise ValueError(f"{scope}: duplicate inventory path {path!r}")
            paths[path] = row
    digest = inventory_digest.hexdigest()
    if metadata.get("assessment_schema", "1") != "1" and metadata.get("scope_sha256") != digest:
        raise ValueError(f"{scope}: inventory differs from the ledger's pinned digest")
    citations = defaultdict(set)
    for cid, raw in results.items():
        if raw is None:
            continue
        decision = json.loads(raw)
        if decision["id"] != cid:
            raise ValueError(f"{cid}: decision ID differs from ledger")
        for ref in references(decision):
            if isinstance(ref, dict) and "path" in ref:
                citations[ref["path"]].add(cid)
    return Baseline(db, metadata, catalogue, results, header, paths, digest, citations)


def references(decision):
    for row in (decision, *decision.get("component_results", [])):
        yield from row["observed"]


def context(baseline):
    return {**baseline.metadata, "repository": baseline.header, "inventory_sha256": baseline.inventory_digest,
            "inventory_pinned": bool(baseline.metadata.get("scope_sha256")),
            "catalogue_controls": len(baseline.catalogue), "selected_controls": len(baseline.results)}


def field_changes(before, after):
    return {key: {"old": before.get(key), "new": after.get(key)}
            for key in sorted(before.keys() | after.keys()) if before.get(key) != after.get(key) or
            (key in before) != (key in after)}


def compare(old, new, shared):
    changes = []
    queue = defaultdict(dict)
    for cid in new.results:
        if cid not in old.results:
            queue[cid]["entered_control_scope"] = True
        elif old.results[cid] is None:
            queue[cid]["no_prior_assessment"] = True
        elif old.metadata.get("assessment_schema", "1") == "1":
            queue[cid]["requires_structured_reassessment"] = True
    for cid in sorted(old.catalogue.keys() | new.catalogue.keys()):
        before, after = old.catalogue.get(cid), new.catalogue.get(cid)
        if before == after:
            continue
        fields = field_changes(before or {}, after or {})
        if before is None:
            change = "added"
        elif after is None:
            change = "removed"
        else:
            change = "relocated" if fields.keys() == {"source_row"} else "changed"
        changes.append({"id": cid, "change": change, "fields": fields})
        if change == "changed" and cid in new.results:
            queue[cid]["changed_official_fields"] = sorted(fields.keys() - {"source_row"})
    files = []
    global_review = []
    for path in sorted(old.paths.keys() | new.paths.keys()):
        before, after = old.paths.get(path), new.paths.get(path)
        if before == after:
            continue
        change = "added" if before is None else "removed" if after is None else "changed"
        cited = sorted(old.citations.get(path, set()) | new.citations.get(path, set()))
        for cid in cited:
            if cid in new.results:
                queue[cid].setdefault("changed_cited_files", []).append(path)
        reasons = []
        if any(fnmatchcase(path, pattern) for pattern in shared):
            reasons.append("reviewer-identified shared path")
        elif any(fnmatchcase(Path(path).name, pattern) for pattern in DEFAULT_NAMES):
            reasons.append("possible shared configuration")
        if not cited:
            reasons.append("no linked control")
        if change == "added":
            reasons.append("new repository surface")
        if reasons:
            global_review.append(path)
        files.append({"path": path, "change": change, "cited_by": cited, "impact_review": reasons,
                      "fields": field_changes(before or {}, after or {})})
    return {"old": context(old), "new": context(new), "catalogue_changes": changes,
            "entered_control_scope": sorted(new.results.keys() - old.results.keys()),
            "left_control_scope": sorted(old.results.keys() - new.results.keys()),
            "control_review_queue": [{"id": cid, **queue[cid]} for cid in sorted(queue)],
            "inventory_changes": files, "paths_requiring_impact_review": global_review}


def dependencies(db, decision):
    actions = {}
    for row in (decision, *decision.get("component_results", [])):
        for key in (*row["finding_ids"], *row["request_ids"]):
            if key in actions:
                continue
            saved = db.execute("SELECT kind,title,owner,action FROM actions WHERE id=?", (key,)).fetchone()
            if saved is None:
                raise ValueError(f"unregistered shared action {key}")
            actions[key] = saved
    artifacts = {item["id"]: item for item in evidence.linked_artifacts(db, decision)}
    return {"shared action": actions, "registered artifact": artifacts}


def proposal_digest(decision, trace, linked):
    selected = {k: v for k, v in decision.items() if k != "carry_forward"}
    review = {k: v for k, v in trace.items() if k != "approval_sha256"}
    data = json.dumps([selected, review, linked], sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(data.encode()).hexdigest()


def verify_proposal(db, decision, value):
    if value["approval_sha256"] != proposal_digest(decision, value, dependencies(db, decision)):
        raise ValueError(f"{decision['id']}: carry-forward proposal or a linked record changed; review the selection again")


def proposals(old, new, ids, reviewer, basis):
    import coverage as ledger  # Keep the provenance validator importable from the ledger.

    if any(b.metadata.get("assessment_schema", "1") == "1" for b in (old, new)):
        raise ValueError("carry-forward requires structured assessments and two pinned inventories")
    if len(set(ids)) != len(ids):
        raise ValueError("duplicate ID in carry-forward selection")
    pending = {row["id"] for row in ledger.review_queue(old.db, old.metadata)}
    sources = defaultdict(list)
    records = []
    for cid in ids:
        try:
            if not old.results.get(cid) or cid not in new.results:
                raise ValueError("requires an assessed source control and an in-scope destination control")
            if new.results[cid] is not None:
                raise ValueError("destination control already has a decision")
            if cid in pending:
                raise ValueError("source decision still needs a second pass")
            changed = field_changes(old.catalogue[cid], new.catalogue[cid]).keys() - {"source_row"}
            if changed:
                raise ValueError(f"official fields changed ({', '.join(sorted(changed))}); reassess")
            raw = old.results[cid]
            decision = json.loads(raw)
            for ref in references(decision):
                if "path" not in ref:
                    continue
                name = ref["path"]
                before, after = old.paths.get(name), new.paths.get(name)
                if not after or after.get("kind") != "file" or before is None or any(
                    before.get(k) != after.get(k) for k in ("kind", "sha256", "executable")
                ):
                    raise ValueError(f"cited file {name!r} changed or is missing; reassess")
                sources[name].append((cid, ref))
            previous, current = dependencies(old.db, decision), dependencies(new.db, decision)
            for kind, items in previous.items():
                for key, item in items.items():
                    if current[kind].get(key) != item:
                        raise ValueError(f"{kind} {key} differs between ledgers")
            decision.pop("carry_forward", None)
            decision = json.loads(ledger.validated_result(new.db, decision, ledger.schema(new.metadata)))
            trace = {
                "id": cid, "source": identity(old.metadata), "target": identity(new.metadata),
                "source_decision_sha256": hashlib.sha256(raw.encode()).hexdigest(),
                "reviewer": reviewer, "basis": basis,
            }
            trace["approval_sha256"] = proposal_digest(decision, trace, current)
            decision["carry_forward"] = validate_carry_forward(trace, new.metadata, cid)
            records.append(ledger.encoded(decision))
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"{cid}: {exc}") from exc
    for name, uses in sorted(sources.items()):
        evidence.check_file(Path(new.header["root"]), name, new.paths[name]["sha256"], uses)
    return records


def publish(path, lines):
    if path is None:
        for line in lines:
            print(line)
        return
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8") as output:
        for line in lines:
            print(line, file=output)
        output.flush()
        os.link(output.name, path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    diff = commands.add_parser("compare", help="show official and repository changes for impact review")
    carry = commands.add_parser("propose", help="write expressly selected decisions to a new JSONL batch")
    for sub in (diff, carry):
        sub.add_argument("old_db", type=Path)
        sub.add_argument("new_db", type=Path)
        for prefix in ("old", "new"):
            for item in ("catalog", "scope"):
                sub.add_argument(f"--{prefix}-{item}", type=Path, required=True)
    diff.add_argument("--output", type=Path, help="write the JSON comparison to a new file (default: stdout)")
    diff.add_argument("--shared-path", action="append", default=[], metavar="GLOB",
                      help="identify project-specific shared code or configuration; repeatable")
    carry.add_argument("--ids", nargs="+", required=True)
    carry.add_argument("--reviewer", required=True)
    carry.add_argument("--basis", required=True, help="why reuse is justified after inspecting changes and external evidence")
    carry.add_argument("--output", type=Path, required=True, help="new batch path")
    args = parser.parse_args()
    def connect(path):
        return sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    with closing(connect(args.old_db)) as old_db, closing(connect(args.new_db)) as new_db:
        old = load(old_db, args.old_catalog, args.old_scope)
        new = load(new_db, args.new_catalog, args.new_scope)
        if args.command == "compare":
            publish(args.output, [json.dumps(compare(old, new, args.shared_path), ensure_ascii=True, indent=2)])
        else:
            publish(args.output, proposals(old, new, args.ids, args.reviewer.strip(), args.basis.strip()))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, TypeError, OSError, sqlite3.Error) as error:
        sys.exit(f"baseline: {error}")
