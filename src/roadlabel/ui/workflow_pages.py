"""Qt pages for the persistent end-to-end workflow."""

from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QFileDialog, QFormLayout, QGroupBox,
    QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget, QMessageBox,
    QPushButton, QSpinBox, QTableWidget, QTableWidgetItem, QTextEdit, QVBoxLayout,
    QWidget,
)

from roadlabel.ui.annotation_editor.canvas import AnnotationEditorWidget, BBoxGraphicsItem
from roadlabel.ui.widgets.async_runner import AsyncRunner
from roadlabel.workflow import WorkflowState


def _error(parent: QWidget, location: str, exc: BaseException, suggestion: str) -> None:
    QMessageBox.critical(
        parent,
        "操作失败",
        f"错误位置：{location}\n原因：{exc}\n修复建议：{suggestion}",
    )


class StatePage(QWidget):
    changed = Signal()

    def __init__(self, state: WorkflowState, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.state = state

    def set_state(self, state: WorkflowState) -> None:
        self.state = state
        self.refresh()

    def refresh(self) -> None:
        pass


class DashboardPage(StatePage):
    project_opened = Signal(object)

    def __init__(self, state: WorkflowState) -> None:
        super().__init__(state)
        title = QLabel("RoadLabel Studio 工作台")
        title.setStyleSheet("font-size: 22px; font-weight: 600")
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        create = QPushButton("创建项目")
        open_ = QPushButton("打开项目")
        create.clicked.connect(self._create)
        open_.clicked.connect(self._open)
        actions = QHBoxLayout(); actions.addWidget(create); actions.addWidget(open_); actions.addStretch()
        flow = QLabel("创建项目 → 导入道路图片 → 配置并测试模型 → 创建策略 → 自动标注 → 人工审核 → 质量分析 → 导出数据集")
        flow.setWordWrap(True)
        layout = QVBoxLayout(self); layout.addWidget(title); layout.addWidget(flow); layout.addLayout(actions); layout.addWidget(self.summary); layout.addStretch()
        self.refresh()

    def refresh(self) -> None:
        self.summary.setText(
            f"当前项目：{self.state.project_name or '未打开'}\n"
            f"项目目录：{self.state.project_root or '-'}\n"
            f"图片：{len(self.state.images)}　待审核：{sum(i.review_status != 'confirmed' for i in self.state.images)}"
        )

    def _create(self) -> None:
        parent = QFileDialog.getExistingDirectory(self, "选择项目父目录")
        if not parent:
            return
        from PySide6.QtWidgets import QInputDialog
        name, ok = QInputDialog.getText(self, "创建项目", "项目名称")
        if not ok:
            return
        try:
            self.state.create_project(parent, name)
        except Exception as exc:
            _error(self, "工作台/创建项目", exc, "选择可写目录并使用未占用的有效项目名")
            return
        self.project_opened.emit(self.state)

    def _open(self) -> None:
        root = QFileDialog.getExistingDirectory(self, "选择项目目录")
        if not root:
            return
        try:
            self.project_opened.emit(WorkflowState.open_project(root))
        except Exception as exc:
            _error(self, "工作台/打开项目", exc, "选择含 .roadlabel-workflow.json 的项目目录")


class ImagesPage(StatePage):
    def __init__(self, state: WorkflowState) -> None:
        super().__init__(state)
        self.search = QLineEdit(); self.search.setPlaceholderText("按文件名搜索")
        self.filter = QComboBox(); self.filter.addItems(["全部", "待审核", "已确认", "已排除"])
        self.class_filter = QComboBox()
        self.grade_filter = QLineEdit(); self.grade_filter.setPlaceholderText("整图等级")
        self.risk_filter = QCheckBox("仅高风险")
        files = QPushButton("导入图片"); folder = QPushButton("导入文件夹")
        exclude = QPushButton("批量排除"); restore = QPushButton("批量恢复"); reannotate = QPushButton("批量重新标注")
        files.clicked.connect(self._files); folder.clicked.connect(self._folder)
        exclude.clicked.connect(lambda: self._set_status("excluded")); restore.clicked.connect(lambda: self._set_status("imported"))
        reannotate.clicked.connect(self._reannotate)
        self.search.textChanged.connect(self.refresh); self.filter.currentTextChanged.connect(self.refresh)
        self.class_filter.currentTextChanged.connect(self.refresh); self.grade_filter.textChanged.connect(self.refresh); self.risk_filter.stateChanged.connect(self.refresh)
        bar = QHBoxLayout()
        for widget in (files, folder, exclude, restore, reannotate, self.search, self.filter, self.class_filter, self.grade_filter, self.risk_filter): bar.addWidget(widget)
        self.table = QTableWidget(0, 8)
        self.table.setHorizontalHeaderLabels(["选择", "缩略图", "文件名", "尺寸", "状态", "审核", "等级", "风险"])
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        layout = QVBoxLayout(self); layout.addLayout(bar); layout.addWidget(self.table)
        self.refresh()

    def refresh(self) -> None:
        if not hasattr(self, "table"):
            return
        mode = self.filter.currentText()
        class_id = self.class_filter.currentData()
        rows = self.state.query_images(
            text=self.search.text(),
            status="excluded" if mode == "已排除" else None,
            review_status="pending" if mode == "待审核" else "confirmed" if mode == "已确认" else None,
            class_ids={int(class_id)} if class_id is not None else None,
            image_grade=self.grade_filter.text().strip() or None,
            has_risk=True if self.risk_filter.isChecked() else None,
        )
        current_class = self.class_filter.currentData()
        self.class_filter.blockSignals(True)
        self.class_filter.clear(); self.class_filter.addItem("全部类别", None)
        for category in self.state.classes:
            self.class_filter.addItem(category["display_name"], category["class_id"])
        index = self.class_filter.findData(current_class)
        self.class_filter.setCurrentIndex(max(0, index))
        self.class_filter.blockSignals(False)
        self.table.setRowCount(0)
        for image in rows:
            row = self.table.rowCount(); self.table.insertRow(row)
            choice = QTableWidgetItem(); choice.setCheckState(Qt.Unchecked); choice.setData(Qt.UserRole, image.id)
            self.table.setItem(row, 0, choice)
            preview = QLabel(); preview.setPixmap(QPixmap(image.path).scaled(96, 64, Qt.KeepAspectRatio, Qt.SmoothTransformation))
            self.table.setCellWidget(row, 1, preview)
            risk = ",".join(image.risk_flags) or max((obj.get("risk_level", "low") for obj in image.objects), default="low")
            for col, text in ((2, image.file_name), (3, f"{image.width}×{image.height}"), (4, image.status), (5, image.review_status), (6, image.image_grade), (7, risk)):
                self.table.setItem(row, col, QTableWidgetItem(text))
        self.table.resizeRowsToContents()

    def _files(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, "导入道路图片", "", "Images (*.jpg *.jpeg *.png *.webp)")
        self._import(paths)

    def _folder(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "导入图片文件夹")
        self._import([path] if path else [])

    def _import(self, paths: list[str]) -> None:
        if not paths: return
        try:
            added, errors = self.state.import_images(paths)
        except Exception as exc:
            _error(self, "图片管理/导入", exc, "先创建或打开项目，再确认目录权限")
            return
        self.refresh(); self.changed.emit()
        message = f"成功导入 {added} 张。"
        if errors: message += f"\n失败 {len(errors)} 张；首项：{errors[0]['reason']}。{errors[0]['suggestion']}"
        QMessageBox.information(self, "导入完成", message)

    def _selected(self) -> list[str]:
        return [self.table.item(row, 0).data(Qt.UserRole) for row in range(self.table.rowCount()) if self.table.item(row, 0).checkState() == Qt.Checked]

    def _set_status(self, status: str) -> None:
        for image_id in self._selected(): self.state.find_image(image_id).status = status
        if self.state.is_open: self.state.save()
        self.refresh(); self.changed.emit()

    def _reannotate(self) -> None:
        ids = self._selected()
        if not ids:
            QMessageBox.warning(self, "未选择", "请选择需要重新标注的图片。")
            return
        result = self.state.batch_reannotate(ids)
        self.refresh(); self.changed.emit()
        QMessageBox.information(self, "已加入重新标注", json.dumps(result, ensure_ascii=False, indent=2))


class PolicyPage(StatePage):
    compiled = Signal(object)

    def __init__(self, state: WorkflowState, model_service=None) -> None:
        super().__init__(state)
        self.model_service = model_service
        self.runner = AsyncRunner(self)
        self.runner.task_failed.connect(self._compile_failed)
        self.compiled.connect(self._compiled)
        self.prompt = QTextEdit(); self.prompt.setPlaceholderText("自然语言描述类别、分级和属性规则")
        generate = QPushButton("生成/更新策略草案"); generate.clicked.connect(self._generate)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["启用", "ID", "英文名", "显示名", "扩展属性(JSON)"])
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        save = QPushButton("发布新策略版本"); save.clicked.connect(self._save)
        export_json = QPushButton("导出 JSON"); import_json = QPushButton("导入 JSON"); rollback = QPushButton("回滚上一版")
        export_json.clicked.connect(self._export_json); import_json.clicked.connect(self._import_json); rollback.clicked.connect(self._rollback)
        actions = QHBoxLayout()
        for widget in (generate, save, export_json, import_json, rollback): actions.addWidget(widget)
        layout = QVBoxLayout(self); layout.addWidget(QLabel("标注策略与类别")); layout.addWidget(self.prompt); layout.addLayout(actions); layout.addWidget(self.table)
        self.refresh()

    def refresh(self) -> None:
        if not hasattr(self, "table"): return
        self.prompt.setPlainText(self.state.policy_prompt)
        self.table.setRowCount(0)
        for category in self.state.classes:
            row = self.table.rowCount(); self.table.insertRow(row)
            enabled = QTableWidgetItem(); enabled.setCheckState(Qt.Checked if category.get("enabled", True) else Qt.Unchecked)
            self.table.setItem(row, 0, enabled)
            for col, value in ((1, category["class_id"]), (2, category["name"]), (3, category["display_name"]), (4, json.dumps(category.get("attributes", []), ensure_ascii=False))):
                self.table.setItem(row, col, QTableWidgetItem(str(value)))

    def _generate(self) -> None:
        text = self.prompt.toPlainText().strip()
        if not text:
            QMessageBox.warning(self, "策略描述缺失", "请输入类别、分级或属性规则。")
            return
        self.state.policy_prompt = text
        if self.model_service is None:
            QMessageBox.information(self, "草案已更新", "已保留默认六类草案；请核对属性后发布。")
            return
        self.runner.submit(self._compile(text))

    async def _compile(self, text: str) -> None:
        self.compiled.emit(await self.model_service.compile_policy(self.state, text))

    def _compiled(self, result) -> None:
        classes, warnings = result
        self.state.classes = classes
        self.refresh()
        message = "模型已生成可编辑策略草案；请核对后发布。"
        if warnings: message += "\n" + "\n".join(warnings)
        QMessageBox.information(self, "草案已生成", message)

    def _compile_failed(self, exc: BaseException) -> None:
        _error(self, "策略/自然语言生成", exc, "先完成模型配置与连接测试，或手动编辑默认策略表格")

    def _save(self) -> None:
        try:
            classes = []
            for row in range(self.table.rowCount()):
                classes.append({
                    "enabled": self.table.item(row, 0).checkState() == Qt.Checked,
                    "class_id": int(self.table.item(row, 1).text()),
                    "name": self.table.item(row, 2).text().strip(),
                    "display_name": self.table.item(row, 3).text().strip(),
                    "attributes": json.loads(self.table.item(row, 4).text() or "[]"),
                })
            if len({item["class_id"] for item in classes}) != len(classes): raise ValueError("类别 ID 重复")
            if len({item["name"] for item in classes}) != len(classes): raise ValueError("类别英文名重复")
            self.state.publish_policy(self.prompt.toPlainText(), classes)
        except Exception as exc:
            _error(self, "策略/发布", exc, "修正重复 ID、英文名或属性 JSON 后重试")
            return
        self.changed.emit(); QMessageBox.information(self, "发布成功", f"策略 v{self.state.policy_version} 已保存。")

    def _export_json(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "导出策略 JSON", "policy.json", "JSON (*.json)")
        if not path:
            return
        try:
            self.state.export_policy_json(path)
        except Exception as exc:
            _error(self, "策略/导出 JSON", exc, "选择可写路径后重试")

    def _import_json(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "导入策略 JSON", "", "JSON (*.json)")
        if not path:
            return
        try:
            self.state.import_policy_json(path)
        except Exception as exc:
            _error(self, "策略/导入 JSON", exc, "确认 JSON 包含 classes 且类别 ID 不重复")
            return
        self.refresh(); self.changed.emit()

    def _rollback(self) -> None:
        if len(self.state.policy_history) < 2:
            QMessageBox.information(self, "无历史版本", "当前没有可回滚的策略版本。")
            return
        target = self.state.policy_history[-2]["version"]
        try:
            self.state.rollback_policy(target)
        except Exception as exc:
            _error(self, "策略/回滚", exc, "确认历史版本仍存在")
            return
        self.refresh(); self.changed.emit()

    def closeEvent(self, event) -> None:
        self.runner.close(); super().closeEvent(event)


