// Jarvis's helper in Minecraft. Started by plugins/minecraft.py:
//   node bot.js <host> <port> <your nickname> <control port>
// It joins the world (a world opened to LAN, or a server in offline mode) as «Jarvis» and takes orders over HTTP
// on 127.0.0.1:<control port>: POST /cmd {"cmd": "come" | "follow" | "stop" | "collect" | "build" | "guard" | "give" |
// "status" | "quit", ...}. Every answer is a short Russian sentence that Jarvis says aloud.
"use strict";

const http = require("http");
const mineflayer = require("mineflayer");
const { pathfinder, Movements, goals } = require("mineflayer-pathfinder");
const collectBlock = require("mineflayer-collectblock").plugin;
const pvp = require("mineflayer-pvp").plugin;

const [host = "127.0.0.1", port = "25565", owner = "", ctlPort = "50790"] = process.argv.slice(2);
const state = { ready: false, error: "", task: "", guard: null };

const bot = mineflayer.createBot({ host, port: Number(port), username: "Jarvis", auth: "offline", version: false });
bot.loadPlugin(pathfinder);
bot.loadPlugin(collectBlock);
bot.loadPlugin(pvp);

bot.once("spawn", () => {
  const moves = new Movements(bot);
  moves.canDig = true;
  moves.allow1by1towers = true;
  bot.pathfinder.setMovements(moves);
  // without limits a path to an unreachable block can grow until the computer runs out of memory
  bot.pathfinder.thinkTimeout = 4000;      // ms to plan one path
  bot.pathfinder.tickTimeout = 30;         // ms of planning per game tick, so the bot never freezes
  bot.pathfinder.searchRadius = 48;
  state.ready = true;
  bot.chat("Джарвис на связи.");
});
bot.on("kicked", (why) => { state.error = "сервер отключил бота: " + JSON.stringify(why).slice(0, 160); state.ready = false; });
bot.on("error", (e) => { state.error = String(e.message || e).slice(0, 200); });
bot.on("end", () => { state.ready = false; setTimeout(() => process.exit(0), 300); });
bot.on("death", () => { state.task = ""; });

// ------------------------------------------------------------------ helpers

function me() {
  const p = owner ? bot.players[owner] : Object.values(bot.players).find((x) => x.username !== bot.username);
  return p && p.entity ? p.entity : null;
}

const LOGS = ["oak_log", "birch_log", "spruce_log", "jungle_log", "acacia_log", "dark_oak_log", "mangrove_log", "cherry_log"];
const WORDS = {   // the stem of what you say (any case ending) -> the block names to look for
  "дерев": LOGS, "древес": LOGS, "бревн": LOGS, "брёвн": LOGS, "брев": LOGS, "брёв": LOGS, "доск": LOGS,
  "камн": ["stone", "cobblestone", "deepslate"], "камен": ["stone", "cobblestone", "deepslate"], "булыжн": ["cobblestone", "stone"],
  "угл": ["coal_ore", "deepslate_coal_ore"], "угол": ["coal_ore", "deepslate_coal_ore"],
  "желез": ["iron_ore", "deepslate_iron_ore"], "золот": ["gold_ore", "deepslate_gold_ore"],
  "алмаз": ["diamond_ore", "deepslate_diamond_ore"], "мед": ["copper_ore", "deepslate_copper_ore"],
  "песк": ["sand"], "песок": ["sand"], "земл": ["dirt", "grass_block"], "глин": ["clay"], "гравий": ["gravel"], "гравия": ["gravel"],
};

function blockIds(word) {
  const w = String(word || "").toLowerCase();
  const names = Object.entries(WORDS).find(([k]) => w.includes(k))?.[1] || [w.replace(/ /g, "_")];
  return names.map((n) => bot.registry.blocksByName[n]?.id).filter((x) => x !== undefined);
}

// You are out of its sight (more than a few chunks away): say where it is and how to bring it.
function far() {
  const at = bot.entity.position.floored();
  const nick = owner || "ваш_ник";
  return `Не вижу тебя: я на ${at.x} ${at.y} ${at.z}. Подойди или напиши в чате /tp Jarvis ${nick}.`;
}

function count(nameLike) {
  return bot.inventory.items().filter((i) => i.name.includes(nameLike)).reduce((a, i) => a + i.count, 0);
}

