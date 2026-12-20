#!/usr/bin/env bash
# hotscribe installer, for the current user. Safe to re-run. It never runs sudo:
# when something needs root it prints the command for you to run.
#
#   ./install.sh                 build whisper.cpp (Vulkan), download the model, link
#                                the scripts and systemd user units, write config.env
#   ./install.sh --cpu           CPU-only whisper.cpp build, for machines without a supported GPU
#   ./install.sh --cuda          CUDA build (NVIDIA, needs nvcc)
#   ./install.sh --vulkan        Vulkan build (the default for a first install)
#   ./install.sh --prebuilt      download the ready-made whisper-server (Vulkan or CPU, x86_64 Linux) from the
#                                whisper-<version> release instead of compiling it; falls back to building
#   ./install.sh --gkeybind      also build gkeybind with the key-release patch (Logitech G-keys)
#   ./install.sh --print-gkeybind  print the gkeybind.yml lines for this user
#   ./install.sh --no-tray       don't set up the tray icon (and remove it if an earlier run did)
#   ./install.sh --download-model  only download and check HOTSCRIBE_MODEL (no build, no links)
#   ./install.sh --write-config  only write config.env if it doesn't exist yet
#   ./install.sh --list-models   print the model names --download-model knows
#   ./install.sh --uninstall     remove the links, units and menu entries this script made
#
# Paths: config in ~/.config/hotscribe/config.env, whisper.cpp in
# ~/.local/share/hotscribe/whisper.cpp (override with WHISPER_DIR=...), models in
# ~/.local/share/whisper.
set -euo pipefail

REPO=$(cd "$(dirname "$(readlink -f "$0")")" && pwd)
CONFIG_DIR=$HOME/.config/hotscribe
CONFIG=$CONFIG_DIR/config.env
BIN_DIR=$HOME/.local/bin
UNIT_DIR=$HOME/.config/systemd/user
APP_DATA=$HOME/.local/share/hotscribe
MODEL_DIR=$HOME/.local/share/whisper
SERVER_LINK=$APP_DATA/whisper-server
LEGACY_WHISPER_DIR=$HOME/src/whisper.cpp       # where g4-dictate 1.0 built it
WHISPER_REF=${WHISPER_REF:-v1.9.6}
SPIRV_REF=vulkan-sdk-1.4.363.0
GKEYBIND_REF=f68105060c21bbd478f2185688022e584ecd4545
# Models come from this commit of huggingface.co/ggerganov/whisper.cpp, checked against model_sha256
MODEL_REV=5359861c739e955e79d9a303bcbc70fb988958b1

usage() { awk 'NR == 1 { next } /^#/ { sub(/^# ?/, ""); print; next } { exit }' "$0"; }
say()  { printf '%s\n' "$*"; }
warn() { printf 'warning: %s\n' "$*" >&2; }
die()  { printf 'error: %s\n' "$*" >&2; exit 1; }

backend='' gkeybind=0 tray=1 prebuilt=0 mode=install model_arg=''
for arg in "$@"; do
  case $arg in
    --cpu|--cuda|--vulkan) [[ -z $backend ]] || die "pick one of --cpu, --cuda, --vulkan"; backend=${arg#--} ;;
    --prebuilt) prebuilt=1 ;;
    --gkeybind) gkeybind=1 ;;
    --no-tray) tray=0 ;;
    --print-gkeybind) mode=print-gkeybind ;;
    --uninstall) mode=uninstall ;;
    --write-config) mode=write-config ;;
    --list-models) mode=list-models ;;
    --download-model) mode=download-model ;;
    --download-model=*) mode=download-model model_arg=${arg#*=} ;;   # used by the Settings window
    -h|--help) usage; exit 0 ;;
    *) usage >&2; exit 2 ;;
  esac
done
USER=${USER:-$(id -un)}
[[ $EUID -ne 0 || $mode == list-models ]] || die "run this as your normal user, not root; it sets up systemd user units"

# --- config.env helpers ----------------------------------------------------------