class EditorPage(StatePage):
    def __init__(self, state: WorkflowState) -> None:
        super().__init__(state)
        self.images = QListWidget(); self.images.setFixedWidth(220); self.images.currentRowChanged.connect(self._load)
        self.canvas = AnnotationEditorWidget(); self.canvas.boxCreated.connect(self._box_created); self.canvas.deleteRequested.connect(self._delete)
        self.category = QComboBox()
        self.attributes = QLineEdit(); self.attributes.setPlaceholderText('{"grade":"medium"}')
        draw = QPushButton("绘制矩形框 (W)"); draw.clicked.connect(lambda: setattr(self.canvas.scene, "draw_mode", True))
        undo = QPushButton("撤销"); redo = QPushButton("重做"); save = QPushButton("保存移动/缩放")
        undo.clicked.connect(lambda: self._history(-1)); redo.clicked.connect(lambda: self._history(1)); save.clicked.connect(self._save_geometry)
        controls = QHBoxLayout()
        for widget in (self.category, self.attributes, draw, undo, redo, save): controls.addWidget(widget)
        right = QVBoxLayout(); right.addLayout(controls); right.addWidget(self.canvas)
        root = QHBoxLayout(self); root.addWidget(self.images); root.addLayout(right, 1)
        self._history_cursor = 0
        self.refresh()

    def refresh(self) -> None:
        if not hasattr(self, "images"): return
        current = self.images.currentRow(); self.images.clear()
        self.images.addItems([item.file_name for item in self.state.images if item.status != "excluded"])
        self.category.clear(); self.category.addItems([item["display_name"] for item in self.state.classes if item.get("enabled", True)])
        if self.images.count(): self.images.setCurrentRow(max(0, min(current, self.images.count() - 1)))

    def _current(self):
        visible = [item for item in self.state.images if item.status != "excluded"]
        row = self.images.currentRow()
        return visible[row] if 0 <= row < len(visible) else None

    def _load(self, _row: int) -> None:
        image = self._current()
        if image is None: return
        self.canvas.set_image(QPixmap(image.path))
        for obj in image.objects:
            x1, y1, x2, y2 = obj["bbox"]
            from PySide6.QtCore import QRectF
            self.canvas.add_box(obj["id"], QRectF(x1, y1, x2 - x1, y2 - y1), QColor("#00d084"), obj["class_name"], risk=obj.get("risk_level") in {"high", "blocked"})

    def _box_created(self, rect) -> None:
        image = self._current()
        if image is None: return
        enabled = [item for item in self.state.classes if item.get("enabled", True)]
        try:
            attrs = json.loads(self.attributes.text() or "{}")
            obj = self.state.add_annotation(image.id, enabled[self.category.currentIndex()]["class_id"], (rect.left(), rect.top(), rect.right(), rect.bottom()), attributes=attrs)
        except Exception as exc:
            _error(self, "标注编辑/创建矩形框", exc, "检查类别、属性 JSON 和矩形范围")
            return
        self.canvas.add_box(obj["id"], rect, label=obj["class_name"]); self.changed.emit()

    def _delete(self, ids: list[str]) -> None:
        image = self._current()
        if image is None: return
        for object_id in ids: self.state.delete_annotation(image.id, object_id)
        self._load(self.images.currentRow()); self.changed.emit()

    def _save_geometry(self) -> None:
        image = self._current()
        if image is None: return
        try:
            for item in self.canvas.scene.items():
                if isinstance(item, BBoxGraphicsItem):
                    rect = item.mapRectToScene(item.rect())
                    self.state.update_annotation(image.id, item.annotation_id, {"bbox": [rect.left(), rect.top(), rect.right(), rect.bottom()]})
        except Exception as exc:
            _error(self, "标注编辑/移动缩放", exc, "将框移动回图片边界内后重试")
            self._load(self.images.currentRow()); return
        self.changed.emit(); QMessageBox.information(self, "已保存", "矩形框位置、类别和属性历史已持久化。")

    def _history(self, direction: int) -> None:
        image = self._current()
        if image is None: return
        changed = self.state.undo(image.id) if direction < 0 else self.state.redo(image.id)
        if not changed:
            QMessageBox.information(self, "操作历史", "没有可执行的历史操作。")
            return
        self._load(self.images.currentRow()); self.changed.emit()


