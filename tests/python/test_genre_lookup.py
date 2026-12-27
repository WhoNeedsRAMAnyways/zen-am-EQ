"""lookup_genre(): iTunes Search API client (network is always mocked), caching, result selection."""
import io, json, os, urllib.parse
import pytest


class FakeResponse(io.BytesIO):
    def __enter__(self): return self
    def __exit__(self, *a): return False


@pytest.fixture
def itunes(se, monkeypatch):
    """Patch urlopen; tests set .results and inspect .requests."""
    class T:
        results = []; requests = []; error = None; raw = None
    t = T()
    def urlopen(url, timeout=None):
        t.requests.append((url, timeout))
        if t.error: raise t.error
        body = t.raw if t.raw is not None else json.dumps({"results": t.results}).encode()
        return FakeResponse(body)
    monkeypatch.setattr(se.urllib.request, "urlopen", urlopen)
    return t


def hit(track, artist, genre): return {"trackName": track, "artistName": artist, "primaryGenreName": genre}
TRACK = {"artist": "Daft Punk", "title": "Get Lucky"}


def test_returns_primary_genre(se, itunes):
    itunes.results = [hit("Get Lucky", "Daft Punk, Pharrell Williams", "Pop")]
    assert se.lookup_genre(TRACK) == "Pop"


def test_prefers_result_matching_title_and_artist(se, itunes):
    itunes.results = [hit("Get Lucky (Remix)", "Someone Else", "Dance"), hit("Get Lucky", "Daft Punk", "Electronic")]
    assert se.lookup_genre(TRACK) == "Electronic"


def test_falls_back_to_first_result(se, itunes):
    itunes.results = [hit("Unrelated", "Nobody", "Jazz"), hit("Also Unrelated", "Nobody", "Rock")]
    assert se.lookup_genre(TRACK) == "Jazz"


def test_no_results_is_none_and_not_cached(se, itunes, env):
    itunes.results = []
    assert se.lookup_genre(TRACK) is None
    import os; assert not os.path.exists(se.GCACHE)


def test_title_match_ignores_brackets_and_case(se, itunes):
    itunes.results = [hit("Other", "Other", "Rock"), hit("GET LUCKY [Remastered]", "daft punk", "Dance")]
    assert se.lookup_genre(TRACK) == "Dance"


def test_artist_credit_uses_first_artist(se, itunes):
    itunes.results = [hit("Song", "Main Artist, Guest", "Hip-Hop/Rap")]
    assert se.lookup_genre({"artist": "Main Artist, Guest", "title": "Song"}) == "Hip-Hop/Rap"


def test_long_titles_match_on_first_20_chars(se, itunes):
    long = "A Very Long Song Title That Goes On And On Forever"
    itunes.results = [hit("Nope", "Nope", "Pop"), hit(long + " (Extended)", "Band", "Metal")]
    assert se.lookup_genre({"artist": "Band", "title": long}) == "Metal"


def test_result_is_cached_on_disk(se, itunes, env):
    itunes.results = [hit("Get Lucky", "Daft Punk", "Pop")]
    se.lookup_genre(TRACK)
    assert json.load(open(se.GCACHE)) == {"daft punk|get lucky": "Pop"}


def test_second_lookup_uses_cache_not_network(se, itunes):
    itunes.results = [hit("Get Lucky", "Daft Punk", "Pop")]
    se.lookup_genre(TRACK); se.lookup_genre(TRACK); se.lookup_genre(TRACK)
    assert len(itunes.requests) == 1


def test_cache_key_ignores_decoration(se, itunes):
    itunes.results = [hit("Get Lucky", "Daft Punk", "Pop")]
    se.lookup_genre(TRACK)
    assert se.lookup_genre({"artist": "DAFT PUNK", "title": "Get Lucky (Remastered)"}) == "Pop"
    assert len(itunes.requests) == 1


def test_cache_survives_across_modules(se, itunes, env):
    json.dump({"a|b": "Cached"}, open(se.GCACHE, "w"))
    assert se.lookup_genre({"artist": "A", "title": "B"}) == "Cached"
    assert itunes.requests == []


def test_corrupt_cache_is_ignored(se, itunes, env):
    open(se.GCACHE, "w").write("not json")
    itunes.results = [hit("Get Lucky", "Daft Punk", "Pop")]
    assert se.lookup_genre(TRACK) == "Pop"


