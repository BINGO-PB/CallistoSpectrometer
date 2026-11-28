"""callisto/application/verify.py

Verificações de configuração e de hardware do receptor e-Callisto.

Este módulo concentra os diagnósticos usados por ``callisto --verify-config`` e
``callisto --verify-hw``. A sondagem de hardware recebe o backend serial por
injeção de dependência para poder ser testada sem dispositivo conectado.

Copyright BINGO Collaboration
Last modified: 2026-11-28
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Protocol

from ..constants import ID_QUERY, ID_RESPONSE, MESSAGE_START, RESET_STRING
from ..domain import Config


class SerialBackend(Protocol):
    """Contrato mínimo do backend serial usado pela sondagem."""

    def start(self, port: str, baudrate: int = 115200) -> bool:
        """Abre a porta e devolve ``True`` em caso de sucesso."""

    def stop(self) -> None:
        """Fecha a porta."""

    def read_char(self, timeout: float = 1.0) -> str | None:
        """Lê um caractere ou devolve ``None`` no timeout."""

    def write(self, payload: str) -> None:
        """Envia um payload ASCII."""


@dataclass
class HardwareReport:
    """Resultado da sondagem de hardware.

    Attributes
    ----------
    port:
        Porta serial utilizada.
    baudrate:
        Baudrate configurado.
    opened:
        ``True`` se a porta foi aberta.
    identified:
        ``True`` se o receptor respondeu ao handshake.
    firmware:
        Linha de versão extraída da resposta (vazia se não encontrada).
    transcript:
        Texto bruto recebido durante a sondagem.
    error:
        Motivo da falha, quando houver.
    """

    port: str
    baudrate: int
    opened: bool = False
    identified: bool = False
    firmware: str = ""
    transcript: str = ""
    error: str = ""

    @property
    def ok(self) -> bool:
        """``True`` quando a porta abriu e o receptor foi identificado."""

        return self.opened and self.identified


def _read_until(backend: SerialBackend, seconds: float, marker: str = "") -> str:
    """Lê da serial até achar *marker* ou ficar em silêncio após receber dados."""

    chunks: list[str] = []
    deadline = time.monotonic() + max(0.05, float(seconds))
    while time.monotonic() < deadline:
        char = backend.read_char(timeout=0.05)
        if not char:
            if chunks:
                break
            continue
        chunks.append(char)
        if marker and marker in "".join(chunks):
            break
    return "".join(chunks)


def _extract_firmware(transcript: str) -> str:
    """Extrai a linha de versão (``$CRX:V...``) da resposta, se presente."""

    for line in transcript.replace("\r", "\n").split("\n"):
        line = line.strip()
        if line.startswith("$CRX:V"):
            return line
    return ""


def probe_hardware(
    backend: SerialBackend,
    port: str,
    baudrate: int = 115200,
    timeout: float = 5.0,
) -> HardwareReport:
    """Executa o handshake de identificação contra *port*.

    Envia a sequência de reset seguida de ``S0`` (consulta de identificação) e,
    por fim, ``D1`` + ``?`` para obter o *dump* de status. Nada é gravado no
    receptor: todos os comandos usados são de leitura/parada.
    """

    report = HardwareReport(port=port, baudrate=int(baudrate))
    if not port:
        report.error = "nenhuma porta serial configurada"
        return report

    if not backend.start(port, baudrate=int(baudrate)):
        report.error = f"não foi possível abrir {port} a {baudrate} baud"
        return report

    report.opened = True
    try:
        parts: list[str] = []
        backend.write(RESET_STRING)
        parts.append(
            _read_until(backend, min(1.0, max(0.05, timeout / 4)), ID_RESPONSE)
        )

        backend.write(ID_QUERY)
        parts.append(_read_until(backend, timeout, ID_RESPONSE))

        backend.write("D1\r?\r")
        parts.append(_read_until(backend, min(1.0, max(0.05, timeout / 4))))

        report.transcript = "".join(parts)
        report.identified = ID_RESPONSE in report.transcript or (
            MESSAGE_START in report.transcript
        )
        report.firmware = _extract_firmware(report.transcript)
        if not report.identified:
            report.error = (
                "sem resposta $CRX do receptor "
                "(verifique porta, baudrate e alimentação)"
            )
    finally:
        backend.stop()

    return report


def _default_backend() -> Any:
    """Cria o backend serial assíncrono padrão (import tardio)."""

    from ..infrastructure.serial_backend import AsyncSerialBackend
    from ..logging_utils import logprintf

    return AsyncSerialBackend(logprintf)


def verify_hardware(
    config: Config,
    backend: SerialBackend | None = None,
    timeout: float = 5.0,
    output: Any = print,
) -> int:
    """Valida a comunicação com o receptor e devolve um código POSIX.

    ``0`` indica handshake bem-sucedido; ``1`` indica falha.
    """

    port = config.rxcomport or config.serialport
    baudrate = int(getattr(config, "rxbaudrate", 115200) or 115200)
    probe = backend if backend is not None else _default_backend()

    output("🔌 Verificando hardware do receptor...")
    output(f"   porta: {port or '(não configurada)'} @ {baudrate} baud")

    report = probe_hardware(probe, port, baudrate=baudrate, timeout=timeout)

    if not report.opened:
        output(f"❌ {report.error}")
        return 1

    output("✅ Porta serial aberta")
    if report.firmware:
        output(f"✅ Firmware: {report.firmware}")

    if report.identified:
        output("✅ Handshake do receptor detectado ($CRX)")
        return 0

    output(f"❌ {report.error}")
    if report.transcript:
        preview = report.transcript.strip()[:200]
        output(f"   resposta recebida: {preview!r}")
    return 1


__all__ = [
    "HardwareReport",
    "SerialBackend",
    "probe_hardware",
    "verify_hardware",
]
