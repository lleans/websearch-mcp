"""Stdio MCP server speaking both protocol eras.

Modern (2026-07-28): stateless, per-request `_meta`, no handshake.
Legacy (2024-11-05 .. 2025-11-25): `initialize` handshake.
The era is decided per request, so no session state is kept.
"""
import json
import os
import sys

from .fetch import fetch
from .keyfile import load_keys
from .providers import PROVIDERS, SearchError, http_json, search

NAME, VERSION = "websearch-mcp", "0.1.0"
MODERN = "2026-07-28"
LEGACY = ["2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05"]
PV_KEY = "io.modelcontextprotocol/protocolVersion"
SI_KEY = "io.modelcontextprotocol/serverInfo"
INSTRUCTIONS = ("web_search tries configured providers in order and falls back on failure. "
                "web_fetch returns readable text for an http(s) URL.")

TOOLS = [
    {"name": "web_search",
     "description": "Search the web. Returns titles, URLs and snippets from the first provider that answers.",
     "inputSchema": {"type": "object", "required": ["query"], "properties": {
         "query": {"type": "string", "description": "Search query."},
         "max_results": {"type": "integer", "minimum": 1, "maximum": 10, "default": 5},
         "provider": {"type": "string", "enum": sorted(PROVIDERS),
                      "description": "Force one provider instead of the fallback order."}}}},
    {"name": "web_fetch",
     "description": "Fetch an http(s) URL and return its readable text.",
     "inputSchema": {"type": "object", "required": ["url"], "properties": {
         "url": {"type": "string", "description": "http:// or https:// URL."},
         "max_chars": {"type": "integer", "minimum": 500, "default": 20000}}}},
]


def _ok(rid, result):
    return {"jsonrpc": "2.0", "id": rid, "result": result}


def _err(rid, code, message, data=None):
    e = {"code": code, "message": message}
    if data is not None:
        e["data"] = data
    return {"jsonrpc": "2.0", "id": rid, "error": e}


SNIPPET_CHARS = 500


def _one_line(text, limit=None):
    text = " ".join(text.split())
    if limit and len(text) > limit:
        text = text[:limit].rstrip() + "..."
    return text


def _text(text, is_error=False):
    return {"content": [{"type": "text", "text": text}], "isError": is_error}


class Server:
    def __init__(self, env=None, http=http_json, get=None):
        self.env = os.environ if env is None else env
        self.http = http
        self.get = get

    # ---- tools ----
    def call_tool(self, name, args):
        try:
            if name == "web_search":
                query = str(args.get("query", "")).strip()
                if not query:
                    return _text("query is required", True)
                n = max(1, min(int(args.get("max_results", 5)), 10))
                used, rows = search(query, n, self.env, self.http, only=args.get("provider"))
                lines = [f"{i}. {_one_line(r['title'])}\n   {r['url']}\n   {_one_line(r['snippet'], SNIPPET_CHARS)}".rstrip()
                         for i, r in enumerate(rows, 1)]
                return _text("\n\n".join(lines) + f"\n\n(via {used})")
            if name == "web_fetch":
                kwargs = {"get": self.get} if self.get else {}
                max_chars = max(500, int(args.get("max_chars", 20000)))
                return _text(fetch(str(args.get("url", "")), max_chars, self.env, self.http, **kwargs))
        except SearchError as exc:
            return _text(str(exc), True)
        except (TypeError, ValueError) as exc:
            return _text(f"invalid arguments: {exc}", True)
        return None

    # ---- protocol ----
    def handle(self, msg):
        if not isinstance(msg, dict) or "method" not in msg:
            return None  # responses or junk from the client: ignore
        rid, method = msg.get("id"), msg["method"]
        params = msg.get("params") or {}
        if "id" not in msg:
            return None  # notification
        meta = params.get("_meta") or {}
        modern = PV_KEY in meta
        if modern and meta[PV_KEY] != MODERN:
            return _err(rid, -32022, "Unsupported protocol version",
                        {"supported": [MODERN] + LEGACY[:1], "requested": meta[PV_KEY]})

        def done(result):
            if modern:
                result = {"resultType": "complete", **result, "_meta": {SI_KEY: {"name": NAME, "version": VERSION}}}
            return _ok(rid, result)

        caps = {"tools": {}}
        if method == "initialize":
            asked = params.get("protocolVersion")
            return _ok(rid, {"protocolVersion": asked if asked in LEGACY else LEGACY[0],
                             "capabilities": caps, "serverInfo": {"name": NAME, "version": VERSION},
                             "instructions": INSTRUCTIONS})
        if method == "ping":
            return done({})
        if method == "server/discover":
            return _ok(rid, {"resultType": "complete", "supportedVersions": [MODERN], "capabilities": caps,
                             "instructions": INSTRUCTIONS, "ttlMs": 3_600_000, "cacheScope": "public",
                             "_meta": {SI_KEY: {"name": NAME, "version": VERSION}}})
        if method == "tools/list":
            extra = {"ttlMs": 300_000, "cacheScope": "public"} if modern else {}
            return done({"tools": TOOLS, **extra})
        if method == "tools/call":
            result = self.call_tool(params.get("name"), params.get("arguments") or {})
            if result is None:
                return _err(rid, -32602, f"Unknown tool: {params.get('name')}")
            return done(result)
        return _err(rid, -32601, f"Method not found: {method}")

    def serve(self, stdin=sys.stdin, stdout=sys.stdout):
        for line in stdin:
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                reply = _err(None, -32700, "Parse error")
            else:
                reply = self.handle(msg)
            if reply is not None:
                stdout.write(json.dumps(reply, ensure_ascii=True, separators=(",", ":")) + "\n")
                stdout.flush()


def main():
    Server(env=load_keys(os.environ)).serve()


if __name__ == "__main__":
    main()
