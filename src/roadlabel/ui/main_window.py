"""Main application shell connecting every page to one persistent workflow."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from roadlabel.domain.dto import ModelProfileDTO


@dataclass
class ModelFormState:
    """Compatibility boundary retained for command-line and pure validation tests."""

    base_url: str = ""
    api_key: str = ""
    model_name: str = ""
    timeout_seconds: int = 60
    max_concurrency: int = 2
    max_retries: int = 2
    max_output_tokens: int = 2048
    image_max_side: int = 1536
    jpeg_quality: int = 85

    def validate(self) -> list[str]:
        errors = []
        if not self.base_url.startswith(("http://", "https://")):
            errors.append("API Base URL 必须使用 http:// 或 https://")
        if not self.model_name.strip():
            errors.append("Model Name 必填")
        if not 10 <= self.timeout_seconds <= 600:
            errors.append("请求超时需在 10–600 秒之间")
        return errors


def create_main_window(
    save_profile: Callable[[ModelProfileDTO, str | None], ModelProfileDTO] | None = None,
    *,
    data_dir: Path | None = None,
):
    """Create the complete desktop window lazily so non-Qt tests remain cheap."""

    from PySide6.QtWidgets import QHBoxLayout, QListWidget, QMainWindow, QStackedWidget, QWidget

    from roadlabel.ui.model_center.desktop_service import DesktopModelCenterService
    from roadlabel.ui.model_center.presenter import ModelCenterPresenter
    from roadlabel.ui.model_center.widget import ModelCenterWidget
    from roadlabel.ui.workflow_pages import (
        AutoAnnotationPage, DashboardPage, EditorPage, ExportPage, ImagesPage,
        PolicyPage, ProjectSettingsPage, QualityPage, ReviewPage, StatePage,
    )
    from roadlabel.workflow import WorkflowState

    class MainWindow(QMainWindow):
        PAGE_NAMES = ["工作台", "图片", "策略", "模型", "自动标注", "标注编辑", "审核", "质量", "导出", "项目设置"]

        def __init__(self):
            super().__init__()
            self.setWindowTitle("RoadLabel Studio")
            self.resize(1280, 820)
            self.workflow = WorkflowState()
            service_root = data_dir or (Path.home() / "AppData" / "Local" / "RoadLabelStudio")
            self.model_service = DesktopModelCenterService(service_root)

            host = QWidget(); layout = QHBoxLayout(host)
            self.navigation = QListWidget(); self.navigation.addItems(self.PAGE_NAMES); self.navigation.setFixedWidth(160)
            self.stack = QStackedWidget()
            self.dashboard = DashboardPage(self.workflow)
            self.model_presenter = ModelCenterPresenter(self.model_service)
            self.model_page = ModelCenterWidget(self.model_presenter)
            self.pages = [
                self.dashboard,
                ImagesPage(self.workflow),
                PolicyPage(self.workflow, self.model_service),
                self.model_page,
                AutoAnnotationPage(self.workflow, self.model_service),
                EditorPage(self.workflow),
                ReviewPage(self.workflow),
                QualityPage(self.workflow),
                ExportPage(self.workflow),
                ProjectSettingsPage(self.workflow),
            ]
            for page in self.pages: self.stack.addWidget(page)
            self.dashboard.project_opened.connect(self._replace_state)
            for page in self.pages:
                if isinstance(page, StatePage): page.changed.connect(self._refresh_all)
            self.navigation.currentRowChanged.connect(self._navigate)
            self.navigation.setCurrentRow(0)
            layout.addWidget(self.navigation); layout.addWidget(self.stack, 1)
            self.setCentralWidget(host)
            self.statusBar().showMessage("项目：未打开　数据库：就绪　模型：加载中　后台任务：0")
            self.model_page.runner.submit(self.model_presenter.load())

        def _replace_state(self, state: WorkflowState) -> None:
            self.workflow = state
            for page in self.pages:
                if isinstance(page, StatePage): page.set_state(state)
            self._refresh_all()

        def _refresh_all(self) -> None:
            for page in self.pages:
                if isinstance(page, StatePage): page.refresh()
            self.statusBar().showMessage(
                f"项目：{self.workflow.project_name or '未打开'}　图片：{len(self.workflow.images)}　"
                f"待审核：{sum(item.review_status != 'confirmed' for item in self.workflow.images)}"
            )

        def _navigate(self, index: int) -> None:
            self.stack.setCurrentIndex(index)
            page = self.pages[index]
            if isinstance(page, StatePage): page.refresh()

        def closeEvent(self, event) -> None:  # type: ignore[no-untyped-def]
            if self.workflow.is_open:
                self.workflow.save()
            for page in self.pages:
                runner = getattr(page, "runner", None)
                if runner is not None:
                    runner.close()
            super().closeEvent(event)

    return MainWindow()
