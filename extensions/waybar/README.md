# Waybar miniplayer (optional extension)

Cover art, transport buttons and the current Apple Music track in a Waybar pill, with a lock-screen-style popout and a rofi EQ menu. See the [main README](../../README.md#waybar-miniplayer) for what it does and how to use it.

```sh
../../install.sh --waybar    # or: --hyde
```

| Path | What |
|---|---|
| `bin/site-eq-waybar` | Bar status (JSON), cover-art path, rofi EQ menu, volume and transport commands |
| `bin/site-eq-popup` | The GTK3 + gtk-layer-shell popout player (`--demo` renders neutral demo data) |
| `module/custom-apple-music-eq.jsonc` | The Waybar module group (cover, prev, play/pause, title, next) |
| `module/style.css` | Optional styles using HyDE's `@wb-*` / `@main-*` color variables |
| `rofi/site-eq.rasi` | The menu theme, importing HyDE's generated `~/.config/rofi/theme.rasi` |
| `install.sh` | Linking and the `--hyde` wiring (idempotent, backs up your config) |
| `hyde_patch.py` | The idempotent patcher used by `--hyde` and by the guard: adds the pill to the bar, the module link and the CSS |
| `systemd/site-eq-waybar-guard.*` | Path unit + service that re-run the patcher when HyDE replaces `config.jsonc` (layout switch) |

Both scripts find the Apple Music EQ core by looking for `service/site_eq_core.py` upward from this folder, next to an installed `site-eq`, or at `$SITE_EQ_HOME`.
