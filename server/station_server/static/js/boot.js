// ---------- start-up --------------------------------------------------------------

for (const span of document.querySelectorAll("[data-icon]")) span.replaceWith(icon(span.dataset.icon));
for (const b of document.querySelectorAll(".nav-item[data-view]")) {
  b.addEventListener("click", () => go({ type: b.dataset.view, id: null }));
}
$("#btn-quit").addEventListener("click", async () => {
  const live = (S.state?.stations || []).filter((s) => s.state === "on").length;
  if (live && !confirm(`Quit Station Server? ${live === 1 ? "The station goes" : `All ${live} stations go`} off air.`)) return;
  try { await api("/api/quit", {}); } catch { /* it's going */ }
  if (NATIVE && tellApp("quit")) return;  // the Mac app's own window quits with it
  document.body.replaceChildren(el("div", { class: "goodbye" }, el("div", {},
    el("h1", {}, "Station Server has stopped"),
    el("p", {}, "Stations that were on air go back on air the next time it starts."))));
  clearInterval(pollTimer);
});
if ("serviceWorker" in navigator && !NATIVE) {
  // Opened from the Dock while Station Server isn't running, the window
  // shows a page that starts it (sw.js, offline.html).
  navigator.serviceWorker.register("/sw.js").catch(() => {});
}
// What the Mac app's menus call (macwindow.py `tell`).
window.stationApp = {
  go(type, tab) { go({ type, id: null, tab }); },
};
addEventListener("beforeinstallprompt", (e) => {
  e.preventDefault();
  S.installPrompt = e;
  if (S.view.type === "settings") render();
});

async function poll() {
  try {
    const askedAt = performance.now();
    setState(await api("/api/state"), { askedAt });
    checkListening();
    if (!["new", "edit", "log", "settings", "help"].includes(S.view.type)) render();
    else renderNav();
  } catch { /* the server is restarting, or gone; try again */ }
}
let pollTimer = setInterval(poll, 2000);
setInterval(tick, 250);
// The Dock menu (manifest.webmanifest) opens /?view=new or /?view=log.
const startView = new URLSearchParams(location.search).get("view");
if (["new", "log", "settings", "help"].includes(startView)) {
  // (and its page: back on Settings › Backup after a restore)
  S.view = { type: startView, id: null, tab: new URLSearchParams(location.search).get("tab") || undefined };
  history.replaceState(null, "", "/");
}
poll().then(render);
