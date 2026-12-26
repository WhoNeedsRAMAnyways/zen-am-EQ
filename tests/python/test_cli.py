"""The `site-eq` command line, run as a real subprocess against the fake PipeWire tools."""
import json, os, sys
import pytest
from conftest import sink_input, player

FLAT = {"preamp_db": 0.0, "gains": [0.0] * 10}


def last_push(env):
    return env.pushes()[-1]


def state(env): return env.read("state")


# ---------------------------------------------------------------- usage
@pytest.mark.parametrize("args", [[], ["nonsense"], ["help"], ["--help"], ["bogus", "args"]])
def test_usage_printed(env, args):
    r = env.run_cli(*args)
    assert r.returncode == 0 and "site-eq daemon" in r.stdout and "site-eq preset" in r.stdout


# ---------------------------------------------------------------- band
def test_band_sets_one_band(env):
    r = env.run_cli("band", "3", "4.5")
    assert r.returncode == 0
    assert state(env)["gains"][2] == 4.5 and sum(state(env)["gains"]) == 4.5
    assert last_push(env)["eqL3:Gain"] == 4.5 and last_push(env)["eqR3:Gain"] == 4.5


@pytest.mark.parametrize("n", [1, 5, 10])
def test_band_edges(env, n):
    assert env.run_cli("band", str(n), "-3").returncode == 0
    assert state(env)["gains"][n - 1] == -3


def test_band_accepts_plus_sign(env):
    env.run_cli("band", "2", "+6")
    assert state(env)["gains"][1] == 6


def test_bands_accumulate(env):
    env.run_cli("band", "1", "2"); env.run_cli("band", "2", "3"); env.run_cli("band", "1", "5")
    assert state(env)["gains"][:2] == [5, 3]


@pytest.mark.parametrize("args,msg", [
    (["band"], "band must be"), (["band", "0", "1"], "band must be"), (["band", "11", "1"], "band must be"),
    (["band", "-1", "1"], "band must be"), (["band", "x", "1"], "band must be"), (["band", "1.5", "1"], "band must be"),
    (["band", "1"], "gain must be a number"), (["band", "1", "loud"], "gain must be a number"),
])
def test_band_rejects_bad_input_cleanly(env, args, msg):
    r = env.run_cli(*args)
    assert r.returncode != 0 and msg in r.stderr and "Traceback" not in r.stderr
    assert not env.exists("state")


# ---------------------------------------------------------------- freq
def test_freq_retunes_band(env):
    env.run_cli("freq", "5", "600")
    s = state(env)
    assert s["freqs"][4] == 600 and s["q"][4] == 1.0 and last_push(env)["eqL5:Freq"] == 600


def test_freq_with_q(env):
    env.run_cli("freq", "5", "600", "2.5")
    assert state(env)["q"][4] == 2.5 and last_push(env)["eqR5:Q"] == 2.5


def test_freq_keeps_existing_q_when_omitted(env):
    env.run_cli("freq", "5", "600", "3"); env.run_cli("freq", "5", "700")
    assert state(env)["q"][4] == 3


@pytest.mark.parametrize("args", [["freq", "0", "100"], ["freq", "11", "100"], ["freq", "1"], ["freq", "1", "x"], ["freq", "1", "100", "q"]])
def test_freq_rejects_bad_input(env, args):
    r = env.run_cli(*args)
    assert r.returncode != 0 and "Traceback" not in r.stderr


# ---------------------------------------------------------------- preamp
@pytest.mark.parametrize("db", ["-3", "0", "2.5", "-12"])
def test_preamp(env, db):
    env.run_cli("preamp", db)
    assert state(env)["preamp_db"] == float(db)
    assert last_push(env)["preL:Mult"] == pytest.approx(10 ** (float(db) / 20), abs=1e-4)


@pytest.mark.parametrize("args", [["preamp"], ["preamp", "loud"]])
def test_preamp_rejects_bad_input(env, args):
    r = env.run_cli(*args)
    assert r.returncode != 0 and "Traceback" not in r.stderr


# ---------------------------------------------------------------- preset / save
def test_preset_applies_final_values(env):
    r = env.run_cli("preset", "Rock")
    assert r.returncode == 0
    want = env.read("presets")["Rock"]
    assert state(env)["preamp_db"] == pytest.approx(want["preamp_db"]) and state(env)["gains"] == pytest.approx(want["gains"])


def test_preset_with_ampersand(env):
    assert env.run_cli("preset", "R&B").returncode == 0
    assert state(env)["gains"] == pytest.approx(env.read("presets")["R&B"]["gains"])


def test_preset_flat_resets(env):
    env.run_cli("band", "4", "9"); env.run_cli("preset", "flat")
    assert state(env)["gains"] == [0] * 10


