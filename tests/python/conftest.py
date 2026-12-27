"""Shared fixtures. Every test gets its own temp config dir, cache, and a fake PipeWire/MPRIS toolset on PATH,
so nothing ever touches the real system (or the developer's real ~/.config/site-eq)."""
import importlib.machinery, importlib.util, json, os, shutil, stat, subprocess, sys, textwrap
import pytest

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
CLI_PATH = os.path.join(REPO, "bin", "site-eq")
FAKE_TOOL = os.path.join(os.path.dirname(__file__), "fake_tool.py")
TOOLS = ("pactl", "pw-cli", "pw-dump", "playerctl", "rofi", "notify-send", "pkill")

DEFAULT_FAKE = {
    "sinks": [{"index": 10, "name": "alsa_default"}, {"index": 20, "name": "site_eq"}],
    "default_sink": "alsa_default",
    "sink_inputs": [],
    "volume": 100,
    "players": {},
    "node_id": 42,
    "sink_present": True,
    "fail": {},
}


def sink_input(index, name, sink=10, binary="zen-bin", app="Zen"):
    return {"index": index, "sink": sink,
            "properties": {"media.name": name, "application.name": app, "application.process.binary": binary}}


def player(artist, title, status="Playing", url="https://music.apple.com/us/library", album="", art="", position=0, length=0):
    return {"position": position, "length": length, "status": status, "artist": artist, "title": title, "album": album, "url": url, "art": art}


class Env:
    """Handle on the sandbox: config dir, fake tool state/log, helpers."""
    def __init__(self, root):
        self.root = str(root)
        self.cfg = os.path.join(self.root, "cfg"); os.makedirs(self.cfg)
        self.cache = os.path.join(self.root, "cache"); os.makedirs(self.cache)
        self.bin = os.path.join(self.root, "bin"); os.makedirs(self.bin)
        self.state_file = os.path.join(self.root, "fake_state.json")
        self.log_file = os.path.join(self.root, "fake_calls.log")
        open(self.log_file, "w").close()
        json.dump(DEFAULT_FAKE, open(self.state_file, "w"))
        for t in TOOLS:
            p = os.path.join(self.bin, t)
            open(p, "w").write(f'#!/bin/sh\nexec "{sys.executable}" "{FAKE_TOOL}" {t} "$@"\n')
            os.chmod(p, os.stat(p).st_mode | stat.S_IEXEC)
        # The core shells out to the CLI by path. Run it through /bin/sh + sys.executable so tests never depend on
        # /usr/bin/env existing (it doesn't in the Nix build sandbox).
        self.cli = os.path.join(self.bin, "site-eq-cli")
        open(self.cli, "w").write(f'#!/bin/sh\nexec "{sys.executable}" "{CLI_PATH}" "$@"\n')
        os.chmod(self.cli, os.stat(self.cli).st_mode | stat.S_IEXEC)
        for name in ("presets", "genre_map", "rules"):
            shutil.copy(os.path.join(REPO, "config", f"{name}.json"), self.cfg)

    # ---- environment for subprocesses / in-process modules
    def env(self, **extra):
        e = dict(os.environ)
        e.update(SITE_EQ_CONFIG=self.cfg, SITE_EQ_GENRE_CACHE=os.path.join(self.cache, "genres.json"), SITE_EQ_DURATION_CACHE=os.path.join(self.cache, "durations.json"),
                 FAKE_STATE=self.state_file, FAKE_LOG=self.log_file, SITE_EQ_CLI=self.cli,
                 PATH=self.bin + os.pathsep + os.environ["PATH"])
        e.update({k: str(v) for k, v in extra.items()})
        return e

    # ---- fake tool control
    def fake(self, **kw):
        s = json.load(open(self.state_file)); s.update(kw); json.dump(s, open(self.state_file, "w"))
    def fake_state(self): return json.load(open(self.state_file))
    def set_inputs(self, *inputs): self.fake(sink_inputs=list(inputs))
    def set_players(self, **players): self.fake(players=players)
    def calls(self, tool=None):
        out = [json.loads(l) for l in open(self.log_file) if l.strip()]
        return [c for c in out if tool is None or c[0] == tool]
    def clear_calls(self): open(self.log_file, "w").close()
    def pushes(self):
        """Every `pw-cli s <id> Props {...}` call, parsed into {param: value}."""
        res = []
        for c in self.calls("pw-cli"):
            if c[1] == "s":
                toks = c[4].replace("{ params = [", "").replace("] }", "").split()
                res.append({toks[i].strip('"'): float(toks[i + 1]) for i in range(0, len(toks), 2)})
        return res

    # ---- config files
    def write(self, name, obj): json.dump(obj, open(os.path.join(self.cfg, f"{name}.json"), "w"))
    def read(self, name): return json.load(open(os.path.join(self.cfg, f"{name}.json")))
    def exists(self, name): return os.path.exists(os.path.join(self.cfg, f"{name}.json"))
    def settings(self, **kw): self.write("settings", kw)

    def run_cli(self, *args, **kw):
        return subprocess.run([sys.executable, CLI_PATH, *args], capture_output=True, text=True, env=self.env(), timeout=30, **kw)


