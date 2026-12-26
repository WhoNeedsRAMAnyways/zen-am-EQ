// Floating Site EQ button + in-page panel (the same UI as the toolbar popup).
(() => {
  if (window.top !== window || document.getElementById("zen-am-eq-host")) return;
  const KEY = "zen-am-eq-pos";
  const host = document.createElement("div");
  host.id = "zen-am-eq-host";
  host.style.cssText = "position:fixed;z-index:2147483647;right:20px;bottom:110px;";
  try { const p = JSON.parse(localStorage.getItem(KEY)); if (p) host.style.cssText = `position:fixed;z-index:2147483647;left:${p.x}px;top:${p.y}px;`; } catch (e) {}
  const root = host.attachShadow({mode: "open"});
  root.innerHTML = `
    <style>
      button{all:unset;cursor:pointer;width:40px;height:40px;border-radius:50%;display:grid;place-items:center;
        background:rgba(28,28,34,.88);backdrop-filter:blur(8px);border:1px solid rgba(255,255,255,.18);
        box-shadow:0 2px 10px rgba(0,0,0,.4);transition:transform .12s,border-color .12s}
      button:hover{transform:scale(1.08);border-color:#7c9cff}
      button.open{border-color:#7c9cff}
      svg{width:20px;height:20px}
      iframe{display:none;position:fixed;width:424px;border:1px solid rgba(255,255,255,.15);
        border-radius:12px;background:#16161a;box-shadow:0 8px 30px rgba(0,0,0,.5)}
      iframe.show{display:block}
    </style>
    <button title="Apple Music EQ (drag to move)" aria-label="Apple Music EQ">
      <svg viewBox="0 0 24 24" fill="none" stroke="#7c9cff" stroke-width="2" stroke-linecap="round">
        <path d="M5 20V13M5 9V4M12 20v-3M12 13V4M19 20v-9M19 7V4"/><circle cx="5" cy="11" r="2" fill="#7c9cff"/>
        <circle cx="12" cy="15" r="2" fill="#7c9cff"/><circle cx="19" cy="9" r="2" fill="#7c9cff"/>
      </svg>
    </button>
    <iframe></iframe>`;
  const btn = root.querySelector("button"), frame = root.querySelector("iframe");
  let drag = null, moved = false, ready = false;
  const place = () => {  // put the panel next to the button, always fully inside the viewport
    const r = btn.getBoundingClientRect(), h = Math.min(720, innerHeight - 20), w = Math.min(424, innerWidth - 20);
    const left = Math.max(10, Math.min(innerWidth - w - 10, r.right - w));
    const top = Math.max(10, Math.min(innerHeight - h - 10, r.top - h - 10 < 10 ? r.bottom + 10 : r.top - h - 10));
    Object.assign(frame.style, {left: left + "px", top: top + "px", width: w + "px", height: h + "px"});
  };
  const hide = () => { frame.classList.remove("show"); btn.classList.remove("open"); };
  addEventListener("message", e => { if (e.data === "zen-am-eq-ready") ready = true; });

  btn.addEventListener("pointerdown", e => {
    const r = host.getBoundingClientRect(); drag = {dx: e.clientX - r.left, dy: e.clientY - r.top, sx: e.clientX, sy: e.clientY}; moved = false;
    btn.setPointerCapture(e.pointerId);
  });
  btn.addEventListener("pointermove", e => {
    if (!drag) return;
    if (!moved && Math.hypot(e.clientX - drag.sx, e.clientY - drag.sy) < 6) return;  // ignore click jitter
    moved = true;
    const x = Math.max(0, Math.min(innerWidth - 40, e.clientX - drag.dx)), y = Math.max(0, Math.min(innerHeight - 40, e.clientY - drag.dy));
    host.style.cssText = `position:fixed;z-index:2147483647;left:${x}px;top:${y}px;`;
  });
  btn.addEventListener("pointerup", () => {
    if (!drag) return; drag = null;
    if (moved) { const r = host.getBoundingClientRect(); localStorage.setItem(KEY, JSON.stringify({x: r.left, y: r.top})); return; }
    if (!frame.src) frame.src = browser.runtime.getURL("popup.html");
    place();
    const show = frame.classList.toggle("show"); btn.classList.toggle("open", show);
    // If the panel never reports ready (page CSP blocked the frame), fall back to the toolbar popup.
    if (show && !ready) setTimeout(() => { if (!ready) { hide(); browser.runtime.sendMessage("open-popup"); } }, 1500);
  });
  document.addEventListener("keydown", e => { if (e.key === "Escape" && frame.classList.contains("show")) hide(); });
  document.addEventListener("pointerdown", e => { if (!e.composedPath().includes(host) && frame.classList.contains("show")) hide(); }, true);
  document.documentElement.appendChild(host);
})();
