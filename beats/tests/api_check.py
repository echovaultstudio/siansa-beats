"""Holds what the Siansa app asks, and every answer it gets, to the description in ``beats/openapi.json``.

    cd beats && python3 -P tests/api_check.py tests/test_service.py    # one test file, its answers checked too

``run_all.py`` runs every test file this way. Each request to a path the app asks (``/api/v1/`` and :data:`MORE`) that a
test makes is compared with the description, and so is its answer: a path, a parameter, a status or a field that isn't
described fails the file (other fields are fine where the description says so), and so does a value of another type, or a
parameter the service looks for that nobody was told of.
"""

import json
import os
import re
import runpy
import sys
import threading
import urllib.parse

SPEC = os.path.join(os.path.dirname(__file__), "..", "beats", "openapi.json")
PREFIX = "/api/v1/"
MORE = re.compile(r"/api/(mixes/cover/[^/]+|tv/(add|claim|claimed))")  # what the app asks outside of it
SEEN_FILE = "BEATS_API_SEEN"  # the environment's name of the file run_all.py gathers the calls that were answered in
ANYWHERE = {"user", "tz", "server"}  # looked for in every request, whatever it's about
TYPES = {"object": dict, "array": list, "string": str, "boolean": bool, "null": type(None)}


class Description:
    def __init__(self, spec=None):
        if spec is None:
            with open(SPEC, encoding="utf-8") as f:
                spec = json.load(f)
        self.spec = spec

    def follow(self, node):
        """``node``, or what its ``$ref`` points to."""
        while isinstance(node, dict) and "$ref" in node:
            found = self.spec
            for part in node["$ref"][2:].split("/"):
                found = found[part]
            node = found
        return node

    def _is(self, value, kind):
        if kind == "integer":
            return isinstance(value, int) and not isinstance(value, bool)
        if kind == "number":
            return isinstance(value, (int, float)) and not isinstance(value, bool)
        return isinstance(value, TYPES[kind])

    def _parts(self, schema):
        """``schema`` with every ``allOf`` in it, each on its own."""
        schema = self.follow(schema)
        yield schema
        for each in schema.get("allOf", ()):
            yield from self._parts(each)

    def mismatches(self, value, schema, where=""):
        """What in ``value`` isn't as ``schema`` says, each as "where: what"."""
        parts = list(self._parts(schema))
        found = []
        for part in parts:
            for choice in ("oneOf", "anyOf"):
                if choice in part:
                    tried = [self.mismatches(value, each, where) for each in part[choice]]
                    if all(tried):
                        found += min(tried, key=len)
            kinds = part.get("type")
            if kinds and not any(self._is(value, k) for k in ([kinds] if isinstance(kinds, str) else kinds)):
                return found + [f"{where or 'the answer'}: {type(value).__name__}, described as {kinds}"]
            if "const" in part and value != part["const"]:
                found.append(f"{where}: not {part['const']!r}")
            if "enum" in part and value not in part["enum"]:
                found.append(f"{where}: {value!r} isn't one of those described")
            if isinstance(value, list) and not part.get("minItems", 0) <= len(value) <= part.get("maxItems", len(value)):
                found.append(f"{where or 'the answer'}: {len(value)} items, described as {part.get('minItems', 0)} to {part.get('maxItems', 'any')}")
            if isinstance(value, str) and len(value) > part.get("maxLength", len(value)):
                found.append(f"{where}: {len(value)} characters, described as {part['maxLength']} at most")
            if self._is(value, "number") and not part.get("minimum", value) <= value <= part.get("maximum", value):
                found.append(f"{where}: {value}, described as {part.get('minimum', 'any')} to {part.get('maximum', 'any')}")
        if isinstance(value, dict):
            named, others, open_to_any = {}, None, False
            for part in parts:
                for name, each in part.get("properties", {}).items():
                    named.setdefault(name, []).append(each)
                found += [f"{where}.{name}: missing" for name in part.get("required", ()) if name not in value]
                extra = part.get("additionalProperties")
                if isinstance(extra, dict):
                    others = extra
                open_to_any = open_to_any or extra is True
            choices = any(c in p for p in parts for c in ("oneOf", "anyOf"))
            for name, each in value.items():
                if name in named:  # by every part that names it, together
                    shape = named[name][0] if len(named[name]) == 1 else {"allOf": named[name]}
                    found += self.mismatches(each, shape, f"{where}.{name}")
                elif others is not None:
                    found += self.mismatches(each, others, f"{where}.*")
                elif not open_to_any and not choices:
                    found.append(f"{where}.{name}: not described")
        elif isinstance(value, list):
            items = [part["items"] for part in parts if "items" in part]
            if items:
                shape = items[0] if len(items) == 1 else {"allOf": items}
                for each in value:
                    found += self.mismatches(each, shape, f"{where}[]")
        return found

    def path_of(self, address):
        """The described path of ``address`` ("/api/mixes/cover/{key}" for a key's), or the address itself."""
        path = address.partition("?")[0]
        if path in self.spec["paths"]:
            return path
        for each in self.spec["paths"]:
            if "{" in each and re.fullmatch(re.sub(r"\\{[^}]*\\}", "[^/]+", re.escape(each)), path):
                return each
        return path

    def call(self, method, address):
        return self.spec["paths"].get(self.path_of(address), {}).get(method.lower())

    def query_names(self, call):
        return {p["name"] for p in map(self.follow, call.get("parameters", [])) if p["in"] == "query"}

    def query_mismatches(self, call, query):
        """What in ``query`` (``{name: [text]}``) isn't of the kind, or the size, its parameter is described with."""
        found = []
        for p in map(self.follow, call.get("parameters", [])):
            if p["in"] == "query":
                if p.get("required") and p["name"] not in query:
                    found.append(f"?{p['name']}: missing")
                for text in query.get(p["name"], ()):
                    found += self.mismatches(self.meant(text, p.get("schema", {})), p.get("schema", {}), f"?{p['name']}")
        return found

    def meant(self, text, schema):
        """A value from an address as its ``schema`` means it: a number or true/false where it's described as one."""
        kinds = {k for part in self._parts(schema) for k in ([part["type"]] if isinstance(part.get("type"), str) else part.get("type", ()))}
        if "boolean" in kinds and text in ("true", "false"):
            return text == "true"
        for kind, made in (("integer", int), ("number", float)):
            if kind in kinds:
                try:
                    return made(text)
                except ValueError:
                    pass
        return text

    def body_schema(self, call):
        return call.get("requestBody", {}).get("content", {}).get("application/json", {}).get("schema")

    def request(self, method, address, body=None, looked_for=(), looked_in_body=()):
        """What of a request the description doesn't name. ``looked_for`` and ``looked_in_body``: what the service
        looked for in its address and its body, sent or not."""
        call, path = self.call(method, address), self.path_of(address)
        if call is None:
            return [f"{method} {path}: not described"]
        query = urllib.parse.parse_qs(address.partition("?")[2], keep_blank_values=True)
        found = [f"?{n}: not described" for n in sorted({*query, *(set(looked_for) - ANYWHERE)} - self.query_names(call))]
        found += self.query_mismatches(call, query)
        shape = self.body_schema(call)
        if shape is not None:
            named = {n for part in self._parts(shape) for n in part.get("properties", {})}
            found += [f"body.{n}: looked for, not described" for n in sorted(set(looked_in_body) - ANYWHERE - named)]
            if body is UNREADABLE:
                found.append("body: its JSON can't be read")
            elif body is not None:
                found += self.mismatches(body, shape, "body")
            elif call["requestBody"].get("required"):
                found.append("body: missing")
        elif body:
            found.append("a body: not described")
        return [f"{method} {path} {f}" for f in found]

    def answer(self, method, address, status, body, kind="application/json"):
        """What of an answer isn't as described. ``body`` is what was sent, of the media type ``kind``."""
        call, path = self.call(method, address), self.path_of(address)
        if call is None:
            return []  # said by request()
        about = self.follow(call["responses"].get(str(int(status))))
        if about is None:
            return [f"{method} {path}: answers {int(status)}, not described"]
        kind, described = kind.partition(";")[0].strip(), about.get("content", {})
        if described and kind not in described:
            return [f"{method} {path} {int(status)}: {kind}, described as {' or '.join(sorted(described))}"]
        if isinstance(body, (str, bytes)):  # written out already: JSON, or a picture or a file
            if kind != "application/json" or not (body or described):
                return []
            try:
                body = json.loads(body)
            except ValueError:
                return [f"{method} {path} {int(status)}: its JSON can't be read"]
        shape = about.get("content", {}).get("application/json", {}).get("schema")
        if shape is None:
            return [f"{method} {path} {int(status)}: its JSON isn't described"]
        # As the app gets it: a tuple is a list, a number as a name is text.
        try:
            body = json.loads(json.dumps(body, allow_nan=False))
        except ValueError:
            return [f"{method} {path} {int(status)}: a number in it can't be written as JSON"]
        return [f"{method} {path} {int(status)} {f}" for f in self.mismatches(body, shape)]


