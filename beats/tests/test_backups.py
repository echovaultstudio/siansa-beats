"""The apps' backups kept here (beats.backups, 0.102): only locked ones, the last seven of each device, each
listener's own."""

import os
import sys
import tempfile
import unittest
import urllib.error
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

from beats import backups  # noqa: E402
from beats.backups import BackupError, Backups  # noqa: E402
from test_service import Service  # noqa: E402


def locked(body=b"x" * 64):
    """A backup in the locked form: the magic, a salt, the rounds, a nonce, then what's locked (not real here)."""
    return backups.MAGIC + b"s" * 16 + (600_000).to_bytes(4, "big") + b"n" * 12 + body


class BackupsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.at = 1_797_000_000
        self.kept = Backups(os.path.join(self.tmp.name, "backups"), now=lambda: self.at)

    def tearDown(self):
        self.tmp.cleanup()

    def file(self, data):
        handle, path = tempfile.mkstemp(dir=self.tmp.name)
        with os.fdopen(handle, "wb") as f:
            f.write(data)
        return path

    def add(self, user="max", device="phone-1", kind="phone", data=None, name="Max's phone"):
        self.at += 60
        return self.kept.add(user, device, kind, name, "1.11.0", self.file(locked() if data is None else data))

    def test_a_locked_backup_is_kept_and_handed_back_as_it_came(self):
        data = locked(b"secret" * 100)
        entry = self.add(data=data)
        self.assertEqual({k: entry[k] for k in ("device", "kind", "name", "app", "size")},
                         {"device": "phone-1", "kind": "phone", "name": "Max's phone", "app": "1.11.0", "size": len(data)})
        self.assertNotIn("user", entry)
        self.assertEqual(self.kept.list("max"), [entry])
        with open(self.kept.path("max", entry["id"]), "rb") as f:
            self.assertEqual(f.read(), data)

    def test_what_isnt_locked_is_never_kept(self):
        # The owner, 14 Dec 2026: "the backup would be protected by a password". A backup as the app saves it to a
        # file has the music server's address in it, and with keys in it their passwords.
        for data in (b'{"app":"siansa","prefs":{}}' + b" " * 100, b"SIANSA-BACKUP\x02" + b"x" * 100, backups.MAGIC, b""):
            path = self.file(data)
            with self.assertRaises(BackupError):
                self.kept.add("max", "phone-1", "phone", "", "", path)
        self.assertEqual(self.kept.list("max"), [])
        self.assertFalse(os.path.isdir(os.path.join(self.tmp.name, "backups")) and os.listdir(os.path.join(self.tmp.name, "backups")))

    def test_too_big_a_backup_is_refused_by_its_size(self):
        with self.assertRaises(BackupError) as said:
            Backups.check(backups.MAGIC, backups.MOST + 1)
        self.assertIn("too big", str(said.exception))
        Backups.check(backups.MAGIC, backups.MOST)

    def test_the_last_seven_of_each_device_are_kept(self):
        ids = [self.add()["id"] for _ in range(backups.KEEP + 3)]
        tv = self.add(device="tv-1", kind="tv", name="Living room")
        self.assertEqual([e["id"] for e in self.kept.list("max") if e["device"] == "phone-1"], ids[::-1][:backups.KEEP])
        # Another device's aren't counted with them, and none of the oldest's files is left.
        self.assertIn(tv["id"], [e["id"] for e in self.kept.list("max")])
        self.assertIsNone(self.kept.path("max", ids[0]))
        folder = self.kept._of("max")
        self.assertEqual(len(os.listdir(folder)), 2 * (backups.KEEP + 1))

    def test_each_listener_has_their_own(self):
        mine, theirs = self.add(user="max"), self.add(user="kids")
        self.assertEqual([e["id"] for e in self.kept.list("max")], [mine["id"]])
        self.assertIsNone(self.kept.path("max", theirs["id"]))
        self.assertFalse(self.kept.remove("max", theirs["id"]))
        self.assertEqual([(e["user"], e["id"]) for e in self.kept.everyone()], [("kids", theirs["id"]), ("max", mine["id"])])

    def test_a_name_never_becomes_a_path(self):
        entry = self.add(user="../../etc")
        folder = os.path.dirname(self.kept.path("../../etc", entry["id"]))
        self.assertEqual(os.path.dirname(folder), os.path.join(self.tmp.name, "backups"))
        for device in ("", "../x", "a/b", "a b", "x" * 65):
            with self.assertRaises(BackupError):
                self.kept.add("max", device, "phone", "", "", self.file(locked()))
        with self.assertRaises(BackupError):
            self.kept.add("max", "phone-1", "fridge", "", "", self.file(locked()))
        for backup_id in ("", "..", "../../x", "1797000000-zzzzzzzz", entry["id"] + "/.."):
            self.assertIsNone(self.kept.path("max", backup_id))
            self.assertFalse(self.kept.remove("max", backup_id))

    def test_a_listener_has_backups_of_so_many_devices_and_no_more(self):
        for n in range(backups.DEVICES):
            self.add(device=f"phone-{n}")
        with self.assertRaises(BackupError) as said:
            self.add(device="one-more")
        self.assertIn("remove one", str(said.exception))
        self.add(device="phone-0")  # a device that has some keeps backing up
        self.add(user="kids", device="one-more")  # and another listener isn't counted with them

    def test_a_key_cant_fill_the_disk_with_made_up_listeners(self):
        """Gitar's review of #270: a key names whose a backup is, so a new name for each would have its own room. So
        many listeners keep backups here and no more; those that have some go on."""
        for n in range(backups.LISTENERS):
            self.add(user=f"listener-{n}")
        with self.assertRaises(BackupError) as said:
            self.add(user="made-up")
        self.assertIn("remove some", str(said.exception))
        self.assertEqual([], self.kept.list("made-up"))
        self.add(user="listener-0")  # a listener who has some keeps backing up
        self.add(user="listener-1", device="tablet")  # from another device too

    def test_everyone_together_keep_so_many_bytes(self):
        """Gitar's review of #270: the bytes kept, everyone's, have a limit; a device at it backs up in place of its
        oldest."""
        size = len(locked())
        original = backups.TOTAL
        backups.TOTAL = size * (backups.KEEP + 1)
        try:
            for _ in range(backups.KEEP):
                self.add()
            self.add(user="kids")  # full now
            with self.assertRaises(BackupError) as said:
                self.add(user="kids", device="tv-1", kind="tv")
            self.assertIn("full", str(said.exception))
            self.add()  # max's phone lets its oldest go, so it fits
            self.assertEqual(backups.KEEP, len(self.kept.list("max")))
        finally:
            backups.TOTAL = original

    def test_the_one_just_kept_stays_whatever_the_clock_says(self):
        # Gitar's review of #261: on a server whose clock is behind (a NAS that starts in 1970) the new backup
        # sorted as the oldest and was let go at once, while the app was told it was kept.
        ids = [self.add()["id"] for _ in range(backups.KEEP)]
        self.at = 1_000
        new = self.add()
        listed = [e["id"] for e in self.kept.list("max")]
        self.assertIn(new["id"], listed)
        self.assertEqual(len(listed), backups.KEEP)
        self.assertNotIn(ids[0], listed)  # the oldest of the others went instead
        with open(self.kept.path("max", new["id"]), "rb") as f:
            self.assertTrue(f.read().startswith(backups.MAGIC))

    def test_a_backup_that_cant_be_listed_isnt_left_behind(self):
        real = backups.json.dump

        def full(*_, **__):
            raise OSError("No space left on device")
        backups.json.dump = full
        try:
            with self.assertRaises(OSError):
                self.add()
        finally:
            backups.json.dump = real
        folder = self.kept._of("max")
        self.assertEqual([n for n in os.listdir(folder) if n.endswith(".sbk")], [])
        self.assertEqual(self.kept.list("max"), [])

    def test_one_is_let_go(self):
        first, second = self.add(), self.add()
        self.assertTrue(self.kept.remove("max", first["id"]))
        self.assertEqual([e["id"] for e in self.kept.list("max")], [second["id"]])
        self.assertFalse(self.kept.remove("max", first["id"]))