class AutoAnnotationPage(StatePage):
    progress_received = Signal(str)
    completed = Signal(object)

    def __init__(self, state: WorkflowState, model_service) -> None:
        super().__init__(state)
        self.model_service = model_service
        self.runner = AsyncRunner(self)
        self.runner.task_failed.connect(self._failed)
        self.progress_received.connect(self._show_progress)
        self.completed.connect(self._finished)
        self.concurrency = QSpinBox(); self.concurrency.setRange(1, 16); self.concurrency.setValue(2)
        self.retry = QSpinBox(); self.retry.setRange(0, 5); self.retry.setValue(2)
        self.start = QPushButton("开始自动标注"); self.start.clicked.connect(self._start)
        self.output = QTextEdit(); self.output.setReadOnly(True)
        form = QFormLayout(); form.addRow("并发", self.concurrency); form.addRow("失败重试", self.retry)
        layout = QVBoxLayout(self); layout.addWidget(QLabel("使用模型页已验证的唯一视觉模型。失败图片保留为待处理，可再次运行。")); layout.addLayout(form); layout.addWidget(self.start); layout.addWidget(self.output)
        self.refresh()

    def refresh(self) -> None:
        if hasattr(self, "output"):
            pending = sum(item.status != "excluded" and not item.objects for item in self.state.images)
            self.output.setPlainText(f"待标注：{pending}\n已有结果：{sum(bool(item.objects) for item in self.state.images)}")

    def _start(self) -> None:
        self.start.setEnabled(False)
        self.runner.submit(self._run(self.retry.value()))

    async def _run(self, retries: int) -> None:
        pending = [item for item in self.state.images if item.status != "excluded" and not item.objects]
        if not pending: raise ValueError("没有待标注图片；请先导入图片或清理现有结果")
        failures = []
        for index, image in enumerate(pending, 1):
            last_error = None
            for _attempt in range(retries + 1):
                try:
                    objects = await self.model_service.annotate_image(self.state, image)
                    image.image_attributes = objects[0].pop("image_attributes", {}) if objects else {}
                    for obj in objects:
                        uncertainties = obj.pop("uncertainties", [])
                        confidence = obj.pop("confidence", None); obj.pop("reason", None)
                        created = self.state.add_annotation(image.id, obj.pop("class_id"), obj.pop("bbox"), attributes=obj.pop("attributes", {}), source="model")
                        created["risk_level"] = "medium" if uncertainties or (confidence is not None and confidence < 0.5) else "low"
                        image.risk_flags.extend(uncertainties)
                    image.status = "annotated"
                    self.state.save()
                    last_error = None
                    break
                except Exception as exc:
                    last_error = exc
            if last_error:
                failures.append({"image": image.file_name, "reason": type(last_error).__name__, "suggestion": "检查模型诊断、网络和响应 JSON 后重试"})
            self.progress_received.emit(f"{index}/{len(pending)}  {image.file_name}")
        self.completed.emit(failures)

    def _show_progress(self, text: str) -> None:
        self.output.append(text)

    def _finished(self, failures: list[dict]) -> None:
        self.start.setEnabled(True); self.changed.emit(); self.refresh()
        if failures: QMessageBox.warning(self, "任务完成但有失败", json.dumps(failures, ensure_ascii=False, indent=2))
        else: QMessageBox.information(self, "自动标注完成", "全部图片已生成候选结果，请进入人工审核。")

    def _failed(self, exc: BaseException) -> None:
        self.start.setEnabled(True); _error(self, "自动标注/任务调度", exc, "先配置并测试模型，确认项目内存在待标注图片")

    def closeEvent(self, event) -> None:
        self.runner.close(); super().closeEvent(event)


