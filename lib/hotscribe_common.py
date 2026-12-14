"""Code shared by hotscribe-stream (dictation) and hotscribe-tray (tray icon and settings window).

Standard library only: hotscribe-stream imports it and must keep working without PySide6.
It holds the setting rules (one place for defaults, minimums and checks), reading and editing
config.env the way systemd's EnvironmentFile= and install.sh's cfg_get read it, the mic list,
and how hotscribe.service's state maps to the tray icon.
"""
import json
import math
import os
import re
import shlex
import stat
import tempfile

PREFIX = "HOTSCRIBE_"
CONFIG_PATH = os.path.join(os.path.expanduser("~"), ".config", "hotscribe", "config.env")
DATA_DIR = os.path.join(os.path.expanduser("~"), ".local", "share")
MODEL_DIR = os.path.join(DATA_DIR, "whisper")
SERVER_LINK = os.path.join(DATA_DIR, "hotscribe", "whisper-server")
AUTOSTART_PATH = os.path.join(os.path.expanduser("~"), ".config", "autostart", "hotscribe-tray.desktop")
APP_ENTRY_PATH = os.path.join(DATA_DIR, "applications", "hotscribe.desktop")

DEFAULT_TYPE_CMD = "ydotool type --key-delay 3 --escape=0 --"   # escape off: "\\n" must not press Enter
DEFAULT_PORT = "8178"
DEFAULT_MODEL = "large-v3-turbo-q5_0"
# Older names from g4-dictate 1.0, still honoured when the new one is unset
LEGACY = {"MIC_DESC": "G4_MIC_DESC", "TYPE_CMD": "G4_TYPE_CMD", "DEBUG": "G4_DEBUG",
          "TEST_AUDIO_CMD": "G4_TEST_AUDIO_CMD"}
NUMBERS = {                 # name: (default, minimum)
    "STEP": (0.4, 0.05),    # seconds between re-transcriptions
    "PAUSE": (1.0, 0.1),    # silence that ends a phrase
    "MAX_SEG": (25.0, 2.0), # force a phrase break before whisper's 30 s window
    "SPEECH_RMS": (None, 1.0),   # frame loudness (s16 RMS) that counts as speech; None/"auto" = adaptive
}
# What the settings window offers and "Restore defaults" sets: the values install.sh's config.env
# template writes (a test checks they match). Empty means the built-in default.
DEFAULTS = {"MIC_DESC": "", "LANGUAGE": "en", "MODEL": DEFAULT_MODEL, "THREADS": "", "PORT": DEFAULT_PORT,
            "GPU_DEVICE": "", "TYPE_CMD": "", "STEP": "0.4", "PAUSE": "1.0", "MAX_SEG": "25",
            "SPEECH_RMS": "", "CLEAN": "1", "DEBUG": ""}
SETTINGS = list(DEFAULTS) + ["MODEL_FILE", "WHISPER_SERVER"]


# --- reading settings ---------------------------------------------------------------

def setting(env, name, default=""):
    """HOTSCRIBE_<name>, else its 1.0 G4_ name, else default. Empty counts as unset."""
    for key in (PREFIX + name, LEGACY.get(name)):
        if key and env.get(key, "").strip():
            return env[key].strip()
    return default


def number_error(name, raw):
    """Why raw can't be HOTSCRIBE_<name> (one of NUMBERS), or None. Empty is fine (the default)."""
    default, minimum = NUMBERS[name]
    raw = raw.strip()
    if not raw or (default is None and raw.lower() == "auto"):
        return None
    try:
        value = float(raw)
    except ValueError:
        value = math.nan
    if not (math.isfinite(value) and value >= minimum):
        return f"must be a number of at least {minimum:g}" + (" (or auto)" if default is None else "")
    return None


def port_error(raw):
    raw = raw.strip()
    if raw and not (re.fullmatch(r"[0-9]{1,5}", raw) and 1 <= int(raw) <= 65535):
        return "must be a port number from 1 to 65535"
    return None


def threads_error(raw):
    raw = raw.strip()
    if raw and not (re.fullmatch(r"[0-9]+", raw) and int(raw) >= 1):
        return "must be a whole number of at least 1 (empty = half of the CPU threads)"
    return None


