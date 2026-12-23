"""The way back in from Docker (beats/reset.py): ``docker exec siansa-beats python -m beats.reset``."""
import io
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from beats import reset  # noqa: E402
from beats.art import Art  # noqa: E402
from beats.store import Store  # noqa: E402
from beats.vault import Vault  # noqa: E402


class ResetTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.store = Store(os.path.join(self.tmp, "beats.db"))
        self.addCleanup(self.store.close)

    def test_it_takes_the_password_and_the_key_away_while_the_service_runs(self):
        self.store.set_setting("access", {"password": Vault.hash_password("correct horse"), "api_key": Vault.hash_key("k" * 32)})
        self.store.set_setting("audiomuse", {"url": "http://am"})
        out = io.StringIO()
        self.assertEqual(reset.main(env={"DATA_DIR": self.tmp}, out=out), 0)
        self.assertIn("the page's password and the app's key", out.getvalue())
        self.assertEqual(self.store.setting("access"), {})  # the running service reads it at its next request
        self.assertEqual(self.store.setting("audiomuse"), {"url": "http://am"})  # nothing else is touched
        self.assertIn("taken away from Docker", self.store.events()[0]["message"])
        # Again: nothing to take, said plainly, and no second line in Activity.
        out = io.StringIO()
        self.assertEqual(reset.main(env={"DATA_DIR": self.tmp}, out=out), 0)
        self.assertIn("open already", out.getvalue())
        self.assertEqual(len([e for e in self.store.events() if "from Docker" in e["message"]]), 1)

    def test_a_wrong_folder_is_said_and_changes_nothing(self):
        out = io.StringIO()
        self.assertEqual(reset.main(env={"DATA_DIR": os.path.join(self.tmp, "nowhere")}, out=out), 1)
        self.assertIn("No Siansa Beats database", out.getvalue())
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "nowhere")))


class PictureIndexTest(unittest.TestCase):
    """The songs by artist and album, for the Listening page's pictures: not read again with every song analysed."""

    def setUp(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        self.store = Store(os.path.join(tmp, "beats.db"))
        self.addCleanup(self.store.close)
        self.art = Art(self.store, None, tmp)
        self.reads = []
        rows = self.store._rows
        self.store._rows = lambda sql, *a: (self.reads.append(sql) if "FROM songs WHERE artist" in sql else None) or rows(sql, *a)

    def song(self, song_id, artist, album):
        self.store.add_song({"id": song_id, "title": song_id, "artist": artist, "album": album, "duration": 200, "suffix": "flac",
                             "tag_bpm": None, "genres": []})

    def test_an_analysed_song_doesnt_have_it_read_again(self):
        self.song("s1", "Björk", "Post")
        self.assertEqual(self.art.song_for("cover", artist="BJÖRK", album="post"), "s1")
        self.store.set_genres("s1", "sound", ["Electronic---House"], [0.9])
        self.store.save_sound([{"song_id": "s1", "musicnn": b"1234"}], "beats")
        self.assertEqual(self.art.song_for("artist", artist="Björk"), "s1")
        self.assertEqual(len(self.reads), 1)

    def test_it_is_read_again_once_songs_came_or_went(self):
        self.song("s1", "Björk", "Post")
        self.assertIsNone(self.art.song_for("artist", artist="Portishead"))
        self.song("s2", "Portishead", "Dummy")
        self.assertEqual(self.art.song_for("cover", artist="Portishead", album="Dummy"), "s2")
        self.store.remove("s2")
        self.assertIsNone(self.art.song_for("artist", artist="Portishead"))
        self.assertEqual(len(self.reads), 3)


if __name__ == "__main__":
    unittest.main()
