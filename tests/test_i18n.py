"""Every language must offer every message, with the same placeholders."""
import json
import pathlib
import re
import unittest

LOCALES = pathlib.Path(__file__).resolve().parent.parent / "wt_leaks_tracker" / "locales"
MESSAGES = {p.stem: json.loads(p.read_text(encoding="utf-8"))["messages"] for p in LOCALES.glob("*.json")}


def placeholders(text):
    return sorted(re.findall(r"\{(\w*)\}", text))


class LocaleTests(unittest.TestCase):
    def test_same_keys_as_english(self):
        for lang, messages in MESSAGES.items():
            with self.subTest(lang=lang):
                self.assertEqual(set(messages), set(MESSAGES["en"]))

    def test_same_placeholders_as_english(self):
        for lang, messages in MESSAGES.items():
            for key, text in messages.items():
                with self.subTest(lang=lang, key=key):
                    self.assertEqual(placeholders(text), placeholders(MESSAGES["en"].get(key, "")))


if __name__ == "__main__":
    unittest.main()
