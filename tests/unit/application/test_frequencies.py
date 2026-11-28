from __future__ import annotations

from pathlib import Path

import pytest

from callisto.application.frequencies import (
    load_frequencies,
    load_frequencies_from_lines,
    load_frequency_program_from_lines,
)


def test_load_frequencies_from_lines_orders_and_parses() -> None:
    lines = [
        "[target]=CALLISTO",
        "[number_of_measurements_per_sweep]=8",
        "[0002]=0045.250,0",
        "[0001]=0045.000,0",
        "[0008]=0046.750,0 // comment",
        "# comment",
    ]

    freqs = load_frequencies_from_lines(lines)
    assert freqs == [45.0, 45.25, 46.75]


def test_load_frequencies_uses_example(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parents[3]
    example = root / "examples" / "frq00005.cfg"
    tmp_frq = tmp_path / "frq00005.cfg"
    tmp_frq.write_text(example.read_text(encoding="utf-8"), encoding="utf-8")

    freqs = load_frequencies(str(tmp_frq))

    # Example file documents eight frequencies from 45.000 to 46.750 MHz.
    assert len(freqs) == 8
    assert freqs[0] == 45.0
    assert freqs[-1] == 46.75


def test_frequency_program_maps_sky_to_tuner_frequencies() -> None:
    lines = [
        "[target]=CALLISTO",
        "[on_line_testpoint_number]=200",
        "[number_of_measurements_per_sweep]=400",
        "[number_of_sweeps_per_second]=2",
        "[external_lo]=1760.000000",
        "[0001]=0900.000,0",
        "[0002]=0901.000,0",
        "[0400]=1292.562,0",
    ]

    program = load_frequency_program_from_lines(lines)

    assert program.external_lo_mhz == 1760.0
    assert program.measurements_per_sweep == 400
    assert program.sweeps_per_second == 2
    assert program.testpoint == 200
    # The file holds the sky frequencies and the tuner uses the IF.
    assert program.channels == pytest.approx([900.0, 901.0, 1292.562])
    assert program.tuning_frequencies() == pytest.approx([860.0, 859.0, 467.438])


def test_frequency_program_without_lo_keeps_channels() -> None:
    lines = ["[external_lo]=0.000000", "[0001]=0045.000,0", "[0002]=0045.250,0"]

    program = load_frequency_program_from_lines(lines)

    assert program.tuning_frequencies() == [45.0, 45.25]
