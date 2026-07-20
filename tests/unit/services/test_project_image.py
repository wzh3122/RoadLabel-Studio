from __future__ import annotations

from pathlib import Path

from roadlabel.dto import ImageAssetDTO, ProjectDTO
from roadlabel.services.events import EventBus
from roadlabel.services.image_service import ImageService, ImportImagesCommand
from roadlabel.services.project_service import CreateProjectCommand, ProjectService


class ImmediateScheduler:
    def submit(self, callback):
        callback()


class ProjectStore:
    def __init__(self) -> None:
        self.items: dict[str, ProjectDTO] = {}

    def add(self, project: ProjectDTO) -> ProjectDTO:
        self.items[project.id] = project
        return project

    update = add

    def get_by_root(self, root_path: str):
        return next((item for item in self.items.values() if item.root_path == root_path), None)

    def list_recent(self):
        return list(self.items.values())


def test_create_project_is_atomic_and_builds_expected_layout(tmp_path: Path) -> None:
    store = ProjectStore()
    initialized: list[str] = []

    def initialize_database(path: Path) -> None:
        path.write_bytes(b"sqlite-placeholder")

    service = ProjectService(store, EventBus(), initialize_database=initialize_database, initialize_template=initialized.append)
    result = service.create_project(CreateProjectCommand("demo", str(tmp_path)))

    assert result.ok
    root = tmp_path / "demo"
    assert (root / "project.db").is_file()
    assert (root / "project.json").is_file()
    assert all((root / name).is_dir() for name in ProjectService.DIRECTORY_NAMES)
    assert initialized == [result.value.id]
    assert not list(tmp_path.glob("*.creating"))


def test_create_project_cleans_temporary_tree_on_failure(tmp_path: Path) -> None:
    def fail(_: Path) -> None:
        raise RuntimeError("credential-looking-secret")

    service = ProjectService(ProjectStore(), EventBus(), initialize_database=fail, initialize_template=lambda _: None)
    result = service.create_project(CreateProjectCommand("demo", str(tmp_path)))
    assert not result.ok
    assert result.error.code == "PROJECT_INTERNAL"
    assert "credential-looking-secret" not in result.error.model_dump_json()
    assert list(tmp_path.iterdir()) == []


class ImageStore:
    def __init__(self) -> None:
        self.images: list[ImageAssetDTO] = []

    def add_many(self, images):
        self.images.extend(images)

    def find_by_hash(self, project_id, sha256):
        return next((image for image in self.images if image.project_id == project_id and image.sha256 == sha256), None)

    def query(self, project_id, filters, offset, limit):
        items = [image for image in self.images if image.project_id == project_id]
        return items[offset : offset + limit], len(items)

    def get(self, image_id):
        return next((image for image in self.images if image.id == image_id), None)

    def update_status(self, ids, status, reason=None):
        self.images = [image.model_copy(update={"status": status}) if image.id in ids else image for image in self.images]

    def remove_references(self, ids):
        self.images = [image for image in self.images if image.id not in ids]

    def relink(self, mapping):
        self.images = [image.model_copy(update={"path": mapping.get(image.id, image.path)}) for image in self.images]


class Inspector:
    def inspect(self, path):
        if path.name == "bad.jpg":
            raise ValueError("bad image")
        return 20, 10, "JPEG"

    def create_thumbnail(self, source, target):
        target.write_bytes(b"thumb")


def test_image_import_keeps_batch_running_after_bad_file(tmp_path: Path) -> None:
    good, bad = tmp_path / "good.jpg", tmp_path / "bad.jpg"
    good.write_bytes(b"good")
    bad.write_bytes(b"bad")
    store = ImageStore()
    service = ImageService(store, Inspector(), ImmediateScheduler(), EventBus())

    result = service.import_images(ImportImagesCommand("project", [str(good), str(bad)], str(tmp_path / "thumbs")))

    assert result.ok
    assert [item.file_name for item in store.images] == ["good.jpg"]
    errors = service.get_operation_errors(result.value.operation_id)
    assert errors.value == [{"path": str(bad.resolve()), "code": "IMAGE_DECODE_FAILED"}]
    assert "bad" not in errors.value[0].get("detail", "")

