"use strict";
// Station Server's page. Plain JavaScript, no build step, like station-player's:
// it polls /api/state and redraws the view; every change is a POST that
// carries the X-Station-Server header (see web.py).

const $ = (sel) => document.querySelector(sel);
// Inside the downloaded Mac app's own window (macwindow.py), not a browser.
const NATIVE = Boolean(window.webkit?.messageHandlers?.stationApp) || /StationServerApp\//.test(navigator.userAgent);
function tellApp(message) {
  try { window.webkit.messageHandlers.stationApp.postMessage(message); return true; } catch { return false; }
}
const S = {
  state: null,
  view: { type: "station", id: null },
  editing: null,       // the station form's values while it's open
  stateAt: 0,          // when `state` arrived (performance.now()), for the progress bar
  installPrompt: null,
  missingOpen: false,  // the list of tracks that can't be found, kept open across redraws
  updating: null,      // how far an update has got, while this page follows it
  listening: null,     // the station whose broadcast this page is playing (Listen)
  alertsForm: null,    // Settings › Alerts while it's being changed
  checks: {},          // each station's last Ready check: { busy, at, checks }
};
// Seen from a phone or another computer (Settings › Phone access): only
// watching, listening and on/off air.
const remoteView = () => !!S.state?.remote_view;

// ---------- small helpers ---------------------------------------------------

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") node.className = v;
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else if (v === true) node.setAttribute(k, "");
    else node.setAttribute(k, v);
  }
  // Lists inside lists too (a section that's a list of elements).
  for (const c of children.flat(Infinity)) {
    if (c === null || c === undefined || c === false) continue;
    node.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return node;
}

