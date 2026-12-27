#!/usr/bin/env python3
"""A stand-in for pactl / pw-cli / pw-dump / playerctl so the whole stack can be tested without PipeWire.

Usage (via per-tool wrapper scripts):  fake_tool.py <tool> <args...>
State lives in $FAKE_STATE (JSON), every invocation is appended to $FAKE_LOG as one JSON line.
"""
import json, os, re, sys

tool, args = os.path.basename(sys.argv[1]), sys.argv[2:]
SF, LOG = os.environ["FAKE_STATE"], os.environ["FAKE_LOG"]
st = json.load(open(SF))
with open(LOG, "a") as f:
    f.write(json.dumps([tool] + args) + "\n")

def save():
    json.dump(st, open(SF, "w"))

def sink_index(name):
    if name == "@DEFAULT_SINK@":
        name = st["default_sink"]
    for s in st["sinks"]:
        if s["name"] == name:
            return s["index"]

if st.get("fail", {}).get(tool):
    print(f"{tool}: simulated failure", file=sys.stderr)
    sys.exit(1)

if tool == "pactl":
    if args[:2] == ["-f", "json"] and args[2:] == ["list", "sink-inputs"]:
        print(json.dumps(st["sink_inputs"]))
    elif args[:2] == ["-f", "json"] and args[2:] == ["list", "sinks"]:
        print(json.dumps(st["sinks"]))
    elif args == ["list", "short", "sinks"]:
        for s in st["sinks"]:
            print(f"{s['index']}\t{s['name']}\tPipeWire\ts32le 2ch 48000Hz\tRUNNING")
    elif args[0] == "get-sink-volume":
        p = st["volume"]
        print(f"Volume: front-left: {p*655} / {p}% / 0.00 dB,   front-right: {p*655} / {p}% / 0.00 dB")
    elif args[0] == "set-sink-volume":
        st["volume"] = int(re.match(r"(\d+)%", args[2]).group(1)); save()
    elif args[0] == "move-sink-input":
        idx, target = int(args[1]), sink_index(args[2])
        if target is None:
            print("Failure: No such sink", file=sys.stderr); sys.exit(1)
        for i in st["sink_inputs"]:
            if i["index"] == idx:
                i["sink"] = target
        save()
elif tool == "pw-dump":
    out = []
    if st.get("sink_present", True):
        out.append({"id": st["node_id"], "info": {"props": {"node.name": "site_eq"}}})
    out.append({"id": 1, "info": {"props": {"node.name": "something_else"}}})
    print(json.dumps(out))
elif tool == "rofi":
    # records the menu it was shown; answers with st["rofi_answer"] (None = the user pressed Esc)
    open(os.environ["FAKE_LOG"] + ".rofi", "w").write(sys.stdin.read())
    if st.get("rofi_answer") is None: sys.exit(1)
    print(st["rofi_answer"])
elif tool in ("notify-send", "pkill"):
    pass  # the call log is the assertion
elif tool == "pw-cli":
    pass  # parameter pushes are visible in the call log
elif tool == "playerctl":
    if args == ["-l"]:
        for name in st["players"]:
            print(name)
    elif args[0] == "-p" and args[2] == "position":
        print(st["players"].get(args[1], {}).get("position", 0))
    elif args[0] == "-p" and args[2] == "metadata" and args[3] == "mpris:length":
        print(int(st["players"].get(args[1], {}).get("length", 0) * 1e6))
    elif args[0] == "-p" and args[2] == "metadata":
        p = st["players"].get(args[1])
        if p is None:
            print(f"No player found with name: {args[1]}", file=sys.stderr); sys.exit(1)
        fmt = args[args.index("--format") + 1] if "--format" in args else "{{title}}"
        fields = {"status": p["status"], "artist": p["artist"], "title": p["title"], "album": p.get("album", ""),
                  "xesam:url": p["url"], "mpris:artUrl": p.get("art", "")}
        for k, v in fields.items(): fmt = fmt.replace("{{" + k + "}}", v)
        print(fmt)
else:
    sys.exit(f"fake_tool: unknown tool {tool}")