// A block it can reach like a player: open to the air on some side (on the surface or in a cave), not deep in the rock.
const SIDES = [[1, 0, 0], [-1, 0, 0], [0, 1, 0], [0, -1, 0], [0, 0, 1], [0, 0, -1]];
function exposed(pos) {
  return SIDES.some(([x, y, z]) => { const b = bot.blockAt(pos.offset(x, y, z)); return b && (b.name === "air" || b.name === "cave_air" || b.name === "water"); });
}

const NEEDS_PICK = /stone|cobble|deepslate|_ore$/;
function hasPickaxe() { return bot.inventory.items().some((i) => i.name.endsWith("_pickaxe")); }

async function collect(word, n) {
  const ids = blockIds(word);
  if (!ids.length) return `Не знаю такой блок: ${word}.`;
  const sample = bot.registry.blocks[ids[0]];
  if (sample && NEEDS_PICK.test(sample.name) && !hasPickaxe()) return "Для камня и руды мне нужна кирка: брось мне кирку, и я начну.";
  state.task = "collect";
  const total = () => bot.inventory.items().reduce((a, i) => a + i.count, 0);
  const start = total();
  let got = 0, misses = 0;
  const tried = new Set();
  while (got < n && state.task === "collect") {
    const blocks = bot.findBlocks({ matching: ids, maxDistance: 32, count: 64 }).filter(exposed).slice(0, Math.min(4, n - got));
    const targets = blocks.map((p) => bot.blockAt(p)).filter((b) => b && !tried.has(b.position.toString()));
    if (!targets.length) break;
    let ok = 0;
    for (const target of targets) {           // one block at a time: an unreachable one is skipped, not fatal
      if (state.task !== "collect") break;
      try { await bot.collectBlock.collect(target, { ignoreNoPath: true }); ok++; } catch (e) { tried.add(target.position.toString()); }
    }
    got += ok;
    if (!ok && ++misses >= 3) break;
  }
  state.task = "";
  await bot.waitForTicks(20);                      // a second for the last drops to be picked up
  const picked = total() - start;
  if (picked > 0) return `Добыл ${picked}. Скажи «бот отдай», и я принесу.`;
  return got ? `Выкопал ${got} блоков, но подобрать не смог.` : `Рядом нет: ${word}.`;
}

// A small hut 5×5, walls 3 high with a door gap, a flat roof, from planks or cobblestone in the inventory.
async function buildHouse() {
  const mat = bot.inventory.items().find((i) => /_planks$|^cobblestone$|^stone$|^dirt$/.test(i.name));
  if (!mat) return "Нужны доски, булыжник или земля в инвентаре. Скажи «бот добудь 20 дерева».";
  const need = 5 * 4 * 3 - 2 + 25;
  const have = count(mat.name);
  state.task = "build";
  const base = bot.entity.position.floored().offset(2, 0, 2);
  const spots = [];
  for (let y = 0; y < 3; y++) for (let x = 0; x < 5; x++) for (let z = 0; z < 5; z++) {
    const edge = x === 0 || x === 4 || z === 0 || z === 4;
    const door = x === 2 && z === 0 && y < 2;
    if (edge && !door) spots.push(base.offset(x, y, z));
  }
  for (let x = 0; x < 5; x++) for (let z = 0; z < 5; z++) spots.push(base.offset(x, 3, z));
  let placed = 0;
  const { Vec3 } = require("vec3");
  for (const pos of spots) {
    if (state.task !== "build") break;
    const item = bot.inventory.items().find((i) => i.name === mat.name);
    if (!item) break;
    if (bot.blockAt(pos)?.name !== "air") continue;
    const below = [new Vec3(0, -1, 0), new Vec3(1, 0, 0), new Vec3(-1, 0, 0), new Vec3(0, 0, 1), new Vec3(0, 0, -1), new Vec3(0, 1, 0)]
      .map((d) => ({ ref: bot.blockAt(pos.plus(d)), face: d.scaled(-1) })).find((x) => x.ref && x.ref.name !== "air");
    if (!below) continue;
    try {
      await bot.pathfinder.goto(new goals.GoalNear(pos.x, pos.y, pos.z, 3));
      await bot.equip(item, "hand");
      await bot.placeBlock(below.ref, below.face);
      placed++;
    } catch (e) { /* a block in the way or out of reach: go on with the next one */ }
  }
  state.task = "";
  return placed >= spots.length - 2 ? "Дом готов!" : `Поставил ${placed} из ${spots.length} блоков${have < need ? `: материала мало, нужно около ${need}` : ""}.`;
}

