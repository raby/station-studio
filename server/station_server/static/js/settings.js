// ---------- play log and settings -------------------------------------------------

function renderLog() {
  const stations = S.state?.stations || [];
  const today = new Date();
  const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  const first = new Date(today.getFullYear(), today.getMonth() - 1, 1);
  const last = new Date(today.getFullYear(), today.getMonth(), 0);
  const which = el("select", {}, stations.map((s) => el("option", { value: s.station.id }, s.station.name)));
  const from = el("input", { type: "date", value: iso(first) });
  const to = el("input", { type: "date", value: iso(last) });
  const download = () => {
    if (!which.value) return;
    location.href = `/api/stations/${which.value}/playlog.csv?from=${from.value}&to=${to.value}`;
  };
  return el("div", { class: "settings" },
    el("div", { class: "view-head" }, el("div", {}, el("h1", {}, "Play log"))),
    el("section", {},
      el("p", { class: "help" }, "Every track each station plays is logged. Download a station's plays between two dates as a spreadsheet (date, time, title, artist, album, composer, label, ISRC, length, how long it played), ready for a PRS for Music or PPL return. Plays under 30 seconds aren't counted."),
      stations.length ? el("div", { class: "form-row" }, which, from, to, btn("Download CSV", "download", download, "btn primary"))
        : el("p", { class: "help" }, "No stations yet.")),
  );
}

// General first and Backup last, as in Station Player and Station Studio;
// between them, roughly the order a station's set up in.
const SETTINGS_TABS = [
  ["general", "General", "app"],
  ["studio", "Station Studio", "link"],
  ["internet", "Internet", "tower"],
  ["website", "Website", "globe"],
  ["phone", "Phone access", "phone"],
  ["alerts", "Alerts", "bell"],
  ["backup", "Backup", "download"],
];
// Tabs that General took in, for links made before (the Mac app's Check
// for Updates… asks for "updates", and an older window may ask for these).
const OLD_SETTINGS_TABS = { app: "general", startup: "general", updates: "general" };

// Settings › General › Appearance: light or dark, or the computer's.
function appearanceSetting() {
  const choice = el("select", { id: "appearance" },
    [["system", "Match the computer"], ["light", "Light"], ["dark", "Dark"]].map(([v, words]) => el("option", { value: v }, words)));
  choice.value = stationTheme.get();
  choice.addEventListener("change", async () => {
    const before = stationTheme.get();
    appearanceChangedAt = performance.now();
    stationTheme.set(choice.value);
    try { setState(await api("/api/settings", { appearance: choice.value })); }
    catch (e) { toast(e.message); stationTheme.set(before); choice.value = before; }
  });
  return el("label", { style: "display:flex;gap:8px;align-items:center;margin-bottom:10px" }, "Appearance", choice);
}

