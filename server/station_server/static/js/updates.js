// ---------- new versions --------------------------------------------------------
// The note at the foot of the sidebar, Settings' versions and Update now
// are station_appkit's (page/updates.js), as in Station Player: this is
// what they need of Station Server.

function remember(key, value) {
  try {
    if (value === undefined) return localStorage.getItem(`station-server:${key}`);
    localStorage.setItem(`station-server:${key}`, value);
  } catch { /* private window: forget it */ }
  return null;
}

const KIT = {
  name: "Station Server",
  tag: "server-v",
  state: () => S.state,
  apply: (state) => setState(state),
  remember,
  // Stations on air go off air for a moment, then back on.
  mayUpdate: () => {
    const live = (S.state?.stations || []).filter((s) => s.state === "on").length;
    return !live || confirm(`Update now? ${live === 1 ? "The station goes" : `The ${live} stations go`} off air for a moment while Station Server restarts, then back on air.`);
  },
  updateHelp: (state) => (state.can_update
    ? "Updating downloads the new version from Station Server's GitHub page, checks it's the genuine file, and restarts Station Server. Stations that were on air go back on air; your settings and play logs are kept."
    : "This copy of Station Server was installed with pip, so update it the same way. The downloaded Mac and Windows apps update themselves."),
  hidden: remoteView,  // a phone's view: no notes
  // With no new version: in a browser window or tab, once, that the Mac
  // app has a window of its own now.
  otherNote: () => {
    if (!(S.state?.mac_app && !NATIVE && S.state.open_window && !remember("mac-window-offered"))) return null;
    const done = () => { remember("mac-window-offered", "1"); renderUpdate(); };
    return [
      el("div", {}, "Station Server now has a window of its own."),
      el("div", { class: "row" },
        el("button", {
          type: "button", class: "btn small primary",
          onclick: async () => { done(); try { await api("/api/window", {}); } catch (e) { toast(e.message); } },
        }, "Open it"),
        el("button", { type: "button", class: "btn small", onclick: done }, "Not now")),
    ];
  },
  // Settings: whether to ask GitHub once a day.
  moreSettings: () => {
    const notices = el("input", { type: "checkbox", id: "check-updates" });
    notices.checked = !!S.state?.check_updates;
    notices.addEventListener("change", async () => {
      try { setState(await api("/api/settings", { check_updates: notices.checked })); toast("Saved"); }
      catch (e) { toast(e.message); notices.checked = !notices.checked; }
    });
    return el("label", { class: "check", style: "display:flex;gap:8px;align-items:center" }, notices,
      "Tell me when a new version is out (asks GitHub once a day)");
  },
};
