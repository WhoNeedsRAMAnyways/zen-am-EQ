"""The localhost HTTP API: authentication, host checking, CORS, error mapping, token file handling."""
import http.client, json, os, stat, sys, threading
from http.server import ThreadingHTTPServer
import pytest


@pytest.fixture
def api(server, env):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), server.H)
    server.PORT = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    class A:
        port = server.PORT; token = server.TOKEN; mod = server
        def req(self, method="POST", body=None, headers=None, token=True, host=None):
            h = {}
            if token is True: h["X-Token"] = self.token
            elif token: h["X-Token"] = token
            if host is not None: h["Host"] = host
            h.update(headers or {})
            c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
            data = body if isinstance(body, (bytes, type(None))) else (body if isinstance(body, str) else json.dumps(body)).encode()
            c.request(method, "/", body=data, headers=h)
            r = c.getresponse(); raw = r.read(); c.close()
            try: parsed = json.loads(raw)
            except Exception: parsed = None
            return r.status, parsed, r
        def post(self, cmd, **kw): return self.req(body={"cmd": cmd, **kw})
    yield A()
    srv.shutdown()


# ---------------------------------------------------------------- authentication
def test_valid_token_returns_snapshot(api):
    status, body, _ = api.post("get")
    assert status == 200 and "state" in body and "presets" in body


def test_missing_token_is_401(api):
    status, body, _ = api.req(body={"cmd": "get"}, token=False)
    assert status == 401 and body == {"error": "unauthorized"}


@pytest.mark.parametrize("bad", ["wrong", "", " ", "x" * 500, "TOKEN", "null"])
def test_wrong_token_is_401(api, bad):
    status, _, _ = api.req(body={"cmd": "get"}, token=bad or False)
    assert status == 401


def test_token_with_trailing_whitespace_is_rejected(api):
    assert api.req(body={"cmd": "get"}, token=api.token + " ")[0] == 401


def test_token_with_wrong_case_is_rejected(api):
    assert api.req(body={"cmd": "get"}, token=api.token.swapcase())[0] == 401


def test_token_in_query_string_does_not_authenticate(api):
    c = http.client.HTTPConnection("127.0.0.1", api.port)
    c.request("POST", f"/?token={api.token}", body=b'{"cmd":"get"}'); assert c.getresponse().status == 401


def test_token_in_body_does_not_authenticate(api):
    assert api.req(body={"cmd": "get", "token": api.token}, token=False)[0] == 401


def test_unauthenticated_requests_cause_no_side_effects(api, env):
    api.req(body={"cmd": "band", "n": 1, "db": 5}, token=False)
    assert not env.exists("state")


# ---------------------------------------------------------------- host header (DNS-rebinding defence)
def test_localhost_host_is_allowed(api):
    assert api.req(body={"cmd": "get"}, host=f"localhost:{api.port}")[0] == 200


@pytest.mark.parametrize("host", ["evil.example", "evil.example:80", "127.0.0.1", "localhost", "127.0.0.1.evil.com:{port}",
                                  "evil.com:{port}", "0.0.0.0:{port}", "[::1]:{port}", ""])
def test_other_hosts_are_forbidden(api, host):
    status, body, _ = api.req(body={"cmd": "get"}, host=host.format(port=api.port))
    assert status == 403 and body == {"error": "bad host"}


def test_host_is_checked_before_token(api):
    assert api.req(body={"cmd": "get"}, host="evil.example", token=False)[0] == 403


def test_bad_host_with_valid_token_still_forbidden(api):
    assert api.req(body={"cmd": "get"}, host="evil.example")[0] == 403


def test_bad_host_cannot_run_commands(api, env):
    api.req(body={"cmd": "volume", "pct": 150}, host="attacker.test")
    assert env.fake_state()["volume"] == 100


