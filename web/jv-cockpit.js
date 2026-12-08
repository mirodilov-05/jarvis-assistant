/* Jarvis window: «Командный центр» — живое 3D-ядро и всё, что движок делает прямо сейчас.
 *
 * Ядро (свой перспективный рендер на canvas: без библиотек и без интернета, работает в окне pywebview):
 *   brain    — Architectural Brain: сфера-ядро и 8 шестигранных узлов (Голос, LLM/Groq, Память, Учёба, Windows 11,
 *              Cloud 24/7, Зрение, Связь); трасса движка пускает импульс по ребру к узлу, который сейчас работает;
 *   minimal  — акустическая сфера: точки дышат громкостью микрофона;
 *   creative — коннектом: бирюзовые и золотые нейроны, разряды бегут по связям.
 * Состояния: Ожидание · Слушаю · Думаю · Автопилот · Сон.  Раскладки: Только ядро · Баланс · Командный центр.
 * Виджеты: задачи со «Стоп», трасса шагов, журнал косяков (причина + подсказка + «Исправлено»), сухой прогон плана,
 * карточка подтверждения — под ядром, центр сферы не закрывает.
 * Данные: /api/engine/state|trace|defects|plan|stop|approve|deny + живые события окна (task, trace, approval, defect).
 */
(function () {
  "use strict";
  const { $, esc, api, toast, svg, tab, S } = window.JV;
  const TAU = Math.PI * 2, GOLD = 2.399963229728653;
  const LS = "jv.cockpit";
  const P = Object.assign({ mode: "brain", layout: "balance", style: "glass" }, (() => { try { return JSON.parse(localStorage.getItem(LS)) || {}; } catch { return {}; } })());
  const save = () => { try { localStorage.setItem(LS, JSON.stringify(P)); } catch { /* приватный режим */ } };
  const reduce = () => { try { return matchMedia("(prefers-reduced-motion: reduce)").matches; } catch { return false; } };

  const NODES = [
    { id: "voice", t: "Голос" }, { id: "llm", t: "LLM / Groq" }, { id: "memory", t: "Память" }, { id: "study", t: "Учёба" },
    { id: "windows", t: "Windows 11" }, { id: "cloud", t: "Cloud 24/7" }, { id: "vision", t: "Зрение" }, { id: "comms", t: "Связь" },
  ];
  const DOMAIN_NODE = { study: "study", windows_os: "windows", files: "windows", media: "windows", dev_git: "windows",
    messengers: "comms", memory: "memory", cloud_relay: "cloud", chat: "llm" };
  const STATES = {
    idle: { t: "Ожидание", c: [79, 209, 255], speed: 0.12, glow: 0.55 },
    listen: { t: "Слушаю", c: [61, 220, 151], speed: 0.25, glow: 0.85 },
    think: { t: "Думаю", c: [179, 136, 255], speed: 0.5, glow: 1 },
    auto: { t: "Автопилот", c: [255, 200, 87], speed: 0.3, glow: 0.9 },
    sleep: { t: "Сон", c: [90, 107, 128], speed: 0.035, glow: 0.25 },
  };
  const STAGE_RU = { input: "ввод", context: "контекст", intent: "намерение", clarify: "уточнение", approval: "подтверждение",
    tool: "действие", verify: "проверка", result: "результат", error: "ошибка" };
  const TASK_RU = { queued: "в очереди", running: "выполняется", waiting_approval: "ждёт «Да»", done: "готово", failed: "не выполнено", cancelled: "остановлено" };

  /* ---------------- состояние центра ---------------- */
  const C = { tasks: new Map(), trace: [], defects: [], stats: null, approvals: new Map(), engine: null, level: 0,
    pulses: [], lastHit: {}, timer: 0, raf: 0, nova: null, turns: [] };
  const BY_RU = { nova: "ядро Nova", skill: "навык", brain: "ИИ", rules: "правила" };
  const VERDICT_RU = { verified: "проверено", pending: "проверяю", failed: "не вышло", unchecked: "не проверить", asked: "ждёт «Да»" };

  function stateKey() {
    if (S.asleep) return "sleep";
    if (S.status === "recording") return "listen";
    if (S.status === "thinking" || S.status === "speaking") return "think";
    if ([...C.tasks.values()].some((t) => t.status === "running")) return "think";
    if (C.engine && C.engine.access_level === "autopilot") return "auto";
    return "idle";
  }
  function hit(node) {
    if (!NODES.some((n) => n.id === node)) return;
    C.pulses.push({ node, t0: performance.now() });
    C.lastHit[node] = performance.now();
    if (C.pulses.length > 40) C.pulses.splice(0, C.pulses.length - 40);
  }

  /* ---------------- геометрия ---------------- */
  const CORE = Array.from({ length: 420 }, (_, i) => { const y = 1 - 2 * (i + 0.5) / 420, r = Math.sqrt(1 - y * y), a = i * GOLD; return [Math.cos(a) * r, y, Math.sin(a) * r]; });
  const NODE_POS = NODES.map((_, i) => { const a = i / NODES.length * TAU; return [Math.cos(a) * 2.25, Math.sin(i * 1.7) * 0.55, Math.sin(a) * 2.25]; });
  const rnd = (i, k) => { const x = Math.sin(i * 127.1 + k * 311.7) * 43758.5453; return x - Math.floor(x); };
  const NEURONS = Array.from({ length: 150 }, (_, i) => {
    const u = rnd(i, 1) * TAU, v = Math.acos(2 * rnd(i, 2) - 1), r = 0.45 + Math.cbrt(rnd(i, 3)) * 1.35;
    return { p: [Math.sin(v) * Math.cos(u) * r, Math.cos(v) * r * 0.85, Math.sin(v) * Math.sin(u) * r], gold: rnd(i, 4) < 0.28, fire: 0 };
  });
  const LINKS = [];
  NEURONS.forEach((n, i) => {
    const d = NEURONS.map((m, j) => [j, (m.p[0] - n.p[0]) ** 2 + (m.p[1] - n.p[1]) ** 2 + (m.p[2] - n.p[2]) ** 2]).filter(([j]) => j !== i).sort((a, b) => a[1] - b[1]);
    for (const [j] of d.slice(0, 3)) if (i < j) LINKS.push([i, j]);
  });

  function projector(w, h, t, sp) {
    const yaw = t * sp, pitch = 0.32 + Math.sin(t * 0.1) * 0.05, cy = Math.cos(yaw), sy = Math.sin(yaw), cp = Math.cos(pitch), spp = Math.sin(pitch);
    const scale = Math.min(w, h) * 0.30;
    return ([x, y, z]) => {
      const x1 = x * cy - z * sy, z1 = x * sy + z * cy;
      const y2 = y * cp - z1 * spp, z2 = y * spp + z1 * cp;
      const f = 4.6 / (4.6 + z2);
      return [w / 2 + x1 * scale * f, h * 0.47 - y2 * scale * f, z2, f];
    };
  }
  const rgba = (c, a) => `rgba(${c[0]},${c[1]},${c[2]},${Math.max(0, Math.min(1, a)).toFixed(3)})`;

  function hexagon(g, x, y, r) {
    g.beginPath();
    for (let k = 0; k < 6; k++) { const a = Math.PI / 6 + k * TAU / 6; g[k ? "lineTo" : "moveTo"](x + Math.cos(a) * r, y + Math.sin(a) * r); }
    g.closePath();
  }

  function draw(cv, now) {
    const g = cv.getContext("2d"), dpr = window.devicePixelRatio || 1;
    const w = cv.clientWidth, h = cv.clientHeight;
    if (!w || !h) return;
    if (cv.width !== Math.round(w * dpr) || cv.height !== Math.round(h * dpr)) { cv.width = Math.round(w * dpr); cv.height = Math.round(h * dpr); }
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    g.clearRect(0, 0, w, h);
    const st = STATES[stateKey()], t = now / 1000, still = reduce();
    const proj = projector(w, h, still ? 0.6 : t, st.speed), col = st.c, lvl = Math.min(1, C.level);
    const glow = g.createRadialGradient(w / 2, h * 0.47, 0, w / 2, h * 0.47, Math.min(w, h) * 0.42);
    glow.addColorStop(0, rgba(col, 0.16 * st.glow + lvl * 0.12)); glow.addColorStop(1, "rgba(6,8,12,0)");
    g.fillStyle = glow; g.fillRect(0, 0, w, h);

    if (P.mode === "creative") {
      const turq = [46, 230, 214], gold = [255, 200, 87];
      if (!still && Math.random() < 0.08 + st.speed * 0.3) NEURONS[(Math.random() * NEURONS.length) | 0].fire = 1;
      const pts = NEURONS.map((n) => proj(n.p));
      for (const [a, b] of LINKS) {
        const fa = NEURONS[a].fire, fb = NEURONS[b].fire, pa = pts[a], pb = pts[b];
        g.strokeStyle = rgba(NEURONS[a].gold ? gold : turq, 0.07 + Math.max(fa, fb) * 0.55);
        g.lineWidth = 0.6 + Math.max(fa, fb) * 1.4;
        g.beginPath(); g.moveTo(pa[0], pa[1]);
        g.quadraticCurveTo((pa[0] + pb[0]) / 2 + (pa[1] - pb[1]) * 0.12, (pa[1] + pb[1]) / 2 + (pb[0] - pa[0]) * 0.12, pb[0], pb[1]); g.stroke();
        if (fa > 0.6 && fb < 0.2 && Math.random() < 0.25) NEURONS[b].fire = 0.95;
        if (fb > 0.6 && fa < 0.2 && Math.random() < 0.25) NEURONS[a].fire = 0.95;
      }
      NEURONS.forEach((n, i) => {
        const p = pts[i], c = n.gold ? gold : turq;
        g.fillStyle = rgba(c, 0.35 + n.fire * 0.65);
        g.beginPath(); g.arc(p[0], p[1], (1.1 + n.fire * 2.6) * p[3], 0, TAU); g.fill();
        n.fire *= 0.94;
      });
      return;
    }

    // ядро: сфера точек (в minimal — «дышит» громкостью)
    const pts = CORE.map(([x, y, z], i) => {
      const k = P.mode === "minimal" ? 1 + lvl * 0.28 * Math.sin(i * 0.7 + t * 6) + Math.sin(t * 1.3 + i) * 0.015 : 1 + Math.sin(t * 2 + i) * 0.012;
      return proj([x * k, y * k, z * k]);
    }).sort((a, b) => b[2] - a[2]);
    for (const p of pts) {
      const a = (0.25 + (1 - (p[2] + 1) / 2) * 0.75) * (0.55 + st.glow * 0.45);
      g.fillStyle = rgba(col, a);
      g.fillRect(p[0] - p[3], p[1] - p[3], p[3] * 2, p[3] * 2);
    }
    if (P.mode === "minimal") {
      for (let r = 0; r < 3; r++) {
        g.strokeStyle = rgba(col, 0.10 + lvl * 0.2 - r * 0.03); g.lineWidth = 1;
        g.beginPath(); g.arc(w / 2, h * 0.47, Math.min(w, h) * (0.33 + r * 0.05 + lvl * 0.04), 0, TAU); g.stroke();
      }
      return;
    }

    // Architectural Brain: рёбра, импульсы, шестигранные узлы
    const np = NODE_POS.map(proj), center = proj([0, 0, 0]);
    NODES.forEach((n, i) => {
      const p = np[i], hot = Math.max(0, 1 - (now - (C.lastHit[n.id] || -1e9)) / 2500);
      g.strokeStyle = rgba(col, 0.10 + hot * 0.5); g.lineWidth = 1 + hot * 1.5;
      g.beginPath(); g.moveTo(center[0], center[1]); g.lineTo(p[0], p[1]); g.stroke();
    });
    C.pulses = C.pulses.filter((q) => now - q.t0 < 1400);
    for (const q of C.pulses) {
      const i = NODES.findIndex((n) => n.id === q.node), p = np[i], k = (now - q.t0) / 1400;
      const x = center[0] + (p[0] - center[0]) * k, y = center[1] + (p[1] - center[1]) * k;
      g.fillStyle = rgba([255, 255, 255], 0.9 * (1 - k * 0.5));
      g.beginPath(); g.arc(x, y, 2.6, 0, TAU); g.fill();
    }
    NODES.map((n, i) => [n, np[i]]).sort((a, b) => b[1][2] - a[1][2]).forEach(([n, p]) => {
      // перспектива увеличивает ближние узлы; без предела ближний узел закрывал центр сферы
      const k = Math.min(p[3], 1.15), front = p[2] < 0;
      const hot = Math.max(0, 1 - (now - (C.lastHit[n.id] || -1e9)) / 2500), r = 13 * k;
      hexagon(g, p[0], p[1], r);
      g.fillStyle = rgba([13, 17, 24], front ? 0.55 : 0.92); g.fill();
      g.strokeStyle = rgba(hot ? [255, 255, 255] : col, (front ? 0.35 : 0.45) + hot * 0.55); g.lineWidth = 1.2 + hot * 1.6; g.stroke();
      g.fillStyle = rgba([216, 225, 236], front ? 0.6 : 0.5 + k * 0.35);
      g.font = `${Math.round(10 * k + 2)}px system-ui, "Segoe UI", sans-serif`;
      g.textAlign = "center";
      g.fillText(n.t, p[0], p[1] + r + 12 * k);
    });
  }

  function loop(cv) {
    cancelAnimationFrame(C.raf);
    const tick = (now) => {
      if (!cv.isConnected) { cancelAnimationFrame(C.raf); clearInterval(C.timer); return; }   // ушли с вкладки — не рисуем
      if (!document.hidden) draw(cv, now);
      C.raf = requestAnimationFrame(tick);
    };
    C.raf = requestAnimationFrame(tick);
  }

  /* ---------------- данные ---------------- */
  async function refresh(el) {
    const [st, tr, df, nv, ev] = await Promise.allSettled([api("/api/engine/state"), api("/api/engine/trace?limit=40"), api("/api/engine/defects?limit=30"),
      api("/api/nova/status?days=7"), api("/api/nova/events?limit=120")]);
    if (nv.status === "fulfilled") C.nova = nv.value;
    if (ev.status === "fulfilled") C.turns = turnsFrom(ev.value.events || []);
    if (st.status === "fulfilled") {
      C.engine = st.value;
      C.tasks = new Map((st.value.tasks || []).map((x) => [x.id, x]));
      C.approvals = new Map((st.value.approvals || []).map((a) => [a.id, a]));
    } else C.engine = null;
    if (tr.status === "fulfilled") C.trace = (tr.value.events || []).slice(-40);
    if (df.status === "fulfilled") { C.defects = df.value.defects || []; C.stats = df.value.stats; }
    paint(el);
  }

  /** Журнал nova (новые сверху) -> последние команды: текст, кто ответил, вердикт проверки (поздний вердикт побеждает). */
  function turnsFrom(events) {
    const verdict = {};
    [...events].reverse().forEach((e) => { if (e.kind === "verdict") verdict[e.turn] = e.verdict; });
    return events.filter((e) => e.kind === "turn").slice(0, 10).map((e) => ({ ...e, verdict: verdict[e.turn] || "" }));
  }

  function onEvent(ev, el) {
    switch (ev.type) {
      case "turn": { if (ev.turn) { C.turns = [ev.turn, ...C.turns.filter((t) => t.turn !== ev.turn.turn)].slice(0, 10); if (ev.turn.by === "nova") hit("windows"); } break; }
      case "nova_verdict": { const t = C.turns.find((x) => x.turn === ev.turn); if (t) t.verdict = ev.verdict; break; }
      case "task": { const t = ev.task; if (!t) break; C.tasks.set(t.id, t); if (t.status === "running") hit(DOMAIN_NODE[t.domain] || "llm"); break; }
      case "trace": { const e = ev.trace; if (!e) break; C.trace.push(e); C.trace = C.trace.slice(-40); (e.nodes || []).forEach(hit); break; }
      case "approval": { const a = ev.approval; if (!a) break; if (a.decision === "pending") C.approvals.set(a.id, a); else C.approvals.delete(a.id); break; }
      case "defect": { if (ev.defect) { C.defects.push(ev.defect); C.defects = C.defects.slice(-30); hit("windows"); } break; }
      case "level": C.level = Math.min(1, (ev.v || 0) / 1400); return;          // часто: только ядро, без перерисовки панелей
      case "status": case "sleep": break;
      default: return;
    }
    paint(el);
  }

  /* ---------------- панели ---------------- */
  const seg = (name, val, opts) => `<div class="ck-seg" role="group" aria-label="${esc(name)}">${opts.map(([v, t]) => `<button class="${P[name] === v ? "on" : ""}" data-ck="${name}" data-v="${v}">${esc(t)}</button>`).join("")}</div>`;

  function taskList() {
    const live = [...C.tasks.values()].sort((a, b) => b.created - a.created).slice(0, 12);
    if (!live.length) return `<p class="ck-dim">Задач нет. Скажите команду — здесь будет её ход.</p>`;
    return live.map((t) => {
      const active = ["queued", "running", "waiting_approval"].includes(t.status);
      return `<div class="ck-row"><div class="ck-top"><span class="ck-st ${esc(t.status)}">${esc(TASK_RU[t.status] || t.status)}</span>
        <b>${esc(t.title)}</b>${active ? `<button class="ck-stop" data-stop="${esc(t.id)}" title="Остановить сразу">Стоп</button>` : ""}</div>
        ${t.status === "running" ? `<div class="ck-bar"><i style="width:${Math.max(4, t.progress || 0)}%"></i></div>` : ""}
        ${t.message || t.result || t.error ? `<div class="ck-dim">${esc(t.error || t.message || t.result)}</div>` : ""}</div>`;
    }).join("");
  }
  function traceList() {
    if (!C.trace.length) return `<p class="ck-dim">Трасса пуста.</p>`;
    return C.trace.slice(-14).reverse().map((e) => `<div class="ck-tr ${e.ok === false ? "bad" : ""}"><span>${esc(STAGE_RU[e.stage] || e.stage)}</span>
      <em>${esc(e.detail || "")}</em>${e.ms != null ? `<small>${e.ms} мс</small>` : ""}</div>`).join("");
  }
  function defectList() {
    const open = C.defects.filter((d) => !d.fixed).slice(-10).reverse();
    if (!open.length) return `<p class="ck-dim">Открытых косяков нет${C.stats ? ` · всего было ${C.stats.total}` : ""}.</p>`;
    return open.map((d) => `<div class="ck-row bad"><div class="ck-top"><b>${esc(d.action || d.module || "действие")}</b>
      <span class="ck-code">${esc(d.root_cause_code || "")}</span><button class="ck-fix" data-fix="${esc(d.id)}">Исправлено</button></div>
      <div>${esc(d.human_reason || "")}</div>${d.step_id ? `<div class="ck-dim">шаг: ${esc(d.step_id)}</div>` : ""}
      ${d.fix_hint ? `<div class="ck-hint">${svg("bolt")}${esc(d.fix_hint)}</div>` : ""}</div>`).join("");
  }
  function approvalCard() {
    const a = [...C.approvals.values()][0];
    if (!a) return "";
    const left = Math.max(0, Math.round((a.expires_at * 1000 - Date.now()) / 1000));
    const prev = Object.entries(a.preview || {}).slice(0, 5).map(([k, v]) => `<div><span>${esc(k)}</span>${esc(typeof v === "string" ? v : JSON.stringify(v))}</div>`).join("");
    return `<div class="ck-approve" role="alertdialog" aria-label="Подтверждение действия">
      <div class="ck-top"><b>Подтвердите: ${esc(a.title)}</b><small>${left} с</small></div>
      ${prev ? `<div class="ck-prev">${prev}</div>` : ""}${a.rollback ? `<div class="ck-dim">Точка отката: ${esc(a.rollback)}</div>` : ""}
      <div class="ck-acts"><button class="ck-yes" data-ap="${esc(a.id)}">Да, выполнить</button><button class="ck-no" data-dn="${esc(a.id)}">Нет</button></div></div>`;
  }
  function gatewayInfo() {
    const gw = C.engine && C.engine.gateway;
    if (!C.engine) return `<p class="ck-dim">Движок намерений выключен или недоступен.</p>`;
    return `<div class="ck-kv"><span>Уровень доступа</span><b>${esc({ read_only: "Только чтение", confirm: "С подтверждением", autopilot: "Автопилот" }[C.engine.access_level] || C.engine.access_level)}</b></div>
      <div class="ck-kv"><span>Инструментов</span><b>${C.engine.tools}</b></div>
      ${gw && gw.last_provider ? `<div class="ck-kv"><span>Последняя модель</span><b>${esc(gw.last_provider)} · ${esc(gw.last_model || "")} · ${gw.last_ms || 0} мс</b></div>` : ""}
      ${gw ? `<div class="ck-kv"><span>429 / переключений</span><b>${gw.rate_limits || 0} / ${gw.fallbacks || 0}</b></div>` : ""}
      <p class="ck-dim">Деньги, пароли и сдача экзаменов запрещены на любом уровне, даже в автопилоте.</p>`;
  }

  function novaInfo() {
    const m = C.nova && C.nova.metrics;
    if (!m) return `<p class="ck-dim">Журнал ядра недоступен.</p>`;
    const nv = m.nova, done = nv.verified + nv.failed;
    const pct = done ? Math.round((nv.verified / done) * 100) : null;
    const head = `<div class="ck-kv"><span>Команд за неделю</span><b>${m.turns}</b></div>
      <div class="ck-kv"><span>Через ядро Nova</span><b>${nv.turns}${pct != null ? ` · проверено ${pct}%` : ""}</b></div>
      <div class="ck-kv"><span>Ответ: обычно / медленные</span><b>${m.latency.p50 ?? "—"} с / ${m.latency.p95 ?? "—"} с</b></div>`;
    const rows = C.turns.map((t) => `<div class="ck-tr ${t.failed || t.verdict === "failed" ? "bad" : ""}"><span>${esc(BY_RU[t.by] || t.by || "")}</span>
      <em>${esc(t.text || "")}</em><small>${t.verdict ? esc(VERDICT_RU[t.verdict] || t.verdict) + " · " : ""}${t.secs != null ? t.secs + " с" : ""}</small></div>`).join("");
    return head + (rows || `<p class="ck-dim">Команд ещё не было.</p>`);
  }

  /** Заменить содержимое, только если оно изменилось: кнопки и поля не пересоздаются у пользователя под курсором. */
  const put = (node, html) => { if (node && node.dataset.html !== html) { node.innerHTML = html; node.dataset.html = html; } };

  function paint(el) {
    const live = $("#ckLive", el), card = $("#ckCard", el), state = $("#ckState", el);
    if (state) { const s = STATES[stateKey()]; state.textContent = s.t; state.style.color = `rgb(${s.c.join(",")})`; }
    put(card, approvalCard());
    const box = (title, icon, body) => `<section class="ck-w"><h3>${svg(icon)}${esc(title)}</h3>${body}</section>`;
    put(live, box("Задачи", "check", taskList()) + box("Ядро Nova: команды и проверка", "cpu", novaInfo()) + box("Косяки и причины", "bolt", defectList())
      + (P.layout === "command" ? box("Трасса шагов", "brain", traceList()) + box("Движок", "cpu", gatewayInfo()) : ""));
  }

  function render(el) {
    el.innerHTML = `<div class="ck ck-${esc(P.layout)} ck-style-${esc(P.style)}">
      <div class="ck-stage"><canvas id="ckCanvas" aria-label="3D-ядро Джарвиса"></canvas>
        <div class="ck-hud"><span id="ckState"></span>${P.mode === "brain" ? "" : `<small>${P.mode === "minimal" ? "акустическая сфера" : "коннектом"}</small>`}</div>
        <div id="ckCard" class="ck-card-slot"></div></div>
      <aside id="ckSide" class="ck-side"><div id="ckLive" class="ck-live"></div>${P.layout === "command" ? `<section class="ck-w"><h3>${svg("search")}Сухой прогон</h3>
        <form id="ckPlan" class="ck-plan"><input id="ckPlanIn" maxlength="300" placeholder="что сделал бы Джарвис…" aria-label="Фраза для сухого прогона"><button>План</button></form><div id="ckPlanOut" class="ck-dim"></div></section>` : ""}</aside>
      <div class="ck-ctl">${seg("mode", P.mode, [["brain", "Brain"], ["minimal", "Minimal"], ["creative", "Creative"]])}
        ${seg("layout", P.layout, [["core", "Только ядро"], ["balance", "Баланс"], ["command", "Командный центр"]])}
        ${seg("style", P.style, [["glass", "Стекло"], ["solid", "Плотный"], ["line", "Контур"]])}</div></div>`;
    paint(el);
    loop($("#ckCanvas", el));
    refresh(el).catch(() => {});
    clearInterval(C.timer);
    C.timer = setInterval(() => { if (!el.isConnected) return clearInterval(C.timer); if (!document.hidden) { refresh(el).catch(() => {}); } }, 15000);
    const listener = (e) => { if (!el.isConnected) return window.removeEventListener("jv:event", listener); onEvent(e.detail || {}, el); };
    window.addEventListener("jv:event", listener);

    el.onclick = async (e) => {
      const b = e.target.closest("button"); if (!b) return;
      try {
        if (b.dataset.ck) { P[b.dataset.ck] = b.dataset.v; save(); return render(el); }
        if (b.dataset.stop) { const r = await api("/api/engine/stop", "POST", { task_id: b.dataset.stop }); toast(r.cancelled ? "Остановлено" : "Задача уже завершилась"); }
        else if (b.dataset.ap) { const r = await api("/api/engine/approve", "POST", { id: b.dataset.ap }); toast(r.ok ? "Подтверждено" : "Карточка уже закрыта"); C.approvals.delete(b.dataset.ap); }
        else if (b.dataset.dn) { await api("/api/engine/deny", "POST", { id: b.dataset.dn }).catch(() => null); toast("Отменено"); C.approvals.delete(b.dataset.dn); }
        else if (b.dataset.fix) { await api("/api/engine/defects", "POST", { id: b.dataset.fix }); const d = C.defects.find((x) => x.id === b.dataset.fix); if (d) d.fixed = true; }
        else return;
        paint(el);
      } catch (er) { toast(er.message); }
    };
    el.onsubmit = async (e) => {
      if (e.target.id !== "ckPlan") return;
      e.preventDefault();
      const text = $("#ckPlanIn", el).value.trim(), out = $("#ckPlanOut", el); if (!text) return;
      out.textContent = "Строю план (ничего не выполняется)…";
      try {
        const nv = await api("/api/nova/dryrun", "POST", { text }).catch(() => null);
        if (nv && nv.nova) { out.innerHTML = `<b>ядро Nova</b> · ${esc(nv.rule)}<br>${esc(nv.text)}`; return; }
        const r = await api("/api/engine/plan", "POST", { text, lang: "ru" });
        if (!r.ok) { out.textContent = r.error || "План не построен."; return; }
        const p = r.plan || {}, V = { run: "выполнил бы сразу", confirm: "спросил бы «Да?»", deny_forbidden: "отказал бы: запрещено", deny_readonly: "отказал бы: режим только чтения" };
        out.innerHTML = `<b>${esc(p.tool || "без инструмента")}</b> ${esc(JSON.stringify(p.arguments || {}))}<br>${esc(V[r.verdict] || r.verdict || "")} · источник: ${esc(r.source || "")}`
          + ((r.missing || []).length ? `<br>Не хватает: ${esc(r.missing.join(", "))}` : "") + ((r.errors || []).length ? `<br>Ошибки плана: ${esc(r.errors.join("; "))}` : "");
      } catch (er) { out.textContent = er.message; }
    };
  }

  tab({ id: "cockpit", title: "Командный центр", sub: "3D-ядро, задачи со «Стоп», трасса шагов, косяки с причинами и подтверждения", icon: "brain", render });
  window.JVCockpit = { C, P, NODES, STATES, stateKey, onEvent, draw };
})();
