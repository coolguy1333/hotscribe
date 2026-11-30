"""Tests for g4-stream's typing logic, with whisper and ydotool stubbed out."""
import importlib.machinery
import importlib.util
import os
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ["XDG_RUNTIME_DIR"] = tempfile.mkdtemp()
_loader = importlib.machinery.SourceFileLoader("g4_stream", os.path.join(HERE, "..", "bin", "g4-stream"))
g4 = importlib.util.module_from_spec(importlib.util.spec_from_loader("g4_stream", _loader))
_loader.exec_module(g4)


class FakeDictation(g4.Dictation):
    """Feeds scripted hypotheses and records what would be typed."""

    def __init__(self, hyps):
        super().__init__()
        self.hyps = iter(hyps)
        self.out = []
        self.audio = bytearray(g4.RATE * 2 * 2)   # 2 s of audio, enough for any pass
        self.speech = True

    def type_words(self, words):
        self.out += words


def run(hyps, final):
    d = FakeDictation(hyps)
    g4.transcribe = lambda pcm, prompt: next(d.hyps)
    for _ in range(len(hyps) - 1):
        d.step()
    d.audio = bytearray(g4.RATE * 2 * 2)
    d.speech = True
    g4.transcribe = lambda pcm, prompt: final
    d.end_phrase()
    return " ".join(d.out)


class TypingTests(unittest.TestCase):
    def test_types_stable_words_once(self):
        hyps = ["And so much.", "And so my fellow", "And so my fellow Americans", "And so my fellow Americans, ask"]
        self.assertEqual(run(hyps, "And so my fellow Americans, ask not."),
                         "And so my fellow Americans, ask not.")

    def test_unstable_tail_is_not_typed_early(self):
        d = FakeDictation(["hello word", "hello world"])
        g4.transcribe = lambda pcm, prompt: next(d.hyps)
        d.step()
        d.step()
        self.assertEqual(d.out, ["hello"])         # "word"/"world" disagree, so it waits

    def test_final_realigns_after_last_typed_word(self):
        # Typed "my fellow" early; the final pass adds a leading word, which must not duplicate text
        d = FakeDictation(["my fellow Americans", "my fellow Americans"])
        g4.transcribe = lambda pcm, prompt: next(d.hyps)
        d.step()
        d.step()
        self.assertEqual(d.out, ["my", "fellow"])
        g4.transcribe = lambda pcm, prompt: "And so my fellow Americans."
        d.end_phrase()
        self.assertEqual(" ".join(d.out), "my fellow Americans.")

    def test_norm_ignores_case_and_punctuation(self):
        self.assertEqual(g4.norm("Americans,"), g4.norm("americans"))
        self.assertEqual(g4.norm("don't"), "don't")


if __name__ == "__main__":
    unittest.main()