# Value of KEY in config.env (last one wins, surrounding quotes removed). Parsed, never sourced.
cfg_get() {
  [[ -f $CONFIG ]] || return 0
  local line
  line=$(grep -E "^[[:space:]]*$1=" "$CONFIG" | tail -n 1) || return 0
  line=${line#*=}
  if [[ $line == \"*\" || $line == \'*\' ]]; then line=${line:1:${#line}-2}; fi
  printf '%s' "$line"
}

legacy_install() { [[ -L $UNIT_DIR/g4-stream.service || -e $UNIT_DIR/g4-stream.service ]]; }

write_config() {
  if [[ -f $CONFIG ]]; then
    # 1.2 wrote the old 0.6 s default, which split sentences at every short hesitation
    if grep -qx 'HOTSCRIBE_PAUSE=0.6' "$CONFIG"; then
      sed -i 's/^HOTSCRIBE_PAUSE=0\.6$/HOTSCRIBE_PAUSE=1.0/' "$CONFIG"
      say "updated HOTSCRIBE_PAUSE to the new default 1.0 in $CONFIG"
    fi
    # Up to 1.3 the threshold was a fixed 150, which missed quiet mics; the old default now means auto
    if grep -qx 'HOTSCRIBE_SPEECH_RMS=150' "$CONFIG"; then
      sed -i 's/^HOTSCRIBE_SPEECH_RMS=150$/HOTSCRIBE_SPEECH_RMS=/' "$CONFIG"
      say "HOTSCRIBE_SPEECH_RMS now adapts to background noise (was a fixed 150) in $CONFIG"
    fi
    return 0
  fi
  local mic='' threads='' gpu='' note=''
  if legacy_install; then
    # Keep a g4-dictate 1.0 setup working exactly as before
    mic='"Mic (mic)"' threads=8 gpu=0
    note=$'\n# Mic, threads and GPU below keep the values g4-dictate 1.0 had built in.\n'
  fi
  mkdir -p "$CONFIG_DIR"
  cat > "$CONFIG" <<EOF
# hotscribe settings, read by hotscribe.service and hotscribe-server.service.
# Changes apply from the next dictation; nothing to restart. After changing
# HOTSCRIBE_MODEL, run install.sh --download-model (or Download in hotscribe settings).
# Format: KEY=value, one per line. Put "double quotes" around values with spaces.
# No comments at the end of a line. An empty value means the default.
$note
# Microphone: a PipeWire source description (as shown in your sound settings) or
# name (see: pactl list sources short). Empty = the system's default source.
HOTSCRIBE_MIC_DESC=$mic

# Spoken language: en, de, fr, es, ... or auto to detect it. Models ending in .en only do English.
HOTSCRIBE_LANGUAGE=en

# Whisper model, stored as ~/.local/share/whisper/ggml-<model>.bin.
# large-v3-turbo-q5_0 is the most accurate (about 550 MB, under 1 GB of VRAM).
# For weaker GPUs or CPU-only: small-q5_1, base.en or tiny.en.
HOTSCRIBE_MODEL=large-v3-turbo-q5_0

# CPU threads for whisper. Empty = half of the CPU threads.
HOTSCRIBE_THREADS=$threads

# Local port for whisper-server. It only listens on 127.0.0.1.
HOTSCRIBE_PORT=8178

# GPU index for Vulkan or CUDA if you have more than one. Empty = the first GPU.
HOTSCRIBE_GPU_DEVICE=$gpu

# Typing command; the text is added as the last argument. Empty = ydotool.
# Examples: HOTSCRIBE_TYPE_CMD="wtype --"   HOTSCRIBE_TYPE_CMD="xdotool type --delay 3 --"
HOTSCRIBE_TYPE_CMD=

# Seconds between re-transcriptions, silence that ends a phrase, and the longest phrase.
HOTSCRIBE_STEP=0.4
HOTSCRIBE_PAUSE=1.0
HOTSCRIBE_MAX_SEG=25
# Loudness that counts as speech. Empty or auto = follow the background noise (works with quiet or
# turned-down mics). A number fixes it, e.g. 150; raise a fixed value if noise keeps phrases open.
HOTSCRIBE_SPEECH_RMS=

# 1 (default) = tidy the text: no ellipses or filler words, stutters collapsed, capitals fixed. 0 = raw.
HOTSCRIBE_CLEAN=1

# 1 = log every hypothesis and the typed text to \$XDG_RUNTIME_DIR/hotscribe/log
HOTSCRIBE_DEBUG=
EOF
  say "wrote $CONFIG"
}

# --- packages ----------------------------------------------------------------------

distro() {
  # shellcheck disable=SC1091
  ( . /etc/os-release 2>/dev/null
    for id in ${ID:-} ${ID_LIKE:-}; do
      case $id in
        arch|manjaro|endeavouros|cachyos) echo arch; exit ;;
        debian|ubuntu|linuxmint|pop) echo debian; exit ;;
        fedora|rhel|centos|nobara) echo fedora; exit ;;
      esac
    done
    echo unknown )
}

