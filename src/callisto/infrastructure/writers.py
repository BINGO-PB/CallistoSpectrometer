"""callisto/infrastructure/writers.py

FITS/HDF5 data writers and spectral overview persistence.

This module contains the concrete file/ZeroMQ side effects, keeping
higher layers free from I/O details.

Copyright BINGO Collaboration
Last modified: 2026-02-24
"""

from __future__ import annotations

import datetime
import importlib
import json
import os
from collections.abc import Callable
from typing import Any

from ..domain import Config, OVSItem
from ..domain.power import POWER_UNIT, PowerScale

#: dtype dos dados de ``beam_0/band_0`` no HDF5 (dB, 32 bits).
BAND0_DTYPE = "f4"

#: dtype dos dados de ``beam_0/band_1`` no HDF5 (dB, 32 bits).
BAND1_DTYPE = "f4"


class DataWriterEngine:
    """Encapsulate output file rotation and metadata handling."""

    def __init__(
        self,
        config: Config,
        get_channel_frequencies: Callable[[], list[float]],
        utc_iso_from_us: Callable[[int], str],
        logger: Callable[..., None],
    ) -> None:
        self._config = config
        self._get_channel_frequencies = get_channel_frequencies
        self._utc_iso_from_us = utc_iso_from_us
        self._logger = logger

        self._astropy_fits: Any = None
        self._h5py: Any = None

        self._fits_current_path: str | None = None
        self._fits_current_start = 0
        self._fits_seq = 0

        self._hdf5_current_path: str | None = None
        self._hdf5_current_start = 0
        # Buffers para gravação em blocos (band_0).
        self._hdf5_pending: list[Any] = []
        self._hdf5_pending_times: list[float] = []
        self._hdf5_pending_focus: list[int] = []
        self._hdf5_pending_agc: list[int] = []
        self._hdf5_run_started = False

        # Prefixo que identifica o arquivo corrente (ver ``_sync_prefix``).
        self._active_prefix: str | None = None

        self._ovs_hdf5_current_path: str | None = None
        self._ovs_hdf5_current_start = 0
        self._ovs_hdf5_seq = 0

        # Header/attribute templates loaded lazily from JSON docs.
        self._fits_header_template: dict[str, Any] | None = None
        self._hdf5_attrs_template: dict[str, Any] | None = None

        # Escala de potência (dígitos do ADC -> dB).
        self._power = PowerScale.from_config(config)

        # Estado efetivo da cadeia de RF (o pipeline troca o ``fs`` sem
        # alterar o ``callisto.cfg``; cada varredura é rotulada com ele).
        self._focuscode_active = int(getattr(config, "focuscode", 0) or 0)
        self._agclevel_active = int(getattr(config, "agclevel", 0) or 0)

        self._zmq_pub: Any = None
        self._zmq_enabled = False
        self._zmq_setup()

    def _zmq_setup(self) -> None:
        endpoint = (getattr(self._config, "zmq_pub_endpoint", "") or "").strip()
        if not endpoint:
            endpoint = (os.environ.get("CALLISTO_ZMQ_PUB_ENDPOINT") or "").strip()
        if not endpoint:
            return

        bind = getattr(self._config, "zmq_pub_bind", True)
        topic = getattr(self._config, "zmq_pub_topic", "callisto")
        hwm = getattr(self._config, "zmq_pub_hwm", 10)

        try:
            from .zmq_pub import ZmqPublisher

            pub = ZmqPublisher(
                endpoint=endpoint, bind=bool(bind), topic=str(topic), hwm=int(hwm)
            )
            if not pub.start():
                self._logger(
                    1,
                    "ZMQ publisher disabled (%s)",
                    pub.last_error or "pyzmq missing or bind/connect failed",
                )
                return
            self._zmq_pub = pub
            self._zmq_enabled = True
            self._logger(2, "ZMQ publisher enabled: endpoint=%s", endpoint)
        except Exception as e:  # pragma: no cover - defensive
            self._logger(1, "ZMQ publisher init failed: %s", e)
            self._zmq_pub = None
            self._zmq_enabled = False

    @staticmethod
    def normalized_output_format(value: str) -> str:
        v = (value or "fits").strip().lower()
        if v in ("both", "fits+hdf5", "fits,hdf5"):
            return "both"
        if v in ("hdf5", "h5"):
            return "hdf5"
        return "fits"

    def set_rf_state(
        self, focuscode: int | None = None, agclevel: int | None = None
    ) -> None:
        """Registra o estado efetivo da cadeia de RF para os próximos dados.

        O pipeline troca o ``focuscode`` com ``fsxy`` (``set_focus_code``) sem
        alterar o ``callisto.cfg``; o writer grava o valor efetivo em cada
        varredura para que ``SKY``/``COLD``/``WARM``/``HOT`` não se misturem.
        """

        if focuscode is not None:
            self._focuscode_active = int(focuscode)
        if agclevel is not None:
            self._agclevel_active = int(agclevel)

    def fits_init(self) -> bool:
        try:
            from astropy.io import fits as _fits

            self._astropy_fits = _fits
            self._logger(2, "FITS backend loaded: astropy=%s", _fits.__name__)
            return True
        except Exception as e:  # pragma: no cover - depends on env
            self._logger(0, "FITS dependency missing or invalid (astropy): %s", e)
            return False

    def hdf5_init(self) -> bool:
        try:
            import h5py as _h5

            self._h5py = _h5
            self._logger(2, "HDF5 backend loaded: h5py=%s", _h5.__name__)
            return True
        except Exception as e:  # pragma: no cover - depends on env
            self._logger(0, "HDF5 dependency missing or invalid (h5py): %s", e)
            return False

    def _file_prefix(self) -> str:
        """Prefixo dos arquivos (``[file_prefix]``, default ``CALLISTO_``)."""

        prefix = str(getattr(self._config, "file_prefix", "") or "CALLISTO_")
        return prefix

    def _filetime_s(self) -> int:
        """Período de rotação por tempo; ``<= 0`` desliga a rotação."""

        try:
            return int(getattr(self._config, "filetime", 0) or 0)
        except (TypeError, ValueError):  # pragma: no cover - defensive
            return 0

    def _sync_prefix(self) -> None:
        """Reinicia os caminhos quando o prefixo dos arquivos muda."""

        prefix = self._file_prefix()
        if self._active_prefix is not None and prefix != self._active_prefix:
            self._logger(
                1,
                "Prefixo '%s' -> '%s': os proximos dados vao para um arquivo novo",
                self._active_prefix,
                prefix,
            )
            self._fits_current_path = None
            self._fits_current_start = 0
            self._hdf5_current_path = None
            self._hdf5_current_start = 0
            self._ovs_hdf5_current_path = None
            self._ovs_hdf5_current_start = 0
        self._active_prefix = prefix

    def _fits_new_path(self, ts_us: int) -> str:
        dt = datetime.datetime.fromtimestamp(
            ts_us / 1_000_000, tz=datetime.timezone.utc
        )
        stamp = dt.strftime("%Y%m%d_%H%M%S")
        name = f"{self._file_prefix()}{self._config.instrument}_{stamp}.fits"
        return os.path.join(self._config.datadir, name)

    def _hdf5_new_path(self, ts_us: int) -> str:
        dt = datetime.datetime.fromtimestamp(
            ts_us / 1_000_000, tz=datetime.timezone.utc
        )
        stamp = dt.strftime("%Y%m%d_%H%M%S")
        name = f"{self._file_prefix()}{self._config.instrument}_{stamp}.h5"
        return os.path.join(self._config.datadir, name)

    def _hdf5_rotate_if_needed(self, ts_us: int) -> None:
        if self._hdf5_current_path is None or self._hdf5_current_start <= 0:
            self._hdf5_current_start = ts_us
            self._hdf5_current_path = self._hdf5_new_path(ts_us)
            return

        filetime = self._filetime_s()
        if filetime <= 0:
            return  # rotação desligada: um arquivo por prefixo
        elapsed = (ts_us - self._hdf5_current_start) / 1_000_000
        if elapsed >= filetime:
            self._hdf5_current_start = ts_us
            self._hdf5_current_path = self._hdf5_new_path(ts_us)

    @staticmethod
    def _docs_candidates(filename: str) -> list[str]:
        """Candidate paths for the JSON templates shipped under ``docs/``.

        Depending on the installation the templates may live inside the
        package (``callisto/docs``), in the repository root (``src``
        layout) or under the current working directory.
        """

        package_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        repo_root = os.path.dirname(os.path.dirname(package_dir))
        return [
            os.path.join(package_dir, "docs", filename),
            os.path.join(repo_root, "docs", filename),
            os.path.join(os.getcwd(), "docs", filename),
        ]

    def _load_docs_json(self, filename: str, label: str) -> dict:
        """Load a JSON template from the first readable ``docs`` candidate."""

        last_error: Exception | None = None
        for path in self._docs_candidates(filename):
            try:
                with open(path, encoding="utf-8") as fh:
                    return json.load(fh)
            except Exception as exc:  # pragma: no cover - depends on FS
                last_error = exc
        self._logger(1, "Failed to load %s: %s", label, last_error)
        return {}

    def _fits_prepare_header(self, ts_us: int, end_ts_us: int):
        """Build a FITS header using ``docs/fitsheader.json`` as template.

        The JSON file captures the canonical legacy header. Values
        that depend on runtime context (timestamps, instrument,
        samplerate, etc.) are overridden from the configuration and
        current buffer timestamps.
        """

        assert self._astropy_fits is not None

        if self._fits_header_template is None:
            self._fits_header_template = self._load_docs_json(
                "fitsheader.json", "FITS header template"
            )

        tpl = dict(self._fits_header_template or {})
        hdr = self._astropy_fits.Header()

        # Start with template values.
        for key, value in tpl.items():
            if key == "COMMENT" and isinstance(value, list):
                for line in value:
                    hdr.add_comment(str(line))
            elif key == "HISTORY" and isinstance(value, list):
                for line in value:
                    hdr.add_history(str(line))
            else:
                if key in {"SIMPLE", "EXTEND"}:
                    hdr[key] = bool(value)
                else:
                    hdr[key] = value

        # Runtime overrides that must reflect actual observation.
        hdr["INSTRUME"] = str(self._config.instrument)
        hdr["DATE-OBS"] = self._utc_iso_from_us(ts_us).split("T")[0]
        hdr["TIME-OBS"] = self._utc_iso_from_us(ts_us).split("T")[1].rstrip("Z")
        hdr["DATE-END"] = self._utc_iso_from_us(end_ts_us).split("T")[0]
        hdr["TIME-END"] = self._utc_iso_from_us(end_ts_us).split("T")[1].rstrip("Z")
        hdr["SAMPRATE"] = int(self._config.samplerate)
        hdr["NCHAN"] = int(self._config.nchannels)
        hdr["FOCUSCOD"] = int(self._focuscode_active)
        hdr["AGCLEVEL"] = int(self._agclevel_active)
        hdr["CHGPUMP"] = int(self._config.chargepump)
        hdr["CLOCKSRC"] = int(self._config.clocksource)

        # Observatory/location information when available in config.
        try:
            if getattr(self._config, "height", None) is not None:
                hdr["OBS_ALT"] = float(self._config.height)
        except Exception:  # pragma: no cover - defensive
            pass
        for key, hdr_key in (("origin", "ORIGIN"), ("titlecomment", "CONTENT")):
            val = getattr(self._config, key, "")
            if val:
                # ``CONTENT`` (7 caracteres) já existe no template FITS; usar
                # ``TITLECOMMENT`` geraria um card HIERARCH e um aviso do
                # astropy (nomes de keyword são limitados a 8 caracteres).
                hdr[hdr_key] = str(val)

        # Frequency file and AGC level names consistent with template.
        if getattr(self._config, "frqfile", ""):
            hdr["FRQFILE"] = str(self._config.frqfile)
        hdr["PWM_VAL"] = int(self._agclevel_active)

        return hdr

    def _hdf5_prepare_attrs(self, ts_us: int) -> dict:
        """Prepare top-level HDF5 attributes based on JSON template."""

        if self._hdf5_attrs_template is None:
            self._hdf5_attrs_template = self._load_docs_json(
                "hdf5atrrbs.json", "HDF5 attrs template"
            )

        tpl = dict(self._hdf5_attrs_template.get("file_level_attributes", {}))

        tpl["INSTRUME"] = str(self._config.instrument)
        tpl["DATE-OBS"] = self._utc_iso_from_us(ts_us)
        tpl["SAMPRATE"] = int(self._config.samplerate)
        tpl["NCHAN"] = int(self._config.nchannels)
        tpl["FOCUSCOD"] = int(self._focuscode_active)
        tpl["AGCLEVEL"] = int(self._agclevel_active)
        tpl["CHGPUMP"] = int(self._config.chargepump)
        tpl["CLOCKSRC"] = int(self._config.clocksource)

        return tpl

    def _hdf5_prepare_overview_attrs(self, ts_us: int) -> dict:
        if self._hdf5_attrs_template is None:
            self._hdf5_attrs_template = self._load_docs_json(
                "hdf5atrrbs.json", "HDF5 attrs template"
            )

        tpl = dict(self._hdf5_attrs_template.get("overview_file_attributes", {}))
        tpl["INSTRUME"] = str(self._config.instrument)
        tpl["DATE-OBS"] = self._utc_iso_from_us(ts_us)
        tpl["FOCUSCOD"] = int(self._focuscode_active)
        tpl["AGCLEVEL"] = int(self._agclevel_active)
        tpl["CLOCKSRC"] = int(self._config.clocksource)
        tpl["FILETIME"] = int(self._config.filetime)
        return tpl

    def _fits_rotate_if_needed(self, ts_us: int) -> None:
        if self._fits_current_path is None or self._fits_current_start <= 0:
            self._fits_current_start = ts_us
            self._fits_current_path = self._fits_new_path(ts_us)
            return

        filetime = self._filetime_s()
        if filetime <= 0:
            return  # rotação desligada: um arquivo por prefixo
        elapsed = (ts_us - self._fits_current_start) / 1_000_000
        if elapsed >= filetime:
            self._fits_current_start = ts_us
            self._fits_current_path = self._fits_new_path(ts_us)

    def _build_matrix_and_axes(
        self,
        buf_bytes: bytes,
        ts_us: int,
        timestamps_us=None,
    ):
        np = importlib.import_module("numpy")
        raw = np.frombuffer(buf_bytes, dtype=np.uint8)

        channel_frequencies_mhz = self._get_channel_frequencies()
        if channel_frequencies_mhz:
            nchan = max(1, len(channel_frequencies_mhz))
        else:
            nchan = max(1, int(self._config.nchannels))
        if raw.size < nchan:
            matrix = raw.reshape(1, raw.size)
        else:
            nsweeps = raw.size // nchan
            trimmed = raw[: nsweeps * nchan]
            matrix = trimmed.reshape(nsweeps, nchan)

        used_nchan = int(matrix.shape[1]) if matrix.ndim == 2 else int(raw.size)

        freqs = []
        for i in range(used_nchan):
            i_ok = i < len(channel_frequencies_mhz)
            freqs.append(float(channel_frequencies_mhz[i]) if i_ok else float(i))

        nsweeps = int(matrix.shape[0]) if matrix.ndim == 2 else 1
        # Um buffer pode reunir N varreduras (ex.: ``hw_make_products``). Sem
        # timestamps medidos, a cadência é nominal (``samplerate``); quando o
        # chamador os fornece, cada linha recebe o seu instante real.
        explicit = list(timestamps_us) if timestamps_us is not None else []
        if len(explicit) == nsweeps:
            values = [int(value) for value in explicit]
        else:
            step_us = int(1_000_000 / max(1, int(self._config.samplerate)))
            values = [int(ts_us) + i * step_us for i in range(nsweeps)]
        stamps = np.array(values, dtype=np.int64)
        timestamps_iso = np.array(
            [self._utc_iso_from_us(int(t)) for t in stamps], dtype="S32"
        )

        return matrix, np.array(freqs, dtype=np.float64), stamps, timestamps_iso

    def _raw_to_db(self, matrix):
        """Converte dígitos do ADC em dB usando a escala de potência."""

        np = importlib.import_module("numpy")
        return np.asarray(self._power.apply(matrix.astype(np.float32)), dtype="f4")

    def _power_header_cards(self) -> dict[str, float | str]:
        """Cards que documentam a conversão dígitos -> dB no FITS."""

        cards: dict[str, float | str] = {
            "BUNIT": POWER_UNIT,
            "DETSENS": float(self._config.detector_sens),
            "ADCMV": float(getattr(self._config, "adc_mv_per_count", 10.0)),
            "POWOFFS": float(getattr(self._config, "power_offset_db", 0.0) or 0.0),
            "DBPERCNT": round(self._power.db_per_count, 6),
        }
        return cards

    def _fits_write_buffer(
        self, buf_bytes: bytes, ts_us: int, timestamps_us=None
    ) -> None:
        if not buf_bytes:
            return

        self._fits_rotate_if_needed(ts_us)
        os.makedirs(self._config.datadir, exist_ok=True)

        matrix, freqs, stamps_us, timestamps_iso = self._build_matrix_and_axes(
            buf_bytes, ts_us, timestamps_us
        )
        matrix = self._raw_to_db(matrix)
        end_ts_us = int(stamps_us[-1]) if stamps_us.size else int(ts_us)

        path = self._fits_current_path
        if path is None:  # pragma: no cover - defensive
            self._logger(0, "No FITS path available; dropping buffer", None)
            return
        extname = f"DATA{self._fits_seq:05d}"
        freq_ext = f"FREQ{self._fits_seq:05d}"
        time_ext = f"TIME{self._fits_seq:05d}"
        self._fits_seq += 1
        hdr = self._fits_prepare_header(ts_us, end_ts_us)
        hdr["EXTNAME"] = extname
        # Os dados vão em dB (float32): atualiza unidade e faixa efetiva.
        for key, value in self._power_header_cards().items():
            hdr[key] = value
        hdr["DATAMIN"] = float(matrix.min()) if matrix.size else 0.0
        hdr["DATAMAX"] = float(matrix.max()) if matrix.size else 0.0

        freq_hdu = self._astropy_fits.BinTableHDU.from_columns(
            [
                self._astropy_fits.Column(
                    name="CHANNEL", format="J", array=list(range(1, len(freqs) + 1))
                ),
                self._astropy_fits.Column(
                    name="FREQUENCY_MHZ", format="D", array=freqs
                ),
            ],
            name=freq_ext,
        )

        time_hdu = self._astropy_fits.BinTableHDU.from_columns(
            [
                self._astropy_fits.Column(
                    name="SWEEP", format="J", array=list(range(len(stamps_us)))
                ),
                self._astropy_fits.Column(name="UNIX_US", format="K", array=stamps_us),
                self._astropy_fits.Column(
                    name="UTC_ISO", format="32A", array=timestamps_iso
                ),
            ],
            name=time_ext,
        )

        if not os.path.exists(path):
            hdu = self._astropy_fits.PrimaryHDU(data=matrix, header=hdr)
            hdul = self._astropy_fits.HDUList([hdu, freq_hdu, time_hdu])
            hdul.writeto(path, overwrite=True)
        else:
            hdu = self._astropy_fits.ImageHDU(data=matrix, header=hdr, name=extname)
            with self._astropy_fits.open(path, mode="append", memmap=False) as hdul:
                hdul.append(hdu)
                hdul.append(freq_hdu)
                hdul.append(time_hdu)
                hdul.flush()

    def _ensure_astronomy(self, h5f, band: str, nchan: int, dtype: str, freqs):
        """Garante ``beam_0/<band>/astronomy_data/{data,frequency,time}``."""

        np = importlib.import_module("numpy")
        grp = h5f.require_group(f"beam_0/{band}/astronomy_data")
        if "data" in grp:
            # Um arquivo gerado por versão anterior (digits, uint8) não aceita
            # o append em dB: avisa e deixa o chamador pular a gravação.
            have = grp["data"].dtype
            want = np.dtype(dtype)
            if have != want or int(grp["data"].shape[1]) != int(nchan):
                self._logger(
                    0,
                    "HDF5 %s incompatível (data %s x %d canais; esperado %s x %d); "
                    "append ignorado",
                    band,
                    have,
                    int(grp["data"].shape[1]),
                    want,
                    int(nchan),
                )
                return None
        else:
            grp.create_dataset(
                "data",
                shape=(0, nchan),
                maxshape=(None, nchan),
                dtype=dtype,
                chunks=(1, nchan),
            )
        if "frequency" not in grp:
            if freqs is None or len(freqs) == 0:
                values = [float(v) for v in range(nchan)]
            else:
                values = [float(v) for v in freqs]
            grp.create_dataset("frequency", data=np.asarray(values, dtype="f8"))
        if "time" not in grp:
            grp.create_dataset(
                "time",
                shape=(0,),
                maxshape=(None,),
                dtype="f8",
                chunks=(1024,),
            )
        self._ensure_row_metadata(grp, int(grp["data"].shape[0]))
        grp.attrs.setdefault("BAND", band)
        grp.attrs.setdefault("NCHAN", int(nchan))
        grp.attrs.setdefault("TIME_UNIT", "unix_s")
        grp.attrs.setdefault("BUNIT", POWER_UNIT)
        return grp

    def _ensure_row_metadata(self, grp, rows: int) -> None:
        """Garante as colunas por varredura ``focuscode``/``agclevel``/``t_start``.

        Arquivos criados antes destas colunas recebem estado desconhecido
        (``-1``) e o próprio ``time`` como ``t_start``; nada é perdido.
        """

        np = importlib.import_module("numpy")
        known = min(rows, int(grp["time"].shape[0]))
        for name, dtype, fill in (
            ("focuscode", "i2", -1),
            ("agclevel", "i2", -1),
            ("t_start", "f8", float("nan")),
        ):
            if name not in grp:
                ds = grp.create_dataset(
                    name,
                    shape=(rows,),
                    maxshape=(None,),
                    dtype=dtype,
                    chunks=(1024,),
                )
                if rows and name == "t_start":
                    ds[:] = float("nan")
                    if known:
                        ds[:known] = np.asarray(grp["time"][:known], dtype="f8")
                elif rows:
                    ds[:] = fill
                continue
            ds = grp[name]
            if int(ds.shape[0]) != rows:
                ds.resize((rows,))

    def _append_rows(
        self,
        grp,
        rows,
        times,
        focuscode: list[int] | None = None,
        agclevel: list[int] | None = None,
        t_start=None,
    ) -> int:
        """Faz append de *rows*, *times* e do estado de RF de cada varredura."""

        data = grp["data"]
        time_ds = grp["time"]
        n0 = int(data.shape[0])
        n = int(rows.shape[0])
        if n <= 0:
            return n0
        data.resize((n0 + n, data.shape[1]))
        data[n0 : n0 + n, :] = rows
        time_ds.resize((n0 + n,))
        time_ds[n0 : n0 + n] = times
        self._append_column(grp, "focuscode", focuscode, n0, n, self._focuscode_active)
        self._append_column(grp, "agclevel", agclevel, n0, n, self._agclevel_active)
        self._append_column(grp, "t_start", t_start, n0, n, times)
        if n0 == 0:
            grp.attrs.setdefault("T_START", float(times[0]))
        grp.attrs["SWEEPS_COMMITTED"] = n0 + n
        return n0 + n

    def _append_column(self, grp, name: str, values, n0: int, n: int, default) -> None:
        """Append de uma coluna por varredura, aceitando escalar ou lista."""

        np = importlib.import_module("numpy")
        ds = grp[name]
        if int(ds.shape[0]) != n0:
            ds.resize((n0,))
        ds.resize((n0 + n,))
        if values is None:
            values = default
        if np.isscalar(values):
            ds[n0 : n0 + n] = values
            return
        array = np.asarray(values, dtype=ds.dtype)
        if array.size != n:
            array = np.full((n,), default, dtype=ds.dtype)
        ds[n0 : n0 + n] = array

    def _hdf5_attrs_ensure(self, h5f, ts_us: int) -> None:
        """Grava atributos de arquivo/nível superior uma única vez."""

        h5f.attrs.setdefault("LAYOUT", "beam_band")
        if "INSTRUME" in h5f.attrs:
            return
        for key, value in self._hdf5_prepare_attrs(ts_us).items():
            try:
                h5f.attrs[key] = value
            except Exception:  # pragma: no cover - defensive
                pass
        # Unidade dos dados e a conversão usada (dígitos do ADC -> dB).
        h5f.attrs["BUNIT"] = POWER_UNIT
        h5f.attrs["DB_PER_COUNT"] = round(self._power.db_per_count, 6)
        h5f.attrs["POWER_OFFSET_DB"] = round(self._power.offset_db, 6)
        h5f.attrs["DETECTOR_SENS"] = float(self._config.detector_sens)
        h5f.attrs["ADC_MV_PER_COUNT"] = float(
            getattr(self._config, "adc_mv_per_count", 10.0)
        )
        h5f.attrs["STATE"] = "open"
        h5f.attrs["CREATED_UTC"] = self._utc_iso_from_us(ts_us)

    def _hdf5_overview_attrs_ensure(
        self, h5f, ts_us: int, nchan: int, obs_us: int | None = None
    ) -> None:
        """Atributos de um arquivo HDF5 dedicado ao spectral overview.

        Diferente do arquivo unificado, ``NCHAN`` é o número de canais do OVS
        (e não o do programa de aquisição) e o template
        ``overview_file_attributes`` acrescenta ``TYPE`` e ``FILETIME``.
        """

        if "INSTRUME" in h5f.attrs:
            return
        for key, value in self._hdf5_prepare_overview_attrs(ts_us).items():
            try:
                h5f.attrs[key] = value
            except Exception:  # pragma: no cover - defensive
                pass
        if obs_us is not None:
            h5f.attrs["DATE-OBS"] = self._utc_iso_from_us(obs_us)
        h5f.attrs["LAYOUT"] = "beam_band"
        h5f.attrs["BUNIT"] = POWER_UNIT
        h5f.attrs["NCHAN"] = int(nchan)
        h5f.attrs["DB_PER_COUNT"] = round(self._power.db_per_count, 6)
        h5f.attrs["POWER_OFFSET_DB"] = round(self._power.offset_db, 6)
        h5f.attrs["DETECTOR_SENS"] = float(self._config.detector_sens)
        h5f.attrs["ADC_MV_PER_COUNT"] = float(
            getattr(self._config, "adc_mv_per_count", 10.0)
        )
        h5f.attrs["STATE"] = "open"
        h5f.attrs["CREATED_UTC"] = self._utc_iso_from_us(ts_us)

    def _mark_hdf5_closed(self, path: str | None, ts_us: int) -> None:
        """Marca um arquivo HDF5 como fechado (rotação/encerramento)."""

        if not path or self._h5py is None or not os.path.exists(path):
            return
        with self._h5py.File(path, "a", libver="latest") as h5f:
            h5f.attrs["STATE"] = "closed"
            h5f.attrs["CLOSED_UTC"] = self._utc_iso_from_us(ts_us)
            h5f.flush()

    def recover_astronomy(self, h5f) -> dict[str, int]:
        """Trunca caudas incompletas de um arquivo aberto após um crash."""

        np = importlib.import_module("numpy")
        recovered: dict[str, int] = {}
        for band in ("band_0", "band_1"):
            name = f"beam_0/{band}/astronomy_data"
            if name not in h5f:
                continue
            grp = h5f[name]
            data = grp["data"]
            time_ds = grp["time"]
            count = int(min(data.shape[0], time_ds.shape[0]))
            if data.shape[0] != count:
                data.resize((count, data.shape[1]))
            if time_ds.shape[0] != count:
                time_ds.resize((count,))
            self._truncate_row_metadata(grp, count)
            if count > 1:
                times = time_ds[:]
                # Trunca no primeiro ponto fora de ordem (cauda de crash).
                out_of_order = np.where(np.diff(times) <= 0)[0]
                keep = int(out_of_order[0]) + 1 if out_of_order.size else count
                if keep < count:
                    data.resize((keep, data.shape[1]))
                    time_ds.resize((keep,))
                    self._truncate_row_metadata(grp, keep)
                    count = keep
            grp.attrs["SWEEPS_COMMITTED"] = count
            recovered[band] = count
        return recovered

    def _truncate_row_metadata(self, grp, count: int) -> None:
        """Alinha as colunas por varredura ao número de linhas válidas."""

        for name in ("focuscode", "agclevel", "t_start"):
            if name in grp and int(grp[name].shape[0]) != count:
                grp[name].resize((count,))

    def start_run(self, ts_us: int) -> None:
        """Cria o arquivo HDF5 e a estrutura antes da primeira medida.

        O prefixo do arquivo é a chave da sessão: mantê-lo reaproveita o
        arquivo corrente (append); trocá-lo abre um arquivo novo.
        """

        self._sync_prefix()
        backend = self.normalized_output_format(self._config.output_format)
        if backend not in ("hdf5", "both"):
            return
        if self._h5py is None and not self.hdf5_init():
            return
        self._hdf5_rotate_if_needed(ts_us)
        path = self._hdf5_current_path
        if path is None:  # pragma: no cover - defensive
            return
        os.makedirs(self._config.datadir, exist_ok=True)
        freqs = self._get_channel_frequencies()
        nchan = max(1, len(freqs) if freqs else int(self._config.nchannels))
        with self._h5py.File(path, "a", libver="latest") as h5f:
            self._hdf5_attrs_ensure(h5f, ts_us)
            if h5f.attrs.get("STATE") == "closed":
                h5f.attrs["STATE"] = "open"
                if "CLOSED_UTC" in h5f.attrs:
                    del h5f.attrs["CLOSED_UTC"]
            if "beam_0/band_0/astronomy_data" not in h5f:
                self._ensure_astronomy(h5f, "band_0", nchan, BAND0_DTYPE, freqs)
            recovered = self.recover_astronomy(h5f)
            if recovered:
                self._logger(1, "HDF5 recovered bands: %s", recovered)
            h5f.flush()
        self._hdf5_run_started = True

    def flush_hdf5(self) -> None:
        """Grava o bloco pendente de ``band_0`` e faz flush do arquivo."""

        if not self._hdf5_pending:
            return
        np = importlib.import_module("numpy")
        rows = np.concatenate(self._hdf5_pending, axis=0)
        times = np.asarray(self._hdf5_pending_times, dtype="f8")
        focus = list(self._hdf5_pending_focus)
        agc = list(self._hdf5_pending_agc)
        self._hdf5_pending.clear()
        self._hdf5_pending_times.clear()
        self._hdf5_pending_focus.clear()
        self._hdf5_pending_agc.clear()
        if len(focus) != len(times):
            focus = [self._focuscode_active] * len(times)
        if len(agc) != len(times):
            agc = [self._agclevel_active] * len(times)

        first_us = int(times[0] * 1_000_000) if times.size else 0
        self._hdf5_rotate_if_needed(first_us)
        path = self._hdf5_current_path
        if path is None:  # pragma: no cover - defensive
            self._logger(0, "No HDF5 data path available; dropping block", None)
            return
        os.makedirs(self._config.datadir, exist_ok=True)
        freqs = self._get_channel_frequencies()
        with self._h5py.File(path, "a", libver="latest") as h5f:
            self._hdf5_attrs_ensure(h5f, first_us)
            grp = self._ensure_astronomy(
                h5f, "band_0", int(rows.shape[1]), BAND0_DTYPE, freqs
            )
            if grp is None:
                return
            self.recover_astronomy(h5f)
            self._append_rows(grp, rows, times, focus, agc, times)
            h5f.flush()

    def close_run(self) -> None:
        """Descarrega buffers e marca o arquivo como fechado."""

        backend = self.normalized_output_format(self._config.output_format)
        if backend in ("hdf5", "both"):
            self.flush_hdf5()
            path = self._hdf5_current_path
            if path is not None and os.path.exists(path):
                with self._h5py.File(path, "a", libver="latest") as h5f:
                    h5f.attrs["STATE"] = "closed"
                    h5f.attrs["CLOSED_UTC"] = self._utc_iso_from_us(
                        int(
                            datetime.datetime.now(datetime.timezone.utc).timestamp()
                            * 1_000_000
                        )
                    )
                    h5f.flush()
        if not self._unified_hdf5() and self._ovs_hdf5_current_path:
            self._mark_hdf5_closed(
                self._ovs_hdf5_current_path,
                int(
                    datetime.datetime.now(datetime.timezone.utc).timestamp() * 1_000_000
                ),
            )
        self._hdf5_run_started = False

    def rotate_hdf5(self, ts_us: int) -> None:
        """Fecha o arquivo corrente e abre o próximo (rotação por amostras)."""

        self.close_run()
        self._hdf5_current_path = None
        self._hdf5_current_start = 0
        self.start_run(ts_us)

    def _hdf5_write_buffer(
        self, buf_bytes: bytes, ts_us: int, timestamps_us=None
    ) -> None:
        """Acumula um buffer para gravação em blocos em ``beam_0/band_0``."""

        if not buf_bytes:
            return
        np = importlib.import_module("numpy")
        matrix, _freqs, stamps_us, _iso = self._build_matrix_and_axes(
            buf_bytes, ts_us, timestamps_us
        )
        times = np.asarray(stamps_us, dtype="f8") / 1_000_000.0
        nsweeps = int(matrix.shape[0])
        self._hdf5_pending.append(self._raw_to_db(matrix))
        self._hdf5_pending_times.extend(float(value) for value in times)
        self._hdf5_pending_focus.extend([self._focuscode_active] * nsweeps)
        self._hdf5_pending_agc.extend([self._agclevel_active] * nsweeps)
        every = max(1, int(getattr(self._config, "hdf5_flush_every", 10) or 10))
        if len(self._hdf5_pending) >= every:
            self.flush_hdf5()

    def write_data_buffer(
        self, buf_bytes: bytes, ts_us: int, timestamps_us=None
    ) -> None:
        if self._zmq_enabled and self._zmq_pub is not None and buf_bytes:
            try:
                matrix, freqs, stamps_z, _ = self._build_matrix_and_axes(
                    buf_bytes, ts_us, timestamps_us
                )
                self._zmq_pub.publish_frame(
                    instrument=self._config.instrument,
                    ts_us=ts_us,
                    samplerate=int(self._config.samplerate),
                    nchannels=int(self._config.nchannels),
                    matrix=matrix,
                    freqs_mhz=freqs,
                    timestamps_us=stamps_z,
                    extra_meta={
                        "filetime": int(self._config.filetime),
                        "output_format": str(self._config.output_format),
                        # o payload segue em dígitos brutos; os arquivos vão em dB
                        "unit": "counts",
                        "db_per_count": round(self._power.db_per_count, 6),
                        "power_offset_db": round(self._power.offset_db, 6),
                        "focuscode": int(self._focuscode_active),
                        "agclevel": int(self._agclevel_active),
                    },
                )
            except Exception as e:  # pragma: no cover - defensive
                self._logger(1, "ZMQ publish failed: %s", e)

        backend = self.normalized_output_format(self._config.output_format)
        if backend in ("fits", "both"):
            if self._astropy_fits is None and not self.fits_init():
                return
            self._fits_write_buffer(buf_bytes, ts_us, timestamps_us)
        if backend in ("hdf5", "both"):
            if self._h5py is None and not self.hdf5_init():
                return
            self._hdf5_write_buffer(buf_bytes, ts_us, timestamps_us)

    def _overview_hdf5_new_path(self, ts_us: int) -> str:
        dt = datetime.datetime.fromtimestamp(
            ts_us / 1_000_000, tz=datetime.timezone.utc
        )
        stamp = dt.strftime("%Y%m%d_%H%M%S")
        name = f"OVS_{self._config.instrument}_{stamp}.h5"
        return os.path.join(self._config.ovsdir, name)

    def _overview_hdf5_rotate_if_needed(self, ts_us: int) -> None:
        if self._ovs_hdf5_current_path is None or self._ovs_hdf5_current_start <= 0:
            self._ovs_hdf5_current_start = ts_us
            self._ovs_hdf5_current_path = self._overview_hdf5_new_path(ts_us)
            return

        filetime = self._filetime_s()
        if filetime <= 0:
            return  # rotação desligada: um arquivo por prefixo
        elapsed = (ts_us - self._ovs_hdf5_current_start) / 1_000_000
        if elapsed >= filetime:
            self._mark_hdf5_closed(self._ovs_hdf5_current_path, ts_us)
            self._ovs_hdf5_current_start = ts_us
            self._ovs_hdf5_current_path = self._overview_hdf5_new_path(ts_us)

    def _unified_hdf5(self) -> bool:
        """``True`` quando dados e overview compartilham o mesmo arquivo HDF5."""

        return bool(getattr(self._config, "unified_hdf5", False))

    def _ensure_ascending_axis(self, grp, freqs) -> None:
        """Garante que ``frequency`` (e as linhas de ``data``) sejam crescentes.

        Arquivos gerados antes da ordenação gravavam o eixo do overview em
        ordem decrescente (``RF = |LO - tuner|`` com o tuner subindo). Nesse
        caso o eixo e todas as linhas já gravadas são invertidos uma única vez.
        """

        np = importlib.import_module("numpy")
        stored = grp["frequency"][:]
        if stored.shape != freqs.shape:
            self._logger(
                1,
                "Overview: eixo gravado com %d canais, novo sweep com %d",
                int(stored.size),
                int(freqs.size),
            )
            return
        if np.allclose(stored, freqs):
            return
        if np.allclose(stored[::-1], freqs):
            data = grp["data"]
            if int(data.shape[0]) > 0:
                data[:] = data[:, ::-1].copy()
            grp["frequency"][:] = freqs
            self._logger(
                1,
                "Overview: eixo invertido para ordem crescente (N=%d linhas)",
                int(data.shape[0]),
            )
            return
        self._logger(1, "Overview: eixo gravado difere do atual; mantendo o antigo")

    def save_overview_hdf5(
        self,
        points: list[OVSItem],
        ts_epoch: int,
        t_start_epoch: int | None = None,
    ) -> None:
        if not points:
            return
        if self._h5py is None and not self.hdf5_init():
            return

        np = importlib.import_module("numpy")
        ts_us = int(ts_epoch * 1_000_000)
        start_epoch = int(t_start_epoch if t_start_epoch is not None else ts_epoch)
        start_us = int(start_epoch * 1_000_000)
        if self._unified_hdf5():
            self._hdf5_rotate_if_needed(ts_us)
            target_dir = self._config.datadir
            path = self._hdf5_current_path
        else:
            self._overview_hdf5_rotate_if_needed(ts_us)
            target_dir = self._config.ovsdir
            path = self._ovs_hdf5_current_path
        os.makedirs(target_dir, exist_ok=True)
        if path is None:  # pragma: no cover - defensive
            self._logger(0, "No HDF5 overview path available; dropping point", None)
            return

        # O sweep do overview sobe em frequência de tuner; com LO externo a
        # frequência de céu cai, então ordenamos por frequência crescente para
        # que `band_1/frequency` seja monotônica, como em `band_0`.
        order = sorted(range(len(points)), key=lambda index: float(points[index].freq))
        if order != list(range(len(points))):
            self._logger(
                3,
                "Overview reordenado para frequência crescente (%d canais)",
                len(points),
            )
        freqs = np.asarray([float(points[index].freq) for index in order], dtype="f8")
        row = self._raw_to_db(
            np.asarray(
                [[float(points[index].value) for index in order]], dtype=np.float32
            )
        )
        times = np.asarray([float(ts_epoch)], dtype="f8")

        with self._h5py.File(path, "a", libver="latest") as h5f:
            if self._unified_hdf5():
                self._hdf5_attrs_ensure(h5f, ts_us)
            else:
                self._hdf5_overview_attrs_ensure(
                    h5f, ts_us, len(points), obs_us=start_us
                )
                if "STATE" in h5f.attrs:
                    h5f.attrs["STATE"] = "open"
                if "CLOSED_UTC" in h5f.attrs:
                    del h5f.attrs["CLOSED_UTC"]
            grp = self._ensure_astronomy(
                h5f, "band_1", int(row.shape[1]), BAND1_DTYPE, freqs
            )
            if grp is None:
                return
            grp.attrs["LAYOUT"] = "overview"
            grp.attrs["COLUMNS"] = "frequency_mhz,power_db"
            grp.attrs["BUNIT"] = POWER_UNIT
            self._ensure_ascending_axis(grp, freqs)
            self.recover_astronomy(h5f)
            self._append_rows(
                grp,
                row,
                times,
                [self._focuscode_active],
                [self._agclevel_active],
                [float(start_epoch)],
            )
            h5f.flush()


__all__ = ["DataWriterEngine"]
