"""Static validation of everything shipped in the repo: configs, filter graph, systemd units, manifest, icons,
install script, docs, and contracts between the extension and the service."""
import ast, json, os, re, shutil, struct, subprocess
import pytest
from conftest import REPO

P = lambda *a: os.path.join(REPO, *a)
read = lambda *a: open(P(*a), encoding="utf-8").read()
jread = lambda *a: json.load(open(P(*a), encoding="utf-8"))

BANDS = [31, 62, 125, 250, 500, 1000, 2000, 4000, 8000, 16000]


# ================================================================= presets.json
PRESETS = jread("config", "presets.json")

def test_presets_not_empty_and_has_flat():
    assert "flat" in PRESETS and PRESETS["flat"] == {"preamp_db": 0, "gains": [0] * 10}


@pytest.mark.parametrize("name", PRESETS)
def test_preset_shape(name):
    p = PRESETS[name]
    assert set(p) == {"preamp_db", "gains"}
    assert isinstance(p["preamp_db"], (int, float)) and -12 <= p["preamp_db"] <= 6
    assert len(p["gains"]) == 10 and all(isinstance(g, (int, float)) and -12 <= g <= 12 for g in p["gains"])


@pytest.mark.parametrize("name", PRESETS)
def test_preset_has_headroom_when_boosting(name):
    p = PRESETS[name]
    if max(p["gains"]) > 0:
        assert p["preamp_db"] < 0, f"{name} boosts bands but has no preamp cut (clipping risk)"


@pytest.mark.parametrize("name", [n for n in PRESETS if n != "flat"])
def test_preset_is_not_flat(name):
    assert any(g != 0 for g in PRESETS[name]["gains"])


def test_preset_names_are_unique_case_insensitively():
    names = [n.lower() for n in PRESETS]
    assert len(names) == len(set(names))


@pytest.mark.parametrize("genre", ["Rock", "Pop", "Hip-Hop", "Electronic", "R&B", "Jazz", "Classical", "Acoustic", "Metal", "Country", "Lo-fi", "Podcast"])
def test_documented_genre_presets_exist(genre):
    assert genre in PRESETS


def test_presets_are_not_wildly_loud():
    for n, p in PRESETS.items():
        assert max(p["gains"]) <= 8, n


# ================================================================= genre_map.json
GMAP = jread("config", "genre_map.json")

def test_genre_map_shape():
    assert isinstance(GMAP["map"], dict) and GMAP["map"] and isinstance(GMAP["url_match"], str) and GMAP["url_match"]


@pytest.mark.parametrize("genre,preset", sorted(GMAP["map"].items()))
def test_genre_maps_to_existing_preset(genre, preset):
    assert genre.strip() and preset in PRESETS


def test_genre_keys_unique_case_insensitively():
    keys = [k.lower() for k in GMAP["map"]]
    assert len(keys) == len(set(keys))


def test_soundtrack_is_not_mapped():
    """iTunes tags pop/rap/rock songs from films as Soundtrack; mapping it to Classical was a real bug."""
    assert not any(k.lower() == "soundtrack" for k in GMAP["map"])


def test_every_preset_is_reachable_from_some_genre():
    reachable = set(GMAP["map"].values())
    assert {"Rock", "Pop", "Hip-Hop", "Electronic", "R&B", "Jazz", "Classical", "Acoustic", "Metal", "Country"} <= reachable


def test_url_match_is_apple_music_by_default():
    assert GMAP["url_match"] == "music.apple.com"


# ================================================================= rules.json
RULES = jread("config", "rules.json")

def test_default_rules():
    assert RULES["rules"] and any("Apple Music" in r["match"] for r in RULES["rules"])


@pytest.mark.parametrize("rule", RULES["rules"])
def test_rule_schema(rule):
    assert isinstance(rule["match"], str) and rule["match"]
    assert isinstance(rule.get("regex", False), bool)
    if rule.get("regex"): re.compile(rule["match"])


# ================================================================= filter-chain.conf
FC = read("config", "filter-chain.conf")

def fc_nodes(): return re.findall(r"name = (\w+) label = (\w+) control = \{ ([^}]*) \}", FC)

