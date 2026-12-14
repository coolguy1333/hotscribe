"""Tests for the tray icon and settings window: the shared config rules in lib/hotscribe_common.py,
config.env editing, and a smoke test of the Qt window (skipped when PySide6 isn't installed, unless
HOTSCRIBE_REQUIRE_PYSIDE6=1, as in CI).
"""
import importlib.machinery
import importlib.util
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
BIN = os.path.join(REPO, "bin")
INSTALL = os.path.join(REPO, "install.sh")
sys.path.insert(0, os.path.join(REPO, "lib"))
import hotscribe_common as hc  # noqa: E402

ROOT = os.geteuid() == 0
NOT_ROOT = unittest.skipIf(ROOT, "install.sh refuses to run as root")


def load(name, path):
    loader = importlib.machinery.SourceFileLoader(name, path)
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(name, loader))
    loader.exec_module(mod)
    return mod


def cfg_get(text, key):
    """install.sh's own cfg_get, run on text."""
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "config.env")
        with open(path, "w") as f:
            f.write(text)
        script = f'set -euo pipefail\neval "$(sed -n \'/^cfg_get() {{/,/^}}/p\' "$1")"\nCONFIG=$2\ncfg_get "$3"'
        r = subprocess.run(["bash", "-c", script, "bash", INSTALL, path, key], capture_output=True, text=True,
                           check=True)
        return r.stdout


SAMPLE = """# hotscribe settings
# Format: KEY=value

# Microphone
HOTSCRIBE_MIC_DESC="Mic (mic)"
G4_TYPE_CMD=wtype
MY_OWN_THING=keep me

HOTSCRIBE_PAUSE=1.0
HOTSCRIBE_PORT=8178
"""


