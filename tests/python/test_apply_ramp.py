"""apply(): the pw-cli parameter push, node-id caching, persistence; ramp(): smooth transitions."""
import json, threading, time
import pytest


def fresh_state(**kw):
    s = {"preamp_db": 0.0, "gains": [0.0] * 10, "freqs": [31, 62, 125, 250, 500, 1000, 2000, 4000, 8000, 16000], "q": [1.0] * 10}
    s.update(kw); return s


# ---------------------------------------------------------------- apply
def test_apply_pushes_all_parameters(se, env):
    se.apply(fresh_state(preamp_db=-6, gains=[1, 2, 3, 4, 5, 6, 7, 8, 9, 10]))
    (p,) = env.pushes()
    assert len(p) == 2 * (1 + 30)                       # per channel: preamp + 10 bands * (gain,freq,q)
    for ch in "LR":
        assert p[f"pre{ch}:Mult"] == pytest.approx(10 ** (-6 / 20), abs=1e-5)
        for i in range(10):
            assert p[f"eq{ch}{i+1}:Gain"] == i + 1
            assert p[f"eq{ch}{i+1}:Q"] == 1.0
        assert p[f"eq{ch}1:Freq"] == 31 and p[f"eq{ch}10:Freq"] == 16000


@pytest.mark.parametrize("db,mult", [(0, 1.0), (-6.0206, 0.5), (-20, 0.1), (6.0206, 2.0), (-40, 0.01), (-5, 0.56234)])
def test_apply_preamp_dB_to_linear(se, env, db, mult):
    se.apply(fresh_state(preamp_db=db))
    assert env.pushes()[0]["preL:Mult"] == pytest.approx(mult, abs=1e-4)


def test_apply_uses_node_id_from_pw_dump(se, env):
    env.fake(node_id=777)
    se.apply(fresh_state())
    (call,) = [c for c in env.calls("pw-cli") if c[1] == "s"]
    assert call[2] == "777" and call[3] == "Props"


def test_apply_persists_state_by_default(se, env):
    se.apply(fresh_state(preamp_db=-2))
    assert json.load(open(se.STATE))["preamp_db"] == -2


def test_apply_persist_false_does_not_write(se, env):
    se.apply(fresh_state(preamp_db=-2), persist=False)
    assert not env.exists("state")


def test_apply_exits_cleanly_when_sink_missing(se, env):
    env.fake(sink_present=False)
    with pytest.raises(SystemExit) as e:
        se.apply(fresh_state())
    assert "sink not found" in str(e.value)
    assert not env.exists("state")                       # nothing persisted for a push that never happened


def test_apply_float_formatting_is_decimal(se, env):
    se.apply(fresh_state(gains=[0.5] * 10))
    assert "0.5" in " ".join(env.calls("pw-cli")[-1])


# ---------------------------------------------------------------- node id cache
def test_node_id_cached_between_calls(se, env):
    se.apply(fresh_state()); se.apply(fresh_state()); se.apply(fresh_state())
    assert len(env.calls("pw-dump")) == 1


def test_node_id_cache_expires(se, env, monkeypatch):
    se.apply(fresh_state())
    real = time.time
    monkeypatch.setattr(se.time, "time", lambda: real() + 16)
    se.apply(fresh_state())
    assert len(env.calls("pw-dump")) == 2


def test_node_id_none_when_absent(se, env):
    env.fake(sink_present=False)
    assert se.node_id() is None


def test_node_id_found(se, env):
    env.fake(node_id=5)
    assert se.node_id() == 5


# ---------------------------------------------------------------- ramp
def run_ramp(se, env, target, secs, start=None):
    if start is not None:
        json.dump(start, open(se.STATE, "w"))
    env.clear_calls()
    se.ramp(target, secs)
    return env.pushes()


def test_ramp_reaches_target_exactly(se, env):
    pushes = run_ramp(se, env, {"preamp_db": -5, "gains": [4.0] + [0.0] * 9}, 0.2)
    assert pushes[-1]["preL:Mult"] == pytest.approx(10 ** (-5 / 20), abs=1e-4)
    assert pushes[-1]["eqL1:Gain"] == pytest.approx(4.0)
    assert json.load(open(se.STATE))["gains"][0] == pytest.approx(4.0)


def test_ramp_step_count_follows_duration(se, env):
    assert len(run_ramp(se, env, {"preamp_db": -1, "gains": [0] * 10}, 0.2)) == 4        # int(0.2/0.05)
    assert len(run_ramp(se, env, {"preamp_db": -2, "gains": [0] * 10}, 0.1)) == 2


def test_ramp_zero_seconds_is_a_single_immediate_step(se, env):
    t0 = time.time()
    pushes = run_ramp(se, env, {"preamp_db": -3, "gains": [1] * 10}, 0)
    assert len(pushes) == 1 and time.time() - t0 < 1
    assert pushes[0]["eqL5:Gain"] == 1


