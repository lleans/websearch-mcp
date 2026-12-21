"""web_fetch: plain HTTP first, then Firecrawl, then Ollama for pages HTTP cannot read."""
import re
import urllib.request
from html.parser import HTMLParser

from .providers import TIMEOUT, SearchError, describe, http_json, make_ssl_context

MAX_BYTES = 2_000_000
MIN_USEFUL_CHARS = 200  # shorter than this usually means a JS shell, so try a fallback
_SKIP = {"script", "style", "noscript", "svg", "template", "head"}
_BLOCK = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6",
          "section", "article", "pre", "blockquote", "table", "ul", "ol"}


class _Text(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts, self.title, self._skip, self._in_title = [], "", 0, False

    def handle_starttag(self, tag, attrs):
        if tag == "title":
            self._in_title = True
        if tag in _SKIP:
            self._skip += 1
        elif tag in _BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        if tag in _SKIP and self._skip:
            self._skip -= 1
        elif tag in _BLOCK:
            self.parts.append("\n")

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        elif not self._skip:
            self.parts.append(data)


def html_to_text(html: str) -> str:
    p = _Text()
    p.feed(html)
    p.close()
    body = re.sub(r"[ \t\r\f\v]+", " ", "".join(p.parts))
    body = re.sub(r"\n\s*\n+", "\n\n", body).strip()
    title = p.title.strip()
    return f"{title}\n\n{body}" if title and body else (title or body)


def http_get(url: str):
    """Return (content_type, text) for a GET, reading at most MAX_BYTES."""
    req = urllib.request.Request(url, headers={"User-Agent": "websearch-mcp", "Accept": "text/html,*/*"})
    with urllib.request.urlopen(req, timeout=TIMEOUT, context=make_ssl_context()) as resp:
        ctype = resp.headers.get("Content-Type", "")
        raw = resp.read(MAX_BYTES)
        charset = resp.headers.get_content_charset() or "utf-8"
    return ctype, raw.decode(charset, errors="replace")


def _direct(url, get):
    ctype, text = get(url)
    if "html" in ctype.lower():
        return html_to_text(text)
    if ctype.lower().startswith("text/") or "json" in ctype.lower() or "xml" in ctype.lower():
        return text.strip()
    raise SearchError(f"unsupported content type {ctype or 'unknown'}")


def _firecrawl(url, key, http):
    d = http("POST", "https://api.firecrawl.dev/v2/scrape", {"Authorization": f"Bearer {key}"},
             {"url": url, "formats": ["markdown"]})
    return ((d.get("data") or {}).get("markdown") or "").strip()


def _ollama(url, key, http):
    d = http("POST", "https://ollama.com/api/web_fetch", {"Authorization": f"Bearer {key}"}, {"url": url})
    title, content = (d.get("title") or "").strip(), (d.get("content") or "").strip()
    return f"{title}\n\n{content}".strip() if title else content


def fetch(url, max_chars, env, http=http_json, get=http_get):
    """Return page text (truncated to max_chars). Raise SearchError if every route fails."""
    if not re.match(r"^https?://", url, re.I):
        raise SearchError("only http:// and https:// URLs are supported")
    errors, best = [], ""
    routes = [("direct", lambda: _direct(url, get))]
    if env.get("FIRECRAWL_API_KEY"):
        routes.append(("firecrawl", lambda: _firecrawl(url, env["FIRECRAWL_API_KEY"], http)))
    if env.get("OLLAMA_API_KEY"):
        routes.append(("ollama", lambda: _ollama(url, env["OLLAMA_API_KEY"], http)))
    for name, run in routes:
        try:
            text = run()
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{name}: {describe(exc)}")
            continue
        if len(text) >= MIN_USEFUL_CHARS:
            best = text
            break
        errors.append(f"{name}: page text too short")
        best = best or text
    if not best:
        raise SearchError("; ".join(errors))
    if len(best) > max_chars:
        best = best[:max_chars] + f"\n\n[truncated at {max_chars} characters]"
    return best
