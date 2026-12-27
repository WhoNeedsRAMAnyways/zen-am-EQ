"""The miniplayer popout: the parts that don't need a display (formatting, timing, theme, toggle, files)."""
import importlib.machinery
import json
import importlib.util
import os
import re
import stat
import subprocess
import sys
import pytest
from conftest import REPO, player

PATH = os.path.join(REPO, "extensions", "waybar", "bin", "site-eq-popup")


@pytest.fixture
def popup(env):
    sys.modules.pop("site_eq_core", None)
    l = importlib.machinery.SourceFileLoader(f"popup_{id(env)}", PATH)
    m = importlib.util.module_from_spec(importlib.util.spec_from_loader(l.name, l)); l.exec_module(m)
    yield m
    sys.modules.pop("site_eq_core", None)


@pytest.mark.parametrize("s,out", [(0, "0:00"), (9, "0:09"), (59.9, "0:59"), (60, "1:00"), (97, "1:37"), (3600, "60:00"), (-5, "0:00")])
def test_fmt_time(popup, s, out):
    assert popup.fmt_time(s) == out


def test_timing_reads_position_and_length(popup, env):
    env.set_players(f=player("A", "B", position=97.5, length=206))
    assert popup.timing("f") == (97.5, 206.0)


def test_timing_unknown_player_is_zero(popup, env):
    env.set_players()
    assert popup.timing("ghost") == (0.0, 0.0)


def test_timing_garbage_is_zero(popup, env, monkeypatch):
    monkeypatch.setattr(popup.wb, "sh", lambda *a: "n/a")
    assert popup.timing("f") == (0.0, 0.0)


def test_theme_css_uses_hyde_colors_when_present(popup, tmp_path, monkeypatch):
    home = tmp_path / "home"; (home / ".config/waybar").mkdir(parents=True)
    (home / ".config/waybar/theme.css").write_text("@define-color main-fg #ABCDEF;\n@define-color main-bg #123456;\n")
    monkeypatch.setenv("HOME", str(home))
    css = popup.theme_css()
    assert "#ABCDEF" in css and "#123456" in css
    assert css.count("@define-color main-fg") == 1            # not redefined by the fallback
    assert "@define-color wb-act-bg" in css                   # missing ones get a fallback


def test_theme_css_falls_back_without_hyde(popup, tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "nothing"))
    css = popup.theme_css()
    for name in ("main-fg", "main-bg", "wb-act-bg"):
        assert f"@define-color {name} " in css
    assert ".card" in css and ".title" in css


def test_css_only_references_defined_colors(popup, tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "x"))
    css = popup.theme_css()
    defined = set(re.findall(r"@define-color\s+([\w-]+)", css))
    used = set(re.findall(r"(?<!define-color )(?<![\w-])@([a-z][\w-]*)", css)) - {"define-color"}
    assert used <= defined, used - defined


def test_script_is_executable_and_documents_usage():
    src = open(PATH).read()
    assert os.stat(PATH).st_mode & stat.S_IXUSR and src.startswith("#!/usr/bin/env python3") and "--demo" in src


def test_toggle_signals_a_running_instance(env, tmp_path):
    """A live pid in the pidfile means a second launch closes the first instead of opening another."""
    run = tmp_path / "run"; run.mkdir()
    victim = subprocess.Popen(["sleep", "30"])
    try:
        (run / "site-eq-popup.pid").write_text(str(victim.pid))
        e = env.env(); e["XDG_RUNTIME_DIR"] = str(run)
        r = subprocess.run([sys.executable, PATH], env=e, capture_output=True, text=True, timeout=20)
        assert r.returncode == 0 and victim.wait(timeout=5) == -15       # SIGTERM
    finally:
        if victim.poll() is None: victim.kill()


def test_popup_does_not_close_on_focus_loss():
    """Regression: with focus-follows-mouse, moving the pointer off the popup used to close it."""
    src = open(PATH).read()
    assert "focus-out-event" not in src and "KEY_Escape" in src


def _gtk_python():
    import shutil
    for py in (shutil.which("python3"), "/usr/bin/python3"):
        if py and subprocess.run([py, "-c", "import gi; gi.require_version('Gtk','3.0'); gi.require_version('GtkLayerShell','0.1')"],
                                 capture_output=True).returncode == 0: return py


@pytest.mark.skipif(not os.environ.get("WAYLAND_DISPLAY") or not _gtk_python(), reason="needs a Wayland session with GTK3 + gtk-layer-shell")
def test_demo_window_opens_and_renders(env, tmp_path):
    e = os.environ.copy(); e["SITE_EQ_DEMO_OUT"] = str(tmp_path / "shot.png")
    r = subprocess.run([_gtk_python(), PATH, "--demo"], env=e, capture_output=True, text=True, timeout=30)
    assert "Traceback" not in r.stderr and (tmp_path / "shot.png").stat().st_size > 5000


