"""Deterministic, group-aware dataset splitting."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from hashlib import sha256
from typing import Mapping, Sequence

from .snapshot import ExportImage


class SplitError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class SplitAssignment:
    split: str
    reason: str


class DatasetSplitter:
    """Assign images deterministically while keeping groups intact."""

    ORDER = ("train", "val", "test")

    def split(
        self,
        images: Sequence[ExportImage],
        ratios: Mapping[str, float],
        seed: int,
        group_key: str = "none",
        stratify_by: str = "class",
    ) -> dict[str, SplitAssignment]:
        normalized = {name: float(ratios.get(name, 0.0)) for name in self.ORDER}
        if any(value < 0 for value in normalized.values()) or abs(sum(normalized.values()) - 1.0) > 1e-9:
            raise SplitError("split ratios must be non-negative and sum to 1")
        if normalized["train"] <= 0:
            raise SplitError("training split must be non-empty")
        active = [name for name in self.ORDER if normalized[name] > 0]
        groups: dict[str, list[SnapshotImage]] = defaultdict(list)
        for image in images:
            group = self._group_value(image, group_key)
            groups[group].append(image)
        if len(groups) < len(active):
            raise SplitError("too few independent groups to populate every requested split")

        ordered_groups = sorted(
            groups.items(),
            key=lambda item: sha256(f"{seed}:{item[0]}".encode("utf-8")).hexdigest(),
        )
        targets = {name: len(images) * normalized[name] for name in active}
        desired_classes = self._desired_class_counts(images, normalized) if stratify_by == "class" else {}
        assigned_count = Counter()
        assigned_classes: dict[str, Counter[int]] = {name: Counter() for name in active}
        group_split: dict[str, str] = {}

        # Seed every requested split to make non-empty guarantees explicit.
        for index, (group, members) in enumerate(ordered_groups):
            if index < len(active):
                chosen = active[index]
            else:
                chosen = min(
                    active,
                    key=lambda name: self._cost(
                        name,
                        members,
                        assigned_count,
                        assigned_classes,
                        targets,
                        desired_classes,
                    ),
                )
            group_split[group] = chosen
            assigned_count[chosen] += len(members)
            assigned_classes[chosen].update(self._class_counts(members))

        result: dict[str, SplitAssignment] = {}
        for group, members in groups.items():
            chosen = group_split[group]
            reason = f"deterministic seed={seed}; group={group}; group_key={group_key}"
            for image in members:
                result[image.id] = SplitAssignment(chosen, reason)
        return result

    def _group_value(self, image: ExportImage, group_key: str) -> str:
        if group_key == "none":
            return f"image:{image.id}"
        if group_key == "source_folder":
            return f"source:{image.source_folder or image.id}"
        if group_key == "custom_group":
            return f"custom:{image.custom_group or image.id}"
        raise SplitError(f"unsupported group key: {group_key}")

    def _class_counts(self, images: Sequence[ExportImage]) -> Counter[int]:
        counts: Counter[int] = Counter()
        for image in images:
            counts.update({obj.class_id_snapshot for obj in image.objects})
        return counts

    def _desired_class_counts(
        self, images: Sequence[ExportImage], ratios: Mapping[str, float]
    ) -> dict[str, dict[int, float]]:
        total = self._class_counts(images)
        return {name: {class_id: count * ratio for class_id, count in total.items()} for name, ratio in ratios.items()}

    def _cost(
        self,
        split: str,
        members: Sequence[ExportImage],
        assigned_count: Counter[str],
        assigned_classes: Mapping[str, Counter[int]],
        targets: Mapping[str, float],
        desired_classes: Mapping[str, Mapping[int, float]],
    ) -> tuple[float, int]:
        size_cost = abs((assigned_count[split] + len(members)) - targets[split])
        class_cost = 0.0
        incoming = self._class_counts(members)
        for class_id, desired in desired_classes.get(split, {}).items():
            class_cost += abs(assigned_classes[split][class_id] + incoming[class_id] - desired)
        return (size_cost + class_cost * 0.25, self.ORDER.index(split))