# ---------------------------------------------------------------- methods
@pytest.mark.parametrize("method", ["GET", "PUT", "DELETE", "PATCH"])
def test_other_methods_are_405_json(api, method):
    status, body, _ = api.req(method, token=True)
    assert status == 405 and body == {"error": "POST only"}


def test_head_is_not_served(api):
    c = http.client.HTTPConnection("127.0.0.1", api.port); c.request("HEAD", "/")
    assert c.getresponse().status in (405, 501)


# ---------------------------------------------------------------- CORS
EXT = "moz-extension://1234-abcd"

def test_extension_origin_gets_cors(api):
    _, _, r = api.req(body={"cmd": "get"}, headers={"Origin": EXT})
    assert r.getheader("Access-Control-Allow-Origin") == EXT and r.getheader("Vary") == "Origin"
    assert "X-Token" in r.getheader("Access-Control-Allow-Headers")


@pytest.mark.parametrize("origin", ["https://evil.com", "http://localhost:3000", "https://music.apple.com", "null",
                                    "chrome-extension://abc", "moz-extension.evil.com", "http://moz-extension://x"])
def test_other_origins_get_no_cors(api, origin):
    _, _, r = api.req(body={"cmd": "get"}, headers={"Origin": origin})
    assert r.getheader("Access-Control-Allow-Origin") is None


def test_no_origin_no_cors_headers(api):
    assert api.req(body={"cmd": "get"})[2].getheader("Access-Control-Allow-Origin") is None


def test_preflight_from_extension(api):
    status, _, r = api.req("OPTIONS", headers={"Origin": EXT, "Access-Control-Request-Method": "POST"}, token=False)
    assert status == 204 and r.getheader("Access-Control-Allow-Origin") == EXT and r.getheader("Content-Length") == "0"


def test_preflight_from_web_page_gets_no_permission(api):
    status, _, r = api.req("OPTIONS", headers={"Origin": "https://evil.com"}, token=False)
    assert status == 204 and r.getheader("Access-Control-Allow-Origin") is None


def test_preflight_bad_host_forbidden(api):
    assert api.req("OPTIONS", headers={"Origin": EXT}, token=False, host="evil.example")[0] == 403


def test_error_responses_also_carry_cors_for_extension(api):
    _, _, r = api.req(body={"cmd": "nope"}, headers={"Origin": EXT})
    assert r.getheader("Access-Control-Allow-Origin") == EXT


# ---------------------------------------------------------------- error mapping
@pytest.mark.parametrize("body", [{}, {"cmd": "nope"}, {"cmd": "band", "n": 99, "db": 1}, {"cmd": "band", "n": 1, "db": 999},
                                  {"cmd": "volume", "pct": 9999}, {"cmd": "preset", "name": "Nope"}, {"cmd": "band"},
                                  {"cmd": "saveProfile", "kind": "x"}, {"cmd": "addRule"}])
def test_bad_requests_are_400(api, body):
    status, resp, _ = api.req(body=body)
    assert status == 400 and resp["error"].startswith("bad request")


@pytest.mark.parametrize("raw", [b"not json", b"", b"{", b"[1,2,3]", b'"string"', b"null", b"\xff\xfe"])
def test_malformed_bodies_are_400(api, raw):
    status, resp, _ = api.req(body=raw)
    assert status == 400 and "error" in resp


def test_unexpected_exception_is_500_with_message_only(api, monkeypatch):
    monkeypatch.setattr(api.mod.host, "handle", lambda m: (_ for _ in ()).throw(RuntimeError("kaboom")))
    status, resp, _ = api.post("get")
    assert status == 500 and resp == {"error": "kaboom"}


def test_no_stack_trace_in_error_bodies(api):
    _, resp, r = api.req(body=b"garbage")
    assert "Traceback" not in json.dumps(resp) and "File \"" not in json.dumps(resp)


def test_nothing_playing_error_surfaces_to_client(api):
    status, resp, _ = api.post("saveProfile", kind="song")
    assert status == 500 and "Nothing is playing" in resp["error"]


