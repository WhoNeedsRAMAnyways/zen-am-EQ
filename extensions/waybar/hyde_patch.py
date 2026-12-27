#!/usr/bin/env python3
"""Wire the Apple Music EQ miniplayer into a HyDE Waybar setup. Idempotent: running it again changes nothing.

  hyde_patch.py [--config-dir DIR] [--reload] [--quiet]

Used by `install.sh --hyde`, and by the guard (a systemd path unit) that re-applies it whenever HyDE replaces
config.jsonc, which is what a layout switch does."""
import argparse, os, re, shutil, subprocess, sys

HERE = os.path.dirname(os.path.realpath(__file__))
MODULE_SRC = os.path.join(HERE, "module", "custom-apple-music-eq.jsonc")
CSS_SRC = os.path.join(HERE, "module", "style.css")
MARK_A, MARK_B = "/* >>> apple-music-eq >>> */", "/* <<< apple-music-eq <<< */"
SECTIONS = ("modules-left", "modules-center", "modules-right")     # where to put the miniplayer, in order of preference


def has_miniplayer(cfg_text): return '"group/apple-music-eq"' in cfg_text


def patch_config_text(s):
    """Return (new_text, where) with the miniplayer added to the bar, or (s, None) if it's already there / can't be."""
    if has_miniplayer(s): return s, "present"
    pills = '"group/pill#' in s                                     # HyDE's pill layouts wrap groups in styled bubbles
    for sect in SECTIONS:
        m = re.search(r'("%s"\s*:\s*\[)(.*?)(\])' % sect, s, re.S)
        if not m: continue
        items = m.group(2).rstrip(); sep = "," if items.strip() and not items.endswith(",") else ""
        entry = '"group/pill#music"' if pills else '"group/apple-music-eq"'
        new = m.group(1) + items + sep + "\n        " + entry + "\n    " + m.group(3)
        if pills:
            new += ',\n    "group/pill#music": {\n        "orientation": "inherit",\n        "modules": [\n            "group/apple-music-eq"\n        ]\n    }'
        return s[:m.start()] + new + s[m.end():], sect
    return s, None


def patch_config(cfg_dir, log=print):
    p = os.path.join(cfg_dir, "config.jsonc")
    if not os.path.exists(p): log("! no config.jsonc found: add the module to your bar yourself"); return False
    s = open(p).read(); new, where = patch_config_text(s)
    if where == "present": log("config.jsonc already has the miniplayer"); return False
    if where is None: log('! couldn\'t find modules-left/center/right in config.jsonc: add "group/apple-music-eq" yourself'); return False
    bak = p + ".amq-backup"
    if not os.path.exists(bak): shutil.copy(p, bak)                  # keep the first (pre-patch) copy
    tmp = p + ".amq-tmp"; open(tmp, "w").write(new); os.replace(tmp, p)
    log(f"added the miniplayer to {where} in config.jsonc (backup: config.jsonc.amq-backup)"); return True


def patch_css(cfg_dir, log=print):
    u = os.path.join(cfg_dir, "user-style.css")
    body = open(CSS_SRC).read().split("*/", 1)[-1].strip()
    block = f"{MARK_A}\n{body}\n{MARK_B}\n"
    cur = open(u).read() if os.path.exists(u) else ""
    stripped = re.sub(re.escape(MARK_A) + r".*?" + re.escape(MARK_B) + r"\n?", "", cur, flags=re.S)
    new = stripped.rstrip() + ("\n\n" if stripped.strip() else "") + block
    if new == cur: return False
    open(u, "w").write(new); log("updated user-style.css"); return True


def link_module(cfg_dir):
    d = os.path.join(cfg_dir, "modules"); os.makedirs(d, exist_ok=True)
    dst = os.path.join(d, "custom-apple-music-eq.jsonc")
    if os.path.islink(dst) and os.path.realpath(dst) == os.path.realpath(MODULE_SRC): return False
    if os.path.lexists(dst): os.remove(dst)
    os.symlink(MODULE_SRC, dst); return True


def main(argv=None):
    ap = argparse.ArgumentParser(); ap.add_argument("--config-dir"); ap.add_argument("--reload", action="store_true"); ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args(argv)
    cfg = a.config_dir or os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "waybar")
    if not os.path.isdir(cfg): print(f"No {cfg} found: is Waybar/HyDE set up?"); return 1
    log = (lambda *_: None) if a.quiet else print
    changed = [link_module(cfg), patch_config(cfg, log), patch_css(cfg, log)]
    if a.reload and any(changed):
        subprocess.run(["pkill", "-USR2", "-u", str(os.getuid()), "-x", "waybar"], capture_output=True)
        log("reloaded Waybar")
    return 0


if __name__ == "__main__":
    sys.exit(main())
