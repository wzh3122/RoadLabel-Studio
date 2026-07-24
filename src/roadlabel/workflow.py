"""Small persistent application workflow used by the desktop shell.

The service layer remains the source of the individual domain rules.  This
module owns the user-visible session so every main-window page works on the
same project instead of keeping disconnected demo state.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import csv
from collections import Counter
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable
from uuid import uuid4

from PIL import Image

from roadlabel.domain.dto import (
    AnnotationObjectDTO,
    DetectionClassDTO,
    ReviewStatus,
)
from roadlabel.exporters import ExportCoordinator, ExportImage, ExportSnapshot
from roadlabel.image_processing.bbox import BBox
from roadlabel.image_processing.tiler import ImageTiler


SUPPORTED_IMAGES = {".jpg", ".jpeg", ".png", ".webp"}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass(slots=True)
class WorkflowImage:
    id: str
    path: str
    file_name: str
    width: int
    height: int
    sha256: str
    status: str = "imported"
    review_status: str = "pending"
    image_class: str = ""
    image_grade: str = ""
    image_attributes: dict[str, Any] = field(default_factory=dict)
    objects: list[dict[str, Any]] = field(default_factory=list)
    risk_flags: list[str] = field(default_factory=list)
    model_response: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class WorkflowState:
    project_name: str = ""
    project_root: str = ""
    policy_version: int = 1
    policy_prompt: str = ""
    classes: list[dict[str, Any]] = field(default_factory=list)
    images: list[WorkflowImage] = field(default_factory=list)
    review_history: list[dict[str, Any]] = field(default_factory=list)
    policy_history: list[dict[str, Any]] = field(default_factory=list)
    task_events: list[dict[str, Any]] = field(default_factory=list)
    panel_sizes: dict[str, int] = field(default_factory=dict)

    STATE_FILE = ".roadlabel-workflow.json"
    PROJECT_DIRS = ("images", "thumbnails", "model_responses", "recovery", "exports", "logs")

    def __post_init__(self) -> None:
        if not self.classes:
            self.classes = [
                {"class_id": 0, "name": "crack", "display_name": "裂缝", "enabled": True, "attributes": []},
                {"class_id": 1, "name": "pothole", "display_name": "坑槽", "enabled": True, "attributes": []},
                {"class_id": 2, "name": "traffic_sign", "display_name": "交通标志牌", "enabled": True, "attributes": []},
                {"class_id": 3, "name": "manhole_cover", "display_name": "井盖", "enabled": True, "attributes": []},
                {"class_id": 4, "name": "road_marking", "display_name": "道路标线", "enabled": True, "attributes": []},
                {"class_id": 5, "name": "guardrail", "display_name": "护栏", "enabled": True, "attributes": []},
            ]

    @property
    def is_open(self) -> bool:
        return bool(self.project_root)

    @property
    def state_path(self) -> Path:
        if not self.is_open:
            raise RuntimeError("尚未打开项目；请先在工作台创建或打开项目")
        return Path(self.project_root) / self.STATE_FILE

    def create_project(self, parent: str, name: str) -> None:
        clean = name.strip()
        if not clean or any(char in clean for char in '<>:"/\\|?*'):
            raise ValueError("项目名称为空或包含 Windows 禁用字符")
        parent_path = Path(parent).expanduser().resolve()
        if not parent_path.is_dir():
            raise ValueError("父目录不存在；请选择已有目录")
        root = parent_path / clean
        if root.exists():
            raise FileExistsError("项目目录已存在；请更换名称或打开已有项目")
        root.mkdir()
        try:
            for name_ in self.PROJECT_DIRS:
                (root / name_).mkdir()
            self.project_name = clean
            self.project_root = str(root)
            self.images.clear()
            self.review_history.clear()
            self.policy_history.clear()
            self.task_events.clear()
            self._snapshot_policy("initial", "默认道路标注模板")
            self.save()
        except Exception:
            shutil.rmtree(root, ignore_errors=True)
            self.project_name = self.project_root = ""
            raise

    @classmethod
    def open_project(cls, root: str) -> "WorkflowState":
        path = Path(root).expanduser().resolve()
        state_file = path / cls.STATE_FILE
        if not state_file.is_file():
            raise ValueError("项目状态文件缺失；请选择 RoadLabel Studio 项目目录")
        try:
            payload = json.loads(state_file.read_text(encoding="utf-8"))
            payload["images"] = [WorkflowImage(**_with_workflow_image_defaults(item)) for item in payload.get("images", [])]
            state = cls(**payload)
        except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
            raise ValueError("项目状态损坏；请从备份恢复或检查文件权限") from exc
        state.project_root = str(path)
        return state

    def save(self) -> None:
        payload = asdict(self)
        target = self.state_path
        temporary = target.with_suffix(".tmp")
        temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(target)

    def query_images(
        self,
        *,
        text: str = "",
        status: str | None = None,
        review_status: str | None = None,
        class_ids: set[int] | None = None,
        image_grade: str | None = None,
        has_risk: bool | None = None,
    ) -> list[WorkflowImage]:
        query = text.casefold().strip()
        result: list[WorkflowImage] = []
        for image in self.images:
            if query and query not in image.file_name.casefold():
                continue
            if status and image.status != status:
                continue
            if review_status and image.review_status != review_status:
                continue
            if image_grade and image.image_grade != image_grade:
                continue
            if class_ids is not None and not any(int(obj["class_id"]) in class_ids for obj in image.objects):
                continue
            risky = bool(image.risk_flags) or any(obj.get("risk_level") in {"high", "blocked"} for obj in image.objects)
            if has_risk is not None and risky != has_risk:
                continue
            result.append(image)
        return result

    def import_images(self, sources: Iterable[str], *, recursive: bool = True) -> tuple[int, list[dict[str, str]]]:
        self.state_path  # assert project is open
        candidates: list[Path] = []
        for source in sources:
            path = Path(source).expanduser().resolve()
            if path.is_dir():
                iterator = path.rglob("*") if recursive else path.glob("*")
                candidates.extend(item for item in iterator if item.is_file() and item.suffix.lower() in SUPPORTED_IMAGES)
            elif path.is_file() and path.suffix.lower() in SUPPORTED_IMAGES:
                candidates.append(path)
        known = {item.sha256 for item in self.images}
        errors: list[dict[str, str]] = []
        added = 0
        for path in dict.fromkeys(candidates):
            try:
                digest = hashlib.sha256(path.read_bytes()).hexdigest()
                if digest in known:
                    continue
                with Image.open(path) as image:
                    image.load()
                    width, height = image.size
                    if width <= 0 or height <= 0:
                        raise ValueError("empty image")
                self.images.append(WorkflowImage(uuid4().hex, str(path), path.name, width, height, digest))
                known.add(digest)
                added += 1
            except Exception as exc:
                errors.append({
                    "path": str(path),
                    "location": "图片导入/解码",
                    "reason": type(exc).__name__,
                    "suggestion": "确认文件完整且为 JPG、PNG 或 WEBP 后重试",
                })
        self.save()
        return added, errors

    def find_image(self, image_id: str) -> WorkflowImage:
        try:
            return next(item for item in self.images if item.id == image_id)
        except StopIteration as exc:
            raise KeyError("图片不存在或已被移除") from exc

    def add_annotation(
        self,
        image_id: str,
        class_id: int,
        bbox: tuple[float, float, float, float],
        *,
        attributes: dict[str, Any] | None = None,
        source: str = "human",
    ) -> dict[str, Any]:
        image = self.find_image(image_id)
        x1, y1, x2, y2 = (float(value) for value in bbox)
        if not (0 <= x1 < x2 <= image.width and 0 <= y1 < y2 <= image.height):
            raise ValueError("bbox 越界或面积为零；请在图片范围内重新绘制")
        category = next((item for item in self.classes if item["class_id"] == class_id), None)
        if category is None or not category.get("enabled", True):
            raise ValueError("类别不存在或已禁用；请在策略页启用后重试")
        obj = {
            "id": uuid4().hex,
            "class_id": class_id,
            "class_name": category["name"],
            "bbox": [x1, y1, x2, y2],
            "attributes": dict(attributes or {}),
            "source": source,
            "risk_level": "medium" if source == "model" else "low",
            "review_status": "pending",
        }
        image.objects.append(obj)
        image.review_status = "pending"
        self._record(image, "create_bbox", None, obj)
        self.save()
        return obj

    def update_annotation(self, image_id: str, object_id: str, changes: dict[str, Any]) -> dict[str, Any]:
        image = self.find_image(image_id)
        obj = next((item for item in image.objects if item["id"] == object_id), None)
        if obj is None:
            raise KeyError("标注框不存在")
        before = json.loads(json.dumps(obj))
        if "bbox" in changes:
            x1, y1, x2, y2 = map(float, changes["bbox"])
            if not (0 <= x1 < x2 <= image.width and 0 <= y1 < y2 <= image.height):
                raise ValueError("bbox 越界或面积为零")
            changes = changes | {"bbox": [x1, y1, x2, y2]}
        if "class_id" in changes:
            category = next((item for item in self.classes if item["class_id"] == changes["class_id"]), None)
            if category is None:
                raise ValueError("类别不存在")
            changes = changes | {"class_name": category["name"]}
        obj.update(changes)
        obj["source"] = "human"
        self._record(image, "edit", before, obj)
        self.save()
        return obj

    def delete_annotation(self, image_id: str, object_id: str) -> None:
        image = self.find_image(image_id)
        index = next((i for i, item in enumerate(image.objects) if item["id"] == object_id), None)
        if index is None:
            raise KeyError("标注框不存在")
        before = image.objects.pop(index)
        self._record(image, "delete_bbox", before, None)
        self.save()

    def confirm(self, image_ids: Iterable[str], reason: str = "人工确认") -> int:
        count = 0
        for image_id in image_ids:
            image = self.find_image(image_id)
            before = image.review_status
            image.review_status = "confirmed"
            for obj in image.objects:
                obj["review_status"] = "confirmed"
            self._record(image, "confirm", {"review_status": before}, {"review_status": "confirmed"}, reason)
            count += 1
        self.save()
        return count

    def reject(self, image_ids: Iterable[str], reason: str = "人工驳回") -> int:
        count = 0
        for image_id in image_ids:
            image = self.find_image(image_id)
            before = {"review_status": image.review_status, "status": image.status}
            image.review_status = "rejected"
            image.status = "rejected"
            for obj in image.objects:
                obj["review_status"] = "rejected"
                obj["risk_level"] = "high"
            self._record(image, "reject", before, {"review_status": "rejected", "status": "rejected"}, reason)
            count += 1
        self.save()
        return count

    def batch_reannotate(self, image_ids: Iterable[str], reason: str = "批量重新标注") -> dict[str, int]:
        queued = protected = 0
        for image_id in image_ids:
            image = self.find_image(image_id)
            before = json.loads(json.dumps(image.objects))
            retained = [obj for obj in image.objects if obj.get("source") == "human"]
            protected += len(retained)
            removed = len(image.objects) - len(retained)
            image.objects = retained
            image.status = "imported"
            image.review_status = "pending"
            self._record(image, "queue_reannotate", before, json.loads(json.dumps(retained)), reason)
            queued += int(removed > 0 or not before)
        self.save()
        return {"queued": queued, "protected_human_objects": protected}

    def risk_review_queue(self) -> list[WorkflowImage]:
        return self.query_images(has_risk=True, review_status="pending")

    def undo(self, image_id: str) -> bool:
        image = self.find_image(image_id)
        record = next((item for item in reversed(self.review_history) if item["image_id"] == image_id and item["action"] in {"create_bbox", "edit", "delete_bbox"} and not item.get("undone")), None)
        if record is None:
            return False
        if record["action"] == "create_bbox":
            object_id = record["after"]["id"]
            image.objects = [item for item in image.objects if item["id"] != object_id]
        elif record["action"] == "delete_bbox":
            image.objects.append(json.loads(json.dumps(record["before"])))
        else:
            object_id = record["before"]["id"]
            index = next(i for i, item in enumerate(image.objects) if item["id"] == object_id)
            image.objects[index] = json.loads(json.dumps(record["before"]))
        record["undone"] = True
        self.save()
        return True

    def redo(self, image_id: str) -> bool:
        image = self.find_image(image_id)
        record = next((item for item in reversed(self.review_history) if item["image_id"] == image_id and item.get("undone")), None)
        if record is None:
            return False
        if record["action"] == "create_bbox":
            image.objects.append(json.loads(json.dumps(record["after"])))
        elif record["action"] == "delete_bbox":
            object_id = record["before"]["id"]
            image.objects = [item for item in image.objects if item["id"] != object_id]
        else:
            object_id = record["after"]["id"]
            index = next(i for i, item in enumerate(image.objects) if item["id"] == object_id)
            image.objects[index] = json.loads(json.dumps(record["after"]))
        record["undone"] = False
        self.save()
        return True

    def quality_summary(self) -> dict[str, Any]:
        objects = [obj for image in self.images for obj in image.objects]
        invalid = 0
        for image in self.images:
            for obj in image.objects:
                x1, y1, x2, y2 = obj["bbox"]
                invalid += int(not (0 <= x1 < x2 <= image.width and 0 <= y1 < y2 <= image.height))
        class_counts = {
            category["display_name"]: sum(obj["class_id"] == category["class_id"] for obj in objects)
            for category in self.classes
        }
        grade_counts = Counter(
            image.image_grade or image.image_attributes.get("grade", "未分级")
            for image in self.images
        )
        object_grade_counts = Counter(
            obj.get("attributes", {}).get("grade", "未分级")
            for obj in objects
        )
        manual_creates = sum(item["action"] == "create_bbox" and (item.get("after") or {}).get("source") == "human" for item in self.review_history)
        deletes = sum(item["action"] == "delete_bbox" for item in self.review_history)
        edits = [item for item in self.review_history if item["action"] == "edit"]
        class_edits = sum((item.get("before") or {}).get("class_id") != (item.get("after") or {}).get("class_id") for item in edits)
        bbox_edits = sum((item.get("before") or {}).get("bbox") != (item.get("after") or {}).get("bbox") for item in edits)
        task_total = max(1, len(self.task_events))
        api_failures = sum(item.get("kind") == "api_failure" for item in self.task_events)
        json_failures = sum(item.get("kind") == "json_failure" for item in self.task_events)
        empty_images = sum(not image.objects and image.status != "excluded" for image in self.images)
        low_sample_classes = [name for name, count in class_counts.items() if count and count < 20]
        if class_counts:
            non_zero = [count for count in class_counts.values() if count]
            imbalance = max(non_zero) / min(non_zero) if len(non_zero) >= 2 else 1.0
        else:
            imbalance = 1.0
        return {
            "images": len(self.images),
            "objects": len(objects),
            "confirmed": sum(item.review_status == "confirmed" for item in self.images),
            "pending": sum(item.review_status != "confirmed" for item in self.images),
            "invalid_bbox": invalid,
            "class_counts": class_counts,
            "image_grade_counts": dict(grade_counts),
            "object_grade_counts": dict(object_grade_counts),
            "empty_annotations": empty_images,
            "manual_added_rate": manual_creates / max(1, len(objects)),
            "manual_deleted_rate": deletes / max(1, deletes + len(objects)),
            "class_modified_rate": class_edits / max(1, len(edits)),
            "bbox_modified_rate": bbox_edits / max(1, len(edits)),
            "api_failure_rate": api_failures / task_total,
            "json_failure_rate": json_failures / task_total,
            "low_sample_classes": low_sample_classes,
            "class_imbalance_ratio": imbalance,
            "blocking_issues": ["存在越界或零面积 bbox"] if invalid else [],
        }

    def quality_issues(
        self,
        *,
        duplicate_iou_threshold: float = 0.9,
        require_image_grade: bool = False,
        require_object_grade: bool = False,
    ) -> list[dict[str, Any]]:
        if not 0 < duplicate_iou_threshold <= 1:
            raise ValueError("duplicate_iou_threshold must be in (0, 1]")
        class_by_id = {int(item["class_id"]): item for item in self.classes}
        issues: list[dict[str, Any]] = []
        for image in self.images:
            if image.status == "excluded":
                continue
            path = Path(image.path)
            if not path.is_file():
                issues.append(self._quality_issue("missing_file", "error", image, None, "图片文件缺失", "重新定位文件或从项目中移除该图片"))
            if image.review_status != "confirmed":
                issues.append(self._quality_issue("pending_review", "warning", image, None, "图片尚未人工确认", "进入审核中心确认或驳回"))
            if not image.objects:
                issues.append(self._quality_issue("empty_annotation", "warning", image, None, "图片没有目标标注", "确认是否为空样本，或补充标注"))
            if require_image_grade and not (image.image_grade or image.image_attributes.get("grade")):
                issues.append(self._quality_issue("missing_image_grade", "warning", image, None, "整图等级缺失", "在标注编辑器或属性面板补充整图等级"))
            for flag in image.risk_flags:
                issues.append(self._quality_issue("model_risk_flag", "warning", image, None, f"模型风险标记：{flag}", "人工复核模型原始响应和标注结果"))
            for obj in image.objects:
                issue_object = dict(obj)
                class_id = int(obj.get("class_id", -1))
                category = class_by_id.get(class_id)
                if category is None:
                    issues.append(self._quality_issue("unknown_class", "error", image, issue_object, "目标类别不在当前策略中", "回滚策略或重新指定目标类别"))
                elif not category.get("enabled", True):
                    issues.append(self._quality_issue("disabled_class", "warning", image, issue_object, "目标类别已在策略中禁用", "启用类别或迁移该目标到有效类别"))
                if require_object_grade and not obj.get("attributes", {}).get("grade"):
                    issues.append(self._quality_issue("missing_object_grade", "warning", image, issue_object, "目标等级缺失", "补充目标属性中的 grade"))
                if obj.get("risk_level") in {"high", "blocked"}:
                    issues.append(self._quality_issue("high_risk_object", "warning", image, issue_object, "目标被标记为高风险", "人工复核类别、坐标和属性"))
                confidence = obj.get("confidence", obj.get("model_confidence"))
                if isinstance(confidence, (int, float)) and confidence < 0.5:
                    issues.append(self._quality_issue("low_confidence", "warning", image, issue_object, "模型置信度低于 0.5", "人工复核或重新标注"))
                try:
                    x1, y1, x2, y2 = (float(value) for value in obj["bbox"])
                except (KeyError, TypeError, ValueError):
                    issues.append(self._quality_issue("malformed_bbox", "error", image, issue_object, "bbox 格式无法解析", "删除或重画该目标框"))
                    continue
                if not (0 <= x1 < x2 <= image.width and 0 <= y1 < y2 <= image.height):
                    issues.append(self._quality_issue("invalid_bbox", "error", image, issue_object, "bbox 越界或面积无效", "将框调整回图片范围内"))
            for left_index, left in enumerate(image.objects):
                for right in image.objects[left_index + 1:]:
                    if left.get("class_id") != right.get("class_id"):
                        continue
                    try:
                        overlap = BBox(*left["bbox"]).iou(BBox(*right["bbox"]))
                    except (KeyError, TypeError, ValueError):
                        continue
                    if overlap >= duplicate_iou_threshold:
                        issues.append(self._quality_issue(
                            "duplicate_overlap", "warning", image, dict(left),
                            f"同类目标高度重叠 IoU={overlap:.3f}",
                            "合并重复框或确认确实存在多个实例",
                            related_object_id=str(right.get("id", "")),
                        ))
        return issues

    def qa_summary(self, **kwargs: Any) -> dict[str, Any]:
        issues = self.quality_issues(**kwargs)
        by_severity = Counter(issue["severity"] for issue in issues)
        by_code = Counter(issue["code"] for issue in issues)
        blocking = [issue for issue in issues if issue["severity"] == "error"]
        return {
            "issue_count": len(issues),
            "blocking_count": len(blocking),
            "by_severity": dict(sorted(by_severity.items())),
            "by_code": dict(sorted(by_code.items())),
            "issues": issues,
        }

    def export_qa_report(self, target_dir: str, **kwargs: Any) -> dict[str, str]:
        target = Path(target_dir).expanduser().resolve()
        target.mkdir(parents=True, exist_ok=True)
        summary = self.qa_summary(**kwargs)
        json_path = target / "qa_report.json"
        csv_path = target / "qa_issues.csv"
        json_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        columns = ["code", "severity", "image_id", "file_name", "object_id", "related_object_id", "message", "suggested_action"]
        with csv_path.open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=columns)
            writer.writeheader()
            for issue in summary["issues"]:
                writer.writerow({column: issue.get(column, "") for column in columns})
        return {"json": str(json_path), "csv": str(csv_path)}

    def export(
        self,
        target: str,
        formats: set[str] | None = None,
        *,
        split_ratios: tuple[float, float, float] = (1, 0, 0),
        seed: int = 42,
        create_zip: bool = False,
    ):
        confirmed = [item for item in self.images if item.review_status == "confirmed"]
        if not confirmed:
            raise ValueError("没有已确认图片；请先在审核页完成人工确认")
        classes = tuple(DetectionClassDTO(**item) for item in self.classes if item.get("enabled", True))
        images = []
        for item in confirmed:
            objects = tuple(
                AnnotationObjectDTO(
                    id=obj["id"], class_ref_id=f"class-{obj['class_id']}",
                    class_id_snapshot=obj["class_id"], class_name_snapshot=obj["class_name"],
                    bbox_xyxy=tuple(obj["bbox"]), attributes=obj.get("attributes", {}),
                    source=obj.get("source", "human"), review_status=ReviewStatus.CONFIRMED,
                )
                for obj in item.objects
            )
            images.append(ExportImage(
                id=item.id, source_path=item.path, export_name=item.file_name,
                width=item.width, height=item.height, sha256=item.sha256,
                review_status="confirmed", objects=objects,
                attributes=item.image_attributes,
            ))
        request_payload = {
            "target_dir": str(Path(target).resolve()),
            "formats": formats or {"yolo", "voc", "jsonl"},
            "split_ratios": split_ratios,
            "seed": seed,
            "include_statuses": {ReviewStatus.CONFIRMED},
            "create_zip": create_zip,
            "conflict_policy": "overwrite",
        }
        return ExportCoordinator().export(ExportSnapshot(
            project_name=self.project_name,
            policy_version=f"v{self.policy_version}",
            classes=classes,
            images=tuple(images),
        ), request_payload)

    def publish_policy(self, prompt: str, classes: list[dict[str, Any]], reason: str = "发布新策略版本") -> int:
        self._validate_classes(classes)
        self.policy_prompt = prompt
        self.classes = json.loads(json.dumps(classes))
        self.policy_version += 1
        self._snapshot_policy("publish", reason)
        self.save()
        return self.policy_version

    def duplicate_policy(self, source_version: int | None = None) -> dict[str, Any]:
        snapshot = self._policy_snapshot(source_version or self.policy_version)
        copy = json.loads(json.dumps(snapshot))
        copy["version"] = self.policy_version + 1
        copy["reason"] = f"复制自 v{snapshot['version']}"
        return copy

    def rollback_policy(self, version: int, reason: str = "策略回滚") -> int:
        snapshot = self._policy_snapshot(version)
        self.classes = json.loads(json.dumps(snapshot["classes"]))
        self.policy_prompt = str(snapshot.get("prompt", ""))
        self.policy_version += 1
        self._snapshot_policy("rollback", f"{reason}: v{version}")
        self.save()
        return self.policy_version

    def export_policy_json(self, path: str) -> None:
        payload = {
            "version": self.policy_version,
            "prompt": self.policy_prompt,
            "classes": self.classes,
            "exported_at": _now(),
        }
        Path(path).write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def import_policy_json(self, path: str, reason: str = "JSON 导入策略") -> int:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
        classes = payload.get("classes")
        if not isinstance(classes, list):
            raise ValueError("策略 JSON 缺少 classes 列表")
        return self.publish_policy(str(payload.get("prompt", "")), classes, reason)

    def compare_policy_versions(self, left: int, right: int) -> dict[str, Any]:
        lhs = self._policy_snapshot(left)
        rhs = self._policy_snapshot(right)
        left_by_id = {item["class_id"]: item for item in lhs["classes"]}
        right_by_id = {item["class_id"]: item for item in rhs["classes"]}
        left_ids = set(left_by_id)
        right_ids = set(right_by_id)
        changed = []
        for class_id in sorted(left_ids & right_ids):
            if left_by_id[class_id] != right_by_id[class_id]:
                changed.append({"class_id": class_id, "before": left_by_id[class_id], "after": right_by_id[class_id]})
        return {
            "left": left,
            "right": right,
            "added": [right_by_id[class_id] for class_id in sorted(right_ids - left_ids)],
            "removed": [left_by_id[class_id] for class_id in sorted(left_ids - right_ids)],
            "changed": changed,
        }

    def tile_plan(self, image_ids: Iterable[str], tile_size: int = 1024, overlap: float = 0.15) -> dict[str, Any]:
        details: list[dict[str, Any]] = []
        total = 0
        for image_id in image_ids:
            image = self.find_image(image_id)
            tiles = ImageTiler.create_tiles((image.width, image.height), tile_size, overlap)
            total += len(tiles)
            details.append({
                "image_id": image.id,
                "file_name": image.file_name,
                "tile_count": len(tiles),
                "tiles": [asdict(tile) | {"valid_region": asdict(tile.valid_region)} for tile in tiles],
            })
        return {"tile_size": tile_size, "overlap": overlap, "request_count": total, "images": details}

    def map_tile_bbox(
        self,
        image_id: str,
        tile_slice_id: str,
        normalized_box_1000: tuple[float, float, float, float],
        *,
        tile_size: int = 1024,
        overlap: float = 0.15,
    ) -> tuple[float, float, float, float] | None:
        image = self.find_image(image_id)
        tile = next((item for item in ImageTiler.create_tiles((image.width, image.height), tile_size, overlap) if item.slice_id == tile_slice_id), None)
        if tile is None:
            raise ValueError("切片不存在；请检查 tile_size、overlap 和 slice_id")
        mapped = ImageTiler.map_model_box(tile, BBox(*normalized_box_1000))
        return None if mapped is None else (mapped.xmin, mapped.ymin, mapped.xmax, mapped.ymax)

    def remember_panel_size(self, panel: str, size: int) -> None:
        if size <= 0:
            raise ValueError("面板尺寸必须为正数")
        self.panel_sizes[panel] = size
        if self.is_open:
            self.save()

    def _record(self, image: WorkflowImage, action: str, before: Any, after: Any, reason: str = "") -> None:
        self.review_history.append({
            "id": uuid4().hex,
            "image_id": image.id,
            "action": action,
            "before": before,
            "after": json.loads(json.dumps(after)) if after is not None else None,
            "reason": reason,
            "created_at": _now(),
        })

    @staticmethod
    def _quality_issue(
        code: str,
        severity: str,
        image: WorkflowImage,
        obj: dict[str, Any] | None,
        message: str,
        suggested_action: str,
        *,
        related_object_id: str = "",
    ) -> dict[str, Any]:
        return {
            "code": code,
            "severity": severity,
            "image_id": image.id,
            "file_name": image.file_name,
            "object_id": str((obj or {}).get("id", "")),
            "related_object_id": related_object_id,
            "message": message,
            "suggested_action": suggested_action,
        }

    def _snapshot_policy(self, action: str, reason: str) -> None:
        self.policy_history.append({
            "version": self.policy_version,
            "action": action,
            "reason": reason,
            "prompt": self.policy_prompt,
            "classes": json.loads(json.dumps(self.classes)),
            "created_at": _now(),
        })

    def _policy_snapshot(self, version: int) -> dict[str, Any]:
        for snapshot in reversed(self.policy_history):
            if int(snapshot["version"]) == int(version):
                return snapshot
        if version == self.policy_version:
            return {"version": self.policy_version, "prompt": self.policy_prompt, "classes": self.classes}
        raise KeyError(f"策略版本 v{version} 不存在")

    @staticmethod
    def _validate_classes(classes: list[dict[str, Any]]) -> None:
        if not classes:
            raise ValueError("策略至少需要一个类别")
        ids = [int(item["class_id"]) for item in classes]
        names = [str(item["name"]).strip() for item in classes]
        if len(ids) != len(set(ids)):
            raise ValueError("类别 ID 重复")
        if len(names) != len(set(names)):
            raise ValueError("类别英文名重复")
        if any(not name for name in names):
            raise ValueError("类别英文名不能为空")


def _with_workflow_image_defaults(item: dict[str, Any]) -> dict[str, Any]:
    defaults = {"risk_flags": [], "model_response": {}, "image_attributes": {}, "objects": []}
    return defaults | item