# ---------- song_times: our own clock, or the browser's position only while it is really moving ----------
T = {"title": "Song", "id": "A|Song"}


def C(**kw): return {"id": "A|Song", "elapsed": 10.0, "since": None, "mpris0": 655.0, **kw}


def test_uses_the_daemon_clock_when_the_browser_position_is_stuck(popup):
    el, dur, t0 = popup.song_times({}, C(since=1000.0), T, 0.000005, False, now=1019.0)
    assert el == 29.0 and dur == 0.0 and t0 == 655.0                   # 10s banked + 19s running


def test_clock_frozen_while_paused(popup):
    assert popup.song_times({}, C(elapsed=42.0, since=None), T, 0.0, False, now=9999.0)[0] == 42.0


def test_prefers_a_moving_browser_position_relative_to_song_start(popup):
    el, _, t0 = popup.song_times({}, C(), T, 990.0, True, now=0)
    assert (el, t0) == (335.0, 655.0)                                  # follows seeks too


def test_moving_but_tiny_position_is_not_trusted(popup):
    assert popup.song_times({}, C(elapsed=7.0), T, 0.5, True, now=0)[0] == 7.0


def test_unknown_when_the_song_start_was_never_seen(popup):
    assert popup.song_times({}, {}, T, 5.0, True) == (None, 0.0, None)
    assert popup.song_times({}, C(id="Other|Song"), T, 5.0, True)[0] is None


def test_duration_only_from_the_lookup_for_this_song(popup):
    a = {"songKey": "a|song", "track": "Song", "duration": 144.0}
    assert popup.song_times(a, C(), T, 0.0, False, now=0)[1] == 144.0
    assert popup.song_times({**a, "track": "Old"}, C(), T, 0.0, False, now=0)[1] == 0.0


def test_clock_restart_in_the_browser_uses_its_raw_position(popup):
    assert popup.song_times({}, C(mpris0=655.0), T, 12.0, True, now=0)[0] == 12.0


def test_popup_ignores_mpris_length(popup):
    assert "raw, _ = timing" in open(PATH).read()


# ---------- seeking support ----------
def test_write_clock_after_seek_sets_elapsed_and_running_state(popup, env):
    env.write("clock", {"id": "A|S", "elapsed": 5.0, "since": None, "mpris0": 0.0})
    popup.write_clock(env.cfg, 60.0, True, now=500.0)
    assert env.read("clock") == {"id": "A|S", "elapsed": 60.0, "since": 500.0, "mpris0": 0.0}
    popup.write_clock(env.cfg, 61.0, False)
    assert env.read("clock")["since"] is None and env.read("clock")["elapsed"] == 61.0


def test_write_clock_without_a_clock_file_is_a_noop(popup, env):
    popup.write_clock(env.cfg, 10.0, True)
    assert not env.exists("clock")


def test_seek_maps_onto_song_relative_browser_position_when_stuck(popup):
    _, _, origin = popup.song_times({}, {"id": "A|Song", "elapsed": 1.0, "since": None, "mpris0": 6e-06}, {"title": "Song", "id": "A|Song"}, 0.00001, False, now=0)
    assert origin == 0.0                                          # absolute position x means x seconds into the song


def test_popup_has_ten_second_buttons_and_an_end_time_button():
    src = open(PATH).read()
    assert 'skip_btn(-10' in src and 'skip_btn(10' in src and 'skip(d)' in src and 'Gtk.Button(label="-0:00")' in src


def test_clock_starts_at_the_first_reading(popup):
    c = popup.SongClock(); c.sync(97.0, 206.0, True, now=100.0)
    assert c.est(100.0) == 97.0 and c.length == 206.0 and c.playing


def test_clock_ticks_on_its_own_between_polls(popup):
    c = popup.SongClock(); c.sync(10.0, 200.0, True, now=0.0)
    assert c.est(2.5) == 12.5
    c2 = popup.SongClock(); c2.sync(10.0, 200.0, True, now=0.0); c2.sync(10.9, 200.0, True, now=1.0)
    assert c2.est(1.0) == 11.0                                   # a sub-1.3s disagreement keeps our smoother clock


def test_clock_resyncs_after_a_real_jump(popup):
    c = popup.SongClock(); c.sync(10.0, 200.0, True, now=0.0)
    c.sync(120.0, 200.0, True, now=1.0)                          # the user seeked in the page
    assert c.est(1.0) == 120.0 and c.est(3.0) == 122.0


def test_clock_freezes_exactly_where_it_is_on_pause(popup):
    c = popup.SongClock(); c.sync(10.0, 200.0, True, now=0.0)
    c.sync(0.0, 200.0, False, now=5.0)                           # stale reading must not drag us back
    assert c.est(5.0) == 15.0 and c.est(500.0) == 15.0 and not c.playing


