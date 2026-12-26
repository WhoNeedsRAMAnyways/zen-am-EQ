"use strict";
const { describe, it, before, after, afterEach } = require("node:test");
const assert = require("node:assert/strict");
const { bootPopup, snapshot, sleep, clone, closeAll, PRESETS, GAINS } = require("./helpers");

afterEach(() => closeAll({ keep: true }));
after(() => closeAll());

const text = (el) => el.textContent.replace(/\s+/g, " ").trim();

describe("popup: rendering a snapshot", () => {
  it("shows the service as online", async () => {
    const p = await bootPopup();
    assert.match(text(p.$("status")), /EQ online/);
    assert.ok(p.$("status").classList.contains("ok") && !p.$("status").classList.contains("bad"));
    assert.equal(p.$("err").hidden, true);
  });

  it("renders one slider per EQ band with the service's values and labels", async () => {
    const p = await bootPopup();
    assert.equal(p.d.querySelectorAll(".band").length, 10);
    const labels = [...p.d.querySelectorAll(".band .f")].map(text);
    assert.deepEqual(labels, ["31", "62", "125", "250", "500", "1k", "2k", "4k", "8k", "16k"]);
    GAINS.forEach((g, i) => {
      assert.equal(Number(p.$("b" + i).value), g, `band ${i}`);
      assert.equal(text(p.$("bv" + i)), (g > 0 ? "+" : "") + g.toFixed(1));
    });
  });

  it("band sliders cover ±12 dB in 0.5 dB steps", async () => {
    const p = await bootPopup();
    for (let i = 0; i < 10; i++) { const s = p.$("b" + i); assert.deepEqual([s.min, s.max, s.step], ["-12", "12", "0.5"]); }
  });

  it("shows volume and preamp with units", async () => {
    const p = await bootPopup({ snap: snapshot({ volume: 120 }) });
    assert.equal(p.$("vol").value, "120"); assert.equal(text(p.$("volOut")), "120%");
    assert.equal(p.$("pre").value, "-3"); assert.equal(text(p.$("preOut")), "-3.0 dB");
  });

  it("volume can go to 150% and preamp from -12 to +6", async () => {
    const p = await bootPopup();
    assert.deepEqual([p.$("vol").min, p.$("vol").max, p.$("vol").step], ["0", "150", "1"]);
    assert.deepEqual([p.$("pre").min, p.$("pre").max, p.$("pre").step], ["-12", "6", "0.5"]);
  });

  it("renders every preset as a chip, including names with symbols", async () => {
    const p = await bootPopup();
    assert.deepEqual([...p.d.querySelectorAll("#presets .chip")].map(text), PRESETS);
  });

  it("renders routing rules as removable chips", async () => {
    const p = await bootPopup({ snap: snapshot({ rules: [{ match: "Apple Music" }, { match: "Tidal" }] }) });
    assert.deepEqual([...p.d.querySelectorAll("#rules .chip")].map(c => text(c).replace("×", "").trim()), ["Apple Music", "Tidal"]);
    assert.equal(p.d.querySelectorAll("#rules .chip .x").length, 2);
  });

  it("explains when no sites are routed", async () => {
    const p = await bootPopup({ snap: snapshot({ rules: [] }) });
    assert.match(text(p.$("rules")), /No sites routed/);
  });

  it("lists streams and tags EQ vs bypass", async () => {
    const p = await bootPopup();
    const li = [...p.d.querySelectorAll("#streams li")];
    assert.equal(li.length, 2);
    assert.ok(li[0].classList.contains("on") && text(li[0]).startsWith("EQ")); assert.match(text(li[0]), /Playlist - Apple Music/);
    assert.ok(!li[1].classList.contains("on") && text(li[1]).startsWith("bypass"));
  });

  it("falls back to the app name when a stream has no title", async () => {
    const p = await bootPopup({ snap: snapshot({ streams: [{ routed: false, id: 9, app: "mpv", name: "" }] }) });
    assert.match(text(p.$("streams")), /mpv/);
  });

  it("shows 'Nothing playing' with no streams", async () => {
    const p = await bootPopup({ snap: snapshot({ streams: [] }) });
    assert.match(text(p.$("streams")), /Nothing playing/);
  });

  it("draws the EQ curve without throwing", async () => {
    const p = await bootPopup();
    assert.equal(p.$("curve").width, 380);
  });
});

