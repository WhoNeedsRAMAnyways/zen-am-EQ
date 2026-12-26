#!/usr/bin/env python3
"""Localhost API for the Zen extension.
Binds 127.0.0.1 only; every request needs the secret token (~/.config/site-eq/token)."""
import hmac, json, os, secrets, sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import site_eq_core as host

PORT = int(os.environ.get("SITE_EQ_PORT", "47831"))
TOKEN_FILE = os.path.join(host.CFG, "token")
os.makedirs(os.path.dirname(TOKEN_FILE), exist_ok=True)
if not os.path.exists(TOKEN_FILE):
    fd = os.open(TOKEN_FILE, os.O_WRONLY | os.O_CREAT, 0o600)
    with os.fdopen(fd, "w") as f: f.write(secrets.token_urlsafe(24))
TOKEN = open(TOKEN_FILE).read().strip()

class H(BaseHTTPRequestHandler):
    def _cors(self):
        o = self.headers.get("Origin", "")
        if o.startswith("moz-extension://"):
            self.send_header("Access-Control-Allow-Origin", o)
            self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Token")
            self.send_header("Vary", "Origin")
    def _send(self, code, obj):
        b = json.dumps(obj).encode()
        self.send_response(code); self._cors()
        self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(b)))
        self.end_headers(); self.wfile.write(b)
    def _host_ok(self): return self.headers.get("Host") in (f"127.0.0.1:{PORT}", f"localhost:{PORT}")
    def do_OPTIONS(self):
        if not self._host_ok(): return self._send(403, {"error": "bad host"})
        self.send_response(204); self._cors(); self.send_header("Content-Length", "0"); self.end_headers()
    def do_POST(self):
        if not self._host_ok(): return self._send(403, {"error": "bad host"})
        if not hmac.compare_digest(self.headers.get("X-Token", ""), TOKEN):
            return self._send(401, {"error": "unauthorized"})
        try:
            n = min(int(self.headers.get("Content-Length", 0)), 65536)
            self._send(200, host.handle(json.loads(self.rfile.read(n))))
        except (ValueError, KeyError, TypeError, json.JSONDecodeError) as e:
            self._send(400, {"error": f"bad request: {e}"})
        except Exception as e:
            self._send(500, {"error": str(e)})
    def do_GET(self): self._send(405, {"error": "POST only"})
    do_PUT = do_DELETE = do_PATCH = do_GET
    def log_message(self, *a): pass

if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
