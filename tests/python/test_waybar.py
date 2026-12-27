"""The Waybar module: status JSON, rofi menus, volume nudging, transport controls."""
import json
import os
import stat
import pytest
from conftest import REPO, player

pytestmark = pytest.mark.usefixtures("env")


def flat(env, **kw):
    env.write("state", {"preamp_db": kw.get("preamp", 0), "gains": kw.get("gains", [0] * 10),
                        "freqs": [31, 62, 125, 250, 500, 1000, 2000, 4000, 8000, 16000], "q": [1.0] * 10})


# ---------- status ----------
def test_idle_when_nothing_plays(wb, env):
    env.set_players()
    s = wb.status()
    assert s["class"] == ["idle"] and s["text"].endswith("EQ") and "Nothing playing" in s["tooltip"]


def test_playing_shows_artist_and_title(wb, env):
    env.set_players(firefox=player("Neon Harbor", "Midnight Drive", album="Night Shift"))
    s = wb.status()
    assert "Neon Harbor – Midnight Drive" in s["text"] and s["class"][0] == "playing" and s["alt"] == "playing"
    assert "Night Shift" in s["tooltip"] and "Preamp +0 dB" in s["tooltip"]


def test_paused_is_shown_with_paused_class(wb, env):
    env.set_players(firefox=player("A", "B", status="Paused"))
    s = wb.status()
    assert s["class"][0] == "paused" and "A – B" in s["text"]


def test_playing_beats_paused_regardless_of_order(wb, env):
    env.set_players(a=player("Old", "Song", status="Paused"), b=player("New", "Tune"))
    assert "New – Tune" in wb.status()["text"]


def test_non_apple_music_player_is_ignored(wb, env):
    env.set_players(spotify=player("X", "Y", url="https://open.spotify.com/track/1"))
    assert wb.status()["class"] == ["idle"]


def test_stopped_player_is_ignored(wb, env):
    env.set_players(firefox=player("X", "Y", status="Stopped"))
    assert wb.status()["class"] == ["idle"]


def test_long_titles_are_clipped_with_ellipsis(wb, env):
    env.set_players(firefox=player("Artist", "T" * 200))
    text = wb.status()["text"]
    assert len(text) <= wb.MAX_TEXT + 3 and text.endswith("…")


def test_markup_in_titles_is_escaped(wb, env):
    env.set_players(firefox=player("AC & DC", "<b>Hello</b> & more", album="<i>x</i>"))
    s = wb.status()
    assert "<b>Hello" not in s["text"] and "&amp;" in s["text"]
    assert "<i>" not in s["tooltip"] and "&lt;i&gt;" in s["tooltip"]
    assert "<b>&lt;b&gt;Hello" in s["tooltip"]               # only our own bold tag is markup


def test_profile_class_and_label_when_applied(wb, env):
    env.set_players(firefox=player("Neon Harbor", "Midnight Drive"))
    flat(env, gains=[6, 5, 3, 1, 0, -1, 0, 1, 2, 2], preamp=-4)
    env.write("auto", {"applied": {"kind": "artist", "label": "Neon Harbor"}, "genre": "Electronic"})
    s = wb.status()
    assert s["class"] == ["playing", "profile"]
    assert "artist profile “Neon Harbor”" in s["tooltip"] and "Preamp -4 dB" in s["tooltip"] and "31:+6" in s["tooltip"]


def test_stale_profile_ignored_when_idle(wb, env):
    env.set_players()
    env.write("auto", {"applied": {"kind": "artist", "label": "Old"}})
    assert "profile" not in wb.status()["class"]


def test_status_main_prints_one_json_line(wb, env, capsys):
    env.set_players(firefox=player("A", "B"))
    wb.main([])
    out = capsys.readouterr().out
    assert out.count("\n") == 1 and json.loads(out)["alt"] == "playing"


def test_status_survives_missing_state_files(wb, env):
    env.set_players()
    for f in ("state", "auto"):
        p = os.path.join(env.cfg, f + ".json")
        if os.path.exists(p): os.remove(p)
    assert wb.status()["text"]


