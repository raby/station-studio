"""§16.13 c1 + t2 — `station-studio` CLI entry point.

D5 scope (c1-c3): `serve` + `import` + `seed`. The install-essentials
— an installed user with no repo checkout can start the app, import
their own pools, and re-seed the bundled examples.

t2 scope (this commit): `generate` + `export` + `backup`. The full
design list — installed-user scripting without a repo. Cron-able
generation, and file-or-stdout XML export. `backup` and `restore`
(station_studio/backup.py) are Settings › Backup's.

All the subcommands share the same shape:
  * Click subcommand under the `main` group.
  * `bootstrap()` runs FIRST so the app-home + DB env vars are set
    before any engine/api import touches `engine.database`.
  * Lazy imports for everything beyond `click` + `pathlib` — keeps
    `--help` snappy (no fastapi/sqlalchemy/uvicorn load cost just
    to print help).
  * Errors go to stderr + exit 1 (Click's `ctx.exit(1)`); successes
    print a one-line summary to stdout for shell-pipeline use.
"""
from __future__ import annotations

import random
from pathlib import Path

import click

from station_studio import __version__


def _bootstrap() -> None:
    """Every command's first step (station_studio/bootstrap.py), its
    progress printed. If an update can't copy the database first, the
    database is left as it was: say why in plain words, not a traceback."""
    from station_studio.bootstrap import CopyBeforeUpdateError, bootstrap

    try:
        bootstrap(echo=click.echo)
    except CopyBeforeUpdateError as exc:
        raise click.ClickException(str(exc)) from exc


# Defaults match `run.py` (the existing dev entry point) so muscle
# memory carries over: 127.0.0.1:8001. Override via --host / --port.
_DEFAULT_HOST = "127.0.0.1"
_DEFAULT_PORT = 8001


@click.group(
    name="station-studio",
    help=(
        "Open-source playlist generator for hobbyist radio stations.\n\n"
        "Run `station-studio serve` to start the app, then open "
        "http://localhost:8001 in a browser."
    ),
)
@click.version_option(__version__, prog_name="station-studio")
def main() -> None:
    """Group entry — Click dispatches to subcommands."""


@main.command(name="serve", help="Start the FastAPI app (the web UI + API).")
@click.option(
    "--host",
    default=_DEFAULT_HOST,
    show_default=True,
    help=(
        "Bind address. Default 127.0.0.1 (loopback only). For other "
        "computers, also list the names they'll use in "
        "STATION_STUDIO_ALLOWED_HOSTS."
    ),
)
@click.option(
    "--port",
    type=int,
    default=_DEFAULT_PORT,
    show_default=True,
    help="Port to bind. Default 8001 (matches the dev `run.py`).",
)
def serve(host: str, port: int) -> None:
    """Run uvicorn against `api.main:app`.

    `workers=1` is HARDCODED, not configurable. The §16.11 job tracker
    holds state in-memory per worker — multi-worker yields spurious
    poll-404s when the frontend's status fetch lands on a different
    worker. Until the DB-backed job state (§16.21+) lands, single
    worker is the only correct mode. The constraint is enforced here
    so an installed user can't accidentally trip it via uvicorn flags.
    """
    # §16.13 c3: bootstrap before uvicorn. ensure_home + migrations +
    # bundled-stations copy land BEFORE api.main is imported (uvicorn
    # imports its `app` arg lazily, so the env vars bootstrap sets
    # apply to engine.database / scripts.seed_stations once they
    # eventually do load).
    _bootstrap()

    # Imported lazily so `station-studio --version` (or --help on other
    # subcommands) doesn't pay the uvicorn import cost.
    import uvicorn

    click.echo(f"Starting station-studio on http://{host}:{port}")
    click.echo("(single worker — see DESIGN.md §16.11 / §16.13)")
    for hint in (_earlier_exports_hint(Path.cwd()), _other_computers_hint(host)):
        if hint:
            click.echo(hint)
    uvicorn.run(
        "api.main:app",
        host=host,
        port=port,
        workers=1,
        reload=False,
    )


