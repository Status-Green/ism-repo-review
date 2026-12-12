import csv
import hashlib
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
import zipfile
from xml.etree import ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" / "ism-repo-review" / "scripts"))
import matrix


class MatrixTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.executescript("""
            CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT);
            CREATE TABLE controls (id TEXT PRIMARY KEY, topic TEXT, section TEXT, source_record TEXT, result TEXT);
            CREATE TABLE second_pass (id TEXT PRIMARY KEY, review TEXT);
        """)
        controls = [{"id": f"ISM-000{i}", "guideline": "Guideline", "section": "Section",
                     "topic": "Topic", "statement": "Statement", "revision": "0", "updated": "Dec-26",
                     "applicability": dict.fromkeys(matrix.MARKINGS, "Yes"), "source_row": i + 1}
                    for i in (1, 2)]
        self.catalog = self.root / "catalog.json"
        provenance = dict(edition="Example", source="https://example.invalid/a", sha256="f" * 64)
        self.catalog.write_text(json.dumps(dict(**provenance, controls=controls)), encoding="utf-8")
        self.metadata = dict(**provenance, index_sha256=hashlib.sha256(self.catalog.read_bytes()).hexdigest(),
                             control_scope="whole catalogue", snapshot="snap", assessment_schema="2",
                             scope_sha256="d" * 64)
        self.db.executemany("INSERT INTO metadata VALUES (?,?)", self.metadata.items())
        for c in controls:
            self.db.execute("INSERT INTO controls VALUES (?,?,?,?,NULL)",
                            (c["id"], c["topic"], c["section"], json.dumps(c)))
        self.result = dict(id="ISM-0001", status="gap", basis="=formula-like text\r\n_x1234_ literal",
                           observed=[dict(path="app.py", start=4)], expected="Owner evidence",
                           assessed_applicability="conditional", evidence_boundary="source-design",
                           component="sender", configuration="permitted-option", condition="when enabled",
                           finding_ids=["F-1"], request_ids=["R-1"])
        decision = json.dumps(self.result)
        self.db.execute("UPDATE controls SET result=? WHERE id='ISM-0001'", (decision,))
        review = dict(id="ISM-0001", decision_sha256=matrix.decision_digest(self.metadata, decision),
                      subject="subject", entry_point="entry", alternative_paths="other",
                      external_ownership="owner")
        self.db.execute("INSERT INTO second_pass VALUES (?,?)", ("ISM-0001", json.dumps(review)))

    def test_structured_round_trip_and_csv_reorder(self):
        targets = [self.root / "matrix.csv", self.root / "matrix.xlsx"]
        for target in targets:
            matrix.export(self.db, target)
        with targets[0].open(newline="") as stream:
            header, first, pending = list(csv.reader(stream))
        self.assertEqual(first[header.index("control_TS")], "Yes")
        self.assertEqual(first[header.index("basis")], "'" + self.result["basis"])
        self.assertEqual(first[header.index("second_pass_status")], "reviewed")
        self.assertEqual(json.loads(first[header.index("observed")]), self.result["observed"])
        self.assertEqual(pending[header.index("status")], "pending")
        with targets[0].open("w", newline="") as stream:
            csv.writer(stream).writerows((header, pending, first))
        self.assertEqual(matrix.reconcile(self.db, self.catalog, targets)["controls"], 2)
        for col in ["control_TS", "condition", "request_ids", "second_pass_review", "snapshot"]:
            with self.subTest(col=col):
                changed = first.copy()
                changed[header.index(col)] = "changed"
                with targets[0].open("w", newline="") as stream:
                    csv.writer(stream).writerows((header, pending, changed))
                with self.assertRaisesRegex(ValueError, col):
                    matrix.reconcile(self.db, self.catalog, targets)

    def test_rejects_formula_with_correct_cached_value(self):
        path = self.root / "matrix.xlsx"
        matrix.export(self.db, path)
        forged = self.root / "changed.xlsx"
        with zipfile.ZipFile(path) as book, zipfile.ZipFile(forged, "w") as out:
            for part in book.namelist():
                data = book.read(part)
                if part == "xl/worksheets/sheet1.xml":
                    sheet = ET.fromstring(data)
                    cell = sheet.find(".//" + matrix.MAIN + "c[@r='A2']")
                    ET.SubElement(cell, matrix.MAIN + "f").text = '"ISM-0001"'
                    data = ET.tostring(sheet)
                out.writestr(part, data)
        with self.assertRaisesRegex(ValueError, "formula"):
            matrix.reconcile(self.db, self.catalog, [forged])

    def test_rejects_ledger_drift_and_stale_review(self):
        path = self.root / "matrix.csv"
        matrix.export(self.db, path)
        self.db.execute("UPDATE controls SET topic='wrong'")
        with self.assertRaisesRegex(ValueError, "pinned catalogue"):
            matrix.reconcile(self.db, self.catalog, [path])
        self.db.execute("UPDATE controls SET topic='Topic'")
        self.db.execute("UPDATE metadata SET value='moved' WHERE key='snapshot'")
        with self.assertRaisesRegex(ValueError, "second pass"):
            matrix.reconcile(self.db, self.catalog, [path])

    def test_unsupported_excel_cell_leaves_no_partial_output(self):
        self.db.execute("DELETE FROM second_pass")
        self.result["basis"] = "x" * max(32768, csv.field_size_limit() + 1)
        self.db.execute("UPDATE controls SET result=? WHERE id='ISM-0001'", (json.dumps(self.result),))
        path = self.root / "matrix.xlsx"
        with self.assertRaisesRegex(ValueError, "Excel text limit"):
            matrix.export(self.db, path)
        self.assertFalse(path.exists())
        csv_path = self.root / "matrix.csv"
        matrix.export(self.db, csv_path)
        self.assertEqual(matrix.reconcile(self.db, self.catalog, [csv_path])["controls"], 2)