# ---------- menus ----------
def test_presets_menu_applies_choice(wb, env):
    wb.answers = ["Rock"]
    wb.main(["presets"])
    assert "Rock" in wb.menus[0][1] and env.read("state")["preamp_db"] == env.read("presets")["Rock"]["preamp_db"]
    assert wb.refreshed


def test_presets_menu_cancel_changes_nothing(wb, env):
    flat(env)
    wb.main(["presets"])                                   # no answer == escape
    assert env.read("state")["gains"] == [0] * 10 and not wb.refreshed


def test_main_menu_lists_everything(wb, env):
    wb.main(["menu"])
    items = " | ".join(wb.menus[0][1])
    for want in ("Presets", "Bands", "Preamp", "Volume", "Save profile for this song", "Save profile for this artist",
                 "Auto EQ by genre", "Reset EQ to flat", "Play / pause", "Next", "Previous"):
        assert want in items, want


def test_main_menu_shows_current_values(wb, env):
    flat(env, preamp=-3)
    wb.main(["menu"])
    assert any("-3 dB" in i for i in wb.menus[0][1])


def test_menu_reset_to_flat(wb, env):
    flat(env, gains=[5] * 10, preamp=-2)
    wb.answers = ["Reset EQ to flat"]
    wb.main(["menu"])
    assert env.read("state")["gains"] == [0] * 10


def test_menu_toggles_auto_genre_both_ways(wb, env):
    env.settings(ramp_seconds=0, auto_genre=False)
    wb.main(["menu"])
    label = next(i for i in wb.menus[0][1] if i.startswith("Auto EQ"))
    assert "off" in label
    wb.answers = [label]; wb.menus.clear(); wb.main(["menu"])
    assert env.read("settings")["auto_genre"] is True and "Auto EQ by genre on" in wb.notes[-1]
    wb.menus.clear(); wb.answers = []; wb.main(["menu"])
    label = next(i for i in wb.menus[0][1] if i.startswith("Auto EQ"))
    assert "on" in label
    wb.answers = [label]; wb.main(["menu"])
    assert env.read("settings")["auto_genre"] is False


def test_menu_preamp_pick_and_typed_value(wb, env):
    wb.answers = ["Preamp…  (+0 dB)", "-3 dB"]
    wb.main(["menu"])
    assert env.read("state")["preamp_db"] == -3
    wb.answers = ["Preamp…  (-3 dB)", "-4.5"]
    wb.main(["menu"])
    assert env.read("state")["preamp_db"] == -4.5


def test_menu_preamp_rejects_garbage_and_out_of_range(wb, env):
    flat(env)
    for bad in ("loud", "99", "-99"):
        wb.answers = ["Preamp…  (+0 dB)", bad]
        wb.main(["menu"])
    assert env.read("state")["preamp_db"] == 0 and len(wb.notes) == 3


def test_menu_band_edit(wb, env):
    flat(env)
    wb.answers = ["Bands…", "  62 Hz   +0 dB", "+3.5 dB"]
    wb.main(["menu"])
    assert env.read("state")["gains"][1] == 3.5 and env.read("state")["gains"][0] == 0


def test_menu_band_unicode_minus_and_bounds(wb, env):
    flat(env)
    wb.answers = ["Bands…", "  62 Hz   +0 dB", "−2"]       # a real U+2212 minus
    wb.main(["menu"])
    assert env.read("state")["gains"][1] == -2


def test_menu_volume(wb, env):
    wb.answers = ["Volume…  (100%)", "130%"]
    wb.main(["menu"])
    assert any("set-sink-volume" in " ".join(c) for c in env.calls("pactl")) and "130%" in str(env.calls("pactl"))


def test_menu_save_profile_when_nothing_playing_notifies(wb, env):
    wb.answers = ["Save profile for this song"]
    wb.main(["menu"])
    assert "Nothing is playing" in wb.notes[0] and not wb.refreshed


def test_menu_save_artist_profile(wb, env):
    flat(env, gains=[4] * 10, preamp=-2)
    env.write("auto", {"track": "Song", "artist": "Neon Harbor", "songKey": "s|k", "artistKey": "neon harbor"})
    wb.answers = ["Save profile for this artist"]
    wb.main(["menu"])
    p = env.read("profiles")["artists"]["neon harbor"]
    assert p["gains"] == [4] * 10 and p["preamp_db"] == -2 and "Saved profile for this artist" in wb.notes[0]


