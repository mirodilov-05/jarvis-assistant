/* Jarvis window v4: the working tabs. Each tab draws itself from the server's data and redraws on live events. */
(function () {
  "use strict";
  const { $, $$, esc, num, gb, hm, api, toast, ask, busy, svg, card, empty, meter, sw, seg, set, subtabs, range, bindRange, tab, go, S, sendText, pollSlow, pollGroq, md } = window.JV;
  const hud = (kind, body = {}) => api("/api/hud/action", "POST", { kind, ...body });
  const say = async (text) => { try { const r = await api("/api/command", "POST", { text, speak: false }); toast(r.reply || "Готово"); return r; } catch (e) { toast(e.message); } };
  const WX = { sun: "☀️", cloud: "☁️", fog: "🌫️", rain: "🌧️", snow: "❄️", storm: "⛈️" };
  window.JV.WX = WX;
  const dt = (iso) => (iso ? new Date(iso).toLocaleString("ru-RU", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "");

  /* ====================================================================== GROQ */
  const G = { sub: "chat", msgs: [], model: "", search: false, code: false, speakAns: false, busy: false, look: "" };
  const ROLE_NAMES = { main: "Основная", backup: "Запасная", vision: "Зрение", stt: "Речь", search: "Поиск" };
  function groqChat(el) {
    const q = S.groq || {}, chats = (q.models || []).filter((m) => m.kind === "chat");
    if (!G.model) G.model = q.roles?.main || "";
    const tools = chats.find((m) => m.id === G.model)?.search;
    el.insertAdjacentHTML("beforeend", `<div class="grid g-side">
      <section class="card"><div class="chat" style="height:calc(100dvh - 64px - 160px)">
        <div class="msgs" id="gMsgs">${G.msgs.length ? G.msgs.map((m) => `<div class="msg ${m.role === "user" ? "me" : ""}">${md(m.content)}${m.meta ? `<div class="meta">${m.meta}</div>` : ""}</div>`).join("") : empty("Спросите что угодно", "Модель отвечает напрямую через Groq. С «поиском» она сама сходит в интернет.")}${G.busy ? `<div class="msg"><span class="typing"><i></i><i></i><i></i></span></div>` : ""}</div>
        <form class="composer" id="gForm"><div class="line"><textarea id="gIn" rows="1" placeholder="Вопрос для ${esc(chats.find((m) => m.id === G.model)?.title || "Groq")}…" aria-label="Вопрос"></textarea><button class="btn pri" type="submit" ${G.busy ? "disabled" : ""}>${svg("send")}Спросить</button></div>
          <div class="chips"><button type="button" class="chip ${G.search ? "on" : ""}" data-gt="search" title="Модель ищет в интернете (GPT-OSS)">${svg("globe")}Поиск в интернете</button>
          <button type="button" class="chip ${G.code ? "on" : ""}" data-gt="code" title="Модель пишет и запускает код (GPT-OSS)">${svg("code")}Выполнять код</button>
          <button type="button" class="chip ${G.speakAns ? "on" : ""}" data-gt="speakAns">${svg("volume")}Озвучить ответ</button>
          <button type="button" class="chip" data-gclear="1">${svg("trash")}Очистить</button></div>
          ${(G.search || G.code) && !tools ? `<p class="note">Поиск и код умеют модели GPT-OSS — вопрос уйдёт в ${esc(q.roles?.search || "GPT-OSS 120B")}.</p>` : ""}
        </form></div></section>
      <div class="grid">
        ${card("Модель", "brain", `<select id="gModel" aria-label="Модель">${chats.map((m) => `<option value="${esc(m.id)}" ${m.id === G.model ? "selected" : ""}>${esc(m.title)}</option>`).join("")}</select>
          <p class="note" style="margin-top:8px">${esc(chats.find((m) => m.id === G.model)?.desc || "")}</p>`)}
        ${limitsCard(q)}
        ${card("Примеры", "star", `<div class="chips">${["Какие новости в мире сегодня?", "Сравни iPhone 17 и Galaxy S26", "Посчитай кодом 30 факториал", "Напиши план диплома на 5 глав", "Переведи на английский: «Я сделал голосового ассистента»"].map((x) => `<button class="chip" data-gex="${esc(x)}">${esc(x)}</button>`).join("")}</div>`)}
      </div></div>`);
    const box = $("#gMsgs"); box.scrollTop = box.scrollHeight;
    const inp = $("#gIn");
    inp.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); $("#gForm").requestSubmit(); } });
    $("#gForm").onsubmit = async (e) => { e.preventDefault(); const v = inp.value.trim(); if (!v || G.busy) return; inp.value = ""; await groqAsk(v, el); };
    $("#gModel").onchange = (e) => { G.model = e.target.value; redraw(el); };
  }
  async function groqAsk(text, el) {
    G.msgs.push({ role: "user", content: text }); G.busy = true; redraw(el);
    try {
      const r = await api("/api/groq/chat", "POST", { model: G.model, search: G.search, code: G.code, speak: G.speakAns,
        messages: G.msgs.map(({ role, content }) => ({ role, content })) });
      const used = (r.tools || []).map((t) => /search|browser/.test(t.type) ? "поиск" : /code|python|function/.test(t.type) ? "код" : t.type);
      G.msgs.push({ role: "assistant", content: r.text || "(пусто)", meta: `<span>${esc(r.model)}</span><span>${num(r.ms / 1000, 1)} с</span>${[...new Set(used)].map((u) => `<span class="tag a">${esc(u)}</span>`).join("")}` });
      if (S.groq) S.groq.limits = r.limits || S.groq.limits;
    } catch (e) { G.msgs.push({ role: "assistant", content: "Ошибка: " + e.message }); }
    G.busy = false; redraw(el);
  }
  function limitsCard(q) {
    const l = q.limits || {}, rr = +l["remaining-requests"], lr = +l["limit-requests"], rt = +l["remaining-tokens"], lt = +l["limit-tokens"];
    return card("Лимиты в минуту", "bolt", lr ? `<div class="limit">${meter("запросов осталось", (rr / lr) * 100, `${num(rr)} из ${num(lr)} · сброс через ${esc(l["reset-requests"] || "")}`, true)}</div><div style="height:10px"></div>
      <div class="limit">${meter("токенов осталось", (rt / lt) * 100, `${num(rt)} из ${num(lt)} · сброс через ${esc(l["reset-tokens"] || "")}`, true)}</div>
      <p class="note" style="margin-top:10px">Бесплатно. Когда лимит одной модели кончается, Джарвис сам переходит на следующую.</p>` : `<p class="note">Появятся после первого ответа Groq.</p>`);
  }
  function groqModels(el) {
    const q = S.groq || {}, roles = q.roles || {};
    const kinds = [["chat", "Языковые модели"], ["stt", "Распознавание речи"], ["tts", "Озвучка"], ["guard", "Защита"]];
    const can = (m) => m.kind === "chat" && !m.id.startsWith("allam") ? ["main", "backup", "search", "vision"].filter((r) => (r !== "vision" || m.vision) && (r !== "search" || m.search)) : m.kind === "stt" ? ["stt"] : [];
    el.insertAdjacentHTML("beforeend", kinds.map(([k, n]) => {
      const list = (q.models || []).filter((m) => m.kind === k); if (!list.length) return "";
      return `<div class="section-t">${esc(n)}</div><div class="grid g3">${list.map((m) => `<div class="model"><div class="line"><b>${esc(m.title)}</b>${Object.entries(roles).filter(([, v]) => v === m.id).map(([r]) => `<span class="tag a">${ROLE_NAMES[r]}</span>`).join("")}</div>
        <span class="muted small">${esc(m.desc || m.id)}</span><span class="faint small mono">${esc(m.id)}${m.ctx >= 1000 ? ` · ${num(m.ctx / 1000)}K контекста` : ""}</span>
        ${can(m).length ? `<div class="roles">${can(m).map((r) => `<button class="btn sm ${roles[r] === m.id ? "pri" : ""}" data-role="${r}" data-model="${esc(m.id)}">${ROLE_NAMES[r]}</button>`).join("")}</div>` : ""}
        ${k === "tts" ? `<div class="roles"><button class="btn sm" data-tts="1">${svg("play")}Послушать</button></div>` : ""}</div>`).join("")}</div>`;
    }).join("") + `<p class="note" style="margin-top:16px">Основная — отвечает Джарвису. Запасная — когда у основной кончился лимит. Поиск — для «узнай в интернете». Зрение — для «что на экране». Речь — распознаёт ваш голос.</p>`);
  }
  function groqLook(el) {
    el.insertAdjacentHTML("beforeend", `<div class="grid g-side">${card("Что на экране", "eye", `<p class="note">Groq посмотрит на экран (окно Джарвиса на это время не мешает) и ответит. Бесплатно, около 6 секунд.</p>
      <form class="line" id="lkForm"><input id="lkQ" type="text" placeholder="Например: что за ошибка? переведи текст. что это за игра?" aria-label="Вопрос про экран"><button class="btn pri" type="submit">${svg("eye")}Посмотреть</button></form>
      <div style="margin-top:14px" id="lkOut">${G.look ? `<div class="msg">${md(G.look)}</div>` : ""}</div>`)}
      ${card("Своя картинка", "image", `<p class="note">Вставьте картинку сюда (Ctrl+V) или выберите файл — и спросите про неё.</p>
      <input type="file" id="lkFile" accept="image/*" aria-label="Картинка"><div style="margin-top:10px" id="lkPrev"></div>`)}</div>`);
    $("#lkForm").onsubmit = async (e) => {
      e.preventDefault(); const btn = e.submitter;
      await busy(btn, async () => {
        const body = { question: $("#lkQ").value.trim() };
        if (G.img) body.image = G.img;
        const r = await api("/api/groq/look", "POST", body); G.look = r.text; $("#lkOut").innerHTML = `<div class="msg">${md(r.text)}</div>`;
      });
    };
    $("#lkFile").onchange = async (e) => { const f = e.target.files[0]; if (!f) return; G.img = await JV.pngOf(f); $("#lkPrev").innerHTML = `<img src="${G.img}" alt="картинка" style="max-width:100%;border-radius:10px"><button class="btn sm ghost" id="lkDrop">Убрать</button>`; $("#lkDrop").onclick = () => { G.img = null; $("#lkPrev").innerHTML = ""; }; };
  }
  function groqVoice(el) {
    const q = S.groq || {};
    el.insertAdjacentHTML("beforeend", `<div class="grid g2">${card("Распознавание речи", "mic", `${set("Через Groq", "Whisper в облаке: точнее и быстрее, чем на ноутбуке", `<span class="tag ${q.stt_on ? "ok" : ""}">${q.stt_on ? "включено" : "выключено"}</span>`)}
      ${set("Модель", "", `<select id="sttModel" aria-label="Модель речи">${(q.models || []).filter((m) => m.kind === "stt").map((m) => `<option value="${esc(m.id)}" ${q.roles?.stt === m.id ? "selected" : ""}>${esc(m.title)}</option>`).join("")}</select>`)}
      <p class="note">Последнее распознавание: ${q.stats?.stt_ms ? `${num(q.stats.stt_ms)} мс` : "ещё не было"}.</p>`)}
      ${card("Живой английский голос", "volume", `<p class="note">Orpheus от Groq. Один раз примите условия голоса в консоли Groq, затем нажмите «Послушать».</p>
      <textarea id="ttsText" rows="2">Hello! I am Jarvis, your voice assistant.</textarea><div class="line" style="margin-top:8px"><select id="ttsVoice">${["troy", "hannah", "austin", "autumn", "diana", "daniel"].map((v) => `<option>${v}</option>`).join("")}</select><button class="btn pri" data-tts="1">${svg("play")}Послушать</button></div>
      <p class="small" style="margin-top:8px"><a href="${esc(q.tts_terms || "https://console.groq.com/playground")}" target="_blank" rel="noopener">Принять условия в консоли Groq</a></p>`)}</div>`);
    $("#sttModel").onchange = async (e) => { await api("/api/groq/use", "POST", { role: "stt", model: e.target.value }); toast("Модель речи сохранена"); pollGroq(); };
  }
  async function playTts(el) {
    const text = ($("#ttsText", el) || {}).value || "Hello, I am Jarvis.", voice = ($("#ttsVoice", el) || {}).value || "troy";
    try { const blob = await api("/api/groq/speak", "POST", { text, voice }); new Audio(URL.createObjectURL(blob)).play(); }
    catch (e) { toast(e.data?.terms ? "Сначала примите условия голоса в консоли Groq (ссылка ниже)" : e.message); }
  }
  function redraw(el) { el.innerHTML = ""; renderGroq(el); }
  async function renderGroq(el) {
    if (!S.groq) await pollGroq();
    const q = S.groq || {};
    if (!q.has_key) {
      el.innerHTML = card("Нужен бесплатный ключ Groq", "key", `<p class="note">Groq — это самый быстрый бесплатный облачный ИИ: распознаёт речь, отвечает, ищет в интернете, выполняет код и видит экран.</p>
        <ol class="muted" style="line-height:1.9;margin:0 0 14px 18px;padding:0"><li>Откройте <a href="https://console.groq.com/keys" target="_blank" rel="noopener">console.groq.com/keys</a> и войдите</li><li>Нажмите «Create API Key» и скопируйте ключ</li><li>Вставьте его сюда</li></ol>
        <form class="line" id="gKey"><input type="password" id="gKeyIn" placeholder="gsk_…" aria-label="Ключ Groq"><button class="btn pri">Сохранить</button></form>`);
      $("#gKey").onsubmit = async (e) => { e.preventDefault(); await busy(e.submitter, async () => { const r = await api("/api/keys", "POST", { name: "groq", value: $("#gKeyIn").value.trim() }); toast(r.message); await pollGroq(); redraw(el); }); };
      return;
    }
    subtabs(el, [["chat", "Чат с моделью"], ["look", "Зрение"], ["models", `Модели · ${(q.models || []).length}`], ["voice", "Речь и голос"]], G.sub, (k) => { G.sub = k; redraw(el); });
    if (q.error) el.insertAdjacentHTML("beforeend", `<div class="card" style="margin-bottom:14px;border-color:rgba(255,92,116,.4)"><b>Groq не ответил:</b> <span class="muted">${esc(q.error)}</span></div>`);
    ({ chat: groqChat, look: groqLook, models: groqModels, voice: groqVoice })[G.sub](el);
    el.onclick = async (e) => {
      const t = e.target.closest("[data-gt]"); if (t) { G[t.dataset.gt] = !G[t.dataset.gt]; return redraw(el); }
      if (e.target.closest("[data-gclear]")) { G.msgs = []; return redraw(el); }
      const ex = e.target.closest("[data-gex]"); if (ex) { if (/код/i.test(ex.dataset.gex)) G.code = true; if (/новост|сравни/i.test(ex.dataset.gex)) G.search = true; return groqAsk(ex.dataset.gex, el); }
      const r = e.target.closest("[data-role]"); if (r) { await api("/api/groq/use", "POST", { role: r.dataset.role, model: r.dataset.model }); toast(`${ROLE_NAMES[r.dataset.role]}: ${r.dataset.model}`); await pollGroq(); return redraw(el); }
      if (e.target.closest("[data-tts]")) return playTts(el);
    };
  }
  tab({ id: "groq", title: "Groq", sub: "Бесплатный облачный ИИ на максимуме: модели, поиск, код, зрение, речь", icon: "bolt", render: renderGroq });

  /* ====================================================================== TASKS, NOTES, GOALS, CALENDAR */
  const T = { sub: "tasks" };
  async function renderTasks(el) {
    subtabs(el, [["tasks", "Дела"], ["notes", "Заметки"], ["goals", "Цели и привычки"], ["cal", "Календарь"], ["rem", "Напоминания"]], T.sub, (k) => { T.sub = k; el.innerHTML = ""; renderTasks(el); });
    const box = document.createElement("div"); el.appendChild(box);
    if (T.sub === "tasks") {
      const all = S.state?.tasks || [], open = all.filter((t) => !t.done), done = all.filter((t) => t.done).slice(-8).reverse();
      box.innerHTML = `<div class="grid g-side">${card(`Открытые дела · ${open.length}`, "check", open.length ? `<div class="rows">${open.map((t) => `<div class="row"><button class="check" data-done="${esc(t.id)}" aria-label="Готово">${svg("check")}</button><div class="grow"><span class="t">${esc(t.text)}</span>${t.due ? `<span class="s">${esc(dt(t.due))}</span>` : ""}</div><button class="btn sm icon ghost" data-del="${esc(t.id)}" aria-label="Удалить">${svg("trash")}</button></div>`).join("")}</div>` : empty("Дел нет", "Добавьте справа или скажите «добавь дело …»"))}
        <div class="grid">${card("Новое дело", "plus", `<form id="tForm"><div class="field"><input id="tText" type="text" maxlength="200" placeholder="Что сделать" aria-label="Дело" required></div><div class="field"><label class="lbl" for="tDue">Срок (необязательно)</label><input id="tDue" type="datetime-local"></div><button class="btn pri">${svg("plus")}Добавить</button></form>`)}
        ${card("Сделано недавно", "star", done.length ? `<div class="rows">${done.map((t) => `<div class="row"><span class="check on">${svg("check")}</span><span class="grow ell muted">${esc(t.text)}</span></div>`).join("")}</div>` : empty("Пока ничего"))}</div></div>`;
      $("#tForm").onsubmit = async (e) => { e.preventDefault(); const due = $("#tDue").value; await api("/api/tasks", "POST", { text: $("#tText").value.trim(), due: due ? due + ":00" : null }).catch((er) => toast(er.message)); toast("Дело добавлено"); await pollSlow(); el.innerHTML = ""; renderTasks(el); };
    }
    if (T.sub === "notes") {
      let items = []; try { items = (await api("/api/notes/list")).items || []; } catch { /* no notes plugin */ }
      box.innerHTML = `<div class="grid g-side">${card(`Заметки · ${items.length}`, "note", items.length ? `<div class="rows">${items.map((n) => `<div class="row"><div class="grow"><span class="t">${esc(n.text || "Фото")}</span><span class="s">${esc(n.time)}</span></div>${(n.photos || []).map((f) => `<a href="/api/notes/img/${encodeURIComponent(f)}" target="_blank" rel="noopener"><img class="note-img" src="/api/notes/img/${encodeURIComponent(f)}" alt="фото" loading="lazy"></a>`).join("")}<button class="btn sm icon ghost" data-ndel="${n.i}" aria-label="Удалить">${svg("trash")}</button></div>`).join("")}</div>` : empty("Заметок нет", "Скажите «запиши заметку …»"))}
        ${card("Новая заметка", "plus", `<form id="nForm" data-note-box="1"><div class="field"><input id="nText" type="text" maxlength="500" placeholder="Текст. Ctrl+V — вставить фото" aria-label="Заметка"></div><button class="btn pri">${svg("plus")}Сохранить</button></form>
          <p class="note" style="margin-top:12px">Голосом: «сохрани скриншот в заметки», «сохрани картинку из буфера в заметки».</p>`)}</div>`;
      $("#nForm").onsubmit = async (e) => {
        e.preventDefault(); const text = $("#nText").value.trim();
        if (S.notePhoto) { await api("/api/notes/photo", "POST", { text, image: S.notePhoto }).catch((er) => toast(er.message)); S.notePhoto = null; }
        else if (text) await api("/api/notes", "POST", { text }).catch((er) => toast(er.message)); else return;
        toast("Заметка сохранена"); el.innerHTML = ""; renderTasks(el);
      };
    }
    if (T.sub === "goals") {
      let g = {}; try { g = await api("/api/goals"); } catch { /* none */ }
      const ymd = new Date().toISOString().slice(0, 10);
      box.innerHTML = `<div class="grid g-side">${card("Цели", "star", (g.goals || []).length ? `<div class="rows">${g.goals.map((x) => { const n = Number((x.log || {})[ymd] || 0), per = x.per_day || 1; return `<div class="row"><button class="btn sm" data-tick="${esc(x.id)}">+1</button><div class="grow"><span class="t">${esc(x.title)}</span><div class="bar" style="margin-top:6px"><i style="width:${Math.min(100, (n / per) * 100)}%"></i></div></div><span class="tag">${n}/${per}</span><button class="btn sm icon ghost" data-gdel="${esc(x.id)}" aria-label="Удалить">${svg("trash")}</button></div>`; }).join("")}</div>` : empty("Целей нет", "Например: «20 страниц в день»"))}
        <div class="grid">${card("Новая цель", "plus", `<form id="gForm"><div class="field"><input id="gTitle" type="text" maxlength="120" placeholder="Например: читать" required aria-label="Цель"></div><div class="field"><label class="lbl" for="gPer">Шагов в день</label><input id="gPer" type="number" min="1" max="100" value="1"></div><button class="btn pri">Добавить</button></form>`)}
        ${card("Повторяющиеся напоминания и лимиты", "bolt", [...(g.repeats || []).map((r) => `<div class="kv"><span>${esc(r.text || r.title)}</span><b>${esc(r.every ? `каждые ${r.every} мин` : r.at || "")}</b></div>`), ...(g.limits || []).map((l) => `<div class="kv"><span>${esc(l.app || l.name)}</span><b>${num(l.minutes)} мин/день</b></div>`)].join("") || empty("Нет", "Голосом: «напоминай пить воду каждый час», «ограничь ютуб 60 минут в день»"))}</div></div>`;
      $("#gForm").onsubmit = async (e) => { e.preventDefault(); await hud("goal_add", { title: $("#gTitle").value.trim(), per_day: Number($("#gPer").value) || 1 }).catch((er) => toast(er.message)); el.innerHTML = ""; renderTasks(el); };
    }
    if (T.sub === "cal") {
      let c = {}; try { c = await api("/api/calendar?days=7"); } catch { /* not connected */ }
      box.innerHTML = card(`События на неделю · ${c.count || 0}`, "cal", (c.events || []).length ? `<div class="rows">${c.events.map((ev) => `<div class="row">${svg("cal")}<div class="grow"><span class="t">${esc(ev.title)}</span><span class="s">${esc(ev.all_day ? new Date(ev.start).toLocaleDateString("ru-RU", { weekday: "long", day: "numeric", month: "long" }) : dt(ev.start))}</span></div></div>`).join("")}</div>`
        : empty("Событий нет", "Подключите календарь во вкладке «Связь»"));
    }
    if (T.sub === "rem") {
      const r = S.state?.reminders || [];
      box.innerHTML = card(`Напоминания и таймеры · ${r.length}`, "bolt", r.length ? `<div class="rows">${r.map((x, i) => `<div class="row">${svg("bolt")}<div class="grow"><span class="t">${esc(x.text)}</span><span class="s">${esc(dt(x.at))}</span></div><button class="btn sm icon ghost" data-rdel="${i}" aria-label="Удалить">${svg("trash")}</button></div>`).join("")}</div>` : empty("Напоминаний нет", "Скажите «напомни через 20 минут …»"));
    }
    el.onclick = async (e) => {
      const b = e.target.closest("[data-done],[data-del],[data-ndel],[data-tick],[data-gdel],[data-rdel]"); if (!b) return;
      if (b.dataset.done) await api(`/api/tasks/${b.dataset.done}`, "PATCH", { done: true });
      if (b.dataset.del && await ask({ title: "Удалить дело?", yes: "Удалить", danger: true })) await api(`/api/tasks/${b.dataset.del}`, "DELETE");
      if (b.dataset.ndel !== undefined && await ask({ title: "Удалить заметку?", yes: "Удалить", danger: true })) await api(`/api/notes/${b.dataset.ndel}`, "DELETE");
      if (b.dataset.tick) await hud("goal_mark", { id: b.dataset.tick });
      if (b.dataset.gdel && await ask({ title: "Удалить цель?", yes: "Удалить", danger: true })) await hud("goal_delete", { id: b.dataset.gdel });
      if (b.dataset.rdel !== undefined) await api(`/api/reminders/${b.dataset.rdel}`, "DELETE");
      await pollSlow(); el.innerHTML = ""; renderTasks(el);
    };
  }
  tab({ id: "tasks", title: "Дела", sub: "Дела, заметки, цели, календарь и напоминания", icon: "check", render: renderTasks, onData(el, type) { if (type === "data" && T.sub !== "notes") { el.innerHTML = ""; renderTasks(el); } } });

  /* ====================================================================== COMPUTER */
  const C = { sub: "now" };
  function pcNow() {
    const h = S.hud || {}, s = h.sys || {}, g = h.gpu, a = h.audio || {};
    return `<div class="grid g4">${card("Процессор", "cpu", `${meter("загрузка", s.cpu, `${s.cores || "?"} ядер · ${num(s.procs)} процессов`)}${JV.spark(JV.HIST.cpu)}`)}
      ${card("Память", "cpu", `${meter("занято", s.ram_pct, `${num(s.ram_used, 1)} из ${num(s.ram_total)} ГБ`)}${JV.spark(JV.HIST.ram)}`)}
      ${card("Видеокарта", "monitor", g ? `${meter("загрузка", g.util, `${esc(g.name)} · ${num(g.temp)}°C`)}<div style="height:10px"></div>${meter("видеопамять", (g.used / g.total) * 100, `${num(g.used)} из ${num(g.total)} МБ`)}` : empty("Нет данных"))}
      ${card("Батарея и сеть", "bat", `<div class="kv"><span>Батарея</span><b>${h.battery ? `${h.battery.pct}%${h.battery.plugged ? " ⚡" : ""}` : "нет"}</b></div><div class="kv"><span>Wi-Fi</span><b class="ell">${esc(h.wifi?.ssid || "—")}</b></div><div class="kv"><span>Пинг</span><b>${h.ping != null ? num(h.ping) + " мс" : "—"}</b></div><div class="kv"><span>Работает</span><b>${s.uptime ? num(s.uptime / 3600, 1) + " ч" : "—"}</b></div>`)}</div>
      <div class="grid g2" style="margin-top:14px">${card("Звук и экран", "volume", `${set("Громкость", esc(a.speaker || ""), `<div style="width:220px">${range("vol", 0, 100, a.volume ?? 50, "Громкость")}</div><button class="btn sm ${a.mute ? "pri" : ""}" id="mute">${a.mute ? "Звук выкл." : "Без звука"}</button>`)}
        ${set("Яркость", "", `<div style="width:220px">${range("bri", 0, 100, h.brightness ?? 50, "Яркость")}</div>`)}${set("Микрофон", esc(a.mic || ""), "")}`)}
      ${card("Устройства", "wifi", `${(h.bt || []).map((d) => `<div class="kv"><span>${esc(d.name)}</span><b>${d.connected ? "подключено" : "нет"}${d.battery != null ? ` · ${d.battery}%` : ""}</b></div>`).join("") || ""}${(h.disks || []).map((d) => meter(`${d.name} · свободно ${num(d.free)} ГБ из ${num(d.total)}`, d.pct)).join("<div style='height:8px'></div>")}`)}</div>`;
  }
  function pcProcs() {
    const h = S.hud || {};
    return `<div class="grid g2">${card("Что грузит компьютер", "cpu", `<div class="rows">${(h.top || []).map((p) => `<div class="row"><div class="grow"><span class="t">${esc(p.name)}${p.count > 1 ? ` <span class="faint">×${p.count}</span>` : ""}</span><span class="s">процессор ${num(p.cpu, 1)}% · память ${num(p.mem)} МБ</span></div>${p.safe ? `<button class="btn sm danger" data-kill="${p.pid}" data-name="${esc(p.name)}">Закрыть</button>` : ""}</div>`).join("") || empty("Нет данных")}</div>`)}
      ${card("Программы", "folder", `<div class="rows">${(h.programs || []).map((p) => `<div class="row"><img class="prog-ic" src="/api/hud/icon/${esc(p.icon)}" alt="" loading="lazy" onerror="this.style.visibility='hidden'"><div class="grow"><span class="t">${esc(p.name)}</span><span class="s">${p.running ? `открыта · ${num(p.memory_mb)} МБ` : "закрыта"}</span></div>${p.running ? `<button class="btn sm" data-close="${esc(p.name)}">Закрыть</button>` : `<button class="btn sm" data-open="${esc(p.name)}">Открыть</button>`}</div>`).join("") || empty("Нет данных")}</div>`)}
      ${card("Службы Джарвиса", "shield", (h.services || []).map((s) => `<div class="kv"><span>${esc(s.name)}</span><b><span class="dot ${s.on ? "on" : "bad"}" style="display:inline-block;width:8px;height:8px;border-radius:50%;margin-right:6px"></span>${s.on ? "работает" : "выключено"}</b></div>`).join(""))}
      ${card("Журнал", "list", `<div class="code-box">${esc((h.logs || []).slice(-30).join("\n") || "Пусто")}</div>`)}</div>`;
  }
  function pcFiles() {
    const p = S.plus || {}, d = p.disk;
    return `<div class="grid g2">${card("Место на диске", "disk", d ? `${d.disks.map((x) => meter(`${x.name} свободно ${gb(x.free)} из ${gb(x.total)}`, 100 - (x.free / x.total) * 100)).join("<div style='height:8px'></div>")}
        <div class="section-t" style="margin-top:16px">Больше всего занимают</div><div class="rows">${[...d.folders, ...d.caches].slice(0, 10).map((f) => `<div class="row">${svg("folder")}<span class="grow ell">${esc(f.name)}</span><b class="mono small">${gb(f.size)}</b><button class="btn sm ghost" data-path="${esc(f.path)}">Открыть</button></div>`).join("")}</div>
        <button class="btn sm" data-plus="disk_scan" style="margin-top:10px">${svg("refresh")}Пересчитать</button>` : `<p class="note">${p.disk_busy ? "Считаю папки, около 20 секунд…" : "Покажу, какие папки, кэши и мусор занимают место."}</p><button class="btn pri" data-plus="disk_scan">${svg("disk")}Проанализировать</button>`)}
      ${card("Буфер обмена", "clip", (p.clip || []).length ? `<div class="rows">${p.clip.map((t, i) => `<div class="row"><span class="grow ell" title="${esc(t)}">${esc(t)}</span><button class="btn sm" data-clip="${i}">Копировать</button></div>`).join("")}</div><button class="btn sm danger" data-plus="clip_clear" style="margin-top:10px">Очистить</button>` : empty("История пуста", "Скопируйте текст, и он появится здесь. Хранится только в памяти."))}
      <div class="span2">${card("Скриншоты", "image", (p.shots || []).length ? `<div class="shots">${p.shots.map((f) => `<button class="shot" data-shot="${esc(f.name)}" title="${esc(f.name)}"><img loading="lazy" alt="${esc(f.name)}" src="/api/shots/${encodeURIComponent(f.name)}"><span>${esc(new Date(f.time * 1000).toLocaleString("ru-RU", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" }))}</span></button>`).join("")}</div>` : empty("Скриншотов нет", "Скажите «сделай скриншот» или вставьте картинку Ctrl+V"), `<button class="btn sm" data-plus="shots_folder">${svg("folder")}Папка</button>`)}</div></div>`;
  }
  async function pcCare(el) {
    el.insertAdjacentHTML("beforeend", `<div class="grid g-side"><div id="optBox">${card("Анализ ноутбука", "rocket", `<p class="note">Джарвис оценит ноутбук и предложит безопасные улучшения. Ничего не меняется без вашего выбора, всё можно вернуть.</p><button class="btn pri" id="optRun">${svg("rocket")}Проанализировать</button>`)}</div><div id="shBox"></div></div>`);
    $("#optRun").onclick = (e) => busy(e.currentTarget, async () => {
      const r = await api("/api/optimize");
      $("#optBox").innerHTML = card(`Оценка: ${r.score}/100 · ${r.tier_name}`, "rocket", `<div class="rows">${(r.passport || []).map(([k, v]) => `<div class="kv"><span>${esc(k)}</span><b>${esc(v)}</b></div>`).join("")}</div>
        ${(r.problems || []).length ? `<div class="section-t">Что мешает</div>${r.problems.map((p) => `<div class="row"><span class="tag ${p.sev === "high" ? "bad" : "warn"}">${p.sev === "high" ? "важно" : "совет"}</span><div class="grow"><span class="t">${esc(p.title)}</span><span class="s">${esc(p.how)}</span></div></div>`).join("")}` : ""}
        ${(r.plan || []).length ? `<div class="section-t">Улучшения</div>${r.plan.map((s) => `<label class="row"><input type="checkbox" data-opt="${esc(s.id)}" ${s.default ? "checked" : ""}><div class="grow"><span class="t">${esc(s.title)}</span><span class="s">${esc(s.why)}</span></div></label>`).join("")}<div class="line" style="margin-top:10px"><button class="btn pri" id="optApply">Применить выбранное</button>${r.can_undo ? `<button class="btn" id="optUndo">Вернуть как было</button>` : ""}</div>` : ""}`);
      const ap = $("#optApply"); if (ap) ap.onclick = (ev) => busy(ev.currentTarget, async () => { const ids = $$("[data-opt]:checked").map((x) => x.dataset.opt); const res = await api("/api/optimize", "POST", { ids }); toast(res.reply || res.message || "Готово"); });
      const un = $("#optUndo"); if (un) un.onclick = (ev) => busy(ev.currentTarget, async () => { const res = await api("/api/optimize/undo", "POST", {}); toast(res.reply || res.message || "Вернул"); });
    });
    try {
      const sh = await api("/api/shield");
      $("#shBox").innerHTML = card("Сеть и защита", "shield", `<div class="kv"><span>VPN</span><b>${sh.vpn?.on ? "включён" : "выключен"}</b></div><div class="kv"><span>Открытых портов</span><b>${(sh.ports?.listening || []).length}</b></div>
        <div class="kv"><span>Необычных</span><b class="${(sh.ports?.unusual || []).length ? "" : "muted"}">${(sh.ports?.unusual || []).map((p) => p.join(":")).join(", ") || "нет"}</b></div>
        <div class="section-t">Соединения с интернетом</div><div class="rows">${(sh.ports?.remote || []).slice(0, 8).map((r) => `<div class="kv"><span class="mono">${esc(r.ip)}</span><b class="ell">${esc((r.programs || []).join(", "))}</b></div>`).join("")}</div>`);
    } catch { /* no shield */ }
  }
  async function renderPc(el) {
    subtabs(el, [["now", "Сейчас"], ["procs", "Программы"], ["files", "Файлы и буфер"], ["care", "Анализ и защита"]], C.sub, (k) => { C.sub = k; el.innerHTML = ""; renderPc(el); });
    const box = document.createElement("div"); box.id = "pcBox"; el.appendChild(box);
    if (C.sub === "care") return pcCare(box);
    box.innerHTML = C.sub === "now" ? pcNow() : C.sub === "procs" ? pcProcs() : pcFiles();
    bindRange(box);
    const vol = $("#vol"), bri = $("#bri");
    if (vol) vol.onchange = () => hud("volume", { level: Number(vol.value) });
    if (bri) bri.onchange = () => hud("brightness", { level: Number(bri.value) });
    el.onclick = async (e) => {
      const b = e.target.closest("[data-kill],[data-close],[data-open],[data-plus],[data-clip],[data-shot],[data-path],#mute"); if (!b) return;
      if (b.id === "mute") await hud("mute");
      if (b.dataset.kill && await ask({ title: `Закрыть ${b.dataset.name}?`, text: "Несохранённое в этой программе пропадёт.", yes: "Закрыть", danger: true })) toast((await hud("kill", { pid: Number(b.dataset.kill), name: b.dataset.name })).reply || "");
      if (b.dataset.close) toast((await hud("close", { name: b.dataset.close })).reply || "");
      if (b.dataset.open) toast((await hud("open", { name: b.dataset.open })).reply || "");
      if (b.dataset.plus) { if (b.dataset.plus === "disk_scan") { S.plus = { ...(S.plus || {}), disk: null, disk_busy: true }; box.innerHTML = pcFiles(); } await api("/api/plus", "POST", { kind: b.dataset.plus }); await pollSlow(); }
      if (b.dataset.clip) { await api("/api/plus", "POST", { kind: "clip_copy", i: Number(b.dataset.clip) }); toast("Скопировано"); }
      if (b.dataset.shot) await api("/api/plus", "POST", { kind: "shot_open", name: b.dataset.shot });
      if (b.dataset.path) await api("/api/plus", "POST", { kind: "open_path", path: b.dataset.path });
      await JV.pollHud(); if (C.sub !== "care") { box.innerHTML = C.sub === "now" ? pcNow() : C.sub === "procs" ? pcProcs() : pcFiles(); bindRange(box); }
    };
  }
  tab({ id: "pc", title: "Компьютер", sub: "Нагрузка, программы, файлы, буфер, скриншоты, анализ", icon: "cpu", render: renderPc,
    onHud() { if (C.sub === "now" && !document.activeElement?.matches("input[type=range]")) { const b = $("#pcBox"); if (b) { b.innerHTML = pcNow(); bindRange(b); const vol = $("#vol"), bri = $("#bri"); if (vol) vol.onchange = () => hud("volume", { level: Number(vol.value) }); if (bri) bri.onchange = () => hud("brightness", { level: Number(bri.value) }); } } } });

  /* ====================================================================== MEDIA */
  function renderMedia(el) {
    const tv = S.hud?.tv || {};
    el.innerHTML = `<div class="grid g2">${card("Музыка и видео на ноутбуке", "music", `<div class="line" style="margin-bottom:12px"><button class="btn icon" data-say="предыдущий трек" title="Назад">${svg("prev")}</button><button class="btn icon pri" data-say="пауза" title="Пауза / продолжить">${svg("pause")}</button><button class="btn icon" data-say="следующий трек" title="Дальше">${svg("next")}</button></div>
        <form class="line" id="musForm"><input id="musQ" type="text" placeholder="Исполнитель, песня или настроение" aria-label="Что включить"><button class="btn pri">${svg("play")}Включить</button></form>
        <div class="chips" style="margin-top:12px">${["музыку для работы", "что-нибудь спокойное", "Imagine Dragons", "лофи"].map((x) => `<button class="chip" data-say="включи ${esc(x)}">${esc(x)}</button>`).join("")}</div>`)}
      ${card("YouTube", "play", `<div class="chips" style="margin-bottom:12px">${["уютный вечер", "следующее видео", "перемотай вперёд на 30 секунд", "перемотай назад на 10 секунд", "на весь экран", "включи субтитры", "мои сохранённые видео"].map((x) => `<button class="chip" data-say="${esc(x)}">${esc(x)}</button>`).join("")}</div>
        <form class="line" id="ytForm"><input id="ytQ" type="text" placeholder="Найти видео на YouTube" aria-label="Поиск на YouTube"><button class="btn">${svg("search")}Найти</button></form>
        <p class="note" style="margin-top:10px">Откройте видео и скажите «сохрани это видео как уютный вечер» — потом оно включается одной фразой.</p>`)}
      ${card(`Телевизор${tv.model ? " · " + tv.model : ""}`, "tv", tv.configured ? `<p class="note">${tv.online ? "В сети" : "Не в сети: «включи телевизор» разбудит его"}</p>
        <div class="remote">${[["power", "power", "Вкл/выкл"], ["volume", "vol_up", "Громче"], ["up", "up", "Вверх"], ["left", "left", "Влево"], ["check", "enter", "OK"], ["right", "right", "Вправо"], ["volume", "vol_down", "Тише"], ["down", "down", "Вниз"], ["x", "back", "Назад"], ["home", "home", "Домой"], ["play", "youtube", "YouTube"], ["stop", "mute", "Без звука"]].map(([i, w, n]) => `<button class="btn" data-tv="${w}" title="${n}">${svg(i)}</button>`).join("")}</div>
        <form class="line" id="tvForm" style="margin-top:12px"><input id="tvQ" type="text" placeholder="Включить на телевизоре: песню или видео" aria-label="Что включить на телевизоре"><button class="btn">${svg("tv")}На ТВ</button></form>` : empty("Телевизор не подключён", "Скажите «найди телевизор» — Джарвис найдёт Samsung в сети"))}
      ${card("Фильмы и сериалы", "monitor", `<form class="line" id="kinoForm"><input id="kinoQ" type="text" placeholder="Название фильма или сериала" aria-label="Фильм"><button class="btn">${svg("search")}Найти</button></form><p class="note" style="margin-top:10px">Ищет на Кинопоиске.</p>`)}</div>`;
    el.onclick = async (e) => { const s = e.target.closest("[data-say]"); if (s) return say(s.dataset.say); const t = e.target.closest("[data-tv]"); if (t) toast((await hud("tv", { what: t.dataset.tv }).catch((er) => ({ reply: er.message }))).reply || "Готово"); };
    $("#musForm").onsubmit = (e) => { e.preventDefault(); const q = $("#musQ").value.trim(); if (q) say("включи " + q); };
    $("#ytForm").onsubmit = (e) => { e.preventDefault(); const q = $("#ytQ").value.trim(); if (q) say("найди на ютубе " + q); };
    $("#kinoForm").onsubmit = (e) => { e.preventDefault(); const q = $("#kinoQ").value.trim(); if (q) say("найди фильм " + q); };
    const tf = $("#tvForm"); if (tf) tf.onsubmit = (e) => { e.preventDefault(); const q = $("#tvQ").value.trim(); if (q) say(`включи ${q} на телевизоре`); };
  }
  tab({ id: "media", title: "Медиа", sub: "Музыка, YouTube, телевизор, фильмы", icon: "music", render: renderMedia });

  /* ====================================================================== GAMES */
  async function renderGames(el) {
    let g = { top: [], all: [] }, k = {};
    try { g = await api("/api/games"); } catch { /* none */ }
    try { k = await api("/api/gamekeys"); } catch { /* none */ }
    el.innerHTML = `<div class="grid g-side"><div class="grid">
      ${card("Играю чаще всего", "star", g.top.length ? `<div class="grid g3">${g.top.map((x) => `<button class="model" data-play="${esc(x.name)}" style="cursor:pointer;text-align:left"><b class="ell">${esc(x.name)}</b><span class="muted small">запусков: ${x.count}</span><span class="btn sm pri" style="justify-self:start">${svg("play")}Играть</span></button>`).join("")}</div>` : empty("Пока пусто", "Игры, которые вы запускаете через Джарвиса, появятся здесь"))}
      ${card(`Мои игры · ${g.all.length}`, "game", g.all.length ? `<div class="rows">${g.all.map((x) => `<div class="row">${svg("game")}<div class="grow"><span class="t">${esc(x.name)}</span><span class="s">${esc(x.store)}${x.genres.length ? " · " + esc(x.genres.slice(0, 3).join(", ")) : ""}</span></div><button class="btn sm" data-play="${esc(x.name)}">${svg("play")}Играть</button></div>`).join("")}</div>` : empty("Игр не нашёл", "Steam, Epic и ярлыки на рабочем столе"))}
      ${card("Найти и установить", "search", `<form class="line" id="gmForm"><input id="gmQ" type="text" placeholder="Любая игра из Steam" aria-label="Игра"><button class="btn pri">Найти</button></form><p class="note" style="margin-top:10px">Если игры нет на компьютере, Джарвис найдёт её в Steam и предложит установить.</p>`)}</div>
      <div class="grid">
      ${card("Сейчас", "game", S.game ? `<div class="mid">${esc(S.state?.game?.name || k.name || "Игра")}</div><p class="note">Игровой режим: Джарвис молчит, видеопамять свободна, клавиши работают голосом.</p>` : `<p class="note">Игра не запущена. Когда она начнётся, включится игровой режим.</p>`)}
      ${card(`Голосовые клавиши${k.name ? " · " + k.name : ""}`, "bolt", Object.keys(k.keys || {}).length ? `<div class="rows">${Object.entries(k.keys).slice(0, 18).map(([p, key]) => `<div class="kv"><span>«${esc(p)}»</span><b class="mono">${esc(String(key).toUpperCase())}</b></div>`).join("")}</div>` : empty("Нет данных"))}
      ${card("Своя клавиша", "plus", `<form id="gkForm"><div class="field"><input id="gkP" type="text" placeholder="Фраза, например: фонарик" required aria-label="Фраза"></div><div class="field"><input id="gkK" type="text" placeholder="Клавиша, например: F" required aria-label="Клавиша"></div><label class="line small muted" style="margin-bottom:12px"><input type="checkbox" id="gkAll"> для всех игр</label><button class="btn pri">Добавить</button></form>`)}
      ${card("Звук и микрофон в игре", "volume", `<p class="note">Скажите во время игры: «в этой игре звук через наушники», «в этой игре микрофон от наушников». После игры всё вернётся.</p>`)}</div></div>`;
    el.onclick = async (e) => { const p = e.target.closest("[data-play]"); if (p) { const r = await api("/api/games/launch", "POST", { name: p.dataset.play }).catch((er) => ({ reply: er.message })); toast(r.reply || "Запускаю"); } };
    $("#gmForm").onsubmit = (e) => { e.preventDefault(); const q = $("#gmQ").value.trim(); if (q) say("запусти игру " + q); };
    $("#gkForm").onsubmit = async (e) => { e.preventDefault(); await say(`добавь игровую команду ${$("#gkP").value.trim()} клавиша ${$("#gkK").value.trim()}${$("#gkAll").checked ? " для всех игр" : ""}`); renderGames(el); };
  }
  tab({ id: "games", title: "Игры", sub: "Мои игры, Steam, голосовые клавиши", icon: "game", render: renderGames });

  /* ====================================================================== CONNECTIONS */
  async function renderLinks(el) {
    let c = {}, r = {};
    try { c = await api("/api/connections"); } catch { /* none */ }
    try { r = await api("/api/remote"); } catch { /* none */ }
    const tg = c.telegram || {}, wa = c.whatsapp || {};
    el.innerHTML = `<div class="grid g2">
      ${card("Управление с телефона (бот Telegram)", "rocket", `<p class="note">Пишите боту с телефона: команды, скриншот экрана, статус, выключить ноутбук. Работает, даже когда окно Джарвиса закрыто.</p>
        ${set("Бот", r.username ? "@" + r.username : "токен от @BotFather", `<span class="tag ${r.running ? "ok" : r.error ? "bad" : ""}">${r.running ? "работает" : r.has_token ? "остановлен" : "нет токена"}</span>`)}
        ${r.error ? `<p class="note" style="color:var(--bad)">${esc(r.error)}</p>` : ""}
        <form class="line" id="botForm"><input type="password" id="botTok" placeholder="${r.has_token ? "Новый токен (сейчас сохранён)" : "Токен бота"}" aria-label="Токен бота"><button class="btn pri">Сохранить</button></form>
        <div style="height:10px"></div>${set("Ваш ID в Telegram", "только этот человек может управлять", `<input type="number" id="botOwner" value="${r.owner_id || ""}" style="width:150px" aria-label="ID владельца">`)}`)}
      ${card("Telegram (ваш аккаунт)", "chat", tg.connected ? `<p class="note">Подключён. Джарвис читает непрочитанные, пишет и диктует в чаты.</p><button class="btn danger" data-a="telegram_logout">Отключить</button>` : `<p class="note">Нужны api_id и api_hash с <a href="https://my.telegram.org" target="_blank" rel="noopener">my.telegram.org</a>, затем код из Telegram.</p>
        <form id="tgCreds"><div class="line"><input id="tgId" type="text" placeholder="api_id" value="${esc(tg.api_id || "")}" aria-label="api_id"><input id="tgHash" type="password" placeholder="${tg.has_hash ? "api_hash сохранён" : "api_hash"}" aria-label="api_hash"><button class="btn">Сохранить</button></div></form>
        <div style="height:8px"></div><form class="line" id="tgPhone"><input id="tgPh" type="text" placeholder="+998 90 123 45 67" aria-label="Телефон"><button class="btn">Получить код</button></form>
        <div style="height:8px"></div><form class="line" id="tgCode"><input id="tgC" type="text" placeholder="Код из Telegram" aria-label="Код"><button class="btn pri">Войти</button></form>`)}
      ${card("WhatsApp", "chat", `${set("Включить", "через WhatsApp Web на этом компьютере", sw("waOn", wa.enabled, "WhatsApp"))}<p class="note">Состояние: ${esc(wa.state || "выключен")}${wa.me ? ` · ${esc(wa.me)}` : ""}</p>${wa.qr ? `<img src="${esc(wa.qr)}" alt="QR-код WhatsApp" style="width:220px;border-radius:12px;background:#fff;padding:8px"><p class="note">WhatsApp на телефоне → Связанные устройства → Сканировать.</p>` : ""}${wa.state === "ready" ? `<button class="btn danger" data-a="whatsapp_logout">Выйти</button>` : ""}`)}
      ${card("Почта", "note", `${(c.email || []).map((m) => `<div class="row">${svg("note")}<span class="grow">${esc(m.address)}</span><button class="btn sm danger" data-mail="${esc(m.address)}">Убрать</button></div>`).join("")}
        <form id="mailForm" style="margin-top:10px"><div class="field"><input id="mAddr" type="text" placeholder="адрес@gmail.com" aria-label="Адрес"></div><div class="field"><input id="mPass" type="password" placeholder="Пароль приложения" aria-label="Пароль приложения"></div><button class="btn">Добавить ящик</button></form>
        <p class="note" style="margin-top:8px">Для Gmail нужен пароль приложения: myaccount.google.com → Безопасность → Пароли приложений.</p>`)}
      ${card("Календарь", "cal", `<p class="note">Подключено календарей: ${c.calendar?.count || 0}. Вставьте секретную ссылку iCal (Google Календарь → Настройки → «Секретный адрес в формате iCal»).</p><form class="line" id="calForm"><input id="calUrl" type="url" placeholder="https://calendar.google.com/…/basic.ics" aria-label="Ссылка iCal"><button class="btn">Добавить</button></form>`)}
      ${card("YouTube-каналы", "play", `<p class="note">${(c.youtube?.channels || []).length ? "Каналов: " + c.youtube.channels.length : "Не подключены"}. Статистика и комментарии: «как дела на канале».</p>`)}</div>`;
    const act = (a, body = {}) => api(`/api/connections/${a}`, "POST", body).then((x) => { toast(x.message || x.reply || "Готово"); renderLinks(el); }).catch((e) => toast(e.message));
    el.onclick = (e) => { const a = e.target.closest("[data-a]"); if (a) return act(a.dataset.a); const m = e.target.closest("[data-mail]"); if (m) act("email_delete", { address: m.dataset.mail }); };
    $("#botForm").onsubmit = async (e) => { e.preventDefault(); const t = $("#botTok").value.trim(); if (!t) return; const x = await api("/api/keys", "POST", { name: "telegram_bot", value: t }).catch((er) => ({ message: er.message })); toast(x.message); renderLinks(el); };
    $("#botOwner").onchange = (e) => api("/api/remote", "POST", { owner_id: Number(e.target.value || 0) }).then(() => toast("Сохранено"));
    const f = (id, fn) => { const x = $(id); if (x) x.onsubmit = (e) => { e.preventDefault(); fn(); }; };
    f("#tgCreds", () => act("telegram_creds", { api_id: $("#tgId").value.trim(), api_hash: $("#tgHash").value.trim() }));
    f("#tgPhone", () => act("telegram_code", { phone: $("#tgPh").value.trim() }));
    f("#tgCode", () => act("telegram_signin", { code: $("#tgC").value.trim() }));
    f("#mailForm", () => act("email_add", { address: $("#mAddr").value.trim(), password: $("#mPass").value, name: $("#mAddr").value.trim() }));
    f("#calForm", () => act("calendar_add", { url: $("#calUrl").value.trim() }));
    $("#waOn").onchange = (e) => act("whatsapp", { enabled: e.target.checked });
  }
  tab({ id: "links", title: "Связь", sub: "Telegram, WhatsApp, почта, календарь, управление с телефона", icon: "link", render: renderLinks, onData(el, t) { if (t === "connections" || t === "remote") renderLinks(el); } });

  /* ====================================================================== COMMANDS */
  const M = { sub: "chains", q: "" };
  function byFolder(items) { const m = new Map(); items.forEach((x) => { const f = x.folder || ""; if (!m.has(f)) m.set(f, []); m.get(f).push(x); }); return [...m.entries()].sort((a, b) => (a[0] ? 1 : 0) - (b[0] ? 1 : 0) || a[0].localeCompare(b[0])); }
  async function renderCommands(el) {
    subtabs(el, [["chains", "Цепочки"], ["aliases", "Свои слова"], ["history", "История"], ["skills", "Что умеет Джарвис"], ["rec", "Записи голоса"]], M.sub, (k) => { M.sub = k; el.innerHTML = ""; renderCommands(el); });
    const box = document.createElement("div"); el.appendChild(box);
    if (M.sub === "chains") {
      let m = { items: [] }; try { m = await api("/api/macros"); } catch { /* none */ }
      box.innerHTML = `<div class="grid g-side">${card(`Цепочки · ${m.items.length}`, "bolt", m.items.length ? byFolder(m.items).map(([f, l]) => (f ? `<div class="folder-h">📁 ${esc(f)}</div>` : "") + `<div class="rows">${l.map((x) => `<div class="row"><div class="grow"><span class="t">«${esc(x.phrase)}»</span><span class="s ell">${(x.actions || []).map((a) => esc(a.value)).join(" → ")}</span></div><button class="btn sm pri" data-run="${esc(x.id)}">${svg("play")}</button><button class="btn sm icon ghost" data-mdel="${esc(x.id)}" aria-label="Удалить">${svg("trash")}</button></div>`).join("")}</div>`).join("") : empty("Цепочек нет", "Одна фраза — несколько действий подряд"))}
        ${card("Новая цепочка", "plus", `<form id="mForm"><div class="field"><label class="lbl" for="mPh">Фраза</label><input id="mPh" type="text" maxlength="60" placeholder="например: вечер дома" required></div><div class="field"><label class="lbl" for="mFo">Папка</label><input id="mFo" type="text" maxlength="40" placeholder="необязательно"></div><div class="field"><label class="lbl" for="mSt">Команды, по одной в строке</label><textarea id="mSt" rows="5" placeholder="включи музыку для отдыха&#10;громкость 30&#10;яркость 40" required></textarea></div><button class="btn pri">Сохранить</button></form>`)}</div>`;
      $("#mForm").onsubmit = async (e) => { e.preventDefault(); const lines = $("#mSt").value.split("\n").map((s) => s.trim()).filter(Boolean); await api("/api/macros", "POST", { phrase: $("#mPh").value.trim(), folder: $("#mFo").value.trim(), actions: lines.map((value) => ({ type: "command", value })) }).catch((er) => toast(er.message)); toast("Цепочка сохранена"); el.innerHTML = ""; renderCommands(el); };
    }
    if (M.sub === "aliases") {
      let a = { items: [] }; try { a = await api("/api/aliases"); } catch { /* none */ }
      box.innerHTML = `<div class="grid g-side">${card(`Свои слова · ${a.items.length}`, "user", a.items.length ? byFolder(a.items).map(([f, l]) => (f ? `<div class="folder-h">📁 ${esc(f)}</div>` : "") + `<div class="rows">${l.map((x) => `<div class="row"><div class="grow"><span class="t">«${esc(x.phrase)}»</span><span class="s">→ ${esc(x.command)}</span></div><button class="btn sm" data-try="${esc(x.phrase)}">${svg("play")}</button><button class="btn sm icon ghost" data-adel="${esc(x.id)}" aria-label="Удалить">${svg("trash")}</button></div>`).join("")}</div>`).join("") : empty("Пока нет", "Голосом: «когда я говорю погнали, делай включи режим игры»"))}
        ${card("Новое слово", "plus", `<form id="aForm"><div class="field"><input id="aPh" type="text" maxlength="60" placeholder="Ваше слово: погнали" required aria-label="Слово"></div><div class="field"><input id="aCm" type="text" maxlength="200" placeholder="Команда: включи режим игры" required aria-label="Команда"></div><div class="field"><input id="aFo" type="text" maxlength="40" placeholder="Папка (необязательно)" aria-label="Папка"></div><button class="btn pri">Сохранить</button></form>`)}</div>`;
      $("#aForm").onsubmit = async (e) => { e.preventDefault(); await api("/api/aliases", "POST", { phrase: $("#aPh").value.trim(), command: $("#aCm").value.trim(), folder: $("#aFo").value.trim() }).catch((er) => toast(er.message)); toast("Сохранено"); el.innerHTML = ""; renderCommands(el); };
    }
    if (M.sub === "history") {
      let h = { items: [], total: 0 }; try { h = await api(`/api/history?limit=300${M.q ? "&q=" + encodeURIComponent(M.q) : ""}`); } catch { /* none */ }
      const items = (h.items || []).slice().reverse();
      box.innerHTML = card(M.q ? `Найдено: ${items.length}` : `История · ${h.total || items.length}`, "list", `<form class="line" id="hForm" style="margin-bottom:12px"><input id="hQ" type="search" value="${esc(M.q)}" placeholder="Слово из команды или ответа" aria-label="Поиск по истории"><button class="btn">Найти</button><button type="button" class="btn danger" id="hClear">Очистить всё</button></form>
        <div class="rows">${items.map((x) => `<div class="row" style="align-items:flex-start"><div class="grow"><span class="s">${esc(x.time || "")} · ${esc(x.source || "")}${x.skill ? ` · ${esc(x.skill)}` : ""}${x.secs != null ? ` · ${num(x.secs, 1)} с` : ""}</span><span class="t">${esc(x.user || "")}</span><span class="muted small">${esc(x.reply || "")}</span></div><button class="btn sm ghost" data-try="${esc(x.user || "")}" title="Повторить">${svg("refresh")}</button></div>`).join("") || empty("Пусто")}</div>`);
      $("#hForm").onsubmit = (e) => { e.preventDefault(); M.q = $("#hQ").value.trim(); el.innerHTML = ""; renderCommands(el); };
      $("#hClear").onclick = async () => { if (await ask({ title: "Очистить всю историю?", text: "Это нельзя отменить.", yes: "Очистить", danger: true })) { await api("/api/history/clear", "POST", {}); el.innerHTML = ""; renderCommands(el); } };
    }
    if (M.sub === "skills") {
      let list = []; try { list = (await api("/api/skills/list")).items || []; } catch { /* old server */ }
      const draw = (q) => { const n = q.toLowerCase(); const hit = list.filter((s) => !n || (s.title + " " + s.examples.join(" ")).toLowerCase().includes(n));
        const by = new Map(); hit.forEach((s) => { if (!by.has(s.group)) by.set(s.group, []); by.get(s.group).push(s); });
        $("#skList").innerHTML = [...by.entries()].map(([g, l]) => `<div class="section-t">${esc(g)} · ${l.length}</div><div class="grid g3">${l.map((s) => `<div class="model"><b>${esc(s.title)}</b>${s.examples.slice(0, 2).map((x) => `<button class="chip" data-try="${esc(x)}">«${esc(x)}»</button>`).join("")}</div>`).join("")}</div>`).join("") || empty("Ничего не нашёл"); };
      box.innerHTML = `<div class="line" style="margin-bottom:14px"><input id="skQ" type="search" placeholder="Поиск по ${list.length} командам: погода, игра, таблица…" aria-label="Поиск команд"></div><div id="skList"></div>`;
      draw(""); $("#skQ").oninput = (e) => draw(e.target.value);
    }
    if (M.sub === "rec") {
      const recs = S.state?.recordings || [];
      box.innerHTML = card(`Записи голоса · ${recs.length}`, "mic", recs.length ? `<div class="rows">${recs.map((x) => `<div class="row">${svg("mic")}<div class="grow"><span class="t">${esc(x.name)}</span><span class="s">${num(x.size / 1048576, 1)} МБ</span></div><audio controls preload="none" src="/api/recording/${encodeURIComponent(x.name)}" style="height:32px"></audio></div>`).join("")}</div>` : empty("Записей нет", "Скажите «Джарвис, запись», потом «стоп»"));
    }
    el.onclick = async (e) => {
      const b = e.target.closest("[data-run],[data-mdel],[data-adel],[data-try]"); if (!b) return;
      if (b.dataset.run) { await api(`/api/macros/${b.dataset.run}/run`, "POST"); return toast("Запускаю"); }
      if (b.dataset.try) return sendText(b.dataset.try);
      if (b.dataset.mdel && await ask({ title: "Удалить цепочку?", yes: "Удалить", danger: true })) await api(`/api/macros/${b.dataset.mdel}`, "DELETE");
      if (b.dataset.adel) await api(`/api/aliases/${b.dataset.adel}`, "DELETE");
      el.innerHTML = ""; renderCommands(el);
    };
  }
  tab({ id: "commands", title: "Команды", sub: "Цепочки, свои слова, история и все команды Джарвиса", icon: "cmd", render: renderCommands });

  /* ====================================================================== MEMORY */
  async function renderMemory(el) {
    const [f, l, d] = await Promise.all([api("/api/memory/facts").catch(() => ({ facts: [], habits: [] })), api("/api/learning/metrics").catch(() => ({})), api("/api/docs").catch(() => ({}))]);
    el.innerHTML = `<div class="grid g-side"><div class="grid">
      ${card("Что Джарвис знает о вас", "user", `<form class="line" id="fForm" style="margin-bottom:10px"><input id="fIn" type="text" maxlength="300" placeholder="Например: я учусь на программиста" aria-label="Факт"><button class="btn pri">Запомнить</button></form>
        ${(f.facts || []).length ? `<div class="rows">${f.facts.map((x) => `<div class="row"><span class="grow">${esc(x.text)}</span><button class="btn sm ghost" data-fdel="${esc(x.id)}">Забыть</button></div>`).join("")}</div>` : empty("Пока ничего", "Или скажите «запомни, что …»")}`)}
      ${card("Поиск по документам", "search", `<p class="note">${d.files ? `В индексе ${num(d.files)} файлов${d.at ? ", обновлён " + esc(String(d.at).slice(0, 16).replace("T", " ")) : ""}.` : "Документы ещё не изучены."}</p>
        <form class="line" id="dForm"><input id="dQ" type="search" placeholder="Что найти в документах?" aria-label="Поиск"><button class="btn">Найти</button></form><div id="dOut" style="margin-top:10px"></div>
        <button class="btn sm" id="dIdx" style="margin-top:10px">${d.running ? "Изучаю…" : "Изучить документы заново"}</button>`)}</div>
      <div class="grid">
      ${card("Самообучение", "brain", `<div class="grid g2"><div><div class="big">${num(l.lessons_learned ?? 0)}</div><span class="muted small">уроков из ошибок</span></div><div><div class="big">${num(100 - (l.repeat_mistake_rate ?? 0))}%</div><span class="muted small">ошибок не повторяет</span></div></div>
        <div class="kv" style="margin-top:12px"><span>Замечено поправок</span><b>${num(l.corrections_detected ?? 0)}</b></div><div class="kv"><span>Оценок 👍 / 👎</span><b>${num(l.thumbs_up ?? 0)} / ${num(l.thumbs_down ?? 0)}</b></div>
        <button class="btn sm" id="reflect" style="margin-top:10px">${svg("refresh")}Разобрать ошибки сейчас</button>`)}
      ${card("Частые команды", "star", (f.habits || []).length ? `<div class="chips">${f.habits.map((h) => `<button class="chip" data-try="${esc(h.phrase)}">${esc(h.phrase)} · ${h.hits}</button>`).join("")}</div>` : empty("Пока мало данных"))}</div></div>`;
    $("#fForm").onsubmit = async (e) => { e.preventDefault(); const t = $("#fIn").value.trim(); if (!t) return; await api("/api/memory/facts", "POST", { text: t }); renderMemory(el); };
    $("#dForm").onsubmit = async (e) => { e.preventDefault(); const r = await hud("find", { query: $("#dQ").value.trim() }).catch((er) => ({ items: [], reply: er.message })); $("#dOut").innerHTML = (r.items || []).map((x) => `<div class="row">${svg("note")}<div class="grow"><span class="t">${esc(x.name)}</span><span class="s ell">${esc(x.dir || x.path || "")}</span></div></div>`).join("") || empty("Ничего не нашёл"); };
    $("#dIdx").onclick = async (e) => { if (await ask({ title: "Изучить документы?", text: "Джарвис прочитает PDF, Word и текстовые файлы в ваших папках, чтобы искать по ним. Всё остаётся на этом компьютере.", yes: "Изучить" })) busy(e.currentTarget, () => api("/api/docs/index", "POST", { confirm: true }).then(() => toast("Изучаю документы в фоне"))); };
    $("#reflect").onclick = (e) => busy(e.currentTarget, async () => { const r = await api("/api/learning/reflect", "POST"); toast(r.reply || r.message || "Готово"); });
    el.onclick = async (e) => { const b = e.target.closest("[data-fdel],[data-try]"); if (!b) return; if (b.dataset.try) return sendText(b.dataset.try); await api(`/api/memory/facts/${b.dataset.fdel}`, "DELETE"); renderMemory(el); };
  }
  tab({ id: "memory", title: "Память", sub: "Факты о вас, самообучение и ваши документы", icon: "brain", render: renderMemory });
})();
