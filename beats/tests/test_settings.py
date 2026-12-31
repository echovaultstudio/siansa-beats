"""The container's settings: what .env.example offers reaches the container, and the guide lists all that's read."""

import os
import re
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
BEATS = os.path.join(HERE, "..")
sys.path.insert(0, BEATS)
from beats.app import Config  # noqa: E402

# What 0.23 and before were set up with, looked at only when coming from there: not settings, so not in the guide.
OLD = {"NAVIDROME_URL", "NAVIDROME_USER", "NAVIDROME_PASSWORD", "BEATS_PASSWORD", "BEATS_API_KEY", "AUDIOMUSE_URL",
       "AUDIOMUSE_TOKEN"}


def read(name):
    with open(os.path.join(BEATS, name), encoding="utf-8") as file:
        return file.read()


class Asked(dict):
    """An empty environment that remembers which names were asked for."""

    def __init__(self):
        super().__init__()
        self.names = set()

    def get(self, name, default=None):
        self.names.add(name)
        return default


class Settings(unittest.TestCase):
    def test_every_setting_in_the_env_example_is_used_by_a_compose_file(self):
        offered = set(re.findall(r"^([A-Z][A-Z0-9_]*)=", read(".env.example"), re.M))
        used = set(re.findall(r"\$\{([A-Z][A-Z0-9_]*)", read("docker-compose.yml") + read("docker-compose.gpu.yml")))
        self.assertIn("BEATS_OPENSUBSONIC", offered)
        self.assertEqual(offered - used, set())

    def test_the_guide_lists_every_setting_that_is_read(self):
        asked = Asked()
        Config(asked)
        listed = set(re.findall(r"^\| `([A-Z][A-Z0-9_]*)` \|", read("../docs/settings.md"), re.M))
        self.assertIn("PORT", asked.names)
        self.assertEqual(asked.names - OLD - listed, set())


if __name__ == "__main__":
    unittest.main()
