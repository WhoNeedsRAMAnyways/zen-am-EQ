"use strict";
const { describe, it } = require("node:test");
const assert = require("node:assert/strict");
const { bootBackground } = require("./helpers");

const ok = body => async () => ({ status: 200, json: async () => body });

describe("background.js", () => {
  it("registers a message listener", () => {
    assert.ok(bootBackground({ fetchImpl: ok({}) }).hasListener());
  });

  it("forwards api messages to the local service as a POST with the token header", async () => {
    const bg = bootBackground({ fetchImpl: ok({ hello: 1 }) });
    const r = await bg.send({ type: "api", token: "SECRET", body: { cmd: "get" } });
    assert.deepEqual(r, { hello: 1 });
    const { url, init } = bg.calls.fetch[0];
    assert.equal(url, "http://127.0.0.1:47831/");
    assert.equal(init.method, "POST");
    assert.equal(init.headers["X-Token"], "SECRET");
    assert.equal(init.headers["Content-Type"], "application/json");
    assert.deepEqual(JSON.parse(init.body), { cmd: "get" });
  });

  it("only ever talks to loopback", async () => {
    const bg = bootBackground({ fetchImpl: ok({}) });
    for (const body of [{ cmd: "get" }, { cmd: "band", n: 1, db: 1 }]) await bg.send({ type: "api", token: "t", body });
    for (const c of bg.calls.fetch) assert.match(c.url, /^http:\/\/127\.0\.0\.1:\d+\//);
  });

  it("turns a 401 into a helpful token error", async () => {
    const bg = bootBackground({ fetchImpl: async () => ({ status: 401, json: async () => ({ error: "unauthorized" }) }) });
    const r = await bg.send({ type: "api", token: "bad", body: { cmd: "get" } });
    assert.match(r.error, /Token rejected/);
    assert.match(r.error, /\.config\/site-eq\/token/);
  });

  it("passes through server error bodies (400/403/500) as data", async () => {
    for (const status of [400, 403, 405, 500]) {
      const bg = bootBackground({ fetchImpl: async () => ({ status, json: async () => ({ error: "bad request: x" }) }) });
      assert.deepEqual(await bg.send({ type: "api", token: "t", body: {} }), { error: "bad request: x" });
    }
  });

  it("reports an unreachable service with the underlying error", async () => {
    const bg = bootBackground({ fetchImpl: async () => { throw new TypeError("NetworkError when attempting to fetch resource."); } });
    const r = await bg.send({ type: "api", token: "t", body: {} });
    assert.match(r.error, /Can't reach the Site EQ service/);
    assert.match(r.error, /TypeError: NetworkError/);
    assert.match(r.error, /site-eq-api/);
  });

  it("reports non-JSON replies instead of throwing", async () => {
    const bg = bootBackground({ fetchImpl: async () => ({ status: 200, json: async () => { throw new SyntaxError("Unexpected token <"); } }) });
    const r = await bg.send({ type: "api", token: "t", body: {} });
    assert.match(r.error, /SyntaxError/);
  });

  it("open-popup message opens the toolbar popup", async () => {
    const bg = bootBackground({ fetchImpl: ok({}) });
    await bg.send("open-popup");
    assert.equal(bg.calls.openPopup, 1);
    assert.equal(bg.calls.fetch.length, 0);
  });

  it("ignores unknown messages without touching the network", async () => {
    const bg = bootBackground({ fetchImpl: ok({}) });
    for (const m of ["nope", null, undefined, {}, { type: "other" }, 42]) assert.equal(await bg.send(m), undefined);
    assert.equal(bg.calls.fetch.length, 0);
    assert.equal(bg.calls.openPopup, 0);
  });

  it("does not leak the token anywhere but the header", async () => {
    const bg = bootBackground({ fetchImpl: ok({}) });
    await bg.send({ type: "api", token: "SECRET-TOKEN", body: { cmd: "get" } });
    const { url, init } = bg.calls.fetch[0];
    assert.ok(!url.includes("SECRET-TOKEN") && !init.body.includes("SECRET-TOKEN"));
  });
});
