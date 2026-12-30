# List available recipes
default:
    @just --list

# Install dependencies and git hooks (run once after cloning)
setup:
    uv sync
    uv run pre-commit install
    test -f lecturer.conf || cp lecturer.conf.example lecturer.conf

# Lint (and auto-fix what ruff can)
lint:
    uv run ruff check --fix

# Format the code
fmt:
    uv run ruff format

# Type-check the whole project
typecheck:
    uv run ty check

# Lint + format + type-check, same as the commit hooks
check: lint fmt typecheck

# Run lecturer, e.g. `just run extract -o eros_magic texts/some_book.epub`,
# then `just run -o eros_magic` for the whole chain (see `just run --help` for verbs)
run *args:
    uv run lecturer {{args}}

# Build audio.cpp, which runs Fish and the other speech models in flake.nix, for this machine's NVIDIA card
audio-cpp:
    #!/usr/bin/env bash
    set -euo pipefail
    # 8.9 is an RTX 40. Unknown, several or no cards: build for all of them.
    generation=$(nvidia-smi --query-gpu=compute_cap --format=csv,noheader 2>/dev/null | sort -u | tr -d .) || generation=
    case $generation in
        75 | 80 | 86 | 89 | 120) package=audio-cpp-cuda$generation ;;
        *) package=audio-cpp ;;
    esac
    echo "Building $package. The first time, this downloads CUDA and compiles for half an hour or so."
    mkdir -p ~/.local/share/lecturer
    nix build ".#$package" --out-link ~/.local/share/lecturer/audio.cpp
    echo "Built. Put this under [lecturer] in lecturer.conf, if it isn't there:"
    echo "audiocpp_server = ~/.local/share/lecturer/audio.cpp/bin/audiocpp_server"

fish_file := "drama-3-backbone-8bit-experts-Q2_K.gguf"
fish_url := "https://huggingface.co/Jmica/Drama-3-GGUF/resolve/060acc8e5d9e5d16baf647c775dfe1a1438f5f35/" + fish_file
fish_sha256 := "5cb86588eff6404f4482830cfd3d69713f27115c02530a29f772535262fb7826"
fish_dir := home_directory() / ".cache/lecturer/drama-3"

# Download the Fish model that audio.cpp runs (17 GB)
fish:
    #!/usr/bin/env bash
    set -euo pipefail
    model="{{fish_dir}}/{{fish_file}}"
    if [ -f "$model" ]; then
        echo "Already there: $model"
        exit
    fi
    echo "This downloads Fish Audio's Drama 3, 17 GB, to $model"
    echo "Its licence has limits: among them, no imitating identifiable people without"
    echo "their permission, and no offering it as a hosted service. Read it first:"
    echo "https://huggingface.co/fishaudio/drama-3/blob/main/LICENSE"
    read -r -p "Download it under those terms? [y/N] " answer || answer=
    case $answer in y | Y | yes) ;; *) echo "Nothing downloaded."; exit 1 ;; esac
    mkdir -p "{{fish_dir}}"
    # Stopped halfway, it carries on from there next time.
    curl --fail --location --continue-at - --output "$model.part" "{{fish_url}}"
    echo "Checking it arrived whole."
    if ! echo "{{fish_sha256}}  $model.part" | sha256sum --check --quiet; then
        rm "$model.part"
        echo "It was damaged and has been removed. Run this again."
        exit 1
    fi
    mv "$model.part" "$model"
    echo "Done. Lecturer looks there by default."