def test_cache_directory_is_created(se, itunes, env, monkeypatch, tmp_path):
    se.GCACHE = str(tmp_path / "deep" / "dir" / "genres.json")
    itunes.results = [hit("Get Lucky", "Daft Punk", "Pop")]
    se.lookup_genre(TRACK)
    assert json.load(open(se.GCACHE))


def test_request_goes_to_itunes_with_encoded_query_and_timeout(se, itunes):
    itunes.results = [hit("x", "y", "Pop")]
    se.lookup_genre({"artist": "Sigur Rós", "title": "Hoppípolla & more"})
    url, timeout = itunes.requests[0]
    assert url.startswith("https://itunes.apple.com/search?") and timeout == 6
    q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
    assert q["term"] == ["Sigur Rós Hoppípolla & more"] and q["entity"] == ["song"] and q["media"] == ["music"] and q["limit"] == ["25"]


def test_only_artist_and_title_are_sent(se, itunes):
    itunes.results = [hit("x", "y", "Pop")]
    se.lookup_genre({"artist": "A", "title": "B", "album": "SECRET ALBUM"})
    assert "SECRET" not in itunes.requests[0][0]


def test_network_error_propagates(se, itunes):
    itunes.error = OSError("offline")
    with pytest.raises(OSError):
        se.lookup_genre(TRACK)


def test_timeout_propagates(se, itunes):
    itunes.error = TimeoutError("slow")
    with pytest.raises(TimeoutError):
        se.lookup_genre(TRACK)


def test_bad_json_propagates(se, itunes):
    itunes.raw = b"<html>rate limited</html>"
    with pytest.raises(ValueError):
        se.lookup_genre(TRACK)


def test_failed_lookup_is_not_cached(se, itunes, env):
    itunes.error = OSError("x")
    with pytest.raises(OSError): se.lookup_genre(TRACK)
    import os; assert not os.path.exists(se.GCACHE)


def test_https_only(se, itunes):
    itunes.results = [hit("x", "y", "Pop")]
    se.lookup_genre(TRACK)
    assert itunes.requests[0][0].startswith("https://")


# ---------------------------------------------------------------- the lookup ladder (song length / genre consistency)
import io as _io
import time as _time
import urllib.parse as _up


def _scripted(monkeypatch, by_term, calls=None):
    """urlopen stand-in: returns by_term[term] (a list of result dicts) or no results."""
    import urllib.request
    def fake(url, timeout=0):
        q = _up.parse_qs(_up.urlparse(url).query); term = q["term"][0]
        if calls is not None: calls.append((term, q["limit"][0]))
        return _io.StringIO(json.dumps({"results": by_term.get(term, [])}))
    monkeypatch.setattr(urllib.request, "urlopen", fake)


def R(name, artist, ms=200000, genre="Hip-Hop/Rap"):
    return {"trackName": name, "artistName": artist, "primaryGenreName": genre, "trackTimeMillis": ms}


def test_multi_artist_credit_searches_the_first_artist_only(se, env, monkeypatch):
    calls = []; _scripted(monkeypatch, {"Alpha Big Song": [R("Big Song", "Alpha")]}, calls)
    assert se.lookup_duration({"artist": "Alpha & Beta", "title": "Big Song"}) == 200.0
    assert calls == [("Alpha Big Song", "25")]                          # the old "Alpha & Beta Big Song" returned nothing


def test_comma_and_feat_credits_work_too(se, env, monkeypatch):
    for art in ("Alpha, Beta", "Alpha feat. Beta", "Alpha and Beta", "Alpha ft. Beta"):
        _scripted(monkeypatch, {"Alpha Big Song": [R("Big Song", "Alpha, Beta")]})
        assert se.lookup_duration({"artist": art, "title": "Big Song"}) == 200.0, art
        os.remove(se.DCACHE)


def test_title_decorations_are_stripped_from_the_query(se, env, monkeypatch):
    calls = []; _scripted(monkeypatch, {"Alpha Big Song": [R("Big Song (feat. Beta)", "Alpha")]}, calls)
    assert se.lookup_duration({"artist": "Alpha", "title": "Big Song (feat. Beta) - Remastered 2011"}) == 200.0
    assert calls[0][0] == "Alpha Big Song"


def test_falls_back_to_title_only_filtered_by_artist(se, env, monkeypatch):
    calls = []
    _scripted(monkeypatch, {"Big Song": [R("Big Song", "Someone Else"), R("Big Song", "Alpha", 301000)]}, calls)
    assert se.lookup_duration({"artist": "Alpha", "title": "Big Song"}) == 301.0
    assert [c[0] for c in calls] == ["Alpha Big Song", "Big Song"] and calls[1][1] == "50"


