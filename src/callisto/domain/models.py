"""callisto/domain/models.py

Pydantic domain models representing core Callisto entities.

Copyright BINGO Collaboration
Last modified: 2026-02-24
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class Buffer(BaseModel):
    """In-memory acquisition buffer.

    Attributes
    ----------
    data:
        Raw byte buffer as ``bytes``.
    size:
        Number of valid bytes in ``data``.
    timestamp:
        Acquisition timestamp in microseconds since Unix epoch.
    """

    data: bytes = Field(default=b"")
    size: int = 0
    timestamp: int | None = None


class OVSItem(BaseModel):
    """Single spectral overview point (frequency, value)."""

    freq: float
    value: int


class Firmware(BaseModel):
    """Firmware and eeprom information reported by the receiver."""

    if_init: float = 0.0
    if_init_correction: float = 0.0
    data10bit: bool = False
    eeprom_info: bool = False
    versionstr: str = "unknown"


class Config(BaseModel):
    """Runtime configuration for a Callisto daemon instance.

    This model is intentionally close to the legacy INI-style configuration
    defined in ``docs/configurations.md`` while remaining small enough to
    be used without a database. Additional fields can be added as the
    integration with BINGO control systems evolves.
    """

    # Core acquisition and scheduling parameters ---------------------------------
    channelfile: str = ""
    serialport: str = "/dev/ttyS0"
    filetime: int = 60
    samplerate: int = 1
    net_port: int = 5000  # TCP control server port (0 = disabled)
    datadir: str = "/var/lib/callisto"
    logdir: str = "/var/log/callisto"
    ovsdir: str = "/var/lib/callisto/overview"
    schedulefile: str = "schedule.cfg"
    clocksource: int = 1
    agclevel: int = 0
    chargepump: int = 1
    focuscode: int = 1
    nchannels: int = 1
    autostart: bool = False
    instrument: str = "CALLISTO"
    # Prefixo dos arquivos gerados (``<prefix><INSTRUME>_<carimbo>.<ext>``).
    file_prefix: str = "CALLISTO_"
    output_format: str = "fits"
    # Quando verdadeiro, dados e spectral overview vão para o MESMO arquivo
    # HDF5 (beam_0/band_0 e beam_0/band_1), com rotação comum.
    unified_hdf5: bool = False
    # Grava o buffer HDF5 a cada N sweeps (salvamento em blocos).
    hdf5_flush_every: int = 10
    # Modo da aquisição contínua: ``legacy`` usa a máquina de estados do
    # receptor (``GS``/``GA``, ``T/O/C``, ``FS``, ``L``, ``S1``, ``GE``,
    # 10 bits, sem ``P2``), como o daemon C original; ``single_sweep`` mantém
    # o modo ``P2`` por varredura (usado pelo OVS e pelos testes).
    acquisition_mode: str = "single_sweep"
    # Verificação da EEPROM no início do modo legacy: ``0`` lê todos os
    # canais, ``N>0`` lê uma amostra de N canais e ``-1`` desliga.
    eeprom_verify: int = -1

    # Fields closely mirroring the legacy ``callisto.cfg`` keys ------------------
    rxcomport: str = "/dev/ttyUSB0"
    calport: str | None = None
    rxbaudrate: int = 115200
    observatory: int = 12
    titlecomment: str = ""
    origin: str = ""
    longitude: str = ""
    latitude: str = ""
    height: float = 0.0
    frqfile: str = "frq00005.cfg"
    mmode: int = 3
    timerinterval: int = 30
    timerpreread: int = 2
    timeouthexdata: int = 1000
    fitsenable: int = 1
    low_band: float = 171.0
    mid_band: float = 450.0
    detector_sens: float = 25.4

    # Calibração de potência: os dígitos do ADC são gravados em dB.
    # P[dB] = digits * (adc_mv_per_count / detector_sens) + power_offset_db
    # Passo do ADC: Digits = (mV / 2500) * 256 -> 9,765625 mV por dígito
    # (docs/refs/Reeve-Monstein_CallistoGainSetting_SARA.pdf).
    adc_mv_per_count: float = 9.765625
    power_offset_db: float = 0.0

    # Spectral overview (measurement mode 8): varredura de banda completa.
    overview_start_mhz: float = 45.0
    overview_channels: int = 13120
    overview_delay_ms: int = 2

    # ZeroMQ PUB (optional). When empty, streaming is disabled.
    zmq_pub_endpoint: str = ""
    zmq_pub_bind: bool = True
    zmq_pub_topic: str = "callisto"
    zmq_pub_hwm: int = 10


class ScheduleEntry(BaseModel):
    """Single scheduler entry.

    Attributes
    ----------
    t:
        Seconds since midnight (UTC).
    action:
        Action code, see ``docs/configurations.md`` measurement modes.
    focuscode:
        Optional focus code to switch to before executing ``action``.
    """

    t: int
    action: int
    focuscode: int | None = None


__all__ = [
    "Buffer",
    "Config",
    "Firmware",
    "OVSItem",
    "ScheduleEntry",
]