def _earlier_exports_hint(start: Path) -> str | None:
    """Before 1.34, `serve` saved exports in an `out` folder in whatever
    folder it was started from. If that's here and has exports in it, say
    where they are and where exports go now (after bootstrap). Only a
    note: if it can't tell, it says nothing rather than stop serve."""
    earlier = start / "out"
    try:
        if not earlier.is_dir() or not any(earlier.glob("*/*.xml")):
            return None
        from engine.database import make_engine, make_sessionmaker
        from engine.exporter import resolve_output_dir

        db_engine = make_engine()
        try:
            with make_sessionmaker(db_engine)() as db:
                now = resolve_output_dir(db)
        finally:
            db_engine.dispose()
    except Exception:  # noqa: BLE001 - a note must never keep Studio from starting
        return None
    if now == earlier.resolve():  # resolve_output_dir resolves links too
        return None
    return (f"Exports now go in {now} (Settings › Exports shows where). Ones saved before are still in "
            f"{earlier.resolve()}: copy them across to see them in Station Studio, and if Station Player or "
            "Station Server played weeks from there, choose the new folder in them.")


def _other_computers_hint(host: str, environ=None) -> str | None:
    """Bound where other computers can reach it, Studio still answers only
    to this computer's own names (api/guard.py) until told which others
    to answer to: say so, rather than leave a 403 to puzzle over."""
    import os

    from api.guard import ALLOWED_HOSTS_ENV, LOCAL_HOSTS, hostname

    environ = os.environ if environ is None else environ
    if (hostname(host) or host) in LOCAL_HOSTS or environ.get(ALLOWED_HOSTS_ENV, "").strip():
        return None
    return (f"Listening on {host}, where other computers can reach it, but Station Studio only answers at localhost "
            f"and 127.0.0.1 until {ALLOWED_HOSTS_ENV} lists the names or addresses they'll use "
            f"(comma-separated, or * for any).")


@main.command(
    name="app",
    help=(
        "Open Station Studio in the browser, starting it first if it isn't "
        "running. Like `serve`, plus a Quit button on the page. What the "
        "downloaded Mac and Windows apps run."
    ),
)
@click.option(
    "--port",
    type=int,
    default=_DEFAULT_PORT,
    show_default=True,
    help="Port to use (always on 127.0.0.1).",
)
@click.option("--no-browser", is_flag=True, help="Don't open the browser.")
@click.pass_context
def app_cmd(ctx: click.Context, port: int, no_browser: bool) -> None:
    from station_studio.desktop import main as desktop_main

    ctx.exit(desktop_main(["--port", str(port), *(["--no-browser"] if no_browser else [])]))


@main.command(
    name="import",
    help=(
        "Import an iTunes XML as a named pool. Reads PATH, creates a "
        "source_playlist row in the app-home's DB, inserts/updates tracks. "
        "Mirrors the POST /api/sources/upload endpoint."
    ),
)
@click.argument("path", required=False)
@click.option("--name", help="Pool name (e.g. DAYTIME, JINGLES).")
@click.option(
    "--role",
    type=click.Choice(["content", "reference"]),
    default="content",
    show_default=True,
    help="content = engine samples from this pool; reference = cross-ref only.",
)
@click.pass_context
def import_cmd(
    ctx: click.Context, path: str | None, name: str | None, role: str
) -> None:
    """§16.13 c3 — wired implementation.

    Imports an iTunes XML at PATH as a pool named --name. Uses the
    app-home's DB (bootstrap runs first to ensure the DB is migrated
    + env vars are set). Direct DB access; no running server needed.

    Mirrors the /api/sources/import endpoint's contract: ValueError
    surfaces as a CLI 400-equivalent (exit 1, error message); any
    other exception bubbles up.
    """
    if not path:
        click.echo("Error: PATH (iTunes XML file) is required.", err=True)
        ctx.exit(1)
    if not name:
        click.echo("Error: --name is required.", err=True)
        ctx.exit(1)
    # §16.13.t6: shared validator in engine/importer.py — same rule the
    # API's _validate_name uses (was inlined here in c3 review 🟡-1;
    # hoisted to engine/ in t6). ValueError surfaces as a clean exit-1
    # with the engine's canonical error message; the CLI just prefixes
    # "Error: " for terminal readability.
    from engine.importer import validate_pool_name
    try:
        name = validate_pool_name(name)
    except ValueError as e:
        click.echo(f"Error: {e}.", err=True)
        ctx.exit(1)

    _bootstrap()

    # Imports stay lazy — keeps `station-studio --help` snappy.
    from engine.database import make_engine, make_sessionmaker
    from engine.importer import import_source
    from engine.models import Base

    xml_path = Path(path).expanduser().resolve()
    if not xml_path.is_file():
        click.echo(f"Error: file not found: {xml_path}", err=True)
        ctx.exit(1)

    engine = make_engine()
    try:
        Base.metadata.create_all(engine)
        SessionLocal = make_sessionmaker(engine)

        try:
            with SessionLocal() as db:
                summary = import_source(db, xml_path, name, role=role)
                db.commit()
        except ValueError as e:
            click.echo(f"Error: {e}", err=True)
            ctx.exit(1)

        tracks = summary.get("tracks_imported", "?")
        click.echo(
            f"Imported {tracks} tracks into pool '{name}' (role: {role})."
        )
    finally:
        # After the session has closed, however the command ends (ctx.exit
        # included): disposing first would leave its connection open.
        engine.dispose()


