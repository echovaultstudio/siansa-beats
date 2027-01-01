"""TVs added from their QR code (beats.devices, 0.96): the home network only, one-time keys, sealed keys."""

import base64
import copy
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from cryptography.exceptions import InvalidTag  # noqa: E402
from cryptography.hazmat.primitives import serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import ec  # noqa: E402

from beats import devices  # noqa: E402
from beats.devices import Devices  # noqa: E402


class FakeStore:
    def __init__(self):
        self.settings, self.events = {}, []

    def setting(self, key, default=None):
        return copy.deepcopy(self.settings.get(key, default))  # as the real one: each ask has its own

    def set_setting(self, key, value, counted=True):
        self.settings[key] = copy.deepcopy(value)

    def event(self, message, **_):
        self.events.append(message)


def b64(raw):
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def device_keys():
    """A device's key pair for one code, as the app makes it: its private key, and its public key as the code says it."""
    private = ec.generate_private_key(ec.SECP256R1())
    raw = private.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    return private, raw


# The check number of the bytes 0 to 64, worked out once here and in the app's BeatsPairingTest.
CHECK_OF_0_TO_64 = "883 211"


class AddressesTest(unittest.TestCase):
    def test_only_the_home_network_adds_a_tv(self):
        for address in ("192.168.1.5", "10.0.0.2", "172.20.0.1", "127.0.0.1", "::1", "::ffff:192.168.1.5", "fd00::1"):
            self.assertTrue(devices.home_network(address), address)
        for address in ("8.8.8.8", "2001:4860::1", "", "nonsense", "0.0.0.0", "224.0.0.1"):
            self.assertFalse(devices.home_network(address), address)

    def test_the_claim_code_is_16_bytes(self):
        code = b64(os.urandom(16))
        self.assertEqual(devices.claim_code(f" {code} "), code)
        for text in (b64(os.urandom(32)), "not base64!", "", None):
            self.assertIsNone(devices.claim_code(text), text)

    def test_the_public_key_is_a_p256_point(self):
        _, raw = device_keys()
        self.assertEqual(devices.public_key(b64(raw)), raw)
        for text in (b64(raw[:-1]), b64(b"\x04" + os.urandom(64)), b64(os.urandom(32)), "not base64!", "", None):
            self.assertIsNone(devices.public_key(text), text)

    def test_the_check_number_is_six_digits_both_sides_agree_on(self):
        _, raw = device_keys()
        number = devices.check_number(raw)
        self.assertRegex(number, r"^\d{3} \d{3}$")
        self.assertEqual(number, devices.check_number(raw))
        # A fixed key's number, as the app works it out (BeatsPairingTest has the same).
        self.assertEqual(devices.check_number(bytes(range(65))), CHECK_OF_0_TO_64)


class SealTest(unittest.TestCase):
    def test_only_the_devices_private_key_opens_it(self):
        private, raw = device_keys()
        sealed = devices.seal_for(raw, {"id": "ab12", "key": "the-devices-key"})
        self.assertEqual(devices.open_sealed(private, sealed), {"id": "ab12", "key": "the-devices-key"})
        # Someone who saw the public key, the code and the sealed key can't open it.
        other, _ = device_keys()
        with self.assertRaises(InvalidTag):
            devices.open_sealed(other, sealed)
        self.assertNotIn("the-devices-key", json.dumps(sealed))
        self.assertNotEqual(sealed, devices.seal_for(raw, {"id": "ab12", "key": "the-devices-key"}))  # a new key pair and nonce each time


