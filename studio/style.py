"""Interpret a short type design brief for Litera's procedural engine."""

from http.client import HTTPException
import ipaddress
import json
import math
import os
import re
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from families import BASES

LIMITS = {"weight": (300, 800), "width": (75, 125), "slant": (-12, 12),
          "tracking": (-35, 100), "roundness": (0, 1)}
DEFAULTS = {"weight": 500, "width": 100, "slant": 0, "tracking": 8, "roundness": 0.3}

INTENTS = ("hostile", "gentle", "neutral")
MODEL_SCHEMA = {
    "type": "object",
    "properties": {
        "intent": {"type": "string", "enum": list(INTENTS)},
        "base": {"type": "string", "enum": list(BASES)},
        **{key: {"type": "number" if key == "roundness" else "integer",
                 "minimum": low, "maximum": high}
           for key, (low, high) in LIMITS.items()},
    },
    "required": ["intent", "base", *LIMITS],
    "additionalProperties": False,
}

HOSTILE = r"агресс\w*|зл(?:ой|ая|ое|ые|ого|ому|ую|ом|ым|ыми|ых|ее)|aggressive|aggression|hostile|angry"
GENTLE = r"дружелюб\w*|добр(?:ый|ой|ая|ое|ые|ого|ому|ую|ом|ым|ыми|ых|ее)|friendly|friendliness|gentle"
INTENT_WORDS = re.compile(r"\b(?:(?P<hostile>" + HOSTILE + r")|(?P<gentle>" + GENTLE + r"))\b")
MOOD_BOUNDS = {
    "hostile": {"weight": (700, 800), "roundness": (0, 0.15)},
    "gentle": {"roundness": (0.85, 1)},
    "neutral": {},
}

# Each family of words describes concrete changes to the available axes.
MOODS = [
    (HOSTILE + r"|дерзк\w*|бруталь\w*|киберпанк\w*|brutal|cyberpunk",
     {"weight": 750, "width": 88, "slant": 6, "tracking": 2, "roundness": 0.05}),
    (GENTLE + r"|мягк\w*|игрив\w*|детск\w*|soft|playful",
     {"weight": 550, "width": 108, "tracking": 18, "roundness": 0.9}),
    (r"элегант\w*|воздуш\w*|изящ\w*|elegant|airy",
     {"weight": 350, "width": 96, "tracking": 28, "roundness": 0.55}),
    (r"техни\w*|терминал\w*|инженер\w*|кибер\w*|футур\w*|terminal|technical|futuristic",
     {"weight": 520, "width": 96, "tracking": 12, "roundness": 0.1}),
    (r"плакат\w*|афиш\w*|заголов\w*|постер\w*|poster|headline|display",
     {"weight": 720, "width": 96, "tracking": 5}),
    (r"минимал\w*|нейтрал\w*|делов\w*|строг\w*|minimal\w*|neutral|formal",
     {"weight": 450, "width": 100, "tracking": 10, "roundness": 0.2}),
]
TRAITS = [
    (r"жирн\w*|толст\w*|плотн\w*|bold|heavy|black", {"weight": 750}),
    (r"тонк\w*|легк\w*|thin|light", {"weight": 350}),
    (r"узк\w*|сжат\w*|зауж\w*|narrow|condensed", {"width": 82}),
    (r"широк\w*|расшир\w*|wide|expanded", {"width": 118}),
    (r"прям\w*|вертикаль\w*|upright", {"slant": 0}),
    (r"наклон\w*|курсив\w*|италик\w*|italic(?:ized)?|oblique|slanted", {"slant": 9}),
    (r"округ\w*|скруг\w*|кругл\w*|rounded|round|rounding", {"roundness": 0.95}),
    (r"остр\w*|угловат\w*|рублен\w*|sharp|angular", {"roundness": 0.02}),
    (r"разреж\w*|разряд\w*|spaced", {"tracking": 40}),
]
# Exclude bare design terminology that happens to contain a trait stem.
NEGATION = re.compile(
    r"\b(?:(?:не|not)(?:\s+(?:(?:должен|должна|должно|должны)\s+быть|хочу|хотим|нужен|нужна|нужно|надо))?"
    r"|без|no|without)(?:\s+(?:слишком|очень|особо|выраженн\w*|very|too|any))?\s+$"
)
NUMERIC_LABELS = {
    "weight": r"weight|вес|насыщенность|жирность", "width": r"width|ширина",
    "slant": r"slant|наклон", "tracking": r"tracking|трекинг",
    "roundness": r"roundness|скругление",
}
NUMERIC = r"\s*[:=—–]?\s*([+−-]?\d+(?:[.,]\d+)?)\s*(%)?"


def _value(key, value, limits=LIMITS):
    lower, upper = limits[key]
    bounded = max(lower, min(upper, value))
    return round(bounded, 2) if key == "roundness" else round(bounded)


