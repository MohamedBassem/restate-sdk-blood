#!/usr/bin/env python3
"""Create a package-only Git tag in a separate repository, or test one locally."""
import argparse
from pathlib import Path
import platform
import re
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "pkg/restate"
ARCHIVE = "librestate_blood_core.a"
TARGETS = {"macos": ("Darwin", "arm64"), "linux": ("Linux", "x86_64")}


def run(directory, *args):
    subprocess.run(args, cwd=directory, check=True)


def package(repo, tag, systems):
    if not re.fullmatch(r"v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)", tag):
        raise SystemExit("Expected a release tag like v0.1.0")
    repo.mkdir()
    for source in PACKAGE.glob("*.blood"):
        shutil.copyfile(source, repo / source.name)
    shutil.copyfile(ROOT / "LICENSE", repo / "LICENSE")
    manifest = repo / "package.blood"
    version = f'    version: "{tag[1:]}"'
    manifest.write_text(manifest.read_text().replace('    name: "restate"', f'    name: "restate"\n{version}'))
    for system in systems:
        archive = Path("lib") / system / ARCHIVE
        if not (PACKAGE / archive).is_file() or not (PACKAGE / archive).stat().st_size:
            raise SystemExit(f"Missing archive: {archive}")
        (repo / archive).parent.mkdir(parents=True)
        shutil.copyfile(PACKAGE / archive, repo / archive)

    # A root commit keeps the binaries out of the source branch's history.
    source = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    run(repo, "git", "init", "-q")
    run(repo, "git", "add", "-f", ".")
    run(repo, "git", "-c", "user.name=github-actions[bot]", "-c",
        "user.email=41898282+github-actions[bot]@users.noreply.github.com",
        "commit", "-q", "-m", f"Package restate {tag} from {source}")
    run(repo, "git", "tag", tag)


def test(tag, system):
    host = (platform.system(), platform.machine())
    if host != TARGETS[system]:
        raise SystemExit(f"Expected {TARGETS[system]}, got {host}")
    with tempfile.TemporaryDirectory() as tmp:
        repo = Path(tmp).resolve() / "restate-sdk-blood"
        package(repo, tag, [system])
        for example in sorted((ROOT / "examples").glob("*/package.blood")):
            app = repo.parent / example.parent.name
            shutil.copytree(example.parent, app, ignore=shutil.ignore_patterns(".blood", "target", "package.lock"))
            # Keep the example's grants and capabilities. Resolve only the SDK from this build.
            manifest = app / "package.blood"
            contents, count = re.subn(
                r'(name:\s*"restate"\s+source:\s*)\.Git\s*\{[^}]+\}',
                rf'\g<1>.Git {{ url: "{repo.as_uri()}", tag: "{tag}" }}',
                manifest.read_text(),
            )
            if count != 1:
                raise SystemExit(f"Expected one Restate Git dependency in {example}")
            manifest.write_text(contents)
            run(app, "blood", "pkg", "lock")
            run(app, "blood", "build", "-o", f"target/{app.name}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tag")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--test", choices=TARGETS, help="install a single-platform tag and build the examples")
    mode.add_argument("--output", type=Path, help="new Git repository for the cross-platform release")
    args = parser.parse_args()
    if args.test:
        test(args.tag, args.test)
    else:
        package(args.output, args.tag, TARGETS)
