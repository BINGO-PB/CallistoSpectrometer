"""tests/unit/application/test_verify.py

Testes das verificações de hardware (``callisto --verify-hw``).

Usam um backend serial falso: nenhuma porta real é aberta.

Copyright BINGO Collaboration
Last modified: 2026-11-28
"""

from __future__ import annotations

from callisto.application.verify import (
    HardwareReport,
    probe_hardware,
    verify_hardware,
)
from callisto.constants import ID_QUERY, RESET_STRING
from callisto.domain import Config


class _FakeBackend:
    """Backend serial que entrega uma resposta pré-gravada."""

    def __init__(self, response: str = "", start_ok: bool = True) -> None:
        self._chars = list(response)
        self.start_ok = start_ok
        self.started: tuple[str, int] | None = None
        self.stopped = 0
        self.writes: list[str] = []

    def start(self, port: str, baudrate: int = 115200) -> bool:
        self.started = (port, baudrate)
        return self.start_ok

    def stop(self) -> None:
        self.stopped += 1

    def read_char(self, timeout: float = 1.0) -> str | None:
        return self._chars.pop(0) if self._chars else None

    def write(self, payload: str) -> None:
        self.writes.append(payload)


def test_probe_requires_a_port() -> None:
    report = probe_hardware(_FakeBackend(), "", timeout=0.1)

    assert not report.ok
    assert "nenhuma porta" in report.error


def test_probe_reports_open_failure() -> None:
    backend = _FakeBackend(start_ok=False)

    report = probe_hardware(backend, "/dev/ttyUSB9", 115200, timeout=0.1)

    assert not report.opened
    assert "não foi possível abrir" in report.error
    assert backend.stopped == 0


def test_probe_identifies_firmware_and_closes_port() -> None:
    backend = _FakeBackend("$CRX:Stopped\r$CRX:V1.8 / 2024-05-01\r")

    report = probe_hardware(backend, "/dev/ttyUSB0", 115200, timeout=0.1)

    assert isinstance(report, HardwareReport)
    assert report.ok
    assert report.identified
    assert report.firmware == "$CRX:V1.8 / 2024-05-01"
    assert backend.started == ("/dev/ttyUSB0", 115200)
    assert backend.stopped == 1
    assert backend.writes[0] == RESET_STRING
    assert ID_QUERY in backend.writes


def test_probe_without_response_is_not_identified() -> None:
    report = probe_hardware(_FakeBackend(), "/dev/ttyUSB0", timeout=0.1)

    assert report.opened
    assert not report.identified
    assert report.firmware == ""
    assert "sem resposta" in report.error


def test_verify_hardware_returns_zero_on_success() -> None:
    backend = _FakeBackend("$CRX:Stopped\r$CRX:V1.8 / 2024\r")
    lines: list[str] = []

    code = verify_hardware(
        Config(rxcomport="/dev/ttyUSB0"),
        backend=backend,
        timeout=0.1,
        output=lines.append,
    )

    assert code == 0
    assert any("Firmware" in line for line in lines)


def test_verify_hardware_returns_one_on_failure() -> None:
    backend = _FakeBackend("lixo\r")
    lines: list[str] = []

    code = verify_hardware(
        Config(rxcomport="/dev/ttyUSB0"),
        backend=backend,
        timeout=0.1,
        output=lines.append,
    )

    assert code == 1
    assert any("sem resposta" in line for line in lines)


def test_verify_hardware_uses_configured_baudrate() -> None:
    backend = _FakeBackend("$CRX:Stopped\r")
    cfg = Config(rxcomport="/dev/ttyUSB1", rxbaudrate=9600)

    verify_hardware(cfg, backend=backend, timeout=0.1, output=lambda _: None)

    assert backend.started == ("/dev/ttyUSB1", 9600)
