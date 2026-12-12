#!/usr/bin/env python3
"""Record, review and reconcile assessments against a pinned ISM catalogue."""

import argparse
import hashlib
import itertools
import json
import re
import sqlite3
import sys
from collections import Counter
from contextlib import closing
from pathlib import Path

import actions
import baseline
import evidence
import matrix


STATUSES = {"evidenced", "partial", "gap", "external", "unknown", "not-applicable"}
SECOND_PASS = matrix.REVIEWED_STATUSES
NEEDS_OBSERVED = SECOND_PASS | {"partial"}
LEGACY_FIELDS = {"id", "status", "basis", "observed", "expected"}
ASSESSMENT_FIELDS = {"id", *matrix.DECISION_FIELDS}
REVIEW_FIELDS = {
    "id", "decision_sha256", "subject", "entry_point", "alternative_paths", "external_ownership",
}
CHOICES = {
    "status": STATUSES,
    "assessed_applicability": {"applicable", "conditional", "unknown", "not-applicable"},
    "evidence_boundary": {"source-design", "deployed-configuration", "operation", "external", "unknown"},
    "configuration": {"shipped-default", "permitted-option", "observed-deployment", "other", "unknown"},
}


def require_text(value, name):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be non-empty text")
    return value.strip()


def exact_fields(row, fields):
    if not isinstance(row, dict) or set(row) != fields:
        raise ValueError("expected exactly these fields: " + ", ".join(sorted(fields)))


def encoded(row):
    return json.dumps(row, ensure_ascii=False, sort_keys=True)


def schema(metadata):
    version = metadata.get("assessment_schema", "1")
    if version not in {"1", "2"}:
        raise ValueError(f"unsupported assessment schema {version!r}")
    return version


