// ---------- views ---------------------------------------------------------------

const STATE_WORDS = { off: "Off air", starting: "Going on air…", on: "On air", waiting: "Trying again…", stopping: "Going off air…", error: "Problem" };

function go(view) {
  S.view = view;
  S.editing = null;
  render();
  $("#main").focus({ preventScroll: true });
}

function render() {
  renderNav();
  const errors = [];
  if (S.state?.ffmpeg_error) errors.push(`ffmpeg: ${S.state.ffmpeg_error}`);
  for (const w of S.state?.warnings || []) errors.push(w);
  $("#errors").hidden = !errors.length;
  $("#errors").replaceChildren(...errors.map((e) => el("div", {}, e)));
  const view = $("#view");
  const t = S.view.type;
  if (t === "new" || t === "edit") return renderForm(view);  // the form keeps its own state
  view.dataset.form = "";
  if (t === "log") return view.replaceChildren(renderLog());
  if (t === "settings" && !remoteView()) return view.replaceChildren(renderSettings());
  if (t === "help") return view.replaceChildren(renderHelp());
  if (!S.state) return;
  let st = S.view.id && stationById(S.view.id);
  if (!st && S.state.stations.length) {
    st = S.state.stations[0];
    S.view = { type: "station", id: st.station.id };
    renderNav();
  }
  view.replaceChildren(st ? renderStation(st) : renderWelcome());
}

function renderWelcome() {
  return el("div", { class: "empty-state" },
    el("div", { class: "glyph big" }, icon("tower")),
    el("h2", {}, "Put a station on air"),
    el("p", {}, "Station Server plays your station-studio playlists straight to a SHOUTcast or Icecast server, with song titles. No cable, no iTunes, no Winamp."),
    btn("Add a station", "plus", () => go({ type: "new" }), "btn primary big"),
  );
}

