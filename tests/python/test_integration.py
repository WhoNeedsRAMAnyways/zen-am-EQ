"""End-to-end: the real daemon + the real HTTP server as subprocesses, talking to fake PipeWire/MPRIS tools
and a local stub of the iTunes API. Covers routing, EQ control, profiles and genre lookup together."""
import http.server, json, os, socket, subprocess, sys, threading, time, urllib.parse, urllib.request
import pytest
from conftest import REPO, CLI_PATH, sink_input, player

pytestmark = pytest.mark.slow
SERVER = os.path.join(REPO, "service", "site_eq_server.py")


def free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p


def wait_for(cond, timeout=10, step=0.1, msg="condition"):
    end = time.time() + timeout
    while time.time() < end:
        v = cond()
        if v: return v
        time.sleep(step)
    raise AssertionError(f"timed out waiting for {msg}")


class ITunesStub:
    """Stands in for itunes.apple.com; records what the daemon sends."""
    def __init__(self):
        self.genres = {}            # artist -> genre
        self.queries = []
        stub = self
        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                stub.queries.append({k: v[0] for k, v in q.items()})
                term = q["term"][0]
                results = [{"trackName": term.split(" ", 1)[-1], "artistName": a, "primaryGenreName": g}
                           for a, g in stub.genres.items() if term.lower().startswith(a.lower())]
                body = json.dumps({"results": results}).encode()
                self.send_response(200); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
            def log_message(self, *a): pass
        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}/search"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()


class Stack:
    def __init__(self, env, itunes):
        self.env, self.itunes, self.port, self.procs = env, itunes, free_port(), []
        self.sub_env = env.env(SITE_EQ_PORT=self.port, SITE_EQ_ITUNES_URL=itunes.url)
    def start_server(self):
        p = subprocess.Popen([sys.executable, SERVER], env=self.sub_env, stderr=subprocess.PIPE); self.procs.append(p)
        wait_for(lambda: os.path.exists(os.path.join(self.env.cfg, "token")) and self._up(), 10, msg="server to listen")
        return p
    def _up(self):
        try: socket.create_connection(("127.0.0.1", self.port), 0.3).close(); return True
        except OSError: return False
    def start_daemon(self):
        p = subprocess.Popen([sys.executable, CLI_PATH, "daemon"], env=self.sub_env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True); self.procs.append(p)
        return p
    @property
    def token(self): return open(os.path.join(self.env.cfg, "token")).read().strip()
    def api(self, cmd, token=None, **kw):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/", data=json.dumps({"cmd": cmd, **kw}).encode(),
                                     headers={"X-Token": self.token if token is None else token})
        try:
            with urllib.request.urlopen(req, timeout=15) as r: return r.status, json.load(r)
        except urllib.error.HTTPError as e: return e.code, json.load(e)
    def stop(self):
        for p in self.procs:
            p.terminate()
        for p in self.procs:
            try: p.wait(5)
            except subprocess.TimeoutExpired: p.kill()


@pytest.fixture
def stack(env):
    itunes = ITunesStub(); s = Stack(env, itunes)
    yield s
    s.stop(); itunes.srv.shutdown()


def sink_of(env, idx): return next(i["sink"] for i in env.fake_state()["sink_inputs"] if i["index"] == idx)


# ================================================================= server process
def test_server_listens_on_loopback_only(stack):
    stack.start_server()
    rows = [l.split() for l in open("/proc/net/tcp").read().splitlines()[1:]]
    mine = [r for r in rows if r[3] == "0A" and int(r[1].split(":")[1], 16) == stack.port]
    assert mine and all(r[1].startswith("0100007F") for r in mine)            # 127.0.0.1, not 0.0.0.0


def test_token_file_created_by_server_is_private(stack):
    stack.start_server()
    assert oct(os.stat(os.path.join(stack.env.cfg, "token")).st_mode & 0o777) == "0o600"


def test_api_rejects_missing_and_wrong_tokens(stack):
    stack.start_server()
    assert stack.api("get", token="nope")[0] == 401
    assert stack.api("get", token="")[0] == 401
    assert stack.api("get")[0] == 200


def test_fresh_snapshot(stack):
    stack.start_server()
    status, s = stack.api("get")
    assert status == 200 and s["sink_ok"] and s["volume"] == 100 and s["state"]["gains"] == [0] * 10
    assert "Rock" in s["presets"] and s["streams"] == [] and s["profiles"] == []


# ================================================================= EQ control through the API
def test_band_change_reaches_state_and_filter(stack, env):
    stack.start_server()
    _, s = stack.api("band", n=4, db=6)
    assert s["state"]["gains"][3] == 6 and env.read("state")["gains"][3] == 6
    assert env.pushes()[-1]["eqL4:Gain"] == 6 and env.pushes()[-1]["eqR4:Gain"] == 6


