from pathlib import Path

from roadlabel.dto import ExportRequestDTO
from roadlabel.domain.dto import ExportRequestDTO as DomainExportRequestDTO
from roadlabel.validators.export_request_validator import ExportRequestValidator


def test_adapts_root_shared_contract_aliases(tmp_path: Path) -> None:
    dto = ExportRequestDTO(
        project_id="p1",
        target_path=str(tmp_path / "out"),
        formats=("yolo", "image_jsonl", "object_jsonl"),
        random_seed=19,
    )
    request = ExportRequestValidator().normalize(dto)
    assert request.target_dir == tmp_path / "out"
    assert request.formats == {"yolo", "jsonl"}
    assert request.seed == 19


def test_adapts_domain_tuple_ratios(tmp_path: Path) -> None:
    dto = DomainExportRequestDTO(target_dir=str(tmp_path / "out"), split_ratios=(0.5, 0.5, 0.0))
    request = ExportRequestValidator().normalize(dto)
    assert request.split_ratios == {"train": 0.5, "val": 0.5, "test": 0.0}