def model_error(raw):
    # The same rule as install.sh's download_model and hotscribe-server
    raw = raw.strip()
    if raw and not (re.fullmatch(r"[A-Za-z0-9._-]+", raw) and ".." not in raw):
        return "may only contain letters, digits, '.', '_' and '-'"
    return None


def load_config(env, errors=None):
    """The settings hotscribe-stream runs with. Bad values fall back to the default; why goes to errors."""
    errors = [] if errors is None else errors
    cfg = {"MIC_DESC": setting(env, "MIC_DESC"),          # PipeWire source description or name; "" = default source
           "DEBUG": setting(env, "DEBUG") not in ("", "0"),
           "CLEAN": setting(env, "CLEAN", "1").lower() not in ("0", "off", "no", "false"),   # tidy up the text
           "TEST_AUDIO_CMD": setting(env, "TEST_AUDIO_CMD"),   # testing: raw s16 16 kHz mono on stdout
           "PORT": setting(env, "PORT", DEFAULT_PORT)}
    try:
        cfg["TYPE_CMD"] = shlex.split(setting(env, "TYPE_CMD", DEFAULT_TYPE_CMD))
    except ValueError as e:
        errors.append(f"HOTSCRIBE_TYPE_CMD can't be split into words ({e}), using ydotool")
        cfg["TYPE_CMD"] = []
    if not cfg["TYPE_CMD"]:
        cfg["TYPE_CMD"] = shlex.split(DEFAULT_TYPE_CMD)
    if port_error(cfg["PORT"]):
        errors.append(f"HOTSCRIBE_PORT={cfg['PORT']!r} is not a port number, using {DEFAULT_PORT}")
        cfg["PORT"] = DEFAULT_PORT
    for name, (default, minimum) in NUMBERS.items():
        raw = setting(env, name)
        if number_error(name, raw):
            errors.append(f"HOTSCRIBE_{name}={raw!r} is not a number >= {minimum}, "
                          f"using {'auto' if default is None else default}")
            raw = ""
        cfg[name] = float(raw) if raw and raw.lower() != "auto" else default
    return cfg


# --- checks for the settings window -------------------------------------------------

LANGUAGES = [("auto", "detect"), ("en", "English"), ("de", "German"), ("fr", "French"), ("es", "Spanish"),
             ("it", "Italian"), ("pt", "Portuguese"), ("nl", "Dutch"), ("pl", "Polish"), ("sv", "Swedish"),
             ("da", "Danish"), ("no", "Norwegian"), ("fi", "Finnish"), ("cs", "Czech"), ("uk", "Ukrainian"),
             ("ru", "Russian"), ("tr", "Turkish"), ("el", "Greek"), ("ar", "Arabic"), ("he", "Hebrew"),
             ("hi", "Hindi"), ("zh", "Chinese"), ("ja", "Japanese"), ("ko", "Korean")]
TYPE_TOOLS = {"wtype": "wtype --", "xdotool": "xdotool type --delay 3 --"}


def quote_error(value):
    """Why value can't be written to config.env so systemd and install.sh both read it back exactly."""
    if '"' in value or "\\" in value:
        return 'can\'t contain " or \\'
    if any(ord(c) < 32 or ord(c) == 127 for c in value):
        return "can't contain control characters or line breaks"
    return None


def validate(name, value):
    """Why value can't be saved as HOTSCRIBE_<name>, or None. The same rules hotscribe-stream and
    hotscribe-server apply, plus checks for values they pass through as they are."""
    value = value.strip()
    err = quote_error(value)
    if err:
        return err
    if name in NUMBERS:
        return number_error(name, value)
    if name == "PORT":
        return port_error(value)
    if name == "THREADS":
        return threads_error(value)
    if name == "MODEL":
        return model_error(value)
    if name == "GPU_DEVICE" and value and not re.fullmatch(r"[0-9]+(,[0-9]+)*", value):
        return "must be a GPU number like 0, or a list like 0,1"
    if name == "LANGUAGE" and value and not re.fullmatch(r"auto|[a-z]{2,3}", value):
        return "must be a language code like en or de, or auto"
    if name == "TYPE_CMD" and value:
        try:
            if not shlex.split(value):
                return "is empty"
        except ValueError as e:
            return f"can't be split into words ({e})"
    if name in ("CLEAN", "DEBUG") and value not in ("", "0", "1"):
        return "must be 0 or 1"
    return None


# --- config.env --------------------------------------------------------------------

