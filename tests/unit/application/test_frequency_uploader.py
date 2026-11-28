"""tests/unit/application/test_frequency_uploader.py

Testes da lógica de gravação da tabela de frequências na EEPROM.

Os valores esperados foram confirmados no hardware (firmware V1.8,
receptor com LO externo de 1760 MHz) durante a auditoria de 2026-11-28.

Copyright BINGO Collaboration
Last modified: 2026-11-28
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from callisto.application.frequency_uploader import (
    backup_channels,
    band_for,
    build_plan,
    discover_band_bytes,
    frequency_bytes,
    identify,
    local_oscillator_mhz,
    parse_band_bytes,
    parse_firmware_version,
    read_channel,
    verify_channels,
    write_plan,
)

_FR1 = "$CRX:Frequency=859.995MHz\r$CRX:EEPROM=056,002,198,004\r"
_FR200 = "$CRX:Frequency=667.933MHz\r$CRX:EEPROM=044,001,198,004\r"
_FR400 = "$CRX:Frequency=467.433MHz\r$CRX:EEPROM=031,121,198,004\r"


class _ScriptedBackend:
    """Backend que responde por comando escrito."""

    def __init__(self, responses: dict[str, str]) -> None:
        self.responses = responses
        self.writes: list[str] = []
        self._buffer = ""
        self.stopped = 0

    def start(self, port: str, baudrate: int = 115200) -> bool:
        return True

    def stop(self) -> None:
        self.stopped += 1

    def write(self, payload: str) -> None:
        self.writes.append(payload)
        self._buffer += self.responses.get(payload, "")

    def read_char(self, timeout: float = 1.0) -> str | None:
        if not self._buffer:
            return None
        char, self._buffer = self._buffer[0], self._buffer[1:]
        return char


def test_frequency_bytes_reproduce_hardware_eeprom() -> None:
    # Firmware V1.8 -> LO interno 25.43 MHz.
    assert frequency_bytes(859.995, 25.43) == (56, 2)
    assert frequency_bytes(667.933, 25.43) == (44, 1)
    assert frequency_bytes(467.433, 25.43) == (31, 121)


def test_band_classification() -> None:
    assert band_for(100.0) == "low"
    assert band_for(300.0) == "mid"
    assert band_for(467.433) == "high"


def test_parse_firmware_version_and_lo() -> None:
    assert parse_firmware_version("$CRX:V1.8 / 2012-04-02\r") == (1, 8)
    assert parse_firmware_version("$CRX:V1.7 / x\r") == (1, 7)
    assert parse_firmware_version("nada") is None
    assert local_oscillator_mhz((1, 8)) == 25.43
    assert local_oscillator_mhz((1, 7)) == 27.0
    assert local_oscillator_mhz(None) == 27.0


def test_parse_band_bytes() -> None:
    assert parse_band_bytes(["high=198,4"]) == {"high": (198, 4)}
    with pytest.raises(ValueError):
        parse_band_bytes(["alto=198,4"])
    with pytest.raises(ValueError):
        parse_band_bytes(["high=198"])


def test_build_plan_uses_external_lo() -> None:
    plans = build_plan([900.0, 1292.562], 1760.0, 25.43, {"high": (198, 4)})

    assert plans[0].tuner_mhz == 860.0
    assert plans[1].tuner_mhz == pytest.approx(467.438, abs=1e-3)
    assert plans[0].command() == "FE1,056,002,198,004"
    assert plans[0].band == "high"


def test_build_plan_rejects_missing_band_bytes() -> None:
    with pytest.raises(ValueError, match="cb/bb"):
        build_plan([300.0], 0.0, 25.43, {"high": (198, 4)})


def test_build_plan_rejects_channel_overflow() -> None:
    with pytest.raises(ValueError, match="fora da EEPROM"):
        build_plan([900.0] * 501, 1760.0, 25.43, {"high": (198, 4)})


def test_identify_and_read_channel() -> None:
    backend = _ScriptedBackend(
        {
            "S0\r": "$CRX:Stopped\r",
            "D1\r": "$CRX:Debugmode on\r",
            "?\r": "$CRX:V1.8 / 2012-04-02\r",
            "FR1\r": _FR1,
        }
    )

    transcript = identify(backend)
    assert parse_firmware_version(transcript) == (1, 8)

    info = read_channel(backend, 1)
    assert info is not None
    assert info["frequency_mhz"] == pytest.approx(859.995)
    assert (info["db1"], info["db2"], info["cb"], info["bb"]) == (56, 2, 198, 4)


def test_read_channel_without_answer() -> None:
    assert read_channel(_ScriptedBackend({}), 7) is None


def test_discover_band_bytes_from_reference_channels() -> None:
    backend = _ScriptedBackend({"FR1\r": _FR1, "FR200\r": _FR200, "FR400\r": _FR400})

    assert discover_band_bytes(backend) == {"high": (198, 4)}


def test_backup_channels_writes_json(tmp_path: Path) -> None:
    backend = _ScriptedBackend({"FR1\r": _FR1, "FR2\r": _FR200})
    out = tmp_path / "backup.json"

    payload = backup_channels(backend, range(1, 3), out, metadata={"port": "x"})

    assert out.is_file()
    stored = json.loads(out.read_text(encoding="utf-8"))
    assert stored["metadata"] == {"port": "x"}
    assert stored["channels"][0]["db1"] == 56
    assert payload["channels"][1]["channel"] == 2


def test_write_plan_and_verify() -> None:
    plans = build_plan([900.0], 1760.0, 25.43, {"high": (198, 4)})
    command = plans[0].command() + "\r"
    backend = _ScriptedBackend({command: "]$CRX:FE15621984\r", "FR1\r": _FR1})

    results = write_plan(backend, plans)

    assert results[0]["acknowledged"] is True
    assert backend.writes[-1] == command
    checks = verify_channels(backend, plans, sample=5)
    assert checks[0]["matches"] is True
