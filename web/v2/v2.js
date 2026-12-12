/* Джарвис 2.0 — главный экран: сфера, что услышал и кто думал, 4 виджета, строка команд; всё остальное в панели справа.
   Данные только настоящие: /api/state, /api/v2/home, /api/v3, /api/history, /api/connections, /api/goals и события /ws. */
(() => {
  "use strict";

  /* ---------- мелочи ---------- */
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => [...r.querySelectorAll(s)];
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
  const plural = (n, a, b, c) => { const m = Math.abs(n) % 100, k = m % 10; return m > 10 && m < 20 ? c : k > 1 && k < 5 ? b : k === 1 ? a : c; };
  const hhmm = (t) => (t || "").slice(11, 16);
  const dayLabel = (t) => {
    if (!t) return "";
    const d = new Date(t.replace(" ", "T")), now = new Date(), y = new Date(now - 864e5);
    const same = (a, b) => a.toDateString() === b.toDateString();
    return same(d, now) ? "сегодня" : same(d, y) ? "вчера" : d.toLocaleDateString("ru-RU", { day: "numeric", month: "short" });
  };

  async function api(path, method = "GET", body) {
    const opt = { method, headers: {} };
    if (method !== "GET") { opt.headers["Content-Type"] = "application/json"; opt.headers["X-Jarvis"] = "1"; }
    if (body !== undefined) opt.body = JSON.stringify(body);
    const r = await fetch(path, opt);
    const ct = r.headers.get("content-type") || "";
    const data = ct.includes("json") ? await r.json() : await r.text();
    if (!r.ok) throw Object.assign(new Error((data && (data.error || data.message || data.reply)) || r.statusText || "ошибка"), { status: r.status });
    return data;
  }
  const setting = (section, key, value) => api("/api/settings", "POST", { section, key, value });

  const ICONS = {
    gear: "M12 15a3 3 0 100-6 3 3 0 000 6zM19.4 15a1.7 1.7 0 00.3 1.8l.1.1a2 2 0 11-2.8 2.8l-.1-.1a1.7 1.7 0 00-1.8-.3 1.7 1.7 0 00-1 1.5V21a2 2 0 11-4 0v-.1a1.7 1.7 0 00-1.1-1.5 1.7 1.7 0 00-1.8.3l-.1.1a2 2 0 11-2.8-2.8l.1-.1a1.7 1.7 0 00.3-1.8 1.7 1.7 0 00-1.5-1H3a2 2 0 110-4h.1a1.7 1.7 0 001.5-1.1 1.7 1.7 0 00-.3-1.8l-.1-.1a2 2 0 112.8-2.8l.1.1a1.7 1.7 0 001.8.3H9a1.7 1.7 0 001-1.5V3a2 2 0 114 0v.1a1.7 1.7 0 001 1.5 1.7 1.7 0 001.8-.3l.1-.1a2 2 0 112.8 2.8l-.1.1a1.7 1.7 0 00-.3 1.8V9a1.7 1.7 0 001.5 1H21a2 2 0 110 4h-.1a1.7 1.7 0 00-1.5 1z",
    mic: "M12 3a3 3 0 00-3 3v6a3 3 0 006 0V6a3 3 0 00-3-3zM5 11a7 7 0 0014 0M12 18v3",
    x: "M6 6l12 12M18 6L6 18",
    check: "M4 12l5 5L20 6",
    trash: "M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13",
    play: "M7 4l13 8-13 8z",
    spark: "M12 3v4M12 17v4M3 12h4M17 12h4M6 6l2.5 2.5M15.5 15.5L18 18M6 18l2.5-2.5M15.5 8.5L18 6",
  };
  const svg = (n) => `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${ICONS[n]}"/></svg>`;
  $$("[data-ico]").forEach((el) => { el.innerHTML = svg(el.dataset.ico); });

  function toast(text, kind = "info") {
    const box = $("#toasts");
    while (box.children.length >= 3) box.firstElementChild.remove();
    const t = document.createElement("div");
    t.className = `toast t-${kind}`;
    t.innerHTML = `${esc(text)}<div class="toast-timer"></div>`;
    box.append(t);
    setTimeout(() => t.remove(), 4000);
  }

  function confirmBox({ title, text = "", yes = "Да", danger = false }) {
    return new Promise((done) => {
      const m = $("#modal"), c = $("#modalCard");
      c.innerHTML = `<div class="t-card">${esc(title)}</div>${text ? `<div class="t-body muted">${esc(text)}</div>` : ""}
        <div class="row" style="justify-content:flex-end"><button class="btn btn-ghost" data-a="no" type="button">Отмена</button>
        <button class="btn ${danger ? "btn-danger" : "btn-primary"}" data-a="yes" type="button">${esc(yes)}</button></div>`;
      m.classList.add("is-open");
      const close = (v) => { m.classList.remove("is-open"); m.onclick = null; done(v); };
      m.onclick = (e) => { const a = e.target.closest("[data-a]"); if (a) close(a.dataset.a === "yes"); else if (e.target === m) close(false); };
      $("[data-a=yes]", c).focus();
    });
  }

  async function busy(btn, fn) {
    if (btn) btn.disabled = true;
    try { return await fn(); } catch (e) { toast(e.message || "Не получилось", "bad"); } finally { if (btn) btn.disabled = false; }
  }

  /* ---------- что знаем о Джарвисе ---------- */
  const S = { state: null, home: null, v3: null, conn: null, status: "starting", online: false, panel: null, tab: {} };
  const STATUS = { starting: "Запускаюсь", listening: "Жду «Джарвис»", recording: "Слушаю", thinking: "Думаю", speaking: "Говорю", taping: "Идёт запись" };
  const PROVIDER = { groq: "Groq", gemini: "Gemini", openrouter: "OpenRouter", mistral: "Mistral", deepseek: "DeepSeek", openai: "OpenAI", xai: "xAI", anthropic: "Anthropic", telegram_bot: "Telegram-бот" };

  const load = {
    state: () => api("/api/state").then((d) => { S.state = d; }),
    home: () => api("/api/v2/home").then((d) => { S.home = d; }),
    v3: () => api("/api/v3").then((d) => { S.v3 = d; }),
    conn: () => api("/api/connections").then((d) => { S.conn = d; }).catch(() => {}),
    center: () => api("/api/j3/center").then((d) => { S.center = d; }),
  };
  const timers = {};
  function refresh(...what) {          // события приходят пачками: перечитать один раз через полсекунды
    for (const w of what) {
      clearTimeout(timers[w]);
      timers[w] = setTimeout(() => load[w]().then(paint).catch(() => {}), 450);
    }
  }

  /* ---------- сфера из макета (sphere.js); 3D-нейросфера — по желанию в настройках ---------- */
  const PREFS_KEY = "jarvis.v2";
  const PREFS = Object.assign({ core: "neural" }, (() => { try { return JSON.parse(localStorage.getItem(PREFS_KEY) || "{}"); } catch { return {}; } })());
  if (PREFS.v !== 2) { PREFS.core = "neural"; PREFS.v = 2; }   // по просьбе: снова старая 3D-нейросфера; «Сфера 2.0» — в настройках
  if (PREFS.core !== "neural") PREFS.core = "canvas";
  const savePrefs = () => { try { localStorage.setItem(PREFS_KEY, JSON.stringify(PREFS)); } catch { /* приватное окно */ } };
  const SPH = { frame: null, ready: false, timer: 0, at: 0, st: "idle" };
  const sphereEl = $("#jarvis-sphere");

  function mountSphere() {
    clearTimeout(SPH.timer);
    SPH.ready = false; SPH.frame = null;
    sphereEl.classList.toggle("is-neural", PREFS.core === "neural");
    if (PREFS.core !== "neural") { JVSphere.mount(sphereEl); return; }
    const f = document.createElement("iframe");
    f.src = "/neural?embed=1"; f.title = "Нейро-сфера Джарвиса"; f.setAttribute("tabindex", "-1");
    SPH.frame = f;
    sphereEl.replaceChildren(f);
    SPH.timer = setTimeout(() => {               // 3D-сфере нужен интернет: нет его — сфера из макета
      if (SPH.ready || SPH.frame !== f) return;
      PREFS.core = "canvas"; mountSphere(); PREFS.core = "neural";   // без сохранения: при следующем запуске снова пробуем 3D
      toast("3D-сфера не загрузилась (нужен интернет). Показываю обычную.", "warn");
    }, 9000);
  }
  addEventListener("message", (e) => {
    if (e.origin === location.origin && e.data && e.data.jv === "ready" && SPH.frame && e.source === SPH.frame.contentWindow) { SPH.ready = true; clearTimeout(SPH.timer); }
  });
  const spherePost = (m) => { if (SPH.ready && SPH.frame && !document.hidden) SPH.frame.contentWindow.postMessage(m, location.origin); };
  function sphereLevel(v) {
    const x = Math.min(1, (v || 0) / 1400);
    JVSphere.level(x);
    const t = performance.now();
    if (t - SPH.at < 90) return;
    SPH.at = t;
    spherePost({ jv: "level", v: x });
  }

  /* тихий фон: в игре или когда окно минуту в фоне — сфера не рисуется (заговорили с Джарвисом — сразу оживает) */
  const QUIET = { on: false, away: false, t: 0 };
  function quiet() {
    const on = !!S.state?.game?.on || (QUIET.away && S.status === "listening");
    if (on === QUIET.on) return;
    QUIET.on = on;
    JVSphere.pause(on);
    if (PREFS.core === "neural") {
      if (on) { clearTimeout(SPH.timer); SPH.ready = false; SPH.frame = null; JVSphere.mount(sphereEl); JVSphere.pause(true); }
      else mountSphere();
    }
  }
  addEventListener("blur", () => { clearTimeout(QUIET.t); QUIET.t = setTimeout(() => { QUIET.away = true; quiet(); }, 60000); });
  addEventListener("focus", () => { clearTimeout(QUIET.t); if (QUIET.away) { QUIET.away = false; quiet(); } });

  function applyAccent(hex) { if (/^#[0-9a-f]{6}$/i.test(hex || "")) { document.documentElement.style.setProperty("--accent", hex); JVSphere.cfg.accent = hex; } }

  /* ---------- главный экран ---------- */
  // состояние Джарвиса → состояние сферы и полосы под ней (как в макете)
  const VIEW = {
    idle: ["жду", "b-off", "Жду «Джарвис»"], listening: ["слушаю", "b-online", "Слушаю"], thinking: ["понимаю…", "b-ai", "Думаю"],
    speaking: ["говорю", "b-bg", "Говорю"], done: ["сделано", "b-online", "Готово"], error: ["не получилось → в архив", "b-bad", "Ошибка"],
    gaming: ["игровой режим", "b-warn", "Игра"], offline: ["нет связи с Джарвисом", "b-bad", "Офлайн"],
  };
  const FROM = { starting: "idle", listening: "idle", recording: "listening", taping: "listening", thinking: "thinking", speaking: "speaking" };
  let flashT = 0;
  function showState(v) {
    SPH.st = v;
    JVSphere.state(v);
    const [badge, cls] = VIEW[v] || VIEW.idle;
    $("#stateBadge").className = "badge " + cls;
    $("#stateText").textContent = S.status === "starting" && S.online ? "запускаюсь" : badge;
    $$("#stateBar [data-st]").forEach((p) => p.classList.toggle("is-active", p.dataset.st === v));
    $("#miniState").textContent = badge.toUpperCase();
    $("#appShell").dataset.state = v;
  }
  function flash(kind) {                          // «Готово» / «Ошибка» на секунду после ответа
    JVSphere.flash(kind);
    showState(kind);
    clearTimeout(flashT);
    flashT = setTimeout(() => setStatus(S.status), 1400);
  }
  function setStatus(st) {
    S.status = st;
    const v = !S.online ? "offline" : S.state?.game?.on && (st === "listening" || st === "starting") ? "gaming" : FROM[st] || "idle";
    if (!(flashT && (v === "idle") && (SPH.st === "done" || SPH.st === "error"))) showState(v);
    $("#stopBtn").hidden = !(st === "speaking" || st === "thinking");
    quiet();
  }

  // «Джарвис сам» / «Gemini понял» / «ответил ИИ» — фиолетовая плашка из макета
  const FAIL_RX = /^(Не понял|Не расслышал|Не нашёл|Не нашел|Не получилось|Не удалось|Не могу|Не умею|Ошибка)/;
  function whoText(rec) {
    if (!rec || !rec.who) return "";
    if (rec.skill && /^[\w.,]+$/.test(rec.skill)) rec = { ...rec, skill: skillTitle(rec.skill) };
    if (rec.who === "gemini") { const a = rec.ai || {}; return `ИИ: Gemini понял: «${a.command || ""}»${rec.skill ? ` → ${rec.skill}` : ""}${a.ms ? ` · ${a.ms} мс` : ""}`; }
    if (rec.who === "brain") { const c = S.v3?.cloud || {}; return `ИИ: ответил ${PROVIDER[c.provider] || "ИИ"}${c.model ? ` · ${c.model}` : ""}`; }
    return `Джарвис сам, без ИИ${rec.skill ? ` → ${rec.skill}` : ""}`;
  }
  function whoHtml(rec, small = false) {
    if (!rec || !rec.who) return "";
    return `<span class="who who-${rec.who}${small ? " who-sm" : ""}" title="${esc(rec.ai?.why || "")}"><span>${esc(whoText(rec))}</span></span>`;
  }
  function setWho(text, kind = "jarvis") {
    const w = $("#whoLine");
    w.className = `gemini-parsed who-${kind}${text ? "" : " is-hidden"}`;
    $("#whoText").textContent = text;
  }
  function paintLast() {
    const l = S.home?.last;
    if (!l || !l.said || S.busy) return;
    $("#utterance").textContent = `«${l.said}»`;
    $("#miniPhrase").textContent = l.said;
    setWho(whoText(l), l.who);
    $("#replyLine").textContent = l.reply ? "Джарвис: " + l.reply : "";
  }

  function paintWidgets() {
    const st = S.state, h = S.home, v = S.v3;
    if (st) {
      const open = (st.tasks || []).filter((t) => !t.done);
      const due = open.filter((t) => t.due).sort((a, b) => a.due.localeCompare(b.due))[0];
      $("#wTasks").textContent = open.length ? `${open.length} ${plural(open.length, "дело", "дела", "дел")}${due ? " · " + hhmm(due.due.replace("T", " ")) : ""}` : "Дел нет";
      const rem = (st.reminders || []).length;
      $("#wTasksSub").textContent = due ? due.text : rem ? `${rem} ${plural(rem, "напоминание", "напоминания", "напоминаний")}` : "Скажите «добавь дело…»";
      const g = st.game || {};
      $("#gameBadge").hidden = !g.on;
      $("#gameText").textContent = g.on ? `игра${g.name ? ": " + g.name : ""} · Джарвис экономит ресурсы` : "";
    }
    if (h) {
      const s = h.stats;
      $("#wProg").textContent = `${s.today} ${plural(s.today, "команда", "команды", "команд")} сегодня`;
      $("#wProgSub").textContent = s.ok_pct == null ? "Ещё не было голосовых команд" : `выполнено ${s.ok_pct}% · серия ${s.streak} ${plural(s.streak, "день", "дня", "дней")}`;
      const ls = h.lessons || [], due = ls.reduce((a, x) => a + (x.due || 0), 0), act = ls.find((x) => x.active);
      $("#wStudy").textContent = ls.length ? `${ls.length} ${plural(ls.length, "урок", "урока", "уроков")} · ${due} ${plural(due, "карточка", "карточки", "карточек")}` : "Уроков пока нет";
      $("#wStudySub").textContent = act ? act.title : ls.length ? "карточки на сегодня" : "Скажите «запомни урок»";
      const chips = (s.frequent || []).slice(0, 4);
      $("#chips").innerHTML = chips.map((t) => `<button class="ctx-chip" data-cmd="${esc(t)}" type="button" title="Выполнить">«${esc(t)}»</button>`).join("");
    }
    const ce = S.center;
    if (ce) {
      const n = ce.waiting, loud = ce.loud;
      $("#wCenter").textContent = n ? `${n} ${plural(n, "решение", "решения", "решений")}` : loud ? `${loud} ${plural(loud, "важное", "важных", "важных")}` : "Всё спокойно";
      const top = ce.approvals[0], ev = ce.events[0], run = ce.workflows.filter((w) => ["running", "ready"].includes(w.status)).length;
      $("#wCenterSub").textContent = top ? `№${top.n} · ${top.title}` : ev ? ev.title : run ? `${run} ${plural(run, "процесс идёт", "процесса идут", "процессов идут")}` : "одобрения · процессы · важное";
      $("#wCenterBox").classList.toggle("is-hot", n > 0 || loud > 0);
      $("#centerCount").hidden = !n; $("#centerCount").textContent = n || "";
    }
    if (v) {
      const c = v.cloud || {};
      $("#wApi").textContent = c.enabled ? `${PROVIDER[c.provider] || "Groq"} · ${c.ms ?? "—"} мс` : "ИИ выключен";
      const keys = Object.entries(v.keys || {}).filter(([k, on]) => on && k !== "telegram_bot").length;
      $("#wApiSub").textContent = `${keys} ${plural(keys, "ключ", "ключа", "ключей")} · речь ${c.stt_ms ?? "—"} мс${c.error ? " · есть ошибка" : ""}`;
      applyAccent(v.ui?.accent);
    }
  }

  function paint() {
    paintWidgets();
    paintLast();
    setStatus(S.state?.status || S.status);
    if (S.panel && !S.editing) renderPanel(false);
  }

  /* ---------- команды ---------- */
  async function send(text) {
    text = (text || "").trim();
    if (!text) return;
    S.busy = true;
    $("#utterance").textContent = `«${text}»`;
    $("#miniPhrase").textContent = text;
    setWho("понимаю…", "jarvis");
    $("#replyLine").textContent = "";
    showState("thinking");
    spherePost({ jv: "say", phase: "user", text });
    try {
      const r = await api("/api/command", "POST", { text, speak: false });
      $("#replyLine").textContent = r.reply ? "Джарвис: " + r.reply : "Готово.";
      spherePost({ jv: "say", phase: "reply", text: r.reply || "" });
      flash(FAIL_RX.test(r.reply || "") ? "error" : "done");
    } catch (e) {
      $("#replyLine").textContent = "Ошибка: " + e.message;
      toast("Команда не выполнена: " + e.message, "bad");
      flash("error");
    }
    S.busy = false;
    refresh("home", "state");
  }
  $("#commandForm").addEventListener("submit", (e) => { e.preventDefault(); const i = $("#commandInput"); send(i.value); i.value = ""; });
  const listen = () => api("/api/listen", "POST").then(() => toast("Слушаю — говорите", "ok")).catch((e) => toast(e.message, "bad"));
  $("#micBtn").onclick = listen;
  $("#miniMic").onclick = listen;
  let clickT = 0;                                  // клик — слушать, двойной клик — мини-режим (как в макете)
  sphereEl.addEventListener("click", () => { clearTimeout(clickT); clickT = setTimeout(listen, 230); });
  sphereEl.addEventListener("dblclick", () => { clearTimeout(clickT); miniMode(true); });
  sphereEl.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); listen(); } });
  $("#stopBtn").onclick = () => api("/api/stop", "POST").catch(() => {});

  /* мини-режим: маленькая плашка со сферой, всё остальное спрятано (окно почти ничего не рисует) */
  function miniMode(on) {
    S.mini = on;
    $("#miniHud").classList.toggle("is-visible", on);
    $("#appShell").hidden = on;
    if (on) { closePanel(); JVSphere.mount($("#miniSphere"), true); }
    else { mountSphere(); }
    try { localStorage.setItem("jarvis.v2.mini", on ? "1" : ""); } catch { /* приватное окно */ }
  }
  $("#miniBtn").onclick = () => miniMode(true);
  $("#miniExpand").onclick = () => miniMode(false);

  /* первый запуск: имя, голос, ключи, проверка — всё настоящее */
  const OB = { step: 1 };
  const VOICES = [["ru-RU-DmitryNeural", "Дмитрий (Microsoft, мужской)"], ["ru-RU-SvetlanaNeural", "Светлана (Microsoft, женский)"], ["ru-RU-DariyaNeural", "Дарья (Microsoft, женский)"]];
  function onboarding() { OB.step = 1; obStep(); $("#modal").classList.add("is-open"); }
  async function obStep() {
    const c = $("#modalCard"), step = OB.step, v = S.v3 || {};
    let html = "";
    if (step === 1) {
      const name = S.state?.settings?.assistant?.user_name || "";
      html = `<h3 class="t-card">Шаг 1 из 3 · Знакомство</h3><div class="t-meta">Как к вам обращаться и каким голосом говорить.</div>
        <div><div class="t-meta" style="margin-bottom:4px">Ваше имя</div><input class="input" id="obName" value="${esc(name)}" maxlength="40"></div>
        <div><div class="t-meta" style="margin-bottom:4px">Голос Джарвиса</div><select class="select" id="obVoice">${VOICES.map(([k, t]) => `<option value="${k}" ${v.voice?.edge === k ? "selected" : ""}>${t}</option>`).join("")}</select></div>`;
    } else if (step === 2) {
      const k = v.keys || {};
      html = `<h3 class="t-card">Шаг 2 из 3 · Ключи Groq и Gemini</h3><div class="t-meta">Бесплатные. Groq — речь и ответы, Gemini — понимает непонятные фразы. Ключи хранятся в Windows.</div>
        ${[["groq", "Groq", "https://console.groq.com/keys", "gsk_…"], ["gemini", "Gemini", "https://aistudio.google.com/apikey", "AIza…"]].map(([n, t, url, ph]) => `
        <div><div class="row between" style="margin-bottom:4px"><span class="t-meta">Ключ ${t} ${k[n] ? "· уже есть" : ""}</span><a href="${url}" target="_blank" rel="noopener" class="t-meta" style="color:var(--accent);text-decoration:underline">где взять бесплатно</a></div>
        <form class="row" data-obkey="${n}"><input class="input key-input" type="password" placeholder="${k[n] ? "Новый ключ, чтобы заменить" : ph}" autocomplete="off"><button class="btn btn-secondary btn-sm" type="submit">Проверить</button></form></div>`).join("")}`;
    } else {
      html = `<h3 class="t-card">Шаг 3 из 3 · Проверка голоса</h3><div class="t-meta">Нажмите и скажите что-нибудь, например «который час». Сфера покажет, что слышит вас.</div>
        <div class="card-sub row between"><span class="badge b-online"><span class="badge-dot"></span>Микрофон</span><span class="row"><button class="btn btn-secondary btn-sm" id="obSay" type="button">Как он звучит</button><button class="btn btn-primary btn-sm" id="obListen" type="button">Слушай меня</button></span></div>`;
    }
    c.innerHTML = `<div class="row between"><div class="row" style="gap:6px">${[1, 2, 3].map((n) => `<span style="width:24px;height:4px;border-radius:99px;background:${n <= step ? "var(--accent)" : "var(--line)"}"></span>`).join("")}</div>
      <button class="btn btn-ghost btn-sm" data-ob="skip" type="button">Пропустить</button></div>${html}
      <div class="row between" style="margin-top:4px"><button class="btn btn-secondary" data-ob="back" type="button" ${step === 1 ? "disabled" : ""}>Назад</button><button class="btn btn-primary" data-ob="next" type="button">${step === 3 ? "Завершить" : "Далее"}</button></div>`;
    $$("form[data-obkey]", c).forEach((f) => { f.onsubmit = (e) => { e.preventDefault(); const i = f.querySelector("input"); if (!i.value.trim()) return;
      busy(f.querySelector("button"), async () => { const r = await api("/api/keys", "POST", { name: f.dataset.obkey, value: i.value.trim() }); i.value = ""; toast(r.message || "Сохранено", r.ok ? "ok" : "warn"); await load.v3(); obStep(); }); }; });
    const say = $("#obSay"); if (say) say.onclick = () => api("/api/say", "POST", { text: "Слушаю вас. Так звучит мой голос." }).catch((e) => toast(e.message, "bad"));
    const li = $("#obListen"); if (li) li.onclick = listen;
  }
  $("#modalCard").addEventListener("click", async (e) => {
    const b = e.target.closest("[data-ob]"); if (!b) return;
    const close = () => $("#modal").classList.remove("is-open");
    if (b.dataset.ob === "skip") return close();
    if (b.dataset.ob === "back") { OB.step = Math.max(1, OB.step - 1); return obStep(); }
    if (OB.step === 1) {
      const name = $("#obName").value.trim(), voice = $("#obVoice").value;
      await busy(b, async () => {
        if (name) await setting("assistant", "user_name", name);
        if (voice && voice !== S.v3?.voice?.edge) { await setting("voice", "edge_voice_ru", voice); await setting("voice", "tts_engine_ru", "edge"); }
      });
    }
    if (OB.step < 3) { OB.step += 1; return obStep(); }
    await setting("ui", "onboarded", true).catch(() => {});
    close(); toast("Настройка завершена", "ok"); refresh("v3", "state");
  });
  $("#onboardBtn").onclick = onboarding;

  document.addEventListener("keydown", (e) => {
    if (e.ctrlKey && e.code === "Space") { e.preventDefault(); listen(); }
    else if (e.key === "Escape") { if ($("#modal").classList.contains("is-open")) { $("#modal").classList.remove("is-open"); return; } if (S.mini) return; closePanel(); }
    else if (e.key === "/" && document.activeElement === document.body) { e.preventDefault(); $("#commandInput").focus(); }
  });

  /* ---------- панель справа ---------- */
  const PANELS = {
    center: ["Центр", "Что ждёт вашего решения, что Джарвис делает сам и что важно"],
    chat: ["Чат", "Все разговоры с Джарвисом: голосом, текстом и из Telegram"],
    tasks: ["Дела и планы", "Дела, напоминания, заметки и цели"],
    progress: ["Прогресс", "Как часто и как хорошо Джарвис помогает"],
    api: ["API и ИИ", "Кто думает за Джарвиса, ключи и подключения"],
    sphere: ["Сфера", "Как выглядит Джарвис"],
    voice: ["Голос и функции", "Как он говорит и что делает сам"],
    services: ["Фоновые службы", "Что Джарвис умеет без экрана"],
    study: ["Учёба", "Уроки из видео и карточки"],
    errors: ["Архив ошибок", "Голосовые команды, которые не получились"],
  };
  const SETTINGS = ["sphere", "voice", "services", "study", "errors"];

  function openPanel(name) {
    if (S.panel === name) { closePanel(); return; }
    S.panel = name;
    const [t, sub] = PANELS[name];
    $("#drawerTitle").textContent = t;
    $("#drawerSub").textContent = sub;
    $("#subnav").hidden = !SETTINGS.includes(name);
    $$("[data-open]").forEach((b) => b.classList.toggle("is-active", b.dataset.open === name || (b.dataset.open === "sphere" && SETTINGS.includes(name) && b.closest(".top-nav"))));
    $("#drawer").classList.add("is-open");
    $("#drawer").setAttribute("aria-hidden", "false");
    $("#appShell").classList.add("panel-open");
    renderPanel(true);
  }
  function closePanel() {
    S.panel = null;
    $("#drawer").classList.remove("is-open");
    $("#drawer").setAttribute("aria-hidden", "true");
    $("#appShell").classList.remove("panel-open");
    $$("[data-open]").forEach((b) => b.classList.remove("is-active"));
  }
  $("#closeDrawer").onclick = closePanel;
  document.addEventListener("click", (e) => {
    const o = e.target.closest("[data-open]"); if (o) { openPanel(o.dataset.open); return; }
    const c = e.target.closest("[data-cmd]"); if (c) send(c.dataset.cmd);
  });

  const body = () => $("#drawerBody");
  const foot = (html) => { const f = $("#drawerFoot"); f.hidden = !html; f.innerHTML = html || ""; };
  const tabs = (name, list) => `<div class="tabs" role="tablist">${list.map(([k, t]) => `<button class="tab-btn ${S.tab[name] === k ? "is-active" : ""}" data-tab="${name}:${k}" type="button" role="tab">${esc(t)}</button>`).join("")}</div>`;
  const skeleton = () => `<div class="stack">${[80, 60, 90, 70].map((w) => `<div class="skeleton" style="width:${w}%"></div>`).join("")}</div>`;
  const card = (title, html, extra = "") => `<section class="card stack"><div class="row between"><div class="t-card">${esc(title)}</div>${extra}</div>${html}</section>`;
  const sw = (on, attrs) => `<button class="switch" role="switch" aria-checked="${!!on}" ${attrs} type="button"></button>`;
  const empty = (t) => `<div class="empty">${esc(t)}</div>`;

  body().addEventListener("click", (e) => {
    const t = e.target.closest("[data-tab]");
    if (t) { const [p, k] = t.dataset.tab.split(":"); S.tab[p] = k; renderPanel(true); }
  });
  body().addEventListener("focusin", (e) => { if (e.target.matches("input,textarea,select")) S.editing = true; });
  body().addEventListener("focusout", () => { S.editing = false; });

  async function renderPanel(fresh) {
    const name = S.panel;
    if (!name) return;
    const fn = { center: pCenter, chat: pChat, tasks: pTasks, progress: pProgress, api: pApi, sphere: pSphere, voice: pVoice, services: pServices, study: pStudy, errors: pErrors }[name];
    if (fresh) { body().scrollTop = 0; foot(""); }
    try { await fn(fresh); } catch (e) { body().innerHTML = empty("Не удалось загрузить: " + e.message); }
  }

  /* Чат */
  async function pChat(fresh) {
    S.tab.chat = S.tab.chat || "all";
    if (fresh) body().innerHTML = tabs("chat", [["all", "Все"], ["voice", "Голос"], ["text", "Текст"], ["ai", "С ИИ"]]) + skeleton();
    const d = await api("/api/history?limit=120");
    let items = d.items || [];
    const f = S.tab.chat;
    if (f === "voice") items = items.filter((x) => x.source === "голос");
    else if (f === "text") items = items.filter((x) => x.source !== "голос");
    else if (f === "ai") items = items.filter((x) => x.ai || x.engine === "brain");
    items = items.slice(-60);
    let lastDay = "";
    const rows = items.map((x) => {
      const day = dayLabel(x.time), sep = day !== lastDay ? `<div class="t-group" style="text-align:center;margin:6px 0">${esc(day)}</div>` : "";
      lastDay = day;
      const who = x.ai ? "gemini" : x.engine === "brain" || x.skill === "engine.chat" || /^(llm|brain)\./.test(x.skill || "") ? "brain" : "jarvis";
      const failed = /^(Не понял|Не расслышал|Не нашёл|Не получилось|Не удалось)/.test(x.reply || "");
      return `${sep}<div class="msg-row is-user"><div class="msg-bubble">${esc(x.user)}</div><div class="msg-meta">${esc(x.source)} · ${hhmm(x.time)}</div></div>
        ${x.reply ? `<div class="msg-row is-bot"><div class="msg-bubble ${failed ? "is-error" : ""}">${esc(x.reply)}</div>
        <div class="msg-meta">${whoHtml({ who, ai: x.ai, skill: x.skill ? skillTitle(x.skill) : "" }, true)}${x.secs ? ` · ${Number(x.secs).toFixed(1)} с` : ""}${failed ? ` · <button class="err-link" data-open="errors" type="button">в архив ошибок</button>` : ""}</div></div>` : ""}`;
    }).join("");
    body().innerHTML = tabs("chat", [["all", "Все"], ["voice", "Голос"], ["text", "Текст"], ["ai", "С ИИ"]]) + (rows ? `<div class="chat-stream">${rows}</div>` : empty("Здесь пока пусто"));
    body().scrollTop = body().scrollHeight;
    foot(`<button class="btn btn-ghost btn-sm" id="histClear" type="button">Очистить историю</button>`);
    $("#histClear").onclick = async () => {
      if (!(await confirmBox({ title: "Очистить всю историю разговоров?", text: "Это нельзя отменить. Дела, заметки и уроки останутся.", yes: "Очистить", danger: true }))) return;
      await api("/api/history/clear", "POST"); toast("История очищена", "ok"); refresh("home"); renderPanel(true);
    };
  }
  const NOVA = { "timer.set": "таймер", "volume.set": "громкость", "app.open": "открыть программу", "app.close": "закрыть программу" };
  const skillTitle = (name) => {   // служебное имя (nova.timer.set) наружу не показываем
    const s = (S.state?.skills || []).find((x) => x.name === name);
    if (s && (s.title?.ru || s.title)) return s.title?.ru || s.title;
    if (/^nova\./.test(name)) return name.slice(5).split(",").map((t) => NOVA[t] || "команда").join(", ");
    if (name === "engine.chat" || /^(llm|brain)\./.test(name)) return "разговор с ИИ";
    return name.includes(".") ? "команда" : name;
  };

  /* Дела */
  async function pTasks(fresh) {
    S.tab.tasks = S.tab.tasks || "tasks";
    const k = S.tab.tasks, st = S.state || {};
    let html = tabs("tasks", [["tasks", "Дела"], ["rem", "Напоминания"], ["notes", "Заметки"], ["goals", "Цели"]]);
    if (k === "tasks") {
      const open = (st.tasks || []).filter((t) => !t.done).sort((a, b) => String(a.due || "9").localeCompare(String(b.due || "9")));
      const done = (st.tasks || []).filter((t) => t.done).sort((a, b) => String(b.done_at || "").localeCompare(String(a.done_at || "")));
      const list = [...open, ...(S.allDone ? done : done.slice(0, 5))];
      html += `<form class="stack" id="taskForm"><input class="input" id="taskText" placeholder="Новое дело…" maxlength="300" required>
        <div class="row"><input class="input" id="taskDue" type="datetime-local" aria-label="Срок" style="flex:1"><button class="btn btn-primary" type="submit">Добавить</button></div></form>`;
      html += list.length ? `<div class="stack">${list.map((t) => {
        const over = !t.done && t.due && t.due.replace(" ", "T") < new Date().toISOString().slice(0, 16);
        return `<div class="row-item ${t.done ? "is-done" : ""}" style="${over ? "border-color:var(--bad)" : ""}">
          <button class="check ${t.done ? "on" : ""}" data-done="${esc(t.id)}" type="button" aria-label="${t.done ? "Вернуть" : "Готово"}">${t.done ? svg("check") : ""}</button>
          <div class="grow"><div class="row-title ellipsis">${esc(t.text)}</div>${t.due ? `<div class="t-meta" style="${over ? "color:var(--bad)" : ""}">${over ? "просрочено · " : ""}${dayLabel(t.due.replace("T", " "))} ${hhmm(t.due.replace("T", " "))}</div>` : ""}</div>
          <button class="btn btn-ghost btn-icon btn-sm" data-del-task="${esc(t.id)}" type="button" aria-label="Удалить">${svg("trash")}</button></div>`;
      }).join("")}</div>` : empty("Дел нет. Напишите выше или скажите «Джарвис, добавь дело…»");
      if (done.length > 5) html += `<button class="btn btn-ghost btn-sm" id="moreDone" type="button">${S.allDone ? "Скрыть старые выполненные" : `Показать все выполненные (${done.length})`}</button>`;
    } else if (k === "rem") {
      const list = [...(st.reminders || [])].sort((a, b) => String(a.at).localeCompare(String(b.at)));
      html += list.length ? `<div class="stack">${list.map((r, i) => `<div class="row-item"><div class="grow"><div class="row-title">${esc(r.text)}</div><div class="t-meta">${dayLabel(String(r.at).replace("T", " "))} ${hhmm(String(r.at).replace("T", " "))}</div></div>
        <button class="btn btn-ghost btn-icon btn-sm" data-del-rem="${i}" type="button" aria-label="Удалить">${svg("trash")}</button></div>`).join("")}</div>` : empty("Напоминаний нет. Скажите «напомни через час…»");
    } else if (k === "notes") {
      const list = st.notes || [];
      html += `<form class="row" id="noteForm"><input class="input" id="noteText" placeholder="Новая заметка…" maxlength="500" required><button class="btn btn-primary" type="submit">Сохранить</button></form>`;
      html += list.length ? `<div class="stack">${list.map((n, i) => `<div class="row-item"><div class="grow"><div class="row-title">${esc(n.text || n)}</div>${n.time ? `<div class="t-meta">${esc(dayLabel(n.time))}</div>` : ""}</div>
        <button class="btn btn-ghost btn-icon btn-sm" data-del-note="${i}" type="button" aria-label="Удалить">${svg("trash")}</button></div>`).join("")}</div>` : empty("Заметок нет");
    } else {
      if (fresh) body().innerHTML = html + skeleton();
      const g = await api("/api/goals").catch(() => ({}));
      const goals = g.goals || [];
      html += goals.length ? `<div class="stack">${goals.map((x) => {
        const p = x.target ? Math.min(100, Math.round(100 * (x.done || x.progress || 0) / x.target)) : null;
        return `<div class="card-sub stack"><div class="row between"><div class="row-title">${esc(x.text || x.title || x.name || "")}</div>${p != null ? `<span class="t-meta">${p}%</span>` : ""}</div>${p != null ? `<div class="progress-track"><div class="progress-fill" style="width:${p}%"></div></div>` : ""}</div>`;
      }).join("")}</div>` : empty("Целей нет. Скажите «Джарвис, поставь цель…»");
    }
    body().innerHTML = html;
    const tf = $("#taskForm");
    if (tf) tf.onsubmit = (e) => { e.preventDefault(); busy(tf.querySelector("button"), async () => {
      const due = $("#taskDue").value;
      await api("/api/tasks", "POST", { text: $("#taskText").value.trim(), due: due ? due + ":00" : undefined, lang: "ru" });
      toast("Дело добавлено", "ok"); await load.state(); paint(); renderPanel(true);
    }); };
    const nf = $("#noteForm");
    if (nf) nf.onsubmit = (e) => { e.preventDefault(); busy(nf.querySelector("button"), async () => {
      await api("/api/notes", "POST", { text: $("#noteText").value.trim() }); toast("Заметка сохранена", "ok"); await load.state(); renderPanel(true);
    }); };
    body().onclick = async (e) => {
      let b;
      if (e.target.closest("#moreDone")) { S.allDone = !S.allDone; renderPanel(false); return; }
      if ((b = e.target.closest("[data-done]"))) {
        const t = (S.state.tasks || []).find((x) => x.id === b.dataset.done);
        await busy(b, () => api(`/api/tasks/${encodeURIComponent(b.dataset.done)}`, "PATCH", { done: !t?.done })); await load.state(); paint(); renderPanel(false);
      } else if ((b = e.target.closest("[data-del-task]"))) {
        if (!(await confirmBox({ title: "Удалить дело?", yes: "Удалить", danger: true }))) return;
        await busy(b, () => api(`/api/tasks/${encodeURIComponent(b.dataset.delTask)}`, "DELETE")); await load.state(); paint(); renderPanel(false);
      } else if ((b = e.target.closest("[data-del-rem]"))) {
        if (!(await confirmBox({ title: "Удалить напоминание?", yes: "Удалить", danger: true }))) return;
        await busy(b, () => api(`/api/reminders/${b.dataset.delRem}`, "DELETE")); await load.state(); paint(); renderPanel(false);
      } else if ((b = e.target.closest("[data-del-note]"))) {
        if (!(await confirmBox({ title: "Удалить заметку?", yes: "Удалить", danger: true }))) return;
        await busy(b, () => api(`/api/notes/${b.dataset.delNote}`, "DELETE")); await load.state(); renderPanel(false);
      }
    };
  }


  /* Центр (Jarvis 3.0): одобрения, процессы, важное, домашка, журнал */
  const WF_ST = { ready: ["готов", ""], running: ["идёт", "ok"], done: ["готово", "ok"], review: ["ошибка — нужен пересмотр", "bad"],
    waiting_approval: ["ждёт одобрения", "warn"], waiting_user: ["ждёт вас", "warn"], paused: ["пауза", "warn"], blocked: ["ждёт шаг", "warn"],
    stopped: ["остановлен", ""], cancelled: ["отменён", ""] };
  const STEP_ST = { todo: "○", running: "◐", done: "●", failed: "✕", skipped: "–", waiting: "⏸", blocked: "⧗" };
  const AUDIT_T = { approval_requested: "запрошено одобрение", approval_shown: "показано", approval_granted: "одобрено",
    approval_executed: "выполнено", approval_failed: "не выполнено", approval_rejected: "отклонено", approval_expired: "истекло",
    forbidden_refused: "запрещённое — отказ", self_approval_refused: "попытка самоодобрения — отказ" };
  const impCls = (n) => n >= 70 ? "bad" : n >= 40 ? "warn" : "";

  async function pCenter(fresh) {
    const T = [["appr", "Одобрения"], ["wf", "Процессы"], ["events", "Важное"], ["hw", "Домашка"], ["log", "Журнал"]];
    if (fresh || !S.center) { body().innerHTML = skeleton(); await load.center(); paintWidgets(); }
    S.tab.center = S.tab.center || (S.center.approvals.length ? "appr" : "events");
    const c = S.center, k = S.tab.center;
    const cnt = { appr: c.approvals.length, wf: c.workflows.filter((w) => ["waiting_approval", "waiting_user", "review"].includes(w.status)).length, events: c.loud };
    let html = `<div class="tabs tabs-wrap" role="tablist">${T.map(([key, t]) => `<button class="tab-btn ${k === key ? "is-active" : ""}" data-tab="center:${key}" type="button" role="tab">${esc(t)}${cnt[key] ? ` <span class="nav-count">${cnt[key]}</span>` : ""}</button>`).join("")}</div>`;
    if (k === "appr") {
      html += c.approvals.length ? c.approvals.map((a) => {
        const rows = Object.entries(a.preview || {}).map(([kk, v]) => `<dt>${esc(kk)}</dt><dd class="${String(v).length > 160 ? "is-long" : ""}">${esc(v)}</dd>`).join("");
        return card(`№${a.n} · ${a.kind_title}`, `<div class="row-title">${esc(a.title)}</div><dl class="kv">${rows}</dl>
          <div class="t-meta">Действует до ${esc(String(a.expires).replace("T", " ").slice(0, 16))}. Выполнится ровно это действие, один раз.</div>
          ${a.kind === "email.send" ? `<form class="row" data-attach="${a.n}"><input class="input" name="path" placeholder="Путь к файлу, например D:/Документы/отчёт.pdf" style="flex:1"><button class="btn btn-ghost btn-sm" type="submit">Приложить файл</button></form>` : ""}
          <div class="row" style="justify-content:flex-end"><button class="btn btn-ghost" data-appr="${a.n}:reject" type="button">Отклонить</button>
          <button class="btn btn-primary" data-appr="${a.n}:approve" type="button">Одобрить и выполнить</button></div>`);
      }).join("") : empty("Ничего не ждёт одобрения. Черновики писем и сдача домашки появятся здесь — без вашего «Одобрить» ничего не отправится.");
      if (c.recent.length) html += card("Недавние решения", `<div class="stack">${c.recent.map((r) => `<div class="row-item"><div class="grow"><div class="row-title ellipsis">№${r.n} · ${esc(r.title)}</div>${r.result ? `<div class="t-meta">${esc(r.result)}</div>` : ""}</div><span class="pill ${r.status === "done" ? "ok" : r.status === "failed" ? "bad" : ""}">${esc({ done: "выполнено", failed: "не вышло", rejected: "отклонено", expired: "истекло", approved: "одобрено" }[r.status] || r.status)}</span></div>`).join("")}</div>`);
    } else if (k === "wf") {
      html += `<div class="row" style="flex-wrap:wrap"><button class="btn btn-secondary btn-sm" data-cmd="Разберись с моей почтой и подготовь всё необходимое" type="button">Разобрать почту</button>
        <button class="btn btn-secondary btn-sm" id="goalBtn" type="button">Новая цель…</button></div>`;
      html += c.workflows.length ? c.workflows.map((w) => {
        const [st, cls] = WF_ST[w.status] || [w.status, ""];
        const done = w.steps.filter((s) => s.status === "done").length;
        const acts = w.status === "paused" ? `<button class="btn btn-secondary btn-sm" data-wf="${w.id}:resume" type="button">Продолжить</button>`
          : ["done", "stopped", "cancelled"].includes(w.status) ? ""
          : `<button class="btn btn-ghost btn-sm" data-wf="${w.id}:pause" type="button">Пауза</button><button class="btn btn-primary btn-sm" data-wf="${w.id}:run" type="button">Сделать шаг</button>`;
        return card(w.title, `<div class="row between"><span class="pill ${cls}">${esc(st)}</span><span class="t-meta">${done} из ${w.steps.length}${w.auto ? " · сам в фоне" : ""}${w.due ? " · срок " + esc(w.due) : ""}${w.budget_usd != null ? ` · $${Number(w.spent_usd || 0).toFixed(2)} из $${w.budget_usd}` : ""}${w.start_at ? " · старт " + esc(String(w.start_at).replace("T", " ").slice(0, 16)) : ""}</span></div>
          ${w.objective && w.objective !== w.title ? `<div class="t-meta">Цель: ${esc(w.objective)}</div>` : ""}
          <ol class="step-list">${w.steps.map((s) => `<li title="${esc(s.result)}">${STEP_ST[s.status] || "○"} ${esc(s.text)}${s.result && s.status !== "todo" ? ` <span class="t-meta">— ${esc(s.result.slice(0, 140))}</span>` : ""}</li>`).join("")}</ol>
          ${w.verification ? `<div class="t-meta">Проверка: ${esc(w.verification)}</div>` : ""}
          ${w.deliverables.length ? `<div class="t-meta">Результаты: ${w.deliverables.map(esc).join("; ")}</div>` : ""}
          ${acts ? `<div class="row" style="justify-content:flex-end">${acts}</div>` : ""}`);
      }).join("") : empty("Процессов нет. Скажите «Разберись с моей почтой» или «Займись целью: …».");
    } else if (k === "events") {
      html += `<div class="row" style="flex-wrap:wrap"><button class="btn btn-secondary btn-sm" data-rep="daily" type="button">Отчёт дня</button>
        <button class="btn btn-secondary btn-sm" data-rep="weekly" type="button">Отчёт недели</button>
        <span class="grow"></span><span class="t-meta">Сообщать о важном сам</span>${sw(!c.muted, 'id="muteSw"')}</div><div id="repBox"></div>`;
      html += c.events.length ? `<div class="stack">${c.events.map((e) => `<div class="row-item"><span class="imp pill ${impCls(e.importance)}" title="важность">${e.importance}</span>
        <div class="grow"><div class="row-title">${esc(e.title)}</div><div class="t-meta">${esc(e.kind)}${e.detail ? " · " + esc(e.detail) : ""}${e.suggest ? " · предлагаю: " + esc(e.suggest) : ""}</div></div></div>`).join("")}</div>`
        : empty("Ничего важного: сроков на сегодня нет, процессы в порядке, ошибок нет.");
    } else if (k === "hw") {
      html += `<form class="stack" id="hwForm"><textarea class="input" id="hwText" rows="3" placeholder="Текст задания, путь к файлу (pdf, docx…) или название из Classroom" maxlength="4000" required></textarea>
        <div class="row" style="justify-content:flex-end"><span class="t-meta grow">Сделаю, проверю и сохраню. Сдавать без вашего одобрения не буду.</span><button class="btn btn-primary" type="submit">Сделать</button></div></form>`;
      html += c.homework.length ? c.homework.map((h) => card(h.title || h.id, `<div class="row between"><span class="pill ${h.ok ? "ok" : "warn"}">${h.ok ? "готово, проверено" : "есть замечания"}</span><span class="t-meta">${esc(h.kind)}${h.due ? " · срок " + esc(h.due) : ""}</span></div>
        <div class="t-meta">${esc(h.text)}</div><div class="row" style="justify-content:flex-end"><button class="btn btn-secondary btn-sm" data-hw="${esc(h.id)}" type="button">Сдать…</button></div>`)).join("")
        : empty("Домашек пока нет.");
    } else {
      html += c.audit.length ? `<div class="stack">${c.audit.map((r) => `<div class="row-item"><div class="grow"><div class="row-title">${esc(AUDIT_T[r.event] || r.event)}${r.kind ? " · " + esc(r.kind) : ""}</div>
        <div class="t-meta">${esc(String(r.at || "").replace("T", " ").slice(0, 16))}${r.by ? " · " + esc(r.by) : ""}${r.result ? " · " + esc(r.result) : ""}${r.note ? " · " + esc(r.note) : ""}</div></div></div>`).join("")}</div>`
        : empty("Журнал пуст. Здесь видно каждое одобрение, отказ и выполнение.");
    }
    body().innerHTML = html;
    $$("[data-attach]", body()).forEach((f) => { f.onsubmit = (e) => { e.preventDefault(); busy(f.querySelector("button"), async () => {
      const r = await api("/api/j3/attach", "POST", { n: Number(f.dataset.attach), path: f.path.value.trim() });
      toast(r.text, r.ok ? "ok" : "bad"); if (r.ok) { await load.center(); renderPanel(false); }
    }); }; });
    const hf = $("#hwForm");
    if (hf) hf.onsubmit = (e) => { e.preventDefault(); busy(hf.querySelector("button"), async () => {
      const r = await api("/api/j3/homework", "POST", { source: $("#hwText").value.trim() }); toast(r.text, "ok"); $("#hwText").value = "";
    }); };
    const ms = $("#muteSw");
    if (ms) ms.onclick = () => busy(ms, async () => { await api("/api/j3/mute", "POST", { muted: !c.muted }); c.muted = !c.muted; renderPanel(false); });
    const gb = $("#goalBtn");
    if (gb) gb.onclick = () => { $("#commandInput").value = "Займись целью: "; $("#commandInput").focus(); };
    body().onclick = async (e) => {
      let b;
      if ((b = e.target.closest("[data-appr]"))) {
        const [n, action] = b.dataset.appr.split(":");
        const a = c.approvals.find((x) => String(x.n) === n);
        if (action === "approve" && !(await confirmBox({ title: `Одобрить №${n}?`, text: `${a?.kind_title || ""}: ${a?.title || ""}. Это действие будет выполнено сейчас.`, yes: "Одобрить и выполнить" }))) return;
        await busy(b, async () => { const r = await api("/api/j3/approval", "POST", { n: Number(n), action }); toast(r.text, r.ok ? "ok" : "bad"); });
        await load.center(); paintWidgets(); renderPanel(false);
      } else if ((b = e.target.closest("[data-wf]"))) {
        const [id, action] = b.dataset.wf.split(":");
        await busy(b, async () => { const r = await api("/api/j3/workflow", "POST", { id, action }); toast(r.text, r.ok ? "ok" : "bad"); });
        await load.center(); paintWidgets(); renderPanel(false);
      } else if ((b = e.target.closest("[data-hw]"))) {
        await busy(b, async () => { const r = await api("/api/j3/homework", "POST", { hid: b.dataset.hw }); toast(r.text, r.ok ? "ok" : "bad"); });
        S.tab.center = "appr"; await load.center(); paintWidgets(); renderPanel(false);
      } else if ((b = e.target.closest("[data-rep]"))) {
        await busy(b, async () => { const r = await api("/api/j3/report", "POST", { kind: b.dataset.rep }); $("#repBox").innerHTML = card(b.textContent, `<div class="report-box">${esc(r.text)}</div>`); });
      }
    };
  }

  /* Прогресс */
  async function pProgress() {
    if (!S.home) await load.home();
    const s = S.home.stats, w = s.who, total = w.jarvis + w.gemini + w.brain || 1;
    const max = Math.max(1, ...s.week.map((d) => d.n));
    const pct = (n) => Math.round((100 * n) / total);
    body().innerHTML = `
      <div class="stat-grid">
        <div class="card-sub"><div class="stat-num">${s.today}</div><div class="t-meta">${plural(s.today, "команда", "команды", "команд")} сегодня</div></div>
        <div class="card-sub"><div class="stat-num">${s.ok_pct == null ? "—" : s.ok_pct + "%"}</div><div class="t-meta">выполнено · ошибок сегодня ${s.failed_today}</div></div>
        <div class="card-sub"><div class="stat-num">${s.streak}</div><div class="t-meta">${plural(s.streak, "день", "дня", "дней")} подряд</div></div>
        <div class="card-sub"><div class="stat-num">${s.avg_secs == null ? "—" : s.avg_secs.toFixed(1) + " с"}</div><div class="t-meta">среднее время ответа</div></div>
      </div>
      ${card("Неделя", `<div class="week-chart">${s.week.map((d) => `<div class="week-col ${d.today ? "is-today" : ""}" title="${d.n} ${plural(d.n, "команда", "команды", "команд")}"><div class="week-bar-wrap"><div class="week-bar" style="height:${Math.max(4, Math.round((82 * d.n) / max))}px"></div></div><div class="week-day">${d.day}</div></div>`).join("")}</div>`, `<span class="t-meta">голосом ${s.voice_share}%</span>`)}
      ${card("Кто думал над командами", `<div class="split-bar"><i style="width:${pct(w.jarvis)}%;background:var(--accent)"></i><i style="width:${pct(w.gemini)}%;background:var(--violet)"></i><i style="width:${pct(w.brain)}%;background:var(--warn)"></i></div>
        <div class="legend"><span><b style="background:var(--accent)"></b>Джарвис сам ${pct(w.jarvis)}%</span><span><b style="background:var(--violet)"></b>Gemini понял фразу ${pct(w.gemini)}%</span><span><b style="background:var(--warn)"></b>ответил ИИ ${pct(w.brain)}%</span></div>
        <div class="t-meta">Последние ${total} команд. Понятные команды Джарвис выполняет сам, без ИИ — так быстрее.</div>`)}
      ${card("Частые команды", s.top.length ? `<div class="stack">${s.top.map((t) => `<div class="stack" style="gap:4px"><div class="row between"><span class="ellipsis">${esc(t.title)}</span><span class="t-meta">${t.n}</span></div><div class="progress-track"><div class="progress-fill" style="width:${Math.round((100 * t.n) / s.top[0].n)}%"></div></div></div>`).join("")}</div>` : empty("Пока мало данных"))}`;
  }

  /* API и ИИ */
  async function pApi(fresh) {
    if (fresh) { body().innerHTML = skeleton(); await Promise.all([load.v3(), load.conn()]); }
    const v = S.v3 || {}, c = v.cloud || {}, k = v.keys || {}, cn = S.conn || {};
    const lim = c.limits || {};
    const order = ["groq", "gemini", "openrouter", "mistral", "deepseek", "openai", "xai", "anthropic", "telegram_bot"];
    const ROLE = { groq: "речь → текст и ответы (бесплатно)", gemini: "понимает непонятные фразы первым", telegram_bot: "команды Джарвису из Telegram" };
    body().innerHTML = `
      ${card("Сейчас думает", `<div class="stat-grid">
          <div class="card-sub"><div class="t-card">${esc(PROVIDER[c.provider] || "—")}</div><div class="t-meta ellipsis" title="${esc(c.model || "")}">${esc(c.model || "модель не выбрана")}</div></div>
          <div class="card-sub"><div class="t-card">${c.ms ?? "—"} мс</div><div class="t-meta">ответ ИИ · речь ${c.stt_ms ?? "—"} мс</div></div></div>
        ${lim["remaining-requests"] ? `<div class="t-meta">Groq: осталось ${esc(lim["remaining-requests"])} из ${esc(lim["limit-requests"])} запросов в сутки</div>` : ""}
        ${c.error ? `<div class="msg-bubble is-error">${esc(c.error)}</div>` : ""}
        <div class="set-row"><div><div>Отвечает первым</div><div class="t-meta">остальные — запасные по очереди</div></div>
          <select class="select" id="prefer" style="width:170px"><option value="">Groq</option>${Object.keys(c.extra || {}).filter((x) => c.extra[x]).map((x) => `<option value="${x}" ${c.prefer === x ? "selected" : ""}>${PROVIDER[x]}</option>`).join("")}</select></div>`,
        `<span class="badge ${c.enabled ? "b-online" : "b-off"}"><span class="badge-dot"></span>${c.enabled ? "включено" : "выключено"}</span>`)}
      ${card("Ключи", `<div class="t-meta">Ключи хранятся в диспетчере учётных данных Windows и не показываются обратно.</div>
        ${order.map((n) => `<div class="stack" style="gap:6px;padding:8px 0;border-bottom:1px solid var(--line)">
          <div class="row between"><div><div>${PROVIDER[n]}</div>${ROLE[n] ? `<div class="t-meta">${ROLE[n]}</div>` : ""}</div>
          <span class="badge ${k[n] ? "b-online" : "b-off"}"><span class="badge-dot"></span>${k[n] ? "есть" : "нет"}</span></div>
          <form class="row" data-key="${n}"><input class="input key-input" type="password" placeholder="${k[n] ? "Новый ключ, чтобы заменить" : "Вставьте ключ"}" autocomplete="off" aria-label="Ключ ${PROVIDER[n]}">
          <button class="btn btn-secondary btn-sm" type="submit">Сохранить</button>${k[n] ? `<button class="btn btn-ghost btn-sm" data-key-del="${n}" type="button">Убрать</button>` : ""}</form></div>`).join("")}`)}
      ${card("Подключения", `
        <div class="set-row"><span>Telegram</span><span class="badge ${cn.telegram?.connected ? "b-online" : "b-off"}"><span class="badge-dot"></span>${cn.telegram?.connected ? "подключён" : "нет"}</span></div>
        <div class="set-row"><span>WhatsApp</span><span class="row">${cn.whatsapp?.enabled && ["idle", "off"].includes(cn.whatsapp?.state) ? `<button class="btn btn-ghost btn-sm" id="waWake" type="button">Новый QR-код</button>` : ""}
          <span class="badge ${["ready", "connected"].includes(cn.whatsapp?.state) ? "b-online" : "b-off"}"><span class="badge-dot"></span>${esc(({ ready: "подключён", connected: "подключён", qr: "ждёт QR-код", idle: "QR не отсканирован — уснул", starting: "запускается" })[cn.whatsapp?.state] || "нет")}</span></span></div>
        ${cn.whatsapp?.qr ? `<img src="${esc(cn.whatsapp.qr)}" alt="QR-код WhatsApp" style="width:200px;border-radius:12px;background:#fff;padding:8px"><div class="t-meta">WhatsApp на телефоне → Связанные устройства → Сканировать.</div>` : ""}
        <div class="set-row"><span>Почта</span><span class="badge ${(cn.email || []).length ? "b-online" : "b-off"}"><span class="badge-dot"></span>${(cn.email || []).length || "нет"}</span></div>
        <div class="set-row"><span>Бот Telegram для команд</span><span class="badge ${v.remote?.running || v.remote?.on ? "b-online" : "b-off"}"><span class="badge-dot"></span>${v.remote?.running || v.remote?.on ? "работает" : "выключен"}</span></div>
        <div class="t-meta">Подключить: «Джарвис, подключи Telegram» или в старом окне настроек.</div>`)}`;
    const wk = $("#waWake");
    if (wk) wk.onclick = () => busy(wk, async () => { await api("/api/connections/whatsapp", "POST", { enabled: true }); toast("Прошу у WhatsApp новый QR-код…", "info"); setTimeout(() => renderPanel(true), 6000); });
    $("#prefer").onchange = (e) => setting("cloud", "prefer", e.target.value).then(() => { toast("Сохранено", "ok"); refresh("v3"); });
    $$("form[data-key]", body()).forEach((f) => { f.onsubmit = (e) => { e.preventDefault(); const inp = f.querySelector("input"); if (!inp.value.trim()) return; busy(f.querySelector("button"), async () => {
      const r = await api("/api/keys", "POST", { name: f.dataset.key, value: inp.value.trim() }); inp.value = "";
      toast(r.message || "Сохранено", r.ok ? "ok" : "warn"); await load.v3(); paint(); renderPanel(false);
    }); }; });
    $$("[data-key-del]", body()).forEach((b) => { b.onclick = async () => {
      if (!(await confirmBox({ title: `Убрать ключ ${PROVIDER[b.dataset.keyDel]}?`, text: "Джарвис перестанет пользоваться этим сервисом.", yes: "Убрать", danger: true }))) return;
      await busy(b, () => api("/api/keys", "POST", { name: b.dataset.keyDel, value: "" })); await load.v3(); paint(); renderPanel(false);
    }; });
  }

  /* Сфера — панель из макета: живой предпросмотр, пресеты, цвет, ползунки, переключатели, производительность */
  const SWATCHES = ["#36d6ff", "#4fb8ff", "#8b7bff", "#3ddc97", "#f2c48d", "#ff5c74", "#ffb547"];
  const PRESETS = { "Классика": { glow: 74, speed: 55, density: 70, accent: "#36d6ff" }, "Неон": { glow: 95, speed: 78, density: 90, accent: "#36d6ff" },
    "Спокойная": { glow: 42, speed: 28, density: 50, accent: "#8b7bff" } };
  const sliderRow = (label, key, value, min = 0, max = 100) => {
    const pct = Math.round(((value - min) / (max - min)) * 100);
    return `<div class="stack" style="gap:8px"><div class="row between" style="font-size:12.5px"><span>${label}</span><span class="t-meta" data-sval="${key}">${value}%</span></div>
      <div class="slider-wrap"><span class="slider-bubble" style="left:${pct}%" data-sbub="${key}">${value}%</span><input class="slider" type="range" min="${min}" max="${max}" value="${value}" data-sl="${key}" aria-label="${label}"></div></div>`;
  };
  const toggleRow = (label, key, on) => `<div class="row between"><span style="font-size:13px">${label}</span>${sw(on, `data-tg="${key}" aria-label="${label}"`)}</div>`;
  async function pSphere(fresh) {
    if (fresh || !S.look) S.look = await api("/api/ui/look").catch(() => ({ opacity: 100 }));
    const c = JVSphere.cfg;
    body().innerHTML = `
      <div class="card-sub" style="display:flex;flex-direction:column;align-items:center;gap:6px">
        <div id="spherePreview" style="width:168px;height:168px;border-radius:50%"></div><span class="t-meta">Живой предпросмотр</span></div>
      <div class="stack" style="gap:6px"><span class="t-group">Вид</span>
        <div class="tabs"><button class="tab-btn ${PREFS.core !== "neural" ? "is-active" : ""}" data-core="canvas" type="button">Сфера 2.0</button><button class="tab-btn ${PREFS.core === "neural" ? "is-active" : ""}" data-core="neural" type="button">3D-нейросфера (нужен интернет)</button></div></div>
      <div class="stack" style="gap:6px"><span class="t-group">Пресеты</span>
        <div style="display:grid;grid-template-columns:repeat(4,1fr);gap:6px">${["Классика", "Неон", "Спокойная", "Своя"].map((p) => {
          const col = p === "Классика" ? "#4fb8ff" : p === "Неон" ? "#36d6ff" : p === "Спокойная" ? "#8b7bff" : c.accent;
          return `<button class="card-sub ${c.preset === p ? "is-over" : ""}" data-preset="${p}" type="button" style="padding:8px 6px;display:flex;flex-direction:column;align-items:center;gap:6px">
            <span style="width:24px;height:24px;border-radius:50%;border:2px solid ${col};background:radial-gradient(circle,#fff 12%,${col}44 65%,#06080c 100%)"></span><span style="font-size:11.5px;font-weight:500">${p}</span></button>`;
        }).join("")}</div></div>
      <div class="stack" style="gap:8px"><span class="t-group">Акцентный цвет интерфейса</span>
        <div class="swatch-row">${SWATCHES.map((h) => `<button class="swatch ${c.accent.toLowerCase() === h ? "is-selected" : ""}" style="background:${h}" data-acc="${h}" type="button" aria-label="Цвет ${h}"></button>`).join("")}
          <label class="btn btn-secondary btn-sm" style="cursor:pointer;position:relative">Свой цвет<input type="color" id="accCustom" value="${esc(c.accent)}" style="width:0;height:0;opacity:0;position:absolute"></label></div></div>
      <div class="card-sub stack" style="gap:14px">${sliderRow("Яркость свечения", "glow", c.glow)}${sliderRow("Скорость вращения", "speed", c.speed)}${sliderRow("Плотность нейросети", "density", c.density)}${sliderRow("Реакция на голос", "voiceReact", c.voiceReact)}${sliderRow("Размер", "size", c.size, 70, 120)}</div>
      <div class="card-sub stack">${toggleRow("Орбиты и узлы-навыки", "orbitsAndNodes", c.orbitsAndNodes)}${toggleRow("Пульс при речи", "speechPulse", c.speechPulse)}${toggleRow("Частицы вокруг", "particles", c.particles)}</div>
      <div class="card-sub stack"><span class="t-group">Производительность</span>
        <div><div class="t-meta" style="margin-bottom:4px">Качество</div><div class="tabs">${["Низкое", "Среднее", "Высокое"].map((q) => `<button class="tab-btn ${c.quality === q ? "is-active" : ""}" data-q="${q}" type="button">${q}</button>`).join("")}</div></div>
        <div><div class="t-meta" style="margin-bottom:4px">Ограничение кадров</div><div class="tabs">${["30", "60", "без ограничения"].map((f) => `<button class="tab-btn ${c.fpsLimit === f ? "is-active" : ""}" data-fps="${f}" type="button">${f}</button>`).join("")}</div></div>
        ${toggleRow("Экономия батареи (30 кадров)", "batterySaver", c.batterySaver)}
        <div class="t-meta">В игре и когда окно в фоне сфера не рисуется совсем.</div></div>
      <div class="card-sub stack"><div class="slider-row"><span>Непрозрачность окна</span><input class="slider" type="range" min="40" max="100" value="${S.look.opacity ?? 100}" id="opacity" aria-label="Непрозрачность окна"><span class="t-meta" id="opacityOut">${S.look.opacity ?? 100}%</span></div></div>
      <button class="btn btn-secondary" id="sphReset" type="button">Сбросить по умолчанию</button>
      <div class="drawer-voice-hint">Нажмите на сферу — Джарвис слушает. Двойной клик — мини-режим.</div>`;
    JVSphere.mount($("#spherePreview"));
    const keep = (rerender = true) => { JVSphere.save(); if (rerender) renderPanel(false); };
    const accent = async (hex) => { applyAccent(hex); await setting("ui", "accent", hex).catch(() => {}); if (S.v3?.ui) S.v3.ui.accent = hex; };
    body().onclick = async (e) => {
      let b;
      if ((b = e.target.closest("[data-core]"))) { PREFS.core = b.dataset.core; savePrefs(); mountSphere(); renderPanel(false); }
      else if ((b = e.target.closest("[data-preset]"))) { const p = b.dataset.preset; c.preset = p; if (PRESETS[p]) { Object.assign(c, PRESETS[p]); await accent(PRESETS[p].accent); } keep(); }
      else if ((b = e.target.closest("[data-acc]"))) { c.preset = "Своя"; await accent(b.dataset.acc); keep(); }
      else if ((b = e.target.closest("[data-tg]"))) { c[b.dataset.tg] = !c[b.dataset.tg]; keep(); }
      else if ((b = e.target.closest("[data-q]"))) { c.quality = b.dataset.q; keep(); }
      else if ((b = e.target.closest("[data-fps]"))) { c.fpsLimit = b.dataset.fps; keep(); }
      else if (e.target.closest("#sphReset")) { Object.assign(c, JVSphere.DEFAULTS); await accent(c.accent); keep(); toast("Настройки сферы сброшены", "info"); }
    };
    $$("[data-sl]", body()).forEach((sl) => {
      const wrap = sl.closest(".slider-wrap"), key = sl.dataset.sl;
      sl.onpointerdown = () => wrap.classList.add("is-dragging");
      sl.onpointerup = () => wrap.classList.remove("is-dragging");
      sl.oninput = () => {
        c[key] = Number(sl.value); c.preset = "Своя";
        const pct = Math.round(((c[key] - Number(sl.min)) / (Number(sl.max) - Number(sl.min))) * 100);
        $(`[data-sval="${key}"]`).textContent = c[key] + "%";
        const bub = $(`[data-sbub="${key}"]`); bub.style.left = pct + "%"; bub.textContent = c[key] + "%";
      };
      sl.onchange = () => keep(false);
    });
    $("#accCustom").onchange = (e) => { c.preset = "Своя"; accent(e.target.value).then(() => keep()); };
    const op = $("#opacity");
    op.oninput = () => { $("#opacityOut").textContent = op.value + "%"; };
    op.onchange = () => api("/api/ui/look", "POST", { opacity: Number(op.value) }).then((r) => { S.look = r; }).catch((e) => toast(e.message, "bad"));
  }

  /* Голос и функции */
  async function pVoice(fresh) {
    if (fresh) await Promise.all([load.v3(), load.home()]).catch(() => {});
    const v = S.v3?.voice || {}, f = S.home?.features || { items: [] };
    const duck = Math.round((v.duck_level ?? 0.15) * 100);
    body().innerHTML = `
      ${card("Как он говорит", `
        <div class="set-row"><div><div>Синтезатор</div><div class="t-meta">Piper — без интернета, Microsoft — естественнее</div></div>
          <div class="tabs"><button class="tab-btn ${v.engine === "piper" ? "is-active" : ""}" data-eng="piper" type="button">Piper</button><button class="tab-btn ${v.engine !== "piper" ? "is-active" : ""}" data-eng="edge" type="button">Microsoft</button></div></div>
        <div class="set-row"><div><div>Голос</div><div class="t-meta">${esc(v.engine === "piper" ? v.piper : v.edge)}${v.engine !== "piper" ? ` · скорость ${esc(v.edge_rate)} · тон ${esc(v.edge_pitch)}` : ""}</div></div>
          <button class="btn btn-secondary btn-sm" id="sayTest" type="button">${svg("play")} Проверить</button></div>
        <div class="slider-row"><span>Музыка тише, когда я говорю</span><input class="slider" type="range" min="0" max="100" value="${duck}" id="duck" aria-label="Приглушение музыки"><span class="t-meta" id="duckOut">${duck}%</span></div>
        <div class="set-row"><div><div>Звуки интерфейса</div><div class="t-meta">короткие сигналы «слушаю», «готово»</div></div>${sw(v.ui_sounds !== false, 'data-vset="ui_sounds"')}</div>
        <div class="set-row"><div><div>Мой голос</div><div class="t-meta">${S.v3?.voice_enrolled ? "записан — Джарвис узнаёт вас" : "не записан"}</div></div>
          <button class="btn btn-secondary btn-sm" id="enroll" type="button">${S.v3?.voice_enrolled ? "Записать заново" : "Записать голос"}</button></div>`)}
      ${card("Что Джарвис делает сам", `<div class="t-meta">Режим «${esc(f.profile_title || "")}»: в другом режиме (например, «Игра») переключатели свои.</div>
        ${f.items.map((x) => `<div class="set-row"><div><div>${esc(x.title)}</div>${x.hint ? `<div class="t-meta">${esc(x.hint)}</div>` : ""}</div>${sw(x.on, `data-feat="${esc(x.key)}" aria-label="${esc(x.title)}"`)}</div>`).join("")}`)}`;
    body().onclick = async (e) => {
      let b;
      if ((b = e.target.closest("[data-eng]"))) { await busy(b, () => setting("voice", "tts_engine_ru", b.dataset.eng)); await load.v3(); renderPanel(false); }
      else if ((b = e.target.closest("[data-vset]"))) { const on = b.getAttribute("aria-checked") !== "true"; b.setAttribute("aria-checked", on); await busy(null, () => setting("voice", b.dataset.vset, on)); }
      else if ((b = e.target.closest("[data-feat]"))) {
        const on = b.getAttribute("aria-checked") !== "true"; b.setAttribute("aria-checked", on);
        await busy(null, () => api("/api/profiles/update", "POST", { id: f.profile, feature: b.dataset.feat, value: on }));
        const it = f.items.find((x) => x.key === b.dataset.feat); if (it) it.on = on;
        toast(`${it ? it.title : "Настройка"}: ${on ? "включено" : "выключено"}`, "ok");
      }
      else if (e.target.closest("#sayTest")) api("/api/say", "POST", { text: "Слушаю вас. Так звучит мой голос." }).catch((er) => toast(er.message, "bad"));
      else if ((b = e.target.closest("#enroll"))) { if (await confirmBox({ title: "Записать ваш голос?", text: "Джарвис попросит читать вслух около 20 секунд.", yes: "Начать" })) busy(b, () => api("/api/voice/enroll", "POST")); }
    };
    const d = $("#duck");
    d.oninput = () => { $("#duckOut").textContent = d.value + "%"; };
    d.onchange = () => setting("voice", "duck_level", Number(d.value) / 100).then(() => toast("Сохранено", "ok"));
  }

  /* Фоновые службы */
  async function pServices(fresh) {
    if (fresh) await load.home();
    const h = S.home;
    body().innerHTML = `<div class="t-meta">${h.skills_total} навыков работают без экрана: зовите голосом. Точка горит, если служба уже помогала.</div>
      ${h.services.map((g) => `<div class="card-sub stack" style="gap:6px">
        <div class="row"><span class="svc-dot ${g.last ? "dot-breathe" : "idle"}"></span><span class="t-card grow">${esc(g.name)}</span><span class="badge b-bg">${g.count}</span></div>
        <div class="t-meta">${g.last ? `последний раз ${esc(dayLabel(g.last.time))} ${hhmm(g.last.time)}: «${esc(g.last.said)}»` : "ещё не использовалась"}</div>
        ${g.examples.length ? `<div class="chip-row">${g.examples.map((x) => `<button class="ctx-chip" data-cmd="${esc(x)}" type="button" title="Выполнить сейчас">«${esc(x)}»</button>`).join("")}</div>` : ""}</div>`).join("")}`;
  }

  /* Учёба */
  async function pStudy(fresh) {
    if (fresh) await load.home();
    const ls = S.home.lessons || [], ex = (S.home.services.find((g) => g.name === "Учёба") || {}).examples || [];
    body().innerHTML = `
      ${card("Как это работает", `<div class="t-body muted">Включите урок на компьютере и скажите «Джарвис, запомни урок». Он запишет звук, сделает конспект и карточки, а потом спросит вас по ним.</div>
        ${ex.length ? `<div class="chip-row">${ex.map((x) => `<button class="ctx-chip" data-cmd="${esc(x)}" type="button">«${esc(x)}»</button>`).join("")}</div>` : ""}`)}
      ${ls.length ? `<div class="stack">${ls.map((l) => `<div class="row-item ${l.active ? "is-over" : ""}"><div class="grow"><div class="row-title ellipsis">${esc(l.title)}</div>
        <div class="t-meta">${l.cards} ${plural(l.cards, "карточка", "карточки", "карточек")}${l.due ? ` · ${l.due} на сегодня` : ""}${l.created ? ` · ${esc(l.created)}` : ""}${l.active ? " · сейчас изучаем" : ""}</div></div>
        ${l.due ? `<span class="badge b-warn"><span class="badge-dot"></span>${l.due}</span>` : `<span class="badge b-online"><span class="badge-dot"></span>всё</span>`}</div>`).join("")}</div>` : empty("Уроков пока нет")}`;
  }

  /* Архив ошибок */
  async function pErrors(fresh) {
    if (fresh) { await load.home(); S.sel = new Set(); }
    const list = S.home.errors || [];
    body().innerHTML = list.length ? `<div class="t-meta">Голосовые команды, которые Джарвис не понял или не выполнил. Нажмите «Ещё раз», чтобы повторить текстом.</div>
      <div class="err-table-wrap"><table class="err-table"><thead><tr><th></th><th>Вы сказали</th><th>Понял как</th><th>Что случилось</th></tr></thead><tbody>
      ${list.map((r) => `<tr class="${S.sel.has(r.time) ? "is-sel" : ""}"><td><button class="check ${S.sel.has(r.time) ? "on" : ""}" data-sel="${esc(r.time)}" type="button" aria-label="Выбрать">${S.sel.has(r.time) ? svg("check") : ""}</button></td>
        <td>${esc(r.heard)}<div class="faint">${esc(dayLabel(r.time))} ${hhmm(r.time)}</div><button class="err-link" style="color:var(--accent)" data-cmd="${esc(r.heard)}" type="button">Ещё раз</button></td>
        <td>${esc(r.understood_as || "—")}</td><td>${esc(r.reason)}${r.reply ? `<div class="faint">«${esc(r.reply.slice(0, 120))}»</div>` : ""}</td></tr>`).join("")}
      </tbody></table></div>` : empty("Ошибок нет — всё, что вы говорили, Джарвис выполнил");
    foot(list.length ? `<div class="row between"><span class="t-meta">${S.sel.size ? `выбрано ${S.sel.size}` : `${list.length} ${plural(list.length, "запись", "записи", "записей")}`}</span><button class="btn btn-danger btn-sm" id="errDel" type="button" ${S.sel.size ? "" : "disabled"}>Убрать выбранные</button></div>` : "");
    body().onclick = (e) => { const b = e.target.closest("[data-sel]"); if (!b) return; S.sel.has(b.dataset.sel) ? S.sel.delete(b.dataset.sel) : S.sel.add(b.dataset.sel); renderPanel(false); };
    const del = $("#errDel");
    if (del) del.onclick = async () => {
      if (!(await confirmBox({ title: `Убрать ${S.sel.size} ${plural(S.sel.size, "запись", "записи", "записей")} из архива?`, yes: "Убрать", danger: true }))) return;
      await busy(del, () => api("/api/v2/errors/delete", "POST", { times: [...S.sel] }));
      S.sel = new Set(); await load.home(); paint(); renderPanel(false);
    };
  }

  /* ---------- живая связь с Джарвисом ---------- */
  let ws = null, wsRetry = 1000;
  function connect() {
    try { ws = new WebSocket(`ws://${location.host}/ws`); } catch { setTimeout(connect, wsRetry); return; }
    ws.onopen = () => {
      S.online = true; wsRetry = 1000;
      load.center().then(paint).catch(() => { $("#wCenter").textContent = "нужен перезапуск"; $("#wCenterSub").textContent = "трей → «Перезапустить Джарвиса»"; });
      for (const w of ["state", "v3", "home"]) load[w]().then(paint).catch(() => { if (w === "home") homeMissing(); });
    };
    ws.onclose = () => {
      S.online = false;
      setStatus(S.status);
      setTimeout(connect, wsRetry); wsRetry = Math.min(10000, wsRetry * 1.6);
    };
    ws.onmessage = (e) => {
      let ev; try { ev = JSON.parse(e.data); } catch { return; }
      switch (ev.type) {
        case "status": if (S.state) S.state.status = ev.state; setStatus(ev.state); break;
        case "level": sphereLevel(ev.v); break;
        case "message":
          if (ev.role === "user") {
            $("#utterance").textContent = `«${ev.text}»`; $("#miniPhrase").textContent = ev.text; setWho("понимаю…", "jarvis"); $("#replyLine").textContent = "";
            spherePost({ jv: "say", phase: "user", text: ev.text });
          } else {
            $("#replyLine").textContent = ev.text ? "Джарвис: " + ev.text : "";
            spherePost({ jv: "say", phase: "reply", text: ev.text || "" });
            if (!S.busy) flash(FAIL_RX.test(ev.text || "") ? "error" : "done");
            refresh("home");
          }
          if (S.panel === "chat") setTimeout(() => renderPanel(false), 500);
          break;
        case "heard": if (!ev.ok) { $("#replyLine").textContent = "Не разобрал: " + (ev.text || ""); } break;
        case "game": if (S.state) S.state.game = { ...(S.state.game || {}), on: ev.on, name: ev.name || "" }; setStatus(S.status); paintWidgets(); break;
        case "data": case "settings": refresh("state", "home"); break;
        case "v3": case "connections": refresh("v3"); break;
        case "approval": case "j3": refresh("center"); if (ev.type === "approval") toast(`Ждёт одобрения №${ev.n}: ${ev.title}`, "info"); break;
        case "proactive": refresh("center"); toast(ev.text || "Есть важное", "info"); break;
        case "reload": location.reload(); break;
      }
    };
  }

  function homeMissing() {              // плагин ui_v2 появится после перезапуска Джарвиса
    for (const id of ["wProg", "wStudy"]) $("#" + id).textContent = "нужен перезапуск";
    for (const id of ["wProgSub", "wStudySub"]) $("#" + id).textContent = "трей → «Перезапустить Джарвиса»";
  }

  /* ---------- старт ---------- */
  mountSphere();
  try { if (localStorage.getItem("jarvis.v2.mini")) miniMode(true); } catch { /* приватное окно */ }
  connect();
  setInterval(() => { if (!document.hidden && S.online && !QUIET.on && !QUIET.away) refresh("v3", "center"); }, 60000);   // задержка ИИ и лимиты меняются без событий
})();