def test_preamp_and_freq_through_api(stack, env):
    stack.start_server()
    stack.api("preamp", db=-4); stack.api("freq", n=2, hz=90, q=1.4)
    st = env.read("state")
    assert st["preamp_db"] == -4 and st["freqs"][1] == 90 and st["q"][1] == 1.4
    assert env.pushes()[-1]["eqL2:Freq"] == 90


def test_preset_roundtrip_including_save(stack, env):
    stack.start_server()
    stack.api("band", n=1, db=7); stack.api("save", name="Mine")
    stack.api("preset", name="flat")
    assert env.read("state")["gains"][0] == 0
    _, s = stack.api("get"); assert "Mine" in s["presets"]
    _, s = stack.api("preset", name="Mine"); assert s["state"]["gains"][0] == 7


def test_ampersand_preset_through_whole_stack(stack, env):
    stack.start_server()
    _, s = stack.api("preset", name="R&B")
    assert s["state"]["gains"] == pytest.approx(env.read("presets")["R&B"]["gains"])


def test_volume_through_api(stack, env):
    stack.start_server()
    assert stack.api("volume", pct=140)[1]["volume"] == 140 and env.fake_state()["volume"] == 140


def test_bad_inputs_leave_everything_untouched(stack, env):
    stack.start_server()
    for body in ({"cmd": "band", "n": 99, "db": 1}, {"cmd": "volume", "pct": 5000}, {"cmd": "preset", "name": "Nope"}):
        assert stack.api(**body)[0] == 400
    assert not env.exists("state") and env.fake_state()["volume"] == 100 and env.pushes() == []


def test_ramped_preset_through_api_takes_time_but_lands_exactly(stack, env):
    env.settings(ramp_seconds=0.4)
    stack.start_server()
    t0 = time.time(); stack.api("preset", name="Metal")
    assert time.time() - t0 >= 0.3 and len(env.pushes()) >= 5
    assert env.read("state")["gains"] == pytest.approx(env.read("presets")["Metal"]["gains"])


# ================================================================= routing (daemon)
def test_daemon_routes_existing_matching_stream_on_startup(stack, env):
    env.set_inputs(sink_input(1, "Funni car game - Playlist - Apple Music"), sink_input(2, "Some Other Tab"))
    stack.start_daemon()
    wait_for(lambda: sink_of(env, 1) == 20, msg="Apple Music stream to be routed")
    assert sink_of(env, 2) == 10


def test_daemon_routes_streams_that_appear_later(stack, env):
    stack.start_daemon(); time.sleep(1.2)
    env.set_inputs(sink_input(5, "Late Tab - Apple Music"))
    wait_for(lambda: sink_of(env, 5) == 20, msg="new stream to be routed")


def test_adding_and_removing_a_rule_changes_routing(stack, env):
    stack.start_server(); stack.start_daemon()
    env.set_inputs(sink_input(1, "Tidal - Home"))
    time.sleep(2.2); assert sink_of(env, 1) == 10
    stack.api("addRule", match="Tidal")
    wait_for(lambda: sink_of(env, 1) == 20, msg="Tidal to be routed after adding the rule")
    stack.api("removeRule", match="Tidal")
    wait_for(lambda: sink_of(env, 1) == 10, msg="Tidal to be released after removing the rule")


def test_daemon_reapplies_saved_eq_on_startup(stack, env):
    env.write("state", {"preamp_db": -3.0, "gains": [2.0] * 10, "freqs": [31, 62, 125, 250, 500, 1000, 2000, 4000, 8000, 16000], "q": [1.0] * 10})
    stack.start_daemon()
    wait_for(lambda: env.pushes(), msg="startup push")
    assert env.pushes()[0]["eqL1:Gain"] == 2.0 and env.pushes()[0]["preL:Mult"] == pytest.approx(10 ** (-3 / 20), abs=1e-4)


def test_daemon_recovers_after_pactl_outage(stack, env):
    env.set_inputs(sink_input(1, "Apple Music"))
    env.fake(fail={"pactl": True})
    d = stack.start_daemon(); time.sleep(2.2)
    assert d.poll() is None and sink_of_safe(env, 1) == 10                      # still alive, nothing moved
    env.fake(fail={})
    wait_for(lambda: sink_of(env, 1) == 20, msg="routing to resume")


def sink_of_safe(env, idx): return sink_of(env, idx)


def test_daemon_exits_cleanly_on_sigterm(stack, env):
    d = stack.start_daemon(); time.sleep(1); d.terminate(); d.wait(5)
    assert d.returncode is not None


