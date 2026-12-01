"""callisto/infrastructure/legacy.py

Aquisição contínua no padrão do daemon C original (``legacy/callisto.c``)
e gravação FITS canônica.

O receptor roda a máquina de estados (``S1``+``GE``) e envia amostras de
10 bits em 4 caracteres hexadecimais; o host converte para 8 bits
(``value >> 2``) e grava uma imagem FITS primária ``(tempo × frequência)``
em ``uint8`` (``BUNIT="digits"``) mais a tabela binária ``TIME/FREQUENCY``.
O HDF5 continua sendo gravado em dB pelo ``DataWriterEngine``.

A escrita roda em uma thread própria (fila), como o double buffer e a
thread de FITS do daemon original, para o laço serial nunca bloquear.

Copyright BINGO Collaboration
Last modified: 2026-12-01
"""

from __future__ import annotations

import datetime
import importlib
import queue
import threading
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from ..domain import Config, OVSItem
from .writers import DataWriterEngine


def _parse_coord(value: str) -> tuple[float, str]:
    """Converte ``"N,47.34"``/``"E,8.11"`` em ``(valor, código)``."""

    parts = [part.strip() for part in str(value or "").split(",")]
    if len(parts) < 2:
        return 0.0, ""
    code = parts[0][:1].upper()
    try:
        number = float(parts[1])
    except ValueError:
        return 0.0, code
    if code in {"S", "W"}:
        number = -abs(number)
    return number, code


class CanonicalFitsWriter:
    """Grava um arquivo FITS no formato do ``fits.c`` original."""

    def __init__(self, config: Config, logger: Callable[..., None]) -> None:
        self._config = config
        self._logger = logger

    def path_for(self, ts_us: int, focuscode: int) -> str:
        """Nome canônico ``<INSTRUME>_<YYYYMMDD>_<HHMMSS>_<focus>.fit``."""

        moment = datetime.datetime.fromtimestamp(
            ts_us / 1_000_000, tz=datetime.timezone.utc
        )
        name = (
            f"{self._config.instrument}_{moment:%Y%m%d}_{moment:%H%M%S}_"
            f"{int(focuscode):02d}.fit"
        )
        return str(Path(self._config.datadir) / name)

    def _header(
        self,
        nsweeps: int,
        nchan: int,
        channels: Sequence[float],
        t_start_us: int,
        dt_s: float,
        focuscode: int,
        agclevel: int,
    ):
        fits = importlib.import_module("astropy.io.fits")
        start = datetime.datetime.fromtimestamp(
            t_start_us / 1_000_000, tz=datetime.timezone.utc
        )
        end = start + datetime.timedelta(seconds=nsweeps * dt_s)
        lat, lat_code = _parse_coord(self._config.latitude)
        lon, lon_code = _parse_coord(self._config.longitude)

        hdr = fits.Header()
        hdr.add_comment("Warning: the value of CDELT1 may be rounded!")
        hdr.add_comment("Warning: the frequency axis may not be regular!")
        hdr.add_comment("Warning: the value of CDELT2 may be rounded!")
        hdr["DATE"] = start.strftime("%Y-%m-%d")
        hdr["CONTENT"] = (
            f"{start:%Y/%m/%d}  Radio flux density, e-CALLISTO "
            f"({self._config.instrument})"
        )
        hdr["ORIGIN"] = str(self._config.origin or "")
        hdr["TELESCOP"] = "Radio Spectrometer"
        hdr["INSTRUME"] = str(self._config.instrument)
        hdr["OBJECT"] = "Sun"
        hdr["DATE-OBS"] = start.strftime("%Y/%m/%d")
        hdr["TIME-OBS"] = (
            start.strftime("%H:%M:%S.") + f"{(t_start_us // 1000) % 1000:03d}"
        )
        hdr["DATE-END"] = end.strftime("%Y/%m/%d")
        hdr["TIME-END"] = end.strftime("%H:%M:%S")
        hdr["BZERO"] = 0.0
        hdr["BSCALE"] = 1.0
        hdr["BUNIT"] = "digits"
        hdr["CRVAL1"] = float(start.hour * 3600 + start.minute * 60 + start.second)
        hdr["CRPIX1"] = 0
        hdr["CTYPE1"] = "Time [UT]"
        hdr["CDELT1"] = float(dt_s)
        hdr["CRVAL2"] = float(nchan)
        hdr["CRPIX2"] = 0
        hdr["CTYPE2"] = "Frequency [MHz]"
        hdr["CDELT2"] = -1.0
        hdr["OBS_LAT"] = float(abs(lat))
        hdr["OBS_LAC"] = lat_code or "N"
        hdr["OBS_LON"] = float(abs(lon))
        hdr["OBS_LOC"] = lon_code or "E"
        hdr["OBS_ALT"] = float(self._config.height or 0.0)
        hdr["FRQFILE"] = Path(str(self._config.frqfile or "")).name
        hdr["PWM_VAL"] = int(agclevel)
        return hdr, fits

    def write(
        self,
        sweeps: Sequence[bytes],
        channels: Sequence[float],
        t_start_us: int,
        dt_s: float,
        focuscode: int,
        agclevel: int,
    ) -> str | None:
        """Grava a imagem primária e a tabela ``TIME/FREQUENCY``."""

        np = importlib.import_module("numpy")
        if not sweeps:
            return None
        nchan = int(len(channels))
        if nchan <= 0:
            return None
        rows: list[bytes] = []
        for sweep in sweeps:
            if len(sweep) >= nchan:
                rows.append(bytes(sweep[:nchan]))
        if not rows:
            return None
        data = np.frombuffer(b"".join(rows), dtype=np.uint8).reshape(-1, nchan)
        nsweeps = int(data.shape[0])
        # A imagem FITS é transposta e espelhada em frequência, como no
        # fits.c original: image[y, x] = data[x, nchan-1-y].
        image = np.ascontiguousarray(data[:, ::-1].T)
        # O fits.c original cria a tabela com nrows=0 e grava TIME com
        # ``image_w`` valores e FREQUENCY com ``image_h`` valores; o FITSIO
        # estende a tabela para o maior comprimento. Reproduzimos a mesma
        # tabela retangular, preenchendo o restante com zero.
        nrows = max(nsweeps, nchan)
        time_col = np.zeros(nrows, dtype="f8")
        time_col[:nsweeps] = np.arange(nsweeps, dtype="f8") * float(dt_s)
        freq_col = np.zeros(nrows, dtype="f8")
        freq_col[:nchan] = np.asarray(list(channels)[::-1], dtype="f8")

        hdr, fits = self._header(
            nsweeps, nchan, channels, t_start_us, dt_s, focuscode, agclevel
        )
        hdr["DATAMIN"] = int(image.min()) if image.size else 0
        hdr["DATAMAX"] = int(image.max()) if image.size else 0
        primary = fits.PrimaryHDU(data=image, header=hdr)
        table = fits.BinTableHDU.from_columns(
            [
                fits.Column(name="TIME", format="D", array=time_col),
                fits.Column(name="FREQUENCY", format="D", array=freq_col),
            ]
        )
        for key in ("TSCAL1", "TSCAL2"):
            table.header[key] = 1.0
        for key in ("TZERO1", "TZERO2"):
            table.header[key] = 0.0

        path = self.path_for(t_start_us, focuscode)
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        fits.HDUList([primary, table]).writeto(path, overwrite=True)
        self._logger(2, "FITS canônico gravado: %s (%d x %d)", path, nsweeps, nchan)
        return path


