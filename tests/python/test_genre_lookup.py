"""lookup_genre(): iTunes Search API client (network is always mocked), caching, result selection."""
import io, json, urllib.parse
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
    assert q["term"] == ["Sigur Rós Hoppípolla & more"] and q["entity"] == ["song"] and q["media"] == ["music"] and q["limit"] == ["10"]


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
