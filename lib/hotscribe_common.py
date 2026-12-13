"""Setting rules shared by hotscribe's programs: defaults, minimums and checks in one place.

Standard library only: hotscribe-stream imports it and must not need anything else.
"""
import math
import re
import shlex

PREFIX = "HOTSCRIBE_"

DEFAULT_TYPE_CMD = "ydotool type --key-delay 3 --escape=0 --"   # escape off: "\\n" must not press Enter
DEFAULT_PORT = "8178"
# Older names from g4-dictate 1.0, still honoured when the new one is unset
LEGACY = {"MIC_DESC": "G4_MIC_DESC", "TYPE_CMD": "G4_TYPE_CMD", "DEBUG": "G4_DEBUG",
          "TEST_AUDIO_CMD": "G4_TEST_AUDIO_CMD"}
NUMBERS = {                 # name: (default, minimum)
    "STEP": (0.4, 0.05),    # seconds between re-transcriptions
    "PAUSE": (1.0, 0.1),    # silence that ends a phrase
    "MAX_SEG": (25.0, 2.0), # force a phrase break before whisper's 30 s window
    "SPEECH_RMS": (None, 1.0),   # frame loudness (s16 RMS) that counts as speech; None/"auto" = adaptive
}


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
