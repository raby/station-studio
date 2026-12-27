// ---------- new versions --------------------------------------------------------
// As in Station Player: a note at the foot of the sidebar until dismissed
// for that version, and while updating, how far it's got.

function remember(key, value) {
  try {
    if (value === undefined) return localStorage.getItem(`station-server:${key}`);
    localStorage.setItem(`station-server:${key}`, value);
  } catch { /* private window: forget it */ }
  return null;
}

function renderUpdate() {
  const box = $("#update");
  const latest = S.state?.update;
  const u = S.state?.updating || S.updating;
  if (remoteView()) { box.hidden = true; return; }
  if (u && u.stage !== "failed") {
    box.replaceChildren(el("div", {}, updateStageText(u)));
    box.hidden = false;
    return;
  }
  if (!latest || remember("dismissed-update") === latest) {
    // A browser window or tab, once: the Mac app has a window of its own now.
    if (S.state?.mac_app && !NATIVE && S.state.open_window && !remember("mac-window-offered")) {
      const done = () => { remember("mac-window-offered", "1"); renderUpdate(); };
      box.replaceChildren(
        el("div", {}, "Station Server now has a window of its own."),
        el("div", { class: "row" },
          el("button", {
            type: "button", class: "btn small primary",
            onclick: async () => { done(); try { await api("/api/window", {}); } catch (e) { toast(e.message); } },
          }, "Open it"),
          el("button", { type: "button", class: "btn small", onclick: done }, "Not now")));
      box.hidden = false;
      return;
    }
    box.hidden = true;
    return;
  }
  const move = S.state.move_first;
  box.replaceChildren(...[
    el("div", {}, `Station Server ${latest} is out.`),
    move ? el("div", { class: "help" }, moveFirstText()) : null,
    whatsNewNotes(S.state.update_notes),
    u && u.stage === "failed" && u.version === latest ? updateFailure(u) : null,
    el("div", { class: "row" },
      move
        ? (NATIVE ? el("button", { type: "button", class: "btn small primary", onclick: () => tellApp("move") }, "Move to Applications") : null)
        : S.state.can_update
          ? el("button", { type: "button", class: "btn small primary", onclick: () => startUpdate(latest) }, "Update now")
          : el("a", { class: "btn small primary", href: S.state.release_page, target: "_blank", rel: "noopener" }, "Download it"),
      el("button", {
        type: "button", class: "btn small",
        onclick: () => { remember("dismissed-update", latest); renderUpdate(); },
      }, "Not now")),
  ].filter(Boolean));  // replaceChildren, unlike el(), would show a null
  box.hidden = false;
}

// Opened from its disk image (or macOS's copy of a download), the Mac app
// can't update itself: it moves into Applications first (the app asks,
// then moves and reopens; station_appkit/macmove.py).
function moveFirstText() {
  return NATIVE
    ? "Move it into Applications first: it can't update from its disk image or Downloads."
    : "To update, quit Station Server, drag it into your Applications folder and open it from there.";
}

// The same, for Settings, with or without a new version out.
function movedFirstSettingsText() {
  return "Station Server is open from its disk image or Downloads, where Update now and start at login can't work."
    + (NATIVE ? "" : " Quit Station Server, drag it into your Applications folder and open it from there.");
}

// What the new version (and any between) changes, from its release notes:
// folded away under "What's new" until asked for. The note is redrawn with
// every state, so whether it's open is kept here.
function whatsNewNotes(releases) {
  if (!releases || !releases.length) return null;
  const several = releases.length > 1;
  return el("details", { class: "update-notes", open: S.notesOpen || false,
                         ontoggle: (e) => { S.notesOpen = e.currentTarget.open; } },
    el("summary", {}, "What's new"),
    el("div", { class: "update-notes-body" }, releases.map((r) => el("div", { class: "update-release" },
      several ? el("div", { class: "update-version" }, r.version) : null,
      ...r.intro.map((t) => el("p", {}, t)),
      el("ul", {}, r.groups.flatMap((g) => g.items).map((t) => el("li", {}, t)))))));
}

function updateStageText(u) {
  if (u.stage === "downloading") return `Downloading Station Server ${u.version}… ${u.percent || 0}%`;
  if (u.stage === "installing") return `Installing Station Server ${u.version}…`;
  return `Restarting Station Server… ${u.version} opens here by itself.`;
}

