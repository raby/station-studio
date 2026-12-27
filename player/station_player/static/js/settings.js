// ---------- settings view -----------------------------------------------

function listSection({ title, help, items, onRemove, form }) {
  return el("section", {},
    el("h2", {}, title),
    el("p", { class: "help" }, help),
    items.length
      ? el("ul", {}, items.map((label, i) => el("li", {},
          el("span", {}, label),
          el("button", {
            type: "button", class: "btn small ghost", "aria-label": `Remove ${label}`,
            onclick: () => onRemove(i),
          }, ...iconLabel("x", "Remove")))))
      : null,
    form);
}

function musicPage() {
  const cfg = S.lib.config;
  const sources = S.lib.sources || [];
  const from = el("input", { placeholder: "From, e.g. /Users/rob/Music/iTunes/iTunes Media", "aria-label": "Path from" });
  const to = el("input", { placeholder: "To, e.g. D:/Music", "aria-label": "Path to" });
  const remapMsg = el("div", { class: "form-msg", role: "status" });
  const addRemap = async (e) => {
    e.preventDefault();
    try {
      await loadState(await api("/api/remaps", { from: from.value, to: to.value }));
      renderView();
      toast("Path rewrite added");
    } catch (err) { remapMsg.textContent = err.message; }
  };
  const remaps = cfg.path_remaps || [];
  return el("div", {},
    S.lib.missing ? missingBanner(`${plural(S.lib.missing, "track")} in your playlists can't be found`) : null,
    el("section", {},
      el("h2", {}, "Your music"),
      el("p", { class: "help" }, "Where Station Player finds your songs and playlists. Removing one here leaves the files where they are."),
      sources.length ? el("div", { class: "sources" }, sources.map(sourceCard))
        : el("p", { class: "help" }, "Nothing yet. Add a folder or some playlists below."),
      addTiles()),
    el("section", { "data-suggestions": "", hidden: true },
      el("h2", {}, "Found on this computer"),
      suggestionList()),
    el("details", { class: "advanced", open: remaps.length ? true : null },
      el("summary", {}, "Advanced"),
      listSection({
        title: "Path rewrites",
        help: "Find them… above usually sets these up for you. When a playlist was made on another computer, the start of each track's path is rewritten so it points at your copy of the music.",
        items: remaps.map((r) => `${r.from}  →  ${r.to}`),
        onRemove: (i) => act("/api/remaps/remove", { from: remaps[i].from, to: remaps[i].to }, "Path rewrite removed"),
        form: el("div", {}, el("form", { class: "form-row", onsubmit: addRemap }, from, to,
          el("button", { class: "btn" }, "Add")), remapMsg),
      }),
      el("section", {},
        el("h2", {}, "Rescan"),
        el("p", { class: "help" }, "Station Player notices new music by itself. Rescan reads everything again now."),
        el("button", {
          type: "button", class: "btn", "data-busy-disable": true, disabled: pending > 0 || null,
          onclick: () => act("/api/rescan", {}, "Library rescanned"),
        }, ...iconLabel("refresh", "Rescan")))));
}

function alarmPage() {
  return el("div", {},
    el("section", {},
      el("h2", {}, "Alarms"),
      el("p", { class: "help" }, "Alarms now live on the Clock page, with a big clock and night mode for the bedside."),
      el("button", { type: "button", class: "btn", id: "btn-open-clock", onclick: () => show({ type: "clock" }) },
        ...iconLabel("clock", "Open the Clock page"))),
    el("section", {},
      el("h2", {}, "Sleep timer"),
      el("p", { class: "help" },
        "To fall asleep to music, choose a time from the sleep menu beside the volume, at the bottom right. ",
        "Music fades out over the last 20 seconds and stops. You can set it from the phone remote too.")));
}

// General first and Backup last, as in Station Server and Station Studio.
const SETTINGS_TABS = [
  ["general", "General", "app", () => generalSection()],
  ["music", "Music", "music", musicPage],
  ["playback", "Playback", "headphones", () => playbackSection()],
  ["radio", "Radio", "radio", () => tunerSettings()],
  ["alarm", "Alarm & sleep", "clock", alarmPage],
  ["remote", "Phone remote", "phone", () => remoteSection()],
  ["car", "In the car", "car", () => carSection()],
  ["log", "Play log", "log", () => playLogSection()],
  ["backup", "Backup", "download", () => backupSection()],
];

// ---------- Settings › Backup (backup.py) ---------------------------------
// Download a backup of the player's settings, My playlists and logos;
// restore from one: uploaded, said what's in it, then replaced only on
// Restore. Afterwards the page loads again (everything may differ) and
// says how it went, kept in sessionStorage across the reload.

