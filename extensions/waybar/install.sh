#!/usr/bin/env bash
# Optional Waybar miniplayer for Apple Music EQ. Usually run via:  ./install.sh --waybar   or   ./install.sh --hyde
#   (no flag)  link the scripts into ~/.local/bin and print what to add to your Waybar config
#   --hyde     also wire it into a HyDE setup: module file, pill in the bar, theme-following CSS, reload Waybar, and a
#              small systemd path unit that re-applies all that whenever HyDE regenerates config.jsonc (layout switch)
#   --no-guard with --hyde: skip that path unit
set -euo pipefail
W="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HYDE=0; GUARD=1
for a in "$@"; do case "$a" in --hyde) HYDE=1 ;; --no-guard) GUARD=0 ;; *) echo "unknown option: $a"; exit 2 ;; esac; done

warn() { echo "  ! $*"; }
for dep in rofi notify-send playerctl; do command -v "$dep" >/dev/null || warn "missing '$dep' (needed for the EQ menu / notifications)"; done
python3 - <<'PY' 2>/dev/null || warn "python GTK3 + gtk-layer-shell bindings not found: the popout player won't open (the bar module and rofi menu still work)"
import gi
gi.require_version("Gtk", "3.0"); gi.require_version("GtkLayerShell", "0.1")
PY

mkdir -p ~/.local/bin
ln -sfn "$W/bin/site-eq-waybar" ~/.local/bin/site-eq-waybar
ln -sfn "$W/bin/site-eq-popup" ~/.local/bin/site-eq-popup
echo "Linked site-eq-waybar and site-eq-popup into ~/.local/bin (make sure that's on the PATH Waybar starts with)."

if [ "$HYDE" = 1 ]; then
  CFG="${XDG_CONFIG_HOME:-$HOME/.config}/waybar"
  [ -d "$CFG" ] || { echo "No $CFG found: is Waybar/HyDE set up?"; exit 1; }
  mkdir -p "$CFG/modules"
  ln -sfn "$W/module/custom-apple-music-eq.jsonc" "$CFG/modules/custom-apple-music-eq.jsonc"

  python3 "$W/hyde_patch.py" --config-dir "$CFG"
  pkill -USR2 -x waybar 2>/dev/null && echo "Reloaded Waybar." || echo "Waybar isn't running: start it to see the miniplayer."
  if [ "$GUARD" = 1 ] && command -v systemctl >/dev/null; then
    U="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"; mkdir -p "$U"
    for f in site-eq-waybar-guard.path site-eq-waybar-guard.service; do
      sed "s#@W@#$W#g; s#@CFG@#$CFG#g" "$W/systemd/$f" > "$U/$f"
    done
    systemctl --user daemon-reload
    systemctl --user enable --now site-eq-waybar-guard.path >/dev/null 2>&1 \
      && echo "Guard on: the miniplayer is re-added automatically after a HyDE layout switch (disable: systemctl --user disable --now site-eq-waybar-guard.path)." \
      || echo "! couldn't enable the guard unit; after a layout switch, re-run ./install.sh --hyde"
  else
    echo "No guard: after a HyDE layout switch (which regenerates config.jsonc), re-run ./install.sh --hyde."
  fi
else
  cat <<MSG

Add the module to your Waybar config:
  1. Include the module file:  "include": ["$W/module/custom-apple-music-eq.jsonc"]
  2. Put "group/apple-music-eq" in modules-left / center / right (or inside one of your groups).
  3. Optional styling: append $W/module/style.css to your Waybar style.css.
On HyDE, run  ./install.sh --hyde  instead and it does all of this for you.
MSG
fi
