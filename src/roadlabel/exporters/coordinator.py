"""Atomic YOLO/VOC/JSONL export with full read-back validation."""

from __future__ import annotations

import hashlib
import json
import math
import os
import random
import shutil
import tempfile
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence
import uuid

from roadlabel.domain.dto import ExportReportDTO, ExportRequestDTO
from roadlabel.exporters.snapshot import ExportImage, ExportSnapshot
from roadlabel.image_processing.bbox import BBox
from roadlabel.validators.export_request_validator import ExportRequestValidator, ValidatedExportRequest
from roadlabel.validators.snapshot_validator import SnapshotValidator, ValidationIssue, has_errors, validate_snapshot
from roadlabel.validators.voc_dataset_validator import VocDatasetValidator
from roadlabel.validators.yolo_dataset_validator import YoloDatasetValidator

from .archive import ZipPackager
from .class_mapper import ClassMappingError, ExportClassMapper
from .metadata_exporter import MetadataExporter, _sanitize
from .preview_exporter import ExportCancelled, PreviewExporter
from .report_writer import ExportReportWriter
from .snapshot import ExportSnapshotReader
from .splitter import DatasetSplitter, SplitAssignment, SplitError
from .voc_exporter import VocExporter
from .yolo_exporter import YoloExporter


class ExportValidationError(ValueError):
    """Blocking validation result with structured diagnostic issues."""

    def __init__(self, issues: Sequence[ValidationIssue]) -> None:
        super().__init__("export blocked by validation errors")
        self.issues = tuple(issues)


