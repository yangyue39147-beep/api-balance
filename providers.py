"""Provider adapters: turn one API base URL + key into a balance figure.

Every provider that exposes a prepaid balance does it differently, and most do not expose one
at all. This module keeps the provider-specific part in one small place: a registry of adapters
plus a file-driven adapter so a provider can be added without touching the code.
"""

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request

TRANSIENT_STATUS = {0, 408, 425, 429, 500, 502, 503, 504}
PACKAGE_DIR = os.path.dirname(os.path.abspath(__file__))
PROVIDERS_FILE = os.environ.get("BALANCE_PROVIDERS_FILE") or os.path.join(PACKAGE_DIR, "balance-providers.json")


def log(message):
    import sys

    sys.stderr.write(str(message) + "\n")


def as_float(value):
    if value is None:
        return None
    try:
        return float(str(value).replace(",", "").strip())
    except Exception:
        return None


def request(method, url, headers=None, body=None, timeout=10, attempts=3):
    """One HTTP call, retried only for failures worth retrying."""
    data = body.encode("utf-8") if body else None
    status, text = 0, ""
    for attempt in range(attempts):
        req = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as response:
                return response.status, response.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as error:
            status, text = error.code, error.read().decode("utf-8", "replace")
        except Exception as error:  # noqa: BLE001
            status, text = 0, str(error)
        if status not in TRANSIENT_STATUS:
            return status, text
        if attempt + 1 < attempts:
            time.sleep(0.4 * (attempt + 1))
    return status, text


def get_json(url, headers):
    status, text = request("GET", url, headers)
    if status != 200:
        return status, None, text
    try:
        return status, json.loads(text), text
    except Exception:
        return status, None, text


def pick(payload, paths):
    """First value found among dotted paths such as "data.available_balance"."""
    for path in paths:
        current = payload
        for part in path.split("."):
            if isinstance(current, dict) and part in current:
                current = current[part]
            elif isinstance(current, list) and part.isdigit() and int(part) < len(current):
                current = current[int(part)]
            else:
                current = None
                break
        if current is not None and current != "":
            return path, current
    return None, None


def origins_for(base_url, alternatives):
    parsed = urllib.parse.urlparse(base_url)
    origin = "%s://%s" % (parsed.scheme or "https", parsed.hostname or "")
    result = [origin]
    host = (parsed.hostname or "").lower()
    if alternatives and any(word in host for word in alternatives.get("hosts", [])):
        for extra in alternatives.get("origins", []):
            if extra not in result:
                result.append(extra)
    return origin, result


# --------------------------------------------------------------------------- adapters


def fetch_deepseek(base_url, api_key, name, spec):
    origin, origins = origins_for(base_url, None)
    last = (0, "")
    for candidate in origins:
        status, payload, text = get_json(candidate + "/user/balance", {"Authorization": "Bearer " + api_key, "Accept": "application/json"})
        last = (status, text)
        if status != 200 or not isinstance(payload, dict):
            continue
        infos = payload.get("balance_infos") or []
        if not infos:
            continue
        first = infos[0]
        total = as_float(first.get("total_balance"))
        if total is None:
            continue
        return {
            "ok": True,
            "source": "deepseek",
            "currency": first.get("currency") or "CNY",
            "total": total,
            "cash": as_float(first.get("topped_up_balance")),
            "voucher": as_float(first.get("granted_balance")),
            "available": bool(payload.get("is_available", True)),
            "via": candidate,
        }
    return failure("deepseek", last, "DeepSeek 余额接口没有返回可用数据")


def fetch_minimax(base_url, api_key, name, spec):
    origin, origins = origins_for(
        base_url,
        {"hosts": ["minimax"], "origins": ["https://api.minimaxi.com", "https://www.minimaxi.com"]},
    )
    if api_key.startswith("sk-cp"):
        # A Token Plan subscription key reports remaining quota, not money.
        for candidate in origins:
            status, payload, _ = get_json(candidate + "/v1/token_plan/remains", {"Authorization": "Bearer " + api_key, "Accept": "application/json"})
            if status != 200 or not isinstance(payload, dict):
                continue
            percent = _minimax_percent(payload)
            if percent is not None:
                return {
                    "ok": True,
                    "source": "minimax_token_plan",
                    "currency": "percent",
                    "total": percent,
                    "has_plan": True,
                    "via": candidate,
                }
        return failure("minimax_token_plan", (0, ""), "订阅额度接口没有返回可用数据")

    # The pay-as-you-go balance a normal API key can read. Note: the path is not under /v1.
    last = (0, "")
    for candidate in origins:
        status, payload, text = get_json(candidate + "/account/query_balance", {"Authorization": "Bearer " + api_key, "Accept": "application/json"})
        last = (status, text)
        if status != 200 or not isinstance(payload, dict):
            continue
        base = payload.get("base_resp") or {}
        if base.get("status_code"):
            continue
        total = as_float(payload.get("available_amount"))
        if total is None:
            total = as_float(payload.get("total_balance"))
        if total is None:
            total = as_float((payload.get("data") or {}).get("available_amount"))
        if total is None:
            continue
        return {
            "ok": True,
            "source": "minimax_balance",
            "currency": "CNY",
            "total": total,
            "cash": as_float(payload.get("cash_balance")),
            "voucher": as_float(payload.get("voucher_balance")),
            "owed": as_float(payload.get("owed_amount")),
            "alert_threshold": payload.get("balance_alert_threshold"),
            "via": candidate,
        }
    return failure("minimax_balance", last, "MiniMax 余额接口没有返回可用数据")


