import ssl
import unittest
from unittest import mock

import truststore

from websearch_mcp import fetch, providers
from websearch_mcp.providers import make_ssl_context


class _Resp:
    """Minimal stand-in for the object urlopen returns (works as a context manager)."""

    def __init__(self, body=b"", ctype="application/json"):
        self._body = body
        self.headers = mock.Mock()
        self.headers.get.return_value = ctype
        self.headers.get_content_charset.return_value = "utf-8"

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, *_):
        return self._body


class MakeSslContextTests(unittest.TestCase):
    def assert_verifying(self, ctx):
        self.assertEqual(ctx.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(ctx.check_hostname)

    def test_returns_truststore_context_that_verifies(self):
        ctx = make_ssl_context()
        self.assertIsInstance(ctx, truststore.SSLContext)
        self.assert_verifying(ctx)

    def test_returns_the_same_shared_context(self):
        self.assertIs(make_ssl_context(), make_ssl_context())

    def test_http_json_passes_verifying_context_to_urlopen(self):
        seen = {}

        def fake_urlopen(req, timeout=None, context=None):
            seen["context"] = context
            return _Resp(b'{"ok": true}')

        with mock.patch.object(providers.urllib.request, "urlopen", side_effect=fake_urlopen):
            out = providers.http_json("GET", "https://api.example.test/x", {})
        self.assertEqual(out, {"ok": True})
        self.assert_verifying(seen["context"])

    def test_http_get_passes_verifying_context_to_urlopen(self):
        seen = {}

        def fake_urlopen(req, timeout=None, context=None):
            seen["context"] = context
            return _Resp(b"<p>hi</p>", ctype="text/html; charset=utf-8")

        with mock.patch.object(fetch.urllib.request, "urlopen", side_effect=fake_urlopen):
            ctype, text = fetch.http_get("https://page.example.test/")
        self.assertEqual(text, "<p>hi</p>")
        self.assertIn("html", ctype)
        self.assert_verifying(seen["context"])


if __name__ == "__main__":
    unittest.main()
