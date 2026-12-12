"""Exercise mixed dispositions, external provenance and shared edits through the review CLI."""

import csv
import hashlib
import json
import zipfile
from xml.etree import ElementTree as ET

import test_coverage as common

OOXML = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"


class ComponentTests(common.LedgerFixture):
    def setUp(self):
        super().setUp()
        self.file = self.run_dir / "client.py"
        self.file.write_text("require_second_factor = False\n")
        with self.scope.open("a") as out:
            out.write(json.dumps(dict(path="client.py", kind="file", sha256=hashlib.sha256(
                self.file.read_bytes()).hexdigest())) + "\n")
        self.start()
        self.artifact = dict(id="A-Policy", kind="configuration", issuer="Identity team",
                             source="Redacted policy export, record 7", date="2026-12-12",
                             environment="Staging", period_start="2026-12-12", period_end="2026-12-12")
        self.cli("artifacts", self.db, self.write(self.artifact))
        self.row = self.decision(self.ids[0], status="partial", component="Sign-in",
                                 basis="The supported identity paths have different outcomes.",
                                 observed=[dict(path="client.py")], finding_ids=[])
        ldap = dict(self.row, component="Directory", status="gap", condition="Local bind enabled",
                    basis="The directory path allows a single factor.", finding_ids=["F-auth"],
                    observed=[dict(path="client.py", start=1, symbol="require_second_factor")])
        saml = dict(self.row, component="Federation", status="external", condition="Hosted IdP enabled",
                    evidence_boundary="external", basis="Effective production policy is held by the provider.",
                    observed=[dict(artifact_id="A-Policy")], request_ids=["R-config"])
        self.row["component_results"] = [{k: v for k, v in item.items() if k != "id"} for item in (saml, ldap)]

    def test_component_workflow(self):
        self.cli("record", self.db, self.write(self.row))
        self.row["component_results"].reverse()
        self.cli("record", self.db, self.write(self.row))
        summary, queued = map(json.loads, self.cli("review-queue", self.db).stdout.splitlines())
        self.assertEqual(summary["counts"], {"partial": 1, "pending": 2})
        self.assertEqual(summary["linked_findings"], 1)
        self.assertEqual(summary["linked_requests"], 1)
        self.assertEqual(queued["artifact_records"], [self.artifact])
        self.assertEqual({a["id"] for a in queued["actions"]}, {"F-auth", "R-config"})
        review = dict(id=queued["id"], decision_sha256=queued["decision_sha256"], subject="Sign-in scope",
                      entry_point="Checked local and federated entry points", alternative_paths="Checked overrides",
                      external_ownership="Staging policy supplied, production policy requested")
        self.cli("review", self.db, self.write(review))
        sheet = self.run_dir / "report.xlsx"
        report = self.run_dir / "report.csv"
        details = self.run_dir / "components.csv"
        self.cli("export", self.db, sheet)
        self.cli("export", self.db, report, "--components", details)
        verified = self.cli("reconcile", self.db, self.catalog, report, sheet, "--components", details,
                            "--scope", self.scope)
        self.assertEqual(json.loads(verified.stdout.splitlines()[-1])["component_results"], 2)
        with report.open(newline="") as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual(len(rows), len(self.ids))
        self.assertEqual(json.loads(rows[0]["artifact_records"]), [self.artifact])
        with details.open(newline="") as stream:
            reader = csv.DictReader(stream)
            header, parts = reader.fieldnames, list(reader)
        self.assertEqual([(r["id"], r["component"], r["status"]) for r in parts],
                         [(self.ids[0], "Directory", "gap"), (self.ids[0], "Federation", "external")])
        self.assertEqual(json.loads(parts[0]["finding_owners"]), ["Platform"])
        self.assertEqual(json.loads(parts[1]["request_owners"]), ["Operator"])
        edited = self.run_dir / "edited.xlsx"
        with zipfile.ZipFile(sheet) as src, zipfile.ZipFile(edited, "w") as dest:
            for part in src.namelist():
                data = src.read(part)
                if part == "xl/worksheets/sheet2.xml":
                    xml = ET.fromstring(data)
                    xml.find(".//s:c[@r='B2']//s:t", {"s": OOXML}).text = "evidenced"
                    data = ET.tostring(xml)
                dest.writestr(part, data)
        self.assertIn("status differs", self.cli("reconcile", self.db, self.catalog, edited,
                                               "--scope", self.scope, expected=1).stderr)
        parts[1]["condition"] = "different deployment"
        with details.open("w", newline="") as stream:
            writer = csv.DictWriter(stream, header)
            writer.writeheader()
            writer.writerows(parts)
        self.cli("reconcile", self.db, self.catalog, report, "--components", details,
                 "--scope", self.scope, expected=1)

        request = dict(id="R-config", kind="request", title="Production identity policy", owner="Identity team",
                       action="Provide the effective production policy.")
        self.cli("actions", self.db, self.write(request), "--replace")
        self.cli("review", self.db, self.write(review), expected=1)
        summary, queued = map(json.loads, self.cli("review-queue", self.db).stdout.splitlines())
        self.assertEqual(summary["second_pass_pending"], 1)
        self.assertNotEqual(queued["decision_sha256"], review["decision_sha256"])
        self.file.write_text("changed\n")
        self.assertIn("pinned file digest", self.cli("reconcile", self.db, self.catalog, report,
                                                   "--scope", self.scope, expected=1).stderr)

    def test_rejects_unusable_details_without_writing_a_partial_decision(self):
        parts = self.row["component_results"]
        for changes in (dict(status="evidenced"), dict(component_results=parts * 2),
                        dict(component_results=[dict(parts[0], observed=[dict(artifact_id="absent")])]),
                        dict(component_results=[dict(parts[1], finding_ids=[])])):
            self.cli("record", self.db, self.write(dict(self.row, **changes)), expected=1)
        self.assertEqual(json.loads(self.cli("check", self.db, expected=1).stdout)["counts"], {"pending": 3})
