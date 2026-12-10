{
  description = "Open Vibes AI: design and tune mallet-percussion bars";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";

  outputs = { self, nixpkgs }:
    let
      systems = [ "x86_64-linux" "aarch64-linux" ];
      forAll = f: nixpkgs.lib.genAttrs systems (system: f nixpkgs.legacyPackages.${system});
    in {
      packages = forAll (pkgs: rec {
        openvibes = pkgs.python3Packages.buildPythonApplication {
          pname = "openvibes";
          version = "0.1.0";
          pyproject = true;
          src = ./.;
          build-system = [ pkgs.python3Packages.setuptools ];
          dependencies = with pkgs.python3Packages; [ numpy scipy matplotlib gmsh ];
          nativeCheckInputs = [ pkgs.python3Packages.pytestCheckHook pkgs.calculix-ccx ];
          # CalculiX on PATH at run time for the 3D stage
          makeWrapperArgs = [ "--prefix" "PATH" ":" "${pkgs.calculix-ccx}/bin" ];
        };
        default = openvibes;
      });

      devShells = forAll (pkgs: {
        default = pkgs.mkShell {
          packages = [
            (pkgs.python3.withPackages (ps: with ps; [ numpy scipy matplotlib gmsh pytest ]))
            pkgs.calculix-ccx
          ];
          shellHook = ''
            export PYTHONPATH="$PWD''${PYTHONPATH:+:$PYTHONPATH}"
            alias openvibes="python -m openvibes.cli"
          '';
        };
      });
    };
}
