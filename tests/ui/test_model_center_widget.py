from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("pytestqt")
pytest.importorskip("PySide6")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialogButtonBox, QLineEdit

from roadlabel.ui.model_center.models import DiagnosticKind, DiagnosticStatus, ModelConfigDraft
from roadlabel.ui.model_center.presenter import ModelCenterPresenter
from roadlabel.ui.model_center.widget import ModelCenterWidget, RiskOverrideDialog

from .test_model_center_presenter import MockModelCenterService


def test_saved_secret_is_not_refilled_and_password_mode_is_default(qtbot) -> None:
    profile = ModelConfigDraft(
        api_base_url="https://example.invalid/v1/",
        key_saved=True,
        model_name="vision-model",
    )
    presenter = ModelCenterPresenter(MockModelCenterService(profile))
    presenter.state.draft = profile
    presenter.state.saved = profile
    presenter.validate()
    widget = ModelCenterWidget(presenter)
    qtbot.addWidget(widget)

    assert widget.api_key.text() == ""
    assert widget.api_key.placeholderText() == "已安全保存"
    assert widget.api_key.echoMode() is QLineEdit.Password


def test_invalid_form_disables_save_with_explanation(qtbot) -> None:
    presenter = ModelCenterPresenter(MockModelCenterService())
    presenter.validate()
    widget = ModelCenterWidget(presenter)
    qtbot.addWidget(widget)
    widget.render(presenter.state)

    assert not widget.save_button.isEnabled()
    assert "修正表单" in widget.save_button.toolTip()
    assert "API Base URL" in widget.field_error.text()


def test_coordinate_override_button_depends_on_failed_coordinate_test(qtbot) -> None:
    presenter = ModelCenterPresenter(MockModelCenterService())
    profile = ModelConfigDraft(
        api_base_url="https://example.invalid/v1/",
        key_saved=True,
        model_name="vision-model",
    )
    presenter.state.draft = profile
    presenter.validate()
    widget = ModelCenterWidget(presenter)
    qtbot.addWidget(widget)

    assert not widget.override_button.isEnabled()
    presenter.state.diagnostics[DiagnosticKind.COORDINATES] = presenter.state.diagnostics[
        DiagnosticKind.COORDINATES
    ].__class__(
        kind=DiagnosticKind.COORDINATES,
        status=DiagnosticStatus.FAILED,
        summary="坐标偏差过大",
    )
    widget.render(presenter.state)

    assert widget.override_button.isEnabled()


def test_risk_dialog_requires_explicit_checkbox(qtbot) -> None:
    dialog = RiskOverrideDialog()
    qtbot.addWidget(dialog)
    dialog.show()
    qtbot.waitExposed(dialog)
    ok = dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok)

    assert not ok.isEnabled()
    qtbot.mouseClick(dialog.confirm_box, Qt.LeftButton)
    assert ok.isEnabled()
