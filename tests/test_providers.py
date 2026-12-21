import unittest
import urllib.error

from websearch_mcp import providers
from websearch_mcp.providers import SearchError, provider_order, search


def fake_http(responses):
    """responses: {url_prefix: json | Exception}. Records calls."""
    calls = []

    def http(method, url, headers, body=None):
        calls.append((method, url, headers, body))
        for prefix, value in responses.items():
            if url.startswith(prefix):
                if isinstance(value, Exception):
                    raise value
                return value
        raise AssertionError(f"unexpected url {url}")

    http.calls = calls
    return http


BRAVE = "https://api.search.brave.com/"
TAVILY = "https://api.tavily.com/"
EXA = "https://api.exa.ai/"
SERPER = "https://google.serper.dev/"
OLLAMA = "https://ollama.com/"


class ParserTests(unittest.TestCase):
    def run_one(self, name, key_env, payload):
        http = fake_http({"https://": payload})
        used, rows = search("q", 3, {key_env: "k"}, http, only=name)
        self.assertEqual(used, name)
        return rows, http.calls[0]

    def test_brave(self):
        rows, call = self.run_one("brave", "BRAVE_API_KEY", {"web": {"results": [
            {"title": "T", "url": "https://a", "description": "D"}]}})
        self.assertEqual(rows, [{"title": "T", "url": "https://a", "snippet": "D"}])
        self.assertEqual(call[0], "GET")
        self.assertIn("q=q", call[1])
        self.assertEqual(call[2]["X-Subscription-Token"], "k")

    def test_brave_html_in_snippet_is_stripped(self):
        rows, _ = self.run_one("brave", "BRAVE_API_KEY", {"web": {"results": [
            {"title": "A &amp; B", "url": "https://a", "description": "use <strong>urllib</strong> &lt;now&gt;"}]}})
        self.assertEqual(rows[0]["title"], "A & B")
        self.assertEqual(rows[0]["snippet"], "use urllib <now>")

    def test_tavily(self):
        rows, call = self.run_one("tavily", "TAVILY_API_KEY", {"results": [
            {"title": "T", "url": "https://a", "content": "C"}]})
        self.assertEqual(rows[0]["snippet"], "C")
        self.assertEqual(call[2]["Authorization"], "Bearer k")
        self.assertEqual(call[3], {"query": "q", "max_results": 3})

    def test_exa_joins_highlights(self):
        rows, call = self.run_one("exa", "EXA_API_KEY", {"results": [
            {"title": "T", "url": "https://a", "highlights": ["h1", "h2"]}]})
        self.assertEqual(rows[0]["snippet"], "h1 ... h2")
        self.assertEqual(call[2]["x-api-key"], "k")
        self.assertEqual(call[3]["numResults"], 3)

    def test_serper_maps_link_to_url(self):
        rows, call = self.run_one("serper", "SERPER_API_KEY", {"organic": [
            {"title": "T", "link": "https://a", "snippet": "S"}]})
        self.assertEqual(rows, [{"title": "T", "url": "https://a", "snippet": "S"}])
        self.assertEqual(call[2]["X-API-KEY"], "k")
        self.assertEqual(call[3], {"q": "q", "num": 3})

    def test_ollama_caps_max_results_at_10(self):
        http = fake_http({"https://": {"results": [{"title": "T", "url": "u", "content": "C"}]}})
        search("q", 10, {"OLLAMA_API_KEY": "k"}, http, only="ollama")
        self.assertEqual(http.calls[0][3]["max_results"], 10)
        self.assertEqual(http.calls[0][1], "https://ollama.com/api/web_search")


class FallbackTests(unittest.TestCase):
    ENV = {"BRAVE_API_KEY": "b", "TAVILY_API_KEY": "t", "EXA_API_KEY": "e"}
    GOOD = {"results": [{"title": "T", "url": "u", "content": "C"}]}

    def test_default_order(self):
        self.assertEqual(provider_order({}), ["brave", "tavily", "exa", "serper", "ollama"])

    def test_env_overrides_order(self):
        self.assertEqual(provider_order({"WEBSEARCH_PROVIDERS": " Exa , tavily "}), ["exa", "tavily"])

    def test_falls_back_on_http_error(self):
        http = fake_http({BRAVE: urllib.error.HTTPError("u", 429, "x", {}, None), TAVILY: self.GOOD})
        used, rows = search("q", 5, self.ENV, http)
        self.assertEqual(used, "tavily")
        self.assertEqual(len(rows), 1)

    def test_falls_back_on_empty_results(self):
        http = fake_http({BRAVE: {"web": {"results": []}}, TAVILY: self.GOOD})
        self.assertEqual(search("q", 5, self.ENV, http)[0], "tavily")

    def test_skips_providers_without_keys(self):
        http = fake_http({TAVILY: self.GOOD})
        search("q", 5, {"TAVILY_API_KEY": "t"}, http)
        self.assertEqual(len(http.calls), 1)

    def test_all_fail_reports_each_reason_without_keys(self):
        http = fake_http({BRAVE: urllib.error.HTTPError("u", 401, "x", {}, None), TAVILY: RuntimeError("boom"),
                          EXA: {"results": []}})
        with self.assertRaises(SearchError) as cm:
            search("q", 5, self.ENV, http)
        msg = str(cm.exception)
        for part in ("brave: HTTP 401", "tavily: RuntimeError: boom", "exa: no results"):
            self.assertIn(part, msg)
        self.assertNotIn("Bearer", msg)

    def test_no_keys_at_all(self):
        with self.assertRaises(SearchError) as cm:
            search("q", 5, {}, fake_http({}))
        self.assertIn("BRAVE_API_KEY not set", str(cm.exception))

    def test_unknown_forced_provider(self):
        with self.assertRaises(SearchError):
            search("q", 5, self.ENV, fake_http({}), only="nope")

    def test_truncates_to_n(self):
        many = {"results": [{"title": str(i), "url": "u", "content": "c"} for i in range(8)]}
        used, rows = search("q", 3, {"TAVILY_API_KEY": "t"}, fake_http({TAVILY: many}))
        self.assertEqual(len(rows), 3)


if __name__ == "__main__":
    unittest.main()
