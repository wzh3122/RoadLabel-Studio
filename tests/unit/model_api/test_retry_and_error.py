import httpx

from roadlabel.model_api.error_mapper import map_http_error, map_transport_error
from roadlabel.model_api.retry_policy import is_retryable_status, retry_delay


def test_retry_policy_respects_status_and_retry_after() -> None:
    assert is_retryable_status(429)
    assert is_retryable_status(503)
    assert not is_retryable_status(401)
    assert retry_delay(1, "7", jitter=False) == 7


def test_error_mapper_distinguishes_auth_timeout_and_server() -> None:
    assert map_http_error(401, "denied").code == "MODEL_AUTH_FAILED"
    assert not map_http_error(401).recoverable
    assert map_http_error(503).recoverable
    request = httpx.Request("GET", "https://example.test")
    assert map_transport_error(httpx.ReadTimeout("slow", request=request)).code == "MODEL_TIMEOUT"
