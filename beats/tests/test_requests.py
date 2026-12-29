"""The request log (0.95): what each request says at each level, pictures counted, slowness folded."""

import logging
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from beats import log  # noqa: E402
from beats import requests as R  # noqa: E402


class Clock:
    def __init__(self, at=1000.0):
        self.at = at

    def __call__(self):
        return self.at


class RequestLogTest(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.log = R.Requests(now=self.clock, started=self.clock.at - R.QUIET_START - 1)

    def said(self, *calls):
        with self.assertLogs(log.logger, logging.DEBUG) as got:
            log.get("requests").debug("start")  # assertLogs needs one line at least
            for c in calls:
                c()
        return [(r.levelname, r.getMessage()) for r in got.records[1:]]

    def test_an_apps_request_is_one_info_line_with_who_what_and_how_long(self):
        lines = self.said(lambda: self.log.seen("GET", "/api/v1/mixes?user=max&tz=Europe/Helsinki", 200, 0.42, 12_300,
                                                "192.168.1.20", "Siansa/1.4.2 (Pixel 8; Android 15)", "a1b2c3"))
        self.assertEqual([("INFO", "max · Siansa/1.4.2 (Pixel 8; Android 15) · GET /api/v1/mixes?user=max&tz=Europe/Helsinki"
                                   " → 200 · 12 kB · 0.4 s · id a1b2c3")], lines)

    def test_secrets_never_reach_the_line(self):
        lines = self.said(lambda: self.log.seen("GET", "/rest/getAlbum?u=kids&p=hunter2&t=abc&s=def", 200, 0.05))
        self.assertNotIn("hunter2", lines[0][1])
        self.assertTrue(lines[0][1].startswith("kids · GET /rest/getAlbum?u=kids&p=***"))

    def test_the_pages_questions_and_pictures_are_debug_and_pictures_are_counted_each_minute(self):
        lines = self.said(lambda: self.log.seen("GET", "/api/status", 200, 0.2),
                          lambda: self.log.seen("GET", "/api/listens/now", 200, 0.001),
                          lambda: self.log.seen("GET", "/api/art/mix1", 200, 0.05, 40_000, content_type="image/jpeg"),
                          lambda: self.log.seen("GET", "/rest/getCoverArt?id=x", 200, 0.3, 60_000))
        self.assertEqual(["DEBUG"] * 4, [level for level, _ in lines])
        self.clock.at += 61
        lines = self.said(self.log.tick)
        self.assertEqual([("INFO", "Pictures: 2 sent in the last minute (100 kB, the slowest 0.3 s)")], lines)
        self.assertEqual([], self.said(self.log.tick))  # said once

    def test_a_change_from_the_page_is_info_and_its_looks_are_debug(self):
        lines = self.said(lambda: self.log.seen("POST", "/api/discover/again", 200, 0.1),
                          lambda: self.log.seen("GET", "/api/discover?user=max", 200, 0.1))
        self.assertEqual(["INFO", "DEBUG"], [level for level, _ in lines])

    def test_failures_here_warn_and_refusals_are_info(self):
        lines = self.said(lambda: self.log.seen("GET", "/api/v1/plan", 500, 0.1),
                          lambda: self.log.seen("GET", "/api/v1/nothing", 404, 0.01))
        self.assertEqual(["WARNING", "INFO"], [level for level, _ in lines])

    def test_a_slow_request_is_marked_and_a_path_that_keeps_being_slow_warns_once_folded(self):
        lines = self.said(*[lambda s=s: self.log.seen("GET", "/api/v1/capabilities", 200, s) for s in (1.1, 2.6, 1.4, 2.0)])
        self.assertTrue(all(m.endswith(" · slow") for level, m in lines if level == "INFO"))
        warns = [m for level, m in lines if level == "WARNING"]
        self.assertEqual(["GET /api/v1/capabilities was slow 3 times in the last 5 minutes (1.1 to 2.6 s)"], warns)

    def test_a_path_that_waits_for_the_ai_is_slow_later(self):
        """1.8.1: the AI alone takes more than a second, so every plan was slow."""
        lines = self.said(*[lambda s=s: self.log.seen("POST", "/api/v1/plan?server=main", 200, s) for s in (1.1, 1.3, 4.9)])
        self.assertFalse([m for level, m in lines if level == "WARNING" or "slow" in m])
        lines = self.said(*[lambda: self.log.seen("POST", "/api/v1/plan?server=main", 200, 6.0) for _ in range(3)])
        self.assertEqual(["POST /api/v1/plan was slow 3 times in the last 5 minutes (6.0 to 6.0 s)"],
                         [m for level, m in lines if level == "WARNING"])

    def test_no_slowness_warning_right_after_the_start(self):
        fresh = R.Requests(now=self.clock, started=self.clock.at)
        lines = self.said(*[lambda: fresh.seen("GET", "/api/v1/capabilities", 200, 2.0) for _ in range(11)])
        self.assertFalse([m for level, m in lines if level == "WARNING"])

    def test_a_slow_status_says_where_its_time_went(self):
        lines = self.said(lambda: self.log.seen("GET", "/api/status", 200, 3.9, parts={"sound": 0.9, "settle": 0.2}))
        self.assertIn("slow (sound 0.9 s, settle 0.2 s, the rest 2.8 s)", lines[0][1])

    def test_what_an_app_calls_itself(self):
        self.assertEqual("Siansa/1.4.2 (Pixel 8)", R.client_said("Siansa/1.4.2 (Pixel 8) okhttp/4.12"))
        self.assertEqual("Feishin/0.9", R.client_said("Feishin/0.9"))
        self.assertEqual("", R.client_said("okhttp/4.12.0"))
        self.assertEqual("", R.client_said("Mozilla/5.0 (X11; Linux x86_64)"))
        self.assertEqual("10.0.0.5", R.who_said("", "10.0.0.5"))


if __name__ == "__main__":
    unittest.main()
