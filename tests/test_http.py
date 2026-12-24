import os
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
os.environ.setdefault("WT_LEAKS_TRACKER_HOME", tempfile.mkdtemp())   # must be set before the import
sys.path.insert(0, str(ROOT))
import wt_leaks_tracker as wt  # noqa: E402
from wt_leaks_tracker import http  # noqa: E402


class FakeResponse:
    def __init__(self, status_code=200, text="", etag=None, content=None):
        self.status_code = status_code
        self.text = text
        self.headers = {"ETag": etag} if etag else {}
        self.content = content if content is not None else text.encode()

    def raise_for_status(self):
        if self.status_code >= 400:
            raise AssertionError(f"unexpected status {self.status_code}")


class GetCachedTests(unittest.TestCase):
    def setUp(self):
        self.cache = pathlib.Path(tempfile.mkdtemp())
        self.calls = []

        def fake_get(url, timeout=None, headers=None, params=None):
            self.calls.append(headers)
            if headers and "If-None-Match" in headers:
                return FakeResponse(304)
            return FakeResponse(text="page body", etag='"v1"')

        fake_session = mock.Mock(get=fake_get)
        patcher = mock.patch.object(http, "_get_session", return_value=fake_session)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.cleanup_cache)
        self.old_cache = http.CACHE_DIR
        http.CACHE_DIR = self.cache

    def cleanup_cache(self):
        http.CACHE_DIR = self.old_cache

    def test_first_call_stores_etag_and_body(self):
        text, changed = http.get_cached("site", "https://example.test")
        self.assertEqual((text, changed), ("page body", True))
        self.assertEqual((self.cache / "site.etag").read_text(encoding="utf-8"), '"v1"')
        self.assertEqual((self.cache / "site.body").read_text(encoding="utf-8"), "page body")

    def test_second_call_reuses_cache_on_304(self):
        http.get_cached("site", "https://example.test")
        text, changed = http.get_cached("site", "https://example.test")
        self.assertEqual((text, changed), ("page body", False))
        self.assertEqual(self.calls[-1]["If-None-Match"], '"v1"')

    def test_no_etag_means_no_conditional_request(self):
        calls = []

        def fake_get(url, timeout=None, headers=None, params=None):
            calls.append(headers)
            return FakeResponse(text="x")

        fake_session = mock.Mock(get=fake_get)
        with mock.patch.object(http, "_get_session", return_value=fake_session):
            http.get_cached("other", "https://example.test")
        self.assertNotIn("If-None-Match", calls[-1])

    def test_max_bytes_is_enforced(self):
        fake_session = mock.Mock(
            get=lambda url, timeout=None, headers=None, params=None:
            FakeResponse(text="x" * 10, etag='"v1"'))
        with mock.patch.object(http, "_get_session", return_value=fake_session):
            with self.assertRaises(ValueError):
                http.get_cached("big", "https://example.test", max_bytes=5)

    def test_user_agent_carries_the_app_version(self):
        self.assertEqual(http.USER_AGENT, f"wt-leak-tracker/{wt.__version__}")
        self.assertEqual(http.WT_API_USER_AGENT, f"WT-Leaks-Tracker/{wt.__version__}")


if __name__ == "__main__":
    unittest.main()