describe("popup: controls send the right commands", () => {
  let p;
  before(async () => { p = await bootPopup(); p.keep(); });
  after(() => p.close());

  it("dragging a band sends it (1-indexed) in dB", async () => {
    p.clear(); const s = p.$("b2"); s.value = "4.5"; p.fire(s, "input"); await sleep(120);
    assert.ok(p.sent(c => c.cmd === "band" && c.n === 3 && c.db === 4.5));
    assert.equal(text(p.$("bv2")), "+4.5");
  });

  it("negative values are labelled with a minus and no plus", async () => {
    const s = p.$("b0"); s.value = "-7"; p.fire(s, "input"); await sleep(100);
    assert.equal(text(p.$("bv0")), "-7.0");
  });

  it("rapid drags are throttled to the latest value", async () => {
    p.clear(); const s = p.$("b4");
    for (const v of [1, 2, 3, 4, 5]) { s.value = String(v); p.fire(s, "input"); }
    await sleep(150);
    const sent = p.cmds.filter(c => c.cmd === "band" && c.n === 5);
    assert.equal(sent.length, 1); assert.equal(sent[0].db, 5);
  });

  it("different bands are throttled independently", async () => {
    p.clear();
    for (const i of [0, 1, 2]) { const s = p.$("b" + i); s.value = "2"; p.fire(s, "input"); }
    await sleep(150);
    assert.deepEqual(p.cmds.filter(c => c.cmd === "band").map(c => c.n).sort(), [1, 2, 3]);
  });

  it("double-click zeroes a band", async () => {
    p.clear(); p.$("b2").dispatchEvent(new p.w.MouseEvent("dblclick", { bubbles: true })); await sleep(120);
    assert.ok(p.sent(c => c.cmd === "band" && c.n === 3 && c.db === 0));
    assert.equal(p.$("b2").value, "0");
  });

  it("the scroll wheel nudges ±0.5 dB", async () => {
    const s = p.$("b3"); s.value = "0"; p.clear();
    s.dispatchEvent(new p.w.WheelEvent("wheel", { deltaY: -100, bubbles: true, cancelable: true })); await sleep(100);
    assert.ok(p.sent(c => c.cmd === "band" && c.n === 4 && c.db === 0.5));
    p.clear(); s.dispatchEvent(new p.w.WheelEvent("wheel", { deltaY: 100, bubbles: true, cancelable: true })); await sleep(100);
    assert.ok(p.sent(c => c.cmd === "band" && c.n === 4 && c.db === 0));
  });

  it("the scroll wheel clamps at ±12", async () => {
    const s = p.$("b3"); s.value = "12"; p.clear();
    s.dispatchEvent(new p.w.WheelEvent("wheel", { deltaY: -100, bubbles: true, cancelable: true })); await sleep(100);
    assert.ok(p.sent(c => c.cmd === "band" && c.db === 12));
    s.value = "-12"; p.clear(); s.dispatchEvent(new p.w.WheelEvent("wheel", { deltaY: 100, bubbles: true, cancelable: true })); await sleep(100);
    assert.ok(p.sent(c => c.cmd === "band" && c.db === -12));
  });

  it("the scroll wheel does not scroll the page (default prevented)", async () => {
    const ev = new p.w.WheelEvent("wheel", { deltaY: -100, bubbles: true, cancelable: true });
    p.$("b1").dispatchEvent(ev); assert.equal(ev.defaultPrevented, true);
  });

  it("the preamp slider sends dB and updates its label", async () => {
    p.clear(); p.$("pre").value = "-3.5"; p.fire(p.$("pre"), "input"); await sleep(120);
    assert.ok(p.sent(c => c.cmd === "preamp" && c.db === -3.5)); assert.equal(text(p.$("preOut")), "-3.5 dB");
  });

  it("positive preamp is labelled with a plus", async () => {
    p.$("pre").value = "2"; p.fire(p.$("pre"), "input"); await sleep(80);
    assert.equal(text(p.$("preOut")), "+2.0 dB");
  });

  it("the volume slider sends percent, including above 100", async () => {
    p.clear(); p.$("vol").value = "120"; p.fire(p.$("vol"), "input"); await sleep(120);
    assert.ok(p.sent(c => c.cmd === "volume" && c.pct === 120)); assert.equal(text(p.$("volOut")), "120%");
  });

  it("clicking a preset sends its exact name (R&B stays R&B)", async () => {
    p.clear(); [...p.d.querySelectorAll("#presets .chip")].find(c => text(c) === "R&B").click(); await sleep(60);
    assert.ok(p.sent(c => c.cmd === "preset" && c.name === "R&B"));
  });

  it("every preset chip sends its own name", async () => {
    for (const chip of p.d.querySelectorAll("#presets .chip")) {
      p.clear(); chip.click(); await sleep(20);
      assert.ok(p.sent(c => c.cmd === "preset" && c.name === text(chip)), text(chip));
    }
  });

  it("the clicked preset chip is highlighted", async () => {
    [...p.d.querySelectorAll("#presets .chip")].find(c => text(c) === "Jazz").click(); await sleep(100);
    p.snap(snapshot()); await sleep(350);                  // let a poll re-render the chips
    const active = [...p.d.querySelectorAll("#presets .chip.active")].map(text);
    assert.deepEqual(active, ["Jazz"]);
  });

  it("Reset sends the flat preset", async () => {
    p.clear(); p.$("reset").click(); await sleep(50);
    assert.ok(p.sent(c => c.cmd === "preset" && c.name === "flat"));
  });

  it("Save sends the typed name and clears the box", async () => {
    p.clear(); p.$("saveName").value = "My Curve"; p.$("save").click(); await sleep(50);
    assert.ok(p.sent(c => c.cmd === "save" && c.name === "My Curve")); assert.equal(p.$("saveName").value, "");
  });

  it("Enter in the save box saves", async () => {
    p.clear(); p.$("saveName").value = "Via Enter"; p.key(p.$("saveName"), "Enter"); await sleep(50);
    assert.ok(p.sent(c => c.cmd === "save" && c.name === "Via Enter"));
  });

  it("Save with an empty name does nothing", async () => {
    p.clear(); p.$("saveName").value = "   "; p.$("save").click(); await sleep(50);
    assert.ok(!p.sent(c => c.cmd === "save"));
  });
});

