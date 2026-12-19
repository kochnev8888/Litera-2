"""Import a monochrome sfnt and export a static, unhinted TrueType derivative."""
import hashlib
import math
import re
import string
import unicodedata
from io import BytesIO

from fontTools.fontBuilder import FontBuilder
from fontTools.misc.transform import Transform
from fontTools.pens.cu2quPen import Cu2QuPen
from fontTools.pens.transformPen import TransformPen
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTFont
from fontTools.ttLib.tables._g_l_y_f import Glyph, GlyphCoordinates
from fontTools.ttLib.tables.ttProgram import Program
from fontTools.varLib.instancer import instantiateVariableFont

RUSSIAN = "АБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯ"
REQUIRED = RUSSIAN + RUSSIAN.lower() + string.ascii_letters + " 0123456789.,!?-–—:;«»“”()[]&@#%+×÷=₽$€№"
MAX_BYTES = 4 * 1024 * 1024


def _open(data):
    if not isinstance(data, bytes) or not 0 < len(data) <= MAX_BYTES:
        raise ValueError("Выберите файл TTF или OTF размером до 4 МБ.")
    if data[:4] not in (b"\0\1\0\0", b"true", b"OTTO"):
        raise ValueError("Поддерживаются отдельные TTF и OTF с векторными контурами.")
    font = TTFont(BytesIO(data), recalcTimestamp=False)
    if not {"head", "hhea", "hmtx", "maxp", "name", "cmap"} <= set(font.keys()):
        raise ValueError("В файле отсутствуют таблицы метрик или символов.")
    if not {"glyf", "CFF ", "CFF2"}.intersection(font.keys()) or {"COLR", "SVG ", "sbix", "CBDT"}.intersection(font.keys()):
        raise ValueError("Требуется одноцветный векторный шрифт.")
    if font["maxp"].numGlyphs > 12000 or not font.getBestCmap():
        raise ValueError("Поддерживаются шрифты до 12 000 глифов с таблицей Unicode.")
    return font


def _axis(font):
    return next((a for a in font["fvar"].axes if a.axisTag == "wght"), None) if "fvar" in font else None


def describe(data):
    try:
        with _open(data) as font:
            names = font["name"]
            axis = _axis(font)
            cmap = font.getBestCmap()
            return {
                "family": names.getDebugName(16) or names.getDebugName(1) or "Без названия",
                "glyphCount": font["maxp"].numGlyphs,
                "format": "TTF" if "glyf" in font else "OTF",
                "missing": [s for s in REQUIRED if ord(s) not in cmap],
                "weight": {"min": axis.minValue, "max": axis.maxValue, "default": axis.defaultValue} if axis else None,
            }
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("Не удалось прочитать таблицы шрифта.") from exc


def _number(params, key, default, low, high):
    try:
        value = float(params.get(key, default))
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"Параметр {key} должен быть числом.") from exc
    if not low <= value <= high:
        raise ValueError(f"Допустимый диапазон {key}: {low:g}…{high:g}.")
    return value


def _quadratic(source, name, matrix):
    # Flatten composites using TrueType point order (including point-attached components).
    original = source["glyf"][name]
    glyph = Glyph()
    if not original.numberOfContours:
        return glyph
    coords, ends, flags = original.getCoordinates(source["glyf"])
    glyph.numberOfContours = len(ends)
    glyph.coordinates = GlyphCoordinates(matrix.transformPoints(coords))
    glyph.coordinates.toInt()
    glyph.endPtsOfContours = list(ends)
    glyph.flags = bytearray(flags)
    glyph.program = Program()
    glyph.program.fromBytecode([])
    return glyph


def _adjust_positioning(table, width, shear):
    """Scale horizontal positioning records and align mark anchors with sheared outlines."""
    seen = set()

    def visit(node):
        if isinstance(node, (list, tuple)):
            for child in node:
                visit(child)
        elif hasattr(node, "__dict__") and id(node) not in seen:
            seen.add(id(node))
            fields = vars(node)
            for x, y in (("XCoordinate", "YCoordinate"), ("XPlacement", "YPlacement"), ("XAdvance", "YAdvance")):
                if x in fields:
                    fields[x] = round(fields[x] * width + fields.get(y, 0) * shear)
            for child in fields.values():
                visit(child)

    visit(table)


