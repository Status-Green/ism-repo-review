"""Regression checks for changes to shared findings and evidence requests after sign-off."""

import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" / "ism-repo-review" / "scripts"))
import actions


class RevisionTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.batch = Path(temp.name) / "actions.jsonl"
        self.db.execute("CREATE TABLE controls (id TEXT PRIMARY KEY, result TEXT)")
        self.db.execute("CREATE TABLE second_pass (id TEXT PRIMARY KEY, review TEXT)")
        self.finding = dict(id="F-auth", kind="finding", title="Require MFA", owner="App", action="Enable MFA.")
        self.request = dict(id="R-idp", kind="request", title="Supply IdP policy", owner="IdP", action="Supply policy.")

    def record(self, *items, **options):
        self.batch.write_text("".join(json.dumps(item) + "\n" for item in items), encoding="utf-8")
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            actions.record_actions(self.db, self.batch, **options)

    def sign(self, **fields):
        decision = {"finding_ids": [], "request_ids": [], **fields}
        with self.db:
            self.db.execute("INSERT INTO controls VALUES (?,?)", (decision["id"], json.dumps(decision)))
            self.db.execute("INSERT INTO second_pass VALUES (?,?)", (decision["id"], "signed"))
        return decision

    def reviews(self):
        return [cid for cid, in self.db.execute("SELECT id FROM second_pass ORDER BY id")]

    def test_material_edits_reopen_shared_signed_controls_and_cannot_replay_after_revert(self):
        actions.init_actions(self.db)
        self.record(self.finding, self.request)
        both = self.sign(id="ISM-0001", finding_ids=["F-auth"], request_ids=["R-idp"])
        detail = self.sign(id="ISM-0002", component_results=[dict(finding_ids=["F-auth"], request_ids=[])])
        self.sign(id="ISM-0003", request_ids=["R-idp"])
        self.sign(id="ISM-0004")
        created = actions.material_revisions(self.db, both)
        self.assertEqual([v[:2] for v in created], [("F-auth", 1), ("R-idp", 1)])
        change1 = dict(self.finding, action="Enforce MFA for every sign-in.")
        change2 = dict(self.request, owner="Identity operations")
        self.record(change1, change2, replace=True)
        self.assertEqual(self.reviews(), ["ISM-0004"])
        updated = actions.material_revisions(self.db, both)
        self.assertEqual([v[:2] for v in updated], [("F-auth", 2), ("R-idp", 2)])
        self.assertIn(change1["action"], updated[0])
        self.assertEqual(actions.material_revisions(self.db, detail), updated[:1])
        f_history = list(actions.action_history(self.db, "F-auth"))
        self.assertEqual([e["action"] for e in f_history], [self.finding["action"], change1["action"]])
        self.assertEqual(f_history[1]["reopened_controls"], ["ISM-0001", "ISM-0002"])
        self.assertEqual(list(actions.action_history(self.db, "R-idp"))[1]["reopened_controls"], ["ISM-0001", "ISM-0003"])
        self.record(change1, change2, replace=True)
        self.assertEqual(list(actions.action_history(self.db, "F-auth")), f_history)
        self.record(self.finding, replace=True)
        reverted, = actions.material_revisions(self.db, detail)
        self.assertEqual(reverted[:2], ("F-auth", 3))
        self.assertEqual(reverted[2:], created[0][2:])

    def test_editorial_replacement_preserves_signature_and_failed_batch_is_atomic(self):
        actions.init_actions(self.db)
        self.record(self.finding, self.request)
        row = self.sign(id="ISM-0001", finding_ids=["F-auth"])
        before = actions.material_revisions(self.db, row)
        correct = dict(self.finding, action="Enable MFA")
        with self.assertRaisesRegex(ValueError, "requires --replace"):
            self.record(correct, editorial=True)
        self.record(correct, replace=True, editorial=True)
        self.record(correct, replace=True, editorial=True)
        with self.assertRaisesRegex(ValueError, "ownership change"):
            self.record(dict(self.finding, title="Require M.F.A."), dict(self.request, owner="Platform"),
                        replace=True, editorial=True)
        history = list(actions.action_history(self.db, "F-auth"))
        self.assertEqual([e["change"] for e in history], ["created", "editorial"])
        self.assertEqual(history[1]["action"], correct["action"])
        self.assertEqual(history[1]["reopened_controls"], [])
        self.assertEqual(actions.material_revisions(self.db, row), before)
        self.assertEqual(self.reviews(), ["ISM-0001"])

    def test_old_register_can_be_read_then_changed_without_reconstructing_older_edits(self):
        with self.db:
            self.db.execute("CREATE TABLE actions (id TEXT PRIMARY KEY,kind TEXT,title TEXT,owner TEXT,action TEXT)")
            self.db.execute("INSERT INTO actions VALUES (?,?,?,?,?)", tuple(self.finding[k] for k in actions.FIELDS))
        old = self.sign(id="ISM-0001", finding_ids=["F-auth"])
        initial = list(actions.action_history(self.db))
        self.assertEqual(initial[0]["change"], "baseline")
        self.assertIsNone(initial[0]["recorded_at"])
        self.assertFalse(actions.has_history(self.db))
        self.assertEqual(actions.material_revisions(self.db, old), [])
        with self.assertRaisesRegex(ValueError, "invalid kind"):
            self.record(dict(self.finding, owner="Identity"), dict(self.request, kind="wrong"), replace=True)
        self.assertFalse(actions.has_history(self.db))
        self.assertEqual(self.reviews(), ["ISM-0001"])
        self.record(dict(self.finding, owner="Identity"), replace=True)
        history = list(actions.action_history(self.db))
        self.assertEqual(history[:1], initial)
        self.assertEqual(history[1]["revision"], 2)
        self.assertTrue(history[1]["recorded_at"].endswith("Z"))
        self.assertEqual(self.reviews(), [])
        with self.assertRaisesRegex(ValueError, "unknown action"):
            list(actions.action_history(self.db, "other"))


if __name__ == "__main__":
    unittest.main()