def test_never_accepts_a_different_artists_song(se, env, monkeypatch):
    _scripted(monkeypatch, {"Alpha Big Song": [R("Big Song", "Totally Different")], "Big Song": [R("Big Song", "Totally Different")]})
    assert se.lookup_duration({"artist": "Alpha", "title": "Big Song"}) is None


def test_never_accepts_a_different_title(se, env, monkeypatch):
    _scripted(monkeypatch, {"Alpha Big Song": [R("Another Tune", "Alpha")]})
    assert se.lookup_duration({"artist": "Alpha", "title": "Big Song"}) is None


def test_gives_up_after_three_queries(se, env, monkeypatch):
    calls = []; _scripted(monkeypatch, {}, calls)
    assert se.lookup_duration({"artist": "Alpha & Beta", "title": "Big Song"}) is None
    assert len(calls) == 3 and calls[2][0] == "Alpha & Beta Big Song"       # last resort: the full original string


def test_single_artist_plain_title_makes_no_redundant_queries(se, env, monkeypatch):
    calls = []; _scripted(monkeypatch, {}, calls)
    se.lookup_duration({"artist": "Alpha", "title": "Big Song"})
    assert [c[0] for c in calls] == ["Alpha Big Song", "Big Song"]


def test_symbols_in_artist_names_match(se, env, monkeypatch):
    _scripted(monkeypatch, {"$Alpha$ Big Song": [R("Big Song", "$Alpha$")]})
    assert se.lookup_duration({"artist": "$Alpha$ & Beta", "title": "Big Song"}) == 200.0


def test_a_miss_is_retried_only_after_a_day(se, env, monkeypatch):
    calls = []; _scripted(monkeypatch, {}, calls)
    t = {"artist": "Alpha", "title": "Big Song"}
    assert se.lookup_duration(t) is None and se.lookup_duration(t) is None
    assert len(calls) == 2                                                  # one ladder run (2 distinct queries), not two
    key = "alpha|big song"; d = json.load(open(se.DCACHE)); assert d[key] < 0
    d[key] = -(_time.time() - 2 * 86400); json.dump(d, open(se.DCACHE, "w"))
    _scripted(monkeypatch, {"Alpha Big Song": [R("Big Song", "Alpha", 150000)]})
    assert se.lookup_duration(t) == 150.0                                   # found on the retry


def test_old_zero_entries_from_earlier_versions_are_retried(se, env, monkeypatch):
    os.makedirs(os.path.dirname(se.DCACHE), exist_ok=True); json.dump({"alpha|big song": 0.0}, open(se.DCACHE, "w"))
    _scripted(monkeypatch, {"Alpha Big Song": [R("Big Song", "Alpha", 99000)]})
    assert se.lookup_duration({"artist": "Alpha", "title": "Big Song"}) == 99.0


def test_merge_without_fetch_ignores_recorded_misses(se, env):
    os.makedirs(os.path.dirname(se.DCACHE), exist_ok=True); json.dump({"alpha|big song": -_time.time()}, open(se.DCACHE, "w"))
    env.write("auto", {"songKey": "alpha|big song"})
    se.merge_duration({"artist": "Alpha", "title": "Big Song"}, "alpha|big song", fetch=False)
    assert "duration" not in env.read("auto")


def test_genre_still_uses_the_first_result_when_nothing_matches_strictly(se, env, monkeypatch):
    _scripted(monkeypatch, {"Alpha Big Song": [R("Something Close", "Alpha Band", genre="Rock")]})
    assert se.lookup_genre({"artist": "Alpha", "title": "Big Song"}) == "Rock"
    assert se.lookup_duration({"artist": "Alpha", "title": "Big Song"}) is None      # but no length from a loose guess


def test_genre_lookup_for_multi_artist_song_now_succeeds(se, env, monkeypatch):
    _scripted(monkeypatch, {"Alpha Big Song": [R("Big Song", "Alpha", genre="Hip-Hop/Rap")]})
    assert se.lookup_genre({"artist": "Alpha & Beta", "title": "Big Song"}) == "Hip-Hop/Rap"
    assert json.load(open(se.DCACHE))["alpha beta|big song"] == 200.0            # and the length rode along for free
