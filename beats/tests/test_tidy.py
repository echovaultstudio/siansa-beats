"""The data folder kept tidy (beats/tidy.py)."""
import fcntl
import glob
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from beats import tidy  # noqa: E402
from beats.copies import Copies  # noqa: E402
from beats.store import Store  # noqa: E402
from beats.vault import Vault  # noqa: E402


class Folder(unittest.TestCase):
    def setUp(self):
        self.data = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.data, True)

    def put(self, *name, text="x", age=0):
        path = os.path.join(self.data, *name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        os.utime(path, (time.time() - age,) * 2)
        return path

    def read(self, *name):
        with open(os.path.join(self.data, *name), encoding="utf-8") as f:
            return f.read()


class StartTest(Folder):
    def test_every_name_a_file_is_made_under_is_cleared(self):
        """The names are read from the code, so a new job's can't be forgotten."""
        names = set()
        for path in glob.glob(os.path.join(os.path.dirname(tidy.__file__), "*.py")):
            with open(path, encoding="utf-8") as f:
                names |= set(re.findall(r'tidy\.temporary\([\w.]+, "([^"]+)"\)', f.read()))
        self.assertEqual(names, {"song-", "style-", "catch-up-", "ahead-", "vocals-", "listens-", "backup-"})
        for name in names:
            made = tidy.temporary(self.data, name)
            self.assertEqual(os.path.dirname(made), os.path.join(self.data, "tmp"))
        self.assertEqual(tidy.at_start(self.data), (len(names), 0))
        self.assertEqual(os.listdir(os.path.join(self.data, "tmp")), [])

    def test_what_older_versions_left_in_the_folder_itself_goes_however_new(self):
        for name in ("ahead-rhk_4pvv", "catch-up-4swu2wb9", "vocals-83vk_12y", "prints-3et6oise", "sound-abcdefgh"):
            self.put(name)
        self.assertEqual(tidy.at_start(self.data), (5, 5))
        self.assertEqual(os.listdir(self.data), ["README.txt"])

    def test_everything_else_stays(self):
        kept = ["beats.db", "beats.db-wal", "beats.db-shm", "secret.key", "song-list.txt", "vocals-of-mine", "backup-abcdefgh",
                "art/ahead-rhk_4pvv", "backups/a/b.sbk", "mix-covers/a.jpg", "db-copies/beats-2026-12-21.db", "tmp/mine.txt"]
        for name in kept:
            self.put(*name.split("/"))
        os.makedirs(os.path.join(self.data, "ahead-folder__"))  # a folder is never one of ours
        self.assertEqual(tidy.at_start(self.data), (0, 0))
        for name in kept + ["ahead-folder__"]:
            self.assertTrue(os.path.exists(os.path.join(self.data, name)), name)


class CollectedDataTest(Folder):
    """What was collected comes through a start, and what it clears, byte for byte."""

    LEFT = ("ahead-47lbdyji ahead-rhk_4pvv ahead-du7ci0or ahead-wz2ywi8f ahead-f8w59p7x ahead-xhaioykn ahead-o1jxomeq "
            "ahead-oauu3iy6 ahead-otin_lhz ahead-qhvwq331 catch-up-4swu2wb9 vocals-0bqhs4ij vocals-3i2p6ygd "
            "vocals-83vk_12y vocals-g9sjtg41 vocals-kowozzuj prints-3et6oise prints-tgdnmgpe").split()

    def all_of_it(self):
        """``{path: (its SHA-256, its time, its rights)}`` of every file in the folder."""
        found = {}
        for root, _, files in os.walk(self.data):
            for name in files:
                path = os.path.join(root, name)
                with open(path, "rb") as f:
                    digest = hashlib.sha256(f.read()).hexdigest()
                at = os.stat(path)
                found[os.path.relpath(path, self.data)] = (digest, at.st_mtime_ns, at.st_mode)
        return found

    def test_a_folder_of_a_run_cut_off_keeps_everything_but_the_song_copies(self):
        # A real database, its newest changes still in the -wal beside it, as after a container that was killed.
        store = Store(os.path.join(self.data, "beats.db"))
        self.addCleanup(store.close)
        for n in range(200):
            store.add_song({"id": f"s{n}", "title": f"T{n}", "artist": "A", "album": "B", "duration": 60.0, "suffix": "flac",
                            "tag_bpm": None, "genres": ["Techno"]}, folder="1")
        self.assertGreater(os.path.getsize(os.path.join(self.data, "beats.db-wal")), 0)
        vault = Vault(self.data)
        sealed = vault.seal("the server's password")
        Copies(store).make()
        store.db.execute("VACUUM INTO ?", (os.path.join(self.data, "beats-before-clean.db"),))
        for name in ("backups/5f/1766000000-0a1b2c3d.sbk", "backups/5f/1766000000-0a1b2c3d.json", "art/0123abcd",
                     "art/0123abcd.type", "mix-covers/0123abcd.jpg", "something of my own", "ahead-of-time.txt"):
            self.put(*name.split("/"), text=name, age=400 * 86400)
        before = self.all_of_it()
        self.assertLessEqual({"beats.db", "beats.db-wal", "beats.db-shm", "secret.key", "beats-before-clean.db"}, set(before))
        for name in self.LEFT:
            self.put(name, age=86400)
        self.put("tmp", "song-abcd1234")
        self.assertEqual(tidy.at_start(self.data)[0], len(self.LEFT) + 1)
        after = self.all_of_it()
        self.assertEqual(after.pop("README.txt")[0], hashlib.sha256(tidy.ABOUT.encode()).hexdigest())
        self.assertEqual(after, before)
        # And it still opens: every song, and the key reads what it sealed.
        copied = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, copied, True)
        for name in ("beats.db", "beats.db-wal"):
            shutil.copy(os.path.join(self.data, name), copied)
        again = Store(os.path.join(copied, "beats.db"))
        self.addCleanup(again.close)
        self.assertEqual((again.quick_check(), again.song_count()), ("ok", 200))
        self.assertEqual(Vault(self.data).open(sealed), "the server's password")

    def test_a_link_with_a_song_copys_name_is_left_alone(self):
        target = self.put("beats.db", text="the database")
        os.symlink(target, os.path.join(self.data, "ahead-rhk_4pvv"))
        self.assertEqual(tidy.at_start(self.data), (0, 0))
        self.assertEqual(self.read("beats.db"), "the database")