@pytest.fixture
def env(tmp_path, monkeypatch):
    e = Env(tmp_path)
    for k, v in e.env().items():
        if k.startswith(("SITE_EQ", "FAKE_")) or k == "PATH":
            monkeypatch.setenv(k, v)
    e.settings(ramp_seconds=0)               # instant transitions unless a test asks otherwise
    return e


def _load(path, name):
    loader = importlib.machinery.SourceFileLoader(name, path)
    spec = importlib.util.spec_from_loader(name, loader)
    mod = importlib.util.module_from_spec(spec); loader.exec_module(mod)
    return mod


@pytest.fixture
def se(env):
    """The bin/site-eq module, freshly imported so it picks up this test's SITE_EQ_* env."""
    return _load(CLI_PATH, f"site_eq_cli_{id(env)}")


@pytest.fixture
def core(env):
    sys.modules.pop("site_eq_core", None)
    sys.path.insert(0, os.path.join(REPO, "service"))
    import site_eq_core
    yield site_eq_core
    sys.path.remove(os.path.join(REPO, "service"))
    sys.modules.pop("site_eq_core", None)


@pytest.fixture
def server(env, core):
    sys.modules.pop("site_eq_server", None)
    import site_eq_server
    yield site_eq_server
    sys.modules.pop("site_eq_server", None)


@pytest.fixture
def sync_snap(se):
    """Make apply_snap synchronous + recorded so auto-EQ logic is deterministic."""
    applied = []
    def snap(p):
        applied.append({"preamp_db": p["preamp_db"], "gains": list(p["gains"])})
        s = se.state(); s["preamp_db"] = p["preamp_db"]; s["gains"] = list(p["gains"])
        json.dump(s, open(se.STATE, "w"))
    se.apply_snap = snap
    return applied


@pytest.fixture
def wb(env):
    """bin/site-eq-waybar, freshly imported. rofi/notify/refresh are replaced with recorders:
    set wb.answers to the strings rofi should 'pick' (one per menu), read wb.notes / wb.menus afterwards."""
    sys.modules.pop("site_eq_core", None)
    mod = _load(os.path.join(REPO, "extensions", "waybar", "bin", "site-eq-waybar"), f"site_eq_waybar_{id(env)}")
    mod.answers, mod.notes, mod.menus, mod.refreshed = [], [], [], []
    def pick(prompt, items, current=None):
        mod.menus.append((prompt, list(items)))
        return mod.answers.pop(0) if mod.answers else None
    mod.pick = pick
    mod.notify = mod.notes.append
    mod.refresh = lambda: mod.refreshed.append(1)
    yield mod
    sys.modules.pop("site_eq_core", None)


@pytest.fixture(autouse=True)
def _no_real_network(monkeypatch):
    """No test may reach the real iTunes API. Tests that exercise lookups patch urlopen themselves (their patch wins)."""
    import urllib.request
    real = urllib.request.urlopen
    def guarded(req, *a, **k):
        url = req if isinstance(req, str) else req.full_url
        if url.startswith(("http://127.0.0.1", "http://localhost")): return real(req, *a, **k)     # our own test servers
        raise OSError("network is disabled in tests")
    monkeypatch.setattr(urllib.request, "urlopen", guarded)


@pytest.fixture
def wb_real(env):
    """bin/site-eq-waybar with its real rofi/notify/refresh code, running against the fake rofi / notify-send / pkill."""
    sys.modules.pop("site_eq_core", None)
    mod = _load(os.path.join(REPO, "extensions", "waybar", "bin", "site-eq-waybar"), f"site_eq_waybar_real_{id(env)}")
    mod.shown = lambda: open(env.log_file + ".rofi").read().split("\n")
    yield mod
    sys.modules.pop("site_eq_core", None)
