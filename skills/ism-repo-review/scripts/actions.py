"""Shared remediation findings and evidence requests for an assessment ledger."""

import csv
import json
import os
import re
import tempfile
from collections import defaultdict


FIELDS = ("id", "kind", "title", "owner", "action")
LINK_FIELDS = {"finding": "finding_ids", "request": "request_ids"}


def init_actions(db):
    db.execute("""CREATE TABLE actions (
        id TEXT PRIMARY KEY, kind TEXT NOT NULL, title TEXT NOT NULL,
        owner TEXT NOT NULL, action TEXT NOT NULL
    )""")
    init_history(db)


def init_history(db):
    db.execute("""CREATE TABLE IF NOT EXISTS action_revisions (
        id TEXT NOT NULL REFERENCES actions(id), revision INTEGER NOT NULL,
        change TEXT NOT NULL, recorded_at TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
        kind TEXT NOT NULL, title TEXT NOT NULL, owner TEXT NOT NULL, action TEXT NOT NULL,
        reopened_controls TEXT NOT NULL DEFAULT '[]', PRIMARY KEY (id, revision)
    )""")


def has_history(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='action_revisions'").fetchone()


def action_id(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", value):
        raise ValueError("action IDs must use letters, digits, periods, hyphens or underscores")
    return value


def linked_ids(decision, field):
    keys = set(decision.get(field, []))
    for component in decision.get("component_results", []):
        keys.update(component.get(field, []))
    return sorted(keys)


def linked_actions(db, decision):
    records = []
    for field in LINK_FIELDS.values():
        for key in linked_ids(decision, field):
            row = db.execute("SELECT id,kind,title,owner,action FROM actions WHERE id=?", (key,)).fetchone()
            if row is None:
                raise ValueError(f"unregistered action ID {key}")
            records.append(dict(zip(FIELDS, row)))
    return records


def material_revisions(db, decision):
    """Bind reviews to immutable substantive snapshots, preserving pre-history signatures."""
    keys = sorted(set(linked_ids(decision, "finding_ids")) | set(linked_ids(decision, "request_ids")))
    if not keys or not has_history(db):
        return []
    versions = []
    for key in keys:
        snapshot = db.execute(
            """SELECT id,revision,kind,title,owner,action FROM action_revisions
               WHERE id=? AND change IN ('created','material') ORDER BY revision DESC LIMIT 1""", (key,)
        ).fetchone()
        if snapshot is not None:
            versions.append(snapshot)
    return versions


def signed_links(db):
    linked = defaultdict(list)
    for cid, raw in db.execute("""SELECT c.id,c.result FROM controls c
                                  JOIN second_pass s ON s.id=c.id ORDER BY c.id"""):
        decision = json.loads(raw)
        for field in LINK_FIELDS.values():
            for key in linked_ids(decision, field):
                linked[key].append(cid)
    return linked


def action_history(db, key=None):
    """Yield register snapshots; a pre-history ledger only attests its current contents."""
    if key is not None:
        action_id(key)
        if not db.execute("SELECT 1 FROM actions WHERE id=?", (key,)).fetchone():
            raise ValueError(f"unknown action ID {key}")
    if not has_history(db):
        for record in db.execute("""SELECT id,kind,title,owner,action FROM actions
                                    WHERE (? IS NULL OR id=?) ORDER BY id""", (key, key)):
            yield dict(zip(FIELDS, record), revision=1, change="baseline", recorded_at=None, reopened_controls=[])
        return
    for record in db.execute("""SELECT id,kind,title,owner,action,revision,change,recorded_at,reopened_controls
                                FROM action_revisions WHERE (? IS NULL OR id=?) ORDER BY id,revision""", (key, key)):
        item = dict(zip((*FIELDS, "revision", "change", "recorded_at"), record[:-1]))
        yield dict(item, reopened_controls=json.loads(record[-1]))


def record_actions(db, path, replace=False, editorial=False):
    if editorial and not replace:
        raise ValueError("--editorial requires --replace")
    # Seed the last known state of an older register, without inventing a recording date.
    if not has_history(db):
        init_history(db)
    db.execute("""INSERT INTO action_revisions (id,kind,title,owner,action,revision,change,recorded_at)
                  SELECT id,kind,title,owner,action,1,'baseline',NULL FROM actions a
                  WHERE NOT EXISTS (SELECT 1 FROM action_revisions r WHERE r.id=a.id)""")
    signed = None
    reopened = set()
    seen = set()
    with path.open(encoding="utf-8") as handle:
        for number, line in enumerate(handle, 1):
            if not line.strip():
                continue
            try:
                item = json.loads(line)
                if not isinstance(item, dict) or set(item) != set(FIELDS):
                    raise ValueError("expected fields " + ", ".join(FIELDS))
                for field in FIELDS:
                    if not isinstance(item[field], str) or not item[field].strip():
                        raise ValueError(f"{field} must be non-empty text")
                    item[field] = item[field].strip()
                key = action_id(item["id"])
                if key in seen or item["kind"] not in LINK_FIELDS:
                    raise ValueError(f"duplicate ID or invalid kind for {key}")
                seen.add(key)
                values = tuple(item[field] for field in FIELDS)
                previous = db.execute("SELECT id,kind,title,owner,action FROM actions WHERE id=?", (key,)).fetchone()
                if previous is None:
                    if editorial:
                        raise ValueError(f"{key}: a new action cannot be an editorial correction")
                    db.execute("INSERT INTO actions VALUES (?,?,?,?,?)", values)
                    revision = 1
                    change = "created"
                    affected = []
                elif previous == values:
                    continue
                else:
                    if previous[1] != item["kind"]:
                        raise ValueError(f"{key} already identifies a {previous[1]}")
                    if not replace:
                        raise ValueError(f"{key} already recorded; use --replace for a correction")
                    if editorial and item["owner"] != previous[3]:
                        raise ValueError(f"{key}: an ownership change requires a material replacement")
                    revision, = db.execute("SELECT MAX(revision)+1 FROM action_revisions WHERE id=?", (key,)).fetchone()
                    change = "editorial" if editorial else "material"
                    affected = []
                    if not editorial:
                        if signed is None:
                            signed = signed_links(db)
                        affected = signed[key]
                        reopened.update(affected)
                    db.execute("UPDATE actions SET title=?,owner=?,action=? WHERE id=?",
                               (item["title"], item["owner"], item["action"], key))
                db.execute("""INSERT INTO action_revisions
                              (id,kind,title,owner,action,revision,change,reopened_controls)
                              VALUES (?,?,?,?,?,?,?,?)""", (*values, revision, change, json.dumps(affected)))
            except ValueError as error:
                raise ValueError(f"{path}:{number}: {error}") from error
    if not seen:
        raise ValueError("empty action batch")
    if reopened:
        db.executemany("DELETE FROM second_pass WHERE id=?", [(cid,) for cid in sorted(reopened)])


def validate_links(db, row, control_id=None):
    for kind, field in LINK_FIELDS.items():
        keys = row.get(field)
        if not isinstance(keys, list):
            raise ValueError(f"{field} must be a list of registered IDs")
        row[field] = sorted({action_id(key) for key in keys})
        for key in row[field]:
            if not db.execute("SELECT 1 FROM actions WHERE id=? AND kind=?", (key, kind)).fetchone():
                raise ValueError(f"{control_id or row['id']}: unregistered {kind} ID {key}")
    if row["status"] == "gap" and not row["finding_ids"]:
        raise ValueError("a gap must link to a finding")
    if row["status"] in {"external", "unknown"} and not row["request_ids"]:
        raise ValueError(f"{row['status']} must link to an evidence request")


def list_actions(db, kind=None, csv_path=None):
    linked = defaultdict(list)
    for cid, raw in db.execute("SELECT id,result FROM controls WHERE result IS NOT NULL ORDER BY id"):
        decision = json.loads(raw)
        for field in LINK_FIELDS.values():
            for key in linked_ids(decision, field):
                linked[key].append(cid)
    rows = []
    for record in db.execute("SELECT id,kind,title,owner,action FROM actions ORDER BY kind,id"):
        item = dict(zip(FIELDS, record))
        if item["id"] in linked and (kind is None or kind == item["kind"]):
            item["control_ids"] = linked[item["id"]]
            rows.append(item)
    if csv_path is None:
        for item in rows:
            print(json.dumps(item, ensure_ascii=False))
        return
    with tempfile.NamedTemporaryFile(dir=csv_path.parent, mode="w", encoding="utf-8", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=(*FIELDS, "control_ids"))
        writer.writeheader()
        for item in rows:
            fields = dict(item, control_ids=" ".join(item["control_ids"]))
            # Treat register text as data even when opened in a spreadsheet.
            writer.writerow({key: "'" + value if value.lstrip().startswith(("=", "+", "-", "@")) else value
                             for key, value in fields.items()})
        output.flush()
        os.link(output.name, csv_path)
