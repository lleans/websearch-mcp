import unittest

from websearch_mcp.fetch import fetch, html_to_text
from websearch_mcp.providers import SearchError

LONG = "word " * 100  # >200 chars
PAGE = f"<html><head><title>Hi</title><style>x{{}}</style></head><body><script>bad()</script><h1>Head</h1><p>{LONG}</p></body></html>"


def getter(ctype, text):
    return lambda url: (ctype, text)


def failing_get(url):
    raise OSError("down")


class HtmlTests(unittest.TestCase):
    def test_strips_script_style_and_keeps_title(self):
        out = html_to_text(PAGE)
        self.assertTrue(out.startswith("Hi"))
        self.assertIn("Head", out)
        self.assertNotIn("bad()", out)
        self.assertNotIn("x{}", out)

    def test_unclosed_and_entities(self):
        self.assertEqual(html_to_text("<p>a &amp; b<p>c"), "a & b\nc")


class FetchTests(unittest.TestCase):
    def test_rejects_non_http(self):
        for url in ("file:///etc/passwd", "ftp://x", "javascript:alert(1)", ""):
            with self.assertRaises(SearchError):
                fetch(url, 1000, {}, get=getter("text/html", PAGE))

    def test_direct_html(self):
        out = fetch("https://a.test", 5000, {}, get=getter("text/html; charset=utf-8", PAGE))
        self.assertIn("Head", out)

    def test_plain_text_and_json_pass_through(self):
        self.assertEqual(fetch("https://a.test", 5000, {}, get=getter("text/plain", " hello " + LONG)).split()[0], "hello")
        self.assertTrue(fetch("https://a.test", 5000, {}, get=getter("application/json", '{"a":"%s"}' % LONG)).startswith("{"))

    def test_binary_is_unsupported(self):
        with self.assertRaises(SearchError) as cm:
            fetch("https://a.test", 5000, {}, get=getter("application/pdf", "x"))
        self.assertIn("unsupported content type", str(cm.exception))

    def test_truncates(self):
        out = fetch("https://a.test", 500, {}, get=getter("text/plain", "a" * 900))
        self.assertTrue(out.endswith("[truncated at 500 characters]"))
        self.assertEqual(out.index("\n\n["), 500)

    def test_falls_back_to_firecrawl_when_direct_fails(self):
        calls = []

        def http(method, url, headers, body=None):
            calls.append((url, headers, body))
            return {"success": True, "data": {"markdown": "# M\n" + LONG}}

        out = fetch("https://a.test", 5000, {"FIRECRAWL_API_KEY": "f"}, http=http, get=failing_get)
        self.assertTrue(out.startswith("# M"))
        self.assertEqual(calls[0][0], "https://api.firecrawl.dev/v2/scrape")
        self.assertEqual(calls[0][2], {"url": "https://a.test", "formats": ["markdown"]})

    def test_short_direct_page_triggers_fallback_then_ollama(self):
        def http(method, url, headers, body=None):
            if "firecrawl" in url:
                return {"data": {}}
            return {"title": "T", "content": LONG}

        env = {"FIRECRAWL_API_KEY": "f", "OLLAMA_API_KEY": "o"}
        out = fetch("https://a.test", 5000, env, http=http, get=getter("text/html", "<p>tiny</p>"))
        self.assertTrue(out.startswith("T"))

    def test_short_page_with_no_fallback_still_returned(self):
        self.assertEqual(fetch("https://a.test", 5000, {}, get=getter("text/html", "<p>tiny</p>")), "tiny")

    def test_all_routes_fail(self):
        with self.assertRaises(SearchError) as cm:
            fetch("https://a.test", 5000, {}, get=failing_get)
        self.assertIn("direct: OSError", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
