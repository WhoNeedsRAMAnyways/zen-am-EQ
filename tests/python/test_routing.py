"""route_once(): moves matching browser streams into the Site EQ sink and back out again."""
import json
from conftest import sink_input

DEFAULT, EQ = 10, 20


def moves(env):
    return [c[1:] for c in env.calls("pactl") if c[1] == "move-sink-input"]


def test_matching_stream_moves_into_eq(se, env):
    env.set_inputs(sink_input(1, "Funni car game - Apple Music"))
    se.route_once()
    assert moves(env) == [["move-sink-input", "1", "site_eq"]]
    assert env.fake_state()["sink_inputs"][0]["sink"] == EQ


def test_non_matching_stream_untouched(se, env):
    env.set_inputs(sink_input(1, "Some Podcast"))
    se.route_once()
    assert moves(env) == []


def test_already_routed_matching_stream_left_alone(se, env):
    env.set_inputs(sink_input(1, "Apple Music", sink=EQ))
    se.route_once()
    assert moves(env) == []


def test_unwanted_browser_stream_on_eq_is_moved_back(se, env):
    env.set_inputs(sink_input(1, "Some Podcast", sink=EQ, binary="zen-bin"))
    se.route_once()
    assert moves(env) == [["move-sink-input", "1", "@DEFAULT_SINK@"]]
    assert env.fake_state()["sink_inputs"][0]["sink"] == DEFAULT


def test_firefox_stream_also_moved_back(se, env):
    env.set_inputs(sink_input(1, "Nope", sink=EQ, binary="firefox", app="Firefox"))
    se.route_once()
    assert len(moves(env)) == 1


def test_non_browser_stream_on_eq_is_never_stolen_back(se, env):
    """Someone manually pointed mpv at Site EQ: we must not kick it out."""
    env.set_inputs(sink_input(1, "movie.mkv", sink=EQ, binary="mpv", app="mpv"))
    se.route_once()
    assert moves(env) == []


def test_non_browser_matching_stream_is_routed(se, env):
    env.set_inputs(sink_input(1, "Fake Tab - Apple Music", binary="paplay", app="paplay"))
    se.route_once()
    assert len(moves(env)) == 1


def test_mixed_streams(se, env):
    env.set_inputs(sink_input(1, "Apple Music"), sink_input(2, "YouTube"), sink_input(3, "Apple Music #2"),
                   sink_input(4, "Old tab", sink=EQ))
    se.route_once()
    assert sorted(m[1] for m in moves(env)) == ["1", "3", "4"]
    by = {i["index"]: i["sink"] for i in env.fake_state()["sink_inputs"]}
    assert by == {1: EQ, 2: DEFAULT, 3: EQ, 4: DEFAULT}


def test_no_site_eq_sink_means_no_moves(se, env):
    env.fake(sinks=[{"index": 10, "name": "alsa_default"}])
    env.set_inputs(sink_input(1, "Apple Music"))
    se.route_once()
    assert moves(env) == []


def test_no_streams_is_fine(se, env):
    se.route_once()
    assert moves(env) == []


def test_stream_without_media_name(se, env):
    env.set_inputs({"index": 1, "sink": DEFAULT, "properties": {}})
    se.route_once()
    assert moves(env) == []


def test_rules_reload_each_call(se, env):
    env.set_inputs(sink_input(1, "Bandcamp Daily"))
    se.route_once(); assert moves(env) == []
    env.write("rules", {"rules": [{"match": "Bandcamp"}]})
    se.route_once(); assert len(moves(env)) == 1


def test_regex_rule_routes(se, env):
    env.write("rules", {"rules": [{"match": r"^(Spotify|Tidal)", "regex": True}]})
    env.set_inputs(sink_input(1, "Tidal - Home"), sink_input(2, "My Tidal"))
    se.route_once()
    assert [m[1] for m in moves(env)] == ["1"]


def test_bad_regex_rule_does_not_stop_other_rules(se, env):
    env.write("rules", {"rules": [{"match": "([", "regex": True}, {"match": "Apple Music"}]})
    env.set_inputs(sink_input(1, "Apple Music"))
    se.route_once()
    assert len(moves(env)) == 1


def test_removing_a_rule_returns_stream_to_default(se, env):
    env.set_inputs(sink_input(1, "Apple Music"))
    se.route_once()
    env.write("rules", {"rules": []})
    se.route_once()
    assert env.fake_state()["sink_inputs"][0]["sink"] == DEFAULT


def test_routing_is_idempotent(se, env):
    env.set_inputs(sink_input(1, "Apple Music"))
    se.route_once(); se.route_once(); se.route_once()
    assert len(moves(env)) == 1


# ---------------------------------------------------------------- inputs()
def test_inputs_returns_empty_when_pactl_fails(se, env):
    env.fake(fail={"pactl": True})
    assert se.inputs() == []


def test_inputs_parses_json(se, env):
    env.set_inputs(sink_input(7, "x"))
    assert se.inputs()[0]["index"] == 7