function renderStation(s) {
  const st = s.station;
  const on = s.state === "on";
  const busy = s.state === "starting" || s.state === "stopping" || s.state === "waiting";
  const rehearsing = s.rehearsal && (on || busy);
  const head = el("div", { class: "view-head" },
    st.logo ? el("img", { class: "station-logo", alt: "", src: `/api/stations/${st.id}/logo?v=${st.logo}` }) : null,
    el("div", {},
      el("div", { class: `status-pill ${s.state}${rehearsing ? " rehearsal" : ""}` }, el("span", { class: "dot" }),
        rehearsing ? (on ? "Rehearsal" : `Rehearsal: ${STATE_WORDS[s.state]}`) : STATE_WORDS[s.state]),
      el("h1", {}, st.name),
      el("div", { class: "meta" }, (rehearsing ? `Test stream: ${serverLabel(st.test_server)}` : serverLabel(st.server)) || "No server set"),
    ),
    el("div", { class: "spacer" }),
    rehearsing ? btn("Go live", "play", () => goLive(st), "btn primary") : null,
    on || busy
      ? btn(rehearsing ? "Stop rehearsal" : "Take off air", "stop", () => setOnAir(st.id, false), "btn")
      : btn("Go on air", "play", () => setOnAir(st.id, true), "btn primary"),
    !on && !busy && st.test_server ? btn("Rehearse", "radio", () => setOnAir(st.id, true, true), "btn") : null,
    on && s.live ? btn("End live show", "stop", () => endLive(st.id, s.live), "btn") : null,
    on && !s.live ? btn("Skip", "next", () => post(`/api/stations/${st.id}/skip`, "Skipped")) : null,
    on ? btn(S.listening === st.id ? "Stop listening" : "Listen", S.listening === st.id ? "stop" : "headphones",
      () => listen(S.listening === st.id ? null : st.id), S.listening === st.id ? "btn primary" : "btn") : null,
    remoteView() ? null : btn("Ready check", "check", () => readyCheck(st.id), "btn ghost"),
    remoteView() ? null : btn("Edit", "edit", () => go({ type: "edit", id: st.id }), "btn ghost"),
  );
  const parts = [head];
  const rc = S.checks[st.id];
  if (rc) parts.push(renderChecks(st.id, rc));
  if (s.state === "waiting") {
    parts.push(el("div", { class: "errors" }, `Can't go on air: ${s.error}. `,
      s.retry_in != null ? `Trying again in ${s.retry_in} s.` : "Trying again…",
      el("span", { class: "help" }, " It keeps trying until it's on air or you take it off air.")));
  } else if (s.error) parts.push(el("div", { class: "errors" }, s.error));
  if (s.on_fallback) parts.push(el("div", { class: "errors" }, "None of the playlist's tracks can be read, so the station is playing the fallback. Check the music folders in Edit › Station; the playlist is tried again after the fallback."));
  else if (s.stuck) parts.push(el("div", { class: "errors" }, "None of the playlist's tracks can be read, so the station is sending silence. Check the music folders in Edit › Station, or set a fallback there."));

  if (on && s.live_input && s.live_input.error) parts.push(el("div", { class: "errors" }, s.live_input.error));
  if (on && s.live) {
    const l = s.live;
    parts.push(el("div", { class: "panel now live" },
      el("div", { class: "glyph big" }, icon("mic")),
      el("div", { class: "show-kicker" }, `Live${l.presenter ? `: ${l.presenter}` : ""}`),
      el("div", { class: "title" }, l.title || "A presenter is live"),
      el("div", { class: "artist" }, `On air since ${hhmm(l.since)}, from ${l.address}. The music comes back where the week's clock says when they finish.`),
      l.recording ? el("div", { class: "artist" }, `Recording to ${l.recording}`) : null,
    ));
  } else if (on && s.now) {
    const n = s.now;
    parts.push(el("div", { class: "panel now" },
      el("div", { class: "glyph big" }, icon("radio")),
      n.show ? el("div", { class: "show-kicker" }, `Show: ${n.show}`) : null,
      n.jingle ? el("div", { class: "show-kicker" }, "Jingle") : null,
      el("div", { class: "title" }, n.jingle || n.title),
      el("div", { class: "artist" }, n.jingle ? `After ${n.title}` : [n.artist, n.album].filter(Boolean).join(" · ") || " "),
      n.jingle ? null : el("div", { class: "meter" },
        el("span", { id: "now-elapsed" }, clock(n.elapsed)),
        el("div", { class: "bar" }, el("div", { id: "now-bar", style: `width:${Math.min(100, 100 * n.elapsed / (n.seconds || 1))}%` })),
        el("span", {}, clock(n.seconds)),
      ),
    ));
  }

  const facts = [];
  if (on) {
    facts.push(el("span", { class: s.connected ? "ok" : "warn" },
      s.serving ? `Streaming from ${s.server}`
        : s.connected ? `Connected to ${s.server}` : `Reconnecting to ${s.server}…`));
    if (s.also) facts.push(el("span", { class: s.also.connected ? "ok" : "warn" },
      s.also.connected ? `Also sending to ${s.also.server}`
        : `Trying to reach ${s.also.server}${s.also.problem ? ` (${s.also.problem})` : ""}…`));
    if (s.changed) facts.push(el("span", { class: "warn" }, "New server settings apply when it next goes on air: ",
      el("a", { href: "#", class: "inline-link", onclick: async (e) => {
        e.preventDefault();
        if (confirm("Switch over now? The station goes off air for a moment and comes back on with the new server settings.")) {
          try { setState(await api(`/api/stations/${st.id}/restart`, {})); } catch (err) { toast(err.message); }
        }
      } }, "switch over now")));
    if (s.audience) facts.push(el("span", { title: `Most at once: ${s.audience.peak}` },
      el("b", {}, `${s.audience.listeners}`), s.audience.max ? ` of ${s.audience.max}` : "",
      s.audience.listeners === 1 ? " listener" : " listeners"));
    if (s.now && s.now.gain_db && !s.live) facts.push(el("span", {}, "Levelled ", el("b", {}, `${s.now.gain_db > 0 ? "+" : ""}${s.now.gain_db} dB`),
      s.now.levelled_by === "measured" ? " (measured)" : ""));
    if (s.measuring) facts.push(el("span", {}, `Measuring tracks: ${s.measuring} to go`));
  }
  if (s.playlist) {
    facts.push(el("span", {}, "Playlist ", el("b", {}, s.playlist.name)));
    facts.push(el("span", {}, `${s.playlist.tracks} tracks · ${s.playlist.hours} hours`));
    if (s.playlist.next) facts.push(el("span", { class: "ok" }, "Next: ", el("b", {}, s.playlist.next.name), " after this track"));
  }
  if (s.next_week && !(s.playlist && s.playlist.next) && !(s.source && s.source.weeks)) {
    facts.push(el("span", {}, "Next week ", el("b", {}, s.next_week.name), ` from ${dayTime(s.next_week.at)}`));
  }
  facts.push(el("span", {}, st.start_mode === "clock"
    ? `Week starts ${DAYS[st.week_start.day]} ${st.week_start.time}` : "Starts from track 1"));
  facts.push(el("span", {}, `MP3 ${st.bitrate} kbps`));
  if (st.crossfade) facts.push(el("span", {}, `Crossfade ${st.crossfade} s`));
  if (st.jingles) facts.push(el("span", {}, `A jingle every ${st.jingle_every} songs`));
  if (on && s.live_input && s.live_input.listening && !s.live) facts.push(el("span", {}, "Presenters can go live on port ", el("b", {}, `${s.live_input.port}`)));
  const source = sourceFacts(s.source);
  if (source) parts.push(source);
  parts.push(el("div", { class: "facts" }, facts));
  if (s.shows && s.shows.length) {
    parts.push(el("div", { class: "facts" }, el("span", {}, "Shows"),
      s.shows.map((sh) => el("span", { class: "show-chip" }, el("b", {}, sh.label), ` ${sh.name}`,
        sh.seconds ? ` (${clock(sh.seconds)})` : el("span", { class: "warn" }, " (can't be found)")))));
  }

  if (s.playlist && s.playlist.missing_count) {
    parts.push(el("details", { class: "missing", open: S.missingOpen, ontoggle: (e) => { S.missingOpen = e.target.open; } },
      el("summary", {}, s.playlist.missing_count === 1 ? "1 track can't be found and is left out" : `${s.playlist.missing_count} tracks can't be found and are left out`),
      el("ul", {}, s.playlist.missing.map((m) => el("li", {}, `${m.artist ? m.artist + " – " : ""}${m.title}`,
        el("span", { class: "help" }, `  ${m.location}`)))),
    ));
  }

  if (on && s.order.length && !s.live) {
    parts.push(el("h2", { class: "section" }, "Running order"));
    parts.push(el("table", { class: "tracks" },
      el("thead", {}, el("tr", {}, el("th", { class: "time" }, "Time"), el("th", { class: "title" }, "Title"),
        el("th", {}, "Artist"), el("th", { class: "dur" }, "Length"))),
      el("tbody", {}, s.order.map((r, i) => el("tr", { class: [i === 0 ? "playing" : "", r.show ? "show" : ""].join(" ").trim() || null },
        el("td", { class: "time" }, hhmm(r.at)),
        el("td", { class: "title" }, r.show || r.title, r.from ? el("span", { class: "help" }, ` from ${clock(r.from)}`) : null),
        el("td", { class: "artist" }, r.show ? "Show" : (r.artist || "")),
        el("td", { class: "dur", title: r.cut ? "Cut short for the show" : null }, clock(r.seconds), r.cut ? " ✂" : ""),
      ))),
    ));
  } else if (!on && !busy && !s.error) {
    parts.push(el("p", { class: "help" }, st.playlist && st.server
      ? "Off air. Go on air to start the playlist; the running order shows here."
      : "Set the station's playlist and server in Edit, then go on air."));
  }
  return el("div", {}, parts);
}