# Direct mood words may constrain a model response when they describe the lettering.
FONT_NOUN = r"(?:шрифт\w*|начертани\w*|надпис\w*|букв\w*|font|typeface|letters|lettering)"
DIRECT_SUFFIX = re.compile(r"^\s+" + FONT_NOUN + r"\b")
# Restrict lexical overrides to clauses that explicitly ask for a type treatment.
DIRECT_LEAD = re.compile(
    r"^\s*(?:(?:" + FONT_NOUN + r")\s+|(?:сделай|создай|нужен|нужна|нужны|нужно|"
    r"хочу|хотим|надо|должен|должна|должны|быть|не|очень|слишком|особо|выраженн\w*|"
    r"без|а|но|и|пожалуйста|make|it|look|feel|the|should|be|not|without|no|too|very|but|and)\s+)*$"
)
QUOTED = re.compile(r'«[^»]*»|“[^”]*”|„[^“]*“|"[^"]*"|‘[^’]*’')
CLAUSE_END = re.compile(r"^\s*(?:$|[,;.!?]|\b(?:но|but|and|и)\b)")


def _requested_intent(text, model_intent, online):
    # A direct request or rejection takes precedence over the model's impression.
    requested = []
    rejected = set()
    for match in INTENT_WORDS.finditer(text):
        before, after = text[:match.start()], text[match.end():]
        if online:
            clause_prefix = re.split(r"[,.!?;:\n]", before)[-1]
            if not DIRECT_LEAD.fullmatch(clause_prefix) or not (DIRECT_SUFFIX.match(after) or CLAUSE_END.match(after)):
                continue
        intent = match.lastgroup
        if intent in requested:
            requested.remove(intent)
        if NEGATION.search(text[:match.start()]):
            rejected.add(intent)
        else:
            rejected.discard(intent)
            requested.append(intent)
    if requested:
        return requested[-1]
    return "neutral" if model_intent in rejected else model_intent


# Family names and explicit construction terms have priority over use cases.
# Match “sans serif” as one expression so that the final word cannot select Lora.
BASE_TERMS = re.compile(
    r"\b(?:(?P<grotesk>ibm\s+plex\s+sans|sans(?:[- ]+serif)?|grotes[kq]\w*|гротеск\w*|"
    r"без\s+засеч\w*|(?:no|without)\s+serifs?)"
    r"|(?P<editorial>lora|антикв\w*|antiqua|с\s+засеч\w*|serifs?|editorial)"
    r"|(?P<mono>jetbrains\s+mono|mono(?:space[d]?)?|моноширин\w*|равноширин\w*)"
    r"|(?P<display>модульн\w*|акцидентн\w*|modular|display))\b"
)
BASE_USES = [
    ("display", r"постер\w*|афиш\w*|плакат\w*|заголов\w*|poster|headline|billboard"),
    ("mono", r"код(?:а|у|ом|е)?|терминал\w*|программирован\w*|code|coding|terminal|console"),
    ("editorial", r"книг\w*|книжн\w*|чтени\w*|журнал\w*|редакционн\w*|book\w*|reading|novel|magazine|body\s+text"),
    ("grotesk", r"интерфейс\w*|нейтральн\w*|навигаци\w*|экранн\w*|interface|neutral|ui|dashboard"),
]


# Publication as a destination for text is a stronger cue than a literary allusion.
BOOK_TEXT = re.compile(
    r"\b(?:книжн\w*|основн(?:ой|ого)\s+текст\w*|длительн\w*\s+чтени\w*|"
    r"(?:для|набор\w*|текст\w*)\s+(?:[а-я-]+\s+){0,2}(?:книг\w*|роман\w*|журнал\w*|чтени\w*)|"
    r"body\s+text|long[- ]form\s+reading|book\s+(?:type|text|layout)|"
    r"for\s+(?:[a-z'’-]+\s+){0,3}(?:books?|reading|novels?|magazines?))\b"
)


def _select_base(text, intent, model_base, explicit):
    selected = None
    rejected = set()
    for match in BASE_TERMS.finditer(text):
        base = match.lastgroup
        if NEGATION.search(text[:match.start()]):
            rejected.add(base)
            if selected == base:
                selected = None
            if base in {"editorial", "grotesk"}:
                selected = "grotesk" if base == "editorial" else "editorial"
        else:
            selected = base
            rejected.discard(base)
    if selected and selected not in rejected:
        return selected
    purpose = None
    for base, pattern in BASE_USES:
        for match in re.finditer(r"\b(?:" + pattern + r")\b", text):
            if base not in rejected and not NEGATION.search(text[:match.start()]):
                purpose = base
                break
        if purpose:
            break
    if intent != "neutral" and "display" not in rejected:
        if intent == "gentle" and purpose == "editorial" and "roundness" not in explicit and BOOK_TEXT.search(text):
            return "editorial"
        return "display"
    if purpose:
        return purpose
    if model_base and model_base not in rejected:
        return model_base
    return next((base for base in BASES if base not in rejected), "display")


