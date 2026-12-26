"use strict";
const { describe, it, afterEach } = require("node:test");
const assert = require("node:assert/strict");
const { bootContent, sleep, closeAll } = require("./helpers");

afterEach(() => closeAll());

describe("content.js: injection", () => {
  it("adds one floating button, closed by default", async () => {
    const c = await bootContent();
    assert.ok(c.host && c.btn && c.frame); assert.equal(c.open(), false);
  });

  it("is idempotent (a second run does not add a second button)", async () => {
    const c = await bootContent();
    c.win.eval(require("./helpers").read("content.js"));
    assert.equal(c.win.document.querySelectorAll("#zen-am-eq-host").length, 1);
  });

  it("does not inject into sub-frames", async () => {
    const c = await bootContent({ top: false });
    assert.equal(c.host, null);
  });

  it("keeps its styles and DOM inside a shadow root (page CSS cannot touch it)", async () => {
    const c = await bootContent();
    assert.ok(c.host.shadowRoot && c.host.shadowRoot.querySelector("style"));
    assert.equal(c.win.document.querySelectorAll("button").length, 0);
  });

  it("sits above everything and is accessible", async () => {
    const c = await bootContent();
    assert.match(c.host.style.cssText, /z-index:\s*2147483647/); assert.match(c.btn.getAttribute("aria-label"), /Apple Music EQ/); assert.match(c.btn.title, /Apple Music EQ/);
  });

  it("defaults to the bottom-right, above the player bar", async () => {
    const c = await bootContent(); assert.match(c.host.style.cssText, /right:\s*20px/); assert.match(c.host.style.cssText, /bottom:\s*110px/);
  });

  it("restores a saved position", async () => {
    const c = await bootContent({ storage: { "zen-am-eq-pos": JSON.stringify({ x: 300, y: 200 }) } });
    assert.match(c.host.style.cssText, /left:\s*300px/); assert.match(c.host.style.cssText, /top:\s*200px/);
  });

  it("ignores a corrupt saved position", async () => {
    const c = await bootContent({ storage: { "zen-am-eq-pos": "{{not json" } });
    assert.ok(c.host); assert.match(c.host.style.cssText, /right:\s*20px/);
  });
});

describe("content.js: opening and closing", () => {
  it("a click opens the panel and points the iframe at the extension popup", async () => {
    const c = await bootContent(); c.click();
    assert.equal(c.open(), true); assert.equal(c.frame.src, "moz-extension://test/popup.html"); assert.ok(c.btn.classList.contains("open"));
  });

  it("a click with mouse jitter (up to 5px) still counts as a click", async () => {
    for (const j of [1, 2, 3, 5]) { const c = await bootContent(); c.click(j); assert.equal(c.open(), true, `jitter ${j}`); }
  });

  it("a second click closes it", async () => {
    const c = await bootContent(); c.click(); c.click(); assert.equal(c.open(), false); assert.ok(!c.btn.classList.contains("open"));
  });

  it("Esc closes it", async () => {
    const c = await bootContent(); c.click();
    c.win.document.dispatchEvent(new c.win.KeyboardEvent("keydown", { key: "Escape" })); assert.equal(c.open(), false);
  });

  it("other keys do not close it", async () => {
    const c = await bootContent(); c.click();
    c.win.document.dispatchEvent(new c.win.KeyboardEvent("keydown", { key: "a" })); assert.equal(c.open(), true);
  });

  it("clicking elsewhere on the page closes it", async () => {
    const c = await bootContent(); c.click();
    c.win.document.body.dispatchEvent(new c.win.MouseEvent("pointerdown", { bubbles: true })); assert.equal(c.open(), false);
  });

  it("clicking inside the button itself does not count as 'elsewhere'", async () => {
    const c = await bootContent(); c.click(); c.ev("pointerdown", 100, 100); assert.equal(c.open(), true);
  });

  it("only sets the iframe src once (no reload on every open)", async () => {
    const c = await bootContent(); c.click(); const src = c.frame.src; c.frame.setAttribute("data-marker", "1"); c.click(); c.click();
    assert.equal(c.frame.src, src); assert.equal(c.frame.getAttribute("data-marker"), "1");
  });

  it("does not load the popup until first opened (lazy)", async () => {
    const c = await bootContent(); assert.ok(!c.frame.getAttribute("src"));
  });
});