def parse_env(text):
    """Assignments in an EnvironmentFile, as systemd reads it (src/basic/env-file.c).

    Returns (key, value, first_line, last_line) per assignment in file order; later ones win.
    """
    out, key, value = [], "", []
    state, start, line = "PRE_KEY", 0, 0
    trail = -1          # start of trailing whitespace in an unquoted value

    def push(end_line):
        k = key.strip()
        if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", k):
            v = "".join(value)
            out.append((k, v[:trail] if trail >= 0 and state == "VALUE" else v, start, end_line))

    for c in text + "\n":
        nl = c in "\n\r"
        if state == "PRE_KEY":
            if c in "#;":
                state = "COMMENT"
            elif not c.isspace():
                state, key, value, trail, start = "KEY", c, [], -1, line
        elif state == "KEY":
            if nl:
                state = "PRE_KEY"
            elif c == "=":
                state = "PRE_VALUE"
            else:
                key += c
        elif state == "PRE_VALUE":
            if nl:
                push(line)
                state = "PRE_KEY"
            elif c == "'":
                state = "SINGLE"
            elif c == '"':
                state = "DOUBLE"
            elif c == "\\":
                state = "VALUE_ESCAPE"
            elif not c.isspace():
                state, trail = "VALUE", -1
                value.append(c)
        elif state == "VALUE":
            if nl:
                push(line)
                state = "PRE_KEY"
            elif c == "\\":
                state, trail = "VALUE_ESCAPE", -1
            else:
                if not c.isspace():
                    trail = -1
                elif trail < 0:
                    trail = len(value)
                value.append(c)
        elif state == "VALUE_ESCAPE":
            state = "VALUE"
            if not nl:
                value.append(c)
        elif state == "SINGLE":
            if c == "'":
                state = "PRE_VALUE"
            else:
                value.append(c)
        elif state == "DOUBLE":
            if c == '"':
                state = "PRE_VALUE"
            elif c == "\\":
                state = "DOUBLE_ESCAPE"
            else:
                value.append(c)
        elif state == "DOUBLE_ESCAPE":
            state = "DOUBLE"
            if c in '"\\`$':
                value.append(c)
            elif not nl:
                value += ["\\", c]
        elif state == "COMMENT":
            if c == "\\":
                state = "COMMENT_ESCAPE"
            elif nl:
                state = "PRE_KEY"
        elif state == "COMMENT_ESCAPE":
            state = "COMMENT"
        if c == "\n":
            line += 1
    return out


def read_env(text):
    """KEY -> value, last assignment winning, as the services see config.env."""
    return {k: v for k, v, _, _ in parse_env(text)}


def format_value(value):
    """value as config.env text that systemd's EnvironmentFile and install.sh's cfg_get read back exactly."""
    err = quote_error(value)
    if err:
        raise ValueError(f"{value!r} {err}")
    if re.fullmatch(r"[A-Za-z0-9._,:/@%+=-]*", value):
        return value
    return f'"{value}"'


def update_env_text(text, changes):
    """text with each KEY in changes set to its value. Only lines whose value changes are touched;
    comments, blank lines and other keys stay as they are, and missing keys go at the end."""
    parts = text.split("\n")            # parse_env counts lines by \n only
    lines = [p + "\n" for p in parts[:-1]] + ([parts[-1]] if parts[-1] else [])
    last = {}
    for k, _, first, end in parse_env(text):
        last[k] = (first, end)
    current = read_env(text)
    appended = []
    for key, value in changes.items():
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
            raise ValueError(f"bad key {key!r}")
        new = f"{key}={format_value(value)}"
        if key in last:
            if current[key] == value:
                continue
            first, end = last[key]
            ending = "\n" if lines[end].endswith("\n") else ""
            lines[first:end + 1] = [new + ending] + [""] * (end - first)   # keep the indexes of later keys
        else:
            appended.append(new + "\n")
    if appended and lines and not lines[-1].endswith("\n"):
        lines[-1] += "\n"
    return "".join(lines + appended)


