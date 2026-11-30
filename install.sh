#!/usr/bin/env bash
# Sets up G4 push-to-talk dictation for the current user. Safe to re-run.
#   - builds whisper.cpp's server with Vulkan in $WHISPER_DIR (default ~/src/whisper.cpp)
#   - downloads the large-v3-turbo q5_0 model
#   - symlinks bin/ into ~/.local/bin and systemd/ into ~/.config/systemd/user
#   - enables ydotool.service (needs the ydotool package and the user in the `input` group)
# The gkeybind side (patched daemon plus config) needs root; see README.md.
set -euo pipefail

REPO=$(cd "$(dirname "$0")" && pwd)
WHISPER_DIR=${WHISPER_DIR:-$HOME/src/whisper.cpp}
SPIRV_PREFIX=$HOME/.local/opt/spirv-headers
MODEL_DIR=$HOME/.local/share/whisper
MODEL=ggml-large-v3-turbo-q5_0.bin

for cmd in git cmake pw-record pactl ydotool curl python3; do
  command -v "$cmd" >/dev/null || { echo "missing: $cmd" >&2; exit 1; }
done

if [[ ! -x $WHISPER_DIR/build/bin/whisper-server ]]; then
  [[ -d $WHISPER_DIR ]] || git clone --depth 1 https://github.com/ggml-org/whisper.cpp.git "$WHISPER_DIR"
  if [[ ! -d $SPIRV_PREFIX ]]; then
    tmp=$(mktemp -d)
    git clone --depth 1 -q https://github.com/KhronosGroup/SPIRV-Headers.git "$tmp/spirv"
    cmake -S "$tmp/spirv" -B "$tmp/spirv/build" -DCMAKE_INSTALL_PREFIX="$SPIRV_PREFIX" -DSPIRV_HEADERS_ENABLE_TESTS=OFF >/dev/null
    cmake --install "$tmp/spirv/build" >/dev/null
    rm -rf "$tmp"
  fi
  cmake -S "$WHISPER_DIR" -B "$WHISPER_DIR/build" -DGGML_VULKAN=1 -DGGML_CCACHE=OFF \
        -DCMAKE_BUILD_TYPE=Release -DCMAKE_PREFIX_PATH="$SPIRV_PREFIX"
  cmake --build "$WHISPER_DIR/build" -j "$(nproc)" --target whisper-server
fi

mkdir -p "$MODEL_DIR"
[[ -f $MODEL_DIR/$MODEL ]] || curl -fL -o "$MODEL_DIR/$MODEL" \
  "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/$MODEL"

mkdir -p "$HOME/.local/bin" "$HOME/.config/systemd/user"
for f in "$REPO"/bin/*; do ln -sfn "$f" "$HOME/.local/bin/$(basename "$f")"; done
for f in "$REPO"/systemd/*.service; do ln -sfn "$f" "$HOME/.config/systemd/user/$(basename "$f")"; done
systemctl --user daemon-reload
systemctl --user enable --now ydotool.service

echo "Done. Next: patch and install gkeybind, then add the G4 bindings (see README.md)."