def test_menu_delete_profile(wb, env):
    env.write("profiles", {"songs": {}, "artists": {"neon harbor": {"label": "Neon Harbor", "preamp_db": 0, "gains": [0] * 10}}})
    wb.answers = ["Delete a profile…", "artist: Neon Harbor"]
    wb.main(["menu"])
    assert env.read("profiles")["artists"] == {}


def test_menu_delete_profile_with_none_saved(wb, env):
    wb.answers = ["Delete a profile…"]
    wb.main(["menu"])
    assert "No saved profiles" in wb.notes[0]


def test_main_menu_cancel_is_a_noop(wb, env):
    wb.main(["menu"])
    assert not wb.notes and not wb.refreshed


# ---------- volume / transport ----------
def vol_calls(env): return [c for c in env.calls("pactl") if "set-sink-volume" in " ".join(c)]


@pytest.mark.parametrize("arg,expected", [("+5", 105), ("-5", 95), ("120", 120), ("+500", 150), ("-500", 0), ("0", 0)])
def test_volume_nudge(wb, env, arg, expected):
    wb.main(["volume", arg])
    assert f"{expected}%" in " ".join(vol_calls(env)[-1])


def test_volume_bad_arg_exits_cleanly(wb, env):
    with pytest.raises(SystemExit) as e:
        wb.main(["volume", "loud"])
    assert "bad volume" in str(e.value) and not vol_calls(env)


@pytest.mark.parametrize("cmd,player_cmd", [("playpause", "play-pause"), ("next", "next"), ("previous", "previous")])
def test_transport_targets_the_apple_music_player(wb, env, cmd, player_cmd):
    env.set_players(spotify=player("X", "Y", url="https://open.spotify.com/x"), firefox=player("A", "B"))
    wb.main([cmd])
    assert ["playerctl", "-p", "firefox", player_cmd] in env.calls("playerctl")
    assert ["playerctl", "-p", "spotify", player_cmd] not in env.calls("playerctl")


def test_transport_without_player_notifies(wb, env):
    env.set_players()
    wb.main(["next"])
    assert "Nothing playing" in wb.notes[0]


def test_unknown_command_prints_usage(wb):
    with pytest.raises(SystemExit) as e:
        wb.main(["bogus"])
    assert "site-eq-waybar" in str(e.value)


# ---------- the real script + repo files ----------
def test_script_runs_as_a_real_process(env):
    env.set_players(firefox=player("A", "B"))
    import subprocess, sys
    out = subprocess.run([sys.executable, os.path.join(REPO, "extensions", "waybar", "bin", "site-eq-waybar")], env=env.env(),
                         capture_output=True, text=True, timeout=20)
    assert out.returncode == 0 and json.loads(out.stdout)["alt"] == "playing"


def test_waybar_module_file_is_valid_and_points_at_the_script():
    import re
    raw = open(os.path.join(REPO, "extensions", "waybar", "module", "custom-apple-music-eq.jsonc")).read()
    d = json.loads(re.sub(r"^\s*//.*$", "", raw, flags=re.M))
    m = d["custom/apple-music-eq"]
    assert m["return-type"] == "json" and m["exec"] == "site-eq-waybar" and m["signal"] == 8
    for k in ("on-click-right", "on-click-middle", "on-scroll-up", "on-scroll-down"):
        assert m[k].startswith("site-eq-waybar ")
    assert m["on-click"] == "site-eq-popup" and m["on-click-right"] == "site-eq-waybar menu"
    assert m["on-scroll-up"].endswith("+5") and m["on-scroll-down"].endswith("-5")
    # miniplayer: every module the group lists is defined, and the buttons drive the right commands
    assert all(x in d for x in d["group/apple-music-eq"]["modules"])
    assert d["custom/apple-music-eq-prev"]["on-click"] == "site-eq-waybar previous"
    assert d["custom/apple-music-eq-next"]["on-click"] == "site-eq-waybar next"
    play = d["custom/apple-music-eq-play"]
    assert play["on-click"] == "site-eq-waybar playpause" and set(play["format-icons"]) == {"playing", "paused", "idle"}