def _rules(text):
    mood, explicit, warnings = {}, {}, []
    for rules, overrides in ((MOODS, mood), (TRAITS, explicit)):
        # Apply explicit traits after moods, and later wording last within each group.
        matches = []
        for pattern, settings in rules:
            for match in re.finditer(r"\b(?:" + pattern + r")\b", text):
                matches.append((match.start(), settings))
        for start, settings in sorted(matches, key=lambda pair: pair[0]):
            negative = NEGATION.search(text[:start])
            for key, value in settings.items():
                if (rules is TRAITS and key == "roundness" and value > 0.5 and negative
                        and negative.group().split()[0] in {"без", "without", "no"}):
                    overrides[key] = 0
                else:
                    overrides[key] = DEFAULTS[key] if negative else value
    for key, labels in NUMERIC_LABELS.items():
        for match in re.finditer(r"\b(?:" + labels + r")\b" + NUMERIC, text):
            value = float(match[1].replace(",", ".").replace("−", "-"))
            if key == "weight":
                # The usable weight range is determined by the selected source.
                explicit[key] = value
                continue
            if key == "roundness" and match[2]:
                value /= 100
            explicit[key] = _value(key, value)
            if not LIMITS[key][0] <= value <= LIMITS[key][1]:
                warnings.append(f"Параметр {key} ограничен значением {explicit[key]}.")
    return mood, explicit, warnings


INSTRUCTIONS = (
    "Interpret the emotional impression the writer wants the letters to convey, in Russian or English. "
    "Classify the meaning of the whole brief, including comparisons, metaphors, audience and negations. "
    "intent=hostile if the requested lettering should threaten, intimidate, repel or express anger. "
    "intent=gentle if it should reassure, welcome, convey kindness or invite trust. "
    "intent=neutral for other intentions, purely technical briefs, or no clear emotional preference. "
    "A word describing an emotion that the writer rejects is not the requested emotion. "
    "Select base=editorial for Lora serif book/text typography, grotesk for IBM Plex Sans "
    "neutral interface typography, mono for JetBrains Mono code/fixed pitch, or display for "
    "procedural modular expressive poster lettering with adjustable corners. Choose the base "
    "for the actual design request, not words in a title or incidental subject matter. "
    "Choose the five geometric axes to suit the brief. Respect explicit numbers and traits. "
    f"Ranges: {LIMITS}. Defaults: {DEFAULTS}. Use degrees for slant, percent for width, "
    "units per thousand em for tracking. Reply with the specified JSON object."
)


def _messages(prompt):
    return [{"role": "system", "content": INSTRUCTIONS}, {"role": "user", "content": prompt}]


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def _ollama(base_url, prompt):
    url = urlsplit(base_url)
    host = url.hostname
    if (url.scheme not in {"http", "https"} or not host or url.username is not None
            or url.password is not None or url.path not in {"", "/"} or url.query or url.fragment):
        raise ValueError("Expected a local server origin")
    if host.lower() != "localhost" and not ipaddress.ip_address(host).is_loopback:
        raise ValueError("Expected a loopback address")
    payload = {"model": os.environ.get("LITERA_OLLAMA_MODEL", "qwen2.5:3b"),
               "messages": _messages(prompt),
               "format": MODEL_SCHEMA, "stream": False, "options": {"temperature": 0}}
    request = Request(base_url.rstrip("/") + "/api/chat", json.dumps(payload).encode(),
                      headers={"Content-Type": "application/json"})
    opener = build_opener(ProxyHandler({}), _NoRedirect())
    with opener.open(request, timeout=120) as response:
        envelope = json.loads(response.read(65537))
    return _validate_response(envelope["message"]["content"])


