// ---------- server addresses ------------------------------------------------
// Stored as one URL (see senders.py); the form shows its parts.

function parseServer(url) {
  const out = { kind: "shoutcast", host: "", port: "8000", sid: "1", mount: "/stream", user: "source", max: "20" };
  const sv = /^serve:\/\/[^:/?]*:(\d+)(?:\?(.*))?$/i.exec(url || "");
  if (sv) return { ...out, kind: "serve", port: sv[1], max: new URLSearchParams(sv[2] || "").get("max") || "20" };
  const m = /^(shoutcast|icecast):\/\/(?:([^@/]*)@)?([^:/?]+)(?::(\d+))?([^?]*)(?:\?(.*))?$/i.exec(url || "");
  if (!m) return out;
  out.kind = m[1].toLowerCase();
  out.host = m[3];
  out.port = m[4] || "8000";
  if (out.kind === "icecast") {
    out.mount = m[5] || "/stream";
    out.user = decodeURIComponent((m[2] || "source").split(":")[0]) || "source";
  } else {
    out.sid = new URLSearchParams(m[6] || "").get("sid") || "1";
  }
  return out;
}

function buildServer(p) {
  if (p.kind === "serve") return p.port ? `serve://:${p.port}?max=${p.max || 20}` : "";
  if (!p.host) return "";
  if (p.kind === "icecast") {
    const user = p.user && p.user !== "source" ? `${encodeURIComponent(p.user)}@` : "";
    const mount = p.mount.startsWith("/") ? p.mount : `/${p.mount}`;
    return `icecast://${user}${p.host}:${p.port}${mount}`;
  }
  return `shoutcast://${p.host}:${p.port}${p.sid && p.sid !== "1" ? `?sid=${p.sid}` : ""}`;
}

// "serve://:8000?max=20" as people say it.
function serverLabel(url) {
  const p = parseServer(url);
  return p.kind === "serve" && url ? `This computer, port ${p.port}` : url;
}

// The second server: a SHOUTcast or Icecast server the live stream also
// goes to, like a hosted account, whatever the main server is.
function alsoValues(url) {
  const a = parseServer(url);
  return { a_kind: url ? a.kind : "shoutcast", a_host: url ? a.host : "", a_port: url ? a.port : "",
    a_sid: a.sid, a_mount: a.mount, a_user: a.user };
}

function buildAlso(v) {
  if (!v.a_host) return "";
  return buildServer({ kind: v.a_kind, host: v.a_host, port: v.a_port || "8000", sid: v.a_sid || "1",
    mount: v.a_mount || "/stream", user: v.a_user });
}

