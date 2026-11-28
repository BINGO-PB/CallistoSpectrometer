"""tests/unit/test_cli_verify.py

Testes das flags de diagnóstico ``--verify-config`` e ``--verify-hw``.

Copyright BINGO Collaboration
Last modified: 2026-11-28
"""

from __future__ import annotations

from pathlib import Path

from callisto import cli


def _write_minimal_cfg(tmp_path: Path) -> Path:
    cfg_path = tmp_path / "callisto.cfg"
    cfg_path.write_text(
        f"[rxcomport]=/dev/ttyUSB0\n"
        f"[datapath]={tmp_path}/data/\n"
        f"[logpath]={tmp_path}/log/\n"
        f"[ovsdir]={tmp_path}/overview/\n",
        encoding="utf-8",
    )
    return cfg_path


def test_verify_config_flag_delegates_to_test_config(
    tmp_path: Path, monkeypatch
) -> None:
    cfg_path = _write_minimal_cfg(tmp_path)
    seen: dict[str, object] = {}

    def fake_test_config(config_path: str, schedule_path: str | None) -> int:
        seen["config"] = config_path
        seen["schedule"] = schedule_path
        return 0

    monkeypatch.setattr(cli, "_test_config", fake_test_config)

    code = cli.main(["--config", str(cfg_path), "--verify-config"])

    assert code == 0
    assert seen["config"] == str(cfg_path.resolve())
    assert str(seen["schedule"]).endswith("scheduler.cfg")


def test_verify_hw_flag_calls_hardware_verification(
    tmp_path: Path, monkeypatch
) -> None:
    cfg_path = _write_minimal_cfg(tmp_path)
    seen: dict[str, object] = {}

    def fake_verify_hardware(config) -> int:
        seen["port"] = config.rxcomport
        return 3

    monkeypatch.setattr(cli, "verify_hardware", fake_verify_hardware)

    code = cli.main(["--config", str(cfg_path), "--verify-hw"])

    assert code == 3
    assert seen["port"] == "/dev/ttyUSB0"


def test_verify_hw_flag_reports_invalid_config(tmp_path: Path, monkeypatch) -> None:
    bad_cfg = tmp_path / "broken.cfg"
    bad_cfg.write_text("[rxcomport=/dev/ttyUSB0\n", encoding="utf-8")

    code = cli.main(["--config", str(bad_cfg), "--verify-hw"])

    assert code == 1