class ProjectSettingsPage(StatePage):
    def __init__(self, state: WorkflowState) -> None:
        super().__init__(state)
        self.output = QTextEdit(); self.output.setReadOnly(True)
        backup = QPushButton("创建项目备份"); backup.clicked.connect(self._backup)
        layout = QVBoxLayout(self); layout.addWidget(QLabel("项目状态与恢复")); layout.addWidget(self.output); layout.addWidget(backup); self.refresh()

    def refresh(self) -> None:
        if hasattr(self, "output"):
            self.output.setPlainText(json.dumps({"project": self.state.project_name, "root": self.state.project_root, "state_saved": self.state.is_open and self.state.state_path.is_file(), "images": len(self.state.images), "review_records": len(self.state.review_history)}, ensure_ascii=False, indent=2))

    def _backup(self) -> None:
        if not self.state.is_open: QMessageBox.warning(self, "无项目", "请先创建或打开项目。"); return
        target = QFileDialog.getExistingDirectory(self, "选择备份父目录")
        if not target: return
        import shutil
        destination = Path(target) / f"{self.state.project_name}-backup"
        try:
            if destination.exists(): raise FileExistsError("备份目标已存在")
            shutil.copytree(self.state.project_root, destination)
        except Exception as exc:
            _error(self, "项目设置/备份", exc, "选择可写且无同名目录的位置")
            return
        QMessageBox.information(self, "备份完成", str(destination))


