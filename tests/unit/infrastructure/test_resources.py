"""tests/unit/infrastructure/test_resources.py

Testes dos recursos de protocolo (``infrastructure/resources``).

Copyright BINGO Collaboration
Last modified: 2026-11-28
"""

from __future__ import annotations

from callisto.infrastructure import resources


def test_measurement_modes_cover_documented_codes() -> None:
    modes = resources.measurement_modes()

    assert set(modes) == set(range(10))
    assert "Continuous recording" in modes[3]
    assert "spectral overview" in modes[8]


def test_measurement_mode_validation() -> None:
    assert resources.is_valid_measurement_mode(3)
    assert not resources.is_valid_measurement_mode(42)


def test_focus_codes_include_ranges_and_singles() -> None:
    codes = resources.fpu_focus_codes()

    assert codes["63"].startswith("Left circular")
    assert resources.is_valid_focus_code(63)
    assert resources.is_valid_focus_code(55)  # faixa 55-54
    assert resources.is_valid_focus_code(12)  # faixa 19-10
    assert not resources.is_valid_focus_code(64)
    assert not resources.is_valid_focus_code(-1)


def test_serial_commands_have_syntax_and_description() -> None:
    commands = resources.serial_commands()

    assert "F0x" in commands["frequency_programming"]
    assert "P2" in commands["measurement"]
    assert "%4" in commands["general"]
    for category in commands.values():
        for entry in category.values():
            assert entry["syntax"]
            assert entry["description"]