# ================================================================= profiles end to end
def wait_auto(env, track, timeout=10):
    return wait_for(lambda: env.exists("auto") and env.read("auto").get("track") == track and env.read("auto"), timeout, msg=f"auto.json to report {track!r}")


def test_save_then_replay_an_artist_profile(stack, env):
    stack.start_server(); stack.start_daemon()
    env.set_players(firefox=player("Artist A", "Song 1")); wait_auto(env, "Song 1")
    stack.api("band", n=1, db=8); stack.api("preamp", db=-5)
    status, _ = stack.api("saveProfile", kind="artist"); assert status == 200
    stack.api("preset", name="flat")
    env.set_players(firefox=player("Nobody", "Other")); wait_auto(env, "Other")
    env.clear_calls()
    env.set_players(firefox=player("Artist A & Guest", "Song 2")); a = wait_auto(env, "Song 2")
    assert a["applied"]["kind"] == "artist"
    wait_for(lambda: env.pushes() and env.pushes()[-1]["eqL1:Gain"] == 8, msg="profile to be applied to the filter")
    assert env.pushes()[-1]["preL:Mult"] == pytest.approx(10 ** (-5 / 20), abs=1e-4)


def test_song_profile_beats_artist_profile_end_to_end(stack, env):
    stack.start_server(); stack.start_daemon()
    env.set_players(firefox=player("A", "Hit")); wait_auto(env, "Hit")
    stack.api("band", n=2, db=3); stack.api("saveProfile", kind="artist")
    stack.api("band", n=2, db=9); stack.api("saveProfile", kind="song")
    env.set_players(firefox=player("A", "Deep Cut")); wait_auto(env, "Deep Cut")
    wait_for(lambda: env.read("state")["gains"][1] == 3, msg="artist profile")
    env.set_players(firefox=player("A", "Hit")); wait_auto(env, "Hit")
    wait_for(lambda: env.read("state")["gains"][1] == 9, msg="song profile")


def test_leaving_a_profile_restores_the_users_eq(stack, env):
    stack.start_server(); stack.start_daemon()
    env.set_players(firefox=player("A", "t1")); wait_auto(env, "t1")
    stack.api("band", n=1, db=10); stack.api("saveProfile", kind="artist")
    stack.api("preset", name="flat"); stack.api("band", n=5, db=2)                   # the user's own EQ: band 5 +2
    env.set_players(firefox=player("A", "t2")); wait_auto(env, "t2")
    wait_for(lambda: env.read("state")["gains"][0] == 10, msg="profile")
    env.set_players(firefox=player("Z", "t3")); wait_auto(env, "t3")
    wait_for(lambda: env.read("state")["gains"][0] == 0 and env.read("state")["gains"][4] == 2, msg="user's EQ to come back")


def test_snapshot_marks_the_active_profile(stack, env):
    stack.start_server(); stack.start_daemon()
    env.set_players(firefox=player("A", "t1")); wait_auto(env, "t1")
    stack.api("saveProfile", kind="artist")
    env.set_players(firefox=player("A", "t2")); wait_auto(env, "t2")
    _, s = stack.api("get")
    assert [p["active"] for p in s["profiles"]] == [True] and s["auto"]["applied"]["kind"] == "artist"
    assert "A" in s["auto"]["artist"]


def test_deleting_a_profile_stops_it_applying(stack, env):
    stack.start_server(); stack.start_daemon()
    env.set_players(firefox=player("A", "t1")); wait_auto(env, "t1")
    stack.api("band", n=1, db=6)
    _, s = stack.api("saveProfile", kind="artist"); key = s["profiles"][0]["key"]
    stack.api("deleteProfile", kind="artist", key=key)
    stack.api("preset", name="flat")
    env.set_players(firefox=player("A", "t2")); a = wait_auto(env, "t2")
    assert a["applied"] is None and env.read("state")["gains"][0] == 0


def test_saving_profile_with_nothing_playing_is_an_error(stack, env):
    stack.start_server(); stack.start_daemon(); time.sleep(2.5)
    status, body = stack.api("saveProfile", kind="song")
    assert status == 500 and "Nothing is playing" in body["error"]


def test_other_sites_do_not_trigger_profiles(stack, env):
    stack.start_server(); stack.start_daemon()
    env.set_players(firefox=player("A", "t1")); wait_auto(env, "t1")
    stack.api("band", n=1, db=6); stack.api("saveProfile", kind="artist"); stack.api("preset", name="flat")
    env.set_players(firefox=player("A", "yt", url="https://www.youtube.com/watch?v=1")); time.sleep(4.5)
    assert env.read("state")["gains"][0] == 0


