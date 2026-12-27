// ---------- the station form ------------------------------------------------------

function formValues(st) {
  const srv = parseServer(st?.server);
  return {
    name: st?.name || "",
    genre: st?.genre || "",
    url: st?.url || "",
    public: !!st?.public,
    playlist: st?.playlist || "",
    music_folders: (st?.music_folders || []).join("\n"),
    remaps: (st?.remaps || []).map((r) => `${r.from} = ${r.to}`).join("\n"),
    ...srv,
    password: "",
    has_password: !!st?.has_password,
    ...testStreamValues(st?.test_server),
    test_password: "",
    has_test_password: !!st?.has_test_password,
    ...alsoValues(st?.also_server),
    also_password: "",
    has_also_password: !!st?.has_also_password,
    bitrate: String(st?.bitrate || 128),
    level: st ? !!st.level : true,
    start_mode: st?.start_mode || "clock",
    day: String(st?.week_start?.day ?? 0),
    time: st?.week_start?.time || "00:00",
    shows: (st?.shows || []).map((sh) => ({ ...sh, days: [...sh.days] })),
    fallback: st?.fallback || "",
    crossfade: String(st?.crossfade || 0),
    jingles: st?.jingles || "",
    jingle_every: String(st?.jingle_every || 4),
    live: !!st?.live,
    live_port: String(st?.live_port || 8010),
    live_password: "",
    has_live_password: !!st?.has_live_password,
    presenters: (st?.presenters || []).map((p) => ({ id: p.id, name: p.name, password: "", has_password: !!p.has_password })),
    record_live: st ? st.record_live !== false : true,
    live_level: st ? st.live_level !== false : true,
  };
}

function formPayload(v) {
  return {
    name: v.name, genre: v.genre, url: v.url, public: v.public,
    playlist: v.playlist,
    music_folders: v.music_folders.split("\n").map((x) => x.trim()).filter(Boolean),
    remaps: v.remaps.split("\n").map((line) => {
      const i = line.lastIndexOf("=");
      return i > 0 ? { from: line.slice(0, i).trim(), to: line.slice(i + 1).trim() } : null;
    }).filter((r) => r && r.from && r.to),
    server: buildServer(v),
    password: v.password,
    test_server: buildTestServer(v),
    test_password: v.test_password,
    also_server: buildAlso(v),
    also_password: v.also_password,
    bitrate: Number(v.bitrate),
    level: v.level,
    start_mode: v.start_mode,
    week_start: { day: Number(v.day), time: v.time },
    shows: v.shows,
    fallback: v.fallback,
    crossfade: Number(v.crossfade),
    jingles: v.jingles,
    jingle_every: Number(v.jingle_every),
    live: v.live,
    live_port: Number(v.live_port),
    live_password: v.live_password,
    presenters: v.presenters.map((p) => ({ id: p.id, name: p.name, password: p.password })),
    record_live: v.record_live,
    live_level: v.live_level,
  };
}

// The test stream: the same kind of server as the live one, usually the
// same address with a spare port or stream number.
function testStreamValues(url) {
  if (!url) return { t_host: "", t_port: "", t_sid: "", t_mount: "" };
  const t = parseServer(url);
  return { t_host: t.host, t_port: t.port, t_sid: t.sid === "1" ? "" : t.sid, t_mount: t.kind === "icecast" ? t.mount : "" };
}

function buildTestServer(v) {
  if (!v.t_host && !v.t_port && !v.t_sid && !v.t_mount) return "";
  return buildServer({ ...v, host: v.t_host || v.host, port: v.t_port || v.port, sid: v.t_sid || "1", mount: v.t_mount || v.mount });
}

const STATION_TABS = [
  ["station", "Station", "tower"],
  ["server", "Server", "radio"],
  ["playback", "Playback", "headphones"],
  ["shows", "Shows", "clock"],
  ["live", "Live shows", "mic"],
];

