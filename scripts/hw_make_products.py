#!/usr/bin/env python3
"""scripts/hw_make_products.py

Gera FITS e HDF5 a partir de aquisições de bancada usando o
``DataWriterEngine`` do próprio pacote.

Dois modos:

1. Execução simples (``sweeps.bin`` + ``meta.json``)::

    PYTHONPATH=src python3 scripts/hw_make_products.py RUN_DIR \
        --frqfile examples/frq00400.cfg --instrument BINGO

2. Campanha gerada por ``hw_campaign.py`` (``acquire/`` + ``ovs_start/`` +
   ``ovs_end/``), com HDF5 unificado (dados + overview no mesmo arquivo)::

    PYTHONPATH=src python3 scripts/hw_make_products.py \
        --campaign /tmp/campaign --unified --output data/

Saída: ``data/CALLISTO_*.fits``, ``data/CALLISTO_*.h5`` (com grupos ``DATA…``
e ``OVERVIEW…`` quando ``--unified``) e ``writer_summary.json``.

Copyright BINGO Collaboration
Last modified: 2026-11-28
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_REPO_ROOT / "src"))

from callisto.application.frequencies import (  # noqa: E402
    load_frequency_program,
    sky_frequencies,
)
from callisto.domain import Config, OVSItem  # noqa: E402
from callisto.infrastructure.writers import DataWriterEngine  # noqa: E402
from callisto.logging_utils import logprintf  # noqa: E402
from callisto.time_utils import utc_iso_from_us  # noqa: E402


def _validate(fits_path: Path, h5_path: Path) -> dict:
    import h5py
    from astropy.io import fits

    status: dict = {"fits_file": fits_path.name}
    with fits.open(fits_path) as hdul:
        status["hdu_names"] = [hdu.name for hdu in hdul]
        data_hdu = next(h for h in hdul if h.name.startswith("DATA"))
        status["data_shape"] = list(data_hdu.data.shape)
        status["dtype"] = str(data_hdu.data.dtype)
        status["header"] = {
            key: str(hdul[0].header[key])
            for key in ("INSTRUME", "DATE-OBS", "FRQFILE", "CONTENT")
            if key in hdul[0].header
        }
        freq_hdu = next((h for h in hdul if h.name.startswith("FREQ")), None)
        if freq_hdu is not None and "FREQUENCY_MHZ" in freq_hdu.columns.names:
            values = freq_hdu.data["FREQUENCY_MHZ"]
            status["freq_range_mhz"] = [
                round(float(values[0]), 3),
                round(float(values[-1]), 3),
            ]

    status["hdf5_file"] = h5_path.name
    with h5py.File(h5_path, "r") as handle:
        status["layout"] = str(handle.attrs.get("LAYOUT", "legacy"))
        status["state"] = str(handle.attrs.get("STATE", "?"))
        bands: dict = {}
        for band in ("band_0", "band_1"):
            name = f"beam_0/{band}/astronomy_data"
            if name not in handle:
                continue
            group = handle[name]
            bands[band] = {
                "data": list(group["data"].shape),
                "dtype": str(group["data"].dtype),
                "frequency": list(group["frequency"].shape),
                "time": list(group["time"].shape),
                "sweeps_committed": int(group.attrs.get("SWEEPS_COMMITTED", 0)),
            }
        status["bands"] = bands
    return status


def _load_source(source: Path, campaign: bool) -> tuple[bytes, dict, Path]:
    base = source / "acquire" if campaign else source
    raw = (base / "sweeps.bin").read_bytes()
    meta = json.loads((base / "meta.json").read_text(encoding="utf-8"))
    if campaign and not (meta.get("created_utc") or meta.get("started_utc")):
        campaign_meta = json.loads(
            (source / "campaign.json").read_text(encoding="utf-8")
        )
        meta["created_utc"] = campaign_meta.get("started_utc")
    return raw, meta, base


def _ovs_files(source: Path) -> list[Path]:
    files: list[Path] = []
    for part in ("ovs_start", "ovs_end"):
        files.extend(sorted((source / part).glob("*.bin")))
    return files


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Gera FITS/HDF5 de bancada")
    parser.add_argument("run", nargs="?", help="diretório com sweeps.bin/meta.json")
    parser.add_argument("--campaign", default=None, help="diretório de campanha")
    parser.add_argument("--output", default=None, help="destino (default: a fonte)")
    parser.add_argument("--frqfile", default=str(_REPO_ROOT / "examples/frq00400.cfg"))
    parser.add_argument("--instrument", default="BINGO")
    parser.add_argument("--samplerate", type=int, default=1)
    parser.add_argument(
        "--agc",
        type=int,
        default=100,
        help="valor de AGC/PWM efetivamente usado na aquisição (metadados)",
    )
    parser.add_argument("--filetime", type=int, default=86400)
    parser.add_argument(
        "--unified",
        action="store_true",
        help="dados e OVS no mesmo HDF5 (/DATA… + /OVERVIEW…)",
    )
    parser.add_argument("--ovs-f0", type=float, default=45.0)
    parser.add_argument("--ovs-step", type=float, default=0.0625)
    parser.add_argument(
        "--ovs-lo",
        type=float,
        default=None,
        help="LO externo (MHz) que converte o eixo do OVS em RF "
        "(default: o [external_lo] do frqfile)",
    )
    parser.add_argument("--formats", default="fits,hdf5")
    args = parser.parse_args(argv)

    if bool(args.run) == bool(args.campaign):
        print("❌ informe RUN_DIR ou --campaign (um e apenas um)", file=sys.stderr)
        return 1

    campaign = bool(args.campaign)
    source = Path(args.campaign or args.run).resolve()
    raw, meta, _base = _load_source(source, campaign)
    program = load_frequency_program(args.frqfile)
    freqs = [float(f) for f in program.channels]
    if not freqs:
        print("❌ tabela de frequências vazia", file=sys.stderr)
        return 1
    ovs_lo = args.ovs_lo if args.ovs_lo is not None else program.external_lo_mhz

    out = Path(args.output).resolve() if args.output else source
    data_dir = out
    ovs_dir = out / "ovs"
    data_dir.mkdir(parents=True, exist_ok=True)

    created = datetime.fromisoformat(meta.get("created_utc") or meta.get("started_utc"))
    base_ts_us = int(created.timestamp() * 1_000_000)
    summary: dict = {
        "source": str(source),
        "campaign": campaign,
        "unified": args.unified,
        "sweeps": len(raw) // len(freqs),
        "n_channels": len(freqs),
        "ovs_files": len(_ovs_files(source)) if campaign else 0,
        "ovs_lo_mhz": ovs_lo,
        "power_unit": "dB",
        "files": {},
    }

    for fmt in [f.strip() for f in args.formats.split(",") if f.strip()]:
        config = Config(
            datadir=str(data_dir),
            ovsdir=str(ovs_dir),
            logdir=str(out / "log"),
            frqfile=args.frqfile,
            nchannels=len(freqs),
            filetime=args.filetime,
            output_format=fmt,
            instrument=args.instrument,
            samplerate=args.samplerate,
            agclevel=args.agc,
            unified_hdf5=args.unified,
            titlecomment=f"bench campaign {created.isoformat(timespec='seconds')}",
        )
        engine = DataWriterEngine(
            config=config,
            get_channel_frequencies=lambda: freqs,
            utc_iso_from_us=utc_iso_from_us,
            logger=logprintf,
        )
        engine.start_run(base_ts_us)
        engine.write_data_buffer(raw, base_ts_us)

        if campaign and fmt in ("hdf5", "both"):
            for index, path in enumerate(_ovs_files(source)):
                values = path.read_bytes()
                tuner = [
                    args.ovs_f0 + position * args.ovs_step
                    for position in range(len(values))
                ]
                ovs_freqs = sky_frequencies(tuner, ovs_lo)
                points = [
                    OVSItem(freq=ovs_freqs[position], value=int(value))
                    for position, value in enumerate(values)
                ]
                engine.save_overview_hdf5(points, int(created.timestamp()) + index + 1)

        engine.close_run()

        summary["files"][fmt] = sorted(
            str(p) for pattern in ("*.fits", "*.h5") for p in data_dir.glob(pattern)
        )

    fits_files = [f for f in summary["files"].get("fits", []) if f.endswith(".fits")]
    h5_files = [f for f in summary["files"].get("hdf5", []) if f.endswith(".h5")]
    if fits_files and h5_files:
        summary["validation"] = _validate(Path(fits_files[0]), Path(h5_files[0]))
        print(json.dumps(summary["validation"], indent=2, ensure_ascii=False))

    (out / "writer_summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(f"📝 {out / 'writer_summary.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