def _minimax_percent(payload):
    models = payload.get("model_remains") or []
    for item in models:
        percent = as_float(item.get("current_interval_remaining_percent"))
        if percent is not None:
            return percent
    total = as_float(payload.get("current_interval_total_count"))
    used = as_float(payload.get("current_interval_usage_count"))
    if total and used is not None and total > 0:
        return round(used / total * 100, 1)
    return None


def fetch_moonshot(base_url, api_key, name, spec):
    origin, origins = origins_for(base_url, None)
    last = (0, "")
    for candidate in origins:
        status, payload, text = get_json(candidate + "/v1/users/me/balance", {"Authorization": "Bearer " + api_key, "Accept": "application/json"})
        last = (status, text)
        if status != 200 or not isinstance(payload, dict):
            continue
        data = payload.get("data") if isinstance(payload.get("data"), dict) else payload
        total = as_float(data.get("available_balance"))
        if total is None:
            continue
        return {
            "ok": True,
            "source": "moonshot",
            "currency": "CNY",
            "total": total,
            "cash": as_float(data.get("cash_balance")),
            "voucher": as_float(data.get("voucher_balance")),
            "via": candidate,
        }
    return failure("moonshot", last, "Moonshot 余额接口没有返回可用数据")


def fetch_siliconflow(base_url, api_key, name, spec):
    origin, origins = origins_for(base_url, None)
    last = (0, "")
    for candidate in origins:
        status, payload, text = get_json(candidate + "/v1/user/info", {"Authorization": "Bearer " + api_key, "Accept": "application/json"})
        last = (status, text)
        if status != 200 or not isinstance(payload, dict):
            continue
        data = payload.get("data") if isinstance(payload.get("data"), dict) else payload
        total = as_float(data.get("totalBalance"))
        if total is None:
            total = as_float(data.get("balance"))
        if total is None:
            continue
        return {
            "ok": True,
            "source": "siliconflow",
            "currency": "CNY",
            "total": total,
            "cash": as_float(data.get("chargeBalance")),
            "voucher": as_float(data.get("balance")),
            "via": candidate,
        }
    return failure("siliconflow", last, "SiliconFlow 余额接口没有返回可用数据")


def fetch_openrouter(base_url, api_key, name, spec):
    origin, origins = origins_for(base_url, None)
    last = (0, "")
    for candidate in origins:
        status, payload, text = get_json(candidate + "/api/v1/credits", {"Authorization": "Bearer " + api_key, "Accept": "application/json"})
        last = (status, text)
        if status != 200 or not isinstance(payload, dict):
            continue
        data = payload.get("data") if isinstance(payload.get("data"), dict) else payload
        credit = as_float(data.get("total_credits"))
        used = as_float(data.get("total_usage"))
        if credit is None or used is None:
            continue
        return {
            "ok": True,
            "source": "openrouter",
            "currency": "USD",
            "total": round(credit - used, 4),
            "purchased": credit,
            "used": used,
            "via": candidate,
        }
    return failure("openrouter", last, "OpenRouter 余额接口没有返回可用数据")


def fetch_zhipu(base_url, api_key, name, spec):
    # bigmodel.cn 端点已用真实账户实测（控制台内部接口，非官方公开 API）。
    # z.ai 国际站同一路径是 best-effort 尝试，失败时优雅降级。
    origin, origins = origins_for(
        base_url,
        {"hosts": ["bigmodel", "zhipu", "z.ai"], "origins": ["https://open.bigmodel.cn", "https://api.z.ai"]},
    )
    last = (0, "")
    for candidate in origins:
        status, payload, text = get_json(
            candidate + "/api/biz/account/query-customer-account-report",
            {"Authorization": "Bearer " + api_key, "Accept": "application/json"},
        )
        last = (status, text)
        if status != 200 or not isinstance(payload, dict):
            continue
        data = payload.get("data") if isinstance(payload.get("data"), dict) else payload
        total = as_float(data.get("availableBalance"))
        if total is None:
            total = as_float(data.get("balance"))
        if total is None:
            continue
        return {
            "ok": True,
            "source": "zhipu",
            "currency": "USD" if "z.ai" in candidate else "CNY",
            "total": total,
            "cash": as_float(data.get("rechargeAmount")),
            "voucher": as_float(data.get("giveAmount")),
            "frozen": as_float(data.get("frozenBalance")),
            "used": as_float(data.get("totalSpendAmount")),
            "via": candidate,
        }
    return failure("zhipu", last, "智谱余额接口没有返回可用数据（Coding Plan 套餐额度暂不在支持范围）")


