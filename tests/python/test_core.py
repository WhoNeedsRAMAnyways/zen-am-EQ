"""service/site_eq_core.py: request validation, command dispatch, config mutations and the state snapshot."""
import json, os, stat
import pytest


@pytest.fixture
def cli(env, core):
    """A recording stand-in for the site-eq CLI that the core shells out to."""
    log = os.path.join(env.root, "cli_calls.log"); listing = os.path.join(env.root, "cli_list.txt")
    open(listing, "w").write("")
    path = os.path.join(env.root, "fake-site-eq")
    open(path, "w").write(f'#!/bin/sh\nif [ "$1" = "list" ]; then cat "{listing}"; exit 0; fi\nprintf \'%s\\n\' "$*" >> "{log}"\n')
    os.chmod(path, os.stat(path).st_mode | stat.S_IEXEC)
    core.CLI = path
    class C:
        def calls(self): return open(log).read().splitlines() if os.path.exists(log) else []
        def set_list(self, text): open(listing, "w").write(text)
    return C()


# ---------------------------------------------------------------- input validation
@pytest.mark.parametrize("msg", [
    {}, {"cmd": ""}, {"cmd": None}, {"cmd": "nope"}, {"cmd": "BAND"},
    {"cmd": "band", "n": 0, "db": 1}, {"cmd": "band", "n": 11, "db": 1}, {"cmd": "band", "n": -1, "db": 1},
    {"cmd": "band", "n": 1, "db": 25}, {"cmd": "band", "n": 1, "db": -25}, {"cmd": "band", "n": 1, "db": "x"},
    {"cmd": "band", "n": "x", "db": 1}, {"cmd": "band", "db": 1}, {"cmd": "band", "n": 1},
    {"cmd": "preamp", "db": 13}, {"cmd": "preamp", "db": -31}, {"cmd": "preamp", "db": "x"}, {"cmd": "preamp"},
    {"cmd": "freq", "n": 1, "hz": 19}, {"cmd": "freq", "n": 1, "hz": 20001}, {"cmd": "freq", "n": 1, "hz": 100, "q": 0.05},
    {"cmd": "freq", "n": 1, "hz": 100, "q": 11}, {"cmd": "freq", "n": 12, "hz": 100}, {"cmd": "freq", "n": 1},
    {"cmd": "volume", "pct": -1}, {"cmd": "volume", "pct": 151}, {"cmd": "volume", "pct": "x"}, {"cmd": "volume"},
    {"cmd": "preset", "name": "Nonexistent"}, {"cmd": "preset"},
    {"cmd": "save", "name": ""}, {"cmd": "save", "name": "   "}, {"cmd": "save", "name": "\x00\x01"},
    {"cmd": "saveProfile", "kind": "bogus"}, {"cmd": "deleteProfile", "kind": "bogus", "key": "k"},
])
def test_invalid_requests_are_rejected(core, cli, msg):
    with pytest.raises((ValueError, KeyError, TypeError)):
        core.handle(msg)
    assert cli.calls() == []                                    # and nothing reached the CLI


@pytest.mark.parametrize("msg", ["band", None, [1, 2], 5, ["cmd", "get"], 1.5, True])
def test_non_dict_message_rejected(core, cli, msg):
    with pytest.raises(ValueError, match="JSON object"):
        core.handle(msg)


# ---------------------------------------------------------------- CLI dispatch
@pytest.mark.parametrize("msg,argv", [
    ({"cmd": "band", "n": 3, "db": 4.5}, "band 3 4.5"),
    ({"cmd": "band", "n": 10, "db": -24}, "band 10 -24.0"),
    ({"cmd": "band", "n": "2", "db": "1"}, "band 2 1.0"),
    ({"cmd": "preamp", "db": -3.5}, "preamp -3.5"),
    ({"cmd": "freq", "n": 5, "hz": 600, "q": 2}, "freq 5 600.0 2.0"),
    ({"cmd": "freq", "n": 5, "hz": 600}, "freq 5 600.0 1.0"),
    ({"cmd": "preset", "name": "Rock"}, "preset Rock"),
    ({"cmd": "preset", "name": "R&B"}, "preset R&B"),
    ({"cmd": "save", "name": "My Curve"}, "save My Curve"),
])
def test_commands_call_the_cli(core, cli, msg, argv):
    core.handle(msg)
    assert cli.calls() == [argv]


