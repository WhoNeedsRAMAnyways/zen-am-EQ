"""Pure helpers in bin/site-eq: title normalisation, rule matching, genre->preset mapping, state/settings defaults."""
import json
import pytest


# ---------------------------------------------------------------- norm
@pytest.mark.parametrize("raw,expected", [
    ("Hello World", "hello world"),
    ("HELLO   WORLD", "hello world"),
    ("  padded  ", "padded"),
    ("Song (feat. Someone)", "song"),
    ("Song [Remastered 2011]", "song"),
    ("Song (Live) [Deluxe]", "song"),
    ("[Intro] Title", "title"),
    ("Rock & Roll", "rock roll"),
    ("Don't Stop", "don t stop"),
    ("AC/DC", "ac dc"),
    ("$uicideboy$", "uicideboy"),
    ("Beyoncé", "beyonc"),               # non-ascii letters are dropped (documented behaviour)
    ("1999", "1999"),
    ("!!!", ""),
    ("", ""),
    ("   ", ""),
    ("a-b_c.d", "a b c d"),
    ("Title (unclosed", "title unclosed"),
    ("((nested))", ""),
])
def test_norm(se, raw, expected):
    assert se.norm(raw) == expected


def test_norm_is_idempotent(se):
    for s in ["Hello, World!", "Song (feat. X)", "A  B", "$uicideboy$"]:
        assert se.norm(se.norm(s)) == se.norm(s)


def test_norm_treats_remaster_and_original_as_same(se):
    assert se.norm("Bohemian Rhapsody (Remastered 2011)") == se.norm("Bohemian Rhapsody")


# ---------------------------------------------------------------- wanted
RULES = [{"match": "Apple Music"}]

@pytest.mark.parametrize("title,expected", [
    ("Funni car game - Playlist - Apple Music", True),
    ("apple music", True),
    ("APPLE MUSIC", True),
    ("Apple  Music", False),                    # substring match is literal
    ("YouTube", False),
    ("", False),
    ("\u200eFunni car game - Playlist - Apple Music", True),   # Zen prefixes a left-to-right mark
])
def test_wanted_substring(se, title, expected):
    assert se.wanted(title, RULES) is expected


def test_wanted_no_rules(se):
    assert se.wanted("anything", []) is False


def test_wanted_any_rule_matches(se):
    rules = [{"match": "Spotify"}, {"match": "Apple Music"}, {"match": "Bandcamp"}]
    assert se.wanted("Bandcamp - Daily", rules)
    assert se.wanted("Spotify - Web Player", rules)
    assert not se.wanted("Netflix", rules)


@pytest.mark.parametrize("pattern,title,expected", [
    (r"^Apple Music$", "Apple Music", True),
    (r"^Apple Music$", "My Apple Music", False),
    (r"(Apple|Spotify)", "Spotify", True),
    (r"\d{3}", "Track 123", True),
    (r"\d{3}", "Track 12", False),
    (r"apple", "Apple Music", False),            # regex rules are case-sensitive unless you write (?i)
    (r"(?i)apple", "Apple Music", True),
])
def test_wanted_regex(se, pattern, title, expected):
    assert se.wanted(title, [{"match": pattern, "regex": True}]) is expected


def test_regex_flag_false_treats_pattern_literally(se):
    assert not se.wanted("Apple Music", [{"match": "A.*c", "regex": False}])
    assert se.wanted("A.*c here", [{"match": "A.*c", "regex": False}])


def test_invalid_regex_is_skipped_not_fatal(se):
    rules = [{"match": "([unclosed", "regex": True}, {"match": "Apple Music"}]
    assert se.wanted("Apple Music", rules) is True       # the later, valid rule still works
    assert se.wanted("Other", rules) is False


def test_only_invalid_regex_matches_nothing(se):
    assert se.wanted("x", [{"match": "(", "regex": True}]) is False


# ---------------------------------------------------------------- preset_for
@pytest.fixture
def gmap(env):
    return env.read("genre_map")


