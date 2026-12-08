/* Jarvis window v4: the runtime (state, server, live events), the shell with its tabs, Home and Conversation.
 * Other tabs live in jv-tabs.js and jv-settings.js and register themselves with JV.tab(). */
(function () {
  "use strict";

  /* ---------- small helpers ---------- */
  const $ = (s, el = document) => el.querySelector(s);
  const $$ = (s, el = document) => [...el.querySelectorAll(s)];
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const num = (v, d = 0) => (v == null || isNaN(v) ? "—" : Number(v).toLocaleString("ru-RU", { maximumFractionDigits: d, minimumFractionDigits: 0 }));
  const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
  const gb = (bytes) => (bytes >= 2 ** 30 ? `${num(bytes / 2 ** 30, 1)} ГБ` : `${num(bytes / 2 ** 20)} МБ`);
  const hm = (iso) => (iso ? String(iso).slice(11, 16) : "");
  const plural = (n, one, few, many) => { const a = Math.abs(n) % 100, b = a % 10; return a > 10 && a < 20 ? many : b > 1 && b < 5 ? few : b === 1 ? one : many; };

  async function api(path, method = "GET", body) {
    const opt = { method, headers: {} };
    if (method !== "GET") { opt.headers["Content-Type"] = "application/json"; opt.headers["X-Jarvis"] = "1"; }
    if (body !== undefined) opt.body = JSON.stringify(body);
    const r = await fetch(path, opt);
    const ct = r.headers.get("content-type") || "";
    const data = ct.includes("json") ? await r.json() : ct.startsWith("audio") ? await r.blob() : await r.text();
    if (!r.ok) throw Object.assign(new Error((data && (data.error || data.message || data.reply)) || r.statusText || "ошибка"), { data, status: r.status });
    return data;
  }
  let toastT = 0;
  function toast(text) {
    const t = $("#toast"); t.textContent = text; t.classList.add("on");
    clearTimeout(toastT); toastT = setTimeout(() => t.classList.remove("on"), 3200);
  }
  /** A yes/no question in a dialog. */
  function ask({ title, text = "", yes = "Да", danger = false }) {
    return new Promise((ok) => {
      const d = $("#dlg");
      d.innerHTML = `<h3>${esc(title)}</h3>${text ? `<p class="muted">${esc(text)}</p>` : ""}<div class="acts"><button class="btn" data-a="0">Отмена</button><button class="btn ${danger ? "danger" : "pri"}" data-a="1">${esc(yes)}</button></div>`;
      d.onclick = (e) => { const b = e.target.closest("[data-a]"); if (!b) return; d.close(); ok(b.dataset.a === "1"); };
      d.onclose = () => ok(false);
      d.showModal();
    });
  }
  /** Runs an action with the button showing it is busy. */
  async function busy(btn, fn) {
    const was = btn ? btn.innerHTML : ""; if (btn) { btn.disabled = true; btn.innerHTML = `<span class="typing"><i></i><i></i><i></i></span>`; }
    try { return await fn(); } catch (e) { toast(e.message); } finally { if (btn) { btn.disabled = false; btn.innerHTML = was; } }
  }

  /* ---------- icons: one stroke set, drawn here ---------- */
  const P = {
    home: "M3 11l9-8 9 8M5 9.5V21h14V9.5",
    chat: "M4 5h16v11H8l-4 4z",
    bolt: "M13 2L4 14h7l-1 8 9-12h-7z",
    check: "M4 12l5 5L20 6",
    list: "M9 6h11M9 12h11M9 18h11M4 6h.01M4 12h.01M4 18h.01",
    cpu: "M7 7h10v10H7zM9 2v3M15 2v3M9 19v3M15 19v3M2 9h3M2 15h3M19 9h3M19 15h3",
    play: "M7 4l13 8-13 8z",
    pause: "M7 4h4v16H7zM13 4h4v16h-4z",
    next: "M5 4l10 8-10 8zM19 4v16",
    prev: "M19 4L9 12l10 8zM5 4v16",
    game: "M6 9h4M8 7v4M15 10h.01M18 8h.01M7 17l-2 3a2 2 0 01-3-2l2-9a4 4 0 014-3h8a4 4 0 014 3l2 9a2 2 0 01-3 2l-2-3z",
    link: "M10 14a5 5 0 007 0l3-3a5 5 0 00-7-7l-1 1M14 10a5 5 0 00-7 0l-3 3a5 5 0 007 7l1-1",
    cmd: "M4 17l6-5-6-5M12 19h8",
    brain: "M9 4a3 3 0 00-3 3 3 3 0 00-2 5 3 3 0 002 5 3 3 0 006 1V4zM15 4a3 3 0 013 3 3 3 0 012 5 3 3 0 01-2 5 3 3 0 01-6 1",
    gear: "M12 15a3 3 0 100-6 3 3 0 000 6zM19.4 15a1.7 1.7 0 00.3 1.8l.1.1a2 2 0 11-2.8 2.8l-.1-.1a1.7 1.7 0 00-1.8-.3 1.7 1.7 0 00-1 1.5V21a2 2 0 11-4 0v-.1a1.7 1.7 0 00-1.1-1.5 1.7 1.7 0 00-1.8.3l-.1.1a2 2 0 11-2.8-2.8l.1-.1a1.7 1.7 0 00.3-1.8 1.7 1.7 0 00-1.5-1H3a2 2 0 110-4h.1a1.7 1.7 0 001.5-1.1 1.7 1.7 0 00-.3-1.8l-.1-.1a2 2 0 112.8-2.8l.1.1a1.7 1.7 0 001.8.3H9a1.7 1.7 0 001-1.5V3a2 2 0 114 0v.1a1.7 1.7 0 001 1.5 1.7 1.7 0 001.8-.3l.1-.1a2 2 0 112.8 2.8l-.1.1a1.7 1.7 0 00-.3 1.8V9a1.7 1.7 0 001.5 1H21a2 2 0 110 4h-.1a1.7 1.7 0 00-1.5 1z",
    mic: "M12 3a3 3 0 00-3 3v6a3 3 0 006 0V6a3 3 0 00-3-3zM5 11a7 7 0 0014 0M12 18v3",
    stop: "M6 6h12v12H6z",
    send: "M4 12l16-8-6 16-3-7z",
    search: "M11 18a7 7 0 100-14 7 7 0 000 14zM20 20l-4-4",
    x: "M6 6l12 12M18 6L6 18",
    plus: "M12 5v14M5 12h14",
    trash: "M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3",
    eye: "M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12zM12 15a3 3 0 100-6 3 3 0 000 6z",
    globe: "M12 21a9 9 0 100-18 9 9 0 000 18zM3 12h18M12 3a14 14 0 010 18M12 3a14 14 0 000 18",
    code: "M8 8l-4 4 4 4M16 8l4 4-4 4M14 5l-4 14",
    volume: "M4 9h4l5-4v14l-5-4H4zM17 9a4 4 0 010 6M19.5 6.5a8 8 0 010 11",
    sun: "M12 17a5 5 0 100-10 5 5 0 000 10zM12 1v2M12 21v2M4.2 4.2l1.4 1.4M18.4 18.4l1.4 1.4M1 12h2M21 12h2M4.2 19.8l1.4-1.4M18.4 5.6l1.4-1.4",
    tv: "M3 6h18v12H3zM8 21h8",
    folder: "M3 6h6l2 2h10v11H3z",
    image: "M4 5h16v14H4zM4 16l5-5 4 4 3-3 4 4M15 9h.01",
    clip: "M9 4h6v3H9zM7 6H5v15h14V6h-2",
    disk: "M4 5h16v14H4zM8 15h.01M12 15h4",
    wifi: "M2 9a15 15 0 0120 0M5 12.5a10 10 0 0114 0M8.5 16a5 5 0 017 0M12 19.5h.01",
    bat: "M3 8h15v8H3zM21 11v2",
    shield: "M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z",
    cal: "M4 6h16v14H4zM4 10h16M9 3v4M15 3v4",
    note: "M5 4h10l4 4v12H5zM14 4v5h5",
    star: "M12 3l2.7 5.6 6.1.9-4.4 4.3 1 6.1L12 17l-5.4 2.9 1-6.1-4.4-4.3 6.1-.9z",
    up: "M12 19V5M5 12l7-7 7 7",
    down: "M12 5v14M5 12l7 7 7-7",
    left: "M19 12H5M12 5l-7 7 7 7",
    right: "M5 12h14M12 5l7 7-7 7",
    power: "M12 3v9M6.3 6.3a8 8 0 1011.4 0",
    refresh: "M20 11a8 8 0 10-2.3 5.7M20 4v7h-7",
    thumbup: "M7 10v11H3V10zM7 10l5-7a2 2 0 013 2l-1 5h6a2 2 0 012 2l-2 7a2 2 0 01-2 2H7",
    thumbdown: "M7 14V3H3v11zM7 14l5 7a2 2 0 003-2l-1-5h6a2 2 0 002-2l-2-7a2 2 0 00-2-2H7",
    copy: "M9 9h11v11H9zM5 15H4V4h11v1",
    music: "M9 18V5l12-2v13M9 18a3 3 0 11-6 0 3 3 0 016 0zM21 16a3 3 0 11-6 0 3 3 0 016 0z",
    user: "M12 12a4 4 0 100-8 4 4 0 000 8zM4 21a8 8 0 0116 0",
    key: "M14 10a4 4 0 11-1.2-2.8L21 15v3h-3v2h-3l-2.5-2.5",
    rocket: "M5 15c-1.5 1.5-2 5-2 5s3.5-.5 5-2M9 11a12 12 0 0111-8 12 12 0 01-8 11l-3 1-1-1z",
    monitor: "M3 4h18v12H3zM8 20h8M12 16v4",
  };
  Object.assign(P, { task: P.check, msg: P.chat, show: P.monitor, doc: P.note, cal: P.cal, goal: P.star, apps: P.folder });   // older names
  const svg = (name, cls = "i") => `<svg class="${cls}" viewBox="0 0 24 24" aria-hidden="true"><path d="${P[name] || P.star}"/></svg>`;

  /* ---------- accent colours (each one also gives the core its shape) ---------- */
  const ACCENTS = [
    { id: "cyan", name: "Циан", a: "#36d6ff", rgb: "54,214,255", shape: "rings" },
    { id: "emerald", name: "Изумруд", a: "#3ddc97", rgb: "61,220,151", shape: "grid" },
    { id: "amber", name: "Янтарь", a: "#ffb547", rgb: "255,181,71", shape: "dots" },
    { id: "ruby", name: "Рубин", a: "#ff5c74", rgb: "255,92,116", shape: "shield" },
    { id: "violet", name: "Фиолет", a: "#a78bfa", rgb: "167,139,250", shape: "orbits" },
    { id: "ice", name: "Лёд", a: "#9fc5ff", rgb: "159,197,255", shape: "rings" },
    { id: "rose", name: "Роза", a: "#ff7ab6", rgb: "255,122,182", shape: "orbits" },
    { id: "lime", name: "Лайм", a: "#c6f432", rgb: "198,244,50", shape: "grid" },
  ];
  const PREFS_KEY = "jarvis.v4";
  const PREFS = Object.assign({ accent: "cyan", core: "globe", home: ["vitals", "today", "weather", "groq", "net"] }, (() => { try { return JSON.parse(localStorage.getItem(PREFS_KEY) || "{}"); } catch { return {}; } })());
  if (PREFS.coreV !== 2) { PREFS.coreV = 2; PREFS.core = "neural"; }
  if (PREFS.homeV !== 3) { PREFS.homeV = 3; PREFS.hud = "solo"; PREFS.coreSize = "l"; PREFS.slots = null; delete PREFS.widgets; delete PREFS.layout; }   // the home is now only Jarvis; widgets are placed around him in «Персонализация»       // the neural sphere replaces the old default core once
  function savePrefs() { try { localStorage.setItem(PREFS_KEY, JSON.stringify(PREFS)); } catch { /* private window */ } }
  const accent = () => ACCENTS.find((x) => x.id === PREFS.accent) || ACCENTS[0];
  function applyAccent() {
    const a = accent(), s = document.documentElement.style;
    s.setProperty("--a", a.a); s.setProperty("--a-rgb", a.rgb);
    if (window.JarvisCore) { JarvisCore.setShape(PREFS.shape && PREFS.shape !== "auto" ? PREFS.shape : a.shape, a.rgb); JarvisCore.setCore(PREFS.core); }
  }

  /* ---------- state from the server ---------- */
  const S = { hud: null, v3: null, state: null, plus: null, groq: null, status: "starting", log: [], level: 0, game: false, asleep: false };
  const TABS = [];        // {id, title, sub, icon, render(el), onData?}
  function tab(def) { TABS.push(def); }
  let current = "";

  async function pollHud() {
    if (document.hidden || QUIET.on || QUIET.away) return;   // /api/hud запускает nvidia-smi: в игре и в фоне не нужно
    try { S.hud = await api("/api/hud"); } catch { return; }
    if (window.JarvisCore) JarvisCore.set({ sys: S.hud.sys || null, gpu: S.hud.gpu || null, cloud: S.v3?.cloud || {} });
    topbar();
    const t = TABS.find((x) => x.id === current);
    if (t && t.onHud) t.onHud($("#view"));
  }
  async function pollSlow() {
    if (document.hidden || S.game) return;                  // конец игры придёт событием game
    const [v3, st, plus] = await Promise.allSettled([api("/api/v3"), api("/api/state?lite=1"), api("/api/plus")]).then((r) => r.map((x) => (x.status === "fulfilled" ? x.value : null)));
    if (v3) S.v3 = v3; if (st) { S.state = st; S.game = !!st.game?.on; quiet(); } if (plus) { S.plus = plus; applyFx(plus.fx || ""); }
    topbar();
  }
  async function pollGroq() {
    if (document.hidden || QUIET.on || QUIET.away) return;
    try { S.groq = await api("/api/groq"); topbar(); } catch { /* no plugin or no key */ }
  }

  /* ---------- live events from the server ---------- */
  function connect() {
    let ws;
    try { ws = new WebSocket(`ws://${location.host}/ws`); } catch { return setTimeout(connect, 3000); }
    ws.onmessage = (e) => {
      let ev; try { ev = JSON.parse(e.data); } catch { return; }
      try { window.dispatchEvent(new CustomEvent("jv:event", { detail: ev })); } catch { /* вкладка-слушатель не ломает окно */ }
      switch (ev.type) {
        case "core": PREFS.core = ev.v === "globe" || ev.v === "sphere" ? ev.v : "neural"; savePrefs(); applyAccent(); go("home"); break;
        case "level": S.level = ev.v; neuralLevel(ev.v); if (window.JarvisCore) JarvisCore.set({ level: Math.min(1, ev.v / 1400) }); if (ev.s && ev.s !== S.status) setStatus(ev.s); break;
        case "status": setStatus(ev.state); break;
        case "message": addMsg(ev.role === "user" ? "me" : "jv", ev.text, { source: ev.source, secs: ev.secs }); break;
        case "heard": if (!ev.ok) { const h = $("#heard"); if (h) h.textContent = "Не разобрал: " + ev.text; } break;
        case "game": S.game = !!ev.on; topbar(); quiet(); if (!S.game) pollSlow(); break;
        case "sleep": S.asleep = !!ev.on; topbar(); break;
        case "fx": applyFx(ev.v || ""); break;
        case "show": window.JVStage && JVStage.sync(); break;
        case "open": go(ev.panel === "history" ? "commands" : "settings"); break;
        case "wizard": window.JVSetup && JVSetup.open(); break;
        case "reload": location.reload(); break;
        case "enroll": toast(ev.state === "on" ? `Запоминаю голос: ${ev.seconds} из ${ev.need} с` : ev.ok ? "Голос запомнен" : "Мало речи, попробуйте ещё раз"); break;
        case "record": toast(ev.state === "on" ? "Идёт запись. Скажите «стоп»" : "Запись сохранена"); break;
        case "data": case "settings": case "v3": case "remote": case "connections": case "macros": case "profiles":
          pollSlow(); { const t = TABS.find((x) => x.id === current); if (t && t.onData) t.onData($("#view"), ev.type); } break;
        default: break;
      }
    };
    ws.onclose = () => setTimeout(connect, 2500);
  }

  const STATUS = { starting: ["Запуск", ""], listening: ["Жду «Джарвис»", "on"], recording: ["Слушаю", "rec"], thinking: ["Думаю", "think"],
    speaking: ["Говорю", "talk"], taping: ["Идёт запись", "rec"] };
  function setStatus(s) {
    if (!s) return; S.status = s;
    if (window.JarvisCore) JarvisCore.set({ status: s });
    topbar();
    const c = $("#coreState"); if (c) c.textContent = stateText();
    quiet();
  }

  /* ---------- тихий фон: в игре или когда окно минуту в фоне — сфера не рисуется, видеокарта не опрашивается ---------- */
  const QUIET = { on: false, away: false, t: 0 };
  function quiet() {
    const on = S.game || (QUIET.away && S.status === "listening");   // заговорили с Джарвисом — сфера сразу оживает
    if (on === QUIET.on) return;
    QUIET.on = on;
    const f = NEURAL.frame;
    if (f && f.isConnected) {
      if (on) { NEURAL.ready = false; clearTimeout(NEURAL.timer); f.src = "about:blank"; }
      else f.src = "/neural?embed=1";
    }
    if (PREFS.core !== "neural" && window.JarvisCore) JarvisCore.setVisible(!on);
  }
  addEventListener("blur", () => { clearTimeout(QUIET.t); QUIET.t = setTimeout(() => { QUIET.away = true; quiet(); }, 60000); });
  addEventListener("focus", () => { clearTimeout(QUIET.t); if (QUIET.away) { QUIET.away = false; quiet(); pollHud(); } });
  const stateText = () => (S.asleep ? "Сплю · «Джарвис, просыпайся»" : S.game && S.status === "listening" ? "Игровой режим" : (STATUS[S.status] || STATUS.listening)[0]);

  /* ---------- the shell ---------- */
  function shell() {
    document.body.insertAdjacentHTML("afterbegin", `
      <div class="backdrop" id="backdrop"></div>
      <div class="shell">
        <nav class="rail" aria-label="Разделы">
          <div class="brand"><span class="brand-dot" aria-hidden="true"></span><div><b>JARVIS</b><small>голосовой ассистент</small></div></div>
          <div id="tabs"></div>
          <div class="rail-foot">
            <button class="btn ghost sm" id="btnK" title="Поиск по разделам и командам (Ctrl+K)">${svg("search")}<span>Найти… <span class="faint mono">Ctrl K</span></span></button>
            <button class="btn ghost sm" id="btnShow">${svg("monitor")}<span>Презентация</span></button>
          </div>
        </nav>
        <div class="main">
          <header class="top">
            <div><h1 id="pgTitle">Главная</h1><div class="sub" id="pgSub"></div></div>
            <span class="grow"></span>
            <span class="pill" id="pillState"><span class="dot"></span><span>Запуск</span></span>
            <span class="pill" id="pillMode" title="Режим"></span>
            <span class="pill" id="pillGroq" title="Groq: запросы в минуту"><span class="dot"></span><span>Groq</span></span>
            <button class="btn icon round" id="btnStop" title="Замолчи">${svg("stop")}</button>
            <button class="btn icon mic" id="btnMic" aria-pressed="false" title="Слушать (как «Джарвис»)">${svg("mic")}</button>
          </header>
          <main class="view" id="view" tabindex="-1"></main>
        </div>
      </div>
      <div id="toast" role="status" aria-live="polite"></div>
      <dialog id="dlg"></dialog>
      <div class="cmdk" id="cmdk" hidden role="dialog" aria-label="Поиск"><input id="cmdkIn" type="search" placeholder="Раздел, действие или команда Джарвису…" autocomplete="off"><ul id="cmdkList"></ul></div>`);
    $("#tabs").innerHTML = TABS.map((t, i) => `<button class="tab" data-tab="${t.id}">${svg(t.icon)}<span>${esc(t.title)}</span>${i < 9 ? `<span class="kbd">Alt ${i + 1}</span>` : ""}</button>`).join("");
    $("#tabs").addEventListener("click", (e) => { const b = e.target.closest("[data-tab]"); if (b) go(b.dataset.tab); });
    $("#btnMic").onclick = () => api("/api/listen", "POST").catch((e) => toast(e.message));
    $("#btnStop").onclick = () => api("/api/stop", "POST").catch(() => {});
    $("#btnShow").onclick = () => window.JVStage && JVStage.open();
    $("#btnK").onclick = openK;
    document.addEventListener("keydown", (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); openK(); }
      if (e.altKey && /^[1-9]$/.test(e.key) && TABS[Number(e.key) - 1]) { e.preventDefault(); go(TABS[Number(e.key) - 1].id); }
      if (e.key === "Escape" && !$("#cmdk").hidden) closeK();
    });
  }
  function topbar() {
    const st = $("#pillState"); if (!st) return;
    const [txt, cls] = S.asleep ? ["Сплю", ""] : STATUS[S.status] || STATUS.listening;
    st.className = "pill " + cls; st.querySelector("span:last-child").textContent = S.game && S.status === "listening" ? "Игра" : txt;
    const m = $("#pillMode"), prof = S.state?.profile, v = S.v3 || {};
    m.textContent = prof ? `Режим: ${({ normal: "обычный", work: "работа", study: "учёба", game: "игра", rest: "отдых", night: "ночь", stream: "стрим" })[prof] || prof}` : "";
    m.hidden = !prof; m.classList.toggle("game", S.game);
    const g = $("#pillGroq"), lim = S.groq?.limits || {}, has = S.groq ? S.groq.has_key : !!v.keys?.groq;
    g.className = "pill " + (has ? (v.cloud?.error ? "bad" : "on") : "bad");
    g.querySelector("span:last-child").textContent = !has ? "Groq: нет ключа" : lim["remaining-requests"] ? `Groq · ${num(lim["remaining-requests"])}/${num(lim["limit-requests"])}` : "Groq";
    const mic = $("#btnMic"); mic.setAttribute("aria-pressed", String(S.status === "recording"));
  }

  /* ---------- routing between tabs ---------- */
  function go(id) {
    const t = TABS.find((x) => x.id === id) || TABS[0];
    if (location.hash !== "#/" + t.id) history.replaceState(null, "", "#/" + t.id);
    current = t.id;
    $$(".tab").forEach((b) => b.setAttribute("aria-current", b.dataset.tab === t.id ? "page" : "false"));
    $("#pgTitle").textContent = t.title; $("#pgSub").textContent = t.sub || "";
    const v = $("#view");
    if (window.JarvisCore) JarvisCore.setVisible(t.id === "home");
    v.innerHTML = ""; v.scrollTop = 0;
    Promise.resolve(t.render(v)).catch((e) => { v.innerHTML = `<div class="card empty"><b>Не удалось открыть раздел</b>${esc(e.message)}</div>`; });
  }

  /* ---------- Ctrl+K: tabs, common actions, or a command for Jarvis ---------- */
  const K = { sel: 0, items: [] };
  function kItems(q) {
    const base = [...TABS.map((t) => ({ t: t.title, i: t.icon, go: () => go(t.id) })),
      { t: "Презентация о Джарвисе", i: "monitor", go: () => JVStage && JVStage.open() },
      { t: "Нейро-сфера на главной", i: "brain", go: () => { PREFS.core = "neural"; savePrefs(); go("home"); } },
      { t: "Что на экране (Groq)", i: "eye", go: () => go("groq") },
      { t: "Знакомство заново", i: "user", go: () => JVSetup && JVSetup.open() }];
    const n = q.toLowerCase().trim();
    const hits = n ? base.filter((x) => x.t.toLowerCase().includes(n)) : base;
    if (n) hits.push({ t: `Сказать Джарвису: «${q}»`, i: "send", go: () => sendText(q) });
    return hits;
  }
  function drawK() {
    K.items = kItems($("#cmdkIn").value);
    $("#cmdkList").innerHTML = K.items.map((x, i) => `<li><button data-k="${i}" class="${i === K.sel ? "sel" : ""}">${svg(x.i)}${esc(x.t)}</button></li>`).join("");
  }
  function openK() { $("#cmdk").hidden = false; $("#cmdkIn").value = ""; K.sel = 0; drawK(); $("#cmdkIn").focus(); }
  function closeK() { $("#cmdk").hidden = true; }
  function bindK() {
    $("#cmdkIn").addEventListener("input", () => { K.sel = 0; drawK(); });
    $("#cmdkIn").addEventListener("keydown", (e) => {
      if (e.key === "ArrowDown") { K.sel = Math.min(K.items.length - 1, K.sel + 1); drawK(); e.preventDefault(); }
      if (e.key === "ArrowUp") { K.sel = Math.max(0, K.sel - 1); drawK(); e.preventDefault(); }
      if (e.key === "Enter" && K.items[K.sel]) { const it = K.items[K.sel]; closeK(); it.go(); }
    });
    $("#cmdkList").addEventListener("click", (e) => { const b = e.target.closest("[data-k]"); if (!b) return; const it = K.items[Number(b.dataset.k)]; closeK(); it.go(); });
    document.addEventListener("mousedown", (e) => { if (!$("#cmdk").hidden && !e.target.closest("#cmdk")) closeK(); });
  }

  /* ---------- talking to Jarvis ---------- */
  function addMsg(who, text, meta = {}) {
    if (!text) return;
    const last = S.log.slice(-4).find((m) => m.who === who && m.text === text && Date.now() - m.at < 8000);
    if (last) { if (meta.secs != null) last.secs = meta.secs; return; }
    S.log.push({ who, text, at: Date.now(), secs: meta.secs, source: meta.source || "" });
    neuralPost({ jv: "say", phase: who === "me" ? "user" : "reply", text });
    if (S.log.length > 300) S.log.splice(0, S.log.length - 300);
    const t = TABS.find((x) => x.id === current);
    if (t && t.onMsg) t.onMsg($("#view"));
  }
  async function sendText(text) {
    text = String(text || "").trim(); if (!text) return;
    addMsg("me", text, { source: "окно" });
    try {
      const r = await api("/api/command", "POST", { text, speak: false });
      addMsg("jv", r.reply || "Готово.", { secs: r.secs, source: "окно" });
    } catch (e) { addMsg("jv", "Не получилось: " + e.message); }
    pollHud();
  }
  async function loadHistory() {
    try {
      const r = await api("/api/history?limit=40");
      const items = r.items || [];
      S.log = [];
      items.forEach((h) => { if (h.user) S.log.push({ who: "me", text: h.user, at: 0, source: h.source }); if (h.reply) S.log.push({ who: "jv", text: h.reply, at: 0, secs: h.secs, source: h.source, time: h.time }); });
    } catch { /* empty history */ }
  }
  const secsTxt = (s) => (s == null ? "" : `${num(s, 1)} с`);

  /* ---------- snow / stars behind everything ---------- */
  const FX = { kind: "", cv: null, parts: [], raf: 0, last: 0 };
  function applyFx(kind) {
    if (kind === FX.kind) return;
    FX.kind = kind; cancelAnimationFrame(FX.raf);
    if (!kind || matchMedia("(prefers-reduced-motion: reduce)").matches) { if (FX.cv) FX.cv.remove(); FX.cv = null; return; }
    if (!FX.cv) { FX.cv = document.createElement("canvas"); FX.cv.className = "fx-layer"; FX.cv.setAttribute("aria-hidden", "true"); document.body.prepend(FX.cv); }
    const size = () => { FX.cv.width = innerWidth; FX.cv.height = innerHeight; };
    size(); addEventListener("resize", size);
    const snow = kind === "snow";
    FX.parts = Array.from({ length: snow ? 90 : 140 }, () => ({ x: Math.random() * innerWidth, y: Math.random() * innerHeight,
      r: snow ? 1 + Math.random() * 2.4 : 0.4 + Math.random() * 1.3, v: 0.3 + Math.random() * 0.9, d: Math.random() * 6.28, t: Math.random() * 6.28 }));
    const g = FX.cv.getContext("2d");
    const step = (ts) => {
      FX.raf = requestAnimationFrame(step);
      if (document.hidden || ts - FX.last < 33) return;
      FX.last = ts; g.clearRect(0, 0, FX.cv.width, FX.cv.height); g.fillStyle = "#fff";
      for (const p of FX.parts) {
        if (snow) { p.y += p.v; p.x += Math.sin((p.d += 0.01)) * 0.4; if (p.y > FX.cv.height + 4) { p.y = -4; p.x = Math.random() * FX.cv.width; } g.globalAlpha = 0.7; }
        else { p.t += 0.03 * p.v; g.globalAlpha = 0.2 + 0.6 * Math.abs(Math.sin(p.t)); }
        g.beginPath(); g.arc(p.x, p.y, p.r, 0, 6.283); g.fill();
      }
    };
    FX.raf = requestAnimationFrame(step);
  }
  function applyBackground() {
    const bg = S.v3?.ui?.bg, el = $("#backdrop"); if (!el) return;
    const want = bg && bg.url ? `${bg.kind}|${bg.url}` : "";
    if (el.dataset.bg === want) return;
    el.dataset.bg = want;
    el.innerHTML = !want ? "" : bg.kind === "video" ? `<video src="${esc(bg.url)}" autoplay muted loop playsinline></video>` : `<img src="${esc(bg.url)}" alt="">`;
  }

  /* ---------- shared bits for the tabs ---------- */
  const card = (title, icon, body, x = "", cls = "") => `<section class="card ${cls}"><div class="card-h">${icon ? `<span class="ic">${svg(icon)}</span>` : ""}<h3>${esc(title)}</h3>${x ? `<div class="x">${x}</div>` : ""}</div>${body}</section>`;
  const empty = (t, s = "") => `<div class="empty"><b>${esc(t)}</b>${esc(s)}</div>`;
  /** A value with a bar. left=true: it is what remains, so a LOW value is the warning (limits), not a high one (load). */
  const meter = (label, pct, sub = "", left = false) => { const p = clamp(Number(pct) || 0, 0, 100), bad = left ? p < 10 : p > 90, warn = left ? p < 25 : p > 75;
    return `<div class="meter"><div class="top-row"><b>${pct == null ? "—" : Math.round(p) + "%"}</b><span>${esc(label)}</span></div><div class="bar ${bad ? "bad" : warn ? "warn" : ""}"><i style="width:${p}%"></i></div>${sub ? `<span class="faint small">${esc(sub)}</span>` : ""}</div>`; };
  const sw = (id, on, label) => `<label class="sw"><input type="checkbox" id="${id}" ${on ? "checked" : ""} aria-label="${esc(label)}"><span></span></label>`;
  const seg = (items, value, attr) => `<div class="seg" role="group">${items.map(([k, n]) => `<button type="button" ${attr}="${esc(k)}" aria-pressed="${String(value) === String(k)}">${esc(n)}</button>`).join("")}</div>`;
  const set = (title, hint, ctrl) => `<div class="set"><div class="lb"><b>${esc(title)}</b>${hint ? `<small>${esc(hint)}</small>` : ""}</div><div class="ct">${ctrl}</div></div>`;
  const setting = (section, key, value) => api("/api/settings", "POST", { section, key, value });
  function subtabs(el, items, cur, onPick) {
    const box = document.createElement("div"); box.className = "subtabs"; box.setAttribute("role", "tablist");
    box.innerHTML = items.map(([k, n]) => `<button type="button" role="tab" data-st="${k}" aria-pressed="${k === cur}">${esc(n)}</button>`).join("");
    box.onclick = (e) => { const b = e.target.closest("[data-st]"); if (b) onPick(b.dataset.st); };
    el.appendChild(box);
    return box;
  }
  const range = (id, min, max, v, label) => `<input type="range" id="${id}" min="${min}" max="${max}" value="${v}" style="--v:${((v - min) / (max - min)) * 100}%" aria-label="${esc(label)}">`;
  function bindRange(el) { $$("input[type=range]", el).forEach((r) => r.addEventListener("input", () => r.style.setProperty("--v", `${((r.value - r.min) / (r.max - r.min)) * 100}%`))); }
  /** A tiny line chart of the last values. */
  function spark(vals, max = 100) {
    if (!vals || vals.length < 2) return "";
    const w = 200, h = 34, pts = vals.map((v, i) => `${(i / (vals.length - 1)) * w},${h - (clamp(v, 0, max) / max) * (h - 4) - 2}`).join(" ");
    return `<svg class="spark" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none" aria-hidden="true"><polyline points="${pts}" fill="none" stroke="rgb(var(--a-rgb))" stroke-width="1.6" vector-effect="non-scaling-stroke"/></svg>`;
  }
  const HIST = { cpu: [], ram: [] };
  function remember() { const s = S.hud?.sys; if (!s) return; HIST.cpu.push(s.cpu); HIST.ram.push(s.ram_pct); if (HIST.cpu.length > 40) { HIST.cpu.shift(); HIST.ram.shift(); } }

  /* ====================================================================== HOME
   * A greeting with the time, the core, and the widgets you chose — all changed live in «Персонализация». */
  const QUICK = ["Что ты умеешь?", "Какой план на сегодня?", "Узнай курс доллара", "Включи режим работы", "Что на экране?", "Покажи историю буфера"];
  const SHAPES = [["auto", "По цвету"], ["rings", "Кольца"], ["dots", "Точки"], ["grid", "Сетка"], ["shield", "Щит"], ["orbits", "Орбиты"]];
  const LAZY = { cal: null, calAt: 0, notes: null, notesAt: 0, games: null, gamesAt: 0 };
  async function lazy(key, url, pick, ttl = 300000) {
    if (Date.now() - LAZY[key + "At"] < ttl) return;
    LAZY[key + "At"] = Date.now();
    try { LAZY[key] = pick(await api(url)); } catch { LAZY[key] = null; }
    const b = $(`[data-hc]`); if (b) paintWidgets();
  }
  const HOME_CARDS = {
    vitals: { title: "Компьютер", icon: "cpu", html: () => {
      const h = S.hud || {}, s = h.sys || {}, g = h.gpu;
      return `<div class="vitals">${meter("процессор", s.cpu, s.cores ? `${s.cores} ядер` : "")}${meter("память", s.ram_pct, s.ram_total ? `${num(s.ram_used, 1)} из ${num(s.ram_total)} ГБ` : "")}${meter("видео", g ? g.util : null, g ? `${num(g.temp)}°C` : "нет данных")}</div>${spark(HIST.cpu)}`;
    } },
    today: { title: "Сегодня", icon: "check", html: () => {
      const tasks = (S.state?.tasks || []).filter((t) => !t.done).slice(0, 5), rem = (S.state?.reminders || []).slice(0, 3);
      const rows = tasks.map((t) => `<div class="row"><button class="check" data-done="${esc(t.id)}" aria-label="Готово: ${esc(t.text)}">${svg("check")}</button><span class="grow ell">${esc(t.text)}</span>${t.due ? `<span class="tag">${esc(hm(t.due))}</span>` : ""}</div>`).join("")
        + rem.map((r) => `<div class="row">${svg("bolt")}<span class="grow ell">${esc(r.text || "")}</span><span class="tag a">${esc(hm(r.at))}</span></div>`).join("");
      return rows ? `<div class="rows">${rows}</div>` : empty("Дел на сегодня нет", "Скажите «добавь дело …»");
    } },
    weather: { title: "Погода", icon: "sun", html: () => {
      const w = S.hud?.weather; if (!w || w.temp == null) return empty("Нет данных", "Укажите город в настройках");
      return `<div class="wx"><span class="ico">${(JV.WX || {})[w.icon] || "☀️"}</span><div><div class="big">${num(w.temp)}°</div><div class="muted">${esc(w.city)} · ${esc(w.text || "")}</div></div><div class="right small muted">ветер ${num(w.wind)} м/с<br>влажность ${num(w.hum)}%</div></div>
        <div class="days">${(w.days || []).slice(0, 4).map((d) => `<div>${esc(new Date(d.date).toLocaleDateString("ru-RU", { weekday: "short" }))}<b>${(JV.WX || {})[d.icon] || ""} ${num(d.max)}°</b>${num(d.min)}°</div>`).join("")}</div>`;
    } },
    groq: { title: "Groq", icon: "bolt", html: () => {
      const q = S.groq; if (!q) return empty("Загружаю…");
      if (!q.has_key) return `${empty("Нет ключа Groq", "Без него Джарвис отвечает только на простые команды")}<button class="btn pri" data-go="groq">Вставить ключ</button>`;
      const l = q.limits || {}, rr = +l["remaining-requests"], lr = +l["limit-requests"], rt = +l["remaining-tokens"], lt = +l["limit-tokens"];
      return `<div class="kv"><span>Основная модель</span><b class="ell">${esc(q.roles?.main || "")}</b></div>
        ${lr ? meter("запросов в минуту осталось", (rr / lr) * 100, `${num(rr)} из ${num(lr)}`, true) : ""}
        ${lt ? `<div style="height:8px"></div>${meter("токенов в минуту осталось", (rt / lt) * 100, `${num(rt)} из ${num(lt)}`, true)}` : `<p class="note">Лимиты появятся после первого вопроса Groq.</p>`}
        <div style="margin-top:12px"><button class="btn sm" data-go="groq">${svg("bolt")}Открыть Groq</button></div>`;
    } },
    net: { title: "Сеть и питание", icon: "wifi", html: () => {
      const h = S.hud || {}, b = h.battery, w = h.wifi, n = h.net;
      return `<div class="kv"><span>Wi-Fi</span><b>${esc(w?.ssid || "нет")} ${w?.signal != null ? `· ${w.signal}%` : ""}</b></div>
        <div class="kv"><span>Пинг</span><b>${h.ping != null ? `${num(h.ping)} мс` : "—"}</b></div>
        <div class="kv"><span>Сеть</span><b>↓ ${n ? gb(n.down) + "/с" : "—"} · ↑ ${n ? gb(n.up) + "/с" : "—"}</b></div>
        <div class="kv"><span>Батарея</span><b>${b ? `${b.pct}%${b.plugged ? " · заряжается" : ""}` : "нет"}</b></div>`;
    } },
    disk: { title: "Диски", icon: "disk", html: () => (S.hud?.disks || []).map((d) => meter(`${d.name} · свободно ${num(d.free, 0)} ГБ`, d.pct)).join("<div style='height:10px'></div>") || empty("Нет данных") },
    calendar: { title: "Календарь", icon: "cal", html: () => {
      lazy("cal", "/api/calendar?days=3", (r) => r.events || []);
      const ev = LAZY.cal || [];
      return ev.length ? `<div class="rows">${ev.slice(0, 5).map((e) => `<div class="row">${svg("cal")}<div class="grow"><span class="t ell">${esc(e.title)}</span><span class="s">${esc(e.all_day ? new Date(e.start).toLocaleDateString("ru-RU", { weekday: "short", day: "numeric", month: "short" }) : new Date(e.start).toLocaleString("ru-RU", { weekday: "short", hour: "2-digit", minute: "2-digit" }))}</span></div></div>`).join("")}</div>` : empty("Событий нет", "Подключите календарь во вкладке «Связь»");
    } },
    notes: { title: "Заметки", icon: "note", html: () => {
      lazy("notes", "/api/notes/list", (r) => r.items || [], 60000);
      const n = LAZY.notes || [];
      return n.length ? `<div class="rows">${n.slice(0, 4).map((x) => `<div class="row">${svg("note")}<span class="grow ell">${esc(x.text || "Фото")}</span><span class="faint small">${esc(String(x.time).slice(5, 16))}</span></div>`).join("")}</div>` : empty("Заметок нет", "Скажите «запиши заметку …»");
    } },
    quick: { title: "Быстрые команды", icon: "bolt", html: () => `<div class="qgrid">${[["sun", "Погода"], ["check", "Какой план на сегодня?"], ["globe", "Узнай курс доллара"], ["eye", "Что на экране?"], ["music", "Включи музыку"], ["monitor", "Самопрезентация"]].map(([i, q]) => `<button class="qbtn" data-q="${esc(q)}">${svg(i)}<span>${esc(q)}</span></button>`).join("")}</div>` },
    media: { title: "Музыка", icon: "music", html: () => `<div class="line" style="justify-content:center"><button class="btn icon" data-q="предыдущий трек" title="Назад">${svg("prev")}</button><button class="btn icon pri" data-q="пауза" title="Пауза">${svg("pause")}</button><button class="btn icon" data-q="следующий трек" title="Дальше">${svg("next")}</button></div>
      <div class="chips" style="margin-top:12px;justify-content:center">${["музыку для работы", "что-нибудь спокойное", "уютный вечер"].map((x) => `<button class="chip" data-q="${x === "уютный вечер" ? x : "включи " + x}">${esc(x)}</button>`).join("")}</div>` },
    games: { title: "Игры", icon: "game", html: () => {
      lazy("games", "/api/games", (r) => (r.top || []).length ? r.top : (r.all || []).slice(0, 4));
      const g = LAZY.games || [];
      return g.length ? `<div class="rows">${g.slice(0, 4).map((x) => `<div class="row">${svg("game")}<span class="grow ell">${esc(x.name)}</span><button class="btn sm" data-play="${esc(x.name)}">${svg("play")}</button></div>`).join("")}</div>` : empty("Игр нет");
    } },
    clip: { title: "Буфер обмена", icon: "clip", html: () => (S.plus?.clip || []).length ? `<div class="rows">${S.plus.clip.slice(0, 4).map((t, i) => `<div class="row"><span class="grow ell" title="${esc(t)}">${esc(t)}</span><button class="btn sm" data-clipi="${i}">${svg("copy")}</button></div>`).join("")}</div>` : empty("Пусто", "Скопируйте текст") },
    clock: { title: "Часы", icon: "clock", html: () => { const d = new Date(); return `<div class="clock-big">${d.toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit" })}</div><div class="muted" style="text-align:center">${d.toLocaleDateString("ru-RU", { weekday: "long", day: "numeric", month: "long" })}</div>`; } },
  };
  P.clock = "M12 21a9 9 0 100-18 9 9 0 000 18zM12 7v5l3 2";
  function greet() {
    const h = new Date().getHours(), name = S.state?.settings?.assistant?.user_name || "";
    const part = h < 5 ? "Доброй ночи" : h < 12 ? "Доброе утро" : h < 18 ? "Добрый день" : "Добрый вечер";
    return `${part}${name ? ", " + name : ""}`;
  }
  /* ---------- the home screen: only Jarvis (the sphere) in the middle; widgets are panels around it, placed in «Персонализация» ---------- */
  const HUD_PRESETS = [
    ["solo", "Только Джарвис", { l: 0, r: 0, b: 0 }],
    ["corners", "По углам", { l: 2, r: 2, b: 0 }],
    ["hud", "HUD по бокам", { l: 3, r: 3, b: 0 }],
    ["ring", "Кольцо", { l: 3, r: 3, b: 2 }],
    ["dock", "Панель снизу", { l: 0, r: 0, b: 4 }],
    ["left", "Слева", { l: 3, r: 0, b: 0 }],
    ["right", "Справа", { l: 0, r: 3, b: 0 }],
  ];
  const SLOT_NAMES = { l: "Слева", r: "Справа", b: "Снизу" };
  const SLOT_DEFAULTS = { l: ["vitals", "today", "weather"], r: ["groq", "net", "quick"], b: ["clock", "weather", "vitals", "media"] };
  const PANELS = [["glass", "Стекло"], ["hud", "HUD-рамка"], ["flat", "Плотные"]];
  const BGS = [["hud", "HUD-сетка"], ["aurora", "Сияние"], ["clean", "Чистый"]];
  const CORE_SIZES = [["s", "S"], ["m", "M"], ["l", "L"], ["xl", "XL"]];
  const presetOf = () => HUD_PRESETS.find((p) => p[0] === PREFS.hud) || HUD_PRESETS[0];
  /** The widget in every slot of the chosen preset; empty slots get a sensible default once, and the user's own choice (even «пусто» = "") is kept. */
  function slotsOf() {
    const n = presetOf()[2], S2 = (PREFS.slots = PREFS.slots || {});
    const out = {};
    for (const side of ["l", "r", "b"]) {
      const arr = (S2[side] = Array.isArray(S2[side]) ? S2[side] : []);
      for (let i = 0; i < n[side]; i++) if (arr[i] === undefined) arr[i] = SLOT_DEFAULTS[side][i] || "";
      out[side] = arr.slice(0, n[side]).map((id) => (HOME_CARDS[id] ? id : ""));
    }
    return out;
  }
  function panelHtml(id) {
    const c = HOME_CARDS[id];
    return c ? `<section class="hp"><div class="hp-h">${svg(c.icon)}<span>${esc(c.title)}</span></div><div class="hp-b" data-hc="${id}">${c.html()}</div></section>` : "";
  }
  function paintWidgets() {
    const sl = slotsOf();
    for (const side of ["l", "r", "b"]) { const box = $(`#hz-${side}`); if (box) box.innerHTML = sl[side].map(panelHtml).join(""); }
  }
  function lastExchange() {
    const me = [...S.log].reverse().find((m) => m.who === "me"), jv = [...S.log].reverse().find((m) => m.who === "jv");
    return { me, jv };
  }
  function renderHome(el) {
    const { me, jv } = lastExchange(), n = presetOf()[2];
    el.innerHTML = `<div class="hz pre-${presetOf()[0]} ${n.b ? "hasb" : ""} pn-${PREFS.panel || "glass"} bg-${PREFS.bgfx || "hud"} cs-${PREFS.coreSize || "l"} ${PREFS.bar === false ? "nobar" : ""}">
      <div class="hz-bg" aria-hidden="true"><i></i><i></i><i></i></div>
      <div class="hz-core"><div class="core-wrap ${PREFS.core === "neural" ? "neural" : ""}" id="coreWrap"></div></div>
      <div class="hz-ui">
        <div class="hz-side l" id="hz-l"></div><div class="hz-side r" id="hz-r"></div>
        <div class="hz-b n${n.b}" id="hz-b"></div>
        <div class="hz-bar">
          <div class="core-state" id="coreState">${esc(stateText())}</div>
          <div class="heard" id="heard">${me ? "Вы: " + esc(me.text) : ""}</div>
          <div class="said" id="said">${jv ? esc(jv.text) + (jv.secs != null ? `<span class="secs">${secsTxt(jv.secs)}</span>` : "") : ""}</div>
          <form class="ask" id="askForm"><input id="askIn" type="text" placeholder="Напишите Джарвису…" aria-label="Команда" autocomplete="off"><button class="btn pri" type="submit" aria-label="Отправить">${svg("send")}</button></form>
        </div>
      </div>
      <button class="btn icon ghost hz-tune" id="studioBtn" title="Персонализация: виджеты, фон, ядро" aria-label="Персонализация">${svg("star")}</button>
    </div>`;
    paintWidgets();
    $("#coreWrap").appendChild(coreCanvas());
    $("#askForm").onsubmit = (e) => { e.preventDefault(); const v = $("#askIn").value; $("#askIn").value = ""; sendText(v); };
    $("#studioBtn").onclick = openStudio;
    el.onclick = async (e) => {
      const q = e.target.closest("[data-q]"); if (q) return q.dataset.q === "Самопрезентация" ? JVStage && JVStage.open() : sendText(q.dataset.q);
      const g = e.target.closest("[data-go]"); if (g) return go(g.dataset.go);
      const p = e.target.closest("[data-play]"); if (p) { const r = await api("/api/games/launch", "POST", { name: p.dataset.play }).catch((er) => ({ reply: er.message })); return toast(r.reply || "Запускаю"); }
      const c = e.target.closest("[data-clipi]"); if (c) { await api("/api/plus", "POST", { kind: "clip_copy", i: Number(c.dataset.clipi) }); return toast("Скопировано"); }
      const d = e.target.closest("[data-done]"); if (d) { d.classList.add("on"); await api(`/api/tasks/${d.dataset.done}`, "PATCH", { done: true }).catch((er) => toast(er.message)); pollSlow(); }
    };
  }
  tab({ id: "home", title: "Главная", sub: "Джарвис: что он слышит, использует и отвечает", icon: "home", render: renderHome,
    onHud() {
      remember();
      $$("[data-hc]").forEach((b) => { const id = b.dataset.hc; if (HOME_CARDS[id] && !["quick", "media"].includes(id)) b.innerHTML = HOME_CARDS[id].html(); });
    },
    onMsg() {
      const { me, jv } = lastExchange(), h = $("#heard"), s = $("#said");
      if (h && me) h.textContent = "Вы: " + me.text;
      if (s && jv) s.innerHTML = esc(jv.text) + (jv.secs != null ? `<span class="secs">${secsTxt(jv.secs)}</span>` : "");
    },
    onData() { this.onHud(); },
  });

  /* ---------- «Персонализация»: the layout of the widgets around Jarvis, the core, the panels, the background — all live ---------- */
  const miniHud = (n) => `<i class="mh"><b class="c"></b>${["l", "r"].map((s) => `<span class="${s}">${"<s></s>".repeat(n[s])}</span>`).join("")}<em>${"<s></s>".repeat(n.b)}</em></i>`;
  function studioHtml() {
    const sl = slotsOf(), shape = PREFS.shape || "auto", cur = presetOf()[0];
    const pick = (side, i) => `<label class="slot-row"><span>${SLOT_NAMES[side]} ${sl[side].length > 1 ? i + 1 : ""}</span><select data-slot="${side}:${i}" aria-label="${SLOT_NAMES[side]} ${i + 1}"><option value="">— пусто —</option>${Object.entries(HOME_CARDS).map(([k, c]) => `<option value="${k}" ${sl[side][i] === k ? "selected" : ""}>${esc(c.title)}</option>`).join("")}</select></label>`;
    const slotRows = ["l", "r", "b"].map((s) => sl[s].map((_, i) => pick(s, i)).join("")).join("");
    return `<div class="studio-h"><b>Персонализация</b><button class="btn icon ghost" id="stClose" aria-label="Закрыть">${svg("x")}</button></div>
      <div class="st-sec"><div class="section-t">Где стоят виджеты вокруг Джарвиса</div><div class="lay-pick">${HUD_PRESETS.map(([k, n, c]) => `<button class="lay-opt ${cur === k ? "on" : ""}" data-hud="${k}">${miniHud(c)}${esc(n)}</button>`).join("")}</div></div>
      <div class="st-sec"><div class="section-t">Что в каждом месте</div>${slotRows || `<p class="note">Сейчас на главной только Джарвис. Выберите расстановку выше, и здесь появятся места для виджетов.</p>`}</div>
      <div class="st-sec"><div class="section-t">Ядро</div>
        ${set("Вид", "", seg([["neural", "Нейро-сфера"], ["globe", "Глобус"], ["sphere", "Шар"]], PREFS.core || "neural", "data-core"))}
        ${set("Размер", "", seg(CORE_SIZES, PREFS.coreSize || "l", "data-csize"))}
        ${PREFS.core === "neural" ? "" : set("Фигура вокруг", "", `<select id="stShape" aria-label="Фигура">${SHAPES.map(([k, n]) => `<option value="${k}" ${shape === k ? "selected" : ""}>${n}</option>`).join("")}</select>`)}
        <div class="swatches" style="margin-top:6px">${ACCENTS.map((a) => `<button class="swatch" data-acc="${a.id}" style="background:${a.a}" aria-pressed="${PREFS.accent === a.id}" title="${esc(a.name)}" aria-label="${esc(a.name)}"></button>`).join("")}</div></div>
      <div class="st-sec"><div class="section-t">Вид панелей и фон</div>
        ${set("Панели", "", seg(PANELS, PREFS.panel || "glass", "data-panel"))}
        ${set("Фон", "", seg(BGS, PREFS.bgfx || "hud", "data-bgfx"))}
        ${set("Строка ввода внизу", "", seg([["1", "Есть"], ["0", "Нет"]], PREFS.bar === false ? "0" : "1", "data-bar"))}
        ${set("Эффект", "", seg([["", "Нет"], ["snow", "Снег"], ["stars", "Звёзды"]], S.plus?.fx || "", "data-fx"))}
        <p class="note">Картинка или видео на фон, прозрачность окна — в Настройках → «Внешний вид».</p></div>
      <div class="st-sec"><button class="btn ghost" id="stReset">${svg("refresh")}Вернуть как было</button></div>`;
  }
  function openStudio() {
    let d = $("#studio");
    if (!d) { d = document.createElement("aside"); d.id = "studio"; d.className = "studio"; d.setAttribute("aria-label", "Персонализация"); document.body.appendChild(d); d.addEventListener("click", studioClick); d.addEventListener("change", studioChange); }
    d.innerHTML = studioHtml(); d.hidden = false; requestAnimationFrame(() => d.classList.add("on"));
  }
  function applyStudio(core = true) {
    savePrefs(); applyAccent();
    if (current === "home") { if (core) renderHome($("#view")); else paintWidgets(); }
    const d = $("#studio"); if (d && !d.hidden) { const y = d.scrollTop; d.innerHTML = studioHtml(); d.scrollTop = y; }
  }
  async function studioClick(e) {
    const t = (sel) => e.target.closest(sel);
    if (t("#stClose")) { const d = $("#studio"); d.classList.remove("on"); setTimeout(() => { d.hidden = true; }, 200); return; }
    let b;
    if ((b = t("[data-hud]"))) PREFS.hud = b.dataset.hud;
    else if ((b = t("[data-core]"))) PREFS.core = b.dataset.core;
    else if ((b = t("[data-csize]"))) PREFS.coreSize = b.dataset.csize;
    else if ((b = t("[data-panel]"))) PREFS.panel = b.dataset.panel;
    else if ((b = t("[data-bgfx]"))) PREFS.bgfx = b.dataset.bgfx;
    else if ((b = t("[data-bar]"))) PREFS.bar = b.dataset.bar === "1";
    else if ((b = t("[data-acc]"))) { PREFS.accent = b.dataset.acc; setting("ui", "accent", accent().a).catch(() => {}); }
    else if ((b = t("[data-fx]"))) { const r = await api("/api/ui/look", "POST", { fx: b.dataset.fx }).catch(() => null); if (r) { S.plus = { ...(S.plus || {}), ...r }; applyFx(r.fx); } }
    else if (t("#stReset")) { if (!(await ask({ title: "Вернуть вид как было?", yes: "Вернуть" }))) return; Object.assign(PREFS, { hud: "solo", slots: null, core: "neural", shape: "auto", coreSize: "l", panel: "glass", bgfx: "hud", bar: true, accent: "cyan" }); }
    else return;
    applyStudio();
  }
  function studioChange(e) {
    if (e.target.id === "stShape") { PREFS.shape = e.target.value; applyStudio(); return; }
    const s = e.target.dataset && e.target.dataset.slot;
    if (s) { const [side, i] = s.split(":"); (PREFS.slots[side] = PREFS.slots[side] || [])[+i] = e.target.value; applyStudio(false); }
  }

  /* ---------- the neural sphere: web/jarvis_neural_core.html inside the window (an iframe), fed with what Jarvis really does ---------- */
  const NEURAL = { frame: null, ready: false, timer: 0, levelAt: 0 };
  const neuralPost = (msg) => { if (NEURAL.ready && NEURAL.frame && NEURAL.frame.isConnected && !document.hidden) NEURAL.frame.contentWindow.postMessage(msg, location.origin); };
  function neuralLevel(v) { const t = performance.now(); if (t - NEURAL.levelAt > 90) { NEURAL.levelAt = t; neuralPost({ jv: "level", v: Math.min(1, v / 1400) }); } }
  addEventListener("message", (e) => { if (e.origin === location.origin && e.data && e.data.jv === "ready" && NEURAL.frame && e.source === NEURAL.frame.contentWindow) { NEURAL.ready = true; clearTimeout(NEURAL.timer); } });
  function neuralCore() {
    const f = document.createElement("iframe");
    f.className = "neural-frame"; f.title = "Нейро-сфера Джарвиса"; f.src = QUIET.on ? "about:blank" : "/neural?embed=1";
    Object.assign(NEURAL, { frame: f, ready: false });
    clearTimeout(NEURAL.timer);
    NEURAL.timer = setTimeout(() => {                 // the page needs the internet for its 3D library: without it the old globe is shown
      if (NEURAL.ready || !f.isConnected || QUIET.on) return;
      const wrap = f.parentElement; if (!wrap) return;
      wrap.classList.remove("neural"); wrap.replaceChildren(globeCanvas());
      toast("Нейро-сфера не загрузилась (нужен интернет). Показываю глобус.");
    }, 9000);
    if (window.JarvisCore) JarvisCore.setVisible(false);
    return f;
  }
  const coreCanvas = () => (PREFS.core === "neural" ? neuralCore() : globeCanvas());

  let CORE = null;
  function globeCanvas() {
    if (!CORE) { CORE = document.createElement("canvas"); CORE.id = "orb"; CORE.setAttribute("aria-label", "Ядро Джарвиса"); }
    setTimeout(() => {
      if (window.JarvisCore && !CORE.dataset.mounted) { JarvisCore.mount(CORE); CORE.dataset.mounted = "1"; applyAccent(); }
      if (window.JarvisCore) { JarvisCore.setVisible(true); JarvisCore.set({ status: S.status, sys: S.hud?.sys || null, gpu: S.hud?.gpu || null }); dispatchEvent(new Event("resize")); }
    }, 0);
    return CORE;
  }

  /* ====================================================================== CONVERSATION */
  function md(text) {   // a little formatting: code blocks, inline code, bold, links
    let t = esc(text);
    t = t.replace(/```(\w*)\n([\s\S]*?)```/g, (_, _l, c) => `<pre>${c}</pre>`);
    t = t.replace(/`([^`\n]+)`/g, "<code>$1</code>").replace(/\*\*([^*\n]+)\*\*/g, "<b>$1</b>");
    t = t.replace(/(https?:\/\/[^\s<]+)/g, '<a href="$1" target="_blank" rel="noopener">$1</a>');
    return t;
  }
  function msgHtml(m, i) {
    const src = m.source && !["окно", "текст"].includes(m.source) ? `<span class="tag">${esc(m.source)}</span>` : "";
    return `<div class="msg ${m.who === "me" ? "me" : ""}">${md(m.text)}<div class="meta">${src}${m.secs != null ? `<span>${secsTxt(m.secs)}</span>` : ""}${m.who === "jv"
      ? `<button data-copy="${i}" title="Копировать">${svg("copy")}</button>${i === S.log.length - 1 ? `<button data-rate="1" title="Хороший ответ">${svg("thumbup")}</button><button data-rate="-1" title="Плохой ответ: Джарвис учится">${svg("thumbdown")}</button>` : ""}` : ""}</div></div>`;
  }
  tab({ id: "chat", title: "Разговор", sub: "Всё, что вы говорили Джарвису, и его ответы", icon: "chat",
    async render(el) {
      el.innerHTML = `<div class="chat"><div class="msgs" id="msgs" aria-live="polite"></div>
        <form class="composer" id="chatForm"><div class="line"><textarea id="chatIn" rows="1" placeholder="Команда или вопрос. Enter — отправить, Shift+Enter — новая строка" aria-label="Сообщение"></textarea>
        <button class="btn icon mic" type="button" id="chatMic" title="Сказать голосом">${svg("mic")}</button><button class="btn pri" type="submit">${svg("send")}Отправить</button></div>
        <div class="chips">${QUICK.slice(0, 4).map((q) => `<button type="button" class="chip" data-q="${esc(q)}">${esc(q)}</button>`).join("")}</div></form></div>`;
      if (!S.log.length) await loadHistory();
      this.onMsg(el);
      const inp = $("#chatIn");
      inp.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); $("#chatForm").requestSubmit(); } });
      $("#chatForm").onsubmit = (e) => { e.preventDefault(); const v = inp.value; inp.value = ""; sendText(v); };
      $("#chatMic").onclick = () => api("/api/listen", "POST").catch((er) => toast(er.message));
      el.onclick = async (e) => {
        const q = e.target.closest("[data-q]"); if (q) return sendText(q.dataset.q);
        const c = e.target.closest("[data-copy]"); if (c) { await navigator.clipboard.writeText(S.log[Number(c.dataset.copy)].text).catch(() => {}); return toast("Скопировано"); }
        const r = e.target.closest("[data-rate]"); if (r) { await api("/api/feedback", "POST", { rating: r.dataset.rate }).catch((er) => toast(er.message)); toast(r.dataset.rate === "1" ? "Спасибо!" : "Понял, запомню и исправлюсь"); }
      };
      inp.focus();
    },
    onMsg() {
      const box = $("#msgs"); if (!box) return;
      box.innerHTML = S.log.length ? S.log.map(msgHtml).join("") : empty("Пока тихо", "Скажите «Джарвис» или напишите ниже");
      box.scrollTop = box.scrollHeight;
    },
  });

  /* ---------- start ---------- */
  window.JV = { $, $$, esc, num, clamp, gb, hm, plural, api, toast, ask, busy, svg, card, empty, meter, sw, seg, set, setting, subtabs, range, bindRange, spark,
    tab, go, S, PREFS, savePrefs, ACCENTS, accent, applyAccent, openStudio, applyFx, applyBackground, sendText, pollHud, pollSlow, pollGroq, HOME_CARDS, md, secsTxt, HIST };
  window.addEventListener("DOMContentLoaded", async () => {
    shell(); bindK(); applyAccent();
    document.body.addEventListener("paste", pasteImage);
    connect();
    await Promise.all([pollSlow(), pollHud(), pollGroq(), loadHistory()]);
    applyBackground();
    const want = (location.hash.match(/^#\/(\w+)/) || [])[1];
    go(TABS.some((t) => t.id === want) ? want : "home");
    setInterval(pollHud, 2500); setInterval(pollSlow, 15000); setInterval(pollGroq, 30000);
    setInterval(applyBackground, 15000);
    if (S.v3 && S.v3.onboarded === false && window.JVSetup) setTimeout(() => JVSetup.open(), 600);
    if (window.JVStage) JVStage.sync();
  });

  /* Ctrl+V of a picture: into the open note box, or into the screenshot gallery from anywhere else. */
  function pngOf(blob) {
    return new Promise((ok, bad) => {
      const r = new FileReader();
      r.onload = () => {
        if (blob.type === "image/png") return ok(r.result);
        const img = new Image();
        img.onload = () => { const c = document.createElement("canvas"); c.width = img.naturalWidth; c.height = img.naturalHeight; c.getContext("2d").drawImage(img, 0, 0); ok(c.toDataURL("image/png")); };
        img.onerror = bad; img.src = r.result;
      };
      r.onerror = bad; r.readAsDataURL(blob);
    });
  }
  async function pasteImage(e) {
    const item = [...(e.clipboardData?.items || [])].find((i) => i.type.startsWith("image/"));
    if (!item) return;
    const noteBox = e.target.closest && e.target.closest("[data-note-box]");
    if (!noteBox && e.target.matches && e.target.matches("input, textarea")) return;
    e.preventDefault();
    try {
      const data = await pngOf(item.getAsFile());
      if (noteBox) { S.notePhoto = data; toast("Фото прикреплено к заметке"); const i = noteBox.querySelector("input"); if (i) i.placeholder = "📎 Фото готово. Подпись:"; }
      else { const r = await api("/api/shots", "POST", { image: data }); toast("В галерее: " + r.name); }
    } catch (err) { toast(err.message || "Не получилось вставить картинку"); }
  }
  JV.pngOf = pngOf;
})();