function renderForm(view) {
  const editing = S.view.type === "edit";
  const s = editing ? stationById(S.view.id) : null;
  if (editing && !s) return go({ type: "station", id: null });
  if (!S.editing) S.editing = formValues(s?.station);
  const v = S.editing;
  if (view.dataset.form === `${S.view.type}:${S.view.id || ""}`) return;  // already showing: keep what's typed
  view.dataset.form = `${S.view.type}:${S.view.id || ""}`;

  const bind = (key, input) => {
    input.addEventListener("input", () => {
      v[key] = input.type === "checkbox" ? input.checked : input.value;
      if (key === "kind") redraw();
    });
    return input;
  };
  const text = (key, label, attrs = {}) => el("label", { class: attrs.narrow ? "narrow" : null }, label,
    bind(key, el("input", { type: attrs.type || "text", value: v[key], placeholder: attrs.placeholder || null, autocomplete: "off" })));
  const check = (key, label) => {
    const input = bind(key, el("input", { type: "checkbox" }));
    input.checked = !!v[key];
    return el("label", { class: "check" }, input, label);
  };
  const select = (key, label, options, narrow) => {
    const s = bind(key, el("select", {}, options.map(([val, words]) => el("option", { value: val }, words))));
    s.value = v[key];
    return el("label", { class: narrow ? "narrow" : null }, label, s);
  };
  const radio = (key, val, label) => {
    const input = el("input", { type: "radio", name: key, value: val });
    input.checked = v[key] === val;
    input.addEventListener("change", () => { v[key] = val; });
    return el("label", {}, input, label);
  };
  const playlistMsg = el("div", { class: "form-msg", role: "status" });
  const serverMsg = el("div", { class: "form-msg", role: "status" });
  const testMsg = el("div", { class: "form-msg", role: "status" });
  const alsoMsg = el("div", { class: "form-msg", role: "status" });
  const formMsg = el("div", { class: "form-msg", id: "form-msg", role: "status" });
  const logoMsg = el("div", { class: "form-msg", role: "status" });
  // The station's logo: kept straight away, not with Save.
  function logoBox() {
    const box = el("fieldset", {}, el("legend", {}, "Logo"));
    if (!editing) {
      box.append(el("p", { class: "help" }, "Save the station first, then give it a logo here."));
      return box;
    }
    const img = el("img", { class: "station-logo", alt: "" });
    const show = (name) => {
      img.hidden = !name;
      if (name) img.src = `/api/stations/${s.station.id}/logo?v=${name}`;
      none.hidden = !name;
    };
    const set = async (image, done) => {
      logoMsg.className = "form-msg ok";
      try {
        const r = await api(`/api/stations/${s.station.id}/logo`, { image });
        setState(r);
        show(stationById(s.station.id)?.station.logo);
        logoMsg.textContent = done;
      } catch (e) { logoMsg.className = "form-msg"; logoMsg.textContent = e.message; }
    };
    const file = el("input", { type: "file", accept: "image/png,image/jpeg,image/gif,image/webp", hidden: true });
    file.addEventListener("change", () => {
      const f = file.files[0];
      file.value = "";
      if (!f) return;
      if (f.size > 256 * 1024) { logoMsg.className = "form-msg"; logoMsg.textContent = "That picture is too big (the limit is 256 KB)"; return; }
      const reader = new FileReader();
      reader.onload = () => set(String(reader.result).split(",", 2)[1], "Logo saved.");
      reader.readAsDataURL(f);
    });
    const none = btn("No logo", "trash", () => set(null, "Logo removed."), "btn small ghost");
    box.append(
      el("div", { class: "actions logo-row" }, img, btn("Choose picture…", "file", () => file.click(), "btn small"), none, file),
      el("p", { class: "help" }, "A square PNG or JPG, up to 256 KB. Listeners see it on the stream's own page, on your website's now/next page (Settings › Website), and in Station Player, which picks it up from either."),
      logoMsg);
    show(s.station.logo);
    return box;
  }
  const fallbackMsg = el("div", { class: "form-msg", role: "status" });
  const jinglesMsg = el("div", { class: "form-msg", role: "status" });

  async function pick(kind, into = (path) => { v.playlist = path; }, msg = playlistMsg) {
    try {
      const r = await api("/api/pick", { kind });
      if (r.path) { into(r.path); redraw(); }
    } catch (e) { msg.className = "form-msg"; msg.textContent = e.message; }
  }
  const showsMsg = el("div", { class: "form-msg", role: "status" });
  function presenterRow(p, i) {
    const field = (label, input, cls) => el("label", { class: cls || null }, label, input);
    const name = el("input", { type: "text", value: p.name || "", placeholder: "DJ Rob", autocomplete: "off" });
    name.addEventListener("input", () => { p.name = name.value; });
    const password = el("input", { type: "password", value: p.password || "", placeholder: p.has_password ? "unchanged" : "", autocomplete: "new-password" });
    password.addEventListener("input", () => { p.password = password.value; });
    return el("div", { class: "grid" }, field("Presenter", name), field("Their password", password),
      el("div", { class: "actions", style: "align-self:end" },
        btn("Remove", "trash", () => { v.presenters.splice(i, 1); redraw(); }, "btn small ghost")));
  }
  function showRow(sh, i) {
    const field = (label, input, cls) => el("label", { class: cls || null }, label, input);
    const name = el("input", { type: "text", value: sh.name || "", placeholder: "Saturday Night Mix", autocomplete: "off" });
    name.addEventListener("input", () => { sh.name = name.value; });
    const time = el("input", { type: "time", value: sh.time || "20:00" });
    time.addEventListener("input", () => { sh.time = time.value; });
    const source = el("input", { type: "text", value: sh.source || "", placeholder: "~/Music/Shows/Saturday Night Mix.mp3", autocomplete: "off" });
    source.addEventListener("input", () => { sh.source = source.value; });
    const when = el("select", {}, el("option", { value: "1" }, "Exactly on time (cuts the song playing)"),
      el("option", { value: "0" }, "After the song playing ends"));
    when.value = sh.on_time === false ? "0" : "1";
    when.addEventListener("change", () => { sh.on_time = when.value === "1"; });
    const days = DAYS.map((d, n) => {
      const box = el("input", { type: "checkbox" });
      box.checked = sh.days.includes(n);
      box.addEventListener("change", () => {
        sh.days = box.checked ? [...new Set([...sh.days, n])].sort() : sh.days.filter((x) => x !== n);
      });
      return el("label", { class: "check day" }, box, d.slice(0, 3));
    });
    return el("div", { class: "show-edit" },
      el("div", { class: "grid" }, field("Show", name), field("Time", time, "narrow"), field("Starts", when)),
      el("div", { class: "days" }, days),
      el("div", { class: "grid" }, field("Recording, playlist or folder of recordings", source)),
      el("div", { class: "actions" },
        btn("Choose file…", "file", () => pick("file", (p) => { sh.source = p; }, showsMsg), "btn small"),
        btn("Choose folder…", "folder", () => pick("folder", (p) => { sh.source = p; }, showsMsg), "btn small"),
        el("div", { class: "spacer" }),
        btn("Remove", "trash", () => { v.shows.splice(i, 1); redraw(); }, "btn small ghost")),
    );
  }
  async function checkPlaylist() {
    playlistMsg.className = "form-msg ok";
    playlistMsg.textContent = "Reading the playlist…";
    try {
      const r = await api("/api/check/playlist", formPayload(v));
      playlistMsg.textContent = `${r.name}: ${r.tracks} tracks, ${r.hours} hours` +
        (r.missing_count ? `, ${r.missing_count} not found` : ", all found") + ` (${r.file})`;
      if (r.missing_count) playlistMsg.className = "form-msg";
    } catch (e) { playlistMsg.className = "form-msg"; playlistMsg.textContent = e.message; }
  }
  async function checkServer(test) {
    const msg = test ? testMsg : serverMsg;
    msg.className = "form-msg ok";
    msg.textContent = "Connecting…";
    const addr = test ? buildTestServer(v) : buildServer(v);
    if (addr && !addr.startsWith("serve:")) {
      try {
        const r = await api("/api/check/diagnose", { server: addr, password: test ? v.test_password || v.password : v.password, id: s?.station.id, test });
        msg.className = "form-msg";
        msg.replaceChildren(diagnosisList(r));
      } catch (e) { msg.className = "form-msg"; msg.textContent = e.message; }
      return;
    }
    try {
      const r = await api("/api/check/server", { ...formPayload(v), id: s?.station.id, test });
      msg.textContent = (test ? buildTestServer(v) : buildServer(v)).startsWith("serve:")
        ? (r.on_air ? `Streaming from ${r.server} now.` : `Port ${test ? v.t_port || v.port : v.port} is free on this computer: listeners can connect once it's on air.`)
        : r.on_air
          ? `This station is on air to ${r.server} now, so the connection works.`
          : `Connected to ${r.server}: the server accepted the password.`;
    } catch (e) { msg.className = "form-msg"; msg.textContent = e.message; }
  }
  async function checkAlso() {
    alsoMsg.className = "form-msg ok";
    const addr = buildAlso(v);
    if (!addr) { alsoMsg.className = "form-msg"; alsoMsg.textContent = "Enter the second server's address"; return; }
    alsoMsg.textContent = "Connecting…";
    try {
      const r = await api("/api/check/diagnose", { server: addr, password: v.also_password, id: s?.station.id, also: true });
      alsoMsg.className = "form-msg";
      alsoMsg.replaceChildren(diagnosisList(r));
    } catch (e) { alsoMsg.className = "form-msg"; alsoMsg.textContent = e.message; }
  }
  async function save() {
    try {
      const payload = formPayload(v);
      const r = await api(editing ? `/api/stations/${s.station.id}` : "/api/stations", payload);
      setState(r);
      const id = editing ? s.station.id : r.id;
      const runner = stationById(id);
      go({ type: "station", id });
      if (runner && runner.changed) {
        if (confirm("Switch over now? The station goes off air for a moment and comes back on with the new server settings.")) {
          setState(await api(`/api/stations/${id}/restart`, {}));
          toast("Switching over…");
        } else toast("Saved. The new server settings apply the next time it goes on air.");
      } else toast(runner && runner.state === "on" ? "Saved. Shows and presenters apply straight away; other changes the next time it goes on air." : "Saved");
    } catch (e) {
      // Show the tab the problem is on: a show's or presenter's name, or what it's about.
      const named = (list) => list.some((x) => x.name && e.message.includes(x.name.trim()));
      const on = named(v.presenters) ? "live" : named(v.shows) ? "shows"
        : [[/presenter|live/i, "live"], [/show/i, "shows"], [/server|stream|bitrate|password/i, "server"],
          [/crossfade|jingle|week/i, "playback"], [/playlist|fallback|folder|name/i, "station"]]
          .find(([re]) => re.test(e.message))?.[1];
      if (on && on !== tab) {
        openTab(on);
        $("#form-msg").textContent = e.message;
      } else formMsg.textContent = e.message;
    }
  }
  async function remove() {
    if (!confirm(`Delete ${s.station.name}? It goes off air, and its settings are removed (its play log is kept).`)) return;
    try {
      setState(await api(`/api/stations/${s.station.id}/delete`, {}));
      go({ type: "station", id: null });
    } catch (e) { formMsg.textContent = e.message; }
  }

  function redraw() {
    view.dataset.form = "";
    renderForm(view);
  }

  const isIce = v.kind === "icecast";
  const isServe = v.kind === "serve";
  const tab = STATION_TABS.some((t) => t[0] === S.view.tab) ? S.view.tab : "station";
  function openTab(id) {
    S.view.tab = id;
    redraw();
  }
  const pages = {
    station: () => [
      el("fieldset", {}, el("legend", {}, "Station"),
        el("div", { class: "grid" }, text("name", "Name", { placeholder: "Rebirth Classics" }), text("genre", "Genre", { placeholder: "Vintage Oldies / Club Classics" })),
        el("div", { class: "grid" }, text("url", "Website", { placeholder: "https://www.rebirthclassics.uk" })),
        el("div", { class: "grid" }, check("public", "List the station in the server's directory")),
      ),
      logoBox(),
      el("fieldset", {}, el("legend", {}, "Playlist"),
        el("div", { class: "grid" }, text("playlist", "Playlist or folder of weekly exports",
          { placeholder: "~/.station-studio/exports/rebirth-classics" })),
        el("div", { class: "actions", style: "margin-top:8px" },
          btn("Choose folder…", "folder", () => pick("folder"), "btn small"),
          btn("Choose file…", "file", () => pick("file"), "btn small"),
          btn("Check playlist", "check", checkPlaylist, "btn small")),
        el("p", { class: "help" }, `Leave it blank if Station Studio sends the weeks: they're kept in Station Server's own folder of weeks for the station (in ${S.state?.weeks_folder || "~/.station-server/weeks"}), filled in here when the first arrives. Or choose station-studio's exports folder for this station: either way each week is played in turn, next week's waiting for the start of its week.`),
        playlistMsg,
        el("div", { class: "grid" },
          el("label", {}, "Music folders (one per line), searched for tracks that have moved",
            bind("music_folders", el("textarea", { rows: 2 }, v.music_folders))),
          el("label", {}, "Path rewrites (one per line: from = to)",
            bind("remaps", el("textarea", { rows: 2, placeholder: "/Users/rob/Music = D:/Music" }, v.remaps)))),
        el("p", { class: "help" }, "Where to keep the music: each week names its songs where they are on Station Studio's computer. On this one, keep them in the same place, or anywhere in a music folder above, where they're found by name (with their album and artist folders when names repeat). Music from a Mac played on a PC: a path rewrite points them all at their new place in one go. The station's page says where its music is found."),
      ),
      el("fieldset", {}, el("legend", {}, "Fallback"),
        el("div", { class: "grid" }, text("fallback", "Play this if the playlist can't be read",
          { placeholder: "A folder of jingles or songs, or a playlist" })),
        el("div", { class: "actions", style: "margin-top:8px" },
          btn("Choose folder…", "folder", () => pick("folder", (p) => { v.fallback = p; }, fallbackMsg), "btn small"),
          btn("Choose file…", "file", () => pick("file", (p) => { v.fallback = p; }, fallbackMsg), "btn small")),
        el("p", { class: "help" }, "If none of the playlist's music can be read (its drive is missing, say), this plays instead of silence, then the playlist is tried again. Keep it on this computer's own disk."),
        fallbackMsg,
      ),
    ],
    server: () => [
      el("fieldset", {}, el("legend", {}, "Server"),
        el("div", { class: "grid" },
          select("kind", "Type", [["serve", "This computer"], ["shoutcast", "SHOUTcast"], ["icecast", "Icecast"]], true),
          isServe ? null : text("host", "Address", { placeholder: "81.150.147.206" }),
          text("port", "Port", { narrow: true, placeholder: "8000" }),
          isServe ? text("max", "Most listeners", { narrow: true, placeholder: "20" })
            : isIce ? text("mount", "Mount", { narrow: true, placeholder: "/classics" }) : text("sid", "Stream", { narrow: true, placeholder: "1" })),
        el("div", { class: "grid" },
          isIce ? text("user", "User", { narrow: true }) : null,
          isServe ? null : text("password", "Source password", { type: "password", placeholder: v.has_password ? "unchanged" : "" }),
          select("bitrate", "MP3 bitrate", [["64", "64 kbps"], ["96", "96 kbps"], ["128", "128 kbps"], ["192", "192 kbps"], ["256", "256 kbps"], ["320", "320 kbps"]], true)),
        el("p", { class: "help" }, isServe
          ? `Station Server is the server: listeners connect straight to this computer on this port, as they would to a SHOUTcast DNAS, so a DNAS's old links keep working on the same port. From outside this network, forward the port on the router to this computer. Each listener takes about ${v.bitrate || 128} kbps of the internet connection's upload: Help › Streaming from this computer has a guide to how many it can take.`
          : isIce
            ? "Icecast 2.4 or later. The mount is the stream's name on the server, like /classics."
            : "SHOUTcast 1.9 or 2.x. Use the listener port, the one in the station's link; Station Server connects to the port above it, as Winamp does. Stream is 1 unless the server runs several."),
        el("div", { class: "actions" }, btn(isServe ? "Check the port" : "Test connection", "refresh", () => checkServer(false), "btn small")),
        serverMsg,
        el("h3", {}, "Test stream (optional)"),
        el("p", { class: "help" }, isServe
          ? "A spare port to rehearse on before going live, like 8100: listen with the Listen button, or a player on this network."
          : isIce
            ? "A spare mount to rehearse on before going live, like /test. Leave the address blank for the same server."
            : "A spare stream to rehearse on before going live: another port of the same server, or stream 2 of a SHOUTcast 2 server. Leave the address blank for the same server."),
        el("div", { class: "grid" },
          isServe ? null : text("t_host", "Address", { placeholder: v.host || "same as live" }),
          text("t_port", "Port", { narrow: true, placeholder: isServe ? "8100" : v.port || "8000" }),
          isServe ? null : isIce ? text("t_mount", "Mount", { narrow: true, placeholder: "/test" }) : text("t_sid", "Stream", { narrow: true, placeholder: "1" }),
          isServe ? null : text("test_password", "Password", { type: "password", placeholder: v.has_test_password ? "unchanged" : "same as live" })),
        el("div", { class: "actions" }, btn(isServe ? "Check the test port" : "Test the test stream", "refresh", () => checkServer(true), "btn small")),
        testMsg,
        el("h3", {}, "Also send to (optional)"),
        el("p", { class: "help" }, "A second server the live stream goes to at the same time, like a hosted SHOUTcast account, so listeners can tune in there as well. If it can't be reached, the station stays on air and keeps trying it. Not used when rehearsing. Leave the address blank for none."),
        el("div", { class: "grid" },
          select("a_kind", "Type", [["shoutcast", "SHOUTcast"], ["icecast", "Icecast"]], true),
          text("a_host", "Address", { placeholder: "sh.uk.audio-stream.com" }),
          text("a_port", "Port", { narrow: true, placeholder: "8000" }),
          v.a_kind === "icecast" ? text("a_mount", "Mount", { narrow: true, placeholder: "/stream" }) : text("a_sid", "Stream", { narrow: true, placeholder: "1" })),
        el("div", { class: "grid" },
          v.a_kind === "icecast" ? text("a_user", "User", { narrow: true }) : null,
          text("also_password", "Source password", { type: "password", placeholder: v.has_also_password ? "unchanged" : "" })),
        el("div", { class: "actions" }, btn("Test the second server", "refresh", checkAlso, "btn small")),
        alsoMsg,
      ),
    ],
    playback: () => [
      el("fieldset", {}, el("legend", {}, "Playback"),
        el("div", { class: "grid" }, check("level", "Even out the volume (ReplayGain / Sound Check in the files, or measured)")),
        el("p", { class: "help" }, "Station Server measures each track once, in the background: how loud it is, for tracks without volume tags, and where its sound starts and ends, so the silence at either end is left out and songs follow on without dead air."),
        el("div", { class: "grid" }, select("crossfade", "Crossfade between songs",
          [["0", "Off: one straight after the other"], ...[1, 2, 3, 4, 5, 6, 8, 10].map((n) => [String(n), `${n} seconds`])])),
        el("p", { class: "help" }, "With a crossfade, the end of each song fades out under the start of the next. A track that fades out by itself sounds best with 2 to 4 seconds."),
        el("div", { class: "radio-row" },
          radio("start_mode", "clock", "Follow the week's clock"),
          radio("start_mode", "top", "Always start from track 1")),
        el("div", { class: "grid" },
          select("day", "The week starts on", DAYS.map((d, i) => [String(i), d]), true),
          text("time", "at", { type: "time", narrow: true })),
        el("p", { class: "help" }, "Following the clock, the first track plays at the start of the week and the rest follow by their lengths, so after a restart the station picks up where it should be."),
      ),
      el("fieldset", {}, el("legend", {}, "Jingles"),
        el("div", { class: "grid" },
          text("jingles", "Folder of jingles", { placeholder: "~/Music/Jingles (blank for none)" }),
          select("jingle_every", "Play one after every", Array.from({ length: 20 }, (_, i) => [String(i + 1), i ? `${i + 1} songs` : "song"]), true)),
        el("div", { class: "actions", style: "margin-top:8px" },
          btn("Choose folder…", "folder", () => pick("folder", (p) => { v.jingles = p; }, jinglesMsg), "btn small")),
        el("p", { class: "help" }, "Station idents and jingles, played between songs in a shuffled order, each once before any plays again. Not during shows or the fallback, and not in the play log. The week's clock allows for them, and for the crossfade."),
        jinglesMsg,
      ),
    ],
    shows: () => [
      el("fieldset", {}, el("legend", {}, "Shows"),
        el("p", { class: "help" }, "Shows go out at set times: a recording, a playlist, or a folder of recordings played in name order. When a show ends, the music comes back where the week's clock says, so the running order's times stay right."),
        v.shows.map(showRow),
        el("div", { class: "actions" }, btn("Add a show", "plus", () => {
          v.shows.push({ name: "", time: "20:00", days: [5], source: "", on_time: true });
          redraw();
        }, "btn small")),
        showsMsg,
      ),
    ],
    live: () => [
      el("fieldset", {}, el("legend", {}, "Live shows"),
        el("div", { class: "grid" }, check("live", "Let presenters go live from their own encoder (BUTT, Mixxx, Winamp)")),
        el("div", { class: "grid" },
          text("live_port", "Port", { narrow: true, placeholder: "8010" }),
          text("live_password", "Shared password (optional)", { type: "password", placeholder: v.has_live_password ? "unchanged" : "" })),
        el("p", { class: "help" }, "Give each presenter their own password: their name is shown and logged when they're live, and one can be removed without telling the others a new password. A shared password still works for anyone you haven't added."),
        v.presenters.map(presenterRow),
        el("div", { class: "actions" }, btn("Add a presenter", "plus", () => {
          v.presenters.push({ id: "", name: "", password: "", has_password: false });
          redraw();
        }, "btn small")),
        el("div", { class: "grid" }, check("live_level", "Even out presenters' volume, to match the music")),
        el("div", { class: "grid" }, check("record_live", "Keep a recording of each live show (about 60 MB an hour at 128 kbps)")),
        el("p", { class: "help" }, "While the station is on air, a presenter's encoder connects to this computer as if it were the station's server, and they're live: the song fades out under them, and when they disconnect the music comes back where the week's clock says. In BUTT or Mixxx choose Icecast, with this computer's address, the port, mount /live, user source and their password; or SHOUTcast, with the address, port and password. From outside this network, forward the port and the one above it on the router to this computer."),
      ),
    ],
  };
  view.replaceChildren(el("div", {},
    el("div", { class: "view-head" }, el("div", {},
      el("div", { class: "kicker" }, editing ? "Edit station" : "New station"),
      el("h1", {}, editing ? s.station.name : "Add a station"))),
    el("form", { class: "form", onsubmit: (e) => { e.preventDefault(); save(); } },
      tabBar("Station settings", STATION_TABS, tab, openTab),
      tabPage(tab, pages[tab]()),
      formMsg,
      el("div", { class: "actions" },
        el("button", { type: "submit", class: "btn primary" }, "Save"),
        btn("Cancel", null, () => go(editing ? { type: "station", id: s.station.id } : { type: "station", id: null }), "btn ghost"),
        el("div", { class: "spacer" }),
        editing ? btn("Delete station", "trash", remove, "btn danger") : null),
    ),
  ));
}

