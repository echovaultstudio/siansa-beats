"""The daily copy of the database (beats/copies.py)."""
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from beats import copies as copies_module  # noqa: E402
from beats.copies import Copies, EVERY, FOLDER  # noqa: E402
from beats.store import Store  # noqa: E402

DAY = 86400
START = 1_800_000_000.0


class Clock:
    def __init__(self, at=START):
        self.at = at

    def __call__(self):
        return self.at


class CopiesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.store = Store(os.path.join(self.tmp, "beats.db"))
        self.addCleanup(self.store.close)
        self.clock = Clock()
        self.copies = Copies(self.store, keep=2, now=self.clock)

    def _songs(self, path):
        db = sqlite3.connect(path)
        try:
            return db.execute("SELECT COUNT(*) FROM songs").fetchone()[0]
        finally:
            db.close()

    def _add_song(self, song_id):
        with self.store._write():
            self.store.db.execute("INSERT INTO songs (id) VALUES (?)", (song_id,))

    def test_the_first_copy_is_made_holds_the_songs_and_is_said_in_activity(self):
        self._add_song("a")
        self._add_song("b")
        self.assertTrue(self.copies.due())
        name, why = self.copies.tick()
        self.assertIsNone(why)
        self.assertRegex(name, r"^beats-\d{4}-\d{2}-\d{2}\.db$")
        self.assertEqual(self._songs(os.path.join(self.tmp, FOLDER, name)), 2)
        self.assertIn("A copy of the database was made", self.store.events()[0]["message"])
        self.assertEqual([n for n in os.listdir(self.copies.folder) if n.endswith(".part")], [])

    def test_no_second_copy_within_a_day_and_one_again_after(self):
        self.copies.tick()
        self.clock.at += EVERY - 60
        self.assertFalse(self.copies.due())
        self.assertIsNone(self.copies.tick())
        self.clock.at += 60
        self.assertTrue(self.copies.due())

    def test_only_the_newest_are_kept(self):
        names = []
        for _ in range(4):
            names.append(self.copies.tick()[0])
            self.clock.at += DAY
        self.assertEqual(len(set(names)), 4)
        self.assertEqual([c["name"] for c in self.copies.kept()], [names[3], names[2]])

    def test_a_copy_goes_on_while_the_service_writes(self):
        self._add_song("a")
        with self.store._write():  # a change in the middle: the copy doesn't wait for it and holds what was written
            self.store.db.execute("INSERT INTO songs (id) VALUES ('b')")
            name, why = self.copies.make()
        self.assertIsNone(why)
        self.assertEqual(self._songs(os.path.join(self.copies.folder, name)), 1)

    def test_switched_off_makes_none(self):
        off = Copies(self.store, keep=0, now=self.clock)
        self.assertFalse(off.due())
        self.assertIsNone(off.tick())
        self.assertFalse(os.path.exists(off.folder))

    def test_no_room_is_said_and_nothing_is_left_behind(self):
        usage = shutil.disk_usage(self.tmp)
        with mock.patch.object(copies_module.shutil, "disk_usage", return_value=usage._replace(free=1000)):
            name, why = self.copies.make()
        self.assertIsNone(name)
        self.assertIn("not enough room", why)
        self.assertEqual(os.listdir(self.copies.folder), [])
        self.assertEqual(self.store.events()[0]["level"], "warn")

    def test_short_of_room_with_the_full_number_kept_the_oldest_makes_way_first(self):
        names = []
        for _ in range(2):
            names.append(self.copies.tick()[0])
            self.clock.at += DAY
        real = shutil.disk_usage
        folder = self.copies.folder

        def usage(path):  # room for a copy only once one of the two kept is gone
            n = len([f for f in os.listdir(folder) if f.endswith(".db")])
            return real(path)._replace(free=10**12 if n < 2 else 1000)

        with mock.patch.object(copies_module.shutil, "disk_usage", side_effect=usage):
            name, why = self.copies.make()
        self.assertIsNone(why)
        self.assertEqual([c["name"] for c in self.copies.kept()], [name, names[1]])

    def test_short_of_room_the_last_copy_is_never_removed(self):
        first = self.copies.tick()[0]
        self.clock.at += DAY
        usage = shutil.disk_usage(self.tmp)
        with mock.patch.object(copies_module.shutil, "disk_usage", return_value=usage._replace(free=1000)):
            name, why = Copies(self.store, keep=1, now=self.clock).make()
        self.assertIsNone(name)
        self.assertEqual([c["name"] for c in self.copies.kept()], [first])

    def test_a_copy_that_fails_its_check_is_removed_and_the_ones_before_stay(self):
        first = self.copies.tick()[0]
        self.clock.at += DAY
        with mock.patch.object(Copies, "_wrong", return_value="SQLite's check of the copy said broken"):
            name, why = self.copies.make()
        self.assertIsNone(name)
        self.assertIn("broken", why)
        self.assertEqual([c["name"] for c in self.copies.kept()], [first])
        self.assertEqual(sorted(os.listdir(self.copies.folder)), [first])

    def test_a_half_made_copy_from_a_stop_in_the_middle_is_swept_and_other_files_are_left(self):
        os.makedirs(self.copies.folder)
        for n in ("beats-2020-01-01.db.part", "notes.txt"):
            with open(os.path.join(self.copies.folder, n), "w") as f:
                f.write("x")
        name, _ = self.copies.make()
        self.assertEqual(sorted(os.listdir(self.copies.folder)), sorted([name, "notes.txt"]))

    def test_an_error_never_gets_out(self):
        with mock.patch.object(copies_module.os, "makedirs", side_effect=PermissionError("read-only")):
            name, why = self.copies.make()
        self.assertIsNone(name)
        self.assertIn("read-only", why)

    def test_a_database_in_memory_is_never_copied(self):
        store = Store(":memory:")
        self.addCleanup(store.close)
        self.assertFalse(Copies(store, now=self.clock).due())


if __name__ == "__main__":
    unittest.main()
