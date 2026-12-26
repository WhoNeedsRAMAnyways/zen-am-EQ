#!/usr/bin/env bash
# Installs Site EQ for the current user: symlinks the CLI + config, installs the systemd user services, starts them.
set -euo pipefail
R="$(cd "$(dirname "$0")" && pwd)"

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