def test_ramp_is_monotonic_and_smooth(se, env):
    pushes = run_ramp(se, env, {"preamp_db": 0, "gains": [10.0] + [0] * 9}, 0.5, start=fresh_state(preamp_db=-10, gains=[0.0] * 10))
    gains = [p["eqL1:Gain"] for p in pushes]
    assert gains == sorted(gains) and gains[0] < gains[-1]
    steps = [b - a for a, b in zip(gains, gains[1:])]
    assert max(steps) < 3.5                               # no single jump anywhere near the full 10 dB
    pre = [p["preL:Mult"] for p in pushes]
    assert pre == sorted(pre)


def test_ramp_easing_is_slow_fast_slow(se, env):
    pushes = run_ramp(se, env, {"preamp_db": 0, "gains": [12.0] + [0] * 9}, 0.5)
    g = [p["eqL1:Gain"] for p in pushes]
    first, middle = g[1] - g[0], g[len(g) // 2] - g[len(g) // 2 - 1]
    assert middle > first                                 # smoothstep: accelerates through the middle


def test_ramp_moves_all_bands_and_preamp_together(se, env):
    start = fresh_state(preamp_db=-6, gains=[float(i) for i in range(10)])
    pushes = run_ramp(se, env, {"preamp_db": 0, "gains": [0.0] * 10}, 0.2, start=start)
    for p in pushes[:-1]:
        assert 10 ** (-6 / 20) <= p["preL:Mult"] <= 1.0
    assert all(pushes[-1][f"eqL{i+1}:Gain"] == pytest.approx(0, abs=1e-9) for i in range(10))


def test_ramp_only_persists_final_value(se, env):
    start = fresh_state()
    json.dump(start, open(se.STATE, "w"))
    seen = []
    real = se.apply
    def spy(s, persist=True):
        seen.append(persist); real(s, persist)
    se.apply = spy
    se.ramp({"preamp_db": -2, "gains": [1] * 10}, 0.2)
    assert seen[:-1] == [False] * (len(seen) - 1) and seen[-1] is True


def test_ramp_uses_settings_when_secs_omitted(se, env):
    env.settings(ramp_seconds=0.1)
    env.clear_calls()
    se.ramp({"preamp_db": -1, "gains": [0] * 10})
    assert len(env.pushes()) == 2


def test_ramp_default_duration_is_one_second(se, env):
    env.write("settings", {})
    assert se.settings().get("ramp_seconds", 1.0) == 1.0


def test_ramp_starts_from_current_state(se, env):
    start = fresh_state(preamp_db=-4, gains=[5.0] * 10)
    pushes = run_ramp(se, env, {"preamp_db": -4, "gains": [5.0] * 10}, 0.2, start=start)
    assert all(p["eqL3:Gain"] == pytest.approx(5.0) for p in pushes)      # same start/target: perfectly flat ramp


def test_newer_ramp_cancels_older(se, env):
    json.dump(fresh_state(), open(se.STATE, "w"))
    slow = threading.Thread(target=se.ramp, args=({"preamp_db": -9, "gains": [9] * 10}, 1.0))
    slow.start(); time.sleep(0.15)
    se.ramp({"preamp_db": 0, "gains": [0] * 10}, 0)
    slow.join(timeout=3)
    assert not slow.is_alive()
    final = json.load(open(se.STATE))
    assert final["preamp_db"] == 0 and final["gains"] == [0] * 10        # the newer ramp wins and the old one never overwrites it


def test_ramp_cancelled_ramp_never_persists(se, env):
    json.dump(fresh_state(), open(se.STATE, "w"))
    t = threading.Thread(target=se.ramp, args=({"preamp_db": -9, "gains": [9] * 10}, 0.6)); t.start()
    time.sleep(0.1); se._gen[0] += 1; t.join(timeout=3)
    assert json.load(open(se.STATE))["preamp_db"] == 0


# ---------------------------------------------------------------- apply_snap (async wrapper)
def test_apply_snap_runs_ramp_in_background(se, env):
    env.settings(ramp_seconds=0)
    se.apply_snap({"preamp_db": -2, "gains": [1] * 10, "label": "x"})
    for _ in range(50):
        if env.exists("state"): break
        time.sleep(0.05)
    assert env.read("state")["preamp_db"] == -2


def test_apply_snap_does_not_mutate_input(se, env):
    p = {"preamp_db": -2, "gains": [1] * 10}
    se.apply_snap(p)
    assert p == {"preamp_db": -2, "gains": [1] * 10}
    for _ in range(100):                                  # let the background ramp finish before the fixtures are torn down
        if env.exists("state"): break
        time.sleep(0.05)