function updateFailure(u) {
  return el("div", { class: "update-failed", role: "alert" }, u.error, " ",
    el("a", { href: u.page, target: "_blank", rel: "noopener" }, "Download it yourself"), ".");
}

// Update now: Station Server downloads and installs the new version, quits,
// and the new one starts (putting the stations that were on air back on
// air); this page waits for it and reloads into it.
async function startUpdate(version) {
  if (S.state?.move_first) {
    if (NATIVE) tellApp("move");
    return;
  }
  const live = (S.state?.stations || []).filter((s) => s.state === "on").length;
  if (live && !confirm(`Update now? ${live === 1 ? "The station goes" : `The ${live} stations go`} off air for a moment while Station Server restarts, then back on air.`)) return;
  const from = S.state.version;
  try {
    setState(await api("/api/update", { version }));
  } catch (err) {
    toast(err.message);
    return;
  }
  S.updating = S.state.updating;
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
      S.updating = { ...(S.updating || { version }), stage: "restarting" };
      renderUpdate();
      continue;
    }
    if (state.version !== from) {
      location.reload();
      return;
    }
    setState(state);
    S.updating = state.updating;
    renderUpdate();
    syncUpdateSettings();
    if (!state.updating || state.updating.stage === "failed") return;
  }
  S.updating = { version, stage: "failed", page: `https://github.com/raby/station-studio/releases/tag/server-v${version}`,
    error: "Station Server didn't come back after updating. Open it again from Applications or the Start menu." };
  renderUpdate();
}

const U = { checked: false };

function updateSettings() {
  const latest = S.state?.update;
  const u = S.state?.updating || S.updating;
  const busy = u && u.stage !== "failed";
  const version = S.state?.version || "";
  let line;
  if (busy) line = updateStageText(u);
  else if (latest) line = `Station Server ${latest} is out. You have ${version}.`;
  else if (U.checked) line = `You have the newest version, ${version}.`;
  else line = `You have Station Server ${version}.`;
  const notices = el("input", { type: "checkbox", id: "check-updates" });
  notices.checked = !!S.state?.check_updates;
  notices.addEventListener("change", async () => {
    try { setState(await api("/api/settings", { check_updates: notices.checked })); toast("Saved"); }
    catch (e) { toast(e.message); notices.checked = !notices.checked; }
  });
  return el("div", { id: "update-settings", class: "update-settings" },
    el("p", { role: "status" }, line),
    u && u.stage === "failed" ? updateFailure(u) : null,
    S.state?.move_first ? el("p", { class: "help", id: "move-first" }, movedFirstSettingsText()) : null,
    el("div", { class: "row" },
      S.state?.move_first && NATIVE && !busy ? el("button", {
        type: "button", class: "btn primary", id: "btn-move", onclick: () => tellApp("move"),
      }, "Move to Applications") : null,
      latest && !busy && S.state.can_update && !S.state.move_first ? el("button", {
        type: "button", class: "btn primary", id: "btn-update", onclick: () => startUpdate(latest),
      }, `Update to ${latest}`) : null,
      latest && !busy && !S.state.can_update
        ? el("a", { class: "btn primary", href: S.state.release_page, target: "_blank", rel: "noopener" }, `Download ${latest}`) : null,
      busy ? null : el("button", {
        type: "button", class: "btn", id: "btn-check-update",
        onclick: async (e) => {
          e.currentTarget.disabled = true;
          try {
            setState(await api("/api/update/check", {}));
            U.checked = true;
            if (!S.state.update) toast("Station Server is up to date");
          } catch (err) {
            toast(err.message);
          }
          syncUpdateSettings();
          renderUpdate();
          $("#btn-update, #btn-check-update")?.focus();
        },
      }, "Check for updates")),
    el("label", { class: "check", style: "display:flex;gap:8px;align-items:center" }, notices,
      "Tell me when a new version is out (asks GitHub once a day)"),
    el("p", { class: "help" }, S.state?.can_update
      ? "Updating downloads the new version from Station Server's GitHub page, checks it's the genuine file, and restarts Station Server. Stations that were on air go back on air; your settings and play logs are kept."
      : "This copy of Station Server was installed with pip, so update it the same way. The downloaded Mac and Windows apps update themselves."));
}

function syncUpdateSettings() {
  const old = $("#update-settings");
  if (old) old.replaceWith(updateSettings());
}