def test_filter_chain_has_two_channels_of_eleven_nodes():
    nodes = fc_nodes()
    assert len(nodes) == 22
    for ch in "LR":
        assert sum(1 for n, l, c in nodes if n.endswith(ch) or re.fullmatch(rf"eq{ch}\d+", n)) >= 11


def test_filter_chain_node_names_unique():
    names = [n for n, _, _ in fc_nodes()]
    assert len(names) == len(set(names))


@pytest.mark.parametrize("ch", "LR")
def test_filter_chain_band_layout(ch):
    nodes = {n: (l, c) for n, l, c in fc_nodes()}
    assert nodes[f"pre{ch}"][0] == "linear"
    for i, f in enumerate(BANDS, 1):
        label, ctl = nodes[f"eq{ch}{i}"]
        assert label == "bq_peaking" and f"Freq = {f} " in ctl + " " and "Gain = 0.0" in ctl and "Q = 1.0" in ctl


@pytest.mark.parametrize("ch", "LR")
def test_filter_chain_links_form_a_single_chain(ch):
    links = dict(re.findall(rf'output = "(\w+):Out" input = "(\w+):In"', FC))
    chain = [f"pre{ch}"] + [f"eq{ch}{i}" for i in range(1, 11)]
    for a, b in zip(chain, chain[1:]):
        assert links[a] == b
    assert f"eq{ch}10" not in links


def test_filter_chain_io_ports():
    assert '"preL:In" "preR:In"' in FC and '"eqL10:Out" "eqR10:Out"' in FC


def test_filter_chain_is_a_sink_named_site_eq():
    assert 'node.name = "site_eq"' in FC and "media.class = Audio/Sink" in FC
    assert "audio.position = [ FL FR ]" in FC and "libpipewire-module-filter-chain" in FC


def test_filter_chain_is_standalone_loadable():
    for mod in ("libpipewire-module-protocol-native", "libpipewire-module-client-node", "libpipewire-module-adapter"):
        assert mod in FC


def test_filter_chain_braces_balanced():
    assert FC.count("{") == FC.count("}") and FC.count("[") == FC.count("]")


def test_filter_chain_matches_what_apply_pushes(env):
    """The parameter names apply() pushes must all exist as nodes/controls in the graph."""
    import importlib.machinery, importlib.util
    from conftest import CLI_PATH
    l = importlib.machinery.SourceFileLoader("c", CLI_PATH); m = importlib.util.module_from_spec(importlib.util.spec_from_loader("c", l)); l.exec_module(m)
    m.apply({"preamp_db": 0, "gains": [0] * 10, "freqs": BANDS, "q": [1] * 10}, persist=False)
    pushed = set(env.pushes()[0])
    nodes = {n for n, _, _ in fc_nodes()}
    assert {p.split(":")[0] for p in pushed} == nodes
    assert {p.split(":")[1] for p in pushed if p.startswith("eq")} == {"Gain", "Freq", "Q"}
    assert {p.split(":")[1] for p in pushed if p.startswith("pre")} == {"Mult"}


# ================================================================= systemd units
UNITS = {n: read("systemd", n) for n in ("site-eq.service", "site-eq-sink.service", "site-eq-api.service")}

@pytest.mark.parametrize("name", UNITS)
def test_unit_sections(name):
    u = UNITS[name]
    assert all(s in u for s in ("[Unit]", "[Service]", "[Install]")) and "WantedBy=default.target" in u
    assert re.search(r"^ExecStart=", u, re.M) and "Restart=on-failure" in u and "Description=" in u


def test_units_have_no_hardcoded_home():
    for n, u in UNITS.items():
        assert "/home/" not in u, n


def test_api_unit_is_templated():
    assert "@REPO@/service/site_eq_server.py" in UNITS["site-eq-api.service"]


def test_sink_unit_runs_standalone_pipewire_with_the_filter_chain():
    u = UNITS["site-eq-sink.service"]
    assert "/usr/bin/pipewire -c %h/.config/site-eq/filter-chain.conf" in u and "Requires=pipewire.service" in u