# Package that provides a command (or a pseudo-name like vulkan-dev) on each distro
pkg() {
  local d=$1 c=$2
  case $d:$c in
    *:git|*:cmake|*:curl|*:ydotool|*:make) echo "$c" ;;
    arch:c++) echo gcc ;;        debian:c++) echo g++ ;;               fedora:c++) echo gcc-c++ ;;
    arch:python3) echo python ;; *:python3) echo python3 ;;
    arch:pw-record) echo pipewire ;; debian:pw-record) echo pipewire-bin ;; fedora:pw-record) echo pipewire-utils ;;
    arch:pactl) echo libpulse ;;  *:pactl) echo pulseaudio-utils ;;
    arch:glslc) echo shaderc ;;   *:glslc) echo glslc ;;
    arch:vulkan-dev) echo "vulkan-headers vulkan-icd-loader" ;;
    debian:vulkan-dev) echo libvulkan-dev ;;
    fedora:vulkan-dev) echo "vulkan-headers vulkan-loader-devel" ;;
    arch:nvcc) echo cuda ;;       debian:nvcc) echo nvidia-cuda-toolkit ;; fedora:nvcc) echo cuda ;;
    arch:crystal|arch:shards) echo "$c" ;;
    *:crystal|*:shards) echo "" ;;   # not in the distro repos: see crystal-lang.org/install
    *) echo "$c" ;;
  esac
}

