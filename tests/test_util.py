import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from wt_leaks_tracker.util import linkify  # noqa: E402


def link(url):
    return f'<a href="{url}">{url}</a>'


class LinkifyTests(unittest.TestCase):
    def test_plain_text_is_escaped(self):
        self.assertEqual(linkify('<b>T-80 & "co"</b>'), "&lt;b&gt;T-80 &amp; &quot;co&quot;&lt;/b&gt;")

    def test_addresses_become_links(self):
        self.assertEqual(linkify("Source: https://a.example/x?y=1&z=2 (Discord)"),
                         f"Source: {link('https://a.example/x?y=1&amp;z=2')} (Discord)")

    def test_sentence_punctuation_stays_outside(self):
        self.assertEqual(linkify("(see https://a.example/x)."), f"(see {link('https://a.example/x')}).")

    def test_brackets_of_the_address_are_kept(self):
        url = "https://en.wikipedia.org/wiki/Pandur_II_(8x8)"
        self.assertEqual(linkify(url), link(url))

    def test_only_web_addresses_are_linked(self):
        for text in ("file:///etc/passwd", "javascript:alert(1)", "https://"):
            self.assertNotIn("<a ", linkify(text))

    def test_control_characters_are_removed(self):
        self.assertEqual(linkify("a\x00b\x1bc\nd"), "abc\nd")


if __name__ == "__main__":
    unittest.main()
