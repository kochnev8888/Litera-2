import io
import json
import os
import unittest
from unittest.mock import patch

from style import LIMITS, interpret


class StyleTest(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {"LITERA_OLLAMA_URL": ""})
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_aggressive_and_friendly_prompts_differ(self):
        strong = interpret("агрессивный")["variants"][0]["params"]
        soft = interpret("дружелюбный")["variants"][0]["params"]
        self.assertGreater(strong["weight"], soft["weight"])
        self.assertLess(strong["roundness"], soft["roundness"])

    def test_trait_precedence_and_negation(self):
        params = interpret("плакатный, но не жирный, широкий, без наклона")["variants"][0]["params"]
        self.assertEqual((params["weight"], params["width"], params["slant"]), (500, 118, 0))
        self.assertEqual(interpret("heavy but not condensed")["variants"][0]["params"]["width"], 100)
        self.assertFalse(interpret("узкий без засечек")["warnings"])

    def test_variants_fit_engine_limits(self):
        for prompt in ("ширина 140%, ВЕС 5, скругление 85%", "минимальный", "что-нибудь"):
            result = interpret(prompt)
            self.assertEqual(set(result), {"mode", "warnings", "variants"})
            self.assertEqual(len(result["variants"]), 3)
            for variant in result["variants"]:
                params = variant["params"]
                self.assertEqual(set(params), set(LIMITS) | {"name", "base"})
                for key, (low, high) in LIMITS.items():
                    self.assertTrue(low <= params[key] <= high)
        self.assertEqual(interpret("скругление 85%")["variants"][0]["params"]["roundness"], 0.85)

    def test_default_is_offline(self):
        with patch("style.build_opener", side_effect=AssertionError):
            self.assertEqual(interpret("агрессивный")["mode"], "rules")

    def test_ollama_and_invalid_response_fallback(self):
        os.environ["LITERA_OLLAMA_URL"] = "http://127.0.0.1:11434"
        axes = {"weight": 625, "width": 82, "slant": 4, "tracking": 2, "roundness": 0.6}
        with patch("style.build_opener") as opener:
            for weight, expected in ((625, "ollama"), (1000, "rules"), (True, "rules")):
                axes["weight"] = weight
                body = {"message": {"content": json.dumps(axes | {"intent": "neutral", "base": "display"})}}
                opener.return_value.open.return_value = io.BytesIO(json.dumps(body).encode())
                result = interpret("радио")
                self.assertEqual(result["mode"], expected)
                if expected == "ollama":
                    self.assertEqual(result["variants"][0]["params"]["weight"], 625)

    def test_model_controls_mood_with_explicit_axis_overrides(self):
        axes = {"weight": 715, "width": 92, "slant": 3, "tracking": 14, "roundness": 0.12}
        os.environ["LITERA_OLLAMA_URL"] = "http://127.0.0.1:11434"
        with patch("style._ollama", return_value=axes | {"intent": "neutral", "base": "display"}):
            for prompt, changes in (
                ("агрессивный шрифт", {}),
                ("агрессивный шрифт, широкий, без наклона", {"width": 118, "slant": 0}),
                ("агрессивный шрифт, широкий, ширина 85%", {"width": 85}),
            ):
                with self.subTest(prompt=prompt):
                    result = interpret(prompt)
                    self.assertEqual(result["mode"], "ollama")
                    params = result["variants"][0]["params"]
                    self.assertEqual({key: params[key] for key in LIMITS}, axes | changes)

    def test_live_probe_replay_across_all_three_variants(self):
        # Inputs and axis values recorded during the Qwen 2.5 3B trial.
        cases = [
            ("агрессивный шрифт", (700, 100, 5, 8, 0.3), "weight", 700),
            ("Агрессивный шрифт для афиши, узкий, с острыми углами, наклон 10",
             (300, 82, 10, 8, 0.02), "weight", 700),
            ("дружелюбный шрифт", (500, 100, 0, 8, 0.3), "roundness", 0.85),
        ]
        for prompt, values, axis, minimum in cases:
            response = dict(zip(("weight", "width", "slant", "tracking", "roundness"), values))
            for mode, url in [("ollama", "http://localhost:11434"), ("rules", "")]:
                with patch.dict(os.environ, {"LITERA_OLLAMA_URL": url}), patch("style._ollama", return_value=response | {"intent": "neutral", "base": "display"}):
                    result = interpret(prompt)
                self.assertEqual(result["mode"], mode)
                for variant in result["variants"]:
                    with self.subTest(prompt=prompt, mode=mode, variant=variant["title"]):
                        self.assertGreaterEqual(variant["params"][axis], minimum)
                if mode == "ollama":
                    if axis == "weight":
                        response["roundness"] = min(0.15, response["roundness"])
                    for key in LIMITS.keys() - {axis}:
                        self.assertEqual(result["variants"][0]["params"][key], response[key])

    def test_mood_negation_and_explicit_preferences(self):
        os.environ["LITERA_OLLAMA_URL"] = "http://localhost:11434"
        axes = {"weight": 450, "width": 95, "slant": 4, "tracking": 7, "roundness": 0.2}
        with patch("style._ollama", return_value=axes | {"intent": "neutral", "base": "display"}):
            for text, axis, expected in (
                ("агрессивный, вес 420", "weight", 420),
                ("агрессивный, тонкий", "weight", 350),
                ("friendly but sharp", "roundness", 0.02),
                ("дружелюбный, без скругления", "roundness", 0),
                ("friendly without rounding", "roundness", 0),
                ("дружелюбный, скругление 35%", "roundness", 0.35),
            ):
                with self.subTest(text=text):
                    self.assertEqual([v["params"][axis] for v in interpret(text)["variants"]], [expected] * 3)
            for text in ("не агрессивный", "not friendly", "без агрессии", "нейтральный"):
                primary = interpret(text)["variants"][0]["params"]
                self.assertEqual({key: primary[key] for key in LIMITS}, axes)

    def test_written_mood_exceptions_and_negations(self):
        os.environ["LITERA_OLLAMA_URL"] = "http://localhost:11434"
        axes = {"weight": 450, "width": 95, "slant": 4, "tracking": 7, "roundness": 0.2}
        with patch("style._ollama", return_value=axes | {"intent": "neutral", "base": "display"}):
            for prompt, key, expected in (
                ("агрессивный, вес — 420", "weight", 420),
                ("дружелюбный, скругление — 35%", "roundness", 0.35),
                ("наклон — -8", "slant", -8),
                ("наклон −8", "slant", -8),
                ("наклон -8", "slant", -8),
            ):
                with self.subTest(prompt=prompt):
                    self.assertEqual(interpret(prompt)["variants"][0]["params"][key], expected)
            for text in ("без выраженной агрессии", "не должен быть агрессивным",
                         "не должна быть дружелюбной"):
                with self.subTest(text=text):
                    params = interpret(text)["variants"][0]["params"]
                    self.assertEqual({key: params[key] for key in LIMITS}, axes)

    def test_tied_variant_keeps_friendly_corners(self):
        axes = {"weight": 800, "width": 75, "slant": 0, "tracking": -35, "roundness": 0.95}
        with patch.dict(os.environ, {"LITERA_OLLAMA_URL": "http://localhost:11434"}), patch("style._ollama", return_value=axes | {"intent": "neutral", "base": "display"}):
            variants = interpret("friendly")["variants"]
        self.assertTrue(all(v["params"]["roundness"] >= 0.85 for v in variants))
        self.assertEqual(len({tuple(v["params"][k] for k in LIMITS) for v in variants}), 3)

    def test_ollama_receives_bounded_schema(self):
        os.environ["LITERA_OLLAMA_URL"] = "http://127.0.0.1:11434"
        with patch("style.build_opener") as opener:
            opener.return_value.open.side_effect = TimeoutError()
            result = interpret("агрессивный шрифт")
            self.assertEqual(result["mode"], "rules")
            self.assertEqual(result["variants"][0]["params"]["weight"], 750)
            request = opener.return_value.open.call_args.args[0]
            schema = json.loads(request.data)["format"]
            self.assertEqual(set(schema["required"]), set(LIMITS) | {"intent", "base"})
            self.assertEqual(set(schema["properties"]["intent"]["enum"]), {"hostile", "gentle", "neutral"})
            self.assertFalse(schema["additionalProperties"])
            for axis, (low, high) in LIMITS.items():
                field = schema["properties"][axis]
                self.assertEqual((field["minimum"], field["maximum"]), (low, high))
            self.assertGreaterEqual(opener.return_value.open.call_args.kwargs["timeout"], 60)

    def test_semantic_paraphrases_from_model(self):
        axes = {"weight": 440, "width": 93, "slant": -3, "tracking": 10, "roundness": 0.55}
        os.environ["LITERA_OLLAMA_URL"] = "http://localhost:11434"
        for prompt, intent in (("Надпись на двери, от которой хочется отступить", "hostile"),
                               ("Этим буквам хочется довериться", "gentle"),
                               ("Справочная таблица", "neutral")):
            with self.subTest(prompt=prompt), patch("style.build_opener") as opener:
                message = json.dumps(axes | {"intent": intent, "base": "display"})
                opener.return_value.open.return_value = io.BytesIO(json.dumps({"message": {"content": message}}).encode())
                result = interpret(prompt)
                self.assertEqual(result["mode"], "ollama")
                base = result["variants"][0]["params"]
                self.assertEqual((base["width"], base["slant"], base["tracking"]), (93, -3, 10))
                for variant in result["variants"]:
                    if intent == "hostile":
                        self.assertGreaterEqual(variant["params"]["weight"], 700)
                        self.assertLessEqual(variant["params"]["roundness"], 0.15)
                    elif intent == "gentle":
                        self.assertGreaterEqual(variant["params"]["roundness"], 0.85)
                    else:
                        self.assertEqual(variant["params"]["roundness"], 0.55)

    def test_semantic_negations_and_specific_geometry(self):
        axes = {"weight": 430, "width": 93, "slant": 0, "tracking": 10, "roundness": 0.42}
        os.environ["LITERA_OLLAMA_URL"] = "http://localhost:11434"
        for text, intent, expected in (
            ("Название фильма о добром короле должно пугать",
             "hostile", axes | {"weight": 700, "roundness": 0.15}),
            ("Для декораций злого персонажа нужны успокаивающие буквы",
             "gentle", axes | {"roundness": 0.85}),
            ("Не хочу злую надпись. Нужна обычная вывеска", "hostile", axes),
            ("Заголовок «Добрый шрифт» для пугающей истории",
             "hostile", axes | {"weight": 700, "roundness": 0.15}),
            ("Сцена про зверя по имени Злой, хочется поддержки",
             "gentle", axes | {"roundness": 0.85}),
            ("без выраженной агрессии", "hostile", axes),
            ("не должна быть доброй", "gentle", axes),
            ("обложка, округлый и тонкий", "hostile", axes | {"weight": 350, "roundness": 0.95}),
            ("обычный, без скругления", "gentle", axes | {"roundness": 0}),
        ):
            with self.subTest(text=text), patch("style._ollama", return_value=axes | {"intent": intent, "base": "display"}):
                base = interpret(text)["variants"][0]["params"]
                self.assertEqual({key: base[key] for key in LIMITS}, expected)

    def test_russian_inflections_offline(self):
        for prompt in ("злой", "злыми буквами", "сделай злую надпись"):
            for variant in interpret(prompt)["variants"]:
                self.assertGreaterEqual(variant["params"]["weight"], 700)
                self.assertLessEqual(variant["params"]["roundness"], 0.15)
        for prompt in ("добрый", "добрыми буквами", "сделай добрую надпись"):
            for variant in interpret(prompt)["variants"]:
                self.assertGreaterEqual(variant["params"]["roundness"], 0.85)

    def test_bad_intent_falls_back(self):
        axes = {"weight": 440, "width": 93, "slant": 0, "tracking": 10, "roundness": 0.55}
        os.environ["LITERA_OLLAMA_URL"] = "http://localhost:11434"
        for fields in ({}, {"intent": "unknown"}, {"intent": 2}):
            with self.subTest(fields=fields), patch("style.build_opener") as opener:
                message = json.dumps(axes | {"base": "display"} | fields)
                opener.return_value.open.return_value = io.BytesIO(json.dumps({"message": {"content": message}}).encode())
                self.assertEqual(interpret("злой")["mode"], "rules")

    def test_base_selection_for_named_styles_and_uses(self):
        for prompt, base in (
            ("злой шрифт для постера", "display"), ("шрифт для афиши", "display"),
            ("добрые буквы", "display"), ("интерфейс панели", "grotesk"),
            ("нейтральный текст", "grotesk"), ("IBM Plex Sans", "grotesk"),
            ("гротеск для книжного набора", "grotesk"), ("книжная антиква", "editorial"),
            ("долгое чтение", "editorial"), ("книжный шрифт без засечек", "grotesk"),
            ("sans-serif", "grotesk"), ("с засечками", "editorial"), ("Lora", "editorial"),
            ("не с засечками", "grotesk"), ("шрифт для кода", "mono"),
            ("моноширинная гарнитура", "mono"), ("терминал", "mono"),
            ("злая надпись для детской сказки", "display"),
        ):
            with self.subTest(prompt=prompt):
                result = interpret(prompt)
                self.assertEqual([v["params"]["base"] for v in result["variants"]], [base] * 3)
                self.assertFalse(result["warnings"])

    def test_provider_base_and_final_selection(self):
        axes = {"weight": 740, "width": 93, "slant": 0, "tracking": 10, "roundness": 0.55}
        os.environ["LITERA_OLLAMA_URL"] = "http://localhost:11434"
        for prompt, supplied, intent, expected in (
            ("Одинаковый шаг символов в каждом ряду", "mono", "neutral", "mono"),
            ("Чёткие буквы с засечками", "grotesk", "neutral", "editorial"),
            ("Для сказки, но хочется отпугнуть читателя", "editorial", "hostile", "display"),
        ):
            with self.subTest(prompt=prompt), patch("style.build_opener") as opener:
                data = json.dumps(axes | {"intent": intent, "base": supplied})
                opener.return_value.open.return_value = io.BytesIO(json.dumps({"message": {"content": data}}).encode())
                result = interpret(prompt)
                self.assertEqual(result["mode"], "ollama")
                for variant in result["variants"]:
                    self.assertEqual(variant["params"]["base"], expected)

    def test_book_text_with_emotional_treatment(self):
        axes = {"weight": 500, "width": 100, "slant": 0, "tracking": 8, "roundness": 0.55}
        for prompt, intent, expected in (
            ("добрый шрифт для детской книги", "gentle", "editorial"),
            ("дружелюбная гарнитура для длительного чтения", "gentle", "editorial"),
            ("gentle font for a children's book", "gentle", "editorial"),
            ("добрый заголовок для детской книги", "gentle", "display"),
            ("добрый шрифт для детской книги, скругление 0.9", "gentle", "display"),
            ("злой шрифт для детской книги", "hostile", "display"),
            ("добрая надпись в духе сказки", "gentle", "display"),
            ("добрая надпись словно волшебная книга", "gentle", "display"),
        ):
            for mode, url in (("rules", ""), ("ollama", "http://localhost:11434")):
                with self.subTest(prompt=prompt, mode=mode), patch.dict(os.environ, {"LITERA_OLLAMA_URL": url}):
                    with patch("style._ollama", return_value=axes | {"intent": intent, "base": "editorial"}):
                        result = interpret(prompt)
                    self.assertEqual(result["mode"], mode)
                    self.assertEqual([v["params"]["base"] for v in result["variants"]], [expected] * 3)

    def test_book_text_upright_unless_slant_is_specified(self):
        axes = {"weight": 500, "width": 100, "slant": -12, "tracking": 8, "roundness": 0.55}
        with patch.dict(os.environ, {"LITERA_OLLAMA_URL": "http://localhost:11434"}):
            with patch("style._ollama", return_value=axes | {"intent": "neutral", "base": "editorial"}):
                for prompt, slant in (("книжная антиква с засечками", 0),
                                      ("книжная антиква, наклон -5", -5),
                                      ("italic serif for a book", 9),
                                      ("гарнитура Lora", -12)):
                    with self.subTest(prompt=prompt):
                        params = interpret(prompt)["variants"][0]["params"]
                        self.assertEqual((params["base"], params["slant"]), ("editorial", slant))

    def test_selected_base_weight_limits(self):
        for prompt, low, high in (("антиква", 400, 700), ("гротеск", 100, 700),
                                  ("моноширинный", 100, 800), ("плакатный", 300, 800)):
            for weight in (100, 300, 800):
                with self.subTest(prompt=prompt, weight=weight):
                    result = interpret(f"{prompt}, вес {weight}")
                    for variant in result["variants"]:
                        self.assertTrue(low <= variant["params"]["weight"] <= high)

    def test_library_weight_requests_use_source_axes(self):
        for prompt, expected in (("IBM Plex Sans, вес 100", 100), ("JetBrains Mono, вес 200", 200),
                                 ("Lora, вес 100", 400), ("modular, weight 100", 300)):
            with self.subTest(prompt=prompt):
                result = interpret(prompt)
                self.assertEqual(result["variants"][0]["params"]["weight"], expected)
                self.assertEqual(bool(result["warnings"]), expected >= 300)

    def test_missing_or_invalid_model_base_falls_back(self):
        fields = {"weight": 500, "width": 100, "slant": 0, "tracking": 0, "roundness": 0.5, "intent": "neutral"}
        os.environ["LITERA_OLLAMA_URL"] = "http://localhost:11434"
        for extra in ({}, {"base": "fictional"}):
            with patch("style.build_opener") as opener:
                data = json.dumps(fields | extra)
                opener.return_value.open.return_value = io.BytesIO(json.dumps({"message": {"content": data}}).encode())
                result = interpret("книга")
                self.assertEqual(result["mode"], "rules")
                self.assertEqual(result["variants"][0]["params"]["base"], "editorial")

    def test_unusable_url_and_empty_prompt(self):
        with patch.dict(os.environ, {"LITERA_OLLAMA_URL": "http://example.com"}):
            with patch("style.build_opener", side_effect=AssertionError):
                self.assertEqual(interpret("узкий")["mode"], "rules")
        with self.assertRaises(ValueError):
            interpret("  ")
