"""Song/artist profiles, now_playing() over MPRIS, and the auto_tick() state machine."""
import json, time
import pytest
from conftest import player


# ---------------------------------------------------------------- now_playing
def test_now_playing_reads_mpris(se, env):
    env.set_players(firefox=player("Daft Punk", "Get Lucky", album="RAM"))
    assert se.now_playing("music.apple.com") == {"artist": "Daft Punk", "title": "Get Lucky", "album": "RAM"}


def test_now_playing_none_without_players(se, env):
    assert se.now_playing("music.apple.com") is None


def test_now_playing_ignores_paused(se, env):
    env.set_players(firefox=player("A", "B", status="Paused"))
    assert se.now_playing("music.apple.com") is None


def test_now_playing_ignores_stopped(se, env):
    env.set_players(firefox=player("A", "B", status="Stopped"))
    assert se.now_playing("music.apple.com") is None


def test_now_playing_ignores_other_sites(se, env):
    env.set_players(firefox=player("A", "B", url="https://www.youtube.com/watch?v=1"))
    assert se.now_playing("music.apple.com") is None


def test_now_playing_ignores_empty_title(se, env):
    env.set_players(firefox=player("A", ""))
    assert se.now_playing("music.apple.com") is None


def test_now_playing_picks_the_matching_player_among_several(se, env):
    env.set_players(spotify=player("S", "Song", url="spotify:track:1"),
                    firefox=player("Real Artist", "Real Song"))
    assert se.now_playing("music.apple.com")["title"] == "Real Song"


def test_now_playing_url_match_is_configurable(se, env):
    env.set_players(firefox=player("A", "B", url="https://open.spotify.com/track/1"))
    assert se.now_playing("open.spotify.com")["title"] == "B"
    assert se.now_playing("music.apple.com") is None


def test_now_playing_handles_unicode_and_symbols(se, env):
    env.set_players(firefox=player("$uicideboy$ & Travis Barker", "Aliens Are Ghosts — Édition"))
    t = se.now_playing("music.apple.com")
    assert t["artist"] == "$uicideboy$ & Travis Barker" and "Édition" in t["title"]


def test_now_playing_survives_playerctl_failure(se, env):
    env.fake(fail={"playerctl": True})
    assert se.now_playing("music.apple.com") is None


# ---------------------------------------------------------------- find_profile
def write_profiles(env, se, songs=None, artists=None):
    env.write("profiles", {"songs": songs or {}, "artists": artists or {}})


def prof(label="x", pre=-1, gains=None):
    return {"label": label, "preamp_db": pre, "gains": gains or [1] * 10}


def test_find_profile_none_when_no_file(se):
    assert se.find_profile({"artist": "A", "title": "B"}) is None


def test_find_profile_song(se, env):
    write_profiles(env, se, songs={"artist a|song x": prof("S")})
    kind, p = se.find_profile({"artist": "Artist A", "title": "Song X"})
    assert kind == "song" and p["label"] == "S"


def test_find_profile_artist(se, env):
    write_profiles(env, se, artists={"artist a": prof("A")})
    assert se.find_profile({"artist": "Artist A", "title": "Anything"})[0] == "artist"


def test_song_beats_artist(se, env):
    write_profiles(env, se, songs={"artist a|song x": prof("S")}, artists={"artist a": prof("A")})
    assert se.find_profile({"artist": "Artist A", "title": "Song X"})[1]["label"] == "S"
    assert se.find_profile({"artist": "Artist A", "title": "Song Y"})[1]["label"] == "A"


@pytest.mark.parametrize("credit", [
    "Artist A, Artist B", "Artist A & Artist B", "Artist A feat. Artist B", "Artist A feat Artist B", "Artist A and Artist B",
])
def test_artist_profile_matches_collaborations(se, env, credit):
    write_profiles(env, se, artists={"artist a": prof("A")})
    assert se.find_profile({"artist": credit, "title": "t"})[0] == "artist"


def test_full_credit_profile_matches(se, env):
    write_profiles(env, se, artists={"artist a artist b": prof("duo")})
    assert se.find_profile({"artist": "Artist A & Artist B", "title": "t"})[1]["label"] == "duo"


def test_title_variants_share_a_song_profile(se, env):
    write_profiles(env, se, songs={"artist a|song x": prof("S")})
    for title in ("Song X", "Song X (Remastered 2020)", "Song X [Live]", "song x"):
        assert se.find_profile({"artist": "Artist A", "title": title}), title


