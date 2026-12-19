"""Original grid-skeleton display face. Marching squares produces closed quadratic outlines."""
from __future__ import annotations

import hashlib
import math
import re
import unicodedata
from io import BytesIO

from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen


# Rows run from cap height downwards. An extra eighth or ninth row is a descender.
# A set bit is a skeleton node. Different widths preserve narrow and wide letters.
_DRAWINGS = """
A .###. #...# #...# ##### #...# #...# #...#
B ####. #...# #...# ####. #...# #...# ####.
C .#### #.... #.... #.... #.... #.... .####
D ####. #...# #...# #...# #...# #...# ####.
E ##### #.... #.... ####. #.... #.... #####
F ##### #.... #.... ####. #.... #.... #....
G .#### #.... #.... #.### #...# #...# .###.
H #...# #...# #...# ##### #...# #...# #...#
I ### .#. .#. .#. .#. .#. ###
J ..### ...#. ...#. ...#. ...#. #..#. .##..
K #...# #..#. #.#.. ##... #.#.. #..#. #...#
L #.... #.... #.... #.... #.... #.... #####
M #.....# ##...## #.#.#.# #..#..# #.....# #.....# #.....#
N #...# ##..# ##..# #.#.# #..## #..## #...#
O .###. #...# #...# #...# #...# #...# .###.
P ####. #...# #...# ####. #.... #.... #....
Q .###. #...# #...# #...# #.#.# #..#. .##.# ....#
R ####. #...# #...# ####. #.#.. #..#. #...#
S .#### #.... #.... .###. ....# ....# ####.
T ##### ..#.. ..#.. ..#.. ..#.. ..#.. ..#..
U #...# #...# #...# #...# #...# #...# .###.
V #...# #...# #...# #...# #...# .#.#. ..#..
W #.....# #.....# #.....# #..#..# #.#.#.# ##...## #.....#
X #...# #...# .#.#. ..#.. .#.#. #...# #...#
Y #...# #...# .#.#. ..#.. ..#.. ..#.. ..#..
Z ##### ....# ...#. ..#.. .#... #.... #####
Б ##### #.... #.... ####. #...# #...# ####.
Г #### #... #... #... #... #... #...
Д ..### ..#.# ..#.# .#..# .#..# .#..# ###### #....#
Ж #..#..# #..#..# .#.#.#. ..###.. .#.#.#. #..#..# #..#..#
З ####. ....# ....# .###. ....# ....# ####.
И #...# #...# #..## #.#.# ##..# #...# #...#
Й .#.#. ..#.. ..... #...# #..## #.#.# ##..# #...#
Л ..### ..#.# ..#.# ..#.# .#..# .#..# #...#
П ##### #...# #...# #...# #...# #...# #...#
У #...# #...# .#..# ..#.# ...#. ..#.. ##...
Ф ...#... .#####. #..#..# #..#..# #..#..# .#####. ...#...
Ц #...#. #...#. #...#. #...#. #...#. #...#. ###### .....#
Ч #...# #...# #...# .#### ....# ....# ....#
Ш #..#..# #..#..# #..#..# #..#..# #..#..# #..#..# #######
Щ #..#..#. #..#..#. #..#..#. #..#..#. #..#..#. #..#..#. ######## .......#
Ъ ###... ..#... ..#... ..###. ..#..# ..#..# ..###.
Ы #.....# #.....# #.....# ####..# #...#.# #...#.# ####..#
Ь #.... #.... #.... ####. #...# #...# ####.
Э ####. ....# ....# .#### ....# ....# ####.
Ю #..###. #.#...# #.#...# ###...# #.#...# #.#...# #..###.
Я .#### #...# #...# .#### ..#.# .#..# #...#
a ..... ..... .###. ....# .#### #...# .####
b #.... #.... ####. #...# #...# #...# ####.
c .... .... .### #... #... #... .###
d ....# ....# .#### #...# #...# #...# .####
e ..... ..... .###. #...# ##### #.... .####
f ..## .#.. .#.. ###. .#.. .#.. .#..
g ..... ..... .#### #...# #...# #...# .#### ....# .###.
h #.... #.... ####. #...# #...# #...# #...#
i # . . # # # #
j ..# ... ... ..# ..# ..# ..# ..# ##.
k #... #... #..# #.#. ##.. #.#. #..#
l ##. .#. .#. .#. .#. .#. .##
m ....... ....... ##..##. #.##..# #..#..# #..#..# #..#..#
n ..... ..... ####. #...# #...# #...# #...#
o ..... ..... .###. #...# #...# #...# .###.
p ..... ..... ####. #...# #...# #...# ####. #.... #....
q ..... ..... .#### #...# #...# #...# .#### ....# ....#
r .... .... #.## ##.. #... #... #...
s .... .... .### #... .##. ...# ###.
t .#.. .#.. ###. .#.. .#.. .#.. ..##
u ..... ..... #...# #...# #...# #...# .####
v ..... ..... #...# #...# #...# .#.#. ..#..
w ....... ....... #.....# #.....# #..#..# #.#.#.# .#...#.
x ..... ..... #...# .#.#. ..#.. .#.#. #...#
y ..... ..... #...# #...# #...# #...# .#### ....# .###.
z .... .... #### ...# ..#. .#.. ####
б ...## .##.. #.... ####. #...# #...# .###.
в .... .... ###. #..# ###. #..# ###.
г .... .... #### #... #... #... #...
д ..... ..... ..### ..#.# .#..# .#..# ###### #....#
ж ....... ....... #..#..# .#.#.#. ..###.. .#.#.#. #..#..#
з .... .... ###. ...# .##. ...# ###.
и ..... ..... #...# #..## #.#.# ##..# #...#
й .#.#. ..#.. ..... #...# #..## #.#.# ##..#
к ..... ..... #...# #..#. ###.. #..#. #...#
л ..... ..... ..### ..#.# .#..# .#..# #...#
м ....... ....... ##...## #.#.#.# #..#..# #.....# #.....#
н ..... ..... #...# #...# ##### #...# #...#
п ..... ..... ##### #...# #...# #...# #...#
т ..... ..... ##### ..#.. ..#.. ..#.. ..#..
ф ..#.. ..#.. .###. #.#.# #.#.# #.#.# .###. ..#.. ..#..
ц ...... ...... #...#. #...#. #...#. #...#. ###### .....#
ч ..... ..... #...# #...# .#### ....# ....#
ш ....... ....... #..#..# #..#..# #..#..# #..#..# #######
щ ........ ........ #..#..#. #..#..#. #..#..#. #..#..#. ######## .......#
ъ ...... ...... ###... ..#... ..###. ..#..# ..###.
ы ....... ....... #.....# #.....# ###...# #..#..# ###...#
ь .... .... #... #... ###. #..# ###.
э .... .... ###. ...# .### ...# ###.
ю ....... ....... #..###. #.#...# ###...# #.#...# #..###.
я ..... ..... .#### #...# .#### ..#.# .#..#
0 .###. #...# #..## #.#.# ##..# #...# .###.
1 ..#.. .##.. ..#.. ..#.. ..#.. ..#.. .###.
2 .###. #...# ....# ...#. ..#.. .#... #####
3 ####. ....# ....# .###. ....# ....# ####.
4 ...#. ..##. .#.#. #..#. ##### ...#. ...#.
5 ##### #.... #.... ####. ....# ....# ####.
6 .###. #.... #.... ####. #...# #...# .###.
7 ##### ....# ...#. ..#.. ..#.. .#... .#...
8 .###. #...# #...# .###. #...# #...# .###.
9 .###. #...# #...# .#### ....# ....# .###.
. . . . . . . #
, .. .. .. .. .. .. .# #.
: . . # . . # .
; .. .. .# .. .. .# #.
! # # # # # . #
? .###. #...# ....# ...#. ..#.. ..... ..#..
- ... ... ... ### ... ... ...
– ..... ..... ..... ##### ..... ..... .....
— ....... ....... ....... ####### ....... ....... .......
_ ..... ..... ..... ..... ..... ..... #####
+ ..... ..... ..#.. ##### ..#.. ..... .....
= ..... ..... ##### ..... ##### ..... .....
× ..... ..... #...# .#.#. ..#.. .#.#. #...#
÷ ..... ..#.. ..... ##### ..... ..#.. .....
( ..# .#. #.. #.. #.. .#. ..#
) #.. .#. ..# ..# ..# .#. #..
[ ### #.. #.. #.. #.. #.. ###
] ### ..# ..# ..# ..# ..# ###
{ ..## .#.. .#.. #... .#.. .#.. ..##
} ##.. ..#. ..#. ...# ..#. ..#. ##..
« ...... ...... ..#..# .#..#. #..#.. .#..#. ..#..#
» ...... ...... #..#.. .#..#. ..#..# .#..#. #..#..
“ .#..# #..#. #..#. ..... ..... ..... .....
” .#..# .#..# #..#. ..... ..... ..... .....
' # # . . . . .
" #.# #.# ... ... ... ... ...
/ ....# ....# ...#. ..#.. .#... #.... #....
| # # # # # # #
< .... ...# ..#. .#.. ..#. ...# ....
> .... #... .#.. ..#. .#.. #... ....
* ..... ..#.. #.#.# .###. .#.#. ..... .....
& .##.. #..#. #.#.. .#... #.#.# #..#. .##.#
@ .####. #....# #.##.# #.#.## #.###. #..... .####.
# .#.#. .#.#. ##### .#.#. ##### .#.#. .#.#.
% ##..# ##..# ...#. ..#.. .#... #..## #..##
₽ .###. .#..# .#..# .###. .#... ###.. .#...
$ ..#.. .#### #.#.. .###. ..#.# ####. ..#..
€ ..### .#... ####. .#... ####. .#... ..###
№ #..#.... ##.#.##. ##.#.#.# #.##.##. #.##.... #..#.### #..#....
^ ..#.. .#.#. #...# ..... ..... ..... .....
~ ..... ..... ..... .#..# #.##. ..... .....
` #. .# .. .. .. .. ..
° .#. #.# .#. ... ... ... ...
… ..... ..... ..... ..... ..... ..... #.#.#
· . . . # . . .
• ... ... .#. ### .#. ... ...
"""