class LegacyWriterEngine:
    """Escrita desacoplada do modo contínuo canônico.

    O laço de aquisição só enfileira varreduras; uma thread converte para
    dB (HDF5) e acumula o buffer FITS canônico. A rotação é por
    ``filetime × pixel_rate`` amostras, como no daemon original.
    """

    def __init__(
        self,
        config: Config,
        get_channel_frequencies: Callable[[], list[float]],
        utc_iso_from_us: Callable[[int], str],
        logger: Callable[..., None],
    ) -> None:
        self._config = config
        self._get_channels = get_channel_frequencies
        self._utc_iso_from_us = utc_iso_from_us
        self._logger = logger
        self._fits = CanonicalFitsWriter(config, logger)
        self._hdf5: DataWriterEngine | None = None
        self._hdf5_cfg: Config | None = None
        self._queue: queue.Queue[Any] = queue.Queue(maxsize=64)
        self._thread: threading.Thread | None = None
        self._closed = True
        self._sweeps: list[bytes] = []
        self._sweeps_start_us = 0
        self._sweeps_per_file = 1
        self._pixel_rate = 1
        self._focuscode = 0
        self._agclevel = 0
        self._rotate_hdf5 = False

    # --- compatibilidade com a API do DataWriterEngine -------------------

    def set_rf_state(
        self, focuscode: int | None = None, agclevel: int | None = None
    ) -> None:
        """Atualiza o estado efetivo da cadeia de RF."""

        if focuscode is not None:
            self._focuscode = int(focuscode)
        if agclevel is not None:
            self._agclevel = int(agclevel)
        if self._hdf5 is not None:
            self._hdf5.set_rf_state(focuscode=focuscode, agclevel=agclevel)

    def hdf5_init(self) -> bool:
        """Garante o backend HDF5 (usado pelo OVS)."""

        self._ensure_hdf5()
        return self._hdf5 is not None and self._hdf5.hdf5_init()

    def save_overview_hdf5(
        self,
        points: list[OVSItem],
        ts_epoch: int,
        t_start_epoch: int | None = None,
    ) -> None:
        """Delega o OVS ao motor HDF5 corrente."""

        self._ensure_hdf5()
        if self._hdf5 is not None:
            self._hdf5.save_overview_hdf5(points, ts_epoch, t_start_epoch)

    def write_data_buffer(self, buf_bytes: bytes, ts_us: int) -> None:
        """Compatibilidade: enfileira uma varredura."""

        self.submit(buf_bytes, ts_us)

    # --- ciclo de vida ----------------------------------------------------

    def _ensure_hdf5(self) -> None:
        """Cria/atualiza o motor HDF5 (sempre em dB e sem rotação própria)."""

        if self._hdf5 is None:
            self._hdf5_cfg = self._config.model_copy(
                update={"output_format": "hdf5", "filetime": 0}
            )
            self._hdf5 = DataWriterEngine(
                config=self._hdf5_cfg,
                get_channel_frequencies=self._get_channels,
                utc_iso_from_us=self._utc_iso_from_us,
                logger=self._logger,
            )
            # O estado de RF chega antes do motor existir (o pipeline aplica
            # o focuscode da etapa e so depois o primeiro OVS cria o HDF5).
            self._hdf5.set_rf_state(
                focuscode=self._focuscode, agclevel=self._agclevel
            )
        elif self._hdf5_cfg is not None:
            # O pipeline troca prefixo/saída entre etapas.
            self._hdf5_cfg.file_prefix = self._config.file_prefix
            self._hdf5_cfg.datadir = self._config.datadir
            self._hdf5_cfg.ovsdir = self._config.ovsdir
            self._hdf5_cfg.unified_hdf5 = self._config.unified_hdf5
            self._hdf5_cfg.hdf5_flush_every = self._config.hdf5_flush_every

    def start_run(
        self,
        ts_us: int,
        focuscode: int | None = None,
        agclevel: int | None = None,
        pixel_rate: int | None = None,
    ) -> None:
        """Prepara o buffer FITS e retoma o HDF5 corrente."""

        if focuscode is not None:
            self._focuscode = int(focuscode)
        if agclevel is not None:
            self._agclevel = int(agclevel)
        if pixel_rate is not None:
            self._pixel_rate = max(1, int(pixel_rate))
        nchan = max(1, len(self._get_channels()) or int(self._config.nchannels or 1))
        # ``filetime=0`` (modo batch) significa um arquivo por etapa, sem
        # rotação — o mesmo critério do motor HDF5 (_filetime_s()).
        filetime = max(0, int(getattr(self._config, "filetime", 60) or 0))
        self._sweeps_per_file = (
            max(1, (filetime * self._pixel_rate) // nchan) if filetime > 0 else 0
        )
        self._sweeps = []
        self._sweeps_start_us = int(ts_us)
        self._rotate_hdf5 = False
        self._ensure_hdf5()
        if self._hdf5 is not None:
            self._hdf5.start_run(ts_us)
        self._closed = False
        self._thread = threading.Thread(
            target=self._worker, name="callisto-legacy-writer", daemon=True
        )
        self._thread.start()

    def submit(self, sweep: bytes, ts_us: int) -> None:
        """Enfileira uma varredura para a thread de escrita."""

        if not sweep or self._closed:
            return
        self._queue.put((bytes(sweep), int(ts_us)))

    def close_run(self) -> None:
        """Descarrega o buffer parcial e encerra a thread."""

        if self._closed:
            return
        self._closed = True
        self._queue.put(None)
        if self._thread is not None:
            self._thread.join(timeout=60.0)
            self._thread = None
        self._flush_fits()
        if self._hdf5 is not None:
            self._hdf5.close_run()

    # --- thread de escrita ------------------------------------------------

    def _worker(self) -> None:
        while True:
            item = self._queue.get()
            if item is None:
                break
            sweep, ts_us = item
            try:
                self._handle(sweep, ts_us)
            except Exception as exc:  # pragma: no cover - defensivo
                self._logger(0, "Legacy writer failed: %s", exc)

    def _handle(self, sweep: bytes, ts_us: int) -> None:
        if self._rotate_hdf5 and self._hdf5 is not None:
            self._hdf5.rotate_hdf5(ts_us)
            self._rotate_hdf5 = False
        if self._hdf5 is not None:
            self._hdf5.write_data_buffer(sweep, ts_us)
        if not self._sweeps:
            self._sweeps_start_us = int(ts_us)
        self._sweeps.append(bytes(sweep))
        if self._sweeps_per_file and len(self._sweeps) >= self._sweeps_per_file:
            self._flush_fits()
            self._rotate_hdf5 = True

    def _flush_fits(self) -> None:
        if not self._sweeps:
            return
        sweeps, self._sweeps = self._sweeps, []
        if not int(getattr(self._config, "fitsenable", 1) or 0):
            return
        nchan = max(1, len(self._get_channels()) or int(self._config.nchannels or 1))
        dt_s = nchan / float(self._pixel_rate)
        try:
            self._fits.write(
                sweeps,
                self._get_channels(),
                self._sweeps_start_us,
                dt_s,
                self._focuscode,
                self._agclevel,
            )
        except Exception as exc:  # pragma: no cover - defensivo
            self._logger(0, "Canonical FITS write failed: %s", exc)


__all__ = ["CanonicalFitsWriter", "LegacyWriterEngine"]