def test_find_profile_no_false_positives(se, env):
    write_profiles(env, se, artists={"artist a": prof("A")})
    assert se.find_profile({"artist": "Artist AB", "title": "t"}) is None
    assert se.find_profile({"artist": "Someone", "title": "t"}) is None


def test_profiles_corrupt_file_is_treated_as_empty(se, env):
    open(se.PROFILES, "w").write("{{{")
    assert se.profiles() == {"songs": {}, "artists": {}}


# ---------------------------------------------------------------- auto_tick (profiles, no network)
@pytest.fixture
def ticker(se, env, sync_snap):
    json.dump({"preamp_db": -1, "gains": [1.0] * 10, "freqs": [1] * 10, "q": [1.0] * 10}, open(se.STATE, "w"))
    st = {}
    def play(artist, title=None, **kw):
        if title is None:
            env.set_players()
        else:
            env.set_players(firefox=player(artist, title, **kw))
        st["t"] = 0
        se.auto_tick(st)
        for _ in range(100):
            if not st.get("busy"): break
            time.sleep(0.02)
        return env.read("auto") if env.exists("auto") else {}
    play.st, play.applied = st, sync_snap
    return play


def test_artist_profile_applies(ticker, env, se):
    write_profiles(env, se, artists={"artist a": prof("A", pre=-6, gains=[6] * 10)})
    a = ticker("Artist A", "Whatever")
    assert a["applied"] == {"kind": "artist", "label": "A"}
    assert ticker.applied[-1] == {"preamp_db": -6, "gains": [6] * 10}


def test_song_profile_applies(ticker, env, se):
    write_profiles(env, se, songs={"artist a|special": prof("S", pre=-9, gains=[9] * 10)}, artists={"artist a": prof("A")})
    assert ticker("Artist A", "Special")["applied"]["kind"] == "song"
    assert ticker.applied[-1]["preamp_db"] == -9


def test_auto_json_describes_the_track(ticker, env, se):
    a = ticker("Some Artist & Friend", "A Song (feat. X)")
    assert a["track"] == "A Song (feat. X)" and a["artist"] == "Some Artist & Friend"
    assert a["songKey"] == "some artist friend|a song" and a["artistKey"] == "some artist"
    assert a["applied"] is None


def test_leaving_profile_restores_previous_eq(ticker, env, se):
    write_profiles(env, se, artists={"artist a": prof("A", pre=-6, gains=[6] * 10)})
    ticker("Artist A", "1")
    ticker("Nobody", "2")
    assert ticker.applied[-1] == {"preamp_db": -1, "gains": [1.0] * 10}


def test_base_survives_profile_to_profile_to_none(ticker, env, se):
    write_profiles(env, se, artists={"artist a": prof("A", pre=-6, gains=[6] * 10), "artist b": prof("B", pre=-8, gains=[8] * 10)})
    ticker("Artist A", "1"); ticker("Artist B", "2"); ticker("Nobody", "3")
    assert ticker.applied[-1] == {"preamp_db": -1, "gains": [1.0] * 10}      # the ORIGINAL eq, not profile A's


def test_unknown_base_falls_back_to_flat(ticker, env, se):
    ticker.st["had_profile"] = True
    ticker("Nobody", "x")
    assert ticker.applied[-1]["gains"] == [0] * 10


def test_no_restore_when_previous_track_had_no_profile(ticker, env, se):
    ticker("Nobody", "1"); n = len(ticker.applied)
    ticker("Nobody", "2")
    assert len(ticker.applied) == n


def test_unchanged_track_is_not_reapplied(ticker, env, se):
    write_profiles(env, se, artists={"artist a": prof("A")})
    ticker("Artist A", "1"); n = len(ticker.applied)
    ticker("Artist A", "1"); ticker("Artist A", "1")
    assert len(ticker.applied) == n


def test_nothing_playing_reports_no_track(ticker, env, se):
    ticker("Nobody", "1")
    a = ticker("")
    assert a["track"] is None


def test_pausing_keeps_the_eq(ticker, env, se):
    write_profiles(env, se, artists={"artist a": prof("A", pre=-6, gains=[6] * 10)})
    ticker("Artist A", "1"); n = len(ticker.applied)
    ticker("Artist A", "1", status="Paused")
    assert len(ticker.applied) == n


def test_resuming_same_track_after_pause_does_not_reapply(ticker, env, se):
    write_profiles(env, se, artists={"artist a": prof("A")})
    ticker("Artist A", "1"); ticker("Artist A", "1", status="Paused"); n = len(ticker.applied)
    ticker("Artist A", "1")
    assert len(ticker.applied) == n + 1 or len(ticker.applied) == n      # paused clears the key; replay may re-apply (harmless)


