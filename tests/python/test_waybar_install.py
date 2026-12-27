"""extensions/waybar/install.sh and the top-level --waybar / --hyde flags, run against a throwaway HOME."""
import json
import os
import re
import shutil
import subprocess
import pytest
from conftest import REPO

BASH = shutil.which("bash")
WB = os.path.join(REPO, "extensions", "waybar", "install.sh")
ORIG = """{
    "layer": "top",
    "modules-left": [
        "group/pill#left1",
        "group/pill#left2"
    ],
    "group/pill#left1": { "orientation": "inherit", "modules": ["clock"] }
}
"""


@pytest.fixture
def home(tmp_path):
    h = tmp_path / "home"; (h / ".config/waybar").mkdir(parents=True)
    (h / ".config/waybar/config.jsonc").write_text(ORIG)
    (h / ".config/waybar/user-style.css").write_text("/* mine */\n")
    return h


def run(home, *args, script=WB):
    env = {**os.environ, "HOME": str(home), "XDG_CONFIG_HOME": str(home / ".config")}
    return subprocess.run([BASH, script, *args], env=env, capture_output=True, text=True, timeout=60)


def cfg(home): return (home / ".config/waybar/config.jsonc").read_text()


def test_plain_install_links_scripts_and_leaves_config_alone(home):
    r = run(home)
    assert r.returncode == 0 and "group/apple-music-eq" in r.stdout
    assert (home / ".local/bin/site-eq-waybar").is_symlink() and (home / ".local/bin/site-eq-popup").is_symlink()
    assert cfg(home) == ORIG and not (home / ".config/waybar/modules").exists()


def test_hyde_adds_pill_module_and_css(home):
    assert run(home, "--hyde", "--no-guard").returncode == 0
    c = cfg(home)
    assert json.loads(re.sub(r"//.*", "", c))                              # still valid
    assert re.search(r'"modules-left".*?"group/pill#music"', c, re.S) and c.count('"group/pill#music": {') == 1
    assert (home / ".config/waybar/modules/custom-apple-music-eq.jsonc").is_symlink()
    assert (home / ".config/waybar/config.jsonc.amq-backup").read_text() == ORIG
    css = (home / ".config/waybar/user-style.css").read_text()
    assert "/* mine */" in css and "@wb-act-bg" in css


def test_hyde_is_idempotent(home):
    run(home, "--hyde", "--no-guard"); first = cfg(home); css1 = (home / ".config/waybar/user-style.css").read_text()
    r = run(home, "--hyde", "--no-guard")
    assert "already" in r.stdout and cfg(home) == first
    assert (home / ".config/waybar/user-style.css").read_text() == css1 and css1.count(">>> apple-music-eq") == 1


def test_hyde_without_waybar_config_dir_fails_cleanly(tmp_path):
    r = run(tmp_path / "empty")
    assert r.returncode == 0                                              # plain mode needs no config dir
    r = run(tmp_path / "empty", "--hyde")
    assert r.returncode == 1 and "No " in r.stdout


def test_unknown_option_rejected(home):
    assert run(home, "--nope").returncode == 2


def test_top_level_help_and_unknown_flag():
    top = os.path.join(REPO, "install.sh")
    h = subprocess.run([BASH, top, "--help"], capture_output=True, text=True)
    assert h.returncode == 0 and "--waybar" in h.stdout and "--hyde" in h.stdout
    assert subprocess.run([BASH, top, "--bogus"], capture_output=True, text=True).returncode == 2


def test_top_level_installer_delegates_flags():
    src = open(os.path.join(REPO, "install.sh")).read()
    assert "--waybar)" in src and "--hyde)" in src and "extensions/waybar/install.sh" in src


# ---------- the patcher and the layout-switch guard ----------
import importlib.util


@pytest.fixture
def hp():
    spec = importlib.util.spec_from_file_location("hyde_patch", os.path.join(REPO, "extensions", "waybar", "hyde_patch.py"))
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); return m


PILL = ORIG
PLAIN = """{
    "modules-left": ["hyprland/workspaces"],
    "modules-center": [],
    "modules-right": ["clock", "tray"]
}
"""
RIGHT_ONLY = '{ "layer": "top", "modules-right": [ "clock" ] }'


def valid(text): json.loads(re.sub(r"//.*", "", text)); return True


def test_pill_layout_gets_a_styled_pill(hp):
    new, where = hp.patch_config_text(PILL)
    assert where == "modules-left" and valid(new) and new.count('"group/pill#music": {') == 1


def test_non_pill_layout_gets_the_group_directly(hp):
    new, where = hp.patch_config_text(PLAIN)
    assert where == "modules-left" and valid(new) and '"group/pill#music"' not in new
    assert json.loads(new)["modules-left"] == ["hyprland/workspaces", "group/apple-music-eq"]


def test_falls_back_to_another_section(hp):
    new, where = hp.patch_config_text(RIGHT_ONLY)
    assert where == "modules-right" and json.loads(new)["modules-right"] == ["clock", "group/apple-music-eq"]


