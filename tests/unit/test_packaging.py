"""Fonte única da versão do pacote e sanidade dos metadados de empacotamento.

Arquivo: tests/unit/test_packaging.py
Descrição: garante que a versão do pacote é declarada em um só lugar
    (`callisto.__version__`) e que o `pyproject.toml` a consome via
    `[tool.setuptools.dynamic]`, evitando que `pyproject.toml` e o código
    divirjam (já aconteceu: pyproject 1.0.0 x pacote 1.2.0).
Copyright BINGO Collaboration.
Last modified: 2026-11-29
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

try:  # tomllib só existe a partir do Python 3.11
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - Python 3.10
    import tomli as tomllib  # type: ignore[no-redef]

import callisto

ROOT = Path(__file__).resolve().parents[2]
PYPROJECT = ROOT / "pyproject.toml"

# PEP 440, forma simplificada suficiente para o nosso versionamento (X.Y.Z).
_PEP440_RE = re.compile(r"^\d+\.\d+\.\d+(?:[.\-+]?[0-9a-zA-Z.]+)?$")


@pytest.fixture(scope="module")
def project_table() -> dict:
    """Carrega a tabela `[project]` do pyproject.toml como dicionário."""
    with PYPROJECT.open("rb") as fh:
        return tomllib.load(fh)


def test_version_is_pep440(project_table: dict) -> None:
    """A versão exposta pelo pacote segue o formato PEP 440."""
    assert _PEP440_RE.match(callisto.__version__), callisto.__version__


def test_version_is_dynamic_and_sourced_from_the_package(project_table: dict) -> None:
    """`pyproject.toml` não fixa a versão: ela vem de `callisto.__version__`."""
    project = project_table["project"]
    assert project.get("dynamic") == ["version"]
    assert "version" not in project, "versão estática volta a divergir do pacote"
    dynamic = project_table["tool"]["setuptools"]["dynamic"]
    assert dynamic["version"] == {"attr": "callisto.__version__"}


def test_no_static_version_in_metadata_files() -> None:
    """Nenhum arquivo de metadados legível deve declarar uma versão fixa."""
    for name in ("setup.py", "setup.cfg"):
        path = ROOT / name
        if not path.exists():
            continue
        text = path.read_text(encoding="utf-8")
        assert "version=" not in text, f"{name} declara versão própria"


def test_license_is_a_spdx_expression(project_table: dict) -> None:
    """A licença usa expressão SPDX e não classifier (PEP 639)."""
    project = project_table["project"]
    assert project["license"] == "GPL-3.0-only"
    forbidden = [
        c for c in project.get("classifiers", []) if c.startswith("License ::")
    ]
    assert not forbidden, f"classifiers de licença quebram o build: {forbidden}"
