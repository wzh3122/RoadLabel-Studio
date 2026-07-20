import pytest

from roadlabel.model_api.models import ModelAPIError
from roadlabel.model_api.response_parser import extract_json_object


@pytest.mark.parametrize("text", ['{"ok": true}', '```json\n{"ok": true}\n```', 'result: {"ok": true} done'])
def test_extracts_single_json_object(text: str) -> None:
    assert extract_json_object(text) == {"ok": True}


def test_rejects_truncated_json() -> None:
    with pytest.raises(ModelAPIError) as raised:
        extract_json_object('{"ok":')
    assert raised.value.code == "MODEL_JSON_INVALID"


def test_rejects_multiple_candidates() -> None:
    with pytest.raises(ModelAPIError) as raised:
        extract_json_object('{"a": 1} and {"b": 2}')
    assert raised.value.code == "MODEL_JSON_AMBIGUOUS"
