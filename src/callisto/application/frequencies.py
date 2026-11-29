"""callisto/application/frequencies.py

Frequency table loader for Callisto receivers.

This module parses legacy ``frq*.cfg`` files and exposes a simple
``load_frequencies`` helper that returns the per-channel centre
frequencies in MHz, plus ``load_frequency_program`` for the tuning
metadata. When the file declares an ``[external_lo]`` the channels are
intermediate frequencies (IF) and ``FrequencyProgram.sky_frequencies()``
converts them to the received frequencies (RF) with ``|LO - IF|``.

Copyright BINGO Collaboration
Last modified: 2026-11-27
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

_PAIR_RE = re.compile(r"^\[(?P<key>[^\]]+)\]\s*=\s*(?P<value>.*)$")


def _strip_inline_comment(value: str) -> str:
    for sep in ("//", "#"):
        if sep in value:
            value = value.split(sep, 1)[0]
    return value.strip()


def _parse_freq_value(text: str) -> float | None:
    """Parse ``"0045.250,0"``-style tokens into MHz.

    The first comma-separated field is interpreted as MHz and
    converted to ``float``. Returns ``None`` when parsing fails.
    """

    text = _strip_inline_comment(text)
    if not text:
        return None
    parts = [p.strip() for p in text.split(",") if p.strip()]
    if not parts:
        return None
    try:
        return float(parts[0])
    except ValueError:
        return None


def load_frequencies_from_lines(lines: Iterable[str]) -> list[float]:
    """Parse an iterable of lines from a ``frq*.cfg`` file.

    Lines have the general form::

        [0001]=0045.000,0

    Only entries where the key looks numeric (e.g. ``"0001"``) and the
    value parses as a float in MHz are considered. The resulting list
    is ordered by the numeric key.
    """

    items: list[tuple[int, float]] = []
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("//") or line.startswith("#"):
            continue
        m = _PAIR_RE.match(line)
        if not m:
            continue
        key = m.group("key").strip()
        value = m.group("value")
        if not key.isdigit():
            # skip meta-keys like [target] or [number_of_...]
            continue
        freq_mhz = _parse_freq_value(value)
        if freq_mhz is None:
            continue
        try:
            idx = int(key)
        except ValueError:
            continue
        items.append((idx, freq_mhz))

    items.sort(key=lambda kv: kv[0])
    return [freq for _, freq in items]


def load_frequencies(path: str) -> list[float]:
    """Load channel centre frequencies (MHz) from ``frq*.cfg`` file.

    Missing files simply return an empty list, which callers are
    expected to handle by falling back to synthetic indices.
    """

    path_obj = Path(path)
    if not path_obj.is_file():
        return []
    with open(path_obj, encoding="utf-8") as f:
        return load_frequencies_from_lines(f.readlines())


@dataclass(frozen=True)
class FrequencyProgram:
    """Frequency program together with its tuning metadata.

    ``channels`` keeps the values exactly as written in the file: with an
    external local oscillator they are intermediate frequencies (IF),
    otherwise they are already the received frequencies (RF).
    """

    channels: list[float] = field(default_factory=list)
    external_lo_mhz: float = 0.0
    measurements_per_sweep: int = 0
    sweeps_per_second: int = 0
    testpoint: int = 0

    def tuning_frequencies(self) -> list[float]:
        """Frequencies the receiver tuner must be set to (IF when LO set).

        The file lists the received (sky) frequencies. With a high-side
        local oscillator the tuner works on the intermediate band, so the
        tuning value is ``|LO - RF|``; without one the values are used
        unchanged. Example: LO 1760 MHz and sky 900 MHz -> tuner 860 MHz,
        which matches the channel programme stored in the receiver EEPROM.
        """

        if self.external_lo_mhz > 0.0:
            return [abs(self.external_lo_mhz - f) for f in self.channels]
        return list(self.channels)


def sky_frequencies(
    tuner_mhz: Iterable[float], external_lo_mhz: float = 0.0
) -> list[float]:
    """Frequências de céu (RF) a partir das frequências do tuner (IF).

    Inverso de :meth:`FrequencyProgram.tuning_frequencies`: com oscilador
    local alto, ``RF = |LO - tuner|``; sem LO declarado o valor do tuner já é
    a frequência recebida. Exemplo (LO 1760 MHz, varredura do spectral
    overview a partir de 45 MHz): ``tuner = 45 MHz -> RF = 1715 MHz``.
    """

    lo = float(external_lo_mhz or 0.0)
    if lo > 0.0:
        return [abs(lo - float(t)) for t in tuner_mhz]
    return [float(t) for t in tuner_mhz]


def _parse_meta_int(value: str) -> int:
    """Parse an integer meta field, tolerating inline comments."""

    text = _strip_inline_comment(value)
    try:
        return int(float(text))
    except ValueError:
        return 0


def _parse_meta_float(value: str) -> float:
    """Parse a float meta field, tolerating inline comments."""

    text = _strip_inline_comment(value)
    try:
        return float(text)
    except ValueError:
        return 0.0


def load_frequency_program_from_lines(lines: Iterable[str]) -> FrequencyProgram:
    """Parse a ``frq*.cfg`` file into channels plus tuning metadata."""

    raw = list(lines)
    channels = load_frequencies_from_lines(raw)
    meta: dict[str, str] = {}
    for line in raw:
        stripped = line.strip()
        if not stripped or stripped.startswith("//") or stripped.startswith("#"):
            continue
        m = _PAIR_RE.match(stripped)
        if not m:
            continue
        key = m.group("key").strip().lower()
        if key in (
            "external_lo",
            "number_of_measurements_per_sweep",
            "number_of_sweeps_per_second",
            "on_line_testpoint_number",
        ):
            meta[key] = m.group("value")

    return FrequencyProgram(
        channels=channels,
        external_lo_mhz=_parse_meta_float(meta.get("external_lo", "0")),
        measurements_per_sweep=_parse_meta_int(
            meta.get("number_of_measurements_per_sweep", "0")
        ),
        sweeps_per_second=_parse_meta_int(meta.get("number_of_sweeps_per_second", "0")),
        testpoint=_parse_meta_int(meta.get("on_line_testpoint_number", "0")),
    )


def load_frequency_program(path: str) -> FrequencyProgram:
    """Load channels and metadata from a ``frq*.cfg`` file.

    A missing file yields an empty program so callers can fall back to
    synthetic channel indices.
    """

    path_obj = Path(path)
    if not path_obj.is_file():
        return FrequencyProgram()
    with open(path_obj, encoding="utf-8") as f:
        return load_frequency_program_from_lines(f.readlines())


__all__ = [
    "FrequencyProgram",
    "load_frequencies",
    "load_frequencies_from_lines",
    "load_frequency_program",
    "load_frequency_program_from_lines",
]