function renderSettings() {
  const own = el("input", { type: "checkbox" });
  own.checked = !!S.state?.open_window;
  own.addEventListener("change", async () => {
    try { setState(await api("/api/settings", { open_window: own.checked })); toast("Saved"); } catch (e) { toast(e.message); }
  });
  const login = el("input", { type: "checkbox" });
  login.checked = !!S.state?.login;
  // It can't work from the disk image (station_appkit.login): greyed out
  // until Station Server has moved into Applications.
  login.disabled = !!S.state?.move_first;
  login.addEventListener("change", async () => {
    try { setState(await api("/api/settings", { login: login.checked })); toast("Saved"); } catch (e) { toast(e.message); login.checked = !login.checked; }
  });
  const pages = {
    general: () => [
      el("p", { class: "help" }, "Station Server runs in the background; this window is how you see it. Closing the window leaves the stations on air. Quit Station Server takes them off air."),
      appearanceSetting(),
      el("label", { class: "check", style: "display:flex;gap:8px;align-items:center" }, own,
        S.state?.mac_app ? "Open in Station Server's own window, not a browser tab" : "Open in a window of its own (with Chrome, Edge or Brave)"),
      el("h3", {}, "Start when this computer starts"),
      el("label", { class: "check", style: "display:flex;gap:8px;align-items:center" }, login, "Start Station Server when I log in"),
      // Why it's greyed out is said once, under Updates, with Move to Applications.
      S.state?.move_first ? el("p", { class: "help" }, "This works once Station Server is in your Applications folder: see Updates, below.") : null,
      el("p", { class: "help" }, "Turn this on for the station's computer: after a restart, a power cut or Windows updates, Station Server starts in the background and the stations that were on air go back on air, with no window until you open one. On a Mac it is also started again if it ever stops unexpectedly. For a computer nobody logs in to, set Windows or macOS to log in automatically."),
      el("h3", { id: "updates-heading" }, "Updates"),
      updateSettings(),
      // The Mac app has its own Dock icon already.
      S.state?.mac_app ? null : [
        el("h3", {}, "Its own icon in the Dock or taskbar"),
        el("p", { class: "help" }, "Install Station Server as an app and it gets its own name and icon in the Dock, the taskbar and Alt-Tab, and opens that way from then on."),
        S.installPrompt
          ? btn("Install as app", "app", async () => { S.installPrompt.prompt(); await S.installPrompt.userChoice; S.installPrompt = null; render(); }, "btn primary")
          : el("p", { class: "help" }, "Already installed, or your browser offers it from its menu (Install Station Server…)."),
      ],
      el("h3", {}, "ffmpeg"),
      el("p", { class: "help" }, S.state?.ffmpeg ? `Using ${S.state.ffmpeg}` : (S.state?.ffmpeg_error || "")),
    ],
    studio: () => [studioSettings()],
    internet: () => [internetSettings()],
    website: () => [websiteSettings()],
    phone: () => [phoneSettings()],
    alerts: () => [alertsSettings()],
    backup: () => [backupSettings()],
  };
  // Asked for Updates (the Mac app's Check for Updates…): General, scrolled to it.
  const toUpdates = S.view.tab === "updates";
  if (OLD_SETTINGS_TABS[S.view.tab]) S.view.tab = OLD_SETTINGS_TABS[S.view.tab];
  const tab = SETTINGS_TABS.some((t) => t[0] === S.view.tab) ? S.view.tab : "general";
  if (toUpdates) requestAnimationFrame(() => $("#updates-heading")?.scrollIntoView({ block: "start" }));
  return el("div", { class: "settings" },
    el("div", { class: "view-head" }, el("div", {}, el("h1", {}, "Settings"))),
    tabBar("Settings pages", SETTINGS_TABS, tab, (id) => { S.view.tab = id; render(); }),
    tabPage(tab, el("section", {}, pages[tab]())),
  );
}

// Settings › Backup (backup.py): download a backup of Station Server's
// settings, logos and Station Studio's weeks; restore from one: uploaded,
// said what's in it, then replaced only on Restore, with every station off
// air. Afterwards the page loads again (everything may differ) on this
// page and says how it went, kept in sessionStorage across the reload.
const BACKUP_DONE = "ss.backup-restored";

function backupWhen(iso) {
  const d = new Date(iso);
  return isNaN(d) ? iso : d.toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
}

function backupHas(w) {
  const names = w.stations || [];
  const parts = [];
  if (names.length) parts.push(`${names.length} station${names.length === 1 ? "" : "s"} (${names.join(", ")})`);
  if (w.weeks) parts.push(`${w.weeks} week${w.weeks === 1 ? "" : "s"} from Station Studio`);
  if (w.logos) parts.push(`${w.logos} logo${w.logos === 1 ? "" : "s"}`);
  const has = parts.length > 1 ? `${parts.slice(0, -1).join(", ")} and ${parts.at(-1)}` : parts[0] || "the settings";
  return `It has ${has}${w.passwords ? ", with its passwords" : ""}.`;
}