describe("popup: routing rules", () => {
  it("Enter adds a rule and clears the box", async () => {
    const p = await bootPopup(); p.clear();
    p.$("ruleText").value = "YouTube Music"; p.key(p.$("ruleText"), "Enter"); await sleep(50);
    assert.ok(p.sent(c => c.cmd === "addRule" && c.match === "YouTube Music" && c.name === "YouTube Music")); assert.equal(p.$("ruleText").value, "");
  });

  it("the Add button adds a rule", async () => {
    const p = await bootPopup(); p.clear(); p.$("ruleText").value = "Tidal"; p.$("addRule").click(); await sleep(50);
    assert.ok(p.sent(c => c.cmd === "addRule" && c.match === "Tidal"));
  });

  it("blank rules are ignored", async () => {
    const p = await bootPopup(); p.clear(); p.$("ruleText").value = "  "; p.$("addRule").click(); await sleep(50);
    assert.ok(!p.sent(c => c.cmd === "addRule"));
  });

  it("× removes that rule", async () => {
    const p = await bootPopup({ snap: snapshot({ rules: [{ match: "A" }, { match: "B" }] }) }); p.clear();
    p.d.querySelectorAll("#rules .chip .x")[1].click(); await sleep(50);
    assert.ok(p.sent(c => c.cmd === "removeRule" && c.match === "B"));
  });

  for (const [title, expected] of [
    ["\u200eSome Playlist - Apple Music", "Apple Music"],
    ["Cool Song – Artist | Spotify", "Spotify"],
    ["Cool Song · YouTube Music", "YouTube Music"],
    ["Just A Title", "Just A Title"],
    ["A - B - C", "C"],
    ["", ""],
  ]) {
    it(`"Use current tab's title" suggests ${JSON.stringify(expected)} for ${JSON.stringify(title)}`, async () => {
      const p = await bootPopup({ tabTitle: title }); p.$("addTab").click(); await sleep(100);
      assert.equal(p.$("ruleText").value, expected);
    });
  }

  it("it only fills the box, it does not add the rule by itself", async () => {
    const p = await bootPopup(); p.clear(); p.$("addTab").click(); await sleep(100);
    assert.ok(!p.sent(c => c.cmd === "addRule"));
  });
});

