"""tests/hardware/_bench.py

Auxiliares compartilhados pelos testes de hardware (sem depender de pytest).

Copyright BINGO Collaboration
Last modified: 2026-11-28
"""

from __future__ import annotations

import os
from pathlib import Path

from callisto.domain import Config

REPO_ROOT = Path(__file__).resolve().parents[2]


def make_config(
    tmp_path: Path,
    port: str,
    baudrate: int,
    frqfile: Path,
    output_format: str = "fits",
) -> Config:
    """Constrói uma ``Config`` de bancada com diretórios temporários."""

    return Config(
        rxcomport=port,
        rxbaudrate=baudrate,
        datadir=str(tmp_path / "data"),
        logdir=str(tmp_path / "log"),
        ovsdir=str(tmp_path / "overview"),
        frqfile=str(frqfile),
        nchannels=0,
        net_port=0,
        filetime=int(os.environ.get("CALLISTO_HW_FILETIME", "60")),
        output_format=output_format,
    )