class DevicesTest(unittest.TestCase):
    def test_a_tv_gets_its_own_key_and_only_its_hash_is_kept(self):
        store = FakeStore()
        tvs = Devices(store)
        device_id, key = tvs.add("  Siansa TV   (SHIELD) ")
        self.assertTrue(tvs.check(key))
        self.assertFalse(tvs.check("wrong") or tvs.check(""))
        self.assertNotIn(key, json.dumps(store.settings))
        listed = tvs.listed()[0]
        self.assertEqual((listed["id"], listed["name"], listed["kind"], listed["used"]), (device_id, "Siansa TV (SHIELD)", "tv", None))
        self.assertNotIn("key", tvs.listed()[0])

    def test_removing_one_tv_leaves_the_others(self):
        tvs = Devices(FakeStore())
        first, first_key = tvs.add("Living room")
        _, second_key = tvs.add("")
        self.assertEqual(tvs.listed()[1]["name"], "Siansa TV")
        self.assertTrue(tvs.remove(first))
        self.assertFalse(tvs.remove(first))
        self.assertFalse(tvs.check(first_key))
        self.assertTrue(tvs.check(second_key))

    def test_the_tv_takes_its_key_until_it_says_it_has_it(self):
        clock = [1000.0]
        tvs = Devices(FakeStore(), now=lambda: clock[0])
        device_id, key = tvs.add("TV")
        self.assertIsNone(tvs.claim("code"))
        tvs.offer("code", "sealed", device_id)
        # An answer lost on the way is asked for again (Gitar's review of #240).
        self.assertEqual(tvs.claim("code"), "sealed")
        self.assertEqual(tvs.claim("code"), "sealed")
        # Only with the key itself (0.97): someone else can't confirm in the device's place.
        self.assertFalse(tvs.confirm("code", "not-the-key"))
        self.assertEqual(tvs.claim("code"), "sealed")
        self.assertTrue(tvs.confirm("code", key))
        self.assertFalse(tvs.confirm("code", key))
        self.assertIsNone(tvs.claim("code"))
        # Confirmed, it stays after the ten minutes.
        clock[0] += devices.CLAIM_SECONDS + 1
        tvs.expire()
        self.assertTrue(tvs.check(key))

    def test_a_key_taken_but_never_confirmed_is_removed(self):
        clock = [1000.0]
        tvs = Devices(FakeStore(), now=lambda: clock[0])
        device_id, key = tvs.add("TV")
        tvs.offer("code", "sealed", device_id)
        self.assertEqual(tvs.claim("code"), "sealed")
        clock[0] += devices.CLAIM_SECONDS + 1
        tvs.expire()
        self.assertFalse(tvs.check(key))

    def test_the_same_code_added_again_leaves_no_key_behind(self):
        tvs = Devices(FakeStore())
        first, first_key = tvs.add("TV")
        tvs.offer("code", "sealed-1", first)
        second, _ = tvs.add("TV")
        tvs.offer("code", "sealed-2", second)
        self.assertFalse(tvs.check(first_key))
        self.assertEqual([d["id"] for d in tvs.listed()], [second])
        self.assertEqual(tvs.claim("code"), "sealed-2")

    def test_each_use_is_written_down_at_most_once_a_minute(self):
        clock = [1000.0]
        tvs = Devices(FakeStore(), now=lambda: clock[0])
        device_id, key = tvs.add("My phone", "app")
        self.assertEqual(tvs.find(key), device_id)
        tvs.seen(device_id, "Siansa/1.9 (Pixel 8)").join()
        clock[0] += 10
        self.assertIsNone(tvs.seen(device_id, "Someone else"))
        self.assertEqual((tvs.listed()[0]["used"], tvs.listed()[0]["by"], tvs.listed()[0]["kind"]), (1000, "Siansa/1.9 (Pixel 8)", "app"))
        clock[0] += devices.SEEN_EVERY
        tvs.seen(device_id, "Siansa/1.9 (Pixel 8)").join()
        self.assertEqual(tvs.listed()[0]["used"], 1070)

    def test_a_use_is_written_behind_the_request_however_busy_the_database_is(self):
        """1.9.1: a phone's first requests all waited while the database was being written to."""
        import threading

        store, free = FakeStore(), threading.Event()
        tvs = Devices(store)
        device_id, _ = tvs.add("My phone", "app")
        keep, counts = store.set_setting, []

        def busy(key, value, counted=True):
            counts.append(counted)
            free.wait(5)
            keep(key, value)
        store.set_setting = busy
        thread = tvs.seen(device_id, "Siansa")
        self.assertIsNone(tvs.seen(device_id, "Siansa"))  # the phone's next request doesn't wait for it either
        self.assertTrue(thread.is_alive())
        free.set()
        thread.join(5)
        self.assertIsNotNone(tvs.listed()[0]["used"])
        self.assertEqual(counts, [False])  # nothing counted has changed: the kept counts stay

    def test_a_use_held_up_never_replaces_a_later_one(self):
        clock = [1000]
        tvs = Devices(FakeStore(), now=lambda: clock[0])
        device_id, _ = tvs.add("My phone", "app")
        with mock.patch.object(tvs, "_write_seen"):  # held up
            tvs.seen(device_id, "Siansa/1.9").join(5)
        clock[0] += devices.SEEN_EVERY
        tvs.seen(device_id, "Siansa/2.0").join(5)
        tvs._write_seen(device_id, 1000, "Siansa/1.9")
        self.assertEqual((tvs.listed()[0]["used"], tvs.listed()[0]["by"]), (1000 + devices.SEEN_EVERY, "Siansa/2.0"))

    def test_a_use_that_cant_be_written_is_only_logged(self):
        store = FakeStore()
        tvs = Devices(store)
        device_id, _ = tvs.add("My phone", "app")
        with mock.patch.object(store, "set_setting", side_effect=OSError("disk full")), self.assertLogs("siansa_beats", "ERROR"):
            tvs.seen(device_id, "Siansa").join(5)

    def test_a_removed_key_never_comes_back_with_a_use_written_at_once(self):
        # Gitar's review of #241: seen() and remove() at once, from two requests, mustn't write back a stale list.
        import threading

        store = FakeStore()
        tvs = Devices(store)
        device_id, key = tvs.add("TV")
        reading = threading.Event()
        removed = threading.Event()
        real = store.setting

        def slow(name, default=None):
            value = real(name, default)
            if threading.current_thread().name == "seen":
                reading.set()
                removed.wait(0.2)  # remove() runs now, if it can
            return value

        store.setting = slow
        seen = threading.Thread(target=tvs._write_seen, args=(device_id, 1000.0, "Siansa"), name="seen")
        seen.start()
        reading.wait(1)
        remover = threading.Thread(target=lambda: (tvs.remove(device_id), removed.set()))
        remover.start()
        seen.join(2)
        remover.join(2)
        self.assertFalse(tvs.check(key))
        self.assertEqual(tvs.listed(), [])
        tvs.seen(device_id, "Siansa").join()  # a use after it's gone writes nothing back
        self.assertEqual(tvs.listed(), [])

    def test_a_tv_removed_while_waiting_has_nothing_to_take(self):
        tvs = Devices(FakeStore())
        device_id, _ = tvs.add("TV")
        tvs.offer("code", "sealed", device_id)
        tvs.remove(device_id)
        self.assertIsNone(tvs.claim("code"))
        self.assertFalse(tvs.waiting("code"))

    def test_a_key_its_tv_never_takes_is_removed(self):
        clock = [1000.0]
        tvs = Devices(FakeStore(), now=lambda: clock[0])
        device_id, key = tvs.add("TV")
        tvs.offer("code", "sealed", device_id)
        clock[0] += devices.CLAIM_SECONDS + 1
        self.assertIsNone(tvs.claim("code"))
        self.assertFalse(tvs.check(key))
        self.assertEqual(tvs.listed(), [])


if __name__ == "__main__":
    unittest.main()