class ReviewPage(StatePage):
    def __init__(self, state: WorkflowState) -> None:
        super().__init__(state)
        self.table = QTableWidget(0, 5); self.table.setHorizontalHeaderLabels(["选择", "图片", "目标数", "风险", "状态"]); self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        confirm = QPushButton("批量确认"); reject = QPushButton("批量驳回")
        confirm.clicked.connect(self._confirm); reject.clicked.connect(self._reject)
        self.history = QTextEdit(); self.history.setReadOnly(True)
        actions = QHBoxLayout(); actions.addWidget(confirm); actions.addWidget(reject); actions.addStretch()
        layout = QVBoxLayout(self); layout.addWidget(QLabel("待审核结果与修改历史")); layout.addWidget(self.table); layout.addLayout(actions); layout.addWidget(self.history)
        self.refresh()

    def refresh(self) -> None:
        if not hasattr(self, "table"): return
        pending = [item for item in self.state.images if item.review_status != "confirmed" and item.status != "excluded"]
        self.table.setRowCount(0)
        for image in pending:
            row = self.table.rowCount(); self.table.insertRow(row)
            check = QTableWidgetItem(); check.setCheckState(Qt.Unchecked); check.setData(Qt.UserRole, image.id); self.table.setItem(row, 0, check)
            risk = max((obj.get("risk_level", "low") for obj in image.objects), default="low")
            for col, text in ((1, image.file_name), (2, len(image.objects)), (3, risk), (4, image.review_status)): self.table.setItem(row, col, QTableWidgetItem(str(text)))
        self.history.setPlainText("\n".join(f"{item['created_at']}  {item['action']}  {item['image_id']}  {item['reason']}" for item in self.state.review_history[-100:]))

    def _confirm(self) -> None:
        ids = [self.table.item(row, 0).data(Qt.UserRole) for row in range(self.table.rowCount()) if self.table.item(row, 0).checkState() == Qt.Checked]
        if not ids: QMessageBox.warning(self, "未选择", "请选择至少一张待审核图片。"); return
        self.state.confirm(ids); self.refresh(); self.changed.emit()

    def _reject(self) -> None:
        ids = [self.table.item(row, 0).data(Qt.UserRole) for row in range(self.table.rowCount()) if self.table.item(row, 0).checkState() == Qt.Checked]
        if not ids: QMessageBox.warning(self, "未选择", "请选择至少一张待审核图片。"); return
        self.state.reject(ids); self.refresh(); self.changed.emit()