def _alphabet():
    alphabet = {}
    for line in _DRAWINGS.strip().splitlines():
        symbol, *rows = line.split()
        alphabet[symbol] = rows
    for symbol, base in zip("АВЕКМНОРСТХаеорсух", "ABEKMHOPCTXaeopcyx"):
        alphabet[symbol] = alphabet[base]
    alphabet["Ё"] = [".#.#.", ".....", *alphabet["E"]]
    alphabet["ё"] = [".#.#.", ".....", *alphabet["e"][2:]]
    alphabet["Й"] = [".#.#.", "..#..", ".....", *alphabet["И"]]
    alphabet["й"] = [".#.#.", "..#..", ".....", *alphabet["и"][2:]]
    alphabet["\\"] = [row[::-1] for row in alphabet["/"]]
    alphabet.update({"‘": [".#", "#.", "#."], "’": [".#", ".#", "#."],
                     "−": alphabet["-"], " ": ["..."], "\u00a0": ["..."]})
    return alphabet


ALPHABET = _alphabet()
# Corners are numbered anticlockwise from the bottom left. Directed segments keep
# black on the right, including where two diagonally adjacent skeleton nodes meet.
_SEGMENTS = (
    "", "LB", "BR", "LR", "RT", "RBLT", "BT", "LT",
    "TL", "TB", "BLTR", "TR", "RL", "RB", "BL", "",
)


