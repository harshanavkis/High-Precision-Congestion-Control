# Pinned build environment for the HPCC ns-3.17 simulator.
#
# The simulator predates modern toolchains (upstream README: "if gcc version
# > 5, compilation will fail"), so we pin gcc 5 and python 2 from an old
# nixpkgs snapshot instead of chasing patches. Usage:
#
#   nix-shell            # then: cd simulation && ./waf configure && ./waf
{ pkgs ? import (fetchTarball {
    url = "https://github.com/NixOS/nixpkgs/archive/19.03.tar.gz";
  }) {} }:

pkgs.mkShell {
  nativeBuildInputs = with pkgs; [
    gcc5
    python2
    which
  ];

  # waf picks the compiler from CC/CXX
  CC = "gcc";
  CXX = "g++";
}