check_deps() {
  local missing=() c d p pkgs=()
  for c in "$@"; do
    case $c in
      vulkan-dev) [[ -e /usr/include/vulkan/vulkan.h ]] || missing+=("$c") ;;
      *) command -v "$c" >/dev/null || missing+=("$c") ;;
    esac
  done
  ((${#missing[@]})) || return 0
  d=$(distro)
  say "Missing: ${missing[*]}" >&2
  for c in "${missing[@]}"; do
    for p in $(pkg "$d" "$c"); do [[ " ${pkgs[*]} " == *" $p "* ]] || pkgs+=("$p"); done
  done
  if ((${#pkgs[@]})); then
    case $d in
      arch)   say "Install with:  sudo pacman -S --needed ${pkgs[*]}" >&2 ;;
      debian) say "Install with:  sudo apt install ${pkgs[*]}" >&2 ;;
      fedora) say "Install with:  sudo dnf install ${pkgs[*]}" >&2 ;;
      *)      say "Install these with your package manager: ${pkgs[*]}" >&2 ;;
    esac
  fi
  [[ " ${missing[*]} " != *" crystal "* || $d == arch ]] || say "Crystal and shards: https://crystal-lang.org/install/" >&2
  [[ " ${missing[*]} " != *" nvcc "* ]] || say "CUDA on Fedora comes from NVIDIA's repo: https://developer.nvidia.com/cuda-downloads" >&2
  exit 1
}

# --- whisper.cpp -------------------------------------------------------------------

whisper_dir() {
  if [[ -n ${WHISPER_DIR:-} ]]; then echo "$WHISPER_DIR"
  elif [[ -x $LEGACY_WHISPER_DIR/build/bin/whisper-server ]]; then echo "$LEGACY_WHISPER_DIR"
  else echo "$APP_DATA/whisper.cpp"; fi
}

# Ready-made whisper-server, built once per WHISPER_REF by .github/workflows/whisper-prebuilt.yml and
# published as the release whisper-<WHISPER_REF>. Returns 1 (so the caller builds) when it can't be used.
fetch_prebuilt_whisper() {
  local backend=$1 asset url dest sums
  [[ $backend == vulkan || $backend == cpu ]] || { warn "no prebuilt whisper-server for $backend"; return 1; }
  [[ $(uname -sm) == 'Linux x86_64' ]] || { warn "prebuilt whisper-server is x86_64 Linux only"; return 1; }
  asset=whisper-server-$WHISPER_REF-$backend-linux-x86_64
  url=https://github.com/coolguy1333/hotscribe/releases/download/whisper-$WHISPER_REF
  dest=$APP_DATA/prebuilt/$WHISPER_REF-$backend
  if [[ ! -x $dest/whisper-server ]]; then
    local tmp; tmp=$(mktemp -d)
    say "downloading $asset"
    if ! curl -fL --retry 3 --progress-bar -o "$tmp/$asset" "$url/$asset" \
       || ! curl -fsSL --retry 3 -o "$tmp/SHA256SUMS" "$url/SHA256SUMS" \
       || ! (cd "$tmp" && grep -F " $asset" SHA256SUMS | sha256sum -c --quiet -); then
      rm -rf "$tmp"; warn "could not download a checked prebuilt whisper-server"; return 1
    fi
    chmod 755 "$tmp/$asset"
    # a binary that can't start here (missing libvulkan, old glibc) must not replace a working setup
    "$tmp/$asset" --help >/dev/null 2>&1 || { rm -rf "$tmp"; warn "the prebuilt whisper-server doesn't run on this system"; return 1; }
    mkdir -p "$dest"
    mv "$tmp/$asset" "$dest/whisper-server"
    rm -rf "$tmp"
  fi
  mkdir -p "$APP_DATA"
  ln -sfn "$dest/whisper-server" "$SERVER_LINK"
  say "whisper-server ($backend, prebuilt $WHISPER_REF): $dest/whisper-server"
}

build_whisper() {
  local backend=$1 dir build flags=() server
  if [[ $prebuilt == 1 ]]; then
    fetch_prebuilt_whisper "$backend" && return 0
    say "building whisper.cpp from source instead"
  fi
  dir=$(whisper_dir)
  case $backend in
    vulkan) build=build ;;          # the 1.0 location, so an existing Vulkan build is reused
    cpu)    build='build-cpu' ;;
    cuda)   build='build-cuda' ;;
  esac
  server=$dir/$build/bin/whisper-server
  if [[ ! -x $server ]]; then
    local deps=(git cmake c++)
    [[ $backend != vulkan ]] || deps+=(glslc vulkan-dev)
    [[ $backend != cuda ]] || deps+=(nvcc)
    check_deps "${deps[@]}"
    [[ -d $dir ]] || git clone --depth 1 --branch "$WHISPER_REF" https://github.com/ggml-org/whisper.cpp.git "$dir"
    case $backend in
      vulkan)
        local spirv=$APP_DATA/spirv-headers
        if [[ ! -d $spirv ]]; then
          local tmp; tmp=$(mktemp -d)
          git clone --depth 1 --branch "$SPIRV_REF" -q https://github.com/KhronosGroup/SPIRV-Headers.git "$tmp/spirv"
          cmake -S "$tmp/spirv" -B "$tmp/spirv/build" -DCMAKE_INSTALL_PREFIX="$spirv" -DSPIRV_HEADERS_ENABLE_TESTS=OFF >/dev/null
          cmake --install "$tmp/spirv/build" >/dev/null
          rm -rf "$tmp"
        fi
        flags=(-DGGML_VULKAN=1 -DCMAKE_PREFIX_PATH="$spirv") ;;
      cuda) flags=(-DGGML_CUDA=1) ;;
    esac
    say "building whisper.cpp ($backend) in $dir/$build"
    cmake -S "$dir" -B "$dir/$build" -DGGML_CCACHE=OFF -DCMAKE_BUILD_TYPE=Release "${flags[@]}"
    cmake --build "$dir/$build" -j "$(nproc)" --target whisper-server
  fi
  mkdir -p "$APP_DATA"
  ln -sfn "$server" "$SERVER_LINK"
  say "whisper-server ($backend): $server"
}

setup_whisper() {
  if [[ -n $backend ]]; then build_whisper "$backend"
  elif [[ -x $SERVER_LINK ]]; then say "whisper-server: $(readlink -f "$SERVER_LINK") (pass --cpu, --cuda or --vulkan to change)"
  else build_whisper vulkan; fi
}

