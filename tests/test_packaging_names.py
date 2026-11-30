"""Each app's names, as its code knows them (appinfo.py), match what its
packaging builds and releases. Update now looks for exactly the files the
installer workflows make (StationPlayer-0.24.0-mac-apple-silicon.dmg), in
the release the publish workflow tags (player-v0.24.0), and the Mac app's
helper is the one the PyInstaller spec builds: a rename in one place and
not the other would only show when someone pressed Update now."""
from __future__ import annotations

import re
import tomllib
from pathlib import Path

import pytest
from station_appkit.selfupdate import asset_name

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"

APPS = {
    # app module, its folder, spec, installer, installers workflow, release workflow
    "studio": ("station_studio", ROOT, "packaging/station-studio.spec", "packaging/windows/installer.iss",
               "studio-installers.yml", "publish-studio-app.yml"),
    "player": ("station_player", ROOT / "player", "player/packaging/station-player.spec",
               "player/packaging/windows/installer.iss", "player-installers.yml", "publish-player.yml"),
    "server": ("station_server", ROOT / "server", "server/packaging/station-server.spec",
               "server/packaging/windows/installer.iss", "server-installers.yml", "publish-server.yml"),
}


def app_of(module: str):
    return __import__(f"{module}.appinfo", fromlist=["APP"]).APP


@pytest.mark.parametrize("key", APPS)
def test_version_is_the_same_everywhere(key):
    module, folder, *_ = APPS[key]
    app = app_of(module)
    pyproject = tomllib.loads((folder / "pyproject.toml").read_text())
    assert app.version == pyproject["project"]["version"] == __import__(module).__version__


@pytest.mark.parametrize("key", APPS)
def test_the_mac_app_and_its_helper_are_what_the_spec_builds(key):
    module, _, spec, *_ = APPS[key]
    app = app_of(module)
    text = (ROOT / spec).read_text()
    assert re.search(r'^NAME = "([^"]+)"', text, re.M).group(1) == app.name  # unpacked from the .dmg by name
    assert re.search(r'^HELPER = "([^"]+)"', text, re.M).group(1) == app.mac_helper


@pytest.mark.parametrize("key", ["studio", "server"])
def test_the_windows_setup_hands_links_on(key):
    """station-…://open (the other apps' Help) must reach the app to show its
    window: the link registered runs the app with the link, and no flag
    that keeps the window away. (Station Player registers its own link
    when it first starts: station_player.desktop.)"""
    module, _, _, installer, *_ = APPS[key]
    scheme = __import__(f"{module}.{'desktop' if key == 'studio' else '__main__'}", fromlist=["URL_SCHEME"]).URL_SCHEME
    line = next(x for x in (ROOT / installer).read_text().splitlines()
                if rf'Subkey: "Software\Classes\{scheme}\shell\open\command"' in x)
    value = re.search(r'ValueData: "(.*)"$', line).group(1).replace('""', '"')
    assert value.endswith(' "%1"') and "--no-window" not in value and "--no-browser" not in value


@pytest.mark.parametrize("key", APPS)
def test_downloads_are_named_as_update_now_looks_for_them(key):
    module, _, _, iss, installers, _ = APPS[key]
    app = app_of(module)
    setup = (ROOT / iss).read_text()
    assert f"OutputBaseFilename={asset_name(app, '{#Version}', 'windows').removesuffix('.exe')}" in setup
    workflow = (WORKFLOWS / installers).read_text()
    version, arch = "${{ steps.version.outputs.version }}", "${{ matrix.arch }}"
    dmg = asset_name(app, version, "mac", "arm64").replace("apple-silicon", arch)
    assert f'"out/{dmg}"' in workflow
    # The matrix's Mac arches are the ones asset_name gives (arm64 → apple-silicon, else intel).
    assert {asset_name(app, "1", "mac", m).split("-mac-")[1] for m in ("arm64", "x86_64")} == \
        {"apple-silicon.dmg", "intel.dmg"}
    assert re.search(r"^\s+arch: apple-silicon$", workflow, re.M) and re.search(r"^\s+arch: intel$", workflow, re.M)
    # The Mac window's self-test looks for the user agent the window sets.
    assert f'"{app.slug}App/" in report["agent"]' in workflow


@pytest.mark.parametrize("key", APPS)
def test_releases_are_tagged_as_the_update_check_reads_them(key):
    module, *_, publish = APPS[key]
    app = app_of(module)
    assert f'gh release create "{app.tag_prefix}$VERSION"' in (WORKFLOWS / publish).read_text()


@pytest.mark.parametrize("key", APPS)
def test_each_app_requires_the_appkit_in_this_repo(key):
    """Each app is built and tested against appkit/ as it is here, but pip
    only upgrades station-appkit when the app asks for a newer one: Studio
    1.20.2 needed appkit 1.1.1's reveal() and asked for >=1.1, so upgrading
    it with pip kept 1.1.0 and `station-studio app` couldn't start. A new
    appkit version means raising this in all three apps."""
    _, folder, *_ = APPS[key]
    appkit = tomllib.loads((ROOT / "appkit" / "pyproject.toml").read_text())["project"]["version"]
    deps = tomllib.loads((folder / "pyproject.toml").read_text())["project"]["dependencies"]
    wanted = [d for d in deps if re.match(r"station-appkit\b", d)]
    assert wanted == [f"station-appkit>={appkit}"]


