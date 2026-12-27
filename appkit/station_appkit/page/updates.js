// ---------- shared: new versions and Update now (station_appkit/page/updates.js) ----------
// Station Player's and Station Server's pages: a note at the foot of the
// sidebar ("… is out", until Not now for that version, and while
// updating, how far it's got), Settings' part about versions, and Update
// now, which waits for the new version and reloads into it.
//
// What differs between the apps is the page's KIT (in its own parts):
//   name                  "Station Player"
//   tag                   its releases' tag, "player-v"
//   state()               what /api/state said: version, update,
//                         update_notes, updating, move_first, can_update,
//                         release_page
//   apply(state)          take a new state (and draw what it changes)
//   remember(key, value)  this browser's memory: read, or keep a value
//   mayUpdate()           anything to ask before updating (false: don't)
//   updateHelp(state)     Settings' line on what updating does
//   said(text)            (optional) said to a screen reader
//   hidden()              (optional) true: no note (a phone's view)
//   otherNote()           (optional) a note for when there's no new version
//   moreSettings()        (optional) more for Settings, after its buttons
// The app's own $, NATIVE, tellApp, api(path, body, { quiet: true }) and
// toast(text, { error: true }) are used too (an app's may pass over the
// options: Station Server's do).

const U = {
  checked: false,  // Check for updates found nothing newer, this time
  // How this page's own Update now is going, while it waits: over what
  // the app's state says, which the page's other polling can bring a
  // moment late (and which is gone while the app restarts).
  updating: null,
  notesOpen: false,  // "What's new" opened (the note's redrawn with every state)
};

// How an update is going: this page's own, or one the state tells of.
const updateUnderway = () => U.updating || KIT.state()?.updating || null;

function renderUpdate() {
  const box = $("#update");
  if (KIT.hidden?.()) { box.hidden = true; return; }
  const state = KIT.state() || {};
  const latest = state.update;
  const u = updateUnderway();
  if (u && u.stage !== "failed") {
    box.replaceChildren(el("div", {}, updateStageText(u)));
    box.hidden = false;
    return;
  }
  if (!latest || KIT.remember("dismissed-update") === latest) {
    const other = KIT.otherNote?.();
    box.replaceChildren(...(other || []));
    box.hidden = !other;
    return;
  }
  const move = state.move_first;
  box.replaceChildren(...[  // (replaceChildren, unlike el(), would show a null as "null")
    el("div", {}, `${KIT.name} ${latest} is out.`),
    move ? el("div", { class: "help" }, moveFirstText()) : null,
    whatsNewNotes(state.update_notes),
    u && u.stage === "failed" && u.version === latest ? updateFailure(u) : null,
    el("div", { class: "row" },
      move
        ? (NATIVE ? el("button", { type: "button", class: "btn small primary", onclick: () => tellApp("move") }, "Move to Applications") : null)
        : state.can_update
          ? el("button", { type: "button", class: "btn small primary", onclick: () => startUpdate(latest) }, "Update now")
          : el("a", { class: "btn small primary", href: state.release_page, target: "_blank", rel: "noopener" }, "Download it"),
      el("button", {
        type: "button", class: "btn small",
        onclick: () => { KIT.remember("dismissed-update", latest); renderUpdate(); },
      }, "Not now")),
  ].filter(Boolean));
  box.hidden = false;
}

// Opened from its disk image (or macOS's copy of a download), the Mac app
// can't update itself: it moves into Applications first (the app asks,
// then moves and reopens; station_appkit/macmove.py).
function moveFirstText() {
  return NATIVE
    ? "Move it into Applications first: it can't update from its disk image or Downloads."
    : `To update, quit ${KIT.name}, drag it into your Applications folder and open it from there.`;
}

// The same, for Settings, with or without a new version out.
function movedFirstSettingsText() {
  return `${KIT.name} is open from its disk image or Downloads, where Update now and start at login can't work.`
    + (NATIVE ? "" : ` Quit ${KIT.name}, drag it into your Applications folder and open it from there.`);
}

// What the new version (and any between) changes, from its release notes:
// folded away under "What's new" until asked for.
function whatsNewNotes(releases) {
  if (!releases || !releases.length) return null;
  const several = releases.length > 1;
  return el("details", { class: "update-notes", open: U.notesOpen,
                         ontoggle: (e) => { U.notesOpen = e.currentTarget.open; } },
    el("summary", {}, "What's new"),
    el("div", { class: "update-notes-body" }, releases.map((r) => el("div", { class: "update-release" },
      several ? el("div", { class: "update-version" }, r.version) : null,
      ...r.intro.map((t) => el("p", {}, t)),
      el("ul", {}, r.groups.flatMap((g) => g.items).map((t) => el("li", {}, t)))))));
}

