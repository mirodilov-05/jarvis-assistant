/* Jarvis Ultra Console — the app.
 * The shell, the design and the dotted-globe core are the original project's
 * (jv.css + core.js + land.js); every tab talks to the REAL engine
 * (web_engine.py: the true core.process router and the real plugin logic). */
(function () {
  "use strict";

  /* ---------- helpers (the same shape as the original jv.js) ---------- */
  const $ = (s, el = document) => el.querySelector(s);
  const $$ = (s, el = document) => [...el.querySelectorAll(s)];
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const num = (v, d = 0) => (v == null || isNaN(v) ? "—" : Number(v).toLocaleString("ru-RU", { maximumFractionDigits: d }));
  const clamp = (v, a, b) => Math.min(b, Math.max(a, v));

  async function api(path, method = "GET", body) {
    const opt = { method, headers: {} };
    if (method !== "GET") opt.headers["Content-Type"] = "application/json";
    if (body !== undefined) opt.body = JSON.stringify(body);
    const r = await fetch(path, opt);
    const data = await r.json().catch(() => ({}));
    if (!r.ok) throw Object.assign(new Error(data.error || r.statusText || "ошибка"), { data });
    return data;
  }

  let toastT = 0;
  function toast(text) {
    const t = $("#toast"); t.textContent = text; t.classList.add("on");
    clearTimeout(toastT); toastT = setTimeout(() => t.classList.remove("on"), 3200);
  }

  /* ---------- icons: the original stroke set (subset) ---------- */
  const P = {
    home: "M3 11l9-8 9 8M5 9.5V21h14V9.5",
    chat: "M4 5h16v11H8l-4 4z",
    bolt: "M13 2L4 14h7l-1 8 9-12h-7z",
    check: "M4 12l5 5L20 6",
    list: "M9 6h11M9 12h11M9 18h11M4 6h.01M4 12h.01M4 18h.01",
    brain: "M9 4a3 3 0 00-3 3 3 3 0 00-2 5 3 3 0 002 5 3 3 0 006 1V4zM15 4a3 3 0 013 3 3 3 0 012 5 3 3 0 01-2 5 3 3 0 01-6 1",
    mic: "M12 3a3 3 0 00-3 3v6a3 3 0 006 0V6a3 3 0 00-3-3zM5 11a7 7 0 0014 0M12 18v3",
    send: "M4 12l16-8-6 16-3-7z",
    search: "M11 18a7 7 0 100-14 7 7 0 000 14zM20 20l-4-4",
    x: "M6 6l12 12M18 6L6 18",
    plus: "M12 5v14M5 12h14",
    trash: "M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3",
    cal: "M4 6h16v14H4zM4 10h16M9 3v4M15 3v4",
    note: "M5 4h10l4 4v12H5zM14 4v5h5",
    shield: "M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z",
    play: "M7 4l13 8-13 8z",
    refresh: "M20 11a8 8 0 10-2.3 5.7M20 4v7h-7",
    key: "M14 10a4 4 0 11-1.2-2.8L21 15v3h-3v2h-3l-2.5-2.5",
    inbox: "M3 5h18v14H3zM3 12h5l2 3h4l2-3h5",
    user: "M12 12a4 4 0 100-8 4 4 0 000 8zM4 21a8 8 0 0116 0",
    clock: "M12 21a9 9 0 100-18 9 9 0 000 18zM12 7v5l3 2",
    up: "M12 19V5M5 12l7-7 7 7",
  };
  const svg = (name, cls = "i") => `<svg class="${cls}" viewBox="0 0 24 24" aria-hidden="true"><path d="${P[name] || P.bolt}"/></svg>`;

  const card = (title, icon, body, x = "", cls = "") =>
    `<section class="card ${cls}"><div class="card-h">${icon ? `<span class="ic">${svg(icon)}</span>` : ""}<h3>${esc(title)}</h3>${x ? `<div class="x">${x}</div>` : ""}</div>${body}</section>`;
  const empty = (t, s = "") => `<div class="empty"><b>${esc(t)}</b>${esc(s)}</div>`;

  // профессиональное описание раздела: что этот модуль делает в проекте (видно на каждой вкладке)
  const HEADS = {
    home: "Пульт управления: живое состояние всех систем Джарвиса. Каждое сообщение в поле ввода уходит в настоящий роутер core.process() — тот же, что обрабатывает голос с микрофона.",
    chat: "Прямой разговор с Джарвисом. Внизу под каждым ответом — какой навык сработал и за сколько миллисекунд: так видно, что решения принимает локальный движок, а не демо.",
    inbox: "Единый инбокс проекта: сообщения из Telegram, WhatsApp, Instagram и почты собираются в один список и сортируются по важности. Веса считает функция score() плагина inbox — важные люди сверху, рассылки и промокоды вниз.",
    plan: "Планировщик дня: тайм-блоки из домашки и дел со сроками строит suggest_plan() плагина day_plan. Джарвис сам напоминает о начале блока и спрашивает «сделал?» — работает голосом, без экрана.",
    classroom: "Учёба: задания из Google Classroom достаются из школьной почты (IMAP) или по API. Письмо разбирает parse_email() — предмет, курс и дедлайн; одинаковые задания склеиваются, чтобы не дублироваться.",
    autoreply: "Автопилот ответов: Джарвис отвечает за вас в мессенджерах. Каждое сообщение проходит решающую машину decide() — деньги, пароли и коды из одноразовых сообщений никогда не отвечаются автоматически.",
    brain: "Самообучение: «ты ошибся, надо было…» становится уроком и попадает в промпт мозгу — Джарвис не повторяет исправленное. Уроки применяются по похожести фразы.",
    langs: "Четыре языка в одном движке: русский, узбекский, английский и японский. Понимается любая команда на любом языке, ответ приходит на языке речи — переключайтесь посреди разговора.",
    project: "Полное описание проекта: архитектура, модули, защита и цифры. Раздел для защиты диплома и инвесторской демонстрации.",
  };
  function tabHead(t) {
    return `<div class="tabhead"><h2>${esc(t.title)}</h2><p>${esc(HEADS[t.id] || t.sub || "")}</p></div>`;
  }
  const meter = (label, pct, sub = "") => {
    const p = clamp(Number(pct) || 0, 0, 100);
    const cls = p > 90 ? "bad" : p > 75 ? "warn" : "";
    return `<div class="meter"><div class="top-row"><b>${Math.round(p)}%</b><span>${esc(label)}</span></div><div class="bar ${cls}"><i style="width:${p}%"></i></div>${sub ? `<span class="faint small">${esc(sub)}</span>` : ""}</div>`;
  };
  const tag = (t, cls = "") => `<span class="tag ${cls}">${esc(t)}</span>`;
  const hm = (iso) => (iso ? String(iso).slice(11, 16) : "");

  /* ---------- state ---------- */
  const S = { state: null, scenarios: null, history: [], busy: false, msgs: [] };
  const TABS = [];
  const tab = (def) => TABS.push(def);
  let current = "";

  /* ---------- the shell (the original jv.js markup) ---------- */
  function shell() {
    document.body.insertAdjacentHTML("afterbegin", `
      <div class="backdrop" id="backdrop"></div>
      <div class="shell">
        <nav class="rail" aria-label="Разделы">
          <div class="brand"><span class="brand-dot" aria-hidden="true"></span><div><b>JARVIS</b><small>Ultra Console</small></div></div>
          <div id="tabs"></div>
          <div class="rail-foot">
            <button class="btn ghost sm" id="btnReset" title="Пересоздать демо-данные">${svg("refresh")}<span>Сбросить демо</span></button>
          </div>
          <div class="engine" id="engineBadge">
            <div class="dots"><i></i><span id="engSkills">движок…</span></div>
            <span id="engInfo" class="faint small"></span>
          </div>
        </nav>
        <div class="main">
          <header class="top">
            <div><h1 id="pgTitle">Главная</h1><div class="sub" id="pgSub"></div></div>
            <span class="grow"></span>
            <span class="pill" id="pillState"><span class="dot"></span><span>Запуск</span></span>
            <span class="pill" id="pillSkills" title="Навыки и плагины"><span class="dot"></span><span>—</span></span>
            <button class="btn icon round" id="btnStop" title="Очистить разговор">${svg("trash")}</button>
            <button class="btn icon mic" id="btnAsk" aria-pressed="false" title="Спросить Джарвиса">${svg("send")}</button>
          </header>
          <main class="view" id="view" tabindex="-1"></main>
        </div>
      </div>
      <div id="toast" role="status" aria-live="polite"></div>`);
    $("#tabs").innerHTML = TABS.map((t) => `<button class="tab" data-tab="${t.id}">${svg(t.icon)}<span>${esc(t.title)}</span></button>`).join("");
    $("#tabs").addEventListener("click", (e) => { const b = e.target.closest("[data-tab]"); if (b) go(b.dataset.tab); });
    $("#btnAsk").onclick = () => go("chat");
    $("#btnStop").onclick = () => { S.msgs = []; if (current === "chat") go("chat"); toast("Разговор очищен"); };
    $("#btnReset").onclick = async () => { await api("/reset", "POST", {}); S.state = null; toast("Демо-данные пересозданы"); go(current, true); poll(); };
  }

  function topbar() {
    const st = $("#pillState"); if (!st) return;
    const ok = S.state && S.state.meta.load_errors === 0;
    st.className = "pill " + (ok ? "on" : "bad");
    st.querySelector("span:last-child").textContent = ok ? "движок на связи" : "движок недоступен";
    const sk = $("#pillSkills"), m = S.state?.meta;
    sk.className = "pill " + (m && m.load_errors === 0 ? "on" : "bad");
    sk.querySelector("span:last-child").textContent = m ? `${num(m.skills)} навыков · ${num(m.modules)} плагинов` : "—";
    const e1 = $("#engSkills"), e2 = $("#engInfo");
    if (e1 && m) { e1.textContent = `движок жив · ${num(m.skills)} навыков`; e2.textContent = `аптайм ${num(m.uptime)} с · ошибок загрузки: ${m.load_errors}`; }
  }

  async function poll() {
    try { S.state = await api("/state"); } catch { return; }
    topbar();
    if (window.JarvisCore) JarvisCore.set({ sys: { cpu: S.state.meta?.cpu ?? 0, ram_pct: S.state.meta?.ram_pct ?? 0 }, gpu: null, cloud: {} });
    const t = TABS.find((x) => x.id === current);
    if (t && t.onData) t.onData($("#view"));
  }

  function go(id, force = false) {
    const t = TABS.find((x) => x.id === id) || TABS[0];
    if (t.id === current && !force) return;
    current = t.id;
    $$(".tab").forEach((b) => b.setAttribute("aria-current", b.dataset.tab === t.id ? "page" : "false"));
    $("#pgTitle").textContent = t.title; $("#pgSub").textContent = t.sub || "";
    const v = $("#view");
    if (window.JarvisCore) JarvisCore.setVisible(t.id === "home");
    v.innerHTML = ""; v.scrollTop = 0;
    Promise.resolve(t.render(v)).then(() => {                    // каждый раздел открывается своим описанием
      v.insertAdjacentHTML("afterbegin", tabHead(t));
    }).catch((e) => { v.innerHTML = card("Не удалось открыть раздел", "bolt", esc(e.message)); });
  }

  /* ---------- talking to the real router ---------- */
  async function askJarvis(text, el) {
    text = String(text || "").trim(); if (!text) return;
    S.msgs.push({ role: "user", content: text }); S.busy = true; drawMsgs(el);
    try {
      const r = await api("/process", "POST", { text });
      S.msgs.push({ role: "assistant", content: r.reply || "(пусто)",
        meta: `${r.skill ? tag(r.skill, "a") : ""}<span>${r.elapsed_ms} мс</span>${r.llm_failed ? tag("облако недоступно", "warn") : ""}` });
    } catch (e) { S.msgs.push({ role: "assistant", content: "Ошибка: " + e.message }); }
    S.busy = false; drawMsgs(el);
  }
  function md(text) {
    let t = esc(text);
    t = t.replace(/```(\w*)\n([\s\S]*?)```/g, (_, _l, c) => `<pre>${c}</pre>`);
    t = t.replace(/`([^`\n]+)`/g, "<code>$1</code>").replace(/\*\*([^*\n]+)\*\*/g, "<b>$1</b>");
    return t;
  }
  function drawMsgs(el) {
    const box = $("#msgs", el); if (!box) return;
    box.innerHTML = S.msgs.length ? S.msgs.map((m) => `<div class="msg ${m.role === "user" ? "me" : ""}">${md(m.content)}${m.meta ? `<div class="meta">${m.meta}</div>` : ""}</div>`).join("")
      + (S.busy ? `<div class="msg"><span class="typing"><i></i><i></i><i></i></span></div>` : "")
      : empty("Пока тихо", "Напишите ниже — фраза уйдёт в настоящий роутер Джарвиса");
    box.scrollTop = box.scrollHeight;
  }

  /* ====================================================================== HOME */
  function greet() {
    const h = new Date().getHours();
    return h < 5 ? "Доброй ночи" : h < 12 ? "Доброе утро" : h < 18 ? "Добрый день" : "Добрый вечер";
  }
  function heroHtml() {
    const d = new Date(), st = S.state || {}, m = st.meta || {};
    const hw = (st.classroom?.today || []).filter((i) => !i.done).length;
    const plan = (st.plan?.blocks || []).filter((b) => !b.done).length;
    const inbox = (st.inbox?.items || []).filter((i) => i.importance !== "low").length;
    const lessons = (st.brain?.lessons || []).length;
    return `<section class="hero"><div><div class="hero-hi">${esc(greet())}</div><div class="hero-time">${d.toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit" })}<span>${esc(d.toLocaleDateString("ru-RU", { weekday: "long", day: "numeric", month: "long" }))}</span></div></div>
      <div class="hero-chips">
        <span class="hchip">${svg("cal")} домашка: ${num(hw)}</span>
        <span class="hchip">${svg("check")} план: ${num(plan)} блоков</span>
        <span class="hchip">${svg("inbox")} важных: ${num(inbox)}</span>
        <span class="hchip">${svg("brain")} уроков: ${num(lessons)}</span>
        <button class="btn pri" id="planBtn">${svg("bolt")}Составь план на день</button>
      </div></section>`;
  }
  const QUICK = ["Что задали?", "Составь план на день", "Что важного?", "Мои уроки", "Автопилот черновики", "Что сдать завтра?"];

  // чем этот проект является — короткое позиционирование с живыми цифрами движка
  function aboutHtml() {
    const m = S.state?.meta || {};
    const lg = S.state?.lang || {};
    return `<section class="card about" id="aboutCard">
      <div class="card-h"><span class="ic">${svg("bolt")}</span><h3>Что это за проект</h3></div>
      <p class="about-lead">Джарвис — голосовой ассистент для Windows, который управляет компьютером и мессенджерами,
        ведёт учёбу и план дня, отвечает за вас — и учится на своих ошибках. Весь интерфейс этой панели живой:
        каждый клик уходит в настоящий движок проекта (core.py + плагины), а не в демонстрацию.</p>
      <div class="about-stats">
        <div><b>${num(m.skills)}</b><span>навыков</span></div>
        <div><b>${num(m.modules)}</b><span>плагинов</span></div>
        <div><b>4</b><span>языка: ru · uz · en · ja</span></div>
        <div><b>${esc(lg.reply_lang_name || "…")}</b><span>язык ответов</span></div>
        <div><b>${num(m.load_errors)}</b><span>ошибок загрузки</span></div>
      </div>
      <div class="chips" style="margin-top:12px">
        <button class="chip" data-go="project">${svg("bolt")}Как устроен проект</button>
        <button class="chip" data-go="langs">${svg("up")}Языки и демо для учителей</button>
        <button class="chip" data-go="autoreply">${svg("shield")}Защита денег и паролей</button>
      </div></section>`;
  }

  function widgetsHtml() {
    const st = S.state || {};
    const hw = st.classroom?.today || [];
    const next = hw.filter((i) => !i.done)[0];
    const plan = st.plan?.blocks || [];
    const top = (st.inbox?.items || [])[0];
    const w = [];
    w.push(card("Домашка на сегодня", "cal", next
      ? `<div class="rows"><div class="row">${svg("cal")}<div class="grow"><span class="t ell">${esc(next.course)}: ${esc(next.title)}</span><span class="s">${esc(next.due_ru || "без срока")}</span></div>${tag("дедлайн", "warn")}</div></div>`
      : empty("На сегодня чисто", "Скажите «что задали»")));
    w.push(card("План дня", "check", plan.length
      ? `<div class="rows">${plan.slice(0, 4).map((b) => `<div class="row"><span class="tag a">${esc(b.from)}</span><span class="grow ell">${esc(b.title)}</span>${b.done ? tag("готово", "ok") : ""}</div>`).join("")}</div>`
      : empty("План пуст", "«Составь план на день»")));
    w.push(card("Входящие", "inbox", top
      ? `<div class="rows"><div class="row">${top.source === "tg" ? svg("chat") : svg("note")}<div class="grow"><span class="t ell">${esc(top.name)}</span><span class="s ell">${esc(top.text)}</span></div><div class="imp">${meter("важность", top.score / 30 * 100)}</div></div></div>`
      : empty("Пусто")));
    w.push(card("Мозг Джарвиса", "brain", (st.brain?.lessons || []).length
      ? `<div class="rows">${st.brain.lessons.slice(0, 3).map((l) => `<div class="row">${svg("brain")}<span class="grow ell">${esc(l.trigger_text)} → ${esc(l.right_action)}</span>${l.occurrence_count > 1 ? tag(`×${l.occurrence_count}`) : ""}</div>`).join("")}</div>`
      : empty("Уроков нет", "Ошибитесь и поправьте — Джарвис запомнит")));
    return w.join("");
  }

  tab({ id: "home", title: "Главная", sub: "Ядро, состояние и главное на сегодня", icon: "home",
    render(el) {
      el.innerHTML = `${heroHtml()}<div class="home lay-left core-m">
        <section class="card core-card">
          <div class="core-wrap" id="coreWrap"></div>
          <div class="core-state" id="coreState">LOCAL MODE · SYSTEM STATUS: ${S.state?.meta?.load_errors === 0 ? "OPTIMAL" : "…"}</div>
          <div class="heard" id="heard">${S.msgs.length ? "Вы: " + esc(S.msgs[S.msgs.length - 2]?.content || "") : "Напишите Джарвису — фраза уйдёт в настоящий роутер"}</div>
          <div class="said" id="said">${esc(S.msgs[S.msgs.length - 1]?.content || "")}</div>
          <form class="ask" id="askForm"><input id="askIn" type="text" placeholder="Команда Джарвису…" aria-label="Команда" autocomplete="off"><button class="btn pri" type="submit">${svg("send")}</button></form>
          <div class="quick">${QUICK.map((q) => `<button class="chip" data-q="${esc(q)}">${esc(q)}</button>`).join("")}</div>
        </section>
        <div class="wgrid" id="wgrid" style="grid-template-columns:repeat(2,minmax(0,1fr))">
          <div style="grid-column:1/-1;display:grid">${aboutHtml()}</div>
          ${widgetsHtml()}
        </div>
      </div>`;
      const wrap = $("#coreWrap");
      const cv = document.createElement("canvas"); cv.id = "orb"; cv.setAttribute("aria-label", "Ядро Джарвиса");
      wrap.appendChild(cv);
      setTimeout(() => { if (window.JarvisCore && !cv.dataset.mounted) { JarvisCore.mount(cv); cv.dataset.mounted = "1"; JarvisCore.set({ status: "listening", core: "globe" }); } }, 0);
      $("#askForm").onsubmit = (e) => { e.preventDefault(); const v = $("#askIn").value; $("#askIn").value = ""; askJarvis(v, el); };
      el.onclick = async (e) => {
        const g = e.target.closest("[data-go]"); if (g) return go(g.dataset.go);
        const q = e.target.closest("[data-q]"); if (q) { if (q.dataset.q === "Составь план на день") { await api("/plan", "POST", { op: "generate" }); await poll(); toast("План составлен"); return go("home", true); } return askJarvis(q.dataset.q, el); }
        if (e.target.closest("#planBtn")) { await api("/plan", "POST", { op: "generate" }); await poll(); go("home", true); toast("План на день готов"); }
      };
    },
    onData() {
      const h = $("#heard"), s = $("#said");
      const me = [...S.msgs].reverse().find((m) => m.role === "user");
      const jv = [...S.msgs].reverse().find((m) => m.role === "assistant");
      if (h) h.textContent = me ? "Вы: " + me.content : h.textContent;
      if (s) s.textContent = jv ? jv.content : s.textContent;
      const g = $("#wgrid"); if (g) g.innerHTML = `<div style="grid-column:1/-1;display:grid">${aboutHtml()}</div>` + widgetsHtml();
      const hero = $(".hero"); if (hero) { const x = document.createElement("div"); x.innerHTML = heroHtml(); hero.replaceWith(x.firstElementChild); $("#planBtn").onclick = async () => { await api("/plan", "POST", { op: "generate" }); await poll(); go("home", true); }; }
    },
  });

  /* ====================================================================== CHAT */
  tab({ id: "chat", title: "Разговор", sub: "Настоящий роутер core.process() — навык виден под ответом", icon: "chat",
    render(el) {
      el.innerHTML = `<div class="chat" style="height:calc(100dvh - 64px - 62px)"><div class="msgs" id="msgs" aria-live="polite"></div>
        <form class="composer" id="chatForm"><div class="line"><textarea id="chatIn" rows="1" placeholder="Команда или вопрос. Enter — отправить" aria-label="Сообщение"></textarea>
        <button class="btn pri" type="submit">${svg("send")}Отправить</button></div>
        <div class="chips">${QUICK.map((q) => `<button type="button" class="chip" data-q="${esc(q)}">${esc(q)}</button>`).join("")}</div></form></div>`;
      drawMsgs(el);
      const inp = $("#chatIn");
      inp.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); $("#chatForm").requestSubmit(); } });
      $("#chatForm").onsubmit = (e) => { e.preventDefault(); const v = inp.value; inp.value = ""; askJarvis(v, el); };
      el.onclick = (e) => { const q = e.target.closest("[data-q]"); if (q) askJarvis(q.dataset.q, el); };
      inp.focus();
    },
  });

  /* ====================================================================== INBOX */
  const SRC_ICON = { tg: "chat", wa: "chat", ig: "user", mail: "note", classroom: "cal" };
  tab({ id: "inbox", title: "Входящие", sub: "Все чаты в одном списке, отсортированы по важности", icon: "inbox",
    render(el) {
      const st = S.state || {};
      const items = st.inbox?.items || [];
      el.innerHTML = `<div class="grid g-side">
        ${card("Важное за день", "bolt", `<div class="msg">${esc(st.inbox?.digest || "—")}</div>`, "", "")}
        ${card("Научить важности", "brain", `<p class="note">Скажите, кто важен — Джарвис держит его наверху. Морфологию понимает: «мама важна», «папа важен».</p>
          <form class="line" id="teachForm"><input id="teachName" type="text" placeholder="Имя или канал: мама, учитель, промокоды…" aria-label="Кто важен">
          <button class="btn pri" type="submit">${svg("plus")}Важен</button>
          <button class="btn danger" type="button" id="teachNo">Неважен</button></form>`, "")}
        <div class="grid">
        ${card(`Непрочитанное · ${items.length}`, "inbox", items.length
          ? `<div class="rows">${items.map((i) => `<div class="row" style="align-items:center">
              ${svg(SRC_ICON[i.source] || "note")}
              <div class="grow" style="min-width:0"><span class="t ell">${esc(i.name)} ${i.group ? tag("группа") : ""}</span><span class="s ell">${esc(i.text)}</span></div>
              <div class="imp">${meter("важность", i.score / 30 * 100, i.score + " из 30")}</div>
              ${i.importance === "high" ? tag("важно", "a") : i.importance === "mid" ? tag("средне") : tag("мимо")}
              ${i.unread ? tag(i.unread + " непр.") : ""}
            </div>`).join("")}</div>`
          : empty("Пусто", "Скажите «что важного»"))}
        ${card("Контакты и веса", "user", Object.entries(st.inbox?.contacts || {}).length
          ? `<div class="rows">${Object.entries(st.inbox.contacts).map(([n, w]) => `<div class="row"><span class="grow">${esc(n)}</span><span class="mono muted">${w > 0 ? "+" : ""}${w}</span>${tag(w > 0 ? "важен" : "игнор", w > 0 ? "ok" : "")}</div>`).join("")}</div>`
          : empty("Никого не учили"))}
        </div></div>`;
      $("#teachForm", el).onsubmit = async (e) => {
        e.preventDefault();
        const name = $("#teachName", el).value.trim(); if (!name) return;
        S.state = await api("/inbox/teach", "POST", { name, important: true });
        toast(`${name} — важно`); go("inbox", true);
      };
      $("#teachNo", el).onclick = async () => {
        const name = $("#teachName", el).value.trim(); if (!name) return;
        S.state = await api("/inbox/teach", "POST", { name, important: false });
        toast(`${name} — неважно`); go("inbox", true);
      };
    },
  });

  /* ====================================================================== PLAN */
  tab({ id: "plan", title: "План дня", sub: "Тайм-блоки, автоплан из домашки и дел, голосовые пинки", icon: "check",
    render(el) {
      const st = S.state || {};
      const blocks = st.plan?.blocks || [];
      el.innerHTML = `<div class="grid g-side">
        ${card(`План на сегодня · ${blocks.length}`, "check", blocks.length
          ? `<div class="rows">${blocks.map((b) => `<div class="row" style="${b.done ? "opacity:.45" : ""}">
              <button class="check ${b.done ? "on" : ""}" data-n="${b.id.slice(1)}" aria-label="Готово">${svg("check")}</button>
              <div class="grow" style="min-width:0"><span class="t ell" style="${b.done ? "text-decoration:line-through" : ""}">${esc(b.title)}</span><span class="s">${esc(b.from)}–${esc(b.to)} · ${esc(b.kind)}</span></div>
              ${b.done ? tag("сделано", "ok") : tag("ждёт")}
            </div>`).join("")}</div>
            <div class="chips" style="margin-top:12px"><button class="btn sm" id="planGen">${svg("bolt")}Составь план на день</button>
            <button class="btn sm danger" id="planClear">${svg("trash")}Очистить</button></div>`
          : `${empty("План пуст", "Автоплан собирается из домашки и дел со сроками")}<div class="chips" style="justify-content:center"><button class="btn pri" id="planGen">${svg("bolt")}Составь план на день</button></div>`)}
        <div class="grid">
        ${card("Добавить блок", "plus", `<p class="note">Время понимается по-человечески: «с 16 до 18», «в 16 на 2 часа», «в 9 вечера», «в полдень».</p>
          <form id="planForm"><div class="field"><label class="lbl" for="planTitle">Что</label><input id="planTitle" type="text" placeholder="Бассейн, домашка, репетитор…"></div>
          <div class="field"><label class="lbl" for="planTime">Когда</label><input id="planTime" type="text" placeholder="с 17 до 18:30"></div>
          <button class="btn pri" type="submit">${svg("plus")}В план</button></form>`, "")}
        ${card("Как строится автоплан", "brain", `<div class="kv"><span>Домашка</span><b>90 мин + перерывы</b></div><div class="kv"><span>Дела со сроком</span><b>45 мин</b></div><div class="kv"><span>Перерывы</span><b>15 мин</b></div><div class="kv"><span>Учёбы в день</span><b>не больше 4 часов</b></div>`)}
        </div></div>`;
      const gen = $("#planGen", el); if (gen) gen.onclick = async () => { S.state = await api("/plan", "POST", { op: "generate" }); toast("План составлен"); go("plan", true); };
      const clr = $("#planClear", el); if (clr) clr.onclick = async () => { S.state = await api("/plan", "POST", { op: "clear" }); toast("План очищен"); go("plan", true); };
      $("#planForm", el).onsubmit = async (e) => {
        e.preventDefault();
        const r = await api("/plan", "POST", { op: "add", title: $("#planTitle", el).value.trim() || "Дело", time: $("#planTime", el).value.trim() });
        S.state = r;
        if (!r.ok) return toast(r.error || "Не получилось");
        toast(`Записал: ${r.block.from}–${r.block.to} ${r.block.title}`); go("plan", true);
      };
      el.onclick = async (e) => {
        const c = e.target.closest("[data-n]"); if (!c) return;
        const r = await api("/plan", "POST", { op: "done", n: Number(c.dataset.n) });
        S.state = r; if (r.ok) toast("Отлично, закрыт"); go("plan", true);
      };
    },
  });

  /* ====================================================================== CLASSROOM */
  tab({ id: "classroom", title: "Учёба", sub: "Домашка из Google Classroom: почта и API, дедлайны на неделю", icon: "cal",
    render(el) {
      const st = S.state || {};
      const items = st.classroom?.items || [];
      const week = st.classroom?.week || {};
      const emails = S.scenarios?.emails || [];
      el.innerHTML = `<div class="grid g-side">
        ${card(`Домашка · ${items.filter((i) => !i.done).length} открытых`, "cal", items.length
          ? `<div class="rows">${items.map((i) => `<div class="row" style="${i.done ? "opacity:.45" : ""}">
              ${svg(i.kind === "grade" ? "check" : "cal")}
              <div class="grow" style="min-width:0"><span class="t ell" style="${i.done ? "text-decoration:line-through" : ""}">${esc(i.course)}: ${esc(i.title)}</span><span class="s">${esc(i.kind === "grade" ? "оценка" : i.kind === "material" ? "материал" : "задание")}</span></div>
              ${i.due_ru === "сегодня" ? tag("сегодня", "bad") : i.due_ru?.startsWith("просрочено") ? tag(i.due_ru, "bad") : i.due_ru && i.due_ru !== "без срока" ? tag(i.due_ru, "warn") : tag("без срока")}
              ${i.done ? tag("сдано", "ok") : `<button class="btn sm" data-done="${esc(i.course)}">${svg("check")}Сдано</button>`}
            </div>`).join("")}</div>`
          : empty("Ничего не задано", "Подключите почту или API"))}
        <div class="grid">
        ${card("Дедлайны недели", "clock", Object.keys(week).length
          ? `<div class="rows">${Object.entries(week).map(([d, list]) => `<div class="row">${svg("clock")}<div class="grow"><span class="t">${esc(d === new Date().toISOString().slice(0, 10) ? "сегодня" : d)}</span><span class="s">${esc(list.map((i) => i.course).join(", "))}</span></div>${tag(list.length + " шт.", "warn")}</div>`).join("")}</div>`
          : empty("На неделе пусто"))}
        ${card("Проверка парсера писем", "note", `<p class="note">Настоящий parse_email(): возьмёт предмет, курс и дедлайн из письма Google Classroom.</p>
          <div class="chips" id="mailChips">${emails.map((m, i) => `<button class="chip" data-mail="${i}" title="${esc(m.subject)}">${esc(m.subject.slice(0, 42))}…</button>`).join("")}</div>
          <div id="mailOut" style="margin-top:12px"></div>`)}
        </div></div>`;
      el.onclick = async (e) => {
        const d = e.target.closest("[data-done]");
        if (d) { const r = await api("/classroom/done", "POST", { text: d.dataset.done }); S.state = r; toast(r.ok ? `Отметил: ${r.title}` : "Не нашёл такое"); return go("classroom", true); }
        const m = e.target.closest("[data-mail]");
        if (m) {
          const mail = emails[Number(m.dataset.mail)];
          const r = await api("/classroom/parse", "POST", { subject: mail.subject, from_addr: mail.from_addr, body: mail.body });
          $("#mailOut", el).innerHTML = r.parsed
            ? `<div class="msg"><b>${esc(r.parsed.course)}</b> · ${esc(r.parsed.title)}<div class="meta">${tag(r.parsed.kind)}${tag("дедлайн: " + (r.due_ru || "—"), "warn")}${tag("важность " + r.score, "a")}</div></div>`
            : `<div class="msg">Не письмо Classroom — Джарвис его не трогает.</div>`;
        }
      };
    },
  });

  /* ====================================================================== AUTOREPLY */
  const MODES = [["off", "Выключено"], ["drafts", "Черновики"], ["trusted", "Доверенным"], ["all", "Автопилот"]];
  const ACTIONS = { skip: ["не отвечать", "bad"], draft: ["черновик", "warn"], send: ["отправить", "ok"] };
  tab({ id: "autoreply", title: "Автоответы", sub: "Джарвис отвечает за вас — с защитой денег, паролей и репутации", icon: "send",
    render(el) {
      const st = S.state || {};
      const ar = st.autoreply || {};
      const scen = S.scenarios?.scenarios || [];
      const MODE_NAMES = Object.fromEntries(MODES);
      el.innerHTML = `<div class="grid g-side">
        <div class="grid">
        ${card("Режим", "bolt", `<div class="seg" role="group" id="modeSeg" style="width:100%">${MODES.map(([k, n]) => `<button type="button" data-mode="${k}" aria-pressed="${ar.mode === k}" style="flex:1">${n}</button>`).join("")}</div>
          <p class="note" style="margin-top:10px">Сейчас: <b>${esc(MODE_NAMES[ar.mode] || ar.mode)}</b>. Черновики пишутся всегда — отправка только по правилам ниже.</p>`)}
        ${card("Кому можно, кому нельзя", "shield", `<div class="rows">
            <div class="row"><span class="grow"><b>Доверенные</b><small class="s">автоответ в режиме «доверенным»</small></span><span class="chips">${(ar.trusted || []).map((t) => `<span class="chip on">${esc(t)}</span>`).join("") || tag("никто")}</span></div>
            <div class="row"><span class="grow"><b>Чёрный список</b><small class="s">никогда не отвечать</small></span><span class="chips">${(ar.never || []).map((t) => `<span class="chip">${esc(t)}</span>`).join("") || tag("пусто")}</span></div>
            <div class="row"><span class="grow"><b>Instagram</b><small class="s">отдельное разрешение, по умолчанию черновик</small></span><label class="sw"><input type="checkbox" id="igSw" ${ar.ig_autopilot ? "checked" : ""} aria-label="Instagram автопилот"><span></span></label></div>
          </div>`)}
        ${card("Ограничения", "clock", `<div class="kv"><span>Ответов в час</span><b>не больше ${num(ar.max_hour)}</b></div>
          <div class="kv"><span>Пауза между ответами</span><b>${num(ar.min_gap_s)} c</b></div>
          <div class="kv"><span>Тихие часы</span><b>${ar.quiet?.[0] ?? 23}:00–${ar.quiet?.[1] ?? 8}:00</b></div>
          <div class="kv"><span>Опасные темы</span><b>${tag("деньги, пароли, коды — всегда владельцу", "bad")}</b></div>`)}
        </div>
        <div class="grid">
        ${card("Симулятор решения", "brain", `<p class="note">Выберите сцену — Джарвис прогонит сообщение через настоящий decide() и покажет каждый шаг.</p>
          <div class="chips" id="scenChips">${scen.map((s) => `<button class="chip" data-scen="${s.id}">${esc(s.title)}</button>`).join("")}</div>
          <div id="scenOut" style="margin-top:14px"></div>`)}
        ${card("Журнал", "list", (ar.log || []).length
          ? `<div class="rows">${[...ar.log].reverse().slice(0, 8).map((l) => `<div class="row">${svg(ACTIONS[l.action]?.[0] === "отправить" ? "send" : "note")}<div class="grow" style="min-width:0"><span class="t ell">${esc(l.name || l["in"] || l.incoming || "")}: ${esc((l.reply || l.reason || "") + "")}</span><span class="s">${esc(hm(l.at))} · ${esc(l.action)}</span></div>${tag(ACTIONS[l.action]?.[0] || l.action, ACTIONS[l.action]?.[1] || "")}</div>`).join("")}</div>`
          : empty("Пока тихо", "Прогоните симулятор"))}
        </div></div>`;
      $("#modeSeg", el).onclick = async (e) => {
        const b = e.target.closest("[data-mode]"); if (!b) return;
        S.state = await api("/autoreply", "POST", { op: "mode", mode: b.dataset.mode });
        toast("Режим: " + b.textContent); go("autoreply", true);
      };
      $("#igSw", el).onchange = async (e) => {
        S.state = await api("/autoreply", "POST", { op: "ig", value: e.target.checked });
        toast(e.target.checked ? "Instagram автопилот разрешён" : "Instagram — снова только черновики");
      };
      const run = async (id, simulate) => {
        const r = await api("/autoreply", "POST", { op: simulate ? "simulate" : "decide", scenario: id });
        const act = ACTIONS[r.verdict.action];
        $("#scenOut", el).innerHTML = `
          <div class="msg" style="max-width:none"><b>${esc(r.item.name)}</b> (${esc(r.item.source)}): ${esc(r.item.text)}</div>
          <div class="trace" style="margin:10px 0">${r.steps.map((s) => `<div class="step ${s.blocked ? "bad" : "ok"}"><span class="mark">${svg(s.blocked ? "x" : "check")}</span><span>${esc(s.label)}</span><span class="d">${esc(s.detail || "")}</span></div>`).join("")}</div>
          <div class="msg" style="max-width:none;border-color:rgba(var(--a-rgb),.4)">Вердикт: <b>${act[0].toUpperCase()}</b> — ${esc(r.verdict.reason)}
            ${r.draft ? `<div class="meta">${tag("черновик", "a")} ${esc(r.draft)}${r.draft_is_fallback ? tag("запасная фраза — облако недоступно", "warn") : ""}</div>` : ""}</div>
          ${r.style_prompt ? `<details style="margin-top:10px"><summary class="muted small" style="cursor:pointer">Промпт стиля (как Джарвис пишет за вас)</summary><div class="prompt-box" style="margin-top:8px">${esc(r.style_prompt)}</div></details>` : ""}
          ${simulate ? `<div class="chips" style="margin-top:10px"><button class="chip on" data-scen="${id}">Ещё раз</button></div>` : ""}`;
        S.state = await api("/state"); topbar();
        $$("#scenChips .chip", el).forEach((c) => c.classList.toggle("on", c.dataset.scen === id));
        if (simulate) go("autoreply", true);
      };
      $("#scenChips", el).onclick = (e) => { const c = e.target.closest("[data-scen]"); if (c) run(c.dataset.scen, false); };
      el.addEventListener("click", (e) => { const c = e.target.closest("#scenOut [data-scen]"); if (c) run(c.dataset.scen, true); });
    },
  });

  /* ====================================================================== BRAIN */
  tab({ id: "brain", title: "Мозг", sub: "Самообучение: «ты ошибся, надо было…» — и урок применяется", icon: "brain",
    render(el) {
      const st = S.state || {};
      const lessons = st.brain?.lessons || [];
      el.innerHTML = `<div class="grid g-side">
        ${card(`Мои уроки · ${lessons.length}`, "brain", lessons.length
          ? `<div class="rows">${lessons.map((l) => `<div class="row">${svg("brain")}
              <div class="grow" style="min-width:0"><span class="t ell">«${esc(l.trigger_text)}» → ${esc(l.right_action)}</span><span class="s">${esc(l.created_ru || "")}${l.resolved ? " · закрыт" : l.occurrence_count > 1 ? ` · повторялся ${l.occurrence_count} раза` : ""}</span></div>
              ${l.resolved ? tag("закрыт") : tag("живой", "a")}
              ${l.resolved ? "" : `<button class="btn sm danger" data-forget="${esc(l.trigger_text.split(" ").slice(0, 2).join(" "))}">${svg("x")}</button>`}
            </div>`).join("")}</div><p class="note" style="margin-top:10px">Уроки попадают в промпт мозгу: Джарвис больше не повторяет исправленное.</p>`
          : empty("Уроков нет", "Ошибитесь и скажите «ты ошибся, надо было…»"))}
        <div class="grid">
        ${card("Понять с первого раза", "search", `<p class="note">Проверьте, какой урок подберётся под фразу — то же подобие, что в промпте.</p>
          <form class="line" id="simForm"><input id="simQ" type="text" placeholder="поставь музыку…" aria-label="Фраза"><button class="btn pri" type="submit">${svg("search")}Похоже на</button></form>
          <div class="sim" id="simOut" style="margin-top:12px"></div>`)}
        ${card("Как это работает", "bolt", `<div class="kv"><span>Поправка</span><b>«ты ошибся, надо было X»</b></div>
          <div class="kv"><span>Вопрос</span><b>«ты не так понял» → «надо было X»</b></div>
          <div class="kv"><span>Правило</span><b>«запомни правило: …»</b></div>
          <div class="kv"><span>Применение</span><b>похожая фраза → подсказка мозгу</b></div>
          <div class="kv"><span>Забыть</span><b>«забудь урок про …»</b></div>`)}
        </div></div>`;
      $("#simForm", el).onsubmit = async (e) => {
        e.preventDefault();
        const q = $("#simQ", el).value.trim(); if (!q) return;
        const r = await api("/brain", "POST", { op: "match", text: q });
        $("#simOut", el).innerHTML = (r.matches || []).length
          ? r.matches.map((m) => `<div class="s"><div class="t">${esc(m.lesson)}</div>${meter("похожесть", m.similarity * 100)}</div>`).join("")
          : empty("Уроков нет");
      };
      el.onclick = async (e) => {
        const f = e.target.closest("[data-forget]"); if (!f) return;
        const r = await api("/brain", "POST", { op: "forget", word: f.dataset.forget });
        S.state = r; toast(r.ok ? "Урок забыт" : "Такого урока не было"); go("brain", true);
      };
    },
  });

  /* ====================================================================== LANGS */
  // демо для учителей: одна и та же команда на трёх языках — через настоящий роутер
  const LANG_DEMO = [
    { title: "Открыть чаты / мессенджеры", icon: "chat",
      items: [["открой чаты", "ru"], ["open the chats", "en"], ["チャットを開いて", "ja"]] },
    { title: "Который час", icon: "clock",
      items: [["который час", "ru"], ["what time is it", "en"], ["今何時ですか", "ja"]] },
    { title: "Что задали (домашка)", icon: "cal",
      items: [["что задали", "ru"], ["what's the homework", "en"], ["宿題は何ですか", "ja"]] },
    { title: "План на день", icon: "check",
      items: [["мой план", "ru"], ["my plan", "en"], ["私の予定は？", "ja"]] },
    { title: "Переключить язык голосом", icon: "up",
      items: [["переключи на английский", "ru"], ["switch to japanese", "en"], ["日本語にして", "ja"]] },
  ];
  const LANG_UI = { auto: "Авто — следует за речью", ru: "Русский", uz: "O'zbek", en: "English", ja: "日本語" };

  tab({ id: "langs", title: "Языки", sub: "ru · uz · en · ja: понимает все, отвечает на языке речи", icon: "up",
    render(el) {
      const lg = S.state?.lang || {};
      const cur = lg.reply_lang || "auto";
      el.innerHTML = `<div class="grid g-side">
        <div class="grid">
        ${card("Язык ответов Джарвиса", "up", `<p class="note">В режиме «Авто» Джарвис отвечает на том языке, на котором вы говорите — переключайтесь посреди разговора, и ответ придёт на новом языке. Фиксация нужна, когда один человек показывает проект разным людям: закрепите язык — и Джарвис будет говорить только на нём.</p>
          <div class="seg langseg" role="group" style="width:100%">
            ${Object.entries(LANG_UI).map(([k, n]) => `<button type="button" data-lang="${k}" aria-pressed="${cur === k}" style="flex:1">${esc(n)}</button>`).join("")}
          </div>
          <p class="note" style="margin-top:10px">Сейчас: <b>${esc(LANG_UI[cur] || cur)}</b>${cur === "auto" ? " — говорите на любом из четырёх" : " — закреплён голосом до «язык авто»"}. Переключается и голосом: «переключи на английский», "switch to english", 「日本語にして」, "tilni o'zbekchaga o'tkaz".</p>`)}
        ${card("Демо для учителей: одна команда — три языка", "brain", `<p class="note">Нажмите любую фразу — она уйдёт в настоящий роутер core.process() с языком фразы. Ответ Джарвиса придёт на том же языке. Так же это работает голосом: язык речи определяет Whisper, паттерны навыков написаны на всех четырёх языках.</p>
          <div class="langdemo" id="langDemo">${LANG_DEMO.map((g, gi) => `
            <div class="langrow">
              <span class="langlabel">${svg(g.icon)}${esc(g.title)}</span>
              <span class="chips">${g.items.map(([t, l]) => `<button class="chip" data-demo="${gi}|${esc(t)}|${l}">${esc(t)}</button>`).join("")}</span>
            </div>`).join("")}
          </div>
          <div id="demoOut" style="margin-top:14px"></div>`)}
        </div>
        <div class="grid">
        ${card("Как это устроено внутри", "bolt", `<div class="kv"><span>Определение речи</span><b>Whisper LID → ru/uz/en/ja</b></div>
          <div class="kv"><span>Синтез голоса</span><b>Edge TTS: Dmitry · Andrew · Keita</b></div>
          <div class="kv"><span>Паттерны навыков</span><b>на всех 4 языках в каждом плагине</b></div>
          <div class="kv"><span>Язык ответа</span><b>core.user_lang() — авто или фикс</b></div>
          <div class="kv"><span>Японские фразы</span><b>「テレグラムを開いて」「宿題は何」「日本語にして」</b></div>`)}
        ${card("Что понимается на всех языках", "list", `<div class="rows">
            <div class="row">${svg("chat")}<span class="grow">Открытие и закрытие программ, чатов и сайтов</span>${tag("apps.py")}</div>
            <div class="row">${svg("cal")}<span class="grow">Домашка, дедлайны, «сдано алгебра»</span>${tag("classroom.py")}</div>
            <div class="row">${svg("check")}<span class="grow">План дня и добавление тайм-блоков</span>${tag("day_plan.py")}</div>
            <div class="row">${svg("inbox")}<span class="grow">Единый инбокс и важность контактов</span>${tag("inbox.py")}</div>
            <div class="row">${svg("send")}<span class="grow">Режимы автоответов</span>${tag("autoreply.py")}</div>
            <div class="row">${svg("brain")}<span class="grow">Самообучение: «ты ошибся» / "you got it wrong" / 「間違えた」</span>${tag("corrections.py")}</div>
            <div class="row">${svg("clock")}<span class="grow">Время, дата, счёт, приветствия</span>${tag("basics.py")}</div>
          </div>`)}
        </div></div>`;
      $$(".langseg [data-lang]", el).forEach((b) => {
        b.onclick = async () => {
          const r = await api("/lang", "POST", { code: b.dataset.lang });
          S.state = Object.assign(S.state || {}, { lang: r });
          toast(b.dataset.lang === "auto" ? "Ответы следуют за вашей речью" : "Язык ответов: " + b.textContent);
          go("langs", true);
        };
      });
      const out = $("#demoOut", el);
      const runDemo = async (text, lang, btn) => {
        out.innerHTML = `<div class="msg"><span class="typing"><i></i><i></i><i></i></span></div>`;
        try {
          const r = await api("/process", "POST", { text, lang });
          out.innerHTML = `<div class="msg"><b>${esc(lang)}</b> «${esc(text)}» → <b>${esc(r.reply || "(пусто)")}</b>
            <div class="meta">${r.skill ? tag(r.skill, "a") : ""}<span>${r.elapsed_ms} мс</span><span>ответ на ${esc(LANG_UI[r.lang] || r.lang)}</span></div></div>`;
        } catch (e) {
          out.innerHTML = `<div class="msg">Ошибка: ${esc(e.message)}</div>`;
        }
        $$("#langDemo .chip.on", el).forEach((c) => c.classList.remove("on"));
        if (btn) btn.classList.add("on");
      };
      el.onclick = (e) => {
        const d = e.target.closest("[data-demo]");
        if (!d) return;
        const [gi, text, lang] = d.dataset.demo.split("|");
        runDemo(text, lang, d);
      };
    },
  });

  /* ====================================================================== PROJECT */
  tab({ id: "project", title: "Проект", sub: "Архитектура, модули, защита и цифры — полное описание", icon: "bolt",
    render(el) {
      const m = S.state?.meta || {};
      el.innerHTML = `<div class="grid g-side">
        <div class="grid">
        ${card("Позиционирование", "bolt", `<p class="about-lead" style="font-size:14.5px">Джарвис — голосовой ассистент для Windows с самообучением: управляет компьютером и телевизором, читает и пишет в Telegram, WhatsApp и Instagram, следит за учёбой в Google Classroom, планирует день, отвечает за вас — и никогда не трогает деньги и пароли. Работает на четырёх языках без переключения настроек.</p>
          <div class="about-stats" style="margin-top:12px">
            <div><b>${num(m.skills)}</b><span>навыков</span></div>
            <div><b>${num(m.modules)}</b><span>плагинов</span></div>
            <div><b>4</b><span>языка</span></div>
            <div><b>3</b><span>мессенджера + почта</span></div>
            <div><b>0</b><span>клавиш для работы</span></div>
          </div>`)}
        ${card("Архитектура: как фраза становится действием", "brain", `<div class="trace">
            <div class="step ok"><span class="mark">${svg("mic")}</span><span>Голос → Whisper (GPU ~0.3 с) определяет и текст, и язык — ru/uz/en/ja</span></div>
            <div class="step ok"><span class="mark">${svg("bolt")}</span><span>core.route() чистит фразу и ищет готовый навык — мгновенно, без сети</span></div>
            <div class="step ok"><span class="mark">${svg("brain")}</span><span>Не нашлось — думает мозг: Groq/Gemini с инструментами (agent.py)</span></div>
            <div class="step ok"><span class="mark">${svg("check")}</span><span>Опасное (деньги, пароли, удаление) — только с подтверждения</span></div>
            <div class="step ok"><span class="mark">${svg("up")}</span><span>«Ты ошибся, надо было…» → урок → в следующий раз делает правильно</span></div>
          </div>
          <p class="note" style="margin-top:10px">Навык — это .py-файл в plugins/: декоратор @skill объявляет паттерны на каждом языке. Новый навык не требует правок ядра — файл кладётся в папку и подхватывается при следующем запуске.</p>`)}
        ${card("Карта модулей", "list", `<div class="rows">
            <div class="row"><b style="min-width:120px">core.py</b><span class="grow">роутер: реестр навыков, языки, режимы, подтверждения</span></div>
            <div class="row"><b style="min-width:120px">assistant.py</b><span class="grow">ухо и голос: микрофон, Wake-Word, Whisper, TTS (Piper/Edge)</span></div>
            <div class="row"><b style="min-width:120px">agent.py</b><span class="grow">мозг: бесплатные LLM с инструментами, цепочки команд</span></div>
            <div class="row"><b style="min-width:120px">plugins/</b><span class="grow">${num(m.modules)} плагинов: программы, музыка, телевизор, дела, заметки…</span></div>
            <div class="row"><b style="min-width:120px">Ultra-слой</b><span class="grow">classroom · inbox · day_plan · autoreply · corrections · langs</span></div>
            <div class="row"><b style="min-width:120px">learning/</b><span class="grow">самообучение: уроки, автопсевдонимы, оценка ответов</span></div>
            <div class="row"><b style="min-width:120px">cognition/</b><span class="grow">эпизодическая память, эмоции, характер, защита</span></div>
            <div class="row"><b style="min-width:120px">web/</b><span class="grow">эта панель и окно ассистента — единая дизайн-система</span></div>
          </div>`)}
        </div>
        <div class="grid">
        ${card("Безопасность", "shield", `<div class="rows">
            <div class="row">${svg("shield")}<span class="grow">Деньги, пароли и коды из сообщений — никогда не отвечаются автоматически</span>${tag("жёстко", "bad")}</div>
            <div class="row">${svg("shield")}<span class="grow">Отправка сообщений — только после «да» голосом</span>${tag("подтверждение")}</div>
            <div class="row">${svg("shield")}<span class="grow">Instagram-автопилот — отдельное разрешение, по умолчанию черновики</span>${tag("отдельно")}</div>
            <div class="row">${svg("shield")}<span class="grow">Ключи — в Windows Credential Manager, не в файлах репозитория</span>${tag("секреты")}</div>
            <div class="row">${svg("shield")}<span class="grow">Тихие часы, лимит ответов в час, паузы между ответами</span>${tag("лимиты")}</div>
          </div>`)}
        ${card("Каналы", "chat", `<div class="rows">
            <div class="row"><b style="min-width:110px">голос</b><span class="grow">микрофон → Whisper → навыки → Edge TTS/Piper</span></div>
            <div class="row"><b style="min-width:110px">текст</b><span class="grow">Ctrl+Alt+J — окно для печати команд</span></div>
            <div class="row"><b style="min-width:110px">панель</b><span class="grow">эта веб-консоль: тот же роутер, что и голос</span></div>
            <div class="row"><b style="min-width:110px">Telegram</b><span class="grow">удалённое управление и уведомления</span></div>
          </div>`)}
        ${card("Живые цифры движка", "clock", `<div class="kv"><span>Навыков загружено</span><b>${num(m.skills)}</b></div>
          <div class="kv"><span>Плагинов</span><b>${num(m.modules)}</b></div>
          <div class="kv"><span>Ошибок загрузки</span><b>${num(m.load_errors)}</b></div>
          <div class="kv"><span>Аптайм панели</span><b>${num(m.uptime)} c</b></div>
          <div class="kv"><span>Процессор / память</span><b>${num(m.cpu)}% / ${num(m.ram_pct)}%</b></div>`)}
        </div></div>`;
    },
  });

  /* ---------- start ---------- */
  window.addEventListener("DOMContentLoaded", async () => {
    shell();
    try { S.scenarios = await api("/scenarios"); } catch { S.scenarios = null; }
    await poll();
    go(location.hash.match(/^#\/(\w+)/)?.[1] || "home");
    setInterval(poll, 4000);
    addEventListener("hashchange", () => { const id = location.hash.match(/^#\/(\w+)/)?.[1]; if (id && id !== current) go(id); });
  });
})();