class BackupsServiceTest(Service):
    """Through the app's API, with a password set: nothing of it is open."""

    def send(self, data, query="user=max&device=phone-1&kind=phone&name=Max%27s+phone&app=1.11.0", password=None):
        request = urllib.request.Request(self.base + "/api/v1/backups?" + query, method="POST", data=data)
        request.add_header("Content-Type", "application/octet-stream")
        import base64
        password = self.password if password is None else password
        if password:
            request.add_header("Authorization", "Basic " + base64.b64encode(f"siansa:{password}".encode()).decode())
        import json
        with urllib.request.urlopen(request, timeout=10) as r:
            return json.loads(r.read())

    def test_a_backup_goes_up_is_listed_comes_back_and_is_removed(self):
        self.start(password="correct horse")
        self.assertTrue(self.call("/api/v1/capabilities")["features"]["backups"]["available"])
        data = locked(os.urandom(200_000))
        kept = self.send(data)["backup"]
        listed = self.call("/api/v1/backups?user=max")
        self.assertEqual(listed["backups"], [kept])
        self.assertEqual((listed["keep"], listed["most"]), (backups.KEEP, backups.MOST))
        answer, body = self.call("/api/v1/backups/file?user=max&id=" + kept["id"], raw=True)
        self.assertEqual(body, data)
        self.assertEqual(answer.headers["Content-Type"], "application/octet-stream")
        self.assertEqual(answer.headers["Cache-Control"], "no-store")
        # The page's list names whose each is.
        self.assertEqual([(e["user"], e["id"]) for e in self.call("/api/backups")["backups"]], [("max", kept["id"])])
        self.assertEqual(self.call("/api/v1/backups?user=max&id=" + kept["id"], method="DELETE")["backups"], [])
        with self.assertRaises(urllib.error.HTTPError) as gone:
            self.call("/api/v1/backups/file?user=max&id=" + kept["id"], raw=True)
        self.assertEqual(gone.exception.code, 404)

    def test_the_whole_list_and_its_remove_are_the_pages_not_a_keys(self):
        # A device's key reaches the backups of the listener it names (as the rest of the app's API does), never
        # every listener's at once, and the page's Remove takes the name as the list said it.
        self.start(password="correct horse", api_key="k" * 40)
        key = {"Authorization": "Bearer " + "k" * 40}
        nobody = self.app.backups.add("", "phone-9", "phone", "No name yet", "1.11.0", self._file(locked()))
        mine = self.send(locked())["backup"]
        for path, method in (("/api/backups", "GET"), (f"/api/backups/{mine['id']}?user=max", "DELETE")):
            with self.assertRaises(urllib.error.HTTPError) as refused:
                self.call(path, method=method, password="", headers=key)
            self.assertEqual(refused.exception.code, 403, path)
        self.assertEqual([e["id"] for e in self.call("/api/v1/backups?user=max", password="", headers=key)["backups"]], [mine["id"]])
        # Kept under no name: the page removes it under no name, though "nobody" now reads as the first listener.
        self.assertEqual(self.call(f"/api/backups/{nobody['id']}?user=", method="DELETE"), {"removed": nobody["id"]})
        self.assertEqual(self.call(f"/api/backups/{mine['id']}?user=max", method="DELETE"), {"removed": mine["id"]})
        self.assertEqual(self.call("/api/backups")["backups"], [])

    def _file(self, data):
        import tempfile
        handle, path = tempfile.mkstemp(dir=self.tmp)
        with os.fdopen(handle, "wb") as f:
            f.write(data)
        return path

    def test_only_a_locked_backup_and_only_with_the_password(self):
        self.start(password="correct horse")
        for data, code in ((b'{"app":"siansa"}' + b" " * 200, 400), (b"", 400)):
            with self.assertRaises(urllib.error.HTTPError) as refused:
                self.send(data)
            self.assertEqual(refused.exception.code, code)
        with self.assertRaises(urllib.error.HTTPError) as refused:
            self.send(locked(), query="user=max&device=..%2Fx&kind=phone")
        self.assertEqual(refused.exception.code, 400)
        self.assertEqual(self.call("/api/v1/backups?user=max")["backups"], [])
        taken = os.path.join(self.tmp, "data", "tmp")  # nothing half-taken is left: none of them was written at all
        self.assertEqual(os.listdir(taken) if os.path.isdir(taken) else [], [])
        for path, method in (("/api/v1/backups?user=max", "GET"), ("/api/v1/backups/file?user=max&id=1797000000-00000000", "GET"),
                             ("/api/v1/backups?user=max&id=1797000000-00000000", "DELETE")):
            with self.assertRaises(urllib.error.HTTPError) as closed:
                self.call(path, method=method, password="wrong")
            self.assertEqual(closed.exception.code, 401, path)
        with self.assertRaises(urllib.error.HTTPError) as closed:
            self.send(locked(), password="wrong")
        self.assertEqual(closed.exception.code, 401)


if __name__ == "__main__":
    unittest.main()