# --------------------------------------------------------------------------- registry

# match: substrings looked for in the host name. first match wins.
BUILTIN_ADAPTERS = [
    {"id": "deepseek", "label": "DeepSeek", "match": ["deepseek"], "fetch": fetch_deepseek},
    {"id": "minimax", "label": "MiniMax", "match": ["minimax", "minimaxi"], "fetch": fetch_minimax},
    {"id": "moonshot", "label": "Moonshot", "match": ["moonshot", "kimi"], "fetch": fetch_moonshot},
    {"id": "siliconflow", "label": "SiliconFlow", "match": ["siliconflow"], "fetch": fetch_siliconflow},
    {"id": "openrouter", "label": "OpenRouter", "match": ["openrouter"], "fetch": fetch_openrouter},
    {"id": "zhipu", "label": "智谱 BigModel", "match": ["bigmodel", "zhipu", "z.ai"], "fetch": fetch_zhipu},
]


def load_custom_providers():
    """Adapters described in balance-providers.json, so a provider needs no code change."""
    try:
        with open(PROVIDERS_FILE, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except FileNotFoundError:
        return []
    except Exception as error:  # noqa: BLE001
        log("providers file ignored: %r" % (error,))
        return []
    entries = data.get("providers") if isinstance(data, dict) else None
    if not isinstance(entries, list):
        return []
    adapters = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        match = entry.get("match") or entry.get("host")
        if not match:
            continue
        adapters.append(
            {
                "id": entry.get("id") or str(match),
                "label": entry.get("label") or entry.get("id") or str(match),
                "match": [match] if isinstance(match, str) else list(match),
                "fetch": make_custom_fetcher(entry),
            }
        )
    return adapters


def make_custom_fetcher(entry):
    path = entry.get("path") or "/v1/balance"
    auth = (entry.get("auth") or "bearer").lower()
    currency = entry.get("currency") or "CNY"
    amounts = entry.get("amount_paths") or ["data.balance", "balance", "data.available_balance"]
    cash_paths = entry.get("cash_paths") or []
    voucher_paths = entry.get("voucher_paths") or []
    header_name = entry.get("header") or "Authorization"

    def fetch(base_url, api_key, name, spec):
        origin, origins = origins_for(base_url, None)
        last = (0, "")
        for candidate in origins:
            url = candidate + path
            headers = {"Accept": "application/json"}
            if auth == "query":
                url += ("&" if "?" in url else "?") + urllib.parse.urlencode({header_name: api_key})
            elif auth == "x-api-key":
                headers["x-api-key"] = api_key
            else:
                headers["Authorization"] = "Bearer " + api_key
            status, payload, text = get_json(url, headers)
            last = (status, text)
            if status != 200 or not isinstance(payload, dict):
                continue
            _, raw = pick(payload, amounts)
            total = as_float(raw)
            if total is None:
                continue
            _, cash = pick(payload, cash_paths) if cash_paths else (None, None)
            _, voucher = pick(payload, voucher_paths) if voucher_paths else (None, None)
            return {
                "ok": True,
                "source": "custom:" + str(entry.get("id") or name),
                "currency": currency,
                "total": total,
                "cash": as_float(cash),
                "voucher": as_float(voucher),
                "via": candidate,
            }
        return failure("custom:" + str(entry.get("id") or name), last, "自定义供应商「%s」余额接口没有返回可用数据" % name)

    return fetch


def adapters():
    return BUILTIN_ADAPTERS + load_custom_providers()


def resolve(base_url):
    host = (urllib.parse.urlparse(base_url).hostname or "").lower()
    for adapter in adapters():
        for word in adapter["match"]:
            if word and word.lower() in host:
                return adapter
    return None


def failure(source, last, message):
    status = last[0] if last else 0
    return {
        "ok": False,
        "source": source,
        "status": status,
        "hint": "需查看",
        "message": "%s（HTTP %s）。" % (message, status or "?"),
    }


def unsupported(base_url, name):
    host = urllib.parse.urlparse(base_url).hostname or base_url
    return {
        "ok": False,
        "source": "unsupported",
        "hint": "不支持",
        "message": "%s（%s）没有内置的余额接口。若它有可用的余额 API，在 balance-providers.json 里加一条即可，见 README。" % (name, host),
    }


def query(base_url, api_key, name):
    """Resolve the adapter for this base URL and ask it for the balance."""
    adapter = resolve(base_url)
    if adapter is None:
        return unsupported(base_url, name)
    return adapter["fetch"](base_url, api_key, name, adapter)