def test_router_unit_starts_after_sink_and_pipewire():
    after = re.search(r"^After=(.*)$", UNITS["site-eq.service"], re.M).group(1)
    assert "site-eq-sink.service" in after and "pipewire.service" in after


def test_api_unit_starts_after_router():
    assert "site-eq.service" in re.search(r"^After=(.*)$", UNITS["site-eq-api.service"], re.M).group(1)


def test_router_exec_uses_the_installed_cli():
    assert "%h/.local/bin/site-eq daemon" in UNITS["site-eq.service"]


def test_install_script_template_expansion(tmp_path):
    out = UNITS["site-eq-api.service"].replace("@REPO@", "/some/place")
    assert "@REPO@" not in out and "ExecStart=/usr/bin/python3 /some/place/service/site_eq_server.py" in out


# ================================================================= install.sh
INSTALL = read("install.sh")

def test_install_script_is_executable_with_strict_mode():
    assert os.access(P("install.sh"), os.X_OK) and INSTALL.startswith("#!/usr/bin/env bash") and "set -euo pipefail" in INSTALL


@pytest.mark.parametrize("script", ["install.sh", "extensions/waybar/install.sh"])
def test_install_script_syntax(script):
    assert subprocess.run(["bash", "-n", P(script)]).returncode == 0