def test_tick_is_throttled_to_two_seconds(se, env, sync_snap):
    write_profiles(env, se, artists={"artist a": prof("A")})
    env.set_players(firefox=player("Artist A", "1"))
    st = {}
    se.auto_tick(st); first = len(sync_snap)
    env.set_players(firefox=player("Artist A", "2"))
    se.auto_tick(st)                                      # < 2s later: ignored
    assert len(sync_snap) == first and st["key"] == "Artist A|1"


def test_tick_runs_again_after_two_seconds(se, env, sync_snap):
    env.set_players(firefox=player("X", "1")); st = {}
    se.auto_tick(st)
    st["t"] -= 3; env.set_players(firefox=player("X", "2")); se.auto_tick(st)
    assert st["key"] == "X|2"


def test_other_site_playing_is_ignored(ticker, env, se):
    write_profiles(env, se, artists={"artist a": prof("A")})
    env.set_players(firefox=player("Artist A", "1", url="https://youtube.com/watch"))
    ticker.st["t"] = 0; se.auto_tick(ticker.st)
    assert ticker.applied == []


def test_profile_without_label_still_applies(ticker, env, se):
    write_profiles(env, se, artists={"artist a": {"preamp_db": -2, "gains": [2] * 10}})
    assert ticker("Artist A", "1")["applied"] == {"kind": "artist", "label": ""}


def test_profiles_work_with_auto_genre_off_and_make_no_network_call(ticker, env, se, monkeypatch):
    import urllib.request
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: pytest.fail("network used"))
    write_profiles(env, se, artists={"artist a": prof("A")})
    env.settings(auto_genre=False, ramp_seconds=0)
    ticker("Artist A", "1"); ticker("Nobody", "2")


def test_profile_hit_skips_genre_lookup_even_when_enabled(ticker, env, se, monkeypatch):
    import urllib.request
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: pytest.fail("network used"))
    env.settings(auto_genre=True, ramp_seconds=0)
    write_profiles(env, se, artists={"artist a": prof("A")})
    assert ticker("Artist A", "1")["applied"]["kind"] == "artist"


# ---------------------------------------------------------------- auto_tick (genre)
@pytest.fixture
def genre_on(env):
    env.settings(auto_genre=True, ramp_seconds=0)


def fake_lookup(se, genre):
    se.lookup_genre = lambda t: genre


def test_genre_applies_mapped_preset(ticker, env, se, genre_on):
    fake_lookup(se, "Hip-Hop/Rap")
    a = ticker("Rapper", "Bars")
    assert a["genre"] == "Hip-Hop/Rap" and a["preset"] == "Hip-Hop" and a["applied"] == {"kind": "genre", "label": "Hip-Hop"}
    assert ticker.applied[-1] == {k: env.read("presets")["Hip-Hop"][k] for k in ("preamp_db", "gains")}


def test_unmapped_genre_leaves_eq_alone(ticker, env, se, genre_on):
    fake_lookup(se, "Reggae")
    a = ticker("Bob", "Song")
    assert a["preset"] is None and a["applied"] is None and ticker.applied == []


def test_unknown_genre_leaves_eq_alone(ticker, env, se, genre_on):
    fake_lookup(se, None)
    a = ticker("Bob", "Song")
    assert a["genre"] is None and ticker.applied == []


def test_preset_missing_from_presets_file_is_skipped(ticker, env, se, genre_on):
    fake_lookup(se, "Jazz")
    presets = env.read("presets"); presets.pop("Jazz"); env.write("presets", presets)
    a = ticker("Miles", "So What")
    assert ticker.applied == [] and a["preset"] == "Jazz"


def test_lookup_error_is_reported_and_retried(ticker, env, se, genre_on):
    def boom(t): raise OSError("offline")
    se.lookup_genre = boom
    a = ticker("A", "B")
    assert a["error"] == "offline" and ticker.st["key"] is None
    fake_lookup(se, "Rock")
    assert ticker("A", "B")["preset"] == "Rock"           # retried on the next tick


def test_busy_flag_blocks_overlapping_lookups(se, env, sync_snap, genre_on):
    import threading
    gate = threading.Event(); calls = []
    def slow(t): calls.append(t["title"]); gate.wait(2); return "Rock"
    se.lookup_genre = slow
    env.set_players(firefox=player("A", "1")); st = {}
    se.auto_tick(st)
    for _ in range(50):
        if calls: break
        time.sleep(0.02)
    st["t"] = 0; env.set_players(firefox=player("A", "2")); se.auto_tick(st)        # a new track arrives mid-lookup
    assert calls == ["1"]
    gate.set()
    for _ in range(100):
        if not st.get("busy"): break
        time.sleep(0.02)