def _contours(nodes, radius):
    if not nodes:
        return
    cells = {(x - dx, y - dy) for x, y in nodes for dx, dy in ((0, 0), (1, 0), (1, 1), (0, 1))}
    edges = {}
    for x, y in sorted(cells):
        bl, br, tr, tl = ((x, y) in nodes, (x+1, y) in nodes,
                          (x+1, y+1) in nodes, (x, y+1) in nodes)
        mask = bl + 2 * br + 4 * tr + 8 * tl
        sides = _SEGMENTS[mask]
        px, py = x * 100, y * 100
        crossing = {
            "B": (px + (radius if bl else 100-radius), py),
            "R": (px + 100, py + (radius if br else 100-radius)),
            "T": (px + (radius if tl else 100-radius), py + 100),
            "L": (px, py + (radius if bl else 100-radius)),
        }
        for first, last in zip(sides[::2], sides[1::2]):
            edges[crossing[first]] = crossing[last]
    while edges:
        start = current = next(iter(edges))
        loop = []
        while True:
            loop.append(current)
            current = edges.pop(current)
            if current == start:
                break
        # Remove points on straight sections so corner rounding has a stable radius.
        yield [b for a, b, c in zip(loop[-1:] + loop[:-1], loop, loop[1:] + loop[:1])
               if (b[0]-a[0])*(c[1]-b[1]) != (b[1]-a[1])*(c[0]-b[0])]


def _towards(a, b, distance):
    dx, dy = b[0] - a[0], b[1] - a[1]
    factor = min(0.45, distance / math.hypot(dx, dy))
    return a[0] + factor * dx, a[1] + factor * dy