function updateStageText(u) {
  if (u.stage === "downloading") return `Downloading ${KIT.name} ${u.version}… ${u.percent || 0}%`;
  if (u.stage === "installing") return `Installing ${KIT.name} ${u.version}…`;
  return `Restarting ${KIT.name}… ${u.version} opens here by itself.`;
}

function updateFailure(u) {
  return el("div", { class: "update-failed", role: "alert" }, u.error, " ",
    el("a", { href: u.page, target: "_blank", rel: "noopener" }, "Download it yourself"), ".");
}

// Update now: the app downloads and installs the new version, quits, and
// the new one starts; this page waits for it and reloads into it.
async function startUpdate(version) {
  if (KIT.state()?.move_first) {
    if (NATIVE) tellApp("move");
    return;
  }
  if (!KIT.mayUpdate()) return;
  const from = KIT.state().version;
  try {
    await KIT.apply(await api("/api/update", { version }, { quiet: true }));
  } catch (err) {
    toast(err.message, { error: true });
    return;
  }
  U.updating = KIT.state()?.updating || null;
  KIT.said?.(`Updating ${KIT.name} to ${version}`);
  renderUpdate();
  syncUpdateSettings();
  const until = Date.now() + 10 * 60 * 1000;
  while (Date.now() < until) {
    await new Promise((r) => setTimeout(r, 1000));
    let state = null;
    try {
      const res = await fetch("/api/state", { cache: "no-store" });
      if (res.ok) state = await res.json();
    } catch { /* restarting */ }
    if (!state) {
      // Gone while it restarts: said here, whatever the last state said.
      U.updating = { ...(U.updating || { version }), stage: "restarting" };
      renderUpdate();
      continue;
    }
    if (state.version !== from) {
      location.reload();
      return;
    }
    await KIT.apply(state);
    U.updating = state.updating;
    renderUpdate();
    syncUpdateSettings();
    if (!state.updating || state.updating.stage === "failed") {
      U.updating = null;  // over, as the app's state says: it speaks for itself from here
      return;
    }
  }
  U.updating = { version, stage: "failed", page: `https://github.com/raby/station-studio/releases/tag/${KIT.tag}${version}`,
    error: `${KIT.name} didn't come back after updating. Open it again from Applications or the Start menu.` };
  renderUpdate();
}

// Settings: this version, Check for updates, and Update to the new one.
function updateSettings() {
  const state = KIT.state() || {};
  const latest = state.update;
  const u = updateUnderway();
  const busy = u && u.stage !== "failed";
  const version = state.version || "";
  let line;
  if (busy) line = updateStageText(u);
  else if (latest) line = `${KIT.name} ${latest} is out. You have ${version}.`;
  else if (U.checked) line = `You have the newest version, ${version}.`;
  else line = `You have ${KIT.name} ${version}.`;
  return el("div", { id: "update-settings", class: "update-settings" },
    el("p", { role: "status" }, line),
    u && u.stage === "failed" ? updateFailure(u) : null,
    state.move_first ? el("p", { class: "help", id: "move-first" }, movedFirstSettingsText()) : null,
    el("div", { class: "row" },
      state.move_first && NATIVE && !busy ? el("button", {
        type: "button", class: "btn primary", id: "btn-move", onclick: () => tellApp("move"),
      }, "Move to Applications") : null,
      latest && !busy && state.can_update && !state.move_first ? el("button", {
        type: "button", class: "btn primary", id: "btn-update", onclick: () => startUpdate(latest),
      }, `Update to ${latest}`) : null,
      latest && !busy && !state.can_update
        ? el("a", { class: "btn primary", href: state.release_page, target: "_blank", rel: "noopener" }, `Download ${latest}`) : null,
      busy ? null : el("button", {
        type: "button", class: "btn", id: "btn-check-update",
        onclick: async (e) => {
          e.currentTarget.disabled = true;
          try {
            await KIT.apply(await api("/api/update/check", {}, { quiet: true }));
            U.checked = true;
            if (!KIT.state().update) toast(`${KIT.name} is up to date`);
          } catch (err) {
            toast(err.message, { error: true });
          }
          syncUpdateSettings();
          renderUpdate();
          $("#btn-update, #btn-check-update")?.focus();
        },
      }, "Check for updates")),
    KIT.moreSettings?.() || null,
    el("p", { class: "help" }, KIT.updateHelp(state)));
}

function syncUpdateSettings() {
  const old = $("#update-settings");
  if (old) old.replaceWith(updateSettings());
}
