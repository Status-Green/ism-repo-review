"""Regression checks for resumable ledgers, shared references and second-pass decisions."""

import csv
import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest


CLI = Path(__file__).resolve().parents[1] / "skills" / "ism-repo-review" / "scripts" / "coverage.py"


class LedgerFixture(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.run_dir = Path(temp.name)
        self.scope = self.run_dir / "scope.jsonl"
        self.scope.write_text(json.dumps({"format": 1, "root": temp.name, "depth": 2, "revision": None}) + "\n")
        self.db = self.run_dir / "review.db"
        self.catalog = self.run_dir / "catalog.json"
        self.batch = self.run_dir / "batch.jsonl"
        self.ids = ["ISM-0001", "ISM-0002", "ISM-0003"]
        self.controls = [{"id": cid, "topic": "Peer authentication", "section": "Transport",
                          "revision": "1", "statement": "Authenticate the peer."} for cid in self.ids]
        self.catalog.write_text(json.dumps({"edition": "fixture", "source": "official fixture",
                                            "sha256": "a" * 64, "controls": self.controls}))

    def cli(self, *args, expected=0):
        result = subprocess.run([sys.executable, str(CLI), *map(str, args)], capture_output=True, text=True)
        self.assertEqual(result.returncode, expected, (args, result.stdout, result.stderr))
        return result

    def write(self, *entries):
        self.batch.write_text("".join(json.dumps(row) + "\n" for row in entries))
        return self.batch

    def start(self):
        self.cli("init", self.catalog, self.db, "--snapshot", "test revision", "--scope", self.scope)
        actions = [
            dict(id="F-auth", kind="finding", owner="Platform", title="Mandatory peer checks",
                 action="Require verification across both transports."),
            dict(id="R-config", kind="request", owner="Operator", title="Effective TLS settings",
                 action="Supply redacted endpoint policy and a sample verified session."),
        ]
        self.cli("actions", self.db, self.write(*actions))

    def decision(self, cid, **changes):
        row = dict(id=cid, status="gap", basis="The optional transport accepts an unverified peer.",
                   observed=[{"artifact": "Transport specification, section 3"}],
                   expected="Both clients reject an unverified peer.",
                   assessed_applicability="conditional", evidence_boundary="source-design",
                   component="Reporting service", configuration="permitted-option",
                   condition="When the secondary transport is enabled.", finding_ids=["F-auth"], request_ids=[])
        return {**row, **changes}


class LedgerTest(LedgerFixture):
    def test_atomic_links_retries_and_distinct_counts(self):
        self.start()
        first = self.decision(self.ids[0])
        second = self.decision(self.ids[1], finding_ids=["R-config"])
        self.cli("record", self.db, self.write(first, second), expected=1)
        empty = json.loads(self.cli("check", self.db, expected=1).stdout)
        self.assertEqual(empty["counts"], {"pending": 3})
        second["finding_ids"] = ["F-auth", "F-auth"]
        third = self.decision(self.ids[2], status="external", assessed_applicability="applicable",
                              evidence_boundary="external", configuration="unknown",
                              condition="Every deployment.", observed=[], finding_ids=[], request_ids=["R-config"])
        self.write(first, second, third)
        self.cli("record", self.db, self.batch)
        self.cli("record", self.db, self.batch)
        progress = json.loads(self.cli("check", self.db, expected=1).stdout)
        self.assertEqual(progress["counts"], {"gap": 2, "external": 1})
        self.assertEqual(progress["applicability_counts"], {"conditional": 2, "applicable": 1})
        self.assertEqual(progress["linked_findings"], 1)
        self.assertEqual(progress["linked_requests"], 1)
        self.assertEqual(progress["second_pass_pending"], 2)
        listed = self.cli("action-list", self.db, "--kind", "finding").stdout.splitlines()
        self.assertEqual(json.loads(listed[1])["control_ids"], self.ids[:2])

    def test_reviews_follow_current_decisions_and_batches_roll_back(self):
        self.start()
        decisions = [self.decision(self.ids[0]), self.decision(self.ids[1], status="evidenced", finding_ids=[]),
                     self.decision(self.ids[2], status="not-applicable", assessed_applicability="not-applicable",
                                   finding_ids=[])]
        self.cli("record", self.db, self.write(*decisions))
        queue = [json.loads(line) for line in self.cli("review-queue", self.db).stdout.splitlines()[1:]]
        self.assertEqual([q["id"] for q in queue], self.ids)
        reviews = [dict(id=q["id"], decision_sha256=q["decision_sha256"], subject="Reviewed the peer endpoint.",
                        entry_point="Checked the client factory.", alternative_paths="Checked both transports.",
                        external_ownership="The operator accounts for TLS termination.") for q in queue]
        self.cli("review", self.db, self.write(reviews[0], {**reviews[1], "external_ownership": ""}), expected=1)
        self.assertEqual(json.loads(self.cli("check", self.db, expected=1).stdout)["second_pass_pending"], 3)
        self.cli("review", self.db, self.write(*reviews))
        self.cli("review", self.db, self.batch)
        self.cli("record", self.db, self.write(*decisions), "--replace")
        self.cli("check", self.db)
        corrected = {**decisions[0], "component": "Archive client"}
        self.cli("record", self.db, self.write(corrected), "--replace")
        self.assertEqual(json.loads(self.cli("check", self.db, expected=1).stdout)["second_pass_pending"], 1)
        self.cli("review", self.db, self.write(reviews[0]), expected=1)
        new_queue = [json.loads(line) for line in self.cli("review-queue", self.db).stdout.splitlines()[1:]]
        self.assertEqual([q["id"] for q in new_queue], self.ids[:1])
        self.assertNotEqual(new_queue[0]["decision_sha256"], reviews[0]["decision_sha256"])
        self.assertEqual(new_queue[0]["decision"]["component"], "Archive client")

    def test_legacy_resume_record_and_export_preserve_historical_fields(self):
        # Use the published v1 schema. No structured applicability or retrospective review was stored.
        metadata = dict(edition="fixture", source="official fixture", sha256="a" * 64,
                        index_sha256=hashlib.sha256(self.catalog.read_bytes()).hexdigest(),
                        snapshot="test revision", control_scope="whole catalogue")
        db = sqlite3.connect(self.db)
        with db:
            db.execute("CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
            db.executemany("INSERT INTO metadata VALUES (?,?)", metadata.items())
            db.execute("CREATE TABLE controls (id TEXT PRIMARY KEY,topic TEXT,section TEXT,source_record TEXT,result TEXT)")
            db.executemany("INSERT INTO controls VALUES (?,?,?,?,NULL)",
                           [(c["id"], c["topic"], c["section"], json.dumps(c)) for c in self.controls])
        db.close()
        self.cli("init", self.catalog, self.db, "--snapshot", "test revision")
        old = [dict(id=cid, status="external", basis="Held by the operator.", observed=[],
                    expected="Obtain the deployment records.") for cid in self.ids]
        self.cli("record", self.db, self.write(*old))
        self.assertEqual(json.loads(self.cli("check", self.db).stdout)["assessment_schema"], "1")
        matrix = self.run_dir / "out.csv"
        self.cli("export", self.db, matrix)
        with matrix.open(newline="") as handle:
            reader = csv.DictReader(handle)
            self.assertEqual([row["id"] for row in reader], self.ids)
            self.assertNotIn("assessed_applicability", reader.fieldnames)
        self.cli("reconcile", self.db, self.catalog, matrix)
        self.cli("review-queue", self.db, expected=1)


if __name__ == "__main__":
    unittest.main()