// Between polls the progress bar moves on by itself.
function tick() {
  if (S.view.type !== "station" || !S.state) return;
  const s = stationById(S.view.id);
  if (!s || !s.now) return;
  const elapsed = s.now.elapsed + (performance.now() - S.stateAt) / 1000;
  const e = $("#now-elapsed"), b = $("#now-bar");
  if (e) e.textContent = clock(Math.min(elapsed, s.now.seconds));
  if (b) b.style.width = `${Math.min(100, 100 * elapsed / (s.now.seconds || 1))}%`;
}

async function endLive(id, live) {
  if (!confirm(`Take ${live.presenter || "the presenter"} off air? The music comes back, and their encoder can't reconnect for two minutes.`)) return;
  await post(`/api/stations/${id}/endlive`, "Live show ended");
}

async function setOnAir(id, on, rehearse = false) {
  try {
    setState(await api(`/api/stations/${id}/on`, { on, rehearse }));
    render();
  } catch (e) { toast(e.message); }
}

async function goLive(st) {
  const here = parseServer(st.server).kind === "serve";
  if (!confirm(here
    ? `Go live from this computer, port ${parseServer(st.server).port}?\n\nIf the SHOUTcast DNAS or Icecast runs on this computer on that port, stop it first. Listeners reconnect to Station Server instead.`
    : `Go live on ${st.server}?\n\nStop Winamp's SHOUTcast plugin first (and iTunes): the server takes one source at a time. Listeners hear a short gap while the station switches over.`)) return;
  setOnAir(st.id, true, false);
}