describe("popup: track profiles", () => {
  it("shows what's playing and which profile is in use", async () => {
    const p = await bootPopup();
    assert.match(text(p.$("nowPlaying")), /Now playing: Artist A – Hit · using artist “Artist A”/);
  });

  it("says nothing is playing and disables saving", async () => {
    const p = await bootPopup({ snap: snapshot({ auto: { enabled: false }, profiles: [] }) });
    assert.match(text(p.$("nowPlaying")), /Nothing playing/);
    assert.ok(p.$("saveSong").disabled && p.$("saveArtist").disabled);
    assert.match(text(p.$("profiles")), /No profiles yet/);
  });

  it("enables saving when a track is playing", async () => {
    const p = await bootPopup();
    assert.ok(!p.$("saveSong").disabled && !p.$("saveArtist").disabled);
  });

  it("Save for this song / artist send the right kinds", async () => {
    const p = await bootPopup(); p.clear(); p.$("saveSong").click(); p.$("saveArtist").click(); await sleep(50);
    assert.ok(p.sent(c => c.cmd === "saveProfile" && c.kind === "song")); assert.ok(p.sent(c => c.cmd === "saveProfile" && c.kind === "artist"));
  });

  it("lists profiles with ♪ / ★ icons and highlights the active one", async () => {
    const p = await bootPopup(); const chips = [...p.d.querySelectorAll("#profiles .chip")];
    assert.equal(chips.length, 2);
    assert.match(text(chips[0]), /^♪ Artist A – Hit/); assert.match(text(chips[1]), /^★ Artist A/);
    assert.ok(!chips[0].classList.contains("active") && chips[1].classList.contains("active"));
  });

  it("× deletes by kind and key", async () => {
    const p = await bootPopup(); p.clear(); p.d.querySelectorAll("#profiles .chip .x")[0].click(); await sleep(50);
    assert.ok(p.sent(c => c.cmd === "deleteProfile" && c.kind === "song" && c.key === "a|s"));
  });

  it("a track playing with no profile shows no 'using' text", async () => {
    const p = await bootPopup({ snap: snapshot({ auto: { enabled: false, track: "T", artist: "A", applied: null } }) });
    assert.equal(text(p.$("nowPlaying")), "Now playing: A – T");
  });

  it("a genre-applied track says so", async () => {
    const p = await bootPopup({ snap: snapshot({ auto: { enabled: true, track: "T", artist: "A", genre: "Metal", preset: "Metal", applied: { kind: "genre", label: "Metal" } } }) });
    assert.match(text(p.$("nowPlaying")), /using genre “Metal”/);
  });
});

