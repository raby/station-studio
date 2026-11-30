// Light or dark, set before the page is drawn (it's loaded in <head>).
//
// The app's Appearance setting: "system" (match the computer, the
// default), "light" or "dark". Each app keeps it in its own settings and
// tells this page with stationTheme.set() once it has them; this
// browser's copy (under the key on this script's tag) covers the moment
// before, so a window doesn't flash the wrong colours as it opens. Match
// the computer follows the computer when it changes.
//
// The same file in Station Studio, Station Player and Station Server
// (tests/test_theme_js.py keeps them alike).
(() => {
  const key = (document.currentScript && document.currentScript.dataset.key) || "appearance";
  const CHOICES = ["system", "light", "dark"];
  const computer = window.matchMedia ? window.matchMedia("(prefers-color-scheme: light)") : null;
  let choice = "system";
  try {
    const saved = localStorage.getItem(key);
    if (CHOICES.includes(saved)) choice = saved;
  } catch { /* storage switched off: match the computer */ }

  // This page, and any window it opens with a document of its own (Station
  // Player's mini player in Chrome and Edge): see follow() below.
  const docs = new Set([document]);

  function apply() {
    const theme = choice === "system" ? (computer && computer.matches ? "light" : "dark") : choice;
    for (const doc of docs) doc.documentElement.dataset.theme = theme;
    // The window's title bar on phones and some browsers.
    for (const meta of document.querySelectorAll('meta[name="theme-color"]')) {
      const colour = meta.dataset[theme];
      if (colour) meta.content = colour;
    }
  }

  // The Mac app's window: its title bar follows the choice too
  // (station_appkit/macwindow.py). Elsewhere there's no one to tell.
  function tellWindow() {
    try {
      window.webkit.messageHandlers.stationApp.postMessage("appearance:" + choice);
    } catch { /* not in the Mac app */ }
  }

  if (computer) {
    if (computer.addEventListener) computer.addEventListener("change", apply);
    else if (computer.addListener) computer.addListener(apply);  // older Safari
  }
  apply();
  tellWindow();
  // The meta tags come after this script: set them again once they're in.
  document.addEventListener("DOMContentLoaded", apply);

  window.stationTheme = {
    CHOICES,
    get: () => choice,
    // Keep another window's document in step (it's gone when that closes).
    follow(doc) {
      docs.add(doc);
      apply();
      return () => docs.delete(doc);
    },
    set(next) {
      choice = CHOICES.includes(next) ? next : "system";
      try { localStorage.setItem(key, choice); } catch { /* still applies here */ }
      apply();
      tellWindow();
    },
  };
})();
