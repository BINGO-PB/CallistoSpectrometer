"""tests/unit/test_frequency_cli.py

Testes da CLI ``callisto-frequencies`` (caminho offline e gravação com backend
falso).

Copyright BINGO Collaboration
Last modified: 2026-11-28
"""

from __future__ import annotations

import json
from pathlib import Path

from callisto import frequency_cli

_FRQ = """[target]=CALLISTO
[external_lo]=1760.000000
[0001]=0900.000,0
[0002]=0901.000,0
"""


class _FakeBackend:
    """Backend que responde aos comandos usados pela CLI."""

    def __init__(self) -> None:
        self._buffer = ""
        self.writes: list[str] = []
        self.stopped = 0

    def start(self, port: str, baudrate: int = 115200) -> bool:
        return True

    def stop(self) -> None:
        self.stopped += 1

    def write(self, payload: str) -> None:
        self.writes.append(payload)
        if payload.startswith("FE"):
            self._buffer += "]$CRX:ok\r"
        elif payload == "S0\r":
            self._buffer += "$CRX:Stopped\r"
        elif payload == "D1\r":
            self._buffer += "$CRX:Debugmode on\r"
        elif payload == "?\r":
            self._buffer += "$CRX:V1.8 / 2012-04-02\r"
        elif payload.startswith("FR1"):
            self._buffer += "$CRX:Frequency=859.995MHz\r$CRX:EEPROM=056,002,198,004\r"
        elif payload.startswith("FR2"):
            self._buffer += "$CRX:Frequency=858.995MHz\r$CRX:EEPROM=055,242,198,004\r"

    def read_char(self, timeout: float = 1.0) -> str | None:
        if not self._buffer:
            return None
        char, self._buffer = self._buffer[0], self._buffer[1:]
        return char


def _make_config(tmp_path: Path, frq: str | None = "frq.cfg") -> Path:
    if frq is not None:
        (tmp_path / "frq.cfg").write_text(_FRQ, encoding="utf-8")
    cfg = tmp_path / "callisto.cfg"
    cfg.write_text(
        f"[rxcomport]=/dev/ttyUSB4\n"
        f"[datapath]={tmp_path}/data/\n"
        f"[logpath]={tmp_path}/log/\n"
        f"[ovsdir]={tmp_path}/overview/\n"
        f"[frqfile]={frq or 'missing.cfg'}\n",
        encoding="utf-8",
    )
    return cfg


def test_offline_requires_lo(tmp_path: Path) -> None:
    cfg = _make_config(tmp_path)

    assert frequency_cli.main(["-c", str(cfg), "--offline"]) == 1


def test_offline_dry_run_writes_report(tmp_path: Path) -> None:
    cfg = _make_config(tmp_path)
    report = tmp_path / "plan.json"

    code = frequency_cli.main(
        ["-c", str(cfg), "--offline", "--lo", "25.43", "--report", str(report)]
    )

    assert code == 0
    data = json.loads(report.read_text(encoding="utf-8"))
    assert data["count"] == 2
    assert data["channels"][0]["command"] == "FE1,056,002,198,004"
    assert data["channels"][1]["command"] == "FE2,055,242,198,004"


def test_missing_frequency_table(tmp_path: Path) -> None:
    cfg = _make_config(tmp_path, frq=None)

    assert frequency_cli.main(["-c", str(cfg), "--offline", "--lo", "25.43"]) == 1


def test_invalid_band_bytes(tmp_path: Path) -> None:
    cfg = _make_config(tmp_path)

    code = frequency_cli.main(
        ["-c", str(cfg), "--offline", "--lo", "25.43", "--band-bytes", "alto=1,2"]
    )

    assert code == 1


def test_write_and_verify_with_fake_backend(tmp_path: Path, monkeypatch) -> None:
    cfg = _make_config(tmp_path)
    backend = _FakeBackend()
    monkeypatch.setattr(frequency_cli, "_open_backend", lambda: backend)
    report = tmp_path / "upload.json"

    code = frequency_cli.main(
        ["-c", str(cfg), "--write", "--verify", "2", "--report", str(report)]
    )

    assert code == 0
    assert backend.stopped == 1
    assert "FE1,056,002,198,004\r" in backend.writes
    data = json.loads(report.read_text(encoding="utf-8"))
    assert data["firmware"] == "V1.8"
    assert data["write"]["failed"] == []
    assert all(check["matches"] for check in data["verify"])