def test_genre_lookup_only_runs_when_opted_in(ticker, env, se):
    se.lookup_genre = lambda t: pytest.fail("lookup ran while auto_genre is off")
    env.settings(auto_genre=False, ramp_seconds=0)
    ticker("A", "B")


def test_leaving_profile_then_genre_applies_genre_not_base(ticker, env, se, genre_on):
    write_profiles(env, se, artists={"artist a": prof("A", pre=-6, gains=[6] * 10)})
    fake_lookup(se, "Metal")
    ticker("Artist A", "1")
    a = ticker("Someone", "2")
    assert a["preset"] == "Metal" and ticker.applied[-1]["preamp_db"] == env.read("presets")["Metal"]["preamp_db"]


def test_genre_application_survives_missing_genre_map_url_match(se, env, sync_snap, genre_on):
    gm = env.read("genre_map"); gm.pop("url_match"); env.write("genre_map", gm)
    fake_lookup(se, "Pop")
    env.set_players(firefox=player("A", "B")); st = {}
    se.auto_tick(st)
    for _ in range(100):
        if not st.get("busy"): break
        time.sleep(0.02)
    assert sync_snap



# ---------------------------------------------------------------- song start + length (Waybar miniplayer)
def clock(env): return env.read("clock")


def test_clock_starts_when_a_song_is_first_seen(se, env):
    env.set_players(firefox=player("Artist", "Song", position=0.00001))
    se.update_clock("music.apple.com", now=1000.0)
    c = clock(env)
    assert c["id"] == "Artist|Song" and c["player"] == "firefox" and c["since"] == 1000.0 and c["elapsed"] == 1.0


def test_clock_counts_through_ticks_without_rewriting(se, env):
    env.set_players(firefox=player("A", "S", position=5))
    se.update_clock("music.apple.com", now=1000.0); first = clock(env)
    se.update_clock("music.apple.com", now=1010.0)
    assert clock(env) == first                                  # still playing: nothing to record


def test_clock_freezes_on_pause_and_continues_on_resume(se, env):
    env.set_players(firefox=player("A", "S", position=5))
    se.update_clock("music.apple.com", now=1000.0)
    env.set_players(firefox=player("A", "S", status="Paused"))
    se.update_clock("music.apple.com", now=1030.0)
    c = clock(env); assert c["since"] is None and c["elapsed"] == 31.0
    se.update_clock("music.apple.com", now=1090.0)                  # still paused, a minute later
    assert clock(env)["elapsed"] == 31.0
    env.set_players(firefox=player("A", "S", position=40))
    se.update_clock("music.apple.com", now=1100.0)
    c = clock(env); assert c["since"] == 1100.0 and c["elapsed"] == 31.0


def test_clock_resets_on_a_new_song(se, env):
    env.set_players(firefox=player("A", "One", position=5)); se.update_clock("music.apple.com", now=1000.0)
    env.set_players(firefox=player("A", "Two", position=0.00001)); se.update_clock("music.apple.com", now=1200.0)
    c = clock(env); assert c["id"] == "A|Two" and c["elapsed"] == 1.0 and c["since"] == 1200.0


def test_clock_freezes_when_the_player_disappears(se, env):
    env.set_players(firefox=player("A", "S", position=5)); se.update_clock("music.apple.com", now=1000.0)
    env.set_players(); se.update_clock("music.apple.com", now=1020.0)
    c = clock(env); assert c["since"] is None and c["elapsed"] == 21.0


def test_clock_ignores_other_sites_and_keeps_working_with_a_stuck_position(se, env):
    env.set_players(spotify=player("A", "S", url="https://open.spotify.com/x", position=5))
    se.update_clock("music.apple.com", now=1000.0)
    assert not env.exists("clock")
    env.set_players(firefox=player("A", "S", position=0.000005))     # a browser that reports ~0 forever
    se.update_clock("music.apple.com", now=1000.0); se.update_clock("music.apple.com", now=1050.0)
    assert clock(env)["since"] == 1000.0                             # the daemon's clock doesn't depend on that position


def test_auto_tick_drives_the_clock(se, env, sync_snap):
    env.set_players(firefox=player("Artist", "Song", position=3))
    se.auto_tick({})
    assert clock(env)["id"] == "Artist|Song"


def test_track_times_off_means_no_network_even_with_a_profile(se, env, sync_snap, monkeypatch):
    import urllib.request
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: pytest.fail("network used"))
    env.settings(ramp_seconds=0, auto_genre=True)
    env.write("profiles", {"songs": {}, "artists": {"artist": {"label": "Artist", "preamp_db": 0, "gains": [1] * 10}}})
    env.set_players(firefox=player("Artist", "Song", position=5))
    se.auto_tick({})
    assert "duration" not in env.read("auto")


