from __future__ import annotations

import ast
from pathlib import Path


def test_root_contract_modules_do_not_import_business_packages() -> None:
    package_root = Path(__file__).parents[2] / "src" / "roadlabel"
    contract_files = [
        package_root / "__init__.py",
        package_root / "dto.py",
        package_root / "errors.py",
        package_root / "events.py",
        package_root / "protocols.py",
    ]
    forbidden_prefixes = {
        "roadlabel.ui",
        "roadlabel.services",
        "roadlabel.agents",
        "roadlabel.model_api",
        "roadlabel.domain",
        "roadlabel.infrastructure",
        "roadlabel.image_processing",
        "roadlabel.exporters",
        "roadlabel.validators",
    }

    for contract_file in contract_files:
        tree = ast.parse(contract_file.read_text(encoding="utf-8"))
        imports = {
            node.module
            for node in ast.walk(tree)
            if isinstance(node, ast.ImportFrom) and node.module is not None
        }
        assert imports.isdisjoint(forbidden_prefixes), contract_file

