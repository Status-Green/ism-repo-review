"""Exercise the personal install for each host with an isolated home and review directory."""

import contextlib
import io
import json
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import install

SKILL_DIR = ROOT / "skills" / "ism-repo-review"

# Expected host discovery paths are independent of the installer's mapping.
PERSONAL = {
    "codex": ".agents/skills",
    "claude": ".claude/skills",
    "antigravity": ".gemini/config/skills",
    "opencode": ".config/opencode/skills",
    "pi": ".pi/agent/skills",
    "openclaw": ".openclaw/skills",
    "hermes": ".hermes/skills",
}


class InstallTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.run_dir = Path(temp.name)
        self.profile = self.run_dir / "test profile"

    def install_cli(self, *args):
        with patch.object(sys, "argv", ["install.py", *map(str, args)]), \
                patch.object(Path, "home", return_value=self.profile), \
                contextlib.redirect_stdout(io.StringIO()):
            install.main()

    def command(self, *args):
        p = subprocess.run(list(map(str, args)), cwd=self.run_dir, capture_output=True, text=True,
                           env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONPATH=""))
        self.assertEqual(p.returncode, 0, (args, p.stdout, p.stderr))
        return p.stdout

    def source_files(self):
        files = {Path("LICENSE"), Path("SKILL.md")}
        for pattern in ("scripts/*.py", "references/*.md"):
            files.update(p.relative_to(SKILL_DIR) for p in SKILL_DIR.glob(pattern))
        return files

    def test_every_host_default_and_installed_review(self):
        repo = self.run_dir / "assessed project"
        repo.mkdir()
        self.command("git", "init", "-q", repo)
        (repo / "setting.txt").write_text("enabled=true\n")
        catalog = self.run_dir / "catalog.json"
        catalog.write_text(json.dumps(dict(edition="Install fixture", source="Synthetic catalogue",
            sha256="a" * 64, controls=[dict(id="ISM-0001", section="Configuration", topic="Default",
                                            statement="Enable the setting.")])))

        # Model a personal installation with no custom host profile configured.
        overrides = {var: "" for var in ("CLAUDE_CONFIG_DIR", "XDG_CONFIG_HOME", "PI_CODING_AGENT_DIR",
                                          "OPENCLAW_STATE_DIR", "HERMES_HOME")}
        with patch.dict(os.environ, overrides):
            for host, parent in PERSONAL.items():
                with self.subTest(host=host):
                    self.install_cli(host)
                    self.install_cli(host, "--check")
                    skill = self.profile / parent / "ism-repo-review"
                    files = {p.relative_to(skill) for p in skill.rglob("*") if p.is_file()}
                    self.assertEqual(files, self.source_files())
                    for name in files:
                        self.assertEqual((skill / name).read_bytes(), (SKILL_DIR / name).read_bytes())
                    self.installed_review(skill, repo, catalog, host)

    def installed_review(self, skill, repo, catalog, host):
        run = self.run_dir / host
        run.mkdir()
        scripts = skill / "scripts"
        ledger = [sys.executable, scripts / "coverage.py"]
        scope, db = run / "scope.jsonl", run / "review.db"
        self.command(sys.executable, scripts / "scope.py", "capture", repo, scope)
        self.command(*ledger, "init", catalog, db, "--snapshot", "install fixture", "--scope", scope)
        row = dict(id="ISM-0001", status="evidenced", assessed_applicability="applicable",
                   evidence_boundary="source-design", component="Configuration", configuration="shipped-default",
                   condition="Standard configuration", basis="The setting is enabled in the file.",
                   observed=[dict(path="setting.txt", start=1, symbol="enabled=true")],
                   expected="The shipped file enables the setting.", finding_ids=[], request_ids=[])
        batch = run / "record.jsonl"
        batch.write_text(json.dumps(row) + "\n")
        self.command(*ledger, "record", db, batch)
        queued = json.loads(self.command(*ledger, "review-queue", db).splitlines()[1])
        review = dict(id=row["id"], decision_sha256=queued["decision_sha256"], subject="Checked the setting",
                      entry_point="Read the shipped file", alternative_paths="One supported path",
                      external_ownership="Claim limited to the shipped default")
        batch.write_text(json.dumps(review) + "\n")
        self.command(*ledger, "review", db, batch)
        self.command(*ledger, "check", db)
        outputs = [run / "matrix.csv", run / "matrix.xlsx"]
        for output in outputs:
            self.command(*ledger, "export", db, output)
        report = self.command(*ledger, "reconcile", db, catalog, *outputs, "--scope", scope)
        self.assertEqual(json.loads(report.splitlines()[-1]), dict(controls=1, verified_matrices=2))

    def test_custom_directory_retries_preserve_local_files(self):
        parent = self.run_dir / "custom skills"
        cli = [sys.executable, ROOT / "install.py", "hermes", "--skills-dir", parent]
        self.command(*cli)
        self.command(*cli)
        self.command(*cli, "--check")
        helper = parent / "ism-repo-review" / "scripts" / "coverage.py"
        helper.write_text("# Local changes")
        with self.assertRaisesRegex(ValueError, "differs"):
            self.install_cli("hermes", "--skills-dir", parent)
        self.assertEqual(helper.read_text(), "# Local changes")
        missing = self.run_dir / "missing"
        with self.assertRaises(ValueError):
            self.install_cli("pi", "--skills-dir", missing, "--check")
        self.assertFalse(missing.exists())

    def test_bundle_matches_runtime_files_and_is_reproducible(self):
        outputs = [self.run_dir / "first.zip", self.run_dir / "second.zip"]
        for output in outputs:
            self.command(sys.executable, ROOT / "install.py", "bundle", output)
        self.assertEqual(outputs[0].read_bytes(), outputs[1].read_bytes())
        with zipfile.ZipFile(outputs[0]) as archive:
            expected = {f"ism-repo-review/{p.as_posix()}" for p in self.source_files()}
            self.assertEqual(set(archive.namelist()), expected)
            for name in self.source_files():
                self.assertEqual(archive.read(f"ism-repo-review/{name.as_posix()}"), (SKILL_DIR / name).read_bytes())
        with self.assertRaises(FileExistsError):
            self.install_cli("bundle", outputs[0])