const BACKUP = { passwords: false, waiting: null, checking: false, restoring: false, error: null };
const BACKUP_DONE = "sp.backup-restored";

function backupWhen(iso) {
  const d = new Date(iso);
  return isNaN(d) ? iso : d.toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
}

function backupHas(w) {
  const parts = [
    [w.stations, "radio station", "radio stations"], [w.playlists, "playlist of your own", "playlists of your own"],
    [w.music, "music folder or playlist", "music folders and playlists"], [w.alarms, "alarm", "alarms"],
  ].filter(([n]) => n).map(([n, one, many]) => `${n.toLocaleString()} ${n === 1 ? one : many}`);
  if (w.passwords) parts.push("the phone remote's link");
  if (!parts.length) return "It has the player's settings.";
  const last = parts.pop();
  return `It has ${parts.length ? `${parts.join(", ")} and ${last}` : last}.`;
}

async function backupChosen(input) {
  const file = input.files && input.files[0];
  input.value = "";  // the same file can be chosen again
  if (!file) return;
  await backupCancel();
  Object.assign(BACKUP, { checking: true, error: null, done: null });  // (how the last restore went: over)
  renderView();
  try {
    const res = await fetch(`/api/backup/inspect?name=${encodeURIComponent(file.name)}`, {
      method: "POST", headers: { "Content-Type": "application/zip", "X-Station-Player": "1" }, body: file,
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.error || `Request failed (${res.status})`);
    BACKUP.waiting = data;
  } catch (err) {
    BACKUP.error = err.message;
  } finally {
    BACKUP.checking = false;
    renderView();
  }
}

async function backupCancel() {
  const w = BACKUP.waiting;
  BACKUP.waiting = null;
  if (w) await api("/api/backup/forget", { id: w.id }, { quiet: true }).catch(() => null);
}

async function backupRestore() {
  const w = BACKUP.waiting;
  if (!w) return;
  Object.assign(BACKUP, { restoring: true, error: null });
  renderView();
  try {
    const done = await api("/api/backup/restore", { id: w.id });
    try {
      sessionStorage.setItem(BACKUP_DONE, JSON.stringify({ ...done, name: w.name }));
      // back on this page once it's loaded again, to say how it went
      sessionStorage.setItem("sp.view", JSON.stringify({ type: "settings", tab: "backup" }));
    } catch { /* shown or not */ }
    BACKUP.waiting = null;
    location.reload();
  } catch (err) {
    Object.assign(BACKUP, { restoring: false, error: err.message });
    renderView();
  }
}

function backupDone() {
  let done = null;
  try {
    done = JSON.parse(sessionStorage.getItem(BACKUP_DONE) || "null");
    sessionStorage.removeItem(BACKUP_DONE);
  } catch { /* nothing to say */ }
  if (done) BACKUP.done = done;
  return BACKUP.done || null;
}

function backupSection() {
  const done = backupDone();
  const w = BACKUP.waiting;
  const picker = el("input", {
    type: "file", accept: ".zip,application/zip", hidden: true, id: "backup-file",
    onchange: (e) => backupChosen(e.target),
  });
  return el("section", { id: "backup" },
    el("h2", {}, "Backup"),
    el("p", { class: "help" },
      "A backup is one file with Station Player's settings: your music folders and playlists, radio stations, ",
      "alarms and how it plays and looks, with My playlists and the stations' logos. Not the music itself, ",
      "recordings or the play log. Keep one somewhere safe, or restore it on another computer to move there."),
    el("div", { class: "checks" },
      el("label", { class: "check" },
        el("input", {
          type: "checkbox", id: "backup-passwords", checked: BACKUP.passwords || null,
          onchange: (e) => { BACKUP.passwords = e.target.checked; renderView(); $("#backup-passwords")?.focus(); },
        }),
        el("span", {}, "Include passwords (the phone remote's link; left out otherwise, so you'd pair your phone again on another computer)"))),
    BACKUP.passwords ? el("p", { class: "help warn", id: "backup-passwords-warning" },
      "Anyone with this backup could use the phone remote's link in it: keep it somewhere safe.") : null,
    el("div", { class: "form-row" },
      el("a", { class: "btn", id: "backup-download", download: true,
        href: BACKUP.passwords ? "/api/backup?passwords=1" : "/api/backup" }, ...iconLabel("download", "Download a backup")),
      el("button", {
        type: "button", class: "btn", id: "backup-choose", disabled: BACKUP.checking || BACKUP.restoring || null,
        onclick: () => picker.click(),
      }, BACKUP.checking ? "Checking it…" : "Restore from a backup…"),
      picker),
    el("div", { "aria-live": "polite" },
      w ? el("div", { class: "backup-waiting", id: "backup-waiting" },
        el("p", {}, el("strong", {}, w.name || "This backup"),
          w.created && w.version ? ` was made ${backupWhen(w.created)} by Station Player ${w.version}.` : "."),
        el("p", { id: "backup-contents" }, backupHas(w)),
        el("p", { class: "warn" },
          "Restoring replaces Station Player's settings, My playlists and logos with the backup's. ",
          "What's here now is saved first, as a backup in Station Player's backups folder, so you can go back."),
        el("div", { class: "form-row" },
          el("button", {
            type: "button", class: "btn danger", id: "backup-restore", disabled: BACKUP.restoring || null,
            onclick: backupRestore,
          }, BACKUP.restoring ? "Restoring…" : "Restore"),
          el("button", {
            type: "button", class: "btn ghost", id: "backup-cancel", disabled: BACKUP.restoring || null,
            onclick: async () => { await backupCancel(); renderView(); },
          }, "Cancel"))) : null),
    done ? el("div", { class: "backup-done", role: "status", id: "backup-done" },
      el("p", {}, `Restored${done.name ? ` from ${done.name}` : ""}. What was here before is saved as a backup:`),
      el("p", {}, el("code", { id: "backup-saved" }, done.saved)),
      (done.notes || []).map((line) => el("p", { class: "note backup-note" }, line))) : null,
    BACKUP.error ? el("p", { class: "form-msg error", role: "alert", id: "backup-error" }, BACKUP.error) : null);
}

function openSettingsTab(id) {
  S.view = { type: "settings", tab: id };
  store("view", JSON.stringify(S.view));
  renderNav();
  renderErrors();
  renderView();
  $("#main").scrollTop = 0;
  const tab = $(`#tab-${id}`);
  if (tab) tab.focus();
}

function settingsView() {
  const shown = SETTINGS_TABS.filter((t) => studio() || t[0] !== "log");
  // "app": General's name before (a window left on it, kept in "view").
  const asked = S.view.tab === "app" ? "general" : S.view.tab;
  const page = shown.find((t) => t[0] === asked) || shown[0];
  const ids = shown.map((t) => t[0]);
  const tabs = el("div", {
    class: "tabs", role: "tablist", "aria-label": "Settings pages",
    onkeydown: (e) => {
      const at = ids.indexOf(page[0]);
      let to = null;
      if (e.key === "ArrowRight") to = (at + 1) % ids.length;
      else if (e.key === "ArrowLeft") to = (at - 1 + ids.length) % ids.length;
      else if (e.key === "Home") to = 0;
      else if (e.key === "End") to = ids.length - 1;
      if (to === null) return;
      e.preventDefault();
      openSettingsTab(ids[to]);
    },
  }, shown.map(([id, label, glyph]) => el("button", {
    type: "button", role: "tab", class: "tab", id: `tab-${id}`, "aria-controls": "settings-page",
    "aria-selected": String(id === page[0]), tabindex: id === page[0] ? "0" : "-1",
    onclick: () => openSettingsTab(id),
  }, ...iconLabel(glyph, label))));
  return el("div", { class: "settings" },
    el("div", { class: "view-head" }, el("h1", {}, "Settings")),
    tabs,
    el("div", { role: "tabpanel", id: "settings-page", "aria-labelledby": `tab-${page[0]}` }, page[3]()),
    el("p", { class: "help version" }, `Station Player ${S.lib.version || ""}`));
}

// A checkbox that redraws the view afterwards and keeps focus on itself.
function checkbox(key, label, checked, change) {
  return el("label", { class: "check" },
    el("input", {
      type: "checkbox", checked: checked || null, "data-key": key,
      onchange: async (e) => {
        await change(e.target.checked);
        renderView();
        const again = document.querySelector(`#view input[data-key="${key}"]`);
        if (again) again.focus();
      },
    }),
    el("span", {}, label));
}

// Start at login can't work from the disk image (station_appkit.login):
// greyed out until the app has moved into Applications.
function withMoveFirst(label) {
  if (S.lib.move_first) label.querySelector("input").disabled = true;
  return label;
}

// Shortcuts and start-at-login, worded for the computer it runs on.
function generalSection() {
  const d = S.lib.desktop;
  const where = d && {
    windows: "Add Station Player to the Start menu and the desktop",
    mac: "Add Station Player to your Applications folder (find it in Launchpad and Spotlight)",
    linux: "Add Station Player to your apps menu and the desktop",
  }[d.platform];
  const names = { shortcut: "Shortcut", login: "Start at login" };
  // Redraw from what the server reports afterwards (unticking a failed change).
  const desktopChange = (key) => async (on) => {
    try {
      await loadState(await api("/api/desktop", { [key]: on }));
      toast(`${names[key]} turned ${on ? "on" : "off"}`);
    } catch (err) {
      renderErrors(err.message);
    }
  };
  const updatesChange = async (on) => {
    try {
      await loadState(await api("/api/settings", { check_updates: on }));
      toast(`New version notices turned ${on ? "on" : "off"}`);
    } catch (err) {
      renderErrors(err.message);
    }
  };
  const windowChange = async (on) => {
    try {
      await loadState(await api("/api/settings", { own_window: on }, { quiet: true }));
      toast(`Own window turned ${on ? "on" : "off"}. This applies the next time Station Player opens.`);
    } catch (err) {
      renderErrors(err.message);
    }
  };
  const browser = S.lib.window_browser;
  // Installed as an app, the player gets its own name and icon in the
  // Dock / taskbar and Alt-Tab, instead of being one of the browser's windows.
  const install = installPrompt ? el("p", {},
    el("button", {
      type: "button", class: "btn", id: "btn-install",
      onclick: async () => {
        const prompt = installPrompt;
        installPrompt = null;  // each offer can be used once
        prompt.prompt();
        await prompt.userChoice.catch(() => null);
        if (S.view.type === "settings") renderView();
      },
    }, "Install Station Player as an app"),
    el("span", { class: "help" }, " so it has its own icon in the Dock (or taskbar) and in Alt-Tab.")) : null;
  return el("section", {},
    el("h2", {}, "General"),
    install,
    d && d.supported && !d.bundled ? el("p", { class: "help" },
      "Open Station Player like any other app, without a terminal. Turn these off before uninstalling.") : null,
    el("div", { class: "checks" },
      d && d.supported && !d.bundled ? checkbox("shortcut", where, d.shortcut, desktopChange("shortcut")) : null,
      d && d.supported ? withMoveFirst(checkbox("login", "Start Station Player in the background when I log in", d.login, desktopChange("login"))) : null,
      S.lib.mac_app ? checkbox("window", "Open in Station Player's own window, not a browser tab",
        S.lib.config.own_window !== false, windowChange)
        : browser ? checkbox("window", `Open in a window of its own (using ${browser}), not a browser tab`,
          S.lib.config.own_window !== false, windowChange) : null,
      checkbox("updates", "Tell me when a new version is out (asks GitHub once a day)",
        S.lib.config.check_updates !== false, updatesChange)),
    el("div", { class: "form-row choice" },
      el("label", { for: "start-page" }, "Open on"),
      el("select", {
        id: "start-page",
        onchange: (e) => { savePref("start_page", e.target.value); toast(`Station Player will open on ${e.target.selectedOptions[0].textContent}`); },
      }, ...[["radio", "the Radio page"], ["home", "Home"]].map(([v, label]) => el("option", { value: v, selected: startPage() === v }, label)))),
    el("div", { class: "form-row choice" },
      el("label", { for: "appearance" }, "Appearance"),
      el("select", {
        id: "appearance",
        onchange: (e) => { stationTheme.set(e.target.value); savePref("appearance", e.target.value); },
      }, ...APPEARANCES.map(([v, label]) => el("option", { value: v, selected: stationTheme.get() === v }, label)))),
    updateSettings(),
    browser || S.lib.mac_app ? null : el("p", { class: "help" },
      "Station Player opens in a browser tab. With Google Chrome, Microsoft Edge or Brave installed it opens in a window of its own instead."),
    el("h2", { class: "spaced" }, "Studio tools"),
    el("p", { class: "help" },
      "For people who make a radio station: playlists exported from station-studio or iTunes, recording radio, ",
      "the Recordings page, and the play log for PRS and PPL. Off, Station Player is a simple radio and music player."),
    el("div", { class: "checks" },
      checkbox("studio", "Show the studio tools", studio(), async (on) => {
        try {
          await loadState(await api("/api/settings", { studio: on }, { quiet: true }));
          toast(on ? "Studio tools turned on" : "Studio tools turned off. Your recordings and playlists are kept.");
        } catch (err) {
          renderErrors(err.message);
        }
      })));
}

// Light or dark (theme.js): the computer's, or always one.
const APPEARANCES = [["system", "Match the computer"], ["light", "Light"], ["dark", "Dark"]];

// Where a new window opens: the Radio page, or Home.
const startPage = () => PREFS.start_page.read(S.lib?.config?.prefs?.start_page ?? store("start-page"));

// Settings › General: this version, Check for updates, and Update to the new one.
function updateSettings() {
  const latest = S.lib.update;
  const u = S.lib.updating;
  const busy = u && u.stage !== "failed";
  let line;
  if (busy) line = updateStageText(u);
  else if (latest) line = `Station Player ${latest} is out. You have ${S.lib.version}.`;
  else if (U.checked) line = `You have the newest version, ${S.lib.version}.`;
  else line = `You have Station Player ${S.lib.version}.`;
  return el("div", { id: "update-settings", class: "update-settings" },
    el("p", { role: "status" }, line),
    u && u.stage === "failed" ? updateFailure(u) : null,
    S.lib.move_first ? el("p", { class: "help", id: "move-first" }, movedFirstSettingsText()) : null,
    el("div", { class: "row" },
      S.lib.move_first && NATIVE && !busy ? el("button", {
        type: "button", class: "btn primary", id: "btn-move", onclick: () => tellApp("move"),
      }, "Move to Applications") : null,
      latest && !busy && !S.lib.move_first ? el("button", {
        type: "button", class: "btn primary", id: "btn-update", onclick: () => startUpdate(latest),
      }, `Update to ${latest}`) : null,
      busy ? null : el("button", {
        type: "button", class: "btn", id: "btn-check-update",
        onclick: async (e) => {
          e.currentTarget.disabled = true;
          try {
            await loadState(await api("/api/update/check", {}, { quiet: true }));
            U.checked = true;
            if (!S.lib.update) toast("Station Player is up to date");
          } catch (err) {
            toast(err.message, { error: true });
          }
          syncUpdateSettings();
          $("#btn-update, #btn-check-update")?.focus();
        },
      }, "Check for updates")),
    el("p", { class: "help" }, S.lib.bundled
      ? "Updating downloads the new version from Station Player's GitHub page, checks it's the genuine file, and restarts Station Player. Your stations, playlists and settings are kept."
      : "Updating runs pip to install the new version, then restarts Station Player. Your stations, playlists and settings are kept."));
}
const U = { checked: false };

function syncUpdateSettings() {
  const old = $("#update-settings");
  if (old) old.replaceWith(updateSettings());
}

// Which of your stations sit on the Radio page's tuner dial.
const onTuner = (st) => st.tuner !== false;
const TUNER_SIDES = [["auto", "Automatic"], ["above", "Above the dial"], ["below", "Below the dial"]];

// Settings › Radio: your stations in their order (the tuner's, and the
// Radio page's), which of them sit on the dial, and where each one's
// name goes. A station moves by dragging its row, or with Up and Down.
function tunerSettings() {
  const stations = S.lib.stations || [];
  const change = (st) => async (on) => {
    try {
      await loadState(await api("/api/stations/update", { url: st.url, tuner: on }, { quiet: true }));
      toast(on ? `${st.name} is on the tuner` : `${st.name} is off the tuner`);
    } catch (err) {
      renderErrors(err.message);
    }
  };
  const setSide = async (st, side) => {
    try {
      await loadState(await api("/api/stations/update", { url: st.url, side }, { quiet: true }));
      renderView();
      $(`#tuner-list li[data-url="${CSS.escape(st.url)}"] select`)?.focus();
    } catch (err) {
      renderErrors(err.message);
    }
  };
  let preset = 0;
  const rows = stations.map((st, i) => {
    const on = onTuner(st);
    if (on) preset += 1;
    return el("li", { class: "tuner-row", "data-index": i, "data-url": st.url, draggable: "true" },
      el("span", { class: "grip", title: "Drag to move" }, icon("grip")),
      checkbox(`tuner-${i}`, st.name, on, change(st)),
      el("span", { class: "tuner-preset", title: on ? `Number ${preset} on the tuner` : null }, on ? String(preset) : ""),
      el("select", {
        "aria-label": `Where ${st.name}'s name sits on the tuner`, disabled: !on || null,
        onchange: (e) => setSide(st, e.target.value),
      }, TUNER_SIDES.map(([v, label]) => el("option", { value: v, selected: (st.side || "auto") === v || null }, label))),
      el("div", { class: "moves" },
        el("button", {
          type: "button", class: "btn icon-only move-up", disabled: i === 0 || null, "aria-label": `Move ${st.name} up`,
          title: "Up", onclick: () => moveStationTo(st, i - 1, "up"),
        }, icon("up")),
        el("button", {
          type: "button", class: "btn icon-only move-down", disabled: i === stations.length - 1 || null,
          "aria-label": `Move ${st.name} down`, title: "Down", onclick: () => moveStationTo(st, i + 1, "down"),
        }, icon("down"))));
  });
  const list = el("ol", { class: "tuner-list", id: "tuner-list", "aria-label": "Your stations, in order" }, rows);
  dragStations(list, stations);
  return el("section", {},
    el("h2", {}, "On the tuner"),
    el("p", { class: "help" },
      "The dial across the top of the Radio page. Tick the stations you want on it; the rest still have their cards below it. ",
      "They're numbered 1, 2, 3… like a car radio's presets: press a number to tune to one. The tuner shows once two or more are ticked."),
    el("p", { class: "help" },
      "Drag a station, or use its arrows, to change the order (the Radio page's too), or drag its name along the dial itself. ",
      "Each name sits above or below the dial: Automatic takes turns with the one before it. On the dial, drag a name across it to put it on the other side."),
    stations.length ? list : el("p", { class: "help" }, "Add stations on the Radio page first."));
}

// Move one of your stations to position `to` (0 is first), saying so,
// and keep the keyboard where it was: on the same arrow, or the other.
async function moveStationTo(st, to, way) {
  try {
    await loadState(await api("/api/stations/move", { url: st.url, to }, { quiet: true }));
    renderView();
    announce(`${st.name} moved to number ${to + 1} of your stations`);
    if (!way) return;
    const row = `#tuner-list li[data-url="${CSS.escape(st.url)}"]`;
    const again = $(`${row} .move-${way}`);
    (again && !again.disabled ? again : $(`${row} .moves button:not([disabled])`))?.focus();
  } catch (err) {
    renderErrors(err.message);
  }
}

// Drag a row of Settings › Radio's list to a new place (as playlists'
// rows are: dragToReorder).
function dragStations(list, stations) {
  let from = null;
  const clear = () => {
    for (const r of list.querySelectorAll(".drop-before, .drop-after")) r.classList.remove("drop-before", "drop-after");
  };
  const spot = (e) => {
    const li = e.target.closest("li[data-index]");
    if (!li) return null;
    const box = li.getBoundingClientRect();
    return { li, after: e.clientY > box.top + box.height / 2 };
  };
  list.addEventListener("dragstart", (e) => {
    const li = e.target.closest("li[data-index]");
    if (!li || e.target.closest("select, button, input")) { e.preventDefault(); return; }
    from = Number(li.dataset.index);
    li.classList.add("dragging");
    e.dataTransfer.effectAllowed = "move";
    e.dataTransfer.setData("text/plain", stations[from].name);
  });
  list.addEventListener("dragover", (e) => {
    if (from === null) return;
    const at = spot(e);
    if (!at) return;
    e.preventDefault();
    clear();
    at.li.classList.add(at.after ? "drop-after" : "drop-before");
  });
  list.addEventListener("dragleave", (e) => { if (!list.contains(e.relatedTarget)) clear(); });
  list.addEventListener("drop", (e) => {
    const at = spot(e);
    clear();
    if (from === null || !at) return;
    e.preventDefault();
    let to = Number(at.li.dataset.index) + (at.after ? 1 : 0);
    if (to > from) to -= 1;
    const start = from;
    from = null;
    if (to !== start) moveStationTo(stations[start], to);
  });
  list.addEventListener("dragend", () => {
    from = null;
    clear();
    for (const r of list.querySelectorAll(".dragging")) r.classList.remove("dragging");
  });
}

function playbackSection() {
  const label = (v) => (v ? `${v} s` : "Off");
  const out = el("output", { for: "crossfade" }, label(X.secs));
  const slider = el("input", {
    type: "range", id: "crossfade", min: 0, max: MAX_CROSSFADE, step: 1, value: X.secs,
    "aria-valuetext": label(X.secs),
    oninput: (e) => {
      setCrossfade(Number(e.target.value));
      out.textContent = label(X.secs);
      e.target.setAttribute("aria-valuetext", X.secs ? `${X.secs} seconds` : "Off");
    },
  });
  return el("section", {},
    el("h2", {}, "Playback"),
    el("p", { class: "help" },
      "Tracks play back to back with no gap, or, with crossfade, the next one fades in as the last one fades out. ",
      "Tracks from the same album and short ones (jingles, idents) are never crossfaded."),
    el("div", { class: "range-row" }, el("label", { for: "crossfade" }, "Crossfade"), slider, out),
    el("p", { class: "help" },
      "Volume levelling plays every track at about the same loudness, ",
      "using ReplayGain or Sound Check information where a file has it and measuring the rest the first time they play."),
    el("div", { class: "checks" },
      checkbox("level", "Even out the volume between tracks", L.on, async (on) => {
        setLevelling(on);
        toast(`Volume levelling turned ${on ? "on" : "off"}`);
      })));
}

async function saveSetting(body, message) {
  try {
    await loadState(await api("/api/settings", body, { quiet: true }));
    toast(message);
    return true;
  } catch (err) {
    renderErrors(err.message);
    return false;
  }
}

function isoDate(d) {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

// The play log: what played and when, as a spreadsheet for music returns.
function playLogSection() {
  const now = new Date();
  // Last month, the usual reporting period.
  const from = el("input", { type: "date", id: "log-from", value: isoDate(new Date(now.getFullYear(), now.getMonth() - 1, 1)) });
  const to = el("input", { type: "date", id: "log-to", value: isoDate(new Date(now.getFullYear(), now.getMonth(), 0)) });
  const link = el("a", { class: "btn", id: "log-download", download: "" }, "Download play log (CSV)");
  const update = () => { link.href = `/api/playlog.csv?from=${from.value}&to=${to.value}`; };
  from.addEventListener("change", update);
  to.addEventListener("change", update);
  update();
  return el("section", {},
    el("h2", {}, "Play log"),
    el("p", { class: "help" },
      "A record of every track played, for PRS for Music and PPL returns: date and time, title, artist, album, ",
      "composer, label and ISRC (from the file's tags) and how long it played. Plays under 30 seconds and radio aren't included. ",
      "It stays on this computer."),
    el("div", { class: "checks" },
      checkbox("play_log", "Keep a log of the tracks I play", S.lib.config.play_log !== false,
        (on) => saveSetting({ play_log: on }, `Play log turned ${on ? "on" : "off"}`))),
    el("div", { class: "fields" },
      el("label", { class: "field" }, "From", from),
      el("label", { class: "field" }, "To", to),
      link));
}

// The phone remote: a link (and QR code) for a phone on the same Wi-Fi.
function carSection() {
  // The car page lives on the web, so it works on mobile data far from
  // this computer; the stations go to it inside the link (see car/car.js).
  const more = el("div", {});
  let link = null;
  const copy = el("button", {
    type: "button", class: "btn", id: "btn-car-copy", disabled: true,
    onclick: async () => {
      // Copied straight from the click (no fetch first), as Safari wants.
      try {
        await navigator.clipboard.writeText(link);
        toast("Link copied: send it to your phone by message or email");
      } catch { toast("Couldn't copy the link", { error: true }); }
    },
  }, "Copy the link");
  api("/api/car").then(({ url, http_only: httpOnly }) => {
    link = url;
    copy.disabled = false;
    if (httpOnly && httpOnly.length) {
      more.replaceChildren(el("p", { class: "help" },
        `${httpOnly.join(", ")} ${httpOnly.length > 1 ? "have" : "has"} only an http:// link, which phones may not play from the car page. `,
        "If the station has an https:// link, edit the station and use that."));
    }
  }).catch(() => {});
  return el("section", {},
    el("h2", {}, "In the car"),
    el("p", { class: "help" },
      "Take your radio stations in the car. Scan this code with your phone's camera: it opens a page with big buttons that plays your stations over the phone's mobile data, ",
      "so the computer doesn't need to be on. Then add it to the phone's home screen."),
    el("p", { class: "help" },
      "Connect the phone to the car by Bluetooth, CarPlay or Android Auto and the sound comes through the car's speakers. The steering-wheel buttons skip between stations."),
    el("div", { class: "remote-box car-box" },
      el("img", { src: `/api/car/qr.svg?${Date.now()}`, alt: "QR code for the car page with your stations" }),
      el("div", {},
        el("p", {}, "Can't scan it? Copy the link and send it to your phone."),
        copy,
        el("p", { class: "help" }, "Added or changed stations? Scan the new code to update the phone."))),
    more);
}

function remoteSection() {
  const r = S.lib.remote || {};
  const box = [];
  if (r.on && r.url) {
    box.push(el("div", { class: "remote-box" },
      el("img", { src: `/api/remote/qr.svg?${encodeURIComponent(r.url.slice(-8))}`, alt: "QR code for the phone remote link" }),
      el("div", {},
        el("p", {}, "Scan this with your phone's camera, or open:"),
        el("p", { class: "remote-link" }, r.url),
        el("button", {
          type: "button", class: "btn", id: "btn-new-link",
          onclick: async () => {
            try {
              await loadState(await api("/api/remote/new-link", {}, { quiet: true }));
              renderView();
              toast("New link made; the old one no longer works");
              const again = $("#btn-new-link");
              if (again) again.focus();
            } catch (err) { renderErrors(err.message); }
          },
        }, "Make a new link"),
        el("p", { class: "help" }, "The old link stops working."))));
  } else if (r.on && r.error) {
    box.push(el("p", { class: "errors" }, r.error));
  } else if (r.on) {
    box.push(el("p", { class: "help" }, "This computer doesn't seem to be on a network right now."));
  }
  return el("section", {},
    el("h2", {}, "Phone remote"),
    el("p", { class: "help" },
      "Play, pause, skip, change the volume and choose what plays from a phone on the same Wi-Fi. ",
      "The music still plays here. Anyone with the link can use it while they're on your network, so keep it to people you trust. ",
      "Your computer may ask whether to allow incoming connections: allow them."),
    el("div", { class: "checks" },
      checkbox("remote", "Turn on the phone remote", Boolean(r.on),
        (on) => saveSetting({ remote: on }, `Phone remote turned ${on ? "on" : "off"}`))),
    ...box);
}


// ---------- settings kept with the player ------------------------------

// The settings file's crossfade, levelling, clock face, start page,
// shuffle, repeat and appearance (savePref, core.js), applied to this window, and
// kept as this browser's copy. Says whether anything changed.
function applyPrefs(prefs) {
  let changed = false;
  if (typeof prefs.crossfade === "number" && prefs.crossfade !== X.secs) {
    setCrossfade(prefs.crossfade, { save: false });
    changed = true;
  }
  if (typeof prefs.levelling === "boolean" && prefs.levelling !== L.on) {
    // Nothing playing yet: the sound graph is made when it's needed.
    if (S.mode === "idle") L.on = prefs.levelling;
    else setLevelling(prefs.levelling, { save: false });
    changed = true;
  }
  if (prefs.clock_face && prefs.clock_face !== C.face) {
    C.face = prefs.clock_face;
    changed = true;
  }
  if (typeof prefs.shuffle === "boolean" && prefs.shuffle !== S.shuffle) {
    setShuffle(prefs.shuffle, { save: false });
    changed = true;
  }
  if (prefs.repeat && prefs.repeat !== S.repeat) {
    setRepeat(prefs.repeat, { save: false });
    changed = true;
  }
  if (prefs.appearance && prefs.appearance !== stationTheme.get()) {
    stationTheme.set(prefs.appearance);
    changed = true;
  }
  for (const [key, value] of Object.entries(prefs)) {
    if (PREFS[key]) store(PREFS[key].local, PREFS[key].write(value));
  }
  return changed;
}

// Settings from before they were kept in the settings file live only in
// this browser: the ones the file doesn't have yet move across, once.
// (A window that has already moved its own leaves the file's alone.)
// Also any this browser changed but never heard were saved (savePref):
// its copy is the newer one.
async function moveLocalPrefs() {
  const have = S.lib.config.prefs || {};
  const unconfirmed = unconfirmedPrefs();
  const move = {};
  for (const [key, p] of Object.entries(PREFS)) {
    const local = store(p.local);
    if ((!(key in have) || unconfirmed.has(key)) && local !== null) move[key] = p.read(local);
  }
  if (!Object.keys(move).length) return;
  try {
    S.lib.config.prefs = (await api("/api/prefs", move, { quiet: true })).prefs;
    markUnconfirmed(Object.keys(move), false);
  } catch {
    // Not saved: this window goes by its own copy (applyPrefs would
    // otherwise put the file's older ones over it, here and in this
    // browser), and they're queued for the next save or catch-up.
    S.lib.config.prefs = { ...have, ...move };
    Object.assign(unsavedPrefs, move);
    markUnconfirmed(Object.keys(move), true);
  }
}

// Another window (the Mac window, a browser tab) may have changed them:
// catch up when this one comes back into view.
let catchingUp = false;  // focus and visibilitychange often come together
async function catchUpPrefs() {
  if (document.hidden || !S.lib || catchingUp) return;
  catchingUp = true;
  let prefs;
  try {
    // This window's own changes first (and any that failed, again), or
    // the read could undo them.
    await flushPrefs({ quietly: true });
    ({ prefs } = await api("/api/prefs"));
  } catch {
    return;
  } finally {
    catchingUp = false;
  }
  // One still not saved stays as this window has it.
  for (const k of Object.keys(unsavedPrefs)) delete prefs[k];
  const before = S.lib.config.prefs || {};
  S.lib.config.prefs = { ...prefs, ...unsavedPrefs };
  // The start page has no state of its own to change: Settings › General
  // shows it from the prefs.
  const changed = applyPrefs(prefs) || ("start_page" in prefs && prefs.start_page !== before.start_page);
  // A page showing them now shows the new ones: not mid-edit of an
  // alarm, nor with something typed on it that a redraw would lose.
  const showing = S.view.type === "settings" || (S.view.type === "clock" && !C.editing);
  if (changed && showing && !viewHasTyping()) renderView();
}

// Is anything typed on the page and not yet added or saved (a path to
// change, a station's address)?
function viewHasTyping() {
  return [...document.querySelectorAll("#view input, #view textarea")].some((f) =>
    (f.tagName === "TEXTAREA" || ["text", "url", "search", ""].includes(f.getAttribute("type") || ""))
    && f.value !== f.defaultValue);
}
document.addEventListener("visibilitychange", catchUpPrefs);
window.addEventListener("focus", catchUpPrefs);