class WhoseFolderTest(Folder):
    def test_a_tmp_that_is_a_link_to_another_place_is_not_cleared(self):
        elsewhere = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, elsewhere, True)
        theirs = os.path.join(elsewhere, "song-abcd1234")
        with open(theirs, "w", encoding="utf-8") as f:
            f.write("not ours")
        os.symlink(elsewhere, os.path.join(self.data, "tmp"))
        self.put("ahead-rhk_4pvv")
        with self.assertLogs("beats.tidy", "WARNING"):
            self.assertEqual(tidy.at_start(self.data), (1, 1))  # the data folder's own still goes
        self.assertTrue(os.path.exists(theirs))

    def test_nothing_goes_while_another_siansa_beats_uses_the_folder_and_all_once_it_is_killed(self):
        song = self.put("tmp", "song-abcd1234")
        code = ("import sys, time; sys.path.insert(0, sys.argv[1]); from beats import tidy; "
                "tidy._clear_both = lambda folder: (0, 0); tidy.at_start(sys.argv[2]); print('up', flush=True); time.sleep(60)")
        other = subprocess.Popen([sys.executable, "-P", "-c", code, os.path.join(os.path.dirname(__file__), ".."), self.data],
                                 stdout=subprocess.PIPE)
        self.addCleanup(other.stdout.close)
        self.addCleanup(other.wait)
        self.addCleanup(other.kill)
        self.assertEqual(other.stdout.readline().strip(), b"up")
        with self.assertLogs("beats.tidy", "WARNING"):
            self.assertEqual(tidy.at_start(self.data), (0, 0))
        self.assertTrue(os.path.exists(song))
        other.kill()
        other.wait()
        self.assertEqual(tidy.at_start(self.data), (1, 1))

    def test_a_folder_that_cannot_be_listed_still_leaves_this_run_its_lock(self):
        with mock.patch.object(tidy.os, "listdir", side_effect=OSError("input/output error")), \
                self.assertLogs("beats.tidy", "WARNING"):
            self.assertEqual(tidy.at_start(self.data), (0, 0))
        other = os.open(self.data, os.O_RDONLY)  # as a second one would open it
        self.addCleanup(os.close, other)
        with self.assertRaises(BlockingIOError):
            fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def test_a_disk_that_knows_no_locks_is_left_alone(self):
        song = self.put("tmp", "song-abcd1234")
        with mock.patch.object(tidy.fcntl, "flock", side_effect=OSError("not supported")), \
                self.assertLogs("beats.tidy", "WARNING"):
            self.assertEqual(tidy.at_start(self.data), (0, 0))
        self.assertTrue(os.path.exists(song))
        self.assertEqual(self.read("README.txt"), tidy.ABOUT)


class ReadmeTest(Folder):
    def test_it_is_written_and_brought_up_to_date_but_never_over_someones_own(self):
        tidy.at_start(self.data)
        self.assertEqual(self.read("README.txt"), tidy.ABOUT)
        self.put("README.txt", text=tidy.ABOUT.split("\n", 1)[0] + "\nan older one")
        tidy.at_start(self.data)
        self.assertEqual(self.read("README.txt"), tidy.ABOUT)
        self.put("README.txt", text="my notes")
        tidy.at_start(self.data)
        self.assertEqual(self.read("README.txt"), "my notes")

    def test_a_link_in_its_place_is_never_written_through(self):
        for there in (None, tidy.ABOUT.split("\n", 1)[0] + "\nanother file that begins the same"):
            target = os.path.join(self.data, "elsewhere.txt")
            if there is not None:
                self.put("elsewhere.txt", text=there)
            link = os.path.join(self.data, "README.txt")
            os.symlink(target, link)
            tidy.at_start(self.data)
            self.assertTrue(os.path.islink(link))
            self.assertEqual(self.read("elsewhere.txt") if os.path.exists(target) else None, there)
            os.remove(link)

    def test_a_file_that_cannot_be_written_does_not_stop_the_start(self):
        with mock.patch.object(tidy, "_no_link", side_effect=PermissionError("read-only")), \
                self.assertLogs("beats.tidy", "WARNING"):
            self.assertEqual(tidy.at_start(self.data), (0, 0))


if __name__ == "__main__":
    unittest.main()