def _compile(source, params, source_bytes):
    upm = source["head"].unitsPerEm
    width = _number(params, "width", 100, 75, 125) / 100
    tracking = _number(params, "tracking", 0, -35, 100) * upm / 1000
    slant = _number(params, "slant", 0, -12, 12)
    family = params.get("name", "Litera Import")
    if not isinstance(family, str):
        raise ValueError("Название должно быть строкой.")
    family = unicodedata.normalize("NFC", family.strip())
    if not family or len(family) > 60 or any(unicodedata.category(s).startswith("C") for s in family):
        raise ValueError("Введите название шрифта из 1–60 печатных символов.")
    weight = source["OS/2"].usWeightClass if "OS/2" in source else 400
    if "fvar" in source:
        coords = {a.axisTag: a.defaultValue for a in source["fvar"].axes}
        axis = _axis(source)
        if axis:
            weight = _number(params, "weight", axis.defaultValue, axis.minValue, axis.maxValue)
            coords["wght"] = weight
        instantiateVariableFont(source, coords, inplace=True)

    order = source.getGlyphOrder()
    shear = math.tan(math.radians(slant))
    matrix = Transform(width, 0, shear, 1)
    glyphs, metrics = {}, {}
    glyphset = source.getGlyphSet()
    for name in order:
        advance, bearing = source["hmtx"][name]
        if "glyf" in source:
            glyph = _quadratic(source, name, matrix)
        else:
            pen = TTGlyphPen(None)
            glyphset[name].draw(TransformPen(Cu2QuPen(pen, upm / 2000, reverse_direction=True), matrix))
            glyph = pen.glyph()
        glyph.recalcBounds(None)
        glyphs[name] = glyph
        new_bearing = round(bearing * width)
        if glyph.numberOfContours:
            # xMin and left side bearing can differ, especially for static TrueType.
            original_min = source["glyf"][name].xMin if "glyf" in source else bearing
            new_bearing = glyph.xMin + round((bearing - original_min) * width)
        metrics[name] = (max(1, round(advance * width + tracking)) if advance else 0, new_bearing)

    builder = FontBuilder(upm, isTTF=True)
    dest = builder.font
    builder.setupGlyphOrder(order)
    dest["cmap"] = source["cmap"]
    builder.setupGlyf(glyphs, calcGlyphBounds=False)
    builder.setupHorizontalMetrics(metrics)
    dest["hhea"] = source["hhea"]
    dest["name"] = source["name"]
    if "OS/2" in source:
        dest["OS/2"] = source["OS/2"]
    else:
        builder.setupOS2(sTypoAscender=dest["hhea"].ascent, sTypoDescender=dest["hhea"].descent)
    os2 = dest["OS/2"]
    os2.usWeightClass = round(weight)
    os2.recalcAvgCharWidth(dest)
    os2.usWinAscent = max(os2.usWinAscent, max(getattr(g, "yMax", 0) for g in glyphs.values()))
    os2.usWinDescent = max(os2.usWinDescent, -min(getattr(g, "yMin", 0) for g in glyphs.values()))
    src_post = source.get("post")
    old_angle = getattr(src_post, "italicAngle", 0)
    angle = -math.degrees(math.atan(-width * math.tan(math.radians(old_angle)) + shear))
    italic = abs(angle) > 0.01 or bool(os2.fsSelection & 1)
    bold = weight >= 700
    dest["head"].macStyle = int(bold) | (int(italic) << 1)
    os2.fsSelection = (os2.fsSelection & ~0x261) | int(italic) | (int(bold) << 5) | (int(not bold and not italic) << 6)
    style = " ".join(word for word, flag in (("Bold", bold), ("Italic", italic)) if flag) or "Regular"
    fingerprint = hashlib.sha256(source_bytes + repr((family, width, tracking, slant, weight)).encode()).hexdigest()[:12]
    ps = (re.sub(r"[^A-Za-z0-9-]", "", family)[:36] or "Litera") + "-" + fingerprint
    names = dest["name"]
    for name_id in (1, 2, 3, 4, 6, 16, 17, 18, 20, 21, 22, 25):
        names.removeNames(nameID=name_id)
    identity = {1: family, 2: style, 3: ps, 4: family + " " + style, 6: ps, 16: family, 17: style}
    for name_id, value in identity.items():
        names.setName(value, name_id, 3, 1, 0x409)
    builder.setupPost(
        italicAngle=angle,
        underlinePosition=getattr(src_post, "underlinePosition", -100),
        underlineThickness=getattr(src_post, "underlineThickness", 50),
        isFixedPitch=int(len({advance for advance, _ in metrics.values() if advance}) == 1),
    )
    dest["hhea"].caretSlopeRise = 1000
    dest["hhea"].caretSlopeRun = round(-1000 * math.tan(math.radians(angle)))
    for tag in ("GSUB", "GPOS", "GDEF"):
        if tag in source:
            dest[tag] = source[tag]
    if "GPOS" in dest:
        _adjust_positioning(dest["GPOS"].table, width, shear)
    if "kern" in source:
        dest["kern"] = source["kern"]
        for subtable in dest["kern"].kernTables:
            if subtable.format == 0 and subtable.coverage & 1 and not subtable.coverage & 4:
                subtable.kernTable = {pair: round(val * width) for pair, val in subtable.kernTable.items()}
    output = BytesIO()
    builder.save(output)
    return output.getvalue()


def transform(data, params):
    if not isinstance(params, dict):
        raise ValueError("Настройки шрифта должны быть объектом.")
    try:
        with _open(data) as source:
            return _compile(source, params, data)
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("Не удалось преобразовать контуры или таблицы этого шрифта.") from exc