describe("content.js: dragging", () => {
  it("a real drag moves the button and does not open the panel", async () => {
    const c = await bootContent();
    c.ev("pointerdown", 100, 100); c.ev("pointermove", 40, 60); c.ev("pointerup", 40, 60);
    assert.equal(c.open(), false); assert.match(c.host.style.cssText, /left:/);
  });

  it("remembers where you dropped it", async () => {
    const c = await bootContent();
    c.ev("pointerdown", 100, 100); c.ev("pointermove", 10, 10); c.ev("pointerup", 10, 10);
    assert.ok(JSON.parse(c.win.localStorage.getItem("zen-am-eq-pos")));
  });

  it("cannot be dragged off-screen", async () => {
    const c = await bootContent({ width: 1000, height: 600 });
    c.ev("pointerdown", 100, 100); c.ev("pointermove", -5000, -5000); c.ev("pointerup", -5000, -5000);
    const left = parseFloat(/left:\s*(-?\d+)/.exec(c.host.style.cssText)[1]), top = parseFloat(/top:\s*(-?\d+)/.exec(c.host.style.cssText)[1]);
    assert.ok(left >= 0 && top >= 0);
    c.ev("pointerdown", 100, 100); c.ev("pointermove", 9e4, 9e4); c.ev("pointerup", 9e4, 9e4);
    const l2 = parseFloat(/left:\s*(-?\d+)/.exec(c.host.style.cssText)[1]), t2 = parseFloat(/top:\s*(-?\d+)/.exec(c.host.style.cssText)[1]);
    assert.ok(l2 <= 1000 - 40 && t2 <= 600 - 40);
  });

  it("moves with the pointer, keeping the grab offset", async () => {
    const c = await bootContent();
    c.ev("pointerdown", c.rect.left + 10, c.rect.top + 10); c.ev("pointermove", 500, 300); c.ev("pointerup", 500, 300);
    assert.match(c.host.style.cssText, /left:\s*490px/); assert.match(c.host.style.cssText, /top:\s*290px/);
  });
});

describe("content.js: panel placement", () => {
  const inside = (c) => {
    const t = parseFloat(c.frame.style.top), l = parseFloat(c.frame.style.left), h = parseFloat(c.frame.style.height), w = parseFloat(c.frame.style.width);
    return t >= 10 && l >= 10 && t + h <= c.height - 10 && l + w <= c.width - 10;
  };
  for (const [w, h] of [[1920, 1080], [1280, 700], [1024, 600], [800, 500], [500, 420], [420, 380]]) {
    it(`fits fully inside a ${w}x${h} window`, async () => {
      const c = await bootContent({ width: w, height: h }); c.click(); assert.ok(inside(c), `${c.frame.style.cssText}`);
    });
  }

  it("overlays the button rather than leave the screen when the window is too short", async () => {
    const c = await bootContent({ width: 1280, height: 700 });
    Object.assign(c.rect, { top: 20, bottom: 60 }); c.click();
    const t = parseFloat(c.frame.style.top), h = parseFloat(c.frame.style.height);
    assert.ok(t >= 10 && t + h <= 700 - 10);
  });

  it("is at most 720px tall and 424px wide", async () => {
    const c = await bootContent({ width: 3000, height: 3000 }); c.click();
    assert.equal(parseFloat(c.frame.style.height), 720); assert.equal(parseFloat(c.frame.style.width), 424);
  });

  it("opens next to the button (right-aligned) on a big window", async () => {
    const c = await bootContent({ width: 1920, height: 1080 }); c.click();
    assert.equal(parseFloat(c.frame.style.left) + parseFloat(c.frame.style.width), c.rect.right);
  });

  it("opens below the button when there's no room above", async () => {
    const c = await bootContent({ width: 1280, height: 1200 });       // tall enough for the panel to fit below
    Object.assign(c.rect, { top: 20, bottom: 60 }); c.click();
    assert.ok(parseFloat(c.frame.style.top) >= 60);
  });
});

describe("content.js: blocked-panel fallback", () => {
  it("falls back to the toolbar popup if the panel never reports ready", async () => {
    const c = await bootContent(); c.click(); await sleep(1700);
    assert.deepEqual(c.sent, ["open-popup"]); assert.equal(c.open(), false);
  });

  it("does not fall back when the panel reports ready", async () => {
    const c = await bootContent(); c.click(); c.ready(); await sleep(1700);
    assert.deepEqual(c.sent, []); assert.equal(c.open(), true);
  });

  it("stops checking after it has been ready once", async () => {
    const c = await bootContent(); c.click(); c.ready(); c.click(); c.click(); await sleep(1700);
    assert.deepEqual(c.sent, []);
  });

  it("ignores unrelated window messages", async () => {
    const c = await bootContent(); c.click();
    c.win.dispatchEvent(new c.win.MessageEvent("message", { data: "something-else" })); await sleep(1700);
    assert.deepEqual(c.sent, ["open-popup"]);
  });
});