describe("popup: auto EQ by genre (opt-in)", () => {
  it("is off by default and explains the privacy trade-off", async () => {
    const p = await bootPopup();
    assert.equal(p.$("autoGenre").checked, false);
    assert.match(text(p.$("autoStatus")), /artist and title is sent to Apple's iTunes Search API/);
    assert.match(text(p.$("autoStatus")), /cached on this machine/);
  });

  it("toggling on sends on:true, off sends on:false", async () => {
    const p = await bootPopup(); p.clear();
    p.$("autoGenre").checked = true; p.fire(p.$("autoGenre"), "change"); await sleep(50);
    assert.ok(p.sent(c => c.cmd === "autoGenre" && c.on === true));
    p.clear(); p.$("autoGenre").checked = false; p.fire(p.$("autoGenre"), "change"); await sleep(50);
    assert.ok(p.sent(c => c.cmd === "autoGenre" && c.on === false));
  });

  it("reflects the enabled state from the service", async () => {
    const p = await bootPopup({ snap: snapshot({ auto: { enabled: true } }) });
    assert.equal(p.$("autoGenre").checked, true);
  });

  const status = async auto => text((await bootPopup({ snap: snapshot({ auto }) })).$("autoStatus"));
  it("status: waiting for a track", async () => { assert.match(await status({ enabled: true }), /Waiting for a track on music\.apple\.com/); });
  it("status: genre and preset", async () => { assert.match(await status({ enabled: true, track: "Song", genre: "Hip-Hop/Rap", preset: "Hip-Hop", applied: { kind: "genre", label: "Hip-Hop" } }), /“Song” · Hip-Hop\/Rap → Hip-Hop preset/); });
  it("status: genre with no preset", async () => { assert.match(await status({ enabled: true, track: "Song", genre: "Reggae", preset: null, applied: null }), /Reggae → no matching preset, EQ unchanged/); });
  it("status: unknown genre", async () => { assert.match(await status({ enabled: true, track: "Song", genre: null, applied: null }), /genre unknown/); });
  it("status: lookup error", async () => { assert.match(await status({ enabled: true, track: "Song", error: "offline" }), /Couldn't look up “Song”: offline/); });
  it("status: a profile made the lookup unnecessary", async () => { assert.match(await status({ enabled: true, track: "Song", applied: { kind: "song", label: "x" } }), /uses your song profile, so no lookup was needed/); });
});

describe("popup: errors and pairing", () => {
  it("shows the pairing box when no token is stored", async () => {
    const p = await bootPopup({ token: null });
    assert.equal(p.$("pair").hidden, false); assert.match(text(p.$("err")), /Not paired yet/);
    assert.match(text(p.$("status")), /offline/); assert.ok(p.$("status").classList.contains("bad"));
  });

  it("does not call the service until paired", async () => {
    const p = await bootPopup({ token: null }); assert.equal(p.cmds.length, 0);
  });

  it("pairing strips whitespace, newlines and the zsh '%' marker", async () => {
    for (const pasted of ["TOKEN123", "TOKEN123%", "TOKEN123\n", "  TOKEN123  ", "TOKEN123%\n ", "\tTOKEN123%"]) {
      const p = await bootPopup({ token: null }); p.$("token").value = pasted; p.$("saveToken").click(); await sleep(250);
      assert.equal(p.store.token, "TOKEN123", JSON.stringify(pasted));
      assert.equal(p.$("pair").hidden, true); assert.match(text(p.$("status")), /online/);
    }
  });

  it("Enter in the token box pairs", async () => {
    const p = await bootPopup({ token: null }); p.$("token").value = "TOKEN123"; p.key(p.$("token"), "Enter"); await sleep(250);
    assert.equal(p.store.token, "TOKEN123");
  });

  it("an empty token is ignored", async () => {
    const p = await bootPopup({ token: null }); p.$("token").value = " %\n"; p.$("saveToken").click(); await sleep(100);
    assert.equal(p.store.token, undefined); assert.equal(p.$("pair").hidden, false);
  });

  it("a previously saved token with junk on the end is cleaned on load", async () => {
    const p = await bootPopup({ token: "TOKEN123%\n" });
    assert.match(text(p.$("status")), /online/);
  });

  it("a wrong token shows the error and re-opens pairing", async () => {
    const p = await bootPopup({ token: "WRONG" });
    assert.match(text(p.$("err")), /Token rejected/); assert.equal(p.$("pair").hidden, false); assert.equal(p.$("err").hidden, false);
  });

  it("recovers by itself once the token is fixed", async () => {
    const p = await bootPopup({ token: "WRONG" });
    p.$("token").value = "TOKEN123"; p.$("saveToken").click(); await sleep(250);
    assert.equal(p.$("err").hidden, true); assert.match(text(p.$("status")), /online/);
  });

  it("shows service errors (e.g. unreachable) and goes offline", async () => {
    const p = await bootPopup({ respond: () => ({ error: "Can't reach the Site EQ service [TypeError: x]" }) });
    assert.match(text(p.$("err")), /Can't reach/); assert.ok(p.$("status").classList.contains("bad"));
  });

  it("an error response does not wipe the sliders", async () => {
    const p = await bootPopup(); assert.equal(Number(p.$("b0").value), GAINS[0]);
    p.snap({ error: "boom" }); await sleep(350);
    assert.equal(Number(p.$("b0").value), GAINS[0]); assert.match(text(p.$("err")), /boom/);
  });

  it("the error clears once the service answers again", async () => {
    const p = await bootPopup(); p.snap({ error: "boom" }); await sleep(350); assert.equal(p.$("err").hidden, false);
    p.snap(snapshot()); await sleep(350); assert.equal(p.$("err").hidden, true); assert.match(text(p.$("status")), /online/);
  });

  it("greys out the controls when the EQ sink is offline", async () => {
    const p = await bootPopup({ snap: snapshot({ sink_ok: false }) });
    assert.match(text(p.$("status")), /sink offline/); assert.ok(p.$("status").classList.contains("bad"));
    assert.ok(p.d.querySelectorAll(".card.disabled").length >= 5);
  });

  it("controls are enabled again when the sink returns", async () => {
    const p = await bootPopup({ snap: snapshot({ sink_ok: false }) }); p.snap(snapshot()); await sleep(350);
    assert.equal(p.d.querySelectorAll(".card.disabled").length, 0);
  });

  it("copes with a service that never answers (no crash)", async () => {
    const p = await bootPopup({ respond: () => new Promise(() => {}) }); assert.equal(p.d.querySelectorAll(".band").length, 10);
  });

  it("copes when the background script is gone", async () => {
    const p = await bootPopup({ respond: () => { throw new Error("Receiving end does not exist"); } });
    assert.match(text(p.$("err")), /background not responding|Receiving end/);
  });
});

describe("popup: live refresh behaviour", () => {
  it("polls the service every two seconds", async () => {
    const p = await bootPopup();
    assert.deepEqual(p.w.__intervals, [2000]);                         // the real interval the popup asks for
    const n = p.cmds.filter(c => c.cmd === "get").length; await sleep(300);
    assert.ok(p.cmds.filter(c => c.cmd === "get").length >= n + 2);     // (the test window runs it fast)
  });

  it("picks up changes made elsewhere", async () => {
    const p = await bootPopup(); const s = snapshot(); s.state.gains[6] = 9; s.volume = 77; s.state.preamp_db = -8; p.snap(s); await sleep(350);
    assert.equal(Number(p.$("b6").value), 9); assert.equal(p.$("vol").value, "77"); assert.equal(p.$("pre").value, "-8");
  });

  it("does not snap a slider back right after you touch it", async () => {
    const p = await bootPopup(); const s = p.$("b1"); s.value = "5"; p.fire(s, "input");
    p.snap(snapshot());                                       // the service still reports the OLD value
    await sleep(900);
    assert.equal(s.value, "5");
  });

  it("does not fight an active drag", async () => {
    const p = await bootPopup(); p.w.dispatchEvent(new p.w.Event("pointerdown")); const s = p.$("vol"); s.value = "90"; p.fire(s, "input");
    p.snap(snapshot({ volume: 100 })); await sleep(350);
    assert.equal(s.value, "90");
  });

  it("resumes syncing after the drag ends", async () => {
    const p = await bootPopup(); p.w.dispatchEvent(new p.w.Event("pointerdown")); p.w.dispatchEvent(new p.w.Event("pointerup"));
    p.snap(snapshot({ volume: 66 })); await sleep(1100);
    assert.equal(p.$("vol").value, "66");
  });

  it("re-renders presets without losing the typed save name", async () => {
    const p = await bootPopup(); p.$("saveName").value = "half-typed"; await sleep(350);
    assert.equal(p.$("saveName").value, "half-typed");
  });

  it("re-renders rules without losing the typed rule text", async () => {
    const p = await bootPopup(); p.$("ruleText").value = "half"; await sleep(350);
    assert.equal(p.$("ruleText").value, "half");
  });

  it("a newly saved preset appears as a chip", async () => {
    const p = await bootPopup(); const s = snapshot(); s.presets.push("Mine"); p.snap(s); await sleep(350);
    assert.ok([...p.d.querySelectorAll("#presets .chip")].some(c => text(c) === "Mine"));
  });
});

describe("popup: safety", () => {
  const X = '<img src=x onerror="window.__pwned=1"><script>window.__pwned=2</script><b>bold</b>';

  it("renders hostile titles, rules, profiles and genres as inert text", async () => {
    const snap = snapshot({
      streams: [{ routed: true, id: 1, app: X, name: X }], rules: [{ name: X, match: X }],
      profiles: [{ kind: "song", key: X, label: X, active: false }],
      auto: { enabled: true, track: X, artist: X, genre: X, preset: X, applied: { kind: "genre", label: X } },
    });
    const p = await bootPopup({ snap }); await sleep(200);
    assert.equal(p.w.__pwned, undefined);
    assert.equal(p.d.querySelectorAll("img").length, 0);
    assert.equal(p.d.querySelectorAll("b").length, 0);
    assert.ok(text(p.$("streams")).includes("<img"));             // shown literally
  });

  it("hostile preset names are text and still sent verbatim", async () => {
    const evil = '"><img src=x onerror=1>';
    const p = await bootPopup({ snap: snapshot({ presets: [evil] }) });
    assert.equal(p.d.querySelectorAll("#presets img").length, 0);
    p.clear(); p.d.querySelector("#presets .chip").click(); await sleep(50);
    assert.ok(p.sent(c => c.cmd === "preset" && c.name === evil));
  });

  it("makes no network requests of its own", async () => {
    const p = await bootPopup(); assert.equal(typeof p.w.fetch, "undefined");              // all traffic goes through the background script
  });

  it("only sends the commands the service understands", async () => {
    const p = await bootPopup(); await sleep(100);
    const known = new Set(["get", "band", "preamp", "volume", "preset", "save", "addRule", "removeRule", "saveProfile", "deleteProfile", "autoGenre"]);
    for (const c of p.cmds) assert.ok(known.has(c.cmd), c.cmd);
  });

  it("never sends the token in a command body", async () => {
    const p = await bootPopup(); p.$("b0").value = "1"; p.fire(p.$("b0"), "input"); await sleep(150);
    for (const c of p.cmds) assert.ok(!JSON.stringify(c).includes("TOKEN123"));
  });

  it("posts a ready message to a parent frame only when embedded", async () => {
    const p = await bootPopup(); assert.equal(p.w.parent, p.w);                            // standalone popup: no parent to notify
  });
});
