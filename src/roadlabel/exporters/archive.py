"""Atomic ZIP packaging for completed export directories."""

from __future__ import annotations

import os
from pathlib import Path
import uuid
import zipfile


class ZipPackager:
    def package(self, dataset_dir: Path) -> Path:
        final_path = dataset_dir.with_suffix(".zip")
        temporary = final_path.with_name(f".{final_path.name}.{uuid.uuid4().hex}.tmp")
        try:
            with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                for path in sorted(dataset_dir.rglob("*")):
                    if path.is_file():
                        archive.write(path, path.relative_to(dataset_dir).as_posix())
            os.replace(temporary, final_path)
        finally:
            temporary.unlink(missing_ok=True)
        return final_path