def initialise(db, args):
    raw = args.catalog.read_bytes()
    catalog = json.loads(raw)
    metadata = {key: require_text(catalog[key], key) for key in ("edition", "source", "sha256")}
    if not re.fullmatch(r"[0-9a-f]{64}", metadata["sha256"], re.IGNORECASE):
        raise ValueError("sha256 must identify the raw ISM source file")
    metadata["index_sha256"] = hashlib.sha256(raw).hexdigest()
    selected_ids = set(args.ids or [])
    controls = catalog["controls"]
    if not isinstance(controls, list) or not controls:
        raise ValueError("empty or invalid control list")
    available_ids = {control["id"] for control in controls}
    if len(available_ids) != len(controls):
        raise ValueError("duplicate control ID in catalogue")
    unknown_ids = selected_ids - available_ids
    if unknown_ids:
        raise ValueError("IDs absent from this edition: " + ", ".join(sorted(unknown_ids)))
    metadata["control_scope"] = ", ".join(sorted(selected_ids)) if selected_ids else "whole catalogue"
    metadata["snapshot"] = require_text(args.snapshot, "snapshot")
    db.execute("BEGIN IMMEDIATE")
    tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if tables:
        stored = dict(db.execute("SELECT * FROM metadata"))
        version = schema(stored)
        required = {"metadata", "controls"}
        if version == "2":
            required |= {"second_pass", "actions"}
            metadata["assessment_schema"] = "2"
            metadata["scope_sha256"] = stored["scope_sha256"]
            if args.scope:
                metadata["scope_sha256"] = hashlib.sha256(args.scope.read_bytes()).hexdigest()
        elif args.scope:
            raise ValueError("legacy ledger does not pin a path inventory; omit --scope to resume it")
        optional = {"action_revisions", "artifacts"} if version == "2" else set()
        if not required <= tables <= required | optional or metadata != stored:
            raise ValueError("ledger exists with different provenance or format; choose a new ledger path")
        return

    scope_path = args.scope or args.db.with_name("scope.jsonl")
    if not scope_path.is_file():
        raise ValueError("new assessments need a captured path inventory: pass --scope PATH or place scope.jsonl beside the ledger")
    metadata["assessment_schema"] = "2"
    metadata["scope_sha256"] = hashlib.sha256(scope_path.read_bytes()).hexdigest()
    db.execute("CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    db.executemany("INSERT INTO metadata VALUES (?,?)", metadata.items())
    db.execute("""CREATE TABLE controls (
        id TEXT PRIMARY KEY, topic TEXT, section TEXT, source_record TEXT, result TEXT
    )""")
    db.execute("CREATE TABLE second_pass (id TEXT PRIMARY KEY REFERENCES controls(id), review TEXT NOT NULL)")
    actions.init_actions(db)
    for control in controls:
        control_id = control["id"]
        if not isinstance(control_id, str) or not re.fullmatch(r"ISM-\d{4,}", control_id):
            raise ValueError(f"invalid control ID {control_id!r}")
        if selected_ids and control_id not in selected_ids:
            continue
        db.execute("INSERT INTO controls VALUES (?,?,?,?,NULL)", (
            control_id, control["topic"], control["section"], json.dumps(control, ensure_ascii=False),
        ))


def validate_assessment(db, assessment, control_id):
    for field in ASSESSMENT_FIELDS - {"id", "observed", "finding_ids", "request_ids"}:
        assessment[field] = require_text(assessment[field], field)
    for field, choices in CHOICES.items():
        if assessment[field] not in choices:
            raise ValueError(f"unrecognised {field} {assessment[field]!r}")
    if (assessment["status"] == "not-applicable") != (assessment["assessed_applicability"] == "not-applicable"):
        raise ValueError("a not-applicable disposition and applicability decision must agree")
    assessment["observed"] = evidence.normalize_observed(assessment["observed"], db)
    actions.validate_links(db, assessment, control_id=control_id)
    if not assessment["observed"] and assessment["status"] in NEEDS_OBSERVED:
        raise ValueError(f"{assessment['status']} requires an observed evidence or scope reference")


def validated_result(db, row, version):
    if version == "1":
        exact_fields(row, LEGACY_FIELDS)
        for field in LEGACY_FIELDS - {"observed"}:
            row[field] = require_text(row[field], field)
        if row["status"] not in STATUSES:
            raise ValueError(f"unrecognised status {row['status']!r}")
        if not isinstance(row["observed"], list):
            raise ValueError("observed must be a list of evidence references")
        row["observed"] = [require_text(ref, "evidence reference") for ref in row["observed"]]
        if not row["observed"] and row["status"] in NEEDS_OBSERVED:
            raise ValueError(f"{row['status']} requires an observed evidence or scope reference")
        return encoded(row)

    fields = ASSESSMENT_FIELDS - {"id"}
    details = row.pop("component_results", [])
    carry_forward = None
    if "carry_forward" in row:
        metadata = dict(db.execute("SELECT key,value FROM metadata"))
        carry_forward = baseline.validate_carry_forward(row.pop("carry_forward"), metadata, row.get("id"))
    exact_fields(row, ASSESSMENT_FIELDS)
    row["id"] = require_text(row["id"], "id")
    if not isinstance(details, list):
        raise ValueError("component_results must be a list of assessments")
    components = {}
    for detail in details:
        exact_fields(detail, fields)
        validate_assessment(db, detail, row["id"])
        key = tuple(detail[field] for field in matrix.COMPONENT_KEY)
        if key in components:
            raise ValueError(f"duplicate component, configuration and condition: {key}")
        components[key] = detail
    validate_assessment(db, row, row["id"])
    if components:
        if row["status"] in {"evidenced", "not-applicable"}:
            compatible = {"evidenced", "not-applicable"} if row["status"] == "evidenced" else {"not-applicable"}
            if any(item["status"] not in compatible for item in details):
                raise ValueError("control conclusion conflicts with its component results")
        row["component_results"] = [components[key] for key in sorted(components)]
    if carry_forward is not None:
        row["carry_forward"] = carry_forward
    return encoded(row)


def process_batch(path, apply):
    """Apply a JSONL batch in the caller's transaction, reporting the offending record."""
    seen = set()
    with path.open(encoding="utf-8") as handle:
        for number, line in enumerate(handle, 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
                if not isinstance(row, dict):
                    raise ValueError("expected a JSON object")
                control_id = require_text(row.get("id"), "id")
                if control_id in seen:
                    raise ValueError(f"repeated control ID {control_id}")
                apply(row)
                seen.add(control_id)
            except (KeyError, TypeError, ValueError) as exc:
                raise ValueError(f"{path}:{number}: {exc}") from exc
    if not seen:
        raise ValueError("empty batch")


def record(db, args, version):
    def save(row):
        result = validated_result(db, row, version)
        control_id = row["id"]
        previous = db.execute("SELECT result FROM controls WHERE id=?", (control_id,)).fetchone()
        if previous is None:
            raise ValueError(f"unknown control ID {control_id}")
        if previous[0] == result:
            return
        if "carry_forward" in row:
            baseline.verify_proposal(db, row, row["carry_forward"])
        if previous[0] is not None and not args.replace:
            raise ValueError(f"{control_id} already recorded; use --replace for a correction")
        db.execute("UPDATE controls SET result=? WHERE id=?", (result, control_id))
        if version == "2":
            db.execute("DELETE FROM second_pass WHERE id=?", (control_id,))

    process_batch(args.batch, save)


def review_queue(db, metadata):
    rows = db.execute("""SELECT c.source_record, c.result, s.review FROM controls c
        LEFT JOIN second_pass s ON c.id=s.id WHERE c.result IS NOT NULL ORDER BY c.id""")
    for control, result, review in rows:
        decision = json.loads(result)
        if not matrix.needs_review(decision):
            continue
        digest = matrix.decision_digest(metadata, result, db)
        if review is not None and json.loads(review).get("decision_sha256") == digest:
            continue
        yield {"id": decision["id"], "decision_sha256": digest, "control": json.loads(control),
               "decision": decision, "actions": actions.linked_actions(db, decision),
               "artifact_records": evidence.linked_artifacts(db, decision)}


def review(db, args, metadata):
    def save(row):
        exact_fields(row, REVIEW_FIELDS)
        for field in REVIEW_FIELDS:
            row[field] = require_text(row[field], field)
        control_id = row["id"]
        saved = db.execute("SELECT result FROM controls WHERE id=?", (control_id,)).fetchone()
        if not saved or not saved[0] or not matrix.needs_review(json.loads(saved[0])):
            raise ValueError(f"{control_id} has no recorded decision requiring a second pass")
        if matrix.decision_digest(metadata, saved[0], db) != row["decision_sha256"]:
            raise ValueError(f"{control_id} decision changed or belongs to another baseline; read review-queue again")
        assessment = encoded(row)
        old = db.execute("SELECT review FROM second_pass WHERE id=?", (control_id,)).fetchone()
        if old:
            if old[0] == assessment:
                return
            if not args.replace:
                raise ValueError(f"{control_id} already reviewed; use --replace to correct the notes")
        db.execute("INSERT OR REPLACE INTO second_pass VALUES (?,?)", (control_id, assessment))

    process_batch(args.batch, save)


def progress(db, metadata):
    version = schema(metadata)
    statuses = Counter()
    applicability = Counter()
    linked_findings = set()
    linked_requests = set()
    for result, in db.execute("SELECT result FROM controls"):
        if result:
            decision = json.loads(result)
            statuses[decision["status"]] += 1
            if version == "2":
                applicability[decision["assessed_applicability"]] += 1
                linked_findings.update(actions.linked_ids(decision, "finding_ids"))
                linked_requests.update(actions.linked_ids(decision, "request_ids"))
        else:
            statuses["pending"] += 1
    summary = {"snapshot": metadata["snapshot"], "edition": metadata["edition"],
               "controls": sum(statuses.values()), "counts": dict(sorted(statuses.items())),
               "assessment_schema": version}
    pending = statuses["pending"]
    if version == "2":
        reviews = sum(1 for _ in review_queue(db, metadata))
        summary.update(applicability_counts=dict(sorted(applicability.items())), second_pass_pending=reviews,
                       linked_findings=len(linked_findings), linked_requests=len(linked_requests))
        pending += reviews
    else:
        summary["legacy"] = "Five-field assessments; structured applicability, evidence boundaries and second passes were not recorded."
    print(json.dumps(summary, ensure_ascii=False))
    return pending


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    def command(name, help_text):
        sub = commands.add_parser(name, help=help_text)
        sub.add_argument("db", type=Path)
        return sub

    init = commands.add_parser("init", help="create or resume a ledger for an exact index and snapshot")
    init.add_argument("catalog", type=Path)
    init.add_argument("db", type=Path)
    init.add_argument("--snapshot", required=True)
    init.add_argument("--scope", type=Path, help="pinned inventory; new ledgers default to the sibling scope.jsonl")
    init.add_argument("--ids", nargs="+", help="restrict an explicitly scoped review to these IDs")
    pending = command("pending", "show outstanding control IDs")
    pending.add_argument("--topic", help="exact topic label")
    queue = command("review-queue", "show unreviewed gap, evidenced and not-applicable decisions")
    for sub in (pending, queue):
        sub.add_argument("--limit", type=int, default=10)
    for name, desc in [("record", "record control decisions"), ("review", "record second-pass conclusions"),
                       ("actions", "define shared findings and evidence requests")]:
        sub = command(name, desc)
        sub.add_argument("batch", type=Path)
        sub.add_argument("--replace", action="store_true", help="deliberately replace an existing record")
        if name == "actions":
            sub.add_argument("--editorial", action="store_true", help="record a wording-only correction with --replace")
    history = command("action-history", "show revisions to findings and evidence requests")
    history.add_argument("--id", help="restrict history to one action ID")
    artifacts = command("artifacts", "register supplied external evidence by immutable ID")
    artifacts.add_argument("batch", type=Path)
    artifacts.add_argument("--artifact-root", type=Path, help="directory containing retained redacted evidence files")
    command("artifact-list", "list the external evidence register")
    register = command("action-list", "list shared actions with linked controls")
    register.add_argument("--kind", choices=["finding", "request"])
    register.add_argument("--csv", type=Path, help="write a new CSV register")
    command("check", "return 1 for outstanding controls or required second passes")
    report = command("export", "write every in-scope control to a new CSV or XLSX matrix")
    report.add_argument("matrix", type=Path)
    report.add_argument("--components", type=Path, help="also write filterable component rows to a new CSV")
    check = command("reconcile", "compare deliverables with the pinned catalogue, ledger and references")
    check.add_argument("catalog", type=Path)
    check.add_argument("matrices", type=Path, nargs="+")
    check.add_argument("--scope", type=Path, help="path inventory pinned by init (required for structured reviews)")
    check.add_argument("--components", type=Path, help="verify a separate CSV of component rows")
    check.add_argument("--artifact-root", type=Path, help="directory containing retained redacted evidence files")
    args = parser.parse_args()
    if args.command in {"pending", "review-queue"} and not 1 <= args.limit <= 50:
        parser.error("--limit must be between 1 and 50")

    writes = {"actions", "artifacts", "record", "review"}
    mode = "rwc" if args.command == "init" else "rw" if args.command in writes else "ro"
    uri = args.db.resolve().as_uri() + "?mode=" + mode
    with closing(sqlite3.connect(uri, uri=True)) as db, db:
        if args.command == "init":
            initialise(db, args)
        else:
            db.execute("BEGIN IMMEDIATE" if args.command in writes else "BEGIN")
        metadata = dict(db.execute("SELECT * FROM metadata"))
        version = schema(metadata)
        structured_commands = {"actions", "action-list", "action-history", "artifacts", "artifact-list",
                               "review", "review-queue"}
        if args.command in structured_commands and version != "2":
            raise ValueError(f"{args.command} needs a structured ledger; initialise a fresh review to reassess legacy records")
        if args.command == "record":
            record(db, args, version)
        elif args.command == "actions":
            actions.record_actions(db, args.batch, args.replace, args.editorial)
        elif args.command == "artifacts":
            evidence.record_artifacts(db, args.batch, args.artifact_root)
        elif args.command == "review":
            review(db, args, metadata)
        outstanding = progress(db, metadata)
        if args.command == "pending":
            rows = db.execute("""SELECT id,topic,section FROM controls WHERE result IS NULL
                                 AND (? IS NULL OR topic=?) ORDER BY id LIMIT ?""",
                              (args.topic, args.topic, args.limit))
            for control_id, topic, section in rows:
                print(json.dumps({"id": control_id, "topic": topic, "section": section}, ensure_ascii=False))
        elif args.command == "review-queue":
            for row in itertools.islice(review_queue(db, metadata), args.limit):
                print(json.dumps(row, ensure_ascii=False))
        elif args.command == "action-list":
            actions.list_actions(db, args.kind, args.csv)
        elif args.command == "action-history":
            for item in actions.action_history(db, args.id):
                print(json.dumps(item, ensure_ascii=False))
        elif args.command == "artifact-list":
            for item in evidence.artifact_rows(db):
                print(json.dumps(item, ensure_ascii=False))
        elif args.command == "export":
            matrix.export(db, args.matrix, args.components)
        elif args.command == "reconcile":
            if version == "2":
                if not args.scope:
                    parser.error("structured reviews require --scope PATH for reconciliation")
                for result, in db.execute("SELECT result FROM controls WHERE result IS NOT NULL"):
                    validated_result(db, json.loads(result), version)
                print(json.dumps(evidence.verify_evidence(db, args.scope, args.artifact_root)))
            elif args.scope:
                raise ValueError("legacy references are free text and cannot be verified against --scope; omit it to compare matrices only")
            print(json.dumps(matrix.reconcile(db, args.catalog, args.matrices, args.components), ensure_ascii=False))
        elif args.command == "check" and outstanding:
            return 1
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, KeyError, TypeError, OSError, sqlite3.Error) as error:
        sys.exit(f"coverage: {error}")