function backupSettings() {
  const b = S.backup || (S.backup = { passwords: false, waiting: null, checking: false, restoring: false, error: null, done: null });
  try {
    const kept = sessionStorage.getItem(BACKUP_DONE);
    if (kept) { sessionStorage.removeItem(BACKUP_DONE); b.done = JSON.parse(kept); }
  } catch { /* nothing to say */ }
  const redraw = () => { const old = $("#backup-settings"); if (old) old.replaceWith(backupSettings()); };
  const onAir = (S.state?.stations || []).filter((s) => ["starting", "on", "waiting"].includes(s.state)).map((s) => s.station.name);
  const picker = el("input", { type: "file", accept: ".zip,application/zip", hidden: true, id: "backup-file" });
  picker.addEventListener("change", async () => {
    const file = picker.files && picker.files[0];
    picker.value = "";  // the same file can be chosen again
    if (!file) return;
    await forget();
    Object.assign(b, { checking: true, error: null, done: null });
    redraw();
    try {
      const res = await fetch(`/api/backup/inspect?name=${encodeURIComponent(file.name)}`, {
        method: "POST", headers: { "Content-Type": "application/zip", "X-Station-Server": "1" }, body: file,
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.error || `Request failed (${res.status})`);
      b.waiting = data;
    } catch (e) { b.error = e.message; }
    b.checking = false;
    redraw();
  });
  async function forget() {
    const w = b.waiting;
    b.waiting = null;
    if (w) await api("/api/backup/forget", { id: w.id }).catch(() => null);
  }
  async function restore() {
    const w = b.waiting;
    if (!w) return;
    Object.assign(b, { restoring: true, error: null });
    redraw();
    try {
      const done = await api("/api/backup/restore", { id: w.id });
      try { sessionStorage.setItem(BACKUP_DONE, JSON.stringify({ ...done, name: w.name })); } catch { /* shown or not */ }
      b.waiting = null;
      location.href = "/?view=settings&tab=backup";  // everything may differ: the page anew, back here
    } catch (e) {
      Object.assign(b, { restoring: false, error: e.message });
      redraw();
    }
  }
  const passwords = el("input", { type: "checkbox", id: "backup-passwords" });
  passwords.checked = b.passwords;
  passwords.addEventListener("change", () => { b.passwords = passwords.checked; redraw(); $("#backup-passwords")?.focus(); });
  const w = b.waiting;
  const done = b.done;
  return el("div", { id: "backup-settings", class: "form" },
    el("p", { class: "help" }, "A backup is one file with Station Server's settings: its stations, alerts, phone access, Station Studio's link, the website and the internet name, with the stations' logos and the weeks Station Studio sent. Not the music, play logs or recordings, nor a station's own playlist folder elsewhere. Keep one somewhere safe, or restore it on another computer to move the stations there."),
    el("label", { class: "check", style: "display:flex;gap:8px;align-items:center" }, passwords,
      "Include passwords (the stations' source and presenters' passwords, and the other settings' passwords and tokens; left out otherwise, so you'd enter them again on another computer)"),
    el("div", { "aria-live": "polite" },
      b.passwords ? el("p", { class: "help warn", id: "backup-passwords-warning" }, "Anyone with this backup can read the passwords in it, and use them to stream as your stations: keep it somewhere safe.") : null),
    el("div", { class: "actions" },
      el("a", { class: "btn", id: "backup-download", download: "", href: b.passwords ? "/api/backup?passwords=1" : "/api/backup" },
        ...iconLabel("download", "Download a backup")),
      el("button", { type: "button", class: "btn", id: "backup-choose", disabled: b.checking || b.restoring ? "" : null,
        onclick: () => picker.click() }, b.checking ? "Checking it…" : "Restore from a backup…"),
      picker),
    el("div", { "aria-live": "polite" },
      w ? el("div", { class: "backup-waiting", id: "backup-waiting" },
        el("p", {}, el("strong", {}, w.name || "This backup"),
          w.created && w.version ? ` was made ${backupWhen(w.created)} by Station Server ${w.version}.` : "."),
        el("p", { id: "backup-contents" }, backupHas(w)),
        el("p", { class: "warn" }, "Restoring replaces Station Server's settings, stations, logos and Station Studio's weeks with the backup's, and leaves every station off air. What's here now is saved first, as a backup in Station Server's backups folder, so you can go back."),
        onAir.length ? el("p", { class: "warn", id: "backup-on-air" }, `Take every station off air first: ${onAir.join(", ")} ${onAir.length === 1 ? "is" : "are"} on air.`) : null,
        el("div", { class: "actions" },
          el("button", { type: "button", class: "btn danger", id: "backup-restore", disabled: b.restoring || onAir.length ? "" : null, onclick: restore },
            b.restoring ? "Restoring…" : "Restore"),
          el("button", { type: "button", class: "btn", id: "backup-cancel", disabled: b.restoring ? "" : null,
            onclick: async () => { await forget(); redraw(); } }, "Cancel"))) : null),
    done ? el("div", { class: "backup-done", role: "status", id: "backup-done" },
      el("p", {}, `Restored${done.name ? ` from ${done.name}` : ""}. Every station is off air: put them on air when you're ready. What was here before is saved as a backup:`),
      el("p", {}, el("code", { id: "backup-saved" }, done.saved)),
      (done.notes || []).map((line) => el("p", { class: "help warn backup-note" }, line))) : null,
    b.error ? el("p", { class: "form-msg", role: "alert", id: "backup-error" }, b.error) : null,
  );
}

// Settings › Alerts: who is told when a station is off air (alerts.py).
function alertsSettings() {
  const a = S.state?.alerts || {};
  if (!S.alertsForm) S.alertsForm = { ...a, smtp_password: "", after_minutes: String(a.after_minutes ?? 3), smtp_port: String(a.smtp_port ?? 587) };
  const v = S.alertsForm;
  const msg = el("div", { class: "form-msg", role: "status" });
  const field = (key, label, attrs = {}) => {
    const input = el("input", { type: attrs.type || "text", value: v[key] ?? "", placeholder: attrs.placeholder || null, autocomplete: "off" });
    input.addEventListener("input", () => { v[key] = input.value; });
    return el("label", { class: attrs.narrow ? "narrow" : null }, label, input);
  };
  const security = el("select", {}, [["starttls", "STARTTLS (usually port 587)"], ["ssl", "SSL/TLS (usually port 465)"], ["none", "None"]]
    .map(([val, words]) => el("option", { value: val }, words)));
  security.value = v.smtp_security || "starttls";
  security.addEventListener("change", () => { v.smtp_security = security.value; });
  const backOn = el("input", { type: "checkbox" });
  backOn.checked = v.back_on !== false;
  backOn.addEventListener("change", () => { v.back_on = backOn.checked; });
  const liveOn = el("input", { type: "checkbox" });
  liveOn.checked = !!v.live_on;
  liveOn.addEventListener("change", () => { v.live_on = liveOn.checked; });
  const redraw = () => { const old = $("#alerts-settings"); if (old) old.replaceWith(alertsSettings()); };
  async function save(quiet) {
    try {
      setState(await api("/api/settings", { alerts: { ...v, after_minutes: Number(v.after_minutes), smtp_port: Number(v.smtp_port) } }));
      S.alertsForm = null;
      if (!quiet) { toast("Saved"); redraw(); }
      return true;
    } catch (e) { msg.textContent = e.message; return false; }
  }
  async function test() {
    if (!(await save(true))) return;
    msg.className = "form-msg ok";
    msg.textContent = "Sending…";
    try {
      const r = await api("/api/alerts/test", {});
      setState(r);
      msg.textContent = `Sent to ${r.sent.join(" and ")}. If it doesn't arrive in a minute, check the settings (and the spam folder).`;
    } catch (e) { msg.className = "form-msg"; msg.textContent = e.message; }
  }
  const topic = () => { v.ntfy = `https://ntfy.sh/station-${Math.random().toString(36).slice(2, 8)}${Math.random().toString(36).slice(2, 8)}`; redraw(); };
  const last = a.last;
  return el("div", { id: "alerts-settings", class: "form" },
    el("p", { class: "help" }, "If a station you've put on air goes off air, can't reach its server, or is playing silence or its fallback, and that lasts a few minutes (Station Server keeps trying to put it right first), you're told: on your phone, by email, or both. You're told again when it's back. It can also tell you when a presenter goes live."),
    el("fieldset", {}, el("legend", {}, "Phone notification"),
      el("div", { class: "grid" }, field("ntfy", "ntfy topic", { placeholder: "https://ntfy.sh/your-own-topic-name" })),
      el("div", { class: "actions" }, btn("Make up a topic name", "refresh", topic, "btn small")),
      el("p", { class: "help" }, "Install the free ntfy app (iPhone or Android), tap +, and subscribe to the same topic name. Anyone who knows the name can read the alerts, so use one that's hard to guess.")),
    el("fieldset", {}, el("legend", {}, "Email"),
      el("div", { class: "grid" }, field("email_to", "Send to", { placeholder: "you@example.com" }), field("email_from", "From (optional)", { placeholder: "station@example.com" })),
      el("div", { class: "grid" }, field("smtp_host", "Mail server", { placeholder: "smtp.gmail.com" }), field("smtp_port", "Port", { narrow: true }),
        el("label", {}, "Security", security)),
      el("div", { class: "grid" }, field("smtp_user", "User name", { placeholder: "usually your email address" }),
        field("smtp_password", "Password", { type: "password", placeholder: a.has_smtp_password ? "unchanged" : "" })),
      el("p", { class: "help" }, "Your email provider's outgoing (SMTP) server. For Gmail or Outlook, make an app password in your account's security settings and use that, not your usual password.")),
    el("div", { class: "grid" }, field("after_minutes", "Alert after (minutes)", { narrow: true }),
      el("label", { class: "check" }, backOn, "Tell me when it's back on air too")),
    el("label", { class: "check" }, liveOn, "Tell me when a presenter goes live, and when they finish"),
    msg,
    el("div", { class: "actions" }, btn("Save", "check", () => save(false), "btn primary"), btn("Send a test", "bell", test, "btn")),
    last ? el("p", { class: "help" }, `Last alert ${dayTime(last.at)}: ${last.title}`,
      last.errors && last.errors.length ? el("span", { class: "warn" }, ` (not sent: ${last.errors.join("; ")})`) : "") : null,
    el("p", { class: "help" }, "Station Server can't tell anyone if the computer itself is off or has lost its internet connection. A free outside check of the stream (an uptime monitor) covers that."),
  );
}

// Settings › Phone access: a second address for phones and other computers
// on the same network, with a password (web.py RemoteAccess).
function phoneSettings() {
  const r = S.state?.remote || {};
  const msg = el("div", { class: "form-msg", role: "status" });
  const on = el("input", { type: "checkbox" });
  on.checked = !!r.enabled;
  const password = el("input", { type: "password", autocomplete: "new-password", placeholder: r.has_password ? "unchanged" : "at least 8 characters" });
  const port = el("input", { type: "text", value: String(r.port || 8771), autocomplete: "off" });
  const redraw = () => { const old = $("#phone-settings"); if (old) old.replaceWith(phoneSettings()); };
  async function save(body) {
    try {
      setState(await api("/api/settings", body));
      toast("Saved");
      redraw();
    } catch (e) { msg.textContent = e.message; if ("remote" in body) on.checked = !on.checked; }
  }
  on.addEventListener("change", () => save({ remote: on.checked, ...(password.value ? { remote_password: password.value } : {}), remote_port: port.value }));
  return el("div", { id: "phone-settings", class: "form" },
    el("p", { class: "help" }, "See the stations from your phone or another computer on the same network (Wi-Fi), listen, and put them on or off air. Changing settings stays on this computer."),
    el("div", { class: "grid" },
      el("label", {}, "Password", password),
      el("label", { class: "narrow" }, "Port", port)),
    el("div", { class: "actions" }, btn("Save password and port", "check", () => save({ remote_password: password.value, remote_port: port.value }), "btn small")),
    el("label", { class: "check", style: "display:flex;gap:8px;align-items:center" }, on, "Let phones and other computers on this network in"),
    msg,
    r.error ? el("div", { class: "errors" }, r.error) : null,
    r.running && r.addresses.length ? el("p", {}, "On your phone, open ", r.addresses.flatMap((a, i) => [i ? " or " : "", el("b", {}, a)]),
      " and enter the password (any user name). Then use Add to Home Screen to keep it.") : null,
    el("p", { class: "help" }, "The first time, Windows or macOS may ask whether Station Server may accept connections: allow it, on private networks. It isn't reachable from the internet; for that, use a VPN such as Tailscale on both."),
  );
}

// Settings › Station Studio: Station Studio sends each week here, with a
// link code (studiolink.py).
function studioSettings() {
  const l = S.state?.studio || {};
  const msg = el("div", { class: "form-msg", role: "status" });
  const on = el("input", { type: "checkbox" });
  on.checked = !!l.enabled;
  const port = el("input", { type: "text", value: String(l.port || 8772), autocomplete: "off" });
  const redraw = () => { const old = $("#studio-settings"); if (old) old.replaceWith(studioSettings()); };
  async function save(body, done = "Saved") {
    try {
      setState(await api("/api/settings", body));
      toast(done);
      redraw();
    } catch (e) { msg.textContent = e.message; if ("studio_link" in body) on.checked = !on.checked; }
  }
  on.addEventListener("change", () => save({ studio_link: on.checked, studio_port: port.value }));
  const newCode = () => {
    if (confirm("Make a new link code? Station Studio can't send weeks until you enter the new code there.")) {
      save({ studio_new_code: true }, "New link code made");
    }
  };
  const last = l.last;
  return el("div", { id: "studio-settings", class: "form" },
    el("p", { class: "help" }, "Station Studio can send each week's playlist straight to this computer, with no exporting or copying by hand, and show what's on air. Station Server keeps each week in the station's folder of weeks, where it waits for the start of its week, as an exported week does. Station Studio can be on this computer or another one on the network."),
    el("label", { class: "check", style: "display:flex;gap:8px;align-items:center" }, on, "Let Station Studio send weeks to this computer"),
    el("div", { class: "grid" }, el("label", { class: "narrow" }, "Port", port)),
    el("div", { class: "actions" }, btn("Save port", "check", () => save({ studio_port: port.value }), "btn small")),
    msg,
    l.error ? el("div", { class: "errors" }, l.error) : null,
    l.running ? el("fieldset", {},
      el("legend", {}, "In Station Studio"),
      el("p", {}, "Open Settings › Station Server and enter this computer's address, ",
        l.addresses.length ? l.addresses.flatMap((a, i) => [i ? " or " : "", el("b", {}, a)]) : el("b", {}, `127.0.0.1:${l.port}`),
        l.addresses.length ? [" (with Station Studio on this computer, ", el("b", {}, `127.0.0.1:${l.port}`), ")"] : null,
        ", and the link code ", el("b", { class: "code" }, l.code),
        ". Then, on each station's page in Station Studio, choose the station here it sends to."),
      el("div", { class: "actions" }, btn("Make a new link code", "refresh", newCode, "btn small")),
      last ? el("p", { class: "help" }, `Last week received ${dayTime(last.at)}: week ${parseInt(last.week, 10)} for ${last.station}, ${last.tracks} tracks`,
        last.missing_count ? el("span", { class: "warn" }, ` (${last.missing_count} can't be found on this computer)`) : "") : null,
    ) : null,
    el("p", { class: "help" }, "The first time, Windows or macOS may ask whether Station Server may accept connections: allow it, on private networks. Only Station Studio with the code can send. For Station Studio outside this network, use a VPN such as Tailscale on both."),
  );
}

// Settings › Website: what's playing, published to a GitHub Pages site for
// the station's website and Station Player (feed.py).
// Settings › Internet: streaming from this computer (netcheck.py, upnp.py).
function internetSettings() {
  const n = S.state?.internet || {};
  const check = n.check;
  const here = n.stations || [];
  const router = n.router;
  const dd = n.duckdns || {};
  // Each part's messages show beside its buttons.
  const checkMsg = el("div", { class: "form-msg", role: "status" });
  const routerMsg = el("div", { class: "form-msg", role: "status" });
  const ddMsg = el("div", { class: "form-msg", role: "status" });
  const redraw = () => { const old = $("#internet-settings"); if (old) old.replaceWith(internetSettings()); };
  async function post(path, body, done, busyText, msg = checkMsg) {
    msg.className = "form-msg ok";
    msg.textContent = busyText || "";
    try {
      setState(await api(path, body));
      if (done) toast(done);
      redraw();
    } catch (e) { msg.className = "form-msg"; msg.textContent = e.message; }
  }
  const ddName = el("input", { type: "text", value: dd.name || "", placeholder: "rebirth", autocomplete: "off", spellcheck: "false" });
  const ddToken = el("input", { type: "password", value: "", autocomplete: "off",
    placeholder: dd.has_token ? "Kept (type a new one to change it)" : "the token from duckdns.org" });
  const outside = dd.host || check?.address;
  const lan = n.lan;
  const qrs = (host) => el("div", { class: "qr-row" }, here.map((s) => {
    const link = `http://${host}:${s.port}/`;
    return el("div", { class: "qr" },
      el("img", { src: `/api/qr.svg?text=${encodeURIComponent(link)}`, alt: `QR code for ${link}`, width: 140, height: 140 }),
      el("b", {}, s.name), el("code", { class: "code" }, link));
  }));
  const portState = (port) => {
    const to = router?.ports?.[String(port)];
    if (!router || !router.found) return null;
    return to ? el("span", { class: "ok" }, to === router.here ? "Forwarded to this computer" : `Forwarded to ${to}, not this computer`)
      : el("span", { class: "warn" }, "Not forwarded");
  };
  return el("div", { id: "internet-settings", class: "form" },
    el("p", { class: "help" }, "For stations streaming from this computer (Edit › Server › This computer): how many listeners this internet connection can take, and how listeners outside this network reach it."),
    here.length ? null : el("p", { class: "help" }, "No station streams from this computer yet: choose This computer in a station's Edit › Server."),
    el("fieldset", {}, el("legend", {}, "How many listeners"),
      el("p", { class: "help" }, "Checking sends test data to Cloudflare's free speed test for about 10 seconds, to measure how fast this connection uploads. Each listener takes the station's bitrate from that; some is left for everything else."),
      el("div", { class: "actions" }, btn(n.checking ? "Checking…" : "Check my internet", "refresh",
        () => post("/api/internet/check", {}, "Checked", "Checking: about 10 seconds…"), "btn small")),
      checkMsg,
      check ? el("p", {}, "Upload ", el("b", {}, `${check.upload_mbps} Mbps`),
        check.address ? [" · seen from outside as ", el("b", {}, check.address)] : " · its address outside couldn't be found",
        el("span", { class: "help" }, ` · checked ${dayTime(check.at)}`)) : null,
      here.length ? el("table", { class: "help-table" },
        el("tr", {}, el("th", {}, "Station"), el("th", {}, "Port"), el("th", {}, "Allowed"), el("th", {}, "Suggested"), el("th", {}, "")),
        here.map((s) => el("tr", {},
          el("td", {}, s.name), el("td", {}, String(s.port)), el("td", {}, String(s.max)),
          el("td", {}, s.suggested === undefined ? "–" : String(s.suggested)),
          el("td", {}, s.suggested !== undefined && s.suggested > 0 && s.suggested !== s.max
            ? btn(`Use ${s.suggested}`, "check", () => post(`/api/stations/${s.id}/listeners`, { max: s.suggested }, `${s.name}: up to ${s.suggested} listeners`), "btn small")
            : null)))) : null,
      here.length > 1 ? el("p", { class: "help" }, "The stations share the upload, in proportion to their bitrates.") : null),
    here.length ? el("fieldset", {}, el("legend", {}, "The router"),
      el("p", { class: "help" }, "Listeners outside this network reach this computer through the router, once it forwards each station's port here. Most routers let Station Server do that itself (UPnP)."),
      el("div", { class: "actions" }, btn("Look at the router", "refresh", () => post("/api/internet/router", { action: "look" }, null, "Asking the router…", routerMsg), "btn small")),
      routerMsg,
      router && !router.found ? el("div", { class: "errors" }, router.error) : null,
      router && router.found ? el("p", {}, "Router's address: ", el("b", {}, router.address || "unknown"), " · this computer: ", el("b", {}, router.here || "unknown")) : null,
      router && router.found && router.address && check?.address && router.address !== check.address
        ? el("div", { class: "errors" }, `The router's address (${router.address}) isn't the one the internet sees (${check.address}): the internet provider shares one address between several customers, so a forwarded port won't reach here from outside. Ask the provider for a public IP address (often free, or a small charge), or send to a hosted server instead (Help › Streaming).`)
        : null,
      router && router.found ? here.map((s) => el("div", { class: "form-row" },
        el("b", {}, `${s.name}, port ${s.port}:`), portState(s.port),
        router.ports?.[String(s.port)]
          ? btn("Close the port", "stop", () => post("/api/internet/router", { action: "close", port: s.port }, `Port ${s.port} closed`, "", routerMsg), "btn small")
          : btn(`Open port ${s.port}`, "check", () => post("/api/internet/router", { action: "open", port: s.port }, `Port ${s.port} forwarded here`, "", routerMsg), "btn small"))) : null,
      el("p", { class: "help" }, "If the router won't, open its settings (often http://192.168.1.1 or http://192.168.0.1) and forward TCP ", here.map((s) => s.port).join(" and "), " to this computer. Give this computer a fixed address there first (a DHCP reservation), so the forward keeps pointing at it.")) : null,
    here.length ? el("fieldset", {}, el("legend", {}, "An address that stays the same"),
      el("p", { class: "help" }, "A home connection's address can change now and then, which breaks listeners' links. DuckDNS (free) gives it a name, like rebirth.duckdns.org, and Station Server keeps the name pointing at it."),
      el("ol", { class: "help steps" },
        el("li", {}, "Sign in at duckdns.org (with Google, GitHub or similar) and add a name."),
        el("li", {}, "Enter the name and the token shown at the top of that page here, and Save.")),
      el("div", { class: "grid" }, el("label", {}, "DuckDNS name", ddName), el("label", {}, "Token", ddToken)),
      el("div", { class: "actions" },
        btn("Save", "check", () => post("/api/settings", { duckdns_name: ddName.value, duckdns_token: ddToken.value }, "Saved", "", ddMsg), "btn small"),
        dd.name && dd.has_token ? btn("Update now", "refresh", () => post("/api/internet/duckdns", {}, null, "", ddMsg), "btn small") : null),
      ddMsg,
      dd.last ? el("p", { class: dd.last.ok ? "help" : "errors" }, dd.last.ok ? `${dd.host} updated ${dayTime(new Date(dd.last.at * 1000).toISOString())}` : dd.last.error) : null) : null,
    here.length && (outside || lan) ? el("fieldset", {}, el("legend", {}, "Try it from a phone"),
      el("p", { class: "help" }, "A station has two addresses, and which one plays depends on where the phone is."),
      el("div", { class: "phone-tests" }, outside ? el("div", { class: "phone-test" },
        el("h4", {}, "Away from home, like a listener"),
        el("p", { class: "help" }, "Turn Wi-Fi off on the phone so it uses mobile data, then scan the code. This is the address to give listeners."),
        qrs(outside)) : null,
      lan ? el("div", { class: "phone-test" },
        el("h4", {}, "At home, on this computer’s Wi-Fi"),
        el("p", { class: "help" }, "Leave Wi-Fi on and scan this code instead. ",
          outside ? "The away-from-home address often won't play on your own Wi-Fi: most home routers don't let a phone inside the house reach the house's own internet address. That's normal, and listeners elsewhere aren't affected." : "This only works on this network; listeners on the internet need the router set up first."),
        qrs(lan)) : null)) : null,
  );
}

function websiteSettings() {
  const f = S.state?.feed || {};
  const msg = el("div", { class: "form-msg", role: "status" });
  const on = el("input", { type: "checkbox" });
  on.checked = !!f.enabled;
  const repo = el("input", { type: "text", value: f.repo || "", placeholder: "raby/rebirth-now", autocomplete: "off", spellcheck: "false" });
  const token = el("input", { type: "password", value: "", autocomplete: "off",
    placeholder: f.has_token ? "Kept (type a new one to change it)" : "github_pat_…" });
  const redraw = () => { const old = $("#website-settings"); if (old) old.replaceWith(websiteSettings()); };
  async function post(path, body, done) {
    try {
      setState(await api(path, body));
      toast(done);
      redraw();
    } catch (e) { msg.textContent = e.message; if ("feed" in body) on.checked = !on.checked; }
  }
  const fields = () => ({ feed_repo: repo.value, feed_token: token.value });
  on.addEventListener("change", () => post("/api/settings", { ...fields(), feed: on.checked },
    on.checked ? "Publishing to the website" : "Stopped publishing"));
  const copy = async (text) => {
    try { await navigator.clipboard.writeText(text); toast("Copied"); } catch { toast(text); }
  };
  const last = f.last;
  return el("div", { id: "website-settings", class: "form" },
    el("p", { class: "help" }, "Shows what each station is playing, what's coming up and what's just played, on the station's website and in Station Player. Station Server publishes it to a small website of its own on GitHub Pages (free), which your website shows in an embedded box. It's published about once an hour, and straight away when something changes (a live show, a skip, going off air), and works out the song on now from the times."),
    el("fieldset", {},
      el("legend", {}, "Setting it up"),
      el("ol", { class: "help steps" },
        el("li", {}, "On GitHub, make a new public repository, such as rebirth-now, ticking Add a README."),
        el("li", {}, "In its Settings › Pages, choose Deploy from a branch, main, / (root), and Save."),
        el("li", {}, "Make a fine-grained token (GitHub › Settings › Developer settings › Fine-grained tokens) for that repository only, with Contents: Read and write. Give it a long expiry, or none."),
        el("li", {}, "Enter the repository and the token below, and turn publishing on."))),
    el("div", { class: "grid" },
      el("label", {}, "GitHub repository", repo),
      el("label", {}, "Token", token)),
    el("label", { class: "check", style: "display:flex;gap:8px;align-items:center" }, on, "Publish what's playing to the website"),
    el("div", { class: "actions" },
      btn("Save", "check", () => post("/api/settings", fields(), "Saved"), "btn small"),
      f.enabled ? btn("Publish now", "refresh", () => post("/api/feed/publish", {}, "Publishing"), "btn small") : null),
    msg,
    f.error ? el("div", { class: "errors" }, f.error) : null,
    f.enabled && f.url ? el("fieldset", {},
      el("legend", {}, "On your website"),
      el("p", {}, "The page with every station: ", el("a", { href: f.url, target: "_blank", rel: "noopener" }, f.url),
        last ? el("span", { class: "help" }, ` · last published ${dayTime(last.at)}`) : null),
      el("p", { class: "help" }, "On Wix: Add › Embed code › Embed a site, and give it a station's widget address below. Make the box about 340 wide and 520 tall. Add &theme=dark for a dark box, or &next=3&recent=3 for shorter lists."),
      (f.stations || []).flatMap((s) => {
        const url = `${f.url}widget.html?station=${s.slug}`;
        const feed = `${f.url}${s.slug}.json`;
        return [
          el("div", { class: "form-row" }, el("b", {}, s.name), el("code", { class: "code" }, url),
            btn("Copy", "copy", () => copy(url), "btn small")),
          el("div", { class: "form-row help" }, "For Station Player's What's on box:",
            el("code", { class: "code" }, feed), btn("Copy", "copy", () => copy(feed), "btn small")),
        ];
      })) : null,
  );
}

// Help › What's new: the releases, from Station Server's changelog.
async function loadWhatsNew() {
  S.whatsnew = null;  // asked for: don't ask again while it's on its way
  try {
    S.whatsnew = (await api("/api/whatsnew")).releases || [];
  } catch {
    S.whatsnew = [];
  }
  if (S.view.type === "help") render();
}

async function copyDiagnostics() {
  try {
    const res = await fetch("/api/diagnostics", { cache: "no-store" });
    const text = await res.text();
    try {
      await navigator.clipboard.writeText(text);
      toast("Copied. Paste it into your message.");
    } catch {
      S.diagnostics = text;  // no clipboard here: show it to copy by hand
      render();
    }
  } catch {
    toast("Couldn't reach Station Server");
  }
}

