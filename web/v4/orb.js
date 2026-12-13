/* Сфера-мозг Джарвиса в рабочем пространстве (web/v4).
   Режимы: «мозг» — 3D-нейросфера (/neural?embed=1, three.js лежит в проекте, интернет не нужен),
   «лёгкая» — сфера из классического окна (../v2/sphere.js), «выкл».
   Перенесено из классического окна: клик — слушать, двойной клик — мини-режим, полоса состояний,
   громкость голоса оживляет ядро, путь команды по нейронам, «Готово»/«Ошибка», в игре и в фоне — ни одного кадра.
   JVOrb.init({listen, stop}) · page(name) · status(s, online) · level(raw) · say(phase, text) · game(on) · mini(on) */
(() => {
  "use strict";
  const $ = (s, el = document) => el.querySelector(s);
  const KEY = "jv-orb";
  const prefs = Object.assign({ mode: "brain", neurons: 2, mini: false }, (() => { try { return JSON.parse(localStorage.getItem(KEY) || "{}"); } catch { return {}; } })());
  const save = () => { try { localStorage.setItem(KEY, JSON.stringify(prefs)); } catch { /* приватное окно */ } };
  const O = { frame: null, ready: false, timer: 0, at: 0, page: "home", st: "idle", game: false, fallback: false, hooks: {}, flashT: 0 };
  const SHOW_ON = new Set(["home", "assistant"]);
  // состояние Джарвиса → состояние сферы (как в классическом окне)
  const FROM = { starting: "idle", idle: "idle", listening: "idle", recording: "listening", taping: "listening", thinking: "thinking", executing: "thinking", speaking: "speaking", done: "done", error: "error", offline: "offline" };

  const zone = () => $("#orbZone"), host = () => $("#orb");
  const visible = () => SHOW_ON.has(O.page) && !prefs.mini && prefs.mode !== "off";

  function post(m) { if (O.ready && O.frame && O.frame.contentWindow) O.frame.contentWindow.postMessage(m, location.origin); }

  function mount() {
    clearTimeout(O.timer);
    O.ready = false; O.frame = null;
    const el = host(); if (!el) return;
    el.dataset.mode = prefs.mode;
    if (prefs.mode === "off") { el.replaceChildren(); return; }
    if (prefs.mode === "light" || O.fallback) { el.dataset.mode = "light"; if (window.JVSphere) JVSphere.mount(el); return; }
    const f = document.createElement("iframe");
    const tune = window.JVExt?.prefs?.().sphere || {};          // ext.js: свечение и скорость сферы
    f.src = `/neural?embed=1&neurons=${prefs.neurons}&glow=${tune.glow ?? 1}&speed=${tune.speed ?? 1}`;
    f.title = "Нейро-сфера Джарвиса"; f.setAttribute("tabindex", "-1"); f.setAttribute("aria-hidden", "true");
    O.frame = f;
    el.replaceChildren(f);
    O.timer = setTimeout(() => {               // 3D не запустилась (старая видеокарта, ошибка) — лёгкая сфера, без сохранения
      if (O.ready || O.frame !== f) return;
      O.fallback = true; mount();
      O.hooks.toast?.("3D-сфера не запустилась. Показываю лёгкую — выбор в Настройках → Сфера.", "info");
    }, 12000);
  }
  addEventListener("jv-sphere", (e) => post({ jv: "tune", glow: e.detail.glow, speed: e.detail.speed }));
  addEventListener("message", (e) => {
    if (e.origin === location.origin && e.data && e.data.jv === "ready" && O.frame && e.source === O.frame.contentWindow) {
      O.ready = true; clearTimeout(O.timer); applyPause();
    }
  });

  // сфера не видна (другой раздел, мини-режим, игра, окно свёрнуто) — она не рисуется
  function applyPause() {
    const off = !visible() || O.game || document.hidden;
    post({ jv: "pause", on: off });
    if (window.JVSphere) JVSphere.pause(O.game || document.hidden || (!visible() && !prefs.mini));
    zone()?.toggleAttribute("hidden", !SHOW_ON.has(O.page) || prefs.mini);
    const z = zone(); if (z) z.dataset.size = O.page === "assistant" ? "big" : "";
  }
  document.addEventListener("visibilitychange", applyPause);

  function showState(v) {
    O.st = v;
    if (window.JVSphere) JVSphere.state(v);
    document.querySelectorAll("#orbStates [data-st]").forEach((p) => p.classList.toggle("on", p.dataset.st === v));
    const ms = $("#miniState"); if (ms) ms.textContent = ({ idle: "жду", listening: "слушаю", thinking: "думаю", speaking: "говорю", done: "готово", error: "ошибка", gaming: "игра", offline: "нет связи" })[v] || v;
    const sb = $("#orbStop"); if (sb) sb.hidden = !(v === "thinking" || v === "speaking");
  }

  const FAIL_RX = /^(Не понял|Не расслышал|Не нашёл|Не нашел|Не получилось|Не удалось|Не могу|Не умею|Ошибка)/;
  const JV = {
    prefs,
    init(hooks) {
      O.hooks = hooks || {};
      const el = host();
      let clickT = 0;                          // клик — слушать, двойной клик — мини-режим (как в классическом окне)
      el.addEventListener("click", () => { clearTimeout(clickT); clickT = setTimeout(() => O.hooks.listen?.(), 230); });
      el.addEventListener("dblclick", () => { clearTimeout(clickT); JV.mini(true); });
      el.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); O.hooks.listen?.(); } });
      $("#orbMini").addEventListener("click", () => JV.mini(true));
      $("#orbStop").addEventListener("click", () => O.hooks.stop?.());
      $("#miniExpand").addEventListener("click", () => JV.mini(false));
      $("#miniMic").addEventListener("click", () => O.hooks.listen?.());
      $("#miniSphere").addEventListener("dblclick", () => JV.mini(false));
      mount();
      if (prefs.mini) JV.mini(true, true);
      applyPause();
    },
    page(name) { O.page = name; applyPause(); },
    status(s, online) {
      const v = !online ? "offline" : O.game && (s === "idle" || s === "listening" || s === "starting") ? "gaming" : FROM[s] || "idle";
      if (O.flashT && v === "idle") return;      // «Готово»/«Ошибка» держится секунду
      showState(v);
    },
    level(raw) {                                  // громкость голоса: сфера и ядро светятся с ней
      const x = Math.min(1, (raw || 0) / 1400);
      if (window.JVSphere) JVSphere.level(x);
      const t = performance.now(); if (t - O.at < 90) return; O.at = t;
      post({ jv: "level", v: x });
    },
    say(phase, text) {                            // команда услышана / ответ — путь по нейронам и текст под сферой
      post({ jv: "say", phase, text: text || "" });
      if (phase === "user") {
        $("#orbSaid").textContent = `«${text}»`; $("#orbReply").textContent = "";
        const mp = $("#miniPhrase"); if (mp) mp.textContent = text;
        showState("thinking");
      } else {
        $("#orbReply").textContent = text ? "Джарвис: " + text : "";
        const kind = FAIL_RX.test(text || "") ? "error" : "done";
        if (window.JVSphere) JVSphere.flash(kind);
        showState(kind);
        clearTimeout(O.flashT); O.flashT = setTimeout(() => { O.flashT = 0; O.hooks.restate?.(); }, 1400);
      }
    },
    game(on) { O.game = !!on; applyPause(); O.hooks.restate?.(); },
    mini(on, silent) {                            // мини-режим: маленькая плашка со сферой, остальное спрятано
      prefs.mini = !!on; save();
      document.body.classList.toggle("is-mini", prefs.mini);
      $("#miniHud").hidden = !prefs.mini;
      if (prefs.mini && window.JVSphere) JVSphere.mount($("#miniSphere"), true);
      applyPause();
      if (!silent && !prefs.mini) O.hooks.restate?.();
    },
    setMode(mode) { if (!["brain", "light", "off"].includes(mode)) return; prefs.mode = mode; O.fallback = false; save(); mount(); applyPause(); },
    setNeurons(n) { n = Math.max(1, Math.min(3, +n || 2)); prefs.neurons = n; save(); if (prefs.mode === "brain") { O.fallback = false; mount(); applyPause(); } },
    chips(list) {
      const c = $("#orbChips"); if (!c) return;
      const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[ch]);
      c.innerHTML = (list || []).slice(0, 4).map((t) => `<button class="chip" type="button" data-cmd="${esc(t)}" title="Выполнить">«${esc(t)}»</button>`).join("");
      c.querySelectorAll("[data-cmd]").forEach((b) => b.addEventListener("click", () => O.hooks.send?.(b.dataset.cmd)));
    },
  };
  window.JVOrb = JV;
})();
