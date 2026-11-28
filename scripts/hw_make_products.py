#!/usr/bin/env python3
"""scripts/hw_make_products.py

Gera FITS e HDF5 a partir de uma aquisição de bancada (`sweeps.bin`
+ `meta.json`) usando o `DataWriterEngine` do próprio pacote.

A aquisição bruta pode ser feita em uma máquina sem dependências com
`scripts/hw_acquire.py`; este script roda onde o pacote está instalado
(`astropy`, `h5py`, `numpy`).

Uso::

    PYTHONPATH=src python3 scripts/hw_make_products.py rescue/evidence/<run> \
        --frqfile examples/frq00400.cfg --instrument BINGO

Saída, dentro de `<run>`::

    data_fits/CALLISTO_<...>.fits
    data_hdf5/CALLISTO_<...>.h5
    writer_summary.json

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

from callisto.application.frequencies import load_frequency_program  # noqa: E402
from callisto.domain import Config  # noqa: E402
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
            for key in ("INSTRUME", "DATE-OBS", "FRQFILE")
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
        keys = list(handle.keys())
        status["hdf5_keys"] = keys[:3]
        first = handle[keys[0]]
        if isinstance(first, h5py.Group) and "matrix" in first:
            status["hdf5_matrix_shape"] = list(first["matrix"].shape)
        elif hasattr(first, "shape"):
            status["hdf5_matrix_shape"] = list(first.shape)
    return status


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Gera FITS/HDF5 de uma bancada")
    parser.add_argument("run", help="diretório com sweeps.bin e meta.json")
    parser.add_argument(
        "--frqfile", default=str(_REPO_ROOT / "examples/frq00400.cfg")
    )
    parser.add_argument("--instrument", default="BINGO")
    parser.add_argument("--samplerate", type=int, default=1)
    parser.add_argument("--formats", default="fits,hdf5")
    args = parser.parse_args(argv)

    run = Path(args.run).resolve()
    raw = (run / "sweeps.bin").read_bytes()
    meta = json.loads((run / "meta.json").read_text(encoding="utf-8"))
    program = load_frequency_program(args.frqfile)
    freqs = [float(f) for f in program.channels]
    if not freqs:
        print("❌ tabela de frequências vazia", file=sys.stderr)
        return 1

    started = datetime.fromisoformat(meta["created_utc"])
    ts_us = int(started.timestamp() * 1_000_000)
    summary: dict = {
        "run": str(run),
        "sweeps": len(raw) // len(freqs),
        "n_channels": len(freqs),
        "files": {},
    }

    for fmt in [f.strip() for f in args.formats.split(",") if f.strip()]:
        outdir = run / f"data_{fmt}"
        outdir.mkdir(parents=True, exist_ok=True)
        config = Config(
            datadir=str(outdir),
            ovsdir=str(outdir),
            logdir=str(run / "log"),
            frqfile=args.frqfile,
            nchannels=len(freqs),
            filetime=3600,
            output_format=fmt,
            instrument=args.instrument,
            samplerate=args.samplerate,
            titlecomment=f"bench acquisition {meta['created_utc']}",
        )
        engine = DataWriterEngine(
            config=config,
            get_channel_frequencies=lambda: freqs,
            utc_iso_from_us=utc_iso_from_us,
            logger=logprintf,
        )
        engine.write_data_buffer(raw, ts_us)
        summary["files"][fmt] = sorted(
            str(path) for pattern in ("*.fits", "*.h5") for path in outdir.glob(pattern)
        )

    fits_files = summary["files"].get("fits") or []
    h5_files = summary["files"].get("hdf5") or []
    if fits_files and h5_files:
        summary["validation"] = _validate(Path(fits_files[0]), Path(h5_files[0]))
        print(json.dumps(summary["validation"], indent=2, ensure_ascii=False))

    (run / "writer_summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(f"📝 {run / 'writer_summary.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
