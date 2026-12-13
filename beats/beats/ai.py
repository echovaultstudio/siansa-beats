"""An AI service to name the mixes (0.54, the owner, 17 Nov: "the AI settings services on Beats for all AI providers
which Siansa has in the app").

The same providers as the Siansa app (its ``AiProvider``): OpenRouter, OpenAI, Anthropic, Google Gemini, Mistral,
Groq, Ollama, or any other with an OpenAI-style API. Each is asked the same way, a chat completion at
``<address>/chat/completions`` with the key as a bearer token, as the app does. Set on the page (Setup): the key is
kept encrypted (:mod:`beats.vault`), never shown again, never logged.

What it's for: a mix's name, and (0.57, the owner, 18 Nov: "make the update in beats to name the playlists and send them
to the phone when required from the phone") the app's plans: a playlist's title, its search for the sound, a line for
the listener and the sound words to steer by, for a vibe, Today's mix, Flow's words and the mood radios
(:meth:`Ai.plan`, ``POST /api/v1/plan``). The app then needs no AI service of its own. Without it (or when it fails) a mix keeps the name its sound gives
(:func:`beats.mixes.Mixes._name`), so nothing waits on it. Only a mix's description is sent: its genres, its energy
and mood in words, three of its artists and its tags. Never a listener's name or history.
"""

import ipaddress
import json
import re
import threading
import urllib.error
import urllib.request

from . import cover, log

_log = log.get("ai")

# key: (as it's shown, its address (empty: typed in), the model it starts with, whether it needs a key, what to do)
PROVIDERS = {
    "OPENROUTER": ("OpenRouter", "https://openrouter.ai/api/v1", "google/gemini-2.5-flash", True,
                   "Many models from one account and key, at openrouter.ai."),
    "OPENAI": ("OpenAI", "https://api.openai.com/v1", "gpt-4.1-mini", True, "An API key from platform.openai.com."),
    "ANTHROPIC": ("Anthropic", "https://api.anthropic.com/v1", "claude-haiku-4-5", True, "An API key from console.anthropic.com."),
    "GEMINI": ("Google Gemini", "https://generativelanguage.googleapis.com/v1beta/openai", "gemini-2.5-flash", True,
               "An API key from Google AI Studio (aistudio.google.com)."),
    "MISTRAL": ("Mistral", "https://api.mistral.ai/v1", "mistral-small-latest", True, "An API key from console.mistral.ai."),
    "GROQ": ("Groq", "https://api.groq.com/openai/v1", "llama-3.3-70b-versatile", True, "An API key from console.groq.com."),
    "OLLAMA": ("Ollama", "", "llama3.2", False,
               "Ollama on your own network: its address, like 192.168.1.10:11434. No key, and nothing leaves your network."),
    "OTHER": ("Other", "", "", False,
              "Any other service with an OpenAI-style API, like Hetzner (https://inference.hetzner.com/v1), LM Studio, LocalAI or "
              "vLLM: its address, a key if it asks for one, and a model's id (Test lists them)."),
}
# Other services' models may think before they answer (GLM, Qwen, Kolibri): asked not to (0.71, the owner's Hetzner,
# 2 Dec: every token of the answer went on thinking and no names came). Both ways are sent (0.72): the OpenAI one,
# reasoning_effort, which Hetzner reads (GLM 5.3 Flash doesn't think at "low", the lowest GLM takes), and the template's,
# which vLLM and the like read. A service ignores what it doesn't know; one that refuses it is asked again without.
# The big providers aren't sent either: they refuse fields they don't know.
NO_THINKING = {"OTHER": {"reasoning_effort": "low", "chat_template_kwargs": {"enable_thinking": False, "thinking": False}}}
QUIET = tuple(NO_THINKING)
# Before 0.72 Hetzner had its own entry: kept as Other at its address.
FORMER = {"HETZNER": ("OTHER", "https://inference.hetzner.com/v1")}
ROOM = 400  # tokens for an answer
ROOM_START, ROOM_A_MIX = 150, 90  # for mixes' names: the JSON around them, and each mix's name and line
ROOM_AFTER_THINKING = 4000  # once more, when a model thought anyway and ran out before answering
SETTING = "ai"
TIMEOUT = 45
TEMPERATURE = 0.9  # for names and plans: some variety
MOST_NAME = 28  # characters in a name
MOST_ABOUT = 60  # characters in a mix's line under its name (0.55)
# A name never promises weather, a season or a time of day: the mixes are for now, whatever it's like outside.
BANNED = re.compile(r"\b(sun|suns|sunny|sunshine|sunlit|sunrise|sunset|summer|summery|spring|autumn|fall|winter|wintry|"
                    r"snow|snowy|rain|rainy|storm|stormy|beach|tropical|morning|afternoon|evening|night|midnight|tonight|"
                    r"dawn|dusk|noon|weekend|monday|friday)\b", re.I)