class QualityPage(StatePage):
    def __init__(self, state: WorkflowState) -> None:
        super().__init__(state)
        self.output = QTextEdit(); self.output.setReadOnly(True)
        self.issue_table = QTableWidget(0, 6)
        self.issue_table.setHorizontalHeaderLabels(["级别", "问题", "图片", "目标", "说明", "建议"])
        self.issue_table.horizontalHeader().setSectionResizeMode(4, QHeaderView.Stretch)
        refresh = QPushButton("重新分析"); export = QPushButton("导出 QA 报告")
        refresh.clicked.connect(self.refresh); export.clicked.connect(self._export)
        actions = QHBoxLayout(); actions.addWidget(refresh); actions.addWidget(export); actions.addStretch()
        layout = QVBoxLayout(self); layout.addLayout(actions); layout.addWidget(self.output); layout.addWidget(self.issue_table)
        self.refresh()

    def refresh(self) -> None:
        if not hasattr(self, "output"):
            return
        summary = self.state.quality_summary()
        qa = self.state.qa_summary(require_image_grade=False, require_object_grade=False)
        self.output.setPlainText(json.dumps({"quality": summary, "qa": {key: value for key, value in qa.items() if key != "issues"}}, ensure_ascii=False, indent=2))
        self.issue_table.setRowCount(0)
        for issue in qa["issues"]:
            row = self.issue_table.rowCount(); self.issue_table.insertRow(row)
            values = [issue["severity"], issue["code"], issue["file_name"], issue["object_id"], issue["message"], issue["suggested_action"]]
            for col, value in enumerate(values):
                self.issue_table.setItem(row, col, QTableWidgetItem(str(value)))

    def _export(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "选择 QA 报告导出目录")
        if not path:
            return
        try:
            result = self.state.export_qa_report(path)
        except Exception as exc:
            _error(self, "质量分析/导出 QA 报告", exc, "选择可写目录后重试")
            return
        QMessageBox.information(self, "QA 报告已导出", json.dumps(result, ensure_ascii=False, indent=2))


