"""The only asynchronous remote-model client in the application."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any

import httpx

from .error_mapper import map_http_error, map_transport_error
from .models import ModelAPIError, ModelRawResponse, RuntimeModelConfig, TextModelRequest, VisionModelRequest
from .redaction import redact_text
from .request_builder import build_chat_payload
from .retry_policy import is_retryable_status, retry_delay


class UnifiedModelClient:
    """Send all text and vision roles through one OpenAI-compatible config."""

    def __init__(self, client: httpx.AsyncClient | None = None, *, sleep: Callable[[float], Any] = asyncio.sleep) -> None:
        self._client = client
        self._sleep = sleep
        self._config_identity: tuple[str, str] | None = None

    async def complete_text(self, req: TextModelRequest) -> ModelRawResponse:
        return await self._complete(req)

    async def analyze_images(self, req: VisionModelRequest) -> ModelRawResponse:
        return await self._complete(req)

    async def list_models(self, config: RuntimeModelConfig) -> list[str]:
        response = await self._request(config, "GET", "/models", request_id="list-models")
        try:
            return [str(item["id"]) for item in response.json().get("data", [])]
        except (ValueError, TypeError, KeyError) as exc:
            raise ModelAPIError("MODEL_RESPONSE_INVALID", "模型列表响应无效", detail=type(exc).__name__) from exc

    async def complete(self, config: RuntimeModelConfig, messages: list[dict[str, Any]], request_id: str):
        """Compatibility adapter for the early service-layer mock contract."""

        payload = {"model": config.model_name, "messages": messages, "max_tokens": config.max_output_tokens}
        response = await self._request(config, "POST", "/chat/completions", request_id=request_id, json=payload)
        try:
            body = response.json()
            text = body["choices"][0]["message"]["content"]
        except (ValueError, TypeError, KeyError, IndexError) as exc:
            raise ModelAPIError("MODEL_RESPONSE_INVALID", "模型响应结构无效", detail=type(exc).__name__) from exc
        from roadlabel.domain.dto import ModelResponseDTO
        return ModelResponseDTO(request_id=request_id, text=str(text), status_code=response.status_code, usage=body.get("usage"))

    async def _complete(self, req: TextModelRequest | VisionModelRequest) -> ModelRawResponse:
        structured = True
        try:
            response = await self._request(req.config, "POST", "/chat/completions", request_id=req.request_id, json=build_chat_payload(req, use_schema=True))
        except ModelAPIError as exc:
            if exc.code != "MODEL_BAD_REQUEST" or not req.response_schema:
                raise
            structured = False
            response = await self._request(req.config, "POST", "/chat/completions", request_id=req.request_id, json=build_chat_payload(req, use_schema=False))
        try:
            body = response.json()
            text = body["choices"][0]["message"]["content"]
        except (ValueError, TypeError, KeyError, IndexError) as exc:
            raise ModelAPIError("MODEL_RESPONSE_INVALID", "模型响应结构无效", detail=type(exc).__name__, recoverable=True, suggested_action="请重试或检查接口兼容性") from exc
        return ModelRawResponse(request_id=req.request_id, text=str(text), status_code=response.status_code, attempt=int(response.extensions.get("roadlabel_attempt", 1)), usage=body.get("usage"), structured_output_supported=structured)

    async def _request(self, config: RuntimeModelConfig, method: str, path: str, *, request_id: str, **kwargs: Any) -> httpx.Response:
        identity = (config.base_url, config.model_name)
        if self._config_identity is None:
            self._config_identity = identity
        elif self._config_identity != identity:
            raise ModelAPIError("MODEL_CONFIG_MISMATCH", "同一客户端只能使用一个模型配置", detail="create a new client after changing base_url or model_name", recoverable=True, suggested_action="请先停用当前模型配置，再创建新的客户端会话")
        if any(name.lower() == "authorization" for name in config.custom_headers):
            raise ModelAPIError("MODEL_CONFIG_INVALID", "自定义请求头不能覆盖 Authorization")
        headers = {**config.custom_headers, "Authorization": f"Bearer {config.api_key.get_secret_value()}", "X-Request-ID": request_id}
        owns_client = self._client is None
        client = self._client or httpx.AsyncClient(timeout=config.timeout_seconds)
        try:
            for attempt in range(1, config.max_retries + 2):
                try:
                    response = await client.request(method, f"{config.base_url}{path}", headers=headers, **kwargs)
                except httpx.HTTPError as exc:
                    mapped = map_transport_error(exc)
                    if mapped.recoverable and attempt <= config.max_retries:
                        await self._sleep(retry_delay(attempt))
                        continue
                    raise mapped from exc
                response.extensions["roadlabel_attempt"] = attempt
                if response.is_success:
                    return response
                safe_detail = redact_text(response.text, (config.api_key.get_secret_value(), *config.custom_headers.values()))
                error = map_http_error(response.status_code, safe_detail)
                if is_retryable_status(response.status_code) and attempt <= config.max_retries:
                    await self._sleep(retry_delay(attempt, response.headers.get("Retry-After")))
                    continue
                raise error
            raise AssertionError("retry loop exhausted")
        finally:
            if owns_client:
                await client.aclose()