UNREADABLE = object()  # a body that isn't JSON, or says null


class Kept:
    """A request's ``rfile`` that keeps what was read of it."""

    def __init__(self, file):
        self.file, self.data = file, b""

    def read(self, *args):
        self.data += (got := self.file.read(*args))
        return got

    def said(self):
        """What came, before the service makes an empty object of what isn't one; None when nothing was."""
        if not self.data:
            return None
        try:
            said = json.loads(self.data)
        except ValueError:
            return UNREADABLE
        return UNREADABLE if said is None else said


class Noted(dict):
    """A request's address or body as the service reads it, noting what it looks for."""

    def __init__(self, *args):
        super().__init__(*args)
        self.looked_for = set()
        self.said = None  # a body as it came (:meth:`Kept.said`)

    def get(self, name, default=None):
        self.looked_for.add(name)
        return super().get(name, default)


def ours(address):
    path = address.partition("?")[0]
    return path.startswith(PREFIX) or MORE.fullmatch(path) is not None


def watch(found, seen, description=None):
    """Puts a check between the service and its answers. What doesn't match goes into the set ``found``, each call that
    was answered with 200 into the set ``seen``."""
    from beats.http_answers import Answers

    description, lock = description or Description(), threading.Lock()
    send, read_body, read_query = Answers._send, Answers._body, Answers._query
    asked_query, asked_body = f"_asked_query_{id(found)}", f"_asked_body_{id(found)}"  # its own: one watch may be inside another

    def _query(self):
        setattr(self, asked_query, Noted(read_query(self)))
        return getattr(self, asked_query)

    def _body(self):
        file = self.rfile
        self.rfile = kept = Kept(file)
        try:
            body = Noted(read_body(self))
        finally:
            self.rfile = file
        body.said = kept.said()
        setattr(self, asked_body, body)
        return body

    def _send(self, status, body=b"", kind="application/json", headers=None):
        address = getattr(self, "path", "")
        asked, sent = self.__dict__.pop(asked_query, None), self.__dict__.pop(asked_body, None)
        if ours(address) and not (int(status) == 404 and description.call(self.command, address) is None):
            wrong = description.answer(self.command, address, status, body, kind)
            if int(status) == 200:  # a refused request may well be one that isn't described
                came = sent.said if sent is not None else None
                wrong += description.request(self.command, address, came, asked.looked_for if asked is not None else (),
                                             sent.looked_for if sent is not None else ())
            with lock:
                found.update(wrong)
                if int(status) == 200:
                    seen.add(f"{self.command} {description.path_of(address)}")
        return send(self, status, body, kind, headers)

    Answers._query, Answers._body, Answers._send = _query, _body, _send


def main():
    found, seen = set(), set()
    sys.argv = sys.argv[1:]
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
    watch(found, seen)
    code = 0
    try:
        runpy.run_path(sys.argv[0], run_name="__main__")
    except SystemExit as ended:
        code = ended.code
    if seen and os.environ.get(SEEN_FILE):
        with open(os.environ[SEEN_FILE], "a", encoding="utf-8") as f:
            f.write("".join(f"{each}\n" for each in sorted(seen)))
    if found:
        print("\nNot as beats/openapi.json describes it (change the description with the service):\n  "
              + "\n  ".join(sorted(found)), file=sys.stderr)
    sys.exit(code or (1 if found else 0))


if __name__ == "__main__":
    main()
