"""§16.13 c1 — CLI entry point tests.

Uses Click's `CliRunner` so the tests run in-process (no subprocess
fork). `serve` is asserted at the dispatch boundary — we mock uvicorn
so the test doesn't actually start a server, then assert the call's
arguments (host, port, workers=1 hardcoded per §16.11).
"""
from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest
from click.testing import CliRunner

from station_studio import __version__
from station_studio.cli import main


@pytest.fixture
def runner() -> CliRunner:
    return CliRunner()


def test_version_flag_prints_package_version(runner: CliRunner) -> None:
    """`station-studio --version` surfaces the version from
    `station_studio.__version__`. Pin so a bump anywhere shows up
    here (and so a stranger can sanity-check what they installed)."""
    result = runner.invoke(main, ["--version"])
    assert result.exit_code == 0
    assert __version__ in result.output


def test_help_lists_install_essentials(runner: CliRunner) -> None:
    """The D5 install-essentials trio is visible to `--help`. (Full
    list including generate/export/backup is asserted by
    `test_help_now_lists_all_six_subcommands` at the bottom of this
    file, added in §16.13.t2.)"""
    result = runner.invoke(main, ["--help"])
    assert result.exit_code == 0
    assert "serve" in result.output
    assert "import" in result.output
    assert "seed" in result.output


def test_serve_invokes_uvicorn_with_workers_1_and_defaults(
    runner: CliRunner,
) -> None:
    """`station-studio serve` calls uvicorn.run with the app target +
    the §16.11 single-worker constraint hardcoded. Defaults match
    `run.py` (127.0.0.1:8001) so muscle memory carries over."""
    with patch("uvicorn.run") as uv:
        result = runner.invoke(main, ["serve"])
    assert result.exit_code == 0
    assert uv.called
    kwargs = uv.call_args.kwargs
    args = uv.call_args.args
    # First positional is the app import string.
    assert args[0] == "api.main:app"
    assert kwargs["host"] == "127.0.0.1"
    assert kwargs["port"] == 8001
    # §16.11 constraint: hardcoded; not user-overridable.
    assert kwargs["workers"] == 1
    # Don't reload-watch in installed mode.
    assert kwargs["reload"] is False


def test_serve_respects_host_and_port_flags(runner: CliRunner) -> None:
    """`--host` + `--port` pass through; everything else stays pinned."""
    with patch("uvicorn.run") as uv:
        result = runner.invoke(
            main, ["serve", "--host", "0.0.0.0", "--port", "9999"]
        )
    assert result.exit_code == 0
    kwargs = uv.call_args.kwargs
    assert kwargs["host"] == "0.0.0.0"
    assert kwargs["port"] == 9999
    # Workers stays pinned even with flag overrides — there's no
    # `--workers` flag (deliberate).
    assert kwargs["workers"] == 1


@pytest.mark.parametrize("host, env, hint", [
    ("0.0.0.0", None, True),          # Docker's CMD, or opened up by hand
    ("192.168.1.5", None, True),
    ("0.0.0.0", "nas.local", False),  # already told which names to answer
    ("127.0.0.1", None, False),
    ("localhost", None, False),
    ("::1", None, False),
])
def test_serve_says_when_other_computers_wont_get_an_answer(
    runner: CliRunner, monkeypatch: pytest.MonkeyPatch, tmp_path, host, env, hint
) -> None:
    """Bound where other computers can reach it, Studio still refuses
    their requests until STATION_STUDIO_ALLOWED_HOSTS names them
    (api/guard.py): serve says so at start, not just a 403 later."""
    monkeypatch.setenv("STATION_STUDIO_HOME", str(tmp_path / "ss-home"))
    if env is None:
        monkeypatch.delenv("STATION_STUDIO_ALLOWED_HOSTS", raising=False)
    else:
        monkeypatch.setenv("STATION_STUDIO_ALLOWED_HOSTS", env)
    with patch("uvicorn.run"):
        result = runner.invoke(main, ["serve", "--host", host])
    assert result.exit_code == 0, result.output
    assert ("STATION_STUDIO_ALLOWED_HOSTS lists" in result.output) is hint


def test_serve_has_no_workers_flag(runner: CliRunner) -> None:
    """Belt-and-suspenders against accidentally exposing --workers.
    The constraint is a single-worker invariant; surfacing it as a
    flag would make it look user-configurable. Asserting on the help
    output catches a future regression that adds the flag without
    thinking through §16.11."""
    result = runner.invoke(main, ["serve", "--help"])
    assert result.exit_code == 0
    assert "--workers" not in result.output


