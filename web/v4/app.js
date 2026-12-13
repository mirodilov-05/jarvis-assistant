/* Джарвис — рабочее пространство (web/v4). Только настоящие данные:
   /api/j4/* (главная, расписание, цели, связь, настройки), /api/j3/* (одобрения, процессы, журнал),
   /api/tasks, /api/command, /api/listen, /api/history и события /ws. Нет данных — пустое состояние, не выдумка. */
(() => {
  "use strict";
  const $ = (s, el = document) => el.querySelector(s);
  const $$ = (s, el = document) => [...el.querySelectorAll(s)];
  const I = (n, s) => window.icon(n, s);
  const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

  const PAGES = {
    home: { t: "Главная", i: "house", primary: true },
    schedule: { t: "Расписание", i: "calendar", primary: true },
    tasks: { t: "Задачи", i: "list-checks", primary: true },
    goals: { t: "Цели", i: "target", primary: true },
    assistant: { t: "Ассистент", i: "sparkles", primary: true },
    projects: { t: "Проекты", i: "folder-kanban" },
    comms: { t: "Связь", i: "messages-square" },
    approvals: { t: "Одобрения", i: "shield-check" },
    activity: { t: "Активность", i: "activity" },
    connect: { t: "Подключения", i: "plug" },
    ai: { t: "ИИ", i: "brain" },
    settings: { t: "Настройки", i: "settings" },
  };
  Object.assign(PAGES, window.JVExt?.pages || {});          // ext.js: «Нейросеть»
  const LV = { critical: "Срочно", high: "Важно", normal: "Обычное", background: "Фон" };
  const STATE_T = { idle: "жду команду", listening: "слушаю", recording: "слушаю", taping: "записываю", thinking: "думаю",
    executing: "выполняю", speaking: "говорю", starting: "запускаюсь", done: "готово", error: "ошибка", offline: "нет связи" };
  const S = { page: "home", home: null, center: null, status: "offline", ws: null, online: false, tab: {}, busy: false };

  /* ---- сеть ---------------------------------------------------------------------------------------------------- */
  async function api(path, method = "GET", body) {
    const opt = { method, headers: {} };
    if (method !== "GET") { opt.headers["Content-Type"] = "application/json"; opt.headers["X-Jarvis"] = "1"; }
    if (body !== undefined) opt.body = JSON.stringify(body);
    const r = await fetch(path, opt);
    let d = null;
    try { d = await r.json(); } catch { /* пусто */ }
    if (d && d.text && !d.message) d.message = d.text;
    if (!r.ok) throw new Error((d && (d.message || d.reply)) || `Ошибка ${r.status}`);
    return d;
  }

  function toast(text, kind = "info") {
    const el = document.createElement("div");
    el.className = `toast ${kind}`;
    el.textContent = text;
    $("#toasts").appendChild(el);
    setTimeout(() => el.remove(), 5200);
  }

  async function confirmBox(title, text, okLabel = "Подтвердить") {
    const d = $("#dialog");
    $("#dialogForm").innerHTML = `<h3>${esc(title)}</h3><p class="note">${esc(text)}</p>
      <div class="acts"><button class="btn ghost" value="no">Отмена</button><button class="btn primary" value="yes">${esc(okLabel)}</button></div>`;
    d.showModal();
    return new Promise((res) => d.addEventListener("close", () => res(d.returnValue === "yes"), { once: true }));
  }

  /* ---- время ----------------------------------------------------------------------------------------------------- */
  const pad = (n) => String(n).padStart(2, "0");
  const hm = (iso) => { const d = new Date(iso); return isNaN(d) ? "" : `${pad(d.getHours())}:${pad(d.getMinutes())}`; };
  const dayKey = (iso) => String(iso).slice(0, 10);
  const WD = ["воскресенье", "понедельник", "вторник", "среда", "четверг", "пятница", "суббота"];
  const MON = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября", "ноября", "декабря"];
  function dayTitle(key) {
    const d = new Date(key + "T00:00"), t = new Date(); t.setHours(0, 0, 0, 0);
    const diff = Math.round((d - t) / 864e5);
    const base = `${d.getDate()} ${MON[d.getMonth()]}`;
    return diff === 0 ? `Сегодня · ${base}` : diff === 1 ? `Завтра · ${base}` : `${WD[d.getDay()][0].toUpperCase() + WD[d.getDay()].slice(1)} · ${base}`;
  }
  const localISO = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;

  /* ---- общий вид ------------------------------------------------------------------------------------------------- */
  const lv = (l) => `<span class="lv lv-${l}">${LV[l] || l}</span>`;
  const empty = (text, ic = "circle-check", ok = true) => `<div class="empty ${ok ? "ok" : ""}">${I(ic)}<span>${text}</span></div>`;
  const errBox = (e) => `<div class="err">${I("circle-alert")}<span>Не удалось загрузить: ${esc(e.message || e)}. Данные не подменены — обновите позже.</span></div>`;
  const skel = (n = 3) => Array.from({ length: n }, (_, i) => `<div class="skel" style="width:${90 - i * 17}%"></div>`).join("");
  const sec = (title, ic, body, { meta = "", right = "", id = "", cls = "" } = {}) =>
    `<section class="sec ${cls}" ${id ? `id="${id}"` : ""} aria-label="${esc(title)}"><div class="sec-h">${I(ic)}<h2>${esc(title)}</h2>${meta ? `<span class="meta">${meta}</span>` : ""}<div class="right">${right}</div></div>${body}</section>`;
  const more = (page, label = "Все") => `<a class="link" href="#${page}">${label}${I("chevron-right", 14)}</a>`;

  function buildNav() {
    const link = (k) => `<a href="#${k}" data-page="${k}">${I(PAGES[k].i)}<span>${PAGES[k].t}</span><span class="count" data-count="${k}"></span></a>`;
    const keys = Object.keys(PAGES);
    $("#navPrimary").innerHTML = keys.filter((k) => PAGES[k].primary).map(link).join("");
    $("#navSecondary").innerHTML = keys.filter((k) => !PAGES[k].primary).map(link).join("");
    $("#tabbar").innerHTML = keys.filter((k) => PAGES[k].primary).map((k) =>
      `<a href="#${k}" data-page="${k}">${I(PAGES[k].i, 20)}<span>${PAGES[k].t}</span></a>`).join("");
    $("#sheetBody").innerHTML = `<nav class="nav">${keys.map(link).join("")}<a href="/static/v2/index.html">${I("external-link")}<span>Классическое окно</span></a></nav>`;
    $("#moreBtn").innerHTML = I("menu", 18);
    $("#bellBtn").insertAdjacentHTML("afterbegin", I("bell", 17));
    $("#micBtn").innerHTML = I("mic", 17);
    $("#sendBtn").innerHTML = I("send", 16);
    paintTheme();
  }

  function paintTheme() {
    const t = document.documentElement.dataset.theme;
    $("#themeBtn").innerHTML = I(t === "dark" ? "sun" : "moon", 17);
  }

  function paintCounts() {
    const h = S.home;
    const set = (k, n, hot) => $$(`[data-count="${k}"]`).forEach((el) => { el.textContent = n ? n : ""; el.classList.toggle("hot", !!hot); });
    if (!h) return;
    const urgent = (h.counts.critical || 0) + (h.counts.high || 0);
    set("home", urgent, h.counts.critical);
    set("approvals", h.background.approvals, h.background.approvals);
    set("tasks", h.tasks.mine.length);
    set("activity", h.background.problems, h.background.problems);
    const b = $("#bellCount");
    b.hidden = !urgent; b.textContent = urgent;
  }

  /* ---- маршрутизация --------------------------------------------------------------------------------------------- */
  function route() {
    const k = (location.hash || "#home").slice(1).split("?")[0];
    S.page = PAGES[k] ? k : "home";
    $$("[data-page]").forEach((a) => { if (a.dataset.page === S.page) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current"); });
    $("#pageTitle").textContent = S.page === "home" && S.home ? `${S.home.greeting}` : PAGES[S.page].t;
    $("#sheet").hidden = true;
    window.JVOrb?.page(S.page);
    render();
    $("#main").scrollTop = 0;
  }

  let renderSeq = 0;
  async function render() {
    const seq = ++renderSeq;
    const main = $("#pageBody");
    const fn = VIEWS[S.page];
    if (!main.dataset.page || main.dataset.page !== S.page) main.innerHTML = `<div class="page">${sec("Загрузка", "loader-circle", skel(4))}</div>`;
    main.dataset.page = S.page;
    try {
      const html = await fn();
      if (seq !== renderSeq) return;
      main.innerHTML = `<div class="page">${html}</div>`;
      bind(main);
      window.JVExt?.after(S.page, main);
    } catch (e) {
      if (seq !== renderSeq) return;
      main.innerHTML = `<div class="page"><section class="sec">${errBox(e)}</section></div>`;
    }
  }

  let refreshT = 0;
  function softRefresh() { clearTimeout(refreshT); refreshT = setTimeout(async () => { await loadHome().catch(() => {}); render(); }, 350); }

  async function loadHome() {
    S.home = await api("/api/j4/home");
    paintCounts();
    $("#pageSub").textContent = S.home.date_text + (S.home.notify.quiet_now ? " · тихие часы" : "");
    if (S.page === "home") $("#pageTitle").textContent = S.home.greeting;
    return S.home;
  }

  /* ---- пункты внимания ----------------------------------------------------------------------------------------- */
  function attRow(i) {
    const rel = i.related && i.related.length ? `<div class="related">и ещё ${i.related.length}: ${i.related.slice(0, 3).map((r) => esc(r.title)).join("; ")}</div>` : "";
    const main = i.kind === "task" ? `<button class="btn sm" data-act="task-done" data-id="${esc(i.ref)}">${I("check", 13)}Сделано</button>`
      : i.kind === "approval" ? `<a class="btn sm primary" href="#approvals">Решить</a>`
      : i.kind === "homework" ? `<a class="btn sm" href="#tasks?tab=study">Проверить</a>`
      : i.open ? `<a class="btn sm" href="#${esc(i.open)}">Открыть</a>`
      : i.action ? `<button class="btn sm" data-act="ask" data-text="${esc(i.action.replace(/[«»]/g, ""))}" title="${esc(i.action)}">Поручить</button>` : "";
    return `<li class="row" data-key="${esc(i.key)}">
      <span class="bar-l ${i.level}"></span>
      <div class="row-main">
        <div class="row-t">${esc(i.title)}</div>
        <div class="att-meta">${lv(i.level)}${i.user_level ? `<span class="tag" title="Приоритет поставили вы">ваш приоритет</span>` : ""}<span>${esc(i.source)}</span>${i.due_text ? `<span class="att-next">${I("clock", 12)}${esc(i.due_text)}</span>` : ""}${i.reason ? `<span class="att-why">· ${esc(i.reason)}</span>` : ""}</div>${rel}
      </div>
      <div class="row-acts">
        <button class="icon-btn" data-act="snooze" data-key="${esc(i.key)}" title="Отложить" aria-label="Отложить">${I("alarm-clock", 15)}</button>
        <button class="icon-btn" data-act="prio" data-key="${esc(i.key)}" title="Изменить приоритет" aria-label="Изменить приоритет">${I("flag", 15)}</button>
        <button class="icon-btn" data-act="dismiss" data-key="${esc(i.key)}" title="Скрыть — вернётся, только если станет срочнее" aria-label="Скрыть">${I("x", 15)}</button>
      </div>
      <div class="att-primary">${main}</div></li>`;
  }

  /* ---- экраны ---------------------------------------------------------------------------------------------------- */
  const VIEWS = {
    async home() {
      const h = await loadHome();
      const att = h.attention;
      const attention = sec("Требует внимания", "circle-alert",
        att.length ? `<ul class="rows att">${att.map((i) => attRow(i)).join("")}</ul>`
          : empty(h.hidden.length ? `Срочного нет. Скрыто или отложено вами: ${h.hidden.length}.` : "Срочного нет. Джарвис следит за сроками, почтой, одобрениями и процессами."),
        { meta: att.length ? `${att.length}` : "", cls: "att", id: "s-att" });

      const sch = h.schedule;
      const nowIso = localISO(new Date());
      const nxt = sch.next ? `<div class="next-ev"><div class="k">Дальше</div><div class="t">${esc(sch.next.title)}</div><div class="s">${hm(sch.next.start)} · ${esc(sch.next.source)}${sch.next.location ? " · " + esc(sch.next.location) : ""}</div></div>` : "";
      const tl = sch.items.length ? `<ul class="tl">${sch.items.map((e) => `<li class="${!e.all_day && e.start < nowIso ? "past" : ""}"><span class="tm">${e.all_day ? "весь день" : hm(e.start)}</span><span>${esc(e.title)} <span class="note">· ${esc(e.source)}</span></span></li>`).join("")}</ul>` : "";
      const schedule = sec("Сегодня", "calendar", (nxt + tl) || empty(sch.calendar_connected ? "На сегодня событий нет." : "Календарь не подключён — показываю только задачи и напоминания. Сегодня их нет.", "calendar", false)
        + (sch.calendar_connected ? "" : `<div class="sec-b note">Подключить: Настройки → Интеграции.</div>`), { right: more("schedule", "Неделя"), id: "s-today" });

      const dl = h.deadlines, groups = [["overdue", "Просрочено", "over"], ["today", "Сегодня", ""], ["tomorrow", "Завтра", ""], ["later", "Скоро", ""]];
      const dlBody = groups.filter(([k]) => dl[k].length).map(([k, t, c]) => `<div class="dl-group"><div class="dl-h ${c}">${t}<span>${dl[k].length}</span></div>${dl[k].slice(0, 4).map((i) => `<div class="dl-item">${lv(i.level)}<span>${esc(i.title)}</span><span class="w">${esc(i.due_text)}</span></div>`).join("")}</div>`).join("");
      const deadlines = sec("Сроки", "clock", dlBody || empty("Ближайших сроков нет."), { id: "s-dl" });

      const t = h.tasks;
      const tBody = t.mine.length ? `<ul class="rows">${t.mine.slice(0, 6).map(taskRow).join("")}</ul>` : empty("Открытых задач нет. Скажите «Добавь задачу…» или нажмите «+».", "list-checks", false);
      const tasks = sec("Ваши задачи", "list-checks", tBody, { meta: t.done_today ? `сделано сегодня: ${t.done_today}` : "", right: `<button class="link" data-act="add-task">${I("plus", 14)}Добавить</button>${more("tasks")}`, id: "s-tasks" });

      const g = h.goals, gl = [...g.projects.map((p) => ({ title: p.title, pct: p.pct, sub: p.next ? `Дальше: ${p.next.text}` : p.total ? "Все задачи закрыты" : "Нет задач — нет следующего шага", basis: p.total ? `${p.done} из ${p.total} задач` : "" })),
        ...g.goals.map((x) => ({ title: x.title, pct: x.progress.target ? Math.min(100, Math.round(x.progress.done * 100 / x.progress.target)) : null, sub: x.progress.target ? "" : "Шаг не задан — прогресс не считаю", basis: x.progress.target ? `${x.progress.done} из ${x.progress.target} · ${x.progress.basis}` : "" }))];
      const goals = sec("Цели и проекты", "target", gl.length ? `<ul class="rows">${gl.slice(0, 4).map(goalRow).join("")}</ul>` : empty("Целей пока нет. Скажите «Цель: …».", "target", false), { right: more("goals"), id: "s-goals" });

      const recs = sec("Джарвис рекомендует", "sparkles", h.recommends.length ? h.recommends.map((r) => `<div class="rec">${I("arrow-right", 14)}<div><div class="row-t">${esc(r.title)}<span class="basis">${r.basis === "оценка" ? "оценка" : "по данным"}</span></div><div class="row-s">${esc(r.reason)}</div></div></div>`).join("") : empty("Сейчас рекомендаций нет — всё срочное под контролем."), { id: "s-rec" });

      const b = h.background;
      const bg = sec("В фоне", "bot", `<div class="kpis"><div class="kpi"><b>${b.active}</b><span>процессов идёт</span></div><div class="kpi"><b>${b.done_24h}</b><span>готово за сутки</span></div><div class="kpi ${b.problems ? "bad" : ""}"><b>${b.problems}</b><span>с ошибкой</span></div><div class="kpi"><b>${b.approvals}</b><span>ждут одобрения</span></div></div>`,
        { right: more("activity", "Подробно"), id: "s-bg" });

      if (window.JVExt?.layoutHome) {          // ext.js: виджеты главной — порядок, скрытие, ширина по настройке владельца
        return window.JVExt.layoutHome({ "s-att": attention, "s-tasks": tasks, "s-goals": goals, "s-today": schedule, "s-dl": deadlines, "s-rec": recs, "s-bg": bg });
      }
      return `<div class="grid-home"><div class="stack">${attention}${tasks}${goals}</div><div class="stack">${schedule}${deadlines}${recs}${bg}</div></div>`;
    },

    async schedule() {
      const d = await api("/api/j4/schedule?days=7");
      const by = {};
      d.items.forEach((e) => (by[dayKey(e.start)] = by[dayKey(e.start)] || []).push(e));
      const days = Object.keys(by).sort();
      const body = days.length ? days.map((k) => `<div class="day-h">${dayTitle(k)}<span class="note">${by[k].length}</span></div><ul class="tl">${by[k].map((e) => `<li><span class="tm">${e.all_day ? "весь день" : hm(e.start)}</span><span>${esc(e.title)} <span class="note">· ${esc(e.source)}${e.location ? " · " + esc(e.location) : ""}</span></span></li>`).join("")}</ul>`).join("")
        : empty("На ближайшие 7 дней ничего не запланировано.", "calendar", false);
      const warn = d.calendar_connected ? "" : `<div class="sec-b"><div class="note">${I("wifi-off", 14)} Календарь не подключён: занятия и встречи сюда не попадут. Показаны только ваши задачи со сроком и напоминания. Подключить — в <a href="#settings">Настройках</a>.</div></div>`;
      return sec("Ближайшие 7 дней", "calendar", warn + body + "<div style='height:8px'></div>", { meta: d.next ? `дальше: ${esc(d.next.title)} в ${hm(d.next.start)}` : "" });
    },

    async tasks() {
      const h = await loadHome();
      const tab = new URLSearchParams(location.hash.split("?")[1] || "").get("tab") || S.tab.tasks || "mine";
      S.tab.tasks = tab;
      const T = [["mine", "Ваши", h.tasks.mine.length], ["jarvis", "Делает Джарвис", h.tasks.jarvis.length], ["study", "Учёба", h.homework.length], ["hidden", "Скрытые", h.hidden.length]];
      const tabs = `<div class="tabs" role="tablist">${T.map(([k, t, n]) => `<button role="tab" aria-selected="${k === tab}" data-tab="tasks:${k}">${t}<span class="n">${n || ""}</span></button>`).join("")}</div>`;
      let body = "";
      if (tab === "mine") {
        body = `<form class="addrow" data-form="task"><input class="input" name="text" placeholder="Новая задача" aria-label="Текст задачи" required /><input class="input" name="due" type="datetime-local" aria-label="Срок" style="flex:0 0 200px" /><button class="btn primary">${I("plus", 14)}Добавить</button></form>`
          + (h.tasks.mine.length ? `<ul class="rows">${h.tasks.mine.map(taskRow).join("")}</ul>` : empty("Открытых задач нет.", "list-checks", false));
      } else if (tab === "jarvis") {
        body = h.tasks.jarvis.length ? `<ul class="rows">${h.tasks.jarvis.map((w) => `<li class="row"><span class="lead">${I("bot")}</span><div class="row-main"><div class="row-t">${esc(w.title)}</div><div class="row-s">${wfStatus(w.status)} · шагов ${w.steps_done} из ${w.steps_total}</div><div class="prog"><i style="width:${w.steps_total ? Math.round(w.steps_done * 100 / w.steps_total) : 0}%"></i></div></div><div class="row-acts always"><a class="btn sm ghost" href="#activity">Открыть</a></div></li>`).join("")}</ul>`
          : empty("Джарвис сейчас ничего не делает в фоне. Поручите: «Займись целью: …».", "bot", false);
      } else if (tab === "study") {
        body = `<form class="addrow" data-form="hw"><input class="input" name="source" placeholder="Текст задания, ссылка Classroom или путь к файлу" aria-label="Задание" required /><button class="btn primary">${I("graduation-cap", 14)}Подготовить</button></form>`
          + `<div class="sec-b note" style="padding-top:10px">Джарвис готовит черновик и проверяет его. Сдаёте вы сами — он ничего не сдаёт.</div>`
          + (h.homework.length ? `<ul class="rows">${h.homework.map(hwRow).join("")}</ul>` : empty("Подготовленных работ нет.", "graduation-cap", false));
      } else {
        body = h.hidden.length ? `<ul class="rows">${h.hidden.map((i) => `<li class="row"><span class="bar-l ${i.level}"></span><div class="row-main"><div class="row-t">${esc(i.title)}</div><div class="row-s">${esc(i.source)} · ${esc(i.hidden)}</div></div><div class="row-acts always"><button class="btn sm" data-act="restore" data-key="${esc(i.key)}">Вернуть</button></div></li>`).join("")}</ul>` : empty("Ничего не скрыто и не отложено.");
      }
      return sec("Задачи", "list-checks", tabs + body);
    },

    async goals() {
      const g = await api("/api/j4/goals");
      const goals = g.goals.length ? `<ul class="rows">${g.goals.map((x) => goalRow({ title: x.title, pct: x.progress.target ? Math.min(100, Math.round(x.progress.done * 100 / x.progress.target)) : null, basis: x.progress.target ? `${x.progress.done} из ${x.progress.target} · ${x.progress.basis}` : "", sub: x.progress.target ? `с ${x.created}` : "Шаг не задан — честный процент посчитать нельзя. Скажите «Цель: … по 3 в неделю»." })).join("")}</ul>`
        : empty("Долгосрочных целей нет. Скажите «Цель: выучить 50 слов японского по 5 в день».", "target", false);
      return sec("Цели", "target", goals) + projectsSec(g.projects);
    },

    async projects() {
      const g = await api("/api/j4/goals");
      return projectsSec(g.projects, true);
    },

    async assistant() {
      const [hist, h] = await Promise.all([api("/api/history?limit=40").catch(() => ({ items: [] })), S.home ? Promise.resolve(S.home) : loadHome()]);
      const items = hist.items || [];
      const chat = items.length ? items.map((m) => `${m.user && m.user !== "-" ? `<div class="msg me">${esc(m.user)}</div>` : ""}<div class="msg jv">${esc(m.reply)}<span class="when">${esc((m.time || m.at || "").toString().slice(11, 16))}${m.source ? " · " + esc(m.source) : ""}</span></div>`).join("")
        : empty("Разговоров пока нет. Напишите внизу или нажмите микрофон.", "sparkles", false);
      return sec("Разговор", "messages-square", `<div class="chat" id="chat">${chat}</div>`, { meta: "голос, окно и Telegram", right: `<button class="link" data-act="stop">${I("pause", 14)}Замолчать</button>` });
    },

    async comms() {
      const c = await api("/api/j4/comms");
      const integ = `<ul class="rows">${c.integrations.map((x) => `<li class="row"><span class="lead">${I(x.on ? "circle-check" : "wifi-off")}</span><div class="row-main"><div class="row-t">${esc(x.title)}</div><div class="row-s">${esc(x.detail)}</div></div><span class="tag ${x.on ? "ok" : ""}">${x.on ? "подключено" : "не подключено"}</span></li>`).join("")}</ul>`;
      const wait = c.awaiting.length ? `<ul class="rows">${c.awaiting.map((m) => `<li class="row"><span class="lead">${I("mail")}</span><div class="row-main"><div class="row-t">${esc(m.subject || "(без темы)")}</div><div class="row-s">${esc(m.from)} · ${esc(m.source)} · ${esc(String(m.at).slice(0, 16).replace("T", " "))}</div></div><div class="row-acts"><button class="btn sm" data-act="ask" data-text="Разберись с моей почтой">Разобрать</button></div></li>`).join("")}</ul>`
        : empty(c.integrations.some((x) => x.id === "email" && x.on) ? "Писем, ждущих ответа, нет." : "Почта не подключена — Джарвис не видит письма.", "inbox", false);
      const drafts = c.drafts.length ? `<ul class="rows">${c.drafts.map((d) => `<li class="row"><span class="lead">${I("send")}</span><div class="row-main"><div class="row-t">${esc(d.title)}</div><div class="row-s">черновик Джарвиса · №${d.n} · не отправлен</div></div><div class="row-acts always"><a class="btn sm primary" href="#approvals">Проверить</a></div></li>`).join("")}</ul>`
        : empty("Черновиков на одобрении нет.");
      const sugg = c.suggestions.length ? `<ul class="rows">${c.suggestions.map((s) => `<li class="row"><span class="lead">${I("flag")}</span><div class="row-main"><div class="row-t">${esc(s.text)}</div><div class="row-s">${esc(s.sender)} · ${esc(s.source)}${s.due ? " · срок " + esc(s.due) : ""}</div></div></li>`).join("")}</ul>` : "";
      return `<div class="cols-2"><div class="stack">${sec("Ждут ответа", "inbox", wait, { meta: c.awaiting.length || "" })}${sec("Черновики Джарвиса", "send", drafts + `<div class="sec-b note" style="padding-top:8px">Ничего не отправляется без вашего одобрения каждого письма.</div>`)}${sugg ? sec("Найдено в переписке", "flag", sugg) : ""}</div><div class="stack">${sec("Каналы", "messages-square", integ)}</div></div>`;
    },

    async approvals() {
      const c = S.center = await api("/api/j3/center");
      const list = c.approvals.length ? c.approvals.map(apprCard).join("") : empty("Ничего не ждёт вашего решения.");
      const recent = c.recent.length ? `<ul class="rows">${c.recent.map((a) => `<li class="row"><div class="row-main"><div class="row-t">№${a.n} · ${esc(a.title)}</div><div class="row-s">${a.kind_title ? esc(a.kind_title) + " · " : ""}${apprStatus(a.status)}${a.result ? " · " + esc(a.result) : ""}</div></div></li>`).join("")}</ul>` : empty("Истории пока нет.", "clock", false);
      return sec("Ждут решения", "shield-check", list, { meta: c.approvals.length || "" })
        + sec("Недавние решения", "clock", recent);
    },

    async activity() {
      const c = S.center = await api("/api/j3/center");
      const wfs = c.workflows.length ? c.workflows.map(wfCard).join("") : empty("Фоновых процессов нет.", "bot", false);
      const AU = { approval_created: "Создан запрос", approval_shown: "Показан владельцу", approval_approved: "Одобрено", approval_rejected: "Отклонено", approval_executed: "Выполнено", approval_failed: "Не получилось", approval_expired: "Истекло", approval_amended: "Изменено", self_approval_refused: "Отказ: ИИ пытался одобрить сам" };
      const log = c.audit.length ? `<ul class="rows">${c.audit.slice(0, 30).map((a) => `<li class="row"><span class="tm note" style="width:110px;flex-shrink:0">${esc(String(a.at || "").slice(5, 16).replace("T", " "))}</span><div class="row-main"><div class="row-t">${esc(AU[a.event] || a.event)}</div><div class="row-s">${esc(a.title || a.detail || "")}${a.by ? " · " + esc(a.by) : ""}</div></div></li>`).join("")}</ul>` : empty("Журнал пуст.", "clock", false);
      return sec("Процессы", "bot", wfs) + sec("Журнал действий", "activity", log, { meta: "каждое одобрение и выполнение" });
    },

    /* Подключения: где взять каждый ключ (прямые ссылки), куда вставить и проверка живым запросом.
       Ключи уходят только в Диспетчер учётных данных Windows (/api/keys) и обратно в окно не возвращаются. */
    async connect() {
      const [s, bot] = await Promise.all([api("/api/j4/settings"), api("/api/remote").catch(() => null)]);
      const has = Object.fromEntries(s.ai.map((x) => [x.id, x.key]));
      const on = Object.fromEntries(s.integrations.map((x) => [x.id, x]));
      const link = (href, text) => `<a class="btn sm" href="${href}" target="_blank" rel="noopener">${I("external-link", 13)}${text}</a>`;
      const stat = (ok, yes = "подключено", no = "не подключено") => `<span class="tag ${ok ? "ok" : ""}">${ok ? yes : no}</span>`;
      const keyForm = (name, ph, label) => `<form class="conn-form" data-form="key" data-name="${name}"><input class="input" name="value" type="password" autocomplete="off" spellcheck="false" placeholder="${ph}" aria-label="${label}"><button class="btn sm primary" type="submit">Сохранить и проверить</button></form>`;
      const card = (o) => `<li class="conn-item"><div class="conn-head"><span class="lead">${I(o.icon || "key-round")}</span><div class="row-main"><div class="row-t">${o.t} <span class="note">· ${o.cost}</span></div><div class="row-s">${o.what}</div></div>${stat(o.ok)}</div>
        ${o.steps ? `<ol class="conn-steps">${o.steps.map((x) => `<li>${x}</li>`).join("")}</ol>` : ""}
        <div class="conn-acts">${o.links.map(([h, t]) => link(h, t)).join("")}</div>${o.form || ""}</li>`;

      const AIS = [
        ["groq", "Groq", "речь → текст и быстрые ответы", "бесплатно", [["https://console.groq.com/keys", "Получить ключ"]], "gsk_…"],
        ["gemini", "Google Gemini", "понимает непонятные фразы, исследователь в консилиуме", "бесплатно", [["https://aistudio.google.com/apikey", "Получить ключ"]], "AIza…"],
        ["openrouter", "OpenRouter", "один ключ — десятки моделей", "есть бесплатные модели", [["https://openrouter.ai/keys", "Получить ключ"]], "sk-or-…"],
        ["mistral", "Mistral", "запасная модель", "есть бесплатный тариф", [["https://console.mistral.ai/api-keys", "Получить ключ"]], "ключ Mistral"],
        ["anthropic", "Anthropic Claude", "архитектор в консилиуме", "платно, по запросам", [["https://console.anthropic.com/settings/keys", "Получить ключ"], ["https://console.anthropic.com/settings/billing", "Пополнить баланс"]], "sk-ant-…"],
        ["openai", "OpenAI GPT", "рецензент в консилиуме", "платно, по запросам", [["https://platform.openai.com/api-keys", "Получить ключ"], ["https://platform.openai.com/settings/organization/billing/overview", "Пополнить баланс"]], "sk-…"],
        ["deepseek", "DeepSeek", "инженер в консилиуме", "платно, дёшево", [["https://platform.deepseek.com/api_keys", "Получить ключ"], ["https://platform.deepseek.com/top_up", "Пополнить баланс"]], "sk-…"],
        ["xai", "xAI Grok", "дополнительный поиск и другой взгляд", "платно", [["https://console.x.ai/", "Получить ключ"]], "xai-…"],
      ];
      const ais = AIS.map(([id, t, what, cost, links, ph]) => card({ t, what, cost, links, ok: has[id], form: keyForm(id, has[id] ? "Новый ключ, чтобы заменить" : ph, "Ключ " + t) }));
      const aiOk = AIS.filter(([id]) => has[id]).length;

      const calSteps = [`Google: откройте настройки календаря → слева выберите свой календарь → «Интеграция календаря» → скопируйте <b>«Секретный адрес в формате iCal»</b>.`,
        `Яндекс: в календаре — ⋯ у календаря → «Настроить» → «Экспорт» → ссылка ICS. Outlook: «Общие календари» → «Опубликовать календарь» → ссылка ICS.`,
        `Вставьте ссылку ниже. Джарвис только читает события.`];
      const cal = card({ icon: "calendar", t: "Календарь", what: "события на главной, напоминания перед занятиями и встречами", cost: "бесплатно", ok: on.calendar?.on, steps: calSteps,
        links: [["https://calendar.google.com/calendar/r/settings", "Google Календарь"], ["https://calendar.yandex.ru/", "Яндекс Календарь"], ["https://outlook.live.com/calendar/", "Outlook"]],
        form: `<form class="conn-form" data-form="cal"><input class="input" name="url" type="url" autocomplete="off" spellcheck="false" placeholder="https://calendar.google.com/calendar/ical/…/basic.ics" aria-label="Ссылка на календарь"><button class="btn sm primary" type="submit">Подключить</button></form>` });

      const b = bot || {};
      const botSteps = [`Откройте @BotFather → отправьте <b>/newbot</b> → придумайте имя → скопируйте токен (вида 123456789:AA…).`,
        `Вставьте токен ниже.`, `Напишите своему боту любое сообщение — здесь появится кнопка «Это я». Только вы сможете им управлять.`];
      const pend = b.pending && !b.owner_id ? `<div class="conn-acts"><button class="btn sm primary" data-act="bot-owner" data-id="${+b.pending.id}">Это я: ${esc(b.pending.name || b.pending.username || b.pending.id)}</button></div>` : "";
      const botCard = card({ icon: "bot", t: "Telegram-бот", what: "команды Джарвису с телефона и уведомления о важном", cost: "бесплатно", ok: on.bot?.on, steps: botSteps,
        links: [["https://t.me/BotFather", "Открыть @BotFather"], ...(b.username ? [[`https://t.me/${encodeURIComponent(b.username)}`, `Написать @${esc(b.username)}`]] : [])],
        form: (b.has_token ? `<div class="note conn-note">Токен сохранён${b.owner_id ? ", владелец привязан" : " — осталось написать боту и нажать «Это я»"}${b.auth_error ? ". Telegram отклонил токен — вставьте новый" : ""}.</div>` : "") + pend
          + keyForm("telegram_bot", b.has_token ? "Новый токен, чтобы заменить" : "123456789:AA…", "Токен бота") });

      const tgSteps = [`Войдите на my.telegram.org своим номером → «API development tools» → создайте приложение (название любое) → скопируйте <b>api_id</b> и <b>api_hash</b>.`,
        `Вставьте их ниже, затем номер телефона — Telegram пришлёт код в приложение.`, `Введите код. Если включён облачный пароль — введите и его (он не сохраняется).`];
      const tg = card({ icon: "messages-square", t: "Личный Telegram", what: "непрочитанные чаты, чтение и ответы по вашей просьбе (отправка — только после «да»)", cost: "бесплатно", ok: on.telegram?.on, steps: tgSteps,
        links: [["https://my.telegram.org/apps", "Открыть my.telegram.org"]],
        form: on.telegram?.on ? "" : `<form class="conn-form" data-form="tg1"><input class="input" name="api_id" inputmode="numeric" placeholder="api_id" aria-label="api_id"><input class="input" name="api_hash" type="password" autocomplete="off" placeholder="api_hash" aria-label="api_hash"><button class="btn sm" type="submit">1. Сохранить</button></form>
          <form class="conn-form" data-form="tg2"><input class="input" name="phone" type="tel" placeholder="+998…" aria-label="Номер телефона"><button class="btn sm" type="submit">2. Прислать код</button></form>
          <form class="conn-form" data-form="tg3"><input class="input" name="code" inputmode="numeric" autocomplete="one-time-code" placeholder="код из Telegram" aria-label="Код"><input class="input" name="password" type="password" autocomplete="off" placeholder="облачный пароль, если есть" aria-label="Облачный пароль"><button class="btn sm primary" type="submit">3. Войти</button></form>` });

      const mailSteps = [`Нужен <b>пароль приложения</b>, обычный пароль не подойдёт. Для Gmail сначала включите двухэтапную проверку.`, `Вставьте адрес и пароль приложения ниже — Джарвис проверит ящик. Он только читает письма; ответы — черновики, отправка только после вашего «да».`];
      const mail = card({ icon: "mail", t: "Почта", what: "письма, ждущие ответа, дела и сроки из переписки", cost: "бесплатно", ok: on.email?.on, steps: mailSteps,
        links: [["https://myaccount.google.com/apppasswords", "Пароль приложения Gmail"], ["https://id.yandex.ru/security/app-passwords", "Яндекс"], ["https://account.mail.ru/user/2-step-auth/passwords", "Mail.ru"]],
        form: (on.email?.on ? `<div class="note conn-note">Подключено: ${esc(on.email.detail)}. Можно добавить ещё один ящик.</div>` : "")
          + `<form class="conn-form" data-form="mail"><input class="input" name="address" type="email" placeholder="адрес почты" aria-label="Адрес почты"><input class="input" name="password" type="password" autocomplete="off" placeholder="пароль приложения" aria-label="Пароль приложения"><button class="btn sm primary" type="submit">Подключить</button></form>` });

      const local = card({ icon: "brain", t: "Локальная модель (Ollama)", what: "бесплатно, приватно, без интернета", cost: "бесплатно", ok: has.local,
        steps: [`Установите Ollama, затем в терминале: <code>ollama pull qwen2.5:7b</code>.`, `В <code>config.toml</code>, раздел <code>[orchestrator]</code>: <code>local_model = "qwen2.5:7b"</code>, и перезапустите Джарвиса.`],
        links: [["https://ollama.com/download", "Скачать Ollama"]] });


      const ma = await api("/api/miniapp").catch(() => null);
      const maSteps = [`Сначала подключите Telegram-бота (выше) и нажмите «Это я».`,
        `Включите переключатель. Джарвис поднимет защищённый адрес https (Cloudflare, бесплатно; при первом включении скачается cloudflared ≈ 60 МБ с GitHub Cloudflare) и поставит боту кнопку «Джарвис».`,
        `Откройте бота в Telegram → кнопка «Джарвис» внизу (или команда /app). Открыть приложение можете только вы — Telegram подписывает каждый запрос.`];
      const maOn = !!(ma && ma.enabled);
      const maInfo = !ma ? `<div class="note conn-note">Нужен перезапуск Джарвиса, чтобы появилось мини-приложение.</div>`
        : `<div class="note conn-note">${ma.url ? `Работает: ${esc(ma.url)}` : maOn ? (ma.busy ? "Запускаю…" : "Включено, адрес ещё не готов") : "Выключено — из интернета к нему не попасть."}${ma.error ? ` · <span style="color:var(--red)">${esc(ma.error)}</span>` : ""}</div>`;
      const miniapp = card({ icon: "sparkles", t: "Мини-приложение в Telegram", what: "главное, задачи, одобрения и команды Джарвису прямо в Telegram", cost: "бесплатно", ok: !!(ma && ma.url), steps: maSteps,
        links: [],
        form: maInfo + (ma ? `<div class="set-row" style="padding:0"><div class="row-main"><div class="row-t">Включить мини-приложение</div><div class="row-s">${ma.bot && ma.owner ? "бот готов" : "сначала бот и «Это я»"}</div></div><button class="switch" role="switch" aria-checked="${maOn}" data-act="miniapp" aria-label="Мини-приложение" ${ma.bot && ma.owner ? "" : "disabled"}></button></div>` : "") });
      const total = AIS.length + 5, done = aiOk + ["calendar", "bot", "telegram", "email"].filter((k) => on[k]?.on).length + (has.local ? 1 : 0);
      const intro = `<div class="sec-b conn-intro"><div><b>Подключено ${done} из ${total}.</b> Ключ вставляете вы — Джарвис хранит его только в Диспетчере учётных данных Windows и обратно не показывает. После вставки сразу идёт проверочный запрос.</div>
        <div class="note">Подписка ChatGPT Plus, Claude Pro или Gemini Advanced не даёт ключа API — ключ и оплата отдельные. Для работы хватает бесплатных Groq и Gemini.</div></div>`;
      return sec("Подключения", "plug", intro)
        + `<div class="cols-2"><div class="stack">${sec("Сервисы", "plug", `<ul class="conn-list">${cal}${botCard}${miniapp}${mail}${tg}</ul>`, { meta: "календарь, бот, почта, Telegram" })}</div>
           <div class="stack">${sec("ИИ-модели", "brain", `<ul class="conn-list">${ais.join("")}${local}</ul>`, { meta: `ключей: ${aiOk} из ${AIS.length}` })}</div></div>`;
    },

    /* ИИ: Джарвис — координатор, модели — его исполнители. Настоящий статус, живая проверка, роли, расходы, лимиты. */
    async ai() {
      const a = await api("/api/j4/ai");
      const name = Object.fromEntries(a.providers.map((p) => [p.id, p.title]));
      // [класс, короткая метка, пояснение под названием]: длинный текст в метке ломал строку
      const state = (p) => p.disabled ? ["", "выключен", "Джарвис его не зовёт"] : !p.key ? ["", p.id === "local" ? "не настроена" : "нет ключа", ""]
        : p.unusable ? ["bad", "пропускается", `${p.unusable} — Джарвис обходится другими моделями`] : p.broken ? ["bad", "сбои", "три ошибки подряд — пауза 5 минут"]
        : p.tested ? (p.tested.ok ? ["ok", "работает", ""] : ["bad", "не работает", p.tested.message]) : ["", "не проверен", "ключ есть — нажмите «Проверить»"];
      const usage = (p) => p.spend.calls ? `за 30 дней: ${p.spend.calls} запросов, ${p.spend.tokens.toLocaleString("ru")} токенов${p.spend.dollars ? `, $${p.spend.dollars}` : ""}` : "за 30 дней не использовался";
      const btn = (p) => p.key && !p.disabled ? `<button class="btn sm ghost" data-act="ai-test" data-id="${p.id}">${I("refresh-cw", 13)}Проверить</button>`
        : !p.key ? `<a class="btn sm ghost" href="#connect">${I("key-round", 13)}Ключ</a>` : "";
      const prov = `<ul class="rows">${a.providers.map((p) => { const [k, t, why] = state(p); return `<li class="row ai-row"><span class="lead">${I("brain")}</span><div class="row-main"><div class="row-t">${esc(p.title)} <span class="note">· ${esc(p.model || "модель не выбрана")}</span></div><div class="row-s">${why ? `${esc(why)} · ` : ""}${usage(p)}</div></div><span class="tag ${k}">${esc(t)}</span><div class="row-acts always">${btn(p)}<button class="switch" role="switch" aria-checked="${!p.disabled}" data-act="ai-toggle" data-id="${p.id}" aria-label="${esc(p.title)}"></button></div></li>`; }).join("")}</ul>`;
      const roles = `<ul class="rows">${a.roles.map((r) => `<li class="row"><div class="row-main"><div class="row-t">${esc(r.title)}</div><div class="row-s">${r.now ? `сейчас отвечает: ${esc(name[r.now] || r.now)}` : "нет доступной модели — подключите ключ"}</div></div><select class="input" data-ai-role="${r.id}" aria-label="${esc(r.title)}"><option value="">Автоматически</option>${r.who.map((w) => `<option value="${w}" ${r.pref === w ? "selected" : ""}>${esc(name[w] || w)}</option>`).join("")}</select></li>`).join("")}</ul>`;
      const b = a.budget;
      const num = (k, v, step, label, hint) => `<div class="set-row"><div class="row-main"><div class="row-t">${label}</div><div class="row-s">${hint}</div></div><input class="input" style="width:96px" type="number" step="${step}" data-ai-budget="${k}" value="${v}" aria-label="${label}"></div>`;
      const budget = num("max_dollars", b.max_dollars, "0.05", "Деньги на одну задачу, $", "Консилиум останавливается, когда потратит столько")
        + num("max_seconds", b.max_seconds, "10", "Время на задачу, сек", "Дольше — останавливается и отвечает тем, что есть")
        + num("critique_rounds", b.critique_rounds, "1", "Раундов проверки (0–2)", "Сколько раз другая модель ищет ошибки в ответах")
        + `<div class="conn-acts"><button class="btn sm primary" data-act="ai-budget">Сохранить лимиты</button><span class="note">Всего за 30 дней: $${a.total_30d}</span></div>`;
      const how = `<div class="sec-b note">Вы говорите только с Джарвисом. Простые команды («открой YouTube», «сколько будет 25×40») он делает сам, без облачных ИИ. Сложные — «подумай хорошенько…», «консилиум: …», код, исследования, планы — раздаёт моделям по ролям: каждая отвечает независимо, другая модель ищет ошибки, а Джарвис сводит итог в «Факты / Выводы / Предположения / Неизвестно» и сам решает, чему верить. Ключи хранятся в Windows и в окно не передаются.</div>`;
      return sec("Как Джарвис использует ИИ", "sparkles", how)
        + `<div class="cols-2"><div class="stack">${sec("Модели", "brain", prov, { right: `<a class="link" href="#connect">${I("key-round", 14)}Ключи</a>` })}</div>
           <div class="stack">${sec("Кто за что отвечает", "list-checks", roles, { meta: "по ролям" })}${sec("Лимиты расходов", "settings", budget)}</div></div>`;
    },

    async settings() {
      const s = await api("/api/j4/settings");
      const n = s.notify;
      const hours = (name, v) => `<select class="input" data-notify="${name}" aria-label="${name}">${Array.from({ length: 24 }, (_, h) => `<option value="${h}" ${h === v ? "selected" : ""}>${pad(h)}:00</option>`).join("")}</select>`;
      const sw = (k, on, label, hint) => `<div class="set-row"><div class="row-main"><div class="row-t">${label}</div><div class="row-s">${hint}</div></div><button class="switch" role="switch" aria-checked="${!!on}" data-notify-sw="${k}" aria-label="${label}"></button></div>`;
      const notif = `<div class="set-row"><div class="row-main"><div class="row-t">Тихие часы</div><div class="row-s">В это время — только срочное и только в Telegram${s.quiet_now ? " · сейчас тихие часы" : ""}</div></div>${hours("quiet_from", n.quiet_from)}<span class="note">—</span>${hours("quiet_to", n.quiet_to)}</div>
        <div class="set-row"><div class="row-main"><div class="row-t">С какого уровня беспокоить</div><div class="row-s">Фоновое (новые модели, обслуживание) не беспокоит никогда</div></div><select class="input" data-notify="min_level">${["critical", "high", "normal"].map((l) => `<option value="${l}" ${n.min_level === l ? "selected" : ""}>${LV[l]}</option>`).join("")}</select></div>
        ${sw("windows", n.windows, "Уведомления Windows", "Всплывающее окно в углу экрана")}${sw("telegram", n.telegram, "Telegram", "Сообщение от вашего бота Джарвиса")}${sw("voice", n.voice, "Голосом", "Не во время игры и не в тихие часы")}
        ${sw("muted", s.proactive_muted, "Не сообщать о важном самому", "Джарвис будет собирать важное только в ленту и отчёты")}`;
      const integ = `<ul class="rows">${s.integrations.map((x) => `<li class="row"><span class="lead">${I(x.on ? "circle-check" : "wifi-off")}</span><div class="row-main"><div class="row-t">${esc(x.title)}</div><div class="row-s">${esc(x.detail)}</div></div><span class="tag ${x.on ? "ok" : ""}">${x.on ? "подключено" : "нет"}</span></li>`).join("")}</ul>`;
      const ai = `<ul class="rows">${s.ai.map((x) => `<li class="row"><span class="lead">${I("brain")}</span><div class="row-main"><div class="row-t">${esc(x.title)}</div><div class="row-s">${x.key ? (x.detail ? esc(x.detail) : "ключ сохранён в диспетчере учётных данных Windows") : "ключа нет"}</div></div><span class="tag ${x.key ? "ok" : ""}">${x.key ? "ключ есть" : "не подключено"}</span></li>`).join("")}</ul><div class="sec-b note" style="padding-top:8px">«Ключ есть» — ещё не значит «работает». Проверка ключей, кто за что отвечает и лимиты расходов — на странице <a class="link" href="#ai">ИИ</a>. Ключи в окно не передаются.</div>`;
      const adv = `<ul class="rows">${[["Голос и озвучка", "голос, скорость, звуки интерфейса"], ["Ключи и ИИ-модели", "проверка ключей, модели, бюджет"], ["Навыки, память, агенты", "что умеет Джарвис, что он запомнил"], ["Безопасность и права", "что можно делать без спроса"], ["Диагностика", "проверка компьютера, журнал ошибок"]].map(([t, d]) => `<li class="row"><div class="row-main"><div class="row-t">${t}</div><div class="row-s">${d}</div></div><a class="btn sm ghost" href="/static/v2/index.html">${I("external-link", 13)}Открыть</a></li>`).join("")}</ul>`;
      const theme = `<div class="set-row"><div class="row-main"><div class="row-t">Тема</div><div class="row-s">Светлая или тёмная</div></div><select class="input" data-theme-select>${[["dark", "Тёмная"], ["light", "Светлая"]].map(([k, t]) => `<option value="${k}" ${document.documentElement.dataset.theme === k ? "selected" : ""}>${t}</option>`).join("")}</select></div>`;
      const op = window.JVOrb?.prefs || { mode: "brain", neurons: 2 };
      const orb = `<div class="set-row"><div class="row-main"><div class="row-t">Сфера</div><div class="row-s">На главной и в «Ассистенте». Клик — слушать, двойной клик — мини-режим</div></div><select class="input" data-orb="mode">${[["brain", "3D-мозг"], ["light", "Лёгкая (для слабого ПК)"], ["off", "Не показывать"]].map(([k, t]) => `<option value="${k}" ${op.mode === k ? "selected" : ""}>${t}</option>`).join("")}</select></div>
        <div class="set-row"><div class="row-main"><div class="row-t">Нейронов в мозге</div><div class="row-s">Больше — красивее, но нагрузка на видеокарту выше. В игре сфера не рисуется</div></div><select class="input" data-orb="neurons">${[[1, "Обычно · 1 400"], [2, "Больше · 2 800"], [3, "Максимум · 4 200"]].map(([k, t]) => `<option value="${k}" ${+op.neurons === k ? "selected" : ""}>${t}</option>`).join("")}</select></div>`;
      const design = window.JVExt ? sec("Дизайн и вид", "palette", window.JVExt.appearanceHTML(), { meta: "сохраняется сразу" }) : "";
      const siri = window.JVExt?.siriSec ? window.JVExt.siriSec() : "";
      return design + siri + `<div class="cols-2"><div class="stack">${sec("Уведомления", "bell", notif)}${sec("Внешний вид", "sun", theme + orb)}</div><div class="stack">${sec("Интеграции", "messages-square", integ, { right: `<a class="link" href="#connect">${I("plug", 14)}Подключить</a>` })}${sec("ИИ-провайдеры", "brain", ai, { right: `<a class="link" href="#connect">${I("key-round", 14)}Ключи и ссылки</a>` })}${sec("Расширенные настройки", "settings", adv, { meta: "в классическом окне" })}</div></div>`;
    },
  };

  function statesHtml(h) {
    const ap = h ? h.background.approvals : 0;
    return ["idle", "listening", "thinking", "executing", "speaking"].map((s) => `<span class="st ${S.status === s || (s === "listening" && S.status === "recording") || (s === "idle" && S.status === "done") ? "on" : ""}">${STATE_T[s]}</span>`).join("")
      + `<span class="st ${ap ? "on" : ""}">ждёт одобрения${ap ? `: ${ap}` : ""}</span>` + (S.status === "offline" ? `<span class="st on">нет связи</span>` : "");
  }

  /* ---- куски ----------------------------------------------------------------------------------------------------- */
  function taskRow(t) {
    return `<li class="row" data-id="${esc(t.id)}"><button class="check" data-act="task-done" data-id="${esc(t.id)}" aria-label="Отметить выполненной: ${esc(t.text)}">${I("check", 11)}</button>
      <div class="row-main"><div class="row-t">${esc(t.text)}</div>${t.due_text ? `<div class="row-s">${t.level === "critical" || t.due_text === "просрочено" ? `<span style="color:var(--red)">${esc(t.due_text)}</span>` : esc(t.due_text)}</div>` : ""}</div>
      <div class="row-acts"><button class="icon-btn" data-act="task-postpone" data-id="${esc(t.id)}" data-due="${esc(t.due)}" title="Перенести на завтра" aria-label="Перенести на завтра">${I("alarm-clock", 15)}</button>
      <button class="icon-btn" data-act="task-edit" data-id="${esc(t.id)}" data-text="${esc(t.text)}" title="Изменить" aria-label="Изменить">${I("settings", 15)}</button>
      <button class="icon-btn" data-act="ask" data-text="Займись целью: ${esc(t.text)}" title="Поручить Джарвису" aria-label="Поручить Джарвису">${I("bot", 15)}</button></div></li>`;
  }
  function goalRow(g) {
    return `<li class="row"><div class="row-main"><div class="row-t">${esc(g.title)}</div><div class="row-s">${g.basis ? esc(g.basis) + (g.sub ? " · " : "") : ""}${esc(g.sub || "")}</div>${g.pct == null ? "" : `<div class="prog ${g.pct >= 100 ? "done" : ""}"><i style="width:${g.pct}%"></i></div>`}</div>${g.pct == null ? "" : `<span class="note" style="font-variant-numeric:tabular-nums">${g.pct}%</span>`}</li>`;
  }
  function hwRow(h) {
    const checked = h.checked === true ? `<span class="tag ok">проверка без замечаний</span>` : h.checked === false ? `<span class="tag warn">есть замечания</span>` : `<span class="tag">не проверено</span>`;
    const st = h.status === "submitted_by_owner" ? `<span class="tag ok">вы отметили: сдано</span>` : `<span class="tag warn">подготовлено, НЕ сдано</span>`;
    return `<li class="row"><span class="lead">${I("graduation-cap")}</span><div class="row-main"><div class="row-t">${esc(h.title)}</div><div class="att-meta">${st}${checked}${h.due ? `<span>срок ${esc(h.due)}</span>` : ""}<span class="note">№ ${esc(h.id)}</span></div></div>
      <div class="row-acts always">${h.status === "submitted_by_owner" ? `<button class="btn sm ghost" data-act="hw-mark" data-id="${esc(h.id)}" data-v="0">Не сдано</button>` : `<button class="btn sm" data-act="ask" data-text="Сдай домашку ${esc(h.id)}">Подготовить к сдаче</button><button class="btn sm ghost" data-act="hw-mark" data-id="${esc(h.id)}" data-v="1">Я сдал сам</button>`}</div></li>`;
  }
  function projectsSec(projects, full = false) {
    if (!projects.length) return sec("Проекты", "folder-kanban", empty("Проектов нет. Скажите «Новый проект: …» — Джарвис будет следить за задачами, блокерами и сроками.", "folder-kanban", false));
    return projects.map((p) => sec(p.title, "folder-kanban",
      `<div class="sec-b">${p.goal ? `<div class="note">Цель: ${esc(p.goal)}</div>` : ""}${p.pct == null ? `<div class="note">Задач нет — прогресс не считается.</div>` : `<div class="prog ${p.pct >= 100 ? "done" : ""}"><i style="width:${p.pct}%"></i></div><div class="note" style="margin-top:6px">${p.done} из ${p.total} задач</div>`}
        ${p.next ? `<div style="margin-top:10px"><span class="note">Следующий шаг:</span> ${esc(p.next.text)}${p.next.due ? ` <span class="note">· до ${esc(p.next.due)}</span>` : ""}</div>` : ""}
        ${p.risks.length ? `<div style="margin-top:10px">${p.risks.map((r) => `<div class="att-why" style="color:var(--amber)">${I("triangle-alert", 13)} ${esc(r)}</div>`).join("")}</div>` : ""}</div>
       ${full && p.tasks.length ? `<ul class="rows">${p.tasks.map((t) => `<li class="row"><span class="lead">${I(t.done ? "circle-check" : "circle", 15)}</span><div class="row-main"><div class="row-t" style="${t.done ? "color:var(--muted);text-decoration:line-through" : ""}">${esc(t.text)}</div>${t.blocked || t.due ? `<div class="row-s">${t.blocked ? "стоит: " + esc(t.blocked) : ""}${t.due ? " срок " + esc(t.due) : ""}</div>` : ""}</div></li>`).join("")}</ul>` : ""}`,
      { meta: p.pct == null ? "" : `${p.pct}%`, right: `<button class="link" data-act="ask" data-text="Отчёт руководителя">${I("sparkles", 14)}Что дальше</button>` })).join("");
  }
  const wfStatus = (s) => ({ planned: "запланирован", running: "выполняется", waiting_approval: "ждёт одобрения", waiting_user: "ждёт вас", review: "остановился на ошибке", paused: "на паузе", done: "готово", stopped: "остановлен" })[s] || s;
  const apprStatus = (s) => ({ pending: "ждёт", approved: "одобрено", rejected: "отклонено", executed: "выполнено", failed: "не получилось", expired: "истекло" })[s] || s;
  function apprCard(a) {
    const kv = Object.entries(a.preview || {}).map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(Array.isArray(v) ? v.join(", ") : v)}</dd>`).join("");
    const attach = a.kind === "email.send" ? `<form class="addrow" style="padding:10px 0;border:0" data-form="attach" data-n="${a.n}"><input class="input" name="path" placeholder="Приложить файл: D:/Документы/отчёт.pdf" aria-label="Путь к файлу" /><button class="btn">${I("plus", 13)}Приложить</button></form>` : "";
    return `<div class="card-pad"><div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap"><span class="lv lv-high">№${a.n}</span><b>${esc(a.kind_title)}</b><span class="note">· ${esc(a.title)}</span></div>
      <dl class="kv">${kv}</dl><div class="note">Действует до ${esc(String(a.expires).slice(0, 16).replace("T", " "))}. Выполнится ровно это действие, один раз.</div>${attach}
      <div class="acts"><button class="btn danger ghost" data-act="appr" data-n="${a.n}" data-a="reject">Отклонить</button><button class="btn primary" data-act="appr" data-n="${a.n}" data-a="approve">${I("check", 14)}Одобрить и выполнить</button></div></div>`;
  }
  function wfCard(w) {
    const steps = (w.steps || []).map((s) => `<li>${esc(s.text || s.tool || "шаг")} <span class="note">— ${esc(({ done: "сделано", running: "идёт", failed: "ошибка", pending: "ждёт", waiting: "ждёт вас" })[s.status] || s.status || "")}</span></li>`).join("");
    const money = w.budget_usd ? ` · потрачено $${Number(w.spent_usd || 0).toFixed(2)} из $${w.budget_usd}` : "";
    const btns = w.status === "paused" ? `<button class="btn sm" data-act="wf" data-id="${esc(w.id)}" data-a="resume">${I("play", 13)}Продолжить</button>`
      : ["done", "stopped"].includes(w.status) ? "" : `<button class="btn sm ghost" data-act="wf" data-id="${esc(w.id)}" data-a="pause">${I("pause", 13)}Пауза</button><button class="btn sm" data-act="wf" data-id="${esc(w.id)}" data-a="run">Сделать шаг</button>`;
    const tagc = w.status === "review" ? "bad" : w.status === "done" ? "ok" : w.status.startsWith("waiting") ? "warn" : "";
    return `<div class="card-pad"><div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap"><b>${esc(w.title)}</b><span class="tag ${tagc}">${wfStatus(w.status)}</span><span class="note">${money}</span></div>
      ${w.goal ? `<div class="note" style="margin-top:4px">Цель: ${esc(w.goal)}</div>` : ""}<ol style="margin:8px 0 0;padding-left:20px;font-size:var(--t-sm)">${steps}</ol><div class="acts">${btns}</div></div>`;
  }

  /* ---- действия -------------------------------------------------------------------------------------------------- */
  function busyBtn(btn, fn) {
    if (btn.disabled) return;
    btn.disabled = true;
    return Promise.resolve(fn()).catch((e) => toast(e.message || String(e), "bad")).finally(() => { btn.disabled = false; });
  }

  function menu(anchor, items) {
    $$(".menu").forEach((m) => m.remove());
    const m = document.createElement("div");
    m.className = "menu"; m.setAttribute("role", "menu");
    m.innerHTML = items.map(([v, t]) => `<button role="menuitem" data-v="${esc(v)}">${esc(t)}</button>`).join("");
    document.body.appendChild(m);
    const r = anchor.getBoundingClientRect();
    m.style.left = Math.min(r.left, innerWidth - 190) + "px";
    m.style.top = (r.bottom + 4 + scrollY) + "px";
    m.querySelector("button").focus();
    return new Promise((res) => {
      const close = (v) => { m.remove(); document.removeEventListener("click", outside, true); res(v); };
      const outside = (e) => { if (!m.contains(e.target)) close(null); };
      setTimeout(() => document.addEventListener("click", outside, true));
      m.addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) close(b.dataset.v); });
      m.addEventListener("keydown", (e) => { if (e.key === "Escape") close(null); });
    });
  }

  const ACTS = {
    async "ai-test"(b) { b.disabled = true; try { const r = await api("/api/j4/ai", "POST", { action: "test", provider: b.dataset.id }); toast(r.message, r.ok ? "ok" : "bad"); } finally { render(); } },
    async "ai-toggle"(b) { const on = b.getAttribute("aria-checked") !== "true"; const r = await api("/api/j4/ai", "POST", { action: "toggle", provider: b.dataset.id, on }); toast(r.message, "ok"); render(); },
    async "ai-budget"() { const v = Object.fromEntries($$("[data-ai-budget]").map((i) => [i.dataset.aiBudget, i.value])); const r = await api("/api/j4/ai", "POST", { action: "budget", ...v }); toast(r.message, "ok"); render(); },
    async miniapp(b) {
      const on = b.getAttribute("aria-checked") !== "true";
      const r = await api("/api/miniapp", "POST", { enabled: on }); toast(r.message, "ok"); render();
      if (on) setTimeout(() => { if (S.page === "connect") render(); }, 20000);
    },
    async "bot-owner"(b) { await api("/api/remote", "POST", { owner_id: +b.dataset.id }); toast("Бот привязан к вам", "ok"); render(); },
    async "task-done"(b) { await api(`/api/tasks/${b.dataset.id}`, "PATCH", { done: true }); toast("Задача выполнена", "ok"); softRefresh(); },
    async "task-postpone"(b) {
      const base = b.dataset.due ? new Date(b.dataset.due) : new Date();
      const d = new Date(Math.max(base, new Date())); d.setDate(d.getDate() + 1);
      if (!b.dataset.due) d.setHours(10, 0, 0, 0);
      await api(`/api/tasks/${b.dataset.id}`, "PATCH", { due: localISO(d) });
      toast(`Перенесено на ${d.getDate()} ${MON[d.getMonth()]}`, "ok"); softRefresh();
    },
    async "task-edit"(b) {
      const d = $("#dialog");
      $("#dialogForm").innerHTML = `<h3>Изменить задачу</h3><input class="input" name="t" style="width:100%" value="${esc(b.dataset.text)}" aria-label="Текст" /><div class="acts"><button class="btn ghost" value="no">Отмена</button><button class="btn primary" value="yes">Сохранить</button></div>`;
      d.showModal();
      const ok = await new Promise((res) => d.addEventListener("close", () => res(d.returnValue === "yes"), { once: true }));
      const text = $("#dialogForm [name=t]").value.trim();
      if (ok && text) { await api(`/api/tasks/${b.dataset.id}`, "PATCH", { text }); toast("Сохранено", "ok"); softRefresh(); }
    },
    async "add-task"() { location.hash = "#tasks?tab=mine"; setTimeout(() => $("[data-form=task] [name=text]")?.focus(), 400); },
    async snooze(b) {
      const v = await menu(b, [["60", "На час"], ["240", "На 4 часа"], ["tomorrow", "До завтра 9:00"], ["10080", "На неделю"]]);
      if (!v) return;
      let minutes = +v;
      if (v === "tomorrow") { const d = new Date(); d.setDate(d.getDate() + 1); d.setHours(9, 0, 0, 0); minutes = Math.round((d - new Date()) / 6e4); }
      const r = await api("/api/j4/attention", "POST", { key: b.dataset.key, action: "snooze", minutes });
      toast(r.message, "ok"); softRefresh();
    },
    async prio(b) {
      const v = await menu(b, [["critical", "Срочно"], ["high", "Важно"], ["normal", "Обычное"], ["background", "Фон"], ["auto", "Пусть решает Джарвис"]]);
      if (!v) return;
      const r = await api("/api/j4/attention", "POST", { key: b.dataset.key, action: "priority", level: v });
      toast(r.message, "ok"); softRefresh();
    },
    async dismiss(b) { const r = await api("/api/j4/attention", "POST", { key: b.dataset.key, action: "dismiss" }); toast(r.message, "ok"); softRefresh(); },
    async restore(b) { const r = await api("/api/j4/attention", "POST", { key: b.dataset.key, action: "restore" }); toast(r.message, "ok"); softRefresh(); },
    async ask(b) { $("#cmdInput").value = b.dataset.text; $("#cmdInput").focus(); toast("Команда в строке внизу — проверьте и нажмите Enter", "info"); },
    async stop() { await api("/api/stop", "POST"); },
    async "hw-mark"(b) { const r = await api("/api/j4/homework", "POST", { hid: b.dataset.id, submitted: b.dataset.v === "1" }); toast(r.message, "ok"); softRefresh(); },
    async appr(b) {
      const n = +b.dataset.n, a = b.dataset.a;
      if (a === "approve") {
        const card = S.center?.approvals.find((x) => x.n === n);
        if (!(await confirmBox(`Одобрить №${n}?`, `${card ? card.kind_title + ": " + card.title + ". " : ""}Джарвис выполнит ровно это действие, один раз.`, "Одобрить и выполнить"))) return;
      }
      const r = await api("/api/j3/approval", "POST", { n, action: a });
      toast(r.message || (r.ok ? "Готово" : "Не получилось"), r.ok ? "ok" : "bad");
      render(); loadHome().catch(() => {});
    },
    async wf(b) { const r = await api("/api/j3/workflow", "POST", { id: b.dataset.id, action: b.dataset.a }); toast(r.message || "Готово", r.ok ? "ok" : "bad"); render(); },
  };

  function bind(root) {
    $$("[data-act]", root).forEach((b) => b.addEventListener("click", (e) => { e.preventDefault(); busyBtn(b, () => ACTS[b.dataset.act](b)); }));
    $$("[data-tab]", root).forEach((b) => b.addEventListener("click", () => { const [p, k] = b.dataset.tab.split(":"); S.tab[p] = k; history.replaceState(null, "", `#${p}?tab=${k}`); render(); }));
    $$("[data-form=task]", root).forEach((f) => f.addEventListener("submit", (e) => { e.preventDefault(); const btn = f.querySelector("button"); busyBtn(btn, async () => {
      const text = f.text.value.trim(); if (!text) return;
      await api("/api/tasks", "POST", { text, due: f.due.value || null }); toast("Задача добавлена", "ok"); f.reset(); softRefresh(); }); }));
    $$("[data-form=hw]", root).forEach((f) => f.addEventListener("submit", (e) => { e.preventDefault(); busyBtn(f.querySelector("button"), async () => {
      const r = await api("/api/j3/homework", "POST", { source: f.source.value.trim() }); toast(r.message || "Готовлю работу в фоне — сообщу, когда будет готово", "ok"); f.reset(); }); }));
    $$("[data-form=attach]", root).forEach((f) => f.addEventListener("submit", (e) => { e.preventDefault(); busyBtn(f.querySelector("button"), async () => {
      const r = await api("/api/j3/attach", "POST", { n: +f.dataset.n, path: f.path.value.trim() }); toast(r.message, r.ok ? "ok" : "bad"); render(); }); }));
    $$("[data-notify]", root).forEach((s) => s.addEventListener("change", () => api("/api/j4/notify", "POST", { [s.dataset.notify]: s.dataset.notify === "min_level" ? s.value : +s.value }).then(() => toast("Сохранено", "ok")).catch((e) => toast(e.message, "bad"))));
    $$("[data-notify-sw]", root).forEach((s) => s.addEventListener("click", () => busyBtn(s, async () => {
      const on = s.getAttribute("aria-checked") !== "true", k = s.dataset.notifySw;
      if (k === "muted") await api("/api/j3/mute", "POST", { muted: on }); else await api("/api/j4/notify", "POST", { [k]: on });
      s.setAttribute("aria-checked", on); toast("Сохранено", "ok"); })));
    $$("[data-theme-select]", root).forEach((s) => s.addEventListener("change", () => setTheme(s.value)));
    $$("[data-ai-role]", root).forEach((s) => s.addEventListener("change", () => api("/api/j4/ai", "POST", { action: "role", role: s.dataset.aiRole, provider: s.value }).then((r) => { toast(r.message, "ok"); render(); }).catch((e) => toast(e.message, "bad"))));
    const cform = (name, fn) => $$(`[data-form=${name}]`, root).forEach((f) => f.addEventListener("submit", (e) => { e.preventDefault(); busyBtn(f.querySelector("button"), () => fn(f)); }));
    cform("key", async (f) => {
      const value = f.value.value.trim(); if (!value) return toast("Вставьте ключ", "bad");
      const r = await api("/api/keys", "POST", { name: f.dataset.name, value }); f.reset();
      toast(r.message || "Сохранено", r.ok ? "ok" : "bad"); render();
    });
    cform("cal", async (f) => {
      const url = f.url.value.trim().replace(/^webcal:/i, "https:");
      if (!/^https:\/\/\S+$/i.test(url)) return toast("Нужна ссылка https://… на календарь (iCal/ICS)", "bad");
      if (!/\.ics(\?|$)|\/ical\//i.test(url)) return toast("Это не ссылка iCal. Нужен «Секретный адрес в формате iCal» — он заканчивается на .ics", "bad");
      const r = await api("/api/connections/calendar_add", "POST", { url }); f.reset(); toast(r.message || "Календарь подключён", "ok"); softRefresh();
    });
    cform("mail", async (f) => {
      const address = f.address.value.trim(), password = f.password.value.trim();
      if (!address || !password) return toast("Нужны адрес и пароль приложения", "bad");
      const r = await api("/api/connections/email_add", "POST", { address, password }); f.reset(); toast(r.message, r.ok ? "ok" : "bad"); render();
    });
    cform("tg1", async (f) => {
      if (!/^\d+$/.test(f.api_id.value.trim()) || !f.api_hash.value.trim()) return toast("api_id — число, api_hash — строка с my.telegram.org", "bad");
      await api("/api/connections/telegram_creds", "POST", { api_id: f.api_id.value.trim(), api_hash: f.api_hash.value.trim() }); f.api_hash.value = ""; toast("Сохранено. Теперь номер телефона", "ok");
    });
    cform("tg2", async (f) => {
      const r = await api("/api/connections/telegram_code", "POST", { phone: f.phone.value.trim() });
      toast(r.step === "already" ? "Telegram уже подключён" : r.step === "code_sent" ? "Код отправлен в Telegram" : String(r.step), r.step === "code_sent" || r.step === "already" ? "ok" : "bad");
      if (r.step === "already") render();
    });
    cform("tg3", async (f) => {
      const r = await api("/api/connections/telegram_signin", "POST", { code: f.code.value.trim(), password: f.password.value });
      f.password.value = "";
      if (r.ok) { toast("Telegram подключён", "ok"); render(); }
      else toast(r.step === "password_needed" ? "Нужен облачный пароль Telegram — введите его и нажмите «Войти»" : String(r.step), "bad");
    });
    $$("[data-orb]", root).forEach((s) => s.addEventListener("change", () => { if (s.dataset.orb === "mode") window.JVOrb?.setMode(s.value); else window.JVOrb?.setNeurons(s.value); toast("Сохранено", "ok"); }));
  }

  function setTheme(t) { document.documentElement.dataset.theme = t; try { localStorage.setItem("jv-theme", t); } catch { /* */ } paintTheme(); }

  /* ---- команда и голос ------------------------------------------------------------------------------------------- */
  function setStatus(s) {
    S.status = s;
    const el = $("#cmdState");
    el.dataset.s = s; el.textContent = STATE_T[s] || s;
    $("#micBtn").classList.toggle("on", s === "listening" || s === "recording");
    window.JVOrb?.status(s, S.online);
  }

  $("#cmd").addEventListener("submit", async (e) => {
    e.preventDefault();
    const inp = $("#cmdInput"), text = inp.value.trim();
    if (!text || S.busy) return;
    S.busy = true; inp.value = ""; setStatus("thinking");
    window.JVOrb?.say("user", text);
    if (S.page === "assistant") $("#chat")?.insertAdjacentHTML("beforeend", `<div class="msg me">${esc(text)}</div>`);
    try {
      const r = await api("/api/command", "POST", { text, speak: false });
      if (S.page === "assistant") { $("#chat")?.insertAdjacentHTML("beforeend", `<div class="msg jv">${esc(r.reply)}</div>`); $("#main").scrollTop = 1e9; }
      else if (S.page !== "home") toast(r.reply, "info");
      setStatus("done");
      window.JVOrb?.say("reply", r.reply || "");
      loadChips();
      if (S.page === "assistant") loadHome().catch(() => {}); else softRefresh();
    } catch (err) { toast(err.message, "bad"); setStatus(S.online ? "idle" : "offline"); window.JVOrb?.say("reply", "Ошибка: " + err.message); }
    finally { S.busy = false; }
  });
  function sendText(text) { $("#cmdInput").value = text; $("#cmd").requestSubmit(); }
  const listen = () => api("/api/listen", "POST").then(() => toast("Слушаю — говорите", "ok")).catch((e) => toast(e.message, "bad"));
  // частые команды под сферой — из настоящей истории (как чипы в классическом окне)
  let chipsT = 0;
  function loadChips() { clearTimeout(chipsT); chipsT = setTimeout(() => api("/api/v2/home").then((h) => window.JVOrb?.chips(h.stats?.frequent || [])).catch(() => {}), 800); }
  // игра идёт — сфера не рисуется (как в классическом окне)
  function loadGame() { api("/api/state").then((st) => window.JVOrb?.game(!!st.game?.on)).catch(() => {}); }
  $("#micBtn").addEventListener("click", listen);
  $("#themeBtn").addEventListener("click", () => setTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark"));
  $("#bellBtn").addEventListener("click", () => { location.hash = "#home"; setTimeout(() => $(".att")?.scrollIntoView({ behavior: "smooth" }), 300); });
  $("#moreBtn").addEventListener("click", () => { $("#sheet").hidden = false; });
  $("#sheet").addEventListener("click", (e) => { if (e.target.id === "sheet") $("#sheet").hidden = true; });
  document.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); $("#cmdInput").focus(); }
    if (e.key === "Escape") $("#sheet").hidden = true;
  });

  /* ---- живые обновления ------------------------------------------------------------------------------------------ */
  function setConn(ok) {
    S.online = ok;
    const c = $("#conn");
    c.className = "conn " + (ok ? "ok" : "bad");
    $(".conn-t", c).textContent = ok ? "Джарвис на связи" : "нет связи с Джарвисом";
    if (!ok) setStatus("offline");
  }
  let wsRetry = 1500;
  function connect() {
    let ws;
    try { ws = new WebSocket(`ws://${location.host}/ws`); } catch { setTimeout(connect, wsRetry); return; }
    S.ws = ws;
    ws.onopen = () => { wsRetry = 1500; setConn(true); setStatus("idle"); softRefresh(); loadChips(); loadGame(); };
    ws.onclose = () => { setConn(false); wsRetry = Math.min(wsRetry * 1.6, 20000); setTimeout(connect, wsRetry); };
    ws.onmessage = (m) => {
      let ev; try { ev = JSON.parse(m.data); } catch { return; }
      window.dispatchEvent(new CustomEvent("jv-event", { detail: ev }));   // ext.js: живой путь команды
      switch (ev.type) {
        case "status": setStatus(ev.state === "idle" || ev.state === "ready" ? "idle" : ev.state); break;
        case "message":
          if (S.page === "assistant" && ev.role === "jarvis" && !S.busy) $("#chat")?.insertAdjacentHTML("beforeend", `<div class="msg jv">${esc(ev.text)}</div>`);
          if (!S.busy) window.JVOrb?.say(ev.role === "user" ? "user" : "reply", ev.text || "");
          break;
        case "level": window.JVOrb?.level(ev.v); break;
        case "game": window.JVOrb?.game(!!ev.on); break;
        case "approval": toast(`Ждёт одобрения №${ev.n}: ${ev.title}`, "info"); softRefresh(); break;
        case "attention": toast(ev.text, ev.level === "critical" ? "bad" : "info"); softRefresh(); break;
        case "proactive": toast(ev.text || "Есть важное", "info"); softRefresh(); break;
        case "j3": case "j4": case "data": if (S.page === "assistant") loadHome().catch(() => {}); else softRefresh(); break;
        case "open": {      // «Джарвис, открой настройки/задачи…» голосом
          const map = { settings: "settings", tasks: "tasks", goals: "goals", center: "approvals", approvals: "approvals", chat: "assistant", progress: "goals", calendar: "schedule", schedule: "schedule", api: "settings" };
          if (map[ev.panel]) location.hash = "#" + map[ev.panel];
          break;
        }
        case "reload": location.reload(); break;
      }
    };
  }

  function tick() { const d = new Date(); $("#clock").textContent = `${pad(d.getHours())}:${pad(d.getMinutes())}`; }

  Object.assign(VIEWS, window.JVExt?.views || {});
  buildNav();
  $("#miniMic").innerHTML = I("mic", 16);
  window.JVOrb?.init({ listen, send: sendText, toast, stop: () => api("/api/stop", "POST").catch(() => {}), restate: () => setStatus(S.status) });
  setStatus("offline");
  loadChips(); loadGame();
  tick(); setInterval(tick, 15000);
  setInterval(() => { if (!document.hidden) softRefresh(); }, 5 * 60 * 1000);   // сроки «через N минут» стареют сами
  window.addEventListener("hashchange", route);
  route();
  connect();
})();