def test_preset_name_with_symbols_is_not_mangled(core, cli, env):
    p = env.read("presets"); p["Rock & Roll!"] = p["Rock"]; env.write("presets", p)
    core.handle({"cmd": "preset", "name": "Rock & Roll!"})
    assert cli.calls() == ["preset Rock & Roll!"]


def test_shell_metacharacters_are_inert(core, cli, env):
    """Arguments go via argv (no shell), so injection attempts are just odd names."""
    core.handle({"cmd": "save", "name": "x; rm -rf / `id` $(id)"})
    assert cli.calls() == ["save x; rm -rf / `id` $(id)"]


def test_save_name_is_trimmed_and_capped(core, cli):
    core.handle({"cmd": "save", "name": "  " + "a" * 100 + "  "})
    assert cli.calls() == ["save " + "a" * 40]


def test_save_strips_control_characters(core, cli):
    core.handle({"cmd": "save", "name": "a\x00b\nc"})
    assert cli.calls() == ["save abc"]


def test_volume_sets_sink_volume(core, cli, env):
    core.handle({"cmd": "volume", "pct": 120})
    assert env.fake_state()["volume"] == 120
    assert ["pactl", "set-sink-volume", "site_eq", "120%"] in env.calls("pactl")


@pytest.mark.parametrize("pct", [0, 1, 100, 150])
def test_volume_range_edges(core, cli, env, pct):
    core.handle({"cmd": "volume", "pct": pct}); assert env.fake_state()["volume"] == pct


def test_get_returns_snapshot_without_side_effects(core, cli, env):
    r = core.handle({"cmd": "get"})
    assert "state" in r and cli.calls() == [] and not any(c[1] == "set-sink-volume" for c in env.calls("pactl"))


def test_every_command_returns_a_snapshot(core, cli):
    for msg in ({"cmd": "get"}, {"cmd": "band", "n": 1, "db": 1}, {"cmd": "preamp", "db": 0}, {"cmd": "volume", "pct": 100}):
        assert set(core.handle(msg)) >= {"state", "rules", "presets", "streams", "volume", "sink_ok", "profiles", "auto"}


# ---------------------------------------------------------------- auto genre setting
def test_autogenre_on_off(core, cli, env):
    core.handle({"cmd": "autoGenre", "on": True}); assert env.read("settings")["auto_genre"] is True
    core.handle({"cmd": "autoGenre", "on": False}); assert env.read("settings")["auto_genre"] is False


def test_autogenre_preserves_other_settings(core, cli, env):
    env.settings(ramp_seconds=2.5)
    core.handle({"cmd": "autoGenre", "on": True})
    assert env.read("settings") == {"ramp_seconds": 2.5, "auto_genre": True}


@pytest.mark.parametrize("val,expected", [(1, True), (0, False), ("", False), ("yes", True), (None, False)])
def test_autogenre_coerces_to_bool(core, cli, env, val, expected):
    core.handle({"cmd": "autoGenre", "on": val}); assert env.read("settings")["auto_genre"] is expected


def test_snapshot_reports_autogenre_from_settings(core, cli, env):
    env.settings(auto_genre=True)
    assert core.snapshot()["auto"]["enabled"] is True
    env.settings(auto_genre=False)
    assert core.snapshot()["auto"]["enabled"] is False


# ---------------------------------------------------------------- rules
def test_add_rule(core, cli, env):
    r = core.handle({"cmd": "addRule", "match": "Bandcamp"})
    assert {"name": "Bandcamp", "match": "Bandcamp", "regex": False} in r["rules"]
    assert any(x["match"] == "Bandcamp" for x in env.read("rules")["rules"])


def test_add_rule_with_name(core, cli, env):
    core.handle({"cmd": "addRule", "match": "bc", "name": "Bandcamp"})
    assert {"name": "Bandcamp", "match": "bc", "regex": False} in env.read("rules")["rules"]


def test_add_rule_dedupes(core, cli, env):
    core.handle({"cmd": "addRule", "match": "X"}); core.handle({"cmd": "addRule", "match": "X"})
    assert [x["match"] for x in env.read("rules")["rules"]].count("X") == 1


def test_add_rule_keeps_existing(core, cli, env):
    before = len(env.read("rules")["rules"]); core.handle({"cmd": "addRule", "match": "New"})
    assert len(env.read("rules")["rules"]) == before + 1


def test_add_rule_requires_match(core, cli):
    with pytest.raises(KeyError):
        core.handle({"cmd": "addRule"})