class ExportCoordinator:
    """Coordinate deterministic, read-only export from a frozen snapshot."""

    def export(
        self,
        snapshot: ExportSnapshot,
        request: ExportRequestDTO | Mapping[str, Any] | Any,
        *,
        is_cancelled: Callable[[], bool] | None = None,
        app_version: str = "unknown",
    ) -> ExportReportDTO:
        cancelled = is_cancelled or (lambda: False)
        normalized = ExportRequestValidator().normalize(request)
        estimated_bytes = sum(Path(image.source_path).stat().st_size for image in snapshot.images if Path(image.source_path).is_file())
        issues = ExportRequestValidator().validate(normalized, estimated_bytes)
        issues.extend(SnapshotValidator().validate(snapshot, normalized.include_statuses))
        if has_errors(issues):
            self._raise_validation(normalized.target_dir, issues)

        images = [image for image in snapshot.images if str(getattr(image.review_status, "value", image.review_status)) in normalized.include_statuses]
        if normalized.empty_image_policy == "exclude":
            images = [image for image in images if image.objects]
        mapper = ExportClassMapper(normalized.class_mode, normalized.expanded_attribute_name, normalized.unknown_attribute_policy)
        selected_snapshot = snapshot.model_copy(update={"images": tuple(images)}, deep=True)
        try:
            mapper.build(selected_snapshot)
        except ClassMappingError as exc:
            self._raise_validation(normalized.target_dir, [ValidationIssue("CLASS_MAPPING_FAILED", "error", str(exc), suggested_action="Fix class definitions or expanded attributes.")], exc)
        if "yolo" in normalized.formats and not mapper.classes:
            self._raise_validation(normalized.target_dir, [ValidationIssue("YOLO_NO_EXPORT_CLASSES", "error", "YOLO export has no referenced classes", suggested_action="Include an annotated class.")])

        split_input = [image for image in images if image.objects] if normalized.empty_image_policy == "separate" else images
        try:
            splits = DatasetSplitter().split(split_input, normalized.split_ratios, normalized.seed, normalized.group_key, normalized.stratify_by)
        except SplitError as exc:
            self._raise_validation(normalized.target_dir, [ValidationIssue("DATASET_SPLIT_FAILED", "error", str(exc), suggested_action="Change ratios or add independent groups.")], exc)
        if normalized.empty_image_policy == "separate":
            splits.update({image.id: SplitAssignment("empty", "empty_image_policy=separate") for image in images if not image.objects})
        names = self._unique_names(images)
        warnings = self._warnings(images, splits, mapper)
        target = normalized.target_dir.resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        temp = target.parent / f".roadlabel-export-{uuid.uuid4().hex}.tmp"
        backup: Path | None = None
        try:
            temp.mkdir()
            if cancelled():
                raise ExportCancelled("export cancelled before writing")
            if "yolo" in normalized.formats:
                YoloExporter().export(temp, images, splits, names, mapper, normalized.copy_mode)
            if "voc" in normalized.formats:
                VocExporter().export(temp, images, splits, names, mapper, normalized.copy_mode)
            MetadataExporter().export(temp, snapshot, images, splits, names, mapper)
            if "preview" in normalized.formats:
                warnings.extend(PreviewExporter().export(temp, images, splits, names, mapper, cancelled))
            if cancelled():
                raise ExportCancelled("export cancelled before read-back validation")
            readback: list[ValidationIssue] = []
            validation: dict[str, str] = {}
            if "yolo" in normalized.formats:
                found = YoloDatasetValidator().validate(temp, len(mapper.classes))
                readback.extend(found)
                validation["yolo"] = "passed" if not found else "failed"
            if "voc" in normalized.formats:
                found = VocDatasetValidator().validate(temp)
                readback.extend(found)
                validation["voc"] = "passed" if not found else "failed"
            if has_errors(readback):
                raise ExportValidationError(readback)
            digest = ExportSnapshotReader().snapshot_hash(snapshot)
            ExportReportWriter().write(
                temp, snapshot, digest, images, splits, mapper, tuple(normalized.formats), normalized.seed,
                normalized.split_ratios, [*issues, *readback], warnings, validation, app_version,
            )
            if target.exists():
                backup = target.with_name(f"{target.name}.backup-{uuid.uuid4().hex}")
                os.replace(target, backup)
            try:
                os.replace(temp, target)
            except BaseException:
                if backup is not None and not target.exists():
                    os.replace(backup, target)
                raise
            if normalized.create_zip:
                ZipPackager().package(target)
            return ExportReportDTO(
                target_dir=str(target), image_count=len(images), object_count=sum(len(image.objects) for image in images),
                warnings=warnings, snapshot_hash=digest,
            )
        except BaseException as exc:
            self._write_failure_report(target, exc)
            raise
        finally:
            if temp.exists():
                shutil.rmtree(temp, ignore_errors=True)

    def _raise_validation(self, target: Path, issues: Sequence[ValidationIssue], cause: BaseException | None = None) -> None:
        error = ExportValidationError(issues)
        self._write_failure_report(Path(target).resolve(), error)
        if cause is None:
            raise error
        raise error from cause

    @staticmethod
    def _write_failure_report(target: Path, exc: BaseException) -> None:
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            payload: dict[str, Any] = {
                "status": "cancelled" if isinstance(exc, ExportCancelled) else "failed",
                "error_type": type(exc).__name__,
                "message": _sanitize(str(exc)),
            }
            if isinstance(exc, ExportValidationError):
                payload["issues"] = _sanitize([issue.as_dict() for issue in exc.issues])
            (target.parent / f".{target.name}.export-failed.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        except OSError:
            pass

    @staticmethod
    def _unique_names(images: Sequence[ExportImage]) -> dict[str, str]:
        grouped: dict[str, list[ExportImage]] = defaultdict(list)
        for image in images:
            grouped[Path(image.export_name).stem.casefold()].append(image)
        names: dict[str, str] = {}
        used: set[str] = set()
        for members in grouped.values():
            for image in sorted(members, key=lambda item: item.id):
                candidate = Path(image.export_name)
                name = candidate.name
                if len(members) > 1 or name.casefold() in used:
                    name = f"{candidate.stem}__{hashlib.sha256(image.id.encode()).hexdigest()[:8]}{candidate.suffix.lower()}"
                names[image.id] = name
                used.add(name.casefold())
        return names

    @staticmethod
    def _warnings(images: Sequence[ExportImage], splits: Mapping[str, SplitAssignment], mapper: ExportClassMapper) -> list[str]:
        warnings: list[str] = []
        counts = Counter(mapper.resolve(obj).export_class_id for image in images for obj in image.objects)
        warnings.extend(f"export class {class_id} has only {count} object(s)" for class_id, count in sorted(counts.items()) if count < 3)
        present: dict[str, set[int]] = defaultdict(set)
        for image in images:
            present[splits[image.id].split].update(mapper.resolve(obj).export_class_id for obj in image.objects)
        for split, class_ids in sorted(present.items()):
            missing = set(counts) - class_ids
            if missing and split != "empty":
                warnings.append(f"split {split} is missing export classes {sorted(missing)}")
        if images and sum(not image.objects for image in images) / len(images) > 0.5:
            warnings.append("more than half of included images have no objects")
        base_count = len({obj.class_id_snapshot for image in images for obj in image.objects})
        if base_count and len(mapper.classes) > base_count * 2:
            warnings.append("attribute expansion increased the class count by more than 2x")
        return warnings

    @staticmethod
    def _class_mapping(snapshot: ExportSnapshot) -> dict[int, tuple[int, str]]:
        used = {obj.class_id_snapshot for image in snapshot.images for obj in image.objects}
        classes = sorted((item for item in snapshot.classes if item.enabled and item.class_id in used), key=lambda x: x.class_id)
        return {item.class_id: (index, item.name) for index, item in enumerate(classes)}

    @staticmethod
    def _split(images: tuple[ExportImage, ...], ratios: tuple[float, float, float], seed: int) -> dict[str, str]:
        ordered = sorted(images, key=lambda image: image.id)
        random.Random(seed).shuffle(ordered)
        n = len(ordered)
        train_end = math.floor(n * ratios[0])
        if n and train_end == 0:
            raise ValueError("EXPORT_EMPTY_TRAIN")
        val_end = train_end + math.floor(n * ratios[1])
        result = {}
        for index, image in enumerate(ordered):
            result[image.id] = "train" if index < train_end else "val" if index < val_end else "test"
        return result

    @staticmethod
    def _write_metadata(root: Path, snapshot: ExportSnapshot, mapping, splits) -> None:
        metadata = root / "metadata"
        metadata.mkdir()
        safe_mapping = {str(k): {"export_class_id": v[0], "name": v[1]} for k, v in mapping.items()}
        (metadata / "class_mapping.json").write_text(json.dumps(safe_mapping, ensure_ascii=False, indent=2), encoding="utf-8")
        (metadata / "splits.json").write_text(json.dumps(splits, sort_keys=True, indent=2), encoding="utf-8")
        (metadata / "policy.json").write_text(json.dumps({
            "project_name": snapshot.project_name,
            "policy_version": snapshot.policy_version,
            "classes": [item.model_dump(mode="json") for item in snapshot.classes],
        }, ensure_ascii=False, indent=2), encoding="utf-8")

    @staticmethod
    def _copy_image(root: Path, image: ExportImage, split: str) -> Path:
        target = root / "images" / split / image.export_name
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.exists():
            shutil.copy2(image.source_path, target)
        return target

    def _write_yolo(self, root: Path, image: ExportImage, split: str, mapping) -> None:
        self._copy_image(root, image, split)
        label = root / "labels" / split / (Path(image.export_name).stem + ".txt")
        label.parent.mkdir(parents=True, exist_ok=True)
        lines = []
        for obj in image.objects:
            export_id = mapping[obj.class_id_snapshot][0]
            values = BBox(*obj.bbox_xyxy).to_yolo(image.width, image.height)
            lines.append(f"{export_id} " + " ".join(f"{v:.6f}" for v in values))
        label.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")

    def _write_voc(self, root: Path, image: ExportImage, split: str, mapping) -> None:
        self._copy_image(root, image, split)
        annotation = root / "annotations" / split / (Path(image.export_name).stem + ".xml")
        annotation.parent.mkdir(parents=True, exist_ok=True)
        doc = ET.Element("annotation")
        ET.SubElement(doc, "filename").text = image.export_name
        size = ET.SubElement(doc, "size")
        ET.SubElement(size, "width").text = str(image.width)
        ET.SubElement(size, "height").text = str(image.height)
        ET.SubElement(size, "depth").text = "3"
        for obj in image.objects:
            node = ET.SubElement(doc, "object")
            ET.SubElement(node, "name").text = mapping[obj.class_id_snapshot][1]
            ET.SubElement(node, "pose").text = "Unspecified"
            ET.SubElement(node, "truncated").text = "0"
            ET.SubElement(node, "difficult").text = "0"
            box = BBox(*obj.bbox_xyxy).clip(image.width, image.height)
            bounds = ET.SubElement(node, "bndbox")
            for name, value in (("xmin", math.floor(box.xmin)), ("ymin", math.floor(box.ymin)),
                                ("xmax", math.ceil(box.xmax)), ("ymax", math.ceil(box.ymax))):
                ET.SubElement(bounds, name).text = str(value)
        ET.ElementTree(doc).write(annotation, encoding="utf-8", xml_declaration=True)

    def _append_jsonl(self, root: Path, image: ExportImage, split: str, mapping) -> None:
        metadata = root / "metadata"
        with (metadata / "image_attributes.jsonl").open("a", encoding="utf-8") as stream:
            stream.write(json.dumps({
                "image": f"images/{split}/{image.export_name}", "width": image.width, "height": image.height,
                "split": split, "attributes": image.attributes, "review_status": image.review_status,
            }, ensure_ascii=False) + "\n")
        with (metadata / "object_attributes.jsonl").open("a", encoding="utf-8") as stream:
            for obj in image.objects:
                stream.write(json.dumps({
                    "image": f"images/{split}/{image.export_name}", "object_id": obj.id,
                    "export_class_id": mapping[obj.class_id_snapshot][0], "base_class": obj.class_name_snapshot,
                    "bbox_xyxy": obj.bbox_xyxy, "bbox_xywh_normalized": BBox(*obj.bbox_xyxy).to_yolo(image.width, image.height),
                    "attributes": obj.attributes, "source": obj.source, "risk_level": obj.risk_level,
                    "review_status": obj.review_status,
                }, ensure_ascii=False, default=str) + "\n")

    @staticmethod
    def _validate_output(root: Path, snapshot: ExportSnapshot, splits, formats: set[str], class_count: int) -> None:
        for image in snapshot.images:
            split = splits[image.id]
            if "yolo" in formats:
                path = root / "labels" / split / (Path(image.export_name).stem + ".txt")
                for line in path.read_text(encoding="utf-8").splitlines():
                    parts = line.split()
                    if len(parts) != 5 or not 0 <= int(parts[0]) < class_count:
                        raise ValueError("EXPORT_YOLO_READBACK_FAILED")
                    values = [float(value) for value in parts[1:]]
                    if not all(0 <= value <= 1 for value in values) or values[2] <= 0 or values[3] <= 0:
                        raise ValueError("EXPORT_YOLO_READBACK_FAILED")
            if "voc" in formats:
                ET.parse(root / "annotations" / split / (Path(image.export_name).stem + ".xml"))
