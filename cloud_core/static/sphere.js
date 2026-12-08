/* Сфера «Джарвис 2.0» — точно та, что в макете Gemini (стеклянный шар, нейросеть, узлы-навыки, пунктирные орбиты),
   но живая: состояние и громкость голоса приходят от настоящего Джарвиса. В игре и в фоне не рисуется совсем.
   JVSphere.mount(el) · JVSphere.state(s) · JVSphere.level(0..1) · JVSphere.flash("done"|"error") · JVSphere.pause(on) */
(() => {
  "use strict";
  const KEY = "jarvis.v2.sphere";
  const DEFAULTS = { preset: "Классика", accent: "#36d6ff", glow: 74, speed: 55, density: 70, voiceReact: 82, size: 100,
    orbitsAndNodes: true, speechPulse: true, particles: true, quality: "Среднее", fpsLimit: "60", batterySaver: false };
  const cfg = Object.assign({}, DEFAULTS, (() => { try { return JSON.parse(localStorage.getItem(KEY) || "{}"); } catch { return {}; } })());
  const save = () => { try { localStorage.setItem(KEY, JSON.stringify(cfg)); } catch { /* приватное окно */ } };

  const hexToRgba = (hex, a) => {
    const h = String(hex || "#4fb8ff").replace("#", "");
    const n = parseInt(h.length === 3 ? h.replace(/./g, (c) => c + c) : h.slice(0, 6), 16) || 0;
    return `rgba(${(n >> 16) & 255}, ${(n >> 8) & 255}, ${n & 255}, ${a})`;
  };

  const NODES = 112;
  const nodes = Array.from({ length: NODES }, (_, i) => {
    const u = (i * 0.61803398875) % 1, v = (i + 0.5) / NODES, th = 2 * Math.PI * u, ph = Math.acos(1 - 2 * v);
    const r = 0.56 + ((i * 37) % 34) / 100;
    return { x: Math.sin(ph) * Math.cos(th) * r, y: Math.sin(ph) * Math.sin(th) * r, z: Math.cos(ph) * r,
      type: i % 5 === 0 ? "peach" : i % 2 === 0 ? "cyan" : "lilac" };
  });
  const hexes = Array.from({ length: 7 }, (_, i) => {
    const ph = Math.acos(1 - (2 * (i + 0.5)) / 7), th = Math.PI * (1 + Math.sqrt(5)) * i;
    return { x: Math.sin(ph) * Math.cos(th) * 0.64, y: Math.sin(ph) * Math.sin(th) * 0.64, z: Math.cos(ph) * 0.64 };
  });
  const particles = Array.from({ length: 26 }, (_, i) => ({ angle: (i / 26) * Math.PI * 2, dist: 1.06 + (i % 5) * 0.055, speed: 0.25 + (i % 4) * 0.12 }));

  const S = { st: "idle", level: 0, doneUntil: 0, errUntil: 0, tilt: { x: 0, y: 0 }, canvases: new Set(), paused: false, raf: 0, last: 0 };

  function draw(canvas, t, mini) {
    const q = cfg.quality === "Низкое" ? 1 : cfg.quality === "Высокое" ? 2 : 1.5;
    const dpr = Math.min(window.devicePixelRatio || 1, q);
    const rect = canvas.getBoundingClientRect();
    const w = Math.max(40, Math.round(rect.width || 40)), h = Math.max(40, Math.round(rect.height || 40));
    if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) { canvas.width = Math.round(w * dpr); canvas.height = Math.round(h * dpr); }
    const ctx = canvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);

    const st = S.st, now = performance.now();
    const cx = w / 2, cy = h / 2;
    const breath = st === "idle" ? 0.01 + Math.sin((t / 4) * Math.PI * 2) * 0.01 : 0;
    const voice = (cfg.voiceReact / 100) * S.level;
    const speech = cfg.speechPulse
      ? st === "listening" ? 0.025 + voice * 0.07 + Math.sin(t * 9) * 0.012 : st === "speaking" ? 0.03 + Math.sin(t * 12) * 0.02 : voice * 0.04
      : 0;
    const shake = st === "error" || now < S.errUntil ? Math.sin(t * 36) * 2.4 : 0;
    const R = Math.min(w, h) * 0.37 * (mini ? 1 : cfg.size / 100) * (1 + breath + speech);
    const off = st === "offline", think = st === "thinking", done = st === "done" || now < S.doneUntil, err = st === "error" || now < S.errUntil;
    let rim = off ? "#748294" : err ? "#ff5c74" : done ? "#3ddc97" : think ? "#9b8cff" : st === "gaming" ? "#ffb547" : "#4fb8ff";
    if (cfg.preset !== "Классика" && !off && !err && !done && !think && st !== "gaming") rim = cfg.accent;
    const glowA = (cfg.glow / 100) * (st === "idle" ? 0.22 : st === "gaming" ? 0.16 : 0.46);
    const X = cx + shake;

    let g = ctx.createRadialGradient(X, cy, R * 0.72, X, cy, R * 1.34);
    g.addColorStop(0, hexToRgba(rim, glowA)); g.addColorStop(1, "rgba(6, 8, 12, 0)");
    ctx.fillStyle = g; ctx.beginPath(); ctx.arc(X, cy, R * 1.34, 0, Math.PI * 2); ctx.fill();

    if (st === "listening" && !mini) {                    // кольцо-эквалайзер: высота полосок — ваш голос
      for (let i = 0; i < 36; i++) {
        const a = (i / 36) * Math.PI * 2 + t * 1.4, bar = 4 + Math.abs(Math.sin(t * 8 + i * 0.65)) * (6 + 14 * S.level);
        ctx.strokeStyle = "rgba(61, 220, 151, 0.65)"; ctx.lineWidth = 2; ctx.beginPath();
        ctx.moveTo(X + Math.cos(a) * (R + 4), cy + Math.sin(a) * (R + 4));
        ctx.lineTo(X + Math.cos(a) * (R + 4 + bar), cy + Math.sin(a) * (R + 4 + bar)); ctx.stroke();
      }
    }

    g = ctx.createRadialGradient(X - R * 0.28, cy - R * 0.28, R * 0.1, X, cy, R);
    if (off) { g.addColorStop(0, "rgba(38, 46, 58, 0.75)"); g.addColorStop(1, "rgba(11, 14, 20, 0.94)"); }
    else if (think) { g.addColorStop(0, "rgba(42, 30, 88, 0.78)"); g.addColorStop(1, "rgba(9, 12, 24, 0.94)"); }
    else { g.addColorStop(0, "rgba(18, 48, 86, 0.76)"); g.addColorStop(1, "rgba(7, 13, 26, 0.94)"); }
    ctx.fillStyle = g; ctx.beginPath(); ctx.arc(X, cy, R, 0, Math.PI * 2); ctx.fill();

    if (st === "speaking" && !mini) {
      for (let k = 0; k < 2; k++) {
        const p = (t * 0.8 + k * 0.5) % 1;
        ctx.strokeStyle = hexToRgba(rim, (1 - p) * 0.45); ctx.lineWidth = 1.6;
        ctx.beginPath(); ctx.arc(X, cy, R * (0.28 + p * 0.72), 0, Math.PI * 2); ctx.stroke();
      }
    }

    const rot = (cfg.speed / 100) * (think ? 1.1 : st === "idle" ? 0.28 : 0.52);
    const ay = t * rot + S.tilt.x * 0.35, ax = 0.28 + S.tilt.y * 0.28 + Math.sin(t * 0.35) * 0.06;
    const cY = Math.cos(ay), sY = Math.sin(ay), cX = Math.cos(ax), sX = Math.sin(ax);
    const proj = (p) => {
      const x1 = p.x * cY - p.z * sY, z1 = p.z * cY + p.x * sY, y2 = p.y * cX - z1 * sX, z2 = z1 * cX + p.y * sX, k = 2.6 / (2.6 - z2);
      return { sx: X + x1 * R * 0.88 * k, sy: cy + y2 * R * 0.88 * k, z: z2 };
    };
    const count = Math.max(24, Math.round((cfg.density / 100) * NODES) * (mini ? 0.5 : 1));
    const pts = [];
    for (let i = 0; i < count; i++) pts.push({ ...proj(nodes[i]), type: nodes[i].type });

    ctx.strokeStyle = off ? "rgba(130, 145, 165, 0.22)" : "rgba(155, 140, 255, 0.35)";
    ctx.lineWidth = mini ? 0.6 : 0.9;
    const maxD = R * 0.42;
    for (let i = 0; i < pts.length; i++) {
      for (let j = i + 1; j < pts.length; j++) {
        if (Math.hypot(pts[i].sx - pts[j].sx, pts[i].sy - pts[j].sy) < maxD) {
          ctx.beginPath(); ctx.moveTo(pts[i].sx, pts[i].sy); ctx.lineTo(pts[j].sx, pts[j].sy); ctx.stroke();
          if (think && (i + j) % 9 === 0) {
            const f = (t * 1.4 + i * 0.13) % 1;
            ctx.fillStyle = "#c4b8ff"; ctx.beginPath();
            ctx.arc(pts[i].sx + (X - pts[i].sx) * f, pts[i].sy + (cy - pts[i].sy) * f, 1.8, 0, Math.PI * 2); ctx.fill();
          }
        }
      }
    }
    for (const p of pts) {
      const a = Math.max(0.3, Math.min(1, (p.z + 1.2) / 2.2));
      ctx.fillStyle = p.type === "peach" ? (off ? `rgba(175,185,198,${a})` : `rgba(242,196,141,${a})`)
        : p.type === "cyan" ? (off ? `rgba(145,158,175,${a})` : `rgba(79,184,255,${a})`) : (off ? `rgba(135,145,160,${a})` : `rgba(155,140,255,${a})`);
      ctx.beginPath(); ctx.arc(p.sx, p.sy, mini ? (p.type === "peach" ? 1.5 : 1) : p.type === "peach" ? 3.2 : 2.1, 0, Math.PI * 2); ctx.fill();
    }

    if (cfg.orbitsAndNodes && !mini) {                    // 7 шестиугольников — узлы-навыки
      for (const hx of hexes) {
        const p = proj(hx);
        ctx.strokeStyle = off ? "rgba(150,165,180,0.7)" : "rgba(79,184,255,0.92)"; ctx.fillStyle = off ? "rgba(150,165,180,0.14)" : "rgba(79,184,255,0.16)";
        ctx.lineWidth = 1.4; ctx.beginPath();
        for (let k = 0; k < 6; k++) { const a = (Math.PI / 3) * k + Math.PI / 6; k ? ctx.lineTo(p.sx + 6.2 * Math.cos(a), p.sy + 6.2 * Math.sin(a)) : ctx.moveTo(p.sx + 6.2 * Math.cos(a), p.sy + 6.2 * Math.sin(a)); }
        ctx.closePath(); ctx.fill(); ctx.stroke();
      }
    }

    const coreR = R * (st === "listening" ? 0.16 + S.level * 0.05 : 0.13);
    g = ctx.createRadialGradient(X, cy, 0, X, cy, coreR * 2.8);
    g.addColorStop(0, "#ffffff"); g.addColorStop(0.4, off ? "rgba(200,210,224,0.65)" : "rgba(175,232,255,0.72)"); g.addColorStop(1, "rgba(79,184,255,0)");
    ctx.fillStyle = g; ctx.beginPath(); ctx.arc(X, cy, coreR * 2.8, 0, Math.PI * 2); ctx.fill();
    ctx.fillStyle = "#ffffff"; ctx.beginPath(); ctx.arc(X, cy, coreR * 0.72, 0, Math.PI * 2); ctx.fill();

    ctx.strokeStyle = rim; ctx.lineWidth = mini ? 1.5 : err || done ? 3.2 : 2.2;
    ctx.beginPath(); ctx.arc(X, cy, R, 0, Math.PI * 2); ctx.stroke();

    if (cfg.orbitsAndNodes && !mini) {
      [[1.18, 0.36, -0.42, off ? "rgba(150,160,175,0.45)" : "rgba(79,184,255,0.72)"], [1.24, 0.34, 0.48, off ? "rgba(150,160,175,0.38)" : "rgba(242,196,141,0.68)"],
        [1.12, 0.28, 1.18, off ? "rgba(150,160,175,0.3)" : "rgba(155,140,255,0.48)"]].forEach(([rx, ry, tilt, col], i) => {
        ctx.save(); ctx.translate(X, cy); ctx.rotate(tilt + Math.sin(t * 0.25 + i) * 0.03);
        ctx.setLineDash([5, 6]); ctx.lineDashOffset = -t * (14 + i * 5); ctx.strokeStyle = col; ctx.lineWidth = 1.3;
        ctx.beginPath(); ctx.ellipse(0, 0, R * rx, R * ry, 0, 0, Math.PI * 2); ctx.stroke(); ctx.restore();
      });
    }
    if (cfg.particles && !mini && st !== "gaming") {
      particles.forEach((p, i) => {
        const a = p.angle + t * p.speed;
        ctx.fillStyle = i % 3 === 0 ? "rgba(242,196,141,0.48)" : "rgba(79,184,255,0.48)";
        ctx.beginPath(); ctx.arc(X + Math.cos(a) * R * p.dist, cy + Math.sin(a) * R * p.dist * 0.92, 1.5, 0, Math.PI * 2); ctx.fill();
      });
    }
  }

  function frame(ms) {
    S.raf = 0;
    if (S.paused || document.hidden) return;              // в игре, в фоне и в свёрнутом окне — ни одного кадра
    const limit = cfg.batterySaver ? 30 : cfg.fpsLimit === "30" ? 30 : cfg.fpsLimit === "60" ? 60 : 0;
    if (!limit || ms - S.last >= 1000 / limit - 1) {
      S.last = ms;
      S.level = Math.max(0, S.level - 0.03);
      for (const c of S.canvases) if (c.isConnected && c.offsetParent !== null) draw(c, ms / 1000, c.dataset.mini === "1");
    }
    S.raf = requestAnimationFrame(frame);
  }
  const kick = () => { if (!S.raf && !S.paused && !document.hidden) S.raf = requestAnimationFrame(frame); };
  document.addEventListener("visibilitychange", kick);
  addEventListener("pointermove", (e) => { S.tilt.x = (e.clientX / innerWidth) * 2 - 1; S.tilt.y = (e.clientY / innerHeight) * 2 - 1; });

  window.JVSphere = {
    cfg, DEFAULTS, save,
    mount(el, mini = false) {
      const c = document.createElement("canvas");
      c.dataset.mini = mini ? "1" : "0";
      c.setAttribute("aria-hidden", "true");
      c.style.cssText = "display:block;width:100%;height:100%";   // без этого холст растёт с каждым кадром (размер берётся из него самого)
      el.replaceChildren(c);
      S.canvases.add(c);
      for (const x of [...S.canvases]) if (!x.isConnected && x !== c) S.canvases.delete(x);
      draw(c, performance.now() / 1000, mini);
      kick();
      return c;
    },
    state(s) { if (s !== S.st) { S.st = s; if (S.paused) this.still(); } },
    level(v) { S.level = Math.max(S.level, Math.min(1, v || 0)); },
    flash(kind) { if (kind === "done") S.doneUntil = performance.now() + 850; else S.errUntil = performance.now() + 900; },
    pause(on) { S.paused = !!on; if (on) { if (S.raf) cancelAnimationFrame(S.raf); S.raf = 0; this.still(); } else kick(); },
    still() { for (const c of S.canvases) if (c.isConnected) draw(c, 0, c.dataset.mini === "1"); },   // один кадр, без анимации
    get paused() { return S.paused; },
  };
})();
