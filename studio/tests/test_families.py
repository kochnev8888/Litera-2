import unittest
from io import BytesIO

from fontTools.ttLib import TTFont

from families import BASES, FONT_DIR, build


class FontFamiliesTest(unittest.TestCase):
    def test_distinct_designs_and_coverage(self):
        outlines = set()
        for base, meta in BASES.items():
            with self.subTest(base=base), TTFont(BytesIO(build({"base": base, "weight": 550}))) as face:
                cmap = face.getBestCmap()
                self.assertTrue(all(ord(char) in cmap for char in "ЁёЦцЩщЯяAaZz№₽€—«»019"))
                self.assertEqual(face["OS/2"].usWeightClass, 550)
                self.assertNotIn("fvar", face)
                outlines.add(tuple(face["glyf"][cmap[ord("Ж")]].coordinates))
                self.assertEqual(meta["supportsRoundness"], base == "display")
                if base != "display":
                    notice = (FONT_DIR / f"OFL-{base}.txt").read_text(encoding="utf-8")
                    self.assertEqual(face["name"].getDebugName(13), notice)
                    self.assertTrue(face["name"].getDebugName(0))
        self.assertEqual(len(outlines), 4)

    def test_ranges_match_font_axes(self):
        for base, meta in BASES.items():
            with self.subTest(base=base), self.assertRaises(ValueError):
                build({"base": base, "weight": meta["weightMax"] + 1})
            if base == "display":
                continue
            with TTFont(FONT_DIR / f"{base}.ttf") as face:
                weight = next(axis for axis in face["fvar"].axes if axis.axisTag == "wght")
                self.assertEqual((meta["weightMin"], meta["weightMax"]), (weight.minValue, weight.maxValue))

    def test_reserved_names_and_unknown_base(self):
        for base, name in (("editorial", "MY lOrA"), ("grotesk", "New Ｐｌｅｘ"), ("missing", "Demo")):
            with self.subTest(base=base), self.assertRaises(ValueError):
                build({"base": base, "name": name})

    def test_default_is_procedural(self):
        with TTFont(BytesIO(build({}))) as face:
            self.assertEqual(face["name"].getDebugName(1), "Litera Grid")
