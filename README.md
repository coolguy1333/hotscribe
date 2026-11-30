# g4-dictate

Hold the **G4** key on a Logitech G-key keyboard to dictate. Your words are typed into the focused window while
you talk, and the speech model runs only while the key is held.

- **Local and fast:** [whisper.cpp](https://github.com/ggml-org/whisper.cpp) `large-v3-turbo` (q5_0) on the GPU through
  Vulkan. The model loads in about 0.2 s, while you're already talking.
- **Types while you talk:** the current phrase is re-transcribed every 0.4 s, and a word is typed once two passes agree on
  it, so nothing has to be backspaced. A 0.6 s pause ends a phrase.
- **Nothing runs when idle:** `whisper-server` has `StopWhenUnneeded=yes` and only `g4-stream.service` pulls it up, so it
  exits when dictation ends, including after a crash. Each hold is capped at 5 minutes in case a key release is missed.
- **Mutes you elsewhere:** while G4 is held, every other app recording from the mic (Discord and so on) is muted at stream
  level, and unmuted on release. The unmute also runs as `ExecStopPost`, so you can't get stuck muted.

Measured on an RTX 5080 + Ryzen 9 9950X3D: ~860 MB VRAM, ~5% average GPU, ~17% of one CPU core and ~420 MB RAM while held.
Nothing while idle, apart from `ydotoold` (~2 MB).

## How it works

```
G4 down  -> gkeybind -> g4-dictate start -> systemctl --user start g4-stream.service
                                              |- whisper-server.service (Requires=, StopWhenUnneeded)
                                              '- g4-stream: pw-record -> VAD/phrases -> whisper -> ydotool type
G4 up    -> gkeybind -> g4-dictate stop  -> systemctl --user stop g4-stream.service
                                              '- types the last words, unmutes apps; whisper-server then exits
```

| Path | What it is |
|---|---|
| `bin/g4-stream` | The dictation process (Python, standard library only) |
| `bin/g4-dictate` | Start/stop wrapper that gkeybind calls |
| `systemd/` | User units: `g4-stream.service` and `whisper-server.service` |
| `gkeybind/release-actions.patch` | Adds `gN_release` actions to [gkeybind](https://github.com/nickbclifford/gkeybind) (it only fires on key press) |
| `gkeybind/gkeybind.example.yml` | The G4 bindings |
| `install.sh` | Builds whisper.cpp, downloads the model, links the scripts and units |

## Setup

Requirements: PipeWire (`pw-record`, `pactl`), `ydotool` with your user in the `input` group, a Vulkan GPU,
`cmake`/`git`/`curl`/`python3`, and for gkeybind, `crystal` and `shards`. On Arch:

```sh
sudo pacman -S --needed crystal shards ydotool vulkan-headers cmake
./install.sh
```

Then patch gkeybind and add the bindings (needs root):

```sh
git clone https://github.com/nickbclifford/gkeybind && cd gkeybind
git apply /path/to/g4-dictate/gkeybind/release-actions.patch && shards install && make
sudo install -m755 bin/gkeybind /usr/bin/gkeybind
# merge gkeybind/gkeybind.example.yml into /etc/gkeybind.yml, then:
sudo systemctl restart gkeybind
```

An AUR update of gkeybind replaces the patched binary. If G4 stops ending dictation on release, rebuild and reinstall it.

## Configuration

- **Mic:** the PipeWire source is found by its description, `Mic (mic)` by default. To change it, add a drop-in for
  `g4-stream.service` with `Environment=G4_MIC_DESC=Your Source`.
- **GPU:** `GGML_VK_VISIBLE_DEVICES=0` in `whisper-server.service` picks the Vulkan device.
- **Timing:** `STEP`, `PAUSE`, `MAX_SEG` and `SPEECH_RMS` are at the top of `bin/g4-stream`.
- **Log:** `$XDG_RUNTIME_DIR/g4-dictate/log`. Set `G4_DEBUG=1` to log every hypothesis.

## Testing

```sh
python3 -m unittest discover -s tests -v
```

For a full run without a mic, set `G4_TEST_AUDIO_CMD` to a command that writes raw s16le 16 kHz mono to stdout, e.g.
`ffmpeg -re -i samples/jfk.wav -f s16le -ac 1 -ar 16000 -`, and put a stub `ydotool` first in `PATH`. App muting is
skipped in test mode.

## Contributing

Commits and PR titles follow [Conventional Commits](https://www.conventionalcommits.org/) (`feat:`, `fix:`, `docs:` and
so on). Releases are made by release-please: merge its release PR to publish a version. Squash merging is off; use merge
commits.

## License

[PolyForm Noncommercial 1.0.0](LICENSE). Commercial use needs written permission.
