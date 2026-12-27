#!/usr/bin/env bash
# Installs Site EQ for the current user: symlinks the CLI + config, installs the systemd user services, starts them.
set -euo pipefail
R="$(cd "$(dirname "$0")" && pwd)"
WAYBAR=0; WBARGS=()
for a in "$@"; do case "$a" in
  --waybar) WAYBAR=1 ;;
  --hyde)   WAYBAR=1; WBARGS+=(--hyde) ;;     # HyDE includes the Waybar miniplayer
  --no-guard) WBARGS+=(--no-guard) ;;   # with --hyde: don't install the layout-switch guard
  -h|--help) echo "usage: ./install.sh [--waybar] [--hyde [--no-guard]]"; echo "  --waybar  also install the optional Waybar miniplayer (extensions/waybar)"; echo "  --hyde    --waybar plus wiring it into a HyDE setup (module, bar pill, theme styling)"; exit 0 ;;
  *) echo "unknown option: $a (try --help)"; exit 2 ;;
esac; done

for dep in pipewire pactl pw-cli pw-dump python3 playerctl; do
  command -v "$dep" >/dev/null || { echo "Missing dependency: $dep"; exit 1; }
done

mkdir -p ~/.local/bin ~/.config/site-eq ~/.config/systemd/user
ln -sfn "$R/bin/site-eq" ~/.local/bin/site-eq
for f in rules.json presets.json genre_map.json filter-chain.conf; do
  # keep a user's existing real file instead of clobbering it
  [ -e ~/.config/site-eq/$f ] && [ ! -L ~/.config/site-eq/$f ] && { echo "keeping existing ~/.config/site-eq/$f"; continue; }
  ln -sfn "$R/config/$f" ~/.config/site-eq/$f
done
for f in site-eq.service site-eq-sink.service; do ln -sfn "$R/systemd/$f" ~/.config/systemd/user/$f; done
sed "s#@REPO@#$R#g" "$R/systemd/site-eq-api.service" > ~/.config/systemd/user/site-eq-api.service   # path differs per machine

systemctl --user daemon-reload
systemctl --user enable --now site-eq-sink.service site-eq.service site-eq-api.service
sleep 1
echo
echo "Installed. Next: load the extension in Zen, then pair it with this token:"
echo "  $(cat ~/.config/site-eq/token)"
if [ "$WAYBAR" = 1 ]; then
  echo
  echo "== Waybar miniplayer =="
  "$R/extensions/waybar/install.sh" ${WBARGS[@]+"${WBARGS[@]}"}
else
  echo
  echo "Optional: ./install.sh --waybar (Waybar miniplayer) or --hyde (same, wired into HyDE)."
fi
