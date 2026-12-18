"""Offline tests for the provider adapters: `py -3 tests/test_providers.py`."""

import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import providers  # noqa: E402

PASSED = 0
FAILED = []


def check(name, fn):
    global PASSED
    try:
        fn()
        PASSED += 1
        print("ok   " + name)
    except AssertionError as error:
        FAILED.append(name)
        print("FAIL " + name + ": " + str(error))


def fake(status, payload):
    """Point providers.request at one canned response."""
    text = payload if isinstance(payload, str) else json.dumps(payload)

    def request(method, url, headers=None, body=None, timeout=10, attempts=3):
        request.last_url = url
        return status, text

    request.last_url = ""
    providers.request = request
    return request


def test_deepseek():
    fake(200, {"is_available": True, "balance_infos": [
        {"currency": "CNY", "total_balance": "26.92", "granted_balance": "0.00", "topped_up_balance": "26.92"}]})
    result = providers.query("https://api.deepseek.com", "sk-x", "DeepSeek")
    assert result["ok"] is True, result
    assert abs(result["total"] - 26.92) < 1e-9, result
    assert result["currency"] == "CNY", result
    assert result["source"] == "deepseek", result


def test_minimax():
    fake(200, {"available_amount": "18.80", "cash_balance": "18.80", "voucher_balance": "0.00",
               "owed_amount": "0.00", "balance_alert_threshold": "5",
               "base_resp": {"status_code": 0, "status_msg": "success"}})
    result = providers.query("https://api.minimax.cn/anthropic", "sk-api-x", "MiniMax")
    assert result["ok"] is True, result
    assert abs(result["total"] - 18.8) < 1e-9, result
    assert result["via"] == "https://api.minimax.cn", result


def test_minimax_business_error():
    fake(200, {"base_resp": {"status_code": 1004, "status_msg": "not authorized"}})
    result = providers.query("https://api.minimax.cn", "sk-api-x", "MiniMax")
    assert result["ok"] is False, result
    assert result["hint"] == "需查看", result


def test_minimax_subscription_percent():
    fake(200, {"model_remains": [{"current_interval_remaining_percent": 92}],
               "base_resp": {"status_code": 0}})
    result = providers.query("https://api.minimax.cn", "sk-cp-abc", "MiniMax")
    assert result["ok"] is True, result
    assert result["currency"] == "percent", result
    assert result["total"] == 92, result


def test_moonshot():
    fake(200, {"code": 0, "data": {"available_balance": 42.5, "voucher_balance": 2.5, "cash_balance": 40}})
    result = providers.query("https://api.moonshot.cn/v1", "sk-x", "Moonshot")
    assert result["ok"] is True, result
    assert abs(result["total"] - 42.5) < 1e-9, result
    assert abs(result["cash"] - 40) < 1e-9, result


def test_siliconflow():
    fake(200, {"code": 20000, "data": {"balance": "12.00", "chargeBalance": "10.00", "totalBalance": "12.00"}})
    result = providers.query("https://api.siliconflow.cn/v1", "sk-x", "SiliconFlow")
    assert result["ok"] is True, result
    assert abs(result["total"] - 12) < 1e-9, result


def test_openrouter_remaining():
    fake(200, {"data": {"total_credits": 20, "total_usage": 4.5}})
    result = providers.query("https://openrouter.ai/api/v1", "sk-or-x", "OpenRouter")
    assert result["ok"] is True, result
    assert abs(result["total"] - 15.5) < 1e-9, result
    assert result["currency"] == "USD", result


def test_zhipu_bigmodel():
    fake(200, {"code": 200, "msg": "操作成功", "success": True,
               "data": {"balance": 10.0, "availableBalance": 10.0, "rechargeAmount": 10.0,
                        "giveAmount": 0.0, "totalSpendAmount": 0.0, "frozenBalance": 0.0}})
    result = providers.query("https://open.bigmodel.cn/api/paas/v4", "key-x", "Zhipu AI API")
    assert result["ok"] is True, result
    assert abs(result["total"] - 10.0) < 1e-9, result
    assert result["currency"] == "CNY", result
    assert result["source"] == "zhipu", result
    assert result["via"] == "https://open.bigmodel.cn", result


def test_zhipu_fallback_balance_field():
    fake(200, {"success": True, "data": {"balance": 7.5}})
    result = providers.query("https://open.bigmodel.cn/api/paas/v4", "key-x", "Zhipu")
    assert result["ok"] is True, result
    assert abs(result["total"] - 7.5) < 1e-9, result


def test_unsupported_host():
    fake(200, {})
    result = providers.query("https://api.openai.com/v1", "sk-x", "OpenAI")
    assert result["ok"] is False, result
    assert result["source"] == "unsupported", result
    assert "balance-providers.json" in result["message"], result


def test_pick_dotted_paths():
    payload = {"data": {"items": [{"amount": 7}]}}
    assert providers.pick(payload, ["nope", "data.items.0.amount"])[1] == 7
    assert providers.pick(payload, ["missing.path"])[1] is None


def test_custom_provider_from_file():
    handle = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
    json.dump({"providers": [{
        "id": "acme", "label": "Acme", "match": "acme.example",
        "path": "/api/balance", "amount_paths": ["result.credit"], "currency": "USD"}]}, handle)
    handle.close()
    previous = providers.PROVIDERS_FILE
    providers.PROVIDERS_FILE = handle.name
    try:
        fake(200, {"result": {"credit": 3.5}})
        result = providers.query("https://acme.example/v1", "k", "Acme")
        assert result["ok"] is True, result
        assert abs(result["total"] - 3.5) < 1e-9, result
        assert result["currency"] == "USD", result
        assert providers.resolve("https://acme.example/v1")["id"] == "acme"
    finally:
        providers.PROVIDERS_FILE = previous
        os.unlink(handle.name)


def test_config_fallback_parser():
    import balance_server

    sample = "\n".join([
        "defaultModel: custom_provider:acme/model-a",
        "custom_provider:",
        "  acme:",
        "    name: Acme (test)",
        "    options:",
        "      baseURL: https://acme.example/v1",
        "      apiKey: sk-secret",
    ])
    handle = tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False, encoding="utf-8")
    handle.write(sample)
    handle.close()
    previous = balance_server.CONFIG_PATH
    balance_server.CONFIG_PATH = handle.name
    try:
        config = balance_server.read_config_fallback()
        assert config["defaultModel"] == "custom_provider:acme/model-a", config
        name, base_url, api_key = balance_server.provider_entry(config, "custom_provider:acme")
        assert name == "Acme (test)", (name, base_url, api_key)
        assert base_url == "https://acme.example/v1", base_url
        assert api_key == "sk-secret", api_key
    finally:
        balance_server.CONFIG_PATH = previous
        os.unlink(handle.name)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            check(name, fn)
    print()
    print("%d passed, %d failed" % (PASSED, len(FAILED)))
    sys.exit(1 if FAILED else 0)
