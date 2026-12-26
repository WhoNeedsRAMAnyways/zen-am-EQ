// Test harness: loads the real extension files into jsdom with a mocked `browser` API.
"use strict";
const { JSDOM } = require("jsdom");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const EXT = path.join(__dirname, "..", "..", "extension");
const read = f => fs.readFileSync(path.join(EXT, f), "utf8");
const sleep = ms => new Promise(r => setTimeout(r, ms));

// Every jsdom window we open is tracked so timers can't keep Node alive after a test ends.
const windows = new Set();
function closeAll({ keep = false } = {}) {
  for (const w of [...windows]) { if (keep && w.__keep) continue; try { w.close(); } catch {} windows.delete(w); }
}

const GAINS = [2, 1.5, 0, 0, 0, -1, 0, 1, 2, 3];
const PRESETS = ["flat", "bass", "vocal", "bright", "Rock", "Pop", "Hip-Hop", "Electronic", "R&B", "Jazz", "Classical", "Acoustic", "Metal", "Country", "Lo-fi", "Podcast"];

/** A realistic snapshot, shaped exactly like service/site_eq_core.snapshot(). */
function snapshot(over = {}) {
  return {
    sink_ok: true, volume: 100,
    state: { preamp_db: -3, gains: [...GAINS], freqs: [31, 62, 125, 250, 500, 1000, 2000, 4000, 8000, 16000], q: Array(10).fill(1) },
    presets: [...PRESETS],
    rules: [{ name: "Apple Music", match: "Apple Music", regex: false }],
    streams: [
      { routed: true, id: 1, app: "Zen", name: "Playlist - Apple Music" },
      { routed: false, id: 2, app: "Zen", name: "Some Video - YouTube" },
    ],
    profiles: [
      { kind: "song", key: "a|s", label: "Artist A – Hit", active: false },
      { kind: "artist", key: "a", label: "Artist A", active: true },
    ],
    auto: { enabled: false, track: "Hit", artist: "Artist A", songKey: "a|s", artistKey: "a", applied: { kind: "artist", label: "Artist A" } },
    ...over,
  };
}
const clone = o => JSON.parse(JSON.stringify(o));

/** Boot popup.html + popup.js. Every command the UI sends lands in `cmds`; `snap()` swaps what the "service" returns. */
async function bootPopup({ token = "TOKEN123", snap = snapshot(), tabTitle = "\u200eSome Playlist - Apple Music", respond } = {}) {
  const cmds = [], store = token === null ? {} : { token };
  let current = clone(snap), delay = 0;
  const dom = await JSDOM.fromFile(path.join(EXT, "popup.html"), {
    runScripts: "dangerously", resources: "usable", pretendToBeVisual: true,
    beforeParse(w) {
      w.HTMLCanvasElement.prototype.getContext = () => new Proxy({}, { get: () => () => {}, set: () => true });
      // The popup polls every 2000ms. Record what it asks for, but run it fast so tests don't wait seconds.
      const realSetInterval = w.setInterval.bind(w); w.__intervals = [];
      w.setInterval = (f, ms, ...a) => { w.__intervals.push(ms); return realSetInterval(f, Math.min(ms, 60), ...a); };
      w.browser = {
        runtime: {
          sendMessage: async msg => {
            if (msg.type !== "api") return;
            cmds.push(msg.body);
            if (delay) await sleep(delay);
            if (respond) return respond(msg, current);
            if (msg.token !== "TOKEN123") return { error: "Token rejected. Re-copy it from ~/.config/site-eq/token." };
            return current;
          },
        },
        storage: { local: { get: async () => store, set: async o => { Object.assign(store, o); } } },
        tabs: { query: async () => [{ title: tabTitle }] },
      };
    },
  });
  const w = dom.window, d = w.document; windows.add(w);
  for (let i = 0; i < 60 && d.getElementById("status").textContent === "connecting…"; i++) await sleep(25);   // wait for the first reply
  await sleep(30);
  return {
    dom, w, d, cmds, store,
    $: id => d.getElementById(id),
    snap: s => { current = clone(s); },
    latency: ms => { delay = ms; },
    fire: (el, type, init) => el.dispatchEvent(new w.Event(type, { bubbles: true, cancelable: true, ...init })),
    key: (el, key) => el.dispatchEvent(new w.KeyboardEvent("keydown", { key, bubbles: true })),
    sent: pred => cmds.some(pred),
    clear: () => { cmds.length = 0; },
    keep: () => { w.__keep = true; },
    close: () => { dom.window.close(); windows.delete(w); },
  };
}

/** Boot content.js into a fake music.apple.com page. */
async function bootContent({ width = 1280, height = 700, storage = {}, top = true } = {}) {
  const dom = new JSDOM("<!doctype html><body><iframe id=f></iframe></body>", { runScripts: "outside-only", pretendToBeVisual: true, url: "https://music.apple.com/us/browse" });
  windows.add(dom.window);
  const win = top ? dom.window : dom.window.document.getElementById("f").contentWindow;
  const host0 = win;
  for (const [k, v] of Object.entries(storage)) win.localStorage.setItem(k, v);
  Object.defineProperty(win, "innerWidth", { value: width }); Object.defineProperty(win, "innerHeight", { value: height });
  const sent = [];
  win.browser = { runtime: { getURL: p => "moz-extension://test/" + p, sendMessage: m => sent.push(m) } };
  win.eval(read("content.js"));
  const host = win.document.getElementById("zen-am-eq-host");
  const out = { dom, win, host, sent, width, height };
  if (!host) return out;
  const root = host.shadowRoot, btn = root.querySelector("button"), frame = root.querySelector("iframe");
  const rect = { left: width - 60, top: height - 150, right: width - 20, bottom: height - 110, width: 40, height: 40 };
  btn.getBoundingClientRect = () => rect; host.getBoundingClientRect = () => rect;
  btn.setPointerCapture = () => {};
  const ev = (t, x, y) => { const e = new win.MouseEvent(t, { bubbles: true, clientX: x, clientY: y }); Object.defineProperty(e, "pointerId", { value: 1 }); btn.dispatchEvent(e); };
  const click = (jitter = 0) => { ev("pointerdown", 100, 100); if (jitter) ev("pointermove", 100 + jitter, 100); ev("pointerup", 100 + jitter, 100); };
  return Object.assign(out, { root, btn, frame, rect, ev, click, open: () => frame.classList.contains("show"),
    ready: () => win.dispatchEvent(new win.MessageEvent("message", { data: "zen-am-eq-ready" })) });
}

/** Load background.js in a sandbox with a mocked browser + fetch. */
function bootBackground({ fetchImpl } = {}) {
  let listener = null; const calls = { openPopup: 0, fetch: [] };
  const browser = {
    runtime: { onMessage: { addListener: f => { listener = f; } } },
    browserAction: { openPopup: () => { calls.openPopup++; return Promise.resolve(); } },
  };
  const fetch = async (url, init) => { calls.fetch.push({ url, init }); return fetchImpl(url, init); };
  const ctx = vm.createContext({ browser, fetch, console, JSON });
  vm.runInContext(read("background.js"), ctx);
  return { send: msg => listener(msg), calls, hasListener: () => !!listener };
}

module.exports = { closeAll, EXT, read, sleep, snapshot, clone, bootPopup, bootContent, bootBackground, PRESETS, GAINS };
