import asyncio
import json

import httpx
import pytest

from roadlabel.model_api.models import ModelAPIError, RuntimeModelConfig, TextModelRequest
from roadlabel.model_api.unified_client import UnifiedModelClient


def config(**overrides: object) -> RuntimeModelConfig:
    values = {"base_url": "https://mock.test/v1", "api_key": "fake-test-value", "model_name": "single-vision-model", "max_retries": 2}
    values.update(overrides)
    return RuntimeModelConfig(**values)


def request(cfg: RuntimeModelConfig) -> TextModelRequest:
    return TextModelRequest(config=cfg, request_id="req-1", system_prompt="json only", user_prompt="ping", response_schema={"type": "object"})


@pytest.mark.asyncio
async def test_standard_response_uses_authorization_without_leaking() -> None:
    seen: dict[str, str] = {}
    async def handler(req: httpx.Request) -> httpx.Response:
        seen["auth"] = req.headers["Authorization"]
        seen["path"] = req.url.path
        payload = json.loads(req.content)
        assert payload["model"] == "single-vision-model"
        assert payload["response_format"]["type"] == "json_schema"
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"ok":true}'}}], "usage": {"total_tokens": 3}})
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="https://mock.test/v1") as http:
        result = await UnifiedModelClient(http).complete_text(request(config()))
    assert result.text == '{"ok":true}'
    assert result.usage == {"total_tokens": 3}
    assert seen["auth"] == "Bearer fake-test-value"
    assert seen["path"] == "/v1/chat/completions"
    assert "fake-test-value" not in repr(result)


@pytest.mark.asyncio
async def test_provider_nested_usage_details_are_accepted() -> None:
    usage = {
        "prompt_tokens": 8,
        "completion_tokens": 3,
        "prompt_tokens_details": {"cached_tokens": 2},
        "completion_tokens_details": {"reasoning_tokens": 1},
    }

    async def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "ok"}}], "usage": usage},
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        result = await UnifiedModelClient(http).complete_text(request(config()))

    assert result.usage == usage


@pytest.mark.asyncio
async def test_429_retries_and_respects_retry_after() -> None:
    calls = 0
    delays: list[float] = []
    async def handler(req: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(429, headers={"Retry-After": "2"}) if calls == 1 else httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})
    async def sleep(delay: float) -> None: delays.append(delay)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="https://mock.test/v1") as http:
        result = await UnifiedModelClient(http, sleep=sleep).complete_text(request(config()))
    assert result.attempt == 2
    assert calls == 2
    assert delays == [2.0]


@pytest.mark.asyncio
async def test_401_is_not_retried_and_error_is_sanitized() -> None:
    calls = 0
    async def handler(req: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(401, text="denied fake-test-value")
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="https://mock.test/v1") as http:
        with pytest.raises(ModelAPIError) as raised:
            await UnifiedModelClient(http).complete_text(request(config()))
    assert calls == 1
    assert raised.value.code == "MODEL_AUTH_FAILED"
    assert "fake-test-value" not in str(raised.value.as_dict())


@pytest.mark.asyncio
async def test_timeout_retries_only_up_to_configured_limit() -> None:
    calls = 0
    async def handler(req: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        raise httpx.ReadTimeout("slow", request=req)
    async def sleep(delay: float) -> None: pass
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="https://mock.test/v1") as http:
        with pytest.raises(ModelAPIError) as raised:
            await UnifiedModelClient(http, sleep=sleep).complete_text(request(config(max_retries=1)))
    assert raised.value.code == "MODEL_TIMEOUT"
    assert calls == 2


@pytest.mark.asyncio
async def test_schema_400_falls_back_once_to_strict_json_prompt() -> None:
    payloads: list[dict] = []
    async def handler(req: httpx.Request) -> httpx.Response:
        payloads.append(json.loads(req.content))
        if len(payloads) == 1: return httpx.Response(400, text="response_format unsupported")
        return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="https://mock.test/v1") as http:
        result = await UnifiedModelClient(http).complete_text(request(config()))
    assert "response_format" in payloads[0]
    assert "response_format" not in payloads[1]
    assert not result.structured_output_supported


@pytest.mark.asyncio
async def test_cancellation_stops_before_retry() -> None:
    calls = 0
    async def handler(req: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(429)
    async def cancel_on_sleep(delay: float) -> None:
        raise asyncio.CancelledError
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="https://mock.test/v1") as http:
        with pytest.raises(asyncio.CancelledError):
            await UnifiedModelClient(http, sleep=cancel_on_sleep).complete_text(request(config()))
    assert calls == 1


@pytest.mark.asyncio
async def test_one_client_rejects_a_second_model_configuration() -> None:
    async def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = UnifiedModelClient(http)
        await client.complete_text(request(config()))
        with pytest.raises(ModelAPIError) as raised:
            await client.complete_text(request(config(model_name="second-model")))
    assert raised.value.code == "MODEL_CONFIG_MISMATCH"
