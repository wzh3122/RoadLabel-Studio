"""OpenAI Chat Completions request adapter."""

from __future__ import annotations

from typing import Any

from .models import TextModelRequest, VisionModelRequest


def build_chat_payload(req: TextModelRequest | VisionModelRequest, *, use_schema: bool = True) -> dict[str, Any]:
    content: str | list[dict[str, Any]] = req.user_prompt
    if isinstance(req, VisionModelRequest):
        content = [{"type": "text", "text": req.user_prompt}]
        content.extend({"type": "image_url", "image_url": {"url": image.data_url}} for image in req.images)
    payload: dict[str, Any] = {
        "model": req.config.model_name,
        "messages": [
            {"role": "system", "content": req.system_prompt},
            {"role": "user", "content": content},
        ],
        "max_tokens": req.config.max_output_tokens,
    }
    if use_schema and req.response_schema:
        payload["response_format"] = {
            "type": "json_schema",
            "json_schema": {"name": "roadlabel_response", "strict": True, "schema": req.response_schema},
        }
    return payload