# ================================================================= genre lookup end to end
def test_genre_lookup_applies_matching_preset(stack, env):
    env.settings(auto_genre=True, ramp_seconds=0)
    stack.itunes.genres["Metalhead"] = "Heavy Metal"
    stack.start_server(); stack.start_daemon()
    env.set_players(firefox=player("Metalhead", "Riffs")); a = wait_auto(env, "Riffs")
    wait_for(lambda: env.read("auto").get("genre"), msg="genre")
    a = env.read("auto"); assert a["genre"] == "Heavy Metal" and a["preset"] == "Metal"
    wait_for(lambda: env.read("state")["gains"] == pytest.approx(env.read("presets")["Metal"]["gains"]), msg="Metal preset to apply")


def test_only_artist_and_title_are_sent_to_itunes(stack, env):
    env.settings(auto_genre=True, ramp_seconds=0)
    stack.itunes.genres["Someone"] = "Pop"
    stack.start_daemon()
    env.set_players(firefox=player("Someone", "A Title", album="SECRET ALBUM", url="https://music.apple.com/us/library/playlist/p.PRIVATEID"))
    wait_for(lambda: stack.itunes.queries, msg="itunes query")
    q = stack.itunes.queries[0]
    assert q["term"] == "Someone A Title" and set(q) == {"term", "entity", "media", "limit"}
    blob = json.dumps(q); assert "SECRET" not in blob and "PRIVATEID" not in blob


def test_genre_lookup_never_happens_unless_opted_in(stack, env):
    env.settings(auto_genre=False, ramp_seconds=0)
    stack.itunes.genres["Someone"] = "Pop"
    stack.start_daemon()
    env.set_players(firefox=player("Someone", "A Title")); wait_auto(env, "A Title"); time.sleep(2.5)
    assert stack.itunes.queries == [] and env.read("auto")["applied"] is None


def test_opting_in_through_the_api_enables_lookups(stack, env):
    stack.itunes.genres["Someone"] = "Jazz"
    stack.start_server(); stack.start_daemon()
    env.set_players(firefox=player("Someone", "First")); wait_auto(env, "First"); assert stack.itunes.queries == []
    stack.api("autoGenre", on=True)
    env.set_players(firefox=player("Someone", "Second")); wait_auto(env, "Second")
    wait_for(lambda: env.read("auto").get("preset") == "Jazz", msg="Jazz preset")
    assert len(stack.itunes.queries) == 1


def test_genre_results_are_cached_between_plays(stack, env):
    env.settings(auto_genre=True, ramp_seconds=0)
    stack.itunes.genres["Someone"] = "Country"
    stack.start_daemon()
    for title in ("One", "Two", "One"):
        env.set_players(firefox=player("Someone", title)); wait_auto(env, title); wait_for(lambda: env.read("auto").get("genre") or env.read("auto").get("error"), msg="lookup")
        time.sleep(0.2)
    assert [q["term"] for q in stack.itunes.queries] == ["Someone One", "Someone Two"]       # the replay of "One" came from the cache


def test_profile_wins_over_genre_and_skips_the_network(stack, env):
    env.settings(auto_genre=True, ramp_seconds=0)
    stack.itunes.genres["Someone"] = "Metal"
    stack.start_server(); stack.start_daemon()
    env.write("profiles", {"songs": {}, "artists": {"someone": {"label": "Someone", "preamp_db": -1, "gains": [1] * 10}}})
    env.set_players(firefox=player("Someone", "Track")); a = wait_auto(env, "Track")
    assert a["applied"]["kind"] == "artist" and stack.itunes.queries == []


def test_itunes_outage_does_not_break_the_daemon(stack, env):
    env.settings(auto_genre=True, ramp_seconds=0)
    stack.itunes.srv.shutdown(); stack.itunes.srv.server_close()
    d = stack.start_daemon()
    env.set_players(firefox=player("Someone", "Track")); a = wait_auto(env, "Track")
    wait_for(lambda: env.read("auto").get("error"), 10, msg="error to be reported")
    assert d.poll() is None
    env.set_inputs(sink_input(1, "Apple Music")); wait_for(lambda: sink_of(env, 1) == 20, msg="routing still works")


def test_unmapped_genre_changes_nothing(stack, env):
    env.settings(auto_genre=True, ramp_seconds=0)
    stack.itunes.genres["Skank"] = "Reggae"
    stack.start_daemon()
    env.set_players(firefox=player("Skank", "Upstroke")); wait_auto(env, "Upstroke")
    wait_for(lambda: env.read("auto").get("genre") == "Reggae", msg="lookup")
    assert env.read("auto")["applied"] is None and env.read("state")["gains"] == [0] * 10 and env.read("state")["preamp_db"] == 0