def test_clock_continues_from_the_frozen_spot_on_resume(popup):
    c = popup.SongClock(); c.sync(10.0, 200.0, True, now=0.0); c.sync(0.0, 200.0, False, now=5.0)
    c.sync(0.0, 200.0, True, now=60.0)
    assert c.est(60.0) == 15.0 and c.est(70.0) == 25.0


def test_new_length_forces_a_resync(popup):
    c = popup.SongClock(); c.sync(10.0, 0.0, True, now=0.0)
    c.sync(10.5, 144.0, True, now=0.5)                           # the length arrived
    assert c.length == 144.0 and abs(c.est(0.5) - 10.5) < 1e-9


def test_shown_never_exceeds_the_song_length(popup):
    c = popup.SongClock(); c.sync(100.0, 120.0, True, now=0.0)
    assert c.shown(500.0) == 120.0
    assert popup.SongClock().shown(0.0) == 0.0


def test_seek_returns_target_and_relative_offset(popup):
    c = popup.SongClock(); c.sync(40.0, 200.0, True, now=0.0)
    x, delta = c.seek(100.0, now=10.0)                           # we were at 50
    assert (x, delta) == (100.0, 50.0) and c.est(10.0) == 100.0 and c.est(12.0) == 102.0
    x, delta = c.seek(20.0, now=12.0)
    assert x == 20.0 and delta == -82.0


def test_seek_is_clamped_inside_the_song(popup):
    c = popup.SongClock(); c.sync(10.0, 200.0, True, now=0.0)
    assert c.seek(-50.0, now=0.0)[0] == 0.0
    assert c.seek(9999.0, now=0.0)[0] == 199.5


def test_seek_without_a_known_length_only_clamps_at_zero(popup):
    c = popup.SongClock(); c.sync(10.0, 0.0, True, now=0.0)
    assert c.seek(5000.0, now=0.0)[0] == 5000.0 and c.seek(-1.0, now=0.0)[0] == 0.0


def test_skip_moves_ten_seconds_either_way(popup):
    c = popup.SongClock(); c.sync(100.0, 300.0, True, now=0.0)
    assert c.skip(10, now=0.0) == (110.0, 10.0)
    assert c.skip(-10, now=0.0) == (100.0, -10.0)


def test_skip_near_the_edges_reports_the_real_offset(popup):
    c = popup.SongClock(); c.sync(4.0, 300.0, True, now=0.0)
    assert c.skip(-10, now=0.0) == (0.0, -4.0)                   # can only go back 4s: don't tell the player 10
    c.sync(295.0, 300.0, True, now=1.0)
    x, delta = c.skip(10, now=1.0)
    assert x == 299.5 and abs(delta - 4.5) < 1e-9


def test_skip_while_paused_stays_put_but_moves_the_position(popup):
    c = popup.SongClock(); c.sync(50.0, 300.0, False, now=0.0)
    c.skip(10, now=5.0)
    assert c.est(100.0) == 60.0


# ---------- the real window, headless (virtual X display) ----------
def _xvfb_python():
    import shutil
    if not shutil.which("xvfb-run"): return None
    return _gtk_python()


def smoke(env_extra=None):
    e = {k: v for k, v in os.environ.items() if k not in ("WAYLAND_DISPLAY",)}
    e.update({"SITE_EQ_SMOKE": "1", **(env_extra or {})})
    r = subprocess.run(["xvfb-run", "-a", _xvfb_python(), PATH, "--demo"], env=e, capture_output=True, text=True, timeout=60)
    lines = [l for l in r.stdout.splitlines() if l.startswith("{")]
    assert lines, r.stderr[-600:]
    return json.loads(lines[-1])


gui = pytest.mark.skipif(not _xvfb_python(), reason="needs xvfb-run and PyGObject with GTK3 + gtk-layer-shell")


@gui
def test_window_shows_the_song_and_all_seven_controls():
    r = smoke()
    assert r["title"] == "Midnight Drive" and r["artist"] == "Neon Harbor" and r["buttons"] == 7
    assert r["elapsed"] == "1:37" and r["remain"] == "-1:48" and r["bar"] is True and r["hint"] is False


@gui
def test_window_ten_second_buttons_move_the_clock():
    r = smoke()
    assert r["after_skip"] == "1:47" and r["after_back"] == "1:37"


@gui
def test_window_seek_jumps_and_updates_the_end_time():
    r = smoke()
    assert r["after_seek"] == "1:43" and r["remain_after_seek"] == "-1:42"      # midpoint of the 3:26 demo song


@gui
def test_window_without_a_length_offers_the_lookup_and_disables_the_bar():
    r = smoke({"SITE_EQ_DEMO_NOLEN": "1"})
    assert r["hint"] is True and r["bar"] is False and r["remain"] == "–:––"
    assert "after_seek" not in r and r["after_skip"] == "1:47"                 # skipping still works without a length
