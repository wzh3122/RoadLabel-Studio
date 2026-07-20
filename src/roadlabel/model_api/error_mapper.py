"""Map transport and HTTP failures to stable sanitized errors."""

from __future__ import annotations

import httpx

from .models import ModelAPIError
from .redaction import redact_text


def map_http_error(status_code: int, detail: str = "") -> ModelAPIError:
    safe = redact_text(detail)[:500]
    mapping = {
        400: ("MODEL_BAD_REQUEST", "模型请求不被服务端接受", False, "请检查模型配置与请求能力"),
        401: ("MODEL_AUTH_FAILED", "模型认证失败", False, "请检查 API Key 后重新测试"),
        403: ("MODEL_FORBIDDEN", "模型访问被拒绝", False, "请检查账号权限与模型授权"),
        404: ("MODEL_NOT_FOUND", "模型或接口不存在", False, "请检查 Base URL 与模型名称"),
        429: ("MODEL_RATE_LIMITED", "模型服务限流", True, "请稍后重试"),
    }
    code, message, recoverable, action = mapping.get(
        status_code,
        ("MODEL_SERVER_ERROR" if status_code >= 500 else "MODEL_HTTP_ERROR", "模型服务请求失败", status_code >= 500, "请稍后重试"),
    )
    return ModelAPIError(code, message, detail=safe, recoverable=recoverable, suggested_action=action, context={"status_code": status_code})


def map_transport_error(exc: httpx.HTTPError) -> ModelAPIError:
    if isinstance(exc, httpx.TimeoutException):
        return ModelAPIError("MODEL_TIMEOUT", "模型请求超时", detail="remote request timed out", recoverable=True, suggested_action="请稍后重试或调大超时时间")
    if isinstance(exc, httpx.ConnectError):
        return ModelAPIError("MODEL_CONNECTION_FAILED", "无法连接模型服务", detail=redact_text(str(exc))[:500], recoverable=True, suggested_action="请检查网络、DNS 与 Base URL")
    return ModelAPIError("MODEL_NETWORK_ERROR", "模型网络请求失败", detail=redact_text(str(exc))[:500], recoverable=True, suggested_action="请检查网络后重试")