HOME_NAMES = (".local", ".lan", ".home", ".internal", ".home.arpa", ".localhost")


def at_home(host):
    """Whether ``host`` (as typed, with or without a port) is on your own network: a private or local number, a name
    of one word ("ollama") or one your router gives out ("nas.lan")."""
    name = host.rsplit("@", 1)[-1].strip().lower()
    name = name[1:].split("]", 1)[0] if name.startswith("[") else name.split(":", 1)[0] if name.count(":") <= 1 else name
    try:
        number = ipaddress.ip_address(name)
        return number.is_private or number.is_loopback or number.is_link_local
    except ValueError:
        return "." not in name or name == "localhost" or name.endswith(HOME_NAMES)


def completions_url(provider, typed=""):
    """The chat completions call for ``provider``: its own address, or ``typed`` for one you run yourself
    ("192.168.1.10:11434" gets http:// and /v1, as Ollama and LM Studio serve it at home). An address out on the
    internet typed without http:// or https:// gets https:// (0.99.1), so its key isn't sent for anyone on the way to
    read; type http:// yourself to have it that way. None without an address."""
    if provider not in PROVIDERS:
        return None
    base = PROVIDERS[provider][1]
    if not base:
        typed = str(typed or "").strip().rstrip("/")
        if not typed:
            return None
        if "://" not in typed:  # plain http only at home, where Ollama and LM Studio serve it that way
            typed = ("http://" if at_home(typed.split("/", 1)[0]) else "https://") + typed  # NOSONAR
        base = typed
        if not base.split("://", 1)[1].partition("/")[2]:
            base += "/v1"
    return base + "/chat/completions"


class AiError(Exception):
    pass