def test_remove_rule(core, cli, env):
    core.handle({"cmd": "addRule", "match": "Temp"}); core.handle({"cmd": "removeRule", "match": "Temp"})
    assert not any(x["match"] == "Temp" for x in env.read("rules")["rules"])


def test_remove_missing_rule_is_a_noop(core, cli, env):
    before = env.read("rules"); core.handle({"cmd": "removeRule", "match": "Never existed"})
    assert env.read("rules") == before


def test_rules_file_created_if_missing(core, cli, env):
    os.remove(os.path.join(env.cfg, "rules.json"))
    core.handle({"cmd": "addRule", "match": "Fresh"})
    assert env.read("rules")["rules"] == [{"name": "Fresh", "match": "Fresh", "regex": False}]


def test_rule_with_unicode_and_quotes(core, cli, env):
    core.handle({"cmd": "addRule", "match": 'Café "Live" 🎵'})
    assert env.read("rules")["rules"][-1]["match"] == 'Café "Live" 🎵'


# ---------------------------------------------------------------- profiles
def playing(env, **kw):
    a = {"track": "Song", "artist": "Artist A & Friend", "songKey": "artist a friend|song", "artistKey": "artist a"}
    a.update(kw); env.write("auto", a)


def test_save_song_profile_captures_current_eq(core, cli, env):
    playing(env); env.write("state", {"preamp_db": -3, "gains": [5] * 10, "freqs": [1] * 10, "q": [1] * 10})
    core.handle({"cmd": "saveProfile", "kind": "song"})
    assert env.read("profiles")["songs"]["artist a friend|song"] == {"label": "Artist A & Friend – Song", "preamp_db": -3, "gains": [5] * 10}


def test_save_artist_profile_uses_first_artist(core, cli, env):
    playing(env); env.write("state", {"preamp_db": 0, "gains": [1] * 10})
    core.handle({"cmd": "saveProfile", "kind": "artist"})
    assert env.read("profiles")["artists"]["artist a"]["label"] == "Artist A"


@pytest.mark.parametrize("artist,label", [("A, B", "A"), ("A & B", "A"), ("Solo", "Solo")])
def test_artist_label_variants(core, cli, env, artist, label):
    playing(env, artist=artist); env.write("state", {"preamp_db": 0, "gains": [0] * 10})
    core.handle({"cmd": "saveProfile", "kind": "artist"})
    assert list(env.read("profiles")["artists"].values())[0]["label"] == label


def test_save_profile_without_track_errors(core, cli, env):
    env.write("auto", {"track": None})
    with pytest.raises(Exception, match="Nothing is playing"):
        core.handle({"cmd": "saveProfile", "kind": "song"})
    assert not env.exists("profiles")


def test_save_profile_with_no_auto_file_errors(core, cli, env):
    with pytest.raises(Exception, match="Nothing is playing"):
        core.handle({"cmd": "saveProfile", "kind": "artist"})


def test_save_profile_overwrites_same_key(core, cli, env):
    playing(env)
    env.write("state", {"preamp_db": 0, "gains": [1] * 10}); core.handle({"cmd": "saveProfile", "kind": "song"})
    env.write("state", {"preamp_db": 0, "gains": [9] * 10}); core.handle({"cmd": "saveProfile", "kind": "song"})
    assert len(env.read("profiles")["songs"]) == 1 and list(env.read("profiles")["songs"].values())[0]["gains"] == [9] * 10


def test_save_profile_keeps_other_profiles(core, cli, env):
    env.write("profiles", {"songs": {"x|y": {"label": "old", "preamp_db": 0, "gains": [0] * 10}}, "artists": {}})
    playing(env); env.write("state", {"preamp_db": 0, "gains": [0] * 10})
    core.handle({"cmd": "saveProfile", "kind": "artist"})
    assert "x|y" in env.read("profiles")["songs"] and "artist a" in env.read("profiles")["artists"]


def test_delete_profile(core, cli, env):
    env.write("profiles", {"songs": {"a|b": {"label": "L", "preamp_db": 0, "gains": [0] * 10}}, "artists": {"a": {"label": "A", "preamp_db": 0, "gains": [0] * 10}}})
    core.handle({"cmd": "deleteProfile", "kind": "song", "key": "a|b"})
    assert env.read("profiles") == {"songs": {}, "artists": {"a": {"label": "A", "preamp_db": 0, "gains": [0] * 10}}}


def test_delete_missing_profile_is_a_noop(core, cli, env):
    core.handle({"cmd": "deleteProfile", "kind": "artist", "key": "ghost"})
    assert env.read("profiles") == {"songs": {}, "artists": {}}


