"""tests/hardware/conftest.py

Fixtures compartilhadas pelos testes de hardware.

Todos os testes deste diretório devem declarar ``pytestmark =
pytest.mark.hardware``; o ``pyproject.toml`` exclui o marcador por padrão.

Variáveis de ambiente
---------------------
CALLISTO_HW_PORT
    Porta serial do receptor (obrigatória). Prefira ``/dev/serial/by-id/...``.
CALLISTO_HW_BAUD
    Baudrate (padrão ``115200``).
CALLISTO_HW_FRQ
    Arquivo de frequências (padrão ``examples/frq00005.cfg``).
CALLISTO_HW_DURATION
    Duração da aquisição no teste de arquivos (segundos, padrão ``300``).

Copyright BINGO Collaboration
Last modified: 2026-11-28
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from callisto.domain import Config
from callisto.infrastructure.writers import DataWriterEngine
from callisto.runtime import _PythonDaemon
from callisto.time_utils import utc_iso_from_us
from tests.hardware._bench import REPO_ROOT, make_config


@pytest.fixture(scope="session")
def hw_port() -> str:
    """Porta serial do receptor, ou pula o teste."""

    port = os.environ.get("CALLISTO_HW_PORT")
    if not port:
        pytest.skip("defina CALLISTO_HW_PORT para rodar testes de hardware")
    return port


@pytest.fixture(scope="session")
def hw_baudrate() -> int:
    """Baudrate configurado para o receptor."""

    return int(os.environ.get("CALLISTO_HW_BAUD", "115200"))


@pytest.fixture(scope="session")
def hw_frqfile() -> Path:
    """Tabela de frequências usada nos testes."""

    path = Path(os.environ.get("CALLISTO_HW_FRQ", REPO_ROOT / "examples/frq00005.cfg"))
    if not path.exists():
        pytest.skip(f"arquivo de frequências não encontrado: {path}")
    return path


@pytest.fixture(scope="session")
def hw_duration() -> int:
    """Duração (segundos) da aquisição no teste de geração de arquivos."""

    return int(os.environ.get("CALLISTO_HW_DURATION", "300"))


@pytest.fixture
def hw_config(
    tmp_path: Path, hw_port: str, hw_baudrate: int, hw_frqfile: Path
) -> Config:
    """Configuração apontando para a porta real e diretórios temporários."""

    return make_config(tmp_path, hw_port, hw_baudrate, hw_frqfile)


@pytest.fixture
def hw_daemon(hw_config: Config):
    """Daemon recém-construído (a porta serial NÃO é aberta aqui)."""

    return _PythonDaemon(hw_config, schedule=[], base_dir=str(REPO_ROOT))


@pytest.fixture
def hw_writer(hw_config: Config) -> DataWriterEngine:
    """Escritor apontando para os diretórios temporários do teste."""

    engine = DataWriterEngine(
        config=hw_config,
        get_channel_frequencies=lambda: [float(f) for f in range(100)],
        utc_iso_from_us=utc_iso_from_us,
        logger=lambda *_args: None,
    )
    return engine
