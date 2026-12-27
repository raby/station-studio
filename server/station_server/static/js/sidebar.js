// ---------- sidebar -----------------------------------------------------------

function stationById(id) {
  return (S.state?.stations || []).find((s) => s.station.id === id);
}

function renderNav() {
  const list = $("#nav-stations");
  list.replaceChildren();
  const stations = S.state?.stations || [];
  if (!stations.length) list.append(el("li", { class: "nav-empty" }, "No stations yet"));
  for (const s of stations) {
    const current = S.view.type === "station" && S.view.id === s.station.id || S.view.type === "edit" && S.view.id === s.station.id;
    list.append(el("li", {},
      el("button", {
        type: "button", class: "nav-item", "aria-current": current ? "true" : null,
        title: STATE_WORDS[s.state],
        onclick: () => go({ type: "station", id: s.station.id }),
      }, el("span", {}, s.station.name),
      s.live ? el("span", { class: "nav-mark", title: `Live: ${s.live.presenter || "a presenter"}` }, icon("mic")) : null,
      S.listening === s.station.id ? el("span", { class: "nav-mark", title: "Listening" }, icon("headphones")) : null,
      el("span", { class: `dot ${s.state}`, "aria-label": STATE_WORDS[s.state] })),
    ));
  }
  // Listening to one station while looking at another (or at Settings):
  // the way to stop it is always here.
  const heard = S.listening && stationById(S.listening);
  if (heard) {
    list.append(el("li", {}, el("button", {
      type: "button", class: "nav-item nav-listening", title: `Stop listening to ${heard.station.name}`, onclick: () => listen(null),
    }, icon("stop"), el("span", {}, "Stop listening"))));
  }
  for (const b of document.querySelectorAll(".nav-item[data-view]")) {
    b.setAttribute("aria-current", b.dataset.view === S.view.type ? "true" : "false");
  }
  $("#version").textContent = S.state ? `version ${S.state.version}` : "";
  document.body.classList.toggle("remote", remoteView());
  renderUpdate();
}

