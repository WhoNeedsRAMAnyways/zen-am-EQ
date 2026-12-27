{
  description = "Apple Music EQ: system-level EQ + volume for Apple Music in Zen/Firefox on PipeWire";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";

  outputs = { self, nixpkgs }:
    let
      lib = nixpkgs.lib;
      systems = [ "x86_64-linux" "aarch64-linux" ];
      forAllSystems = f: lib.genAttrs systems (system: f nixpkgs.legacyPackages.${system});

      version = (builtins.fromJSON (builtins.readFile ./extension/manifest.json)).version;

      # Runtime tools the scripts shell out to.
      runtimeDeps = pkgs: with pkgs; [ pipewire pulseaudio playerctl ];

      mkPackage = pkgs:
        pkgs.stdenvNoCC.mkDerivation {
          pname = "apple-music-eq";
          inherit version;
          src = lib.fileset.toSource {
            root = ./.;
            fileset = lib.fileset.unions [ ./bin ./config ./service ./extensions ];
          };
          nativeBuildInputs = [ pkgs.makeWrapper ];
          buildInputs = [ pkgs.python3 ];
          dontBuild = true;
          installPhase = ''
            runHook preInstall
            lib=$out/libexec/apple-music-eq
            mkdir -p $out/bin $lib $out/share/apple-music-eq
            cp bin/site-eq $lib/site-eq
            cp -r extensions $lib/extensions
            cp -r service $lib/service
            cp -r config $out/share/apple-music-eq/config
            patchShebangs $lib

            # CLI + router daemon
            makeWrapper $lib/site-eq $out/bin/site-eq \
              --prefix PATH : ${lib.makeBinPath (runtimeDeps pkgs)}
            # localhost API used by the browser extension; it shells out to the wrapped CLI
            makeWrapper ${pkgs.python3}/bin/python3 $out/bin/site-eq-api \
              --add-flags $lib/service/site_eq_server.py \
              --set SITE_EQ_CLI $out/bin/site-eq \
              --prefix PATH : ${lib.makeBinPath (runtimeDeps pkgs)}
            # optional Waybar miniplayer helper (menus use rofi, notifications use libnotify)
            makeWrapper $lib/extensions/waybar/bin/site-eq-waybar $out/bin/site-eq-waybar \
              --set SITE_EQ_CLI $out/bin/site-eq \
              --set SITE_EQ_HOME $lib \
              --prefix PATH : ${lib.makeBinPath (runtimeDeps pkgs ++ [ pkgs.rofi pkgs.libnotify pkgs.procps ])}
            # popout player: needs PyGObject + GTK3 + gtk-layer-shell typelibs
            makeWrapper ${pkgs.python3.withPackages (ps: [ ps.pygobject3 ])}/bin/python3 $out/bin/site-eq-popup \
              --add-flags $lib/extensions/waybar/bin/site-eq-popup \
              --set SITE_EQ_CLI $out/bin/site-eq \
              --set SITE_EQ_HOME $lib \
              --prefix GI_TYPELIB_PATH : ${let gi = with pkgs; [ gtk3 gtk-layer-shell gdk-pixbuf pango harfbuzz atk glib gobject-introspection ]; in lib.makeSearchPath "lib/girepository-1.0" (map lib.getLib gi ++ map lib.getDev gi)} \
              --prefix PATH : ${lib.makeBinPath (runtimeDeps pkgs ++ [ pkgs.rofi pkgs.libnotify pkgs.procps pkgs.grim ])}
            runHook postInstall
          '';
          meta = {
            description = "System-level EQ and volume control for Apple Music in Zen/Firefox on PipeWire";
            homepage = "https://github.com/WhoNeedsRAMAnyways/zen-am-EQ";
            license = lib.licenses.unlicense;
            platforms = lib.platforms.linux;
            mainProgram = "site-eq";
          };
        };

      mkExtension = pkgs:
        pkgs.stdenvNoCC.mkDerivation {
          pname = "apple-music-eq-extension";
          inherit version;
          src = lib.fileset.toSource { root = ./.; fileset = ./extension; };
          nativeBuildInputs = [ pkgs.zip ];
          dontBuild = true;
          installPhase = ''
            mkdir -p $out/share/apple-music-eq
            cp -r extension $out/share/apple-music-eq/extension
            # manifest.json must sit at the top of the archive
            (cd extension && zip -qr -X $out/share/apple-music-eq/apple-music-eq-${version}.zip .)
          '';
          meta = {
            description = "Apple Music EQ browser extension (unsigned; load temporarily or sign it as an unlisted add-on)";
            license = lib.licenses.unlicense;
          };
        };
    in
    {
      packages = forAllSystems (pkgs: {
        default = mkPackage pkgs;
        extension = mkExtension pkgs;
      });

      # ------------------------------------------------------------------ NixOS module
      nixosModules.default = { config, lib, pkgs, ... }:
        let
          cfg = config.services.apple-music-eq;
          pkg = cfg.package;
          cfgDir = "%h/.config/site-eq";
          # Config files the app writes to (presets via `save`, rules via the UI) are seeded as real, writable
          # files on first start, never symlinked into the read-only store.
          seed = pkgs.writeShellScript "apple-music-eq-seed" ''
            dir="$HOME/.config/site-eq"
            mkdir -p "$dir"
            for f in rules presets genre_map; do
              [ -e "$dir/$f.json" ] || { cp ${pkg}/share/apple-music-eq/config/$f.json "$dir/$f.json"; chmod u+w "$dir/$f.json"; }
            done
          '';
        in
        {
          options.services.apple-music-eq = {
            enable = lib.mkEnableOption "Apple Music EQ (virtual EQ sink, stream router and extension API)";
            package = lib.mkOption {
              type = lib.types.package;
              default = self.packages.${pkgs.stdenv.hostPlatform.system}.default;
              defaultText = lib.literalExpression "apple-music-eq.packages.\${system}.default";
              description = "The apple-music-eq package to use.";
            };
          };

          config = lib.mkIf cfg.enable {
            assertions = [{
              assertion = config.services.pipewire.enable && config.services.pipewire.pulse.enable;
              message = "services.apple-music-eq needs services.pipewire.enable and services.pipewire.pulse.enable (it uses pactl and pw-cli).";
            }];

            environment.systemPackages = [ pkg ];

            systemd.user.services = {
              apple-music-eq-sink = {
                description = "Apple Music EQ virtual sink (PipeWire filter-chain)";
                wantedBy = [ "default.target" ];
                after = [ "pipewire.service" "wireplumber.service" ];
                requires = [ "pipewire.service" ];
                serviceConfig = {
                  ExecStart = "${pkgs.pipewire}/bin/pipewire -c ${pkg}/share/apple-music-eq/config/filter-chain.conf";
                  Restart = "on-failure";
                };
              };
              apple-music-eq = {
                description = "Apple Music EQ stream router";
                wantedBy = [ "default.target" ];
                after = [ "apple-music-eq-sink.service" "pipewire-pulse.service" "wireplumber.service" ];
                serviceConfig = {
                  ExecStartPre = "${seed}";
                  ExecStart = "${pkg}/bin/site-eq daemon";
                  Restart = "on-failure";
                  RestartSec = 3;
                };
              };
              apple-music-eq-api = {
                description = "Apple Music EQ localhost API for the browser extension";
                wantedBy = [ "default.target" ];
                after = [ "apple-music-eq.service" ];
                serviceConfig = {
                  ExecStart = "${pkg}/bin/site-eq-api";
                  Restart = "on-failure";
                };
              };
            };
          };
        };

      # ------------------------------------------------------------------ dev shell, checks
      devShells = forAllSystems (pkgs: {
        default = pkgs.mkShell {
          packages = (runtimeDeps pkgs) ++ [
            (pkgs.python3.withPackages (ps: [ ps.pytest ]))
            pkgs.nodejs pkgs.shellcheck pkgs.nix-prefetch-github
          ];
          shellHook = ''
            echo "Apple Music EQ dev shell: pytest | (cd tests/js && npm ci && npm test)"
          '';
        };
      });

      checks = forAllSystems (pkgs:
        let
          system = pkgs.stdenv.hostPlatform.system;
          # Evaluate the module in a throwaway NixOS config so a broken module fails `nix flake check`.
          testSystem = nixpkgs.lib.nixosSystem {
            inherit system;
            modules = [
              self.nixosModules.default
              ({ ... }: {
                services.apple-music-eq.enable = true;
                services.pipewire = { enable = true; pulse.enable = true; };
                boot.loader.grub.enable = false;
                fileSystems."/" = { device = "none"; fsType = "tmpfs"; };
                system.stateVersion = "25.05";
              })
            ];
          };
          units = testSystem.config.systemd.user.services;
        in
        {
          package = self.packages.${system}.default;
          extension = self.packages.${system}.extension;

          module-evaluates = pkgs.runCommand "apple-music-eq-module-check" { } ''
            ${lib.concatMapStrings (n: ''
              grep -q "apple-music-eq" ${pkgs.writeText "unit-${n}" (builtins.toJSON {
                exec = units.${n}.serviceConfig.ExecStart;
                wantedBy = units.${n}.wantedBy;
              })}
            '') [ "apple-music-eq-sink" "apple-music-eq" "apple-music-eq-api" ]}
            echo ok > $out
          '';

          # The fast part of the Python test-suite, run inside the Nix sandbox against the packaged sources.
          tests = pkgs.runCommand "apple-music-eq-tests"
            {
              nativeBuildInputs = [ (pkgs.python3.withPackages (ps: [ ps.pytest ])) pkgs.bash ];
              src = lib.fileset.toSource {
                root = ./.;
                fileset = lib.fileset.unions [ ./bin ./config ./service ./extension ./systemd ./tests/python ./extensions ./pytest.ini ./install.sh ./LICENSE ./README.md ./.gitignore ./.github ./docs ];
              };
            } ''
            cp -r $src source && chmod -R u+w source && cd source
            pytest -m "not slow" -p no:cacheprovider
            touch $out
          '';
        });
    };
}