def test_every_status_alt_has_a_play_button_icon(wb, env):
    play = json.loads(open(os.path.join(REPO, "extensions", "waybar", "module", "custom-apple-music-eq.jsonc")).read().replace("// ", "//").split("\n", 0)[0]
                      if False else __import__("re").sub(r"^\s*//.*$", "", open(os.path.join(REPO, "extensions", "waybar", "module", "custom-apple-music-eq.jsonc")).read(), flags=__import__("re").M))["custom/apple-music-eq-play"]
    for setup in (lambda: env.set_players(), lambda: env.set_players(f=player("A", "B")), lambda: env.set_players(f=player("A", "B", status="Paused"))):
        setup()
        assert wb.status()["alt"] in play["format-icons"]


def test_waybar_script_is_executable_with_shebang():
    p = os.path.join(REPO, "extensions", "waybar", "bin", "site-eq-waybar")
    assert os.stat(p).st_mode & stat.S_IXUSR and open(p).readline().startswith("#!/usr/bin/env python3")


# ---------- cover art ----------
def test_art_returns_local_file_path(wb, env, tmp_path, capsys):
    img = tmp_path / "cover art.png"; img.write_bytes(b"\x89PNG")
    env.set_players(f=player("A", "B", art=f"file://{str(img).replace(' ', '%20')}"))
    wb.main(["art"])
    assert capsys.readouterr().out.strip() == str(img)


@pytest.mark.parametrize("art", ["", "https://is1-ssl.mzstatic.com/x.jpg", "file:///nonexistent/cover.png", "data:image/png;base64,AAAA"])
def test_art_ignores_remote_missing_and_odd_urls(wb, env, capsys, art):
    env.set_players(f=player("A", "B", art=art))
    wb.main(["art"])
    assert capsys.readouterr().out.strip() == ""


def test_art_empty_when_nothing_plays(wb, env, capsys):
    env.set_players()
    wb.main(["art"])
    assert capsys.readouterr().out.strip() == ""


def test_art_never_touches_the_network(wb, env, monkeypatch):
    import urllib.request
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: pytest.fail("network used"))
    env.set_players(f=player("A", "B", art="https://example.com/c.jpg"))
    wb.art_path()


def test_module_file_defines_an_image_module_fed_by_art_command():
    import re
    d = json.loads(re.sub(r"^\s*//.*$", "", open(os.path.join(REPO, "extensions", "waybar", "module", "custom-apple-music-eq.jsonc")).read(), flags=re.M))
    art = d["image#apple-music-eq-art"]
    assert art["exec"] == "site-eq-waybar art" and art["on-click"] == "site-eq-popup" and "image#apple-music-eq-art" in d["group/apple-music-eq"]["modules"]


def test_menu_toggles_song_length_lookup(wb, env):
    env.settings(ramp_seconds=0)
    wb.main(["menu"])
    label = next(i for i in wb.menus[0][1] if i.startswith("Song length lookup"))
    assert "off" in label
    wb.answers = [label]; wb.menus.clear(); wb.main(["menu"])
    assert env.read("settings")["track_times"] is True and "iTunes" in wb.notes[-1]


# ---------- the real rofi / notify / refresh code, against fake tools ----------
def test_pick_returns_the_chosen_row(wb_real, env):
    env.fake(rofi_answer="Rock")
    assert wb_real.pick("Preset", ["Pop", "Rock"]) == "Rock"
    assert wb_real.shown() == ["Pop", "Rock"]


def test_pick_escape_returns_none(wb_real, env):
    env.fake(rofi_answer=None)
    assert wb_real.pick("Preset", ["Pop"]) is None


def test_pick_passes_prompt_dmenu_and_preselection(wb_real, env):
    env.fake(rofi_answer="b")
    wb_real.pick("My prompt", ["a", "b", "c"], current="c")
    args = env.calls("rofi")[-1]
    assert "-dmenu" in args and args[args.index("-p") + 1] == "My prompt" and args[args.index("-selected-row") + 1] == "2"


