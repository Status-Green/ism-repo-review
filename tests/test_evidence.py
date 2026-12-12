import hashlib
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" / "ism-repo-review" / "scripts"))
from evidence import normalize_observed, verify_evidence


class EvidenceTests(unittest.TestCase):
    def test_normalize_order_and_equivalent_locations(self):
        refs = [{"path": "./source file", "start": 2, "end": 2}, {"artifact": " local test "},
                {"path": "source file", "start": 2}, {"artifact": "local test"}]
        self.assertEqual(normalize_observed(refs),
                         [{"path": "source file", "start": 2}, {"artifact": "local test"}])

    def test_invalid_references_fail_before_recording(self):
        invalid = [{"path": "../outside"}, {"path": "/outside"}, {"path": "C:/outside"},
                   {"path": "a", "end": 4}, {"path": "a", "start": True},
                   {"path": "a", "start": 3, "end": 2}, {"path": "a", "symbol": "x\ny"},
                   {"path": "a", "artifact": "b"}, {"artifact": ""}, "legacy free text"]
        for reference in invalid:
            with self.subTest(reference=reference), self.assertRaises(ValueError):
                normalize_observed([reference])

    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name).resolve()
        self.source = self.root / "lib" / "example.txt"
        self.source.parent.mkdir()
        self.source.write_bytes(b"alpha\r\nbeta\nlast")
        self.scope = self.root / "scope.jsonl"
        content = [{"format": 1, "root": str(self.root)},
                   {"path": "lib/example.txt", "kind": "file",
                    "sha256": hashlib.sha256(self.source.read_bytes()).hexdigest()}]
        self.scope.write_bytes("".join(json.dumps(row) + "\n" for row in content).encode())
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.execute("CREATE TABLE controls (id TEXT, result TEXT)")
        self.db.execute("CREATE TABLE metadata (key TEXT,value TEXT)")
        self.db.execute("INSERT INTO metadata VALUES ('scope_sha256',?)",
                        (hashlib.sha256(self.scope.read_bytes()).hexdigest(),))

    def put(self, refs):
        self.db.execute("DELETE FROM controls")
        self.db.execute("INSERT INTO controls VALUES ('ISM-0001',?)", (json.dumps({"observed": refs}),))

    def test_verifies_pinned_locations_and_marks_separate_artifacts(self):
        self.put([{"path": "lib/example.txt"}, {"path": "lib/example.txt", "start": 2, "symbol": "beta"},
                  {"path": "lib/example.txt", "start": 3, "end": 3}, {"artifact": "test A, passed"}])
        self.assertEqual(verify_evidence(self.db, self.scope),
                         {"verified_files": 1, "verified_citations": 3, "artifact_citations": 1})
        self.source.write_bytes(b"modified\n")
        with self.assertRaisesRegex(ValueError, "pinned file digest"):
            verify_evidence(self.db, self.scope)

    def test_range_or_symbol_outside_cited_location(self):
        for extra, msg in [({"start": 4}, "exceeds"), ({"start": 1, "symbol": "beta"}, "absent")]:
            with self.subTest(extra=extra):
                self.put([{"path": "lib/example.txt", **extra}])
                with self.assertRaisesRegex(ValueError, msg):
                    verify_evidence(self.db, self.scope)

    def test_rejects_unknown_and_substituted_paths(self):
        self.put([{"path": "lib/untracked"}])
        with self.assertRaisesRegex(ValueError, "in the pinned inventory"):
            verify_evidence(self.db, self.scope)
        self.put([{"path": "lib/example.txt"}])
        renamed = self.root / "elsewhere"
        self.source.parent.rename(renamed)
        self.source.parent.symlink_to(renamed, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "symlink"):
            verify_evidence(self.db, self.scope)

    def test_changed_inventory_fails_even_with_no_repo_citations(self):
        self.put([{"artifact": "test A, passed"}])
        with self.scope.open("ab") as file:
            file.write(b'{"path":"new","kind":"file"}\n')
        with self.assertRaisesRegex(ValueError, "inventory differs"):
            verify_evidence(self.db, self.scope)