def test_preset_unknown_lists_available(env):
    r = env.run_cli("preset", "Nope")
    assert r.returncode != 0 and "no such preset" in r.stderr and "Rock" in r.stderr and "Traceback" not in r.stderr


def test_preset_requires_name(env):
    r = env.run_cli("preset")
    assert r.returncode != 0 and "usage" in r.stderr


def test_preset_ramps_through_intermediate_values(env):
    env.settings(ramp_seconds=0.3)
    env.run_cli("preset", "Metal")
    assert len(env.pushes()) >= 4
    gains = [p["eqL1:Gain"] for p in env.pushes()]
    assert gains == sorted(gains) and gains[-1] == pytest.approx(env.read("presets")["Metal"]["gains"][0])


def test_save_stores_current_eq_as_preset(env):
    env.run_cli("band", "1", "7"); env.run_cli("preamp", "-2"); env.run_cli("save", "My Curve")
    p = env.read("presets")["My Curve"]
    assert p["preamp_db"] == -2 and p["gains"][0] == 7 and len(p["gains"]) == 10


def test_save_keeps_other_presets(env):
    before = set(env.read("presets")); env.run_cli("save", "New")
    assert set(env.read("presets")) == before | {"New"}


def test_save_overwrites_same_name(env):
    env.run_cli("band", "1", "1"); env.run_cli("save", "X"); env.run_cli("band", "1", "9"); env.run_cli("save", "X")
    assert env.read("presets")["X"]["gains"][0] == 9


@pytest.mark.parametrize("args", [["save"], ["save", ""], ["save", "   "]])
def test_save_requires_a_name(env, args):
    r = env.run_cli(*args)
    assert r.returncode != 0 and "usage" in r.stderr


def test_saved_preset_can_be_applied(env):
    env.run_cli("band", "6", "5"); env.run_cli("save", "Mine"); env.run_cli("preset", "flat"); env.run_cli("preset", "Mine")
    assert state(env)["gains"][5] == 5


# ---------------------------------------------------------------- status / list
def test_status_prints_state_json(env):
    env.run_cli("band", "1", "2")
    out = json.loads(env.run_cli("status").stdout)
    assert out["gains"][0] == 2 and set(out) >= {"preamp_db", "gains", "freqs", "q"}


def test_status_defaults_when_never_used(env):
    out = json.loads(env.run_cli("status").stdout)
    assert out["gains"] == [0] * 10 and out["preamp_db"] == 0


def test_list_marks_routed_streams(env):
    env.set_inputs(sink_input(1, "Apple Music", sink=20), sink_input(2, "Other", sink=10))
    lines = env.run_cli("list").stdout.splitlines()
    assert lines[0].startswith("EQ") and "Apple Music" in lines[0]
    assert not lines[1].startswith("EQ") and "Other" in lines[1]


def test_list_empty(env):
    assert env.run_cli("list").stdout == ""


# ---------------------------------------------------------------- when the sink is down
def test_commands_fail_cleanly_without_sink(env):
    env.fake(sink_present=False)
    r = env.run_cli("band", "1", "1")
    assert r.returncode != 0 and "sink not found" in r.stderr and "Traceback" not in r.stderr


# ---------------------------------------------------------------- daemon loop (in-process, one iteration)
def test_daemon_loop_routes_and_applies(se, env, monkeypatch):
    env.set_inputs(sink_input(1, "Apple Music"))
    json.dump({"preamp_db": -2.0, "gains": [1.0] * 10, "freqs": [1] * 10, "q": [1.0] * 10}, open(se.STATE, "w"))
    class Stop(Exception): pass
    monkeypatch.setattr(se.time, "sleep", lambda s: (_ for _ in ()).throw(Stop()))
    monkeypatch.setattr(sys, "argv", ["site-eq", "daemon"])
    with pytest.raises(Stop):
        se.main()
    assert env.pushes()[0]["preL:Mult"] == pytest.approx(10 ** (-2 / 20), abs=1e-4)   # saved EQ re-applied on startup
    assert env.fake_state()["sink_inputs"][0]["sink"] == 20                          # and the first routing pass ran


def test_daemon_loop_survives_errors(se, env, monkeypatch, capsys):
    env.fake(fail={"pactl": True})
    calls = []
    def boom_then_stop(s):
        calls.append(1)
        if len(calls) >= 3: raise KeyboardInterrupt
    monkeypatch.setattr(se.time, "sleep", boom_then_stop)
    monkeypatch.setattr(sys, "argv", ["site-eq", "daemon"])
    with pytest.raises(KeyboardInterrupt):
        se.main()
    assert len(calls) == 3                                   # kept looping despite pactl failing every pass
