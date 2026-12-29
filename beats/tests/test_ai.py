"""The AI service that names the mixes (beats/ai.py): the app's providers and their addresses, the key kept sealed,
a chat completion asked and read, and only names that can be used kept."""

import io
import json
import os
import sys
import tempfile
import unittest
import urllib.error

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from beats import ai as A  # noqa: E402
from beats.store import Store  # noqa: E402
from beats.vault import Vault  # noqa: E402


class FakeAi:
    """An AI service's stand-in: answers ``reply`` (or raises ``fail``), and keeps what it was sent."""

    def __init__(self, reply="ready", fail=None):
        self.reply, self.fail, self.sent, self.models = reply, fail, [], []

    def __call__(self, request, timeout=None):
        if request.full_url.endswith("/models"):  # what the service offers: not one of the calls kept
            if self.fail:
                raise self.fail
            return io.BytesIO(json.dumps({"data": [{"id": m} for m in self.models]}).encode())
        self.sent.append((request.full_url, dict(request.header_items()), json.loads(request.data)))
        if self.fail:
            raise self.fail
        if callable(self.reply):
            reply = self.reply(json.loads(request.data))
            if isinstance(reply, Exception):
                raise reply
            return io.BytesIO(json.dumps(reply).encode())
        body = self.reply if isinstance(self.reply, str) and self.reply.startswith('{"error') else \
            json.dumps({"choices": [{"message": {"content": self.reply}}]})
        return io.BytesIO(body.encode())


class Providers(unittest.TestCase):
    def test_the_apps_providers_and_their_addresses(self):
        self.assertEqual(list(A.PROVIDERS), ["OPENROUTER", "OPENAI", "ANTHROPIC", "GEMINI", "MISTRAL", "GROQ", "OLLAMA", "OTHER"])
        self.assertEqual(A.completions_url("OPENROUTER"), "https://openrouter.ai/api/v1/chat/completions")
        self.assertEqual(A.completions_url("ANTHROPIC"), "https://api.anthropic.com/v1/chat/completions")
        self.assertEqual(A.completions_url("GEMINI"), "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions")
        # One on your network, typed as you'd type it.
        self.assertEqual(A.completions_url("OLLAMA", "192.168.1.10:11434"), "http://192.168.1.10:11434/v1/chat/completions")
        self.assertEqual(A.completions_url("OTHER", "https://lm.local:1234/v1/"), "https://lm.local:1234/v1/chat/completions")
        self.assertIsNone(A.completions_url("OLLAMA", ""))
        # 0.99.1: plain http only at home; an address out on the internet typed without one gets https.
        for typed, start in (("ollama:11434", "http://ollama:11434/v1"), ("localhost:1234", "http://localhost:1234/v1"),
                             ("nas.lan:11434", "http://nas.lan:11434/v1"), ("10.0.0.5", "http://10.0.0.5/v1"),
                             ("[fd00::5]:11434", "http://[fd00::5]:11434/v1"), ("127.0.0.1:1234/v1", "http://127.0.0.1:1234/v1"),
                             ("ai.example.com", "https://ai.example.com/v1"), ("ai.example.com:8443/api", "https://ai.example.com:8443/api"),
                             ("8.8.8.8:11434", "https://8.8.8.8:11434/v1"), ("http://ai.example.com", "http://ai.example.com/v1")):
            self.assertEqual(A.completions_url("OTHER", typed), start + "/chat/completions", typed)
        self.assertIsNone(A.completions_url("NOPE"))

    def test_only_names_that_can_be_used_are_kept(self):
        got = A.clean_names('Sure! {"a": "Velvet Undertow", "b": "Sunny Side Up", "c": "velvet undertow", "d": "A Name Far Too Long To Fit On A Card", '
                            '"e": " \\"Low Lanterns.\\" ", "f": 7, "z": "Not Asked"}', ["a", "b", "c", "d", "e", "f", "g"])
        self.assertEqual(got, {"a": {"name": "Velvet Undertow"}, "e": {"name": "Low Lanterns"}})
        self.assertEqual(A.clean_names("no json here", ["a"]), {})
        self.assertEqual(A.clean_names('{"a": "Midnight Drive", "b": "Winter Coat", "c": "Rainy Days"}', ["a", "b", "c"]), {})
        # A name with a line on what's in it (0.55): the line kept when it's short and promises no weather.
        got = A.clean_names('{"a": {"name": "Velvet Undertow", "about": "Slow synths and hazy voices."}, '
                            '"b": {"name": "Glass Rooms", "about": "Bright pop for summer days"}, '
                            '"c": {"name": "Long Way", "about": "' + "word " * 20 + '"}}', ["a", "b", "c"])
        self.assertEqual(got, {"a": {"name": "Velvet Undertow", "about": "Slow synths and hazy voices"},
                               "b": {"name": "Glass Rooms"}, "c": {"name": "Long Way"}})