@pytest.mark.parametrize("genre,preset", [
    ("Rock", "Rock"), ("rock", "Rock"), ("ROCK", "Rock"),
    ("Hip-Hop/Rap", "Hip-Hop"), ("R&B/Soul", "R&B"), ("Dance", "Electronic"),
    ("Alternative", "Rock"), ("Heavy Metal", "Metal"), ("Singer/Songwriter", "Acoustic"),
    ("K-Pop", "Pop"), ("Country", "Country"), ("Jazz", "Jazz"), ("Classical", "Classical"),
    ("Latin", "Pop"), ("Blues", "Jazz"),
])
def test_preset_for_exact(se, gmap, genre, preset):
    assert se.preset_for(genre, gmap) == preset


@pytest.mark.parametrize("genre,preset", [
    ("Alternative Rock", "Rock"),          # substring: 'alternative' (longest) wins over 'rock'
    ("Indie Pop/Folk", "Pop"),
    ("Progressive Metal", "Metal"),
    ("Smooth Jazz", "Jazz"),
    ("Deep House", "Electronic"),
    ("Contemporary R&B", "R&B"),
])
def test_preset_for_substring(se, gmap, genre, preset):
    assert se.preset_for(genre, gmap) == preset


@pytest.mark.parametrize("genre", ["Reggae", "Unknown Genre", "Soundtrack", "", "World", "Christian"])
def test_preset_for_unmapped_is_none(se, gmap, genre):
    assert se.preset_for(genre, gmap) is None


def test_preset_for_prefers_longest_substring(se):
    g = {"map": {"rock": "A", "hard rock": "B"}}
    assert se.preset_for("Super Hard Rock Band", g) == "B"


def test_preset_for_exact_beats_substring(se):
    g = {"map": {"pop": "Pop", "pop rock": "Rock"}}
    assert se.preset_for("Pop", g) == "Pop"


# ---------------------------------------------------------------- state / settings / load
def test_state_default_when_missing(se):
    s = se.state()
    assert s["preamp_db"] == 0 and s["gains"] == [0] * 10 and len(s["freqs"]) == 10 and s["q"] == [1.0] * 10
    assert s["freqs"] == [31, 62, 125, 250, 500, 1000, 2000, 4000, 8000, 16000]


def test_state_default_when_corrupt(se, env):
    open(se.STATE, "w").write("{not json")
    assert se.state()["gains"] == [0] * 10


def test_state_roundtrip(se, env):
    st = {"preamp_db": -3, "gains": list(range(10)), "freqs": [1] * 10, "q": [2.0] * 10}
    json.dump(st, open(se.STATE, "w"))
    assert se.state() == st


def test_settings_default_has_auto_genre_off(se, env):
    import os; os.remove(se.SETTINGS)                    # the fixture pre-writes ramp_seconds=0
    assert se.settings() == {"auto_genre": False}


def test_settings_read(se, env):
    env.settings(auto_genre=True, ramp_seconds=2.5)
    assert se.settings() == {"auto_genre": True, "ramp_seconds": 2.5}


def test_settings_corrupt_falls_back(se, env):
    open(se.SETTINGS, "w").write("garbage")
    assert se.settings() == {"auto_genre": False}


def test_load_reads_named_json(se, env):
    env.write("rules", {"rules": [{"match": "x"}]})
    assert se.load("rules") == {"rules": [{"match": "x"}]}


def test_load_missing_raises(se):
    with pytest.raises(FileNotFoundError):
        se.load("does_not_exist")


def test_paths_follow_env(se, env):
    assert se.CFG == env.cfg
    assert se.STATE == env.cfg + "/state.json"
    assert se.GCACHE.startswith(env.cache)


def test_importing_the_script_does_not_run_main(env, capsys):
    import importlib.machinery, importlib.util
    from conftest import CLI_PATH
    loader = importlib.machinery.SourceFileLoader("site_eq_import_check", CLI_PATH)
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("site_eq_import_check", loader))
    loader.exec_module(mod)
    assert capsys.readouterr().out == ""
