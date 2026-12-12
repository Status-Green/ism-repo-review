#!/usr/bin/env python3
"""Install the ISM repository review skill or build its portable release archive."""

import argparse
import os
from pathlib import Path
import shutil
import sys
import tempfile
import zipfile


SKILL = "ism-repo-review"
ROOT = Path(__file__).resolve().parent
SKILL_DIR = ROOT / "skills" / SKILL

# Each target is a skills directory, optionally relative to a host-specific profile.
# The environment override replaces the profile root, not the final skill directory.
HOSTS = {
    "codex": (None, ".agents", "skills"),
    "claude": ("CLAUDE_CONFIG_DIR", ".claude", "skills"),
    "antigravity": (None, ".gemini/config", "skills"),
    "opencode": ("XDG_CONFIG_HOME", ".config", "opencode/skills"),
    "pi": ("PI_CODING_AGENT_DIR", ".pi/agent", "skills"),
    "openclaw": ("OPENCLAW_STATE_DIR", ".openclaw", "skills"),
    "hermes": ("HERMES_HOME", ".hermes", "skills"),
}

# Include imported modules as well as command-line entry points. Host downloaders
# that copy only files mentioned in SKILL.md cannot infer these dependencies.
FILES = (
    "SKILL.md", "LICENSE",
    "references/baseline-comparison.md", "references/external-evidence.md",
    "references/review-commands.md",
    "scripts/actions.py", "scripts/baseline.py", "scripts/catalog.py", "scripts/coverage.py",
    "scripts/evidence.py", "scripts/matrix.py", "scripts/scope.py",
)


def skills_dir(host):
    variable, default, subdir = HOSTS[host]
    profile = os.environ.get(variable) if variable else None
    root = Path(profile).expanduser() if profile else Path.home() / default
    return root / subdir


def verify(destination):
    """Check the installed payload against this checkout, including its helper dependencies."""
    for name in FILES:
        path = destination / name
        if not path.is_file() or path.read_bytes() != (SKILL_DIR / name).read_bytes():
            raise ValueError(f"{path} is missing or differs from this checkout.")


def install(destination):
    if destination.exists() or destination.is_symlink():
        verify(destination)
        return
    destination.parent.mkdir(parents=True, exist_ok=True)
    # Build off to the side so hosts never discover a partially installed skill.
    with tempfile.TemporaryDirectory(dir=destination.parent, prefix=".ism-install-") as temp:
        staged = Path(temp) / SKILL
        for name in FILES:
            path = staged / name
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(SKILL_DIR / name, path)
        try:
            staged.rename(destination)
        except OSError:
            if not destination.is_dir():
                raise
            verify(destination)


def sync_marketplace(check, output_dir=None):
    """Build each host's release ZIP from the repository plugin and its shared skill."""
    if output_dir is None:
        output_dir = ROOT / "downloads"
    shared = {
        "README.md": ROOT / "README.md",
        "assets/icon.svg": ROOT / "assets/icon.svg",
        **{f"skills/{SKILL}/{name}": SKILL_DIR / name for name in FILES},
    }
    downloads = {
        f"{SKILL}.zip": skill_archive_files(),
        f"{SKILL}-antigravity.zip": {
            f"{SKILL}/plugin.json": ROOT / ".antigravity-plugin/plugin.json",
            **{f"{SKILL}/{name}": path for name, path in shared.items()},
        },
        f"{SKILL}-openai.zip": {
            ".codex-plugin/plugin.json": ROOT / ".codex-plugin/plugin.json",
            **shared,
        },
    }
    for filename, members in downloads.items():
        download = output_dir / filename
        if archive_matches(download, members):
            continue
        if check:
            raise ValueError(f"{download} is missing or stale. Rerun marketplace-sync without --check to rebuild it.")
        download.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=download.parent) as temp:
            staged = Path(temp) / filename
            write_archive(staged, members)
            staged.replace(download)


def skill_archive_files():
    return {f"{SKILL}/{name}": SKILL_DIR / name for name in FILES}


def write_archive(path, members):
    # Use stable timestamps, order and modes so the same source yields the same archive.
    with zipfile.ZipFile(path, "w") as archive:
        for name, source in members.items():
            entry = zipfile.ZipInfo(name)
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, source.read_bytes(), compress_type=zipfile.ZIP_DEFLATED)


def archive_matches(path, members):
    if not path.is_file():
        return False
    try:
        with zipfile.ZipFile(path) as archive:
            return (archive.namelist() == list(members)
                    and all(archive.read(name) == source.read_bytes() for name, source in members.items()))
    except zipfile.BadZipFile:
        return False


def bundle(output):
    if output.suffix.lower() != ".zip":
        raise ValueError("choose a .zip filename")
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        staged = Path(temp) / "skill.zip"
        write_archive(staged, skill_archive_files())
        os.link(staged, output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for host in HOSTS:
        sub = commands.add_parser(host, help=f"install for {host}")
        sub.add_argument("--skills-dir", type=Path, help="override the parent directory containing skills")
        sub.add_argument("--check", action="store_true", help="verify the installed files against this checkout")
    build = commands.add_parser("bundle", help="build a complete portable release ZIP")
    build.add_argument("output", type=Path, help="new ZIP file")
    sync = commands.add_parser("marketplace-sync", help="build the downloadable skill and plugin ZIPs")
    sync.add_argument("--output-dir", type=Path, help="directory for release ZIPs (default: downloads/ in this repository)")
    sync.add_argument("--check", action="store_true", help="report stale files without changing them")
    args = parser.parse_args()
    if args.command == "marketplace-sync":
        sync_marketplace(args.check, args.output_dir)
        print("Release archives match the skill and plugin manifests.")
        return
    if args.command == "bundle":
        bundle(args.output)
        print(f"Built {args.output}")
        return
    parent = args.skills_dir.expanduser() if args.skills_dir is not None else skills_dir(args.command)
    destination = parent / SKILL
    if args.check:
        verify(destination)
        print(f"Verified {destination}")
    else:
        install(destination)
        print(f"Installed at {destination}")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError) as exc:
        sys.exit(f"install: {exc}")
