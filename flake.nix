{
  description = "WT Leaks Tracker — War Thunder vehicle leak tracker (GTK 4 / libadwaita)";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";

  outputs = { self, nixpkgs }:
    let
      systems = [ "x86_64-linux" "aarch64-linux" ];
      forAllSystems = f: nixpkgs.lib.genAttrs systems (system: f nixpkgs.legacyPackages.${system});
    in
    {
      packages = forAllSystems (pkgs: rec {
        wt-leak-tracker = pkgs.stdenv.mkDerivation rec {
          pname = "wt-leak-tracker";
          version = self.shortRev or "unstable";

          src = self;

          dontBuild = true;

          nativeBuildInputs = with pkgs; [
            gobject-introspection
            wrapGAppsHook4
          ];

          buildInputs = with pkgs; [
            gtk4
            libadwaita
            gdk-pixbuf
          ];

          propagatedBuildInputs = [
            (pkgs.python3.withPackages (ps: with ps; [
              requests
              beautifulsoup4
              reportlab
              pygobject3
            ]))
          ];

          installPhase = ''
            runHook preInstall
            mkdir -p $out/share/wt-leaks-tracker
            cp -R wt_leaks_tracker $out/share/wt-leaks-tracker/wt_leaks_tracker
            find $out/share/wt-leaks-tracker -type d -name __pycache__ -prune -exec rm -rf {} +
            install -Dm755 wt_leak_tracker.py $out/bin/wt-leak-tracker
            install -Dm644 io.github.pixtolero.WTLeaksTracker.desktop \
              $out/share/applications/io.github.pixtolero.WTLeaksTracker.desktop
            install -Dm644 icons/io.github.pixtolero.WTLeaksTracker.svg \
              $out/share/icons/hicolor/scalable/apps/io.github.pixtolero.WTLeaksTracker.svg
            install -Dm644 LICENSE $out/share/licenses/wt-leak-tracker/LICENSE
            runHook postInstall
          '';

          meta = with pkgs.lib; {
            description = "Track War Thunder vehicles found in game files and community leak reports";
            homepage = "https://github.com/pixtolero/wt-leeks";
            license = licenses.mit;
            platforms = platforms.linux;
            mainProgram = "wt-leak-tracker";
          };
        };
        default = wt-leak-tracker;
      });
    };
}