# SHA256 of each model at MODEL_REV, from Hugging Face's LFS metadata
# (https://huggingface.co/api/models/ggerganov/whisper.cpp/tree/<rev>, "lfs.oid")
model_sha256() {
  case $1 in
    base-q5_1)           echo 422f1ae452ade6f30a004d7e5c6a43195e4433bc370bf23fac9cc591f01a8898 ;;
    base-q8_0)           echo c577b9a86e7e048a0b7eada054f4dd79a56bbfa911fbdacf900ac5b567cbb7d9 ;;
    base)                echo 60ed5bc3dd14eea856493d334349b405782ddcaf0028d4b5df4088345fba2efe ;;
    base.en-q5_1)        echo 4baf70dd0d7c4247ba2b81fafd9c01005ac77c2f9ef064e00dcf195d0e2fdd2f ;;
    base.en-q8_0)        echo a4d4a0768075e13cfd7e19df3ae2dbc4a68d37d36a7dad45e8410c9a34f8c87e ;;
    base.en)             echo a03779c86df3323075f5e796cb2ce5029f00ec8869eee3fdfb897afe36c6d002 ;;
    large-v1)            echo 7d99f41a10525d0206bddadd86760181fa920438b6b33237e3118ff6c83bb53d ;;
    large-v2-q5_0)       echo 3a214837221e4530dbc1fe8d734f302af393eb30bd0ed046042ebf4baf70f6f2 ;;
    large-v2-q8_0)       echo fef54e6d898246a65c8285bfa83bd1807e27fadf54d5d4e81754c47634737e8c ;;
    large-v2)            echo 9a423fe4d40c82774b6af34115b8b935f34152246eb19e80e376071d3f999487 ;;
    large-v3-q5_0)       echo d75795ecff3f83b5faa89d1900604ad8c780abd5739fae406de19f23ecd98ad1 ;;
    large-v3-turbo-q5_0) echo 394221709cd5ad1f40c46e6031ca61bce88931e6e088c188294c6d5a55ffa7e2 ;;
    large-v3-turbo-q8_0) echo 317eb69c11673c9de1e1f0d459b253999804ec71ac4c23c17ecf5fbe24e259a1 ;;
    large-v3-turbo)      echo 1fc70f774d38eb169993ac391eea357ef47c88757ef72ee5943879b7e8e2bc69 ;;
    large-v3)            echo 64d182b440b98d5203c4f9bd541544d84c605196c4f7b845dfa11fb23594d1e2 ;;
    medium-q5_0)         echo 19fea4b380c3a618ec4723c3eef2eb785ffba0d0538cf43f8f235e7b3b34220f ;;
    medium-q8_0)         echo 42a1ffcbe4167d224232443396968db4d02d4e8e87e213d3ee2e03095dea6502 ;;
    medium)              echo 6c14d5adee5f86394037b4e4e8b59f1673b6cee10e3cf0b11bbdbee79c156208 ;;
    medium.en-q5_0)      echo 76733e26ad8fe1c7a5bf7531a9d41917b2adc0f20f2e4f5531688a8c6cd88eb0 ;;
    medium.en-q8_0)      echo 43fa2cd084de5a04399a896a9a7a786064e221365c01700cea4666005218f11c ;;
    medium.en)           echo cc37e93478338ec7700281a7ac30a10128929eb8f427dda2e865faa8f6da4356 ;;
    small-q5_1)          echo ae85e4a935d7a567bd102fe55afc16bb595bdb618e11b2fc7591bc08120411bb ;;
    small-q8_0)          echo 49c8fb02b65e6049d5fa6c04f81f53b867b5ec9540406812c643f177317f779f ;;
    small)               echo 1be3a9b2063867b937e64e2ec7483364a79917e157fa98c5d94b5c1fffea987b ;;
    small.en-q5_1)       echo bfdff4894dcb76bbf647d56263ea2a96645423f1669176f4844a1bf8e478ad30 ;;
    small.en-q8_0)       echo 67a179f608ea6114bd3fdb9060e762b588a3fb3bd00c4387971be4d177958067 ;;
    small.en)            echo c6138d6d58ecc8322097e0f987c32f1be8bb0a18532a3f88f734d1bbf9c41e5d ;;
    tiny-q5_1)           echo 818710568da3ca15689e31a743197b520007872ff9576237bda97bd1b469c3d7 ;;
    tiny-q8_0)           echo c2085835d3f50733e2ff6e4b41ae8a2b8d8110461e18821b09a15c40c42d1cca ;;
    tiny)                echo be07e048e1e599ad46341c8d2a135645097a538221678b7acdd1b1919c6e1b21 ;;
    tiny.en-q5_1)        echo c77c5766f1cef09b6b7d47f21b546cbddd4157886b3b5d6d4f709e91e66c7c2b ;;
    tiny.en-q8_0)        echo 5bc2b3860aa151a4c6e7bb095e1fcce7cf12c7b020ca08dcec0c6d018bb7dd94 ;;
    tiny.en)             echo 921e4cf8686fdd993dcd081a5da5b6c365bfde1162e72b08d75ac75289920b1f ;;
    *) return 1 ;;
  esac
}