@main.command(
    name="seed",
    help=(
        "(Re)copy any MISSING bundled example stations into the app-home's "
        "stations dir. Existing files are preserved (user edits aren't "
        "clobbered); delete a station and re-run to restore it."
    ),
)
def seed() -> None:
    """§16.13 c3 — wired implementation.

    Copies any MISSING bundled stations into the app-home's stations
    dir. Existing files are preserved (so user edits aren't clobbered
    between runs); deleting a station first and re-running `seed`
    restores it. The bootstrap step does the actual copy work — this
    subcommand is mostly the explicit re-run affordance for "I
    deleted Classics, get it back."

    A future `seed --force` would overwrite existing files (factory
    reset). Out of scope for c3; queue if a real user asks.
    """
    _bootstrap()


# ---------- §16.13.t2 — generate / export / backup ----------


@main.command(
    name="generate",
    help=(
        "Generate a playlist for one station and one week. Persists "
        "Playlist + Trace rows + advances cursors. Equivalent to the "
        "POST /api/stations/{slug}/generate endpoint, runnable without "
        "a running server. Prints the new playlist id on success."
    ),
)
@click.argument("slug")
@click.option(
    "--week",
    type=int,
    required=True,
    help="Week number to generate (1-based, integer ≥ 1).",
)
@click.option(
    "--seed",
    type=int,
    default=None,
    help=(
        "The random seed, for a station with randomness on. Default, as "
        "in the app: regenerating a week reuses the seed it was "
        "generated with; a new week gets a new one. The seed used is "
        "printed. Ignored when randomness is off."
    ),
)
@click.pass_context
def generate_cmd(
    ctx: click.Context, slug: str, week: int, seed: int | None
) -> None:
    """Run the engine pipeline against an installed app-home's DB.

    Mirrors `api/routers/generate.py:generate_playlist` step-for-step —
    same load_pools / load_alias_map / load_excluded_mix_ids /
    load_excluded_track_pids / load_previous_playlist / plan_cursors
    sequence, the same seed choice (regeneration_seed), same
    `save_playlist` + `finish_cursors` post-call. The CLI is a thin
    wrapper, NOT a parallel implementation, so engine bug fixes (and
    bugs!) land here automatically.

    Errors that match the API endpoint's HTTPException paths:
      * unknown station slug → exit 1, message "station ... not found"
      * template parse error → exit 1, message from TemplateError
      * missing source pool → exit 1, message from ValueError

    Week < 1 is rejected by Click's int conversion + the explicit
    check below — mirrors the GenerateRequest pydantic `ge=1`.
    """
    if week < 1:
        click.echo("Error: --week must be ≥ 1.", err=True)
        ctx.exit(1)

    _bootstrap()

    # Lazy: full engine import chain (sqlalchemy, generator, etc).
    from sqlalchemy.exc import IntegrityError

    from engine.database import make_engine, make_sessionmaker
    from engine.generator import generate as engine_generate
    from engine.models import Base, Station
    from engine.persistence import (
        finish_cursors, load_alias_map, plan_cursors,
        load_excluded_mix_ids, load_excluded_track_pids, load_pools,
        load_previous_playlist, max_mix_exclusion_window,
        regeneration_seed, save_playlist,
    )
    from engine.rules import get_rule_value
    from engine.template import TemplateError, parse_template
    from engine.week_change_store import (
        EngineInputs, apply_changes, forget_dropped, saved_items,
    )

    db_engine = make_engine()
    try:
        Base.metadata.create_all(db_engine)
        SessionLocal = make_sessionmaker(db_engine)

        with SessionLocal() as db:
            station = db.query(Station).filter(Station.slug == slug).first()
            if station is None:
                click.echo(f"Error: station '{slug}' not found.", err=True)
                ctx.exit(1)

            try:
                template = parse_template(station.template)
            except TemplateError as e:
                click.echo(f"Error: stored template is invalid: {e}", err=True)
                ctx.exit(1)

            try:
                pools = load_pools(db, template)
            except ValueError as e:
                click.echo(f"Error: {e}", err=True)
                ctx.exit(1)

            # t2-review 🟡-1: resolve `artist_dedup_window` and pass it as
            # `weighted_window_default` to the engine — same as the API
            # endpoint does (§14.29). Without this, a station with a
            # `weighted` block + an `artist_dedup_window` rule would
            # generate different playlists from CLI vs API for the same
            # week. The CLI claims thin-wrapper status — drift here
            # invalidates that claim.
            artist_dedup_window = get_rule_value(
                db, station_id=station.id, key="artist_dedup_window",
            )
            mix_exclusion_weeks = get_rule_value(
                db, station_id=station.id, key="mix_exclusion_weeks",
            )
            cursor_advance_step = get_rule_value(
                db, station_id=station.id, key="cursor_advance_step",
            )
            cursor_reset_cycle = get_rule_value(
                db, station_id=station.id, key="cursor_reset_cycle",
            )

            excluded_mix_ids = load_excluded_mix_ids(
                db, station_id=station.id,
                window=max_mix_exclusion_window(
                    template, default=mix_exclusion_weeks,
                ),
                week=week,
            )
            alias_map = load_alias_map(db)
            previous_playlist = load_previous_playlist(
                db, station_id=station.id, current_week=week,
            )
            # A past week starts from the positions it was generated with;
            # only the latest week moves the live cursors (plan_cursors).
            cursor_plan = plan_cursors(
                db, station_id=station.id, template=template, week=week,
            )
            named_cursor_positions = cursor_plan.positions

            # §16.14.t5 cross-pool dedup, as the API does: without it the
            # CLI ignored `cross_pool_dedup_sources` and the starter's
            # weighted blocks could pick tracks its reference pool rules
            # out, so the same week came out differently here and in
            # the app. Fails loud on a missing or content-role pool, like
            # the API's 400.
            try:
                excluded_track_pids = load_excluded_track_pids(
                    db, station_id=station.id,
                )
            except (ValueError, TemplateError) as e:
                click.echo(f"Error: {e}", err=True)
                ctx.exit(1)

            # rng='on' needs a seed, and the engine won't pick one. As
            # the app: regenerating reuses the week's own (so unchanged
            # rules give the same week), and a new week gets a new one,
            # in the range the station page's seeds come from.
            if seed is None and template.rng == "on":
                seed = regeneration_seed(db, station_id=station.id, week=week)
                if seed is None:
                    seed = random.randrange(2**31)

            inputs = EngineInputs(
                week=week, seed=seed,
                excluded_mix_ids=excluded_mix_ids,
                alias_map=alias_map,
                previous_playlist=previous_playlist,
                # t2-review 🟡-1: was missing — now matches the API.
                weighted_window_default=artist_dedup_window,
                named_cursor_positions=named_cursor_positions,
                excluded_track_pids=excluded_track_pids,
            )
            try:
                result = engine_generate(template, pools, **inputs.kwargs())
                # The week's just-this-week changes, made again.
                applied = apply_changes(
                    db, result, saved_items(db, station_id=station.id, week=week),
                    template=template, template_raw=station.template,
                    pools=pools, inputs=inputs,
                )
                result = applied.result
            # t2-review 🟢-1: broaden the catch from `ValueError` to
            # `Exception` — same as the API's `except Exception` →
            # HTTPException(400). Mid-generate failures from malformed
            # templates / corrupt DB rows surface as a clean exit-1 +
            # readable error instead of a Python stack trace.
            except Exception as e:  # noqa: BLE001 — match API surface
                click.echo(f"Error: generation failed: {e}", err=True)
                ctx.exit(1)

            # t2-review 🟡-4: handle the concurrent-regen race the same way
            # the API does (HTTP 409 → CLI exit 1 + retry message). Without
            # this, two `station-studio generate` processes racing the same
            # station+week — exactly the cron-misconfiguration case t2's
            # design rationale calls out — get a SQLAlchemy stack trace.
            try:
                playlist = save_playlist(
                    db, station=station, result=result,
                    week=week, template=template,
                    cursor_positions=cursor_plan.positions,
                )
                forget_dropped(db, applied.dropped)
                db.commit()
            except IntegrityError:
                db.rollback()
                click.echo(
                    "Error: a playlist for this station and week was "
                    "concurrently generated; retry.",
                    err=True,
                )
                ctx.exit(1)

            # t2-review 🟡-2: advance_cursors ONLY when the template opts
            # into persistent cursors. The API endpoint has this guard;
            # the CLI was calling unconditionally, doing work that didn't
            # belong for stateless templates (Rebirth Classics et al).
            # t2-review 🟡-3: pass raw rule values (None or int) so
            # `advance_cursors` applies its own internal default. The
            # previous `or 120 / or 0` form silently turned a user-set
            # rule of 0 into 120 — exactly the legitimate-zero footgun.
            if cursor_plan.moves_live:
                finish_cursors(
                    db, plan=cursor_plan, station_id=station.id,
                    template=template, pools=pools,
                    advance_step=cursor_advance_step,
                    reset_cycle=cursor_reset_cycle,
                    week=week,
                )
                db.commit()

            used = f", seed {seed}" if template.rng == "on" else ""
            click.echo(
                f"Generated playlist {playlist.id} for '{slug}' week {week} "
                f"({len(result.picks)} slots{used})."
            )
            if applied.applied:
                n = len(applied.applied)
                click.echo(f"Made {n} just-this-week change{'s' if n != 1 else ''}.")
            for d in applied.dropped:
                click.echo(
                    f"Dropped a just-this-week change (row {d.change.row}, rule "
                    f"{d.change.block}, song {d.change.k + 1}): {d.reason}."
                )
    finally:
        # After the session has closed, however the command ends (ctx.exit
        # included): disposing first would leave its connection open.
        db_engine.dispose()


