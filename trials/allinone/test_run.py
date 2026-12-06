"""The try-out's own code, without the model: picking songs, carrying on, and the report."""

import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(__file__))

import run  # noqa: E402


def fake(path, model, work):
    if "broken" in path:
        raise RuntimeError("couldn't read it")
    return {"bpm": 128, "beats": [0.5, 0.97, 1.44, 1.91], "downbeats": [0.5],
            "segments": [{"start": 0.0, "end": 0.5, "label": "start"}, {"start": 0.5, "end": 30.0, "label": "intro"},
                         {"start": 30.0, "end": 90.0, "label": "chorus"}, {"start": 90.0, "end": 120.0, "label": "outro"},
                         {"start": 120.0, "end": 121.0, "label": "end"}]}


class TryOut(unittest.TestCase):
    def folder(self, names):
        music = tempfile.mkdtemp()
        for name in names:
            os.makedirs(os.path.dirname(os.path.join(music, name)), exist_ok=True)
            open(os.path.join(music, name), "wb").close()
        return music

    def test_only_audio_is_found_and_the_same_seed_picks_the_same_songs(self):
        music = self.folder(["a/one.flac", "a/cover.jpg", "b/two.MP3", "b/.hidden.mp3", "three.opus", "four.m4a"])
        songs = run.songs_in(music)
        self.assertEqual([os.path.basename(s) for s in songs], ["one.flac", "two.MP3", "four.m4a", "three.opus"])
        self.assertEqual(run.pick(songs, 2, 7), run.pick(songs, 2, 7))
        self.assertEqual(len(run.pick(songs, 2, 7)), 2)
        self.assertEqual(run.pick(songs, 50, 1), songs, "fewer than asked for: all of them")

    def test_a_list_names_the_songs(self):
        music = self.folder(["a/one.flac"])
        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as f:
            f.write("# mine\na/one.flac\n\n/elsewhere/two.mp3\n")
        self.addCleanup(os.remove, f.name)
        self.assertEqual(run.listed(f.name, music), [os.path.join(music, "a/one.flac"), "/elsewhere/two.mp3"])

    def test_a_run_writes_the_report_and_carries_on_where_it_stopped(self):
        music = self.folder(["one.flac", "broken.mp3", "two.flac"])
        out = tempfile.mkdtemp()
        said = []
        calls = []

        def counted(path, model, work):
            calls.append(path)
            return fake(path, model, work)

        env = {"MUSIC": music, "OUT": out, "TRACKS": "50"}
        self.assertEqual(run.run(env, counted, said.append), 0)
        with open(os.path.join(out, "results.json"), encoding="utf-8") as f:
            kept = json.load(f)
        self.assertEqual(kept["summary"]["songs"], 3)
        self.assertEqual(kept["summary"]["done"], 2)
        self.assertEqual(kept["summary"]["failed"], 1)
        page = open(os.path.join(out, "report.html"), encoding="utf-8").read()
        self.assertIn("2 of 3 songs done, 1 failed", page)
        self.assertIn("chorus", page)
        self.assertIn("Failed: RuntimeError", page)
        self.assertIn("first downbeat at 0.50 s", page)
        # Again: the two done aren't done again, the failed one is tried once more.
        calls.clear()
        self.assertEqual(run.run(env, counted, said.append), 0)
        self.assertEqual([os.path.basename(c) for c in calls], ["broken.mp3"])

    def test_only_songs_of_a_genre_and_only_as_many_as_asked_for(self):
        tags = {"a": "Deep House", "b": "Metalcore", "c": "drum and bass / jungle", "d": "", "e": "Techno", "f": "Trance"}
        words = run.genre_words("electronic")
        picked, looked = run.pick_by_genre(sorted(tags), words, 2, 3, genre=lambda p: tags[p].lower())
        self.assertEqual(len(picked), 2)
        self.assertTrue(all(tags[p] not in ("Metalcore", "") for p in picked))
        self.assertLessEqual(looked, len(tags), "stops once it has enough")
        everything, looked = run.pick_by_genre(sorted(tags), words, 50, 3, genre=lambda p: tags[p].lower())
        self.assertEqual(everything, ["a", "c", "e", "f"])
        self.assertEqual(looked, 6)
        self.assertEqual(run.genre_words("House, techno"), ("house", "techno"))
        self.assertEqual(run.genre_words(""), ())
        only, _ = run.pick_by_genre(sorted(tags), run.genre_words("metal"), 50, 1, genre=lambda p: tags[p].lower())
        self.assertEqual(only, ["b"])

    def test_nothing_to_do_says_so(self):
        said = []
        self.assertEqual(run.run({"MUSIC": tempfile.mkdtemp(), "OUT": tempfile.mkdtemp()}, fake, said.append), 1)
        self.assertIn("No songs found", said[0])

    def test_a_parts_width_is_its_share_of_the_song(self):
        bar = run.timeline(fake("x", "m", "w") | {"seconds": 121.0})
        self.assertIn("width:49.587%", bar)  # the chorus: 60 of 121 s
        self.assertIn('title="chorus 0:30–1:30"', bar)
        self.assertNotIn(">start<", bar)

    def test_the_summary_says_time_against_the_songs_length(self):
        rows = [{"path": "a", "seconds": 120.0, "took": 60.0, "memory_mb": 2000},
                {"path": "b", "seconds": 240.0, "took": 240.0, "memory_mb": 3100},
                {"path": "c", "error": "x", "took": 1.0, "memory_mb": 3100}]
        s = run.summary(rows)
        self.assertEqual((s["done"], s["failed"], s["memory_mb"]), (2, 1, 3100))
        self.assertEqual(s["median_rate"], 0.75)
        self.assertEqual(run.clock(75.4), "1:15")
        self.assertEqual(run.setting({"TRACKS": "many"}, "TRACKS", 50), 50.0)


if __name__ == "__main__":
    unittest.main()
