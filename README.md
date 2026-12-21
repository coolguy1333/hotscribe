# hotscribe

Local, private dictation for Linux. Hold a hotkey and talk; your words are typed into the focused window while you
speak. Speech recognition runs on your own machine with [whisper.cpp](https://github.com/ggml-org/whisper.cpp), and the
model is only loaded while you dictate.

(Formerly `g4-dictate`, which only supported the G4 key on Logitech keyboards. The `g4-dictate` command still works.)

- **Local and fast:** whisper.cpp `large-v3-turbo` (q5_0) on the GPU through Vulkan (CUDA and CPU-only builds also
  work). The model loads in about 0.2 s, while you're already talking.
- **Types while you talk:** the current phrase is re-transcribed every 0.4 s, and a word is typed once two passes agree on
  it, so nothing has to be backspaced. A 1 s pause ends a phrase (a short breath, once it runs past 12 s).
- **Nothing runs when idle:** `hotscribe-server` has `StopWhenUnneeded=yes` and only `hotscribe.service` pulls it up, so
  it exits when dictation ends, including after a crash. Each dictation is capped at 5 minutes in case a key release is
  missed.
- **Mutes you elsewhere:** while you dictate, every other app recording a microphone (Discord, games and so on, also
  when they record from a mixer's virtual mic) is muted at stream level, and unmuted afterwards. Apps that only record
  desktop audio (a speaker/sink monitor) are left alone. The unmute also runs as `ExecStopPost`, so you can't get stuck muted.
- **Any hotkey:** push-to-talk (start on press, stop on release) or toggle (press to start, press again to stop).
- **Optional tray icon and Settings window:** see at a glance whether you're dictating, click to start or stop, and
  change the settings without editing `config.env` ([Tray icon and Settings window](#tray-icon-and-settings-window)).

Measured on one machine (RTX 5080, Ryzen 9 9950X3D, Vulkan, `large-v3-turbo` q5_0): ~860 MB VRAM, ~5% average GPU, ~17%
of one CPU core and ~420 MB RAM while dictating, nothing while idle apart from `ydotoold` (~2 MB). Your numbers will
differ.

## How it works

```
key down -> hotscribe start -> systemctl --user start hotscribe.service
                                 |- hotscribe-server.service (Requires=, StopWhenUnneeded): whisper-server
                                 '- hotscribe-stream: pw-record -> phrases -> whisper -> ydotool type
key up   -> hotscribe stop  -> systemctl --user stop hotscribe.service
                                 '- types the last words, unmutes apps; hotscribe-server then exits
```

`hotscribe toggle` does start or stop depending on whether dictation is running.

## Requirements

- Linux with systemd (user services) and PipeWire (`pw-record`, `pactl`)
- `ydotool` 1.0 or newer for typing, with your user in the `input` group (or another typing tool, see
  [Configuration](#configuration))
- For the default Vulkan build: a GPU with a Vulkan driver, plus `glslc` and the Vulkan headers.
  No supported GPU? Use the CPU-only build (`./install.sh --cpu`) with a smaller model.
- `git`, `cmake`, a C++ compiler, `curl`, `python3`

| Distro | Command |
|---|---|
| Arch | `sudo pacman -S --needed git cmake gcc curl python pipewire libpulse ydotool shaderc vulkan-headers vulkan-icd-loader` |
| Debian / Ubuntu | `sudo apt install git cmake g++ curl python3 pipewire-bin pulseaudio-utils ydotool glslc libvulkan-dev` |
| Fedora | `sudo dnf install git cmake gcc-c++ curl python3 pipewire-utils pulseaudio-utils ydotool glslc vulkan-headers vulkan-loader-devel` |

For `--cpu` you can leave out the Vulkan packages (`shaderc`/`glslc` and the headers). For `--cuda` you need the CUDA
toolkit (`nvcc`) instead. `install.sh` checks all of this and prints the install command for anything missing; it never
runs `sudo` itself.

**Optional, for the tray icon and Settings window:** PySide6 (Qt for Python). Dictation works without it.

| Distro | Command |
|---|---|
| Arch | `sudo pacman -S --needed pyside6 qt6-svg` |
| Fedora | `sudo dnf install python3-pyside6` |
| Debian 13, Ubuntu 26.04 and newer | `sudo apt install python3-pyside6.qtwidgets python3-pyside6.qtsvg` |
| Older Debian/Ubuntu (no PySide6 packages), others | `sudo apt install python3-venv`, then `python3 -m venv ~/.local/share/hotscribe/venv && ~/.local/share/hotscribe/venv/bin/pip install PySide6-Essentials` |

`hotscribe-tray` uses that venv by itself when the system Python has no PySide6 (plain `pip install --user` is blocked
on current Debian and Ubuntu).

Debian 12 and Ubuntu 22.04 ship ydotool 0.1.x. If typing doesn't work with it, use `wtype` or `xdotool` instead (see
`HOTSCRIBE_TYPE_CMD`).

## Install

```sh
git clone https://github.com/coolguy1333/hotscribe hotscribe
cd hotscribe
./install.sh            # Vulkan (default)
./install.sh --cpu      # or: CPU only
./install.sh --cuda     # or: NVIDIA CUDA
./install.sh --prebuilt # Vulkan or CPU (with --cpu): download a ready-made whisper-server instead of compiling (x86_64)
```

`--prebuilt` takes the checked `whisper-server` from the `whisper-<version>` release (built once per whisper.cpp
version by CI) and compiles from source if it can't be downloaded or doesn't run on your system.

`install.sh` is safe to re-run. It:

1. writes `~/.config/hotscribe/config.env` with comments, if it doesn't exist yet
2. builds whisper.cpp's server (pinned release) in `~/.local/share/hotscribe/whisper.cpp`; set `WHISPER_DIR` to use
   another directory
3. downloads the model from `HOTSCRIBE_MODEL` to `~/.local/share/whisper/`
4. links `bin/` into `~/.local/bin` and `systemd/` into `~/.config/systemd/user`
5. enables `ydotool.service` and checks that ydotool can work (the `input` group and `/dev/uinput`)
6. if PySide6 is installed: links `hotscribe-tray`, adds a "hotscribe" app menu entry and starts the tray at login
   (`~/.config/autostart/hotscribe-tray.desktop`). Without PySide6 it prints the install command and carries on;
   `--no-tray` skips this step (and removes the tray entries an earlier run added)

Keep the cloned directory: the links point into it. Then set up a hotkey.

### From a release download

Each [release](https://github.com/coolguy1333/hotscribe/releases) has `hotscribe-vX.Y.Z-linux.tar.gz` and a
`SHA256SUMS` file. Download both, then:

```sh
sha256sum -c SHA256SUMS
tar -xzf hotscribe-vX.Y.Z-linux.tar.gz
cd hotscribe-vX.Y.Z
./install.sh            # or --cpu / --cuda, as above
```

Keep the extracted folder; the links point into it. To upgrade, extract the new version, run its `install.sh`, then
delete the old folder.

**Arch:** each release also has a `PKGBUILD` with the tarball's checksum filled in (not on the AUR). Download it into an
empty folder, then:

```sh
makepkg -si
hotscribe-install       # as your user: builds whisper.cpp, downloads the model, sets up the units
```

The package puts the files in `/usr/share/hotscribe` and adds a "hotscribe" app menu entry for the tray (install the
optional `pyside6` and `qt6-svg` to use it). Before removing it with `pacman -R hotscribe`, run
`hotscribe-install --uninstall`.

### Upgrading from g4-dictate 1.0

Run `git pull && ./install.sh` once. It finds your old install, writes a `config.env` that keeps your previous
settings (`Mic (mic)`, 8 threads, GPU 0), reuses `~/src/whisper.cpp` and the downloaded model, and replaces the old
`g4-stream.service` and `whisper-server.service` links. Your gkeybind bindings keep working because `g4-dictate`
still runs `hotscribe`.

## Choosing a hotkey

Bind `hotscribe start` to the key press and `hotscribe stop` to the release for push-to-talk. If your hotkey tool can
only run something on press, bind `hotscribe toggle`. Use the full path (`~/.local/bin/hotscribe`) because hotkey tools
often don't have `~/.local/bin` in their `PATH`.

**Hyprland** (push-to-talk), in `hyprland.conf`:

```
bind  = , F9, exec, ~/.local/bin/hotscribe start
bindr = , F9, exec, ~/.local/bin/hotscribe stop
```

**Sway** (push-to-talk), in `~/.config/sway/config`:

```
bindsym F9 exec ~/.local/bin/hotscribe start
bindsym --release F9 exec ~/.local/bin/hotscribe stop
```

**sxhkd** (X11; push-to-talk, `@` means on release), in `~/.config/sxhkd/sxhkdrc`:

```
F9
    ~/.local/bin/hotscribe start
@F9
    ~/.local/bin/hotscribe stop
```

**GNOME** (toggle): Settings → Keyboard → View and Customize Shortcuts → Custom Shortcuts → `+`. Command:
`sh -c '$HOME/.local/bin/hotscribe toggle'`, then pick a shortcut.

**KDE Plasma** (toggle): System Settings → Keyboard → Shortcuts → Add New → Command or Script. Command:
`sh -c '$HOME/.local/bin/hotscribe toggle'`, then pick a shortcut.

**keyd** (toggle). keyd runs commands as root, so switch to your user and point at your session (replace `you` and
`1000` with your user name and `id -u`), in `/etc/keyd/default.conf`:

```
[main]
f9 = command(runuser -u you -- env XDG_RUNTIME_DIR=/run/user/1000 DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus /home/you/.local/bin/hotscribe toggle)
```

**gkeybind** (Logitech G-keys, push-to-talk). [gkeybind](https://github.com/nickbclifford/gkeybind) only runs actions on
key press, so `gkeybind/release-actions.patch` adds `gN_release` actions. It needs `crystal` and `shards` (Arch:
`sudo pacman -S crystal shards`, others: [crystal-lang.org/install](https://crystal-lang.org/install/)) plus libkeyleds,
libevdev and libxkbcommon.

```sh
./install.sh --gkeybind        # builds the patched gkeybind and prints the sudo commands to install it
./install.sh --print-gkeybind  # prints the gkeybind.yml lines with your user name, home and uid
```

Merge the printed lines into `/etc/gkeybind.yml`, then `sudo systemctl restart gkeybind`. An AUR update of gkeybind
replaces the patched binary; if releasing the key stops ending dictation, run `./install.sh --gkeybind` again.

## Tray icon and Settings window

`hotscribe-tray` (needs PySide6, see [Requirements](#requirements)) puts a microphone in your panel's tray:

| Icon | Meaning |
|---|---|
| grey microphone | idle |
| red | dictating |
| orange | finishing: typing the last words after you let go |
| grey with a yellow warning sign | something is wrong: the last dictation failed, whisper-server isn't built or the model isn't downloaded. The tooltip says which. |

Left-click starts or stops dictation (like `hotscribe toggle`). The menu has **Start/Stop dictation**, **Settings…**,
**Open log** and **Quit**. `install.sh` starts the tray at login; start it now from the app menu or with
`hotscribe-tray &`. Running it again, or `hotscribe settings`, opens the Settings window of the running tray. Without a
running tray, `hotscribe settings` opens just the window.

**Settings** edits `~/.config/hotscribe/config.env` (see [Configuration](#configuration) for what each setting does):

- **Microphone:** your PipeWire sources by name, or System default. A saved mic that's unplugged right now stays
  selected.
- **Language:** a code like `en` or `de`, or `auto`. You can type any code.
- **Model:** the models `install.sh` knows; downloaded ones are marked. **Download** fetches the selected one with its
  checksum checked (`install.sh --download-model`), with progress.
- **Typing tool:** ydotool (the default), wtype, xdotool or your own command.
- **Clean up text**, **Pause that ends a phrase**, **Speech loudness** (Auto or a fixed number).
- **Advanced:** CPU threads, GPU device, port, step, longest phrase, debug logging, and a model file or whisper-server
  of your own.
- **Start the tray when I log in** adds or removes the autostart entry.

Values are checked with the same rules dictation uses, and problems show in red under the field; nothing is saved
until they're fixed. **Save** changes only the lines you changed and keeps your comments and any other lines.
**Restore defaults** fills in the defaults (Save to keep them). Changes apply from the next dictation; nothing restarts.

**Showing the tray.** KDE Plasma and most X11 panels show it as is. Elsewhere:

- **Hyprland:** a bar with a tray (e.g. waybar with the `tray` module), and in `hyprland.conf`
  `exec-once = ~/.local/bin/hotscribe-tray --autostart` (Hyprland doesn't run `~/.config/autostart` by itself;
  `--autostart` waits for the bar and does nothing if a tray already runs).
- **Sway:** add the `tray` module to waybar (swaybar has a tray too), and in `~/.config/sway/config`
  `exec ~/.local/bin/hotscribe-tray --autostart`.
- **GNOME:** install and enable the "AppIndicator and KStatusNotifierItem Support" extension (package
  `gnome-shell-extension-appindicator` on Arch, Debian, Ubuntu and Fedora; Ubuntu has it on by default), then log out
  and back in.

Without a tray, `hotscribe-tray` says so and opens the Settings window instead.

## Configuration

Everything is in `~/.config/hotscribe/config.env`, which both units load. Edit it by hand or with the
[Settings window](#tray-icon-and-settings-window). Changes apply from the next dictation. Values with spaces go in
double quotes, and an empty value means the default.

| Setting | Default | What it does |
|---|---|---|
| `HOTSCRIBE_MIC_DESC` | system default source | PipeWire source to record, by description (as in your sound settings) or name (`pactl list sources short`). `G4_MIC_DESC` still works. |
| `HOTSCRIBE_LANGUAGE` | `en` | Spoken language code, or `auto` to detect it |
| `HOTSCRIBE_MODEL` | `large-v3-turbo-q5_0` | Whisper model; after changing it, download it with `./install.sh --download-model` (or Download in Settings; checked against a pinned SHA256). Smaller: `small-q5_1`, `base.en`, `tiny.en` ([all names](https://huggingface.co/ggerganov/whisper.cpp/tree/main)) |
| `HOTSCRIBE_THREADS` | half of the CPU threads | CPU threads for whisper |
| `HOTSCRIBE_PORT` | `8178` | Port for whisper-server (127.0.0.1 only) |
| `HOTSCRIBE_GPU_DEVICE` | first GPU | GPU index for Vulkan or CUDA |
| `HOTSCRIBE_TYPE_CMD` | `ydotool type --key-delay 3 --escape=0 --` | Typing command; the text is added as the last argument. With ydotool, text is converted to plain ASCII first (curly quotes, dashes, accents), since ydotool skips other characters. E.g. `"wtype --"` (wlroots compositors like Sway and Hyprland) or `"xdotool type --delay 3 --"` (X11). `G4_TYPE_CMD` also works. |
| `HOTSCRIBE_STEP` | `0.4` | Seconds between re-transcriptions |
| `HOTSCRIBE_PAUSE` | `1.0` | Seconds of silence that end a phrase |
| `HOTSCRIBE_MAX_SEG` | `25` | Longest phrase in seconds (whisper's window is 30 s) |
| `HOTSCRIBE_SPEECH_RMS` | auto | Loudness (s16 RMS of 30 ms frames) that counts as speech. Auto: 3 × the background noise floor (40–400), measured continuously from the quietest moments of the last 10 s and carried over between presses, so there is no calibration to talk over. A number fixes it |
| `HOTSCRIBE_CLEAN` | on | Tidies the text: no ellipses or fillers (um, uh, comma-set "you know"/"like"), stutters collapsed, "i" and sentence capitals fixed. `0` types whisper's raw text |
| `HOTSCRIBE_DEBUG` | off | `1` logs every hypothesis and the typed text |
| `HOTSCRIBE_MODEL_FILE` | | Full path to a model file, instead of `HOTSCRIBE_MODEL` |
| `HOTSCRIBE_WHISPER_SERVER` | `~/.local/share/hotscribe/whisper-server` | A `whisper-server` binary to use instead of the one `install.sh` built |

The log is in `$XDG_RUNTIME_DIR/hotscribe/log` (cleared at logout). Dictated text is only logged with
`HOTSCRIBE_DEBUG=1`. To change the 5-minute cap, add a drop-in with `systemctl --user edit hotscribe.service` that sets
`RuntimeMaxSec=` (and the same, plus 60 s, on `hotscribe-server.service`).

## Troubleshooting

Start with the log and the journal:

```sh
cat "$XDG_RUNTIME_DIR/hotscribe/log"
journalctl --user -u hotscribe -u hotscribe-server -b
```

**No mic found** (`no default mic source found` or `mic source '...' not found`): check `pactl list sources short` and
`pactl get-default-source`. Pick your mic as the default input in your sound settings, or set `HOTSCRIBE_MIC_DESC` to
its description or name exactly.

**Nothing types:** try `ydotool type hello` in a terminal.
- `failed to connect socket`: `ydotoold` isn't running. `systemctl --user enable --now ydotool.service`; if your distro
  has no user unit for it, start `ydotoold` another way (for example from your compositor's autostart).
- Permission errors on `/dev/uinput`: add yourself to `input` (`sudo usermod -aG input $USER`), then log out and back in.
  If that's not enough, `install.sh` prints a udev rule that gives the `input` group access to `/dev/uinput`.
- Typing works in a terminal but not from the hotkey: check the log for `type command ... failed`.
- Or switch tools: `HOTSCRIBE_TYPE_CMD="wtype --"` on Sway/Hyprland, `"xdotool type --delay 3 --"` on X11.

**Some presses type nothing:** every press ends with an `audio:` line in the log, showing the seconds of audio received,
the median/p90/peak loudness and how many 30 ms frames passed the speech threshold (and what it was).
- Fewer seconds than you held the key, or `0.0s`: the recorder got no audio. Check the mic with `pw-record`.
- Audio received but 0 frames over the threshold: the mic delivered (near) silence. Noise suppression or gate effects
  between the mic and hotscribe can do this, so point `HOTSCRIBE_MIC_DESC` at the hardware mic itself (see
  `pactl list sources short`). With a fixed `HOTSCRIBE_SPEECH_RMS`, a quiet mic can stay under it; leave it empty (auto) instead.
- When you dictate from the hardware mic, mixer/effects streams that read it (`media.role=DSP`, Audio Mixer's `amx_*`)
  are not muted, so a mixer chain or recording bus keeps working. Apps recording from the mixer (chat apps, games)
  are still muted.

**A key keeps repeating** after you let go: run `~/.local/bin/hotscribe-stream --cleanup` (or press and release that
key). Make sure `hotscribe.service` has `KillMode=mixed` (re-run `install.sh` and `systemctl --user daemon-reload`).

**Stuck muted** in another app: run `~/.local/bin/hotscribe-stream --unmute`. If that doesn't help, unmute the app's
recording stream in `pavucontrol` (Recording tab).

**GPU not found**, or slow transcription: `journalctl --user -u hotscribe-server -b` shows which device whisper.cpp
used. Check that `vulkaninfo --summary` (from `vulkan-tools`) lists your GPU; if not, install its Vulkan driver (Mesa
`vulkan-radeon`/`vulkan-intel` on Arch, `mesa-vulkan-drivers` on Debian/Ubuntu/Fedora, or NVIDIA's driver). With more
than one GPU, set `HOTSCRIBE_GPU_DEVICE`. Without a usable GPU, run `./install.sh --cpu` and set a smaller
`HOTSCRIBE_MODEL` such as `base.en` or `small-q5_1`.

**No tray icon:** see [Showing the tray](#tray-icon-and-settings-window). `hotscribe-tray` in a terminal prints why it
can't start (for example the PySide6 install command).

**`whisper-server not reachable`**: the server didn't start within 20 s. `journalctl --user -u hotscribe-server -b`
says why (missing model, port in use, ...). Make sure `HOTSCRIBE_PORT` is free.

## Uninstall

```sh
./install.sh --uninstall
```

This stops dictation, quits the tray and removes the links, units, app menu entry and autostart entry `install.sh`
made. It leaves your config, the models and the whisper.cpp build (and the PySide6 venv, if you made one) in place and
prints their paths so you can delete them, and reminds you to remove your hotkey.

## Files

| Path | What it is |
|---|---|
| `bin/hotscribe` | `start` / `stop` / `toggle`, what your hotkey calls, and `settings` |
| `bin/hotscribe-stream` | The dictation process (Python, standard library only) |
| `bin/hotscribe-server` | Starts whisper-server with the settings from `config.env` |
| `bin/hotscribe-tray` | Tray icon and Settings window (optional, PySide6) |
| `bin/g4-dictate` | The old name of `hotscribe`, for existing bindings |
| `lib/hotscribe_common.py` | Setting rules and `config.env` editing, shared by `hotscribe-stream` and the tray (standard library only) |
| `icons/` | Tray icons (idle, dictating, finishing, error) and the app icon |
| `desktop/hotscribe.desktop` | App menu entry; `install.sh` makes the menu and autostart entries from it |
| `systemd/` | User units: `hotscribe.service` and `hotscribe-server.service` |
| `gkeybind/release-actions.patch` | Adds `gN_release` actions to gkeybind |
| `gkeybind/gkeybind.example.yml` | Example gkeybind bindings |
| `install.sh` | Installer, see `./install.sh --help` |
| `packaging/build-release.sh` | Builds and checks the release tarball, `SHA256SUMS` and `PKGBUILD` in `dist/` |
| `packaging/PKGBUILD` | Arch package template, installs from the release tarball |

## Testing

```sh
python3 -m unittest discover -s tests -v   # the tray tests build the windows offscreen if PySide6 is installed
shellcheck bin/hotscribe bin/hotscribe-server bin/g4-dictate install.sh packaging/build-release.sh
packaging/build-release.sh   # release files from the committed tree, into dist/
```

For a full run without a mic, set `HOTSCRIBE_TEST_AUDIO_CMD` to a command that writes raw s16le 16 kHz mono to stdout,
e.g. `ffmpeg -re -i samples/jfk.wav -f s16le -ac 1 -ar 16000 -`, and `HOTSCRIBE_TYPE_CMD=echo`. App muting is skipped in
test mode.

## Contributing

Commits and PR titles follow [Conventional Commits](https://www.conventionalcommits.org/) (`feat:`, `fix:`, `docs:` and
so on). Releases are made by release-please: merge its release PR to publish a version. Squash merging is off; use merge
commits.

## License

[PolyForm Noncommercial 1.0.0](LICENSE). Commercial use needs written permission.
