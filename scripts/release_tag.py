"""Tag a Station Studio release, once its release PR has merged: `make release-tag`.

    make release-tag                    # the version in main's pyproject.toml
    make release-tag VERSION=1.34.0     # the same, checked against what you expect
    make release-tag DRY_RUN=1          # say what it would tag, and tag nothing

The `v<version>` tag publishes Station Studio (and station-appkit) to PyPI
(publish.yml). A tag pushed before its release PR has merged names a
commit with the last version in it (v1.22.0 and v1.23.0 both were), so
this tags only when GitHub's main is the merged release:

- main's pyproject.toml has the version (and VERSION, when given, is it);
- station_studio/__init__.py and CHANGELOG.md agree (a dated section);
- that version isn't tagged already, here or on GitHub.

It tags main as GitHub has it (fetched first), not whatever is checked out
here, then pushes the tag and says what to run next. Standard library and
git only.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
import tomllib

REMOTE = "origin"
BRANCH = "main"


class Refused(Exception):
    """Why it won't tag: said as is, nothing tagged."""


def git(*args: str, cwd: str | None = None) -> str:
    done = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
    if done.returncode:
        raise Refused(f"git {' '.join(args)} failed: {done.stderr.strip() or done.stdout.strip()}")
    return done.stdout


def at_main(path: str, cwd: str | None = None) -> str:
    return git("show", f"{REMOTE}/{BRANCH}:{path}", cwd=cwd)


def release_version(expected: str | None = None, cwd: str | None = None) -> tuple[str, str]:
    """(version, commit) to tag: main's, as GitHub has it, checked. Raises
    Refused when main isn't a release ready to tag."""
    git("fetch", "--quiet", "--tags", REMOTE, BRANCH, cwd=cwd)
    commit = git("rev-parse", f"{REMOTE}/{BRANCH}", cwd=cwd).strip()
    version = tomllib.loads(at_main("pyproject.toml", cwd))["project"]["version"]
    if expected is not None and expected.removeprefix("v") != version:
        raise Refused(f"tag v{expected.removeprefix('v')} doesn't match pyproject {version} on {BRANCH}: "
                      "merge the release PR first (or check the version).")
    init = re.search(r'^__version__\s*=\s*["\']([^"\']+)["\']', at_main("station_studio/__init__.py", cwd), re.M)
    if not init or init.group(1) != version:
        found = init.group(1) if init else "none"
        raise Refused(f"station_studio/__init__.py on {BRANCH} says {found}, pyproject {version}: "
                      "the release PR bumps both.")
    if not re.search(rf"^## \[{re.escape(version)}\] - \d{{4}}-\d{{2}}-\d{{2}}", at_main("CHANGELOG.md", cwd), re.M):
        raise Refused(f"CHANGELOG.md on {BRANCH} has no dated section for {version}: merge the release PR first.")
    tag = f"v{version}"
    if git("tag", "--list", tag, cwd=cwd).strip() or git("ls-remote", "--tags", REMOTE, f"refs/tags/{tag}",
                                                         cwd=cwd).strip():
        raise Refused(f"{tag} is tagged already, so {BRANCH} isn't a new release: "
                      "merge the release PR first (it bumps pyproject.toml).")
    return version, commit


NEXT = """Next, once that tag's run (Actions › Publish to PyPI) is green:
  gh workflow run publish-studio-app.yml
  gh workflow run publish-server.yml -f pypi=true    # when Station Server has a release
  gh workflow run publish-player.yml -f pypi=true    # when Station Player has a release"""


def main(argv: list[str] | None = None, cwd: str | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--version", help="the version you expect to tag (checked against main's)")
    parser.add_argument("--dry-run", action="store_true", help="say what it would tag, and tag nothing")
    args = parser.parse_args(argv)
    try:
        version, commit = release_version(args.version or None, cwd)
        tag = f"v{version}"
        subject = git("log", "-1", "--format=%s", commit, cwd=cwd).strip()
        if args.dry_run:
            print(f"Would tag {tag} at {commit[:12]} ({subject}) and push it.")
            return 0
        git("tag", tag, commit, cwd=cwd)
        try:
            git("push", REMOTE, f"refs/tags/{tag}", cwd=cwd)
        except Refused:
            git("tag", "-d", tag, cwd=cwd)  # not left here to block trying again
            raise
    except Refused as exc:
        print(f"Not tagged: {exc}", file=sys.stderr)
        return 1
    print(f"Tagged {tag} at {commit[:12]} ({subject}) and pushed it: publishing to PyPI.\n\n{NEXT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
