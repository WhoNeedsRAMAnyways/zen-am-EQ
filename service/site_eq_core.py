#!/usr/bin/env python3
"""Core request handling for the Site EQ local service: wraps the site-eq CLI and the config files."""
import json, os, re, subprocess
CFG = os.environ.get("SITE_EQ_CONFIG") or os.path.expanduser("~/.config/site-eq")
CLI = os.environ.get("SITE_EQ_CLI") or os.path.expanduser("~/.local/bin/site-eq")
SINK = "site_eq"
def jload(name, default):
    try: return json.load(open(f"{CFG}/{name}.json"))
    except Exception: return default

def run(*a): return subprocess.run(a, capture_output=True, text=True).stdout

def volume():
    m = re.search(r"(\d+)%", run("pactl", "get-sink-volume", SINK))
    return int(m.group(1)) if m else None

def snapshot():
    streams = []
    for line in run(CLI, "list").splitlines():
        m = re.match(r"(EQ|  )\s+(\d+)\s+(.*?)\s*\|\s*(.*)", line)
        if m: streams.append({"routed": m.group(1) == "EQ", "id": int(m.group(2)), "app": m.group(3), "name": m.group(4).strip("\u200e ")})
    st = jload("state", {"preamp_db": 0, "gains": [0]*10, "freqs": [31,62,125,250,500,1000,2000,4000,8000,16000], "q": [1.0]*10})
    auto = jload("auto", {"enabled": False}); auto["enabled"] = jload("settings", {}).get("auto_genre", False)
    P = jload("profiles", {"songs": {}, "artists": {}}); ap = (auto.get("applied") or {})
    plist = [{"kind": k, "key": key, "label": v.get("label", key),
              "active": ap.get("kind") == k and key in (auto.get("songKey"), auto.get("artistKey"))}
             for k, d in (("song", P["songs"]), ("artist", P["artists"])) for key, v in d.items()]
    return {"profiles": plist, "auto": auto, "state": st, "rules": jload("rules", {"rules": []})["rules"], "presets": list(jload("presets", {}).keys()),
            "streams": streams, "volume": volume(), "sink_ok": bool(run("pactl", "list", "short", "sinks").count(SINK))}

def _num(v, lo, hi, what):
    v = float(v)
    if not (lo <= v <= hi): raise ValueError(f"{what} must be between {lo} and {hi}")
    return v

def handle(m):
    if not isinstance(m, dict): raise ValueError("request must be a JSON object")
    c = m.get("cmd")
    if not c: raise ValueError("missing cmd")
    if c == "get": pass
    elif c == "band": run(CLI, "band", str(int(_num(m["n"], 1, 10, "band"))), str(_num(m["db"], -24, 24, "gain (dB)")))
    elif c == "preamp": run(CLI, "preamp", str(_num(m["db"], -30, 12, "preamp (dB)")))
    elif c == "freq": run(CLI, "freq", str(int(_num(m["n"], 1, 10, "band"))), str(_num(m["hz"], 20, 20000, "frequency (Hz)")), str(_num(m.get("q", 1.0), 0.1, 10, "Q")))
    elif c == "preset":
        if m["name"] not in jload("presets", {}): raise ValueError(f"no such preset: {m['name']}")
        run(CLI, "preset", m["name"])               # argv list, no shell, so any name is safe
    elif c == "save":
        name = re.sub(r"[\x00-\x1f]", "", str(m["name"])).strip()[:40]
        if not name: raise ValueError("preset needs a name")
        run(CLI, "save", name)
    elif c == "autoGenre":
        s = jload("settings", {}); s["auto_genre"] = bool(m["on"]); json.dump(s, open(f"{CFG}/settings.json", "w"))
    elif c == "trackTimes":
        s = jload("settings", {}); s["track_times"] = bool(m["on"]); json.dump(s, open(f"{CFG}/settings.json", "w"))
    elif c in ("saveProfile", "deleteProfile"):
        P = jload("profiles", {"songs": {}, "artists": {}}); a = jload("auto", {}); grp = "songs" if m["kind"] == "song" else "artists"
        if m["kind"] not in ("song", "artist"): raise ValueError("kind must be song or artist")
        if c == "saveProfile":
            key = a.get("songKey") if m["kind"] == "song" else a.get("artistKey")
            if not key or not a.get("track"): raise Exception("Nothing is playing on Apple Music to save a profile for.")
            st = jload("state", {})
            label = f'{a["artist"]} – {a["track"]}' if m["kind"] == "song" else a["artist"].split(",")[0].split(" & ")[0]
            P[grp][key] = {"label": label, "preamp_db": st["preamp_db"], "gains": st["gains"]}
        else:
            P[grp].pop(m["key"], None)
        json.dump(P, open(f"{CFG}/profiles.json", "w"), indent=1)
    elif c == "volume": run("pactl", "set-sink-volume", SINK, f"{int(_num(m['pct'], 0, 150, 'volume'))}%")
    elif c in ("addRule", "removeRule"):
        r = jload("rules", {"rules": []})
        if c == "addRule":
            if not any(x["match"] == m["match"] for x in r["rules"]):
                r["rules"].append({"name": m.get("name", m["match"]), "match": m["match"], "regex": False})
        else:
            r["rules"] = [x for x in r["rules"] if x["match"] != m["match"]]
        json.dump(r, open(f"{CFG}/rules.json", "w"), indent=2)
    else: raise ValueError(f"unknown cmd: {c}")
    return snapshot()
