<div align="center">

<img src="extension/icons/icon-96.png" width="72" alt="Apple Music EQ icon">

# Apple Music EQ

**A real equalizer and volume boost for Apple Music in Zen Browser / Firefox on Linux.**<br>
Per-song and per-artist EQ profiles, optional automatic EQ by genre, all running locally on PipeWire.

[![CI](https://github.com/WhoNeedsRAMAnyways/zen-am-EQ/actions/workflows/ci.yml/badge.svg)](https://github.com/WhoNeedsRAMAnyways/zen-am-EQ/actions/workflows/ci.yml)
[![License: Unlicense](https://img.shields.io/badge/license-Unlicense-blue.svg)](LICENSE)
![Platform: Linux](https://img.shields.io/badge/platform-Linux%20%C2%B7%20PipeWire-informational)
![NixOS module included](https://img.shields.io/badge/NixOS-module%20included-5277C3?logo=nixos&logoColor=white)

<img src="docs/popup.png" width="340" alt="Apple Music EQ popup: volume, preamp, 10-band equalizer, presets, track profiles">

</div>

---

## Why this exists

Browsers deliberately block Web Audio from touching DRM (Widevine/EME) streams, so no in-browser EQ extension can process Apple Music. This project works one level down instead: it creates a **virtual PipeWire sink** with a preamp and 10-band parametric EQ, and moves *only* the browser streams whose tab title matches a rule into it. Everything else on your system plays untouched.

A small browser extension gives you a proper UI for it, right in the toolbar and on the Apple Music page.

## Contents

- [Features](#features)
- [How it works](#how-it-works)
- [Install](#install) · [NixOS](#nixos)
- [Using it](#using-it) · [Waybar miniplayer](#waybar-miniplayer)
- [Configuration](#configuration)
- [Privacy](#privacy)
- [Development](#development)
- [Limitations](#limitations)
- [License](#license)

## Features

| | |
|---|---|
| 🎚️ **10-band EQ** | 31 Hz to 16 kHz, ±12 dB, with a live curve. Drag, scroll or double-click a band to zero it. |
| 🔊 **Volume up to 150%** | Fine 1% steps, plus a preamp (−12 to +6 dB) to keep boosted EQs from clipping. |
| 🎯 **Per-site routing** | Route by tab title ("Apple Music", "Tidal", …). Regex rules supported. Everything else bypasses the EQ. |
| 🎵 **Track profiles** | Save your EQ for a *song* or an *artist*. It applies automatically when they play. Song beats artist beats genre. |
| 🧠 **Auto EQ by genre** *(opt-in)* | Looks up each new track's genre and applies a matching preset. Off by default. |
| 🎛️ **16 presets** | Bass, Vocal, Bright, and genre curves: Rock, Pop, Hip-Hop, Electronic, R&B, Jazz, Classical, Acoustic, Metal, Country, Lo-fi, Podcast. Save your own. |
| 🌊 **Smooth transitions** | Presets and profiles glide in over about a second instead of jumping in loudness. |
| 🪟 **On-page button** | A draggable button on music.apple.com opens the same panel, including over the Lyrics view. |

## How it works

```mermaid
flowchart LR
    subgraph Browser["Zen / Firefox"]
        AM["Apple Music tab"]
        EXT["Extension<br/>popup + page button"]
    end
    subgraph Local["Your machine (all local)"]
        API["site-eq-api<br/>127.0.0.1 + token"]
        ROUTER["site-eq daemon<br/>router · profiles · genre"]
        SINK["Site EQ sink<br/>preamp + 10-band EQ"]
        OUT["Your speakers / DAC"]
    end
    AM -- "audio stream" --> ROUTER
    ROUTER -- "moves matching streams" --> SINK --> OUT
    AM -. "other tabs / apps" .-> OUT
    EXT -- "commands (via background script)" --> API --> ROUTER
    MPRIS["MPRIS: now playing"] --> ROUTER
    ROUTER -. "opt-in: artist + title only" .-> ITUNES["iTunes Search API"]
```

| Part | What it does |
|---|---|
| `config/filter-chain.conf` | The virtual sink, run as a standalone PipeWire filter-chain (`site-eq-sink`) |
| `bin/site-eq` | The router daemon (stream routing, profiles, auto genre) and the command-line tool |
| `service/` | A small localhost HTTP API for the extension (`site-eq-api`): `127.0.0.1:47831`, token-protected |
| `extension/` | The popup and the on-page panel |
| `config/*.json` | Default routing rules, presets, and the genre → preset map |

## Install

**Requirements:** Linux with PipeWire (+ `pipewire-pulse`), WirePlumber, `playerctl`, Python 3.10+, and a Firefox-based browser (built and tested with Zen).

```sh
git clone https://github.com/WhoNeedsRAMAnyways/zen-am-EQ
cd zen-am-EQ
./install.sh
```

`install.sh` symlinks the CLI and config, installs three systemd **user** services (`site-eq-sink`, `site-eq`, `site-eq-api`) and starts them. It ends by printing a pairing token.

**Then load the extension** from `extension/`:

- *Quick (temporary):* open `about:debugging#/runtime/this-firefox` → **Load Temporary Add-on** → pick `extension/manifest.json`. Temporary add-ons disappear when the browser restarts.
- *Permanent:* release Firefox builds only keep **signed** extensions. Submit `extension/` to addons.mozilla.org as an *unlisted* add-on (free, no public listing) to get a signed `.xpi`.

Open the popup and paste the token once. You can print it again any time with `cat ~/.config/site-eq/token`.

### NixOS

The flake provides a NixOS module, the packages, and a dev shell.

```nix
# flake.nix
{
  inputs.apple-music-eq.url = "github:WhoNeedsRAMAnyways/zen-am-EQ";

  outputs = { nixpkgs, apple-music-eq, ... }: {
    nixosConfigurations.myhost = nixpkgs.lib.nixosSystem {
      modules = [
        apple-music-eq.nixosModules.default
        {
          services.pipewire = { enable = true; pulse.enable = true; };
          services.apple-music-eq.enable = true;
        }
      ];
    };
  };
}
```

This installs `site-eq` and starts the three user services. Default config files are copied into `~/.config/site-eq` on first start as **normal writable files** (saving presets and rules writes to them), so they aren't read-only store symlinks.

The extension is packaged too, ready for loading or signing:

```sh
nix build github:WhoNeedsRAMAnyways/zen-am-EQ#extension
ls result/share/apple-music-eq/   # extension/  and  apple-music-eq-<version>.zip
```

## Using it

1. Play something on Apple Music. The popup's **Playing now** list shows it tagged **EQ**.
2. Shape the sound with the sliders, or click a preset.
3. Like how a song or artist sounds? Click **Save for this song / artist**. It comes back automatically next time.
4. Optionally tick **Auto EQ by genre** (see [Privacy](#privacy)).

Press **Reset** for a flat EQ. Double-click any band to zero just that band.

### Command line

```sh
site-eq list              # streams; EQ-routed ones are marked
site-eq band 3 +4         # bands 1-10: 31 62 125 250 500 1k 2k 4k 8k 16k Hz
site-eq freq 5 600 2.0    # retune a band (Hz, Q)
site-eq preamp -3         # dB
site-eq preset Rock       # glide to a preset
site-eq save mine         # save the current curve as a preset
site-eq status            # current EQ as JSON
```

## Waybar miniplayer

An optional [Waybar](https://github.com/Alexays/Waybar) module in [`extensions/waybar`](extensions/waybar). It puts the cover art, previous / play-pause / next and the current track in a bar pill. Click it and a lock-screen-style player pops out of the bar. It follows your [HyDE](https://github.com/HyDE-Project/HyDE) theme colors.

<div align="center"><img src="docs/miniplayer.png" width="300" alt="The popout miniplayer: cover art, title, progress, transport buttons"></div>

```sh
./install.sh --waybar     # any Waybar: links the scripts and prints the config to add
./install.sh --hyde       # HyDE: also adds the pill to your bar, the module file and theme-following styling
```

`--hyde` is idempotent and keeps a backup of your original `config.jsonc` (`config.jsonc.amq-backup`). HyDE regenerates `config.jsonc` on every layout switch, which would drop the pill, so `--hyde` also installs a small systemd user path unit (`site-eq-waybar-guard`) that notices the replacement and puts the miniplayer back about a second later. It works with HyDE's pill layouts and falls back to a plain group on others. Skip it with `--no-guard`; remove it with `systemctl --user disable --now site-eq-waybar-guard.path`. Needs `rofi` and `libnotify`; the popout also needs PyGObject with GTK3 and gtk-layer-shell (Arch: `python-gobject gtk3 gtk-layer-shell`).

| On the bar | Does |
|---|---|
| Click title or cover | Open / close the popout |
| Right-click title | EQ menu (rofi): presets, bands, preamp, volume, save or delete profiles, auto-genre and song-length toggles, reset |
| Middle-click title | Play / pause |
| Scroll | Volume ±5% |
| Prev / play / next buttons | Transport |

The popout has a progress bar you can click or drag to seek, −10 / +10 second buttons, a star that saves the current EQ as this song's profile, and an EQ-menu button. Clicking the end time turns on the song-length lookup (see below) if it's off. It stays open when the pointer leaves it. Esc, or clicking the pill again, closes it.

**About the times.** The browser's media clock runs across gapless songs, so its raw position and length don't match the song you hear. The daemon records the clock at the start of each song and the popout shows time since then, which is accurate to about a second or two, and exact once playing. The song *length* isn't available locally, so remaining time needs the opt-in **Song length lookup** (toggle in the EQ menu; off by default). It sends artist and title to Apple's iTunes Search API for each new song, and results are cached. Without it, the popout shows elapsed time only.

On NixOS the package ships `site-eq-waybar` and `site-eq-popup` with their dependencies, and the files are under `libexec/apple-music-eq/extensions/waybar`.

## Configuration

Everything lives in `~/.config/site-eq/`.

| File | Purpose |
|---|---|
| `rules.json` | Which tab titles are routed. `match` is a substring, or a regex with `"regex": true`. |
| `presets.json` | Presets (`preamp_db` + 10 `gains`). Your saved presets are added here. |
| `genre_map.json` | Maps an iTunes genre name to a preset. Edit it to taste. |
| `settings.json` | `{"ramp_seconds": 1.0}` sets the glide time (`0` = instant). `auto_genre` is set from the popup; `track_times` from the Waybar menu. |
| `profiles.json` | Your song and artist profiles. |
| `token` | The pairing secret (mode 600). |

## Privacy

- **Everything runs locally.** The API binds to `127.0.0.1` only and requires a random token plus a matching `Host` header. CORS is limited to `moz-extension://` origins, so websites can't reach it.
- **Auto EQ by genre is the only feature that uses the network, and it's off by default.** When enabled, each new track's **artist and title** are sent to Apple's public iTunes Search API to look up a genre (nothing else: not the album, URL, or account). Results are cached in `~/.cache/site-eq-genres.json`, so each track is looked up once. Track profiles use local data only, whatever else is enabled.
- The extension itself makes no remote requests and requests no host permissions beyond `127.0.0.1` and `music.apple.com`.
- **Song length lookup** (Waybar miniplayer, off by default) is a separate opt-in that sends the same artist and title to the same API, for each new song, to learn its length.
- Your profiles and token never leave your machine.

## Development

```sh
pytest                                  # Python unit + integration tests (fake PipeWire/MPRIS/rofi, no audio stack needed)
pytest -m "not slow"                    # skip the end-to-end tests that run the daemon and server as real processes
(cd tests/js && npm ci && npm test)     # extension tests: popup, on-page button, background script (jsdom)
npx web-ext lint --source-dir extension # Firefox add-on validator
nix flake check                         # NixOS module + package + tests in the Nix sandbox
```

CI ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)) runs all of it on every push and pull request: Python 3.10 to 3.13, Node 20 and 22, `shellcheck` on both installers, `web-ext lint`, the Nix flake, and it builds the unsigned extension zip as an artifact.

The tests don't touch your real audio, config, bar or network. They run the real CLI, router, HTTP server and Waybar scripts against fake `pactl` / `pw-cli` / `pw-dump` / `playerctl` / `rofi` / `notify-send` / `pkill` tools, in a temporary config folder, and a scripted stand-in replaces the iTunes API (real network access is blocked in tests). The installers and the HyDE patcher run against throwaway home directories. The popout player is also tested as a real window: with `xvfb-run` and PyGObject installed, a headless run builds the actual GTK window, reads what it shows and clicks through skip and seek (those tests skip when either is missing).

## Limitations

- Routing is by **tab title**, not URL. If a site changes its title, it can fall out of a rule.
- iTunes genres are coarse (a lot of music is just "Pop" or "Alternative"). Edit `config/genre_map.json` to taste.
- Track detection uses MPRIS, so it needs your browser's media-session integration.
- After leaving a profiled track, the EQ returns to what it was before. If that can't be determined, it resets to flat.
- The extension must be signed to survive browser restarts on release Firefox builds.

## License

Public domain. See [LICENSE](LICENSE) (the [Unlicense](https://unlicense.org)).