def _glyph(rows, params, top=650):
    radius = round(28 + (params["weight"] - 300) * 34 / 500)
    nodes = {(x, -y) for y, row in enumerate(rows) for x, char in enumerate(row) if char == "#"}
    width = params["width"] / 100
    shear = math.tan(math.radians(params["slant"]))
    rounding = params["roundness"] * 57
    pen = TTGlyphPen(None)

    def transform(point):
        x, y = point
        return round((x + 90) * width + (y + top) * shear), round(y + top)

    for contour in _contours(nodes, radius):
        if not rounding:
            pen.moveTo(transform(contour[0]))
            for corner in contour[1:]:
                pen.lineTo(transform(corner))
        else:
            for i, corner in enumerate(contour):
                entry = _towards(corner, contour[i-1], rounding)
                exit_point = _towards(corner, contour[(i+1) % len(contour)], rounding)
                if i == 0:
                    pen.moveTo(transform(entry))
                else:
                    pen.lineTo(transform(entry))
                pen.qCurveTo(transform(corner), transform(exit_point))
        pen.closePath()
    advance = round((max(map(len, rows)) * 100 + 80) * width + params["tracking"])
    glyph = pen.glyph()
    glyph.recalcBounds(None)
    return glyph, (advance, glyph.xMin if glyph.numberOfContours else 0)


def generate(params=None):
    """Build a standalone TrueType face from an original skeleton alphabet."""
    options = {"weight": 500, "width": 100, "tracking": 0, "slant": 0, "roundness": 0.35,
               "name": "Litera Grid"}
    options.update(params or {})
    for key, lower, upper in (("weight", 300, 800), ("width", 75, 125), ("tracking", -35, 100),
                              ("slant", -12, 12), ("roundness", 0, 1)):
        try:
            options[key] = float(options[key])
        except (TypeError, ValueError) as error:
            raise ValueError(f"Некорректное значение {key}") from error
        if not lower <= options[key] <= upper:
            raise ValueError(f"{key} вне диапазона {lower}…{upper}")
    family = options["name"]
    if not isinstance(family, str) or not family.strip() or len(family) > 60 or any(
            unicodedata.category(c).startswith("C") for c in family):
        raise ValueError("Введите название шрифта длиной от 1 до 60 символов")
    family = family.strip()
    cmap = {ord(char): f"uni{ord(char):04X}" for char in sorted(ALPHABET)}
    order = [".notdef", *cmap.values()]
    glyphs, metrics = {}, {}
    glyphs[".notdef"], metrics[".notdef"] = _glyph(["####", "#..#", "#..#", "#..#", "#..#", "#..#", "####"], options)
    for codepoint, glyph_id in cmap.items():
        char = chr(codepoint)
        # Keep the base letter on its usual baseline under the diacritic.
        top = {"Ё": 850, "Й": 950, "й": 750}.get(char, 650)
        glyphs[glyph_id], metrics[glyph_id] = _glyph(ALPHABET[char], options, top)
    builder = FontBuilder(1000, isTTF=True)
    builder.setupGlyphOrder(order)
    builder.setupCharacterMap(cmap)
    builder.setupGlyf(glyphs)
    builder.setupHorizontalMetrics(metrics)
    builder.setupHorizontalHeader(ascent=1040, descent=-240, lineGap=20)
    weight = round(options["weight"])
    tilted = bool(options["slant"])
    bold = weight >= 700
    style = ("Bold Italic" if tilted else "Bold") if bold else ("Italic" if tilted else "Regular")
    fingerprint = hashlib.sha256(repr((family, *(options[k] for k in ("weight", "width", "tracking", "slant", "roundness")))).encode()).hexdigest()[:10]
    ps_family = re.sub("[^A-Za-z0-9-]", "", family.replace(" ", "-"))[:30] or "Litera"
    postscript = f"{ps_family}-{style.replace(' ', '')}-{fingerprint}"
    builder.setupNameTable({"familyName": family, "styleName": style, "uniqueFontIdentifier": postscript,
                            "fullName": f"{family} {style}", "psName": postscript, "version": "Version 1.000"})
    builder.setupOS2(sTypoAscender=1040, sTypoDescender=-240, sTypoLineGap=20, usWinAscent=1040,
                     usWinDescent=240, sCapHeight=650+round(28+(weight-300)*34/500),
                     sxHeight=450+round(28+(weight-300)*34/500), usWeightClass=weight,
                     fsSelection=(int(tilted) | int(bold) << 5 | int(not tilted and not bold) << 6))
    builder.font["head"].macStyle = int(bold) | int(tilted) << 1
    builder.setupPost(italicAngle=-options["slant"])
    builder.font.recalcTimestamp = False
    builder.font["head"].created = builder.font["head"].modified = 3868732800  # stable OpenType epoch timestamp
    output = BytesIO()
    builder.save(output)
    return output.getvalue()
