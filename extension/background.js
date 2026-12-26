const API = "http://127.0.0.1:47831/";

// All requests to the local Site EQ service go through here, so they aren't tied to a web page's tab
// (content blockers and local-network rules that target page-initiated requests don't apply).
browser.runtime.onMessage.addListener(async msg => {
  if (msg === "open-popup") { browser.browserAction.openPopup().catch(console.error); return; }
  if (msg && msg.type === "api") {
    try {
      const res = await fetch(API, {method: "POST", headers: {"Content-Type": "application/json", "X-Token": msg.token}, body: JSON.stringify(msg.body)});
      if (res.status === 401) return {error: "Token rejected. Re-copy it from ~/.config/site-eq/token."};
      return await res.json();
    } catch (e) {
      return {error: "Can't reach the Site EQ service [" + e.name + ": " + e.message + "] (via background). Check: systemctl --user status site-eq-api"};
    }
  }
});
