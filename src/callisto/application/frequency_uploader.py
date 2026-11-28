"""callisto/application/frequency_uploader.py

Carregamento da tabela de frequências na EEPROM do receptor e-Callisto.

Implementa o comando ``FEx,db1,db2,cb,bb`` documentado em
``docs/protocol_reference.md``. A conversão de frequência para os bytes do
sintetizador é::

    sintetizador = round((F_tuner + IF2 + LO_interno) / resolucao)
    db1 = sintetizador // 256
    db2 = sintetizador % 256

Onde ``IF2 = 10.7 MHz``, a resolução do sintetizador é ``62.5 kHz`` e o LO
interno depende da versão do firmware (``27.0 MHz`` até 1.7; ``25.43 MHz`` a
partir da 1.8).

Este módulo não abre portas: recebe um backend compatível com
:class:`callisto.application.verify.SerialBackend`, o que permite testar toda a
lógica sem hardware.

Copyright BINGO Collaboration
Last modified: 2026-11-28
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .verify import SerialBackend, _read_until

IF2_MHZ = 10.7
SYNTH_RESOLUTION_MHZ = 0.0625
LO_MHZ_BEFORE_18 = 27.0
LO_MHZ_FROM_18 = 25.43
MIN_CHANNEL = 1
MAX_CHANNEL = 500

#: Bytes de controle observados no hardware (banda alta: > mid_band_max).
DEFAULT_BAND_BYTES: dict[str, tuple[int, int]] = {"high": (198, 4)}

_EEPROM_RE = re.compile(r"EEPROM=(\d+),(\d+),(\d+),(\d+)")
_FREQ_RE = re.compile(r"Frequency=(-?\d+(?:\.\d+)?)MHz")
_VERSION_RE = re.compile(r"\$CRX:V(\d+)\.(\d+)")
_COMPLETION = "]"


@dataclass(frozen=True)
class ChannelPlan:
    """Um canal pronto para ser gravado na EEPROM."""

    channel: int
    sky_mhz: float
    tuner_mhz: float
    band: str
    db1: int
    db2: int
    cb: int
    bb: int

    def command(self) -> str:
        """Comando ``FEx,db1,db2,cb,bb`` correspondente."""

        return (
            f"FE{self.channel},{self.db1:03d},{self.db2:03d},"
            f"{self.cb:03d},{self.bb:03d}"
        )

    def as_dict(self) -> dict[str, Any]:
        """Representação serializável (relatórios e dry-run)."""

        return {
            "channel": self.channel,
            "sky_mhz": round(self.sky_mhz, 3),
            "tuner_mhz": round(self.tuner_mhz, 3),
            "band": self.band,
            "db1": self.db1,
            "db2": self.db2,
            "cb": self.cb,
            "bb": self.bb,
            "command": self.command(),
        }


def parse_firmware_version(transcript: str) -> tuple[int, int] | None:
    """Extrai ``(major, minor)`` de ``$CRX:V1.8 ...``."""

    match = _VERSION_RE.search(transcript or "")
    if not match:
        return None
    return int(match.group(1)), int(match.group(2))


def local_oscillator_mhz(version: tuple[int, int] | None) -> float:
    """LO interno esperado pela fórmula, conforme a versão do firmware."""

    if version is not None and version >= (1, 8):
        return LO_MHZ_FROM_18
    return LO_MHZ_BEFORE_18


def frequency_bytes(tuner_mhz: float, lo_mhz: float) -> tuple[int, int]:
    """Converte a frequência do tuner em ``(db1, db2)``."""

    synthesizer = int(
        round((float(tuner_mhz) + IF2_MHZ + float(lo_mhz)) / SYNTH_RESOLUTION_MHZ)
    )
    if synthesizer < 0:
        raise ValueError(f"frequência negativa para o sintetizador: {tuner_mhz}")
    return synthesizer // 256, synthesizer % 256


def band_for(tuner_mhz: float, low_max: float = 171.0, mid_max: float = 450.0) -> str:
    """Classifica a frequência do tuner na banda ``low``/``mid``/``high``."""

    if float(tuner_mhz) <= float(low_max):
        return "low"
    if float(tuner_mhz) <= float(mid_max):
        return "mid"
    return "high"


def parse_band_bytes(specs: list[str]) -> dict[str, tuple[int, int]]:
    """Converte ``["high=198,4"]`` em ``{"high": (198, 4)}``."""

    result: dict[str, tuple[int, int]] = {}
    for spec in specs:
        band, _, values = spec.partition("=")
        band = band.strip().lower()
        parts = [p.strip() for p in values.split(",") if p.strip()]
        if band not in {"low", "mid", "high"} or len(parts) != 2:
            raise ValueError(f"band-bytes inválido: {spec!r} (use high=198,4)")
        result[band] = (int(parts[0]), int(parts[1]))
    return result


def build_plan(
    sky_frequencies: list[float],
    external_lo_mhz: float,
    lo_mhz: float,
    band_bytes: dict[str, tuple[int, int]],
    low_max: float = 171.0,
    mid_max: float = 450.0,
    first_channel: int = MIN_CHANNEL,
) -> list[ChannelPlan]:
    """Monta o plano de gravação a partir das frequências de céu.

    ``sky_frequencies`` são os valores do arquivo ``frq*.cfg``. Quando há
    ``external_lo_mhz``, o tuner é sintonizado em ``|LO - céu|``.
    """

    plans: list[ChannelPlan] = []
    for offset, sky in enumerate(sky_frequencies):
        channel = first_channel + offset
        if not MIN_CHANNEL <= channel <= MAX_CHANNEL:
            raise ValueError(
                f"canal {channel} fora da EEPROM ({MIN_CHANNEL}..{MAX_CHANNEL})"
            )
        tuner = abs(external_lo_mhz - sky) if external_lo_mhz > 0.0 else sky
        band = band_for(tuner, low_max, mid_max)
        if band not in band_bytes:
            raise ValueError(
                f"canal {channel} ({tuner:.3f} MHz) cai na banda {band!r}, "
                "mas cb/bb não foram informados"
            )
        cb, bb = band_bytes[band]
        db1, db2 = frequency_bytes(tuner, lo_mhz)
        plans.append(
            ChannelPlan(
                channel=channel,
                sky_mhz=float(sky),
                tuner_mhz=float(tuner),
                band=band,
                db1=db1,
                db2=db2,
                cb=cb,
                bb=bb,
            )
        )
    return plans


# --- operações com o backend serial ---------------------------------------


def query(backend: SerialBackend, command: str, seconds: float = 1.5) -> str:
    """Envia um comando e devolve a resposta completa."""

    backend.write(command)
    return _read_until(backend, seconds)


def identify(backend: SerialBackend, seconds: float = 3.0) -> str:
    """Para a aquisição, liga o modo debug e lê o dump de status."""

    transcript = query(backend, "S0\r", 1.0)
    transcript += query(backend, "D1\r", 0.8)
    transcript += query(backend, "?\r", seconds)
    return transcript


def read_channel(
    backend: SerialBackend, channel: int, seconds: float = 1.5
) -> dict[str, Any] | None:
    """Lê ``FRn`` e devolve frequência e bytes atuais do canal."""

    transcript = query(backend, f"FR{channel}\r", seconds)
    freq = _FREQ_RE.search(transcript)
    eeprom = _EEPROM_RE.search(transcript)
    if not freq or not eeprom:
        return None
    db1, db2, cb, bb = (int(g) for g in eeprom.groups())
    return {
        "channel": channel,
        "frequency_mhz": float(freq.group(1)),
        "db1": db1,
        "db2": db2,
        "cb": cb,
        "bb": bb,
        "transcript": transcript,
    }


def discover_band_bytes(
    backend: SerialBackend,
    reference_channels: tuple[int, ...] = (1, 200, 400),
    low_max: float = 171.0,
    mid_max: float = 450.0,
) -> dict[str, tuple[int, int]]:
    """Infere ``cb``/``bb`` por banda a partir dos canais atuais da EEPROM."""

    found: dict[str, tuple[int, int]] = {}
    for channel in reference_channels:
        info = read_channel(backend, channel)
        if info is None:
            continue
        band = band_for(info["frequency_mhz"], low_max, mid_max)
        found.setdefault(band, (info["cb"], info["bb"]))
    return found


def backup_channels(
    backend: SerialBackend,
    channels: range,
    output: Path,
    metadata: dict[str, Any] | None = None,
    progress: Callable[[int, int, dict[str, Any] | None], None] | None = None,
) -> dict[str, Any]:
    """Lê os canais informados e grava um JSON de backup."""

    entries: list[dict[str, Any]] = []
    total = len(channels)
    for index, channel in enumerate(channels, start=1):
        info = read_channel(backend, channel)
        if progress is not None:
            progress(index, total, info)
        if info is None:
            entries.append({"channel": channel, "error": "sem resposta"})
            continue
        entries.append(
            {
                "channel": channel,
                "frequency_mhz": info["frequency_mhz"],
                "db1": info["db1"],
                "db2": info["db2"],
                "cb": info["cb"],
                "bb": info["bb"],
            }
        )
    payload = {
        "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "metadata": metadata or {},
        "channels": entries,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return payload


def write_channel(
    backend: SerialBackend, plan: ChannelPlan, seconds: float = 1.5
) -> dict[str, Any]:
    """Grava um canal e informa se o firmware confirmou (``]``)."""

    transcript = query(backend, plan.command() + "\r", seconds)
    return {
        "channel": plan.channel,
        "command": plan.command(),
        "acknowledged": _COMPLETION in transcript,
        "transcript": transcript,
    }


def write_plan(
    backend: SerialBackend,
    plans: list[ChannelPlan],
    progress: Callable[[int, int, dict[str, Any]], None] | None = None,
) -> list[dict[str, Any]]:
    """Grava todos os canais do plano."""

    results: list[dict[str, Any]] = []
    total = len(plans)
    for index, plan in enumerate(plans, start=1):
        result = write_channel(backend, plan)
        results.append(result)
        if progress is not None:
            progress(index, total, result)
    return results


def verify_channels(
    backend: SerialBackend, plans: list[ChannelPlan], sample: int = 5
) -> list[dict[str, Any]]:
    """Relê alguns canais e compara com o plano gravado."""

    if not plans:
        return []
    if sample >= len(plans):
        chosen = plans
    else:
        step = max(1, len(plans) // sample)
        chosen = plans[::step][:sample]
    report: list[dict[str, Any]] = []
    for plan in chosen:
        info = read_channel(backend, plan.channel)
        matches = (
            info is not None
            and info["db1"] == plan.db1
            and info["db2"] == plan.db2
            and info["cb"] == plan.cb
            and info["bb"] == plan.bb
        )
        report.append(
            {
                "channel": plan.channel,
                "expected": (plan.db1, plan.db2, plan.cb, plan.bb),
                "read": None
                if info is None
                else (info["db1"], info["db2"], info["cb"], info["bb"]),
                "matches": matches,
            }
        )
    return report


__all__ = [
    "ChannelPlan",
    "DEFAULT_BAND_BYTES",
    "IF2_MHZ",
    "LO_MHZ_BEFORE_18",
    "LO_MHZ_FROM_18",
    "MAX_CHANNEL",
    "MIN_CHANNEL",
    "SYNTH_RESOLUTION_MHZ",
    "backup_channels",
    "band_for",
    "build_plan",
    "discover_band_bytes",
    "frequency_bytes",
    "identify",
    "local_oscillator_mhz",
    "parse_band_bytes",
    "parse_firmware_version",
    "query",
    "read_channel",
    "verify_channels",
    "write_channel",
    "write_plan",
]