// Ready check: everything the station needs to run by itself, in one go.
async function readyCheck(id) {
  S.checks[id] = { busy: true, checks: S.checks[id]?.checks || [] };
  render();
  try {
    const r = await api(`/api/stations/${id}/check`, {});
    S.checks[id] = { busy: false, at: new Date(), checks: r.checks };
  } catch (e) {
    S.checks[id] = { busy: false, at: new Date(), checks: [{ name: "Ready check", status: "fail", detail: e.message }] };
  }
  render();
}

function renderChecks(id, rc) {
  const marks = { ok: "✓", warn: "!", fail: "✕" };
  const fails = rc.checks.filter((c) => c.status === "fail").length;
  const warns = rc.checks.filter((c) => c.status === "warn").length;
  const summary = rc.busy ? "Checking…" : fails ? `${fails} thing${fails > 1 ? "s" : ""} to fix before going live`
    : warns ? "Ready to go live, with notes" : "Ready to go live";
  return el("div", { class: "panel checks" },
    el("div", { class: "checks-head" }, el("b", {}, summary),
      rc.at && !rc.busy ? el("span", { class: "help" }, ` · checked ${rc.at.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}`) : null,
      el("div", { class: "spacer" }),
      btn("Close", null, () => { delete S.checks[id]; render(); }, "btn small ghost")),
    el("ul", {}, rc.checks.map((c) => el("li", { class: c.status },
      el("span", { class: "mark", "aria-label": c.status }, marks[c.status]), el("b", {}, c.name), " ", c.detail))));
}

// A server test, step by step (servercheck.py), in the Ready check's style.
function diagnosisList(r) {
  const marks = { ok: "✓", warn: "!", fail: "✕" };
  const fail = r.steps.find((c) => c.status === "fail");
  return el("div", { class: "checks diagnosis", role: "status" },
    el("b", {}, fail ? `Not working yet: ${fail.name.toLowerCase()}` : r.steps.some((c) => c.status === "warn") ? "Works, with notes" : "Works: Station Server can go on air there"),
    el("ul", {}, r.steps.map((c) => el("li", { class: c.status },
      el("span", { class: "mark", "aria-label": c.status }, marks[c.status]), el("b", {}, c.name), " ", c.detail))));
}

async function post(path, message) {
  try {
    setState(await api(path, {}));
    if (message) toast(message);
    render();
  } catch (e) { toast(e.message); }
}

// Listen: the broadcast as it goes to the server (about two seconds ahead
// of what listeners hear). One <audio> outside the view, which redraws.
function listen(id) {
  let audio = $("#listen-audio");
  if (!audio) {
    audio = el("audio", { id: "listen-audio", preload: "none" });
    audio.addEventListener("error", () => {
      if (!S.listening) return;
      S.listening = null;
      toast("Listening stopped: the station went off air or Station Server can't be reached");
      render();
    });
    document.body.append(audio);
  }
  S.listening = id;
  if (id) {
    audio.src = `/api/stations/${id}/listen.mp3?at=${Date.now()}`;
    audio.play().catch((e) => { S.listening = null; toast(`Can't play it here: ${e.message}`); render(); });
  } else {
    audio.pause();
    audio.removeAttribute("src");
    audio.load();
  }
  render();
}

// A station listened to that goes off air stops being listened to.
function checkListening() {
  if (!S.listening) return;
  const s = stationById(S.listening);
  if (!s || s.state !== "on") listen(null);
}

