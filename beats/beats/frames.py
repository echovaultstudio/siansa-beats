"""An animated picture's first frame, without the rest of it (0.101).

A cover can be an animated picture of a hundred megabytes and more (the owner's library has one of 139 MB), and
Navidrome gives an animated WebP or PNG as it is, whatever size is asked for. Only its first frame is ever shown here,
and that frame stands at the start of the file. So the download stops once the first frame is in: :func:`first` reads
just far enough, and gives the frame back as a still picture of its own (the 139 MB aren't fetched, held in memory or
decoded). Anything it doesn't know, or can't follow, is left to be read whole as before.
"""

import struct

PNG = b"\x89PNG\r\n\x1a\n"
PNG_END = b"\x00\x00\x00\x00IEND\xaeB`\x82"
MOST_FRAME = 8 * 1024 * 1024  # a first frame is never bigger than a still picture may be: past this, read it whole
MOST_PICTURE = 256 * 1024 * 1024  # a picture read whole is never bigger than this (beats.art's MOST_ANIMATED)


class Reader:
    """What was read of an answer so far, and more of it on demand."""

    def __init__(self, read):
        self._read, self.data, self.ended = read, b"", False

    def upto(self, size):
        """Whether the first ``size`` bytes are in (False when the answer ends before them)."""
        while len(self.data) < size and not self.ended:
            more = self._read(min(1 << 16, max(size - len(self.data), 1 << 12)))
            if not more:
                self.ended = True
                break
            self.data += more
        return len(self.data) >= size

    def rest(self, most):
        """Everything: what was read and what's left, no further than ``most`` bytes (one more, to tell it's too big)."""
        while not self.ended and len(self.data) <= most:
            more = self._read(1 << 20)
            if not more:
                self.ended = True
                break
            self.data += more
        return self.data


def _webp(reader):
    """An animated WebP's first frame as a still WebP, or None. ``RIFF size WEBP``, then chunks (name, size, payload,
    padded to an even length): ``VP8X`` whose flags say animation, then ``ANMF`` for each frame, holding the frame's
    place and size and its own picture chunks (``ALPH`` and ``VP8``, or ``VP8L``)."""
    if not reader.upto(30) or reader.data[:4] != b"RIFF" or reader.data[8:12] != b"WEBP":
        return None
    if reader.data[12:16] != b"VP8X" or not reader.data[20] & 0x02:
        return None  # a still picture, or one without the header an animation has
    at = 12
    while at + 8 <= MOST_FRAME:
        if not reader.upto(at + 8):
            return None
        name, size = reader.data[at:at + 4], struct.unpack("<I", reader.data[at + 4:at + 8])[0]
        end = at + 8 + size
        if name == b"ANMF":
            if size < 16 or end > MOST_FRAME or not reader.upto(end):
                return None
            frame = reader.data[at + 8:end]
            if frame[:6] != bytes(6) or frame[6:12] != reader.data[24:30]:
                return None  # a first frame that's only a corner of the picture: read whole and put together as before
            width, height, inside = frame[6:9], frame[9:12], frame[16:]  # each one less than it is, as VP8X says it
            chunks, alpha, spot = b"", False, 0
            while spot + 8 <= len(inside):
                kind, length = inside[spot:spot + 4], struct.unpack("<I", inside[spot + 4:spot + 8])[0]
                whole = inside[spot:spot + 8 + length + (length & 1)]
                if kind in (b"ALPH", b"VP8 ", b"VP8L"):
                    chunks += whole + (b"\x00" if len(whole) & 1 else b"")
                    alpha = alpha or kind == b"ALPH"
                spot += 8 + length + (length & 1)
            if b"VP8" not in chunks:
                return None
            head = b"VP8X" + struct.pack("<I", 10) + bytes([0x10 if alpha else 0, 0, 0, 0]) + width + height
            body = b"WEBP" + head + chunks
            return b"RIFF" + struct.pack("<I", len(body)) + body, "image/webp"
        at = end + (size & 1)
    return None


def _png(reader):
    """An animated PNG's first picture as a still PNG, or None. After the signature come chunks (length, name, data,
    check): ``acTL`` before the first ``IDAT`` says it's animated, and the ``IDAT`` chunks are the picture every
    reader shows. Those are kept, the animation's own chunks left out, and the file is ended there."""
    if not reader.upto(len(PNG) + 8) or reader.data[:len(PNG)] != PNG:
        return None
    at, kept, animated, drawn = len(PNG), PNG, False, False
    while at + 8 <= MOST_FRAME:
        if not reader.upto(at + 8):
            return None
        size, name = struct.unpack(">I", reader.data[at:at + 4])[0], reader.data[at + 4:at + 8]
        end = at + 12 + size
        if name != b"IDAT" and drawn:
            return (kept + PNG_END, "image/png") if animated else None
        if name == b"IEND" or (name == b"IDAT" and not animated):
            return None  # an ordinary picture: read whole as before
        if end > MOST_FRAME or not reader.upto(end):
            return None
        if name == b"acTL":
            animated = True
        elif name not in (b"fcTL", b"fdAT"):
            kept += reader.data[at:end]
            drawn = drawn or name == b"IDAT"
        at = end
    return None


def first(reader):
    """``(bytes, content type)`` of the first frame of the animated picture ``reader`` is reading, as a still picture
    of its own, having read no further than that frame; None for any other picture, or one this can't follow (what
    was read stays in ``reader``, to go on from)."""
    try:
        return _webp(reader) or _png(reader)
    except (struct.error, IndexError):
        return None
