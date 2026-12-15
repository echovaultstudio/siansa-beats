"""A song's genres: what its sound says (:mod:`beats.style`, Discogs-EffNet or MAEST), weighed against its own genre
tags (0.103, issue #260).

Every sound genre is one of the model's 400 Discogs styles (``Electronic---Progressive Trance``). For the genres the
app browses (:func:`song_genres`, by the rules in :data:`DEFAULT_RULES`, set on the page):

- A song with genre tags keeps them. Of its tags that name a style or a family the sound knows, the ones its sound
  scores ``tag`` or more are its genres; when none of them is, all of them are (the sound never adds a genre of its
  own). Tags the sound can't hear (Christian, Comedy) always stay.
- A song without tags is in its best style when its sound scores it ``top`` or more, and in each of its next
  :data:`HEARD_RANK` best that score ``other`` or more.
- With ``tags`` off, every song goes by its sound alone, by that second rule.

What a mix knows of a song's sound (:func:`heard`, :data:`HEARD_MIN`) is unchanged: every style it scores 0.15 or
more among its three best, and always its best one.

Names are matched onto the styles, for tags and for what a radio is asked for: "Drum And Bass", "drum & bass" and
"DnB" are all ``Electronic---Drum n Bass``, "Electronic / Trance" names a genre and a style. :func:`agreement`
reports how often the sound agrees with the tags.

Plain Python.
"""

import math
import re

HEARD_MIN = 0.15  # what a mix knows of a song's sound: every style it scores this or more (and always its best one)
HEARD_RANK = 3  # …among its best this many; a family radio takes the best style only (1)

# The rules for the genres the app browses (0.103), each changeable on the page (:func:`rules_of`):
# top: the least a song without tags needs for its best style; other: for each of its next best (of HEARD_RANK);
# tag: the least the sound must score a tagged genre for it to count as heard; tags: whether the tags count at all.
DEFAULT_RULES = {"top": 0.3, "other": 0.5, "tag": 0.3, "tags": True}

# Other names for the same thing, after normalising (lower case, "&" as "and", only letters and digits).
ALIASES = {
    "drumandbass": "drumnbass", "dnb": "drumnbass", "dandb": "drumnbass", "drumbass": "drumnbass",
    "jungledrumandbass": "jungle", "hiphoprap": "hiphop", "rap": "hiphop", "rnb": "rhythmandblues",
    "randb": "rhythmandblues", "electronica": "electronic", "edm": "electronic", "dance": "electronic",
    "2step": "ukgarage", "psychedelictrance": "psytrance", "upliftingtrance": "trance", "vocaltrance": "trance",
    "liquidfunk": "drumnbass", "liquiddrumandbass": "drumnbass", "neurofunk": "drumnbass", "indie": "indierock",
    "alternative": "alternativerock", "altrock": "alternativerock", "metal": "heavymetal",
    "singersongwriter": "folk", "rocknroll": "rockandroll", "classic": "classical", "countrymusic": "country",
    "ambientmusic": "ambient", "chillout": "downtempo", "chill": "downtempo",
}

SEPARATORS = "/;|"  # and a comma, unless it stands inside brackets: "Rock (Hard, Heavy)" is one genre


def key(name):
    """The name as letters and digits only, "&" read as "and" (so "Drum & Bass" and "Drum and Bass" agree)."""
    text = (name or "").lower().replace("&", " and ").replace("'n'", "n").replace("’n’", "n")
    plain = re.sub(r"[^a-z0-9]", "", text)
    return ALIASES.get(plain, plain)


def parts(tag):
    """The genres one tag names: "Electronic / Trance" is two, "Drum And Bass; Liquid Funk" two."""
    tag = tag or ""
    # Read once from the end, so each comma knows whether the next bracket after it closes one (it's inside) or not: a
    # pattern asking that of every comma read the rest of the tag again each time.
    cuts, bracket = [], ""
    for at in range(len(tag) - 1, -1, -1):
        letter = tag[at]
        if letter in SEPARATORS or (letter == "," and bracket != ")"):
            cuts.append(at)
        elif letter in "()":
            bracket = letter
    found, start = [], 0
    for at in reversed(cuts):
        found.append(tag[start:at].rstrip() if start == 0 else tag[start:at].strip())
        start = at + 1
    found.append(tag[start:] if start == 0 else tag[start:].lstrip())
    return [p for p in found if p.strip()]


class Taxonomy:
    """The model's styles, findable by a style's or a genre's name."""

    def __init__(self, labels):
        self.labels = list(labels)
        self.by_style, self.by_genre = {}, {}
        for label in self.labels:
            genre, _, style = label.partition("---")
            self.by_style.setdefault(key(style or genre), []).append(label)
            self.by_genre.setdefault(key(genre), []).append(label)

    def genre_size(self, genre):
        """How many styles a genre has: Electronic's many make it the likelier home of a name shared with another."""
        return len(self.by_genre.get(key(genre), []))

    def match(self, tag):
        """``(styles, genres)``: the labels a tag names as a style, and the genres (families) it names. A style name
        under two genres (Electro: Electronic and Hip Hop) gives both."""
        styles, genres = set(), set()
        for part in parts(tag):
            k = key(part)
            if k in self.by_style:
                styles.update(self.by_style[k])
            if k in self.by_genre:
                genres.add(self.by_genre[k][0].partition("---")[0])
        return styles, genres