# The names model_sha256 knows, one per line (for the Settings window)
list_models() { sed -n 's/^    \([a-z0-9._-]*\))  *echo [0-9a-f]\{64\} ;;$/\1/p' "$REPO/install.sh"; }

# Downloads HOTSCRIBE_MODEL (or the model named as $1) into MODEL_DIR and checks its SHA256
download_model() {
  local file model=${1:-}
  if [[ -z $model ]]; then
    file=$(cfg_get HOTSCRIBE_MODEL_FILE)
    if [[ -n $file ]]; then
      [[ -f $file ]] || warn "HOTSCRIBE_MODEL_FILE=$file does not exist"
      return 0
    fi
    model=$(cfg_get HOTSCRIBE_MODEL)
  fi
  model=${model:-large-v3-turbo-q5_0}
  [[ $model =~ ^[A-Za-z0-9._-]+$ && $model != *..* ]] || die "HOTSCRIBE_MODEL=$model is not a valid model name"
  file=$MODEL_DIR/ggml-$model.bin
  if [[ ! -f $file ]]; then
    local sum
    sum=$(model_sha256 "$model") || die "unknown model HOTSCRIBE_MODEL=$model (names: https://huggingface.co/ggerganov/whisper.cpp/tree/main); to use another model file, download it yourself and set HOTSCRIBE_MODEL_FILE"
    mkdir -p "$MODEL_DIR"
    say "downloading ggml-$model.bin"
    # To a temporary name first, so an interrupted or tampered download is never mistaken for the model
    curl -fL --retry 3 --progress-bar -o "$file.part" "https://huggingface.co/ggerganov/whisper.cpp/resolve/$MODEL_REV/ggml-$model.bin" \
      || { rm -f "$file.part"; die "download of ggml-$model.bin failed"; }
    if ! printf '%s  %s\n' "$sum" "$file.part" | sha256sum -c --quiet - >/dev/null 2>&1; then
      rm -f "$file.part"
      die "ggml-$model.bin does not match its pinned SHA256 ($sum); not installing it"
    fi
    mv "$file.part" "$file"
  fi
  say "model: $file"
}

# --- links and units ---------------------------------------------------------------