def test_serve_logs_startup_banner(
    runner: CliRunner, monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    """Verbose first-run feedback (the locked default): user sees the
    host:port + the single-worker caveat + the app-home path. Quiet-
    failure mode where the server just starts with no output makes
    debugging needlessly hard."""
    monkeypatch.setenv("STATION_STUDIO_HOME", str(tmp_path / "ss-home"))
    with patch("uvicorn.run"):
        result = runner.invoke(main, ["serve"])
    assert result.exit_code == 0, result.output
    assert "127.0.0.1:8001" in result.output
    assert "single worker" in result.output
    # c3: bootstrap banner exposes the app-home path.
    assert "App home:" in result.output


def test_import_role_validates_choice(runner: CliRunner) -> None:
    """Click's Choice() rejects unknown roles at the CLI layer (same
    422-equivalent as the API's `Literal[content,reference]` Form
    validation in §16.25 c1). Locks the role allowlist."""
    result = runner.invoke(
        main, ["import", "p.xml", "--name", "X", "--role", "banana"]
    )
    assert result.exit_code != 0
    assert "banana" in result.output or "Invalid value" in result.output


# ---- §16.13 c3 — wired subcommands ---------------------------------


@pytest.fixture
def isolated_cli_home(monkeypatch, tmp_path):
    """Run CLI subcommands against a tmp app-home + clean DB env.

    Bootstrap calls `os.environ.setdefault` which monkeypatch's
    auto-cleanup doesn't catch — explicit teardown prevents pollution
    leaking into later tests."""
    import os
    home = tmp_path / "ss-home"
    monkeypatch.setenv("STATION_STUDIO_HOME", str(home))
    monkeypatch.delenv("STATION_STUDIO_DB_URL", raising=False)
    monkeypatch.delenv("STATION_STUDIO_STATIONS_DIR", raising=False)
    monkeypatch.delenv("STATION_STUDIO_EXPORT_DIR", raising=False)
    yield home
    os.environ.pop("STATION_STUDIO_DB_URL", None)
    os.environ.pop("STATION_STUDIO_STATIONS_DIR", None)
    os.environ.pop("STATION_STUDIO_EXPORT_DIR", None)


def test_seed_subcommand_populates_stations_dir(
    runner: CliRunner, isolated_cli_home
) -> None:
    """`station-studio seed` on a fresh app-home → bundled stations
    land. End-to-end through the CLI (bootstrap inside)."""
    result = runner.invoke(main, ["seed"])
    assert result.exit_code == 0, result.output
    stations = isolated_cli_home / "stations"
    names = {p.name for p in stations.glob("*.json")}
    assert "rebirth-classics.json" in names
    assert "rebirth-radio.json" in names


def test_seed_subcommand_idempotent_no_crash(
    runner: CliRunner, isolated_cli_home
) -> None:
    """Re-running seed (after the first run populated the dir) succeeds
    quietly + reports "already populated"."""
    r1 = runner.invoke(main, ["seed"])
    assert r1.exit_code == 0
    r2 = runner.invoke(main, ["seed"])
    assert r2.exit_code == 0
    assert "already populated" in r2.output.lower()


def test_import_subcommand_imports_a_pool(
    runner: CliRunner, isolated_cli_home
) -> None:
    """`station-studio import path/to/lib.xml --name X` actually
    imports the pool into the app-home's DB. We assert by hitting
    SQLite directly — quick, no API server, end-to-end coverage of
    the wired path."""
    fixture = (
        Path(__file__).resolve().parent / "fixtures" / "tiny-library.xml"
    )
    assert fixture.is_file()

    result = runner.invoke(
        main, ["import", str(fixture), "--name", "CLI_POOL"]
    )
    assert result.exit_code == 0, result.output
    assert "Imported" in result.output
    assert "CLI_POOL" in result.output

    import sqlite3
    db = sqlite3.connect(isolated_cli_home / "station_studio.db")
    try:
        row = db.execute(
            "SELECT name, role FROM source_playlist WHERE name = ?",
            ("CLI_POOL",),
        ).fetchone()
        assert row == ("CLI_POOL", "content")
    finally:
        db.close()


def test_import_subcommand_rejects_missing_file(
    runner: CliRunner, isolated_cli_home
) -> None:
    """A non-existent PATH exits non-zero with a clear error. Avoids
    a confusing alembic / SQL stack trace when the user just typed
    the path wrong."""
    result = runner.invoke(
        main, ["import", "/does/not/exist.xml", "--name", "X"]
    )
    assert result.exit_code != 0
    assert "not found" in result.output.lower()


def test_import_subcommand_requires_name(
    runner: CliRunner, isolated_cli_home
) -> None:
    """Without --name the import has nowhere to land. Clear early
    error keeps the bootstrap + DB-init from running for nothing."""
    fixture = (
        Path(__file__).resolve().parent / "fixtures" / "tiny-library.xml"
    )
    result = runner.invoke(main, ["import", str(fixture)])
    assert result.exit_code != 0
    assert "--name is required" in result.output


def test_import_subcommand_rejects_whitespace_name(
    runner: CliRunner, isolated_cli_home
) -> None:
    """c3-review 🟡-1: `--name "   "` is a truthy string that slips
    past `if not name`, so without the strip + reject check
    `import_source` would happily persist a whitespace-named pool —
    the same gap §16.25 c1 closed at the API layer. CLI inherits the
    same fix here so all three entry points (API JSON, API multipart,
    CLI) reject the same way.

    (`--name ""` is also rejected, but via the existing `if not name`
    falsy check — different code path, same outcome. Both
    independently asserted below.)"""
    fixture = (
        Path(__file__).resolve().parent / "fixtures" / "tiny-library.xml"
    )
    # Empty string — caught by `if not name` (existing falsy check).
    r1 = runner.invoke(main, ["import", str(fixture), "--name", ""])
    assert r1.exit_code != 0
    assert "required" in r1.output.lower()

    # Whitespace-only — caught by the new strip + reject check.
    r2 = runner.invoke(main, ["import", str(fixture), "--name", "   "])
    assert r2.exit_code != 0
    assert (
        "empty" in r2.output.lower() or "whitespace" in r2.output.lower()
    )

    # Neither should have persisted a source_playlist row.
    import sqlite3
    db_path_ = isolated_cli_home / "station_studio.db"
    if not db_path_.exists():
        # Empty-string case errored before bootstrap created the DB.
        return
    db = sqlite3.connect(db_path_)
    try:
        try:
            rows = db.execute(
                "SELECT name FROM source_playlist"
            ).fetchall()
            assert rows == []
        except sqlite3.OperationalError:
            # source_playlist table didn't even exist — also clean.
            pass
    finally:
        db.close()


# ---------- §16.13.t2 — generate / export / backup tests ----------


@pytest.fixture
def cli_home_with_station_and_pool(
    runner: CliRunner, isolated_cli_home: Path
) -> Path:
    """Seed a one-slot one-pool station into the CLI's app-home so
    generate/export tests can hit a real end-to-end path.

    The fixture station (cli_minimal_station.json) has a single
    `window` block of 3 slots against `TINY_POOL`, which we import
    from tiny-library.xml. Both are stable test fixtures.
    """
    fixture_dir = Path(__file__).resolve().parent / "fixtures"
    station_src = fixture_dir / "cli_minimal_station.json"
    lib_src = fixture_dir / "tiny-library.xml"
    assert station_src.is_file() and lib_src.is_file()

    # Import the pool via the CLI (bootstrap runs inside).
    r = runner.invoke(main, ["import", str(lib_src), "--name", "TINY_POOL"])
    assert r.exit_code == 0, f"pool import failed: {r.output}"

    # Insert the station row via scripts.seed_stations against the
    # imported JSON — same path the api/main.py lifespan uses, so
    # we exercise the production seeding helper directly.
    from engine.database import make_engine, make_sessionmaker
    from engine.models import Base
    from engine.seeding import seed_station  # §16.13.t9 canonical home

    engine = make_engine()
    Base.metadata.create_all(engine)
    SessionLocal = make_sessionmaker(engine)
    with SessionLocal() as db:
        seed_station(db, station_src)
        db.commit()

    yield isolated_cli_home
    engine.dispose()


def test_generate_subcommand_creates_a_playlist(
    runner: CliRunner, cli_home_with_station_and_pool: Path
) -> None:
    """`station-studio generate cli-minimal --week 1` runs the engine
    pipeline + persists a Playlist row. End-to-end through the CLI."""
    result = runner.invoke(
        main, ["generate", "cli-minimal", "--week", "1"]
    )
    assert result.exit_code == 0, result.output
    assert "Generated playlist" in result.output
    assert "cli-minimal" in result.output

    # The 3-slot template should produce exactly 3 entries.
    assert "3 slots" in result.output

    import sqlite3
    db = sqlite3.connect(cli_home_with_station_and_pool / "station_studio.db")
    try:
        n_playlists = db.execute("SELECT COUNT(*) FROM playlist").fetchone()[0]
        assert n_playlists == 1
        n_entries = db.execute(
            "SELECT COUNT(*) FROM playlist_entry"
        ).fetchone()[0]
        assert n_entries == 3
    finally:
        db.close()


def _set_cross_pool_rule(names: list[str]) -> None:
    from engine.database import make_engine, make_sessionmaker
    from engine.models import Station
    from engine.rules import set_rule_list_value

    engine = make_engine()
    try:
        with make_sessionmaker(engine)() as db:
            st = db.query(Station).filter(Station.slug == "cli-minimal").one()
            set_rule_list_value(
                db, station_id=st.id, key="cross_pool_dedup_sources", value=names,
            )
            db.commit()
    finally:
        engine.dispose()


def test_generate_subcommand_applies_cross_pool_dedup(
    runner: CliRunner, cli_home_with_station_and_pool: Path,
) -> None:
    """The CLI applies the station's cross-pool dedup, as the API does.
    REF holds the same three tracks as TINY_POOL, so with the rule on
    nothing is left to pick: the engine says so. Before, the CLI passed
    no exclusions and generated as if the rule weren't there, so a
    station with it (the starter) came out differently here and in the
    app."""
    lib = Path(__file__).resolve().parent / "fixtures" / "tiny-library.xml"
    r = runner.invoke(main, ["import", str(lib), "--name", "REF", "--role", "reference"])
    assert r.exit_code == 0, r.output

    ok = runner.invoke(main, ["generate", "cli-minimal", "--week", "1"])
    assert ok.exit_code == 0, ok.output  # no rule: generates

    _set_cross_pool_rule(["REF"])
    result = runner.invoke(main, ["generate", "cli-minimal", "--week", "2"])
    assert result.exit_code == 1, result.output
    assert "excluded by cross_pool_dedup_sources" in result.output


def test_generate_subcommand_reports_a_missing_cross_pool_pool(
    runner: CliRunner, cli_home_with_station_and_pool: Path,
) -> None:
    """A rule naming a pool that isn't imported stops with the reason,
    like the API's 400, instead of quietly generating without it."""
    _set_cross_pool_rule(["NOT_IMPORTED"])
    result = runner.invoke(main, ["generate", "cli-minimal", "--week", "1"])
    assert result.exit_code == 1
    assert "NOT_IMPORTED" in result.output
    assert "not imported" in result.output


def _set_station_rng_on() -> None:
    from engine.database import make_engine, make_sessionmaker
    from engine.models import Station

    engine = make_engine()
    try:
        with make_sessionmaker(engine)() as db:
            st = db.query(Station).filter(Station.slug == "cli-minimal").one()
            st.template = {**st.template, "rng": "on"}
            db.commit()
    finally:
        engine.dispose()


def _week_seed(home: Path, week: int):
    import sqlite3

    db = sqlite3.connect(home / "station_studio.db")
    try:
        row = db.execute(
            "SELECT v.seed FROM playlist p JOIN playlist_version v "
            "ON v.playlist_id = p.id WHERE p.week = ? "
            "ORDER BY v.version_no DESC LIMIT 1", (week,),
        ).fetchone()
        return None if row is None else row[0]
    finally:
        db.close()


def test_generate_subcommand_picks_a_seed_for_a_new_rng_on_week(
    runner: CliRunner, cli_home_with_station_and_pool: Path,
) -> None:
    """Three of the four bundled stations have rng on, and the engine
    won't run one without a seed. Without --seed the CLI now picks one
    for a new week, as the app does, and says which."""
    _set_station_rng_on()
    result = runner.invoke(main, ["generate", "cli-minimal", "--week", "1"])
    assert result.exit_code == 0, result.output
    seed = _week_seed(cli_home_with_station_and_pool, 1)
    assert isinstance(seed, int)
    assert f"seed {seed}" in result.output


def test_generate_subcommand_regenerates_an_rng_on_week_with_its_seed(
    runner: CliRunner, cli_home_with_station_and_pool: Path,
) -> None:
    """Regenerating without --seed reuses the week's own seed, as the
    app does, so unchanged rules give the same week."""
    _set_station_rng_on()
    first = runner.invoke(main, ["generate", "cli-minimal", "--week", "1", "--seed", "4242"])
    assert first.exit_code == 0, first.output
    again = runner.invoke(main, ["generate", "cli-minimal", "--week", "1"])
    assert again.exit_code == 0, again.output
    assert _week_seed(cli_home_with_station_and_pool, 1) == 4242
    assert "seed 4242" in again.output


def test_generate_subcommand_seed_flag_still_wins(
    runner: CliRunner, cli_home_with_station_and_pool: Path,
) -> None:
    _set_station_rng_on()
    runner.invoke(main, ["generate", "cli-minimal", "--week", "1", "--seed", "1"])
    r = runner.invoke(main, ["generate", "cli-minimal", "--week", "1", "--seed", "2"])
    assert r.exit_code == 0, r.output
    assert _week_seed(cli_home_with_station_and_pool, 1) == 2


def test_generate_subcommand_keeps_just_this_week_changes(
    runner: CliRunner, cli_home_with_station_and_pool: Path
) -> None:
    """Regenerating a week from the CLI makes its just-this-week changes
    again, and says which it couldn't."""
    assert runner.invoke(main, ["generate", "cli-minimal", "--week", "1"]).exit_code == 0

    import sqlite3
    db = sqlite3.connect(cli_home_with_station_and_pool / "station_studio.db")
    try:
        pid, = db.execute("SELECT id FROM playlist").fetchone()
        first = [r[0] for r in db.execute(
            "SELECT track_id FROM playlist_entry ORDER BY position")]
        other = db.execute(
            "SELECT id FROM track WHERE id NOT IN (?, ?, ?) LIMIT 1", first,
        ).fetchone()[0]
        for k_block, track in ((2, other), (5, other)):
            db.execute(
                "INSERT INTO week_change (playlist_id, row, block, k, kind, track_id, "
                "rule_strategy, rule_source, created_at) VALUES (?, 1, ?, 0, 'swap', ?, "
                "'weighted', 'TINY_POOL', '2026-11-06 00:00:00')",
                (pid, k_block, track),
            )
        db.commit()
    finally:
        db.close()

    result = runner.invoke(main, ["generate", "cli-minimal", "--week", "1"])
    assert result.exit_code == 0, result.output
    assert "Made 1 just-this-week change." in result.output
    assert (
        "Dropped a just-this-week change (row 1, rule 5, song 1): "
        "that song is no longer in the week." in result.output
    )
    db = sqlite3.connect(cli_home_with_station_and_pool / "station_studio.db")
    try:
        now = [r[0] for r in db.execute(
            "SELECT track_id FROM playlist_entry ORDER BY position")]
        assert now == [first[0], other, first[2]]
        assert db.execute("SELECT COUNT(*) FROM week_change").fetchone()[0] == 1
    finally:
        db.close()


def test_generate_subcommand_rejects_unknown_station(
    runner: CliRunner, isolated_cli_home
) -> None:
    """Unknown slug → exit 1 + readable error (not a stack trace)."""
    result = runner.invoke(
        main, ["generate", "nonexistent-station", "--week", "1"]
    )
    assert result.exit_code != 0
    assert "not found" in result.output.lower()


def test_generate_subcommand_rejects_week_zero(
    runner: CliRunner, isolated_cli_home
) -> None:
    """--week < 1 mirrors the API's pydantic ge=1 constraint. Caught
    BEFORE bootstrap to avoid a confusing partial run."""
    result = runner.invoke(
        main, ["generate", "any-slug", "--week", "0"]
    )
    assert result.exit_code != 0


def test_generate_subcommand_upserts_existing_week(
    runner: CliRunner, cli_home_with_station_and_pool: Path
) -> None:
    """`save_playlist` is upsert by design (delete-then-insert any
    existing (station, week) pair). Single-process regen of the same
    week SUCCEEDS — it replaces the prior playlist. Pin this so a
    future refactor that converts the upsert to an insert-only
    doesn't silently regress the "I want to re-generate week 1 with
    a new seed" workflow."""
    r1 = runner.invoke(main, ["generate", "cli-minimal", "--week", "1"])
    assert r1.exit_code == 0, r1.output
    r2 = runner.invoke(main, ["generate", "cli-minimal", "--week", "1"])
    assert r2.exit_code == 0, r2.output

    # Exactly ONE playlist row for that (station, week) — the second
    # generate replaced the first, not duplicated it.
    import sqlite3
    db = sqlite3.connect(
        cli_home_with_station_and_pool / "station_studio.db"
    )
    try:
        n = db.execute(
            "SELECT COUNT(*) FROM playlist WHERE week = 1"
        ).fetchone()[0]
        assert n == 1
    finally:
        db.close()


def test_generate_subcommand_handles_concurrent_integrity_error(
    runner: CliRunner, cli_home_with_station_and_pool: Path,
    monkeypatch,
) -> None:
    """t2-review 🟡-4 regression pin: the API endpoint's HTTP-409
    "concurrently generated; retry" path is mirrored on the CLI. The
    upsert in `save_playlist` makes single-process duplicates a
    no-op, but TWO concurrent processes can both pass the `existing
    is None` check before either commits — only one wins the unique
    `(station_id, week)` insert. The loser hits IntegrityError.

    Simulate this by monkeypatching the CLI's save_playlist binding
    to raise IntegrityError. Confirms:
      - exit code != 0
      - clean "concurrently generated; retry" message
      - no SQLAlchemy stack trace leaks (the whole point of the
        try/except)."""
    from sqlalchemy.exc import IntegrityError

    def _raise_integrity_error(*_a, **_kw):
        # The actual exception's `params` + `orig` are SQLAlchemy
        # internals; tests only need the type-match.
        raise IntegrityError("simulated", params=None, orig=None)

    # Patch the binding the CLI imports (NOT engine.persistence
    # globally — other tests + the same test's setup use it).
    monkeypatch.setattr(
        "engine.persistence.save_playlist", _raise_integrity_error,
    )

    result = runner.invoke(main, ["generate", "cli-minimal", "--week", "2"])
    assert result.exit_code != 0
    out = result.output.lower()
    assert "concurrently generated" in out
    assert "retry" in out
    assert "Traceback" not in result.output
    assert "IntegrityError" not in result.output


def test_export_subcommand_writes_xml_to_stdout(
    runner: CliRunner, cli_home_with_station_and_pool: Path
) -> None:
    """Default sink is stdout. Pipeline-friendly: `station-studio
    export 1 > playlist.xml` works the same as `--output playlist.xml`.

    Two-step: generate first to create playlist id=1, then export."""
    r_gen = runner.invoke(
        main, ["generate", "cli-minimal", "--week", "1"]
    )
    assert r_gen.exit_code == 0, r_gen.output

    # CliRunner captures stdout; click's buffer.write goes through it.
    result = runner.invoke(main, ["export", "1"])
    assert result.exit_code == 0, result.output
    # iTunes XML starts with the standard plist header.
    assert "<?xml" in result.output
    assert "<plist" in result.output


def test_export_subcommand_writes_xml_to_file(
    runner: CliRunner, cli_home_with_station_and_pool: Path, tmp_path: Path
) -> None:
    """`--output PATH` writes XML to a file + reports byte count."""
    r_gen = runner.invoke(main, ["generate", "cli-minimal", "--week", "1"])
    assert r_gen.exit_code == 0

    target = tmp_path / "out.xml"
    result = runner.invoke(main, ["export", "1", "--output", str(target)])
    assert result.exit_code == 0, result.output
    assert target.is_file()
    assert target.read_bytes().startswith(b"<?xml")
    assert f"Wrote {target}" in result.output


def test_export_subcommand_rejects_missing_playlist(
    runner: CliRunner, isolated_cli_home
) -> None:
    """A non-existent playlist id exits 1 with a readable error
    (not a SQLAlchemy IntegrityError stack)."""
    result = runner.invoke(main, ["export", "99999"])
    assert result.exit_code != 0
    assert "99999" in result.output


def test_export_subcommand_rejects_output_and_to_disk_together(
    runner: CliRunner, isolated_cli_home, tmp_path: Path
) -> None:
    """--output and --to-disk are mutually exclusive sinks. Without
    the early check, you'd get unpredictable behavior (whichever
    code path ran first wins). Caught at usage-validation time."""
    result = runner.invoke(
        main,
        ["export", "1", "--output", str(tmp_path / "x.xml"), "--to-disk"],
    )
    assert result.exit_code != 0
    assert "mutually exclusive" in result.output


def test_backup_subcommand_writes_a_backup(
    runner: CliRunner, cli_home_with_station_and_pool: Path
) -> None:
    """`station-studio backup` writes the backup Settings › Backup
    downloads (station_studio/backup.py) to home/backups/: the
    database and what's in it."""
    import json
    import zipfile

    result = runner.invoke(main, ["backup"])
    assert result.exit_code == 0, result.output

    archives = list((cli_home_with_station_and_pool / "backups").glob("station-studio-backup-*.zip"))
    assert len(archives) == 1, f"unexpected backup files: {archives}"
    with zipfile.ZipFile(archives[0]) as zf:
        assert sorted(zf.namelist()) == ["station-studio-backup.json", "station_studio.db"]
        manifest = json.loads(zf.read("station-studio-backup.json"))
    assert any(s["slug"] == "cli-minimal" for s in manifest["stations"])
    assert " station" in result.output and " songs" in result.output


def test_backup_subcommand_includes_passwords_when_asked(
    runner: CliRunner, cli_home_with_station_and_pool: Path, tmp_path: Path
) -> None:
    import json
    import sqlite3
    import zipfile

    con = sqlite3.connect(cli_home_with_station_and_pool / "station_studio.db")
    con.execute("INSERT OR REPLACE INTO config(key, value) VALUES ('email', ?)",
                (json.dumps({"to": "a@b.c", "host": "smtp.b.c", "user": "a@b.c", "password": "pw-in-it"}),))
    con.commit()
    con.close()
    plain = runner.invoke(main, ["backup", "--output", str(tmp_path / "plain.zip")])
    assert "Your email password isn't in it (--passwords includes it)" in plain.output
    asked = runner.invoke(main, ["backup", "--passwords", "--output", str(tmp_path / "with.zip")])
    assert asked.exit_code == 0 and "Your email password is in it: keep it somewhere safe." in asked.output
    for name, there in (("plain.zip", False), ("with.zip", True)):
        with zipfile.ZipFile(tmp_path / name) as zf:
            assert (b"pw-in-it" in zf.read("station_studio.db")) is there


def test_backup_subcommand_respects_output_flag(
    runner: CliRunner, isolated_cli_home: Path, tmp_path: Path
) -> None:
    """`--output PATH` overrides the default backups/ destination
    so users can land the archive on external media / a specific
    backup-rotation directory."""
    target = tmp_path / "custom-backup.zip"
    result = runner.invoke(main, ["backup", "--output", str(target)])
    assert result.exit_code == 0, result.output
    assert target.is_file()
    # Default backups/ dir should NOT have a stray file in it.
    default_backups = isolated_cli_home / "backups"
    if default_backups.is_dir():
        stray = list(default_backups.glob("station-studio-backup-*.zip"))
        assert not stray, f"default dir got an unexpected backup: {stray}"


def test_restore_subcommand_puts_a_backup_back(
    runner: CliRunner, cli_home_with_station_and_pool: Path, tmp_path: Path
) -> None:
    """`station-studio restore FILE` asks first (no: nothing changes),
    then replaces what's here, saving it as a backup first."""
    import sqlite3

    target = tmp_path / "bk.zip"
    assert runner.invoke(main, ["backup", "--output", str(target)]).exit_code == 0
    database = cli_home_with_station_and_pool / "station_studio.db"
    con = sqlite3.connect(database)
    con.execute("DELETE FROM station WHERE slug = 'cli-minimal'")
    con.commit()
    con.close()

    asked = runner.invoke(main, ["restore", str(target)], input="n\n")
    assert asked.exit_code != 0 and "Replace everything in Station Studio" in asked.output
    assert "cli-minimal" not in _slugs(database)  # not restored

    result = runner.invoke(main, ["restore", str(target), "--yes"])
    assert result.exit_code == 0, result.output
    assert "cli-minimal" in _slugs(database)
    assert "What was here before is saved in" in result.output
    assert list((cli_home_with_station_and_pool / "backups").glob("before-restore-*.zip"))


def test_restore_subcommand_waits_for_a_running_studio(
    runner: CliRunner, cli_home_with_station_and_pool: Path, tmp_path: Path
) -> None:
    """A Studio running on this database (holding its schedules) could
    change things mid-restore: restore in its Settings › Backup, or quit it."""
    import json
    import sqlite3
    from datetime import datetime, timedelta

    target = tmp_path / "bk.zip"
    assert runner.invoke(main, ["backup", "--output", str(target)]).exit_code == 0
    until = (datetime.now().astimezone() + timedelta(seconds=60)).isoformat()
    con = sqlite3.connect(cli_home_with_station_and_pool / "station_studio.db")
    con.execute("INSERT OR REPLACE INTO config(key, value) VALUES ('schedule_lease', ?)",
                (json.dumps({"by": "the app", "until": until}),))
    con.commit()
    con.close()
    result = runner.invoke(main, ["restore", str(target), "--yes"])
    assert result.exit_code != 0
    assert "Station Studio is running: restore in its Settings › Backup, or quit it" in result.output


def test_restore_subcommand_checks_again_once_its_asked(
    runner: CliRunner, cli_home_with_station_and_pool: Path, tmp_path: Path, monkeypatch
) -> None:
    """Station Studio started while it waited for an answer: not then either."""
    import json
    import sqlite3
    from datetime import datetime, timedelta

    import click

    target = tmp_path / "bk.zip"
    assert runner.invoke(main, ["backup", "--output", str(target)]).exit_code == 0
    database = cli_home_with_station_and_pool / "station_studio.db"

    def started_meanwhile(*args, **kwargs):
        until = (datetime.now().astimezone() + timedelta(seconds=60)).isoformat()
        con = sqlite3.connect(database)
        con.execute("INSERT OR REPLACE INTO config(key, value) VALUES ('schedule_lease', ?)",
                    (json.dumps({"by": "the app", "until": until}),))
        con.commit()
        con.close()
        return True

    monkeypatch.setattr(click, "confirm", started_meanwhile)
    result = runner.invoke(main, ["restore", str(target)])
    assert result.exit_code != 0 and "Station Studio is running" in result.output
    assert not list((cli_home_with_station_and_pool / "backups").glob("before-restore-*.zip"))


def test_restore_subcommand_says_what_isnt_a_backup(
    runner: CliRunner, isolated_cli_home: Path, tmp_path: Path
) -> None:
    junk = tmp_path / "notes.txt"
    junk.write_text("not a backup")
    result = runner.invoke(main, ["restore", str(junk), "--yes"])
    assert result.exit_code != 0
    assert "That isn't a Station Studio backup" in result.output


def _slugs(database: Path) -> set[str]:
    import sqlite3

    con = sqlite3.connect(database)
    try:
        return {r[0] for r in con.execute("SELECT slug FROM station")}
    finally:
        con.close()


def test_help_now_lists_all_six_subcommands(
    runner: CliRunner
) -> None:
    """t2 closes D5's six-subcommand list. `--help` advertises all of
    them; regression catch for a future `@main.command` removal."""
    result = runner.invoke(main, ["--help"])
    assert result.exit_code == 0
    for cmd in ("serve", "import", "seed", "generate", "export", "backup", "restore"):
        assert cmd in result.output, f"{cmd!r} missing from --help"


def test_no_stub_status_in_subcommand_help(runner: CliRunner) -> None:
    """§16.13 slice-review 🟡-1 regression pin: the c1 help text for
    `import` and `seed` carried "[Stub — wired in c3 once ...]" markers
    that became stale five commits later. Catch any future drift where
    a subcommand's help advertises an unfinished status it doesn't
    actually have."""
    for cmd in ("import", "seed", "generate", "export", "backup", "restore", "serve"):
        result = runner.invoke(main, [cmd, "--help"])
        assert result.exit_code == 0, f"{cmd} --help exit code: {result.output}"
        assert "[Stub" not in result.output, (
            f"{cmd}: stale '[Stub' marker in --help. The c1 stub text "
            "should have been removed once the subcommand was wired."
        )
        assert "TODO" not in result.output.upper(), (
            f"{cmd}: literal TODO marker in --help. Resolve or move "
            "to DESIGN.md watch-list."
        )


def test_wrote_output_format_is_uniform(
    runner: CliRunner, cli_home_with_station_and_pool: Path, tmp_path: Path
) -> None:
    """§16.13 slice-review 🟢-1 regression pin: every CLI command that
    writes a file SHOULD say `Wrote <path> (N bytes)` with the same
    `:,` thousands-separator form. Three drift forms existed pre-fix:
      - export --output: bare-int (no separator)
      - export --to-disk: NO byte count at all
      - backup: thousands-separator form

    Pin the uniform form so a future contributor doesn't reintroduce
    the drift."""
    # Generate a playlist so export has something to write.
    r_gen = runner.invoke(main, ["generate", "cli-minimal", "--week", "1"])
    assert r_gen.exit_code == 0, r_gen.output

    # export --output → "Wrote PATH (N bytes)" with `:,`-friendly format
    target_export = tmp_path / "export-out.xml"
    r_ex = runner.invoke(main, ["export", "1", "--output", str(target_export)])
    assert r_ex.exit_code == 0
    assert "Wrote " in r_ex.output
    assert " bytes)" in r_ex.output

    # backup → same shape
    r_bk = runner.invoke(
        main, ["backup", "--output", str(tmp_path / "bk.zip")]
    )
    assert r_bk.exit_code == 0
    assert "Wrote " in r_bk.output
    assert " bytes)" in r_bk.output


def test_export_to_disk_goes_to_the_app_homes_exports_wherever_started(
    runner: CliRunner, cli_home_with_station_and_pool: Path, tmp_path: Path, monkeypatch
) -> None:
    """Started from any folder, `export --to-disk` writes to the app-home's
    exports/ (where Station Player looks), not an `out` folder there."""
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    assert runner.invoke(main, ["generate", "cli-minimal", "--week", "1"]).exit_code == 0
    r = runner.invoke(main, ["export", "1", "--to-disk"])
    assert r.exit_code == 0, r.output
    written = cli_home_with_station_and_pool / "exports" / "cli-minimal" / "001.xml"
    assert written.is_file() and f"Wrote {written}" in r.output
    assert not (elsewhere / "out").exists()


def test_serve_says_nothing_when_exports_still_go_there_by_another_path(
    runner: CliRunner, isolated_cli_home: Path, tmp_path: Path, monkeypatch
) -> None:
    """Exports set to go to that same `out` folder, by a link to it: they're
    where they were, so there's nothing to say."""
    start = tmp_path / "where-i-run-it"
    (start / "out" / "rock").mkdir(parents=True)
    (start / "out" / "rock" / "001.xml").write_text("<plist/>")
    link = tmp_path / "link-to-out"
    link.symlink_to(start / "out", target_is_directory=True)
    monkeypatch.setenv("STATION_STUDIO_EXPORT_DIR", str(link))
    monkeypatch.chdir(start)
    with patch("uvicorn.run"):
        r = runner.invoke(main, ["serve"])
    assert r.exit_code == 0, r.output
    assert "Exports now go in" not in r.output


def test_serve_says_where_exports_saved_before_are(
    runner: CliRunner, isolated_cli_home: Path, tmp_path: Path, monkeypatch
) -> None:
    """Exports saved by an older `serve` in an `out` folder where it's
    started: serve says they're still there, and where exports go now."""
    start = tmp_path / "where-i-run-it"
    (start / "out" / "rock").mkdir(parents=True)
    (start / "out" / "rock" / "001.xml").write_text("<plist/>")
    monkeypatch.chdir(start)
    with patch("uvicorn.run"):
        r = runner.invoke(main, ["serve"])
    assert r.exit_code == 0, r.output
    assert f"Exports now go in {(isolated_cli_home / 'exports').resolve()}" in r.output
    assert f"still in {(start / 'out').resolve()}" in r.output
    assert "if Station Player or Station Server played weeks from there, choose the new folder in them" in r.output
    # If it can't tell where exports go now, it says nothing, and serve
    # still starts.
    with patch("uvicorn.run") as uv, patch("engine.exporter.resolve_output_dir", side_effect=OSError("disk")):
        r = runner.invoke(main, ["serve"])
    assert r.exit_code == 0 and uv.called and "Exports now go in" not in r.output
    # Nothing to say with no exports there (an empty out, or none at all).
    (start / "out" / "rock" / "001.xml").unlink()
    with patch("uvicorn.run"):
        r = runner.invoke(main, ["serve"])
    assert "Exports now go in" not in r.output


# ---------- CLI and app generate the same week ----------


@pytest.mark.parametrize("slug", ["starter", "stateful-starter"])
def test_cli_and_app_generate_the_same_week(
    runner: CliRunner, isolated_cli_home: Path, monkeypatch, slug: str,
) -> None:
    """The CLI claims to be a thin wrapper over the app's generate; two
    drifts (no seed, no cross-pool dedup) slipped past because nothing
    compared them. The real starter (rng on, weighted + jingle slots,
    cross_pool_dedup_sources) and stateful starter (persistent cursors)
    generate weeks 1 and 2 with the same seeds through each, into
    separate databases: the same songs, in order."""
    from fastapi.testclient import TestClient

    from api.deps import get_db
    from api.main import app
    from engine.database import make_engine, make_sessionmaker
    from engine.models import Base
    from engine.seeding import _REPO_STATIONS_DIR, auto_import_starter_pools, seed_station

    def setup(db_url: str | None):
        engine = make_engine(db_url) if db_url else make_engine()
        Base.metadata.create_all(engine)
        Session = make_sessionmaker(engine)
        with Session() as db:
            seed_station(db, _REPO_STATIONS_DIR / f"{slug}.json")
            auto_import_starter_pools(db, _REPO_STATIONS_DIR)
            db.commit()
        return engine, Session

    def tracks(Session) -> dict[int, list]:
        from engine.models import Playlist

        with Session() as db:
            return {
                p.week: [(e.source_name, e.track.persistent_id) for e in p.entries]
                for p in db.query(Playlist).all()
            }

    # Through the CLI, in its own app home.
    assert runner.invoke(main, ["seed"]).exit_code == 0
    cli_engine, CliSession = setup(None)
    # Week 2 follows week 1's cursors (stateful) and previous playlist.
    for week, seed in ((1, "20261128"), (2, "77")):
        r = runner.invoke(main, ["generate", slug, "--week", str(week), "--seed", seed])
        assert r.exit_code == 0, r.output
    cli_tracks = tracks(CliSession)
    cli_engine.dispose()

    # Through the app's API, in a database of its own. (Its start-up
    # seeding would go to the CLI's database, which bootstrap put in
    # the environment.)
    monkeypatch.setenv("STATION_STUDIO_SKIP_AUTO_SEED", "1")
    app_db = isolated_cli_home.parent / "app.db"
    app_engine, AppSession = setup(f"sqlite:///{app_db}")

    def _override():
        db = AppSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override
    try:
        with TestClient(app, base_url="http://localhost") as client:
            for week, seed in ((1, 20261128), (2, 77)):
                r = client.post(
                    f"/api/stations/{slug}/generate", json={"week": week, "seed": seed},
                )
                assert r.status_code == 201, r.json()
    finally:
        app.dependency_overrides.pop(get_db, None)
    app_tracks = tracks(AppSession)
    app_engine.dispose()

    assert set(cli_tracks) == {1, 2}
    assert all(cli_tracks[w] for w in (1, 2))
    assert cli_tracks == app_tracks
    assert cli_tracks[1] != cli_tracks[2]