@main.command(
    name="export",
    help=(
        "Export a generated playlist as iTunes XML. Default: writes to "
        "stdout (pipe-friendly). With `--output PATH`, writes to a file. "
        "With `--to-disk`, writes to the configured export directory "
        "({export_dir}/{station-slug}/{week:03d}.xml)."
    ),
)
@click.argument("playlist_id", type=int)
@click.option(
    "--output", "-o",
    type=click.Path(dir_okay=False, writable=True, path_type=Path),
    default=None,
    help="Write the XML to this file path (creates parent dirs).",
)
@click.option(
    "--to-disk",
    is_flag=True,
    default=False,
    help=(
        "Write to the configured exports dir using the standard layout "
        "{exports}/{slug}/{week:03d}.xml. Mutually exclusive with --output."
    ),
)
@click.pass_context
def export_cmd(
    ctx: click.Context,
    playlist_id: int,
    output: Path | None,
    to_disk: bool,
) -> None:
    """Wraps `engine.exporter.export_playlist` (in-memory bytes) or
    `engine.exporter.export_playlist_to_disk` (configured-dir layout).

    The default (stdout) path is the pipeable form — `station-studio
    export 42 > playlist.xml` works the same as `--output playlist.xml`,
    AND composes with shell redirection / `wc` / `xmllint` / etc.

    --output and --to-disk are mutually exclusive (different sinks).
    Passing both is a usage error (exit 1) — Click can't natively
    express the constraint, so check explicitly.
    """
    if output is not None and to_disk:
        click.echo(
            "Error: --output and --to-disk are mutually exclusive.",
            err=True,
        )
        ctx.exit(1)

    _bootstrap()

    import sys

    from engine.database import make_engine, make_sessionmaker
    from engine.exporter import export_playlist, export_playlist_to_disk
    from engine.models import Base

    db_engine = make_engine()
    try:
        Base.metadata.create_all(db_engine)
        SessionLocal = make_sessionmaker(db_engine)

        try:
            with SessionLocal() as db:
                if to_disk:
                    target = export_playlist_to_disk(db, playlist_id)
                    # §16.13 slice-review 🟢-1: uniform "Wrote ... (N bytes)"
                    # output across export + backup. The --to-disk path used
                    # to omit the byte count; the --output path used a bare
                    # int; backup used a thousands-separator int. One form
                    # now, everywhere: `:,` for readability.
                    size = target.stat().st_size
                    click.echo(f"Wrote {target} ({size:,} bytes)")
                    return
                xml_bytes = export_playlist(db, playlist_id)
        except ValueError as e:
            # `Playlist {id} not found` lands here.
            click.echo(f"Error: {e}", err=True)
            ctx.exit(1)

        if output is not None:
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_bytes(xml_bytes)
            click.echo(f"Wrote {output} ({len(xml_bytes):,} bytes)")
            return

        # Default: stdout. Use the buffer to write bytes (Click's
        # `click.echo` is text-mode; iTunes XML is utf-8 bytes, but writing
        # to sys.stdout.buffer keeps the exact byte sequence the on-disk
        # path would produce — bit-for-bit identical between `--output
        # foo.xml` and `> foo.xml`).
        sys.stdout.buffer.write(xml_bytes)
    finally:
        # After the session has closed, however the command ends (ctx.exit
        # included): disposing first would leave its connection open.
        db_engine.dispose()


