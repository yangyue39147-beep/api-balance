"""Balance MCP server for the API 余额 extension.

Reads the local MiniMax Code config, finds the provider that serves a model, and asks the
provider adapter for its balance. DeepSeek and MiniMax are built in; any other provider can be
added without code through balance-providers.json.
"""

import json
import os
import sqlite3
import sys
import time
from urllib.parse import urlparse

import providers

HOME = os.environ.get("USERPROFILE") or os.path.expanduser("~")
CONFIG_PATH = os.path.join(HOME, ".minimax", "config.yaml")
RUNTIME_DB = os.path.join(HOME, ".minimax", "v2", "sqlite", "runtime-state.sqlite")

# How long a fetched balance is reused before the provider is asked again.
BALANCE_TTL_S = 20
_balance_cache = {}

TOOLS = [
    {
        "name": "balance",
        "description": "Balance of the API provider that serves the given model (or the session's live model).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "model": {
                    "type": "string",
                    "description": "Source-qualified model (provider/model). Defaults to the session's live model.",
                },
                "sessionId": {
                    "type": "string",
                    "description": "Session id; the live model of that session wins over the model argument.",
                },
            },
        },
    }
]


def log(message):
    sys.stderr.write(str(message) + "\n")


# --------------------------------------------------------------------------- config


def read_config():
    try:
        import yaml
    except ImportError:
        return read_config_fallback()
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as handle:
            return yaml.safe_load(handle) or {}
    except Exception as error:  # noqa: BLE001
        log("config read failed: %r" % (error,))
        return read_config_fallback()


def read_config_fallback():
    """Last resort when PyYAML is missing: enough of the file to find providers and their keys."""
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as handle:
            lines = handle.read().splitlines()
    except Exception as error:  # noqa: BLE001
        log("config unavailable: %r" % (error,))
        return {}
    config = {"custom_provider": {}, "provider": {}}
    section = None
    provider_id = None
    for line in lines:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        indent = len(line) - len(line.lstrip())
        stripped = line.strip()
        if indent == 0:
            section = stripped.split(":")[0]
            if section == "defaultModel":
                config["defaultModel"] = stripped.split(":", 1)[1].strip().strip("'" + chr(34))
            continue
        if section not in ("custom_provider", "provider"):
            continue
        if indent == 2 and stripped.endswith(":"):
            provider_id = stripped[:-1].strip()
            config[section][provider_id] = {"options": {}}
            continue
        if provider_id is None:
            continue
        entry = config[section][provider_id]
        if indent == 4 and stripped.startswith("name:"):
            entry["name"] = stripped.split(":", 1)[1].strip().strip("'" + chr(34))
        if stripped.startswith("baseURL:") or stripped.startswith("apiKey:"):
            key, _, value = stripped.partition(":")
            entry.setdefault("options", {})[key] = value.strip().strip("'" + chr(34))
    return config


def provider_entry(config, provider_id):
    if not provider_id:
        return None
    if provider_id.startswith("custom_provider:"):
        entry = (config.get("custom_provider") or {}).get(provider_id.split(":", 1)[1])
    elif provider_id.startswith("provider:"):
        entry = (config.get("provider") or {}).get(provider_id.split(":", 1)[1])
    else:
        entry = (config.get("provider") or {}).get(provider_id)
    if not isinstance(entry, dict):
        return None
    options = entry.get("options") or {}
    return (entry.get("name") or provider_id, options.get("baseURL") or "", options.get("apiKey") or "")


# --------------------------------------------------------------------------- session model


def session_model(session_id):
    """The model the session is really on, read from the runtime state.

    The model an invocation sees is a snapshot taken when it started, so right after switching
    models it can still name the previous one. The runtime state is the live answer.
    """
    if not session_id:
        return ""
    try:
        connection = sqlite3.connect("file:" + RUNTIME_DB + "?mode=ro", uri=True)
        try:
            row = connection.execute(
                "SELECT extra_data_json FROM local_runtime_sessions WHERE session_id=?",
                (session_id,),
            ).fetchone()
        finally:
            connection.close()
    except Exception as error:  # noqa: BLE001
        log("session model read failed: %r" % (error,))
        return ""
    if not row or not row[0]:
        return ""
    try:
        data = json.loads(row[0])
    except Exception:
        return ""
    return str(data.get("effectiveModel") or "")


# --------------------------------------------------------------------------- lookup


def cached(provider_key, fetch):
    """Ask the provider at most once per BALANCE_TTL_S for the same provider."""
    now = time.time()
    entry = _balance_cache.get(provider_key)
    if entry and now - entry[0] < BALANCE_TTL_S:
        cached_result = dict(entry[1])
        cached_result["cached"] = True
        return cached_result
    result = fetch()
    if result.get("ok"):
        _balance_cache[provider_key] = (now, result)
    return result


def lookup(model, session_id=""):
    config = read_config()
    live = session_model(session_id)
    qualified = live or model or config.get("defaultModel") or ""
    provider_id, _, model_name = qualified.rpartition("/")
    if not provider_id:
        provider_id, model_name = qualified, ""
    resolved = provider_entry(config, provider_id)
    if resolved is None:
        return {
            "ok": False,
            "source": "unknown",
            "provider": provider_id or qualified,
            "model": model_name,
            "message": "config.yaml 里找不到该 provider：" + str(provider_id),
        }
    name, base_url, api_key = resolved
    display_name = name.split(" (")[0].strip() or name
    result = {
        "provider": provider_id,
        "provider_name": display_name,
        "provider_label": name,
        "model": model_name,
        "base_url": base_url,
        "session_model": qualified,
    }
    if not base_url:
        result.update({"ok": False, "source": "unknown", "message": "该 provider 没有配置 baseURL。"})
        return result
    result.update(cached(provider_id, lambda: providers.query(base_url, api_key, display_name)))
    return result


# --------------------------------------------------------------------------- mcp loop


def answer(method, params):
    if method == "initialize":
        return {
            "protocolVersion": (params or {}).get("protocolVersion", "2025-06-18"),
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "api-balance", "version": "1.0.0"},
        }
    if method == "tools/list":
        return {"tools": TOOLS}
    if method == "tools/call":
        name = (params or {}).get("name")
        if name != "balance":
            return {"content": [{"type": "text", "text": "Unknown tool " + str(name)}], "isError": True}
        args = (params or {}).get("arguments") or {}
        try:
            payload = lookup(args.get("model"), args.get("sessionId") or "")
        except Exception as error:  # noqa: BLE001
            payload = {"ok": False, "source": "error", "message": repr(error)}
        return {"content": [{"type": "text", "text": json.dumps(payload)}]}
    return None


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except Exception:
            continue
        identifier = message.get("id")
        if identifier is None:
            continue
        result = answer(message.get("method"), message.get("params"))
        if result is None:
            reply = {
                "jsonrpc": "2.0",
                "id": identifier,
                "error": {"code": -32601, "message": "Unknown method " + str(message.get("method"))},
            }
        else:
            reply = {"jsonrpc": "2.0", "id": identifier, "result": result}
        sys.stdout.write(json.dumps(reply) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
