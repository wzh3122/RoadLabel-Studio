"""Private runtime contracts for the model API boundary.

These models intentionally remain inside this module until shared DTO ownership is
settled by the integration module.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_serializer, field_validator


class RuntimeModelConfig(BaseModel):
    """Ephemeral configuration for the single enabled remote model."""

    model_config = ConfigDict(extra="forbid")

    base_url: str
    api_key: SecretStr
    model_name: str
    timeout_seconds: float = Field(default=30.0, gt=0)
    max_retries: int = Field(default=2, ge=0, le=10)
    max_output_tokens: int = Field(default=2048, gt=0)
    custom_headers: dict[str, str] = Field(default_factory=dict)

    @field_validator("base_url")
    @classmethod
    def validate_base_url(cls, value: str) -> str:
        value = value.rstrip("/")
        if not value.startswith(("https://", "http://")):
            raise ValueError("base_url must use http or https")
        return value

    @field_serializer("api_key")
    def serialize_secret(self, _value: SecretStr) -> str:
        return "**********"


class PreparedImage(BaseModel):
    """An image already encoded and transformed by image processing."""

    media_type: str = Field(pattern=r"^image/")
    data_url: str
    image_id: str
    transform_metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("data_url")
    @classmethod
    def validate_data_url(cls, value: str) -> str:
        if not value.startswith("data:image/"):
            raise ValueError("only prepared image data URLs are accepted")
        return value


class TextModelRequest(BaseModel):
    config: RuntimeModelConfig
    request_id: str
    system_prompt: str
    user_prompt: str
    response_schema: dict[str, Any] | None = None


class VisionModelRequest(TextModelRequest):
    images: list[PreparedImage] = Field(min_length=1)


class ModelRawResponse(BaseModel):
    request_id: str
    text: str
    status_code: int
    attempt: int
    # OpenAI-compatible providers may add nested detail objects such as
    # prompt_tokens_details and completion_tokens_details.
    usage: dict[str, Any] | None = None
    structured_output_supported: bool = True


class ModelAPIError(Exception):
    """Sanitized error raised at the remote model boundary."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        detail: str = "",
        recoverable: bool = False,
        suggested_action: str = "",
        context: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.detail = detail
        self.recoverable = recoverable
        self.suggested_action = suggested_action
        self.context = context or {}

    def as_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "message": self.message,
            "detail": self.detail,
            "recoverable": self.recoverable,
            "suggested_action": self.suggested_action,
            "context": self.context,
        }


CapabilityStatus = Literal["pass", "warning", "failed"]
