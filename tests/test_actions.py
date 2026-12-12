import csv
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" / "ism-repo-review" / "scripts"))
import actions


class ActionRegisterTests(unittest.TestCase):
    def test_shared_finding_survives_regrouping_and_keeps_one_entry(self):
        with tempfile.TemporaryDirectory() as tmp, closing(sqlite3.connect(":memory:")) as db:
            root = Path(tmp)
            actions.init_actions(db)
            db.execute("CREATE TABLE controls (id TEXT PRIMARY KEY, result TEXT)")
            item = {"id": "F-TLS", "kind": "finding", "title": "Transport minimum",
                    "owner": "Mail team", "action": "Require the approved version on all senders."}
            batch = root / "actions.jsonl"
            batch.write_text(json.dumps(item) + "\n", encoding="utf-8")
            actions.record_actions(db, batch)
            actions.record_actions(db, batch)
            for cid in ("ISM-0002", "ISM-0001"):
                result = {"id": cid, "status": "gap", "finding_ids": ["F-TLS", "F-TLS"], "request_ids": []}
                actions.validate_links(db, result)
                db.execute("INSERT INTO controls VALUES (?,?)", (cid, json.dumps(result)))
            out = root / "findings.csv"
            actions.list_actions(db, "finding", out)
            with out.open(encoding="utf-8", newline="") as handle:
                self.assertEqual(list(csv.DictReader(handle)), [dict(item, control_ids="ISM-0001 ISM-0002")])

            db.execute("UPDATE controls SET result=NULL")
            unused = root / "after.csv"
            actions.list_actions(db, "finding", unused)
            with unused.open(encoding="utf-8", newline="") as handle:
                self.assertEqual(list(csv.DictReader(handle)), [])
