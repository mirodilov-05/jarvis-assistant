/* Jarvis window v4: Settings, the first-run setup, and the full-screen presentation. */
(function () {
  "use strict";
  const { $, $$, esc, num, api, toast, ask, busy, svg, card, empty, sw, seg, set, setting, subtabs, range, bindRange, tab, S, PREFS, savePrefs, ACCENTS, applyAccent, applyFx, pollSlow, pollGroq } = window.JV;
  const V = () => S.v3 || {};

  /* ====================================================================== SETTINGS */
  const ST = { sub: "voice", micT: 0 };
  const PIPER = { dmitri: "Дмитрий", denis: "Денис", irina: "Ирина", ruslan: "Руслан" };
  const PERSONAS = [["tactical", "Тактический", "Коротко, по делу, «сэр»"], ["coder", "Программист", "Технично, без лишних слов"], ["business", "Деловой", "Сроки, задачи, следующий шаг"],
    ["editor", "Редактор", "Правит и улучшает тексты"], ["friend", "Друг", "Тепло и просто"], ["polite", "Вежливый", "На «вы», спокойно"], ["quiet", "Тихий", "Одной фразой"], ["custom", "Свой", "Как вы опишете"]];
  const CAPS = [["wave", "Волна"], ["orb", "Сфера"], ["pulse", "Пульс"], ["scanner", "Сканер"], ["dots", "Точки"]];
  const swSet = (section, key, on, label) => `<label class="sw"><input type="checkbox" data-set="${section}|${key}" ${on ? "checked" : ""} aria-label="${esc(label)}"><span></span></label>`;

  function voiceList(v) {
    const prof = v.profiles || {}, piper = v.piper_voices && v.piper_voices.length ? v.piper_voices : ["dmitri", "denis", "irina", "ruslan"];
    const list = [...piper.map((n) => ({ id: `piper_${n}`, engine: "piper", voice: n, lang: "ru", name: PIPER[n] || n, tag: "Piper · без интернета", main: v.engine !== "edge" && v.piper === n })),
      { id: "edge_ru", engine: "edge", lang: "ru", name: "Русский", tag: "Microsoft · Dmitry", main: v.engine === "edge" },
      { id: "edge_en", engine: "edge", lang: "en", name: "Английский", tag: "Microsoft · Andrew" }, { id: "edge_ja", engine: "edge", lang: "ja", name: "Японский", tag: "Microsoft · Keita" }];
    const sl = (x, k, min, max) => { const val = Number(prof[`${x.id}_${k}`] ?? 0); return `<label class="small muted" style="display:grid;gap:6px">${k === "speed" ? "Скорость" : "Тон"} <b data-out="${x.id}_${k}" class="mono">${val > 0 ? "+" : ""}${val}%</b>${range(`v_${x.id}_${k}`, min, max, val, k).replace("<input", `<input step="5" data-ve="${x.id}" data-key="${k}"`)}</label>`; };
    return `<div class="grid g2">${list.map((x) => `<div class="voice-card" data-row="${x.id}" data-engine="${x.engine}" data-voice="${esc(x.voice || "")}" data-lang="${x.lang}">
      <div class="line"><b>${esc(x.name)}</b><span class="tag ${x.main ? "a" : ""}">${x.main ? "основной" : esc(x.tag)}</span></div>
      <div class="grid g2">${sl(x, "speed", -40, 60)}${sl(x, "tone", -25, 25)}</div>
      <div class="line"><button class="btn sm pri" data-vplay="${x.id}">${svg("play")}Прослушать</button>${x.engine === "piper" && !x.main ? `<button class="btn sm" data-vmain="${esc(x.voice)}">Сделать основным</button>` : ""}<button class="btn sm ghost" data-vreset="${x.id}">Сбросить</button></div></div>`).join("")}</div>`;
  }
  function secVoice(box) {
    const v = V().voice || {}, f = V().features || {}, keyOk = !!V().keys?.groq;
    box.innerHTML = `<div class="grid g2">
      ${card("Слышит ли меня Джарвис", "mic", `<div class="level"><i id="micBar"></i></div><p class="note" id="micText" style="margin-top:8px">Скажите что-нибудь: полоска должна двигаться. Если стоит на месте: Параметры Windows → Конфиденциальность → Микрофон → «Разрешить классическим приложениям».</p>
        ${set("Распознавание речи", keyOk ? "Groq в облаке: быстро и точно" : "на этом компьютере: медленнее. Добавьте бесплатный ключ Groq", `<span class="tag ${keyOk ? "ok" : "warn"}">${keyOk ? "Groq" : "локально"}</span>`)}
        ${set("Ваш голос", V().voice_enrolled ? "записан — Джарвис узнаёт вас" : "не записан", `<button class="btn sm" id="enroll">${V().voice_enrolled ? "Записать заново" : "Записать голос"}</button>`)}
        ${set("Слушать только меня", "чужие голоса и телевизор не запускают Джарвиса", swSet("features", "voice_lock", f.voice_lock !== false, "Только мой голос"))}
        ${set("Можно перебивать", "скажите «стоп» или имя, пока он говорит", swSet("features", "barge_in", f.barge_in !== false, "Перебивать"))}`)}
      ${card("Как он говорит", "volume", `${set("Синтезатор", "Piper — без интернета, Microsoft — естественнее", seg([["piper", "Piper"], ["edge", "Microsoft"]], v.engine, "data-eng"))}
        ${set("Звуки интерфейса", "короткие сигналы «слушаю», «готово»", swSet("voice", "ui_sounds", v.ui_sounds !== false, "Звуки"))}
        ${set("Приглушать музыку, когда говорю", `${Math.round((v.duck_level ?? 0.15) * 100)}%`, `<div style="width:180px">${range("duck", 0, 100, Math.round((v.duck_level ?? 0.15) * 100), "Приглушение")}</div>`)}
        ${set("Голосовой пакет", "короткие фразы, записанные заранее", `<select id="pack" aria-label="Голосовой пакет"><option value="">Нет</option>${(V().packs || []).map((p) => `<option ${V().pack === p ? "selected" : ""}>${esc(p)}</option>`).join("")}</select>`)}
        <p class="note">Собрать новый пакет голосом: «установи пакет дворецкий голосом Руслан».</p>
        <button class="btn" id="sayTest">${svg("play")}Проверить голос</button>`)}</div>
      <div class="section-t">Редактор голосов</div>${voiceList(v)}`;
    bindRange(box);
    const meter = () => { const b = $("#micBar"); if (!b) return clearInterval(ST.micT); const p = Math.min(100, (S.level / 1400) * 100); b.style.width = p + "%"; if (p > 12) $("#micText").textContent = "Слышу вас. Если Джарвис не откликается на имя — проверьте ключ Groq и голос."; };
    clearInterval(ST.micT); ST.micT = setInterval(meter, 120);
    $("#enroll").onclick = (e) => busy(e.currentTarget, async () => { await api("/api/voice/enroll", "POST"); toast("Читайте вслух около 20 секунд"); });
    $("#sayTest").onclick = () => api("/api/say", "POST", { text: "Слушаю вас. Так звучит мой голос." }).catch((e) => toast(e.message));
    $("#duck").onchange = (e) => setting("voice", "duck_level", Number(e.target.value) / 100);
    $("#pack").onchange = (e) => api("/api/pack", "POST", { name: e.target.value }).then(() => toast("Пакет выбран"));
    $$("[data-ve]", box).forEach((inp) => {
      inp.addEventListener("input", () => { const o = $(`[data-out="${inp.dataset.ve}_${inp.dataset.key}"]`); if (o) o.textContent = `${inp.value > 0 ? "+" : ""}${inp.value}%`; });
      inp.addEventListener("change", () => setting("voices", `${inp.dataset.ve}_${inp.dataset.key}`, Number(inp.value)));
    });
    box.onclick = async (e) => {
      const b = e.target.closest("[data-eng],[data-vplay],[data-vmain],[data-vreset]"); if (!b) return;
      if (b.dataset.eng) { await setting("voice", "tts_engine_ru", b.dataset.eng); await pollSlow(); return secVoice(box); }
      const row = b.closest("[data-row]"), val = (k) => Number($(`[data-key="${k}"]`, row).value);
      if (b.dataset.vplay) return api("/api/voice/preview", "POST", { engine: row.dataset.engine, voice: row.dataset.voice, lang: row.dataset.lang, speed: val("speed"), tone: val("tone") }).catch((er) => toast(er.message));
      if (b.dataset.vmain) { await setting("voice", "tts_engine_ru", "piper"); await setting("voice", "piper_voice_ru", b.dataset.vmain); await pollSlow(); toast("Основной голос сменён"); return secVoice(box); }
      if (b.dataset.vreset) { await setting("voices", `${b.dataset.vreset}_speed`, 0); await setting("voices", `${b.dataset.vreset}_tone`, 0); await pollSlow(); return secVoice(box); }
    };
  }
  function secCharacter(box) {
    const cur = V().persona || "tactical", name = S.state?.settings?.assistant?.user_name || "";
    box.innerHTML = `<div class="grid g-side">${card("Характер", "user", `<div class="grid g2">${PERSONAS.map(([k, n, d]) => `<button class="opt" data-persona="${k}" aria-pressed="${cur === k}"><span><b>${esc(n)}</b><small>${esc(d)}</small></span></button>`).join("")}</div>`)}
      <div class="grid">${card("Как вас зовут", "user", `<form class="line" id="nmForm"><input id="nm" type="text" maxlength="40" value="${esc(name)}" placeholder="Ваше имя" aria-label="Имя"><button class="btn">Сохранить</button></form>`)}
      ${card("Свой характер", "note", `<textarea id="cp" rows="5" placeholder="Например: ты мой спокойный помощник по учёбе, объясняешь просто и с примерами.">${esc(V().custom_persona || "")}</textarea><div style="margin-top:8px"><button class="btn" id="cpSave">Сохранить и включить</button></div>`)}
      ${card("Приветствие", "sun", `${set("Отчёт при запуске", "дела, погода, сообщения", swSet("v3", "startup_report", V().startup_report !== false, "Отчёт при запуске"))}`)}</div></div>`;
    $("#nmForm").onsubmit = async (e) => { e.preventDefault(); await setting("assistant", "user_name", $("#nm").value.trim()); toast("Запомнил"); };
    $("#cpSave").onclick = async () => { await api("/api/persona", "POST", { custom_persona: $("#cp").value.trim(), persona: "custom" }); await pollSlow(); toast("Свой характер включён"); secCharacter(box); };
    box.onclick = async (e) => { const b = e.target.closest("[data-persona]"); if (!b) return; await api("/api/persona", "POST", { persona: b.dataset.persona }); await pollSlow(); toast("Характер сменён"); secCharacter(box); };
  }
  async function secModes(box) {
    let p = {}; try { p = await api("/api/profiles"); } catch { /* none */ }
    const ids = Object.keys(p.profiles || {}), cur = p.effective || p.active, sel = ST.mode && p.profiles?.[ST.mode] ? ST.mode : cur;
    const pr = p.profiles?.[sel] || {}, feats = p.features || {};
    const steps = (pr.actions || []).map((a) => typeof a === "string" ? { target: a } : a);
    box.innerHTML = `<div class="grid g-side"><div class="grid">${card("Режимы", "bolt", `<div class="grid g3">${ids.map((id) => { const x = p.profiles[id]; return `<button class="model" data-pick="${id}" style="cursor:pointer;text-align:left;${id === sel ? "border-color:var(--a)" : ""}"><b>${esc(x.icon || "")} ${esc(x.title)}</b><span class="small ${id === cur ? "" : "muted"}">${id === cur ? "включён" : "выключен"}</span></button>`; }).join("")}</div>
        <div class="line" style="margin-top:12px"><button class="btn pri" data-act="${sel}" ${sel === cur ? "disabled" : ""}>Включить «${esc(pr.title || "")}»</button>${set("Игровой режим сам", "когда запускается игра", `<label class="sw"><input type="checkbox" id="autoGame" ${p.auto_game !== false ? "checked" : ""} aria-label="Игровой режим сам"><span></span></label>`)}</div>`)}
      ${card(`Что открывает «${esc(pr.title || "")}»`, "rocket", steps.length ? `<div class="rows">${steps.map((s, i) => `<div class="row"><span class="tag">${i + 1}</span><span class="grow">${esc(s.target)}</span>${s.delay ? `<span class="tag">через ${s.delay} с</span>` : ""}${s.volume != null ? `<span class="tag">громкость ${s.volume}</span>` : ""}${s.window ? `<span class="tag a">${{ max: "весь экран", left: "слева", right: "справа", min: "свёрнуто" }[s.window] || s.window}</span>` : ""}</div>`).join("")}</div>` : empty("Ничего", `Голосом: «в режим ${(pr.title || "").toLowerCase()} добавь Steam через 5 секунд на весь экран»`))}</div>
      ${card("Что включено в этом режиме", "gear", Object.entries(feats).map(([k, f]) => set(f.title, f.hint, `<label class="sw"><input type="checkbox" data-feat="${k}" ${pr.features?.[k] ? "checked" : ""} aria-label="${esc(f.title)}"><span></span></label>`)).join(""))}</div>`;
    box.onclick = async (e) => {
      const pk = e.target.closest("[data-pick]"); if (pk) { ST.mode = pk.dataset.pick; return secModes(box); }
      const a = e.target.closest("[data-act]"); if (a) { const r = await api("/api/profiles/activate", "POST", { id: a.dataset.act }); toast(r.message || "Режим включён"); await pollSlow(); return secModes(box); }
    };
    $$("[data-feat]", box).forEach((c) => c.onchange = () => api("/api/profiles/update", "POST", { id: sel, feature: c.dataset.feat, value: c.checked }));
    $("#autoGame").onchange = (e) => api("/api/profiles/auto_game", "POST", { value: e.target.checked }).then(() => toast("Сохранено"));
  }
  function secKeys(box) {
    const k = V().keys || {}, c = V().cloud || {};
    const KEYS = [["groq", "Groq", "Речь, ответы, поиск в интернете, зрение. Бесплатно.", "https://console.groq.com/keys"], ["gemini", "Gemini", "Запасной мозг и зрение. Бесплатно.", "https://aistudio.google.com/apikey"],
      ["openrouter", "OpenRouter", "Сотни моделей по одному ключу.", "https://openrouter.ai/keys"], ["mistral", "Mistral", "", "https://console.mistral.ai/api-keys"], ["deepseek", "DeepSeek", "", "https://platform.deepseek.com/api_keys"],
      ["openai", "OpenAI", "ChatGPT.", "https://platform.openai.com/api-keys"], ["xai", "xAI Grok", "", "https://console.x.ai/"], ["anthropic", "Anthropic Claude", "", "https://console.anthropic.com/"]];
    box.innerHTML = `<div class="grid g-side">${card("Ключи", "key", `<p class="note">Хранятся в диспетчере учётных данных Windows и не показываются обратно.</p>${KEYS.map(([id, n, d, url]) => `<div class="set"><div class="lb"><b>${esc(n)} <span class="tag ${k[id] ? "ok" : ""}">${k[id] ? "сохранён" : "нет"}</span></b><small>${esc(d)} <a href="${url}" target="_blank" rel="noopener">Где взять</a></small></div><div class="ct"><input type="password" data-key="${id}" placeholder="вставьте ключ" style="width:220px" aria-label="Ключ ${esc(n)}"><button class="btn sm" data-save="${id}">Сохранить</button>${k[id] ? `<button class="btn sm ghost" data-clear="${id}" title="Удалить ключ">${svg("x")}</button>` : ""}</div></div>`).join("")}`)}
      ${card("Облако", "globe", `${set("Облачный мозг", "выключите, чтобы всё работало только на ноутбуке", swSet("cloud", "enabled", c.enabled !== false, "Облако"))}
        ${set("Отвечает первым", "", `<select id="prefer" aria-label="Кто отвечает первым"><option value="">Groq (бесплатно)</option>${["openrouter", "mistral", "deepseek", "openai", "xai", "anthropic"].filter((x) => k[x]).map((x) => `<option value="${x}" ${c.prefer === x ? "selected" : ""}>${x}</option>`).join("")}</select>`)}
        <div class="kv"><span>Последний ответ</span><b>${esc(c.model || "—")}${c.ms ? ` · ${num(c.ms)} мс` : ""}</b></div>${c.error ? `<p class="note" style="color:var(--bad)">${esc(c.error)}</p>` : ""}`)}
      ${card("Jarvis Cloud 24/7", "globe", `<p class="note">Сервер на VPS держит команды, пока ноутбук выключен, и шлёт карточки подтверждения в Telegram. Адрес — в config.toml, раздел [cloud_node]; инструкция — cloud_core/README.md.</p>
        <div class="kv"><span>Связь</span><b id="cnState">проверяю…</b></div>
        <div class="set"><div class="lb"><b>Токен ноды</b><small>NODE_TOKEN из .env облака; хранится в диспетчере учётных данных</small></div><div class="ct"><input type="password" id="cnTok" placeholder="вставьте токен" style="width:220px" aria-label="Токен ноды Jarvis Cloud" autocomplete="off"><button class="btn sm" id="cnSave">Сохранить</button></div></div>`)}</div>`;
    api("/api/cloud/status").then((r) => { const el = $("#cnState"); if (el) el.textContent = !r.configured ? "не настроено ([cloud_node] url)" : !r.running ? "нода не запущена" : r.online ? `на связи · выполнено ${r.done}, не выполнено ${r.failed}` : `нет связи (${r.error || "повторяю"})`; }).catch(() => { const el = $("#cnState"); if (el) el.textContent = "модуль облака не загружен"; });
    box.onclick = async (e) => {
      if (e.target.closest("#cnSave")) { const v = $("#cnTok").value.trim(); if (!v) return; const r = await api("/api/cloud/connect", "POST", { token: v }).catch((er) => ({ message: er.message })); $("#cnTok").value = ""; toast(r.message || "Сохранено"); return secKeys(box); }
      const s = e.target.closest("[data-save]"); if (s) { const v = $(`[data-key="${s.dataset.save}"]`).value.trim(); if (!v) return; await busy(s, async () => { const r = await api("/api/keys", "POST", { name: s.dataset.save, value: v }); toast(r.message); }); await pollSlow(); pollGroq(); return secKeys(box); }
      const c2 = e.target.closest("[data-clear]"); if (c2 && await ask({ title: "Удалить ключ?", yes: "Удалить", danger: true })) { await api("/api/keys", "POST", { name: c2.dataset.clear, value: "" }); await pollSlow(); return secKeys(box); }
    };
    $("#prefer").onchange = (e) => setting("cloud", "prefer", e.target.value).then(() => toast("Сохранено"));
  }
  function secLook(box) {
    const plus = S.plus || {}, ui = V().ui || {};
    box.innerHTML = `<div class="grid g2">${card("Цвет", "sun", `<div class="swatches">${ACCENTS.map((a) => `<button class="swatch" data-acc="${a.id}" style="background:${a.a}" aria-pressed="${PREFS.accent === a.id}" title="${esc(a.name)}" aria-label="${esc(a.name)}"></button>`).join("")}</div>
        ${set("Ядро", "глобус с материками или сфера", seg([["globe", "Глобус"], ["sphere", "Сфера"]], PREFS.core, "data-core"))}`)}
      ${card("Фон", "image", `${set("Эффект", "за карточками", seg([["", "Нет"], ["snow", "Снег"], ["stars", "Звёзды"]], plus.fx || "", "data-fx"))}
        ${set("Непрозрачность окна", `${plus.opacity || 100}%`, `<div style="width:180px">${range("opa", 40, 100, plus.opacity || 100, "Непрозрачность")}</div>`)}
        ${set("Картинка или видео", ui.bg?.url ? "выбрано" : "нет", `<label class="btn sm">${svg("image")}Выбрать<input type="file" id="bgFile" accept="image/*,video/mp4,video/webm" hidden></label>${ui.bg?.url ? `<button class="btn sm ghost" id="bgDel">Убрать</button>` : ""}`)}`)}
      ${card("Мини-капсула", "bolt", `<p class="note">Маленькая полоска поверх окон и игр (Ctrl+Alt+Space).</p>${set("Вид", "", seg(CAPS, ui.capsule_style || "wave", "data-cap"))}${set("Появляется сама", "когда вы зовёте Джарвиса", swSet("ui", "capsule_auto", ui.capsule_auto !== false, "Капсула сама"))}<button class="btn sm" id="capShow">Показать капсулу</button>`)}
      ${card("Главная", "home", `<p class="note">Раскладка, глобус, его форма и размер, виджеты и их порядок — в студии «Персонализация» на главной.</p><button class="btn pri" id="toStudio">${svg("star")}Открыть Персонализацию</button>`)}</div>`;
    bindRange(box);
    box.onclick = async (e) => {
      const a = e.target.closest("[data-acc]"); if (a) { PREFS.accent = a.dataset.acc; savePrefs(); applyAccent(); setting("ui", "accent", ACCENTS.find((x) => x.id === a.dataset.acc).a); return secLook(box); }
      const c = e.target.closest("[data-core]"); if (c) { PREFS.core = c.dataset.core; savePrefs(); applyAccent(); return secLook(box); }
      const f = e.target.closest("[data-fx]"); if (f) { const r = await api("/api/ui/look", "POST", { fx: f.dataset.fx }); S.plus = { ...(S.plus || {}), ...r }; applyFx(r.fx); return secLook(box); }
      const cp = e.target.closest("[data-cap]"); if (cp) { await setting("ui", "capsule_style", cp.dataset.cap); await pollSlow(); return secLook(box); }
    };
    $("#opa").onchange = async (e) => { const r = await api("/api/ui/look", "POST", { opacity: Number(e.target.value) }); S.plus = { ...(S.plus || {}), ...r }; toast(`Непрозрачность ${r.opacity}%`); };
    $("#capShow").onclick = () => api("/api/capsule", "POST");
    $("#toStudio").onclick = () => { JV.go("home"); setTimeout(() => JV.openStudio(), 50); };
    $("#bgFile").onchange = async (e) => { const file = e.target.files[0]; if (!file) return; const fd = new FormData(); fd.append("file", file); const r = await fetch("/api/bg", { method: "POST", body: fd, headers: { "X-Jarvis": "1" } }); toast(r.ok ? "Фон сохранён" : "Не получилось"); await pollSlow(); JV.applyBackground(); secLook(box); };
    const bd = $("#bgDel"); if (bd) bd.onclick = async () => { await fetch("/api/bg", { method: "DELETE", headers: { "X-Jarvis": "1" } }); await pollSlow(); JV.applyBackground(); secLook(box); };
  }
  async function secSystem(box) {
    const perf = V().performance || {}, city = V().weather?.city || "";
    box.innerHTML = `<div class="grid g2">${card("Общее", "gear", `${set("Город для погоды", "", `<input type="text" id="city" value="${esc(city)}" style="width:200px" aria-label="Город">`)}
        ${set("Не беспокоить в играх", "молчит и освобождает видеопамять", swSet("performance", "game_mode", perf.game_mode !== false, "Игровой режим"))}
        ${set("Знакомство", "пройти первые шаги заново", `<button class="btn sm" id="onb">Открыть</button>`)}
        ${set("Проверка компьютера", "всё ли готово для Джарвиса", `<button class="btn sm" id="setupChk">Проверить</button>`)}
        <div id="studyRow"></div>`)}
      ${card("Данные", "folder", `${set("Папка Джарвиса", "история, заметки и настройки лежат в data — только на этом компьютере", `<button class="btn sm" id="openData">Открыть</button>`)}
        ${set("Перезагрузить навыки", "после добавления плагина", `<button class="btn sm" id="reload">Перезагрузить</button>`)}
        <div id="setupOut"></div>`)}</div>`;
    $("#city").onchange = (e) => setting("weather", "city", e.target.value.trim()).then(() => toast("Город сохранён"));
    // the public version studies this computer (programs, games, browser, file names) so Jarvis fits its owner
    const study = async () => {
      let st; try { st = await api("/api/personalize"); } catch { return; }
      const r = st.result, row = $("#studyRow"); if (!row) return;
      const info = st.running ? `Изучаю: ${st.step || "…"}` : r ? `Программ ${r.programs}, игр ${r.games}, файлов ${r.files}` : st.studied ? "изучен" : "ещё не изучен";
      row.innerHTML = set("Изучение компьютера", info, `<button class="btn sm" id="studyGo" ${st.running ? "disabled" : ""}>Изучить заново</button>`);
      $("#studyGo").onclick = async () => { await api("/api/personalize", "POST", {}); toast("Изучаю компьютер, минута-две"); setTimeout(study, 900); };
      if (st.running) setTimeout(study, 1500);
    };
    study();
    $("#onb").onclick = () => JVSetup.open();
    $("#openData").onclick = () => api("/api/open-folder", "POST", {}).catch((e) => toast(e.message));
    $("#reload").onclick = (e) => busy(e.currentTarget, async () => { const r = await api("/api/reload", "POST"); toast(r.message || "Навыки перезагружены"); });
    $("#setupChk").onclick = (e) => busy(e.currentTarget, async () => {
      const r = await api("/api/setup"), checks = r.items || [];
      const tagOf = (st) => st === "ok" ? ["ok", "ок"] : st === "warn" ? ["warn", "внимание"] : st === "missing" ? ["bad", "нет"] : ["", st];
      $("#setupOut").innerHTML = `<div class="section-t">${esc(r.summary || "Проверка")}</div><div class="rows">${checks.map((c) => { const [cl, t] = tagOf(c.status); return `<div class="row"><span class="tag ${cl}">${t}</span><div class="grow"><span class="t">${esc(c.title)}</span><span class="s">${esc(c.detail || "")}${c.fix && c.status !== "ok" ? " · " + esc(c.fix) : ""}</span></div></div>`; }).join("") || empty("Всё в порядке")}</div>
        ${(r.auto_ids || []).length ? `<button class="btn pri" id="fixAll" style="margin-top:10px">Установить: ${esc(r.auto_names.join(", "))}</button>` : ""}`;
      const fx = $("#fixAll"); if (fx) fx.onclick = (ev) => busy(ev.currentTarget, async () => { if (!(await ask({ title: "Установить недостающее?", text: r.auto_names.join(", "), yes: "Установить" }))) return; await api("/api/setup/run", "POST", { confirm: true, ids: r.auto_ids }); toast("Устанавливаю в фоне"); });
    });
  }
  function renderSettings(el) {
    subtabs(el, [["voice", "Голос"], ["character", "Характер"], ["modes", "Режимы"], ["keys", "Ключи и облако"], ["look", "Внешний вид"], ["system", "Система"]], ST.sub, (k) => { ST.sub = k; el.innerHTML = ""; renderSettings(el); });
    const box = document.createElement("div"); el.appendChild(box);
    ({ voice: secVoice, character: secCharacter, modes: secModes, keys: secKeys, look: secLook, system: secSystem })[ST.sub](box);
    el.onchange = async (e) => {
      const s = e.target.closest("[data-set]"); if (!s) return;
      const [section, key] = s.dataset.set.split("|");
      if (section === "v3") await api("/api/persona", "POST", { [key]: s.checked }); else await setting(section, key, s.checked);
      toast("Сохранено"); pollSlow();
    };
  }
  tab({ id: "settings", title: "Настройки", sub: "Голос, характер, режимы, ключи, внешний вид", icon: "gear", render: renderSettings });

  /* ====================================================================== FIRST RUN */
  const ONB = { step: 0, persona: "tactical", cloud: true, city: "", study: null, hasStudy: false };
  window.JVSetup = {
    async open() {
      try { await api("/api/personalize"); ONB.hasStudy = true; } catch { ONB.hasStudy = false; }    // only the public version studies the PC
      ONB.step = 0; draw(); const d = $("#dlg"); if (!d.open) d.showModal();
    },
  };
  const STEPS = () => ["Голос", "Характер и цвет", "Как работать", ...(ONB.cloud ? ["Ключи и облако"] : []), "Ваш город", ...(ONB.hasStudy ? ["Ваш компьютер"] : [])];
  function studyHtml() {
    const st = ONB.study;
    if (st && st.running) return `<p class="note"><b>Изучаю: ${esc(st.step || "начинаю")}…</b> Готово: ${esc((st.done || []).join(", ") || "пока ничего")}.</p>`;
    if (st && st.result) { const r = st.result; return `<p class="note"><b>Готово.</b> Программ: ${r.programs}${r.games ? `, игр: ${r.games}` : ""}${r.files ? `, файлов: ${r.files}` : ""}.</p>`; }
    return `<button class="btn pri" id="study">Изучить компьютер</button>`;
  }
  function draw() {
    const d = $("#dlg"), s = ONB.step, steps = STEPS(), last = steps.length - 1, enrolled = !!V().voice_enrolled;
    const nm = steps[s];
    let body = "";
    if (nm === "Голос") body = `<p class="muted">Джарвис будет слушать только вас. Нажмите и прочитайте вслух несколько предложений (около 20 секунд): он запомнит ваш голос.</p>
      <p class="note" style="background:var(--bg-2);padding:12px;border-radius:10px">«Привет, Джарвис. Меня зовут… Я хочу, чтобы ты помогал мне с делами, учёбой и компьютером. Слушай только мой голос.»</p>
      <button class="btn pri" id="onbVoice" ${enrolled ? "disabled" : ""}>${svg("mic")}${enrolled ? "Голос запомнен" : "Записать голос"}</button>`;
    if (nm === "Характер и цвет") body = `<p class="muted">Как ему говорить?</p><div class="grid g2">${PERSONAS.slice(0, 6).map(([k, n, x]) => `<button class="opt" data-op="${k}" aria-pressed="${ONB.persona === k}"><span><b>${esc(n)}</b><small>${esc(x)}</small></span></button>`).join("")}</div>
      <p class="muted" style="margin-top:12px">Цвет</p><div class="swatches">${ACCENTS.map((a) => `<button class="swatch" data-oacc="${a.id}" style="background:${a.a}" aria-pressed="${PREFS.accent === a.id}" aria-label="${esc(a.name)}"></button>`).join("")}</div>`;
    if (nm === "Как работать") body = `<button class="opt" data-ocl="1" aria-pressed="${ONB.cloud}"><span><b>С облаком Groq (рекомендуется)</b><small>Быстро понимает речь и отвечает, ищет в интернете. Нужен бесплатный ключ — во вкладке «Groq».</small></span></button>
      <button class="opt" data-ocl="0" aria-pressed="${!ONB.cloud}"><span><b>Без интернета</b><small>Всё на этом ноутбуке. Медленнее, зато ничего никуда не уходит.</small></span></button>`;
    if (nm === "Ключи и облако") body = `<p class="muted">Всё необязательно — можно пропустить и добавить потом в Настройках → «Ключи и облако». Ключи уходят прямо в Диспетчер учётных данных Windows: в файлы, историю и логи они не попадают.</p>
      <label class="muted small" for="onbGroq">Ключ Groq (бесплатно: console.groq.com/keys)</label>
      <div style="display:flex;gap:8px;margin:4px 0 12px"><input id="onbGroq" type="password" autocomplete="off" spellcheck="false" placeholder="gsk_…" style="flex:1"><button class="btn" id="onbGroqSave">Сохранить</button></div>
      <label class="muted small" for="onbNode">Токен ноды Jarvis Cloud (если облако 24/7 уже развёрнуто)</label>
      <div style="display:flex;gap:8px;margin-top:4px"><input id="onbNode" type="password" autocomplete="off" spellcheck="false" placeholder="NODE_TOKEN из .env облака" style="flex:1"><button class="btn" id="onbNodeSave">Сохранить</button></div>
      <p class="note" id="onbKeysOut"></p>`;
    if (nm === "Ваш город") body = `<p class="muted">Для погоды и утренней сводки.</p><input id="onbCity" type="text" maxlength="40" placeholder="Москва, Ташкент, Алматы…" value="${esc(ONB.city)}" aria-label="Город">`;
    if (nm === "Ваш компьютер") body = `<p class="muted">Джарвис один раз изучит компьютер — программы, игры, браузер, имена файлов, — чтобы открывать то, что есть именно у вас. Файлы не читаются, ничего не уходит в интернет.</p><div id="studyBox">${studyHtml()}</div>`;
    d.innerHTML = `<div class="steps">${steps.map((_, i) => `<i class="${i <= s ? "on" : ""}"></i>`).join("")}</div><h3>Знакомство · ${s + 1} из ${steps.length}: ${steps[s]}</h3><p class="faint small">Всё можно поменять в настройках.</p>${body}
      <div class="acts">${s ? `<button class="btn" id="onbBack">Назад</button>` : ""}${s === 0 && !enrolled ? `<button class="btn ghost" id="onbSkip">Пропустить</button>` : ""}<button class="btn pri" id="onbNext" ${s === 0 && !enrolled ? "disabled" : ""}>${s === last ? "Готово" : "Дальше"}</button></div>`;
    d.onclick = async (e) => {
      if (e.target.closest("#onbBack")) { ONB.step--; return draw(); }
      if (e.target.closest("#onbSkip")) { ONB.step++; return draw(); }
      if (e.target.closest("#onbNext")) return next();
      if (e.target.closest("#onbVoice")) { await api("/api/voice/enroll", "POST").catch((er) => toast(er.message)); toast("Читайте текст вслух"); const iv = setInterval(async () => { await pollSlow(); if (V().voice_enrolled) { clearInterval(iv); draw(); } }, 2000); setTimeout(() => clearInterval(iv), 60000); return; }
      const p = e.target.closest("[data-op]"); if (p) { ONB.persona = p.dataset.op; return draw(); }
      const a = e.target.closest("[data-oacc]"); if (a) { PREFS.accent = a.dataset.oacc; savePrefs(); applyAccent(); return draw(); }
      const c = e.target.closest("[data-ocl]"); if (c) { ONB.cloud = c.dataset.ocl === "1"; return draw(); }
      if (e.target.closest("#onbGroqSave")) { const v = $("#onbGroq").value.trim(); if (!v) return; const r = await api("/api/keys", "POST", { name: "groq", value: v }).catch((er) => ({ message: er.message })); $("#onbGroq").value = ""; $("#onbKeysOut").textContent = r.message || "Сохранено"; pollGroq(); return; }
      if (e.target.closest("#onbNodeSave")) { const v = $("#onbNode").value.trim(); if (!v) return; const r = await api("/api/cloud/connect", "POST", { token: v }).catch((er) => ({ message: er.message })); $("#onbNode").value = ""; $("#onbKeysOut").textContent = r.message || "Сохранено"; return; }
      if (e.target.closest("#study")) { await api("/api/personalize", "POST", {}).catch((er) => toast(er.message)); ONB.study = { running: true, done: [] }; $("#studyBox").innerHTML = studyHtml();
        const iv = setInterval(async () => { try { ONB.study = await api("/api/personalize"); } catch { return; } const b = $("#studyBox"); if (b) b.innerHTML = studyHtml(); if (!ONB.study.running) clearInterval(iv); }, 1200); }
    };
    const city = $("#onbCity"); if (city) city.oninput = () => { ONB.city = city.value; };
  }
  async function next() {
    const s = ONB.step, last = STEPS().length - 1, nm = STEPS()[s];
    if (nm === "Характер и цвет") await api("/api/persona", "POST", { persona: ONB.persona }).catch(() => {});
    if (nm === "Как работать") await setting("cloud", "enabled", ONB.cloud).catch(() => {});
    if (nm === "Ваш город" && ONB.city.trim()) await setting("weather", "city", ONB.city.trim()).catch(() => {});
    if (s < last) { ONB.step++; return draw(); }
    await setting("ui", "onboarded", true).catch(() => {});
    await api("/api/setup/done", "POST", {}).catch(() => {});
    $("#dlg").close(); toast("Готово! Скажите «Джарвис, что ты умеешь?»"); pollSlow();
  }

  /* ====================================================================== PRESENTATION
   * The server keeps the position (deck, slide, language, auto reading); the screen shows it and sends button presses. */
  const SL = { st: null, key: "", content: "", timer: 0, busy: false, raf: 0 };
  async function op(name, extra = {}) {
    if (SL.busy && name !== "stop") return;
    SL.busy = true;
    try { const r = await api("/api/hud/action", "POST", { kind: "show", op: name, ...extra }); if (r.show) apply(r.show); return r; }
    catch (e) { toast(e.message); } finally { SL.busy = false; }
  }
  function stageEl() {
    let st = $("#stage");
    if (!st) {
      st = document.createElement("div"); st.id = "stage"; st.className = "stage"; st.hidden = true;
      st.innerHTML = `<canvas class="stage-bg" aria-hidden="true"></canvas><div class="progress"></div><header></header><div class="body"></div><div class="caption" aria-live="polite"></div><footer></footer>`;
      document.body.appendChild(st);
      st.addEventListener("click", onStageClick);
      st.addEventListener("pointermove", (e) => {               // the card under the pointer leans toward it
        const c = e.target.closest(".stage .card, .stage .stat, .stage .col, .stage .flow > div, .stage .say"), prev = SL.tilt;
        if (prev && prev !== c) { prev.style.removeProperty("--rx"); prev.style.removeProperty("--ry"); }
        SL.tilt = c || null; if (!c) return;
        const r = c.getBoundingClientRect(), x = (e.clientX - r.left) / r.width - 0.5, y = (e.clientY - r.top) / r.height - 0.5;
        c.style.setProperty("--ry", `${(x * 14).toFixed(1)}deg`); c.style.setProperty("--rx", `${(-y * 14).toFixed(1)}deg`);
      }, { passive: true });
      document.addEventListener("keydown", (e) => {
        if (st.hidden) return;
        if (e.key === "Escape") { e.preventDefault(); op("stop"); }
        else if (e.key === "ArrowRight" || e.key === "PageDown") { e.preventDefault(); op("next"); }
        else if (e.key === "ArrowLeft" || e.key === "PageUp") { e.preventDefault(); op("prev"); }
        else if (e.key === " " && !e.target.closest("button,input")) { e.preventDefault(); op(SL.st?.auto ? "pause" : "play"); }
      });
    }
    return st;
  }
  function apply(st) {
    SL.st = st; const el = stageEl();
    if (!st || !st.active) { if (!el.hidden) { el.hidden = true; if (document.fullscreenElement) document.exitFullscreen().catch(() => {}); } clearInterval(SL.timer); SL.timer = 0; SL.key = ""; return; }
    if (el.hidden) { el.hidden = false; SL.content = ""; bg(); }
    if (!SL.timer) SL.timer = setInterval(() => { if (!document.hidden) sync(); }, 800);
    const key = `${st.deck}|${st.lang}|${st.i}|${st.auto}|${st.total}`;
    if (key !== SL.key) { SL.key = key; render(); }
  }
  async function sync() { try { apply(await api("/api/show")); } catch { /* next time */ } }
  function body(x, lang) {
    const pts = (a) => (a || []).length ? `<ul class="pts">${a.map((p, i) => `<li style="--d:${i}">${esc(p)}</li>`).join("")}</ul>` : "";
    const head = `<div class="kick">${esc(x.kicker || x.title || "")}</div><h2>${esc(x.big || "")}</h2>`;
    const cards = (a) => `<div class="cards">${(a || []).map((c, i) => `<div class="card" style="--d:${i}"><span class="ic" style="color:var(--a)">${svg(c.i || "star")}</span><b>${esc(c.t)}</b><span>${esc(c.d)}</span></div>`).join("")}</div>`;
    const stats = (a) => `<div class="stats">${(a || []).map((c, i) => `<div class="stat card" style="--d:${i}"><b data-count="${Number(c.v) || 0}">0</b><span>${esc(c.l)}</span></div>`).join("")}</div>`;
    switch (x.kind) {
      case "title": case "end": return `<div class="lay"><div class="kick">${esc(x.kicker || "")}</div><h2 class="hero" aria-label="${esc(x.big)}">${[...String(x.big)].map((ch, k) => `<i class="ch" style="--k:${k}" aria-hidden="true">${ch === " " ? "&nbsp;" : esc(ch)}</i>`).join("")}</h2><p class="lead">${esc(x.sub || "")}</p>${pts(x.points)}</div>`;
      case "problem": return `<div class="lay">${head}<div class="flow">${(x.points || []).map((p, i) => `<div style="--d:${i}"><b>${String(i + 1).padStart(2, "0")}</b>${esc(p)}</div>`).join("")}</div><p class="lead">${lang === "ja" ? "＝ 毎日、何時間も" : lang === "en" ? "= hours, every day" : "= часы каждый день"}</p></div>`;
      case "quote": return `<div class="lay">${head}<p class="lead" style="font-size:clamp(22px,2.6vw,36px);color:var(--text)">«${esc(x.sub || "")}»</p></div>`;
      case "features": case "emotions": return `<div class="lay">${head}${cards(x.items)}</div>`;
      case "dialog": return `<div class="lay">${head}<div class="talk">${(x.dialog || []).map(([who, t], i) => `<div class="bub ${who === "you" ? "you" : "jv"}" style="--d:${i}"><span class="who">${who === "you" ? (lang === "ja" ? "あなた" : lang === "en" ? "You" : "Вы") : "Jarvis"}</span>${esc(t)}</div>`).join("")}</div></div>`;
      case "compare": return `<div class="lay">${head}<div class="cmp"><div class="col old" style="--d:0"><b>${esc(x.left?.title || "")}</b>${(x.left?.points || []).map((p) => `<span>✕ ${esc(p)}</span>`).join("")}</div><div class="col new" style="--d:1"><b>${esc(x.right?.title || "")}</b>${(x.right?.points || []).map((p) => `<span>✓ ${esc(p)}</span>`).join("")}</div></div></div>`;
      case "pipeline": return `<div class="lay">${head}<div class="flow">${(x.steps || []).map((p, i) => `<div style="--d:${i}"><b>${i + 1}</b>${esc(p)}<div class="muted small">${esc((x.points || [])[i] || "")}</div></div>`).join("")}</div></div>`;
      case "cycle": return `<div class="lay">${head}<div class="flow">${(x.cycle || []).map((p, i) => `<div style="--d:${i}"><b>↻</b>${esc(p)}</div>`).join("")}</div>${stats(x.stats)}</div>`;
      case "security": return `<div class="lay">${head}${pts(x.points)}</div>`;
      case "layers": return `<div class="lay">${head}<div class="flow stack3d" style="flex-direction:column">${(x.layers || []).map((p, i) => { const [a, b] = String(p).split(/\s·\s|・/); return `<div style="--d:${i}"><b style="font-size:18px">${esc(a)}</b><span class="muted">${esc(b || "")}</span></div>`; }).join("")}</div></div>`;
      case "stats": return `<div class="lay">${head}${stats(x.stats)}</div>`;
      case "orbit": {
        const it = (x.items || []).slice(0, 10), n = it.length || 1;
        return `<div class="lay">${head}<div class="orbit" style="--n:${n}"><div class="tilt"><div class="ring">${it.map((c, i) => `<div class="it" style="--a:${(i * 360 / n).toFixed(1)}deg"><div class="in"><span class="ic">${svg(c.i || "star")}</span><b>${esc(c.t)}</b><small>${esc(c.d)}</small></div></div>`).join("")}</div></div><div class="ocore"><span>${esc(x.title || "Jarvis")}</span></div></div></div>`;
      }
      case "multitask": return `<div class="lay">${head}<div class="mt"><div class="desk" aria-hidden="true">${(x.windows || []).slice(0, 4).map((w, i) => `<div class="win" style="--w:${i}"><i></i><i></i><i></i><span>${esc(w)}</span></div>`).join("")}</div><div class="say-list">${(x.phrases || []).map((p, i) => `<div class="say" style="--d:${i}">${svg("mic")}<span>${esc(p)}</span></div>`).join("")}</div></div></div>`;
      case "demo": return `<div class="lay">${head}<div class="flow">${(x.phrases || []).map((p, i) => `<div style="--d:${i}">${svg("mic")} ${esc(p)}</div>`).join("")}</div></div>`;
      default: return `<div class="lay">${head}${pts(x.points)}</div>`;
    }
  }
  function render() {
    const el = stageEl(), s = SL.st || {}, x = s.slide || {}, slides = s.slides || [];
    el.lang = s.lang === "ja" ? "ja" : s.lang === "en" ? "en" : "ru";
    el.querySelector("header").innerHTML = `${seg([["about", "О Джарвисе"], ["report", "Отчёт за месяц"]], s.deck, "data-deck")}${seg([["ru", "RU"], ["en", "EN"], ["ja", "JA"]], s.lang, "data-sl")}
      <span style="flex:1"></span><span class="faint mono">JARVIS · ${(s.i || 0) + 1}/${s.total || 0}</span><button class="btn sm" data-st="audio">Аудиофайл</button><button class="btn sm" data-st="close">${svg("x")}Выйти</button>`;
    const ck = `${s.deck}|${s.lang}|${s.i}`;
    if (SL.content !== ck) {
      SL.content = ck; SL.at = performance.now();
      const b = el.querySelector(".body"); b.innerHTML = body(x, s.lang);
      b.querySelectorAll("[data-count]").forEach((n) => { const to = Number(n.dataset.count) || 0, t0 = performance.now(); const f = (t) => { const k = Math.min(1, (t - t0) / 1300); n.textContent = Math.round(to * (1 - Math.pow(1 - k, 3))).toLocaleString("ru-RU"); if (k < 1) requestAnimationFrame(f); }; requestAnimationFrame(f); });
      const words = String(x.say || "").split(s.lang === "ja" ? /(?<=[、。！？])/ : /\s+/).filter(Boolean);
      el.querySelector(".caption").innerHTML = words.map((w) => `<span>${esc(w)}</span>`).join(s.lang === "ja" ? "" : " ");
      SL.words = words.length; SL.est = Math.max(3, String(x.say || "").length * (s.lang === "ja" ? 0.16 : 0.062));
      el.querySelector(".progress").style.width = `${((s.i || 0) + 1) / (s.total || 1) * 100}%`;
    }
    el.querySelector("footer").innerHTML = `<button class="btn" data-st="prev" ${s.i <= 0 ? "disabled" : ""}>${svg("left")}Назад</button>
      <div class="dots">${slides.map((sl, i) => `<button class="${i <= s.i ? "on" : ""}" data-go="${i}" aria-label="Слайд ${i + 1}"></button>`).join("")}</div>
      <button class="btn" data-st="say">${svg("volume")}Сказать вслух</button><button class="btn ${s.auto ? "" : "pri"}" data-st="auto">${s.auto ? "Пауза" : "Автопоказ с голосом"}</button><button class="btn pri" data-st="next" ${s.i >= (s.total || 1) - 1 ? "disabled" : ""}>Дальше${svg("right")}</button>`;
  }
  function bg() {
    const loop = (t) => {
      const el = $("#stage"); if (!el || el.hidden) { SL.raf = 0; return; }
      SL.raf = requestAnimationFrame(loop);
      const c = el.querySelector(".stage-bg"), dpr = Math.min(1.5, devicePixelRatio || 1), w = Math.round(c.clientWidth * dpr), h = Math.round(c.clientHeight * dpr);
      if (c.width !== w || c.height !== h) { c.width = w; c.height = h; }
      if (window.Stage3D) Stage3D.draw(c, t, JV.accent().rgb, SL.st?.slide?.kind || "title");
      else if (t - (SL.bgT || 0) > 40 && window.JarvisCore?.earth) { SL.bgT = t; JarvisCore.earth(c, t, JV.accent().rgb); }
      if (SL.st?.auto && SL.words) { const n = Math.floor(Math.min(1, (performance.now() - SL.at) / 1000 / SL.est) * SL.words); el.querySelectorAll(".caption span").forEach((sp, i) => sp.classList.toggle("on", i < n)); }
    };
    if (!SL.raf) SL.raf = requestAnimationFrame(loop);
  }
  async function onStageClick(e) {
    const b = e.target.closest("[data-st],[data-sl],[data-deck],[data-go]"); if (!b) return;
    const s = SL.st || {};
    if (b.dataset.sl) return op("lang", { lang: b.dataset.sl });
    if (b.dataset.deck) return op("lang", { lang: s.lang || "ru", deck: b.dataset.deck });
    if (b.dataset.go) return op("go", { i: Number(b.dataset.go) });
    const a = b.dataset.st;
    if (a === "close") return op("stop");
    if (a === "prev" || a === "next" || a === "say") return op(a);
    if (a === "auto") return op(s.auto ? "pause" : "play");
    if (a === "audio") { toast("Готовлю аудиофайл всей презентации, это около минуты…"); const r = await op("audio", { lang: s.lang || "ru", deck: s.deck || "about" }); if (r?.file) { toast(r.reply || "Готово"); const l = document.createElement("a"); l.href = `/api/show/audio/${r.file}`; l.download = r.file; document.body.appendChild(l); l.click(); l.remove(); } }
  }
  window.JVStage = {
    sync,
    async open(deck = "") {
      const cur = SL.st;
      if (cur?.active && (!deck || deck === cur.deck)) apply(cur); else await op("start", { deck: deck || "about", lang: cur?.lang || "ru", auto: false });
      const el = stageEl(); if (!el.hidden && el.requestFullscreen && !document.fullscreenElement) el.requestFullscreen().catch(() => {});
    },
  };
})();