# Links g4-dictate 1.0 made, which its renamed files leave dangling
remove_legacy_links() {
  local link target
  for link in "$BIN_DIR/g4-stream" "$UNIT_DIR/g4-stream.service" "$UNIT_DIR/whisper-server.service"; do
    [[ -L $link ]] || continue
    target=$(readlink "$link")
    case $target in
      */bin/g4-stream|*/systemd/g4-stream.service|*/systemd/whisper-server.service)
        # whisper-server.service is a common name: only remove ours (in this repo, or dangling)
        if [[ $target == "$REPO"/* || ! -e $link ]]; then
          [[ $link != *.service ]] || systemctl --user stop "$(basename "$link")" 2>/dev/null || true
          rm -f "$link"
          say "removed old link $link"
        fi ;;
    esac
  done
}

link_files() {
  local f
  mkdir -p "$BIN_DIR" "$UNIT_DIR"
  for f in "$REPO"/bin/*; do
    [[ -f $f && -x $f && $f != */hotscribe-tray ]] || continue   # setup_tray links the tray
    ln -sfn "$f" "$BIN_DIR/$(basename "$f")"
  done
  for f in "$REPO"/systemd/*.service; do ln -sfn "$f" "$UNIT_DIR/$(basename "$f")"; done
  systemctl --user daemon-reload
  say "linked bin/ into $BIN_DIR and systemd/ into $UNIT_DIR"
  case :$PATH: in *:"$BIN_DIR":*) ;; *) warn "$BIN_DIR is not in PATH; use the full path in hotkeys" ;; esac
}

check_typing() {
  local cmd
  cmd=$(cfg_get HOTSCRIBE_TYPE_CMD)
  if [[ -n $cmd && $cmd != ydotool* ]]; then
    command -v "${cmd%% *}" >/dev/null || warn "typing command '${cmd%% *}' (HOTSCRIBE_TYPE_CMD) not found"
    return 0
  fi
  check_deps ydotool
  if systemctl --user cat ydotool.service >/dev/null 2>&1; then
    systemctl --user enable --now ydotool.service
  else
    warn "no ydotool.service user unit found; ydotoold must be running for typing (see README: Nothing types)"
  fi
  if ! id -nG "$USER" 2>/dev/null | grep -qw input; then
    warn "$USER is not in the input group, which ydotool needs. Fix: sudo usermod -aG input $USER  (then log out and back in)"
  elif ! id -nG | grep -qw input; then
    warn "you were added to the input group but this session predates it; log out and back in"
  elif [[ -e /dev/uinput && ! -w /dev/uinput ]]; then
    warn "/dev/uinput is not writable by the input group. Fix:"
    warn "  echo 'KERNEL==\"uinput\", GROUP=\"input\", MODE=\"0660\"' | sudo tee /etc/udev/rules.d/60-hotscribe-uinput.rules"
    warn "  sudo udevadm control --reload && sudo udevadm trigger --name-match=uinput"
  fi
}

# --- tray icon and settings window (optional, needs PySide6) -------------------------

TRAY_ENTRIES=("$HOME/.local/share/applications/hotscribe.desktop" "$HOME/.config/autostart/hotscribe-tray.desktop")

# A Python that has PySide6: the system one, else the venv README.md suggests for older distros
tray_python() {
  local py
  for py in python3 "$APP_DATA/venv/bin/python"; do
    if "$py" -c 'import PySide6.QtWidgets' >/dev/null 2>&1; then echo "$py"; return 0; fi
  done
  return 1
}

pyside_hint() {
  local venv="python3 -m venv $APP_DATA/venv && $APP_DATA/venv/bin/pip install PySide6-Essentials"
  case $(distro) in
    arch)   say "Install with:  sudo pacman -S --needed pyside6 qt6-svg" ;;
    fedora) say "Install with:  sudo dnf install python3-pyside6" ;;
    debian) say "Install with:  sudo apt install python3-pyside6.qtwidgets python3-pyside6.qtsvg"
            say "  (Debian 13, Ubuntu 26.04 and newer; on older releases: sudo apt install python3-venv, then"
            say "  $venv)" ;;
    *)      say "Install with:  $venv" ;;
  esac
}

# Quits a running tray and removes the menu and autostart entries it or setup_tray made
remove_tray() {
  local f link=$BIN_DIR/hotscribe-tray
  python3 "$REPO/bin/hotscribe-tray" --quit 2>/dev/null || true
  for f in "${TRAY_ENTRIES[@]}"; do
    if [[ -f $f ]] && grep -qx 'X-Hotscribe-Managed=true' "$f"; then rm -f "$f"; say "removed $f"; fi
  done
  if [[ -L $link && $(readlink "$link") == "$REPO/bin/hotscribe-tray" ]]; then rm -f "$link"; say "removed $link"; fi
}

setup_tray() {
  local py
  if ((!tray)); then
    remove_tray
    return 0
  fi
  if ! py=$(tray_python); then
    say ""
    say "Optional: install PySide6 for the tray icon and settings window, then re-run install.sh"
    say "(or pass --no-tray to stop this hint)."
    pyside_hint
    return 0
  fi
  ln -sfn "$REPO/bin/hotscribe-tray" "$BIN_DIR/hotscribe-tray"
  "$py" "$REPO/bin/hotscribe-tray" --install-entries
}

# --- gkeybind ----------------------------------------------------------------------

print_gkeybind() {
  local uid prefix
  uid=$(id -u)
  prefix="runuser -u $USER -- env HOME=$HOME XDG_RUNTIME_DIR=/run/user/$uid DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/$uid/bus $BIN_DIR/hotscribe"
  cat <<EOF
# hotscribe entries for /etc/gkeybind.yml (G4 here; use g1..g9 for another key).
# gkeybind runs as root, so the commands switch to $USER and point at your session.
actions:
  g4:
    - command: $prefix start
  g4_release:
    - command: $prefix stop
EOF
}

build_gkeybind() {
  local dir=$APP_DATA/gkeybind
  check_deps git make crystal shards
  [[ -d $dir/.git ]] || git clone -q https://github.com/nickbclifford/gkeybind "$dir"
  git -C "$dir" checkout -q "$GKEYBIND_REF"
  if git -C "$dir" apply --check "$REPO/gkeybind/release-actions.patch" 2>/dev/null; then
    git -C "$dir" apply "$REPO/gkeybind/release-actions.patch"
  elif ! git -C "$dir" apply --reverse --check "$REPO/gkeybind/release-actions.patch" 2>/dev/null; then
    die "gkeybind/release-actions.patch does not apply to $dir"
  fi
  make -C "$dir" || die "gkeybind build failed; it also needs libkeyleds, libevdev and libxkbcommon (see its README)"
  say ""
  say "gkeybind built. Install it (as root) and add the bindings:"
  say "  sudo install -m755 $dir/bin/gkeybind /usr/bin/gkeybind"
  [[ -e /usr/lib/systemd/system/gkeybind.service || -e /etc/systemd/system/gkeybind.service ]] ||
    say "  sudo install -m644 $dir/gkeybind.service /etc/systemd/system/gkeybind.service && sudo systemctl enable gkeybind"
  say "  # merge the lines below into /etc/gkeybind.yml, then: sudo systemctl restart gkeybind"
  say ""
  print_gkeybind
}

# --- uninstall ---------------------------------------------------------------------

uninstall() {
  local f link
  systemctl --user stop hotscribe.service hotscribe-server.service 2>/dev/null || true
  for f in "$REPO"/bin/* "$REPO"/systemd/*.service; do
    case $f in */systemd/*) link=$UNIT_DIR/$(basename "$f") ;; *) link=$BIN_DIR/$(basename "$f") ;; esac
    if [[ -L $link && $(readlink "$link") == "$f" ]]; then rm -f "$link"; say "removed $link"; fi
  done
  remove_legacy_links
  remove_tray
  if [[ -L $SERVER_LINK ]]; then rm -f "$SERVER_LINK"; say "removed $SERVER_LINK"; fi
  systemctl --user daemon-reload
  say ""
  say "Left in place (delete them yourself if you want):"
  say "  config:       $CONFIG_DIR"
  say "  models:       $MODEL_DIR"
  say "  whisper.cpp:  $(whisper_dir)"
  [[ ! -d $APP_DATA ]] || say "  build data:   $APP_DATA"
  say "  ydotool.service is still enabled: systemctl --user disable --now ydotool.service"
  say "  and remove the hotkey you set up (gkeybind.yml, desktop shortcut, ...)."
}

# --- main --------------------------------------------------------------------------

case $mode in
  print-gkeybind) print_gkeybind; exit 0 ;;
  uninstall) uninstall; exit 0 ;;
  list-models) list_models; exit 0 ;;
  write-config) write_config; exit 0 ;;
  download-model) check_deps curl; download_model "$model_arg"; exit 0 ;;
esac

check_deps curl python3 pw-record pactl
write_config
setup_whisper
download_model
remove_legacy_links
link_files
check_typing
setup_tray
if ((gkeybind)); then build_gkeybind; fi

say ""
say "Done. Bind a hotkey to '$BIN_DIR/hotscribe start' (press) and 'stop' (release),"
say "or to 'hotscribe toggle' for press-only shortcuts. See README.md: Choosing a hotkey."
