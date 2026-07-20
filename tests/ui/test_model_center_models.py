from __future__ import annotations

from roadlabel.ui.model_center.models import HeaderEntry, ModelConfigDraft
from roadlabel.ui.model_center.redaction import diagnostics_json, sanitize_diagnostics


def valid_profile(**changes: object) -> ModelConfigDraft:
    values = {
        "api_base_url": "https://example.invalid/v1",
        "key_saved": True,
        "model_name": "vision-model",
    }
    values.update(changes)
    return ModelConfigDraft(**values)


def test_profile_normalizes_trailing_slash_and_whitespace() -> None:
    profile = valid_profile(
        api_base_url=" HTTPS://example.invalid/v1/// ", model_name=" vision-model "
    )

    normalized = profile.normalized()

    assert normalized.api_base_url == "https://example.invalid/v1/"
    assert normalized.model_name == "vision-model"


def test_new_profile_requires_secret_but_edit_keeps_saved_secret() -> None:
    new_errors, _ = valid_profile(key_saved=False).validate()
    edit_errors, _ = valid_profile(key_saved=True).validate()

    assert new_errors["api_key"] == "新建配置时 API Key 为必填项"
    assert "api_key" not in edit_errors


def test_profile_rejects_authorization_duplicate_and_out_of_range_values() -> None:
    profile = valid_profile(
        timeout_seconds=9,
        max_concurrency=17,
        headers=(
            HeaderEntry("Authorization", "value"),
            HeaderEntry("X-Trace", "one"),
            HeaderEntry("x-trace", "two"),
        ),
    )

    errors, _ = profile.validate()

    assert "timeout_seconds" in errors
    assert "max_concurrency" in errors
    assert errors["headers.0"] == "自定义请求头不能覆盖 Authorization"
    assert errors["headers.2"] == "请求头名称不能重复"


def test_http_is_allowed_with_a_visible_warning() -> None:
    errors, warnings = valid_profile(api_base_url="http://localhost:8000/v1").validate()

    assert not errors
    assert warnings == ("当前使用 HTTP，请仅在可信本地网络中使用",)


def test_diagnostics_are_recursively_redacted() -> None:
    source = {
        "Authorization": "[test-only-redaction-input]",
        "x-private": "sensitive custom value",
        "response": "Bearer abcdefghijkl and data:image/png;base64,QUJDREVGRw==",
        "nested": {"api_key": "[test-only-redaction-input]"},
    }

    sanitized = sanitize_diagnostics(source, {"x-private"}, {"sensitive custom value"})
    rendered = diagnostics_json(source, {"x-private"}, {"sensitive custom value"})

    assert sanitized["Authorization"] == "[REDACTED]"
    assert sanitized["x-private"] == "[REDACTED]"
    assert sanitized["nested"]["api_key"] == "[REDACTED]"
    assert "test-only-redaction-input" not in rendered
    assert "abcdefghijkl" not in rendered
    assert "QUJDREVGRw" not in rendered
    assert "sensitive custom value" not in rendered
