"""Select a procedural or OFL-licensed source and build a static TTF."""
from functools import lru_cache
from io import BytesIO
from pathlib import Path
import re
import unicodedata



BASES = {
    "display": {"title": "Литера · модульная", "weightMin": 300, "weightMax": 800, "supportsRoundness": True},
    "editorial": {"title": "Lora · книжная антиква", "weightMin": 400, "weightMax": 700, "supportsRoundness": False},
    "grotesk": {"title": "IBM Plex Sans · гротеск", "weightMin": 100, "weightMax": 700, "supportsRoundness": False},
    "mono": {"title": "JetBrains Mono · моноширинная", "weightMin": 100, "weightMax": 800, "supportsRoundness": False},
}

FONT_DIR = Path(__file__).resolve().parent / "fonts"


@lru_cache(maxsize=3)
def _source(base):
    data = (FONT_DIR / f"{base}.ttf").read_bytes()
    license_text = (FONT_DIR / f"OFL-{base}.txt").read_text(encoding="utf-8")
    reserved = re.findall(r'Reserved Font Name\s+"([^"]+)"', license_text, flags=re.IGNORECASE)
    return data, license_text, reserved


def build(params):
    """Build the selected base. Library sources inherit their own weight limits."""
    if not isinstance(params, dict):
        raise ValueError("Настройки должны быть объектом.")
    base = params.get("base", "display")
    if not isinstance(base, str) or base not in BASES:
        raise ValueError("Неизвестная базовая гарнитура.")
    if base == "display":
        from geometry import generate
        return generate(params)

    data, license_text, reserved = _source(base)
    name = params.get("name", f"Litera {base.title()}")
    if not isinstance(name, str):
        raise ValueError("Название должно быть строкой.")
    folded_name = unicodedata.normalize("NFKC", name).casefold()
    for original in reserved:
        if original.casefold() in folded_name:
            raise ValueError(f"Выберите новое название без зарезервированного имени {original}.")

    from fontTools.ttLib import TTFont
    from importer import transform

    derivative = transform(data, {**params, "name": name})
    with TTFont(BytesIO(derivative), recalcTimestamp=False) as font:
        names = font["name"]
        names.removeNames(nameID=13)
        names.setName(license_text, 13, 3, 1, 0x409)
        output = BytesIO()
        font.save(output)
        return output.getvalue()
