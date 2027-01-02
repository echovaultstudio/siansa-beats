"""The pages' letters: Poppins (SIL Open Font License 1.1, beats/fonts/OFL-poppins.txt), made small for a browser.

Each weight is cut down to its Latin letters, and given digits of one width (the font has none of its own): the pages ask
for those with font-variant-numeric: tabular-nums wherever numbers stand in a column or count up.

    pip install fonttools brotli
    python3 brand/poppins.py <folder with poppins_regular.ttf …> beats/static/fonts

The .ttf files are the ones in the Siansa app (app/src/main/res/font/), from https://github.com/itfoundry/Poppins.
"""
import os
import sys

from fontTools.feaLib.builder import addOpenTypeFeaturesFromString
from fontTools.subset import Options, Subsetter
from fontTools.ttLib import TTFont
from fontTools.ttLib.tables._g_l_y_f import Glyph, GlyphComponent

WEIGHTS = {"regular": 400, "medium": 500, "semibold": 600, "bold": 700, "extrabold": 800}


def one_width(font):
    """Gives ``font`` a second set of digits, each in the middle of the widest one's width, under the tnum feature."""
    glyphs, widths, names = font["glyf"], font["hmtx"], font.getBestCmap()
    digits = [names[ord(d)] for d in "0123456789"]
    widest = max(widths[d][0] for d in digits)
    for digit in digits:
        width, left = widths[digit]
        part = GlyphComponent()
        part.glyphName, part.x, part.y, part.flags = digit, (widest - width) // 2, 0, 0x4  # 0x4: round to the grid
        same = Glyph()
        same.numberOfContours, same.components = -1, [part]
        glyphs[digit + ".tnum"] = same
        widths[digit + ".tnum"] = (widest, left + part.x)
        same.recalcBounds(glyphs)
    rules = " ".join(f"sub {d} by {d}.tnum;" for d in digits)
    addOpenTypeFeaturesFromString(font, f"languagesystem DFLT dflt; languagesystem latn dflt; feature tnum {{ {rules} }} tnum;",
                                  tables=["GSUB"])


def main(source, out):
    for name, weight in WEIGHTS.items():
        font = TTFont(os.path.join(source, f"poppins_{name}.ttf"), recalcTimestamp=False)
        options = Options()
        options.layout_features = ["kern", "mark", "mkmk", "ccmp", "locl"]
        options.hinting = False
        options.name_IDs = ["*"]  # the copyright and the licence stay in the file
        cut = Subsetter(options)
        # Every letter but the Devanagari ones, which a browser then takes from the device.
        cut.populate(unicodes=[c for c in font.getBestCmap() if not (0x900 <= c <= 0x97F or 0x1CD0 <= c <= 0x1CFF or 0xA8E0 <= c <= 0xA8FF)])
        cut.subset(font)
        one_width(font)
        font.flavor = "woff2"
        # A tool run by hand: it writes where the one running it says, under their own account.
        font.save(os.path.join(out, f"poppins-{weight}.woff2"))  # NOSONAR


if __name__ == "__main__":
    main(*sys.argv[1:3])
