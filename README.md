# websearch-mcp

A small stdio [MCP](https://modelcontextprotocol.io) server with two tools:

- **`web_search`**: search the web. It tries several search providers in order and falls back to the next one when a provider fails or returns nothing.
- **`web_fetch`**: fetch an `http://` or `https://` URL and return its readable text. Plain HTTP is tried first; Firecrawl and Ollama are fallbacks for pages that plain HTTP cannot read.

Its one runtime dependency is [`truststore`](https://github.com/sethmlarson/truststore), a pure-Python package that makes TLS verification use the operating system's certificate store. Everything else is the Python standard library.

## Providers and fallback

| Provider | Used for | Key env var |
|---|---|---|
| Brave | search | `BRAVE_API_KEY` |
| Tavily | search | `TAVILY_API_KEY` |
| Exa | search | `EXA_API_KEY` |
| Serper | search | `SERPER_API_KEY` |
| Ollama | search and fetch | `OLLAMA_API_KEY` |
| Firecrawl | fetch | `FIRECRAWL_API_KEY` |

- **Search order** defaults to `brave,tavily,exa,serper,ollama`. Set `WEBSEARCH_PROVIDERS` to change it, for example `WEBSEARCH_PROVIDERS=exa,brave`.
- **Providers without a key are skipped.** If every provider fails or has no key, the tool returns an error that lists the reason for each one.
- The `web_search` tool also takes a `provider` argument to force one provider.
- **Fetch order** is direct HTTP, then Firecrawl (if its key is set), then Ollama (if its key is set). A route counts as failed when it errors or returns under 200 characters of text, which usually means a JavaScript-only page.

## Install

Install as a user tool (puts `websearch-mcp` on your PATH):

```sh
uv tool install git+https://github.com/lleans/websearch-mcp
uv tool upgrade websearch-mcp
```

From a local clone, run without installing:

```sh
uv run websearch-mcp
```

## Configuration

Set provider keys as environment variables. Keys are never accepted as command-line arguments. Set only the keys you have.

| Variable | Required | Purpose |
|---|---|---|
| `BRAVE_API_KEY` | no | Brave Search key |
| `TAVILY_API_KEY` | no | Tavily key |
| `EXA_API_KEY` | no | Exa key |
| `SERPER_API_KEY` | no | Serper key |
| `OLLAMA_API_KEY` | no | Ollama web search and fetch key |
| `FIRECRAWL_API_KEY` | no | Firecrawl key, used only by `web_fetch` as a fallback |
| `WEBSEARCH_PROVIDERS` | no | Search fallback order (default `brave,tavily,exa,serper,ollama`) |

`env.example` lists the same variables with empty values.

### MCP client configuration (stdio)

Most MCP clients take a JSON entry like this. Replace the placeholder values:

```json
{
  "mcpServers": {
    "websearch": {
      "command": "websearch-mcp",
      "env": {
        "BRAVE_API_KEY": "<your-brave-api-key>",
        "WEBSEARCH_PROVIDERS": "brave,tavily"
      }
    }
  }
}
```

## Behaviour

- Failures inside a tool call (bad input, every provider failing, fetch failing) come back as a normal tool result with `isError: true` and a text message. They are not JSON-RPC protocol errors. Only an unknown tool name or method gets a protocol error.
- Requests are handled one at a time, in the order they arrive.
- `web_fetch` accepts only `http://` and `https://` URLs.
- The server speaks both the stateless 2026-07-28 MCP protocol (per-request `_meta`, `server/discover`) and the legacy `initialize` handshake (2024-11-05 through 2025-11-25).
- TLS: certificates are verified against the OS trust store through `truststore`, and verification is never disabled.

## Memory

Measured on macOS (arm64) with the tool's Python 3.12.12, using `ps -o rss=` on the running server process:

- Idle at startup: about 26.4 MB (27,024 KB).
- Idle after six requests (discover, initialize, two `tools/list`, a `web_fetch`, and a `web_search` with no keys): about 30.9 MB (31,680 KB).

These are single measurements on one machine, not a benchmark.

## Key file (no secrets in MCP configs)

If a provider variable is missing from the environment, the server reads it from `~/.config/websearch-mcp/keys.env` (override the path with `WEBSEARCH_KEYS_FILE`). Format: `KEY=VALUE` per line; `#` comments and blank lines are ignored; only the variables in the table above are read. Real environment variables always win. Keep the file private (`chmod 600`). This lets one key-free entry (`{"command": "websearch-mcp"}`) work in every MCP client.

## Limitations

- **Verified live (Dec 2026, macOS):** `web_search` against Brave, Tavily, Exa and Serper, the default fallback chain, and the Firecrawl scrape route of `web_fetch`. Direct `web_fetch` of `https://example.com` also works on a fresh install.
- **Ollama** (`web_search` and its `web_fetch` route) is implemented from its documentation but has not returned results: the API answered `402` asking for usage credits, so its response parsing is covered only by unit tests.
- Linux and Windows trust-store behaviour has not been tested.

## Development

```sh
uv run python -m unittest discover -s tests
```

The tests need no network and no API keys.
