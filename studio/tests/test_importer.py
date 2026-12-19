import unittest
from io import BytesIO

from fontTools.feaLib.builder import addOpenTypeFeaturesFromString
from fontTools.fontBuilder import FontBuilder
from fontTools.pens.t2CharStringPen import T2CharStringPen
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTFont

from importer import describe, transform


def source_font(cubic=False, variable=False):
    builder = FontBuilder(1000, isTTF=not cubic)
    order = [".notdef", "space", "A", "V", "lig"]
    builder.setupGlyphOrder(order)
    builder.setupCharacterMap({32: "space", 65: "A", 86: "V", 1040: "A"})
    outlines = {}
    for glyph in order:
        pen = T2CharStringPen(600, None) if cubic else TTGlyphPen(None)
        if glyph != "space":
            pen.moveTo((50, 0))
            if cubic:
                pen.curveTo((50, 450), (150, 700), (300, 700))
            else:
                pen.lineTo((300, 700))
            pen.lineTo((550, 0))
            pen.closePath()
        outlines[glyph] = pen.getCharString() if cubic else pen.glyph()
    if cubic:
        builder.setupCFF("ImportTest", {"FullName": "Import Test"}, outlines, {})
    else:
        builder.setupGlyf(outlines)
    builder.setupHorizontalMetrics({g: (600, 0 if g == "space" else 50) for g in order})
    builder.setupHorizontalHeader(ascent=800, descent=-200)
    builder.setupNameTable({"familyName": "Import Test", "styleName": "Regular", "licenseDescription": "Fixture"})
    builder.setupOS2(usWinAscent=800, usWinDescent=200, sTypoAscender=800, sTypoDescender=-200)
    builder.setupPost()
    if variable:
        builder.setupFvar([("wght", 300, 400, 700, "Weight")], [])
        builder.setupGvar({})
    addOpenTypeFeaturesFromString(builder.font, "feature kern { pos A V -100; } kern; feature liga { sub A V by lig; } liga;")
    buf = BytesIO()
    builder.save(buf)
    return buf.getvalue()


class ImportTest(unittest.TestCase):
    def test_describe_and_transform(self):
        for cubic in [False, True]:
            with self.subTest(cubic=cubic):
                data = source_font(cubic=cubic)
                info = describe(data)
                self.assertEqual(info["family"], "Import Test")
                self.assertEqual(info["glyphCount"], 5)
                self.assertNotIn("А", info["missing"])
                self.assertIn("Ё", info["missing"])
                self.assertIsNone(info["weight"])
                result = transform(data, {"width": 120, "tracking": 10, "slant": 10, "name": "Проба"})
                with TTFont(BytesIO(result)) as font:
                    self.assertEqual(font.getBestCmap()[1040], "A")
                    self.assertIn("glyf", font)
                    self.assertEqual(font["hmtx"]["A"][0], 730)
                    self.assertEqual(font["name"].getDebugName(16), "Проба")
                    self.assertEqual(font["name"].getDebugName(13), "Fixture")
                    self.assertAlmostEqual(font["post"].italicAngle, -10, places=3)
                    self.assertIn("GSUB", font)
                    pair = font["GPOS"].table.LookupList.Lookup[0].SubTable[0].PairSet[0].PairValueRecord[0]
                    self.assertEqual(pair.Value1.XAdvance, -120)
                self.assertEqual(describe(result)["missing"], info["missing"])

    def test_variable_to_static(self):
        data = source_font(variable=True)
        self.assertEqual(describe(data)["weight"], {"min":300, "max":700, "default":400})
        with TTFont(BytesIO(transform(data, {"weight":600}))) as font:
            self.assertEqual(font["OS/2"].usWeightClass, 600)
            self.assertNotIn("fvar", font)
        with self.assertRaises(ValueError):
            transform(data, {"weight":800})

    def test_validation(self):
        for blob in (b"", b"OTTOjunk", b"no font"):
            with self.assertRaises(ValueError):
                describe(blob)
        for params in (None, {"width":200}, {"tracking":"NaN"}, {"slant":13}, {"name":"\0"}):
            with self.subTest(params=params), self.assertRaises(ValueError):
                transform(source_font(), params)
