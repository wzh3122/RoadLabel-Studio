from pathlib import Path

from PIL import Image

from roadlabel.domain.dto import (
    AnnotationObjectDTO, DetectionClassDTO, ExportRequestDTO, ImageAnnotationDTO,
    ModelProfileDTO, ReviewStatus,
)
from roadlabel.exporters import ExportCoordinator, ExportImage, ExportSnapshot
from roadlabel.infrastructure.database import SqliteRepository, create_session_factory
from roadlabel.infrastructure.secrets import MemorySecretStore


def test_configuration_annotation_review_export_loop(tmp_path: Path):
    repo = SqliteRepository(create_session_factory(tmp_path / "project.db"))
    vault = MemorySecretStore()
    vault.set("model-profile:e2e", "synthetic-e2e-secret")
    profile = repo.save_model_profile(ModelProfileDTO(
        base_url="https://mock.invalid/v1", model_name="mock-vision", credential_ref="model-profile:e2e"
    ))
    assert profile.credential_ref and "synthetic-e2e-secret" not in repo.database_text()

    source = tmp_path / "sample.png"
    Image.new("RGB", (64, 64), "white").save(source)
    obj = AnnotationObjectDTO(
        class_ref_id="class-0", class_id_snapshot=0, class_name_snapshot="crack",
        bbox_xyxy=(4, 5, 40, 50), review_status=ReviewStatus.CONFIRMED,
    )
    candidate = ImageAnnotationDTO(
        image_id="image-1", width=64, height=64, policy_version_id="policy-1", objects=[obj]
    )
    confirmed = candidate.model_copy(
        update={"source": "human", "review_status": ReviewStatus.CONFIRMED, "version": 2}, deep=True
    )

    snapshot = ExportSnapshot(
        project_name="road", policy_version="policy-1",
        classes=(DetectionClassDTO(class_id=0, name="crack", display_name="裂缝"),),
        images=(ExportImage(
            id="image-1", source_path=str(source), export_name="sample.png", width=64, height=64,
            sha256="hash", review_status="confirmed", objects=tuple(confirmed.objects),
        ),),
    )
    target = tmp_path / "exported"
    report = ExportCoordinator().export(snapshot, ExportRequestDTO(target_dir=str(target), split_ratios=(1, 0, 0)))
    assert report.object_count == 1
    assert (target / "labels/train/sample.txt").is_file()
