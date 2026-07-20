"""Qt Widgets view for the model configuration and diagnostic P0 workflow."""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSlider,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from roadlabel.ui.widgets.async_runner import AsyncRunner

from .models import (
    DIAGNOSTIC_ORDER,
    DiagnosticCardState,
    DiagnosticKind,
    DiagnosticStatus,
    HeaderEntry,
    ModelCenterState,
)
from .presenter import ModelCenterPresenter
from .redaction import diagnostics_json


_KIND_LABELS = {
    DiagnosticKind.CONNECTION: "1. 连接测试",
    DiagnosticKind.VISION: "2. 视觉测试",
    DiagnosticKind.STRUCTURED_OUTPUT: "3. 结构化输出测试",
    DiagnosticKind.COORDINATES: "4. 坐标测试",
}
_STATUS_LABELS = {
    DiagnosticStatus.NOT_RUN: "○ 未运行",
    DiagnosticStatus.RUNNING: "◌ 运行中",
    DiagnosticStatus.PASSED: "✓ 通过",
    DiagnosticStatus.WARNING: "⚠ 警告",
    DiagnosticStatus.FAILED: "✕ 失败",
    DiagnosticStatus.STALE: "↻ 已过期",
}


class CoordinateOverlay(QWidget):
    """Schematic overlay of expected and model boxes from diagnostic details."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumHeight(150)
        self._truth: tuple[float, float, float, float] | None = None
        self._prediction: tuple[float, float, float, float] | None = None

    def set_boxes(self, truth: object, prediction: object) -> None:
        self._truth = self._box(truth)
        self._prediction = self._box(prediction)
        self.setVisible(bool(self._truth or self._prediction))
        self.update()

    @staticmethod
    def _box(value: object) -> tuple[float, float, float, float] | None:
        if not isinstance(value, (list, tuple)) or len(value) != 4:
            return None
        try:
            values = tuple(float(item) for item in value)
        except (TypeError, ValueError):
            return None
        if max(values) > 1:
            # Pixel boxes use a diagnostic canvas convention supplied in details.
            return None
        return values  # type: ignore[return-value]

    def paintEvent(self, event) -> None:  # type: ignore[no-untyped-def]
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        area = self.rect().adjusted(8, 8, -8, -8)
        painter.fillRect(area, QColor("#f2f2f2"))
        painter.setPen(QPen(QColor("#999999"), 1, Qt.DashLine))
        painter.drawText(area, Qt.AlignCenter, "坐标测试画布")
        for box, color, label in (
            (self._truth, QColor("#1b8f3a"), "真实框"),
            (self._prediction, QColor("#d4473f"), "模型框"),
        ):
            if box is None:
                continue
            x, y, width, height = box
            rect = QRectF(
                area.left() + x * area.width(),
                area.top() + y * area.height(),
                width * area.width(),
                height * area.height(),
            )
            painter.setPen(QPen(color, 3))
            painter.drawRect(rect)
            painter.drawText(rect.topLeft() + self._label_offset(), label)

    @staticmethod
    def _label_offset():
        from PySide6.QtCore import QPointF

        return QPointF(2, 14)


class DiagnosticCard(QGroupBox):
    retry_requested = Signal(object)
    details_requested = Signal(object)

    def __init__(self, kind: DiagnosticKind, parent: QWidget | None = None) -> None:
        super().__init__(_KIND_LABELS[kind], parent)
        self.kind = kind
        self.status_label = QLabel()
        self.status_label.setObjectName(f"diagnostic_{kind.value}_status")
        self.summary_label = QLabel()
        self.summary_label.setWordWrap(True)
        self.timing_label = QLabel()
        self.metrics_label = QLabel()
        self.metrics_label.setWordWrap(True)
        self.overlay = CoordinateOverlay() if kind is DiagnosticKind.COORDINATES else None
        self.retry_button = QPushButton("重试")
        self.retry_button.setToolTip("重新运行此项诊断")
        self.details_button = QPushButton("查看详情")
        self.details_button.setToolTip("打开已脱敏的诊断详情")
        buttons = QHBoxLayout()
        buttons.addWidget(self.retry_button)
        buttons.addWidget(self.details_button)
        buttons.addStretch()
        layout = QVBoxLayout(self)
        layout.addWidget(self.status_label)
        layout.addWidget(self.summary_label)
        layout.addWidget(self.timing_label)
        layout.addWidget(self.metrics_label)
        if self.overlay:
            layout.addWidget(self.overlay)
        layout.addLayout(buttons)
        self.retry_button.clicked.connect(lambda: self.retry_requested.emit(self.kind))
        self.details_button.clicked.connect(lambda: self.details_requested.emit(self.kind))

    def render(self, state: DiagnosticCardState, running: bool) -> None:
        self.status_label.setText(_STATUS_LABELS[state.status])
        self.summary_label.setText(state.summary)
        timing = []
        if state.started_at:
            timing.append(f"开始：{state.started_at}")
        if state.duration_ms is not None:
            timing.append(f"耗时：{state.duration_ms} ms")
        if state.suggestion:
            timing.append(f"建议：{state.suggestion}")
        self.timing_label.setText("  ·  ".join(timing))
        metrics = []
        for key, label in (
            ("iou", "IoU"),
            ("center_offset", "中心偏差"),
            ("boundary_offset", "边界偏差"),
        ):
            if key in state.details:
                metrics.append(f"{label}: {state.details[key]}")
        self.metrics_label.setText("  ·  ".join(metrics))
        if self.overlay:
            self.overlay.set_boxes(
                state.details.get("ground_truth_box"), state.details.get("predicted_box")
            )
        self.retry_button.setEnabled(not running)
        self.retry_button.setToolTip("诊断运行期间不能重复触发" if running else "重新运行此项诊断")
        self.details_button.setEnabled(bool(state.details or state.suggestion))
        self.details_button.setToolTip(
            "此项尚无诊断详情" if not self.details_button.isEnabled() else "打开已脱敏的诊断详情"
        )


class RiskOverrideDialog(QDialog):
    """Explicit opt-in required after a coordinate warning or failure."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("确认坐标风险")
        text = QLabel(
            "坐标诊断未通过。强制允许批量任务可能产生位置偏差；启用后，"
            "项目中的所有自动结果都必须人工审核。"
        )
        text.setWordWrap(True)
        self.confirm_box = QCheckBox("我已了解风险，并接受所有自动结果需人工审核")
        self.confirm_box.setObjectName("coordinate_risk_confirmation")
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        ok = buttons.button(QDialogButtonBox.Ok)
        ok.setText("强制允许")
        ok.setEnabled(False)
        self.confirm_box.toggled.connect(ok.setEnabled)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(text)
        layout.addWidget(self.confirm_box)
        layout.addWidget(buttons)


