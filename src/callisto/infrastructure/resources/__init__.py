"""callisto/infrastructure/resources/__init__.py

Recursos estáticos do protocolo e-Callisto.

Os JSON deste diretório são a forma legível por máquina das tabelas em
``docs/protocol_reference.md``: códigos de *measurement mode*, códigos de foco
da FPU e comandos seriais. Eles são empacotados com a biblioteca e usados pelas
verificações de configuração.

Copyright BINGO Collaboration
Last modified: 2026-11-28
"""

from __future__ import annotations

import json
from functools import cache
from pathlib import Path
from typing import Any

_RESOURCE_DIR = Path(__file__).resolve().parent


@cache
def _load(name: str) -> dict[str, Any]:
    """Carrega e memoiza um recurso JSON do diretório."""

    path = _RESOURCE_DIR / name
    with path.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):  # pragma: no cover - defensivo
        raise ValueError(f"recurso inválido (esperado objeto JSON): {path}")
    return data


def measurement_modes() -> dict[int, str]:
    """Tabela ``codigo -> descricao`` dos *measurement modes*."""

    return {int(key): value for key, value in _load("CALLISTOmodrd.json").items()}


def fpu_focus_codes() -> dict[str, str]:
    """Tabela dos códigos de foco da FPU (chaves podem ser faixas)."""

    return dict(_load("FPUcodes.json"))


def serial_commands() -> dict[str, dict[str, dict[str, str]]]:
    """Comandos seriais agrupados por categoria."""

    return dict(_load("CALLISTOserialcmds.json"))


def is_valid_measurement_mode(mode: int) -> bool:
    """``True`` se *mode* for um código de modo conhecido."""

    return int(mode) in measurement_modes()


def is_valid_focus_code(code: int) -> bool:
    """``True`` se *code* estiver na faixa 0–63 e descrito na tabela."""

    code = int(code)
    if not 0 <= code <= 63:
        return False
    for key in fpu_focus_codes():
        if "-" in key:
            low, high = key.split("-", 1)
            lower, upper = sorted((int(low), int(high)))
            if lower <= code <= upper:
                return True
        elif int(key) == code:
            return True
    return False


__all__ = [
    "fpu_focus_codes",
    "is_valid_focus_code",
    "is_valid_measurement_mode",
    "measurement_modes",
    "serial_commands",
]