// The same line icons as station-player (24x24, stroked).
const ICONS = {
  plus: ["M12 5v14", "M5 12h14"],
  globe: ["c 12 12 10", "M2 12h20", "M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z"],
  radio: ["c 12 12 2", "M16.24 7.76a6 6 0 0 1 0 8.48", "M7.76 16.24a6 6 0 0 1 0-8.48", "M19.07 4.93a10 10 0 0 1 0 14.14", "M4.93 19.07a10 10 0 0 1 0-14.14"],
  tower: ["M12 10l-4 11", "M12 10l4 11", "M9.6 16.5h4.8", "*c 12 8 1.6", "M8.5 4.5a5 5 0 0 0 0 7", "M15.5 4.5a5 5 0 0 1 0 7"],
  settings: ["M4 21v-7", "M4 10V3", "M12 21v-9", "M12 8V3", "M20 21v-5", "M20 12V3", "M1.5 14h5", "M9.5 8h5", "M17.5 16h5"],
  power: ["M18.36 6.64a9 9 0 1 1-12.73 0", "M12 2v10"],
  log: ["M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z", "M14 2v6h6", "M8 13h8", "M8 17h8"],
  help: ["c 12 12 9", "M9.5 9.2a2.6 2.6 0 0 1 5 .9c0 1.7-2.5 2.3-2.5 3.9", "*c 12 17 1.1"],
  play: ["*M7 4.8v14.4a.8.8 0 0 0 1.2.7l11.4-7.2a.8.8 0 0 0 0-1.4L8.2 4.1A.8.8 0 0 0 7 4.8z"],
  stop: ["*r 6 6 12 12 2"],
  next: ["*M5 5.5v13a.7.7 0 0 0 1.1.6l9.4-6.5a.7.7 0 0 0 0-1.2L6.1 4.9A.7.7 0 0 0 5 5.5z", "M19 5v14"],
  edit: ["M12 20h9", "M16.5 3.5a2.12 2.12 0 0 1 3 3L7 19l-4 1 1-4z"],
  trash: ["M3 6h18", "M8 6V4h8v2", "M19 6l-1 14H6L5 6"],
  folder: ["M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"],
  file: ["M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z", "M14 2v6h6", "M9 15h6"],
  check: ["M20 6L9 17l-5-5"],
  refresh: ["M21 12a9 9 0 1 1-2.64-6.36L21 8", "M21 3v5h-5"],
  download: ["M12 3v12", "M7 10l5 5 5-5", "M5 21h14"],
  app: ["r 3 4 18 16 2.5", "M3 9h18"],
  copy: ["r 9 9 12 12 2", "M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"],
  alert: ["M10.3 3.9L1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z", "M12 9v4", "M12 17h.01"],
  headphones: ["M3 18v-6a9 9 0 0 1 18 0v6", "M21 19a2 2 0 0 1-2 2h-1a2 2 0 0 1-2-2v-3a2 2 0 0 1 2-2h3z", "M3 19a2 2 0 0 0 2 2h1a2 2 0 0 0 2-2v-3a2 2 0 0 0-2-2H3z"],
  bell: ["M18 8a6 6 0 0 0-12 0c0 7-3 9-3 9h18s-3-2-3-9", "M13.73 21a2 2 0 0 1-3.46 0"],
  phone: ["r 6 2 12 20 2.5", "M11 18h2"],
  clock: ["c 12 12 9", "M12 7v5l3 2"],
  link: ["M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71", "M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"],
  mic: ["r 9 2 6 12 3", "M19 10v1a7 7 0 0 1-14 0v-1", "M12 18v4", "M8 22h8"],
};
const SVG = "http://www.w3.org/2000/svg";
function icon(name) {
  const svg = document.createElementNS(SVG, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("class", "i");
  svg.setAttribute("aria-hidden", "true");
  for (let part of ICONS[name] || []) {
    const filled = part.startsWith("*");
    if (filled) part = part.slice(1);
    const [kind, ...n] = part.split(" ");
    let node;
    if (kind === "c") {
      node = document.createElementNS(SVG, "circle");
      ["cx", "cy", "r"].forEach((k, i) => node.setAttribute(k, n[i]));
    } else if (kind === "r") {
      node = document.createElementNS(SVG, "rect");
      ["x", "y", "width", "height", "rx"].forEach((k, i) => node.setAttribute(k, n[i]));
    } else {
      node = document.createElementNS(SVG, "path");
      node.setAttribute("d", part);
    }
    if (filled) node.setAttribute("class", "f");
    svg.append(node);
  }
  return svg;
}
const iconLabel = (name, label) => [icon(name), el("span", {}, label)];
const btn = (label, iconName, onclick, cls = "btn") =>
  el("button", { type: "button", class: cls, onclick }, iconName ? iconLabel(iconName, label) : label);

// Pages of a view as tabs along the top, as in Station Player's settings.
// `tabs` is [[id, label, icon]]; the arrow keys move between them.
function tabBar(label, tabs, current, open) {
  const ids = tabs.map((t) => t[0]);
  const choose = (id) => {
    open(id);
    $(`#tab-${id}`)?.focus();  // the page was redrawn: stay on the tab
  };
  return el("div", {
    class: "tabs", role: "tablist", "aria-label": label,
    onkeydown: (e) => {
      const at = ids.indexOf(current);
      let to = null;
      if (e.key === "ArrowRight") to = (at + 1) % ids.length;
      else if (e.key === "ArrowLeft") to = (at - 1 + ids.length) % ids.length;
      else if (e.key === "Home") to = 0;
      else if (e.key === "End") to = ids.length - 1;
      if (to === null) return;
      e.preventDefault();
      choose(ids[to]);
    },
  }, tabs.map(([id, words, glyph]) => el("button", {
    type: "button", role: "tab", class: "tab", id: `tab-${id}`, "aria-controls": "tab-page",
    "aria-selected": String(id === current), tabindex: id === current ? "0" : "-1",
    onclick: () => choose(id),
  }, ...iconLabel(glyph, words))));
}

const tabPage = (current, ...children) =>
  el("div", { role: "tabpanel", id: "tab-page", "aria-labelledby": `tab-${current}` }, ...children);

function clock(secs) {
  secs = Math.max(0, Math.round(secs || 0));
  const h = Math.floor(secs / 3600), m = Math.floor(secs / 60) % 60, s = secs % 60;
  return h ? `${h}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}` : `${m}:${String(s).padStart(2, "0")}`;
}
const hhmm = (iso) => new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
// Where the station's weeks come from (the weeks Station Studio sends, an
// exports folder, or one playlist), the weeks it has, and where its music
// is found: one line of the station's page (sources.py).
function sourceFacts(src) {
  if (!src) return null;
  const facts = [];
  if (src.kind === "none") {
    // A to-do for a new station, not a fault: said plainly.
    facts.push(el("span", {}, "No playlist yet: let Station Studio send the weeks (Settings › Station Studio), or choose its exports folder in Edit › Station"));
  } else if (src.kind === "missing") {
    facts.push(el("span", { class: "warn" }, "Its playlist isn't there: ", src.where,
      ". If it's on a drive or network share, connect that; otherwise choose it again in Edit › Station."));
  } else if (src.kind === "file") {
    facts.push(el("span", {}, "Plays one playlist: ", el("b", {}, src.where)));
  } else {
    facts.push(src.kind === "studio"
      ? el("span", { title: `Kept in ${src.where}` }, "Plays the weeks ", el("b", {}, "Station Studio"), " sends")
      : el("span", {}, "Plays the weeks in ", el("b", {}, src.where)));
    if (!src.weeks.length) {
      facts.push(el("span", { class: "warn" }, src.kind === "studio" ? "None sent yet" : "No weeks there yet"));
    }
    for (const w of src.weeks) {
      facts.push(el("span", { class: w.now ? "ok" : "" }, "Week ", el("b", {}, w.week),
        w.now ? " now" : w.at ? ` from ${dayTime(w.at)}` : ""));
    }
    const last = src.weeks[src.weeks.length - 1];
    if (last && last.now) facts.push(el("span", { class: "warn" }, `Nothing after week ${last.week} yet: it plays again next week`));
  }
  const m = src.music;
  if (m && m.places.length) {
    // Two places named (no hovering needed, as on a phone), and how many more.
    const where = m.places.map((pl) => `${pl.folder} (${pl.count} song${pl.count === 1 ? "" : "s"})`).join("\n");
    const named = m.places.slice(0, 2), more = m.places.length - named.length + m.more;
    facts.push(el("span", { title: where }, "Its music is in ", el("b", {}, named[0].folder),
      named[1] ? [more ? ", " : " and ", el("b", {}, named[1].folder)] : "",
      more ? ` and ${more} more place${more === 1 ? "" : "s"}` : ""));
  }
  return el("div", { class: "facts source" }, facts);
}

const dayTime = (iso) => new Date(iso).toLocaleString([], { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
const DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];

let toastTimer = null;
function toast(text) {
  const t = $("#toast");
  t.textContent = text;
  t.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { t.hidden = true; }, 3500);
}

async function api(path, body) {
  const opts = body === undefined ? {} : {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Station-Server": "1" },
    body: JSON.stringify(body),
  };
  const resp = await fetch(path, opts);
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) throw new Error(data.error || `${resp.status} ${resp.statusText}`);
  return data;
}

// When this window last changed Settings › General › Appearance (see setState).
let appearanceChangedAt = -Infinity;

// askedAt: when the state was asked for (the 2-second poll says).
function setState(state, { askedAt = Infinity } = {}) {
  S.state = state;
  S.stateAt = performance.now();
  // Light or dark (theme.js): what Settings › General says, also when it's
  // changed in another window. Not a poll asked before this window's own
  // change (it would put the old one back for a moment), nor a phone
  // (Phone access), which follows the phone, as Station Player's remote does.
  if (state && state.appearance && !state.remote_view && askedAt >= appearanceChangedAt
      && state.appearance !== stationTheme.get()) stationTheme.set(state.appearance);
}

