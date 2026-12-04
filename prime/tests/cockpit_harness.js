// Прогон jv-cockpit.js без браузера: поддельные window/document/canvas. Печатает "@@OK@@{json}" или падает.
"use strict";
const fs = require("fs");
const vm = require("vm");
const src = fs.readFileSync(process.argv[2], "utf8");

const calls = { fillRect: 0, arc: 0, lineTo: 0, fillText: [], strokes: 0 };
const ctx = new Proxy({}, {
  get(_t, k) {
    if (k === "createRadialGradient") return () => ({ addColorStop() {} });
    if (k === "fillText") return (t) => calls.fillText.push(t);
    if (k in calls && typeof calls[k] === "number") return () => { calls[k]++; };
    if (k === "stroke") return () => { calls.strokes++; };
    return () => {};
  },
  set() { return true; },
});
const canvas = { clientWidth: 800, clientHeight: 600, width: 0, height: 0, isConnected: true, getContext: () => ctx };
const tabs = [];
const store = {};
const S = { status: "listening", asleep: false };
const sandbox = {
  window: { JV: { $: () => null, esc: (s) => String(s), api: async () => ({}), toast() {}, svg: () => "", tab: (d) => tabs.push(d), S },
            devicePixelRatio: 1, addEventListener() {}, removeEventListener() {} },
  localStorage: { getItem: (k) => store[k] || null, setItem: (k, v) => { store[k] = v; } },
  matchMedia: () => ({ matches: false }), performance: { now: () => 5000 }, document: { hidden: false },
  requestAnimationFrame: () => 1, cancelAnimationFrame() {}, setInterval: () => 1, clearInterval() {}, Math, JSON, Date, Object, Array, Map, Promise,
};
sandbox.window.window = sandbox.window;
vm.createContext(sandbox);
vm.runInContext(src, sandbox);
const K = sandbox.window.JVCockpit;
const out = { tab: tabs.map((t) => t.id), nodes: K.NODES.length, states: {}, modes: {} };

for (const mode of ["brain", "minimal", "creative"]) {
  K.P.mode = mode;
  calls.fillRect = 0; calls.arc = 0; calls.fillText = []; calls.strokes = 0;
  for (let t = 0; t < 5; t++) K.draw(canvas, 1000 + t * 16);
  out.modes[mode] = { fillRect: calls.fillRect, arc: calls.arc, labels: [...new Set(calls.fillText)], strokes: calls.strokes };
}
// состояния
const st = (s, extra) => { Object.assign(S, { status: "listening", asleep: false }, s); K.C.engine = extra || null; K.C.tasks = new Map(); return K.STATES[K.stateKey()].t; };
out.states.idle = st({});
out.states.listen = st({ status: "recording" });
out.states.think = st({ status: "thinking" });
out.states.auto = st({}, { access_level: "autopilot" });
out.states.sleep = st({ asleep: true });
// события: задачи, трасса, карточки, косяки
K.P.mode = "brain";
Object.assign(S, { status: "listening", asleep: false }); K.C.engine = null;
K.onEvent({ type: "task", task: { id: "t1", title: "Музыка", status: "running", domain: "media", created: 1 } }, {});
K.onEvent({ type: "trace", trace: { stage: "tool", nodes: ["comms", "llm"], detail: "открываю чат", ok: true } }, {});
K.onEvent({ type: "approval", approval: { id: "a1", title: "Удалить", decision: "pending", expires_at: 9e9 } }, {});
K.onEvent({ type: "defect", defect: { id: "d1", root_cause_code: "chat_not_found" } }, {});
K.onEvent({ type: "level", v: 2800 }, {});
out.afterEvents = { tasks: K.C.tasks.size, trace: K.C.trace.length, approvals: K.C.approvals.size, defects: K.C.defects.length,
                    pulses: K.C.pulses.map((p) => p.node), level: K.C.level, state: K.STATES[K.stateKey()].t };
K.onEvent({ type: "approval", approval: { id: "a1", decision: "approved" } }, {});
out.afterDecision = K.C.approvals.size;
K.onEvent({ type: "trace", trace: { stage: "tool", nodes: ["not_a_node"] } }, {});
out.unknownNodeIgnored = !K.C.pulses.some((p) => p.node === "not_a_node");
calls.fillRect = 0; K.draw({ ...canvas, clientWidth: 0 }, 1); out.zeroSizeDraws = calls.fillRect;
console.log("@@OK@@" + JSON.stringify(out));