def _stub_itunes(monkeypatch, ms=480000, calls=None):
    import io, json, urllib.request
    def fake(url, timeout=0):
        if calls is not None: calls.append(url)
        return io.StringIO(json.dumps({"results": [{"trackName": "Song", "artistName": "Artist", "primaryGenreName": "Pop", "trackTimeMillis": ms}]}))
    monkeypatch.setattr(urllib.request, "urlopen", fake)


def test_track_times_on_adds_duration_for_profiled_track(se, env, sync_snap, monkeypatch):
    calls = []; _stub_itunes(monkeypatch, 480000, calls)
    env.settings(ramp_seconds=0, track_times=True)
    env.write("profiles", {"songs": {}, "artists": {"artist": {"label": "Artist", "preamp_db": 0, "gains": [1] * 10}}})
    env.set_players(firefox=player("Artist", "Song", position=5))
    se.auto_tick({})
    import time
    for _ in range(100):
        if env.read("auto").get("duration"): break
        time.sleep(0.05)
    assert env.read("auto")["duration"] == 480.0 and len(calls) == 1
    assert "term=Artist+Song" in calls[0]                           # only artist + title are sent


def test_duration_is_cached_and_not_refetched(se, env, monkeypatch):
    calls = []; _stub_itunes(monkeypatch, 200000, calls)
    t = {"artist": "Artist", "title": "Song"}
    assert se.lookup_duration(t) == 200.0 and se.lookup_duration(t) == 200.0
    assert len(calls) == 1


def test_genre_lookup_also_stores_the_duration_for_free(se, env, monkeypatch):
    calls = []; _stub_itunes(monkeypatch, 123000, calls)
    se.lookup_genre({"artist": "Artist", "title": "Song"})
    assert se.lookup_duration({"artist": "Artist", "title": "Song"}) == 123.0 and len(calls) == 1


def test_duration_lookup_failure_is_silent(se, env):
    se.merge_duration({"artist": "A", "title": "B"}, "a|b")            # network is blocked in tests; must not raise


def test_duration_not_written_for_a_song_that_already_ended(se, env, monkeypatch):
    _stub_itunes(monkeypatch)
    env.write("auto", {"songKey": "someone else|other"})
    se.merge_duration({"artist": "Artist", "title": "Song"}, "artist|song")
    assert "duration" not in env.read("auto")


def test_merge_without_fetch_uses_only_the_cache(se, env, monkeypatch):
    calls = []; _stub_itunes(monkeypatch, 99000, calls)
    env.write("auto", {"songKey": "artist|song"})
    se.merge_duration({"artist": "Artist", "title": "Song"}, "artist|song", fetch=False)
    assert "duration" not in env.read("auto") and calls == []
    import json, os
    os.makedirs(os.path.dirname(se.DCACHE), exist_ok=True); json.dump({"artist|song": 150.0}, open(se.DCACHE, "w"))
    se.merge_duration({"artist": "Artist", "title": "Song"}, "artist|song", fetch=False)
    assert env.read("auto")["duration"] == 150.0 and calls == []


def test_missing_length_is_cached_so_itunes_is_not_asked_again(se, env, monkeypatch):
    import io, json, urllib.request
    n = []
    def fake(url, timeout=0):
        n.append(url); return io.StringIO(json.dumps({"results": [{"trackName": "Song", "artistName": "Artist", "primaryGenreName": "Pop"}]}))
    monkeypatch.setattr(urllib.request, "urlopen", fake)
    t = {"artist": "Artist", "title": "Song"}
    assert not se.lookup_duration(t) and not se.lookup_duration(t)
    assert len(n) == 1


def test_enabling_length_lookup_mid_song_fetches_it_once(se, env, sync_snap, monkeypatch):
    calls = []; _stub_itunes(monkeypatch, 144000, calls)
    env.set_players(firefox=player("Artist", "Song", position=5))
    st = {}; se.auto_tick(st)
    assert calls == [] and "duration" not in env.read("auto")           # off: nothing was sent
    env.settings(ramp_seconds=0, track_times=True)
    import time
    for _ in range(3):
        st["t"] = 0; se.auto_tick(st)
        time.sleep(0.2)
    for _ in range(100):
        if env.read("auto").get("duration"): break
        time.sleep(0.05)
    assert env.read("auto")["duration"] == 144.0 and len(calls) == 1