@pytest.mark.skipif(not shutil.which("shellcheck"), reason="shellcheck not installed")
def test_install_script_shellcheck():
    r = subprocess.run(["shellcheck", "-S", "warning", P("install.sh"), P("extensions/waybar/install.sh")], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout


@pytest.mark.parametrize("dep", ["pipewire", "pactl", "pw-cli", "pw-dump", "python3", "playerctl"])
def test_install_script_checks_dependency(dep):
    assert dep in re.search(r"for dep in (.*?); do", INSTALL).group(1).split()


def test_install_script_does_not_clobber_user_config():
    assert "keeping existing" in INSTALL and "[ ! -L" in INSTALL


def test_install_script_enables_all_three_services():
    assert re.search(r"enable --now site-eq-sink.service site-eq.service site-eq-api.service", INSTALL)


def test_install_script_links_every_config_file():
    listed = re.search(r"for f in (rules\.json[^;]*); do", INSTALL).group(1).split()
    for f in listed: assert os.path.exists(P("config", f)), f
    assert set(listed) == {"rules.json", "presets.json", "genre_map.json", "filter-chain.conf"}


def test_install_script_never_prints_the_token_to_a_log_file():
    assert ">>" not in INSTALL


# ================================================================= manifest + extension files
MF = jread("extension", "manifest.json")

def test_manifest_basics():
    assert MF["manifest_version"] == 2 and MF["name"] == "Apple Music EQ" and re.fullmatch(r"\d+\.\d+\.\d+", MF["version"])
    assert len(MF["description"]) <= 132                         # AMO summary limit


def test_manifest_gecko_id_is_set_and_not_the_placeholder():
    gid = MF["browser_specific_settings"]["gecko"]["id"]
    assert re.fullmatch(r"[a-z0-9._-]+@[a-z0-9._-]+", gid) and not gid.endswith("@local")


def test_manifest_declares_no_data_collection():
    assert MF["browser_specific_settings"]["gecko"]["data_collection_permissions"] == {"required": ["none"]}


def test_manifest_permissions_are_minimal():
    assert sorted(MF["permissions"]) == sorted(["storage", "tabs", "http://127.0.0.1/*"])
    for forbidden in ("<all_urls>", "webRequest", "cookies", "history", "downloads", "nativeMessaging", "*://*/*"):
        assert forbidden not in MF["permissions"]


def test_manifest_host_permission_has_no_port():
    assert all(not re.search(r"://[^/]+:\d+", p) for p in MF["permissions"])


def test_content_script_only_runs_on_apple_music():
    (cs,) = MF["content_scripts"]
    assert cs["matches"] == ["https://music.apple.com/*"] and cs["js"] == ["content.js"]


def test_manifest_references_exist():
    refs = [MF["background"]["scripts"], [MF["browser_action"]["default_popup"]], MF["content_scripts"][0]["js"], MF["web_accessible_resources"],
            list(MF["icons"].values()), list(MF["browser_action"]["default_icon"].values())]
    for group in refs:
        for f in group: assert os.path.exists(P("extension", f)), f


def test_popup_html_references_exist():
    html = read("extension", "popup.html")
    for ref in re.findall(r'(?:src|href)="([^"]+)"', html): assert os.path.exists(P("extension", ref)), ref


def test_web_accessible_resources_cover_the_panel():
    assert {"popup.html", "popup.css", "popup.js"} <= set(MF["web_accessible_resources"])


def test_homepage_points_at_repo():
    assert MF["homepage_url"].startswith("https://github.com/")


@pytest.mark.parametrize("size", [16, 32, 48, 96, 128])
def test_icon_png_dimensions(size):
    data = open(P("extension", "icons", f"icon-{size}.png"), "rb").read()
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    w, h = struct.unpack(">II", data[16:24])
    assert (w, h) == (size, size)


def test_svg_icon_is_valid_xml():
    import xml.dom.minidom; xml.dom.minidom.parse(P("extension", "icons", "icon.svg"))


def test_extension_has_no_remote_code_or_network_other_than_loopback():
    for f in ("popup.js", "content.js", "background.js", "popup.html"):
        src = read("extension", f)
        assert "eval(" not in src and "new Function" not in src
        for url in re.findall(r"https?://[^\s\"'`)]+", src):
            assert url.startswith(("http://127.0.0.1", "https://music.apple.com")) or "w3.org" in url, (f, url)


def test_extension_has_no_inline_scripts_or_handlers():
    html = read("extension", "popup.html")
    assert not re.search(r"<script(?![^>]*src=)", html) and not re.search(r"\son\w+=", html)


def test_extension_port_matches_service_default():
    port = re.search(r"127\.0\.0\.1:(\d+)", read("extension", "background.js")).group(1)
    assert f'"SITE_EQ_PORT", "{port}"' in read("service", "site_eq_server.py")


# ================================================================= extension <-> service contract
def core_commands():
    src = read("service", "site_eq_core.py")
    cmds = set(re.findall(r'c == "(\w+)"', src))
    for group in re.findall(r"c in \(([^)]*)\)", src): cmds |= set(re.findall(r'"(\w+)"', group))
    return cmds

def popup_commands(): return set(re.findall(r'cmd: "(\w+)"', read("extension", "popup.js")))


def test_every_popup_command_is_handled_by_the_service():
    assert popup_commands() <= core_commands() | {"get"}, popup_commands() - core_commands()


def waybar_commands():
    src = read("extensions", "waybar", "bin", "site-eq-waybar")
    return set(re.findall(r'"cmd": "(\w+)"', src))


def test_every_service_command_is_used_by_the_popup_or_waybar():
    assert core_commands() <= popup_commands() | waybar_commands() | {"freq", "save"}, core_commands() - popup_commands() - waybar_commands()


def test_waybar_sends_only_commands_the_service_handles():
    assert waybar_commands() <= core_commands(), waybar_commands() - core_commands()


def test_popup_sends_only_known_presets():
    for name in re.findall(r'cmd: "preset", name: "([^"]+)"', read("extension", "popup.js")): assert name in PRESETS


def test_popup_message_fields_match_service_expectations():
    js = read("extension", "popup.js")
    assert 'cmd: "band", n: i + 1, db:' in js and 'cmd: "volume", pct:' in js and 'cmd: "preamp", db:' in js
    assert 'cmd: "saveProfile", kind: "song"' in js and 'cmd: "deleteProfile", kind: p.kind, key: p.key' in js


def test_snapshot_fields_used_by_popup_exist():
    snap_keys = {"profiles", "auto", "state", "rules", "presets", "streams", "volume", "sink_ok"}
    used = set(re.findall(r"\br\.(profiles|auto|state|rules|presets|streams|volume|sink_ok)\b", read("extension", "popup.js")))
    assert used and used <= snap_keys
    core_src = read("service", "site_eq_core.py")
    for k in snap_keys: assert f'"{k}"' in core_src


# ================================================================= Python sources
@pytest.mark.parametrize("path", ["bin/site-eq", "service/site_eq_core.py", "service/site_eq_server.py"])
def test_python_sources_parse(path):
    ast.parse(read(*path.split("/")))


@pytest.mark.parametrize("path", ["bin/site-eq", "service/site_eq_server.py"])
def test_entrypoints_are_executable_with_shebang(path):
    assert os.access(P(path), os.X_OK) and read(*path.split("/")).startswith("#!/usr/bin/env python3")


def test_cli_usage_documents_every_command():
    src = read("bin", "site-eq")
    usage = re.search(r'"""(.*?)"""', src, re.S).group(1)
    for c in re.findall(r'elif c=="(\w+)"|if c=="(\w+)"', src):
        name = c[0] or c[1]
        assert f"site-eq {name}" in usage, name


def test_cli_has_no_unsafe_calls():
    for f in ("bin/site-eq", "service/site_eq_core.py", "service/site_eq_server.py"):
        src = read(*f.split("/"))
        assert "shell=True" not in src and "os.system" not in src and "eval(" not in src and "pickle" not in src


# ================================================================= docs / housekeeping
def test_license_is_unlicense():
    t = read("LICENSE")
    assert "This is free and unencumbered software released into the public domain" in t and "unlicense.org" in t


def test_readme_has_key_sections():
    r = read("README.md")
    for s in ("## Features", "## Install", "## Privacy", "## Limitations", "## License"): assert s in r, s


def test_readme_mentions_every_service_and_the_privacy_caveat():
    r = read("README.md")
    for s in ("site-eq-sink", "site-eq-api", "iTunes"): assert s in r


def test_readme_links_resolve_to_files():
    for target in re.findall(r"\]\((?!http)([^)#]+)\)", read("README.md")): assert os.path.exists(P(target)), target


@pytest.mark.parametrize("entry", ["__pycache__", "token", "profiles.json", "state.json", "settings.json", "node_modules", "*.xpi", ".env",
                                   ".pytest_cache", ".coverage", "htmlcov"])
def test_gitignore_covers(entry):
    lines = {l.strip().rstrip("/") for l in read(".gitignore").splitlines()}
    assert entry in lines


def test_no_personal_data_in_repo():
    bad = [re.compile(r"/home/[a-z][a-z0-9_-]*"), re.compile(r"[\w.+-]+@[\w-]+\.[a-z]{2,}"), re.compile(r"cayers"), re.compile(r"TwCmm")]
    skip_dirs = {".git", "node_modules", "__pycache__", ".pytest_cache", "tests"}
    skip_ext = (".png", ".pyc", ".lock")
    for root, dirs, files in os.walk(REPO):
        dirs[:] = [d for d in dirs if d not in skip_dirs and not d.startswith(".venv")]
        for f in files:
            if f.endswith(skip_ext) or f == "package-lock.json": continue
            text = open(os.path.join(root, f), encoding="utf-8", errors="ignore").read()
            for rx in bad:
                m = rx.search(text)
                assert not m, f"{os.path.relpath(os.path.join(root, f), REPO)} contains {m.group(0)!r}"


def test_no_stray_files_in_repo_root():
    allowed = {"bin", "config", "extension", "service", "systemd", "tests", "docs", ".github", ".gitignore", ".git", "install.sh", "LICENSE",
               "README.md", "pytest.ini", "flake.nix", "extensions", "flake.lock", "nix", ".pytest_cache", ".venv", "package.json", "package-lock.json", "node_modules"}
    assert set(os.listdir(REPO)) <= allowed, set(os.listdir(REPO)) - allowed


def test_extension_never_assigns_innerHTML_with_dynamic_data():
    """Keeps `web-ext lint` clean and removes an injection surface: popup/background build DOM with textContent only."""
    for f in ("popup.js", "background.js"):
        assert "innerHTML" not in read("extension", f), f
    for m in re.finditer(r"innerHTML\s*=\s*`([^`]*)`", read("extension", "content.js")):
        assert "${" not in m.group(1), "content.js innerHTML template must be static"
