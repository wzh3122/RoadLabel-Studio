"""Production adapter for the model-center presenter."""

from __future__ import annotations

import base64
import io
import json
import time
from dataclasses import asdict, replace
from datetime import datetime
from pathlib import Path
from uuid import uuid4

import keyring
from PIL import Image, ImageDraw

from roadlabel.agents.annotation_executor import AnnotationExecutor
from roadlabel.agents.contracts import AnnotationRequest, PolicyClass, PolicyCompileRequest, PolicyDefinition
from roadlabel.agents.policy_agent import PolicyAgent
from roadlabel.model_api.capability_tester import CapabilityTester
from roadlabel.model_api.models import PreparedImage, RuntimeModelConfig, TextModelRequest, VisionModelRequest
from roadlabel.model_api.unified_client import UnifiedModelClient

from .models import DiagnosticKind, DiagnosticResult, DiagnosticStatus, HeaderEntry, ModelConfigDraft


class DesktopModelCenterService:
    """Persist non-secret settings to JSON and secrets to Windows Credential Manager."""

    SERVICE = "RoadLabelStudio"
    KEY_USER = "active-model-api-key"

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = data_dir
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.profile_path = self.data_dir / "model-profile.json"
        self._cancelled = False

    def _secret(self) -> str:
        return keyring.get_password(self.SERVICE, self.KEY_USER) or ""

    def _runtime(self, profile: ModelConfigDraft) -> RuntimeModelConfig:
        secret = profile.api_key or self._secret()
        if not secret:
            raise ValueError("API Key 缺失；请先输入并保存密钥")
        return RuntimeModelConfig(
            base_url=profile.api_base_url,
            api_key=secret,
            model_name=profile.model_name,
            timeout_seconds=profile.timeout_seconds,
            max_retries=profile.max_retries,
            max_output_tokens=profile.max_output_tokens,
            custom_headers={item.name: item.value for item in profile.headers if item.value and not item.sensitive},
        )

    async def load_profile(self) -> ModelConfigDraft | None:
        if not self.profile_path.is_file():
            return None
        payload = json.loads(self.profile_path.read_text(encoding="utf-8"))
        payload["headers"] = tuple(HeaderEntry(**item) for item in payload.get("headers", []))
        payload["api_key"] = ""
        payload["key_saved"] = bool(self._secret())
        return ModelConfigDraft(**payload)

    async def save_profile(self, profile: ModelConfigDraft) -> ModelConfigDraft:
        if profile.api_key:
            keyring.set_password(self.SERVICE, self.KEY_USER, profile.api_key)
        elif not profile.key_saved and not self._secret():
            raise ValueError("API Key 缺失；请输入密钥后保存")
        safe_headers = tuple(
            replace(item, value="", value_saved=True) if item.sensitive else item
            for item in profile.headers
        )
        safe = replace(profile, api_key="", key_saved=True, headers=safe_headers)
        payload = asdict(safe)
        payload.pop("api_key", None)
        temporary = self.profile_path.with_suffix(".tmp")
        temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(self.profile_path)
        return safe

    async def clear_saved_key(self) -> None:
        try:
            keyring.delete_password(self.SERVICE, self.KEY_USER)
        except keyring.errors.PasswordDeleteError:
            pass

    async def list_models(self, profile: ModelConfigDraft) -> list[str]:
        return await UnifiedModelClient().list_models(self._runtime(profile))

    async def run_diagnostic(self, kind: DiagnosticKind, profile: ModelConfigDraft) -> DiagnosticResult:
        self._cancelled = False
        started = datetime.now().astimezone().isoformat(timespec="seconds")
        begin = time.perf_counter()
        config = self._runtime(profile)
        tester = CapabilityTester(UnifiedModelClient())
        request_id = uuid4().hex
        if kind is DiagnosticKind.CONNECTION:
            result = await tester.test_connection(TextModelRequest(
                config=config, request_id=request_id,
                system_prompt="Reply briefly.", user_prompt="Return the word ok.",
            ))
        elif kind is DiagnosticKind.STRUCTURED_OUTPUT:
            schema = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"], "additionalProperties": False}
            result = await tester.test_structured_output(TextModelRequest(
                config=config, request_id=request_id,
                system_prompt="Return JSON only.", user_prompt='Return {"ok":true}.', response_schema=schema,
            ))
        elif kind is DiagnosticKind.VISION:
            image = self._fixture(False)
            schema = {"type": "object", "properties": {"color": {"type": "string"}, "shape": {"type": "string"}}, "required": ["color", "shape"], "additionalProperties": False}
            result = await tester.test_vision(VisionModelRequest(
                config=config, request_id=request_id, system_prompt="Inspect the image and return JSON only.",
                user_prompt="Identify the central shape. Use color=red and shape=square.", response_schema=schema, images=[image],
            ), expected_color="red", expected_shape="square")
        else:
            image = self._fixture(True)
            schema = {"type": "object", "properties": {"bbox": {"type": "array", "items": {"type": "number"}, "minItems": 4, "maxItems": 4}}, "required": ["bbox"], "additionalProperties": False}
            result = await tester.test_coordinates(VisionModelRequest(
                config=config, request_id=request_id, system_prompt="Return the exact rectangle coordinates as JSON.",
                user_prompt="Return bbox [x1,y1,x2,y2] normalized to 0..1000 for the red rectangle.", response_schema=schema, images=[image],
            ), [250, 250, 750, 750])
        status = {
            "pass": DiagnosticStatus.PASSED,
            "warning": DiagnosticStatus.WARNING,
            "failed": DiagnosticStatus.FAILED,
        }[result.status]
        details = dict(result.metrics)
        if result.error: details["error"] = result.error
        if result.raw_response_redacted: details["raw_response_redacted"] = result.raw_response_redacted
        suggestion = "" if status is DiagnosticStatus.PASSED else "检查接口兼容性、提示词响应和模型视觉能力后重试"
        return DiagnosticResult(kind, status, result.summary, started, int((time.perf_counter() - begin) * 1000), details, suggestion)

    async def cancel_diagnostics(self) -> None:
        self._cancelled = True

    async def confirm_coordinate_risk_override(self) -> None:
        marker = self.data_dir / "coordinate-risk-override.json"
        marker.write_text(json.dumps({"acknowledged": True, "at": datetime.now().astimezone().isoformat()}), encoding="utf-8")

    async def save_diagnostic_report(self, report: str) -> str:
        target = self.data_dir / "logs" / f"model-diagnostics-{datetime.now():%Y%m%d-%H%M%S}.json"
        target.parent.mkdir(exist_ok=True)
        target.write_text(report, encoding="utf-8")
        return str(target)

    async def annotate_image(self, state, workflow_image) -> list[dict]:
        """Run the configured model and return pixel-space validated objects."""

        profile = await self.load_profile()
        if profile is None:
            raise ValueError("模型尚未配置；请先在模型页保存配置并完成诊断")
        policy_classes = []
        for item in state.classes:
            attributes = {
                attr["name"]: list(attr.get("options", []))
                for attr in item.get("attributes", [])
                if isinstance(attr, dict) and attr.get("name") and attr.get("options")
            }
            policy_classes.append(PolicyClass(
                class_id=item["class_id"], name=item["name"], display_name=item["display_name"],
                enabled=item.get("enabled", True), attributes=attributes,
            ))
        policy = PolicyDefinition(version=f"v{state.policy_version}", classes=policy_classes)
        prepared = self._prepared_file(Path(workflow_image.path), profile.image_long_edge, profile.jpeg_quality)
        candidate = await AnnotationExecutor(UnifiedModelClient()).execute(AnnotationRequest(
            config=self._runtime(profile), request_id=uuid4().hex, policy=policy, image=prepared,
        ))
        output = []
        for obj in candidate.objects:
            x1, y1, x2, y2 = obj.bbox
            output.append({
                "class_id": obj.class_id,
                "bbox": (
                    x1 * workflow_image.width / 1000,
                    y1 * workflow_image.height / 1000,
                    x2 * workflow_image.width / 1000,
                    y2 * workflow_image.height / 1000,
                ),
                "attributes": obj.attributes,
                "confidence": obj.confidence,
                "reason": obj.reason,
                "uncertainties": candidate.uncertainties,
                "image_attributes": candidate.image_attributes,
            })
        return output

    async def compile_policy(self, state, latest_message: str) -> tuple[list[dict], list[str]]:
        profile = await self.load_profile()
        if profile is None:
            raise ValueError("模型尚未配置；请先在模型页保存配置")
        current = {
            "version": f"v{state.policy_version}",
            "classes": [
                {
                    "class_id": item["class_id"], "name": item["name"],
                    "display_name": item["display_name"], "enabled": item.get("enabled", True),
                    "attributes": {
                        attr["name"]: list(attr.get("options", []))
                        for attr in item.get("attributes", []) if isinstance(attr, dict) and attr.get("name")
                    },
                }
                for item in state.classes
            ],
            "image_attributes": {},
        }
        proposal = await PolicyAgent(UnifiedModelClient()).compile(PolicyCompileRequest(
            config=self._runtime(profile), request_id=uuid4().hex, conversation=[],
            current_policy=current, road_template=current, latest_message=latest_message,
        ))
        classes = [
            {
                "class_id": item.class_id, "name": item.name, "display_name": item.display_name,
                "enabled": item.enabled,
                "attributes": [
                    {"name": name, "display_name": name, "type": "enum", "options": values, "required": False, "allow_unknown": True}
                    for name, values in item.attributes.items()
                ],
            }
            for item in proposal.proposed_policy.classes
        ]
        return classes, [*proposal.warnings, *proposal.clarifications]

    @staticmethod
    def _fixture(rectangle: bool) -> PreparedImage:
        image = Image.new("RGB", (256, 256), "white")
        draw = ImageDraw.Draw(image)
        draw.rectangle((64, 64, 192, 192), fill="red")
        buffer = io.BytesIO(); image.save(buffer, "PNG")
        data = base64.b64encode(buffer.getvalue()).decode("ascii")
        return PreparedImage(media_type="image/png", data_url=f"data:image/png;base64,{data}", image_id="bbox" if rectangle else "vision")

    @staticmethod
    def _prepared_file(path: Path, max_side: int, quality: int) -> PreparedImage:
        with Image.open(path) as source:
            image = source.convert("RGB")
            image.thumbnail((max_side, max_side))
            buffer = io.BytesIO(); image.save(buffer, "JPEG", quality=quality, optimize=True)
        data = base64.b64encode(buffer.getvalue()).decode("ascii")
        return PreparedImage(
            media_type="image/jpeg", data_url=f"data:image/jpeg;base64,{data}",
            image_id=path.name, transform_metadata={"original_path": path.name, "max_side": max_side},
        )