def test_huge_body_is_capped_not_hung(api):
    status, _, _ = api.req(body=b"x" * 200_000)
    assert status == 400


def test_responses_are_json_with_correct_length(api):
    _, _, r = api.post("get")
    body = r.read() if False else None
    assert r.getheader("Content-Type") == "application/json" and int(r.getheader("Content-Length")) > 100


# ---------------------------------------------------------------- behaviour through the API
def test_band_change_reaches_the_filter(api, env):
    status, resp, _ = api.post("band", n=2, db=3)
    assert status == 200 and env.pushes()[-1]["eqL2:Gain"] == 3 and resp["state"]["gains"][1] == 3


def test_volume_change(api, env):
    assert api.post("volume", pct=130)[1]["volume"] == 130


def test_preset_with_ampersand_through_http(api, env):
    status, resp, _ = api.post("preset", name="R&B")
    assert status == 200 and resp["state"]["gains"] == pytest.approx(env.read("presets")["R&B"]["gains"])


def test_rule_roundtrip_through_http(api):
    assert any(r["match"] == "Tidal" for r in api.post("addRule", match="Tidal")[1]["rules"])
    assert not any(r["match"] == "Tidal" for r in api.post("removeRule", match="Tidal")[1]["rules"])


def test_concurrent_requests(api):
    results = []
    def go():
        results.append(api.post("get")[0])
    threads = [threading.Thread(target=go) for _ in range(20)]
    [t.start() for t in threads]; [t.join(20) for t in threads]
    assert results == [200] * 20


def test_unicode_roundtrip(api):
    assert any(r["match"] == "Café 🎵" for r in api.post("addRule", match="Café 🎵")[1]["rules"])


# ---------------------------------------------------------------- token file
def test_token_file_is_created_private(server, env):
    path = os.path.join(env.cfg, "token")
    assert os.path.exists(path)
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600


def test_token_is_urlsafe_and_long_enough(server):
    import re
    assert re.fullmatch(r"[A-Za-z0-9_-]{30,}", server.TOKEN)


def test_existing_token_is_reused(env, core):
    open(os.path.join(env.cfg, "token"), "w").write("my-fixed-token\n")
    sys.modules.pop("site_eq_server", None)
    import site_eq_server
    assert site_eq_server.TOKEN == "my-fixed-token"
    sys.modules.pop("site_eq_server", None)


def test_token_not_regenerated_on_reimport(env, core):
    sys.modules.pop("site_eq_server", None)
    import site_eq_server as a; t1 = a.TOKEN
    sys.modules.pop("site_eq_server", None)
    import site_eq_server as b
    assert b.TOKEN == t1
    sys.modules.pop("site_eq_server", None)


def test_two_installs_get_different_tokens(tmp_path, monkeypatch, core):
    tokens = []
    for n in ("a", "b"):
        d = tmp_path / n; d.mkdir(); monkeypatch.setenv("SITE_EQ_CONFIG", str(d))
        sys.modules.pop("site_eq_core", None); sys.modules.pop("site_eq_server", None)
        import site_eq_server; tokens.append(site_eq_server.TOKEN)
    sys.modules.pop("site_eq_server", None)
    assert tokens[0] != tokens[1]


def test_server_source_binds_loopback_only():
    src = open(os.path.join(os.path.dirname(__file__), "..", "..", "service", "site_eq_server.py")).read()
    assert '("127.0.0.1", PORT)' in src and "0.0.0.0" not in src


def test_default_port():
    src = open(os.path.join(os.path.dirname(__file__), "..", "..", "service", "site_eq_server.py")).read()
    assert '"SITE_EQ_PORT", "47831"' in src


def test_port_env_override(env, core, monkeypatch):
    monkeypatch.setenv("SITE_EQ_PORT", "50123")
    sys.modules.pop("site_eq_server", None)
    import site_eq_server
    assert site_eq_server.PORT == 50123
    sys.modules.pop("site_eq_server", None)
