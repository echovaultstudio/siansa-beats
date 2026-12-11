"""TVs added from their QR code (beats.devices, 0.96): the home network only, one-time keys, sealed keys."""

import base64
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from cryptography.exceptions import InvalidTag  # noqa: E402
from cryptography.hazmat.primitives.ciphers.aead import AESGCM  # noqa: E402

from beats import devices  # noqa: E402
from beats.devices import Devices  # noqa: E402


class FakeStore:
    def __init__(self):
        self.settings, self.events = {}, []

    def setting(self, key, default=None):
        return self.settings.get(key, default)

    def set_setting(self, key, value):
        self.settings[key] = value

    def event(self, message, **_):
        self.events.append(message)


def b64(raw):
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def unseal(text, key):
    raw = base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    return json.loads(AESGCM(key).decrypt(raw[:12], raw[12:], None))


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

    def test_the_one_time_key_is_32_bytes(self):
        key = os.urandom(32)
        self.assertEqual(devices.one_time_key(b64(key)), key)
        for text in (b64(os.urandom(16)), "not base64!", "", None):
            self.assertIsNone(devices.one_time_key(text), text)


class SealTest(unittest.TestCase):
    def test_only_the_tvs_key_opens_it(self):
        key = os.urandom(32)
        sealed = devices.seal({"id": "ab12", "key": "k"}, key)
        self.assertEqual(unseal(sealed, key), {"id": "ab12", "key": "k"})
        with self.assertRaises(InvalidTag):
            unseal(sealed, os.urandom(32))
        self.assertNotEqual(sealed, devices.seal({"id": "ab12", "key": "k"}, key))  # a new nonce each time


class DevicesTest(unittest.TestCase):
    def test_a_tv_gets_its_own_key_and_only_its_hash_is_kept(self):
        store = FakeStore()
        tvs = Devices(store)
        device_id, key = tvs.add("  Siansa TV   (SHIELD) ")
        self.assertTrue(tvs.check(key))
        self.assertFalse(tvs.check("wrong") or tvs.check(""))
        self.assertNotIn(key, json.dumps(store.settings))
        self.assertEqual(tvs.listed(), [{"id": device_id, "name": "Siansa TV (SHIELD)", "added": tvs.listed()[0]["added"]}])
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

    def test_the_tv_takes_its_key_once(self):
        tvs = Devices(FakeStore())
        device_id, key = tvs.add("TV")
        self.assertIsNone(tvs.claim("code"))
        tvs.offer("code", "sealed", device_id)
        self.assertEqual(tvs.claim("code"), "sealed")
        self.assertIsNone(tvs.claim("code"))
        self.assertTrue(tvs.check(key))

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
