import io
import json
import unittest

from websearch_mcp.server import MODERN, PV_KEY, SI_KEY, Server

GOOD = {"results": [{"title": "T", "url": "https://a", "content": "C"}]}
ENV = {"TAVILY_API_KEY": "t"}


def srv(http=None):
    return Server(env=ENV, http=http or (lambda m, u, h, b=None: GOOD))


def req(method, params=None, rid=1, modern=False):
    params = dict(params or {})
    if modern:
        params["_meta"] = {PV_KEY: MODERN}
    return {"jsonrpc": "2.0", "id": rid, "method": method, "params": params}


class LegacyTests(unittest.TestCase):
    def test_initialize_echoes_supported_version(self):
        r = srv().handle(req("initialize", {"protocolVersion": "2025-06-18"}))["result"]
        self.assertEqual(r["protocolVersion"], "2025-06-18")
        self.assertIn("tools", r["capabilities"])
        self.assertNotIn("resultType", r)

    def test_initialize_unknown_version_gets_newest_legacy(self):
        r = srv().handle(req("initialize", {"protocolVersion": "1999-01-01"}))["result"]
        self.assertEqual(r["protocolVersion"], "2025-11-25")

    def test_notification_gets_no_reply(self):
        self.assertIsNone(srv().handle({"jsonrpc": "2.0", "method": "notifications/initialized"}))

    def test_tools_list_has_both_tools_no_modern_fields(self):
        r = srv().handle(req("tools/list"))["result"]
        self.assertEqual([t["name"] for t in r["tools"]], ["web_search", "web_fetch"])
        self.assertNotIn("ttlMs", r)

    def test_ping(self):
        self.assertEqual(srv().handle(req("ping"))["result"], {})


class ModernTests(unittest.TestCase):
    def test_discover(self):
        r = srv().handle(req("server/discover", modern=True))["result"]
        self.assertEqual(r["supportedVersions"], [MODERN])
        self.assertEqual(r["resultType"], "complete")
        self.assertEqual(r["_meta"][SI_KEY]["name"], "websearch-mcp")
        self.assertIn("ttlMs", r)
        self.assertIn(r["cacheScope"], ("public", "private"))

    def test_tools_list_modern_fields(self):
        r = srv().handle(req("tools/list", modern=True))["result"]
        self.assertEqual((r["resultType"], r["cacheScope"]), ("complete", "public"))
        self.assertIn("ttlMs", r)

    def test_call_works_without_any_handshake(self):
        r = srv().handle(req("tools/call", {"name": "web_search", "arguments": {"query": "x"}}, modern=True))["result"]
        self.assertEqual(r["resultType"], "complete")
        self.assertFalse(r["isError"])
        self.assertIn("(via tavily)", r["content"][0]["text"])

    def test_unsupported_version_error(self):
        m = req("tools/list")
        m["params"]["_meta"] = {PV_KEY: "1900-01-01"}
        e = srv().handle(m)["error"]
        self.assertEqual(e["code"], -32022)
        self.assertEqual(e["data"]["requested"], "1900-01-01")
        self.assertIn(MODERN, e["data"]["supported"])


class ToolTests(unittest.TestCase):
    def call(self, name, args, s=None):
        return (s or srv()).handle(req("tools/call", {"name": name, "arguments": args}))

    def test_search_formats_results(self):
        text = self.call("web_search", {"query": "x"})["result"]["content"][0]["text"]
        self.assertIn("1. T\n   https://a\n   C", text)

    def test_search_snippets_are_collapsed_to_one_line(self):
        msg = {"results": [{"title": "a\n b", "url": "https://a", "content": "c\n\n  d"}]}
        text = self.call("web_search", {"query": "x"}, srv(lambda m, u, h, b=None: msg))["result"]["content"][0]["text"]
        self.assertIn("1. a b\n   https://a\n   c d", text)

    def test_long_snippets_are_capped(self):
        msg = {"results": [{"title": "T", "url": "https://a", "content": "word " * 400}]}
        text = self.call("web_search", {"query": "x"}, srv(lambda m, u, h, b=None: msg))["result"]["content"][0]["text"]
        snippet = text.split("\n   ")[2].split("\n")[0]
        self.assertLessEqual(len(snippet), 503)
        self.assertGreater(len(snippet), 480)
        self.assertTrue(snippet.endswith("..."))

    def test_search_failure_is_tool_error_not_protocol_error(self):
        def boom(m, u, h, b=None):
            raise RuntimeError("down")
        r = self.call("web_search", {"query": "x"}, srv(boom))["result"]
        self.assertTrue(r["isError"])
        self.assertIn("tavily: RuntimeError: down", r["content"][0]["text"])

    def test_empty_query(self):
        self.assertTrue(self.call("web_search", {"query": "  "})["result"]["isError"])

    def test_bad_max_results(self):
        self.assertTrue(self.call("web_search", {"query": "x", "max_results": "many"})["result"]["isError"])

    def test_max_results_clamped(self):
        seen = []

        def http(m, u, h, b=None):
            seen.append(b)
            return GOOD
        self.call("web_search", {"query": "x", "max_results": 99}, srv(http))
        self.assertEqual(seen[0]["max_results"], 10)

    def test_fetch_non_http_is_tool_error(self):
        r = self.call("web_fetch", {"url": "file:///etc/passwd"})["result"]
        self.assertTrue(r["isError"])

    def test_unknown_tool_and_method(self):
        self.assertEqual(self.call("nope", {})["error"]["code"], -32602)
        self.assertEqual(srv().handle(req("resources/list"))["error"]["code"], -32601)


class WireTests(unittest.TestCase):
    def test_serve_roundtrip_and_parse_error(self):
        lines = [json.dumps(req("ping")), "not json", "", json.dumps({"jsonrpc": "2.0", "method": "x"})]
        out = io.StringIO()
        srv().serve(io.StringIO("\n".join(lines) + "\n"), out)
        replies = [json.loads(l) for l in out.getvalue().splitlines()]
        self.assertEqual(len(replies), 2)
        self.assertEqual(replies[0]["result"], {})
        self.assertEqual(replies[1]["error"]["code"], -32700)

    def test_output_is_single_line_per_message(self):
        out = io.StringIO()
        s = srv(lambda m, u, h, b=None: {"results": [{"title": "a\nb", "url": "u", "content": "c\nd"}]})
        s.serve(io.StringIO(json.dumps(req("tools/call", {"name": "web_search", "arguments": {"query": "x"}})) + "\n"), out)
        self.assertEqual(len(out.getvalue().splitlines()), 1)


if __name__ == "__main__":
    unittest.main()