def test_empty_list_and_trailing_comma_are_handled(hp):
    new, _ = hp.patch_config_text('{"modules-left": [], "x": 1}')
    assert json.loads(new)["modules-left"] == ["group/apple-music-eq"]
    new, _ = hp.patch_config_text('{"modules-left": ["a",], "x": 1}'.replace(",]", ", ]"))
    assert "group/apple-music-eq" in new


def test_layout_without_any_bar_section_is_left_alone(hp):
    assert hp.patch_config_text('{"layer": "top"}') == ('{"layer": "top"}', None)


def test_patching_twice_changes_nothing(hp):
    once, _ = hp.patch_config_text(PILL)
    assert hp.patch_config_text(once) == (once, "present")


def test_layout_switch_is_undone_and_first_backup_is_kept(hp, home):
    cfgdir = str(home / ".config/waybar")
    assert hp.patch_config(cfgdir, log=lambda *_: None) is True
    (home / ".config/waybar/config.jsonc").write_text(PLAIN)            # HyDE switched layout: file replaced
    assert hp.patch_config(cfgdir, log=lambda *_: None) is True
    assert "group/apple-music-eq" in cfg(home)
    assert (home / ".config/waybar/config.jsonc.amq-backup").read_text() == ORIG      # still the very first copy
    assert hp.patch_config(cfgdir, log=lambda *_: None) is False


def test_css_patch_is_idempotent_and_repairs_a_reset_file(hp, home):
    d = str(home / ".config/waybar"); u = home / ".config/waybar/user-style.css"
    assert hp.patch_css(d, log=lambda *_: None) is True and hp.patch_css(d, log=lambda *_: None) is False
    u.write_text("/* reset by HyDE */\n")
    assert hp.patch_css(d, log=lambda *_: None) is True
    assert "@wb-act-bg" in u.read_text() and u.read_text().count(">>> apple-music-eq") == 1 and "reset by HyDE" in u.read_text()


def test_module_link_is_repaired_if_replaced(hp, home):
    d = str(home / ".config/waybar"); link = home / ".config/waybar/modules/custom-apple-music-eq.jsonc"
    assert hp.link_module(d) is True and hp.link_module(d) is False
    link.unlink(); link.write_text("{}")
    assert hp.link_module(d) is True and link.is_symlink()


def test_cli_patches_and_stays_quiet(home):
    script = os.path.join(REPO, "extensions", "waybar", "hyde_patch.py")
    r = subprocess.run([shutil.which("python3"), script, "--config-dir", str(home / ".config/waybar"), "--quiet"], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0 and r.stdout == "" and "group/apple-music-eq" in cfg(home)
    r = subprocess.run([shutil.which("python3"), script, "--config-dir", str(home / "missing")], capture_output=True, text=True, timeout=30)
    assert r.returncode == 1 and "No " in r.stdout


def test_guard_units_are_well_formed():
    d = os.path.join(REPO, "extensions", "waybar", "systemd")
    path = open(os.path.join(d, "site-eq-waybar-guard.path")).read(); svc = open(os.path.join(d, "site-eq-waybar-guard.service")).read()
    assert "PathChanged=@CFG@/config.jsonc" in path and "Unit=site-eq-waybar-guard.service" in path and "WantedBy=default.target" in path
    assert "Type=oneshot" in svc and "@W@/hyde_patch.py" in svc and "--reload" in svc and "@CFG@" in svc


def test_installer_writes_guard_units_with_real_paths():
    src = open(os.path.join(REPO, "extensions", "waybar", "install.sh")).read()
    assert "--no-guard" in src and "site-eq-waybar-guard.path" in src and "sed" in src and "hyde_patch.py" in src


def test_no_guard_flag_is_accepted_and_forwarded():
    top = open(os.path.join(REPO, "install.sh")).read()
    assert "--no-guard)" in top and "WBARGS" in top
    h = subprocess.run([BASH, os.path.join(REPO, "install.sh"), "--help"], capture_output=True, text=True)
    assert "--no-guard" in h.stdout


def test_patcher_command_reloads_waybar_only_when_something_changed(home, env):
    script = os.path.join(REPO, "extensions", "waybar", "hyde_patch.py")
    e = env.env(HOME=str(home))
    def go(*extra): return subprocess.run([shutil.which("python3"), script, "--config-dir", str(home / ".config/waybar"), "--reload", *extra], env=e, capture_output=True, text=True, timeout=30)
    r = go(); assert r.returncode == 0 and "reloaded Waybar" in r.stdout
    assert any(c[:2] == ["pkill", "-USR2"] for c in env.calls("pkill"))
    env.clear_calls()
    r = go("--quiet"); assert r.returncode == 0 and r.stdout == "" and env.calls("pkill") == []      # nothing changed: no reload


def test_patcher_main_in_process(hp, home, capsys):
    assert hp.main(["--config-dir", str(home / ".config/waybar")]) == 0
    assert "added the miniplayer" in capsys.readouterr().out
    assert hp.main(["--config-dir", str(home / "nope")]) == 1
