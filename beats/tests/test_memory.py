"""Memory (0.34): the models go when there's nothing to analyse, and ONNX Runtime keeps no arena."""

import os
import sys
import time
import types
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from beats import memory  # noqa: E402
from beats.worker import Worker  # noqa: E402


class Model:
    def __init__(self, loaded=True):
        self.loaded = loaded
        self.unloads = 0

    def unload(self):
        if not self.loaded:
            return False
        self.loaded = False
        self.unloads += 1
        return True


class Events:
    def __init__(self):
        self.said = []

    def event(self, text, kind="info"):
        self.said.append(text)


def worker(last_work, busy=False, **models):
    stub = types.SimpleNamespace(
        last_work=last_work, store=Events(), tracker=models.get("tracker", Model()), style=models.get("style", Model()),
        hearer=models.get("hearer", Model()))
    stub.busy = lambda: busy
    return stub


class LetGoTest(unittest.TestCase):
    def test_models_go_after_ten_minutes_without_a_song(self):
        w = worker(time.time() - memory.MODELS_IDLE - 1)
        self.assertTrue(Worker.let_models_go_if_idle(w))
        self.assertEqual([1, 1, 1], [w.tracker.unloads, w.style.unloads, w.hearer.unloads])
        self.assertIn("Beat This!", w.store.said[0])
        self.assertIn("10 minutes", w.store.said[0])

    def test_they_stay_while_songs_keep_coming(self):
        w = worker(time.time() - 30)
        self.assertFalse(Worker.let_models_go_if_idle(w))
        self.assertEqual(0, w.tracker.unloads)

    def test_they_stay_while_a_song_is_worked_on_however_long(self):
        w = worker(time.time() - 3600, busy=True)
        self.assertFalse(Worker.let_models_go_if_idle(w))
        self.assertEqual(0, w.hearer.unloads)

    def test_nothing_is_said_when_nothing_was_loaded(self):
        w = worker(0, tracker=Model(False), style=Model(False), hearer=None)
        self.assertFalse(Worker.let_models_go_if_idle(w))
        self.assertEqual([], w.store.said)

    def test_a_model_without_unload_is_left_alone(self):
        w = worker(0, tracker=object(), style=None)
        self.assertTrue(Worker.let_models_go_if_idle(w))
        self.assertIn("the models that hear a song", w.store.said[0])
        self.assertNotIn("Beat This!", w.store.said[0])


class HandingBackTest(unittest.TestCase):
    def test_trim_never_fails_and_says_what_is_held(self):
        held = memory.trim()
        self.assertTrue(held is None or held > 0)

    def test_memory_in_words(self):
        self.assertEqual("640 MB", memory.said(640))
        self.assertEqual("7.6 GB", memory.said(7823))
        self.assertEqual("an unknown amount", memory.said(None))

    def test_onnx_runtime_keeps_no_arena(self):
        class Options:
            enable_cpu_mem_arena = True
            enable_mem_pattern = True
            intra_op_num_threads = 0
            inter_op_num_threads = 0

        runtime = types.SimpleNamespace(SessionOptions=Options)
        options = memory.session_options(runtime, threads=3, inter_threads=1)
        self.assertFalse(options.enable_cpu_mem_arena)
        self.assertFalse(options.enable_mem_pattern)
        self.assertEqual((3, 1), (options.intra_op_num_threads, options.inter_op_num_threads))

    def test_the_models_that_hear_let_go_and_keep_their_feelings(self):
        from beats.hear import Hearer

        hearer = Hearer("/nowhere", None, 1)
        self.assertFalse(hearer.unload())
        hearer._sessions, hearer._feelings = ("a", "b", "c"), {"happy": 1}
        self.assertTrue(hearer.unload())
        self.assertFalse(hearer.loaded)
        self.assertEqual({"happy": 1}, hearer._feelings)


class Limits(unittest.TestCase):
    """0.80.1 (users' Siansa Beats stopped for want of memory): the container's limit is read, and close to it the
    next song waits."""

    def limit(self, text):
        import tempfile

        with tempfile.NamedTemporaryFile("w", suffix=".max", delete=False) as f:
            f.write(text)
        self.addCleanup(os.remove, f.name)
        return memory.limit_mb(paths=("/nowhere/memory.max", f.name))

    def test_the_containers_limit_is_read(self):
        self.assertEqual(self.limit(str(3 * 1024 * 1024 * 1024) + "\n"), 3072)
        self.assertIsNone(self.limit("max\n"))
        self.assertIsNone(self.limit("9223372036854771712\n"))  # cgroup v1's "no limit"
        self.assertIsNone(memory.limit_mb(paths=("/nowhere/memory.max",)))

    def test_tight_from_three_quarters_of_the_limit(self):
        self.assertTrue(memory.tight(held=2688, limit=3072))
        self.assertFalse(memory.tight(held=1500, limit=3072))
        self.assertFalse(memory.tight(held=2688, limit=4096))
        self.assertFalse(memory.tight(held=9000, limit=0), "no limit, never tight")
        self.assertFalse(memory.tight(held=0, limit=3072), "memory not known, never tight")


class LongSongs(unittest.TestCase):
    """0.80.1: a two-hour mix in one file stopped a user's Siansa Beats on every start."""

    def test_a_two_hour_mix_is_left_out_and_a_long_song_is_not(self):
        from beats import worker

        with self.assertRaises(RuntimeError) as raised:
            worker.too_long(7293, most=3600)
        self.assertIn("too long to analyse (122 min", str(raised.exception))
        worker.too_long(1500, most=3600)  # 25 minutes: analysed
        worker.too_long(None, most=3600)  # length not known yet: decided once it's decoded
        worker.too_long(7293, most=0)  # no limit asked for

    def test_the_limit_comes_from_the_environment(self):
        from beats import worker

        self.assertIsNone(worker.most_seconds({}), "no limit unless the user sets one")
        self.assertEqual(worker.most_seconds({"BEATS_MAX_MINUTES": "90"}), 5400)
        self.assertIsNone(worker.most_seconds({"BEATS_MAX_MINUTES": "0"}))
        self.assertIsNone(worker.most_seconds({"BEATS_MAX_MINUTES": "many"}))
        worker.too_long(7293, most=worker.most_seconds({}) or 0)  # a two-hour mix is analysed by default


class StoppedOnASong(unittest.TestCase):
    """0.80.1: a song the service stopped on goes back in the queue once; stopped on twice, it's failed, so the
    service isn't stopped by it again on every start."""

    def test_the_second_stop_fails_the_song_and_the_queue_carries_on(self):
        import tempfile

        from beats import store as store_module

        folder = tempfile.mkdtemp()
        path = os.path.join(folder, "beats.db")

        def opened():
            return store_module.Store(path)

        first = opened()
        with first._write():
            first.db.execute("INSERT INTO jobs (song_id, state, queued_at) VALUES ('mix', 'queued', 1), ('song', 'queued', 2)")
        self.assertEqual(first.claim_next(), "mix")  # the service is stopped while it has the mix
        first.db.close()

        second = opened()
        self.assertEqual(second.stopped_on, [])
        self.assertEqual(second.claim_next(), "mix", "once more: a restart may just have caught it")
        second.db.close()

        third = opened()
        self.assertEqual(third.stopped_on, ["mix"])
        row = third.db.execute("SELECT state, error FROM jobs WHERE song_id='mix'").fetchone()
        self.assertEqual(row["state"], "failed")
        self.assertIn("stopped twice", row["error"])
        self.assertEqual(third.claim_next(), "song")
        third.db.close()


if __name__ == "__main__":
    unittest.main()
