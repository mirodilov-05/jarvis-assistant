/* Мини-приложение Джарвиса в Telegram. Каждый запрос несёт подписанные Telegram данные (initData) —
   сервер Джарвиса проверяет подпись и что это владелец бота. Одобрение — только после подтверждения. */
(() => {
  "use strict";
  const tg = window.Telegram && window.Telegram.WebApp;
  const $ = (s) => document.querySelector(s);
  const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
  const LV = { critical: "срочно", high: "важно", normal: "обычное", background: "фон" };
  let data = null;

  if (tg) { tg.ready(); tg.expand(); }
  if (window.JVSphere) JVSphere.mount($("#orb"), true);

  async function api(path, body) {
    const r = await fetch(path, { method: body ? "POST" : "GET", headers: { "Content-Type": "application/json", "X-Init-Data": tg ? tg.initData : "" },
      body: body ? JSON.stringify(body) : undefined });
    let d = null; try { d = await r.json(); } catch { /* пусто */ }
    if (!r.ok) throw new Error((d && d.message) || `Ошибка ${r.status}`);
    return d;
  }
  const alert = (t) => (tg ? tg.showAlert(t) : window.alert(t));
  const confirmBox = (t) => new Promise((ok) => (tg ? tg.showConfirm(t, ok) : ok(window.confirm(t))));
  const haptic = (k) => { try { tg && tg.HapticFeedback.notificationOccurred(k); } catch { /* старый Telegram */ } };
  function state(s, text) { const el = $("#state"); el.dataset.s = s; el.textContent = text; if (window.JVSphere) JVSphere.state(s === "error" ? "error" : s === "thinking" ? "thinking" : "idle"); }
  const empty = (t) => `<li><span class="empty">${t}</span></li>`;
  const hm = (iso) => (iso || "").slice(11, 16);

  function paint() {
    const d = data;
    $("#hello").textContent = d.greeting;
    $("#date").textContent = d.date_text;
    $("#att-n").textContent = d.attention.length || "";
    $("#att").innerHTML = d.attention.length ? d.attention.map((i) => `<li><span class="lv ${esc(i.level)}"></span><div class="m"><div class="t">${esc(i.title)}</div>
      <div class="s">${esc(LV[i.level] || "")}${i.due_text ? " · " + esc(i.due_text) : ""}${i.reason ? " · " + esc(i.reason) : ""}</div></div>
      ${i.kind === "task" && i.ref ? `<button class="btn" data-done="${esc(i.ref)}">Сделано</button>` : ""}</li>`).join("") : empty("Срочного нет.");
    $("#appr-card").hidden = !d.approvals.length;
    $("#appr-n").textContent = d.approvals.length || "";
    $("#appr").innerHTML = d.approvals.map((a) => `<li><div class="m"><div class="t">№${a.n} · ${esc(a.title)}</div><div class="s">${esc(a.kind)}</div></div>
      <div class="acts"><button class="btn" data-show="${a.n}">Посмотреть</button></div></li>`).join("");
    $("#today").innerHTML = d.today.length ? d.today.map((e) => `<li><span class="tm">${e.all_day ? "день" : esc(hm(e.start))}</span><div class="m"><div class="t">${esc(e.title)}</div><div class="s">${esc(e.source)}</div></div></li>`).join("")
      : empty(d.calendar ? "Событий на сегодня нет." : "Календарь не подключён.");
    $("#tasks-n").textContent = d.tasks.length || "";
    $("#tasks").innerHTML = d.tasks.length ? d.tasks.map((t) => `<li><span class="lv ${esc(t.level || "")}"></span><div class="m"><div class="t">${esc(t.text)}</div>${t.due_text ? `<div class="s">${esc(t.due_text)}</div>` : ""}</div>
      <button class="btn" data-done="${esc(t.id)}">Сделано</button></li>`).join("") : empty("Открытых задач нет.");
  }

  async function load() {
    try { data = await api("/api/home"); paint(); state("idle", "на связи"); }
    catch (e) { state("error", e.message); $("#att").innerHTML = empty(esc(e.message)); }
  }

  document.addEventListener("click", async (e) => {
    const b = e.target.closest("button[data-done], button[data-show], button[data-appr]");
    if (!b) return;
    b.disabled = true;
    try {
      if (b.dataset.done) { await api("/api/task", { id: b.dataset.done }); haptic("success"); await load(); }
      else if (b.dataset.show) {
        const n = +b.dataset.show, r = await api("/api/approval", { n, action: "show" });
        const li = b.closest("li");
        li.classList.add("open");
        li.querySelector(".m").insertAdjacentHTML("beforeend", `<div class="s reply" style="margin-top:6px">${esc(r.message)}</div>`);
        b.parentElement.innerHTML = `<button class="btn primary" data-appr="approve:${n}">Одобрить</button><button class="btn danger" data-appr="reject:${n}">Отклонить</button>`;
      } else if (b.dataset.appr) {
        const [action, n] = b.dataset.appr.split(":");
        if (action === "approve" && !(await confirmBox(`Одобрить №${n}? Джарвис выполнит ровно это действие.`))) { b.disabled = false; return; }
        const r = await api("/api/approval", { n: +n, action });
        haptic(r.ok ? "success" : "error"); alert(r.message); await load();
      }
    } catch (err) { haptic("error"); alert(err.message); }
    finally { b.disabled = false; }
  });

  $("#cmd").addEventListener("submit", async (e) => {
    e.preventDefault();
    const inp = $("#text"), text = inp.value.trim();
    if (!text) return;
    inp.value = ""; $("#send").disabled = true; state("thinking", "думаю…");
    try {
      const r = await api("/api/command", { text });
      showReply(r.reply); if (tab === "pc") setTimeout(refreshPc, 1200);
      if (window.JVSphere) JVSphere.flash("done");
      haptic("success"); state("idle", "готово"); load();
    } catch (err) { if (window.JVSphere) JVSphere.flash("error"); haptic("error"); state("error", err.message); }
    finally { $("#send").disabled = false; }
  });

  // ---------- «Ноутбук»: экран, состояние, кнопки ----------
  let tab = "main", shotBusy = false, shotUrl = "", quickLoaded = false;
  function showReply(text) {
    const card = document.querySelector(`#${tab} .reply-card`);
    card.hidden = false; card.querySelector(".reply").textContent = text;
  }
  async function refreshShot() {
    if (shotBusy) return;
    shotBusy = true;
    try {
      const r = await fetch("/api/screen", { headers: { "X-Init-Data": tg ? tg.initData : "" } });
      if (!r.ok) { let m = `Ошибка ${r.status}`; try { m = (await r.json()).message || m; } catch { /* не JSON */ } throw new Error(m); }
      const url = URL.createObjectURL(await r.blob());
      $("#shot").src = url; if (shotUrl) URL.revokeObjectURL(shotUrl); shotUrl = url;
      $("#screen").classList.add("has"); $("#shot-msg").textContent = "";
      $("#shot-at").textContent = new Date().toLocaleTimeString("ru-RU");
    } catch (e) { $("#screen").classList.remove("has"); $("#shot-msg").textContent = e.message; }
    finally { shotBusy = false; }
  }
  async function refreshState() {
    try {
      const p = await api("/api/pc"), bits = [];
      if (p.battery != null) bits.push(`🔋 ${p.battery}%${p.plugged ? " ⚡" : ""}`);
      if (p.cpu != null) bits.push(`ЦП ${p.cpu}%`);
      if (p.ram != null) bits.push(`память ${p.ram}%`);
      if (p.game) bits.push("🎮 игра");
      if (p.asleep) bits.push("🌙 Джарвис спит");
      $("#pcstate").innerHTML = `${esc(bits.join(" · "))}${p.window ? `<div class="s">Впереди: ${esc(p.window)}</div>` : ""}`;
    } catch (e) { $("#pcstate").textContent = e.message; }
  }
  function refreshPc() { refreshShot(); refreshState(); }
  async function loadQuick() {
    try {
      const q = await api("/api/quick");
      $("#quick").innerHTML = q.groups.map((g) => `<section class="card"><h2>${esc(g.group)}</h2><div class="grid">${g.items.map((i) =>
        `<button class="qb" type="button" data-cmd="${esc(i.cmd)}"${i.confirm ? ` data-confirm="1"` : ""}><span class="qi">${esc(i.i)}</span><span>${esc(i.t)}</span></button>`).join("")}</div></section>`).join("");
      $("#freq-card").hidden = !q.frequent.length;
      $("#freq").innerHTML = q.frequent.map((t) => `<button class="chip" type="button" data-cmd="${esc(t)}">${esc(t)}</button>`).join("");
      quickLoaded = true;
    } catch (e) { $("#quick").innerHTML = `<section class="card"><span class="empty">${esc(e.message)}</span></section>`; }
  }
  function openTab(name) {
    tab = name;
    document.querySelectorAll(".tabs button").forEach((b) => { const on = b.dataset.tab === name; b.classList.toggle("on", on); b.setAttribute("aria-selected", on); });
    $("#main").hidden = name !== "main"; $("#pc").hidden = name !== "pc"; $("#files").hidden = name !== "files";
    if (name === "pc") { refreshPc(); if (!quickLoaded) loadQuick(); }
    if (name === "files" && !filesLoaded) openDir("");
  }
  document.querySelector(".tabs").addEventListener("click", (e) => { const b = e.target.closest("button[data-tab]"); if (b) openTab(b.dataset.tab); });
  $("#shot-refresh").addEventListener("click", refreshPc);
  // ---------- управление мышью и клавиатурой ----------
  let mode = "click", lastPt = { x: 0.5, y: 0.5 }, filesLoaded = false, curDir = "";
  const screenEl = $("#screen");
  function setFull(on) { screenEl.classList.toggle("full", on); if (on && tg && tg.requestFullscreen) { try { tg.requestFullscreen(); } catch { /* старый Telegram */ } } }
  $("#shot-full").addEventListener("click", () => { if (screenEl.classList.contains("has")) setFull(true); });
  $("#shot-close").addEventListener("click", (e) => { e.stopPropagation(); setFull(false); });
  function pointOf(e) {                       // точка нажатия -> доля ширины/высоты экрана ноутбука (с учётом полей картинки)
    const img = $("#shot"), r = img.getBoundingClientRect(), nw = img.naturalWidth, nh = img.naturalHeight;
    if (!nw || !nh) return null;
    const k = Math.min(r.width / nw, r.height / nh), w = nw * k, h = nh * k, ox = r.left + (r.width - w) / 2, oy = r.top + (r.height - h) / 2;
    const x = (e.clientX - ox) / w, y = (e.clientY - oy) / h;
    return x < 0 || x > 1 || y < 0 || y > 1 ? null : { x, y, px: e.clientX - screenEl.getBoundingClientRect().left, py: e.clientY - screenEl.getBoundingClientRect().top };
  }
  async function control(body, quiet) {
    try { await api("/api/control", body); haptic("success"); }
    catch (err) { haptic("error"); if (!quiet) showReply(err.message); }
    setTimeout(refreshShot, 450);
  }
  screenEl.addEventListener("click", (e) => {
    if (e.target.closest(".shot-close") || !screenEl.classList.contains("has")) return;
    if (!$("#ctl-on").checked) { setFull(!screenEl.classList.contains("full")); return; }
    const p = pointOf(e);
    if (!p) return;
    lastPt = { x: p.x, y: p.y };
    const dot = $("#tapdot"); dot.style.left = p.px + "px"; dot.style.top = p.py + "px"; dot.classList.remove("go"); void dot.offsetWidth; dot.classList.add("go");
    control({ action: mode, x: p.x, y: p.y });
  });
  $("#ctl-mode").addEventListener("click", (e) => {
    const b = e.target.closest("button[data-mode]"); if (!b) return;
    mode = b.dataset.mode; document.querySelectorAll("#ctl-mode button").forEach((x) => x.classList.toggle("on", x === b));
  });
  document.querySelectorAll("[data-scroll]").forEach((b) => b.addEventListener("click", () => control({ action: "scroll", x: lastPt.x, y: lastPt.y, dy: +b.dataset.scroll })));
  $("#keys").addEventListener("click", async (e) => {
    const b = e.target.closest("button[data-key]"); if (!b) return;
    if (b.dataset.confirm && !(await confirmBox(`Нажать ${b.textContent} на ноутбуке? Закроется окно впереди.`))) return;
    control({ action: "key", key: b.dataset.key });
  });
  $("#typer").addEventListener("submit", (e) => {
    e.preventDefault();
    const t = $("#type-text").value; if (!t) return;
    $("#type-text").value = "";
    control({ action: "type", text: t, enter: $("#type-enter").checked });
  });

  // ---------- файлы ноутбука ----------
  const size = (n) => n < 1024 ? `${n} Б` : n < 1048576 ? `${(n / 1024).toFixed(0)} КБ` : n < 1073741824 ? `${(n / 1048576).toFixed(1)} МБ` : `${(n / 1073741824).toFixed(1)} ГБ`;
  let parentDir = "";
  async function openDir(path) {
    $("#f-list").innerHTML = empty("загружаю…");
    try {
      const d = await api("/api/files" + (path ? "?path=" + encodeURIComponent(path) : ""));
      filesLoaded = true; curDir = d.path; parentDir = d.parent;
      $("#f-path").textContent = d.path || "Ноутбук";
      $("#f-up").disabled = !d.path;
      $("#f-note").textContent = d.path ? "" : "Без папки — в Загрузки\\Jarvis";
      const rows = d.roots ? d.roots.map((r) => `<li class="f" data-dir="${esc(r.path)}"><span class="fi">${r.name.startsWith("Диск") ? "💽" : "📁"}</span><div class="m"><div class="t">${esc(r.name)}</div><div class="s">${esc(r.path)}</div></div></li>`)
        : d.items.map((i) => i.dir ? `<li class="f" data-dir="${esc(i.path)}"><span class="fi">📁</span><div class="m"><div class="t">${esc(i.name)}</div></div></li>`
          : `<li class="f" data-file="${esc(i.path)}"><span class="fi">📄</span><div class="m"><div class="t">${esc(i.name)}</div><div class="s">${size(i.size)} · ${new Date(i.mtime * 1000).toLocaleDateString("ru-RU")}</div></div></li>`);
      $("#f-list").innerHTML = rows.length ? rows.join("") + (d.more ? empty(`и ещё ${d.more}…`) : "") : empty("Папка пустая.");
    } catch (err) { $("#f-list").innerHTML = empty(esc(err.message)); }
  }
  $("#f-up").addEventListener("click", () => openDir(parentDir));
  $("#f-list").addEventListener("click", async (e) => {
    const act = e.target.closest("button[data-fact]");
    if (act) {
      act.disabled = true;
      try { const r = await api("/api/file", { path: act.dataset.path, action: act.dataset.fact }); haptic("success"); showReply(r.message); }
      catch (err) { haptic("error"); showReply(err.message); }
      finally { act.disabled = false; }
      return;
    }
    const li = e.target.closest("li.f"); if (!li) return;
    if (li.dataset.dir) { openDir(li.dataset.dir); window.scrollTo(0, 0); return; }
    if (li.querySelector(".acts")) { li.querySelector(".acts").remove(); li.classList.remove("open"); return; }
    li.classList.add("open");
    li.insertAdjacentHTML("beforeend", `<div class="acts"><button class="btn" data-fact="send" data-path="${esc(li.dataset.file)}">✈ Прислать в Telegram</button>
      <button class="btn" data-fact="open" data-path="${esc(li.dataset.file)}">Открыть на ноутбуке</button></div>`);
  });
  $("#f-upload").addEventListener("change", async () => {
    const f = $("#f-upload").files[0]; if (!f) return;
    $("#f-note").textContent = `загружаю ${f.name}…`;
    const fd = new FormData(); fd.append("folder", curDir); fd.append("file", f, f.name);
    try {
      const r = await fetch("/api/upload", { method: "POST", headers: { "X-Init-Data": tg ? tg.initData : "" }, body: fd });
      const d = await r.json(); if (!r.ok) throw new Error(d.message || `Ошибка ${r.status}`);
      haptic("success"); showReply(d.message); $("#f-note").textContent = ""; if (curDir) openDir(curDir);
    } catch (err) { haptic("error"); $("#f-note").textContent = err.message; }
    finally { $("#f-upload").value = ""; }
  });
  document.addEventListener("click", async (e) => {
    const b = e.target.closest("button[data-cmd]");
    if (!b) return;
    const cmd = b.dataset.cmd;
    if (b.dataset.confirm && !(await confirmBox(`Выполнить на ноутбуке: «${cmd}»?`))) return;
    b.disabled = true; state("thinking", "выполняю…");
    try {
      const r = await api("/api/command", { text: cmd });
      showReply(r.reply); haptic("success"); state("idle", "готово");
      setTimeout(refreshPc, 1200);
    } catch (err) { haptic("error"); state("error", err.message); showReply(err.message); }
    finally { b.disabled = false; }
  });

  load();
  setInterval(() => { if (!document.hidden) load(); }, 60000);
  setInterval(() => { if (tab === "pc" && !document.hidden && ($("#shot-live").checked || $("#ctl-on").checked)) refreshShot(); }, 2000);
  setInterval(() => { if (tab === "pc" && !document.hidden) refreshState(); }, 15000);
})();
