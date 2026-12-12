"""Regression checks for reusable external evidence and retained redacted files."""

import hashlib
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" / "ism-repo-review" / "scripts"))
import evidence


class ArtifactTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.scope = self.root / "scope.jsonl"
        self.scope.write_text(json.dumps({"format": 1, "root": str(self.root)}) + "\n")
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.execute("CREATE TABLE controls (id TEXT, result TEXT)")
        self.db.execute("CREATE TABLE metadata (key TEXT, value TEXT)")
        self.db.execute("INSERT INTO metadata VALUES ('scope_sha256',?)",
                        (hashlib.sha256(self.scope.read_bytes()).hexdigest(),))
        self.db.commit()
        self.record = dict(id="A-IdP", kind="configuration", issuer="Identity team",
                           source="Service desk, attestation 389", environment="Production",
                           date="2026-12-11", period_start="2026-12-10", period_end="2026-12-10")
        self.ref = {"artifact_id": "A-IdP"}

    def register(self, *records, retained=False):
        batch = self.root / "artifacts.jsonl"
        batch.write_text("".join(json.dumps(row) + "\n" for row in records))
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            evidence.record_artifacts(self.db, batch, self.root if retained else None)

    def test_reuse_and_immutable_metadata(self):
        self.assertEqual(list(evidence.artifact_rows(self.db)), [])
        with self.assertRaisesRegex(ValueError, "unregistered artifact ID"):
            evidence.normalize_observed([self.ref], self.db)
        self.register(self.record)
        self.register(self.record)
        self.assertEqual(evidence.normalize_observed([self.ref, self.ref], self.db), [self.ref])
        operating = {**self.record, "id": "A-events", "kind": "operating-record"}
        with self.assertRaisesRegex(ValueError, "new artifact ID"):
            self.register(operating, {**self.record, "issuer": "Development team"})
        self.assertEqual(list(evidence.artifact_rows(self.db)), [self.record])
        self.register(operating)
        decision = {"observed": [self.ref], "component_results": [
            {"observed": [self.ref, {"artifact_id": "A-events"}, {"artifact": "Old citation"}]}]}
        self.assertEqual(evidence.linked_artifacts(self.db, decision), [self.record, operating])
        self.db.executemany("INSERT INTO controls VALUES (?,?)",
                            [(str(index), json.dumps(decision)) for index in (1, 2)])
        summary = evidence.verify_evidence(self.db, self.scope)
        self.assertEqual(summary["registered_artifact_citations"], 6)
        self.assertEqual(summary["registered_artifacts"], 2)
        self.assertEqual(summary["verified_retained_files"], 0)
        self.assertEqual(summary["artifact_citations"], 8)

    def test_rejects_invalid_metadata_and_unsafe_or_missing_retained_file(self):
        source = self.root / "copy.txt"
        source.write_bytes(b"redacted")
        (self.root / "shortcut").symlink_to(source)
        invalid = [
            {"kind": "screenshot"}, {"period_start": "2026-12-11"}, {"period_end": "undated"},
            {"date": "2026-02-29"}, {"environment": ""}, {"id": "A\nfile"}, {"source": {}},
            {"retained_path": "/outside"}, {"retained_path": "../other"}, {"retained_path": "shortcut"},
            {"retained_path": "absent"}, {"retained_path": "copy.txt", "sha256": "a" * 64}, {"sha256": "a" * 64},
        ]
        for fields in invalid:
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                self.register({**self.record, **fields}, retained=True)
        with self.assertRaisesRegex(ValueError, "--artifact-root"):
            self.register({**self.record, "retained_path": "copy.txt"})
        self.assertEqual(list(evidence.artifact_rows(self.db)), [])

    def test_rechecks_only_the_cited_retained_copies_by_digest(self):
        source = self.root / "copy.txt"
        source.write_bytes(b"redacted bytes")
        self.record["retained_path"] = "copy.txt"
        self.register(self.record, retained=True)
        digest = hashlib.sha256(source.read_bytes()).hexdigest()
        self.assertEqual(evidence.get_artifact(self.db, "A-IdP")["sha256"], digest)
        self.register({**self.record, "sha256": digest.upper()}, retained=True)
        self.assertNotIn("verified_retained_files", evidence.verify_evidence(self.db, self.scope))
        decision = {"observed": [], "component_results": [{"observed": [self.ref]}]}
        self.db.execute("INSERT INTO controls VALUES ('ISM-1', ?)", (json.dumps(decision),))
        self.db.commit()
        with self.assertRaisesRegex(ValueError, "--artifact-root"):
            evidence.verify_evidence(self.db, self.scope)
        self.assertEqual(evidence.verify_evidence(self.db, self.scope, self.root)["verified_retained_files"], 1)
        source.write_bytes(b"other redacted bytes")
        with self.assertRaisesRegex(ValueError, "registered digest"):
            evidence.verify_evidence(self.db, self.scope, self.root)
        with self.assertRaisesRegex(ValueError, "new artifact ID"):
            self.register(self.record, retained=True)


if __name__ == "__main__":
    unittest.main()
