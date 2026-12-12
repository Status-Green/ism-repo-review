"""Repeat-review comparisons and deliberate carry-forward through the normal ledger CLI."""

import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest


SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "ism-repo-review" / "scripts"
IDS = ["ISM-0001", "ISM-0002", "ISM-0003", "ISM-0004"]


class BaselineTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.old = self.root / "old"
        self.new = self.root / "new"
        self.output = self.root / "proposals.jsonl"
        for directory, ids in ((self.old, IDS[:3]), (self.new, IDS[1:])):
            directory.mkdir()
            self.make_baseline(directory, ids)

    def run_cli(self, script, *args, expected=0):
        result = subprocess.run([sys.executable, str(SCRIPTS / script), *map(str, args)],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, expected, (args, result.stdout, result.stderr))
        return result

    def ledger(self, command, directory, *args, **opts):
        return self.run_cli("coverage.py", command, directory / "review.db", *args, **opts)

    def make_baseline(self, directory, ids):
        new = directory == self.new
        files = {"app.py": "route()\n", "config/defaults.yaml": "version: " + str(int(new)),
                 "src/shared.py": str(int(new))}
        files["src/upload.py" if new else "src/download.py"] = ""
        inventory = [{"format": 1, "root": str(directory), "depth": 2, "revision": directory.name}]
        for name, content in files.items():
            path = directory / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content)
            inventory.append(dict(path=name, area=str(Path(name).parent), index=[], kind="file",
                                  executable=False, sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
        (directory / "scope.jsonl").write_text("".join(json.dumps(row) + "\n" for row in inventory))
        controls = [dict(id=cid, topic="Access", section="Authentication", source_row=i + 5,
                         statement="Check permissions.", revision="1", applicability={
                             key: "Yes" if key == "NC" or new and key == "P" and cid == IDS[2] else "No"
                             for key in ("NC", "OS", "P", "S", "TS")}) for i, cid in enumerate(ids)]
        cat = directory / "catalog.json"
        cat.write_text(json.dumps(dict(edition=directory.name, sha256="a" * 64,
                                       source="ASD fixture", controls=controls)))
        self.run_cli("coverage.py", "init", cat, directory / "review.db", "--snapshot", directory.name,
                     "--scope", directory / "scope.jsonl")

    def decision(self, cid=IDS[1], **changes):
        return dict(dict(id=cid, status="evidenced", basis="The route uses permission checks.",
                         expected="Verify the route checks caller permission.",
                         observed=[dict(path="app.py", start=1, symbol="route")], component="Web",
                         assessed_applicability="applicable", evidence_boundary="source-design",
                         configuration="shipped-default", condition="Every session.",
                         finding_ids=[], request_ids=[]), **changes)

    def write(self, row):
        batch = self.root / "batch.jsonl"
        batch.write_text(json.dumps(row) + "\n")
        return batch

    def baseline(self, operation, *args, expected=0):
        return self.run_cli("baseline.py", operation, self.old / "review.db", self.new / "review.db",
                            "--old-catalog", self.old / "catalog.json", "--new-catalog", self.new / "catalog.json",
                            "--old-scope", self.old / "scope.jsonl", "--new-scope", self.new / "scope.jsonl",
                            *args, expected=expected)

    def propose(self, *ids, expected=0):
        return self.baseline("propose", "--reviewer", "T. Smith", "--basis",
                             "I traced the new endpoint and shared settings for this control.",
                             "--ids", *ids, "--output", self.output, expected=expected)

    def sign(self):
        queue = self.ledger("review-queue", self.old).stdout.splitlines()
        for item in map(json.loads, queue[1:]):
            self.ledger("review", self.old, self.write(dict(id=item["id"], decision_sha256=item["decision_sha256"],
                        subject="Checked subject.", entry_point="Checked route.", alternative_paths="Checked calls.",
                        external_ownership="Examined owner.")))
        return json.loads(queue[1])["decision_sha256"]

    def test_compares_official_fields_shared_paths_new_surfaces_and_component_citations(self):
        row = self.decision(status="partial")
        detail = self.decision(status="partial", component="Worker", observed=[dict(path="src/shared.py")])
        detail.pop("id")
        row["component_results"] = [detail]
        self.ledger("record", self.old, self.write(row))
        report = json.loads(self.baseline("compare", "--shared-path", "src/shared*").stdout)
        self.assertEqual(report["entered_control_scope"], [IDS[3]])
        self.assertEqual(report["left_control_scope"], [IDS[0]])
        controls = {r["id"]: r for r in report["catalogue_changes"]}
        self.assertEqual(controls[IDS[0]]["change"], "removed")
        self.assertEqual(controls[IDS[1]]["change"], "relocated")
        self.assertEqual(controls[IDS[2]]["fields"]["applicability"]["new"]["P"], "Yes")
        self.assertEqual(controls[IDS[3]]["change"], "added")
        paths = {r["path"]: r for r in report["inventory_changes"]}
        self.assertIn("new repository surface", paths["src/upload.py"]["impact_review"])
        self.assertEqual(paths["src/download.py"]["change"], "removed")
        self.assertEqual(paths["src/shared.py"]["cited_by"], [IDS[1]])
        self.assertIn("src/shared.py", report["paths_requiring_impact_review"])
        self.assertIn("possible shared configuration", paths["config/defaults.yaml"]["impact_review"])
        queue = {r["id"]: r for r in report["control_review_queue"]}
        self.assertEqual(queue[IDS[1]]["changed_cited_files"], ["src/shared.py"])
        self.assertEqual(queue[IDS[2]]["changed_official_fields"], ["applicability"])
        self.assertTrue(queue[IDS[3]]["entered_control_scope"])
        self.assertTrue(report["old"]["inventory_pinned"])
        self.assertIn("cited file", self.propose(IDS[1], expected=1).stderr)
        self.assertFalse(self.output.exists())

    def test_proposes_selected_decision_requires_new_review_and_fails_wrong_target(self):
        self.ledger("record", self.old, self.write(self.decision()))
        self.assertIn("second pass", self.propose(IDS[1], expected=1).stderr)
        old_digest = self.sign()
        self.propose(IDS[1])
        row = json.loads(self.output.read_text())
        trace = row["carry_forward"]
        self.assertEqual(trace["reviewer"], "T. Smith")
        self.assertEqual(trace["source"]["snapshot"], "old")
        self.assertEqual(trace["target"]["snapshot"], "new")
        self.assertIsNone(self.get_result(self.new, IDS[1]))
        self.assertIn("different destination", self.ledger("record", self.old, self.output, expected=1).stderr)
        self.assertIn("control ID", self.ledger("record", self.new, self.write(dict(row, id=IDS[2])), expected=1).stderr)
        self.ledger("record", self.new, self.output)
        actual = json.loads(self.get_result(self.new, IDS[1]))
        self.assertEqual(actual["carry_forward"], trace)
        queue = self.ledger("review-queue", self.new).stdout.splitlines()
        self.assertEqual(json.loads(queue[1])["id"], IDS[1])
        self.assertNotEqual(json.loads(queue[1])["decision_sha256"], old_digest)
        self.assertIsNone(self.get_result(self.new, IDS[2]))

    def get_result(self, directory, cid):
        db = sqlite3.connect(directory / "review.db")
        try:
            return db.execute("SELECT result FROM controls WHERE id=?", (cid,)).fetchone()[0]
        finally:
            db.close()

    def test_rejects_changed_markings_stale_publication_and_missing_or_changed_dependency(self):
        for cid in IDS[1:3]:
            self.ledger("record", self.old, self.write(self.decision(cid, status="partial")))
        self.assertIn("applicability", self.propose(IDS[1], IDS[2], expected=1).stderr)
        self.assertFalse(self.output.exists())
        finding = dict(id="F-1", kind="finding", owner="Ops", title="Close gap", action="Check every route.")
        self.ledger("actions", self.old, self.write(finding))
        self.ledger("record", self.old, self.write(self.decision(status="partial", finding_ids=["F-1"])), "--replace")
        self.assertIn("shared action", self.propose(IDS[1], expected=1).stderr)
        self.ledger("actions", self.new, self.write(dict(finding, action="Different scope.")))
        self.assertIn("differs", self.propose(IDS[1], expected=1).stderr)
        self.ledger("actions", self.new, self.write(finding), "--replace")
        (self.new / "app.py").write_text("changed()\n")
        self.assertIn("digest", self.propose(IDS[1], expected=1).stderr)
        (self.new / "app.py").write_text("route()\n")
        self.output.write_text("keep this file")
        self.propose(IDS[1], expected=1)
        self.assertEqual(self.output.read_text(), "keep this file")

    def test_checks_proposed_decision_and_linked_records_again_when_recorded(self):
        action = dict(id="R-1", kind="request", owner="Ops", title="Policy", action="Supply the policy.")
        for directory in (self.old, self.new):
            self.ledger("actions", directory, self.write(action))
        self.ledger("record", self.old, self.write(self.decision(status="partial", request_ids=["R-1"])))
        self.propose(IDS[1])
        row = json.loads(self.output.read_text())
        self.assertIn("proposal", self.ledger("record", self.new, self.write(
            dict(row, basis="Changed after approval")), expected=1).stderr)
        self.ledger("actions", self.new, self.write(dict(action, owner="App team")), "--replace")
        self.assertIn("linked record changed", self.ledger("record", self.new, self.output, expected=1).stderr)
        self.assertIsNone(self.get_result(self.new, IDS[1]))

    def test_compares_registered_artifact_metadata_across_reviews(self):
        artifact = dict(id="A-1", kind="configuration", issuer="IdP", source="policy export #1", date="2026-12-01",
                        environment="production", period_start="2026-12-01", period_end="2026-12-01")
        self.ledger("artifacts", self.old, self.write(artifact))
        self.ledger("record", self.old, self.write(self.decision(status="partial", observed=[{"artifact_id": "A-1"}])))
        self.assertIn("unregistered artifact", self.propose(IDS[1], expected=1).stderr)
        self.ledger("artifacts", self.new, self.write(dict(artifact, environment="test")))
        self.assertIn("artifact A-1 differs", self.propose(IDS[1], expected=1).stderr)

    def test_checks_inventory_and_catalogue_digest(self):
        for name in ["scope.jsonl", "catalog.json"]:
            path = self.old / name
            before = path.read_bytes()
            path.write_bytes(before.replace(b"old", b"changed", 1))
            self.assertIn("digest", self.baseline("compare", expected=1).stderr)
            path.write_bytes(before)


if __name__ == "__main__":
    unittest.main()
