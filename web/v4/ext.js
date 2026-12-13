/* Джарвис — Neural Interface 2.0 поверх рабочего пространства v4 (подключается до app.js).
   1) Три дизайна (Оригинал / Нейро-контроль / Нейро-интеллект), палитры, прозрачность, размытие, скругления,
      плотность, анимации — CSS-переменные на <html>. Хранится на сервере (data/ui_prefs.json) и копией в
      localStorage, чтобы не мигало при загрузке.
   2) Главная из виджетов: показать / скрыть / перетащить / ширина / наборы «Минимум, Стандарт, Подробно, Свой».
   3) Режимы: Простой / Расширенный / Разработчик.
   4) Раздел «Нейросеть»: граф настоящих компонентов (/api/j5/graph), путь последней команды по реальному журналу
      выполнения (/api/j5/traces, события trace.* по WebSocket), инспектор команд с этапами и библиотеками.
   Ничего не имитируется: нет данных — так и написано. Ключи и тексты запросов к ИИ сюда не приходят. */
(() => {
  "use strict";
  const $ = (s, el = document) => el.querySelector(s);
  const $$ = (s, el = document) => [...el.querySelectorAll(s)];
  const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
  const I = (n, s) => (window.icon ? window.icon(n, s) : "");
  const LS = "jv-ui";

  /* ---------- настройки интерфейса ---------- */
  const DESIGNS = {
    original: { t: "Оригинал", d: "Привычный вид: тёмный фон, сфера, панели слева и справа." },
    neural: { t: "Нейро-контроль", d: "Стекло, сине-фиолетовое свечение, сфера в центре. Рекомендуемый." },
    intel: { t: "Нейро-интеллект", d: "Больше места под процессы и сведения о системе, плотнее." },
  };
  const PALETTES = {
    "neural-blue": { t: "Нейро-синий", accent: "#6e8bff", accent2: "#a06bff", sphere: "#5b7cff" },
    "cyber-violet": { t: "Кибер-фиолет", accent: "#a06bff", accent2: "#ff5fd2", sphere: "#9b5cff" },
    "cyan-pulse": { t: "Циан", accent: "#22d3ee", accent2: "#3b82f6", sphere: "#22d3ee" },
    emerald: { t: "Изумруд", accent: "#34d399", accent2: "#22d3ee", sphere: "#10b981" },
    arctic: { t: "Арктика", accent: "#93c5fd", accent2: "#e0f2fe", sphere: "#bae6fd" },
  };
  const BACKS = { solid: "Однотонный", gradient: "Градиент", neural: "Нейросеть", space: "Космос", minimal: "Минимальный", custom: "Своя картинка" };
  const WIDGETS = {
    "s-att": { t: "Требует внимания", ic: "circle-alert" }, "s-tasks": { t: "Ваши задачи", ic: "list-checks" },
    "s-goals": { t: "Цели и проекты", ic: "target" }, "s-today": { t: "Сегодня", ic: "calendar" },
    "s-dl": { t: "Сроки", ic: "clock" }, "s-rec": { t: "Джарвис рекомендует", ic: "sparkles" },
    "s-bg": { t: "В фоне", ic: "bot" }, "w-proc": { t: "Активные процессы", ic: "activity" },
    "w-act": { t: "Последние команды", ic: "history" }, "w-sys": { t: "Система", ic: "cpu" },
    "w-models": { t: "ИИ-модели", ic: "brain" }, "w-quick": { t: "Быстрые действия", ic: "zap" },
  };
  const PRESETS = {
    minimal: { t: "Минимум", order: ["s-att", "w-quick"], hidden: [] },
    standard: { t: "Стандарт", order: ["s-att", "s-tasks", "s-goals", "s-today", "s-dl", "s-rec", "s-bg"], hidden: [] },
    advanced: { t: "Подробно", order: ["s-att", "w-proc", "s-tasks", "w-act", "s-today", "w-sys", "s-dl", "w-models", "s-goals", "s-rec", "s-bg", "w-quick"], hidden: [] },
  };
  const DEF = { design: "neural", palette: "neural-blue", back: "neural", alpha: 78, blur: 14, radius: 12, font: 100,
    density: "normal", anim: "normal", mode: "advanced", preset: "standard", order: PRESETS.standard.order.slice(), hidden: [],
    wide: [], wopt: {}, wspan: {}, wh: {}, sphere: { glow: 1, speed: 1 },
    graph: { preset: "balanced", labels: "auto", edges: "all", size: 1, glow: 1, speed: 1 } };
  const GRAPH_PRESETS = {
    minimal: { t: "Минимум", labels: "never", edges: "active", size: 0.8, glow: 0.6, speed: 0.6 },
    balanced: { t: "Сбалансированно", labels: "auto", edges: "all", size: 1, glow: 1, speed: 1 },
    detailed: { t: "Подробно", labels: "always", edges: "all", size: 1.15, glow: 1.2, speed: 1 },
    developer: { t: "Разработчик", labels: "always", edges: "all", size: 1, glow: 0.8, speed: 0.5 },
  };
  // настройки виджетов: ключ «виджет.опция» → [подпись, [[значение, подпись]…]]
  const WOPTS = {
    "w-act": { n: ["Сколько команд", [[3, "3"], [6, "6"], [10, "10"], [20, "20"]]], f: ["Какие", [["all", "все"], ["failed", "только неудачные"], ["voice", "только голос"]]] },
    "w-proc": { n: ["Сколько процессов", [[3, "3"], [5, "5"], [8, "8"]]], done: ["Завершённые", [["show", "показывать"], ["hide", "скрывать"]]] },
    "w-sys": { refresh: ["Обновлять", [[0, "вручную"], [10, "каждые 10 с"], [30, "каждые 30 с"]]], show: ["Показывать", [["all", "всё"], ["cpu-ram", "процессор и память"]]] },
    "s-tasks": { },
  };
  const wo = (w, k) => { const v = P.wopt?.[`${w}.${k}`]; return v === undefined ? WOPTS[w]?.[k]?.[1][0][0] : v; };
  let P = Object.assign({}, DEF, (() => { try { return JSON.parse(localStorage.getItem(LS) || "{}"); } catch { return {}; } })());

  function apply(p = P) {
    const r = document.documentElement, pal = PALETTES[p.palette] || PALETTES["neural-blue"];
    r.dataset.design = p.design; r.dataset.back = p.back; r.dataset.density = p.density; r.dataset.anim = p.anim; r.dataset.mode = p.mode;
    r.style.setProperty("--accent", p.custom?.accent || pal.accent);
    r.style.setProperty("--accent-2", p.custom?.accent2 || pal.accent2);
    r.style.setProperty("--sphere", p.custom?.sphere || pal.sphere);
    r.style.setProperty("--accent-soft", hexA(p.custom?.accent || pal.accent, 0.14));
    r.style.setProperty("--glass-a", String(Math.max(30, Math.min(100, p.alpha)) / 100));
    r.style.setProperty("--glass-blur", `${Math.max(0, Math.min(30, p.blur))}px`);
    r.style.setProperty("--radius", `${Math.max(0, Math.min(24, p.radius))}px`);
    r.style.setProperty("--radius-sm", `${Math.max(0, Math.min(18, p.radius - 3))}px`);
    r.style.fontSize = `${Math.max(85, Math.min(125, p.font))}%`;
    if (p.mode === "simple") r.dataset.simple = "1"; else delete r.dataset.simple;
    r.style.setProperty("--bg-img", p.back === "custom" ? `url("/api/j5/background?v=${p.bgv || 0}")` : "none");
  }
  function hexA(h, a) { const n = parseInt(String(h).replace("#", ""), 16); return `rgba(${(n >> 16) & 255}, ${(n >> 8) & 255}, ${n & 255}, ${a})`; }
  apply();

  let saveT = 0;
  function save(now = false) {
    try { localStorage.setItem(LS, JSON.stringify(P)); } catch { /* приватное окно */ }
    clearTimeout(saveT);
    const go = () => fetch("/api/j5/ui", { method: "POST", headers: { "Content-Type": "application/json", "X-Jarvis": "1" }, body: JSON.stringify(P) }).catch(() => {});
    if (now) go(); else saveT = setTimeout(go, 500);
  }
  fetch("/api/j5/ui").then((r) => r.ok ? r.json() : null).then((d) => { if (d && d.prefs && Object.keys(d.prefs).length) { P = Object.assign({}, DEF, d.prefs); apply(); try { localStorage.setItem(LS, JSON.stringify(P)); } catch { /* */ } } }).catch(() => {});

  async function api(path, method = "GET", body) {
    const opt = { method, headers: {} };
    if (method !== "GET") { opt.headers["Content-Type"] = "application/json"; opt.headers["X-Jarvis"] = "1"; }
    if (body !== undefined) opt.body = JSON.stringify(body);
    const r = await fetch(path, opt);
    const d = await r.json().catch(() => null);
    if (!r.ok) throw new Error((d && d.message) || `Ошибка ${r.status}`);
    return d;
  }
  const sec = (title, ic, body, { meta = "", right = "", id = "", cls = "" } = {}) =>
    `<section class="sec ${cls}" ${id ? `id="${id}"` : ""} aria-label="${esc(title)}"><div class="sec-h">${I(ic)}<h2>${esc(title)}</h2>${meta ? `<span class="meta">${meta}</span>` : ""}<div class="right">${right}</div></div>${body}</section>`;
  const empty = (t) => `<div class="empty">${I("circle-dashed")}<span>${esc(t)}</span></div>`;
  const ago = (ts) => { const s = Math.max(0, Date.now() / 1000 - ts); return s < 60 ? "только что" : s < 3600 ? `${Math.round(s / 60)} мин назад` : s < 86400 ? `${Math.round(s / 3600)} ч назад` : `${Math.round(s / 86400)} дн назад`; };
  const STAT = { ok: "ok", error: "bad", warn: "warn", none: "none", running: "run" };

  /* ---------- виджеты главной ---------- */
  const extra = {
    async "w-proc"() {
      const d = await api(`/api/j5/processes?n=${wo("w-proc", "n")}&done=${wo("w-proc", "done")}`);
      const rows = d.items.map((w) => `<li class="proc"><div class="row-t">${esc(w.title)}<span class="pill ${w.state === "FAILED" ? "bad" : w.state === "COMPLETED" ? "ok" : ""}">${esc(w.state_t)}</span></div>
        <div class="bar"><i style="width:${w.pct}%"></i></div><div class="row-s">${w.done} из ${w.total} шагов${w.next ? ` · дальше: ${esc(w.next)}` : ""}</div></li>`).join("");
      return rows ? `<ul class="rows">${rows}</ul>` : empty("Процессов нет. Скажите «У меня задача: …» — Джарвис составит план.");
    },
    async "w-act"() {
      const f = wo("w-act", "f"), n = Number(wo("w-act", "n"));
      const d = await api(`/api/j5/traces?limit=${f === "all" ? n : 60}`);
      d.items = d.items.filter((t) => f === "all" || (f === "failed" ? t.status === "failed" : t.source === "голос")).slice(0, n);
      return d.items.length ? `<ul class="rows">${d.items.map((t) => `<li><a class="trace-link" href="#neural?trace=${esc(t.id)}"><span class="dot ${STAT[t.status === "failed" ? "error" : "ok"]}"></span>
        <span class="row-t">${esc(t.text)}</span><span class="row-s">${esc(t.skill || t.by || "")} · ${ago(t.ts)}${t.secs != null ? ` · ${t.secs} с` : ""}</span></a></li>`).join("")}</ul>` : empty("Журнал команд пока пуст — он начнётся со следующей команды.");
    },
    async "w-sys"() {
      const d = await api("/api/j5/system");
      const m = (k, label, v) => `<div class="kpi"><b>${v == null ? "—" : v + "%"}</b><span>${label}</span><div class="bar"><i style="width:${v || 0}%"></i></div></div>`;
      const all = wo("w-sys", "show") === "all";
      return `<div class="kpis">${m("cpu", "процессор", d.cpu)}${m("ram", "память", d.ram)}${all ? m("disk", "диск C:", d.disk) : ""}${all && d.battery != null ? m("bat", d.charging ? "батарея, заряжается" : "батарея", d.battery) : ""}</div>${d.note ? `<div class="sec-b note">${esc(d.note)}</div>` : ""}<div class="sec-b note">Обновлено ${new Date().toLocaleTimeString().slice(0, 5)}</div>`;
    },
    async "w-models"() {
      const g = await graph();
      const ms = g.nodes.filter((n) => n.cat === "model");
      return ms.length ? `<ul class="rows">${ms.map((n) => `<li class="kv"><span>${esc(n.label)}</span><span class="pill ${n.status === "настроен" ? "ok" : ""}">${esc(n.status)}</span></li>`).join("")}</ul>` : empty("Нет данных о провайдерах.");
    },
    async "w-quick"() {
      const q = ["Что у меня сегодня?", "Статус процессов", "Проверь почту", "У меня задача: "];
      return `<div class="quick">${q.map((t) => `<button class="btn sm ghost" data-quick="${esc(t)}">${esc(t)}</button>`).join("")}</div>`;
    },
  };

  async function layoutHome(secs) {
    const order = (P.order && P.order.length ? P.order : PRESETS.standard.order).filter((id) => WIDGETS[id]);
    const ids = order.filter((id) => !P.hidden.includes(id));
    const parts = await Promise.all(ids.map(async (id) => {
      let html = secs[id];
      if (!html && extra[id]) {
        try { html = sec(WIDGETS[id].t, WIDGETS[id].ic, await extra[id](), { id }); }
        catch (e) { html = sec(WIDGETS[id].t, WIDGETS[id].ic, `<div class="err">${I("circle-alert")}<span>Не загрузилось: ${esc(e.message)}</span></div>`, { id }); }
      }
      const span = P.wide.includes(id) ? "wide" : "", n = Number(P.wspan?.[id] || 0), h = Number(P.wh?.[id] || 0);
      const style = `${n && !span ? `grid-column: span ${n};` : ""}${h ? `height:${h}px;` : ""}`;
      return html ? `<div class="wgt ${span}" data-w="${id}" style="${style}">${html}<span class="wgt-rs" data-rs="${id}" title="Тяните — ширина и высота. Двойной клик — как было" aria-hidden="true"></span></div>` : "";
    }));
    const bar = `<div class="home-bar"><button class="btn sm ghost" data-ext="edit">${I("layout-dashboard", 14)}Настроить главную</button></div>`;
    return `${bar}<div class="wgrid" id="wgrid">${parts.join("") || empty("Все виджеты скрыты. «Настроить главную» → вернуть.")}</div>`;
  }

  /* ---------- размер виджета мышью ---------- */
  function bindResize(root) {
    const grid = $("#wgrid", root); if (!grid) return;
    $$("[data-rs]", grid).forEach((h) => {
      const id = h.dataset.rs, w = h.parentElement;
      h.addEventListener("dblclick", () => { delete P.wspan[id]; delete P.wh[id]; P.wide = P.wide.filter((x) => x !== id); save(); w.style.gridColumn = ""; w.style.height = ""; w.classList.remove("wide"); });
      h.addEventListener("pointerdown", (e) => {
        e.preventDefault(); h.setPointerCapture(e.pointerId);
        const cols = getComputedStyle(grid).gridTemplateColumns.split(" ").length, gap = parseFloat(getComputedStyle(grid).columnGap) || 16;
        const colW = (grid.clientWidth - gap * (cols - 1)) / cols, b = w.getBoundingClientRect();
        w.classList.add("resizing");
        const move = (ev) => {
          const span = Math.max(1, Math.min(cols, Math.round((ev.clientX - b.left + gap) / (colW + gap))));
          const height = Math.max(120, Math.round((ev.clientY - b.top) / 20) * 20);
          w.classList.remove("wide"); w.style.gridColumn = `span ${span}`; w.style.height = `${height}px`;
          w.dataset.span = span; w.dataset.h = height;
        };
        const up = () => {
          h.removeEventListener("pointermove", move); h.removeEventListener("pointerup", up); w.classList.remove("resizing");
          if (w.dataset.span) { P.wspan[id] = Number(w.dataset.span); P.wh[id] = Number(w.dataset.h); P.wide = P.wide.filter((x) => x !== id); P.preset = "custom"; save(); }
        };
        h.addEventListener("pointermove", move); h.addEventListener("pointerup", up);
      });
    });
  }
  let sysT = 0;
  function sysTimer(root) {
    clearInterval(sysT);
    const every = Number(wo("w-sys", "refresh"));
    if (!every || !$("#w-sys", root)) return;
    sysT = setInterval(async () => {
      const el = document.getElementById("w-sys");
      if (!el || document.hidden) { if (!el) clearInterval(sysT); return; }
      try { const html = await extra["w-sys"](); const h = el.querySelector(".sec-h"); el.innerHTML = ""; el.append(h); el.insertAdjacentHTML("beforeend", html); } catch { /* сеть: следующий раз */ }
    }, every * 1000);
  }

  /* ---------- режим правки главной ---------- */
  function editPanel() {
    const all = Object.keys(WIDGETS);
    const order = [...P.order.filter((id) => WIDGETS[id]), ...all.filter((id) => !P.order.includes(id))];
    const row = (id) => `<li class="ed-row" draggable="true" data-w="${id}"><span class="grip">${I("grip-vertical", 14)}</span>${I(WIDGETS[id].ic, 15)}<span class="ed-t">${esc(WIDGETS[id].t)}</span>
      <label class="tgl" title="Во всю ширину"><input type="checkbox" data-wide="${id}" ${P.wide.includes(id) ? "checked" : ""}/>широко</label>
      <label class="tgl"><input type="checkbox" data-show="${id}" ${P.order.includes(id) && !P.hidden.includes(id) ? "checked" : ""}/>показать</label>
      ${Object.entries(WOPTS[id] || {}).map(([k, [label, vals]]) => `<label class="tgl" title="${esc(label)}"><select data-wopt="${id}.${k}" aria-label="${esc(label)}">${vals.map(([v, t]) => `<option value="${v}" ${String(wo(id, k)) === String(v) ? "selected" : ""}>${esc(label)}: ${esc(t)}</option>`).join("")}</select></label>`).join("")}</li>`;
    return `<div class="ed"><div class="ed-h"><h3>Настройка главной</h3><button class="icon-btn" data-ext="close" aria-label="Закрыть">${I("x", 16)}</button></div>
      <div class="seg">${Object.entries(PRESETS).map(([k, v]) => `<button class="btn sm ${P.preset === k ? "primary" : "ghost"}" data-preset="${k}">${v.t}</button>`).join("")}<button class="btn sm ${P.preset === "custom" ? "primary" : "ghost"}" disabled>Свой</button></div>
      <p class="note">Перетаскивайте строки, чтобы поменять порядок. Галочка «показать» — виджет на главной. Размер — тяните за правый нижний угол виджета на главной (двойной клик по углу — как было).</p>
      <ul class="ed-list" id="edList">${order.map(row).join("")}</ul>
      <div class="acts"><button class="btn ghost" data-ext="reset">Как было по умолчанию</button><button class="btn primary" data-ext="close">Готово</button></div></div>`;
  }
  function openEdit() {
    const d = $("#dialog");
    $("#dialogForm").innerHTML = editPanel();
    d.showModal();
    bindEdit();
  }
  function refreshHome() { if ((location.hash || "#home").startsWith("#home")) window.dispatchEvent(new Event("hashchange")); }
  function bindEdit() {
    const list = $("#edList");
    const sync = () => {
      const ids = $$(".ed-row", list).map((r) => r.dataset.w);
      P.order = ids.filter((id) => $(`[data-show="${id}"]`, list).checked);
      P.hidden = []; P.preset = "custom"; save(); refreshHome();
    };
    $$("[data-show]", list).forEach((c) => c.addEventListener("change", sync));
    $$("[data-wopt]", list).forEach((c) => c.addEventListener("change", () => {
      const v = c.value; P.wopt[c.dataset.wopt] = /^\d+$/.test(v) ? Number(v) : v; save(); refreshHome();
    }));
    $$("[data-wide]", list).forEach((c) => c.addEventListener("change", () => {
      const id = c.dataset.wide; P.wide = P.wide.filter((x) => x !== id); if (c.checked) P.wide.push(id); save(); refreshHome();
    }));
    let drag = null;
    $$(".ed-row", list).forEach((r) => {
      r.addEventListener("dragstart", () => { drag = r; r.classList.add("dragging"); });
      r.addEventListener("dragend", () => { r.classList.remove("dragging"); drag = null; sync(); });
      r.addEventListener("dragover", (e) => { e.preventDefault(); if (!drag || drag === r) return; const b = r.getBoundingClientRect(); list.insertBefore(drag, e.clientY > b.top + b.height / 2 ? r.nextSibling : r); });
    });
    $$("[data-preset]", $("#dialogForm")).forEach((b) => b.addEventListener("click", (e) => {
      e.preventDefault(); const k = b.dataset.preset; P.preset = k; P.order = PRESETS[k].order.slice(); P.hidden = []; save(); refreshHome(); $("#dialogForm").innerHTML = editPanel(); bindEdit();
    }));
    $$("[data-ext=reset]", $("#dialogForm")).forEach((b) => b.addEventListener("click", (e) => {
      e.preventDefault(); P.preset = "standard"; P.order = PRESETS.standard.order.slice(); P.hidden = []; P.wide = []; P.wspan = {}; P.wh = {}; P.wopt = {}; save(); refreshHome(); $("#dialogForm").innerHTML = editPanel(); bindEdit();
    }));
    $$("[data-ext=close]", $("#dialogForm")).forEach((b) => b.addEventListener("click", (e) => { e.preventDefault(); $("#dialog").close(); }));
  }

  /* ---------- внешний вид (в Настройках) ---------- */
  const rangeS = (k, label, min, max) => `<label class="fld">${label}<span class="rv" data-rvs="${k}">${Math.round((P.sphere[k] ?? 1) * 100)}%</span><input type="range" min="${min}" max="${max}" value="${Math.round((P.sphere[k] ?? 1) * 100)}" data-sph="${k}"/></label>`;
  const rangeG = (k, label, min, max) => `<label class="fld">${label}<span class="rv" data-rvg="${k}">${Math.round((P.graph[k] ?? 1) * 100)}%</span><input type="range" min="${min}" max="${max}" value="${Math.round((P.graph[k] ?? 1) * 100)}" data-gr="${k}"/></label>`;
  function appearanceHTML() {
    const opt = (o, v) => Object.entries(o).map(([k, x]) => `<option value="${k}" ${v === k ? "selected" : ""}>${esc(x.t || x)}</option>`).join("");
    const range = (k, label, min, max, unit = "") => `<label class="fld">${label}<span class="rv" data-rv="${k}">${P[k]}${unit}</span><input type="range" min="${min}" max="${max}" value="${P[k]}" data-ap="${k}" data-unit="${unit}"/></label>`;
    const designs = Object.entries(DESIGNS).map(([k, d]) => `<button type="button" class="design-card ${P.design === k ? "on" : ""}" data-design="${k}"><span class="dc-prev dc-${k}"><i></i></span><b>${esc(d.t)}</b><span class="note">${esc(d.d)}</span></button>`).join("");
    const pals = Object.entries(PALETTES).map(([k, p]) => `<button type="button" class="pal ${P.palette === k && !P.custom ? "on" : ""}" data-pal="${k}" title="${esc(p.t)}" style="--a:${p.accent};--b:${p.accent2}"><i></i>${esc(p.t)}</button>`).join("");
    const cust = P.custom || PALETTES[P.palette] || {};
    return `<div class="ap">
      <div class="ap-h">Дизайн</div><div class="designs">${designs}</div>
      <div class="ap-h">Режим</div><div class="seg">${[["simple", "Простой"], ["advanced", "Расширенный"], ["developer", "Разработчик"]].map(([k, t]) => `<button type="button" class="btn sm ${P.mode === k ? "primary" : "ghost"}" data-modeset="${k}">${t}</button>`).join("")}</div>
      <p class="note">Простой — сфера, команда и главное. Расширенный — задачи, процессы, ИИ. Разработчик — плюс технические подробности в «Нейросети».</p>
      <div class="ap-h">Палитра</div><div class="pals">${pals}</div>
      <div class="cols-3"><label class="fld">Основной цвет<input type="color" data-cc="accent" value="${cust.accent || "#6e8bff"}"/></label><label class="fld">Второй цвет<input type="color" data-cc="accent2" value="${cust.accent2 || "#a06bff"}"/></label><label class="fld">Цвет сферы<input type="color" data-cc="sphere" value="${cust.sphere || "#5b7cff"}"/></label></div>
      <div class="cols-3"><label class="fld">Фон<select data-sel="back">${opt(BACKS, P.back)}</select></label><label class="fld">Плотность<select data-sel="density">${opt({ compact: "Плотно", normal: "Обычно", roomy: "Просторно" }, P.density)}</select></label><label class="fld">Анимации<select data-sel="anim">${opt({ off: "Выключены", low: "Слабые", normal: "Обычные", high: "Сильные" }, P.anim)}</select></label></div>
      <div class="cols-2">${range("alpha", "Непрозрачность панелей", 30, 100, "%")}${range("blur", "Размытие стекла", 0, 30, "px")}${range("radius", "Скругление углов", 0, 24, "px")}${range("font", "Размер текста", 85, 125, "%")}</div>
      <div class="bg-up" ${P.back === "custom" ? "" : "hidden"}><label class="btn sm ghost">${I("download", 14)}Выбрать картинку фона<input type="file" accept="image/png,image/jpeg,image/webp" data-bg hidden/></label><span class="note" data-bg-note>Картинка хранится у вас на ноутбуке; окно сожмёт её до 1920 px.</span></div>
      <div class="ap-h">Сфера на главной (3D)</div>
      <div class="cols-2">${rangeS("glow", "Свечение", 30, 200)}${rangeS("speed", "Скорость вращения и анимаций", 0, 250)}</div>
      <div class="ap-h">Граф «Нейросеть»</div>
      <div class="seg">${Object.entries(GRAPH_PRESETS).map(([k, v]) => `<button type="button" class="btn sm ${P.graph.preset === k ? "primary" : "ghost"}" data-gp="${k}">${v.t}</button>`).join("")}</div>
      <div class="cols-3"><label class="fld">Подписи узлов<select data-gs="labels">${opt({ auto: "по масштабу", always: "всегда", never: "никогда" }, P.graph.labels)}</select></label>
        <label class="fld">Связи<select data-gs="edges">${opt({ all: "все", active: "только пути команды" }, P.graph.edges)}</select></label>
        <label class="fld">Размер узлов<select data-gs="size">${opt({ 0.8: "мелкие", 1: "обычные", 1.15: "крупные", 1.35: "очень крупные" }, String(P.graph.size))}</select></label></div>
      <div class="cols-2">${rangeG("glow", "Свечение активных узлов", 0, 200)}${rangeG("speed", "Скорость пульса", 0, 250)}</div>
      <div class="cols-3"><label class="fld">Цвет: библиотеки<input type="color" data-gc="library" value="${P.graph.c_library || CAT.library.c}"/></label><label class="fld">Цвет: плагины<input type="color" data-gc="plugin" value="${P.graph.c_plugin || CAT.plugin.c}"/></label><label class="fld">Цвет: ИИ-модели<input type="color" data-gc="model" value="${P.graph.c_model || CAT.model.c}"/></label></div>
      <div class="acts"><button type="button" class="btn ghost" data-ext="ap-reset">Сбросить внешний вид</button></div></div>`;
  }
  function shrinkImage(file, max, q) {
    return new Promise((res, rej) => {
      const img = new Image(), url = URL.createObjectURL(file);
      img.onload = () => {
        const k = Math.min(1, max / Math.max(img.width, img.height));
        const c = document.createElement("canvas"); c.width = Math.round(img.width * k); c.height = Math.round(img.height * k);
        c.getContext("2d").drawImage(img, 0, 0, c.width, c.height); URL.revokeObjectURL(url);
        const tryQ = (qq) => c.toBlob((b) => { if (!b) return rej(new Error("не удалось сжать")); if (b.size > 950000 && qq > 0.4) tryQ(qq - 0.15); else res(b); }, "image/jpeg", qq);
        tryQ(q);
      };
      img.onerror = () => { URL.revokeObjectURL(url); rej(new Error("это не картинка")); };
      img.src = url;
    });
  }
  function bindAppearance(root) {
    const re = () => { apply(); save(); };
    $$("[data-design]", root).forEach((b) => b.addEventListener("click", () => { P.design = b.dataset.design; re(); $$("[data-design]", root).forEach((x) => x.classList.toggle("on", x === b)); }));
    $$("[data-modeset]", root).forEach((b) => b.addEventListener("click", () => { P.mode = b.dataset.modeset; re(); $$("[data-modeset]", root).forEach((x) => { x.classList.toggle("primary", x === b); x.classList.toggle("ghost", x !== b); }); window.dispatchEvent(new CustomEvent("jv-mode")); }));
    $$("[data-pal]", root).forEach((b) => b.addEventListener("click", () => {
      P.palette = b.dataset.pal; delete P.custom; re(); $$("[data-pal]", root).forEach((x) => x.classList.toggle("on", x === b));
      const pal = PALETTES[P.palette]; $$("[data-cc]", root).forEach((c) => { c.value = pal[c.dataset.cc] || c.value; });
    }));
    $$("[data-cc]", root).forEach((c) => c.addEventListener("input", () => { const pal = PALETTES[P.palette] || {}; P.custom = Object.assign({ accent: pal.accent, accent2: pal.accent2, sphere: pal.sphere }, P.custom || {}, { [c.dataset.cc]: c.value }); re(); }));
    $$("[data-sel]", root).forEach((s) => s.addEventListener("change", () => { P[s.dataset.sel] = s.value; re(); if (s.dataset.sel === "back") $(".bg-up", root).hidden = s.value !== "custom"; }));
    $$("[data-bg]", root).forEach((inp) => inp.addEventListener("change", async () => {
      const note = $("[data-bg-note]", root), f = inp.files[0]; if (!f) return;
      note.textContent = "Сжимаю и сохраняю…";
      try {
        const blob = await shrinkImage(f, 1920, 0.85);
        const r = await fetch("/api/j5/background", { method: "POST", headers: { "Content-Type": blob.type, "X-Jarvis": "1" }, body: blob });
        const d = await r.json().catch(() => ({}));
        if (!r.ok) throw new Error(d.message || `Ошибка ${r.status}`);
        P.back = "custom"; P.bgv = Date.now() % 1e9; re(); note.textContent = `Готово: ${Math.round(blob.size / 1024)} КБ.`;
      } catch (e) { note.textContent = `Не сохранилось: ${e.message}`; }
    }));
    $$("[data-sph]", root).forEach((r) => r.addEventListener("input", () => {
      P.sphere[r.dataset.sph] = Number(r.value) / 100; $(`[data-rvs="${r.dataset.sph}"]`, root).textContent = r.value + "%"; save();
      window.dispatchEvent(new CustomEvent("jv-sphere", { detail: P.sphere }));
    }));
    $$("[data-gr]", root).forEach((r) => r.addEventListener("input", () => { P.graph[r.dataset.gr] = Number(r.value) / 100; P.graph.preset = "custom"; $(`[data-rvg="${r.dataset.gr}"]`, root).textContent = r.value + "%"; save(); }));
    $$("[data-gs]", root).forEach((s) => s.addEventListener("change", () => { const v = s.value; P.graph[s.dataset.gs] = /^[\d.]+$/.test(v) ? Number(v) : v; P.graph.preset = "custom"; save(); }));
    $$("[data-gc]", root).forEach((c) => c.addEventListener("input", () => { P.graph[`c_${c.dataset.gc}`] = c.value; save(); }));
    $$("[data-gp]", root).forEach((b) => b.addEventListener("click", () => {
      const { t, ...g } = GRAPH_PRESETS[b.dataset.gp]; Object.assign(P.graph, g, { preset: b.dataset.gp }); save();
      const host = root.closest("[data-ap-host]") || root; host.innerHTML = appearanceHTML(); bindAppearance(host);
    }));
    $$("[data-ap]", root).forEach((r) => r.addEventListener("input", () => { P[r.dataset.ap] = Number(r.value); $(`[data-rv="${r.dataset.ap}"]`, root).textContent = r.value + r.dataset.unit; re(); }));
    $$("[data-ext=ap-reset]", root).forEach((b) => b.addEventListener("click", () => {
      Object.assign(P, { design: DEF.design, palette: DEF.palette, back: DEF.back, alpha: DEF.alpha, blur: DEF.blur, radius: DEF.radius, font: DEF.font, density: DEF.density, anim: DEF.anim });
      delete P.custom; re(); const host = root.closest("[data-ap-host]"); if (host) { host.innerHTML = appearanceHTML(); bindAppearance(host); }
    }));
  }

  /* ---------- Нейросеть: граф + инспектор ---------- */
  let G = null, GT = 0;
  async function graph(force = false) {
    if (!G || force || Date.now() - GT > 60000) { G = await api("/api/j5/graph"); GT = Date.now(); }
    return G;
  }
  const CAT = { core: { t: "Ядро", c: "#ffffff" }, system: { t: "Системы", c: "#7dd3fc" }, model: { t: "ИИ-модели", c: "#c084fc" },
    plugin: { t: "Плагины (навыки)", c: "#60a5fa" }, library: { t: "Библиотеки", c: "#34d399" }, skill: { t: "Навык", c: "#fbbf24" }, error: { t: "Ошибки", c: "#f87171" } };
  const NS = { trace: null, sel: null, filter: "all", q: "", live: false };

  const TABS = [["graph", "Граф и команды", "network"], ["libs", "Библиотеки", "cpu"], ["plugins", "Плагины", "plug"]];
  const tabsBar = (cur) => `<div class="ng-tabs">${TABS.map(([k, t, ic]) => `<a class="btn sm ${cur === k ? "primary" : "ghost"}" href="#neural?tab=${k}">${I(ic, 14)}${t}</a>`).join("")}</div>`;

  async function libsView() {
    const d = await api("/api/j5/packages");
    const rows = d.items.map((x) => `<tr data-pk="${esc(x.name.toLowerCase())}"><td><b>${esc(x.name)}</b><div class="row-s">${esc(x.summary)}</div></td><td>${esc(x.version)}</td>
      <td>${x.loaded ? `<span class="pill ok">загружен</span>` : `<span class="pill">установлен</span>`}</td>
      <td class="row-s">${x.used_by.length ? esc(x.used_by.slice(0, 6).join(", ")) + (x.used_by.length > 6 ? ` +${x.used_by.length - 6}` : "") : "—"}</td>
      <td class="nowrap"><button class="btn sm ghost" data-pkt="${esc(x.name)}">Проверить</button> <button class="btn sm ghost" data-pku="${esc(x.name)}">Обновить</button></td></tr>`).join("");
    return `${tabsBar("libs")}<section class="sec"><div class="sec-h">${I("cpu")}<h2>Установленные пакеты Python</h2><span class="meta">${d.items.length} · сначала те, что используют навыки</span><div class="right"><input class="ng-q" id="pkQ" type="search" placeholder="Найти пакет…"/></div></div>
      <div class="sec-b note">«Загружен» — модуль сейчас в памяти Джарвиса. «Используют» — плагины, в коде которых он импортируется. «Проверить» — импорт в отдельном процессе. «Обновить» — pip install --upgrade; спросит подтверждение и запишется в аудит, новая версия — после перезапуска.</div>
      <div class="tbl-wrap"><table class="tbl"><thead><tr><th>Пакет</th><th>Версия</th><th>Состояние</th><th>Используют</th><th></th></tr></thead><tbody>${rows}</tbody></table></div></section>`;
  }
  async function pluginsView() {
    const d = await api("/api/j5/plugins");
    const rows = d.items.map((x) => `<tr><td><b>${esc(x.name)}</b><div class="row-s">${esc(x.about)}</div></td><td>${x.skills}</td>
      <td>${x.loaded ? `<span class="pill ok">работает</span>` : x.enabled ? `<span class="pill">после перезапуска</span>` : `<span class="pill bad">выключен</span>`}</td>
      <td>${x.protected ? `<span class="row-s">нельзя выключить</span>` : `<button class="switch" role="switch" aria-checked="${x.enabled}" data-plg="${esc(x.name)}" aria-label="Плагин ${esc(x.name)}"></button>`}</td></tr>`).join("");
    return `${tabsBar("plugins")}<section class="sec"><div class="sec-h">${I("plug")}<h2>Плагины навыков</h2><span class="meta">${d.items.length}</span></div>
      <div class="sec-b note">Выключенный плагин не загрузится при следующем запуске Джарвиса — его команды перестанут работать. Окно, одобрения и аварийную остановку выключить нельзя.</div>
      <div class="tbl-wrap"><table class="tbl"><thead><tr><th>Плагин</th><th>Навыков</th><th>Состояние</th><th>Включён</th></tr></thead><tbody>${rows}</tbody></table></div></section>`;
  }

  function neuralView(params) {
    if (params.get("tab") === "libs") return libsView();
    if (params.get("tab") === "plugins") return pluginsView();
    return (async () => {
      const g = await graph(true);
      const tr = await api(`/api/j5/traces?limit=40`);
      const want = params.get("trace");
      NS.trace = (want && tr.items.find((t) => t.id === want)) || tr.items[0] || null;
      const filters = [["all", "Все"], ["active", "Только активные"], ["library", "Библиотеки"], ["plugin", "Плагины"], ["model", "ИИ-модели"], ["system", "Системы"], ["error", "Ошибки"]];
      const dev = P.mode === "developer";
      return `${tabsBar("graph")}<div class="neural">
        <div class="ng-tools"><div class="seg">${filters.map(([k, t]) => `<button class="btn sm ${NS.filter === k ? "primary" : "ghost"}" data-nf="${k}">${t}</button>`).join("")}</div>
          <input class="ng-q" id="ngQ" type="search" placeholder="Найти компонент…" value="${esc(NS.q)}"/>
          <span class="meta">${g.counts.plugins} плагинов · ${g.counts.skills} навыков · ${g.counts.libraries} библиотек загружено</span></div>
        <div class="ng-wrap"><canvas id="ngCanvas" aria-label="Граф компонентов Джарвиса"></canvas>
          <div class="ng-legend">${Object.entries(CAT).map(([k, v]) => `<span><i style="background:${P.graph?.[`c_${k}`] || v.c}"></i>${v.t}</span>`).join("")}</div>
          <div class="ng-hint">Колесо — масштаб · перетаскивание — сдвиг · клик по узлу — подробности</div>
          <aside class="ng-panel" id="ngPanel" hidden></aside></div>
        <div class="cols-2 ng-low">${sec("Команды", "history", tr.items.length ? `<ul class="rows tr-list">${tr.items.map((t) => `<li><button class="tr-item ${NS.trace && t.id === NS.trace.id ? "on" : ""}" data-tr="${esc(t.id)}"><span class="dot ${t.status === "failed" ? "bad" : "ok"}"></span><span class="row-t">${esc(t.text)}</span><span class="row-s">${esc(t.skill || t.by || "")} · ${ago(t.ts)}</span></button></li>`).join("")}</ul>` : empty("Журнал пуст: отдайте команду — путь появится здесь и на графе."), { meta: "последние" })}
          ${sec("Как выполнялась команда", "route", `<div id="ngInspect">${inspectHTML(NS.trace, dev)}</div>`, { right: NS.trace ? `<button class="link" data-ext="export">${I("download", 14)}Скачать журнал</button>` : "" })}</div></div>`;
    })();
  }

  function inspectHTML(t, dev) {
    if (!t) return empty("Выберите команду слева.");
    const rows = t.stages.map((s) => {
      const det = Object.entries(s.detail || {}).map(([k, v]) => `<div class="kv"><span>${esc(k)}</span><span>${esc(Array.isArray(v) ? v.join(", ") : typeof v === "object" ? JSON.stringify(v) : v)}</span></div>`).join("");
      return `<li class="stg ${STAT[s.status] || ""}"><div class="stg-h"><span class="dot ${STAT[s.status] || ""}"></span><b>${esc(s.title)}</b><span class="row-s">+${(s.at || 0).toFixed(2)} с${s.ms != null ? ` · ${s.ms} мс` : ""}</span></div>${det ? `<div class="stg-d">${det}</div>` : ""}</li>`;
    }).join("");
    const used = summarize(t);
    return `<div class="tr-head"><b>«${esc(t.text)}»</b><span class="row-s">${esc(t.source)} · ${t.secs != null ? t.secs + " с" : ""} · ${t.status === "failed" ? "не получилось" : "выполнено"}</span></div>
      <div class="used">${used.map(([k, v]) => `<div class="kv"><span>${k}</span><span>${v.length ? esc(v.join(", ")) : "<span class='faint'>не использовались</span>"}</span></div>`).join("")}</div>
      <ol class="stages">${rows}</ol>${dev ? `<details class="raw"><summary>Сырой журнал (JSON)</summary><pre>${esc(JSON.stringify(t, null, 1))}</pre></details>` : ""}`;
  }
  function summarize(t) {
    const libs = [], models = [], skills = [], tools = [];
    t.stages.forEach((s) => {
      if (s.kind === "libraries") libs.push(...(s.detail["список"] || []));
      if (s.kind === "skill") skills.push(s.component.replace("skill:", ""));
      if (s.kind === "tools") tools.push(s.detail["вызваны"]);
      if (s.kind === "interpret" && s.detail["модель"] && s.detail["модель"] !== "нет данных") models.push(s.detail["модель"]);
    });
    (t.apis || []).forEach((a) => models.push(`${a.provider}${a.model ? "/" + a.model : ""}${a.ok ? "" : " (ошибка)"}`));
    return [["Навыки", skills], ["ИИ-модели и API", [...new Set(models)]], ["Библиотеки", [...new Set(libs)]], ["Инструменты мозга", tools]];
  }

  /* граф на canvas: простая силовая раскладка, масштаб/сдвиг, клик — подробности */
  let GR = null;
  function mountGraph() {
    const cv = $("#ngCanvas"); if (!cv || !G) return;
    const wrap = cv.parentElement, ctx = cv.getContext("2d");
    const nodes = G.nodes.map((n) => ({ ...n })), byId = Object.fromEntries(nodes.map((n) => [n.id, n]));
    const edges = G.edges.filter(([a, b]) => byId[a] && byId[b]);
    // узлы из команды, которых нет в карте (навык, библиотека не из плагина) — добавляются честно, как есть
    const active = new Set(), path = [];
    if (NS.trace) {
      path.push("core");
      NS.trace.stages.forEach((s) => {
        let id = s.component;
        if (!id) return;
        if (id.startsWith("skill:")) {
          const mod = (s.detail && s.detail["модуль"]) || "";
          const pid = mod ? `plugin:${mod}` : "";
          if (pid && byId[pid]) { active.add(pid); path.push(pid); }
          const sid = id;
          if (!byId[sid]) { byId[sid] = { id: sid, label: sid.slice(6), cat: "skill", transient: true }; nodes.push(byId[sid]); edges.push([pid && byId[pid] ? pid : "core", sid]); }
          active.add(sid); path.push(sid);
          if (s.kind === "libraries") (s.detail["список"] || []).forEach((l) => {
            const name = String(l).split(" ")[0], lid = `lib:${name}`;
            if (!byId[lid]) { byId[lid] = { id: lid, label: name, cat: "library", version: String(l).slice(name.length).trim(), transient: true }; nodes.push(byId[lid]); }
            edges.push([sid, lid]); active.add(lid);
          });
          if (s.status === "error") byId[sid].err = true;
          return;
        }
        if (byId[id]) { active.add(id); path.push(id); if (s.status === "error") byId[id].err = true; }
        else if (id.startsWith("api:")) { byId[id] = { id, label: id.slice(4), cat: "model", transient: true }; nodes.push(byId[id]); edges.push(["brain", id]); active.add(id); path.push(id); }
      });
      active.add("core");
    }
    const deg = {}; edges.forEach(([a, b]) => { deg[a] = (deg[a] || 0) + 1; deg[b] = (deg[b] || 0) + 1; });
    const R = { core: 0, system: 1, model: 2, plugin: 2.2, skill: 3, library: 3.4 };
    nodes.forEach((n, i) => { const ang = (i * 2.399963) % (Math.PI * 2), r = 60 + (R[n.cat] ?? 2) * 95; n.x = Math.cos(ang) * r; n.y = Math.sin(ang) * r; n.vx = 0; n.vy = 0; });
    byId.core.x = 0; byId.core.y = 0;
    const view = { k: 0.8, x: 0, y: 0 };
    let raf = 0, iter = 0, hover = null;
    function fit() { const b = wrap.getBoundingClientRect(); cv.width = b.width * devicePixelRatio; cv.height = b.height * devicePixelRatio; cv.style.width = b.width + "px"; cv.style.height = b.height + "px"; }
    fit();
    const visible = (n) => {
      if (NS.q && !(n.label + " " + n.id).toLowerCase().includes(NS.q.toLowerCase())) return false;
      if (NS.filter === "all") return true;
      if (NS.filter === "active") return active.has(n.id);
      if (NS.filter === "error") return !!n.err;
      return n.cat === NS.filter || n.id === "core";
    };
    function step() {
      for (let s = 0; s < 2 && iter < 400; s++, iter++) {
        for (const n of nodes) { n.vx += -n.x * 0.002; n.vy += -n.y * 0.002; }
        for (let i = 0; i < nodes.length; i++) for (let j = i + 1; j < nodes.length; j++) {
          const a = nodes[i], b = nodes[j]; let dx = a.x - b.x, dy = a.y - b.y, d2 = dx * dx + dy * dy + 0.01;
          if (d2 > 90000) continue; const f = 900 / d2; dx *= f; dy *= f; a.vx += dx; a.vy += dy; b.vx -= dx; b.vy -= dy;
        }
        for (const [a, b] of edges) { const A = byId[a], B = byId[b]; const dx = B.x - A.x, dy = B.y - A.y, d = Math.sqrt(dx * dx + dy * dy) || 1, f = (d - 70) * 0.004; A.vx += dx / d * f * d * 0.02; A.vy += dy / d * f * d * 0.02; B.vx -= dx / d * f * d * 0.02; B.vy -= dy / d * f * d * 0.02; }
        for (const n of nodes) { if (n.id === "core") { n.x = n.y = 0; continue; } n.vx *= 0.82; n.vy *= 0.82; n.x += Math.max(-8, Math.min(8, n.vx)); n.y += Math.max(-8, Math.min(8, n.vy)); }
      }
    }
    const t0 = performance.now();
    let touched = false, lastFilter = null;
    function fitView() {                        // масштаб под видимые узлы, пока владелец сам не двигал граф
      const vis = nodes.filter(visible); if (!vis.length) return;
      let x0 = 1e9, y0 = 1e9, x1 = -1e9, y1 = -1e9;
      vis.forEach((n) => { x0 = Math.min(x0, n.x); y0 = Math.min(y0, n.y); x1 = Math.max(x1, n.x); y1 = Math.max(y1, n.y); });
      const b = cv.getBoundingClientRect(), pad = 90;
      const k = Math.max(0.25, Math.min(2.2, Math.min(b.width / Math.max(60, x1 - x0 + pad * 2), b.height / Math.max(60, y1 - y0 + pad * 2))));
      view.k += (k - view.k) * 0.2; view.x += (-(x0 + x1) / 2 * view.k - view.x) * 0.2; view.y += (-(y0 + y1) / 2 * view.k - view.y) * 0.2;
    }
    function draw(now) {
      step();
      if (NS.filter !== lastFilter || NS.q !== draw.q) { lastFilter = NS.filter; draw.q = NS.q; touched = false; draw.fitUntil = now + 1800; }
      if (!touched && (iter < 400 || now < (draw.fitUntil || 0))) fitView();
      const W = cv.width, H = cv.height, dpr = devicePixelRatio;
      ctx.setTransform(1, 0, 0, 1, 0, 0); ctx.clearRect(0, 0, W, H);
      ctx.setTransform(view.k * dpr, 0, 0, view.k * dpr, W / 2 + view.x * dpr, H / 2 + view.y * dpr);
      const GP = P.graph || {}, gs = GP.size || 1, gg = GP.glow ?? 1;
      const pulse = (Math.sin((now - t0) / 380 * (GP.speed ?? 1)) + 1) / 2, anim = document.documentElement.dataset.anim !== "off" && (GP.speed ?? 1) > 0;
      const colOf = (n) => n.err ? CAT.error.c : (GP[`c_${n.cat}`] || (CAT[n.cat] || CAT.plugin).c);
      for (const [a, b] of edges) {
        const A = byId[a], B = byId[b]; if (!visible(A) || !visible(B)) continue;
        const on = active.has(a) && active.has(b);
        if (!on && GP.edges === "active") continue;
        ctx.strokeStyle = on ? `rgba(160,180,255,${0.55 + (anim ? 0.4 * pulse : 0)})` : "rgba(120,140,200,0.12)";
        ctx.lineWidth = on ? 2 / view.k : 1 / view.k;
        ctx.beginPath(); ctx.moveTo(A.x, A.y); ctx.lineTo(B.x, B.y); ctx.stroke();
      }
      for (const n of nodes) {
        if (!visible(n)) continue;
        const on = active.has(n.id), base = (n.id === "core" ? 14 : 4 + Math.min(7, Math.sqrt(n.skills || deg[n.id] || 1))) * gs;
        const col = colOf(n);
        if (on && gg > 0) { ctx.fillStyle = hexA(col, Math.min(0.9, (0.22 + (anim ? 0.2 * pulse : 0)) * gg)); ctx.beginPath(); ctx.arc(n.x, n.y, base * (1.6 + 0.8 * gg), 0, 7); ctx.fill(); }
        ctx.fillStyle = on || NS.filter !== "active" ? col : hexA(col, 0.4);
        ctx.globalAlpha = NS.trace && !on && n.id !== "core" ? 0.45 : 1;
        ctx.beginPath(); ctx.arc(n.x, n.y, base, 0, 7); ctx.fill(); ctx.globalAlpha = 1;
        if (n === NS.sel || n === hover) { ctx.strokeStyle = "#fff"; ctx.lineWidth = 2 / view.k; ctx.beginPath(); ctx.arc(n.x, n.y, base + 3, 0, 7); ctx.stroke(); }
        const lab = GP.labels || "auto";
        if (lab !== "never" && (lab === "always" || on || n.id === "core" || n === hover || view.k > 1.6 || P.mode === "developer" && view.k > 1.1)) {
          ctx.fillStyle = "rgba(235,238,255,.92)"; ctx.font = `${12 / view.k}px Segoe UI`; ctx.fillText(n.label + (n.version ? " " + n.version : ""), n.x + base + 4, n.y + 4);
        }
      }
      raf = document.hidden || !document.body.contains(cv) ? 0 : requestAnimationFrame(draw);
    }
    const toWorld = (e) => { const b = cv.getBoundingClientRect(); return { x: (e.clientX - b.left - b.width / 2 - view.x) / view.k, y: (e.clientY - b.top - b.height / 2 - view.y) / view.k }; };
    const pick = (e) => { const p = toWorld(e); let best = null, bd = 1e9; for (const n of nodes) { if (!visible(n)) continue; const d = (n.x - p.x) ** 2 + (n.y - p.y) ** 2; if (d < bd) { bd = d; best = n; } } return bd < (14 / view.k) ** 2 * 2.5 ? best : null; };
    let dragging = null, moved = false;
    cv.addEventListener("wheel", (e) => { e.preventDefault(); touched = true; const f = e.deltaY < 0 ? 1.12 : 0.89; view.k = Math.max(0.25, Math.min(4, view.k * f)); }, { passive: false });
    cv.addEventListener("pointerdown", (e) => { touched = true; dragging = { x: e.clientX, y: e.clientY, vx: view.x, vy: view.y }; moved = false; cv.setPointerCapture(e.pointerId); });
    cv.addEventListener("pointermove", (e) => { if (dragging) { const dx = e.clientX - dragging.x, dy = e.clientY - dragging.y; if (Math.abs(dx) + Math.abs(dy) > 3) moved = true; view.x = dragging.vx + dx; view.y = dragging.vy + dy; } else { hover = pick(e); cv.style.cursor = hover ? "pointer" : "grab"; } });
    cv.addEventListener("pointerup", (e) => { const was = dragging; dragging = null; if (was && !moved) { NS.sel = pick(e); showNode(NS.sel, byId, edges, active); } });
    addEventListener("resize", fit);
    cancelAnimationFrame(GR); raf = requestAnimationFrame(draw); GR = raf;
  }

  function showNode(n, byId, edges, active) {
    const p = $("#ngPanel"); if (!p) return;
    if (!n) { p.hidden = true; return; }
    const parents = edges.filter(([, b]) => b === n.id).map(([a]) => byId[a]?.label).filter(Boolean);
    const kids = edges.filter(([a]) => a === n.id).map(([, b]) => byId[b]?.label).filter(Boolean);
    const inTrace = NS.trace ? NS.trace.stages.filter((s) => s.component === n.id || (s.detail && s.detail["модуль"] && `plugin:${s.detail["модуль"]}` === n.id)) : [];
    const kv = (k, v) => v || v === 0 ? `<div class="kv"><span>${esc(k)}</span><span>${esc(v)}</span></div>` : "";
    p.innerHTML = `<div class="ng-ph"><b>${esc(n.label)}</b><button class="icon-btn" data-ext="ng-close" aria-label="Закрыть">${I("x", 15)}</button></div>
      ${kv("Тип", (CAT[n.cat] || {}).t || n.cat)}${kv("Идентификатор", n.id)}${kv("Версия", n.version || (n.cat === "library" ? "нет данных" : ""))}${kv("Пакет", n.dist)}
      ${kv("Состояние", n.status || (active.has(n.id) ? "участвовал в выбранной команде" : "в выбранной команде не участвовал"))}${kv("Навыков", n.skills)}${kv("Описание", n.desc)}
      ${n.transient ? `<p class="note">Узел появился из журнала команды: в постоянной карте его нет.</p>` : ""}
      ${parents.length ? `<div class="ng-sub">Связан сверху</div><div class="tags">${parents.slice(0, 12).map((x) => `<span class="tag">${esc(x)}</span>`).join("")}</div>` : ""}
      ${kids.length ? `<div class="ng-sub">Зависимости / дочерние</div><div class="tags">${kids.slice(0, 24).map((x) => `<span class="tag">${esc(x)}</span>`).join("")}${kids.length > 24 ? `<span class="tag">+${kids.length - 24}</span>` : ""}</div>` : ""}
      ${inTrace.length ? `<div class="ng-sub">В выбранной команде</div>${inTrace.map((s) => `<div class="kv"><span>${esc(s.title)}</span><span>${s.ms != null ? s.ms + " мс" : "+" + (s.at || 0).toFixed(2) + " с"} · ${esc(s.status)}</span></div>`).join("")}` : ""}`;
    p.hidden = false;
    $("[data-ext=ng-close]", p).addEventListener("click", () => { p.hidden = true; NS.sel = null; });
  }

  function bindNeural(root) {
    const pq = $("#pkQ", root);
    pq?.addEventListener("input", () => { const q = pq.value.trim().toLowerCase(); $$("[data-pk]", root).forEach((r) => { r.hidden = q && !r.dataset.pk.includes(q) && !r.textContent.toLowerCase().includes(q); }); });
    $$("[data-pkt]", root).forEach((b) => b.addEventListener("click", () => pkg(b, b.dataset.pkt, "test")));
    $$("[data-pku]", root).forEach((b) => b.addEventListener("click", async () => {
      const ok = await askBox(`Обновить ${b.dataset.pku}?`, "Джарвис скачает новую версию через pip (нужен интернет). Обновление может что-то сломать, если новая версия несовместима — тогда её можно откатить той же командой pip с номером старой версии. Новая версия заработает после перезапуска Джарвиса.", "Обновить");
      if (ok) pkg(b, b.dataset.pku, "update");
    }));
    $$("[data-plg]", root).forEach((b) => b.addEventListener("click", async () => {
      const on = b.getAttribute("aria-checked") !== "true";
      try { const d = await api("/api/j5/plugin", "POST", { name: b.dataset.plg, enabled: on }); b.setAttribute("aria-checked", String(on)); toastX(d.message); }
      catch (e) { toastX(e.message, "bad"); }
    }));
    if (!$("#ngCanvas", root)) return;
    $$("[data-nf]", root).forEach((b) => b.addEventListener("click", () => { NS.filter = b.dataset.nf; $$("[data-nf]", root).forEach((x) => { x.classList.toggle("primary", x === b); x.classList.toggle("ghost", x !== b); }); }));
    const q = $("#ngQ", root); q?.addEventListener("input", () => { NS.q = q.value.trim(); });
    $$("[data-tr]", root).forEach((b) => b.addEventListener("click", () => { location.hash = `#neural?trace=${b.dataset.tr}`; }));
    $$("[data-ext=export]", root).forEach((b) => b.addEventListener("click", () => {
      const blob = new Blob([JSON.stringify(NS.trace, null, 2)], { type: "application/json" });
      const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = `jarvis-trace-${NS.trace.id}.json`; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 2000);
    }));
    mountGraph();
  }

  async function pkg(btn, name, action) {
    const old = btn.textContent; btn.disabled = true; btn.textContent = action === "update" ? "Обновляю…" : "Проверяю…";
    try { const d = await api("/api/j5/package", "POST", { name, action }); toastX(d.message, "ok"); }
    catch (e) { toastX(e.message, "bad"); }
    finally { btn.disabled = false; btn.textContent = old; }
  }
  function toastX(text, kind = "info") {
    const el = document.createElement("div"); el.className = `toast ${kind}`; el.textContent = text;
    const box = $("#toasts"); if (box) box.appendChild(el);
    setTimeout(() => { if (el.parentNode) el.parentNode.removeChild(el); }, 6500);
  }
  function askBox(title, text, okLabel) {
    const d = $("#dialog");
    $("#dialogForm").innerHTML = `<h3>${esc(title)}</h3><p class="note">${esc(text)}</p><div class="acts"><button class="btn ghost" value="no">Отмена</button><button class="btn primary" value="yes">${esc(okLabel)}</button></div>`;
    d.showModal();
    return new Promise((res) => d.addEventListener("close", () => res(d.returnValue === "yes"), { once: true }));
  }

  // живые события: новая команда — граф и инспектор показывают её путь
  window.addEventListener("jv-event", (e) => {
    const ev = e.detail || {};
    if (ev.type === "trace.end" && ev.trace) {
      const h = location.hash || "";
      if (h.startsWith("#neural") && !h.includes("trace=")) window.dispatchEvent(new Event("hashchange"));
      if ((h === "" || h.startsWith("#home")) && document.getElementById("w-act")) window.dispatchEvent(new Event("hashchange"));
    }
  });

  /* ---------- iPhone и Siri ---------- */
  const siriSec = () => sec("iPhone и Siri", "mic", `<div data-siri-host class="siri"><div class="sec-b note">Загружаю…</div></div>`,
    { meta: "«Привет, Siri, Джарвис»" });
  async function fillSiri(host) {
    let d;
    try {
      const r = await fetch("/api/j5/siri", { headers: { "X-Jarvis": "1" } });
      d = await r.json();
      if (!r.ok) throw new Error(d.message || `Ошибка ${r.status}`);
    } catch (e) { host.innerHTML = `<div class="sec-b note">Не загрузилось: ${esc(e.message)}</div>`; return; }
    if (!d.ready) {
      host.innerHTML = `<div class="sec-b note">Siri работает через облако Джарвиса (оно же держит бота 24/7). ${!d.cloud ? "Облако ещё не подключено к ноутбуку." : ""}${!d.bot ? " Нет токена бота." : ""}
        Как только в Vercel будут вставлены <b>TELEGRAM_BOT_TOKEN</b> и <b>GROQ_API_KEY</b> и бот переключится на облако, здесь появятся адрес и ключ.</div>`;
      return;
    }
    const row = (label, value, id) => `<div class="kv siri-kv"><span>${label}</span><code id="${id}">${esc(value)}</code><button class="btn sm ghost" data-copy="${id}">Скопировать</button></div>`;
    host.innerHTML = `${row("Адрес", d.url, "siriUrl")}${row("Ключ", d.key, "siriKey")}
      <ol class="siri-steps">
        <li>На iPhone откройте приложение <b>Команды</b> → <b>+</b> → назовите команду <b>Джарвис</b>.</li>
        <li>Добавьте действие <b>Диктовка текста</b> (язык — русский).</li>
        <li>Добавьте <b>Получить содержимое URL</b>: адрес — из строки «Адрес»; нажмите «Показать больше»: метод <b>POST</b>,
          заголовок <b>Authorization</b> = <b>Bearer </b>+ ключ из строки «Ключ», тело запроса <b>JSON</b>: поле <b>text</b> = <i>Продиктованный текст</i>.</li>
        <li>Добавьте <b>Получить значение для</b> «reply» в <i>Содержимое URL</i> (словарь).</li>
        <li>Добавьте <b>Произнести текст</b> — <i>Значение словаря</i>.</li>
        <li>Готово: «<b>Привет, Siri, Джарвис</b>» → скажите команду («открой ютуб на ноутбуке», «что у меня сегодня», «у меня задача: …»).</li>
      </ol>
      <div class="sec-b note">Ноутбук включён — команду выполняет он, Siri произносит ответ. Выключен — на вопросы отвечает облако, а команды для
        компьютера выполнятся, когда он включится. Ключ никому не показывайте: с ним можно управлять Джарвисом.</div>`;
    $$("[data-copy]", host).forEach((b) => b.addEventListener("click", async () => {
      const v = $(`#${b.dataset.copy}`, host).textContent;
      try { await navigator.clipboard.writeText(v); b.textContent = "Скопировано"; } catch { b.textContent = "Выделите и скопируйте"; }
      setTimeout(() => { b.textContent = "Скопировать"; }, 2000);
    }));
  }

  /* ---------- регистрация в app.js ---------- */
  window.JVExt = {
    pages: { neural: { t: "Нейросеть", i: "network", primary: true } },
    views: { neural: () => neuralView(new URLSearchParams((location.hash.split("?")[1]) || "")) },
    layoutHome,
    appearanceHTML: () => `<div data-ap-host>${appearanceHTML()}</div>`,
    siriSec,
    after(page, root) {
      if (page === "neural") bindNeural(root);
      if (page === "home") { bindResize(root); sysTimer(root); }
      $$("[data-ext=edit]", root).forEach((b) => b.addEventListener("click", openEdit));
      $$("[data-ap-host]", root).forEach((h) => bindAppearance(h));
      $$("[data-siri-host]", root).forEach((h) => fillSiri(h));
      $$("[data-quick]", root).forEach((b) => b.addEventListener("click", () => { const i = $("#cmdInput"); if (i) { i.value = b.dataset.quick; i.focus(); } }));
    },
    prefs: () => P,
  };
})();