class Ai:
    def __init__(self, store, vault, opener=None):
        self.store, self.vault = store, vault
        self.opener = opener or urllib.request.urlopen
        self._lock = threading.Lock()
        self.last_error = None

    # ---- the settings ----

    def _saved(self):
        s = self.store.setting(SETTING, {}) or {}
        if s.get("provider") in FORMER:
            provider, address = FORMER[s["provider"]]
            s = {**s, "provider": provider, "address": s.get("address") or address}
        return s

    def settings(self):
        """As the page shows them, without the key: ``{"on", "provider", "address", "model", "has_key", "ready",
        "providers": [...], "error"}``."""
        s = self._saved()
        provider = s.get("provider") or "OPENROUTER"
        return {"on": bool(s.get("on")), "provider": provider, "address": s.get("address") or "",
                "model": s.get("model") or PROVIDERS.get(provider, PROVIDERS["OPENROUTER"])[2],
                "has_key": bool(s.get("key")), "ready": self.ready, "error": self.last_error,
                "providers": [{"key": k, "label": p[0], "own_address": not p[1], "model": p[2], "needs_key": p[3], "hint": p[4]}
                              for k, p in PROVIDERS.items()]}

    def save(self, on=None, provider=None, address=None, model=None, key=None):
        """Changes what's given; ``key`` "" removes it, None keeps it."""
        s = dict(self._saved())
        if provider is not None:
            if provider not in PROVIDERS:
                raise AiError("No such AI service")
            s["provider"] = provider
        if on is not None:
            s["on"] = bool(on)
        if address is not None:
            s["address"] = str(address).strip()[:300]
        if model is not None:
            s["model"] = str(model).strip()[:120]
        if key is not None:
            s["key"] = self.vault.seal(str(key).strip()) if str(key).strip() else ""
        self.store.set_setting(SETTING, s)
        self.last_error = None
        return self.settings()

    @property
    def ready(self):
        s = self._saved()
        provider = s.get("provider") or "OPENROUTER"
        needs = PROVIDERS.get(provider, PROVIDERS["OTHER"])[3]
        return bool(s.get("on")) and completions_url(provider, s.get("address")) is not None and \
            bool(s.get("model") or PROVIDERS[provider][2]) and (not needs or bool(s.get("key")))

    # ---- asking ----

    def complete(self, system, user, saved=None, room=None, temperature=None):
        """One chat completion's text, without any thinking the model wrote out. ``room``: tokens for the answer
        (:data:`ROOM` without it); ``temperature``: :data:`TEMPERATURE` without it (0 for a choice, not a name)."""
        room = max(ROOM, int(room or 0))
        s = saved or self._saved()
        provider = s.get("provider") or "OPENROUTER"
        quiet = provider in QUIET
        try:
            content, thought = self._ask(system, user, s, room, quiet, temperature)
        except _Refused:
            content, thought = self._ask(system, user, s, room, False, temperature)
            quiet = False
        if not content and thought:
            # It thought anyway (asking it not to isn't understood everywhere) and ran out before answering.
            _log.info("%s thought for its whole answer: asked again with more room", PROVIDERS.get(provider, ("AI",))[0])
            content, thought = self._ask(system, user, s, max(ROOM_AFTER_THINKING, room), quiet, temperature)
        label = PROVIDERS.get(provider, ("AI",))[0]
        if not content:
            raise AiError(f"{label} only thought and gave no answer: choose a model without thinking, or one that "
                          "can switch it off" if thought else f"{label} sent an empty answer")
        return content

    def models(self, saved=None):
        """The models the service offers (its ``/models``): their ids, chat models first. Empty when it can't say."""
        s = saved or self._saved()
        provider = s.get("provider") or "OPENROUTER"
        url = completions_url(provider, s.get("address"))
        if url is None:
            return []
        key = self.vault.open(s.get("key")) if s.get("key") else ""
        headers = {"User-Agent": "siansa-beats", **({"Authorization": "Bearer " + key} if key else {})}
        try:
            with self.opener(urllib.request.Request(url.rsplit("/chat/completions", 1)[0] + "/models", headers=headers),
                             timeout=TIMEOUT) as response:
                found = json.loads(response.read().decode("utf-8", "replace"))
        except (urllib.error.URLError, OSError, ValueError):
            return []
        ids = [m.get("id") for m in (found.get("data") if isinstance(found, dict) else None) or [] if isinstance(m, dict) and m.get("id")]
        return sorted(ids, key=lambda i: bool(re.search(r"embed|bge|rerank|whisper|tts", i, re.I)))

    def _ask(self, system, user, s, room, quiet, temperature=None):
        """(the answer's text, whether the model thought) of one call; :class:`_Refused` when the service won't take
        the request not to think."""
        provider = s.get("provider") or "OPENROUTER"
        url = completions_url(provider, s.get("address"))
        label = PROVIDERS.get(provider, ("AI",))[0]
        if url is None:
            raise AiError(f"{label}: no address set")
        key = self.vault.open(s.get("key")) if s.get("key") else ""
        if PROVIDERS[provider][3] and not key:
            raise AiError(f"No {label} key set")
        asked = {"model": s.get("model") or PROVIDERS[provider][2], "temperature": TEMPERATURE if temperature is None else temperature, "max_tokens": room,
                 "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
        if quiet:
            asked.update(NO_THINKING[provider])
        body = json.dumps(asked).encode()
        headers = {"Content-Type": "application/json", "User-Agent": "siansa-beats"}
        if key:
            headers["Authorization"] = "Bearer " + key
        if provider == "OPENROUTER":
            headers["X-Title"] = "Siansa Beats"
        request = urllib.request.Request(url, data=body, headers=headers, method="POST")
        try:
            with self.opener(request, timeout=TIMEOUT) as response:
                text = response.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            text = e.read().decode("utf-8", "replace") if e.fp else ""
            if quiet and e.code in (400, 422) and re.search(r"chat_template_kwargs|enable_thinking|reasoning_effort|extra", text, re.I):
                raise _Refused() from None
            said = _error_of(text) or f"HTTP {e.code}"
            if e.code == 401 and "inference error" in said.lower():
                # Hetzner's way of saying the token is fine but the model isn't one it has (or the token may use).
                said = f"the token works, but not the model \"{asked['model']}\": use its id, like zai-org/GLM-5.3-Flash (Test lists them)"
            raise AiError(f"{label}: {said}") from None
        except (urllib.error.URLError, OSError, ValueError) as e:
            raise AiError(f"{label} can't be reached: {getattr(e, 'reason', e)}") from None
        try:
            answer = json.loads(text)
        except ValueError:
            raise AiError(f"{label} sent an answer that isn't JSON") from None
        error = _error_of(answer)
        if error:
            raise AiError(f"{label}: {error}")
        try:
            message = answer["choices"][0]["message"] or {}
        except (KeyError, IndexError, TypeError):
            message = {}
        content, inline = without_thinking(message.get("content") if isinstance(message, dict) else None)
        thought = inline or bool(isinstance(message, dict) and (message.get("reasoning_content") or message.get("reasoning")))
        return content, thought

    def test(self, **trying):
        """A short call with the settings as they are, or as ``trying`` would make them (not saved): ``{"ok", "said",
        "models"}``; ``models``: what the service offers, when it says (to pick one from)."""
        s = dict(self._saved())
        for k in ("provider", "address", "model"):
            if trying.get(k) is not None:
                s[k] = trying[k]
        if trying.get("key"):
            s["key"] = self.vault.seal(trying["key"])
        models = self.models(s)
        if not (s.get("model") or PROVIDERS.get(s.get("provider") or "OPENROUTER", PROVIDERS["OTHER"])[2]):
            return {"ok": False, "said": "Choose a model" + (": " + ", ".join(models[:12]) if models else ""), "models": models}
        return {**self._test(s), "models": models}

    def _test(self, s):
        try:
            said = self.complete("Answer in one short word.", "Say ready.", s).strip()[:60]
            return {"ok": True, "said": said}
        except AiError as e:
            return {"ok": False, "said": str(e)}

    def pick_blend(self, options, facts):
        """Which of the app's ``options`` for one DJ blend sounds most natural (0.76): the app asks only when two or more
        fit about as well, and plays its own first choice whatever happens here. ``options``: ``[{"id", "technique",
        "bars", "why"}]``; ``facts``: numbers about where the two songs meet (tempos, keys, how sure the beat is, the
        bars without bass or voice at each end, how loud each end is). No song, artist or listener is named. The id
        picked, or ``None`` when the answer isn't one of them. Raises :class:`AiError` when it isn't set up or fails."""
        if not self.ready:
            raise AiError("No AI service is set up")
        ids = [o.get("id") for o in options if isinstance(o, dict) and isinstance(o.get("id"), int)]
        if len(ids) < 2:
            return ids[0] if ids else None
        user = ("Choose the most natural DJ transition between two songs. Every candidate already fits: the beats are "
                "matched and the keys checked. Favour a transition that suits where the two songs meet: keep voices from "
                "overlapping, keep the energy flowing, a long blend only where both ends leave room for it, a drop swap "
                "when the next song's drop is worth landing on, a filter fade when the energy goes down. Reply with only "
                "the integer id.\n"
                + json.dumps({"where_they_meet": facts or {}, "candidates": options}, separators=(",", ":")))
        answer = self.complete("You are a club DJ choosing how to mix one song into the next.", user, temperature=0.0)
        found = re.search(r"-?\d+", answer or "")
        picked = int(found.group()) if found else None
        return picked if picked in ids else None

    def plan(self, brief):
        """A playlist's plan from the app's ``brief`` (the moment, the guidance, recent plays, the sound words the search
        knows: written by the app, never a listener's name): ``{"title", "query", "description", "steer"}``. Raises
        :class:`AiError` when it isn't set up, fails, or answers without a title and a search."""
        brief = str(brief or "").strip()
        if not brief:
            raise AiError("Nothing to plan from")
        if not self.ready:
            raise AiError("No AI service is set up on Siansa Beats")
        try:
            text = self.complete(PLAN_SYSTEM, brief[:MOST_BRIEF])
        except AiError as e:
            self.last_error = str(e)
            _log.warning("A plan for the app wasn't made: %s", e)
            raise
        self.last_error = None
        plan = clean_plan(text)
        if plan is None:
            _log.warning("The AI's plan for the app was incomplete")
            raise AiError("The AI's answer was incomplete")
        _log.info("Planned \"%s\" for the app", plan["title"])
        return plan

    def design_covers(self, described):
        """A cover's design for each mix of ``described`` (``[{"id", "name", "genres", "energy", "mood"}]``), as
        ``{id: design}`` of those that can be drawn (:func:`beats.cover.clean`); nothing when it isn't set up or
        fails. Asked apart from the names (0.85), so a design that can't be read never costs a mix its name."""
        if not described or not self.ready:
            return {}
        lines = "\n".join(json.dumps({k: d.get(k) for k in ("id", "name", "genres", "energy", "mood") if d.get(k) is not None},
                                     ensure_ascii=False) for d in described)
        try:
            text = self.complete(COVER_SYSTEM, "The playlists:\n" + lines, room=ROOM_START + ROOM_A_COVER * len(described))
        except AiError as e:
            _log.warning("The mixes' covers weren't designed by the AI: %s", e)
            return {}
        match = re.search(r"\{.*\}", text or "", re.S)
        try:
            found = json.loads(match.group(0)) if match else {}
        except ValueError:
            return {}
        designs = {d["id"]: cover.clean(found.get(d["id"])) for d in described} if isinstance(found, dict) else {}
        return {mix_id: design for mix_id, design in designs.items() if design}

    def name_mixes(self, described, taken=()):
        """Names for mixes, and a short line on what's in each (0.55, the owner: "briefly describe its contents, very
        short and snappy"), from ``described`` (``[{"id", "genres", "energy", "mood", "artists", "tags"}]``):
        ``{id: {"name", "about"}}`` of those it named well (``about`` may be missing); the rest keep their own.
        Nothing when it isn't set up or fails. ``taken`` are names the listener's other mixes already have, which none
        of these may take (0.60.5, the owner: "the mixes are often named the same")."""
        if not described or not self.ready:
            return {}
        lines = "\n".join(json.dumps({k: d.get(k) for k in ("id", "genres", "energy", "mood", "artists", "tags", "moment") if d.get(k) is not None},
                                     ensure_ascii=False) for d in described)
        system = ("You name playlists for a music streaming app, like the best editor at a streaming service would: "
                  "creative names that suit the music and stay in the mind, like \"Velvet Undertow\", \"Grey Sky Static\" or "
                  "\"Copper Wires\". Each is 1 to 4 words, in title case. Never the formula of a mood word and a genre "
                  "(\"Calm Folk\", \"Hushed Metalcore\"), never a genre on its own, no artist or song names, no emoji, no "
                  "quotes. Every name is different, and none starts with a word another one starts with. A playlist with a "
                  "\"moment\" is for right now and may draw on it (the weather, the light, the day, the season, the part of "
                  "the day) where that suits the music; one without a moment is heard at any hour, so its name never "
                  "says weather, a season, the sun or a time of day. For each, also a line on what's in it: 3 to 7 words, "
                  "snappy, about the sound and feel, no artist names, no weather or time of day "
                  '("Wiry guitars and restless drums"). Answer with JSON only: '
                  '{"<id>": {"name": "<name>", "about": "<line>"}, ...}')
        user = "The playlists (energy and mood are in words, against the listener's own library):\n" + lines
        if taken:
            user += "\nNames the listener's playlists have now or had lately, so use none of them or anything close: " + \
                ", ".join(sorted(set(taken)))
        try:
            # Room for every mix's name and line (0.72.1, the owner's report of 2 Dec: twelve mixes' names were cut off
            # at 400 tokens, so none could be read and the mixes were named only at the second asking).
            text = self.complete(system, user, room=ROOM_START + ROOM_A_MIX * len(described))
        except AiError as e:
            self.last_error = str(e)
            _log.warning("The mixes weren't named by the AI: %s", e)
            return {}
        self.last_error = None
        # The names it's asked not to give are said, not refused (0.61.3): refusing every one that came back left the mixes
        # of a whole morning with their own names. A name another mix on the page has now is still refused where it's used.
        return clean_names(text, [d["id"] for d in described], moments={d["id"] for d in described if d.get("moment")},
                           artists={d["id"]: d.get("artists") or [] for d in described})


# The words the AI is given for a cover (0.85): what a design is, so its answer can be drawn by beats.cover.
COVER_SYSTEM = ("You art-direct square cover art for playlists. Each cover is made from the playlist's own pictures, a "
                "few of its albums' covers and a picture of its first artist, which you don't see. For each playlist choose "
                "what suits its name and sound: \"style\", one of duotone (one picture in two inks: moody, intimate), "
                "collage (three covers overlapped on bold colour: lively, varied), backdrop (a cover on its own blur: "
                "calm, clean), halftone (a picture as printed dots: raw, loud) or slices (the covers cut into strips: "
                "restless, electronic); \"hero\", the picture that leads, artist or cover; and, only if you want them "
                "instead of the pictures' own colours, \"inks\", two or three colours as \"#RRGGBB\" (dark, muted for "
                "dark or calm music; bright for bright, lively music). Vary the styles across the playlists. Answer "
                'with JSON only: {"<id>": {"style": "duotone", "hero": "artist", "inks": ["#1F3A5F", "#F2B84B"]}, ...}')
ROOM_A_COVER = 60  # tokens for one cover's design


# The app's prompt for a plan (its MixGenerator.SYSTEM_PROMPT, moved here in 0.57): the same answers it read before.
PLAN_SYSTEM = """You plan one playlist for a personal music player. A text-to-audio search model (CLAP) will find tracks
in the listener's own library from your search text, so describe how the music should SOUND.
Reply with only a JSON object: {"title": string, "query": string, "description": string, "steer": [...]}.
- title: 2 to 5 words, specific and a little unexpected: a concrete image, place or moment, like
  "Neon puddles after midnight" or "Coffee before the storm". Never generic words such as unwind, chill,
  vibes, beats, mellow, relax, groove, journey or playlist. No emoji.
- query: 6 to 16 words for the audio search: genres, mood, energy, tempo, instruments, vocals.
  No artist or song names. Prefer the listed sound concepts where they fit.
- description: one short friendly sentence for the listener.
- steer: optional, up to 3 of the listed sound concepts to push the search towards or away from, as
  {"term": concept, "direction": "more" or "less"}. Only concepts from the list; leave it empty if none fit.
Follow the time slot's guidance strictly and never use any forbidden word in the title or query.
Use the listening device as context (a car's Bluetooth suggests driving), and "Right now" when given:
the weather, whether the listener is moving, the light and the phone's state should shape the sound
(rain and dark rooms softer, sun and running brighter) and may inspire the title.
Fit the time slot, but surprise the listener: don't just describe what they played recently, take the
sound somewhere a little new each day. Never repeat or echo a previous mix title."""
MOST_BRIEF = 6000  # characters of what the app sends
MOST_TITLE, MOST_QUERY, MOST_DESCRIPTION = 60, 300, 200


def clean_plan(text):
    """The plan in an AI's answer, tidied (``steer`` only as ``{"term", "direction"}`` with "more" or "less", at most
    3), or None without a title and a search of at least 3 characters. The app checks the terms against its list."""
    match = re.search(r"\{.*\}", text or "", re.S)
    try:
        found = json.loads(match.group(0)) if match else None
    except ValueError:
        return None
    if not isinstance(found, dict):
        return None

    def tidy(value, most):
        return re.sub(r"\s+", " ", value.strip().strip("\"'“”")).strip()[:most] if isinstance(value, str) else ""

    title, query = tidy(found.get("title"), MOST_TITLE), tidy(found.get("query"), MOST_QUERY)
    if not title or len(query) < 3:
        return None
    steer = []
    for one in found.get("steer") if isinstance(found.get("steer"), list) else []:
        if isinstance(one, dict) and tidy(one.get("term"), 60) and str(one.get("direction")).lower() in ("more", "less"):
            steer.append({"term": tidy(one["term"], 60), "direction": str(one["direction"]).lower()})
    return {"title": title, "query": query, "description": tidy(found.get("description"), MOST_DESCRIPTION), "steer": steer[:3]}


def clean_names(text, ids, moments=(), artists=None, taken=()):
    """The names in an AI's answer that can be used, as ``{id: {"name", "about"}}``: one of ``ids`` each, short, no
    weather or time of day (unless its id is one of ``moments``, a mix for right now: 0.61.2), no artist of its own
    (``artists``: ``{id: [names]}``), none twice or of ``taken``; ``about`` only when it's short and has none either. A
    plain name for an id (``{"id": "Name"}``, as before 0.55) is a name without a line."""
    match = re.search(r"\{.*\}", text or "", re.S)
    try:
        found = json.loads(match.group(0)) if match else {}
    except ValueError:
        return {}
    out, seen = {}, set()
    def tidy(text):
        return re.sub(r"\s+", " ", text.strip().strip("\"'“”‘’.")).strip() if isinstance(text, str) else ""

    for mix_id in ids:
        given = found.get(mix_id) if isinstance(found, dict) else None
        name = tidy(given.get("name") if isinstance(given, dict) else given)
        own = [a.casefold() for a in (artists or {}).get(mix_id, []) if a and len(a) > 2]
        if not name or len(name) > MOST_NAME or (BANNED.search(name) and mix_id not in moments) or name.casefold() in seen \
                or name.casefold() in {t.casefold() for t in taken} or not re.search(r"\w", name) \
                or any(a in name.casefold() for a in own):
            continue
        seen.add(name.casefold())
        about = tidy(given.get("about")) if isinstance(given, dict) else ""
        out[mix_id] = {"name": name, **({"about": about} if about and len(about) <= MOST_ABOUT and not BANNED.search(about) else {})}
    return out


class _Refused(Exception):
    """The service wouldn't take the request not to think."""


THINKING = re.compile(r"<(think|thinking|reasoning)>.*?</\1>", re.S | re.I)


def without_thinking(text):
    """(``text`` without any thinking a model wrote into its answer, whether it had some): ``<think>…</think>``, or an
    opened one never closed (it ran out while thinking: nothing to use)."""
    if not isinstance(text, str):
        return "", False
    clean = THINKING.sub("", text)
    opened = re.search(r"<(think|thinking|reasoning)>", clean, re.I)
    if opened:
        clean = clean[:opened.start()]
    return clean.strip(), bool(opened) or THINKING.search(text) is not None


def _error_of(answer):
    """The error an answer says: most send {"error": {"message": …}}, some a plain {"error": "…"}."""
    if isinstance(answer, str):
        try:
            answer = json.loads(answer)
        except ValueError:
            return answer.strip()[:200] or None
    if not isinstance(answer, dict):
        return None
    error = answer.get("error")
    if isinstance(error, dict):
        return str(error.get("message") or "")[:200] or None
    return str(error)[:200] if error else None
