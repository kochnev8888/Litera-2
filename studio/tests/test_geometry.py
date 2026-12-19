from io import BytesIO
import unittest

from fontTools.ttLib import TTFont
from geometry import generate


class GeometryTest(unittest.TestCase):
    def test_coverage_and_stable_export(self):
        data = generate({"name": "Контроль"})
        self.assertEqual(data, generate({"name": "Контроль"}))
        with TTFont(BytesIO(data)) as font:
            cmap = font.getBestCmap()
            letters = "АБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯ"
            for char in letters + letters.lower() + "ABCxyz0123456789€₽№":
                self.assertGreater(font["glyf"][cmap[ord(char)]].numberOfContours, 0)

    def test_width_and_shape_change(self):
        with TTFont(BytesIO(generate({"width":75, "roundness":0}))) as narrow:
            with TTFont(BytesIO(generate({"width":125, "roundness":1}))) as wide:
                glyph = wide.getBestCmap()[ord("Ц")]
                self.assertGreater(wide["hmtx"][glyph][0], narrow["hmtx"][glyph][0])
                self.assertNotEqual(wide["glyf"][glyph].coordinates, narrow["glyf"][glyph].coordinates)
