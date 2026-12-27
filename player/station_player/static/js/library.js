// ---------- library + navigation ----------------------------------------

// Studio tools (station-studio's playlists, recording, the play log) are
// for people making a station; without them it's the plain player.
const studio = () => S.lib?.config?.studio !== false;
const STUDIO_HELP = ["record", "log"];

async function loadState(newState) {
  S.lib = newState || (await api("/api/state"));
  document.body.classList.toggle("public", !studio());
  renderNav();
  renderErrors();
  renderUpdate();
  syncRecordings();
}

function renderErrors(extra) {
  const box = $("#errors");
  // A folder or library that has gone is shown (with a way to find it)
  // on the Music settings page, so here it's one line pointing there.
  const gone = (S.lib.sources || []).filter((s) => !s.exists);
  const errors = S.lib.errors.filter((e) => !gone.some((s) => e.includes(s.path)));
  const onMusicPage = S.view.type === "settings" && S.view.tab === "music";
  const goneLine = gone.length && !onMusicPage ? el("div", {},
    gone.length === 1 ? `The ${gone[0].kind === "music" ? "music folder" : "playlist library"} “${gone[0].name || gone[0].path}” can't be found. ` : `${gone.length} of your music sources can't be found. `,
    el("button", {
      type: "button", class: "btn small",
      onclick: () => show({ type: "settings", tab: "music" }),
    }, "Show me")) : null;
  const all = extra ? [extra, ...errors] : errors;
  box.replaceChildren(...all.map((e) => el("div", {}, e)), goneLine || "");
  box.hidden = all.length === 0 && !goneLine;
}

// What the shared new-version note, Settings' versions and Update now
// (station_appkit/page/updates.js) need of Station Player.
const KIT = {
  name: "Station Player",
  tag: "player-v",
  // Installed with pip, it updates itself with pip: it always can.
  state: () => S.lib && { ...S.lib, can_update: true },
  apply: (state) => loadState(state),
  remember: store,
  mayUpdate: () => !activeRecordings().length
    || confirm("Updating stops your recordings (what's recorded so far is saved). Update now?"),
  updateHelp: (state) => (state.bundled
    ? "Updating downloads the new version from Station Player's GitHub page, checks it's the genuine file, and restarts Station Player. Your stations, playlists and settings are kept."
    : "Updating runs pip to install the new version, then restarts Station Player. Your stations, playlists and settings are kept."),
  said: announce,
};

// Run a settings action from a button; failures show in the error box.
async function act(path, body, done = "Done") {
  try {
    await loadState(await api(path, body));
    renderView();
    focusHeading();
    toast(done);
  } catch (err) {
    renderErrors(err.message);
  }
}

// After a view is rebuilt, put focus somewhere sensible, not <body>.
function focusHeading() {
  const h = $("#view h1");
  if (h) { h.tabIndex = -1; h.focus(); }
}

function navButton(label, count, view, active, iconName = "list") {
  return el("li", {},
    el("button", {
      type: "button", class: "nav-item", "aria-current": active ? "true" : "false",
      onclick: () => show(view),
    }, icon(iconName), el("span", {}, label), count === null ? null : el("span", { class: "count" }, count)));
}

function renderNav() {
  const isActive = (pl) => S.view.type === "playlist" && S.view.id === pl.id;
  const itunes = S.lib.playlists.filter((p) => p.kind === "itunes");
  const folders = S.lib.playlists.filter((p) => p.kind === "folder");
  const mine = myPlaylists();
  $("#nav-mine").replaceChildren(...(mine.length
    ? mine.map((p) => navButton(p.name, p.count, { type: "playlist", id: p.id }, isActive(p), "music"))
    : [el("li", { class: "nav-empty" }, "Make one with +")]));
  $("#nav-itunes").replaceChildren(...(itunes.length
    ? itunes.map((p) => navButton(p.name, p.count, { type: "playlist", id: p.id }, isActive(p)))
    : [el("li", { class: "nav-empty" }, "None yet")]));
  $("#nav-folders").replaceChildren(...(folders.length
    ? folders.map((p) => navButton(p.name, p.count, { type: "playlist", id: p.id }, isActive(p), "folder"))
    : [el("li", { class: "nav-empty" }, "None yet")]));
  for (const b of document.querySelectorAll(".nav-item[data-view]")) {
    b.setAttribute("aria-current", S.view.type === b.dataset.view ? "true" : "false");
  }
  $("#btn-add-music").setAttribute("aria-current", S.view.type === "welcome" ? "true" : "false");
  const count = $("#upnext-count");
  count.textContent = S.upNext.length || "";
  const next = S.lib && S.lib.next_alarm;
  $("#nav-next-alarm").textContent = next ? hhmm(new Date(next.at)) : "";
  $("#nav-next-alarm").title = next ? `Next alarm ${hhmm(new Date(next.at))}` : "";
}

let showToken = 0;

async function show(view) {
  // Only the latest click may render: a slow response for an earlier
  // click must not replace the playlist the user has since opened.
  const token = ++showToken;
  if (view.type === "discover" && S.view.type !== "discover" && !view.list) F.view = "globe";
  S.view = view;
  editingStation = null;
  renderErrors();
  if (view.type !== "search") store("view", JSON.stringify(view));
  if (view.type !== "search") try { sessionStorage.setItem("sp.view", JSON.stringify(view)); } catch { /* private window */ }
  if (view.type === "playlist" || view.type === "search") {
    let detail = null;
    try {
      detail = view.type === "playlist"
        ? await api(`/api/playlists/${view.id}`)
        : searchResults(view.q, await api(`/api/search?q=${encodeURIComponent(view.q)}`));
    } catch {
      detail = null;
    }
    if (token !== showToken) return;
    if (detail) {
      S.detail = detail;
    } else {
      S.view = { type: "settings" };
      S.detail = null;
    }
    S.filter = "";
  }
  if (view.type === "recordings") loadRecordings();
  renderNav();
  renderView();
  $("#main").scrollTop = 0;
}

function searchResults(q, found) {
  return {
    id: `search:${q}`, name: `Search: ${q}`, search: true, tracks: found.tracks,
    count: found.tracks.length, total: found.total,
    missing: found.tracks.filter((t) => !t.available).length,
  };
}

function renderView() {
  const root = $("#view");
  if (!studio() && (S.view.type === "recordings" || (S.view.type === "settings" && S.view.tab === "log"))) {
    S.view = { type: "radio" };  // studio tools were turned off
    renderNav();
  }
  if ((S.view.type === "playlist" || S.view.type === "search") && S.detail) root.replaceChildren(playlistView(S.detail));
  else if (S.view.type === "home") root.replaceChildren(homeView());
  else if (S.view.type === "discover") root.replaceChildren(discoverView());
  else if (S.view.type === "radio") root.replaceChildren(radioView());
  else if (S.view.type === "recordings") root.replaceChildren(recordingsView());
  else if (S.view.type === "upnext") root.replaceChildren(upNextView());
  else if (S.view.type === "welcome") root.replaceChildren(welcomeView());
  else if (S.view.type === "clock") root.replaceChildren(clockView());
  else if (S.view.type === "help") root.replaceChildren(helpView());
  else root.replaceChildren(settingsView());
  for (const r of root.querySelectorAll('input[type="range"]')) fillRange(r);
}

