"""Optional key file: fills provider keys that are missing from the environment.

Lets one key-free MCP entry work in every harness, with no secrets in their configs.
Default path: ~/.config/websearch-mcp/keys.env (override with WEBSEARCH_KEYS_FILE).
Format: KEY=VALUE per line; blank lines and lines starting with # are ignored.
Real environment variables always win over the file.
"""
import os
from pathlib import Path

KNOWN = {"BRAVE_API_KEY", "TAVILY_API_KEY", "EXA_API_KEY", "SERPER_API_KEY",
         "OLLAMA_API_KEY", "FIRECRAWL_API_KEY", "WEBSEARCH_PROVIDERS"}


def key_file_path(env) -> Path:
    return Path(env.get("WEBSEARCH_KEYS_FILE") or Path.home() / ".config" / "websearch-mcp" / "keys.env")


def load_keys(env) -> dict:
    """Return a copy of env with missing known variables filled from the key file."""
    merged = dict(env)
    try:
        text = key_file_path(env).read_text()
    except OSError:
        return merged
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        name, value = name.strip(), value.strip().strip("'\"")
        if name in KNOWN and value and not merged.get(name):
            merged[name] = value
    return merged
