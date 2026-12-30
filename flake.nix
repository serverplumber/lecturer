{
  description = "Lecturer's dev shell, and the runner for its optional speech models";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";
    flake-utils.url = "github:numtide/flake-utils";
    # v0.9.9, on the nixpkgs it was first built and heard with: moving our own
    # nixpkgs should never mean compiling CUDA code again.
    audio-cpp = {
      url = "github:0xShug0/audio.cpp/488cdc6";
      inputs.nixpkgs.url = "github:NixOS/nixpkgs/23bf3288d87fd6d46b0f2ef6e7050b770839f5d6";
    };
  };

  outputs = inputs@{ self, nixpkgs, flake-utils, ... }:
    flake-utils.lib.eachDefaultSystem (system:
      let
        pkgs = nixpkgs.legacyPackages.${system};

        # Runs the speech models below; their weights are downloaded separately.
        # audio.cpp compiles in the code for each, and knows some 170, music
        # and video among them. Names are the `audiocpp_add_model` entries in
        # its CMakeLists.txt.
        #
        # For any NVIDIA card; compiling for one generation only is quicker, and
        # a flake can't look at the card, so `just audio-cpp` does and picks.
        audio-cpp = inputs.audio-cpp.packages.${system}.cuda.override {
          models = [
            "fish_drama3" # the only one Lecturer uses
            # To try, from "Engines considered" in docs/planned/fiction.md:
            "fish_audio"
            "index_tts2"
            "cosyvoice3"
            "qwen3_tts"
            # On the card, where Lecturer's own runs on the CPU:
            "kokoro_tts"
            # Speech to text, to check takes for dropped or repeated words. Runs
            # plain Whisper's weights too.
            "crisperwhisper"
          ];
        };
        forGeneration = generation:
          pkgs.lib.nameValuePair "audio-cpp-cuda${generation}" (audio-cpp.overrideAttrs (old: {
            cmakeFlags = old.cmakeFlags ++ [ "-DCMAKE_CUDA_ARCHITECTURES=${generation}-real" ];
          }));
      in
      {
        packages = pkgs.lib.optionalAttrs pkgs.stdenv.hostPlatform.isLinux (
          { inherit audio-cpp; }
          # GTX 16 and RTX 20, A100, RTX 30, RTX 40, RTX 50
          // pkgs.lib.listToAttrs (map forGeneration [ "75" "80" "86" "89" "120" ])
        );

        devShells.default = pkgs.mkShell {
          # uv manages the Python interpreter and every project dependency
          # (see uv.lock) itself — nothing Python-related belongs here, or a
          # venv ends up built against a nix store path that moves out from
          # under it on the next nixpkgs update or GC.
          packages = [
            # headless: only the CLI muxes .m4b chapters, no GUI/X11 build needed
            pkgs.ffmpeg-headless
            pkgs.uv
            pkgs.just
          ];
        };
      });
}
