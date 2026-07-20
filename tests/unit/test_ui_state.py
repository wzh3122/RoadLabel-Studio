from roadlabel.ui.main_window import ModelFormState


def test_model_form_reports_actionable_errors():
    errors = ModelFormState(base_url="bad", model_name="").validate()
    assert any("Base URL" in error for error in errors)
    assert any("Model Name" in error for error in errors)


def test_model_form_valid_state():
    assert ModelFormState(base_url="https://example.test/v1", model_name="vision").validate() == []

