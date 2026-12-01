// Jarvis <-> Instagram bridge. Same tiny HTTP API as whatsapp-bridge:
//   GET  /status            -> { state: "off"|"need_login"|"code"|"ready", me }
//   POST /login  {user, pass} -> { state }   password is used once, never stored on disk
//   POST /code   {code}     -> { state }     2FA / challenge code from Instagram
//   GET  /unread            -> [{ name, unread, last, group }]
//   GET  /chat?name=...     -> { name, messages: [{ fromMe, text, ts }] }
//   POST /send {to, text}   -> { ok, name }
//   POST /logout
// Session (cookies): ../data/instagram-auth/state.json
//
// WARNING: Instagram has no official API for personal messages. This bridge uses
// the unofficial instagram-private-api library — the SAME protocol as the phone
// app, but Instagram may restrict or ban accounts that automate. Use a spare
// account or keep auto-replies OFF here (Jarvis defaults to drafts only).

const http = require("http");
const fs = require("fs");
const path = require("path");
const { IgApiClient } = require("instagram-private-api");

const PORT = 50780;
const DATA = path.join(__dirname, "..", "data");
const AUTH_DIR = path.join(DATA, "instagram-auth");
const STATE_FILE = path.join(AUTH_DIR, "state.json");

let ig = null;
let state = { state: "off", me: null };

function loadSession() {
  try {
    ig = new IgApiClient();
    if (fs.existsSync(STATE_FILE)) {
      ig.state.deserialize(JSON.parse(fs.readFileSync(STATE_FILE, "utf8")));
      state = { state: "ready", me: ig.state.cookieUserId };
      return true;
    }
  } catch (_) {}
  state = { state: "need_login", me: null };
  return false;
}

async function saveSession() {
  fs.mkdirSync(AUTH_DIR, { recursive: true });
  fs.writeFileSync(STATE_FILE, JSON.stringify(await ig.state.serialize()));
}

async function doLogin(user, pass) {
  ig = new IgApiClient();
  ig.state.generateDevice(user);
  try {
    const auth = await ig.account.login(user, pass);
    await saveSession();
    state = { state: "ready", me: auth.username };
    return { state: "ready" };
  } catch (e) {
    // 2FA / checkpoint: Instagram wants the code from SMS or the app
    if (e && (String(e.name).includes("Challenge") || ig.challenge)) {
      try {
        await ig.challenge.auto(true);
        state = { state: "code", me: user };
        return { state: "code" };
      } catch (_) {}
    }
    state = { state: "need_login", me: null };
    return { state: "need_login", error: String(e.message || e).slice(0, 120) };
  }
}

function threadName(t) {
  if (t.thread_title) return t.thread_title;
  return (t.users && t.users[0] && (t.users[0].full_name || t.users[0].username)) || "unknown";
}

async function unread() {
  const items = await ig.feed.directInbox().items();
  return items
    .filter((t) => t.unreadCount > 0)
    .map((t) => {
      const last = t.last_permanent_item || {};
      return {
        name: threadName(t),
        unread: t.unreadCount || 0,
        last: last.text || (last.item_type === "media_share" ? "[медиа]" : ""),
        group: !t.users || t.users.length > 1,
        jid: t.thread_id,
      };
    });
}

function textOf(m) {
  return m.text || (m.share && m.share.text) || (m.item_type !== "text" ? "[медиа]" : "");
}

async function chat(name) {
  const items = await ig.feed.directInbox().items();
  const t = items.find((x) => threadName(x).toLowerCase() === String(name).toLowerCase())
    || items.find((x) => threadName(x).toLowerCase().includes(String(name).toLowerCase()));
  if (!t) throw new Error("not found");
  const msgs = (t.items || []).slice(0, 10).reverse().map((m) => ({
    fromMe: String(m.user_id) === String(ig.state.cookieUserId),
    text: textOf(m),
    ts: m.timestamp,
  }));
  return { name: threadName(t), messages: msgs };
}

async function send(to, text) {
  const items = await ig.feed.directInbox().items();
  const t = items.find((x) => threadName(x).toLowerCase() === String(to).toLowerCase())
    || items.find((x) => threadName(x).toLowerCase().includes(String(to).toLowerCase()));
  if (!t) throw new Error("not found");
  const thread = ig.entity.directThread([t.users[0].pk]);
  await thread.broadcastText(text);
  return threadName(t);
}

function body(req) {
  return new Promise((resolve) => {
    let b = "";
    req.on("data", (c) => (b += c));
    req.on("end", () => { try { resolve(JSON.parse(b || "{}")); } catch (_) { resolve({}); } });
  });
}

async function route(req, res) {
  const url = new URL(req.url, "http://localhost");
  const json = (code, obj) => { res.writeHead(code, { "Content-Type": "application/json" }); res.end(JSON.stringify(obj)); };
  if (url.pathname === "/status") return json(200, state);
  if (url.pathname === "/login" && req.method === "POST") {
    const { user, pass } = await body(req);
    return json(200, await doLogin(user, pass));
  }
  if (url.pathname === "/code" && req.method === "POST") {
    const { code } = await body(req);
    try {
      await ig.challenge.sendSecurityCode(code);
      await saveSession();
      state = { state: "ready", me: ig.state.cookieUserId };
      return json(200, { state: "ready" });
    } catch (e) {
      return json(400, { error: String(e.message || e).slice(0, 120) });
    }
  }
  if (url.pathname === "/unread") {
    if (state.state !== "ready") return json(503, { error: "not logged in" });
    try { return json(200, await unread()); } catch (e) { return json(500, { error: String(e) }); }
  }
  if (url.pathname === "/chat") {
    if (state.state !== "ready") return json(503, { error: "not logged in" });
    try { return json(200, await chat(url.searchParams.get("name"))); } catch (e) { return json(404, { error: "not found" }); }
  }
  if (url.pathname === "/send" && req.method === "POST") {
    if (state.state !== "ready") return json(503, { error: "not logged in" });
    const { to, text } = await body(req);
    try { return json(200, { ok: true, name: await send(to, text) }); } catch (e) { return json(400, { error: String(e) }); }
  }
  if (url.pathname === "/logout") {
    try { fs.unlinkSync(STATE_FILE); } catch (_) {}
    state = { state: "off", me: null };
    return json(200, { ok: true });
  }
  json(404, { error: "no route" });
}

loadSession();
http.createServer((req, res) => route(req, res).catch((e) => {
  res.writeHead(500, { "Content-Type": "application/json" });
  res.end(JSON.stringify({ error: String(e) }));
})).listen(PORT, "127.0.0.1", () => console.log(`instagram bridge on http://127.0.0.1:${PORT}`));