function guard() {
  state.task = "guard";
  clearInterval(state.guard);
  state.guard = setInterval(() => {
    if (state.task !== "guard") return clearInterval(state.guard);
    const hostile = bot.nearestEntity((e) => e.type === "hostile" && e.position.distanceTo(bot.entity.position) < 16);
    if (hostile) bot.pvp.attack(hostile);
    else {
      const p = me();
      if (p && p.position.distanceTo(bot.entity.position) > 4) bot.pathfinder.setGoal(new goals.GoalFollow(p, 2), true);
    }
  }, 700);
  return "Охраняю тебя.";
}

async function give() {
  const p = me();
  if (!p) return far();
  await bot.pathfinder.goto(new goals.GoalNear(p.position.x, p.position.y, p.position.z, 2));
  await bot.lookAt(p.position.offset(0, 1.6, 0));
  const loot = () => bot.inventory.items().filter((i) => !/sword|pickaxe|axe|shovel/.test(i.name));   // keeps its tools
  const before = loot().reduce((a, i) => a + i.count, 0);
  if (!before) return "У меня ничего нет.";
  for (const item of loot()) {
    try { await bot.tossStack(item); } catch (e) { /* some servers do not confirm the click: the stack is usually gone anyway */ }
  }
  const given = before - loot().reduce((a, i) => a + i.count, 0);
  return given ? `Отдал ${given} предметов.` : "Не получилось выбросить вещи.";
}

function status() {
  const items = bot.inventory.items().slice(0, 6).map((i) => `${i.name.replace(/_/g, " ")} ${i.count}`).join(", ");
  return `Здоровье ${Math.round(bot.health)} из 20, еда ${Math.round(bot.food)}. ${items ? "В инвентаре: " + items + "." : "Инвентарь пуст."}`;
}

function stopAll() {
  state.task = "";
  clearInterval(state.guard);
  bot.pathfinder.setGoal(null);
  try { bot.pvp.stop(); } catch (e) { /* not fighting */ }
  try { bot.collectBlock.cancelTask(); } catch (e) { /* not collecting */ }
  return "Стою.";
}

async function run(c) {
  if (c.cmd === "ping") return state.ready ? "ok" : state.error || "подключаюсь";
  if (!state.ready) return state.error ? `Бот не в игре: ${state.error}` : "Бот ещё заходит в мир.";
  const p = me();
  switch (c.cmd) {
    case "come":
      if (!p) return far();
      stopAll();
      bot.pathfinder.setGoal(new goals.GoalNear(p.position.x, p.position.y, p.position.z, 2));
      return "Иду к тебе.";
    case "follow":
      if (!p) return far();
      stopAll(); state.task = "follow";
      bot.pathfinder.setGoal(new goals.GoalFollow(p, 2), true);
      return "Следую за тобой.";
    case "stop": return stopAll();
    case "collect": stopAll(); return collect(c.what || "дерево", Math.max(1, Math.min(64, Number(c.n) || 10)));
    case "build": stopAll(); return buildHouse();
    case "guard": stopAll(); return guard();
    case "give": stopAll(); return give();
    case "status": return status();
    case "quit": setTimeout(() => bot.quit(), 200); return "Выхожу из игры.";
    default: return "Не понял команду.";
  }
}

http.createServer((req, res) => {
  if (req.method !== "POST" || req.url !== "/cmd") { res.writeHead(404); return res.end(); }
  const parts = [];
  let size = 0;
  req.on("data", (d) => { parts.push(d); size += d.length; if (size > 4096) req.destroy(); });
  req.on("end", async () => {
    let reply;
    const body = Buffer.concat(parts).toString("utf8");          // whole, then decoded: a Russian letter is never cut in two
    try { reply = await run(JSON.parse(body || "{}")); } catch (e) { reply = "Ошибка: " + String(e.message || e).slice(0, 120); }
    res.writeHead(200, { "Content-Type": "application/json; charset=utf-8" });
    res.end(JSON.stringify({ reply, ready: state.ready, task: state.task }));
  });
}).listen(Number(ctlPort), "127.0.0.1");
