"""scripts/release_tag.py (`make release-tag`): tags a release only once its
release PR has merged, against a real git repository and a bare one
standing in for GitHub."""
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from scripts import release_tag


def run(*args: str, cwd: Path) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout


def write_release(repo: Path, version: str, *, init: str | None = None, dated: bool = True) -> None:
    (repo / "station_studio").mkdir(exist_ok=True)
    (repo / "pyproject.toml").write_text(f'[project]\nname = "station-studio"\nversion = "{version}"\n')
    (repo / "station_studio" / "__init__.py").write_text(f'"""Studio."""\n\n__version__ = "{init or version}"\n')
    heading = f"## [{version}] - 2026-12-26" if dated else "## [Unreleased]"
    (repo / "CHANGELOG.md").write_text(f"# Changelog\n\n{heading}\n\n### Fixed\n\n- A thing.\n")


def commit(repo: Path, message: str) -> None:
    run("add", "-A", cwd=repo)
    run("-c", "commit.gpgsign=false", "commit", "-q", "-m", message, cwd=repo)


@pytest.fixture
def repo(tmp_path):
    """A clone whose origin (GitHub) has main at release 1.33.0, tagged."""
    origin, here = tmp_path / "origin.git", tmp_path / "here"
    run("init", "-q", "--bare", "-b", "main", str(origin), cwd=tmp_path)
    run("init", "-q", "-b", "main", str(here), cwd=tmp_path)
    for key, value in [("user.name", "Test"), ("user.email", "test@example.com"), ("tag.gpgsign", "false")]:
        run("config", key, value, cwd=here)
    run("remote", "add", "origin", str(origin), cwd=here)
    write_release(here, "1.33.0")
    commit(here, "Release 1.33.0")
    run("tag", "v1.33.0", cwd=here)
    run("push", "-q", "origin", "main", "v1.33.0", cwd=here)
    return here


def merge_release(repo: Path, version: str = "1.34.0", **kw) -> None:
    """The release PR, merged on GitHub (pushed to origin's main)."""
    write_release(repo, version, **kw)
    commit(repo, f"Release {version}")
    run("push", "-q", "origin", "main", cwd=repo)


def tags_on_github(repo: Path) -> set[str]:
    return {line.split("refs/tags/")[1] for line in run("ls-remote", "--tags", "origin", cwd=repo).splitlines()}


def test_tags_main_once_the_release_has_merged_and_says_what_next(repo, capsys):
    merge_release(repo)
    assert release_tag.main([], cwd=str(repo)) == 0
    assert tags_on_github(repo) == {"v1.33.0", "v1.34.0"}
    tagged = run("rev-parse", "v1.34.0^{commit}", cwd=repo).strip()
    assert tagged == run("rev-parse", "origin/main", cwd=repo).strip()
    out = capsys.readouterr().out
    assert out.startswith("Tagged v1.34.0 at ") and "(Release 1.34.0)" in out
    assert "gh workflow run publish-studio-app.yml" in out


def test_refuses_before_the_release_pr_has_merged(repo, capsys):
    # The mistake it's for: tagging while main still has the last release.
    assert release_tag.main(["--version", "1.34.0"], cwd=str(repo)) == 1
    assert "tag v1.34.0 doesn't match pyproject 1.33.0 on main: merge the release PR first" in capsys.readouterr().err
    assert release_tag.main([], cwd=str(repo)) == 1
    assert "v1.33.0 is tagged already" in capsys.readouterr().err
    assert tags_on_github(repo) == {"v1.33.0"}


def test_tags_github_main_not_whatever_is_checked_out(repo):
    run("checkout", "-q", "-b", "some-feature", cwd=repo)
    write_release(repo, "9.9.9")
    commit(repo, "Not a release")
    # Merged on GitHub meanwhile, by another clone: this one hasn't pulled it.
    other = repo.parent / "other"
    run("clone", "-q", str(repo.parent / "origin.git"), str(other), cwd=repo.parent)
    for key, value in [("user.name", "Test"), ("user.email", "test@example.com")]:
        run("config", key, value, cwd=other)
    merge_release(other)
    assert release_tag.main(["--version", "v1.34.0"], cwd=str(repo)) == 0
    assert run("rev-parse", "v1.34.0^{commit}", cwd=repo).strip() == run("rev-parse", "origin/main", cwd=other).strip()


@pytest.mark.parametrize("kw, said", [
    ({"init": "1.33.0"}, "station_studio/__init__.py on main says 1.33.0, pyproject 1.34.0"),
    ({"dated": False}, "CHANGELOG.md on main has no dated section for 1.34.0"),
])
def test_refuses_a_release_half_bumped(repo, capsys, kw, said):
    merge_release(repo, **kw)
    assert release_tag.main([], cwd=str(repo)) == 1
    assert said in capsys.readouterr().err
    assert tags_on_github(repo) == {"v1.33.0"}


def test_a_dry_run_tags_nothing(repo, capsys):
    merge_release(repo)
    assert release_tag.main(["--dry-run"], cwd=str(repo)) == 0
    assert capsys.readouterr().out.startswith("Would tag v1.34.0 at ")
    assert tags_on_github(repo) == {"v1.33.0"}
    assert run("tag", "--list", "v1.34.0", cwd=repo) == ""


def test_a_push_refused_leaves_no_tag_here_to_block_trying_again(repo, capsys):
    merge_release(repo)
    hook = repo.parent / "origin.git" / "hooks" / "pre-receive"
    hook.write_text("#!/bin/sh\necho 'tags are protected' >&2\nexit 1\n")
    hook.chmod(0o755)
    assert release_tag.main([], cwd=str(repo)) == 1
    assert "tags are protected" in capsys.readouterr().err
    assert run("tag", "--list", "v1.34.0", cwd=repo) == ""
    hook.unlink()
    assert release_tag.main([], cwd=str(repo)) == 0
    assert "v1.34.0" in tags_on_github(repo)


def test_make_release_tag_runs_it():
    makefile = (Path(__file__).resolve().parent.parent / "Makefile").read_text()
    assert "release-tag:" in makefile and "scripts/release_tag.py" in makefile
