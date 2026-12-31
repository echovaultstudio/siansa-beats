"""The guides in docs/, as the forum shows them (docs/forum.json): every page is listed, links between pages lead
somewhere, and none is longer than a forum post can be."""
import json
import os
import re
import unittest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
LONGEST = 32000  # characters in a forum post


def read(path):
    with open(os.path.join(ROOT, path), encoding="utf-8") as f:
        return f.read()


def anchors(text):
    """A page's headings as GitHub names them in an address."""
    heads = re.findall(r"^#+ (.*)", re.sub(r"^```.*?^```", "", text, flags=re.S | re.M), re.M)
    names = [re.sub(r"[^\w\- ]", "", re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", h).lower()).replace(" ", "-") for h in heads]
    taken = set()
    for name in names:
        slug, again = name, 0
        while slug in taken:
            again += 1
            slug = f"{name}-{again}"
        taken.add(slug)
    return taken


class Guides(unittest.TestCase):
    def setUp(self):
        self.forum = json.loads(read("docs/forum.json"))
        self.pages = [p for s in self.forum["sections"] for p in s["pages"]]
        self.here = [p["file"] for p in self.pages if p.get("repo") is None]

    def test_every_page_is_listed_once(self):
        listed = self.here + self.forum["not_published"]
        self.assertEqual(sorted(set(listed)), sorted(listed))
        there = {f"docs/{f}" for f in os.listdir(os.path.join(ROOT, "docs")) if f.endswith(".md")}
        self.assertEqual(there | {"navidrome-plugin/README.md"}, set(listed), "list every page in docs/forum.json")

    def test_the_menu_is_whole(self):
        ids = [p["id"] for p in self.pages]
        self.assertEqual(sorted(set(ids)), sorted(ids))
        for p in self.pages:
            self.assertRegex(p["id"], r"^beats(-[a-z]+)*$")
            self.assertTrue(p["title"] and p["short"], p["id"])

    def test_no_page_is_longer_than_a_forum_post(self):
        for path in self.here:
            self.assertLess(len(read(path)), LONGEST, f"{path}: split it")

    def test_only_what_the_forum_copy_understands(self):
        for path in self.here:
            text = read(path)
            self.assertNotRegex(text, r"(?m)^\s*(````|~~~)", f"{path}: a block of code is between lines of three backticks")
            self.assertNotRegex(text, r"\]\([^)\s]+\s+[\"'(]", f"{path}: a link has no title of its own")

    def test_links_between_pages_lead_somewhere(self):
        for path in self.here + self.forum["not_published"] + ["README.md", "beats/README.md"]:
            for target, anchor in re.findall(r"\]\((?!https?:|mailto:)([^)#\s]*)#?([^)\s]*)\)", read(path)):
                to = os.path.normpath(os.path.join(os.path.dirname(path), target)) if target else path
                self.assertTrue(os.path.exists(os.path.join(ROOT, to)), f"{path}: {target}")
                if anchor and to.endswith(".md"):
                    self.assertIn(anchor, anchors(read(to)), f"{path}: {target}#{anchor}")


if __name__ == "__main__":
    unittest.main()
