if (window.parent !== window) window.parent.postMessage('zen-am-eq-ready', '*');
// Transport: talks to the local Site EQ service over HTTP.
const msgListeners = [];
let TOKEN = null;
const clean = s => String(s).replace(/[^A-Za-z0-9_-]/g, "");  // tokens are url-safe; drops whitespace and the zsh "%" marker
const port = {
  onMessage: {addListener: f => msgListeners.push(f)},
  onDisconnect: {addListener() {}},
  async postMessage(m) {
    const emit = r => msgListeners.forEach(f => f(r));
    if (!TOKEN) return emit({error: "Not paired yet. Paste your token above."});
    emit(await browser.runtime.sendMessage({type: "api", token: TOKEN, body: m}).catch(e => ({error: "Extension background not responding [" + e.message + "]"})));
  }
};
const $ = id => document.getElementById(id);
// Safe DOM builder: text always goes in via textContent, never as markup.
const h = (tag, cls, text, attrs = {}) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; for (const k in attrs) e.setAttribute(k, attrs[k]); return e; };
const FREQ = ["31", "62", "125", "250", "500", "1k", "2k", "4k", "8k", "16k"];
const fmt = v => (v > 0 ? "+" : "") + Number(v).toFixed(1);
let poll;
const send = m => { try { port.postMessage(m); } catch (e) { clearInterval(poll); } };
const timers = {}, touched = {};
const throttle = (k, m) => { clearTimeout(timers[k]); timers[k] = setTimeout(() => send(m), 40); };
const touch = k => touched[k] = Date.now();
let dragging = false;
addEventListener("pointerdown", () => dragging = true); addEventListener("pointerup", () => setTimeout(() => dragging = false, 700));
const fresh = k => !dragging && (!touched[k] || Date.now() - touched[k] > 1200);
let gains = Array(10).fill(0), activePreset = null;

// ---- EQ curve ----
function drawCurve() {
  const c = $("curve"), g = c.getContext("2d"), W = c.width, H = c.height;
  g.clearRect(0, 0, W, H);
  g.strokeStyle = "#33333d"; g.lineWidth = 1;
  [-12, -6, 0, 6, 12].forEach(d => { const y = H / 2 - d / 12 * (H / 2 - 4); g.beginPath(); g.moveTo(0, y); g.lineTo(W, y); g.globalAlpha = d ? .5 : 1; g.stroke(); });
  g.globalAlpha = 1;
  const xs = gains.map((_, i) => 12 + i * (W - 24) / 9), ys = gains.map(v => H / 2 - v / 12 * (H / 2 - 4));
  g.beginPath(); g.moveTo(xs[0], ys[0]);
  for (let i = 0; i < 9; i++) { const mx = (xs[i] + xs[i + 1]) / 2; g.bezierCurveTo(mx, ys[i], mx, ys[i + 1], xs[i + 1], ys[i + 1]); }
  g.strokeStyle = "#7c9cff"; g.lineWidth = 2; g.stroke();
  g.lineTo(xs[9], H / 2); g.lineTo(xs[0], H / 2); g.closePath(); g.fillStyle = "rgba(124,156,255,.18)"; g.fill();
  xs.forEach((x, i) => { g.beginPath(); g.arc(x, ys[i], 2.5, 0, 7); g.fillStyle = "#7c9cff"; g.fill(); });
}

// ---- build band sliders ----
FREQ.forEach((f, i) => {
  const d = h("div", "band"), s = h("input", null, null, {type: "range", id: "b" + i, min: "-12", max: "12", step: "0.5", value: "0"});
  d.append(h("div", "v", "0", {id: "bv" + i}), s, h("div", "f", f));
  $("bands").appendChild(d);
  const set = v => { s.value = v; gains[i] = +v; $("bv" + i).textContent = fmt(v); drawCurve(); touch("band"); throttle("b" + i, {cmd: "band", n: i + 1, db: +v}); };
  s.oninput = () => set(s.value);
  s.ondblclick = () => set(0);
  s.onwheel = e => { e.preventDefault(); set(Math.max(-12, Math.min(12, +s.value + (e.deltaY < 0 ? .5 : -.5)))); };
});
$("reset").onclick = () => { activePreset = null; send({cmd: "preset", name: "flat"}); };

// ---- volume / preamp ----
$("vol").oninput = e => { $("volOut").textContent = e.target.value + "%"; touch("vol"); throttle("v", {cmd: "volume", pct: +e.target.value}); };
$("pre").oninput = e => { $("preOut").textContent = fmt(e.target.value) + " dB"; touch("pre"); throttle("p", {cmd: "preamp", db: +e.target.value}); };

// ---- presets ----
$("save").onclick = () => { const n = $("saveName").value.trim(); if (n) { send({cmd: "save", name: n}); activePreset = n; $("saveName").value = ""; } };
$("saveName").onkeydown = e => { if (e.key === "Enter") $("save").click(); };