def test_the_three_apps_never_share_a_name_port_or_tag():
    apps = [app_of(m) for m, *_ in APPS.values()]
    for attr in ("name", "slug", "tag_prefix", "port", "mac_helper", "env_prefix"):
        values = [getattr(a, attr) for a in apps]
        assert len(set(values)) == len(values), attr


def test_start_at_login_keeps_the_names_earlier_versions_wrote(tmp_path):
    """Renaming any of these would leave an entry made by an earlier
    version behind: it would go on starting the app (or a copy since
    moved) at login, and the app would say start at login is off."""
    from station_player.desktop import Desktop
    from station_server.desktop import Login as ServerLogin
    from station_studio.appsettings import Login as StudioLogin

    studio = StudioLogin(tmp_path, "darwin", command=["x"])
    server = ServerLogin(platform="mac", home=tmp_path, python="x")
    player = Desktop(platform="mac", home=tmp_path, env={}, python="x")._login()
    agents = {a.app.name: (a.agent().name, a.autostart().name) for a in (studio, server, player)}
    assert agents == {
        "Station Studio": ("io.github.raby.station-studio.plist", "station-studio.desktop"),
        "Station Server": ("io.github.raby.station-server.plist", "io.github.raby.station-server.desktop"),
        "Station Player": ("io.github.raby.station-player.plist", "station-player.desktop"),
    }
    # The Run key value on Windows is the app's name.
    assert {a.app.name for a in (studio, server, player)} == {"Station Studio", "Station Server", "Station Player"}


@pytest.mark.parametrize("key", APPS)
def test_the_disk_image_is_laid_out_and_moving_out_of_it_is_checked(key):
    """Each disk image is made from packaging/dmg/settings.py (the arrow
    onto Applications), and its workflow opens it and checks Move to
    Applications with the names the app reads (station_appkit.macmove)."""
    module, *_, installers, _ = APPS[key]
    app = app_of(module)
    workflow = (WORKFLOWS / installers).read_text()
    assert "python -m dmgbuild -s packaging/dmg/settings.py" in workflow
    assert f'-D app="build/dist/{app.name}.app"' in workflow
    assert "hdiutil create" not in workflow
    spec = (ROOT / APPS[key][2]).read_text()
    bundle_id = re.search(r'bundle_identifier="([^"]+)"', spec).group(1)
    assert (f'bash packaging/dmg/check_dmg.sh "{app.name}" {app.env_prefix} {bundle_id} '
            f"http://127.0.0.1:{app.port}/") in workflow
    check = (ROOT / "packaging" / "dmg" / "check_dmg.sh").read_text()
    assert '--env "${PREFIX}_MOVE=move"' in check and '"${PREFIX}_APPLICATIONS=$APPS"' in check
    if key != "studio":  # Studio's workflow runs for any change under packaging/
        assert "      - 'packaging/dmg/**'" in workflow


def _png_size(path: Path) -> tuple[int, int]:
    import struct
    head = path.read_bytes()[:24]
    assert head[:8] == b"\x89PNG\r\n\x1a\n", path
    return struct.unpack(">II", head[16:24])


def test_the_disk_images_icons_sit_where_its_background_expects_them(tmp_path):
    import plistlib
    import runpy
    dmg = ROOT / "packaging" / "dmg"
    app = tmp_path / "Station Test.app"
    (app / "Contents").mkdir(parents=True)
    with open(app / "Contents" / "Info.plist", "wb") as f:
        plistlib.dump({"CFBundleIconFile": "icon"}, f)
    settings = runpy.run_path(str(dmg / "settings.py"),
                              init_globals={"defines": {"app": str(app), "background": "bg.png"}})
    assert settings["files"] == [str(app)] and settings["symlinks"] == {"Applications": "/Applications"}
    assert settings["icon"] == str(app / "Contents" / "Resources" / "icon.icns")
    background = dmg / "make_background.py"
    text = background.read_text()
    width, height = (int(n) for n in re.search(r"^WIDTH, HEIGHT = (\d+), (\d+)", text, re.M).groups())
    app_x, folder_x, icon_y, icon = (int(n) for n in re.search(
        r"^APP_X, FOLDER_X, ICON_Y, ICON = (\d+), (\d+), (\d+), (\d+)", text, re.M).groups())
    assert settings["window_rect"][1] == (width, height)
    assert settings["icon_locations"] == {"Station Test.app": (app_x, icon_y), "Applications": (folder_x, icon_y)}
    assert settings["icon_size"] == icon
    # The pictures are drawn at that size, and twice it for Retina screens.
    assert _png_size(dmg / "background.png") == (width, height)
    assert _png_size(dmg / "background@2x.png") == (width * 2, height * 2)
