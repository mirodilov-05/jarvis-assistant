/* The presentation's 3D stage: a living point cloud that morphs into a new shape for every kind of slide
 * (sphere, helix, torus, orbit, windows, cube, stacked discs, bars, ring), with a slowly turning camera,
 * depth-sorted glow, mouse parallax and a star field. Plain canvas 2D with its own perspective projection:
 * it needs no library, no internet and no GPU setup. 900 points, depth-banded links and fog, a dotted floor
 * for perspective, glow sprites with crisp cores (sharp at any pixel density).
 *
 *   Stage3D.draw(canvas, timeMs, "r,g,b", slideKind)   -- call it every frame
 */
(function () {
  "use strict";
  const N = 900, STARS = 220, TAU = Math.PI * 2, GOLD = 2.399963229728653;
  const reduce = () => { try { return matchMedia("(prefers-reduced-motion: reduce)").matches; } catch { return false; } };

  // deterministic pseudo-random (the same scatter every time)
  const rnd = (i, k) => { const x = Math.sin(i * 127.1 + k * 311.7) * 43758.5453; return x - Math.floor(x); };

  /* ---- shapes: index -> [x, y, z] in a cube of about ±1.5 ---- */
  const SHAPES = {
    sphere(i) { const y = 1 - 2 * (i + 0.5) / N, r = Math.sqrt(1 - y * y), a = i * GOLD; return [Math.cos(a) * r, y, Math.sin(a) * r]; },
    scatter(i) { return [(rnd(i, 1) - 0.5) * 3.2, (rnd(i, 2) - 0.5) * 2.2, (rnd(i, 3) - 0.5) * 2.4]; },
    helix(i) { const s = i % 2, t = Math.floor(i / 2) / (N / 2), a = t * TAU * 2.5 + s * Math.PI; return [Math.cos(a) * 0.62, (t * 2 - 1) * 1.5, Math.sin(a) * 0.62]; },
    torus(i) { const u = (i % 60) / 60 * TAU, v = Math.floor(i / 60) / (N / 60) * TAU, R = 1.05, r = 0.4; return [(R + r * Math.cos(v)) * Math.cos(u), r * Math.sin(v) * 1.2, (R + r * Math.cos(v)) * Math.sin(u)]; },
    layers(i) { const l = i % 5, a = Math.floor(i / 5) / (N / 5) * TAU, r = 1.25 - l * 0.08; return [Math.cos(a) * r, (l - 2) * 0.5, Math.sin(a) * r]; },
    bars(i) { const c = i % 5, h = [0.55, 0.95, 0.75, 1.25, 1.05][c], t = Math.floor(i / 5) / (N / 5); return [(c - 2) * 0.62, -0.9 + t * h * 1.7, (i % 2 ? 0.16 : -0.16)]; },
    ring(i) { const k = i % 3, a = Math.floor(i / 3) / (N / 3) * TAU * (k + 1), r = 0.8 + k * 0.38; return [Math.cos(a) * r, Math.sin(a * 2) * 0.12, Math.sin(a) * r]; },
    cube(i) {
      const e = i % 12, t = Math.floor(i / 12) / (N / 12), V = [[-1, -1, -1], [1, -1, -1], [1, 1, -1], [-1, 1, -1], [-1, -1, 1], [1, -1, 1], [1, 1, 1], [-1, 1, 1]];
      const E = [[0, 1], [1, 2], [2, 3], [3, 0], [4, 5], [5, 6], [6, 7], [7, 4], [0, 4], [1, 5], [2, 6], [3, 7]], [a, b] = E[e];
      return [(V[a][0] + (V[b][0] - V[a][0]) * t) * 0.85, (V[a][1] + (V[b][1] - V[a][1]) * t) * 0.85, (V[a][2] + (V[b][2] - V[a][2]) * t) * 0.85];
    },
    windows(i) {
      const w = i % 4, t = Math.floor(i / 4) / (N / 4), ox = (w % 2 ? 0.08 : -1.5), oy = (w < 2 ? 0.08 : -1.1), W = 1.4, H = 1.0, p = t * 4;
      const side = Math.floor(p), f = p - side, x = side === 0 ? f * W : side === 1 ? W : side === 2 ? W - f * W : 0, y = side === 0 ? 0 : side === 1 ? f * H : side === 2 ? H : H - f * H;
      return [ox + x, -(oy + y) + 0.45, (w - 1.5) * 0.18];
    },
    orbit(i) {
      if (i < 150) { const y = 1 - 2 * (i + 0.5) / 150, r = Math.sqrt(1 - y * y), a = i * GOLD; return [Math.cos(a) * r * 0.5, y * 0.5, Math.sin(a) * r * 0.5]; }
      const k = (i - 150) % 3, a = Math.floor((i - 150) / 3) / ((N - 150) / 3) * TAU, R = 1.35, tilt = [0.5, -0.5, 1.2][k];
      const x = Math.cos(a) * R, z = Math.sin(a) * R; return [x, z * Math.sin(tilt) * 0.55, z * Math.cos(tilt)];
    },
    twin(i) { const side = i % 2 ? 1 : -1, j = Math.floor(i / 2), n = N / 2, y = 1 - 2 * (j + 0.5) / n, r = Math.sqrt(1 - y * y), a = j * GOLD; return [side * 1.15 + Math.cos(a) * r * 0.62, y * 0.62, Math.sin(a) * r * 0.62]; },
  };
  const KIND = { title: "sphere", end: "sphere", emotions: "sphere", problem: "scatter", dialog: "twin", compare: "twin", features: "orbit", orbit: "orbit",
    multitask: "windows", pipeline: "helix", cycle: "torus", security: "cube", layers: "layers", stats: "bars", demo: "ring" };
  // camera per shape: zoom, turn speed (rad/s), tilt
  const CAM = { sphere: [1, 0.22, 0.28], scatter: [0.9, 0.1, 0.18], helix: [1.05, 0.34, 0.12], torus: [1, 0.26, 0.55], layers: [1, 0.16, 0.5], bars: [1, 0.05, 0.2],
    ring: [1, 0.3, 0.7], cube: [1, 0.3, 0.35], windows: [0.95, 0.05, 0.12], orbit: [0.95, 0.2, 0.42], twin: [0.9, 0.12, 0.2] };

  const S = { shape: "", pts: null, stars: null, yaw: 0, last: 0, mx: 0, my: 0, tx: 0, ty: 0, k: "", zoom: 1, kick: 0, wired: false };

  function init() {
    S.pts = Array.from({ length: N }, (_, i) => ({ x: (rnd(i, 4) - 0.5) * 2, y: (rnd(i, 5) - 0.5) * 2, z: (rnd(i, 6) - 0.5) * 2, tx: 0, ty: 0, tz: 0 }));
    S.stars = Array.from({ length: STARS }, (_, i) => ({ x: (rnd(i, 7) - 0.5) * 6, y: (rnd(i, 8) - 0.5) * 4, z: rnd(i, 9) * 4 - 2, s: 0.4 + rnd(i, 10) }));
  }

  function setShape(name) {
    if (S.shape === name) return;
    S.shape = name;
    const f = SHAPES[name] || SHAPES.sphere;
    S.pts.forEach((p, i) => {
      [p.tx, p.ty, p.tz] = f(i);
      p.x += (rnd(i, 11) - 0.5) * 0.9; p.y += (rnd(i, 12) - 0.5) * 0.9; p.z += (rnd(i, 13) - 0.5) * 0.9;     // a burst, then the cloud gathers
    });
    S.kick = 1;
  }

  function wire(canvas) {
    if (S.wired) return;
    S.wired = true;
    const st = canvas.parentElement || document;
    st.addEventListener("pointermove", (e) => { S.tx = (e.clientX / innerWidth - 0.5) * 2; S.ty = (e.clientY / innerHeight - 0.5) * 2; }, { passive: true });
  }

  // a soft glow sprite, made once per colour: drawImage is far cheaper and cleaner than a big blurred arc per point
  const SPR = { rgb: "", c: null };
  function sprite(rgb) {
    if (SPR.rgb === rgb && SPR.c) return SPR.c;
    const c = document.createElement("canvas"); c.width = c.height = 64;
    const g = c.getContext("2d"), gr = g.createRadialGradient(32, 32, 0, 32, 32, 32);
    gr.addColorStop(0, `rgba(${rgb},0.85)`); gr.addColorStop(0.16, `rgba(${rgb},0.42)`); gr.addColorStop(0.45, `rgba(${rgb},0.07)`); gr.addColorStop(1, `rgba(${rgb},0)`);
    g.fillStyle = gr; g.fillRect(0, 0, 64, 64);
    SPR.rgb = rgb; SPR.c = c;
    return c;
  }

  function draw(canvas, t, rgb, kind) {
    if (!S.pts) init();
    wire(canvas);
    const g = canvas.getContext("2d"), W = canvas.width, H = canvas.height;
    if (!g || !W || !H) return;
    const still = reduce(), dt = Math.min(0.05, S.last ? (t - S.last) / 1000 : 0.016);
    S.last = t;
    setShape(KIND[kind] || "sphere");
    const cam = CAM[S.shape] || CAM.sphere;
    S.mx += (S.tx - S.mx) * 0.05; S.my += (S.ty - S.my) * 0.05;
    S.zoom += (cam[0] - S.zoom) * 0.04;
    if (cam[1] < 0.07) S.yaw += ((still ? 0 : Math.sin(t / 3200) * 0.42) - S.yaw) * 0.05;   // flat shapes only sway: edge-on they would vanish
    else if (!still) S.yaw += dt * cam[1] * (1 + S.kick * 1.8);
    S.kick *= 0.97;
    const ease = still ? 1 : 1 - Math.pow(0.0009, dt);              // frame-rate independent gathering
    const pulse = 1 + (still ? 0 : Math.sin(t / 900) * 0.02);

    const cy = Math.cos(S.yaw + S.mx * 0.5), sy = Math.sin(S.yaw + S.mx * 0.5), tilt = cam[2] + S.my * 0.25 - 0.1, ct = Math.cos(tilt), st = Math.sin(tilt);
    const scale = Math.min(W, H) * 0.30 * S.zoom * pulse, CAMZ = 3.6, cx = W / 2, cyy = H / 2 + H * 0.02;   // closer camera: stronger perspective
    const proj = (x, y, z) => {
      const x1 = x * cy + z * sy, z1 = -x * sy + z * cy, y1 = y * ct - z1 * st, z2 = y * st + z1 * ct, k = CAMZ / (CAMZ + z2);
      return [cx + x1 * scale * k, cyy - y1 * scale * k, z2, k];
    };
    const depth = (z) => Math.max(0, Math.min(1, 0.5 - z / 3.2));   // 1 = near the viewer, 0 = far: drives size, light and fog

    g.clearRect(0, 0, W, H);
    const dpr = W / canvas.clientWidth || 1;

    // a faint light in the middle, so the shape sits in space instead of on a flat screen
    const halo = g.createRadialGradient(cx, cyy, 0, cx, cyy, scale * 1.9);
    halo.addColorStop(0, `rgba(${rgb},0.10)`); halo.addColorStop(0.5, `rgba(${rgb},0.03)`); halo.addColorStop(1, `rgba(${rgb},0)`);
    g.fillStyle = halo; g.fillRect(0, 0, W, H);

    g.globalCompositeOperation = "lighter";

    // stars drifting slowly behind
    for (const s of S.stars) {
      const [px, py, z, k] = proj(s.x * 1.4, s.y * 1.4, s.z * 1.4 - 1);
      if (z < -CAMZ * 0.6) continue;                        // too close to the camera: it would blow up into a big square
      const sz = Math.max(1, Math.min(3, s.s * 1.3 * k) * dpr);
      g.fillStyle = `rgba(${rgb},${0.12 + 0.22 * s.s * (0.6 + 0.4 * Math.sin(t / 1200 + s.x * 9))})`;
      g.fillRect(Math.round(px), Math.round(py), sz, sz);
    }

    // a perspective floor of dots: the clearest cue that this is 3D
    for (let gx = -6; gx <= 6; gx++) for (let gz = -6; gz <= 6; gz++) {
      const [px, py, z, k] = proj(gx * 0.42, -1.75, gz * 0.42), a = 0.07 + depth(z) * 0.3;
      if (z < -CAMZ * 0.6) continue;
      const sz = Math.max(1, 1.4 * dpr * k);
      g.fillStyle = `rgba(${rgb},${a.toFixed(3)})`;
      g.fillRect(Math.round(px - sz / 2), Math.round(py - sz / 2), sz, sz);
    }

    // gather the cloud toward its shape
    const P = S.pts, out = new Array(N);
    for (let i = 0; i < N; i++) {
      const p = P[i];
      p.x += (p.tx - p.x) * ease; p.y += (p.ty - p.y) * ease; p.z += (p.tz - p.z) * ease;
      const breathe = still ? 0 : Math.sin(t / 1400 + i) * 0.01;
      out[i] = proj(p.x + breathe, p.y + breathe, p.z - breathe);
    }

    // links between neighbours, in three depth bands: near ones bright and thicker, far ones fade into fog
    const bands = [[], [], []];
    for (let i = 0; i < N; i++) {
      for (let j = i + 1; j <= i + 3 && j < N; j++) {
        const dx = P[i].x - P[j].x, dy = P[i].y - P[j].y, dz = P[i].z - P[j].z;
        if (dx * dx + dy * dy + dz * dz < 0.12) bands[Math.min(2, Math.floor(depth((out[i][2] + out[j][2]) / 2) * 3))].push(i, j);
      }
    }
    [[0.06, 0.6], [0.14, 0.8], [0.3, 1.1]].forEach(([a, w], b) => {
      const L = bands[b]; if (!L.length) return;
      g.strokeStyle = `rgba(${rgb},${a})`; g.lineWidth = Math.max(0.75, w * dpr);
      g.beginPath();
      for (let n = 0; n < L.length; n += 2) { const A = out[L[n]], B = out[L[n + 1]]; g.moveTo(A[0], A[1]); g.lineTo(B[0], B[1]); }
      g.stroke();
    });

    // the points, far ones first: a soft glow sprite + a crisp core, the nearest get a white-hot centre
    const spr = sprite(rgb), order = out.map((o, i) => i).sort((a, b) => out[b][2] - out[a][2]);
    for (const i of order) {
      const [px, py, z, k] = out[i], near = depth(z), r = (0.7 + near * 1.6) * dpr * k;
      if (near > 0.25) {
        const R = r * 5.5;
        g.globalAlpha = 0.15 + near * 0.55;
        g.drawImage(spr, px - R, py - R, R * 2, R * 2);
        g.globalAlpha = 1;
      }
      g.fillStyle = `rgba(${rgb},${(0.35 + near * 0.6).toFixed(3)})`;
      g.beginPath(); g.arc(px, py, r, 0, TAU); g.fill();
      if (near > 0.6) { g.fillStyle = "rgba(240,253,255,0.95)"; g.beginPath(); g.arc(px, py, r * 0.55, 0, TAU); g.fill(); }
    }

    // two thin gyroscope rings with a bright bead travelling along each
    for (let k = 0; k < 2; k++) {
      const R = 1.75 + k * 0.22, rot = (still ? 0 : t / (7000 + k * 3000)) * (k ? -1 : 1), pts = [];
      for (let a = 0; a <= 96; a++) {
        const th = a / 96 * TAU;
        pts.push(k ? proj(Math.cos(th) * R, Math.sin(rot) * 0.3, Math.sin(th) * R) : proj(Math.cos(th) * R, Math.sin(rot + th) * 0.08, Math.sin(th) * R));
      }
      g.lineWidth = Math.max(0.75, 0.9 * dpr);
      for (let a = 1; a < pts.length; a++) {             // each segment lit by its depth: the near half of the ring is brighter
        g.strokeStyle = `rgba(${rgb},${(0.06 + depth(pts[a][2]) * 0.3).toFixed(3)})`;
        g.beginPath(); g.moveTo(pts[a - 1][0], pts[a - 1][1]); g.lineTo(pts[a][0], pts[a][1]); g.stroke();
      }
      if (!still) {
        const b = pts[Math.floor(((t / (2600 + k * 1700)) % 1) * 96)], R2 = 7 * dpr * b[3];
        g.globalAlpha = 0.9; g.drawImage(spr, b[0] - R2, b[1] - R2, R2 * 2, R2 * 2); g.globalAlpha = 1;
      }
    }
    g.globalCompositeOperation = "source-over";
  }

  window.Stage3D = { draw, shapes: Object.keys(SHAPES), kinds: KIND };
})();