class ModelCenterWidget(QWidget):
    """Render model-center state and forward intent to the presenter."""

    state_received = Signal(object)

    def __init__(self, presenter: ModelCenterPresenter, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.presenter = presenter
        self.runner = AsyncRunner(self)
        self._rendering = False
        self._build_ui()
        self._connect_signals()
        self.state_received.connect(self.render)
        self.presenter.set_listener(self.state_received.emit)
        self.runner.task_failed.connect(self._unexpected_failure)
        self.render(self.presenter.state)

    def _build_ui(self) -> None:
        title = QLabel("模型配置与诊断中心")
        title.setObjectName("model_center_title")
        title.setStyleSheet("font-size: 20px; font-weight: 600")
        subtitle = QLabel("在此完成唯一模型配置、能力验证和错误修复。密钥只交给服务安全保存。")
        subtitle.setWordWrap(True)

        self.error_banner = QLabel()
        self.error_banner.setObjectName("error_banner")
        self.error_banner.setWordWrap(True)
        self.error_banner.setStyleSheet("padding: 8px; background: #5b1f1f; color: white")
        self.error_banner.hide()
        self.warning_banner = QLabel()
        self.warning_banner.setWordWrap(True)
        self.warning_banner.setStyleSheet("padding: 8px; background: #594800; color: white")
        self.warning_banner.hide()

        tabs = QTabWidget()
        tabs.addTab(self._build_config_tab(), "配置")
        tabs.addTab(self._build_diagnostics_tab(), "诊断")
        tabs.addTab(self._build_debug_tab(), "调试面板")

        root = QVBoxLayout(self)
        root.addWidget(title)
        root.addWidget(subtitle)
        root.addWidget(self.error_banner)
        root.addWidget(self.warning_banner)
        root.addWidget(tabs)

    def _build_config_tab(self) -> QWidget:
        page = QWidget()
        form = QFormLayout()
        self.base_url = QLineEdit()
        self.base_url.setObjectName("api_base_url")
        self.base_url.setPlaceholderText("https://api.example.com/v1/")
        form.addRow("API Base URL *", self.base_url)

        secret_row = QWidget()
        secret_layout = QHBoxLayout(secret_row)
        secret_layout.setContentsMargins(0, 0, 0, 0)
        self.api_key = QLineEdit()
        self.api_key.setObjectName("api_key")
        self.api_key.setEchoMode(QLineEdit.Password)
        self.toggle_key = QPushButton("显示密钥")
        self.toggle_key.setCheckable(True)
        self.toggle_key.setToolTip("临时显示或隐藏当前输入；不会读取已保存密钥")
        self.clear_key = QPushButton("清除已保存密钥")
        self.clear_key.setToolTip("从安全凭据存储中清除当前项目密钥")
        secret_layout.addWidget(self.api_key, 1)
        secret_layout.addWidget(self.toggle_key)
        secret_layout.addWidget(self.clear_key)
        form.addRow("API Key *", secret_row)

        model_row = QWidget()
        model_layout = QHBoxLayout(model_row)
        model_layout.setContentsMargins(0, 0, 0, 0)
        self.model_name = QComboBox()
        self.model_name.setObjectName("model_name")
        self.model_name.setEditable(True)
        self.fetch_models = QPushButton("获取模型列表")
        self.fetch_models.setToolTip("通过服务查询当前端点提供的模型")
        model_layout.addWidget(self.model_name, 1)
        model_layout.addWidget(self.fetch_models)
        form.addRow("Model Name *", model_row)

        self.timeout = self._spin(10, 600, " 秒")
        self.timeout.setObjectName("timeout_seconds")
        self.concurrency = self._spin(1, 16)
        self.concurrency.setObjectName("max_concurrency")
        self.retries = self._spin(0, 5)
        self.retries.setObjectName("max_retries")
        self.tokens = self._spin(1, 2_000_000)
        self.tokens.setObjectName("max_output_tokens")
        self.long_edge = self._spin(512, 4096, " px")
        self.long_edge.setObjectName("image_long_edge")
        form.addRow("请求超时", self.timeout)
        form.addRow("最大并发", self.concurrency)
        form.addRow("最大重试", self.retries)
        form.addRow("最大输出 Tokens", self.tokens)
        form.addRow("图片长边", self.long_edge)

        quality_row = QWidget()
        quality_layout = QHBoxLayout(quality_row)
        quality_layout.setContentsMargins(0, 0, 0, 0)
        self.quality = QSlider(Qt.Horizontal)
        self.quality.setObjectName("jpeg_quality")
        self.quality.setRange(50, 100)
        self.quality_value = QLabel()
        quality_layout.addWidget(self.quality, 1)
        quality_layout.addWidget(self.quality_value)
        form.addRow("JPEG 质量", quality_row)

        headers_box = QGroupBox("自定义请求头")
        headers_layout = QVBoxLayout(headers_box)
        headers_help = QLabel("敏感值仅提交给服务安全存储；禁止添加 Authorization。")
        self.headers = QTableWidget(0, 3)
        self.headers.setObjectName("custom_headers")
        self.headers.setHorizontalHeaderLabels(["名称", "值", "敏感值"])
        self.headers.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.headers.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.headers.setSelectionBehavior(QAbstractItemView.SelectRows)
        add_header = QPushButton("添加请求头")
        add_header.setToolTip("添加一项自定义请求头")
        remove_header = QPushButton("移除所选请求头")
        remove_header.setToolTip("仅移除当前选中的请求头")
        header_actions = QHBoxLayout()
        header_actions.addWidget(add_header)
        header_actions.addWidget(remove_header)
        header_actions.addStretch()
        headers_layout.addWidget(headers_help)
        headers_layout.addWidget(self.headers)
        headers_layout.addLayout(header_actions)
        self._add_header_button = add_header
        self._remove_header_button = remove_header

        self.field_error = QLabel()
        self.field_error.setObjectName("field_errors")
        self.field_error.setWordWrap(True)
        self.field_error.setStyleSheet("color: #c62828")
        self.save_button = QPushButton("保存配置")
        self.save_button.setObjectName("save_config")
        self.discard_button = QPushButton("放弃更改")
        self.defaults_button = QPushButton("恢复默认请求参数")
        self.defaults_button.setToolTip("恢复超时、并发、重试、Tokens、图片尺寸和 JPEG 质量")
        actions = QHBoxLayout()
        actions.addWidget(self.save_button)
        actions.addWidget(self.discard_button)
        actions.addWidget(self.defaults_button)
        actions.addStretch()
        layout = QVBoxLayout(page)
        layout.addLayout(form)
        layout.addWidget(headers_box)
        layout.addWidget(self.field_error)
        layout.addLayout(actions)
        layout.addStretch()
        return page

    @staticmethod
    def _spin(minimum: int, maximum: int, suffix: str = "") -> QSpinBox:
        widget = QSpinBox()
        widget.setRange(minimum, maximum)
        widget.setSuffix(suffix)
        return widget

    def _build_diagnostics_tab(self) -> QWidget:
        content = QWidget()
        self.cards: dict[DiagnosticKind, DiagnosticCard] = {}
        grid = QGridLayout(content)
        for index, kind in enumerate(DIAGNOSTIC_ORDER):
            card = DiagnosticCard(kind)
            self.cards[kind] = card
            grid.addWidget(card, index // 2, index % 2)
        self.run_all_button = QPushButton("按固定顺序运行全部测试")
        self.run_all_button.setObjectName("run_all_diagnostics")
        self.cancel_button = QPushButton("取消诊断")
        self.cancel_button.setObjectName("cancel_diagnostics")
        self.override_button = QPushButton("了解风险并强制允许")
        self.override_button.setObjectName("coordinate_override")
        self.override_button.setToolTip("仅在坐标测试警告或失败后可用")
        self.review_required = QLabel("⚠ 已强制允许：所有自动结果必须人工审核")
        self.review_required.setStyleSheet("font-weight: 600; color: #c05000")
        actions = QHBoxLayout()
        actions.addWidget(self.run_all_button)
        actions.addWidget(self.cancel_button)
        actions.addWidget(self.override_button)
        actions.addStretch()
        outer = QVBoxLayout()
        outer.addLayout(actions)
        outer.addWidget(self.review_required)
        outer.addWidget(content)
        outer.addStretch()
        page = QWidget()
        page.setLayout(outer)
        return page

    def _build_debug_tab(self) -> QWidget:
        page = QWidget()
        self.debug_text = QTextEdit()
        self.debug_text.setObjectName("diagnostic_debug_output")
        self.debug_text.setReadOnly(True)
        self.debug_text.setPlaceholderText("运行诊断后显示请求 URL、模型名、状态码、耗时、重试、请求 ID 和脱敏结果。")
        self.copy_debug = QPushButton("复制诊断信息")
        self.copy_debug.setToolTip("复制不含密钥、自定义敏感头和图片 Base64 的诊断信息")
        self.save_debug = QPushButton("保存诊断报告")
        self.save_debug.setToolTip("由服务选择位置并保存已脱敏报告")
        actions = QHBoxLayout()
        actions.addWidget(self.copy_debug)
        actions.addWidget(self.save_debug)
        actions.addStretch()
        layout = QVBoxLayout(page)
        layout.addWidget(self.debug_text)
        layout.addLayout(actions)
        return page

    def _connect_signals(self) -> None:
        self.base_url.textEdited.connect(lambda value: self.presenter.update(api_base_url=value))
        self.api_key.textEdited.connect(lambda value: self.presenter.update(api_key=value))
        self.model_name.currentTextChanged.connect(self._model_changed)
        self.timeout.valueChanged.connect(lambda value: self.presenter.update(timeout_seconds=value))
        self.concurrency.valueChanged.connect(lambda value: self.presenter.update(max_concurrency=value))
        self.retries.valueChanged.connect(lambda value: self.presenter.update(max_retries=value))
        self.tokens.valueChanged.connect(lambda value: self.presenter.update(max_output_tokens=value))
        self.long_edge.valueChanged.connect(lambda value: self.presenter.update(image_long_edge=value))
        self.quality.valueChanged.connect(self._quality_changed)
        self.toggle_key.toggled.connect(self._toggle_secret)
        self.clear_key.clicked.connect(self._confirm_clear_key)
        self.fetch_models.clicked.connect(lambda: self.runner.submit(self.presenter.fetch_models()))
        self.save_button.clicked.connect(lambda: self.runner.submit(self.presenter.save()))
        self.discard_button.clicked.connect(self.presenter.discard)
        self.defaults_button.clicked.connect(self.presenter.restore_request_defaults)
        self._add_header_button.clicked.connect(self._add_header)
        self._remove_header_button.clicked.connect(self._remove_header)
        self.headers.itemChanged.connect(self._headers_changed)
        self.run_all_button.clicked.connect(lambda: self.runner.submit(self.presenter.run_all()))
        self.cancel_button.clicked.connect(lambda: self.runner.submit(self.presenter.cancel()))
        self.override_button.clicked.connect(self._confirm_override)
        for card in self.cards.values():
            card.retry_requested.connect(
                lambda kind: self.runner.submit(self.presenter.run_one(kind))
            )
            card.details_requested.connect(self._show_details)
        self.copy_debug.clicked.connect(self._copy_report)
        self.save_debug.clicked.connect(lambda: self.runner.submit(self.presenter.save_report()))

    def _model_changed(self, value: str) -> None:
        if not self._rendering:
            self.presenter.update(model_name=value)

    def _quality_changed(self, value: int) -> None:
        self.quality_value.setText(str(value))
        if not self._rendering:
            self.presenter.update(jpeg_quality=value)

    def _toggle_secret(self, visible: bool) -> None:
        self.api_key.setEchoMode(QLineEdit.Normal if visible else QLineEdit.Password)
        self.toggle_key.setText("隐藏密钥" if visible else "显示密钥")

    def _confirm_clear_key(self) -> None:
        answer = QMessageBox.question(
            self,
            "清除已保存密钥",
            "将从安全凭据存储清除当前项目的 API Key，后续诊断和任务会停止。是否继续？",
        )
        if answer == QMessageBox.Yes:
            self.runner.submit(self.presenter.clear_saved_key())

    def _add_header(self) -> None:
        row = self.headers.rowCount()
        self.headers.insertRow(row)
        self.headers.setItem(row, 0, QTableWidgetItem(""))
        self.headers.setItem(row, 1, QTableWidgetItem(""))
        sensitive = QTableWidgetItem()
        sensitive.setFlags(sensitive.flags() | Qt.ItemIsUserCheckable)
        sensitive.setCheckState(Qt.Unchecked)
        self.headers.setItem(row, 2, sensitive)
        self.headers.editItem(self.headers.item(row, 0))

    def _remove_header(self) -> None:
        rows = sorted({item.row() for item in self.headers.selectedItems()}, reverse=True)
        for row in rows:
            self.headers.removeRow(row)
        self._headers_changed()

    def _headers_changed(self, _item: QTableWidgetItem | None = None) -> None:
        if self._rendering:
            return
        headers = []
        for row in range(self.headers.rowCount()):
            name = self.headers.item(row, 0)
            value = self.headers.item(row, 1)
            sensitive = self.headers.item(row, 2)
            headers.append(
                HeaderEntry(
                    name.text() if name else "",
                    value.text() if value else "",
                    bool(sensitive and sensitive.checkState() == Qt.Checked),
                    False,
                )
            )
        self.presenter.update(headers=tuple(headers))

    def _confirm_override(self) -> None:
        dialog = RiskOverrideDialog(self)
        if dialog.exec() == QDialog.Accepted:
            self.runner.submit(self.presenter.confirm_coordinate_override(True))

    def _show_details(self, kind: DiagnosticKind) -> None:
        card = self.presenter.state.diagnostics[kind]
        sensitive = {item.name for item in self.presenter.state.draft.headers if item.sensitive}
        secret_values = {self.presenter.state.draft.api_key}
        secret_values.update(
            item.value for item in self.presenter.state.draft.headers if item.sensitive
        )
        dialog = QDialog(self)
        dialog.setWindowTitle(f"{_KIND_LABELS[kind]}详情")
        output = QTextEdit()
        output.setReadOnly(True)
        output.setPlainText(diagnostics_json(card.details, sensitive, secret_values))
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(dialog.reject)
        layout = QVBoxLayout(dialog)
        layout.addWidget(output)
        layout.addWidget(buttons)
        dialog.resize(640, 420)
        dialog.exec()

    def _copy_report(self) -> None:
        QGuiApplication.clipboard().setText(self.presenter.diagnostic_report())

    def _unexpected_failure(self, error: BaseException) -> None:
        self.error_banner.setText(f"界面任务失败：{type(error).__name__}")
        self.error_banner.show()

    def render(self, state: ModelCenterState) -> None:
        self._rendering = True
        try:
            widgets = [
                self.base_url,
                self.api_key,
                self.model_name,
                self.timeout,
                self.concurrency,
                self.retries,
                self.tokens,
                self.long_edge,
                self.quality,
                self.headers,
            ]
            for widget in widgets:
                widget.blockSignals(True)
            self.base_url.setText(state.draft.api_base_url)
            # Never refill a saved secret. Only the user's current unsaved input is shown.
            self.api_key.setText(state.draft.api_key)
            self.api_key.setPlaceholderText("已安全保存" if state.draft.key_saved else "输入 API Key")
            self.clear_key.setEnabled(state.draft.key_saved)
            self.model_name.clear()
            self.model_name.addItems(state.models)
            self.model_name.setCurrentText(state.draft.model_name)
            self.timeout.setValue(state.draft.timeout_seconds)
            self.concurrency.setValue(state.draft.max_concurrency)
            self.retries.setValue(state.draft.max_retries)
            self.tokens.setValue(state.draft.max_output_tokens)
            self.long_edge.setValue(state.draft.image_long_edge)
            self.quality.setValue(state.draft.jpeg_quality)
            self.quality_value.setText(str(state.draft.jpeg_quality))
            self.headers.setRowCount(0)
            for entry in state.draft.headers:
                row = self.headers.rowCount()
                self.headers.insertRow(row)
                self.headers.setItem(row, 0, QTableWidgetItem(entry.name))
                self.headers.setItem(row, 1, QTableWidgetItem(entry.value))
                sensitive = QTableWidgetItem()
                sensitive.setFlags(sensitive.flags() | Qt.ItemIsUserCheckable)
                sensitive.setCheckState(Qt.Checked if entry.sensitive else Qt.Unchecked)
                self.headers.setItem(row, 2, sensitive)
            for widget in widgets:
                widget.blockSignals(False)
        finally:
            self._rendering = False

        errors = "\n".join(f"• {name}: {message}" for name, message in state.field_errors.items())
        self.field_error.setText(errors)
        self.warning_banner.setText("\n".join(state.warnings))
        self.warning_banner.setVisible(bool(state.warnings))
        if state.error:
            self.error_banner.setText(
                f"{state.error.message}\n{state.error.suggested_action}".strip()
            )
            self.error_banner.show()
        else:
            self.error_banner.hide()

        self.save_button.setEnabled(state.can_save)
        if state.diagnostics_running:
            self.save_button.setToolTip("诊断运行期间不能保存配置")
        elif state.field_errors:
            self.save_button.setToolTip("请先修正表单中的具体错误")
        else:
            self.save_button.setToolTip("验证并通过服务安全保存配置")
        self.run_all_button.setEnabled(not state.diagnostics_running and not state.field_errors)
        self.run_all_button.setToolTip(
            "请先修正配置表单" if state.field_errors else "按连接、视觉、结构化、坐标顺序执行"
        )
        self.cancel_button.setEnabled(state.diagnostics_running)
        self.cancel_button.setToolTip(
            "请求取消当前诊断" if state.diagnostics_running else "当前没有运行中的诊断"
        )
        coordinate_status = state.diagnostics[DiagnosticKind.COORDINATES].status
        can_override = coordinate_status in {DiagnosticStatus.WARNING, DiagnosticStatus.FAILED}
        self.override_button.setEnabled(can_override and not state.diagnostics_running)
        self.review_required.setVisible(state.all_results_require_review)
        for kind, card in self.cards.items():
            card.render(state.diagnostics[kind], state.diagnostics_running)
        report = self.presenter.diagnostic_report()
        self.debug_text.setPlainText(report)
        self.copy_debug.setEnabled(any(card.details for card in state.diagnostics.values()))
        self.save_debug.setEnabled(any(card.details for card in state.diagnostics.values()))

    def closeEvent(self, event) -> None:  # type: ignore[no-untyped-def]
        self.runner.close()
        super().closeEvent(event)
