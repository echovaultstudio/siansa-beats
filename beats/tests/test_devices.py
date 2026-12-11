"""TVs added from their QR code (beats.devices, 0.96): the home network only, one-time keys, sealed keys."""

import base64
import json
import os
import sys
import unittest
import urllib.error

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

    def test_a_tv_is_a_private_ipv4_address_and_a_port(self):
        self.assertEqual(devices.tv_address(" 192.168.1.20:8123 "), "192.168.1.20:8123")
        for text in ("192.168.1.20", "8.8.8.8:80", "127.0.0.1:80", "192.168.1.20:0", "192.168.1.20:70000",
                     "example.com:80", "169.254.1.1:80", "[fd00::1]:80", None):
            self.assertIsNone(devices.tv_address(text), text)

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

    def test_the_key_goes_to_the_tv_sealed(self):
        sent, one_time = [], os.urandom(32)

        class Answer:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

        def opener(request, timeout):
            sent.append((request.full_url, request.data, timeout))
            return Answer()

        Devices(FakeStore()).send("192.168.1.20:8123", one_time, "ab12", "the-key", "TV", opener=opener)
        url, data, _ = sent[0]
        self.assertEqual(url, "http://192.168.1.20:8123/beats")
        self.assertNotIn(b"the-key", data)
        self.assertEqual(unseal(data.decode(), one_time), {"id": "ab12", "key": "the-key", "name": "TV"})

    def test_a_tv_that_turns_it_down_says_so(self):
        def refused(request, timeout):
            raise urllib.error.HTTPError(request.full_url, 403, "Forbidden", {}, None)

        def gone(request, timeout):
            raise urllib.error.URLError("timed out")

        for opener, said in ((refused, "still on screen"), (gone, "couldn't be reached")):
            with self.assertRaises(OSError) as caught:
                Devices(FakeStore()).send("192.168.1.20:8123", os.urandom(32), "ab12", "k", "TV", opener=opener)
            self.assertIn(said, str(caught.exception))


if __name__ == "__main__":
    unittest.main()