def _openai(prompt, api_key):
    if not api_key:
        raise ValueError("Missing API key")
    payload = {
        "model": os.environ.get("OPENAI_MODEL", "").strip() or "gpt-5-mini",
        "messages": _messages(prompt),
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "litera_style", "strict": True, "schema": MODEL_SCHEMA},
        },
        "store": False,
    }
    request = Request("https://api.openai.com/v1/chat/completions", json.dumps(payload).encode(),
                      headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"})
    with build_opener(_NoRedirect()).open(request, timeout=90) as response:
        envelope = json.loads(response.read(65537))
    return _validate_response(envelope["choices"][0]["message"]["content"])


def _validate_response(content):
    result = json.loads(content)
    if not isinstance(result, dict) or result.keys() != MODEL_SCHEMA["properties"].keys():
        raise ValueError("Incomplete model response")
    if result["intent"] not in INTENTS:
        raise ValueError("Unknown intent")
    if not isinstance(result["base"], str) or result["base"] not in BASES:
        raise ValueError("Unknown base")
    for key, (low, high) in LIMITS.items():
        value = result[key]
        if key != "roundness" and type(value) is float and not value.is_integer():
            raise ValueError("Expected a whole-number axis")
        if type(value) not in {int, float} or not low <= value <= high or not math.isfinite(value):
            raise ValueError("Invalid axis value")
    return {"intent": result["intent"], "base": result["base"], **{key: _value(key, result[key]) for key in LIMITS}}


def default_provider():
    return "ollama" if os.environ.get("LITERA_OLLAMA_URL", "").strip() else "rules"


def interpret(prompt, *, provider=None, api_key=None):
    """Return three starting points. Remote providers are never queried by default."""
    if not isinstance(prompt, str) or not 1 <= len(prompt.strip()) <= 2000:
        raise ValueError("Введите описание длиной от 1 до 2000 символов.")
    prompt = prompt.strip()
    text = QUOTED.sub(" ", prompt.casefold().replace("ё", "е"))
    mood, explicit, warnings = _rules(text)
    model_intent = "neutral"
    model_base = None
    settings = DEFAULTS.copy()
    mode = "rules"
    if provider is None:
        provider = default_provider()
    if provider in ("ollama", "api"):
        try:
            if provider == "api":
                response = _openai(prompt, api_key)
            else:
                base_url = os.environ.get("LITERA_OLLAMA_URL", "").strip() or "http://127.0.0.1:11434"
                response = _ollama(base_url, prompt)
            model_intent = response["intent"]
            model_base = response["base"]
            settings.update({key: response[key] for key in LIMITS})
            mode = provider
        except (URLError, OSError, HTTPException, ValueError, TypeError, LookupError, OverflowError, EOFError) as exc:
            if provider == "ollama":
                warnings.append("Локальная модель недоступна или вернула неверные параметры. Применены правила подбора.")
            elif getattr(exc, "code", None) in (401, 403):
                warnings.append("OpenAI отклонил запрос. Проверьте ключ и доступ к модели.")
            elif getattr(exc, "code", None) == 429:
                warnings.append("Достигнут лимит запросов или исчерпана квота OpenAI.")
            else:
                warnings.append("Не удалось получить параметры от OpenAI. Проверьте подключение и модель OPENAI_MODEL.")
    if mode == "rules":
        settings.update(mood)
    intent = _requested_intent(text, model_intent, mode != "rules")
    base = _select_base(text, intent, model_base, explicit)
    if base == "editorial" and intent == "neutral" and BOOK_TEXT.search(text):
        explicit.setdefault("slant", 0)
    family = BASES[base]
    limits = LIMITS | {"weight": (family["weightMin"], family["weightMax"])}
    if "weight" in explicit:
        requested_weight = explicit["weight"]
        explicit["weight"] = _value("weight", requested_weight, limits)
        if not family["weightMin"] <= requested_weight <= family["weightMax"]:
            warnings.append(f"Для этой гарнитуры вес ограничен значением {explicit['weight']}.")
    settings.update(explicit)
    if not (mood or explicit) and mode == "rules" and base == "display" and not BASE_TERMS.search(text):
        warnings.append("Описание дало мало ориентиров. За основу взято нейтральное начертание.")
    if "roundness" in explicit and not family["supportsRoundness"]:
        warnings.append("У этой гарнитуры форма углов задана исходным шрифтом.")
    bounds = MOOD_BOUNDS[intent]
    for key, (low, high) in bounds.items():
        if key not in explicit:
            settings[key] = max(low, min(high, settings[key]))
    variants = []
    for title, name, adjustment in (
        ("По описанию", "Litera Primary", {}),
        ("Компактный", "Litera Compact", {"width": -8, "weight": 55, "tracking": -8}),
        ("Просторный", "Litera Open", {"width": 8, "weight": -55, "tracking": 14}),
    ):
        params = {k: _value(k, v + adjustment.get(k, 0), limits) for k, v in settings.items()}
        for key, (low, high) in bounds.items():
            params[key] = explicit.get(key, max(low, min(high, params[key])))
        if variants and params == {k: variants[0]["params"][k] for k in LIMITS}:
            # At a range boundary, keep each alternative visibly distinct.
            if family["supportsRoundness"] and "roundness" not in bounds and "roundness" not in explicit:
                params["roundness"] = 0.85 if params["roundness"] < 0.5 else 0.15
            else:
                for key, step in (("slant", 3), ("tracking", 10), ("width", 6)):
                    if key not in bounds and key not in explicit:
                        params[key] += step if params[key] + step <= LIMITS[key][1] else -step
                        break
        variants.append({"title": title, "params": {**params, "name": name, "base": base}})
    return {"variants": variants, "mode": mode, "warnings": warnings}