@main.command(
    name="backup",
    help=(
        "Back up Studio: its stations, songs, weeks, schedules and settings, "
        "in one .zip (as Settings › Backup downloads), written to the home's "
        "backups/ folder unless --output says where. Restore it with "
        "`station-studio restore`, or in Settings › Backup."
    ),
)
@click.option(
    "--output", "-o",
    type=click.Path(dir_okay=False, writable=True, path_type=Path),
    default=None,
    help=(
        "Where to write the backup. Default: "
        "$STATION_STUDIO_HOME/backups/station-studio-backup-YYYYMMDD-HHMMSS.zip"
    ),
)
@click.option(
    "--passwords", is_flag=True,
    help="Include the email password (left out otherwise): keep the backup somewhere safe.",
)
@click.pass_context
def backup_cmd(ctx: click.Context, output: Path | None, passwords: bool) -> None:
    """station_studio/backup.py has what's in a backup (everything is
    in the database; the email password is left out unless --passwords)."""
    _bootstrap()

    import datetime as _dt

    from station_studio import backup

    try:
        database = backup.live_database()
        if output is None:
            stamp = _dt.datetime.now().strftime("%Y%m%d-%H%M%S")
            output = backup.backups_folder(database) / f"station-studio-backup-{stamp}.zip"
        else:
            output = output.expanduser().resolve()
        about = backup.make(database, output, password=passwords)
    except backup.BackupError as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"Wrote {output} ({output.stat().st_size:,} bytes): {_summary(about)}")
    if about.email_password:
        click.echo("Your email password isn't in it (--passwords includes it): enter it again in "
                   "Settings › Email after restoring on another computer.")
    if about.passwords:
        click.echo("Your email password is in it: keep it somewhere safe.")