class ExportPage(StatePage):
    def __init__(self, state: WorkflowState) -> None:
        super().__init__(state)
        self.target = QLineEdit(); choose = QPushButton("选择目录"); choose.clicked.connect(self._choose)
        self.yolo = QCheckBox("YOLO"); self.voc = QCheckBox("VOC XML"); self.jsonl = QCheckBox("JSONL"); self.preview = QCheckBox("预览图"); self.zip = QCheckBox("ZIP")
        for item in (self.yolo, self.voc, self.jsonl): item.setChecked(True)
        self.train = QSpinBox(); self.train.setRange(0, 100); self.train.setValue(80)
        self.val = QSpinBox(); self.val.setRange(0, 100); self.val.setValue(10)
        self.test = QSpinBox(); self.test.setRange(0, 100); self.test.setValue(10)
        self.seed = QSpinBox(); self.seed.setRange(0, 999999); self.seed.setValue(42)
        run = QPushButton("导出并校验"); run.clicked.connect(self._run); self.result = QTextEdit(); self.result.setReadOnly(True)
        row = QHBoxLayout(); row.addWidget(self.target); row.addWidget(choose)
        formats = QHBoxLayout()
        for widget in (self.yolo, self.voc, self.jsonl, self.preview, self.zip): formats.addWidget(widget)
        formats.addStretch()
        split = QFormLayout(); split.addRow("train %", self.train); split.addRow("val %", self.val); split.addRow("test %", self.test); split.addRow("随机种子", self.seed)
        layout = QVBoxLayout(self); layout.addLayout(row); layout.addLayout(formats); layout.addLayout(split); layout.addWidget(run); layout.addWidget(self.result)

    def _choose(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "选择导出父目录")
        if path: self.target.setText(str(Path(path) / f"{self.state.project_name or 'roadlabel'}-dataset"))

    def _run(self) -> None:
        formats = {name for checked, name in ((self.yolo.isChecked(), "yolo"), (self.voc.isChecked(), "voc"), (self.jsonl.isChecked(), "jsonl"), (self.preview.isChecked(), "preview")) if checked}
        try:
            if not formats: raise ValueError("至少选择一种导出格式")
            total = self.train.value() + self.val.value() + self.test.value()
            if total <= 0:
                raise ValueError("划分比例总和必须大于 0")
            ratios = (self.train.value() / total, self.val.value() / total, self.test.value() / total)
            report = self.state.export(self.target.text(), formats, split_ratios=ratios, seed=self.seed.value(), create_zip=self.zip.isChecked())
        except Exception as exc:
            _error(self, "导出/生成数据集", exc, "确认已审核数据、目标目录可写且目标尚未存在")
            return
        self.result.setPlainText(json.dumps(report.model_dump(mode="json"), ensure_ascii=False, indent=2)); self.changed.emit()