def test_pick_empty_answer_counts_as_cancel(wb_real, env):
    env.fake(rofi_answer="")
    assert wb_real.pick("x", ["a"]) is None


def test_pick_uses_the_bundled_theme_unless_overridden(wb_real, env, monkeypatch):
    env.fake(rofi_answer="a")
    wb_real.pick("x", ["a"])
    args = env.calls("rofi")[-1]
    assert args[args.index("-theme") + 1].endswith("rofi/site-eq.rasi") and os.path.isfile(args[args.index("-theme") + 1])
    monkeypatch.setenv("SITE_EQ_ROFI_THEME", "/my/theme.rasi"); wb_real.pick("x", ["a"])
    assert env.calls("rofi")[-1][env.calls("rofi")[-1].index("-theme") + 1] == "/my/theme.rasi"
    monkeypatch.setenv("SITE_EQ_ROFI_THEME", ""); wb_real.pick("x", ["a"])
    assert "-theme" not in env.calls("rofi")[-1]


def test_pick_without_rofi_installed_notifies_instead_of_crashing(wb_real, env, monkeypatch):
    monkeypatch.setattr(wb_real, "ROFI", "definitely-not-installed-rofi")
    assert wb_real.pick("x", ["a"]) is None
    assert any("rofi isn't installed" in " ".join(c) for c in env.calls("notify-send"))


def test_notify_sends_a_desktop_notification(wb_real, env):
    wb_real.notify("hello there")
    c = env.calls("notify-send")[-1]
    assert c[-1] == "hello there" and "Apple Music EQ" in c


def test_refresh_signals_waybar_to_redraw(wb_real, env):
    wb_real.refresh()
    assert ["pkill", "-RTMIN+8", "waybar"] in env.calls("pkill")


def test_do_notifies_on_errors_and_refreshes_on_success(wb_real, env):
    assert wb_real.do({"cmd": "bogus"}) is False
    assert env.calls("notify-send") and not env.calls("pkill")
    assert wb_real.do({"cmd": "preamp", "db": -2}, ok="done") is True
    assert ["pkill", "-RTMIN+8", "waybar"] in env.calls("pkill") and env.calls("notify-send")[-1][-1] == "done"


def test_full_menu_flow_through_real_rofi(wb_real, env):
    env.write("state", {"preamp_db": 0, "gains": [0] * 10, "freqs": [31, 62, 125, 250, 500, 1000, 2000, 4000, 8000, 16000], "q": [1.0] * 10})
    env.fake(rofi_answer="Reset EQ to flat")
    wb_real.main(["menu"])
    assert "Presets…" in wb_real.shown() and env.read("state")["gains"] == [0] * 10


# ---------- locating Apple Music EQ ----------
def test_script_outside_the_project_explains_what_is_missing(tmp_path, env):
    import shutil, subprocess, sys
    lone = tmp_path / "lone"; lone.mkdir()
    shutil.copy(os.path.join(REPO, "extensions", "waybar", "bin", "site-eq-waybar"), lone / "site-eq-waybar")
    e = env.env(HOME=str(tmp_path / "nohome")); e.pop("SITE_EQ_CLI", None); e.pop("SITE_EQ_HOME", None)
    r = subprocess.run([sys.executable, str(lone / "site-eq-waybar")], env=e, capture_output=True, text=True, timeout=20)
    assert r.returncode != 0 and "can't find Apple Music EQ" in r.stderr and "SITE_EQ_HOME" in r.stderr


def test_site_eq_home_points_the_script_at_the_project(tmp_path, env):
    import shutil, subprocess, sys
    lone = tmp_path / "lone"; lone.mkdir()
    shutil.copy(os.path.join(REPO, "extensions", "waybar", "bin", "site-eq-waybar"), lone / "site-eq-waybar")
    env.set_players(f=player("A", "B"))
    e = env.env(HOME=str(tmp_path / "nohome"), SITE_EQ_HOME=REPO)
    r = subprocess.run([sys.executable, str(lone / "site-eq-waybar")], env=e, capture_output=True, text=True, timeout=20)
    assert r.returncode == 0 and json.loads(r.stdout)["alt"] == "playing"