class EnvFileTests(unittest.TestCase):
    def test_parse_like_systemd(self):
        env = hc.read_env('A=plain\nB="two words"\nC=\'single\'\n  D = spaced  \n# E=comment\n; F=too\n'
                          'G="esc \\" \\\\ \\$ \\` \\n"\nH=trail   \nI=a\\\nb\nJ=one\nJ=two\nbad line\n'
                          'K="multi\nline"\nL=\nM=x"y"\n')
        self.assertEqual(env["A"], "plain")
        self.assertEqual(env["B"], "two words")
        self.assertEqual(env["C"], "single")
        self.assertEqual(env["D"], "spaced")
        self.assertNotIn("E", env)
        self.assertNotIn("F", env)
        self.assertEqual(env["G"], 'esc " \\ $ ` \\n')
        self.assertEqual(env["H"], "trail")
        self.assertEqual(env["I"], "ab")            # backslash-newline continues the line
        self.assertEqual(env["J"], "two")           # last one wins
        self.assertEqual(env["K"], "multi\nline")
        self.assertEqual(env["L"], "")
        self.assertEqual(env["M"], 'x"y"')          # quotes only count at the start of the value
        self.assertEqual(len(env), 11)

    def test_update_keeps_everything_else(self):
        out = hc.update_env_text(SAMPLE, {"HOTSCRIBE_PAUSE": "1.5", "HOTSCRIBE_PORT": "8178",
                                          "HOTSCRIBE_MIC_DESC": "USB Mic", "HOTSCRIBE_STEP": "0.5"})
        self.assertEqual(out, SAMPLE.replace("HOTSCRIBE_PAUSE=1.0", "HOTSCRIBE_PAUSE=1.5")
                         .replace('HOTSCRIBE_MIC_DESC="Mic (mic)"', 'HOTSCRIBE_MIC_DESC="USB Mic"')
                         + "HOTSCRIBE_STEP=0.5\n")

    def test_unchanged_value_leaves_line_alone(self):
        text = "HOTSCRIBE_MIC_DESC='Mic (mic)'\n"
        self.assertEqual(hc.update_env_text(text, {"HOTSCRIBE_MIC_DESC": "Mic (mic)"}), text)

    def test_last_assignment_is_the_one_changed(self):
        text = "HOTSCRIBE_PAUSE=0.5\n# later\nHOTSCRIBE_PAUSE=0.7\n"
        out = hc.update_env_text(text, {"HOTSCRIBE_PAUSE": "2"})
        self.assertEqual(out, "HOTSCRIBE_PAUSE=0.5\n# later\nHOTSCRIBE_PAUSE=2\n")

    def test_multiline_value_replaced_whole(self):
        text = 'A="one\ntwo"\nB=keep\n'
        self.assertEqual(hc.update_env_text(text, {"A": "x"}), "A=x\nB=keep\n")

    def test_no_final_newline(self):
        self.assertEqual(hc.update_env_text("A=1", {"B": "2"}), "A=1\nB=2\n")
        self.assertEqual(hc.update_env_text("A=1", {"A": "2"}), "A=2")

    def test_quoting_round_trips(self):
        values = ["", "plain", "Mic (mic)", "it's", "a  b", "wtype --", "xdotool type --delay 3 --",
                  "/home/me/My Models/x.bin", "#hash", ";semi", "a=b", "$HOME", "`cmd`", " lead", "trail ",
                  "100%", "Ünïcødé mic", "ydotool type --key-delay 3 --escape=0 --", "'quoted'"]
        for v in values:
            with self.subTest(v=v):
                text = hc.update_env_text("# comment\n", {"HOTSCRIBE_X": v})
                self.assertEqual(hc.read_env(text)["HOTSCRIBE_X"], v)          # systemd's EnvironmentFile
                self.assertEqual(cfg_get(text, "HOTSCRIBE_X"), v)               # install.sh's cfg_get

    def test_unquotable_values_rejected(self):
        for v in ['say "hi"', "back\\slash", "new\nline", "tab\there", "cr\r"]:
            with self.subTest(v=v):
                self.assertIsNotNone(hc.quote_error(v))
                with self.assertRaises(ValueError):
                    hc.update_env_text("", {"HOTSCRIBE_X": v})

    def test_write_file_atomic_keeps_mode_and_symlink(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        real = os.path.join(d, "dotfiles", "config.env")
        os.makedirs(os.path.dirname(real))
        with open(real, "w") as f:
            f.write(SAMPLE)
        os.chmod(real, 0o640)
        link = os.path.join(d, "config.env")
        os.symlink(real, link)
        self.assertTrue(hc.write_env_file(link, {"HOTSCRIBE_PAUSE": "2.0"}))
        self.assertTrue(os.path.islink(link))
        self.assertEqual(stat.S_IMODE(os.stat(real).st_mode), 0o640)
        with open(real) as f:
            self.assertIn("HOTSCRIBE_PAUSE=2.0\n", f.read())
        self.assertFalse(hc.write_env_file(link, {"HOTSCRIBE_PAUSE": "2.0"}))
        self.assertEqual(sorted(os.listdir(os.path.dirname(real))), ["config.env"])   # no temp file left

    def test_effective_value_honours_legacy_names(self):
        env = hc.read_env(SAMPLE)
        self.assertEqual(hc.effective(env, "TYPE_CMD"), ("wtype", "G4_TYPE_CMD"))
        self.assertEqual(hc.effective(env, "MIC_DESC"), ("Mic (mic)", "HOTSCRIBE_MIC_DESC"))


class ValidationTests(unittest.TestCase):
    """The Settings window accepts exactly what hotscribe-stream and hotscribe-server accept."""

    def test_numbers_match_load_config(self):
        raws = ["", "0", "0.04", "0.05", "0.1", "1", "2", "25", "1e3", "-1", "fast", "nan", "inf", "auto", "AUTO",
                " 1.5 ", "1,5"]
        for name in hc.NUMBERS:
            for raw in raws:
                with self.subTest(name=name, raw=raw):
                    errors = []
                    hc.load_config({"HOTSCRIBE_" + name: raw}, errors)
                    self.assertEqual(hc.validate(name, raw) is None, not errors)

    def test_port_matches_load_config_and_server(self):
        for raw in ["8178", "1", "65535", "0", "65536", "99999", "080", "http", "-1", "²", "80; rm -rf /"]:
            with self.subTest(raw=raw):
                errors = []
                hc.load_config({"HOTSCRIBE_PORT": raw}, errors)
                ok = hc.validate("PORT", raw) is None
                self.assertEqual(ok, not errors)
                self.assertEqual(ok, self.server_accepts(HOTSCRIBE_PORT=raw))

    def test_threads_and_model_match_server(self):
        for raw in ["", "1", "8", "08", "0", "-2", "two", "1.5"]:
            with self.subTest(threads=raw):
                self.assertEqual(hc.validate("THREADS", raw) is None, self.server_accepts(HOTSCRIBE_THREADS=raw))
        for raw in ["small-q5_1", "large-v3-turbo-q5_0", "base.en", "../x", "a/b", "a b", "x..y"]:
            with self.subTest(model=raw):
                self.assertEqual(hc.validate("MODEL", raw) is None, self.server_accepts(HOTSCRIBE_MODEL=raw))

    def server_accepts(self, **env):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        fake = os.path.join(d, "ws")
        with open(fake, "w") as f:
            f.write("#!/bin/sh\nexit 0\n")
        os.chmod(fake, 0o755)
        model = os.path.join(d, "m.bin")
        open(model, "w").close()
        r = subprocess.run([os.path.join(BIN, "hotscribe-server")], capture_output=True, text=True,
                           env={**os.environ, "HOTSCRIBE_WHISPER_SERVER": fake, "HOTSCRIBE_MODEL_FILE": model, **env})
        return r.returncode == 0

    def test_other_fields(self):
        good = {"LANGUAGE": ["en", "auto", "yue", ""], "GPU_DEVICE": ["", "0", "0,1"],
                "TYPE_CMD": ["", "wtype --", "my-typer --flag 'a b'"], "CLEAN": ["0", "1"], "DEBUG": ["", "1"],
                "MIC_DESC": ["Mic (mic)", "alsa_input.usb-x"]}
        bad = {"LANGUAGE": ["English", "e", "EN"], "GPU_DEVICE": ["gpu0", "0,", "-1"], "TYPE_CMD": ["'unclosed"],
               "CLEAN": ["yes"], "MIC_DESC": ['say "x"']}
        for name, vals in good.items():
            for v in vals:
                self.assertIsNone(hc.validate(name, v), (name, v))
        for name, vals in bad.items():
            for v in vals:
                self.assertIsNotNone(hc.validate(name, v), (name, v))

    def test_bad_type_cmd_no_longer_crashes_dictation(self):
        errors = []
        cfg = hc.load_config({"HOTSCRIBE_TYPE_CMD": "wtype 'oops"}, errors)
        self.assertEqual(cfg["TYPE_CMD"][0], "ydotool")
        self.assertTrue(errors)

    @NOT_ROOT
    def test_defaults_match_install_template(self):
        with tempfile.TemporaryDirectory() as home:
            r = subprocess.run([INSTALL, "--write-config"], capture_output=True, text=True,
                               env={**os.environ, "HOME": home})
            self.assertEqual(r.returncode, 0, r.stderr)
            with open(os.path.join(home, ".config", "hotscribe", "config.env")) as f:
                env = hc.read_env(f.read())
        self.assertEqual({k[len(hc.PREFIX):]: v for k, v in env.items()}, hc.DEFAULTS)


class InstallOptionTests(unittest.TestCase):
    def test_list_models_matches_checksums(self):
        names = subprocess.run([INSTALL, "--list-models"], capture_output=True, text=True, check=True).stdout.split()
        self.assertIn(hc.DEFAULT_MODEL, names)
        with open(INSTALL) as f:
            src = f.read()
        self.assertEqual(len(names), src.count(" ;;\n", src.index("model_sha256() {"),
                                               src.index("*) return 1 ;;", src.index("model_sha256() {"))))
        for n in names:
            self.assertIsNone(hc.validate("MODEL", n))

    def test_help_lists_new_options(self):
        out = subprocess.run([INSTALL, "--help"], capture_output=True, text=True, check=True).stdout
        for opt in ("--no-tray", "--download-model", "--write-config", "--list-models", "--uninstall"):
            self.assertIn(opt, out)

    @NOT_ROOT
    def test_download_model_rejects_bad_name_without_building(self):
        with tempfile.TemporaryDirectory() as home:
            r = subprocess.run([INSTALL, "--download-model=../evil"], capture_output=True, text=True,
                               env={**os.environ, "HOME": home})
            self.assertEqual(r.returncode, 1)
            self.assertIn("not a valid model name", r.stderr)
            r = subprocess.run([INSTALL, "--download-model=no-such-model"], capture_output=True, text=True,
                               env={**os.environ, "HOME": home})
            self.assertIn("unknown model", r.stderr)
            self.assertEqual(os.listdir(home), [])      # nothing built, linked or written


class MicAndStateTests(unittest.TestCase):
    PACTL = json.dumps([
        {"index": 1, "name": "alsa_output.pci.analog-stereo.monitor", "description": "Monitor of Speakers",
         "monitor_of_sink": "alsa_output.pci.analog-stereo", "properties": {"device.class": "monitor"}},
        {"index": 2, "name": "alsa_input.usb-Blue_Yeti", "description": "Yeti Stereo Microphone",
         "monitor_of_sink": "n/a", "properties": {"device.class": "sound"}},
        {"index": 3, "name": "alsa_input.pci.analog-stereo", "description": "Built-in Audio Analog Stereo",
         "monitor_of_sink": "n/a", "properties": {}},
        {"index": 4, "name": "bluez_input.headset"},
    ])

    def test_sources_without_monitors(self):
        self.assertEqual(hc.parse_sources(self.PACTL), [
            ("alsa_input.usb-Blue_Yeti", "Yeti Stereo Microphone"),
            ("alsa_input.pci.analog-stereo", "Built-in Audio Analog Stereo"),
            ("bluez_input.headset", "bluez_input.headset")])

    def test_bad_pactl_output(self):
        for out in ("", "not json", "{}", "[1, null]"):
            self.assertEqual(hc.parse_sources(out), [])

    def test_active_state_to_icon(self):
        cases = {"active": hc.DICTATING, "activating": hc.DICTATING, "reloading": hc.DICTATING,
                 "deactivating": hc.FINISHING, "inactive": hc.IDLE, "failed": hc.ERROR, "unknown": hc.ERROR}
        for state, icon in cases.items():
            self.assertEqual(hc.tray_state(state), icon, state)
        self.assertEqual(hc.tray_state("inactive", ["model missing"]), hc.ERROR)
        self.assertEqual(hc.tray_state("active", ["model missing"]), hc.DICTATING)

    def test_setup_problems(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        server, model = os.path.join(d, "ws"), os.path.join(d, "m.bin")
        env = {"HOTSCRIBE_WHISPER_SERVER": server, "HOTSCRIBE_MODEL_FILE": model}
        self.assertEqual(len(hc.setup_problems(env)), 2)
        open(model, "w").close()
        with open(server, "w") as f:
            f.write("#!/bin/sh\n")
        os.chmod(server, 0o755)
        self.assertEqual(hc.setup_problems(env), [])

    def test_desktop_entry_quotes_exec(self):
        template = "[Desktop Entry]\nExec=hotscribe-tray\nIcon=hotscribe\n"
        out = hc.desktop_entry(template, '/home/a b/$x"y\\z%/hotscribe-tray', "/i/hotscribe.svg", autostart=True)
        self.assertIn('Exec="/home/a b/\\\\$x\\\\"y\\\\\\\\z%%/hotscribe-tray" --autostart\n', out)
        self.assertIn("Icon=/i/hotscribe.svg\n", out)
        self.assertIn(hc.MANAGED, out.splitlines())


class TrayCommandTests(unittest.TestCase):
    def test_settings_command_runs_the_tray(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        fake_bin = os.path.join(d, "bin")
        os.makedirs(fake_bin)
        for name in ("hotscribe", "hotscribe-tray"):
            if name == "hotscribe":
                shutil.copy(os.path.join(BIN, name), fake_bin)
            else:
                with open(os.path.join(fake_bin, name), "w") as f:
                    f.write('#!/bin/sh\necho "tray $*"\n')
                os.chmod(os.path.join(fake_bin, name), 0o755)
        link = os.path.join(d, "hotscribe")          # as ~/.local/bin/hotscribe links into the repo
        os.symlink(os.path.join(fake_bin, "hotscribe"), link)
        r = subprocess.run([link, "settings"], capture_output=True, text=True)
        self.assertEqual((r.returncode, r.stdout), (0, "tray --settings\n"))

    def test_usage_mentions_settings(self):
        r = subprocess.run([os.path.join(BIN, "hotscribe")], capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)
        self.assertIn("settings", r.stderr)

    def test_quit_without_a_running_tray_or_pyside(self):
        r = subprocess.run([sys.executable, "-I", os.path.join(BIN, "hotscribe-tray"), "--quit"],
                           capture_output=True, text=True, env={**os.environ, "XDG_RUNTIME_DIR": tempfile.mkdtemp()})
        self.assertEqual(r.returncode, 0, r.stderr)


try:
    import PySide6  # noqa: F401
    HAVE_QT = True
except ImportError:
    HAVE_QT = False


@unittest.skipUnless(HAVE_QT or os.environ.get("HOTSCRIBE_REQUIRE_PYSIDE6") == "1", "PySide6 is not installed")
class QtSmokeTests(unittest.TestCase):
    """Builds the Settings window and the tray offscreen."""

    @classmethod
    def setUpClass(cls):
        cls.home = tempfile.mkdtemp()
        cls.env_backup = {k: os.environ.get(k) for k in ("HOME", "XDG_RUNTIME_DIR", "QT_QPA_PLATFORM")}
        os.environ.update(HOME=cls.home, XDG_RUNTIME_DIR=tempfile.mkdtemp(), QT_QPA_PLATFORM="offscreen")
        for mod in ("hotscribe_common",):
            sys.modules.pop(mod, None)          # re-read the paths under the test HOME
        cls.tray = load("hotscribe_tray", os.path.join(BIN, "hotscribe-tray"))
        cls.hc = cls.tray.hc
        cls.ui = cls.tray.qt_ui()
        cls.app = cls.ui.QtWidgets.QApplication.instance() or cls.ui.QtWidgets.QApplication([])

    @classmethod
    def tearDownClass(cls):
        # Tear Qt down here rather than during interpreter exit, where it can segfault
        cls.ui.QtCore.QCoreApplication.sendPostedEvents(None, cls.ui.QtCore.QEvent.DeferredDelete)
        cls.app.shutdown()
        for k, v in cls.env_backup.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        sys.modules.pop("hotscribe_common", None)
        shutil.rmtree(cls.home, ignore_errors=True)

    def keep(self, widget):
        """Delete widget after the test, while QApplication is alive (not at interpreter exit, which can crash)."""
        def drop():
            widget.close()
            widget.deleteLater()
            self.ui.QtCore.QCoreApplication.sendPostedEvents(None, self.ui.QtCore.QEvent.DeferredDelete)
        self.addCleanup(drop)
        return widget

    def setUp(self):
        os.makedirs(os.path.dirname(self.hc.CONFIG_PATH), exist_ok=True)
        with open(self.hc.CONFIG_PATH, "w") as f:
            f.write(SAMPLE + "HOTSCRIBE_MODEL=tiny.en\n")
        os.makedirs(self.hc.MODEL_DIR, exist_ok=True)       # the default model counts as downloaded
        open(os.path.join(self.hc.MODEL_DIR, f"ggml-{self.hc.DEFAULT_MODEL}.bin"), "w").close()

    def test_settings_window_edits_only_what_changed(self):
        w = self.keep(self.ui.Settings())
        w.show()
        self.app.processEvents()
        self.assertGreater(w.model.count(), 30)
        self.assertEqual(w.model.currentData(), "tiny.en")
        self.assertTrue(w.get_model.isVisibleTo(w))             # not downloaded: offer the download
        self.assertEqual(w.mic.currentData(), "Mic (mic)")      # kept although not plugged in
        self.assertIsNone(w.type_tool.currentData())             # custom: the legacy G4_TYPE_CMD=wtype
        self.assertEqual(w.type_cmd.text(), "wtype")
        w.pause.setText("0.01")
        w.save()
        self.assertTrue(w.errors["PAUSE"].isVisibleTo(w))
        with open(self.hc.CONFIG_PATH) as f:
            self.assertIn("HOTSCRIBE_PAUSE=1.0\n", f.read())    # nothing saved
        w.pause.setText("1.5")
        w.language.setEditText("de")
        w.save()
        with open(self.hc.CONFIG_PATH) as f:
            text = f.read()
        self.assertEqual(text, SAMPLE.replace("PAUSE=1.0", "PAUSE=1.5") + "HOTSCRIBE_MODEL=tiny.en\n"
                         "HOTSCRIBE_LANGUAGE=de\n")

    def test_legacy_key_blocks_default(self):
        w = self.keep(self.ui.Settings())
        w.type_tool.setCurrentIndex(0)          # ydotool = empty, but G4_TYPE_CMD would still win
        values, bad = w.check()
        self.assertIn("TYPE_CMD", bad)
        self.assertIn("G4_TYPE_CMD", w.errors["TYPE_CMD"].text())

    def test_restore_defaults_and_autostart(self):
        w = self.keep(self.ui.Settings())
        w.restore_defaults()
        w.type_cmd.setText("")
        w.type_tool.setCurrentIndex(1)          # wtype: G4_TYPE_CMD stays overridden, not blocking
        w.autostart.setChecked(True)
        w.save()
        with open(self.hc.CONFIG_PATH) as f:
            env = self.hc.read_env(f.read())
        self.assertEqual(env["HOTSCRIBE_MODEL"], self.hc.DEFAULT_MODEL)
        self.assertEqual(env["HOTSCRIBE_MIC_DESC"], "")
        self.assertEqual(env["MY_OWN_THING"], "keep me")
        self.assertTrue(self.hc.autostart_enabled())
        w = self.keep(self.ui.Settings())
        self.assertTrue(w.autostart.isChecked())
        w.autostart.setChecked(False)
        w.save()
        self.assertFalse(os.path.exists(self.hc.AUTOSTART_PATH))

    def test_tray_shows_state(self):
        t = self.ui.Tray(self.app, show_tray=True)
        self.addCleanup(t.shutdown)
        for state in ("idle", "dictating", "finishing", "error"):
            self.assertFalse(self.ui.load_icon(state).isNull(), state)
        t.state, t.detail = self.hc.DICTATING, ""
        t.show_state()
        self.assertEqual(t.toggle_action.text(), "Stop dictation")
        self.assertEqual(t.tray.toolTip(), "hotscribe: dictating")
        t.state, t.detail = self.hc.ERROR, "model not found"
        t.show_state()
        self.assertEqual(t.toggle_action.text(), "Start dictation")
        self.assertIn("model not found", t.tray.toolTip())
        t.open_settings()
        self.assertIsNotNone(t.window)
        t.window.close()


if __name__ == "__main__":
    unittest.main()
