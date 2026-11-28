"""tests/unit/test_runtime_program.py

Testes do programa de aquisição enviado ao receptor Callisto.

Copyright BINGO Collaboration
Last modified: 2026-11-27
"""

from __future__ import annotations

from pathlib import Path

from callisto.domain import Config
from callisto.runtime import _PythonDaemon


def _write_frq(path: Path, frequencies: list[float]) -> None:
    lines = ["[target]=CALLISTO", ""]
    for index, freq in enumerate(frequencies, start=1):
        lines.append(f"[{index:04d}]={freq:08.3f},0")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_program_uses_frequency_file_and_timing(tmp_path: Path) -> None:
    frq = tmp_path / "frq_test.cfg"
    _write_frq(frq, [45.0, 45.25, 45.5])

    cfg = Config(frqfile=frq.name, agclevel=150, timerinterval=30)
    daemon = _PythonDaemon(cfg, [], base_dir=str(tmp_path))

    assert daemon._build_acquisition_program() == [
        "O150",
        "T0",
        "M30",
        "F0045.000",
        "L3",
        "%4",
    ]


def test_program_skips_gain_when_disabled(tmp_path: Path) -> None:
    frq = tmp_path / "frq_test.cfg"
    _write_frq(frq, [860.0, 861.0])

    cfg = Config(frqfile=frq.name, agclevel=0, timerinterval=2)
    daemon = _PythonDaemon(cfg, [], base_dir=str(tmp_path))

    assert daemon._build_acquisition_program() == [
        "T0",
        "M2",
        "F0860.000",
        "L2",
        "%4",
    ]


def test_frequency_file_is_resolved_against_config_dir(tmp_path: Path) -> None:
    frq = tmp_path / "frq_test.cfg"
    _write_frq(frq, [100.0, 101.0, 102.0, 103.0])

    cfg = Config(frqfile=frq.name)
    daemon = _PythonDaemon(cfg, [], base_dir=str(tmp_path))

    assert daemon._get_channel_frequencies() == [100.0, 101.0, 102.0, 103.0]
    assert daemon._cfg.nchannels == 4


def test_program_skips_out_of_range_start_frequency(tmp_path: Path) -> None:
    frq = tmp_path / "frq_test.cfg"
    _write_frq(frq, [900.0, 899.0, 898.0])

    cfg = Config(frqfile=frq.name, agclevel=0, timerinterval=2)
    daemon = _PythonDaemon(cfg, [], base_dir=str(tmp_path))

    program = daemon._build_acquisition_program()
    assert not any(cmd.startswith("F0") for cmd in program)
    assert program[-2:] == ["L3", "%4"]


def test_program_with_external_lo_uses_tuner_frequency(tmp_path: Path) -> None:
    frq = tmp_path / "frq_if.cfg"
    frq.write_text(
        "[external_lo]=1760.000000\n"
        "[0001]=0900.000,0\n"
        "[0002]=0901.000,0\n",
        encoding="utf-8",
    )

    cfg = Config(frqfile=frq.name, agclevel=150, timerinterval=30)
    daemon = _PythonDaemon(cfg, [], base_dir=str(tmp_path))

    # F0 carries the tuner (IF) frequency, not the sky frequency.
    assert daemon._build_acquisition_program() == [
        "O150",
        "T0",
        "M30",
        "F0860.000",
        "L2",
        "%4",
    ]
    # The FITS axis keeps the sky frequencies written in the file.
    assert daemon._get_channel_frequencies() == [900.0, 901.0]