# ---------------------------------------------------------------- snapshot
def test_snapshot_defaults(core, cli, env):
    s = core.snapshot()
    assert s["state"]["gains"] == [0] * 10 and s["profiles"] == [] and s["streams"] == [] and s["sink_ok"] is True
    assert s["volume"] == 100 and s["auto"]["enabled"] is False


def test_snapshot_lists_presets_in_file_order(core, cli, env):
    assert core.snapshot()["presets"] == list(env.read("presets"))


def test_snapshot_parses_stream_listing(core, cli, env):
    cli.set_list("EQ   5579 Zen | \u200eFunni car game - Apple Music\n     13657 paplay | Unrelated Tab\n")
    s = core.snapshot()["streams"]
    assert s[0] == {"routed": True, "id": 5579, "app": "Zen", "name": "Funni car game - Apple Music"}
    assert s[1] == {"routed": False, "id": 13657, "app": "paplay", "name": "Unrelated Tab"}


def test_snapshot_handles_pipes_in_titles(core, cli, env):
    cli.set_list("EQ   1 Zen | Artist | Song | Album\n")
    assert core.snapshot()["streams"][0]["name"] == "Artist | Song | Album"


def test_snapshot_ignores_garbage_lines(core, cli, env):
    cli.set_list("garbage\n\nEQ   notanumber Zen | x\n")
    assert core.snapshot()["streams"] == []


def test_snapshot_reports_sink_missing(core, cli, env):
    env.fake(sinks=[{"index": 10, "name": "alsa_default"}])
    assert core.snapshot()["sink_ok"] is False


def test_snapshot_volume_unavailable(core, cli, env):
    env.fake(fail={"pactl": True})
    assert core.snapshot()["volume"] is None


@pytest.mark.parametrize("pct", [0, 37, 100, 150])
def test_snapshot_volume_values(core, cli, env, pct):
    env.fake(volume=pct); assert core.snapshot()["volume"] == pct


def test_snapshot_profile_active_flags(core, cli, env):
    env.write("profiles", {"songs": {"a|s": {"label": "S", "preamp_db": 0, "gains": [0] * 10}},
                           "artists": {"a": {"label": "A", "preamp_db": 0, "gains": [0] * 10}, "z": {"label": "Z", "preamp_db": 0, "gains": [0] * 10}}})
    env.write("auto", {"track": "s", "artist": "a", "songKey": "a|s", "artistKey": "a", "applied": {"kind": "song", "label": "S"}})
    flags = {(p["kind"], p["key"]): p["active"] for p in core.snapshot()["profiles"]}
    assert flags == {("song", "a|s"): True, ("artist", "a"): False, ("artist", "z"): False}


def test_snapshot_no_active_profile_when_genre_applied(core, cli, env):
    env.write("profiles", {"songs": {}, "artists": {"a": {"label": "A", "preamp_db": 0, "gains": [0] * 10}}})
    env.write("auto", {"artistKey": "a", "applied": {"kind": "genre", "label": "Rock"}})
    assert core.snapshot()["profiles"][0]["active"] is False


def test_snapshot_profile_label_falls_back_to_key(core, cli, env):
    env.write("profiles", {"songs": {}, "artists": {"k": {"preamp_db": 0, "gains": [0] * 10}}})
    assert core.snapshot()["profiles"][0]["label"] == "k"


def test_snapshot_is_json_serialisable(core, cli, env):
    json.dumps(core.snapshot())


def test_snapshot_survives_corrupt_files(core, cli, env):
    for n in ("state", "auto", "profiles", "settings"):
        open(os.path.join(env.cfg, f"{n}.json"), "w").write("{{")
    s = core.snapshot()
    assert s["state"]["gains"] == [0] * 10 and s["profiles"] == [] and s["auto"]["enabled"] is False


def test_snapshot_works_with_no_config_files(core, cli, env):
    for n in os.listdir(env.cfg): os.remove(os.path.join(env.cfg, n))
    s = core.snapshot()
    assert s["presets"] == [] and s["rules"] == []


def test_jload_default(core, env):
    assert core.jload("missing", {"x": 1}) == {"x": 1}


def test_track_times_toggle_persists(core, env):
    core.handle({"cmd": "trackTimes", "on": True})
    assert env.read("settings")["track_times"] is True
    core.handle({"cmd": "trackTimes", "on": False})
    assert env.read("settings")["track_times"] is False
