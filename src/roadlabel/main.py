"""Application entry point and dependency wiring."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from roadlabel.services.model_profile_service import ModelProfileService


def build_model_service(data_dir: Path | None = None) -> ModelProfileService:
    """Build the model service lazily so importing the entry point stays safe."""

    from roadlabel.infrastructure.database import SqliteRepository, create_session_factory
    from roadlabel.infrastructure.secrets import KeyringSecretStore
    from roadlabel.services.events import EventBus
    from roadlabel.services.model_profile_service import ModelProfileService

    class InlineScheduler:
        def submit(self, callback) -> None:
            callback()

    class PendingCapabilityTester:
        def run(self, test_kind, profile, *, cancelled):
            return {"status": "failed", "summary": "模型诊断适配器尚未连接"}

    root = data_dir or (Path.home() / "AppData" / "Local" / "RoadLabelStudio")
    repository = SqliteRepository(create_session_factory(root / "app.db"))
    return ModelProfileService(
        repository, KeyringSecretStore(), PendingCapabilityTester(), InlineScheduler(), EventBus()
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--check", action="store_true", help="validate the entry point without opening the UI"
    )
    args = parser.parse_args(argv)
    if args.check:
        return 0
    try:
        from PySide6.QtWidgets import QApplication
    except ImportError:
        print("PySide6 未安装，请执行 python -m pip install -e .", file=sys.stderr)
        return 2
    from roadlabel.ui.main_window import create_main_window
    app = QApplication(sys.argv)
    window = create_main_window()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
