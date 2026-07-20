from __future__ import annotations

import json

from ..contracts import PolicyDefinition

SYSTEM_PROMPT = """你是道路图像标注器。只返回一个 JSON 对象，不附加 Markdown。仅识别策略启用类别，禁止自创类别。坐标固定为左上原点的 [xmin,ymin,xmax,ymax]，范围 0 到 1000，格式名 xyxy_normalized_1000，禁止像素坐标。看不清时少猜并写入 uncertainties；框紧密覆盖完整可见目标；没有目标返回空 objects。"""


def build_annotation_prompt(policy: PolicyDefinition) -> str:
    enabled = [item.model_dump() for item in policy.classes if item.enabled]
    return "策略版本与允许类别：" + json.dumps({"version": policy.version, "classes": enabled, "image_attributes": policy.image_attributes}, ensure_ascii=False, sort_keys=True)
