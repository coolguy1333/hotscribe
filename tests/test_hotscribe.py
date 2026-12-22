"""Tests for hotscribe: typing logic, config, mic selection and the shell wrappers.

whisper, pactl, ydotool and systemctl are stubbed out, so this runs anywhere.
"""
import importlib.machinery
import importlib.util
import http.server
import json
import shutil
import socket
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
BIN = os.path.join(HERE, "..", "bin")
os.environ["XDG_RUNTIME_DIR"] = tempfile.mkdtemp()
for _k in list(os.environ):                      # the developer's own settings must not leak in
    if _k.startswith(("HOTSCRIBE_", "G4_")):
        del os.environ[_k]
_loader = importlib.machinery.SourceFileLoader("hotscribe_stream", os.path.join(BIN, "hotscribe-stream"))
g4 = importlib.util.module_from_spec(importlib.util.spec_from_loader("hotscribe_stream", _loader))
_loader.exec_module(g4)
_real_transcribe = g4.transcribe


LOUD = (b"\x00\x10" * 20 + b"\x00\xf0" * 20) * (g4.FRAME // 40)   # one frame of speech
QUIET = bytes(g4.FRAME * 2)


class FakeDictation(g4.Dictation):
    """Feeds scripted hypotheses and records what would be typed."""

    def __init__(self, hyps=(), seconds=2.0, quiet_end=0.0):
        super().__init__()
        self.hyps = iter(hyps)
        self.out = []
        self.set_audio(seconds, quiet_end)

    def set_audio(self, seconds, quiet_end=0.0):
        """seconds of audio, the last quiet_end of it silent."""
        self.audio, self.levels, self.speech = bytearray(), [], False
        frames, quiet = int(seconds * g4.RATE / g4.FRAME), int(quiet_end * g4.RATE / g4.FRAME)
        for i in range(frames):
            self.feed(QUIET if i >= frames - quiet else LOUD)

    def type_text(self, s):
        self.out.append(s)
        self.any_typed = True
        return True

    @property
    def text(self):
        return "".join(self.out)


def run(hyps, final):
    d = FakeDictation(hyps)
    g4.transcribe = lambda pcm, prompt: next(d.hyps)
    for _ in range(len(hyps)):
        d.step()
    g4.transcribe = lambda pcm, prompt: final
    d.end_phrase()
    return d.text


class TypingTests(unittest.TestCase):
    def tearDown(self):
        g4.transcribe = _real_transcribe

    def steps(self, d, hyps):
        it = iter(hyps)
        g4.transcribe = lambda pcm, prompt: next(it)
        for _ in hyps:
            d.step()

    def test_types_stable_words_once(self):
        hyps = ["And so much.", "And so my fellow", "And so my fellow Americans", "And so my fellow Americans, ask"]
        self.assertEqual(run(hyps, "And so my fellow Americans, ask not."),
                         "And so my fellow Americans, ask not.")

    def test_unstable_tail_is_not_typed_early(self):
        d = FakeDictation()
        self.steps(d, ["hello word", "hello world"])
        self.assertEqual(d.text, "hello")          # "word"/"world" disagree, so it waits

    def test_newest_word_waits_while_still_talking(self):
        d = FakeDictation()
        self.steps(d, ["hello world", "hello world"])
        self.assertEqual(d.text, "hello")

    def test_newest_word_typed_once_speech_has_stopped(self):
        d = FakeDictation(quiet_end=0.5)
        self.steps(d, ["hello world", "hello world"])
        self.assertEqual(d.text, "hello world")

    def test_final_realigns_after_last_typed_word(self):
        # Typed "my fellow" early; the final pass adds a leading word, which must not duplicate text
        d = FakeDictation()
        self.steps(d, ["my fellow Americans", "my fellow Americans"])
        self.assertEqual(d.text, "my fellow")
        g4.transcribe = lambda pcm, prompt: "And so my fellow Americans."
        d.end_phrase()
        self.assertEqual(d.text, "my fellow Americans.")

    def test_rewritten_words_are_not_typed_twice(self):
        d = FakeDictation()
        self.steps(d, ["my voice to text cuts", "my voice to text cuts off"])
        self.steps(d, ["my voice-to-text cuts off and", "my voice-to-text cuts off and the"])
        self.assertEqual(d.text, "my voice to text cuts off and")

    def test_punctuation_comes_from_the_newest_pass(self):
        # Whisper ends a partial phrase with "." and turns it into "," once it hears more
        d = FakeDictation()
        self.steps(d, ["I think it is full. But", "I think it is full. And"])
        self.assertEqual(d.text, "I think it is full")
        self.steps(d, ["I think it is full, but I'm not", "I think it is full, but I'm not sure"])
        self.assertEqual(d.text, "I think it is full, but I'm not")
        g4.transcribe = lambda pcm, prompt: "I think it is full, but I'm not sure."
        d.end_phrase()
        self.assertEqual(d.text, "I think it is full, but I'm not sure.")

    def test_unpunctuated_phrase_gets_a_period_before_a_new_sentence(self):
        d = FakeDictation()
        g4.transcribe = lambda pcm, prompt: "it comes out weird"
        d.end_phrase()
        d.set_audio(2.0)
        g4.transcribe = lambda pcm, prompt: "Can you fix it?"
        d.end_phrase()
        self.assertEqual(d.text, "it comes out weird. Can you fix it?")

    def test_unpunctuated_phrase_continued_in_lowercase_gets_none(self):
        d = FakeDictation()
        g4.transcribe = lambda pcm, prompt: "it comes out"
        d.end_phrase()
        d.set_audio(2.0)
        g4.transcribe = lambda pcm, prompt: "weird and I hate it."
        d.end_phrase()
        self.assertEqual(d.text, "it comes out weird and I hate it.")

    def test_pause_is_judged_on_current_audio(self):
        # Regression: a pause seen while the last phrase was transcribed used to end the next
        # phrase right away, splitting words ("Can you miss it? Make sure ...")
        d = FakeDictation(seconds=2.0)
        d.set_audio(1.0)
        for _ in range(int(1.2 * g4.RATE / g4.FRAME)):
            d.feed(QUIET)
        self.assertTrue(d.phrase_over()[0])
        g4.transcribe = lambda pcm, prompt: (d.feed(LOUD), "Done.")[1]   # speech starts meanwhile
        d.end_phrase()
        self.assertEqual(d.phrase_over(), (False, False))

    def test_speech_arriving_during_the_final_pass_is_kept(self):
        # Regression: a short word right after a phrase ("and") was thrown away untranscribed
        d = FakeDictation(seconds=1.0, quiet_end=0.0)

        def final(pcm, prompt):
            for _ in range(8):
                d.feed(LOUD)
            return "First part."
        g4.transcribe = final
        d.end_phrase()
        self.assertTrue(d.speech)
        self.assertEqual(len(d.levels), 8)
        self.assertEqual(len(d.audio), 8 * g4.FRAME * 2)

    def test_long_phrase_ends_at_a_short_breath(self):
        d = FakeDictation(seconds=g4.LONG + 1)
        for _ in range(int(0.35 * g4.RATE / g4.FRAME)):
            d.feed(QUIET)
        self.assertEqual(d.phrase_over(), (True, False))

    def test_forced_split_does_not_retype_words_after_the_cut(self):
        d = FakeDictation()
        self.steps(d, ["one two three four five", "one two three four five six"])
        self.assertEqual(d.text, "one two three four five")
        # Cut after "three": the final pass only hears the first part
        with mock.patch.object(d, "split_point", return_value=len(d.levels) // 2):
            g4.transcribe = lambda pcm, prompt: "One, two, three."
            d.end_phrase(split=True)
        self.assertEqual(d.typed_words, ["four", "five"])
        g4.transcribe = lambda pcm, prompt: "Four five six."
        d.end_phrase()
        self.assertEqual(d.text, "one two three four five six.")

    def test_split_point_prefers_a_gap(self):
        d = FakeDictation()
        levels = [500.0] * 100
        levels[70:76] = [0.0] * 6
        self.assertEqual(d.split_point(levels), 73)
        self.assertEqual(d.split_point([500.0] * 50 + [300.0] * 10 + [200.0] + [500.0] * 9), 61)

    def test_resume_index_and_covered(self):
        self.assertEqual(g4.resume_index([], ["a"]), 0)
        self.assertEqual(g4.resume_index(["my", "voice", "to", "text"], ["my", "voice-to-text", "cuts"]), 2)
        self.assertEqual(g4.resume_index(["my", "voice", "to"], ["my", "voice-to-text", "cuts"]), 2)
        self.assertEqual(g4.resume_index(["my", "voice-to-text"], ["my", "voice", "to", "text", "cuts"]), 4)
        self.assertEqual(g4.covered(["one", "two", "three", "four"], ["One,", "two."]), 2)
        self.assertEqual(g4.covered(["the", "set", "up", "is", "done"], ["The", "setup"]), 3)

    def test_norm_ignores_case_and_punctuation(self):
        self.assertEqual(g4.norm("Americans,"), g4.norm("americans"))
        self.assertEqual(g4.norm("don't"), "don't")


    def tearDown(self):
        g4.transcribe = _real_transcribe


class ConfigTests(unittest.TestCase):
    def test_defaults(self):
        cfg = g4.load_config({})
        self.assertEqual(cfg["MIC_DESC"], "")
        self.assertEqual(cfg["TYPE_CMD"], ["ydotool", "type", "--key-delay", "3", "--escape=0", "--"])
        self.assertEqual(cfg["PORT"], "8178")
        self.assertEqual((cfg["STEP"], cfg["PAUSE"], cfg["MAX_SEG"], cfg["SPEECH_RMS"]), (0.4, 1.0, 25.0, None))
        self.assertFalse(cfg["DEBUG"])
        self.assertEqual(cfg["TEST_AUDIO_CMD"], "")

    def test_module_uses_defaults_without_config(self):
        self.assertEqual(g4.SERVER, "http://127.0.0.1:8178")
        self.assertEqual((g4.STEP, g4.PAUSE, g4.MAX_SEG, g4.SPEECH_RMS), (0.4, 1.0, 25.0, None))

    def test_values_from_env(self):
        cfg = g4.load_config({"HOTSCRIBE_MIC_DESC": "Mic (mic)", "HOTSCRIBE_PORT": "9000", "HOTSCRIBE_STEP": "0.5",
                              "HOTSCRIBE_PAUSE": "0.8", "HOTSCRIBE_MAX_SEG": "20", "HOTSCRIBE_SPEECH_RMS": "300",
                              "HOTSCRIBE_DEBUG": "1"})
        self.assertEqual(cfg["MIC_DESC"], "Mic (mic)")
        self.assertEqual(cfg["PORT"], "9000")
        self.assertEqual((cfg["STEP"], cfg["PAUSE"], cfg["MAX_SEG"], cfg["SPEECH_RMS"]), (0.5, 0.8, 20.0, 300.0))
        self.assertTrue(cfg["DEBUG"])

    def test_legacy_g4_names_still_work(self):
        cfg = g4.load_config({"G4_MIC_DESC": "Mic (mic)", "G4_DEBUG": "1", "G4_TYPE_CMD": "wtype"})
        self.assertEqual(cfg["MIC_DESC"], "Mic (mic)")
        self.assertTrue(cfg["DEBUG"])
        self.assertEqual(cfg["TYPE_CMD"], ["wtype"])

    def test_new_name_wins_over_legacy_and_empty_is_unset(self):
        self.assertEqual(g4.load_config({"HOTSCRIBE_MIC_DESC": "USB", "G4_MIC_DESC": "Old"})["MIC_DESC"], "USB")
        # config.env ships with `HOTSCRIBE_MIC_DESC=` empty; that must not hide G4_MIC_DESC
        self.assertEqual(g4.load_config({"HOTSCRIBE_MIC_DESC": "", "G4_MIC_DESC": "Old"})["MIC_DESC"], "Old")
        self.assertEqual(g4.load_config({"HOTSCRIBE_STEP": ""})["STEP"], 0.4)

    def test_bad_values_fall_back_to_defaults(self):
        cfg = g4.load_config({"HOTSCRIBE_STEP": "fast", "HOTSCRIBE_PAUSE": "-1", "HOTSCRIBE_PORT": "http",
                              "HOTSCRIBE_SPEECH_RMS": "nan", "HOTSCRIBE_TYPE_CMD": "   "})
        self.assertEqual((cfg["STEP"], cfg["PAUSE"], cfg["SPEECH_RMS"]), (0.4, 1.0, None))
        self.assertEqual(cfg["PORT"], "8178")
        self.assertEqual(cfg["TYPE_CMD"][0], "ydotool")

    def test_unusable_values_no_longer_crash_or_slip_through(self):
        # An unclosed quote used to raise at import, so dictation never started
        cfg = g4.load_config({"HOTSCRIBE_TYPE_CMD": "wtype 'oops", "HOTSCRIBE_PORT": "70000",
                              "HOTSCRIBE_PAUSE": "inf"})
        self.assertEqual(cfg["TYPE_CMD"][0], "ydotool")
        self.assertEqual(cfg["PORT"], "8178")
        self.assertEqual(cfg["PAUSE"], 1.0)
        for port in ("0", "\u00b2"):            # isdigit() accepted these
            self.assertEqual(g4.load_config({"HOTSCRIBE_PORT": port})["PORT"], "8178")


SOURCES = [{"index": 1, "name": "alsa_input.usb-mic", "description": "Mic (mic)"},
           {"index": 2, "name": "alsa_input.pci-builtin", "description": "Built-in Audio Analog Stereo"}]


def fake_pactl(default="alsa_input.pci-builtin", json_info=None):
    def run(*args):
        if args == ("-f", "json", "list", "sources"):
            return json.dumps(SOURCES)
        if args == ("get-default-source",):
            return default + "\n" if default else ""
        if args == ("-f", "json", "info"):
            return json.dumps(json_info or {})
        return ""
    return run


class MicTests(unittest.TestCase):
    def test_no_description_uses_default_source(self):
        with mock.patch.object(g4, "pactl", fake_pactl()):
            self.assertEqual(g4.mic_source(""), "alsa_input.pci-builtin")

    def test_default_source_from_json_info_on_older_pactl(self):
        with mock.patch.object(g4, "pactl", fake_pactl(default="", json_info={"default_source_name": "x.mic"})):
            self.assertEqual(g4.mic_source(""), "x.mic")

    def test_no_default_source(self):
        with mock.patch.object(g4, "pactl", fake_pactl(default="")):
            self.assertIsNone(g4.mic_source(""))

    def test_description_selects_source(self):
        with mock.patch.object(g4, "pactl", fake_pactl()):
            self.assertEqual(g4.mic_source("Mic (mic)"), "alsa_input.usb-mic")
            self.assertEqual(g4.mic_source("alsa_input.usb-mic"), "alsa_input.usb-mic")   # name works too

    def test_unknown_description_is_not_found(self):
        # A wrong name must not silently fall back to another mic
        with mock.patch.object(g4, "pactl", fake_pactl()):
            self.assertIsNone(g4.mic_source("Nope"))


class MuteTests(unittest.TestCase):
    SRC = "amx_mic_049a90"

    def out(self, idx, source, node, target=None, mute=False):
        props = {"node.name": node, "application.name": node}
        if target is not None:
            props["target.object"] = target
        return {"index": idx, "source": source, "mute": mute, "properties": props}

    def run_mute(self, outputs):
        def fake_json(*args):
            if args == ("list", "sources"):
                return [{"index": 10, "name": self.SRC}, {"index": 20, "name": "alsa_input.raw"},
                        {"index": 30, "name": "alsa_output.speakers.monitor", "monitor_of_sink": "5"}]
            return outputs
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(g4, "MUTED_FILE", os.path.join(d, "muted.json")), \
                mock.patch.object(g4, "pactl_json", fake_json), \
                mock.patch.object(g4, "log"), \
                mock.patch.object(g4.subprocess, "run") as run:
            run.return_value.returncode = 0
            g4.mute_others(self.SRC)
            with open(g4.MUTED_FILE) as f:
                saved = json.load(f)
        muted = [int(c.args[0][2]) for c in run.call_args_list]
        self.assertEqual(sorted(muted), [e["index"] for e in saved])
        for e in saved:                         # remembered with its names, not just the index
            self.assertEqual(set(e), {"index", "node", "app"})
        return muted

    def run_unmute(self, saved, outputs):
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(g4, "MUTED_FILE", os.path.join(d, "muted.json")), \
                mock.patch.object(g4, "pactl_json", lambda *a: outputs), \
                mock.patch.object(g4, "log"), \
                mock.patch.object(g4.subprocess, "run") as run:
            with open(g4.MUTED_FILE, "w") as f:
                json.dump(saved, f)
            g4.unmute_others()
            self.assertFalse(os.path.exists(g4.MUTED_FILE))
        return [int(c.args[0][2]) for c in run.call_args_list]

    def test_unmutes_only_the_streams_we_muted(self):
        saved = [{"index": 1, "node": "vesktop", "app": "vesktop"}, {"index": 2, "node": "Discord", "app": "Discord"},
                 {"index": 3, "node": "gone", "app": "gone"}]
        # 2 was reused by a stream the user muted on purpose; 3 no longer exists
        outputs = [self.out(1, 10, "vesktop", mute=True), self.out(2, 10, "obs", mute=True)]
        self.assertEqual(self.run_unmute(saved, outputs), [1])

    def test_unmute_reads_old_index_only_files(self):
        self.assertEqual(self.run_unmute([1, 7], [self.out(1, 10, "vesktop", mute=True)]), [1])

    def test_keep_muting_runs_until_stopped(self):
        stop, calls = threading.Event(), []
        def fake_mute(src):
            calls.append(src)
            if len(calls) == 3:
                stop.set()
        with mock.patch.object(g4, "mute_others", fake_mute):
            t = threading.Thread(target=g4.keep_muting, args=(self.SRC, stop, 0.01))
            t.start()
            t.join(5)
        self.assertFalse(t.is_alive())
        self.assertEqual(calls, [self.SRC] * 3)

    def test_mutes_apps_on_the_mic_but_not_ours_or_others(self):
        # 3 records desktop audio (a sink monitor), not a mic: left alone
        muted = self.run_mute([self.out(1, 10, "vesktop"), self.out(2, 10, g4.OWN_NODE),
                               self.out(3, 30, "obs"), self.out(4, 10, "already", mute=True)])
        self.assertEqual(muted, [1])

    def test_mutes_a_game_on_another_mic(self):
        # A game recording the raw mic (or any mic) would hear you too, not just chat apps
        muted = self.run_mute([self.out(1, 20, "Meltdown Crew"), self.out(2, 30, "obs")])
        self.assertEqual(muted, [1])

    def test_mutes_app_that_targets_the_mic_but_fell_back_elsewhere(self):
        # Discord after the mixer restarted: wants amx_mic_*, actually on the raw mic
        muted = self.run_mute([self.out(1, 20, "vesktop", target=self.SRC),
                               self.out(2, 30, "other", target="alsa_output.speakers.monitor")])
        self.assertEqual(muted, [1])

    def test_target_by_serial_counts(self):
        self.assertEqual(self.run_mute([self.out(1, 20, "vesktop", target="10")]), [1])


class TypeCommandTests(unittest.TestCase):
    def typed(self, env, words, any_typed=False):
        d = g4.Dictation()
        d.any_typed = any_typed
        with mock.patch.dict(g4.CFG, g4.load_config(env)), mock.patch.object(g4.subprocess, "run") as run:
            run.return_value.returncode = 0
            d.type_words(words)
        return run.call_args[0][0] if run.called else None

    def test_ydotool_by_default(self):
        self.assertEqual(self.typed({}, ["hello", "world"]),
                         ["ydotool", "type", "--key-delay", "3", "--escape=0", "--", "hello world"])

    def test_override_with_wtype(self):
        self.assertEqual(self.typed({"HOTSCRIBE_TYPE_CMD": "wtype"}, ["hi"], any_typed=True), ["wtype", " hi"])

    def test_override_with_quoted_args(self):
        self.assertEqual(self.typed({"HOTSCRIBE_TYPE_CMD": "xdotool type --delay '5'"}, ["a"]),
                         ["xdotool", "type", "--delay", "5", "a"])

    def test_missing_type_command_is_logged_not_fatal(self):
        d = g4.Dictation()
        with mock.patch.dict(g4.CFG, {"TYPE_CMD": ["/nonexistent/typer"]}):
            d.type_words(["hi"])
        self.assertFalse(d.any_typed)

    def test_nothing_to_type(self):
        self.assertIsNone(self.typed({}, []))

    def test_typer_runs_in_its_own_session(self):
        # A stop signal for the streamer must not kill the typer between key-down and key-up
        d = g4.Dictation()
        with mock.patch.object(g4.subprocess, "run") as run:
            run.return_value.returncode = 0
            d.type_words(["hi"])
        self.assertTrue(run.call_args.kwargs.get("start_new_session"))


class ReleaseKeysTests(unittest.TestCase):
    def released(self, env):
        with mock.patch.dict(g4.CFG, g4.load_config(env)), mock.patch.object(g4.subprocess, "run") as run:
            run.return_value.returncode = 0
            g4.release_keys()
        return run.call_args[0][0] if run.called else None

    def test_releases_every_key_with_ydotool(self):
        cmd = self.released({})
        self.assertEqual(cmd[:4], ["ydotool", "key", "-d", "0"])
        self.assertEqual(cmd[4:], [f"{k}:0" for k in range(1, 249)])
        self.assertFalse(any(a.endswith(":1") for a in cmd))

    def test_skipped_for_other_typers(self):
        self.assertIsNone(self.released({"HOTSCRIBE_TYPE_CMD": "wtype"}))

    def test_service_only_signals_the_main_process(self):
        unit = read(os.path.join(HERE, "..", "systemd", "hotscribe.service"))
        self.assertIn("KillMode=mixed", unit)
        self.assertIn("hotscribe-stream --cleanup", unit)


def read(path):
    with open(path) as f:
        return f.read()


def run_script(name, *args, env=None):
    return subprocess.run([os.path.join(BIN, name), *args], capture_output=True, text=True,
                          env={**os.environ, **(env or {})})


class WrapperTests(unittest.TestCase):
    """bin/hotscribe (start/stop/toggle) and bin/hotscribe-server, with fake systemctl and whisper-server."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.calls = os.path.join(self.tmp, "calls")
        with open(os.path.join(self.tmp, "systemctl"), "w") as f:
            f.write('#!/bin/sh\necho "$*" >> "$CALLS"\n'
                    'case "$*" in *" show "*) echo "${FAKE_STATE:-inactive}";; esac\n')
        os.chmod(os.path.join(self.tmp, "systemctl"), 0o755)
        self.env = {"PATH": self.tmp + os.pathsep + os.environ["PATH"], "CALLS": self.calls}

    def hotscribe(self, *args, state=None):
        env = dict(self.env, **({"FAKE_STATE": state} if state else {}))
        r = run_script("hotscribe", *args, env=env)
        calls = read(self.calls).splitlines() if os.path.exists(self.calls) else []
        if os.path.exists(self.calls):
            os.remove(self.calls)
        return r.returncode, [c for c in calls if " show " not in c]

    def test_start_and_stop_unchanged(self):
        self.assertEqual(self.hotscribe("start"), (0, ["--user start --no-block hotscribe.service"]))
        self.assertEqual(self.hotscribe("stop"), (0, ["--user stop --no-block hotscribe.service"]))

    def test_toggle_starts_when_idle(self):
        for state in ("inactive", "failed"):
            self.assertEqual(self.hotscribe("toggle", state=state), (0, ["--user start --no-block hotscribe.service"]))

    def test_toggle_stops_when_running(self):
        for state in ("active", "activating"):
            self.assertEqual(self.hotscribe("toggle", state=state), (0, ["--user stop --no-block hotscribe.service"]))

    def test_toggle_ignores_press_while_finishing(self):
        self.assertEqual(self.hotscribe("toggle", state="deactivating"), (0, []))

    def test_old_g4_dictate_name_still_works(self):
        r = run_script("g4-dictate", "start", env=self.env)
        self.assertEqual(r.returncode, 0)
        self.assertEqual(read(self.calls).strip(), "--user start --no-block hotscribe.service")

    def test_usage(self):
        self.assertEqual(self.hotscribe("bogus")[0], 2)

    def server_args(self, env):
        fake = os.path.join(self.tmp, "whisper-server")
        with open(fake, "w") as f:
            f.write('#!/bin/sh\necho "GPU=${GGML_VK_VISIBLE_DEVICES-unset}" "$@"\n')
        os.chmod(fake, 0o755)
        model = os.path.join(self.tmp, "model.bin")
        open(model, "w").close()
        r = run_script("hotscribe-server", env={"HOTSCRIBE_WHISPER_SERVER": fake, "HOTSCRIBE_MODEL_FILE": model, **env})
        return r, model

    def test_server_defaults(self):
        r, model = self.server_args({})
        # hotscribe-server halves `nproc` (the CPUs this process may use). os.cpu_count() counts
        # every CPU, which differs in a container or under a CPU limit, as on the CI runner.
        nproc = int(subprocess.run(["nproc"], capture_output=True, text=True, check=True).stdout)
        threads = max(1, nproc // 2)
        self.assertEqual(r.stdout.split(), ["GPU=unset", "--host", "127.0.0.1", "--port", "8178", "-m", model,
                                            "-l", "en", "-t", str(threads), "--no-timestamps"])

    def test_server_settings(self):
        r, model = self.server_args({"HOTSCRIBE_PORT": "9000", "HOTSCRIBE_LANGUAGE": "auto",
                                     "HOTSCRIBE_THREADS": "8", "HOTSCRIBE_GPU_DEVICE": "1"})
        self.assertEqual(r.stdout.split(), ["GPU=1", "--host", "127.0.0.1", "--port", "9000", "-m", model,
                                            "-l", "auto", "-t", "8", "--no-timestamps"])

    def test_server_model_name_picks_file(self):
        data = os.path.join(self.tmp, ".local", "share")
        os.makedirs(os.path.join(data, "whisper"))
        open(os.path.join(data, "whisper", "ggml-small-q5_1.bin"), "w").close()
        fake = os.path.join(self.tmp, "ws")
        with open(fake, "w") as f:
            f.write('#!/bin/sh\necho "$@"\n')
        os.chmod(fake, 0o755)
        r = run_script("hotscribe-server", env={"HOME": self.tmp, "HOTSCRIBE_WHISPER_SERVER": fake,
                                                "HOTSCRIBE_MODEL": "small-q5_1"})
        self.assertIn(os.path.join(data, "whisper", "ggml-small-q5_1.bin"), r.stdout.split())

    def test_server_reports_missing_model(self):
        r = run_script("hotscribe-server", env={"HOTSCRIBE_WHISPER_SERVER": "/bin/true",
                                                "HOTSCRIBE_MODEL_FILE": "/nonexistent.bin"})
        self.assertEqual(r.returncode, 1)
        self.assertIn("model not found", r.stderr)

    def test_server_rejects_bad_port(self):
        r, _ = self.server_args({"HOTSCRIBE_PORT": "80; rm -rf /"})
        self.assertEqual(r.returncode, 1)
        self.assertIn("HOTSCRIBE_PORT", r.stderr)

    def test_server_rejects_values_whisper_cant_use(self):
        for env, name in (({"HOTSCRIBE_PORT": "70000"}, "HOTSCRIBE_PORT"), ({"HOTSCRIBE_PORT": "0"}, "HOTSCRIBE_PORT"),
                          ({"HOTSCRIBE_THREADS": "0"}, "HOTSCRIBE_THREADS"),
                          ({"HOTSCRIBE_MODEL": "../../x"}, "HOTSCRIBE_MODEL")):
            r, _ = self.server_args(env)
            self.assertEqual(r.returncode, 1, env)
            self.assertIn(name, r.stderr)
        r, _ = self.server_args({"HOTSCRIBE_PORT": "08080", "HOTSCRIBE_THREADS": "08"})   # not octal
        self.assertEqual(r.returncode, 0, r.stderr)


TCP_HEADER = "  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode\n"


def tcp_line(addr, port, uid, state="0A"):
    return f"   0: {addr}:{port:04X} 00000000:0000 {state} 00000000:00000000 00:00000000 00000000  {uid}        0 1\n"


class ServerOwnerTests(unittest.TestCase):
    """Audio only goes to a whisper-server run by our own user."""
    ME = os.getuid()

    def tables(self, tcp="", tcp6=""):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        paths = (os.path.join(d, "tcp"), os.path.join(d, "tcp6"))
        for path, body in zip(paths, (tcp, tcp6)):
            with open(path, "w") as f:
                f.write(TCP_HEADER + body)
        return paths

    def test_own_listener(self):
        t = self.tables(tcp_line("0100007F", 8178, self.ME) + tcp_line("0100007F", 9000, self.ME + 1))
        self.assertEqual(g4.listener_uids(8178, t), {self.ME})
        self.assertTrue(g4.check_server_owner(8178, t))

    def test_nothing_listening_yet(self):
        t = self.tables(tcp_line("0100007F", 8178, self.ME + 1, state="01"))   # an established connection
        self.assertFalse(g4.check_server_owner(8178, t))

    def test_other_users_listener_is_refused(self):
        for tcp, tcp6 in ((tcp_line("0100007F", 8178, self.ME + 1), ""),
                          (tcp_line("00000000", 8178, self.ME + 1), ""),           # 0.0.0.0 gets 127.0.0.1 too
                          ("", tcp_line("0" * 32, 8178, self.ME + 1)),             # so does ::
                          ("", tcp_line("0000000000000000FFFF00000100007F", 8178, self.ME + 1)),
                          (tcp_line("0100007F", 8178, self.ME), tcp_line("0" * 32, 8178, self.ME + 1))):
            with self.subTest(tcp=tcp, tcp6=tcp6), self.assertRaises(g4.ForeignServer):
                g4.check_server_owner(8178, self.tables(tcp, tcp6))

    def test_other_address_is_ignored(self):
        t = self.tables(tcp_line("0100007F", 8178, self.ME) + tcp_line("0A00A8C0", 8178, self.ME + 1))
        self.assertTrue(g4.check_server_owner(8178, t))

    def test_unreadable_tables_fail_closed(self):
        with self.assertRaises(g4.ForeignServer):
            g4.check_server_owner(8178, ("/nonexistent/tcp", "/nonexistent/tcp6"))

    def test_server_ready_and_transcribe_refuse_a_foreign_server(self):
        def foreign(*a, **k):
            raise g4.ForeignServer("port held by another user")
        with mock.patch.object(g4, "check_server_owner", foreign), mock.patch.object(g4, "log") as log, \
                mock.patch.object(g4.urllib.request, "urlopen") as urlopen:
            self.assertFalse(g4.server_ready(timeout=1))
            with self.assertRaises(g4.ForeignServer):
                _real_transcribe(QUIET * 10, "")
        urlopen.assert_not_called()
        self.assertIn("another user", log.call_args.args[0])

    def test_real_socket_of_our_own_is_accepted(self):
        if not os.path.exists("/proc/net/tcp"):
            self.skipTest("no /proc/net/tcp")
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeWhisper)
        self.addCleanup(server.server_close)
        self.assertTrue(g4.check_server_owner(server.server_port))


class FakeWhisper(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()

    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        body = json.dumps({"text": " Hello world."}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class EndToEndTests(unittest.TestCase):
    """The real hotscribe-stream process: test audio in, fake whisper-server, type command out."""

    def test_dictation_types_transcript_and_exits_when_audio_ends(self):
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeWhisper)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        tmp = tempfile.mkdtemp()
        typed = os.path.join(tmp, "typed")
        typer = os.path.join(tmp, "typer")
        with open(typer, "w") as f:
            f.write(f"#!{sys.executable}\nimport sys\nopen({typed!r}, 'a').write(sys.argv[-1])\n")
        os.chmod(typer, 0o755)
        # 1.5 s of a loud square wave, then end of stream
        audio = f"{sys.executable} -c \"import sys; sys.stdout.buffer.write((b'\\x00\\x10' * 20 + b'\\x00\\xf0' * 20) * 600)\""
        r = subprocess.run([sys.executable, os.path.join(BIN, "hotscribe-stream")], timeout=30,
                           capture_output=True, text=True,
                           env={**os.environ, "XDG_RUNTIME_DIR": tmp, "HOTSCRIBE_PORT": str(server.server_port),
                                "HOTSCRIBE_TYPE_CMD": typer, "HOTSCRIBE_TEST_AUDIO_CMD": audio})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(read(typed), "Hello world.")
        log = read(os.path.join(tmp, "hotscribe", "log"))
        self.assertIn("stopped", log)
        self.assertNotIn("Hello", log)          # dictated text stays out of the log unless debugging

    def stream(self, port, hold):
        """Run hotscribe-stream on endless loud audio, let go of the key after `hold` seconds.
        -> (seconds it took to exit, text typed, log)"""
        tmp = tempfile.mkdtemp()
        typed = os.path.join(tmp, "typed")
        typer = os.path.join(tmp, "typer")
        with open(typer, "w") as f:
            f.write(f"#!{sys.executable}\nimport sys\nopen({typed!r}, 'a').write(sys.argv[-1])\n")
        os.chmod(typer, 0o755)
        audio = (f"{sys.executable} -c \"import sys, time\nwhile True:\n"
                 f" sys.stdout.buffer.write((b'\\x00\\x10' * 20 + b'\\x00\\xf0' * 20) * 12)\n"
                 f" sys.stdout.buffer.flush()\n time.sleep(0.03)\"")
        p = subprocess.Popen([sys.executable, os.path.join(BIN, "hotscribe-stream")],
                             env={**os.environ, "XDG_RUNTIME_DIR": tmp, "HOTSCRIBE_PORT": str(port),
                                  "HOTSCRIBE_TYPE_CMD": typer, "HOTSCRIBE_TEST_AUDIO_CMD": audio})
        self.addCleanup(p.kill)
        log = os.path.join(tmp, "hotscribe", "log")
        end = time.time() + 20
        while "streaming" not in (read(log) if os.path.exists(log) else "") and time.time() < end:
            time.sleep(0.01)
        time.sleep(hold)
        t0 = time.time()
        p.terminate()
        self.assertEqual(p.wait(20), 0)
        return time.time() - t0, read(typed) if os.path.exists(typed) else "", read(log)

    def test_a_tap_stops_at_once_and_types_nothing(self):
        # The start of the next press must not be recorded (and typed) by the tap before it
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeWhisper)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        took, typed, log = self.stream(server.server_port, 0.05)
        self.assertEqual(typed, "")
        self.assertIn("tap (", log)
        self.assertLess(took, 0.4)

    def test_a_tap_does_not_wait_for_the_model_to_load(self):
        with socket.socket() as s:               # a port nothing listens on: the server never gets ready
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        took, typed, log = self.stream(port, 0.05)
        self.assertEqual(typed, "")
        self.assertLess(took, 0.4)

    def test_a_short_word_is_still_typed(self):
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeWhisper)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        took, typed, log = self.stream(server.server_port, 0.6)
        self.assertEqual(typed, "Hello world.")
        self.assertNotIn("tap (", log)


class ListensToTests(unittest.TestCase):
    MIC = "alsa_input.usb-Mic"

    def out(self, source, **props):
        return {"source": source, "properties": props}

    def test_streams_on_the_mic(self):
        lt = g4.listens_to
        self.assertTrue(lt(self.out(5, **{"application.name": "Firefox"}), self.MIC, 5))
        self.assertTrue(lt(self.out(9, **{"target.object": self.MIC}), self.MIC, 5))   # fell back elsewhere
        self.assertTrue(lt(self.out(9, **{"application.name": "vesktop"}), self.MIC, 5))   # chat: always

    def test_every_app_on_any_mic(self):
        # A game recording the mixer's "Mic" output (source 9, fed by the mic) hears you too
        lt = g4.listens_to
        game = self.out(9, **{"application.name": "Meltdown Crew", "application.process.binary": "wine64-preloader"})
        self.assertTrue(lt(game, self.MIC, 5, {20}))
        self.assertTrue(lt(self.out(9, **{"application.name": "Firefox"}), self.MIC, 5, {20}))

    def test_desktop_audio_and_plumbing_left_alone(self):
        lt = g4.listens_to
        self.assertFalse(lt(self.out(20, **{"application.name": "OBS"}), self.MIC, 5, {20}))   # sink monitor
        self.assertFalse(lt(self.out(9, **{"node.name": "input.loopback-1-15", "node.virtual": "true"}),
                            self.MIC, 5, {20}))
        self.assertFalse(lt(self.out(9, **{"node.name": "input.amx_mic_049a90", "node.virtual": "true"}),
                            self.MIC, 5, {20}))
        self.assertFalse(lt(self.out(9, **{"node.name": "something"}), self.MIC, 5, {20}))     # no app

    def test_desktop_sources(self):
        ds = g4.desktop_sources([
            {"index": 1, "name": "alsa_input.usb-Mic", "monitor_of_sink": "n/a"},
            {"index": 2, "name": "alsa_output.usb-Speakers.monitor", "monitor_of_sink": "3"},
            {"index": 4, "name": "amx_micbus_049a90.monitor", "monitor_of_sink": "7"},   # carries the mic
            {"index": 5, "name": "amx_mic_049a90"},
        ])
        self.assertEqual(ds, {2})

    def test_mixer_feeds_are_left_alone(self):
        lt = g4.listens_to
        self.assertFalse(lt(self.out(5, **{"node.name": "amx_fxin_c1-5"}), self.MIC, 5))
        self.assertFalse(lt(self.out(5, **{"node.name": "fx", "media.role": "DSP"}), self.MIC, 5))


class AsciiTextTests(unittest.TestCase):
    def test_ascii(self):
        a = g4.ascii_text
        self.assertEqual(a("Don\u2019t \u201cquote\u201d me \u2014 caf\u00e9\u2026 na\u00efve"),
                         "Don't \"quote\" me - cafe... naive")
        self.assertEqual(a("It's 50% done (maybe) - okay!"), "It's 50% done (maybe) - okay!")
        self.assertEqual(a("emoji \U0001f600 gone"), "emoji  gone")


class SpeechGateTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.state = os.path.join(self.dir, "noise")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_fixed(self):
        g = g4.SpeechGate(150.0, self.state)
        for _ in range(100):
            g.add(5)
        self.assertEqual(g.value, 150.0)
        g.save()
        self.assertFalse(os.path.exists(self.state))
        self.assertTrue(g4.load_config({"HOTSCRIBE_SPEECH_RMS": "auto"})["SPEECH_RMS"] is None)

    def test_quiet_mic_continuous_speech(self):
        # Talking from the first frame, quietly (speech ~75-250, gaps between words at ~12)
        g = g4.SpeechGate(None, self.state)
        self.assertEqual(g.value, 60.0)             # nothing measured yet
        for i in range(600):
            g.add(12 if i % 5 == 0 else 75 + (i * 37) % 180)
        self.assertEqual(g.value, g.LOW)            # floor ~12 -> clamped to 40, below the speech
        g.save()
        self.assertEqual(g4.SpeechGate(None, self.state).value, g.LOW)   # next press starts there

    def test_noisy_room(self):
        g = g4.SpeechGate(None, self.state)
        for i in range(600):
            g.add(100 if i % 4 else 900)            # fan noise ~100, speech ~900
        self.assertAlmostEqual(g.value, 300.0)
        g.save()
        g2 = g4.SpeechGate(None, self.state)
        self.assertAlmostEqual(g2.value, 300.0)
        for _ in range(400):
            g2.add(10)                              # fan off: follows it down
        self.assertEqual(g2.value, g2.LOW)


class CleanTextTests(unittest.TestCase):
    def test_cleanup(self):
        c = g4.clean_text
        self.assertEqual(c("Um, so i went to the the store... and uh I like it."), "So I went to the store and I like it.")
        self.assertEqual(c("So, like, I mean, it's fine"), "So, it's fine")
        self.assertEqual(c("Hmm. i think, you know, it works\u2026"), "I think, it works")
        self.assertEqual(c("I know that that is true"), "I know that that is true")
        self.assertEqual(c("I like pizza"), "I like pizza")


if __name__ == "__main__":
    unittest.main()