class TheService(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.store = Store(os.path.join(self.folder.name, "beats.db"))
        self.fake = FakeAi()
        self.ai = A.Ai(self.store, Vault(self.folder.name), opener=self.fake)

    def test_set_up_with_its_key_kept_sealed_and_never_shown(self):
        first = self.ai.settings()
        self.assertEqual((first["on"], first["provider"], first["model"], first["has_key"], first["ready"]),
                         (False, "OPENROUTER", "google/gemini-2.5-flash", False, False))
        self.assertEqual(len(first["providers"]), 8)
        saved = self.ai.save(on=True, provider="OPENAI", model="gpt-4.1-mini", key="sk-secret")
        self.assertEqual((saved["has_key"], saved["ready"]), (True, True))
        self.assertNotIn("sk-secret", json.dumps(saved))
        self.assertNotIn("sk-secret", json.dumps(self.store.setting("ai")))  # sealed in the database
        self.ai.save(model="gpt-4.1")  # a key isn't lost when something else changes
        self.assertTrue(self.ai.settings()["has_key"])
        self.assertFalse(self.ai.save(key="")["ready"])  # removed
        self.assertTrue(self.ai.save(provider="OLLAMA", address="192.168.1.10:11434")["ready"])  # no key needed
        with self.assertRaises(A.AiError):
            self.ai.save(provider="NOPE")

    def test_a_call_as_the_app_makes_it(self):
        self.ai.save(on=True, provider="OPENROUTER", key="sk-secret")
        self.assertEqual(self.ai.complete("sys", "hi"), "ready")
        url, headers, body = self.fake.sent[0]
        self.assertEqual(url, "https://openrouter.ai/api/v1/chat/completions")
        self.assertEqual((headers["Authorization"], headers["X-title"]), ("Bearer sk-secret", "Siansa Beats"))
        self.assertEqual((body["model"], [m["role"] for m in body["messages"]]), ("google/gemini-2.5-flash", ["system", "user"]))
        # What went wrong, in the provider's name.
        self.fake.reply = '{"error": {"message": "Invalid key"}}'
        with self.assertRaisesRegex(A.AiError, "OpenRouter: Invalid key"):
            self.ai.complete("sys", "hi")
        self.fake.fail = urllib.error.URLError("refused")
        self.assertEqual(self.ai.test(), {"ok": False, "said": "OpenRouter can't be reached: refused", "models": []})

    def test_a_test_with_what_is_typed_before_it_is_saved(self):
        got = self.ai.test(provider="GROQ", key="gsk-typed")
        self.assertEqual(got, {"ok": True, "said": "ready", "models": []})
        self.assertEqual(self.fake.sent[0][1]["Authorization"], "Bearer gsk-typed")
        self.assertFalse(self.ai.settings()["has_key"])  # nothing saved
        self.assertEqual(A.Ai(self.store, Vault(self.folder.name), opener=self.fake).test(provider="OPENAI")["said"], "No OpenAI key set")

    def test_naming_mixes(self):
        self.assertEqual(self.ai.name_mixes([{"id": "now-1"}]), {})  # not set up: nothing asked
        self.assertEqual(self.fake.sent, [])
        self.ai.save(on=True, provider="OPENAI", key="k")
        self.fake.reply = '```json\n{"now-1": {"name": "Velvet Undertow", "about": "Hazy synths, slow pulse"}, "now-2": "Sunshine Pop"}\n```'
        got = self.ai.name_mixes([{"id": "now-1", "genres": ["Ambient"], "energy": "calm", "mood": "dark", "artists": ["A"], "tags": []},
                                  {"id": "now-2", "genres": ["Pop"], "energy": "high-energy", "mood": "bright", "artists": ["B"], "tags": []}])
        self.assertEqual(got, {"now-1": {"name": "Velvet Undertow", "about": "Hazy synths, slow pulse"}})
        sent = self.fake.sent[0][2]["messages"]
        self.assertIn("never says weather", sent[0]["content"])
        self.assertIn("no artist or song names", sent[0]["content"])
        self.assertIn('"genres": ["Ambient"]', sent[1]["content"])
        # Names its other mixes have are said, so none comes back (0.60.5).
        self.ai.name_mixes([{"id": "now-3"}], taken=["On repeat", "Night Drive"])
        self.assertIn("Night Drive, On repeat", self.fake.sent[-1][2]["messages"][1]["content"])
        # 0.61.2: a mix for right now may say the moment it's given; one with its own artist in its name is left out.
        self.fake.reply = '{"now-1": {"name": "Rainy Saturday Static"}, "now-2": {"name": "Rainy Days"}, "now-3": {"name": "Loathe Forever"}}'
        got = self.ai.name_mixes([{"id": "now-1", "moment": {"weather": "rain", "day": "Saturday"}}, {"id": "now-2"},
                                  {"id": "now-3", "artists": ["Loathe"]}])
        self.assertEqual(got, {"now-1": {"name": "Rainy Saturday Static"}})
        self.assertIn('"moment": {"weather": "rain"', self.fake.sent[-1][2]["messages"][1]["content"])
        self.fake.fail = urllib.error.URLError("down")
        self.assertEqual(self.ai.name_mixes([{"id": "now-1"}]), {})
        self.assertIn("can't be reached", self.ai.settings()["error"])




class Thinking(unittest.TestCase):
    """Models that think before they answer (it answered, but no names came)."""

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.store = Store(os.path.join(self.folder.name, "beats.db"))
        self.fake = FakeAi()
        self.ai = A.Ai(self.store, Vault(self.folder.name), opener=self.fake)

    def test_thinking_written_into_the_answer_is_left_out(self):
        self.assertEqual(A.without_thinking('<think>Names... maybe "Copper"</think>\n{"m1": "Copper Wires"}\n'), ('{"m1": "Copper Wires"}', True))
        self.assertEqual(A.without_thinking('{"m1": "Copper Wires"}\n'), ('{"m1": "Copper Wires"}', False))
        self.assertEqual(A.without_thinking("<think>It ran out while thinking"), ("", True))
        self.assertEqual(A.without_thinking(None), ("", False))

    def test_hetzner_as_other_is_asked_not_to_think_and_its_models_are_listed(self):
        self.fake.models = ["BAAI/bge-m3", "zai-org/GLM-5.3-Flash", "Aleph-Alpha/Kolibri-1"]
        self.ai.save(on=True, provider="OTHER", address="https://inference.hetzner.com/v1", key="hit_token")
        # No model yet: the test says which there are, embeddings last.
        got = self.ai.test()
        self.assertEqual((got["ok"], got["models"]), (False, ["zai-org/GLM-5.3-Flash", "Aleph-Alpha/Kolibri-1", "BAAI/bge-m3"]))
        self.assertIn("zai-org/GLM-5.3-Flash", got["said"])
        self.ai.save(model="zai-org/GLM-5.3-Flash")
        self.assertEqual(self.ai.test()["said"], "ready")
        url, headers, body = self.fake.sent[-1]
        self.assertEqual((url, headers["Authorization"]), ("https://inference.hetzner.com/v1/chat/completions", "Bearer hit_token"))
        self.assertEqual(body["reasoning_effort"], "low")  # what Hetzner reads
        self.assertEqual(body["chat_template_kwargs"], {"enable_thinking": False, "thinking": False})  # what vLLM reads
        # The big providers aren't sent fields they'd refuse.
        self.ai.save(provider="OPENAI", model="gpt-4.1-mini", key="sk")
        self.ai.complete("sys", "hi")
        self.assertFalse({"chat_template_kwargs", "reasoning_effort"} & set(self.fake.sent[-1][2]))

    def test_hetzner_saved_by_0_71_is_other_at_its_address(self):
        self.store.set_setting("ai", {"on": True, "provider": "HETZNER", "model": "zai-org/GLM-5.3-Flash", "key": ""})
        got = self.ai.settings()
        self.assertEqual((got["provider"], got["address"]), ("OTHER", "https://inference.hetzner.com/v1"))

    def test_a_model_name_hetzner_doesnt_have_is_said_plainly(self):
        # 2 Dec: "GLM 5.3 Flash" (the console's name) got "inference error: Unauthorized - unauthorized".
        self.fake.fail = urllib.error.HTTPError("u", 401, "Unauthorized", {}, io.BytesIO(b'{"error": {"message": "inference error: Unauthorized - unauthorized"}}'))
        self.ai.save(on=True, provider="OTHER", address="https://inference.hetzner.com/v1", model="GLM 5.3 Flash", key="hit_token")
        with self.assertRaisesRegex(A.AiError, 'token works, but not the model "GLM 5.3 Flash": use its id, like zai-org/GLM-5.3-Flash'):
            self.ai.complete("sys", "hi")

    def test_many_mixes_get_room_for_all_their_names(self):
        # A report of 2 Dec: twelve mixes' names were cut off at 400 tokens and none could be read.
        self.fake.reply = "{}"
        self.ai.save(on=True, provider="OPENAI", model="gpt-4.1-mini", key="sk")
        self.ai.name_mixes([{"id": f"m{i}", "genres": ["Folk"]} for i in range(12)])
        self.ai.name_mixes([{"id": "m1", "genres": ["Folk"]}])
        self.assertEqual([b["max_tokens"] for _, _, b in self.fake.sent], [A.ROOM_START + 12 * A.ROOM_A_MIX, A.ROOM])
        self.assertGreater(A.ROOM_START + 12 * A.ROOM_A_MIX, 1200)

    def test_a_model_that_thinks_anyway_is_given_room_once(self):
        def reply(body):
            if body["max_tokens"] < A.ROOM_AFTER_THINKING:  # all of it went on thinking
                return {"choices": [{"message": {"content": None, "reasoning_content": "Let me think about names"}, "finish_reason": "length"}]}
            return {"choices": [{"message": {"content": '{"m1": {"name": "Copper Wires"}}', "reasoning_content": "Done"}}]}
        self.fake.reply = reply
        self.ai.save(on=True, provider="OTHER", address="https://inference.hetzner.com/v1", model="zai-org/GLM-5.3", key="hz")
        self.assertEqual(self.ai.name_mixes([{"id": "m1", "genres": ["Folk"]}]), {"m1": {"name": "Copper Wires"}})
        self.assertEqual([b["max_tokens"] for _, _, b in self.fake.sent], [A.ROOM, A.ROOM_AFTER_THINKING])
        # One that only ever thinks says so, rather than "empty".
        self.fake.reply = lambda body: {"choices": [{"message": {"content": "<think>still going"}}]}
        with self.assertRaisesRegex(A.AiError, "only thought"):
            self.ai.complete("sys", "hi")

    def test_a_call_begun_before_the_model_was_known_to_think_is_asked_again_too(self):
        def reply(body):
            if body["max_tokens"] < A.ROOM_AFTER_THINKING:  # another call finds out while this one waits
                self.ai._thinkers.add(("OTHER", "http://lm.local:1234/v1", "thinker"))
                return {"choices": [{"message": {"content": None, "reasoning_content": "Hm"}}]}
            return {"choices": [{"message": {"content": "ready"}}]}
        self.fake.reply = reply
        self.ai.save(on=True, provider="OTHER", address="http://lm.local:1234/v1", model="thinker")
        self.assertEqual(self.ai.complete("sys", "hi"), "ready")

    def test_a_model_that_thought_for_its_whole_answer_gets_room_at_once_from_then_on(self):
        """1.8.1: each naming of the mixes waited for a first answer that was only thinking, then for a second."""
        self.fake.reply = lambda body: {"choices": [{"message": {"content": "ready" if body["max_tokens"] >= A.ROOM_AFTER_THINKING else None,
                                                                 "reasoning_content": "Hm"}}]}
        self.ai.save(on=True, provider="OTHER", address="http://lm.local:1234/v1", model="thinker")
        rooms = lambda: [b["max_tokens"] for _, _, b in self.fake.sent]  # noqa: E731
        self.assertEqual([self.ai.complete("sys", "hi"), self.ai.complete("sys", "hi")], ["ready", "ready"])
        self.assertEqual(rooms(), [A.ROOM, A.ROOM_AFTER_THINKING, A.ROOM_AFTER_THINKING])
        # Known to think, and nothing but thinking with all that room: said at once, not asked a second time.
        self.fake.reply = lambda body: {"choices": [{"message": {"content": "<think>still going"}}]}
        with self.assertRaisesRegex(A.AiError, "only thought"):
            self.ai.complete("sys", "hi")
        self.assertEqual(len(rooms()), 4)
        # Another model starts with the usual room.
        self.fake.reply = "ready"
        self.ai.save(model="plain")
        self.ai.complete("sys", "hi")
        self.assertEqual(rooms()[-1], A.ROOM)

    def test_a_service_that_refuses_the_field_is_asked_again_without_it(self):
        def reply(body):
            if "reasoning_effort" in body:
                return urllib.error.HTTPError("u", 400, "Bad", {}, io.BytesIO(b'{"error": {"message": "Unrecognized request argument: reasoning_effort"}}'))
            return {"choices": [{"message": {"content": "ready"}}]}
        self.fake.reply = reply
        self.ai.save(on=True, provider="OTHER", address="http://lm.local:1234/v1", model="m")
        self.assertEqual(self.ai.complete("sys", "hi"), "ready")
        self.assertEqual(["reasoning_effort" in b for _, _, b in self.fake.sent], [True, False])


class Plans(unittest.TestCase):
    """0.57: the app's plans (a vibe, Today's mix, Flow's words, a mood radio) made here, with the app's prompt."""

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.store = Store(os.path.join(self.folder.name, "beats.db"))
        self.fake = FakeAi(reply='Sure: {"title": " Coffee before the storm ", "query": "warm acoustic guitar, soft vocals, slow", '
                                 '"description": "Easy start.", "steer": [{"term": "piano", "direction": "MORE"}, '
                                 '{"term": "drums", "direction": "sideways"}, "loud", {"term": "a", "direction": "less"}, '
                                 '{"term": "b", "direction": "less"}, {"term": "c", "direction": "less"}]}')
        self.ai = A.Ai(self.store, Vault(self.folder.name), opener=self.fake)

    def test_not_set_up(self):
        with self.assertRaises(A.AiError):
            self.ai.plan("Time slot: Morning")
        self.assertEqual(self.fake.sent, [])

    def test_a_plan_from_the_apps_brief(self):
        self.ai.save(on=True, provider="OPENAI", key="sk-secret")
        plan = self.ai.plan("Time slot: Morning\nGuidance: calm")
        self.assertEqual(plan, {"title": "Coffee before the storm", "query": "warm acoustic guitar, soft vocals, slow",
                                "description": "Easy start.",
                                "steer": [{"term": "piano", "direction": "more"}, {"term": "a", "direction": "less"},
                                          {"term": "b", "direction": "less"}]})
        _, _, body = self.fake.sent[0]
        self.assertEqual(body["messages"][0]["content"], A.PLAN_SYSTEM)
        self.assertEqual(body["messages"][1]["content"], "Time slot: Morning\nGuidance: calm")
        with self.assertRaises(A.AiError):
            self.ai.plan("   ")

    def test_an_incomplete_or_failed_answer(self):
        self.ai.save(on=True, provider="OPENAI", key="sk-secret")
        for reply in ('{"title": "Hi", "query": "x"}', '{"query": "warm synths"}', "no json", "[1]"):
            self.fake.reply = reply
            with self.assertRaises(A.AiError, msg=reply):
                self.ai.plan("Time slot: Morning")
        self.fake.reply = '{"error": {"message": "quota"}}'
        with self.assertRaises(A.AiError):
            self.ai.plan("Time slot: Morning")
        self.assertIn("quota", self.ai.last_error)


    def test_a_blend_picked_among_those_that_fit(self):
        """0.76: the app's options for one DJ blend; the AI answers with an id, at temperature 0, told only numbers."""
        options = [{"id": 0, "technique": "bass swap", "bars": 16, "why": "the usual"},
                   {"id": 1, "technique": "drop swap", "bars": 16, "why": "the next song's drop lands where the old one goes"}]
        facts = {"tempo_out": 124.0, "tempo_in": 125.0, "keys": 0.9}
        with self.assertRaises(A.AiError):
            self.ai.pick_blend(options, facts)  # not set up
        self.ai.save(on=True, provider="OPENAI", key="sk-secret")
        self.fake.reply = "1"
        self.assertEqual(self.ai.pick_blend(options, facts), 1)
        _, _, body = self.fake.sent[-1]
        self.assertEqual(body["temperature"], 0.0)
        self.assertIn('"tempo_out":124.0', body["messages"][1]["content"])
        self.fake.reply = "Id 0, as the bass swap is safest."
        self.assertEqual(self.ai.pick_blend(options, facts), 0)
        self.fake.reply = "7"  # not one of them
        self.assertIsNone(self.ai.pick_blend(options, facts))
        self.assertEqual(self.ai.pick_blend(options[:1], facts), 0)  # one option: nothing to ask


if __name__ == "__main__":
    unittest.main()