def heard(ranked, minimum=HEARD_MIN, rank=HEARD_RANK):
    """The genres of a song whose sound gave ``ranked`` (``[(label, score)]``, best first): every style at
    ``minimum`` or more among its ``rank`` best, and always the best one."""
    ranked = sorted(ranked or [], key=lambda p: -p[1])
    return [p for i, p in enumerate(ranked) if (p[1] >= minimum and i < rank) or p[1] == ranked[0][1]]


def target(taxonomy, name):
    """What a radio for ``name`` (a tag as the app shows it: "Trance", "Electronic / Trance") plays: ``(styles,
    genres)``. The most precise wins: a name with a style is that style, one that is only a genre is the genre."""
    styles, genres = taxonomy.match(name)
    if styles and genres:  # "Hip Hop / Electro": the Electro of Hip Hop, not Electronic's too
        within = {s for s in styles if s.partition("---")[0] in genres}
        styles = within or styles
    return (styles, set()) if styles else (set(), genres)


def agreement(rows):
    """How often the sound agrees with the tags, over songs with both: ``{"songs", "style", "family"}``, the shares
    whose tagged style is in the sound's top 3, and whose tagged genre is the sound's top genre. ``rows``:
    ``[(sound ranked [(label, score)], taxonomy.match(tags) result)]``."""
    songs = style_hits = family_hits = with_style = 0
    for ranked, (styles, genres) in rows:
        if not ranked or not (styles or genres):
            continue
        songs += 1
        if styles:
            with_style += 1
            if styles & {label for label, _ in ranked[:3]}:
                style_hits += 1
        tagged = genres | {s.partition("---")[0] for s in styles}
        if ranked[0][0].partition("---")[0] in tagged:
            family_hits += 1
    return {"songs": songs, "style": round(style_hits / with_style, 3) if with_style else None,
            "family": round(family_hits / songs, 3) if songs else None}


def rules_of(given):
    """The rules for the genres the app browses, from what was saved or sent (``None``: the defaults): each score
    between 0 and 1, anything missing or unreadable at its default."""
    out, given = dict(DEFAULT_RULES), given if isinstance(given, dict) else {}
    for name in ("top", "other", "tag"):
        try:
            value = float(given.get(name, out[name]))
        except (TypeError, ValueError):
            continue
        if not math.isnan(value):
            out[name] = round(min(1.0, max(0.0, value)), 3)
    if isinstance(given.get("tags"), bool):
        out["tags"] = given["tags"]
    return out


def sound_genres(ranked, rules=None):
    """The genres a song's sound alone gives it (``ranked``: ``[(label, score)]``) by ``rules``: its best style at
    ``top`` or more, and each of its next best (of :data:`HEARD_RANK`) at ``other`` or more. ``[(label, score)]``."""
    rules = rules or DEFAULT_RULES
    ranked = sorted(ranked or [], key=lambda p: -p[1])
    return [p for i, p in enumerate(ranked[:HEARD_RANK]) if p[1] >= (rules["top"] if i == 0 else rules["other"])]


def tag_genre(taxonomy, part, scores):
    """What one tag (one part of one: :func:`parts`) is as a browsable genre, and how much the sound hears it:
    ``(id, score)``. ``id``: a style's label (``Electronic---House``), a family's name (``Hip Hop``), or ``None`` for a
    tag the sound can't hear. ``scores``: ``{label: score}`` of the song's sound. A style name under two families
    (Electro) is the one the sound scores higher."""
    styles, families = target(taxonomy, part)
    if styles:
        best = max(sorted(styles), key=lambda s: (scores.get(s, 0.0), taxonomy.genre_size(s.partition("---")[0])))
        return best, scores.get(best, 0.0)
    if families:
        family = sorted(families)[0]
        return family, max((v for label, v in scores.items() if label.partition("---")[0] == family), default=0.0)
    return None, 0.0


def song_genres(taxonomy, ranked, tags, rules=None):
    """The genres a song is browsed under, by ``rules`` (see the module): ``[(id, name, score)]``. ``id``: a style's
    label, a family's name, or ``"#"`` and :func:`key` of a tag the sound can't hear; ``name``: how it reads (the tag
    as written for those); ``score``: what the sound gives it (0 for those). ``ranked``: the sound's ``[(label,
    score)]``; ``tags``: the song's genre tags as written."""
    rules = rules or DEFAULT_RULES
    found = [p for tag in (tags or []) for p in parts(tag) if key(p)] if rules["tags"] else []
    if not found:
        return [(label, label.partition("---")[2] or label, v) for label, v in sound_genres(ranked, rules)]
    scores = {}
    for label, v in ranked or []:
        scores[label] = max(v, scores.get(label, 0.0))
    deaf, known = [], []
    for part in found:
        gid, v = tag_genre(taxonomy, part, scores)
        if gid is None:
            deaf.append(("#" + key(part), part.strip(), 0.0))
        else:
            known.append((gid, gid.partition("---")[2] or gid, v))
    chosen = [g for g in known if g[2] >= rules["tag"]] or known
    # A family a chosen style already names ("Electronic / Trance") adds nothing beside it.
    within = {gid.partition("---")[0] for gid, _, _ in chosen if "---" in gid}
    out, seen = [], set()
    for g in deaf + [g for g in chosen if "---" in g[0] or g[0] not in within]:
        if g[0] not in seen:
            seen.add(g[0])
            out.append(g)
    return out