def write_env_file(path, changes):
    """Apply changes to the config file in place, atomically, keeping its mode. Returns True if it changed.

    The file is re-read here, so edits made by hand since it was loaded are kept.
    """
    real = os.path.realpath(path)          # a symlinked config (dotfiles) stays a symlink
    with open(real) as f:
        text = f.read()
    new = update_env_text(text, changes)
    if new == text:
        return False
    mode = stat.S_IMODE(os.stat(real).st_mode)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(real), prefix=".config.env.")
    try:
        with os.fdopen(fd, "w") as f:
            f.write(new)
            f.flush()
            os.fchmod(f.fileno(), mode)
            os.fsync(f.fileno())
        os.replace(tmp, real)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise
    return True


def read_config(path=CONFIG_PATH):
    try:
        with open(path) as f:
            return read_env(f.read())
    except FileNotFoundError:
        return {}


def effective(env, name):
    """The value hotscribe uses for HOTSCRIBE_<name>, and the key it came from (for the legacy G4_ names)."""
    for key in (PREFIX + name, LEGACY.get(name)):
        if key and env.get(key, "").strip():
            return env[key].strip(), key
    return "", PREFIX + name


# --- environment around the settings -------------------------------------------------

def parse_sources(pactl_json_text):
    """(name, description) of each microphone in `pactl -f json list sources`, monitors left out."""
    try:
        sources = json.loads(pactl_json_text or "[]")
    except ValueError:
        return []
    mics = []
    for s in sources if isinstance(sources, list) else []:
        if not isinstance(s, dict) or not s.get("name"):
            continue
        props = s.get("properties") or {}
        monitor = s.get("monitor_of_sink") not in (None, "", "n/a") or s["name"].endswith(".monitor") \
            or props.get("device.class") == "monitor"
        if not monitor:
            mics.append((s["name"], s.get("description") or s["name"]))
    return mics


def model_path(env):
    file = env.get(PREFIX + "MODEL_FILE", "").strip()
    return file or os.path.join(MODEL_DIR, f"ggml-{env.get(PREFIX + 'MODEL', '').strip() or DEFAULT_MODEL}.bin")


def server_path(env):
    return env.get(PREFIX + "WHISPER_SERVER", "").strip() or SERVER_LINK


def setup_problems(env):
    """What keeps dictation from starting at all, checked the way hotscribe-server checks it."""
    problems = []
    server = server_path(env)
    if not (os.path.isfile(server) and os.access(server, os.X_OK)):
        problems.append(f"whisper-server not found at {server}; run install.sh")
    model = model_path(env)
    if not os.path.isfile(model):
        problems.append(f"model not found at {model}; download it in Settings or run install.sh --download-model")
    return problems


# hotscribe.service ActiveState -> what the tray shows
DICTATING, FINISHING, IDLE, ERROR = "dictating", "finishing", "idle", "error"


def tray_state(active_state, problems=()):
    """Icon state for hotscribe.service's ActiveState, given setup problems (see setup_problems)."""
    if active_state in ("active", "activating", "reloading"):
        return DICTATING
    if active_state == "deactivating":
        return FINISHING
    if active_state == "failed" or problems or active_state not in ("inactive", ""):
        return ERROR
    return IDLE


# --- desktop entries -----------------------------------------------------------------

MANAGED = "X-Hotscribe-Managed=true"


def desktop_entry(template, exec_path, icon, autostart=False):
    """The packaged desktop/hotscribe.desktop with Exec and Icon pointed at this install."""
    def esc(s):
        # Desktop Entry spec: quote the path; inside quotes escape " ` $ \ and the string level doubles \\
        return '"' + re.sub(r'([\\"`$])', r"\\\1", s).replace("\\", "\\\\").replace("%", "%%") + '"'
    out = []
    for line in template.splitlines():
        if line.startswith("Exec="):
            line = "Exec=" + esc(exec_path) + (" --autostart" if autostart else "")
        elif line.startswith("Icon="):
            line = "Icon=" + icon
        out.append(line)
    out.append(MANAGED)
    if autostart:
        out.append("X-GNOME-Autostart-enabled=true")
    return "\n".join(out) + "\n"


def is_managed(path):
    try:
        with open(path) as f:
            return MANAGED in f.read().splitlines()
    except OSError:
        return False


def autostart_enabled(path=AUTOSTART_PATH):
    """Our autostart entry exists and isn't switched off (Hidden=true, as desktops do it)."""
    try:
        with open(path) as f:
            lines = f.read().splitlines()
    except OSError:
        return False
    return "Hidden=true" not in lines and "X-GNOME-Autostart-enabled=false" not in lines