def _summary(about) -> str:
    n = len(about.stations)
    return (f"{n} station{'' if n == 1 else 's'}, {about.songs:,} song{'' if about.songs == 1 else 's'}, "
            f"{about.weeks:,} week{'' if about.weeks == 1 else 's'}")


@main.command(
    name="restore",
    help=(
        "Restore Studio from a backup (a .zip from Settings › Backup or "
        "`station-studio backup`, or a database copy from backups/): "
        "everything in Studio is replaced with what's in it, after what's "
        "here is saved as a backup in backups/. With Station Studio "
        "running, restore in its Settings › Backup instead."
    ),
)
@click.argument("file", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("--yes", "-y", is_flag=True, help="Don't ask first.")
@click.pass_context
def restore_cmd(ctx: click.Context, file: Path, yes: bool) -> None:
    _bootstrap()

    from station_studio import backup

    try:
        database = backup.live_database()
        if backup.in_use(database):
            raise click.ClickException(
                "Station Studio is running: restore in its Settings › Backup, or quit it and try again.")
        about = backup.inspect(file)
    except backup.BackupError as exc:
        raise click.ClickException(str(exc)) from exc
    made = f", made {about.created.replace('T', ' ')[:16]} by Station Studio {about.version}" \
        if about.created and about.version else ""
    click.echo(f"{file.name}{made}: {_summary(about)}.")
    for station in about.stations:
        click.echo(f"  {station['name']}")
    if about.older:
        click.echo("It's from an older Studio: it's updated as it's restored.")
    if not yes:
        click.confirm("Replace everything in Station Studio with this backup?", abort=True)
    if backup.in_use(database):  # started while it asked
        raise click.ClickException(
            "Station Studio is running: restore in its Settings › Backup, or quit it and try again.")
    try:
        restored = backup.restore(file, database)
    except backup.BackupError as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"Restored. What was here before is saved in {restored.saved}.")
    for note in restored.notes:
        click.echo(note)

if __name__ == "__main__":
    main()
