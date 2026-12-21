"""Search providers. Each is (env var, request builder, result parser).

Result shape everywhere: {"title": str, "url": str, "snippet": str}.
Keys only ever travel in request headers, so error text built from
exceptions cannot leak them.
"""
import html
import json
import re
import ssl
import urllib.error
import urllib.parse
import urllib.request
from typing import Callable, NamedTuple

import truststore

TIMEOUT = 20
DEFAULT_ORDER = ["brave", "tavily", "exa", "serper", "ollama"]

# One shared context, using the OS trust store (Keychain, CryptoAPI or OpenSSL
# paths). truststore.SSLContext verifies certificates and hostnames, and it is
# used directly rather than through inject_into_ssl(), which libraries must not call.
_TLS_CONTEXT = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)


class SearchError(Exception):
    pass


def make_ssl_context() -> ssl.SSLContext:
    """Return the shared TLS context. It always verifies certificates and hostnames."""
    return _TLS_CONTEXT


def http_json(method, url, headers, body=None, timeout=TIMEOUT):
    """Send a JSON request, return the decoded JSON response."""
    data = json.dumps(body).encode() if body is not None else None
    hdrs = {"User-Agent": "websearch-mcp", "Accept": "application/json", **headers}
    if data is not None:
        hdrs["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    with urllib.request.urlopen(req, timeout=timeout, context=make_ssl_context()) as resp:
        return json.loads(resp.read())


def describe(exc: Exception) -> str:
    if isinstance(exc, urllib.error.HTTPError):
        return f"HTTP {exc.code}"
    if isinstance(exc, urllib.error.URLError):
        return f"network error ({exc.reason})"
    return f"{type(exc).__name__}: {exc}"


def _plain(text):
    """Strip HTML tags (Brave wraps matches in <strong>) and decode entities."""
    return html.unescape(re.sub(r"<[^>]+>", "", text or ""))


def _row(title, url, snippet):
    return {"title": _plain(title), "url": url or "", "snippet": _plain(snippet)}


# ---- request builders: (query, n, key) -> (method, url, headers, body) ----

def _brave_req(q, n, key):
    qs = urllib.parse.urlencode({"q": q, "count": min(n, 20)})
    return ("GET", f"https://api.search.brave.com/res/v1/web/search?{qs}",
            {"X-Subscription-Token": key}, None)


def _tavily_req(q, n, key):
    return ("POST", "https://api.tavily.com/search",
            {"Authorization": f"Bearer {key}"}, {"query": q, "max_results": n})


def _exa_req(q, n, key):
    return ("POST", "https://api.exa.ai/search", {"x-api-key": key},
            {"query": q, "numResults": n, "contents": {"highlights": True}})


def _serper_req(q, n, key):
    return ("POST", "https://google.serper.dev/search", {"X-API-KEY": key},
            {"q": q, "num": n})


def _ollama_req(q, n, key):
    return ("POST", "https://ollama.com/api/web_search",
            {"Authorization": f"Bearer {key}"}, {"query": q, "max_results": min(n, 10)})


# ---- response parsers: json -> list of rows ----

def _brave_parse(d):
    return [_row(r.get("title"), r.get("url"), r.get("description"))
            for r in (d.get("web") or {}).get("results", [])]


def _tavily_parse(d):
    return [_row(r.get("title"), r.get("url"), r.get("content")) for r in d.get("results", [])]


def _exa_parse(d):
    out = []
    for r in d.get("results", []):
        snippet = " ... ".join(r.get("highlights") or []) or r.get("text") or r.get("summary")
        out.append(_row(r.get("title"), r.get("url"), snippet))
    return out


def _serper_parse(d):
    return [_row(r.get("title"), r.get("link"), r.get("snippet")) for r in d.get("organic", [])]


def _ollama_parse(d):
    return [_row(r.get("title"), r.get("url"), r.get("content")) for r in d.get("results", [])]


class Provider(NamedTuple):
    env: str
    build: Callable
    parse: Callable


PROVIDERS = {
    "brave": Provider("BRAVE_API_KEY", _brave_req, _brave_parse),
    "tavily": Provider("TAVILY_API_KEY", _tavily_req, _tavily_parse),
    "exa": Provider("EXA_API_KEY", _exa_req, _exa_parse),
    "serper": Provider("SERPER_API_KEY", _serper_req, _serper_parse),
    "ollama": Provider("OLLAMA_API_KEY", _ollama_req, _ollama_parse),
}


def provider_order(env) -> list[str]:
    raw = env.get("WEBSEARCH_PROVIDERS", "")
    names = [n.strip().lower() for n in raw.split(",") if n.strip()]
    return names or list(DEFAULT_ORDER)


def search(query, n, env, http=http_json, only=None):
    """Try providers in order; return (provider_name, rows). Raise SearchError if all fail."""
    errors = []
    for name in ([only] if only else provider_order(env)):
        spec = PROVIDERS.get(name)
        if spec is None:
            errors.append(f"{name}: unknown provider")
            continue
        key = env.get(spec.env)
        if not key:
            errors.append(f"{name}: {spec.env} not set")
            continue
        try:
            rows = spec.parse(http(*spec.build(query, n, key)))
        except Exception as exc:  # noqa: BLE001 - any failure means "try the next one"
            errors.append(f"{name}: {describe(exc)}")
            continue
        if rows:
            return name, rows[:n]
        errors.append(f"{name}: no results")
    raise SearchError("; ".join(errors) or "no providers configured")
