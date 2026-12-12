"""Check published catalogs, standalone clients and GUI downloads against the same runtime."""

import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import test_install as standalone


install = standalone.install
ROOT = standalone.ROOT
NAME = "ism-repo-review"
SKILL_DIR = ROOT / "skills" / NAME


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


class MarketplaceTests(unittest.TestCase):
    def test_catalogs_ship_one_current_skill(self):
        codex = read_json(ROOT / ".agents/plugins/marketplace.json")
        claude = read_json(ROOT / ".claude-plugin/marketplace.json")
        self.assertEqual(codex["name"], claude["name"])
        for catalog in [codex, claude]:
            entry, = catalog["plugins"]
            self.assertEqual(entry["name"], NAME)
            location = entry["source"] if isinstance(entry["source"], str) else entry["source"]["path"]
            self.assertEqual((ROOT / location).resolve(), ROOT)

        codex_plugin = read_json(ROOT / ".codex-plugin/plugin.json")
        claude_plugin = read_json(ROOT / ".claude-plugin/plugin.json")
        antigravity = read_json(ROOT / ".antigravity-plugin/plugin.json")
        pi = read_json(ROOT / "package.json")
        index, = read_json(ROOT / "skills/index.json")["skills"]
        for manifest in [claude_plugin, antigravity, index]:
            self.assertEqual(manifest["name"], codex_plugin["name"])
        for manifest in [claude_plugin, antigravity, pi, index]:
            self.assertEqual(manifest["version"], codex_plugin["version"])
        self.assertEqual((ROOT / pi["pi"]["skills"][0]).resolve(), SKILL_DIR)
        self.assertCountEqual(index["files"], install.FILES)
        self.assertTrue((ROOT / antigravity["logo"]).is_file())
        self.assertTrue((ROOT / codex_plugin["interface"]["logo"]).is_file())

        # Some skill catalogs only download resources linked from SKILL.md.
        manifest = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
        for name in install.FILES:
            if name.startswith(("scripts/", "references/")):
                self.assertIn(f"]({name})", manifest)


class ReleaseArchiveTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.archives = Path(temp.name) / "release assets"
        command = [sys.executable, ROOT / "install.py", "marketplace-sync", "--output-dir", cls.archives]
        subprocess.run(command, check=True, stdout=subprocess.DEVNULL)
        subprocess.run([*command, "--check"], check=True, stdout=subprocess.DEVNULL)

    def test_gui_archives_contain_the_expected_installable_roots(self):
        with tempfile.TemporaryDirectory() as tmp:
            for filename, base in [(f"{NAME}.zip", Path(NAME)),
                                   (f"{NAME}-antigravity.zip", Path(NAME) / "skills" / NAME)]:
                with self.subTest(filename=filename):
                    dest = Path(tmp) / filename
                    with zipfile.ZipFile(self.archives / filename) as archive:
                        archive.extractall(dest)
                    install.verify(dest / base)
                    if filename.endswith("-antigravity.zip"):
                        root = dest / NAME
                        manifest = read_json(root / "plugin.json")
                        self.assertTrue((root / manifest["logo"]).is_file())
                        self.assertFalse((root / ".claude-plugin").exists())

    def test_openai_submission_zip_has_desktop_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with zipfile.ZipFile(self.archives / f"{NAME}-openai.zip") as archive:
                archive.extractall(root)
            manifest = read_json(root / ".codex-plugin/plugin.json")
            self.assertEqual(manifest, read_json(ROOT / ".codex-plugin/plugin.json"))
            self.assertIs(manifest["requires_local_executor"], True)
            self.assertTrue((root / manifest["interface"]["logo"]).is_file())
            install.verify(root / "skills" / NAME)

    def test_release_check_detects_changed_skill_and_rebuilds_archives(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            skill = root / "skills" / NAME
            shutil.copytree(SKILL_DIR, skill)
            for filename in ("README.md", "assets/icon.svg", ".antigravity-plugin/plugin.json",
                             ".codex-plugin/plugin.json"):
                dest = root / filename
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(ROOT / filename, dest)
            with patch.object(install, "ROOT", root), patch.object(install, "SKILL_DIR", skill):
                install.sync_marketplace(check=False)
                helper = skill / "scripts/coverage.py"
                helper.write_text("# Updated helper")
                with self.assertRaisesRegex(ValueError, "zip"):
                    install.sync_marketplace(check=True)
                install.sync_marketplace(check=False)
                install.sync_marketplace(check=True)
                with zipfile.ZipFile(root / "downloads" / f"{NAME}.zip") as archive:
                    self.assertEqual(archive.read(f"{NAME}/scripts/coverage.py"), helper.read_bytes())
