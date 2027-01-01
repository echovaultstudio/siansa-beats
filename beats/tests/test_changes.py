"""The store's counts of changes, by which kept answers (beats/kept.py) know when they're old: each goes up once its
change is written, so an answer worked out while it's being written isn't kept as if it had it (1.7.1)."""
import contextlib
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from beats.store import Store  # noqa: E402


class ChangesTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        self.store = Store(os.path.join(tmp, "beats.db"))
        self.addCleanup(self.store.close)
        self.song = self.store.add_song({"id": "a", "title": "Control", "artist": "Ecsape", "album": "One", "duration": 200,
                                         "suffix": "mp3", "tag_bpm": None, "path": None}, folder="1")

    def counted_after(self, counter, change):
        """``change`` moves ``counter``, and not before its write is done."""
        write, during = self.store._write, []

        @contextlib.contextmanager
        def watched():
            with write() as db:
                yield db
                during.append(getattr(self.store, counter))

        before = getattr(self.store, counter)
        self.store._write = watched
        try:
            change()
        finally:
            self.store._write = write
        self.assertTrue(during, "nothing was written")
        self.assertEqual(set(during), {before}, f"{counter} went up before the change was written")
        self.assertGreater(getattr(self.store, counter), before)

    def test_a_songs_styles(self):
        self.counted_after("genre_changes", lambda: self.store.set_genres(self.song, "sound", ["Trance"], [0.7]))

    def test_a_songs_loudness_and_ends(self):
        self.counted_after("measure_changes", lambda: self.store.save_measure(self.song, {"ref_lufs": -9.0}, 1))
        self.counted_after("measure_changes", lambda: self.store.save_ends(self.song, {}, 2))
        self.counted_after("measure_changes", lambda: self.store.save_keys(self.song, {}, 3, 2))
        self.assertEqual(self.store.measure(self.song)["version"], 3)

    def test_a_song_removed(self):
        self.counted_after("genre_changes", lambda: self.store.remove(self.song))

    def test_a_library_removed(self):
        self.counted_after("genre_changes", lambda: self.store.remove_folder("1"))


if __name__ == "__main__":
    unittest.main()
