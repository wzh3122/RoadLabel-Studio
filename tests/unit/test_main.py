from roadlabel.main import main
from roadlabel.main import build_model_service


def test_check_mode_does_not_require_qt_or_create_local_state() -> None:
    assert main(["--check"]) == 0


def test_dependency_graph_can_be_constructed(tmp_path) -> None:
    service = build_model_service(tmp_path)
    assert service.get_active_profile().ok
