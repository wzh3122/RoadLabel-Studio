from pydantic import SecretStr

from roadlabel.model_api.models import RuntimeModelConfig
from roadlabel.model_api.redaction import redact_headers, redact_text


def test_runtime_config_masks_api_key_in_repr_and_dump() -> None:
    config = RuntimeModelConfig(base_url="https://example.test/v1", api_key="unit-test-secret", model_name="vision")
    assert isinstance(config.api_key, SecretStr)
    assert "unit-test-secret" not in repr(config)
    assert config.model_dump()["api_key"] == "**********"
    assert "unit-test-secret" not in config.model_dump_json()


def test_redaction_removes_sensitive_material() -> None:
    value = "unit-test-secret data:image/png;base64,QUJD C:\\Users\\tester\\photo.png https://x.test?a=1&api_key=abc"
    safe = redact_text(value, ("unit-test-secret",))
    assert "unit-test-secret" not in safe
    assert "QUJD" not in safe
    assert "tester" not in safe
    assert "api_key=[REDACTED]" in safe
    assert redact_headers({"Authorization": "Bearer secret", "X-Custom-Token": "secret2", "X-Request-ID": "r1"}) == {"Authorization": "[REDACTED]", "X-Custom-Token": "[REDACTED]", "X-Request-ID": "r1"}