// ---- track profiles ----
$("saveSong").onclick = () => send({cmd: "saveProfile", kind: "song"});
$("saveArtist").onclick = () => send({cmd: "saveProfile", kind: "artist"});
function showProfiles(r) {
  const a = r.auto || {}, has = !!a.track;
  $("nowPlaying").textContent = has ? "Now playing: " + a.artist + " – " + a.track + (a.applied ? "  ·  using " + a.applied.kind + (a.applied.label ? " “" + a.applied.label + "”" : "") : "") : "Nothing playing on Apple Music.";
  $("saveSong").disabled = $("saveArtist").disabled = !has;
  const box = $("profiles"); box.replaceChildren();
  if (!r.profiles.length) box.append(h("span", "hint", "No profiles yet."));
  r.profiles.forEach(p => {
    const c = h("span", "chip" + (p.active ? " active" : ""), (p.kind === "song" ? "♪" : "★") + " " + p.label), x = h("span", "x", "×", {title: "Delete"});
    x.onclick = () => send({cmd: "deleteProfile", kind: p.kind, key: p.key});
    c.append(x); box.appendChild(c);
  });
}

// ---- auto genre (opt-in) ----
$("autoGenre").onchange = e => { touch("auto"); send({cmd: "autoGenre", on: e.target.checked}); };
function showAuto(a) {
  if (fresh("auto")) $("autoGenre").checked = !!a.enabled;
  const el = $("autoStatus");
  if (!a.enabled) el.textContent = "Off. When on, each new track's artist and title is sent to Apple's iTunes Search API to find its genre, then the matching preset is applied. Results are cached on this machine.";
  else if (a.applied && a.applied.kind !== "genre") el.textContent = "On. This track uses your " + a.applied.kind + " profile, so no lookup was needed.";
  else if (a.error) el.textContent = "Couldn't look up “" + a.track + "”: " + a.error;
  else if (a.track) el.textContent = "“" + a.track + "” · " + (a.genre || "genre unknown") + (a.preset ? " → " + a.preset + " preset" : " → no matching preset, EQ unchanged");
  else el.textContent = "On. Waiting for a track on music.apple.com…";
}

// ---- rules ----
const addRule = () => { const m = $("ruleText").value.trim(); if (m) { send({cmd: "addRule", match: m, name: m}); $("ruleText").value = ""; } };
$("addRule").onclick = addRule;
$("ruleText").onkeydown = e => { if (e.key === "Enter") addRule(); };
$("addTab").onclick = async () => {
  const [t] = await browser.tabs.query({active: true, currentWindow: true});
  const title = (t && t.title || "").replace(/\u200e/g, "");
  $("ruleText").value = title.split(/ [-–|·] /).pop() || title; $("ruleText").focus(); $("ruleText").select();
};

// ---- host messages ----
port.onMessage.addListener(r => {
  $("err").hidden = !r.error;
  if (r.error) { $("err").textContent = r.error; $("status").textContent = "○ offline"; $("status").className = "pill bad"; if (/token|paired/i.test(r.error)) $("pair").hidden = false; return; }
  const p = $("status"); p.textContent = r.sink_ok ? "● EQ online" : "○ EQ sink offline"; p.className = "pill " + (r.sink_ok ? "ok" : "bad");
  document.querySelectorAll(".card").forEach(c => c.classList.toggle("disabled", !r.sink_ok));
  if (fresh("vol") && r.volume != null) { $("vol").value = r.volume; $("volOut").textContent = r.volume + "%"; }
  if (fresh("pre")) { $("pre").value = r.state.preamp_db; $("preOut").textContent = fmt(r.state.preamp_db) + " dB"; }
  if (fresh("band")) { gains = r.state.gains.map(Number); gains.forEach((g, i) => { $("b" + i).value = g; $("bv" + i).textContent = fmt(g); }); drawCurve(); }
  if (r.auto) showAuto(r.auto);
  showProfiles(r);
  $("presets").replaceChildren();
  r.presets.forEach(n => {
    const b = h("span", "chip" + (n === activePreset ? " active" : ""), n);
    b.onclick = () => { activePreset = n; touched.band = 0; touched.pre = 0; send({cmd: "preset", name: n}); };
    $("presets").appendChild(b);
  });
  $("rules").replaceChildren();
  if (!r.rules.length) $("rules").append(h("span", "hint", "No sites routed. Add one below."));
  r.rules.forEach(x => {
    const c = h("span", "chip", x.match), rm = h("span", "x", "×", {title: "Remove"});
    rm.onclick = () => send({cmd: "removeRule", match: x.match}); c.append(rm); $("rules").appendChild(c);
  });
  $("streams").replaceChildren(...(r.streams.length
    ? r.streams.map(s => { const li = h("li", s.routed ? "on" : ""); li.append(h("span", "tag", s.routed ? "EQ" : "bypass"), s.name || s.app); return li; })
    : [h("li", "empty", "Nothing playing")]));
});
$("saveToken").onclick = async () => {
  const t = clean($("token").value); if (!t) return;
  await browser.storage.local.set({token: t}); TOKEN = t; $("token").value = ""; $("pair").hidden = true; send({cmd: "get"});
};
$("token").onkeydown = e => { if (e.key === "Enter") $("saveToken").click(); };
drawCurve();
browser.storage.local.get("token").then(s => {
  TOKEN = clean(s.token || "") || null; $("pair").hidden = !!TOKEN;
  send({cmd: "get"}); poll = setInterval(() => send({cmd: "get"}), 2000);
});
